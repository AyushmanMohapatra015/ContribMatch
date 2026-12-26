import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from contribmatch.corpus import select_repositories


class CorpusSelectionTests(unittest.TestCase):
    def test_default_preserved_and_expansion_is_unique(self):
        baseline=select_repositories()
        self.assertEqual(baseline,['astral-sh/ruff','fastapi/fastapi','microsoft/vscode','pallets/flask','langchain-ai/langchain'])
        additional=select_repositories(repo_set='additional')
        expanded=select_repositories(repo_set='expanded')
        self.assertEqual(len(additional),10)
        self.assertEqual(len(set(expanded)),15)
        self.assertEqual(expanded,baseline+additional)
        self.assertIn('gin-gonic/gin',additional)
        self.assertIn('spring-projects/spring-boot',additional)
        self.assertNotIn('django/django',expanded)
        self.assertNotIn('golang/tools',expanded)
        self.assertEqual(select_repositories(' owner/repo,OWNER/REPO '),['owner/repo'])
        for invalid in ('','owner','owner/repo,','https://github.com/owner/repo','../repo'):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                select_repositories(invalid)

    def test_list_and_auth_guard_do_not_create_database(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/'untouched.db'
            command=[sys.executable,'-m','contribmatch.ingest','--path',str(path)]
            env=dict(os.environ)
            env.pop('GITHUB_TOKEN',None)
            result=subprocess.run(command+['--repo-set','expanded','--list-repos'],capture_output=True,text=True,env=env)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(len(json.loads(result.stdout)['repositories']),15)
            denied=subprocess.run(command+['--repo-set','additional','--require-auth'],capture_output=True,text=True,env=env)
            self.assertEqual(denied.returncode,2)
            self.assertIn('GITHUB_TOKEN is required',denied.stderr)
            self.assertFalse(path.exists())
            conflict=subprocess.run(command+['--repos','owner/repo','--repo-set','expanded'],capture_output=True,text=True,env=env)
            self.assertEqual(conflict.returncode,2)

class CorpusRunTests(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limit_reports_unattempted_repositories(self):
        import argparse
        import contextlib
        import io
        from unittest.mock import AsyncMock, patch
        from contribmatch.ingest import run
        from contribmatch.services.github_client import GitHubRateLimitError
        with tempfile.TemporaryDirectory() as temporary:
            args=argparse.Namespace(path=str(Path(temporary)/'copy.db'),status=False,
                incremental=True,repos='owner/one,owner/two',limit=250,since=None)
            client=AsyncMock()
            client.__aenter__.return_value=client
            output=io.StringIO()
            with patch('contribmatch.ingest.GitHubClient',return_value=client), patch(
                'contribmatch.ingest.sync_repository',side_effect=GitHubRateLimitError(60)) as sync, contextlib.redirect_stdout(output):
                result=await run(args)
            self.assertEqual(result,1)
            self.assertEqual(sync.call_count,1)
            summary=json.loads(output.getvalue().splitlines()[-1])
            self.assertEqual(summary['failed_repositories'],1)
            self.assertEqual(summary['attempted_repositories'],1)
            self.assertEqual(summary['not_attempted_repositories'],1)

    async def test_ingestion_identity_error_is_safe_and_continues_remaining_repositories(self):
        import argparse
        import contextlib
        import io
        from unittest.mock import AsyncMock, patch
        from contribmatch.ingest import run
        from test_ingest import issue, repository
        with tempfile.TemporaryDirectory() as temporary:
            args = argparse.Namespace(path=str(Path(temporary) / 'copy.db'), status=False,
                incremental=True, repos='owner/one,owner/two', limit=250, since=None)
            client = AsyncMock()
            client.__aenter__.return_value = client
            client.rate_limit = {}

            async def get_repository(repo):
                if repo == 'owner/one':
                    return dict(repository(), id=10, full_name='other/hijacked')
                return dict(repository(), id=11, full_name='owner/two')

            async def get_issues(repo, **kwargs):
                self.assertEqual(repo, 'owner/two')
                return [dict(issue(), id=22, number=1, html_url='https://github.com/owner/two/issues/1')]

            client.get_repository.side_effect = get_repository
            client.get_issues.side_effect = get_issues
            output = io.StringIO()
            with patch('contribmatch.ingest.GitHubClient', return_value=client), contextlib.redirect_stdout(output):
                code = await run(args)
            self.assertEqual(code, 1)
            lines = [json.loads(line) for line in output.getvalue().splitlines()]
            self.assertEqual(lines[0]['repo'], 'owner/one')
            self.assertIn('does not match requested repository', lines[0]['error'])
            self.assertNotIn('other/hijacked', lines[0]['error'])
            self.assertEqual(lines[1]['repo'], 'owner/two')
            self.assertEqual(lines[1]['inserted'], 1)
            self.assertEqual(lines[-1]['failed_repositories'], 1)
            self.assertEqual(lines[-1]['attempted_repositories'], 2)
            self.assertEqual(lines[-1]['not_attempted_repositories'], 0)
            self.assertEqual(lines[-1]['stored_issues'], 1)
