"""Bounded first-use versus same-app repeat latency measurement for global recommendations."""

import argparse
import asyncio
import copy
import hashlib
import inspect
import json
import math
import os
import platform
import sys
import threading
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from contribmatch.api import recommend
from contribmatch.config import Settings
from contribmatch.eval.replay_global import diagnose_capture
from contribmatch.main import create_app
from contribmatch.services import repository_health
from contribmatch.services.embeddings import EmbeddingService
from contribmatch.services.github_cache import GitHubCacheUnavailable
from contribmatch.services.github_client import GitHubError, GitHubRateLimitError


REPORT_KIND = 'global_latency_measurement'
REPORT_SCHEMA_VERSION = 1
PROFILE = {'manual_skills': 'Python Rust pytest', 'experience_level': 'beginner'}
DEFAULT_WARM_REQUESTS = 2
MIN_WARM_REQUESTS = 0
MAX_WARM_REQUESTS = 2
STAGE_ORDER = (
    'candidate_cache_get',
    'discovery_loader',
    'rank_public',
    'encoder_encode',
    'model_load',
    'model_dependency_import',
    'model_construction',
    'model_inference',
    'repository_health',
    'health_cache_get',
    'health_loader',
    'diversity',
)
LIMITATION_NOTE = (
    'Bounded in-process TestClient measurement only (not internet, browser, or ASGI-server latency). '
    'Excludes Python interpreter startup and module imports prior to harness invocation. '
    'first_use reflects a fresh in-process model object and empty process-local caches, not a cold OS page cache. '
    'model_dependency_import includes transitive imports plus attribute resolution; model_construction includes all '
    'work inside the SentenceTransformer constructor, not solely file I/O. '
    'Up to 3 serial requests cannot support p95/p99, SLA, statistical significance, or relevance/usefulness claims. '
    'First-use vs. repeat differences may combine model loading and cache effects; do not subtract live timings '
    'across changing GitHub pools to claim causal speedup.'
)

_CURRENT_SPAN_ID: ContextVar[int | None] = ContextVar('_measure_global_latency_span_id', default=None)
_CURRENT_REQUEST_CTX: ContextVar[object | None] = ContextVar('_measure_global_latency_request_ctx', default=None)


class RecordedInputMismatchError(ValueError):
    """Raised when a recorded-mode request asks for query arguments absent from the capture."""


class NetworkBlockedError(RuntimeError):
    """Raised when recorded mode blocks an attempted outbound HTTP request."""


def _round_ms(seconds: float) -> float:
    return round(seconds * 1000.0, 3)


def _sentence_transformers_module_state() -> tuple[bool, str]:
    """Inspect sys.modules for sentence_transformers without importing or mutating it."""
    if 'sentence_transformers' not in sys.modules:
        return False, 'not_loaded'
    if sys.modules.get('sentence_transformers') is None:
        return False, 'blocked_none_entry'
    return True, 'preloaded'


def _error_category(exc: BaseException) -> str:
    if isinstance(exc, asyncio.CancelledError):
        return 'cancelled'
    if isinstance(exc, TimeoutError):
        return 'timeout'
    if isinstance(exc, HTTPException):
        return f'http_{exc.status_code}'
    if isinstance(exc, NetworkBlockedError):
        return 'network_blocked'
    if isinstance(exc, RecordedInputMismatchError):
        return 'recorded_input_mismatch'
    if isinstance(exc, GitHubCacheUnavailable):
        return 'github_cache_unavailable'
    if isinstance(exc, GitHubRateLimitError):
        return 'github_rate_limit'
    if isinstance(exc, GitHubError):
        return 'github_error'
    if isinstance(exc, ImportError):
        return 'import_error'
    if isinstance(exc, OSError):
        return 'os_error'
    if isinstance(exc, ValueError):
        return 'value_error'
    if isinstance(exc, RuntimeError):
        return 'runtime_error'
    return 'unexpected_error'


def _interval_union_seconds(intervals: list[tuple[float, float]]) -> tuple[float, bool]:
    """Return (union_duration_seconds, overlapped) for half-open [start, end] intervals."""
    if not intervals:
        return 0.0, False
    ordered = sorted(intervals, key=lambda pair: (pair[0], pair[1]))
    cur_start, cur_end = ordered[0]
    total = 0.0
    overlapped = False
    for start, end in ordered[1:]:
        if start < cur_end:
            overlapped = True
            if end > cur_end:
                cur_end = end
        else:
            total += cur_end - cur_start
            cur_start, cur_end = start, end
    total += cur_end - cur_start
    return total, overlapped


class _RequestScope:
    def __init__(
        self,
        request_index: int,
        start_time: float,
        *,
        substage_attribution_available: bool = True,
        substage_attribution_reason: str | None = None,
    ):
        self.request_index = request_index
        self.start_time = start_time
        self.substage_attribution_available = substage_attribution_available
        self.substage_attribution_reason = substage_attribution_reason
        self.endpoint_span_id: int | None = None
        self.spans: list[dict] = []


