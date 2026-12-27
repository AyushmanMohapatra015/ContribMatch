import asyncio
import copy
import datetime
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from contribmatch.api import recommend
from contribmatch.config import Settings
from contribmatch.eval.capture_global_live import capture as capture_live
from contribmatch.eval.measure_global_latency import (
    PROFILE,
    REPORT_KIND,
    REPORT_SCHEMA_VERSION,
    _RequestScope,
    _summarize_request_spans,
    main as latency_main,
    measure_global_latency,
)
from contribmatch.main import create_app
from contribmatch.services import repository_health
from contribmatch.services.embeddings import DIMENSIONS, MODEL, EmbeddingService
from test_search import Encoder


class _FakeClock:
    def __init__(self, start=100.0):
        self.t = float(start)

    def __call__(self):
        return self.t

    def advance(self, seconds: float):
        self.t += float(seconds)


def _health_snapshot(repo: str) -> dict:
    return {
        'recent_push': True,
        'sampled_issues': 1,
        'replied_within_week': 1,
        'observed_at': '2026-01-01T00:00:00Z',
        'sources': {
            'repository_url': f'https://github.com/{repo}',
            'pushed_at': '2025-12-20T00:00:00Z',
            'issues': [],
        },
    }


def _mock_mixed_search(clock: _FakeClock | None = None, step_seconds: float = 0.0):
    def item(number: int, repo: str, language: str):
        return {
            'github_id': number,
            'title': f'Fix {language} pytest bug {number}',
            'html_url': f'https://github.com/{repo}/issues/{number}',
            'labels': ['good first issue'],
            'snippet': f'Reproducible {language} pytest issue {number}',
            'assignee_count': 0,
            'comments_count': 1,
            'updated_at': '2026-01-01T00:00:00Z',
            'repo': repo,
        }

    async def search(topic, page, language, *_args, per_page, cooldown):
        if clock is not None and step_seconds:
            clock.advance(step_seconds)
        if language == 'Python':
            rows = [
                item(number, 'alpha/pyproj' if number % 2 == 1 else 'beta/pyproj', 'Python')
                for number in range(1, per_page + 1)
            ]
        else:
            rows = [
                item(number, 'gamma/rustproj', 'Rust')
                for number in range(100, 100 + per_page)
            ]
        return {'results': rows, 'incomplete': False, 'has_more': True}

    return search


def _build_valid_v2_capture() -> dict:
    async def stub_observe(repo, now):
        if repo.lower() == 'alpha/pyproj':
            return _health_snapshot('alpha/pyproj')
        return None

    with patch.object(repository_health, 'observe', stub_observe):
        return capture_live(Encoder(), search=_mock_mixed_search())


def _fake_model_factory(counts: dict, *, clock: _FakeClock | None = None,
                        load_s: float = 0.0, infer_s: float = 0.0, fail_load=None):
    class FakeModel:
        def encode(self, texts, **kwargs):
            counts['encode_calls'] += 1
            counts['encode_kwargs'].append(dict(kwargs))
            if clock is not None and infer_s:
                clock.advance(infer_s)
            return [
                [1.0, 0.0] + [0.0] * (DIMENSIONS - 2) if 'python' in text.lower()
                else [0.0, 1.0] + [0.0] * (DIMENSIONS - 2)
                for text in texts
            ]

    def factory():
        counts['load_calls'] += 1
        if clock is not None and load_s:
            clock.advance(load_s)
        if fail_load is not None:
            raise fail_load
        return FakeModel()

    return factory


def _fake_sentence_transformers_module(
    counts: dict,
    *,
    clock: _FakeClock | None = None,
    import_s: float = 0.0,
    construct_s: float = 0.0,
    infer_s: float = 0.0,
    fail_construct=None,
):
    class FakeSentenceTransformer:
        def __init__(self, *args, **kwargs):
            counts['construct_calls'] += 1
            counts['init_args'].append((args, dict(kwargs)))
            if clock is not None and construct_s:
                clock.advance(construct_s)
            if fail_construct is not None:
                raise fail_construct

        def encode(self, texts, **kwargs):
            counts['encode_calls'] += 1
            counts['encode_kwargs'].append(dict(kwargs))
            if clock is not None and infer_s:
                clock.advance(infer_s)
            return [
                [1.0, 0.0] + [0.0] * (DIMENSIONS - 2) if 'python' in text.lower()
                else [0.0, 1.0] + [0.0] * (DIMENSIONS - 2)
                for text in texts
            ]

    module = types.ModuleType('sentence_transformers')

    def module_getattr(name):
        if name == 'SentenceTransformer':
            counts['resolve_calls'] += 1
            if clock is not None and import_s:
                clock.advance(import_s)
            return FakeSentenceTransformer
        raise AttributeError(name)

    module.__getattr__ = module_getattr
    return module


