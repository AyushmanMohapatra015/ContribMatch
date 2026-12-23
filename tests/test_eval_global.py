import unittest
from unittest.mock import patch

from contribmatch.eval.label import batch_questions
from contribmatch.eval.prepare_global import capture
from contribmatch.eval.run import evaluate
from test_search import Encoder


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