class _TimingRecorder:
    def __init__(self, clock=time.perf_counter):
        self._clock = clock
        self._lock = threading.Lock()
        self._next_span_id = 1
        self._active_request: _RequestScope | None = None

    def now(self) -> float:
        value = float(self._clock())
        if not math.isfinite(value):
            raise ValueError('Monotonic clock returned a nonfinite value')
        return value

    def begin_request(
        self,
        request_index: int,
        *,
        substage_attribution_available: bool = True,
        substage_attribution_reason: str | None = None,
    ) -> _RequestScope:
        scope = _RequestScope(
            request_index,
            self.now(),
            substage_attribution_available=substage_attribution_available,
            substage_attribution_reason=substage_attribution_reason,
        )
        with self._lock:
            self._active_request = scope
        return scope

    def end_request(self, scope: _RequestScope) -> None:
        with self._lock:
            if self._active_request is scope:
                self._active_request = None

    @contextmanager
    def span(self, stage: str, *, meta: dict | None = None, is_endpoint: bool = False):
        scope = _CURRENT_REQUEST_CTX.get()
        parent_id = _CURRENT_SPAN_ID.get()
        with self._lock:
            if scope is None:
                scope = self._active_request
            if scope is None:
                span_id = None
            else:
                span_id = self._next_span_id
                self._next_span_id += 1
                if is_endpoint:
                    parent_id = None
                    scope.endpoint_span_id = span_id
                elif parent_id is None:
                    parent_id = scope.endpoint_span_id

        if scope is None or span_id is None:
            yield None
            return

        start = self.now()
        token_span = _CURRENT_SPAN_ID.set(span_id)
        token_req = _CURRENT_REQUEST_CTX.set(scope)
        outcome = 'ok'
        err_cat = None
        try:
            yield span_id
        except BaseException as exc:
            outcome = 'error'
            err_cat = _error_category(exc)
            raise
        finally:
            end = self.now()
            _CURRENT_SPAN_ID.reset(token_span)
            _CURRENT_REQUEST_CTX.reset(token_req)
            record = {
                'span_id': span_id,
                'parent_span_id': parent_id,
                'stage': stage,
                'start': start,
                'end': end,
                'outcome': outcome,
                'error_category': err_cat,
                'meta': dict(meta) if meta else {},
            }
            with self._lock:
                scope.spans.append(record)


class _TimedModelProxy:
    """Thin proxy preserving exact model.encode arguments and return values."""

    def __init__(self, model, recorder: _TimingRecorder):
        self._model = model
        self._recorder = recorder

    def encode(self, *args, **kwargs):
        with self._recorder.span('model_inference'):
            return self._model.encode(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._model, name)


class _InstrumentedEmbeddingService(EmbeddingService):
    """Evaluation-only subclass separating lazy dependency import, construction, and inference."""

    def __init__(self, recorder: _TimingRecorder, *, model_factory=None):
        super().__init__()
        self._recorder = recorder
        self._model_factory = model_factory

    @property
    def substage_attribution_available(self) -> bool:
        return self._model_factory is None

    @property
    def substage_attribution_reason(self) -> str | None:
        if self._model_factory is not None:
            return 'opaque_model_factory'
        return None

    def _resolve_model_class(self):
        with self._recorder.span('model_dependency_import'):
            return super()._resolve_model_class()

    def _construct_model(self, model_class):
        with self._recorder.span('model_construction'):
            return super()._construct_model(model_class)

    def _load_model(self):
        with self._recorder.span('model_load'):
            raw_model = self._model_factory() if self._model_factory is not None else super()._load_model()
        return _TimedModelProxy(raw_model, self._recorder)

    def encode(self, texts):
        with self._recorder.span('encoder_encode'):
            return super().encode(texts)


def _model_loaded_state(encoder) -> bool | None:
    if hasattr(encoder, '_model'):
        return getattr(encoder, '_model') is not None
    return None


def _instrument_external_encoder(stack: ExitStack, encoder, recorder: _TimingRecorder) -> tuple[bool, str | None]:
    if isinstance(encoder, _InstrumentedEmbeddingService):
        return encoder.substage_attribution_available, encoder.substage_attribution_reason
    orig_encode = encoder.encode

    def timed_encode(texts):
        with recorder.span('encoder_encode'):
            return orig_encode(texts)

    stack.enter_context(patch.object(encoder, 'encode', timed_encode))

    if hasattr(encoder, '_load_model') and callable(getattr(encoder, '_load_model')):
        orig_load = encoder._load_model

        def timed_load():
            with recorder.span('model_load'):
                raw_model = orig_load()
            return _TimedModelProxy(raw_model, recorder)

        stack.enter_context(patch.object(encoder, '_load_model', timed_load))

        def restore_model_proxy():
            current = getattr(encoder, '_model', None)
            if isinstance(current, _TimedModelProxy):
                encoder._model = current._model

        stack.callback(restore_model_proxy)

    return False, 'external_encoder'


