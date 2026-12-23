import importlib.util
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from contribmatch.agent.memory import MemoryStore, ThreadBusy, TTL
from contribmatch.database import SCHEMA_VERSION, connect, initialize
import test_agent_api


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'memory.db'
        self.now = 1000
        self.store = MemoryStore(self.path, clock=lambda: self.now)
        db = connect(self.path)
        initialize(db)
        with db:
            db.execute("INSERT INTO sessions VALUES('owner',0,0,99999999999,99999999999)")
            db.execute("INSERT INTO developer_profiles(owner_session_id,created_at,updated_at) VALUES('owner','now','now')")
        db.close()

    def test_window_utf8_bound_and_reopen(self):
        thread = None
        for index in range(5):
            thread, lease, history = self.store.acquire(thread, 'owner', None)
            self.store.finish(thread, lease, str(index), '界' * 1000)
        thread, lease, history = MemoryStore(self.path, clock=lambda: self.now).acquire(thread, 'owner', None)
        # Last three exchanges, in chronological order, survive reopen.
        self.assertEqual([item['content'] for item in history[::2]], ['2', '3', '4'])
        self.assertEqual(len(history), 6)
        self.assertTrue(all(len(item['content'].encode()) <= 800 for item in history))

    def test_ownership_profile_lease_expiry_and_reset(self):
        thread, token, _ = self.store.acquire(None, 'owner', 1)
        with self.assertRaises(LookupError):
            self.store.acquire(thread, 'foreign', 1)
        with self.assertRaises(LookupError):
            self.store.acquire(thread, 'owner', None)
        with self.assertRaises(ThreadBusy):
            MemoryStore(self.path, clock=lambda: self.now).acquire(thread, 'owner', 1)
        self.now += 121
        _, replacement, _ = self.store.acquire(thread, 'owner', 1)
        self.store.finish(thread, token, 'stale', 'must not save')
        self.store.finish(thread, replacement, 'valid', 'saved')
        _, token, history = self.store.acquire(thread, 'owner', 1)
        self.assertEqual([item['content'] for item in history], ['valid', 'saved'])
        self.store.finish(thread, token)
        self.now += TTL + 1
        with self.assertRaises(LookupError):
            self.store.acquire(thread, 'owner', 1)
        # Failed lookup rolls back cleanup; successful acquisition commits it.
        new, token, _ = self.store.acquire(None, 'owner', 1)
        self.store.finish(new, token, 'hello', 'response')
        db = connect(self.path)
        with db:
            db.execute("DELETE FROM sessions WHERE id='owner'")
        self.assertEqual(db.execute('SELECT count(*) FROM agent_turns').fetchone()[0], 0)
        self.assertEqual(db.execute('SELECT count(*) FROM agent_threads').fetchone()[0], 0)
        db.close()

    def test_v4_migration_preserves_existing_rows(self):
        db = connect(self.path)
        db.executescript('DROP TABLE contributions; DROP TABLE agent_turns; DROP TABLE agent_threads; PRAGMA user_version=4;')
        initialize(db)
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
        self.assertEqual(db.execute('SELECT count(*) FROM developer_profiles').fetchone()[0], 1)
        self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
        db.close()

    def test_simultaneous_workers_allow_only_one_turn(self):
        from concurrent.futures import ThreadPoolExecutor
        thread, lease, _ = self.store.acquire(None, 'owner', None)
        self.store.finish(thread, lease)

        def claim(_):
            try:
                return self.store.acquire(thread, 'owner', None)[1]
            except ThreadBusy:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(claim, range(2)))
        self.assertEqual(sum(token is not None for token in claims), 1)


@unittest.skipUnless(importlib.util.find_spec('langgraph'), 'Install agent extra')
class MemoryAPITests(unittest.TestCase):
    app = test_agent_api.AgentAPITests.app

    def test_followup_history_isolation_failure_and_reset(self):
        from langchain_core.messages import AIMessage

        received = []

        class Model:
            fail = False

            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                received.append([(message.type, message.content) for message in messages])
                if self.fail:
                    raise RuntimeError('failed')
                return AIMessage(content='I remember Python.')

        model = Model()
        app = self.app(True, lambda: model)
        with TestClient(app) as client:
            first = client.post('/api/v1/agent/chat', json={'message': 'I use Python.'})
            self.assertEqual(first.status_code, 200, first.text)
            thread = first.json()['thread_id']
            self.assertTrue(first.json()['memory_enabled'])
            second = client.post('/api/v1/agent/chat', json={'message': 'What do I use?', 'thread_id': thread})
            self.assertEqual(second.status_code, 200, second.text)
            self.assertEqual(second.json()['thread_id'], thread)
            self.assertEqual(received[-1][1:], [('human', 'I use Python.'),
                ('ai', 'I remember Python.'), ('human', 'What do I use?')])
            model.fail = True
            failed = client.post('/api/v1/agent/chat', json={'message': 'Do not persist me', 'thread_id': thread})
            self.assertEqual(failed.status_code, 503)
            model.fail = False
            client.post('/api/v1/agent/chat', json={'message': 'Retry', 'thread_id': thread})
            self.assertNotIn('Do not persist me', [text for _, text in received[-1]])
            count = len(received)
            cookie = client.cookies.get('cm_session')
            client.cookies.clear()
            self.assertEqual(client.post('/api/v1/agent/chat', json={'message': 'foreign', 'thread_id': thread}).status_code, 404)
            self.assertEqual(client.post('/api/v1/agent/chat', json={'message': 'missing', 'thread_id': str(uuid4())}).status_code, 404)
            self.assertEqual(len(received), count)
            client.cookies.clear()
            client.cookies.set('cm_session', cookie, domain='testserver.local', path='/')
            self.assertEqual(client.post('/api/v1/session/reset').status_code, 204)
            self.assertEqual(client.post('/api/v1/agent/chat', json={'message': 'reset', 'thread_id': thread}).status_code, 404)

    def test_historical_citations_keep_provenance(self):
        import asyncio
        import json
        from langchain_core.messages import AIMessage
        from contribmatch.agent.graph import run_agent

        url = 'https://github.com/owner/repo/issues/1'

        class Model:
            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                return AIMessage(content='Previous snapshot: ' + url)

        history = [{'role': 'assistant', 'content': url, 'citations': json.dumps([url])}]
        result = asyncio.run(run_agent(Model(), [], 'Repeat the URL', history=history))
        self.assertEqual(result.agent_status, 'complete')
        history[0]['citations'] = '[]'
        result = asyncio.run(run_agent(Model(), [], 'Repeat the URL', history=history))
        self.assertIn('unobserved_citation', result.failure_codes)

    def test_history_trimmed_before_provider_call(self):
        import asyncio
        from langchain_core.messages import AIMessage
        from contribmatch.agent.graph import run_agent
        received = []

        class Model:
            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                received.extend(messages)
                return AIMessage(content='Okay')

        history = [{'role': role, 'content': 'a'*800} for _ in range(3)
                   for role in ('user', 'assistant')]
        result = asyncio.run(run_agent(Model(), [], 'é'*3500, history=history))
        self.assertEqual(result.agent_status, 'complete')
        self.assertLess(len(received), 8)
        self.assertEqual(received[-1].content, 'é'*3500)
