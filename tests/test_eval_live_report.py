import tempfile
import unittest
from pathlib import Path

from contribmatch.eval.report_global_live import report


class LiveReportTests(unittest.TestCase):
    def test_report_joins_shuffled_questions_and_keeps_independent_ratings(self):
        capture = {
            'kind': 'global_live_mixed_language',
            'protocol_version': 1,
            'captured_at': '2026-12-26T00:00:00Z',
            'review_order': [2, 3, 1],
            'github_primary_top_five': [1, 2],
            'secondary_only_ids': [3],
            'endpoint': {'recommendations': [{'github_id': 2}]},
        }
        header = 'reviewer_id,question,relevance,feasible_first_step,action_or_blocker\n'
        with tempfile.TemporaryDirectory() as directory:
            alice = Path(directory) / 'alice.csv'
            bob = Path(directory) / 'bob.csv'
            alice.write_text(header + 'alice,2,2,yes,Run the reproduction\n,1,,,\n', encoding='utf-8')
            bob.write_text(header + 'bob,2,?,?,' + '\n', encoding='utf-8')
            result = report(capture, [alice, bob])
            with self.assertRaisesRegex(ValueError, 'Duplicate reviewer'):
                report(capture, [alice, alice])
            bob.write_text(header + 'bob,2,2,yes,\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'invalid answer'):
                report(capture, [bob])

        self.assertEqual(result['reviewer_count'], 2)
        self.assertFalse(result['all_reviewers_complete'])
        comparison, = result['reviewer_comparisons']
        self.assertEqual(comparison['jointly_answered'], 1)
        self.assertEqual(comparison['not_jointly_answered'], 2)
        self.assertEqual(comparison['disagreements'], [
            {'question': 2, 'github_id': 3, 'fields': ['relevance', 'feasible_first_step']},
        ])
        self.assertEqual([issue['github_id'] for issue in result['issues']], [2, 3, 1])
        summary = result['by_reviewer']
        self.assertEqual(summary['alice']['github_primary_top_five']['missing'], 2)
        self.assertEqual(summary['alice']['rust_query_only']['clear_fit_with_feasible_first_step'], 1)
        self.assertEqual(summary['bob']['rust_query_only']['uncertain_first_step'], 1)
        rust_issue = next(issue for issue in result['issues'] if issue['github_id'] == 3)
        self.assertEqual(rust_issue['question'], 2)
        self.assertIsNone(rust_issue['contribmatch_rank'])
        self.assertEqual(set(rust_issue['ratings']), {'alice', 'bob'})

    def test_capture_rejects_ambiguous_question_mapping(self):
        capture = {
            'kind': 'global_live_mixed_language', 'protocol_version': 1,
            'review_order': [1, 1], 'github_primary_top_five': [1],
            'secondary_only_ids': [], 'endpoint': {'recommendations': [{'github_id': 1}]},
        }
        with self.assertRaisesRegex(ValueError, 'duplicate IDs'):
            report(capture, [])
        capture['review_order'] = [1]
        capture['secondary_only_ids'] = [2]
        with self.assertRaisesRegex(ValueError, 'absent from the review packet'):
            report(capture, [])

    def test_sheet_rejects_extra_cells_and_duplicate_question_numbers(self):
        from contribmatch.eval.report_global_live import read_answers

        header = 'reviewer_id,question,relevance,feasible_first_step,action_or_blocker\n'
        invalid_rows = [
            'student,1,2,yes,Read test,unquoted extra cell\n',
            'student,1,2,yes,Read test\nstudent,1,2,yes,Read test\n',
        ]
        with tempfile.TemporaryDirectory() as directory:
            sheet = Path(directory) / 'answers.csv'
            for rows in invalid_rows:
                with self.subTest(rows=rows):
                    sheet.write_text(header + rows, encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, 'invalid answer'):
                        read_answers(sheet, [1])