def _wrap_cache_get(cache, stage_name: str, recorder: _TimingRecorder):
    orig_get = cache.get

    async def timed_get(key, load, *, cache_if):
        loader_ran = False
        if getattr(cache, '_closed', False):
            pre_state = 'cache_closed'
        else:
            entry = cache.entries.get(key)
            if entry is not None and cache.clock() < entry[0]:
                pre_state = 'cached_value_reused'
            elif key in cache.pending:
                pre_state = 'shared_inflight_load'
            else:
                pre_state = 'loader_expected'

        async def tracked_load():
            nonlocal loader_ran
            loader_ran = True
            return await load()

        meta = {'cache_resolution': 'unknown'}
        with recorder.span(stage_name, meta=meta):
            try:
                result = await orig_get(key, tracked_load, cache_if=cache_if)
            except BaseException:
                if loader_ran:
                    meta['cache_resolution'] = 'loader_ran'
                elif pre_state in ('cache_closed', 'shared_inflight_load'):
                    meta['cache_resolution'] = pre_state
                else:
                    meta['cache_resolution'] = 'error_before_loader'
                raise
            if loader_ran:
                meta['cache_resolution'] = 'loader_ran'
            elif pre_state in ('cached_value_reused', 'shared_inflight_load'):
                meta['cache_resolution'] = pre_state
            else:
                meta['cache_resolution'] = 'served_without_loader'
            return result

    return timed_get


def _validate_recorded_capture(capture_data: dict) -> tuple[str, dict, dict]:
    """Validate a v2 capture and extract recorded query pages and health snapshots."""
    if not isinstance(capture_data, dict):
        raise ValueError('Recorded capture must be a JSON object.')
    diagnostic = diagnose_capture(capture_data, replay=None)
    capture_id = diagnostic['capture_id']

    profile = capture_data.get('profile')
    if (not isinstance(profile, dict)
            or profile.get('manual_skills') != PROFILE['manual_skills']
            or profile.get('experience_level') != PROFILE['experience_level']):
        raise ValueError('Recorded capture profile does not match the synthetic Python Rust pytest beginner profile.')

    queries = capture_data.get('queries')
    if not isinstance(queries, list) or len(queries) != 2:
        raise ValueError('Recorded capture must contain exactly two discovery queries (Python and Rust).')
    if [query.get('language') for query in queries] != ['Python', 'Rust']:
        raise ValueError('Recorded capture queries must be ordered Python then Rust.')

    query_pages = {}
    for index, query in enumerate(queries):
        topic = query.get('topic')
        page = query.get('page')
        language = query.get('language')
        per_page = query.get('per_page')
        incomplete = query.get('incomplete')
        has_more = query.get('has_more')
        results = query.get('results')
        if (not isinstance(topic, str) or type(page) is not int or page < 1
                or not isinstance(language, str) or type(per_page) is not int or per_page < 1
                or type(incomplete) is not bool or type(has_more) is not bool
                or not isinstance(results, list)):
            raise ValueError(f'Recorded capture queries[{index}] is missing required page fields.')
        key = (topic, page, language, per_page)
        if key in query_pages:
            raise ValueError('Recorded capture contains duplicate query keys.')
        query_pages[key] = {
            'results': results,
            'incomplete': incomplete,
            'has_more': has_more,
        }

    health_by_repo = {}
    for row in capture_data['endpoint']['recommendations']:
        repo = row.get('repo')
        health = row.get('repository_health')
        if isinstance(repo, str) and repo.strip() and isinstance(health, dict):
            canonical = repo.lower()
            if canonical not in health_by_repo:
                health_by_repo[canonical] = health

    return capture_id, query_pages, health_by_repo


def _install_transport_deny_guard(stack: ExitStack) -> None:
    async def deny_async(self, request):
        raise NetworkBlockedError('Outbound async HTTP is blocked in recorded latency mode')

    def deny_sync(self, request):
        raise NetworkBlockedError('Outbound sync HTTP is blocked in recorded latency mode')

    stack.enter_context(patch.object(httpx.AsyncHTTPTransport, 'handle_async_request', deny_async))
    stack.enter_context(patch.object(httpx.HTTPTransport, 'handle_request', deny_sync))


def _summarize_model_load_attribution(
    *,
    supported: bool,
    unavailable_reason: str | None,
    raw_spans: list[dict],
    children_by_parent: dict[int | None, list[dict]],
    stages: dict,
) -> dict:
    load_stage = stages['model_load']
    if not supported:
        return {
            'status': 'unavailable',
            'unavailable_reason': unavailable_reason,
            'model_load_ms': load_stage['wall_union_ms'],
            'dependency_import_ms': None,
            'model_construction_ms': None,
            'load_overhead_ms': None,
            'reconciled_children_union_ms': None,
        }

    load_spans = [item for item in raw_spans if item['stage'] == 'model_load']
    if not load_spans:
        return {
            'status': 'not_loaded_this_request',
            'unavailable_reason': None,
            'model_load_ms': 0.0,
            'dependency_import_ms': 0.0,
            'model_construction_ms': 0.0,
            'load_overhead_ms': 0.0,
            'reconciled_children_union_ms': 0.0,
        }

    import_stage = stages['model_dependency_import']
    construction_stage = stages['model_construction']
    load_children = [
        child
        for load_span in load_spans
        for child in children_by_parent.get(load_span['span_id'], [])
    ]
    children_union_s, _ = _interval_union_seconds([(c['start'], c['end']) for c in load_children])
    load_wall_s, _ = _interval_union_seconds([(s['start'], s['end']) for s in load_spans])
    overhead_s = load_wall_s - children_union_s

    import_spans = [item for item in raw_spans if item['stage'] == 'model_dependency_import']
    construction_spans = [item for item in raw_spans if item['stage'] == 'model_construction']
    all_ok = (
        all(item['outcome'] == 'ok' for item in load_spans)
        and bool(import_spans)
        and bool(construction_spans)
        and all(item['outcome'] == 'ok' for item in import_spans)
        and all(item['outcome'] == 'ok' for item in construction_spans)
    )
    status = 'measured' if all_ok else 'partial_failure'

    return {
        'status': status,
        'unavailable_reason': None,
        'model_load_ms': load_stage['wall_union_ms'],
        'dependency_import_ms': import_stage['wall_union_ms'] if import_spans else None,
        'model_construction_ms': construction_stage['wall_union_ms'] if construction_spans else None,
        'load_overhead_ms': _round_ms(overhead_s),
        'reconciled_children_union_ms': _round_ms(children_union_s),
    }


