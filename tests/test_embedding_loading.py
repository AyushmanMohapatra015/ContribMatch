import sys
import types
import unittest
from unittest.mock import patch

from contribmatch.services.embeddings import DIMENSIONS, MODEL, EmbeddingService


class EmbeddingLoadingTests(unittest.TestCase):
    def test_init_is_lazy_and_does_not_import_sentence_transformers(self):
        with patch.dict(sys.modules, {'sentence_transformers': None}):
            service = EmbeddingService()
            self.assertIsNone(service._model)

    def test_load_model_preserves_constructor_encode_kwargs_and_reuses_instance(self):
        init_calls = []
        encode_calls = []

        class FakeSentenceTransformer:
            def __init__(self, *args, **kwargs):
                init_calls.append((args, kwargs))

            def encode(self, texts, **kwargs):
                encode_calls.append((list(texts), dict(kwargs)))
                return [[3.0, 4.0] + [0.0] * (DIMENSIONS - 2) for _ in texts]

        fake_module = types.ModuleType('sentence_transformers')
        fake_module.SentenceTransformer = FakeSentenceTransformer

        with patch.dict(sys.modules, {'sentence_transformers': fake_module}):
            service = EmbeddingService()
            first = service.encode(['alpha', 'beta'])
            loaded_model = service._model
            second = service.encode(['gamma'])

        self.assertEqual(len(init_calls), 1)
        self.assertEqual(init_calls[0], ((MODEL,), {'device': 'cpu', 'local_files_only': True}))
        self.assertIs(service._model, loaded_model)
        self.assertEqual(len(encode_calls), 2)
        expected_kwargs = {'batch_size': 32, 'normalize_embeddings': True, 'show_progress_bar': False}
        self.assertEqual(encode_calls[0], (['alpha', 'beta'], expected_kwargs))
        self.assertEqual(encode_calls[1], (['gamma'], expected_kwargs))
        self.assertEqual(len(first), 2)
        self.assertEqual(len(first[0]), DIMENSIONS)
        self.assertAlmostEqual(first[0][0], 0.6)
        self.assertAlmostEqual(first[0][1], 0.8)
        self.assertEqual(len(second), 1)

    def test_missing_optional_dependency_raises_runtime_error_without_caching_model(self):
        with patch.dict(sys.modules, {'sentence_transformers': None}):
            service = EmbeddingService()
            with self.assertRaisesRegex(RuntimeError, r'Install ContribMatch\[embeddings\] first') as ctx:
                service.encode(['hello'])
            self.assertIsNone(ctx.exception.__cause__)
            self.assertTrue(ctx.exception.__suppress_context__)
            self.assertIsNone(service._model)

    def test_constructor_import_error_is_not_translated_and_retries_cleanly(self):
        attempts = {'count': 0}

        class ImportFailingConstructor:
            def __init__(self, *args, **kwargs):
                attempts['count'] += 1
                if attempts['count'] == 1:
                    raise ImportError('backend helper missing')

            def encode(self, texts, **kwargs):
                return [[1.0] + [0.0] * (DIMENSIONS - 1) for _ in texts]

        fake_module = types.ModuleType('sentence_transformers')
        fake_module.SentenceTransformer = ImportFailingConstructor

        with patch.dict(sys.modules, {'sentence_transformers': fake_module}):
            service = EmbeddingService()
            with self.assertRaises(ImportError):
                service.encode(['first attempt'])
            self.assertIsNone(service._model)

            vectors = service.encode(['second attempt'])
            self.assertIsNotNone(service._model)
            self.assertEqual(attempts['count'], 2)
            self.assertEqual(len(vectors), 1)
            self.assertEqual(len(vectors[0]), DIMENSIONS)

    def test_failed_construction_retries_on_subsequent_encode(self):
        attempts = {'count': 0}

        class FlakySentenceTransformer:
            def __init__(self, *args, **kwargs):
                attempts['count'] += 1
                if attempts['count'] == 1:
                    raise OSError('local cache unavailable')

            def encode(self, texts, **kwargs):
                return [[1.0] + [0.0] * (DIMENSIONS - 1) for _ in texts]

        fake_module = types.ModuleType('sentence_transformers')
        fake_module.SentenceTransformer = FlakySentenceTransformer

        with patch.dict(sys.modules, {'sentence_transformers': fake_module}):
            service = EmbeddingService()
            with self.assertRaises(OSError):
                service.encode(['first attempt'])
            self.assertIsNone(service._model)

            vectors = service.encode(['second attempt'])
            self.assertIsNotNone(service._model)
            self.assertEqual(attempts['count'], 2)
            self.assertEqual(len(vectors), 1)
            self.assertEqual(len(vectors[0]), DIMENSIONS)

    def test_invalid_model_output_raises_value_error(self):
        for bad_row in ([1.0], [float('nan')] * DIMENSIONS, [0.0] * DIMENSIONS):
            class BadModel:
                def __init__(self, *args, **kwargs):
                    pass

                def encode(self, texts, **kwargs):
                    return [list(bad_row) for _ in texts]

            fake_module = types.ModuleType('sentence_transformers')
            fake_module.SentenceTransformer = BadModel

            with patch.dict(sys.modules, {'sentence_transformers': fake_module}):
                service = EmbeddingService()
                with self.assertRaises(ValueError):
                    service.encode(['bad'])

    def test_subclass_seam_observes_single_load_and_per_call_inference(self):
        events = []

        class RawModel:
            def encode(self, texts, **kwargs):
                events.append(('raw_encode', len(texts), kwargs))
                return [[1.0] + [0.0] * (DIMENSIONS - 1) for _ in texts]

        class WrappedModel:
            def __init__(self, inner):
                self._inner = inner

            def encode(self, *args, **kwargs):
                events.append(('proxy_encode',))
                return self._inner.encode(*args, **kwargs)

        class ObservingEmbeddingService(EmbeddingService):
            def _load_model(self):
                events.append(('load_model',))
                return WrappedModel(RawModel())

        service = ObservingEmbeddingService()
        service.encode(['a'])
        service.encode(['b', 'c'])

        self.assertEqual([e[0] for e in events], [
            'load_model', 'proxy_encode', 'raw_encode', 'proxy_encode', 'raw_encode',
        ])

    def test_subclass_observes_resolve_and_construct_seams_separately_once(self):
        events = []
        init_calls = []

        class FakeSentenceTransformer:
            def __init__(self, *args, **kwargs):
                init_calls.append((args, kwargs))

            def encode(self, texts, **kwargs):
                events.append(('raw_encode', len(texts)))
                return [[3.0, 4.0] + [0.0] * (DIMENSIONS - 2) for _ in texts]

        fake_module = types.ModuleType('sentence_transformers')
        fake_module.SentenceTransformer = FakeSentenceTransformer

        class SplitObservingService(EmbeddingService):
            def _resolve_model_class(self):
                events.append(('resolve',))
                return super()._resolve_model_class()

            def _construct_model(self, model_class):
                events.append(('construct', model_class))
                return super()._construct_model(model_class)

        with patch.dict(sys.modules, {'sentence_transformers': fake_module}):
            service = SplitObservingService()
            first = service.encode(['a'])
            second = service.encode(['b', 'c'])

        self.assertEqual([e[0] for e in events], ['resolve', 'construct', 'raw_encode', 'raw_encode'])
        self.assertEqual(init_calls, [((MODEL,), {'device': 'cpu', 'local_files_only': True})])
        self.assertAlmostEqual(first[0][0], 0.6)
        self.assertAlmostEqual(first[0][1], 0.8)
        self.assertEqual(len(second), 2)


if __name__ == '__main__':
    unittest.main()
