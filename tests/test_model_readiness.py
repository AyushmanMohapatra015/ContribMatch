import asyncio
import os
import sys
import tempfile
import threading
import traceback
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from pydantic import ValidationError

from contribmatch.config import Settings
from contribmatch.database import connect, initialize
from contribmatch.main import EmbeddingStartupPreparationError, create_app, _prepare_embedding_model
from contribmatch.services.embeddings import DIMENSIONS, MODEL, index_issues
from contribmatch.services.github_cache import GitHubReadCache
from contribmatch.services.ingest import store_repository
from test_ingest import issue, repository
from test_search import Encoder


class _ModelNamedEncoder(Encoder):
    model_name = MODEL


class _TrackingGitHubReadCache(GitHubReadCache):
    created = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.close_calls = 0
        type(self).created.append(self)

    async def close(self):
        self.close_calls += 1
        return await super().close()


def _seed_issue_db(db_path: Path, encoder) -> None:
    db = connect(db_path)
    try:
        initialize(db)
        store_repository(db, repository(), [issue()])
        index_issues(db, encoder)
    finally:
        db.close()


class ModelReadinessTests(unittest.TestCase):
    def test_preparation_rejects_extra_vectors_without_consuming_entire_iterator(self):
        consumed = []

        class ExtraVectorEncoder:
            def encode(self, texts):
                for index in range(3):
                    consumed.append(index)
                    if index == 2:
                        raise AssertionError('Read beyond count validation boundary')
                    yield [1.0] + [0.0] * (DIMENSIONS - 1)

        with self.assertRaises(EmbeddingStartupPreparationError):
            _prepare_embedding_model(ExtraVectorEncoder())
        self.assertEqual(consumed, [0, 1])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db_path = Path(directory.name) / 'readiness.db'

    def test_default_off_lifespan_is_lazy_and_does_not_import_or_encode(self):
        encode_calls = []

        class CountingEncoder(Encoder):
            def encode(self, texts):
                encode_calls.append(list(texts))
                return super().encode(texts)

        with patch.dict(sys.modules, {'sentence_transformers': None}):
            settings = Settings(database_path=self.db_path, _env_file=None)
            self.assertFalse(settings.embedding_prepare_on_startup)
            with TestClient(create_app(settings)) as client:
                health = client.get('/api/v1/health')
                self.assertEqual(health.status_code, 200)
                self.assertFalse(health.json()['embedding_model_loaded'])

            _seed_issue_db(self.db_path, Encoder())
            with TestClient(create_app(settings, encoder=CountingEncoder())) as client:
                self.assertEqual(encode_calls, [])
                keyword = client.get('/api/v1/search', params={'q': 'python testing', 'mode': 'keyword'})
                self.assertEqual(keyword.status_code, 200, keyword.text)
                self.assertEqual(keyword.json()['total_results'], 1)
                self.assertEqual(encode_calls, [])

    def test_enabled_lifespan_prepares_default_embedding_service_once_and_reuses_model(self):
        init_calls = []
        encode_calls = []

        class FakeSentenceTransformer:
            def __init__(self, *args, **kwargs):
                init_calls.append((args, kwargs))

            def encode(self, texts, **kwargs):
                encode_calls.append((list(texts), dict(kwargs)))
                return [[1.0] + [0.0] * (DIMENSIONS - 1) for _ in texts]

        fake_module = types.ModuleType('sentence_transformers')
        fake_module.SentenceTransformer = FakeSentenceTransformer

        _seed_issue_db(self.db_path, _ModelNamedEncoder())
        settings = Settings(
            database_path=self.db_path,
            embedding_prepare_on_startup=True,
            _env_file=None,
        )

        with patch.dict(sys.modules, {'sentence_transformers': fake_module}):
            with TestClient(create_app(settings)) as client:
                self.assertEqual(len(init_calls), 1)
                self.assertEqual(init_calls[0], ((MODEL,), {'device': 'cpu', 'local_files_only': True}))
                self.assertEqual(len(encode_calls), 1)
                self.assertEqual(len(encode_calls[0][0]), 1)

                health = client.get('/api/v1/health')
                self.assertEqual(health.status_code, 200)
                self.assertTrue(health.json()['embedding_model_loaded'])

                search = client.get('/api/v1/search', params={'q': 'python testing', 'mode': 'semantic'})
                self.assertEqual(search.status_code, 200, search.text)
                self.assertEqual(search.json()['total_results'], 1)
                self.assertEqual(len(init_calls), 1)
                self.assertEqual(len(encode_calls), 2)

    def test_preparation_runs_off_event_loop_before_yield_and_before_requests(self):
        started = threading.Event()
        release = threading.Event()
        thread_ids = []
        encode_calls = []
        main_thread_id = threading.get_ident()

        class BlockingEncoder(Encoder):
            def encode(self, texts):
                encode_calls.append(list(texts))
                if len(encode_calls) == 1:
                    thread_ids.append(threading.get_ident())
                    started.set()
                    if not release.wait(timeout=5.0):
                        raise TimeoutError('Test did not release blocking encoder')
                return super().encode(texts)

        _seed_issue_db(self.db_path, Encoder())
        encoder = BlockingEncoder()
        settings = Settings(
            database_path=self.db_path,
            embedding_prepare_on_startup=True,
            _env_file=None,
        )
        app = create_app(settings, encoder=encoder)

        async def run():
            entered = asyncio.Event()
            allow_exit = asyncio.Event()
            loop_ticks = []

            async def hold_lifespan():
                async with app.router.lifespan_context(app):
                    entered.set()
                    await allow_exit.wait()

            async def tick():
                loop_ticks.append('tick')

            lifespan_task = asyncio.create_task(hold_lifespan())
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 5.0))
                await asyncio.create_task(tick())
                self.assertEqual(loop_ticks, ['tick'])
                self.assertFalse(entered.is_set())
                self.assertEqual(len(thread_ids), 1)
                self.assertNotEqual(thread_ids[0], main_thread_id)

                release.set()
                await asyncio.wait_for(entered.wait(), timeout=5.0)
                self.assertIs(app.state.encoder, encoder)
                self.assertEqual(len(encode_calls), 1)

                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url='http://testserver') as client:
                    response = await client.get('/api/v1/search', params={'q': 'python testing', 'mode': 'semantic'})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()['total_results'], 1)
                self.assertEqual(len(encode_calls), 2)
            finally:
                release.set()
                allow_exit.set()
                await asyncio.wait_for(lifespan_task, timeout=5.0)

        asyncio.run(run())

    def test_enabled_preparation_failures_fail_startup_with_fixed_safe_message(self):
        secret = 'ghp_secret_token_do_not_leak'
        secret_path = r'C:\private\models\secret.bin'
        valid_vector = [1.0] + [0.0] * (DIMENSIONS - 1)

        class RaisingEncoder(Encoder):
            def encode(self, texts):
                raise OSError(f'Failed reading {secret_path} with {secret}')

        class ReturningEncoder(Encoder):
            def __init__(self, payload):
                self._payload = payload

            def encode(self, texts):
                return self._payload

        cases = [
            ('raising_encoder', RaisingEncoder()),
            ('wrong_shape', ReturningEncoder([[1.0, 2.0]])),
            ('nan_vector', ReturningEncoder([[float('nan')] * DIMENSIONS])),
            ('inf_vector', ReturningEncoder([[float('inf')] * DIMENSIONS])),
            ('zero_vector', ReturningEncoder([[0.0] * DIMENSIONS])),
            ('empty_result', ReturningEncoder([])),
            ('too_many_vectors', ReturningEncoder([valid_vector, valid_vector])),
            ('string_result', ReturningEncoder('x')),
            ('none_result', ReturningEncoder(None)),
        ]

        settings = Settings(
            database_path=self.db_path,
            embedding_prepare_on_startup=True,
            _env_file=None,
        )

        for name, bad_encoder in cases:
            with self.subTest(case=name):
                with self.assertRaises(EmbeddingStartupPreparationError) as ctx:
                    with TestClient(create_app(settings, encoder=bad_encoder)):
                        pass
                exc = ctx.exception
                self.assertEqual(str(exc), 'Embedding model startup preparation failed')
                self.assertIsNone(exc.__cause__)
                self.assertTrue(exc.__suppress_context__)
                formatted = ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))
                self.assertNotIn(secret, formatted)
                self.assertNotIn(secret_path, formatted)

        with self.subTest(case='missing_optional_dependency'):
            with patch.dict(sys.modules, {'sentence_transformers': None}):
                with self.assertRaises(EmbeddingStartupPreparationError) as ctx:
                    with TestClient(create_app(settings)):
                        pass
                exc = ctx.exception
                self.assertEqual(str(exc), 'Embedding model startup preparation failed')
                self.assertIsNone(exc.__cause__)
                self.assertTrue(exc.__suppress_context__)

    def test_failed_startup_preparation_closes_caches_exactly_once(self):
        class FailingEncoder(Encoder):
            def encode(self, texts):
                raise RuntimeError('synthetic secret failure')

        _TrackingGitHubReadCache.created = []
        settings = Settings(
            database_path=self.db_path,
            embedding_prepare_on_startup=True,
            _env_file=None,
        )

        with patch('contribmatch.main.GitHubReadCache', _TrackingGitHubReadCache):
            with self.assertRaises(EmbeddingStartupPreparationError):
                with TestClient(create_app(settings, encoder=FailingEncoder())):
                    pass

        self.assertEqual(len(_TrackingGitHubReadCache.created), 2)
        self.assertEqual([cache.close_calls for cache in _TrackingGitHubReadCache.created], [1, 1])

    def test_cancelled_startup_preparation_closes_caches_and_propagates_cancellation(self):
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        class BlockingEncoder(Encoder):
            def encode(self, texts):
                started.set()
                try:
                    release.wait(timeout=5.0)
                    return super().encode(texts)
                finally:
                    finished.set()

        _TrackingGitHubReadCache.created = []
        settings = Settings(
            database_path=self.db_path,
            embedding_prepare_on_startup=True,
            _env_file=None,
        )
        app = create_app(settings, encoder=BlockingEncoder())

        async def run():
            entered = asyncio.Event()

            async def enter_only():
                async with app.router.lifespan_context(app):
                    entered.set()

            with patch('contribmatch.main.GitHubReadCache', _TrackingGitHubReadCache):
                task = asyncio.create_task(enter_only())
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 5.0))
                    self.assertFalse(entered.is_set())
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                    self.assertFalse(entered.is_set())
                    self.assertEqual(len(_TrackingGitHubReadCache.created), 2)
                    self.assertEqual([cache.close_calls for cache in _TrackingGitHubReadCache.created], [1, 1])
                finally:
                    release.set()
                    self.assertTrue(await asyncio.to_thread(finished.wait, 5.0))

        asyncio.run(run())

    def test_independent_apps_do_not_share_readiness_and_opaque_encoder_health_stays_honest(self):
        init_calls = []

        class FakeSentenceTransformer:
            def __init__(self, *args, **kwargs):
                init_calls.append((args, kwargs))

            def encode(self, texts, **kwargs):
                return [[1.0] + [0.0] * (DIMENSIONS - 1) for _ in texts]

        fake_module = types.ModuleType('sentence_transformers')
        fake_module.SentenceTransformer = FakeSentenceTransformer

        prepared_settings = Settings(
            database_path=self.db_path,
            embedding_prepare_on_startup=True,
            _env_file=None,
        )
        lazy_settings = Settings(
            database_path=self.db_path,
            embedding_prepare_on_startup=False,
            _env_file=None,
        )

        with patch.dict(sys.modules, {'sentence_transformers': fake_module}):
            with TestClient(create_app(prepared_settings)) as prepared_client:
                with TestClient(create_app(lazy_settings)) as lazy_client:
                    self.assertTrue(prepared_client.get('/api/v1/health').json()['embedding_model_loaded'])
                    self.assertFalse(lazy_client.get('/api/v1/health').json()['embedding_model_loaded'])
        self.assertEqual(len(init_calls), 1)

        opaque_calls = []

        class OpaqueEncoder(Encoder):
            def encode(self, texts):
                opaque_calls.append(list(texts))
                return super().encode(texts)

        opaque = OpaqueEncoder()
        self.assertFalse(hasattr(opaque, '_model'))
        with TestClient(create_app(prepared_settings, encoder=opaque)) as opaque_client:
            self.assertEqual(len(opaque_calls), 1)
            health = opaque_client.get('/api/v1/health')
            self.assertEqual(health.status_code, 200)
            self.assertFalse(health.json()['embedding_model_loaded'])

    def test_settings_default_env_parsing_and_existing_demo_hosted_validation(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(Settings(_env_file=None).embedding_prepare_on_startup)

        with patch.dict(os.environ, {'EMBEDDING_PREPARE_ON_STARTUP': 'true'}, clear=True):
            self.assertTrue(Settings(_env_file=None).embedding_prepare_on_startup)

        with patch.dict(os.environ, {'EMBEDDING_PREPARE_ON_STARTUP': 'false'}, clear=True):
            self.assertFalse(Settings(_env_file=None).embedding_prepare_on_startup)

        with patch.dict(os.environ, {'EMBEDDING_PREPARE_ON_STARTUP': '1'}, clear=True):
            self.assertTrue(Settings(_env_file=None).embedding_prepare_on_startup)

        with self.assertRaises(ValidationError):
            Settings(hosted_mode=True, embedding_prepare_on_startup=True, _env_file=None)

        with self.assertRaises(ValidationError):
            Settings(restricted_demo=True, embedding_prepare_on_startup=True, _env_file=None)

        demo_settings = Settings(
            database_path=self.db_path,
            restricted_demo=True,
            demo_access_password='a' * 32,
            embedding_prepare_on_startup=True,
            _env_file=None,
        )
        with TestClient(create_app(demo_settings, encoder=Encoder())) as client:
            self.assertEqual(client.get('/api/v1/health').status_code, 200)
            self.assertEqual(client.get('/api/v1/search', params={'q': 'python'}).status_code, 401)


if __name__ == '__main__':
    unittest.main()