def _summarize_request_spans(scope: _RequestScope) -> dict:
    raw_spans = sorted(scope.spans, key=lambda item: (item['start'], item['span_id']))
    by_id = {item['span_id']: item for item in raw_spans}
    children_by_parent: dict[int | None, list[dict]] = {}
    for item in raw_spans:
        children_by_parent.setdefault(item['parent_span_id'], []).append(item)

    endpoint_span = by_id.get(scope.endpoint_span_id) if scope.endpoint_span_id is not None else None
    ep_start = endpoint_span['start'] if endpoint_span is not None else scope.start_time
    ep_end = endpoint_span['end'] if endpoint_span is not None else ep_start
    ep_total_s = ep_end - ep_start

    accounting_valid = ep_total_s >= 0.0
    formatted_spans = []
    exclusive_by_id: dict[int, float] = {}
    for item in raw_spans:
        dur_s = item['end'] - item['start']
        direct_children = children_by_parent.get(item['span_id'], [])
        child_intervals = [(child['start'], child['end']) for child in direct_children]
        child_union_s, _ = _interval_union_seconds(child_intervals)
        exclusive_s = dur_s - child_union_s
        if dur_s < -1e-12 or exclusive_s < -1e-12:
            accounting_valid = False
        for child in direct_children:
            if child['start'] < item['start'] - 1e-12 or child['end'] > item['end'] + 1e-12:
                accounting_valid = False
        parent = by_id.get(item['parent_span_id'])
        if item['stage'] in ('model_dependency_import', 'model_construction'):
            if parent is None or parent['stage'] != 'model_load':
                accounting_valid = False
        if item['stage'] == 'model_inference' and (parent is None or parent['stage'] != 'encoder_encode'):
            accounting_valid = False
        exclusive_by_id[item['span_id']] = exclusive_s

        entry = {
            'span_id': item['span_id'],
            'parent_span_id': item['parent_span_id'],
            'stage': item['stage'],
            'start_offset_ms': _round_ms(item['start'] - ep_start),
            'duration_ms': _round_ms(dur_s),
            'inclusive_ms': _round_ms(dur_s),
            'exclusive_ms': _round_ms(exclusive_s),
            'outcome': item['outcome'],
            'error_category': item['error_category'],
        }
        if 'cache_resolution' in item['meta']:
            entry['cache_resolution'] = item['meta']['cache_resolution']
        if 'health_source' in item['meta']:
            entry['health_source'] = item['meta']['health_source']
        formatted_spans.append(entry)

    top_level_children = children_by_parent.get(scope.endpoint_span_id, [])
    top_level_intervals = [(child['start'], child['end']) for child in top_level_children]
    contained_union_s, _ = _interval_union_seconds(top_level_intervals)
    unattributed_s = ep_total_s - contained_union_s
    if unattributed_s < -1e-12:
        accounting_valid = False

    stages = {}
    for stage in STAGE_ORDER:
        stage_spans = [item for item in raw_spans if item['stage'] == stage]
        intervals = [(item['start'], item['end']) for item in stage_spans]
        union_s, overlapped = _interval_union_seconds(intervals)
        sum_inc_s = sum(item['end'] - item['start'] for item in stage_spans)
        sum_exc_s = sum(exclusive_by_id[item['span_id']] for item in stage_spans)
        stages[stage] = {
            'count': len(stage_spans),
            'wall_union_ms': _round_ms(union_s),
            'sum_inclusive_ms': _round_ms(sum_inc_s),
            'sum_exclusive_ms': _round_ms(sum_exc_s),
            'overlapped': overlapped,
        }

    if scope.substage_attribution_available:
        for load in (span for span in raw_spans if span['stage'] == 'model_load'):
            imports = [child for child in children_by_parent.get(load['span_id'], [])
                       if child['stage'] == 'model_dependency_import']
            constructions = [child for child in children_by_parent.get(load['span_id'], [])
                             if child['stage'] == 'model_construction']
            if load['outcome'] == 'ok':
                if (len(imports) != 1 or len(constructions) != 1
                        or imports[0]['outcome'] != 'ok' or constructions[0]['outcome'] != 'ok'):
                    accounting_valid = False
            if imports and constructions and imports[-1]['end'] > constructions[0]['start'] + 1e-12:
                accounting_valid = False

    load_attribution = _summarize_model_load_attribution(
        supported=getattr(scope, 'substage_attribution_available', True),
        unavailable_reason=getattr(scope, 'substage_attribution_reason', None),
        raw_spans=raw_spans,
        children_by_parent=children_by_parent,
        stages=stages,
    )

    cand_gets = [item for item in raw_spans if item['stage'] == 'candidate_cache_get']
    cand_loaders = [item for item in raw_spans if item['stage'] == 'discovery_loader']
    health_gets = [item for item in raw_spans if item['stage'] == 'health_cache_get']
    health_loaders = [item for item in raw_spans if item['stage'] == 'health_loader']

    cand_resolutions = dict(sorted(Counter(
        item['meta'].get('cache_resolution', 'unknown') for item in cand_gets
    ).items()))
    health_resolutions = dict(sorted(Counter(
        item['meta'].get('cache_resolution', 'unknown') for item in health_gets
    ).items()))
    health_sources = dict(sorted(Counter(
        item['meta'].get('health_source', 'unknown') for item in health_loaders
    ).items()))

    return {
        'endpoint_total_ms': _round_ms(ep_total_s),
        'contained_top_level_union_ms': _round_ms(contained_union_s),
        'unattributed_endpoint_ms': _round_ms(unattributed_s),
        'accounting_valid': accounting_valid,
        'encode_overhead_ms': stages['encoder_encode']['sum_exclusive_ms'],
        'rank_non_encode_ms': stages['rank_public']['sum_exclusive_ms'],
        'model_load_attribution': load_attribution,
        'stages': stages,
        'cache_activity': {
            'candidate_cache': {
                'get_calls': len(cand_gets),
                'loader_runs': len(cand_loaders),
                'loader_ran': bool(cand_loaders),
                'resolutions': cand_resolutions,
            },
            'repository_health_cache': {
                'get_calls': len(health_gets),
                'loader_runs': len(health_loaders),
                'loader_ran': bool(health_loaders),
                'resolutions': health_resolutions,
                'health_sources': health_sources,
            },
        },
        'spans': formatted_spans,
    }


