import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from contribmatch.eval.capture_global_live import capture as capture_live, review_packet
from contribmatch.eval.capture_global_live import main as capture_main
from contribmatch.eval.label import batch_questions
from contribmatch.eval.prepare_global import capture
from contribmatch.eval.run import evaluate
from test_search import Encoder


class LiveGlobalEvaluationTests(unittest.TestCase):
    def test_capture_command_exports_blank_answers_in_question_order(self):
        bundle = {'review_order': [8, 3], 'secondary_only_ids': [3]}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'review'
            with patch('sys.argv', ['capture', '--output', str(output)]), patch(
                'contribmatch.eval.capture_global_live.capture', return_value=bundle
            ), patch('contribmatch.eval.capture_global_live.review_packet', return_value='Questions'), patch(
                'builtins.print'
            ):
                capture_main()
            with (output / 'review-answers.csv').open(newline='', encoding='utf-8') as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row['question'] for row in rows], ['1', '2'])
            self.assertTrue(all(value == '' for row in rows
                                for key, value in row.items() if key != 'question'))
            self.assertEqual((output / 'review.txt').read_text(encoding='utf-8'), 'Questions')

    @patch('contribmatch.api.recommend.apply_repository_health', side_effect=lambda rows, **_: rows)
    def test_blind_packet_keeps_secondary_hits_beyond_the_ranker_limit(self, _):
        def item(number):
            return dict(github_id=number, title=f'Update tool {number}',
                        html_url=f'https://github.com/example/project/issues/{number}',
                        labels=[], snippet='', assignee_count=0, comments_count=0,
                        updated_at=None, repo='example/project')

        async def search(topic, page, language, *_args, per_page, cooldown):
            start = 1 if language == 'Python' else 30
            rows = [item(number) for number in range(start, start + per_page)]
            return dict(results=rows, incomplete=False, has_more=True)

        bundle = capture_live(Encoder(), search=search)
        self.assertEqual(bundle['github_primary_top_five'], [1, 2, 3, 4, 5])
        self.assertEqual(bundle['secondary_only_ids'], list(range(31, 40)))
        self.assertEqual(len(bundle['endpoint']['recommendations']), 30)
        self.assertEqual(sorted(bundle['review_order']), list(range(1, 40)))
        self.assertNotEqual(bundle['review_order'], sorted(bundle['review_order']))
        packet = review_packet(bundle)
        self.assertEqual(packet.count('https://github.com/example/project/issues/30\n'), 1)
        self.assertIn('https://github.com/example/project/issues/29\n', packet)
        self.assertNotIn('match_score', packet)
        self.assertNotIn('GitHub order', packet)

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
