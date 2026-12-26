"""Workshop summaries preserve denominators and reject protocol violations."""
import csv
from pathlib import Path
import tempfile
import unittest

from scripts.summarize_workshop import COLUMNS, read_rounds, summarize


def selection(participant, tool, order, number, seconds=60):
    return dict(participant=participant, tool=tool, order=str(order), outcome='selected', seconds=str(seconds),
                issue_url=f'https://github.com/example/project/issues/{number}', first_action='Read the tests.',
                blocker='', attempted='unknown')


def unsuccessful(participant, tool, order, outcome='timeout', blocker=''):
    return dict(participant=participant, tool=tool, order=str(order), outcome=outcome, seconds='', issue_url='',
                first_action='', blocker=blocker, attempted='')


class WorkshopAnalysisTests(unittest.TestCase):
    def read(self, records):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'rounds.csv'
            with path.open('w', encoding='utf-8-sig', newline='') as handle:
                writer = csv.DictWriter(handle, fieldnames=COLUMNS)
                writer.writeheader()
                writer.writerows(records)
            return read_rounds(path)

    def test_rejects_non_issue_links_with_line_number(self):
        for link in ('not a URL', 'https://github.com/example/project/pull/1',
                     'https://github.com.evil.test/example/project/issues/1',
                     'https://github.com/example/../issues/1',
                     'http://github.com/example/project/issues/1',
                     'https://github.com/example/project/issues/0'):
            with self.subTest(link=link):
                row = selection('p1', 'github', 1, 1)
                row['issue_url'] = link
                with self.assertRaisesRegex(ValueError, 'Line 2:.*issue URL'):
                    self.read([row])

    def test_repeated_issue_cannot_count_as_two_independent_selections(self):
        first = selection('p1', 'contribmatch', 1, 1)
        second = selection('p1', 'github', 2, 1)
        second['issue_url'] = 'HTTPS://GITHUB.COM/EXAMPLE/PROJECT/issues/1/?source=search#comment'
        for records in ([first, second], [second, first]):
            with self.assertRaisesRegex(ValueError, 'Line 3:.*different issue'):
                self.read(records)
        # Two participants may independently select the same issue.
        second['participant'] = 'p2'
        self.assertEqual(len(self.read([first, second])), 2)

    def test_reports_missing_outcomes_order_and_blockers_without_private_notes(self):
        rows = [selection('p1', 'contribmatch', 1, 1, 30), selection('p1', 'github', 2, 2, 90),
                selection('p2', 'contribmatch', 2, 3, 100), unsuccessful('p2', 'github', 1, blocker='private detail'),
                unsuccessful('p3', 'contribmatch', 1), selection('p3', 'github', 2, 4, 10),
                unsuccessful('p4', 'contribmatch', 2, 'no_choice'), unsuccessful('p4', 'github', 1),
                selection('p5', 'contribmatch', 1, 5, 20)]
        result = summarize(self.read(rows))
        self.assertEqual(result['participants'], 5)
        self.assertEqual(result['participants_with_both_rounds_recorded'], 4)
        self.assertEqual(result['paired_selection_outcomes'], {
            'both_selected': 1, 'contribmatch_only': 1, 'github_only': 1, 'neither_selected': 1,
        })
        self.assertEqual(result['participants_who_selected_with_both_tools'], 1)
        self.assertEqual(result['median_paired_seconds_contribmatch_minus_github'], -60)
        github = result['tools']['github']
        self.assertEqual(github['missing_rounds'], 1)
        self.assertEqual(github['recorded_rounds'], 4)
        self.assertEqual(github['selection_rate'], 0.5)
        self.assertEqual(github['rounds_with_recorded_blocker'], 1)
        self.assertEqual(github['by_order']['1']['selection_rate'], 0)
        self.assertIsNone(github['by_order']['1']['median_seconds_among_selections'])
        self.assertEqual(github['by_order']['2']['median_seconds_among_selections'], 50)
        self.assertNotIn('private detail', str(result))

    def test_missing_tool_has_no_selection_rate_or_timing(self):
        result = summarize(self.read([unsuccessful('p1', 'github', 1)]))
        self.assertEqual(result['tools']['contribmatch']['recorded_rounds'], 0)
        self.assertIsNone(result['tools']['contribmatch']['selection_rate'])
        self.assertIsNone(result['tools']['github']['median_seconds_among_selections'])
        self.assertEqual(sum(result['paired_selection_outcomes'].values()), 0)

    def test_invalid_times_duplicate_rounds_and_incomplete_csv_fail(self):
        for seconds in ('nan', 'inf', '-1', '0', 'bad'):
            with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                self.read([selection('p1', 'github', 1, 1, seconds)])
        with self.assertRaisesRegex(ValueError, 'distinct tools'):
            self.read([selection('p1', 'github', 1, 1), selection('p1', 'contribmatch', 1, 2)])
        with self.assertRaisesRegex(ValueError, 'leave selection'):
            row = unsuccessful('p1', 'github', 1)
            row['seconds'] = '60'
            self.read([row])
        with self.assertRaisesRegex(ValueError, 'No workshop rounds'):
            self.read([])