def _build_comparison(
    requests_data: list[dict],
    status: str,
    *,
    substage_attribution_available: bool = True,
    substage_attribution_reason: str | None = None,
) -> tuple[dict | None, str | None]:
    if status != 'complete':
        return None, f'Benchmark did not complete semantically (status={status}).'
    if len(requests_data) < 2:
        return None, 'No repeat requests were configured (--warm-requests 0).'
    first = requests_data[0]
    repeats = requests_data[1:]
    first_attr = first['model_load_attribution']
    repeat_attrs = [item['model_load_attribution'] for item in repeats]
    return {
        'note': (
            'Raw first-use vs. same-app repeat values only. First-use vs. repeat differences may combine '
            'model loading and cache reuse; inspect stage timings before attributing causes. '
            'No p95/p99, SLA, statistical significance, or relevance conclusions are valid from <=3 requests.'
        ),
        'first_use_endpoint_ms': first['endpoint_total_ms'],
        'repeat_endpoint_ms': [item['endpoint_total_ms'] for item in repeats],
        'first_use_model_load_ms': first['stages']['model_load']['wall_union_ms'],
        'repeat_model_load_ms': [item['stages']['model_load']['wall_union_ms'] for item in repeats],
        'model_load_attribution_available': substage_attribution_available,
        'model_load_attribution_unavailable_reason': substage_attribution_reason,
        'first_use_model_dependency_import_ms': first_attr['dependency_import_ms'],
        'repeat_model_dependency_import_ms': (
            [attr['dependency_import_ms'] for attr in repeat_attrs] if substage_attribution_available else None
        ),
        'first_use_model_construction_ms': first_attr['model_construction_ms'],
        'repeat_model_construction_ms': (
            [attr['model_construction_ms'] for attr in repeat_attrs] if substage_attribution_available else None
        ),
        'first_use_model_load_overhead_ms': first_attr['load_overhead_ms'],
        'repeat_model_load_overhead_ms': (
            [attr['load_overhead_ms'] for attr in repeat_attrs] if substage_attribution_available else None
        ),
        'first_use_model_inference_ms': first['stages']['model_inference']['wall_union_ms'],
        'repeat_model_inference_ms': [item['stages']['model_inference']['wall_union_ms'] for item in repeats],
        'first_use_discovery_loader_runs': first['cache_activity']['candidate_cache']['loader_runs'],
        'repeat_discovery_loader_runs': [
            item['cache_activity']['candidate_cache']['loader_runs'] for item in repeats
        ],
        'first_use_health_loader_runs': first['cache_activity']['repository_health_cache']['loader_runs'],
        'repeat_health_loader_runs': [
            item['cache_activity']['repository_health_cache']['loader_runs'] for item in repeats
        ],
    }, None