class GlobalLatencyMeasurementTests(unittest.TestCase):
    def test_single_model_load_and_per_ranking_inference_across_first_and_repeats(self):
        counts = {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}
        capture = _build_valid_v2_capture()

        report = measure_global_latency(
            mode='recorded',
            capture_data=capture,
            capture_file_sha256='0' * 64,
            warm_requests=2,
            model_factory=_fake_model_factory(counts),
        )

        self.assertEqual(report['schema_version'], REPORT_SCHEMA_VERSION)
        self.assertEqual(report['kind'], REPORT_KIND)
        self.assertEqual(report['status'], 'complete')
        self.assertTrue(report['diagnostic_success'])
        self.assertFalse(report['stopped_early'])
        self.assertEqual(report['requests_completed'], 3)
        self.assertFalse(report['setup']['model_loaded_after_setup'])

        # One lazy load total, three actual native model.encode calls (one per ranking).
        self.assertEqual(counts['load_calls'], 1)
        self.assertEqual(counts['encode_calls'], 3)
        for kwargs in counts['encode_kwargs']:
            self.assertEqual(kwargs, {
                'batch_size': 32,
                'normalize_embeddings': True,
                'show_progress_bar': False,
            })

        req0, req1, req2 = report['requests']
        self.assertEqual(req0['phase'], 'first_use')
        self.assertFalse(req0['model_loaded_before'])
        self.assertTrue(req0['model_loaded_after'])
        self.assertEqual(req0['stages']['model_load']['count'], 1)
        self.assertEqual(req0['stages']['model_inference']['count'], 1)

        for repeat in (req1, req2):
            self.assertEqual(repeat['phase'], 'repeat')
            self.assertTrue(repeat['model_loaded_before'])
            self.assertTrue(repeat['model_loaded_after'])
            self.assertEqual(repeat['stages']['model_load']['count'], 0)
            self.assertEqual(repeat['stages']['model_inference']['count'], 1)

        self.assertIsNotNone(report['comparison'])
        self.assertEqual(report['comparison']['first_use_discovery_loader_runs'], 2)
        self.assertEqual(report['comparison']['repeat_discovery_loader_runs'], [0, 0])

    def test_fake_monotonic_clock_accounting_nesting_and_concurrent_health_union(self):
        clock = _FakeClock(start=10.0)
        counts = {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}
        state = {'count': 0, 'event': None}

        async def overlapping_health(repo, now):
            if state['event'] is None:
                state['event'] = asyncio.Event()
            state['count'] += 1
            if state['count'] == 1:
                clock.advance(0.010)
                await state['event'].wait()
                clock.advance(0.030)
            else:
                state['event'].set()
                clock.advance(0.020)
            return _health_snapshot(repo)

        report = measure_global_latency(
            mode='live',
            warm_requests=1,
            clock=clock,
            model_factory=_fake_model_factory(counts, clock=clock, load_s=0.500, infer_s=0.120),
            search=_mock_mixed_search(clock=clock, step_seconds=0.050),
            health_observe=overlapping_health,
        )

        self.assertEqual(report['status'], 'complete')
        req0, req1 = report['requests']
        self.assertTrue(req0['accounting_valid'])
        self.assertTrue(req1['accounting_valid'])

        # Discovery: 2 serial 50ms queries => 100ms wall union.
        self.assertAlmostEqual(req0['stages']['discovery_loader']['wall_union_ms'], 100.0, places=3)
        self.assertFalse(req0['stages']['discovery_loader']['overlapped'])

        # Model load (500ms) and inference (120ms) separated inside encoder_encode (620ms).
        self.assertAlmostEqual(req0['stages']['model_load']['wall_union_ms'], 500.0, places=3)
        self.assertAlmostEqual(req0['stages']['model_inference']['wall_union_ms'], 120.0, places=3)
        self.assertAlmostEqual(req0['stages']['encoder_encode']['wall_union_ms'], 620.0, places=3)
        self.assertAlmostEqual(req0['encode_overhead_ms'], 0.0, places=3)

        # Concurrent health: [0, 60ms] and [10ms, 30ms] => wall union 60ms, sum 80ms, overlapped True.
        health_stage = req0['stages']['health_loader']
        self.assertEqual(health_stage['count'], 2)
        self.assertTrue(health_stage['overlapped'])
        self.assertAlmostEqual(health_stage['wall_union_ms'], 60.0, places=3)
        self.assertAlmostEqual(health_stage['sum_inclusive_ms'], 80.0, places=3)

        # Total endpoint = 100 + 620 + 60 = 780ms, unattributed = 0ms under deterministic clock.
        self.assertAlmostEqual(req0['endpoint_total_ms'], 780.0, places=3)
        self.assertAlmostEqual(req0['contained_top_level_union_ms'], 780.0, places=3)
        self.assertAlmostEqual(req0['unattributed_endpoint_ms'], 0.0, places=3)

        # Verify parent-child nesting across threadpool and async tasks.
        spans_by_id = {span['span_id']: span for span in req0['spans']}
        by_stage = {}
        for span in req0['spans']:
            by_stage.setdefault(span['stage'], []).append(span)
        ep_id = by_stage['endpoint'][0]['span_id']
        rank_id = by_stage['rank_public'][0]['span_id']
        enc_id = by_stage['encoder_encode'][0]['span_id']
        self.assertEqual(spans_by_id[rank_id]['parent_span_id'], ep_id)
        self.assertEqual(spans_by_id[enc_id]['parent_span_id'], rank_id)
        self.assertEqual(by_stage['model_load'][0]['parent_span_id'], enc_id)
        self.assertEqual(by_stage['model_inference'][0]['parent_span_id'], enc_id)

        # Repeat request has no leaked spans from req0, 0 model load, 0 discovery/health loaders.
        self.assertEqual(req1['stages']['model_load']['count'], 0)
        self.assertAlmostEqual(req1['stages']['model_inference']['wall_union_ms'], 120.0, places=3)
        self.assertEqual(req1['cache_activity']['candidate_cache']['loader_runs'], 0)
        self.assertEqual(req1['cache_activity']['repository_health_cache']['loader_runs'], 0)
        self.assertEqual(req1['cache_activity']['candidate_cache']['resolutions'], {'cached_value_reused': 2})
        self.assertEqual(req1['cache_activity']['repository_health_cache']['resolutions'], {'cached_value_reused': 2})

    def test_default_encoder_attributes_import_construction_and_nonzero_load_overhead(self):
        clock = _FakeClock(start=25.0)
        counts = {'resolve_calls': 0, 'construct_calls': 0, 'encode_calls': 0, 'init_args': [], 'encode_kwargs': []}
        fake_st = _fake_sentence_transformers_module(
            counts, clock=clock, import_s=0.400, construct_s=0.150, infer_s=0.080,
        )
        capture = _build_valid_v2_capture()
        orig_load_model = EmbeddingService._load_model

        def load_with_overhead(self):
            clock.advance(0.010)
            model = orig_load_model(self)
            clock.advance(0.015)
            return model

        with patch.dict(sys.modules, {'sentence_transformers': fake_st}), \
             patch.object(EmbeddingService, '_load_model', load_with_overhead):
            report = measure_global_latency(
                mode='recorded',
                capture_data=capture,
                capture_file_sha256='b' * 64,
                warm_requests=2,
                clock=clock,
            )

        self.assertTrue(report['diagnostic_success'])
        self.assertEqual(report['status'], 'complete')
        self.assertTrue(report['model_load_attribution']['supported'])
        self.assertIsNone(report['model_load_attribution']['unavailable_reason'])
        self.assertTrue(report['runtime_metadata']['sentence_transformers_imported_before_benchmark'])
        self.assertEqual(report['runtime_metadata']['sentence_transformers_module_state_before_benchmark'], 'preloaded')

        self.assertEqual(counts['resolve_calls'], 1)
        self.assertEqual(counts['construct_calls'], 1)
        self.assertEqual(counts['encode_calls'], 3)
        self.assertEqual(counts['init_args'], [((MODEL,), {'device': 'cpu', 'local_files_only': True})])

        req0, req1, req2 = report['requests']
        self.assertTrue(req0['accounting_valid'])
        self.assertAlmostEqual(req0['stages']['model_dependency_import']['wall_union_ms'], 400.0, places=3)
        self.assertAlmostEqual(req0['stages']['model_construction']['wall_union_ms'], 150.0, places=3)
        self.assertAlmostEqual(req0['stages']['model_load']['wall_union_ms'], 575.0, places=3)
        self.assertAlmostEqual(req0['stages']['model_load']['sum_exclusive_ms'], 25.0, places=3)
        self.assertAlmostEqual(req0['stages']['model_inference']['wall_union_ms'], 80.0, places=3)
        self.assertAlmostEqual(req0['stages']['encoder_encode']['wall_union_ms'], 655.0, places=3)

        attr0 = req0['model_load_attribution']
        self.assertEqual(attr0['status'], 'measured')
        self.assertIsNone(attr0['unavailable_reason'])
        self.assertAlmostEqual(attr0['model_load_ms'], 575.0, places=3)
        self.assertAlmostEqual(attr0['dependency_import_ms'], 400.0, places=3)
        self.assertAlmostEqual(attr0['model_construction_ms'], 150.0, places=3)
        self.assertAlmostEqual(attr0['reconciled_children_union_ms'], 550.0, places=3)
        self.assertAlmostEqual(attr0['load_overhead_ms'], 25.0, places=3)

        # Parent-child nesting: import & construction under model_load; inference under encoder_encode.
        by_stage = {}
        for span in req0['spans']:
            by_stage.setdefault(span['stage'], []).append(span)
        enc_id = by_stage['encoder_encode'][0]['span_id']
        load_id = by_stage['model_load'][0]['span_id']
        self.assertEqual(by_stage['model_load'][0]['parent_span_id'], enc_id)
        self.assertEqual(by_stage['model_dependency_import'][0]['parent_span_id'], load_id)
        self.assertEqual(by_stage['model_construction'][0]['parent_span_id'], load_id)
        self.assertEqual(by_stage['model_inference'][0]['parent_span_id'], enc_id)

        # Two repeats show zero reload, explicitly distinct from unavailable.
        for repeat in (req1, req2):
            self.assertEqual(repeat['stages']['model_load']['count'], 0)
            self.assertEqual(repeat['stages']['model_dependency_import']['count'], 0)
            self.assertEqual(repeat['stages']['model_construction']['count'], 0)
            self.assertEqual(repeat['model_load_attribution']['status'], 'not_loaded_this_request')
            self.assertEqual(repeat['model_load_attribution']['dependency_import_ms'], 0.0)
            self.assertEqual(repeat['model_load_attribution']['model_construction_ms'], 0.0)
            self.assertEqual(repeat['model_load_attribution']['load_overhead_ms'], 0.0)

        comp = report['comparison']
        self.assertTrue(comp['model_load_attribution_available'])
        self.assertIsNone(comp['model_load_attribution_unavailable_reason'])
        self.assertAlmostEqual(comp['first_use_model_dependency_import_ms'], 400.0, places=3)
        self.assertEqual(comp['repeat_model_dependency_import_ms'], [0.0, 0.0])
        self.assertAlmostEqual(comp['first_use_model_construction_ms'], 150.0, places=3)
        self.assertEqual(comp['repeat_model_construction_ms'], [0.0, 0.0])
        self.assertAlmostEqual(comp['first_use_model_load_overhead_ms'], 25.0, places=3)
        self.assertEqual(comp['repeat_model_load_overhead_ms'], [0.0, 0.0])

    def test_opaque_factory_and_external_encoder_mark_attribution_unavailable_and_restore(self):
        capture = _build_valid_v2_capture()
        counts = {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}
        opaque = measure_global_latency(
            mode='recorded',
            capture_data=capture,
            warm_requests=1,
            model_factory=_fake_model_factory(counts),
        )
        self.assertTrue(opaque['diagnostic_success'])
        self.assertFalse(opaque['model_load_attribution']['supported'])
        self.assertEqual(opaque['model_load_attribution']['unavailable_reason'], 'opaque_model_factory')
        for req in opaque['requests']:
            self.assertEqual(req['model_load_attribution']['status'], 'unavailable')
            self.assertEqual(req['model_load_attribution']['unavailable_reason'], 'opaque_model_factory')
            self.assertIsNone(req['model_load_attribution']['dependency_import_ms'])
            self.assertIsNone(req['model_load_attribution']['model_construction_ms'])
            self.assertIsNone(req['model_load_attribution']['load_overhead_ms'])
        self.assertFalse(opaque['comparison']['model_load_attribution_available'])
        self.assertIsNone(opaque['comparison']['first_use_model_dependency_import_ms'])
        self.assertIsNone(opaque['comparison']['repeat_model_dependency_import_ms'])

        class CustomExternalEncoder(EmbeddingService):
            def __init__(self):
                super().__init__()
                self.raw_model = None

            def _load_model(self):
                class Inner:
                    def encode(self, texts, **kwargs):
                        return [[1.0] + [0.0] * (DIMENSIONS - 1) for _ in texts]

                self.raw_model = Inner()
                return self.raw_model

        ext = CustomExternalEncoder()
        orig_encode = ext.encode
        orig_load = ext._load_model
        ext_report = measure_global_latency(
            mode='recorded',
            capture_data=capture,
            warm_requests=1,
            encoder=ext,
        )
        self.assertTrue(ext_report['diagnostic_success'])
        self.assertFalse(ext_report['model_load_attribution']['supported'])
        self.assertEqual(ext_report['model_load_attribution']['unavailable_reason'], 'external_encoder')
        self.assertEqual(ext_report['requests'][0]['model_load_attribution']['status'], 'unavailable')
        self.assertIsNone(ext_report['requests'][0]['model_load_attribution']['dependency_import_ms'])
        # Restored method bindings and unwrapped _model proxy after success.
        self.assertEqual(ext.encode, orig_encode)
        self.assertEqual(ext._load_model, orig_load)
        self.assertIs(ext._model, ext.raw_model)

        # Also restored cleanly after exception.
        ext2 = CustomExternalEncoder()
        orig_encode2 = ext2.encode
        orig_load2 = ext2._load_model
        with self.assertRaises(RuntimeError):
            measure_global_latency(
                mode='recorded',
                capture_data=capture,
                warm_requests=0,
                encoder=ext2,
                app_factory=lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('boom')),
            )
        self.assertEqual(ext2.encode, orig_encode2)
        self.assertEqual(ext2._load_model, orig_load2)
        self.assertIsNone(ext2._model)

    def test_import_failure_and_construction_failure_attributed_truthfully(self):
        capture = _build_valid_v2_capture()
        clock = _FakeClock(start=5.0)

        # 1. Dependency import failure (ImportError -> RuntimeError): construction never runs.
        with patch.dict(sys.modules, {'sentence_transformers': None}):
            import_fail = measure_global_latency(
                mode='recorded',
                capture_data=capture,
                warm_requests=1,
                clock=clock,
            )
        self.assertFalse(import_fail['diagnostic_success'])
        self.assertIsNone(import_fail['comparison'])
        req_imp = import_fail['requests'][0]
        self.assertEqual(req_imp['outcome'], 'heuristic_fallback')
        self.assertEqual(req_imp['model_load_attribution']['status'], 'partial_failure')
        self.assertIsNotNone(req_imp['model_load_attribution']['dependency_import_ms'])
        self.assertIsNone(req_imp['model_load_attribution']['model_construction_ms'])
        imp_spans = [s for s in req_imp['spans'] if s['stage'] == 'model_dependency_import']
        self.assertEqual(len(imp_spans), 1)
        self.assertEqual(imp_spans[0]['outcome'], 'error')
        self.assertEqual(imp_spans[0]['error_category'], 'runtime_error')
        self.assertEqual(req_imp['stages']['model_construction']['count'], 0)

        # 2. Construction failure (OSError): import succeeded, construction failed.
        counts = {'resolve_calls': 0, 'construct_calls': 0, 'encode_calls': 0, 'init_args': [], 'encode_kwargs': []}
        failing_st = _fake_sentence_transformers_module(
            counts, clock=clock, import_s=0.100, construct_s=0.050,
            fail_construct=OSError('missing local cache'),
        )
        with patch.dict(sys.modules, {'sentence_transformers': failing_st}):
            construct_fail = measure_global_latency(
                mode='recorded',
                capture_data=capture,
                warm_requests=1,
                clock=clock,
            )
        self.assertFalse(construct_fail['diagnostic_success'])
        self.assertIsNone(construct_fail['comparison'])
        req_con = construct_fail['requests'][0]
        self.assertEqual(req_con['outcome'], 'heuristic_fallback')
        self.assertEqual(req_con['model_load_attribution']['status'], 'partial_failure')
        self.assertAlmostEqual(req_con['model_load_attribution']['dependency_import_ms'], 100.0, places=3)
        self.assertAlmostEqual(req_con['model_load_attribution']['model_construction_ms'], 50.0, places=3)
        imp_s = [s for s in req_con['spans'] if s['stage'] == 'model_dependency_import'][0]
        con_s = [s for s in req_con['spans'] if s['stage'] == 'model_construction'][0]
        self.assertEqual(imp_s['outcome'], 'ok')
        self.assertEqual(con_s['outcome'], 'error')
        self.assertEqual(con_s['error_category'], 'os_error')

    def test_sys_modules_state_detected_without_importing_or_mutating(self):
        capture = _build_valid_v2_capture()
        counts = {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}

        # Patch only the harness's sys reference; never clear the process registry.
        clean_modules = {k: v for k, v in sys.modules.items() if k != 'sentence_transformers'}
        with patch('contribmatch.eval.measure_global_latency.sys',
                   types.SimpleNamespace(modules=clean_modules)):
            rep_absent = measure_global_latency(
                mode='recorded',
                capture_data=capture,
                warm_requests=0,
                model_factory=_fake_model_factory(counts),
            )
        self.assertFalse(rep_absent['runtime_metadata']['sentence_transformers_imported_before_benchmark'])
        self.assertEqual(rep_absent['runtime_metadata']['sentence_transformers_module_state_before_benchmark'], 'not_loaded')

        # Case 2: blocked None entry.
        with patch.dict(sys.modules, {'sentence_transformers': None}):
            rep_none = measure_global_latency(
                mode='recorded',
                capture_data=capture,
                warm_requests=0,
                model_factory=_fake_model_factory(counts),
            )
        self.assertFalse(rep_none['runtime_metadata']['sentence_transformers_imported_before_benchmark'])
        self.assertEqual(rep_none['runtime_metadata']['sentence_transformers_module_state_before_benchmark'], 'blocked_none_entry')

    def test_impossible_substage_containment_marks_accounting_invalid(self):
        scope = _RequestScope(0, 10.0)
        scope.endpoint_span_id = 1
        scope.spans = [
            {'span_id': 1, 'parent_span_id': None, 'stage': 'endpoint', 'start': 10.0, 'end': 11.0,
             'outcome': 'ok', 'error_category': None, 'meta': {}},
            {'span_id': 2, 'parent_span_id': 1, 'stage': 'model_load', 'start': 10.1, 'end': 10.5,
             'outcome': 'ok', 'error_category': None, 'meta': {}},
            {'span_id': 3, 'parent_span_id': 2, 'stage': 'model_construction', 'start': 10.2, 'end': 10.7,
             'outcome': 'ok', 'error_category': None, 'meta': {}},
        ]
        summary = _summarize_request_spans(scope)
        self.assertFalse(summary['accounting_valid'])

    def test_successful_load_requires_both_substages_and_sequential_timing(self):
        def span(number, parent, stage, start, end):
            return {'span_id': number, 'parent_span_id': parent, 'stage': stage,
                    'start': start, 'end': end, 'outcome': 'ok',
                    'error_category': None, 'meta': {}}

        base = [span(1, None, 'endpoint', 10.0, 11.0),
                span(2, 1, 'encoder_encode', 10.0, 11.0),
                span(3, 2, 'model_load', 10.1, 10.8)]
        variants = [[], [span(4, 3, 'model_dependency_import', 10.1, 10.3)],
                    [span(4, 3, 'model_dependency_import', 10.1, 10.5),
                     span(5, 3, 'model_construction', 10.4, 10.7)]]
        for children in variants:
            with self.subTest(children=children):
                scope = _RequestScope(0, 10.0)
                scope.endpoint_span_id = 1
                scope.spans = base + children
                self.assertFalse(_summarize_request_spans(scope)['accounting_valid'])

    def test_inference_outside_encode_fails_accounting(self):
        scope = _RequestScope(0, 10.0)
        scope.endpoint_span_id = 1
        scope.spans = [
            {'span_id': 1, 'parent_span_id': None, 'stage': 'endpoint',
             'start': 10.0, 'end': 11.0, 'outcome': 'ok', 'error_category': None, 'meta': {}},
            {'span_id': 2, 'parent_span_id': 1, 'stage': 'model_inference',
             'start': 10.1, 'end': 10.2, 'outcome': 'ok', 'error_category': None, 'meta': {}},
        ]
        self.assertFalse(_summarize_request_spans(scope)['accounting_valid'])

    def test_cache_expiry_triggers_real_reload_instead_of_false_cache_hit(self):
        cache_clock = _FakeClock(start=0.0)
        counts = {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}
        capture = _build_valid_v2_capture()

        def expire_candidate_cache(req_index, app):
            app.state.candidate_cache.clock = cache_clock
            if req_index == 0:
                # Force existing entries past TTL (90s) by shifting stored expiry timestamps.
                for key, (_, value) in list(app.state.candidate_cache.entries.items()):
                    app.state.candidate_cache.entries[key] = (cache_clock() - 1.0, value)

        report = measure_global_latency(
            mode='recorded',
            capture_data=capture,
            warm_requests=1,
            model_factory=_fake_model_factory(counts),
            after_request=expire_candidate_cache,
        )

        self.assertEqual(report['status'], 'complete')
        req0, req1 = report['requests']
        self.assertEqual(req0['cache_activity']['candidate_cache']['loader_runs'], 2)
        self.assertEqual(req1['cache_activity']['candidate_cache']['loader_runs'], 2)
        self.assertEqual(req1['cache_activity']['candidate_cache']['resolutions'], {'loader_ran': 2})

    def test_recorded_mode_blocks_outbound_http_and_labels_health_stub(self):
        capture = _build_valid_v2_capture()
        counts = {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}

        report = measure_global_latency(
            mode='recorded',
            capture_data=capture,
            capture_file_sha256='a' * 64,
            warm_requests=1,
            model_factory=_fake_model_factory(counts),
        )

        self.assertEqual(report['status'], 'complete')
        self.assertEqual(report['recorded_input']['capture_id'], capture['capture_id'])
        self.assertEqual(report['recorded_input']['health_measurement_mode'], 'recorded_stub_not_remote_github')
        self.assertEqual(report['boundaries']['health_scope'], 'recorded_stub_not_remote_github')
        health_sources = report['requests'][0]['cache_activity']['repository_health_cache']['health_sources']
        self.assertEqual(health_sources, {'recorded_observation': 1, 'recorded_unavailable': 1})

    def test_recorded_mode_rejects_mismatched_query_without_falling_through_to_live_http(self):
        capture = _build_valid_v2_capture()
        counts = {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}
        with patch.object(recommend, 'discovery_terms', return_value=('Python', 'fastapi')):
            report = measure_global_latency(
                mode='recorded',
                capture_data=capture,
                warm_requests=1,
                model_factory=_fake_model_factory(counts),
            )

        self.assertFalse(report['diagnostic_success'])
        self.assertEqual(report['status'], 'failed')
        self.assertTrue(report['stopped_early'])
        self.assertEqual(report['requests_completed'], 1)
        self.assertEqual(report['requests'][0]['outcome'], 'error')
        self.assertEqual(report['requests'][0]['error_category'], 'recorded_input_mismatch')
        self.assertIsNone(report['comparison'])

    def test_behavioral_equivalence_and_wrapper_restoration_after_exception(self):
        fixed_now = datetime.datetime(2026, 2, 1, 12, 0, 0, tzinfo=datetime.timezone.utc)
        capture = _build_valid_v2_capture()

        orig_public = recommend.public_candidates
        orig_rank = recommend.rank_public
        orig_health = recommend.apply_repository_health
        orig_div = recommend.diversify_top_repositories
        orig_observe = repository_health.observe
        orig_async_transport = httpx.AsyncHTTPTransport.handle_async_request
        orig_sync_transport = httpx.HTTPTransport.handle_request

        def run_endpoint_payload(instrumented: bool) -> dict:
            captured_payload = {}
            orig_rank_fn = recommend.rank_public

            def fixed_time_rank(profile_obj, items, enc, language, now=None, **kwargs):
                return orig_rank_fn(profile_obj, items, enc, language, now=fixed_now, **kwargs)

            async def stub_observe(repo, now):
                return _health_snapshot('alpha/pyproj') if repo.lower() == 'alpha/pyproj' else None

            if not instrumented:
                with tempfile.TemporaryDirectory() as directory:
                    settings = Settings(
                        database_path=Path(directory) / 'plain.db', _env_file=None,
                        agent_enabled=False, restricted_demo=False, hosted_mode=False,
                        cookie_secure=False, session_secret=None,
                    )
                    with patch.object(recommend, 'public_candidates', _mock_mixed_search()), \
                         patch.object(recommend, 'rank_public', fixed_time_rank), \
                         patch.object(repository_health, 'observe', stub_observe), \
                         TestClient(create_app(settings, encoder=Encoder())) as client:
                        prof = client.post('/api/v1/profiles', params={'global_only': 'true'}, json=PROFILE)
                        resp = client.get(f"/api/v1/recommend/{prof.json()['id']}/global")
                        return resp.json()

            orig_div_fn = recommend.diversify_top_repositories

            def capture_final(ranked):
                result = orig_div_fn(ranked)
                captured_payload['recommendations'] = copy.deepcopy(result)
                return result

            with patch.object(recommend, 'rank_public', fixed_time_rank), \
                 patch.object(recommend, 'diversify_top_repositories', capture_final):
                report = measure_global_latency(
                    mode='recorded',
                    capture_data=capture,
                    warm_requests=0,
                    encoder=Encoder(),
                )
            self.assertTrue(report['diagnostic_success'])
            return captured_payload

        plain = run_endpoint_payload(instrumented=False)
        inst = run_endpoint_payload(instrumented=True)
        self.assertEqual(plain['recommendations'], inst['recommendations'])

        # Force an error inside app_factory and confirm all patches are restored.
        def failing_app_factory(*args, **kwargs):
            raise RuntimeError('boom during app setup')

        with self.assertRaises(RuntimeError):
            measure_global_latency(
                mode='recorded',
                capture_data=capture,
                warm_requests=0,
                app_factory=failing_app_factory,
            )

        self.assertIs(recommend.public_candidates, orig_public)
        self.assertIs(recommend.rank_public, orig_rank)
        self.assertIs(recommend.apply_repository_health, orig_health)
        self.assertIs(recommend.diversify_top_repositories, orig_div)
        self.assertIs(repository_health.observe, orig_observe)
        self.assertIs(httpx.AsyncHTTPTransport.handle_async_request, orig_async_transport)
        self.assertIs(httpx.HTTPTransport.handle_request, orig_sync_transport)

    def test_partial_discovery_heuristic_fallback_503_and_health_unavailable_paths(self):
        # 1. Partial discovery stops early with no fake warm-success summary.
        async def partial_search(topic, page, language, *_args, per_page, cooldown):
            if language == 'Rust':
                return {'results': [], 'incomplete': True, 'has_more': False}
            return await _mock_mixed_search()(topic, page, language, per_page=per_page, cooldown=cooldown)

        counts = {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}
        partial = measure_global_latency(
            mode='live',
            warm_requests=2,
            model_factory=_fake_model_factory(counts),
            search=partial_search,
            health_observe=lambda repo, now: asyncio.sleep(0, result=None),
        )
        self.assertFalse(partial['diagnostic_success'])
        self.assertEqual(partial['status'], 'incomplete')
        self.assertEqual(partial['requests_completed'], 1)
        self.assertEqual(partial['requests'][0]['outcome'], 'partial_discovery')
        self.assertIsNone(partial['comparison'])

        # 2. Model load failure triggers heuristic fallback -> stops early, not semantic success.
        counts_fail = {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}
        fallback = measure_global_latency(
            mode='live',
            warm_requests=2,
            model_factory=_fake_model_factory(counts_fail, fail_load=OSError('missing local weights')),
            search=_mock_mixed_search(),
            health_observe=lambda repo, now: asyncio.sleep(0, result=None),
        )
        self.assertFalse(fallback['diagnostic_success'])
        self.assertEqual(fallback['requests_completed'], 1)
        self.assertEqual(fallback['requests'][0]['outcome'], 'heuristic_fallback')
        self.assertEqual(fallback['requests'][0]['ranking_mode'], 'heuristic')
        self.assertIsNone(fallback['comparison'])

        # 3. 503 error stops early and records http_503.
        async def failing_503(*args, **kwargs):
            raise HTTPException(503, 'GitHub rate limit reached')

        err503 = measure_global_latency(
            mode='live',
            warm_requests=2,
            model_factory=_fake_model_factory({'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}),
            search=failing_503,
        )
        self.assertFalse(err503['diagnostic_success'])
        self.assertEqual(err503['status'], 'failed')
        self.assertEqual(err503['requests'][0]['outcome'], 'http_error')
        self.assertEqual(err503['requests'][0]['error_category'], 'http_503')

        # 4. Health timeout stays distinguishable in health_loader spans without faking health data.
        async def timing_out_health(repo, now):
            raise TimeoutError('health timed out')

        health_unavail = measure_global_latency(
            mode='live',
            warm_requests=0,
            model_factory=_fake_model_factory({'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}),
            search=_mock_mixed_search(),
            health_observe=timing_out_health,
        )
        self.assertTrue(health_unavail['diagnostic_success'])
        health_spans = [s for s in health_unavail['requests'][0]['spans'] if s['stage'] == 'health_loader']
        self.assertEqual(len(health_spans), 2)
        self.assertTrue(all(s['outcome'] == 'error' and s['error_category'] == 'timeout' for s in health_spans))

    def test_cli_validation_rejects_bad_inputs_and_paths_before_costly_work(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture = _build_valid_v2_capture()
            cap_path = root / 'capture.json'
            cap_path.write_text(json.dumps(capture), encoding='utf-8')
            existing = root / 'existing.json'
            existing.write_text('keep-me', encoding='utf-8')
            bad_json = root / 'bad.json'
            bad_json.write_text('{not-json', encoding='utf-8')
            tampered = copy.deepcopy(capture)
            tampered['capture_id'] = 'f' * 64
            tampered_path = root / 'tampered.json'
            tampered_path.write_text(json.dumps(tampered), encoding='utf-8')

            with patch('contribmatch.eval.measure_global_latency.measure_global_latency') as mock_run:
                # No arguments must never initiate live calls.
                with self.assertRaises(SystemExit) as ctx:
                    latency_main([])
                self.assertNotEqual(ctx.exception.code, 0)

                # Both --capture and --live rejected.
                with self.assertRaises(SystemExit) as ctx:
                    latency_main(['--capture', str(cap_path), '--live', '--output', str(root / 'out1.json')])
                self.assertNotEqual(ctx.exception.code, 0)

                # Invalid warm-requests values rejected.
                for bad_warm in ('-1', '3', 'abc'):
                    with self.assertRaises(SystemExit) as ctx:
                        latency_main([
                            '--capture', str(cap_path),
                            '--output', str(root / 'out2.json'),
                            '--warm-requests', bad_warm,
                        ])
                    self.assertNotEqual(ctx.exception.code, 0)

                # Missing parent directory, existing output, input alias, missing/malformed/unbound capture.
                invalid_cases = [
                    ['--capture', str(cap_path), '--output', str(root / 'no_such_dir' / 'out.json')],
                    ['--capture', str(cap_path), '--output', str(existing)],
                    ['--capture', str(cap_path), '--output', str(cap_path)],
                    ['--capture', str(root / 'missing.json'), '--output', str(root / 'out3.json')],
                    ['--capture', str(bad_json), '--output', str(root / 'out4.json')],
                    ['--capture', str(tampered_path), '--output', str(root / 'out5.json')],
                ]
                for argv in invalid_cases:
                    with self.assertRaises(SystemExit) as ctx:
                        latency_main(argv)
                    self.assertNotEqual(ctx.exception.code, 0)

                # Symlink / dangling symlink refused when OS supports symlinks.
                dangling = root / 'dangling.json'
                try:
                    os.symlink(root / 'does_not_exist.json', dangling)
                except OSError:
                    dangling = None
                if dangling is not None:
                    with self.assertRaises(SystemExit) as ctx:
                        latency_main(['--capture', str(cap_path), '--output', str(dangling)])
                    self.assertNotEqual(ctx.exception.code, 0)

                mock_run.assert_not_called()
            self.assertEqual(existing.read_text(encoding='utf-8'), 'keep-me')

    def test_cli_writes_failure_diagnostic_and_exits_nonzero_with_no_leaked_sensitive_fields(self):
        capture = _build_valid_v2_capture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cap_path = root / 'capture.json'
            cap_path.write_text(json.dumps(capture), encoding='utf-8')
            out_path = root / 'failed-report.json'

            def failing_measure(**kwargs):
                return measure_global_latency(
                    mode='live',
                    warm_requests=1,
                    model_factory=_fake_model_factory(
                        {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []},
                        fail_load=OSError('secret/local/path/model.bin'),
                    ),
                    search=_mock_mixed_search(),
                    health_observe=lambda repo, now: asyncio.sleep(0, result=None),
                )

            with patch('contribmatch.eval.measure_global_latency.measure_global_latency', side_effect=failing_measure):
                code = latency_main(['--capture', str(cap_path), '--output', str(out_path), '--warm-requests', '1'])

            self.assertEqual(code, 1)
            self.assertTrue(out_path.is_file())
            raw_text = out_path.read_text(encoding='utf-8')
            loaded = json.loads(raw_text)
            self.assertFalse(loaded['diagnostic_success'])
            # No private paths, issue text, repo names, or exception strings leaked.
            self.assertNotIn('secret/local/path', raw_text)
            self.assertNotIn('Reproducible Python pytest issue', raw_text)
            self.assertNotIn('alpha/pyproj', raw_text)
            self.assertNotIn('profile_id', raw_text)


class LocalReviewRegressionTests(unittest.TestCase):
    def test_invalid_accounting_stops_run_and_suppresses_comparison(self):
        from contribmatch.eval import measure_global_latency as module

        original = module._summarize_request_spans

        def invalid_summary(scope):
            result = original(scope)
            result['accounting_valid'] = False
            return result

        with patch.object(module, '_summarize_request_spans', side_effect=invalid_summary):
            report = measure_global_latency(
                mode='recorded', capture_data=_build_valid_v2_capture(),
                model_factory=_fake_model_factory(
                    {'load_calls': 0, 'encode_calls': 0, 'encode_kwargs': []}),
            )
        self.assertFalse(report['diagnostic_success'])
        self.assertEqual(report['requests_completed'], 1)
        self.assertEqual(report['stop_reason'], 'invalid_timing_accounting')
        self.assertIsNone(report['comparison'])

    def test_cli_setup_failure_is_safe_and_nonzero(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'failure.json'
            with patch('contribmatch.eval.measure_global_latency.measure_global_latency',
                       side_effect=OSError('secret/path/token')):
                code = latency_main(['--live', '--output', str(output)])
            self.assertEqual(code, 1)
            content = output.read_text(encoding='utf-8')
            self.assertNotIn('secret/path/token', content)
            report = json.loads(content)
            self.assertFalse(report['diagnostic_success'])
            self.assertEqual(report['stop_reason'], 'harness_failure')


if __name__ == '__main__':
    unittest.main()
