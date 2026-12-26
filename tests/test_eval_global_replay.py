import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from contribmatch.eval.capture_global_live import REPLAY_KIND, REPLAY_SCHEMA_VERSION
from contribmatch.eval.replay_global import diagnose_capture, main as replay_main
from contribmatch.eval.report_global_live import compute_capture_id
from contribmatch.services.global_matches import (
    CANDIDATE_LIMIT,
    HEURISTIC_WEIGHTS,
    diversify_top_repositories,
    select_public_candidates,
)
from contribmatch.services.recommend import SCORE_WEIGHTS


def _raw_item(number, *, repo='team/alpha', title=None, snippet='', language='Python'):
    return {
        'github_id': number,
        'title': title if title is not None else f'Issue {number}',
        'html_url': f'https://github.com/{repo}/issues/{number}',
        'labels': ['good first issue'],
        'snippet': snippet,
        'assignee_count': 0,
        'comments_count': 1,
        'updated_at': '2026-12-20T00:00:00Z',
        'repo': repo,
        'language': language,
    }


def _make_scored_row(item, *, cosine, overlap, difficulty=1.0, recency=0.8, engagement=0.6):
    components = {
        'cosine': cosine,
        'skill_overlap': overlap,
        'difficulty_match': difficulty,
        'recency': recency,
        'engagement': engagement,
    }
    weights = dict(SCORE_WEIGHTS)
    return {
        **item,
        'score_components': components,
        'score_weights': weights,
        'match_score': sum(components[key] * weights[key] for key in weights),
    }


def _build_fixture(*, apply_health=True):
    # Primary Python page has 6 issues; Rust secondary page overlaps on issue 4 and adds 7, 8.
    py_items = [
        _raw_item(1, repo='team/large', language='Python'),
        _raw_item(2, repo='team/large', language='Python'),
        _raw_item(3, repo='team/large', language='Python'),
        _raw_item(4, repo='team/beta', language='Python'),
        _raw_item(5, repo='team/gamma', language='Python'),
        _raw_item(6, repo='team/large', language='Python'),
    ]
    rs_items = [
        _raw_item(4, repo='team/beta', language='Rust'),  # duplicate across query pages
        _raw_item(7, repo='team/rusty', language='Rust'),
        _raw_item(8, repo='team/rusty', language='Rust'),
    ]
    merged_input = py_items[:20] + rs_items + py_items[20:]
    accepted, selection_trace = select_public_candidates(merged_input)

    # Four close-scoring rows from one repo make diversity promote #5 into the
    # top five; issue 7 wins metadata-only ordering but has lower cosine.
    spec = {
        1: dict(cosine=0.99, overlap=0.80, recency=0.80, engagement=0.60),
        2: dict(cosine=0.98, overlap=0.80, recency=0.80, engagement=0.60),
        3: dict(cosine=0.97, overlap=0.80, recency=0.80, engagement=0.60),
        4: dict(cosine=0.94, overlap=0.75, recency=0.80, engagement=0.60),
        5: dict(cosine=0.93, overlap=0.75, recency=0.80, engagement=0.60),
        6: dict(cosine=0.95, overlap=0.80, recency=0.80, engagement=0.60),
        7: dict(cosine=0.60, overlap=1.00, recency=1.00, engagement=1.00),
        8: dict(cosine=0.55, overlap=0.90, recency=0.90, engagement=0.80),
    }
    pre_health = sorted(
        [_make_scored_row(item, **spec[item['github_id']]) for item in accepted],
        key=lambda row: (-row['match_score'], row['github_id']),
    )

    post_health = copy.deepcopy(pre_health)
    if apply_health:
        for row in post_health:
            if row['repo'] == 'team/beta':
                boost = 0.05
                row['score_components'] = {
                    **row['score_components'],
                    'repository_activity': 1.0,
                    'maintainer_response': 1.0,
                }
                row['score_weights'] = {
                    **{k: w * (1 - boost) for k, w in row['score_weights'].items()},
                    'repository_activity': 0.02,
                    'maintainer_response': 0.03,
                }
                row['match_score'] += (1 - row['match_score']) * boost
                row['repository_health'] = {'recent_push': True, 'sampled_issues': 2, 'replied_within_week': 2}
        post_health.sort(key=lambda row: (-row['match_score'], row['github_id']))

    post_diversity = diversify_top_repositories(copy.deepcopy(post_health))

    bundle = {
        'kind': 'global_live_mixed_language',
        'protocol_version': 2,
        'captured_at': '2026-12-26T10:00:00+00:00',
        'profile': {'manual_skills': 'Python Rust pytest', 'experience_level': 'beginner'},
        'model': 'synthetic-model',
        'elapsed_seconds': 0.1,
        'queries': [
            {'language': 'Python', 'topic': 'pytest', 'page': 1, 'per_page': 30, 'results': py_items},
            {'language': 'Rust', 'topic': '', 'page': 1, 'per_page': 10, 'results': rs_items},
        ],
        'github_primary_top_five': [1, 2, 3, 4, 5],
        'secondary_only_ids': [7, 8],
        'endpoint': {
            'recommendations': copy.deepcopy(post_diversity),
            'order': 'diverse',
            'language': 'Python',
            'topic': 'pytest',
            'incomplete': False,
            'ranking_mode': 'semantic',
            'discovery_queries': [{'language': 'Python', 'topic': 'pytest'}, {'language': 'Rust', 'topic': ''}],
        },
        'review_seed': 42,
        'review_order': [1, 2, 3, 4, 5, 6, 7, 8],
    }
    bundle['capture_id'] = compute_capture_id(bundle)

    replay = {
        'kind': REPLAY_KIND,
        'replay_version': REPLAY_SCHEMA_VERSION,
        'capture_protocol_version': 2,
        'capture_id': bundle['capture_id'],
        'captured_at': bundle['captured_at'],
        'candidate_limit': CANDIDATE_LIMIT,
        'metadata_weights': dict(HEURISTIC_WEIGHTS),
        'rank_invocations': [
            {
                'invocation_index': 0,
                'profile': bundle['profile'],
                'language': 'Python',
                'learning_target': '',
                'allow_heuristic_fallback': True,
                'scoring_now': '2026-12-26T10:00:00+00:00',
                'input_count': len(merged_input),
                'input_items': copy.deepcopy(merged_input),
                'selection_trace': selection_trace,
                'ranking_mode': 'semantic',
                'pre_health_ranked': copy.deepcopy(pre_health),
            }
        ],
        'stages': {
            'pre_health_ranked': copy.deepcopy(pre_health),
            'post_health_ranked': copy.deepcopy(post_health),
            'post_diversity_ranked': copy.deepcopy(post_diversity),
        },
    }
    return bundle, replay


