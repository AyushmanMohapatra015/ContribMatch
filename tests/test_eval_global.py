import copy
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from contribmatch.eval.capture_global_live import capture as capture_live, review_packet
from contribmatch.eval.capture_global_live import main as capture_main
from contribmatch.eval.label import batch_questions
from contribmatch.eval.prepare_global import capture
from contribmatch.eval.report_global_live import ANSWER_COLUMNS, compute_capture_id, is_valid_capture_id
from contribmatch.eval.run import evaluate
from test_search import Encoder


def _mock_mixed_search():
    def item(number):
        return dict(github_id=number, title=f'Update tool {number}',
                    html_url=f'https://github.com/example/project/issues/{number}',
                    labels=[], snippet='', assignee_count=0, comments_count=0,
                    updated_at=None, repo='example/project')

    async def search(topic, page, language, *_args, per_page, cooldown):
        start = 1 if language == 'Python' else 30
        rows = [item(number) for number in range(start, start + per_page)]
        return dict(results=rows, incomplete=False, has_more=True)

    return search


class LiveGlobalEvaluationTests(unittest.TestCase):
    def test_capture_command_exports_blank_answers_in_question_order(self):
        capture_id = 'a' * 64
        bundle = {'protocol_version': 2, 'capture_id': capture_id, 'review_order': [8, 3], 'secondary_only_ids': [3]}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'review'
            with patch('sys.argv', ['capture', '--output', str(output)]), patch(
                'contribmatch.eval.capture_global_live.capture', return_value=bundle
            ), patch('contribmatch.eval.capture_global_live.review_packet', return_value='Questions'), patch(
                'builtins.print'
            ):
                capture_main()
            with (output / 'review-answers.csv').open(newline='', encoding='utf-8') as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(reader.fieldnames, list(ANSWER_COLUMNS))
                rows = list(reader)
            self.assertEqual([row['capture_id'] for row in rows], [capture_id, capture_id])
            self.assertEqual([row['question'] for row in rows], ['1', '2'])
            self.assertTrue(all(value == '' for row in rows
                                for key, value in row.items() if key not in {'capture_id', 'question'}))
            self.assertEqual((output / 'review.txt').read_text(encoding='utf-8'), 'Questions')
            saved = json.loads((output / 'capture.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['capture_id'], capture_id)

    @patch('contribmatch.api.recommend.apply_repository_health', side_effect=lambda rows, **_: rows)
    def test_blind_packet_keeps_secondary_hits_beyond_the_ranker_limit(self, _):
        bundle = capture_live(Encoder(), search=_mock_mixed_search())
        self.assertEqual(bundle['protocol_version'], 2)
        self.assertTrue(is_valid_capture_id(bundle['capture_id']))
        self.assertEqual(bundle['capture_id'], compute_capture_id(bundle))
        self.assertEqual(bundle['github_primary_top_five'], [1, 2, 3, 4, 5])
        self.assertEqual(bundle['secondary_only_ids'], list(range(31, 40)))
        self.assertEqual(len(bundle['endpoint']['recommendations']), 30)
        self.assertEqual(sorted(bundle['review_order']), list(range(1, 40)))
        self.assertNotEqual(bundle['review_order'], sorted(bundle['review_order']))
        packet = review_packet(bundle)
        self.assertIn(f"Capture ID: {bundle['capture_id']}", packet)
        self.assertEqual(packet.count('https://github.com/example/project/issues/30\n'), 1)
        self.assertIn('https://github.com/example/project/issues/29\n', packet)
        self.assertNotIn('match_score', packet)
        self.assertNotIn('GitHub order', packet)
        self.assertNotIn('secondary_only_ids', packet)
        self.assertNotIn('github_primary_top_five', packet)
        self.assertNotIn('ranking_mode', packet)

    @patch('contribmatch.api.recommend.apply_repository_health', side_effect=lambda rows, **_: rows)
    def test_capture_id_is_stable_across_formatting_and_sensitive_to_changes(self, _):
        bundle = capture_live(Encoder(), search=_mock_mixed_search())
        original_id = bundle['capture_id']

        reordered = {key: bundle[key] for key in reversed(list(bundle))}
        pretty_loaded = json.loads(json.dumps(reordered, indent=4))
        compact_loaded = json.loads(json.dumps(reordered, separators=(',', ':')))
        self.assertEqual(compute_capture_id(pretty_loaded), original_id)
        self.assertEqual(compute_capture_id(compact_loaded), original_id)

        order_changed = copy.deepcopy(bundle)
        order_changed['review_order'][0], order_changed['review_order'][1] = (
            order_changed['review_order'][1],
            order_changed['review_order'][0],
        )
        self.assertNotEqual(compute_capture_id(order_changed), original_id)

        evidence_changed = copy.deepcopy(bundle)
        evidence_changed['queries'][0]['results'][0]['snippet'] = 'Modified excerpt'
        self.assertNotEqual(compute_capture_id(evidence_changed), original_id)

        profile_changed = copy.deepcopy(bundle)
        profile_changed['profile'] = {**profile_changed['profile'], 'experience_level': 'intermediate'}
        self.assertNotEqual(compute_capture_id(profile_changed), original_id)

        ranking_changed = copy.deepcopy(bundle)
        ranking_changed['endpoint']['recommendations'][0], ranking_changed['endpoint']['recommendations'][1] = (
            ranking_changed['endpoint']['recommendations'][1],
            ranking_changed['endpoint']['recommendations'][0],
        )
        self.assertNotEqual(compute_capture_id(ranking_changed), original_id)

    @patch('contribmatch.api.recommend.apply_repository_health', side_effect=lambda rows, **_: rows)
    def test_capture_command_writes_bound_v2_packet_offline(self, _):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'bound-review'
            with patch('sys.argv', ['capture', '--output', str(output)]), patch(
                'contribmatch.eval.capture_global_live.EmbeddingService', return_value=Encoder()
            ), patch(
                'contribmatch.eval.capture_global_live.capture',
                side_effect=lambda encoder: capture_live(encoder, search=_mock_mixed_search()),
            ), patch('builtins.print'):
                capture_main()
            saved = json.loads((output / 'capture.json').read_text(encoding='utf-8'))
            packet = (output / 'review.txt').read_text(encoding='utf-8')
            with (output / 'review-answers.csv').open(newline='', encoding='utf-8') as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(reader.fieldnames, list(ANSWER_COLUMNS))
                rows = list(reader)
            self.assertEqual(saved['protocol_version'], 2)
            self.assertEqual(saved['capture_id'], compute_capture_id(saved))
            self.assertIn(f"Capture ID: {saved['capture_id']}", packet)
            self.assertNotIn('match_score', packet)
            self.assertNotIn('GitHub order', packet)
            self.assertEqual(len(rows), len(saved['review_order']))
            self.assertTrue(all(row['capture_id'] == saved['capture_id'] for row in rows))
            self.assertTrue(all(value == '' for row in rows
                                for key, value in row.items() if key not in {'capture_id', 'question'}))

    def test_live_capture_rejects_partial_discovery(self):
        async def search(*args, **kwargs):
            return dict(results=[], incomplete=True, has_more=False)

        with self.assertRaisesRegex(ValueError, 'Incomplete GitHub discovery'):
            capture_live(Encoder(), search=search)


class GlobalEvaluationTests(unittest.IsolatedAsyncioTestCase):
    async def test_freeze_compares_same_issues_and_requires_human_judgments(self):
        items = [
            dict(github_id=number, title='Python testing' if number == 5 else 'Update tool',
                 html_url=f'https://github.com/example/project/issues/{number}',
                 labels=['good first issue'] if number == 5 else [], snippet='', assignee_count=0,
                 comments_count=0, updated_at=None, repo='example/project')
            for number in range(1, 6)
        ]
        with patch('contribmatch.eval.prepare_global.public_candidates',
                   return_value={'results': items, 'incomplete': False}), patch(
                       'contribmatch.eval.prepare_global.apply_repository_health',
                       side_effect=lambda rows: rows):
            bundle = await capture(Encoder(), 'held_out')
        first = bundle['profiles'][0]
        self.assertEqual(first['rankings']['github_order'], [1, 2, 3, 4, 5])
        self.assertEqual(first['rankings']['contribmatch'][0], 5)
        questions, pairs = batch_questions(bundle, 'held_out')
        self.assertNotIn('github_order', questions)
        self.assertNotIn('contribmatch', questions)
        self.assertEqual(len(pairs), 10)
        with self.assertRaisesRegex(ValueError, 'Missing human judgments'):
            evaluate(bundle, 'held_out')
        for _, candidate in pairs:
            candidate['label'] = 3 if candidate['id'] == 5 else 0
            candidate['judgment'] = {'source': 'human_ai_assisted', 'rater_id': 'fixture'}
        with self.assertRaisesRegex(ValueError, 'Independent human judgments'):
            evaluate(bundle, 'held_out')
        for _, candidate in pairs:
            candidate['judgment']['source'] = 'human'
        scores = evaluate(bundle, 'held_out')['profiles'][0]['scores']
        self.assertGreater(scores['contribmatch']['ndcg@10'], scores['github_order']['ndcg@10'])

    async def test_partial_github_results_cannot_be_frozen(self):
        with patch('contribmatch.eval.prepare_global.public_candidates',
                   return_value={'results': [], 'incomplete': True}):
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                await capture(Encoder(), 'dev')
