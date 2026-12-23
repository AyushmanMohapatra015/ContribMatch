"""Session ownership/security contracts exercised through HTTP and real SQLite."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from contribmatch.agent.tools import AgentTools
from contribmatch.config import Settings
from contribmatch.database import SCHEMA_VERSION, connect, initialize
from contribmatch.main import create_app
from contribmatch.services.embeddings import index_issues
from contribmatch.services.github_client import GitHubRateLimitError
from contribmatch.services.ingest import store_repository
from contribmatch.services.profile import save_profile
from contribmatch.sessions import COOKIE, IDLE_SECONDS, MAX_SECONDS, RateLimiter
from test_ingest import repository, issue
from test_search import Encoder

SECRET='test-session-secret-longer-than-32-characters'
SIGNALS={'github_username':'octocat','display_name':'Octocat','languages':{'Python':1},'topics':[]}


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/'db.sqlite'
        self.factory=Mock(side_effect=AssertionError('must not invoke a provider'))
        self.settings=Settings(database_path=self.path,session_secret=SECRET,agent_enabled=True,_env_file=None)
        self.app=create_app(self.settings,encoder=Encoder(),model_factory=self.factory)
        self.client=self.enterContext(TestClient(self.app))
        db=connect(self.path)
        try:
            store_repository(db,repository(),[issue()])
            index_issues(db,Encoder())
        finally:
            db.close()

    def profile(self, skills='Python', github=False):
        payload={'manual_skills':skills}
        if github:
            payload['github_username']='octocat'
        with patch('contribmatch.api.profiles.github_signals',new=AsyncMock(return_value=SIGNALS)):
            response=self.client.post('/api/v1/profiles',json=payload)
        self.assertEqual(response.status_code,200,response.text)
        return response.json()['id']

    def use_cookie(self, cookie=None):
        self.client.cookies.clear()
        if cookie:
            self.client.cookies.set(COOKIE,cookie,domain='testserver.local',path='/')

    def test_same_github_username_is_isolated_and_updates_only_own_profile(self):
        first=self.profile('Python private A',github=True)
        cookie_a=self.client.cookies.get(COOKIE)
        self.use_cookie()
        second=self.profile('Rust private B',github=True)
        cookie_b=self.client.cookies.get(COOKIE)
        self.assertNotEqual(first,second)
        self.assertEqual(self.client.get(f'/api/v1/recommend/{first}').status_code,404)
        denied=self.client.post('/api/v1/agent/chat',json={'message':'explain','profile_id':first})
        self.assertEqual(denied.status_code,404)
        self.factory.assert_not_called()
        self.assertNotIn('private A',denied.text)
        self.assertEqual(self.profile('Rust updated B',github=True),second)
        self.use_cookie(cookie_a)
        self.assertEqual(self.client.get(f'/api/v1/recommend/{second}').status_code,404)
        own=self.client.get(f'/api/v1/recommend/{first}')
        self.assertEqual(own.status_code,200,own.text)
        self.assertIn('private A',own.json()['profile']['profile_summary'])
        self.assertNotIn('owner_session_id',own.json()['profile'])
        self.assertEqual(own.headers['cache-control'],'no-store')
        tools=self.app.state.agent_tools.scoped(cookie_a[:64])
        self.assertIn('private A',tools.explain_match(1,first)['profile_summary'])
        with self.assertRaises(LookupError):
            tools.explain_match(1,second)
        with self.assertRaises(ValueError):
            self.app.state.agent_tools.scoped(None)
        self.assertNotEqual(cookie_a,cookie_b)

    def test_rate_limited_cache_never_reads_other_session_preferences(self):
        first=self.profile('private cached skills',github=True)
        cookie=self.client.cookies.get(COOKIE)
        self.use_cookie()
        with patch('contribmatch.api.profiles.github_signals',new=AsyncMock(side_effect=GitHubRateLimitError(60))):
            denied=self.client.post('/api/v1/profiles',json={'github_username':'octocat'})
            self.assertEqual(denied.status_code,503)
            self.assertNotIn('private cached',denied.text)
            self.use_cookie(cookie)
            own=self.client.post('/api/v1/profiles',json={'github_username':'OCTOCAT'})
            self.assertEqual(own.status_code,200,own.text)
            self.assertEqual(own.json()['id'],first)
            self.assertIn('private cached',own.json()['profile_summary'])

    def test_legacy_unowned_rows_are_inaccessible_over_http(self):
        db=connect(self.path)
        try:
            old=save_profile(db,Encoder(),manual_skills='legacy secret')
        finally:
            db.close()
        self.assertEqual(self.client.get(f"/api/v1/recommend/{old['id']}").status_code,404)
        self.assertEqual(self.client.post('/api/v1/agent/chat',json={
            'message':'hello','profile_id':old['id']}).status_code,404)
        self.factory.assert_not_called()

    def test_forged_expired_cookies_and_session_reset(self):
        first=self.profile()
        cookie=self.client.cookies.get(COOKIE)
        self.use_cookie(cookie[:-1]+('0' if cookie[-1]!='0' else '1'))
        self.assertEqual(self.client.get(f'/api/v1/recommend/{first}').status_code,401)
        self.use_cookie(cookie)
        self.app.state.sessions.clock=lambda:10**12
        self.assertEqual(self.client.get(f'/api/v1/recommend/{first}').status_code,401)
        self.assertNotIn(COOKIE,self.client.cookies)
        self.profile()
        db=connect(self.path)
        try:
            self.assertEqual(db.execute('SELECT count(*) FROM developer_profiles WHERE owner_session_id=?',(cookie[:64],)).fetchone()[0],0)
        finally:
            db.close()
        current=self.profile('Python testing')
        self.assertEqual(self.client.get(f'/api/v1/recommend/{current}').status_code,200)
        reset=self.client.post('/api/v1/session/reset')
        self.assertEqual(reset.status_code,204,reset.text)
        self.assertNotIn(COOKIE,self.client.cookies)
        db=connect(self.path)
        try:
            for table in ('developer_profiles','profile_embeddings','profile_vectors','recommendations','sessions'):
                self.assertEqual(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0],0,table)
            self.assertEqual(db.execute('SELECT count(*) FROM issues').fetchone()[0],1)
        finally:
            db.close()

    def test_cross_origin_mutations_are_denied(self):
        self.profile()
        for headers in ({'origin':'https://evil.example'},{'sec-fetch-site':'cross-site'},
                        {'origin':'https://['},{'origin':'http://testserver/other'}):
            self.assertEqual(self.client.post('/api/v1/session/reset',headers=headers).status_code,403)
        self.assertEqual(self.client.post('/api/v1/session/reset',headers={'origin':'http://testserver'}).status_code,204)

    def test_reset_does_not_remove_another_sessions_profile(self):
        self.profile('Python A')
        cookie_a=self.client.cookies.get(COOKIE)
        self.use_cookie()
        second=self.profile('Python B')
        cookie_b=self.client.cookies.get(COOKIE)
        self.use_cookie(cookie_a)
        self.assertEqual(self.client.post('/api/v1/session/reset').status_code,204)
        self.use_cookie(cookie_b)
        own=self.client.get(f'/api/v1/recommend/{second}')
        self.assertEqual(own.status_code,200,own.text)
        self.assertIn('Python B',own.json()['profile']['profile_summary'])

    def test_session_storage_errors_are_safe(self):
        import sqlite3
        with patch('contribmatch.sessions.connect',side_effect=sqlite3.OperationalError('private/path')):
            response=self.client.post('/api/v1/profiles',json={'manual_skills':'Python'})
        self.assertEqual(response.status_code,503)
        self.assertNotIn('private/path',response.text)

    def test_rolling_idle_expiry_does_not_extend_absolute_lifetime(self):
        now=[1000000]
        self.app.state.sessions.clock=lambda:now[0]
        profile_id=self.profile()
        created=now[0]
        for elapsed in (6,12,18,24):
            now[0]=created+elapsed*86400
            self.assertEqual(self.client.get(f'/api/v1/recommend/{profile_id}').status_code,200)
        now[0]=created+MAX_SECONDS
        self.assertEqual(self.client.get(f'/api/v1/recommend/{profile_id}').status_code,401)

    def test_ip_limits_ignore_untrusted_forwarded_headers(self):
        self.app.state.settings.rate_limit_search_rpm=2
        for fake in ('one','two'):
            self.assertEqual(self.client.get('/api/v1/search?q=python&mode=keyword',headers={'x-forwarded-for':fake}).status_code,200)
        blocked=self.client.get('/api/v1/search?q=python&mode=keyword',headers={'x-forwarded-for':'three'})
        self.assertEqual(blocked.status_code,429)
        self.assertGreaterEqual(int(blocked.headers['retry-after']),1)
        self.assertEqual(self.client.get('/api/v1/health').status_code,200)

    def test_persistent_secret_and_cookie_survive_restart(self):
        profile_id=self.profile()
        cookie=self.client.cookies.get(COOKIE)
        with TestClient(create_app(self.settings,encoder=Encoder())) as restarted:
            restarted.cookies.set(COOKIE,cookie)
            self.assertEqual(restarted.get(f'/api/v1/recommend/{profile_id}').status_code,200)
        with TestClient(create_app(Settings(database_path=self.path,_env_file=None),encoder=Encoder())) as ephemeral:
            ephemeral.cookies.set(COOKIE,cookie)
            self.assertEqual(ephemeral.get(f'/api/v1/recommend/{profile_id}').status_code,401)


class SessionInfrastructureTests(unittest.TestCase):
    def test_rate_windows_and_capacity_are_bounded(self):
        now=[0]
        limiter=RateLimiter(clock=lambda:now[0],max_keys=2)
        self.assertIsNone(limiter.check(('a','search'),1))
        self.assertEqual(limiter.check(('a','search'),1),60)
        self.assertIsNone(limiter.check(('b','search'),1))
        self.assertEqual(limiter.check(('c','search'),1),60)
        now[0]=60
        self.assertIsNone(limiter.check(('a','search'),1))
        self.assertIsNone(limiter.check(('c','search'),1))
        self.assertLessEqual(len(limiter.windows),2)

    def test_hosted_settings_require_secret_and_secure_cookie(self):
        with self.assertRaises(ValidationError):
            Settings(hosted_mode=True,_env_file=None)
        with self.assertRaises(ValidationError):
            Settings(session_secret='short',_env_file=None)
        with tempfile.TemporaryDirectory() as temporary:
            app=create_app(Settings(database_path=Path(temporary)/'db',hosted_mode=True,
                session_secret=SECRET,cookie_secure=True,_env_file=None),encoder=Encoder())
            with TestClient(app,base_url='https://testserver') as client:
                response=client.post('/api/v1/profiles',json={'manual_skills':'Python'})
                self.assertEqual(response.status_code,200,response.text)
                cookie=response.headers['set-cookie']
                for flag in ('HttpOnly','SameSite=lax','Secure','Path=/'):
                    self.assertIn(flag,cookie)

    def test_real_v2_migration_preserves_ids_vectors_history_and_foreign_keys(self):
        db=connect(':memory:')
        self.addCleanup(db.close)
        db.executescript((Path(__file__).parent/'fixtures/schema_v2.sql').read_text(encoding='utf-8'))
        db.execute('PRAGMA user_version=2')
        store_repository(db,repository(),[issue()])
        index_issues(db,Encoder())
        with db:
            db.execute("INSERT INTO developer_profiles(id,github_username,manual_skills,created_at,updated_at) VALUES(7,'octocat','Python','now','now')")
            db.execute('INSERT INTO profile_vectors(rowid,embedding) VALUES(7,?)',(json.dumps([1.0]+[0.0]*383),))
            db.execute("INSERT INTO profile_embeddings(profile_id,embedded_text,created_at) VALUES(7,'Python','now')")
            db.execute("INSERT INTO recommendations(profile_id,issue_id,score,rank,created_at) VALUES(7,1,.5,1,'now')")
            db.execute("INSERT INTO eval_labels(profile_id,issue_id,relevance,labeler,created_at) VALUES(7,1,2,'human','now')")
        vector=db.execute('SELECT embedding FROM profile_vectors WHERE rowid=7').fetchone()[0]
        initialize(db)
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone()[0],1)
        self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.assertIsNone(db.execute('SELECT owner_session_id FROM developer_profiles WHERE id=7').fetchone()[0])
        self.assertEqual(db.execute('SELECT embedding FROM profile_vectors WHERE rowid=7').fetchone()[0],vector)
        for table in ('issues','issue_vectors','profile_embeddings','recommendations','eval_labels'):
            self.assertEqual(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0],1,table)
        with db:
            db.execute('DELETE FROM developer_profiles WHERE id=7')
        self.assertEqual(db.execute('SELECT count(*) FROM recommendations').fetchone()[0],0)
        self.assertEqual(db.execute('SELECT count(*) FROM eval_labels').fetchone()[0],0)

    def test_migration_foreign_key_failure_rolls_back(self):
        db=connect(':memory:')
        self.addCleanup(db.close)
        db.executescript((Path(__file__).parent/'fixtures/schema_v2.sql').read_text(encoding='utf-8'))
        db.execute('PRAGMA user_version=2')
        db.execute('PRAGMA foreign_keys=OFF')
        with db:
            db.execute("INSERT INTO profile_embeddings(profile_id,embedded_text,created_at) VALUES(999,'bad','now')")
        db.execute('PRAGMA foreign_keys=ON')
        with self.assertRaisesRegex(RuntimeError,'foreign keys'):
            initialize(db)
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],2)
        self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone()[0],1)
        self.assertNotIn('owner_session_id',[row['name'] for row in db.execute('PRAGMA table_info(developer_profiles)')])