def measure_global_latency(
    *,
    mode: str,
    capture_data: dict | None = None,
    capture_file_sha256: str | None = None,
    warm_requests: int = DEFAULT_WARM_REQUESTS,
    encoder=None,
    model_factory=None,
    clock=time.perf_counter,
    search=None,
    health_observe=None,
    app_factory=create_app,
    after_request=None,
) -> dict:
    """Measure first-use vs. same-app repeat latency for GET /api/v1/recommend/{id}/global."""
    if mode not in ('recorded', 'live'):
        raise ValueError("mode must be 'recorded' or 'live'.")
    if type(warm_requests) is not int or not (MIN_WARM_REQUESTS <= warm_requests <= MAX_WARM_REQUESTS):
        raise ValueError(f'warm_requests must be an integer between {MIN_WARM_REQUESTS} and {MAX_WARM_REQUESTS}.')
    if mode == 'recorded':
        if capture_data is None:
            raise ValueError('capture_data is required in recorded mode.')
        if search is not None or health_observe is not None:
            raise ValueError('Custom search/health_observe seams cannot override recorded capture inputs.')
        capture_id, recorded_query_pages, recorded_health_map = _validate_recorded_capture(capture_data)
    else:
        if capture_data is not None:
            raise ValueError('capture_data must be omitted in live mode.')
        capture_id = None
        recorded_query_pages = None
        recorded_health_map = None

    st_imported_before, st_module_state_before = _sentence_transformers_module_state()

    recorder = _TimingRecorder(clock=clock)
    active_encoder = (
        _InstrumentedEmbeddingService(recorder, model_factory=model_factory)
        if encoder is None
        else encoder
    )

    orig_public_candidates = recommend.public_candidates
    orig_rank_public = recommend.rank_public
    orig_apply_health = recommend.apply_repository_health
    orig_diversify = recommend.diversify_top_repositories
    orig_health_observe = repository_health.observe

    async def timed_public_candidates(topic, page, language, max_age_days, unassigned_only,
                                      good_first_issue_only, *, per_page=10, cooldown=None):
        with recorder.span('discovery_loader'):
            if mode == 'recorded':
                if max_age_days is not None or unassigned_only or good_first_issue_only:
                    raise RecordedInputMismatchError('Unexpected filter arguments for recorded capture replay.')
                key = (topic, page, language, per_page)
                if key not in recorded_query_pages:
                    raise RecordedInputMismatchError('Recorded capture has no matching query page.')
                return copy.deepcopy(recorded_query_pages[key])
            target = search if search is not None else orig_public_candidates
            return await target(
                topic, page, language, max_age_days, unassigned_only, good_first_issue_only,
                per_page=per_page, cooldown=cooldown,
            )

    def timed_rank_public(profile_obj, items, enc, language, now=None, *,
                          learning_target='', allow_heuristic_fallback=False):
        with recorder.span('rank_public'):
            return orig_rank_public(
                profile_obj, items, enc, language, now=now,
                learning_target=learning_target,
                allow_heuristic_fallback=allow_heuristic_fallback,
            )

    async def timed_apply_health(ranked, *, cache=None):
        with recorder.span('repository_health'):
            result = orig_apply_health(ranked, cache=cache)
            if inspect.isawaitable(result):
                return await result
            return result

    def timed_diversify(ranked):
        with recorder.span('diversity'):
            return orig_diversify(ranked)

    async def timed_health_observe(repo, now):
        meta = {'health_source': 'unknown'}
        with recorder.span('health_loader', meta=meta):
            try:
                if mode == 'recorded':
                    snapshot = recorded_health_map.get(repo.lower())
                    if snapshot is not None:
                        meta['health_source'] = 'recorded_observation'
                        return copy.deepcopy(snapshot)
                    meta['health_source'] = 'recorded_unavailable'
                    return None
                target = health_observe if health_observe is not None else orig_health_observe
                result = await target(repo, now)
                meta['health_source'] = 'live_github_observation' if result is not None else 'live_github_unavailable'
                return result
            except BaseException:
                meta['health_source'] = 'recorded_error' if mode == 'recorded' else 'live_github_error'
                raise

    requests_planned = 1 + warm_requests
    requests_data: list[dict] = []
    stopped_early = False
    stop_reason = None
    setup_summary = {
        'app_client_setup_ms': None,
        'profile_create_ms': None,
        'profile_create_status': None,
        'model_loaded_after_setup': None,
    }

    with TemporaryDirectory() as directory:
        settings = Settings(
            database_path=Path(directory) / 'latency.db',
            _env_file=None,
            agent_enabled=False,
            restricted_demo=False,
            hosted_mode=False,
            cookie_secure=False,
            session_secret=None,
        )
        with ExitStack() as stack:
            if mode == 'recorded':
                _install_transport_deny_guard(stack)
            substage_available, substage_reason = _instrument_external_encoder(stack, active_encoder, recorder)
            stack.enter_context(patch.object(recommend, 'public_candidates', timed_public_candidates))
            stack.enter_context(patch.object(recommend, 'rank_public', timed_rank_public))
            stack.enter_context(patch.object(recommend, 'apply_repository_health', timed_apply_health))
            stack.enter_context(patch.object(recommend, 'diversify_top_repositories', timed_diversify))
            stack.enter_context(patch.object(repository_health, 'observe', timed_health_observe))

            setup_started = recorder.now()
            app = app_factory(settings, encoder=active_encoder)
            client = stack.enter_context(TestClient(app))
            setup_summary['app_client_setup_ms'] = _round_ms(recorder.now() - setup_started)

            stack.enter_context(patch.object(
                app.state.candidate_cache, 'get',
                _wrap_cache_get(app.state.candidate_cache, 'candidate_cache_get', recorder),
            ))
            stack.enter_context(patch.object(
                app.state.repository_health_cache, 'get',
                _wrap_cache_get(app.state.repository_health_cache, 'health_cache_get', recorder),
            ))

            profile_started = recorder.now()
            profile_response = client.post('/api/v1/profiles', params={'global_only': 'true'}, json=PROFILE)
            setup_summary['profile_create_ms'] = _round_ms(recorder.now() - profile_started)
            setup_summary['profile_create_status'] = profile_response.status_code
            setup_summary['model_loaded_after_setup'] = _model_loaded_state(active_encoder)

            if profile_response.status_code != 200:
                stopped_early = True
                stop_reason = f'profile_create_http_{profile_response.status_code}'
            else:
                profile_id = profile_response.json()['id']
                for req_index in range(requests_planned):
                    phase = 'first_use' if req_index == 0 else 'repeat'
                    loaded_before = _model_loaded_state(active_encoder)
                    scope = recorder.begin_request(
                        req_index,
                        substage_attribution_available=substage_available,
                        substage_attribution_reason=substage_reason,
                    )
                    http_status = None
                    incomplete = None
                    ranking_mode = None
                    recommendation_count = None
                    discovery_query_count = None
                    outcome = None
                    err_cat = None

                    try:
                        with recorder.span('endpoint', is_endpoint=True):
                            response = client.get(f'/api/v1/recommend/{profile_id}/global')
                        http_status = response.status_code
                        if response.status_code != 200:
                            outcome = 'http_error'
                            err_cat = f'http_{response.status_code}'
                        else:
                            payload = response.json()
                            incomplete = payload.get('incomplete')
                            ranking_mode = payload.get('ranking_mode')
                            recs = payload.get('recommendations')
                            recommendation_count = len(recs) if isinstance(recs, list) else 0
                            queries = payload.get('discovery_queries')
                            discovery_query_count = len(queries) if isinstance(queries, list) else 0
                            if type(incomplete) is not bool or not isinstance(recs, list):
                                outcome = 'invalid_endpoint_payload'
                            elif incomplete:
                                outcome = 'partial_discovery'
                            elif ranking_mode == 'semantic':
                                outcome = 'semantic_success'
                            elif ranking_mode == 'heuristic':
                                outcome = 'heuristic_fallback'
                            else:
                                outcome = 'non_semantic_or_empty'
                    except Exception as exc:
                        outcome = 'error'
                        err_cat = _error_category(exc)
                    finally:
                        recorder.end_request(scope)

                    loaded_after = _model_loaded_state(active_encoder)
                    span_summary = _summarize_request_spans(scope)
                    if not span_summary['accounting_valid']:
                        outcome = 'invalid_timing_accounting'
                        err_cat = 'invalid_timing_accounting'
                    requests_data.append({
                        'request_index': req_index,
                        'phase': phase,
                        'outcome': outcome,
                        'error_category': err_cat,
                        'http_status': http_status,
                        'incomplete': incomplete,
                        'ranking_mode': ranking_mode,
                        'recommendation_count': recommendation_count,
                        'discovery_query_count': discovery_query_count,
                        'model_loaded_before': loaded_before,
                        'model_loaded_after': loaded_after,
                        **span_summary,
                    })

                    if outcome != 'semantic_success':
                        stopped_early = True
                        stop_reason = outcome
                        break
                    if after_request is not None and req_index + 1 < requests_planned:
                        after_request(req_index, app)

    if not stopped_early and len(requests_data) == requests_planned:
        status = 'complete'
        diagnostic_success = True
    elif not requests_data or (len(requests_data) == 1 and requests_data[0]['outcome'] in ('error', 'http_error')):
        status = 'failed'
        diagnostic_success = False
    else:
        status = 'incomplete'
        diagnostic_success = False

    comparison, comparison_unavailable_reason = _build_comparison(
        requests_data,
        status,
        substage_attribution_available=substage_available,
        substage_attribution_reason=substage_reason,
    )

    recorded_input = None
    if mode == 'recorded':
        recorded_input = {
            'capture_id': capture_id,
            'capture_file_sha256': capture_file_sha256,
            'health_measurement_mode': 'recorded_stub_not_remote_github',
            'health_note': (
                'Recorded mode replays captured repository_health snapshots (or None when absent) '
                'and does NOT measure remote GitHub health latency.'
            ),
        }

    return {
        'schema_version': REPORT_SCHEMA_VERSION,
        'kind': REPORT_KIND,
        'mode': mode,
        'status': status,
        'diagnostic_success': diagnostic_success,
        'stopped_early': stopped_early,
        'stop_reason': stop_reason,
        'warm_requests_requested': warm_requests,
        'requests_planned': requests_planned,
        'requests_completed': len(requests_data),
        'synthetic_profile': dict(PROFILE),
        'model_name': getattr(active_encoder, 'model_name', None),
        'recorded_input': recorded_input,
        'runtime_metadata': {
            'python_version': platform.python_version(),
            'clock': getattr(clock, '__name__', 'custom_clock'),
            'sentence_transformers_imported_before_benchmark': st_imported_before,
            'sentence_transformers_module_state_before_benchmark': st_module_state_before,
        },
        'model_load_attribution': {
            'supported': substage_available,
            'unavailable_reason': substage_reason,
            'sentence_transformers_imported_before_benchmark': st_imported_before,
            'sentence_transformers_module_state_before_benchmark': st_module_state_before,
        },
        'boundaries': {
            'measurement_transport': 'in_process_testclient',
            'excludes_interpreter_and_import_startup': True,
            'first_use_scope': 'fresh_model_object_and_empty_process_caches_not_cold_os_page_cache',
            'model_load_scope': 'lazy_dependency_import_plus_local_model_construction',
            'model_dependency_import_scope': (
                'lazy_import_statement_including_transitive_imports_and_attribute_resolution'
            ),
            'model_construction_scope': 'all_work_inside_SentenceTransformer_constructor_not_solely_file_io',
            'module_cache_context_note': (
                'Preexisting sys.modules presence for sentence_transformers is process context only, '
                'not proof that all transitive imports or construction caches were cold.'
            ),
            'unattributed_residual_scope': (
                'asgi_dispatch_middleware_profile_db_read_threadpool_or_lock_wait_and_response_serialization'
            ),
            'health_scope': (
                'recorded_stub_not_remote_github' if mode == 'recorded' else 'live_github_health_observations'
            ),
            'limitation_note': LIMITATION_NOTE,
        },
        'setup': setup_summary,
        'requests': requests_data,
        'comparison': comparison,
        'comparison_unavailable_reason': comparison_unavailable_reason,
    }


