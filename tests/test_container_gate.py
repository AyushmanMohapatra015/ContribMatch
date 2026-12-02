import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from contribmatch.database import connect, initialize
from contribmatch.main import create_app
from contribmatch.services.embeddings import index_issues
from contribmatch.services.ingest import store_repository
from scripts.container_benchmark_app import create_benchmark_app
from scripts.memory_workload import workload
from scripts.run_container_memory_gate import run_gate, verdict
from test_ingest import issue, repository
from test_search import Encoder


def metrics():
    # Independent fixture: 512 MiB cap, 400 MiB peak, no swap or OOM.
    return {'Running':True,'OOMKilled':False,'health':'healthy','network_mode':'none',
        'image_id':'sha256:test','memory_limit':536870912,'memory_swap_limit':536870912,
        'cgroup':{'memory.max':'536870912','memory.peak':'419430400','memory.swap.max':'0',
                  'memory.events':'low 0\nhigh 0\nmax 0\noom 0\noom_kill 0'}}


def completed_workload():
    return {'status':'PASS','embedding_model_loaded':True,'agent_tool_loop':True,
            'agent_memory_continuity':True,'provider_mode':'deterministic_offline_fake'}


class ContainerVerdictTests(unittest.TestCase):
    def test_headroom_and_evidence_contract(self):
        result = verdict(completed_workload(),metrics())
        self.assertEqual(result['status'],'PASS')
        self.assertEqual(result['peak_mib'],400)
        self.assertEqual(result['headroom_mib'],112)
        for modification, expected in [({'memory.peak':'480000000'},'FAIL'),
            ({'memory.events':'oom 1\noom_kill 0'},'FAIL'),
            ({'memory.events':'oom 0\noom_kill 1'},'FAIL'),
            ({'memory.peak':'unavailable'},'UNVERIFIED'),
            ({'memory.swap.max':'1048576'},'UNVERIFIED')]:
            report = metrics()
            report['cgroup'].update(modification)
            self.assertEqual(verdict(completed_workload(),report)['status'],expected)

    def test_partial_workload_or_bad_container_cannot_pass(self):
        self.assertEqual(verdict({'status':'PASS'},metrics())['status'],'FAIL')
        for key,value in [('OOMKilled',True),('Running',False),('health','unhealthy')]:
            report = dict(metrics(),**{key:value})
            self.assertEqual(verdict(completed_workload(),report)['status'],'FAIL')
        self.assertEqual(verdict(completed_workload(),dict(metrics(),network_mode='bridge'))['status'],'UNVERIFIED')
        self.assertEqual(verdict(completed_workload(),dict(metrics(),cgroup={}))['status'],'UNVERIFIED')

    def test_failed_workload_still_writes_diagnostics_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)/'report.json'
            def command(args, **kwargs):
                if args[0] == 'docker':
                    raise subprocess.CalledProcessError(1,args,stderr='private diagnostic text')
                return subprocess.CompletedProcess(args,0,stdout='test-commit\n')
            with patch('scripts.run_container_memory_gate.resolve_container',return_value='container'), \
                 patch('scripts.run_container_memory_gate.snapshot',return_value=metrics()), \
                 patch('scripts.run_container_memory_gate.subprocess.run',side_effect=command):
                self.assertEqual(run_gate(output),1)
                report = json.loads(output.read_text())
                self.assertEqual(report['verdict']['status'],'FAIL')
                self.assertEqual(report['container']['image_id'],'sha256:test')
                self.assertNotIn('private diagnostic text',output.read_text())
                with self.assertRaises(ValueError):
                    run_gate(output)

    def test_nonisolated_container_is_not_exercised(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch('scripts.run_container_memory_gate.resolve_container',return_value='container'), \
             patch('scripts.run_container_memory_gate.snapshot',return_value=dict(metrics(),network_mode='bridge')), \
             patch('scripts.run_container_memory_gate.subprocess.run') as runner:
            runner.return_value.stdout='test-commit'
            self.assertEqual(run_gate(Path(folder)/'report.json'),1)
            self.assertFalse(any(call.args[0][0]=='docker' for call in runner.call_args_list))


class OfflineWorkloadTests(unittest.TestCase):
    def test_refuses_nonbenchmark_server_before_agent_request(self):
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(404)
        client = httpx.Client(base_url='http://127.0.0.1',transport=httpx.MockTransport(handler))
        with patch('scripts.memory_workload.httpx.Client',return_value=client):
            with self.assertRaises(httpx.HTTPStatusError):
                workload('http://127.0.0.1',include_agent=True)
        self.assertEqual([request.url.path for request in requests],['/api/v1/benchmark/status'])
        with self.assertRaises(ValueError):
            workload('https://remote.example',include_agent=True)

    @unittest.skipUnless(importlib.util.find_spec('langchain_openai') and
                         importlib.util.find_spec('langchain_google_genai'), 'Install both provider extras')
    def test_real_app_graph_profiles_ranking_and_memory_with_no_provider_factory(self):
        class TrackingEncoder(Encoder):
            def encode(self, texts):
                self._model = object()
                return super().encode(texts)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'benchmark.db'
            db = connect(path)
            initialize(db)
            store_repository(db,repository(),[issue()])
            index_issues(db,Encoder())
            db.close()
            with patch.dict(os.environ,{'DATABASE_PATH':str(path)}), \
                 patch('contribmatch.main.create_app',side_effect=lambda config,**kwargs:
                       create_app(config,encoder=TrackingEncoder(),**kwargs)), \
                 patch('contribmatch.main.get_chat_model',side_effect=AssertionError('No provider permitted')) as paid:
                app = create_benchmark_app()
                client = TestClient(app)
                with patch('scripts.memory_workload.httpx.Client',return_value=client):
                    report = workload('http://127.0.0.1',include_agent=True)
                self.assertEqual(report['status'],'PASS')
                self.assertTrue(report['agent_tool_loop'])
                self.assertTrue(report['agent_memory_continuity'])
                self.assertEqual(report['filtered_search_requests'],3)
                self.assertEqual(report['recommendation_requests'],2)
                paid.assert_not_called()