class GlobalReplayDiagnosticTests(unittest.TestCase):
    def test_full_replay_separates_stages_tracks_cross_query_duplicates_and_is_deterministic(self):
        bundle, replay = _build_fixture(apply_health=True)
        bundle_before = copy.deepcopy(bundle)
        replay_before = copy.deepcopy(replay)

        first = diagnose_capture(bundle, replay=replay)
        second = diagnose_capture(bundle, replay=replay)

        # Deterministic JSON and zero input mutation.
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        self.assertEqual(bundle, bundle_before)
        self.assertEqual(replay, replay_before)
        self.assertEqual(first['diagnostic_status'], 'complete_recorded_replay')

        # Cross-query duplicate (issue 4) retained as two occurrences without duplicate ranks.
        occurrences_4 = [row for row in first['selection']['occurrences'] if row['github_id'] == 4]
        self.assertEqual(len(occurrences_4), 2)
        self.assertEqual([row['decision'] for row in occurrences_4], ['accepted', 'excluded'])
        self.assertEqual(occurrences_4[1]['reason'], 'duplicate_url_and_id')
        self.assertEqual(occurrences_4[0]['source_queries'], ['Python', 'Rust'])
        self.assertEqual(first['query_membership']['both_queries_ids'], [4])
        self.assertEqual(len(first['recorded_semantic_base']['order']), len(set(first['recorded_semantic_base']['order'])))

        # Metadata-only counterfactual uses HEURISTIC_WEIGHTS on the same admitted pool.
        self.assertEqual(first['metadata_only_counterfactual']['weights'], HEURISTIC_WEIGHTS)
        self.assertEqual(first['metadata_only_counterfactual']['order'][0], 7)
        row_7_meta = next(r for r in first['metadata_only_counterfactual']['rows'] if r['github_id'] == 7)
        pre_7 = next(r for r in replay['stages']['pre_health_ranked'] if r['github_id'] == 7)
        expected_meta = sum(pre_7['score_components'][k] * w for k, w in HEURISTIC_WEIGHTS.items())
        self.assertAlmostEqual(row_7_meta['match_score'], expected_meta, places=9)

        # Base, post-health, and diversity stages remain distinct.
        self.assertEqual(first['recorded_post_health']['health_adjusted_ids'], [4])
        delta_4 = next(r for r in first['recorded_post_health']['score_deltas'] if r['github_id'] == 4)
        self.assertTrue(delta_4['health_applied'])
        self.assertGreater(delta_4['delta'], 0.0)
        # Diversity replaces one of four high-ranking team/large rows with #5.
        self.assertNotEqual(first['recorded_post_health']['top_five'], first['recorded_diversity_stage']['top_five'])
        self.assertEqual(first['recorded_diversity_stage']['promoted_into_top_five'], [5])
        self.assertEqual(first['recorded_diversity_stage']['displaced_from_top_five'], [6])
        self.assertIn('do not prove relevance', first['limitation'])

    def test_absent_health_evidence_keeps_zero_deltas(self):
        bundle, replay = _build_fixture(apply_health=False)
        report = diagnose_capture(bundle, replay=replay)
        self.assertEqual(report['recorded_post_health']['health_adjusted_ids'], [])
        self.assertTrue(all(row['delta'] == 0.0 for row in report['recorded_post_health']['score_deltas']))

    def test_replay_uses_recorded_weights_without_encoding_or_health_requests(self):
        bundle, replay = _build_fixture()
        with patch('contribmatch.services.global_matches.HEURISTIC_WEIGHTS', {'recency': 1.0}), patch(
            'contribmatch.services.global_matches._semantic_scores', side_effect=AssertionError('No model replay')
        ), patch(
            'contribmatch.services.repository_health.observe', side_effect=AssertionError('No health replay')
        ):
            report = diagnose_capture(bundle, replay)
        self.assertEqual(report['metadata_only_counterfactual']['weights'], replay['metadata_weights'])
        self.assertEqual(report['metadata_only_counterfactual']['order'][0], 7)

    def test_replay_rejects_inconsistent_inputs_trace_time_and_weights(self):
        bundle, replay = _build_fixture()
        cases = []
        wrong_input = copy.deepcopy(replay)
        wrong_input['rank_invocations'][0]['input_items'].reverse()
        cases.append((wrong_input, 'input_items'))
        wrong_count = copy.deepcopy(replay)
        wrong_count['rank_invocations'][0]['input_count'] += 1
        cases.append((wrong_count, 'input_count'))
        wrong_trace = copy.deepcopy(replay)
        duplicate = next(entry for entry in wrong_trace['rank_invocations'][0]['selection_trace']
                         if entry['decision'] == 'excluded')
        duplicate['reason'] = 'meta_title'
        cases.append((wrong_trace, 'selection_trace contradicts'))
        bad_reason = copy.deepcopy(replay)
        bad_reason['rank_invocations'][0]['selection_trace'][0]['reason'] = []
        cases.append((bad_reason, 'invalid decision or reason'))
        naive_time = copy.deepcopy(replay)
        naive_time['rank_invocations'][0]['scoring_now'] = '2026-12-26T10:00:00'
        cases.append((naive_time, 'timezone-aware'))
        wrong_weights = copy.deepcopy(replay)
        wrong_weights['metadata_weights'] = {'recency': 1.0}
        cases.append((wrong_weights, 'metadata_weights disagree'))
        wrong_cap = copy.deepcopy(replay)
        wrong_cap['candidate_limit'] = 31
        cases.append((wrong_cap, 'candidate_limit'))
        wrong_stage = copy.deepcopy(replay)
        wrong_stage['stages']['post_diversity_ranked'][0]['repo'] = 'wrong/repository'
        cases.append((wrong_stage, 'preserve post-health'))
        for bad_replay, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                diagnose_capture(bundle, bad_replay)

    def test_capture_baseline_and_pool_must_match_the_recorded_queries(self):
        bundle, _ = _build_fixture()
        for field, value in [('github_primary_top_five', [2, 1, 3, 4, 5]),
                             ('review_order', [1, 2, 3, 4, 5, 6, 7])]:
            with self.subTest(field=field):
                bad_capture = copy.deepcopy(bundle)
                bad_capture[field] = value
                bad_capture['capture_id'] = compute_capture_id(bad_capture)
                with self.assertRaises(ValueError):
                    diagnose_capture(bad_capture)

    def test_old_v2_capture_without_sidecar_reports_unavailable_stages_truthfully(self):
        bundle, _ = _build_fixture(apply_health=True)
        report = diagnose_capture(bundle, replay=None)
        self.assertEqual(report['diagnostic_status'], 'limited_no_replay_sidecar')
        self.assertFalse(report['replay_sidecar_present'])
        self.assertIn('metadata_only_counterfactual', report['unavailable_stages'])
        self.assertIn('recorded_semantic_base', report['unavailable_stages'])
        self.assertNotIn('metadata_only_counterfactual', report)
        self.assertEqual(report['github_primary_baseline']['top_five'], [1, 2, 3, 4, 5])
        self.assertEqual(report['final_endpoint_output']['order'], [r['github_id'] for r in bundle['endpoint']['recommendations']])

    def test_validation_rejects_mismatched_corrupted_or_contradictory_artifacts(self):
        bundle, replay = _build_fixture(apply_health=True)

        bad_version = copy.deepcopy(replay)
        bad_version['replay_version'] = 99
        with self.assertRaisesRegex(ValueError, 'Unsupported replay_version'):
            diagnose_capture(bundle, replay=bad_version)

        bad_binding = copy.deepcopy(replay)
        bad_binding['capture_id'] = 'f' * 64
        with self.assertRaisesRegex(ValueError, 'does not match the capture'):
            diagnose_capture(bundle, replay=bad_binding)

        incomplete = copy.deepcopy(replay)
        del incomplete['stages']['post_health_ranked']
        with self.assertRaisesRegex(ValueError, 'post_health_ranked'):
            diagnose_capture(bundle, replay=incomplete)

        nan_score = copy.deepcopy(replay)
        nan_score['stages']['pre_health_ranked'][0]['match_score'] = float('nan')
        with self.assertRaisesRegex(ValueError, 'nonfinite'):
            diagnose_capture(bundle, replay=nan_score)

        contradictory_order = copy.deepcopy(replay)
        contradictory_order['stages']['post_diversity_ranked'].reverse()
        with self.assertRaisesRegex(ValueError, 'does not match capture endpoint'):
            diagnose_capture(bundle, replay=contradictory_order)

        mutated_pre = copy.deepcopy(replay)
        mutated_pre['stages']['pre_health_ranked'][0]['repository_health'] = {'recent_push': True}
        mutated_pre['rank_invocations'][0]['pre_health_ranked'] = copy.deepcopy(mutated_pre['stages']['pre_health_ranked'])
        with self.assertRaisesRegex(ValueError, 'unexpectedly contains repository health'):
            diagnose_capture(bundle, replay=mutated_pre)

    def test_cli_writes_utf8_guards_collisions_and_leaves_no_partial_file_on_error(self):
        bundle, replay = _build_fixture(apply_health=True)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture_path = root / 'capture.json'
            replay_path = root / 'replay.json'
            out_path = root / 'diagnostic.json'
            capture_text = json.dumps(bundle, indent=2) + '\n'
            replay_text = json.dumps(replay, indent=2) + '\n'
            capture_path.write_text(capture_text, encoding='utf-8')
            replay_path.write_text(replay_text, encoding='utf-8')

            with patch('sys.argv', ['replay_global', str(capture_path), '--replay', str(replay_path), '--output', str(out_path)]):
                replay_main()

            self.assertEqual(capture_path.read_text(encoding='utf-8'), capture_text)
            self.assertEqual(replay_path.read_text(encoding='utf-8'), replay_text)
            written = json.loads(out_path.read_text(encoding='utf-8'))
            self.assertEqual(written['diagnostic_status'], 'complete_recorded_replay')

            # Existing output path is refused without overwriting.
            with patch('sys.argv', ['replay_global', str(capture_path), '--replay', str(replay_path), '--output', str(out_path)]):
                with self.assertRaises(SystemExit) as ctx:
                    replay_main()
                self.assertNotEqual(ctx.exception.code, 0)

            # Invalid sidecar fails before creating output file.
            bad_replay = root / 'bad-replay.json'
            bad_out = root / 'should-not-exist.json'
            bad = copy.deepcopy(replay)
            bad['capture_id'] = '0' * 64
            bad_replay.write_text(json.dumps(bad), encoding='utf-8')
            with patch('sys.argv', ['replay_global', str(capture_path), '--replay', str(bad_replay), '--output', str(bad_out)]):
                with self.assertRaises(SystemExit) as ctx:
                    replay_main()
                self.assertNotEqual(ctx.exception.code, 0)
            self.assertFalse(bad_out.exists())