def _paths_alias(output_path: Path, input_paths: list[Path]) -> bool:
    resolved_output = output_path.resolve()
    for input_path in input_paths:
        if resolved_output == input_path.resolve():
            return True
        try:
            if output_path.exists() and input_path.exists() and os.path.samefile(output_path, input_path):
                return True
        except OSError:
            continue
    return False


def _parse_warm_requests(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f'--warm-requests must be an integer between {MIN_WARM_REQUESTS} and {MAX_WARM_REQUESTS}.'
        ) from None
    if not (MIN_WARM_REQUESTS <= value <= MAX_WARM_REQUESTS):
        raise argparse.ArgumentTypeError(
            f'--warm-requests must be an integer between {MIN_WARM_REQUESTS} and {MAX_WARM_REQUESTS}.'
        )
    return value


def _validate_output_path(output_path: Path, input_paths: list[Path]) -> None:
    if not output_path.parent.is_dir():
        raise ValueError('Output parent directory must exist.')
    if output_path.exists() or output_path.is_symlink():
        raise ValueError('Output path already exists or is a symlink. Use a new filename.')
    if _paths_alias(output_path, input_paths):
        raise ValueError('Output path must not alias any input file.')


def _write_report_exclusively(output_path: Path, report: dict) -> None:
    serialized = json.dumps(report, indent=2, allow_nan=False) + '\n'
    with output_path.open('x', encoding='utf-8') as handle:
        handle.write(serialized)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument(
        '--capture',
        type=Path,
        default=None,
        help='Recorded protocol v2 capture.json to replay offline with local CPU embeddings',
    )
    mode_group.add_argument(
        '--live',
        action='store_true',
        help='Explicitly opt in to live anonymous GitHub discovery and repository health calls',
    )
    parser.add_argument(
        '--output',
        type=Path,
        required=True,
        help='New UTF-8 JSON report path inside an existing directory (never overwrites)',
    )
    parser.add_argument(
        '--warm-requests',
        type=_parse_warm_requests,
        default=DEFAULT_WARM_REQUESTS,
        help=f'Number of same-app repeat requests after first-use ({MIN_WARM_REQUESTS}..{MAX_WARM_REQUESTS}, default {DEFAULT_WARM_REQUESTS})',
    )
    args = parser.parse_args(argv)

    input_paths = [args.capture] if args.capture is not None else []
    try:
        _validate_output_path(args.output, input_paths)
    except ValueError as exc:
        parser.error(str(exc))

    capture_data = None
    capture_sha256 = None
    if args.capture is not None:
        if not args.capture.is_file():
            parser.error('Capture input file does not exist or is not a regular file.')
        try:
            raw_bytes = args.capture.read_bytes()
            capture_sha256 = hashlib.sha256(raw_bytes).hexdigest()
            capture_data = json.loads(raw_bytes.decode('utf-8'))
            _validate_recorded_capture(capture_data)
        except (OSError, UnicodeDecodeError, ValueError, TypeError, KeyError) as exc:
            parser.error(str(exc))
        mode = 'recorded'
    else:
        mode = 'live'

    try:
        report = measure_global_latency(
            mode=mode,
            capture_data=capture_data,
            capture_file_sha256=capture_sha256,
            warm_requests=args.warm_requests,
        )
    except Exception as exc:
        # Setup/cleanup failures must not expose exception messages or look like
        # successful fast samples. Request-level failures retain their spans above.
        report = {
            'schema_version': REPORT_SCHEMA_VERSION,
            'kind': REPORT_KIND,
            'mode': mode,
            'status': 'failed',
            'diagnostic_success': False,
            'stop_reason': 'harness_failure',
            'error_category': _error_category(exc),
            'requests': [],
            'comparison': None,
            'limitation': 'Harness setup or cleanup failed; request measurements unavailable.',
        }
    try:
        _write_report_exclusively(args.output, report)
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))

    if not report['diagnostic_success']:
        print(
            f"Latency measurement incomplete (status={report['status']}, "
            f"stop_reason={report['stop_reason']}); diagnostic written.",
            file=sys.stderr,
        )
        return 1

    first_ms = report['requests'][0]['endpoint_total_ms']
    repeats_ms = [item['endpoint_total_ms'] for item in report['requests'][1:]]
    print(
        f"Measured {report['requests_completed']} {mode} request(s): "
        f"first_use={first_ms}ms, repeats={repeats_ms}ms."
    )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
