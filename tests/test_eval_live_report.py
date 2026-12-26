import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from contribmatch.eval.report_global_live import compute_capture_id, main as report_main, read_answers, report


V1_HEADER = 'reviewer_id,question,relevance,feasible_first_step,action_or_blocker\n'
V2_HEADER = 'capture_id,reviewer_id,question,relevance,feasible_first_step,action_or_blocker\n'


def _v2_capture(**overrides):
    bundle = {
        'kind': 'global_live_mixed_language',
        'protocol_version': 2,
        'captured_at': '2026-12-26T00:00:00Z',
        'profile': {'manual_skills': 'Python Rust pytest', 'experience_level': 'beginner'},
        'queries': [
            {
                'language': 'Python',
                'results': [
                    {'github_id': 1, 'title': 'Issue 1', 'snippet': 'Alpha'},
                    {'github_id': 2, 'title': 'Issue 2', 'snippet': 'Beta'},
                ],
            },
            {
                'language': 'Rust',
                'results': [
                    {'github_id': 3, 'title': 'Issue 3', 'snippet': 'Gamma'},
                ],
            },
        ],
        'review_order': [2, 3, 1],
        'github_primary_top_five': [1, 2],
        'secondary_only_ids': [3],
        'endpoint': {'recommendations': [{'github_id': 2}]},
    }
    bundle.update(overrides)
    bundle['capture_id'] = compute_capture_id(bundle)
    return bundle


class LiveReportTests(unittest.TestCase):
    def test_v2_report_joins_shuffled_questions_and_keeps_independent_ratings(self):
        capture = _v2_capture()
        cid = capture['capture_id']
        with tempfile.TemporaryDirectory() as directory:
            alice = Path(directory) / 'alice.csv'
            bob = Path(directory) / 'bob.csv'
            alice.write_text(
                V2_HEADER + f'{cid},alice,2,2,yes,Run the reproduction\n{cid},,1,,,\n',
                encoding='utf-8',
            )
            bob.write_text(V2_HEADER + f'{cid},bob,2,?,?,\n', encoding='utf-8')
            result = report(capture, [alice, bob])
            with self.assertRaisesRegex(ValueError, 'Duplicate reviewer'):
                report(capture, [alice, alice])
            bob.write_text(V2_HEADER + f'{cid},bob,2,2,yes,\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'invalid answer'):
                report(capture, [bob])

        self.assertEqual(result['protocol_version'], 2)
        self.assertEqual(result['capture_id'], cid)
        self.assertEqual(result['binding_status'], 'verified_capture_id')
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

    def test_v2_rejects_crossed_sheets_between_same_length_captures(self):
        capture_a = _v2_capture(review_order=[2, 3, 1])
        capture_b = _v2_capture(review_order=[1, 2, 3])
        self.assertNotEqual(capture_a['capture_id'], capture_b['capture_id'])
        with tempfile.TemporaryDirectory() as directory:
            sheet_b = Path(directory) / 'reviewer_b.csv'
            sheet_b.write_text(
                V2_HEADER + f"{capture_b['capture_id']},alice,1,2,yes,Reproduce bug\n",
                encoding='utf-8',
            )
            with self.assertRaisesRegex(ValueError, 'mismatched capture_id'):
                report(capture_a, [sheet_b])

    def test_v2_rejects_tampered_capture_even_when_sheet_matches_stored_id(self):
        capture = _v2_capture()
        cid = capture['capture_id']
        mutations = [
            ('evidence', lambda b: b['queries'][0]['results'][0].update({'snippet': 'Tampered'})),
            ('profile', lambda b: b['profile'].update({'manual_skills': 'Go'})),
            ('ranking', lambda b: b['endpoint'].update({'recommendations': [{'github_id': 1}]})),
            ('review_order', lambda b: b.update({'review_order': [1, 2, 3]})),
        ]
        with tempfile.TemporaryDirectory() as directory:
            sheet = Path(directory) / 'alice.csv'
            sheet.write_text(V2_HEADER + f'{cid},alice,1,2,yes,Check test\n', encoding='utf-8')
            for label, mutate in mutations:
                with self.subTest(mutation=label):
                    tampered = copy.deepcopy(capture)
                    mutate(tampered)
                    with self.assertRaisesRegex(ValueError, 'does not match the canonical capture contents'):
                        report(tampered, [sheet])
                    with self.assertRaisesRegex(ValueError, 'does not match the canonical capture contents'):
                        report(tampered, [sheet], allow_legacy_unbound=True)

    def test_v2_accepts_reformatted_capture_json_with_different_key_order(self):
        capture = _v2_capture()
        cid = capture['capture_id']
        reordered = {key: capture[key] for key in reversed(list(capture))}
        reloaded = json.loads(json.dumps(reordered, indent=4))
        with tempfile.TemporaryDirectory() as directory:
            sheet = Path(directory) / 'alice.csv'
            sheet.write_text(V2_HEADER + f'{cid},alice,2,2,yes,Run test\n', encoding='utf-8')
            result = report(reloaded, [sheet])
        self.assertEqual(result['capture_id'], cid)
        self.assertEqual(result['binding_status'], 'verified_capture_id')

    def test_v2_rejects_blank_row_missing_or_foreign_id_mixed_ids_and_invalid_id(self):
        capture = _v2_capture()
        cid = capture['capture_id']
        other_cid = _v2_capture(review_order=[1, 2, 3])['capture_id']
        cases = [
            ('blank_missing_id', f'{cid},alice,2,2,yes,Run test\n,,1,,,\n', 'missing capture_id'),
            ('blank_foreign_id', f'{cid},alice,2,2,yes,Run test\n{other_cid},,1,,,\n', 'mismatched capture_id'),
            (
                'mixed_sheet_ids',
                f'{cid},alice,2,2,yes,Run test\n{other_cid},alice,1,1,yes,Check docs\n',
                'mismatched capture_id',
            ),
            ('invalid_id_format', 'not-a-digest,alice,2,2,yes,Run test\n', 'invalid capture_id'),
        ]
        with tempfile.TemporaryDirectory() as directory:
            sheet = Path(directory) / 'alice.csv'
            for name, body, pattern in cases:
                with self.subTest(case=name):
                    sheet.write_text(V2_HEADER + body, encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, pattern):
                        report(capture, [sheet])
            sheet.write_text(V1_HEADER + 'alice,2,2,yes,Run test\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'missing required answer columns'):
                report(capture, [sheet])

    def test_sheet_rejects_duplicate_headers(self):
        capture = _v2_capture()
        cid = capture['capture_id']
        duplicate_headers = [
            'capture_id,capture_id,reviewer_id,question,relevance,feasible_first_step,action_or_blocker\n',
            'capture_id,reviewer_id,question,relevance,relevance,feasible_first_step,action_or_blocker\n',
        ]
        with tempfile.TemporaryDirectory() as directory:
            sheet = Path(directory) / 'dup.csv'
            for header in duplicate_headers:
                with self.subTest(header=header):
                    sheet.write_text(header + f'{cid},{cid},alice,1,2,yes,Check\n', encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, 'duplicate header'):
                        report(capture, [sheet])

    def test_unsupported_version_and_broken_v2_cannot_be_bypassed_by_legacy_flag(self):
        valid = _v2_capture()
        cid = valid['capture_id']
        bad_captures = [
            ('unsupported_v3', {**valid, 'protocol_version': 3}, 'Unsupported capture protocol_version'),
            ('bool_version', {**valid, 'protocol_version': True}, 'Unsupported capture protocol_version'),
            ('missing_v2_id', {k: v for k, v in valid.items() if k != 'capture_id'}, 'missing a valid capture_id'),
            ('malformed_v2_id', {**valid, 'capture_id': 'XYZ'}, 'missing a valid capture_id'),
            ('wrong_v2_id', {**valid, 'capture_id': '0' * 64}, 'does not match the canonical capture contents'),
        ]
        with tempfile.TemporaryDirectory() as directory:
            sheet = Path(directory) / 'alice.csv'
            sheet.write_text(V2_HEADER + f'{cid},alice,2,2,yes,Run test\n', encoding='utf-8')
            for name, bad, pattern in bad_captures:
                with self.subTest(case=name):
                    with self.assertRaisesRegex(ValueError, pattern):
                        report(bad, [sheet])
                    with self.assertRaisesRegex(ValueError, pattern):
                        report(bad, [sheet], allow_legacy_unbound=True)

    def test_report_joins_shuffled_questions_and_keeps_independent_ratings_for_legacy_v1(self):
        capture = {
            'kind': 'global_live_mixed_language',
            'protocol_version': 1,
            'captured_at': '2026-12-26T00:00:00Z',
            'review_order': [2, 3, 1],
            'github_primary_top_five': [1, 2],
            'secondary_only_ids': [3],
            'endpoint': {'recommendations': [{'github_id': 2}]},
        }
        with tempfile.TemporaryDirectory() as directory:
            alice = Path(directory) / 'alice.csv'
            bob = Path(directory) / 'bob.csv'
            alice.write_text(V1_HEADER + 'alice,2,2,yes,Run the reproduction\n,1,,,\n', encoding='utf-8')
            bob.write_text(V1_HEADER + 'bob,2,?,?,' + '\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '--allow-legacy-unbound'):
                report(capture, [alice, bob])
            result = report(capture, [alice, bob], allow_legacy_unbound=True)
            with self.assertRaisesRegex(ValueError, 'Duplicate reviewer'):
                report(capture, [alice, alice], allow_legacy_unbound=True)
            bob.write_text(V1_HEADER + 'bob,2,2,yes,\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'invalid answer'):
                report(capture, [bob], allow_legacy_unbound=True)

        self.assertEqual(result['protocol_version'], 1)
        self.assertIsNone(result['capture_id'])
        self.assertEqual(result['binding_status'], 'legacy_unbound')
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
            report(capture, [], allow_legacy_unbound=True)
        capture['review_order'] = [1]
        capture['secondary_only_ids'] = [2]
        with self.assertRaisesRegex(ValueError, 'absent from the review packet'):
            report(capture, [], allow_legacy_unbound=True)

    def test_sheet_rejects_extra_cells_and_duplicate_question_numbers(self):
        invalid_rows = [
            'student,1,2,yes,Read test,unquoted extra cell\n',
            'student,1,2,yes,Read test\nstudent,1,2,yes,Read test\n',
        ]
        with tempfile.TemporaryDirectory() as directory:
            sheet = Path(directory) / 'answers.csv'
            for rows in invalid_rows:
                with self.subTest(rows=rows):
                    sheet.write_text(V1_HEADER + rows, encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, 'invalid answer'):
                        read_answers(sheet, [1])

    def test_cli_enforces_v2_binding_and_legacy_opt_in_flag(self):
        v2 = _v2_capture()
        v1 = {
            'kind': 'global_live_mixed_language',
            'protocol_version': 1,
            'captured_at': '2026-12-26T00:00:00Z',
            'review_order': [2, 3, 1],
            'github_primary_top_five': [1, 2],
            'secondary_only_ids': [3],
            'endpoint': {'recommendations': [{'github_id': 2}]},
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            v2_path = root / 'v2.json'
            v1_path = root / 'v1.json'
            v2_sheet = root / 'v2.csv'
            v1_sheet = root / 'v1.csv'
            v2_path.write_text(json.dumps(v2), encoding='utf-8')
            v1_path.write_text(json.dumps(v1), encoding='utf-8')
            v2_sheet.write_text(V2_HEADER + f"{v2['capture_id']},alice,2,2,yes,Run test\n", encoding='utf-8')
            v1_sheet.write_text(V1_HEADER + 'alice,2,2,yes,Run test\n', encoding='utf-8')

            stdout = io.StringIO()
            with patch('sys.argv', ['report', str(v2_path), str(v2_sheet)]), patch('sys.stdout', stdout):
                report_main()
            parsed_v2 = json.loads(stdout.getvalue())
            self.assertEqual(parsed_v2['binding_status'], 'verified_capture_id')
            self.assertEqual(parsed_v2['capture_id'], v2['capture_id'])

            stderr = io.StringIO()
            with patch('sys.argv', ['report', str(v1_path), str(v1_sheet)]), patch('sys.stderr', stderr):
                with self.assertRaises(SystemExit) as ctx:
                    report_main()
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn('--allow-legacy-unbound', stderr.getvalue())

            stdout_v1 = io.StringIO()
            with patch('sys.argv', ['report', '--allow-legacy-unbound', str(v1_path), str(v1_sheet)]), patch(
                'sys.stdout', stdout_v1
            ):
                report_main()
            parsed_v1 = json.loads(stdout_v1.getvalue())
            self.assertEqual(parsed_v1['binding_status'], 'legacy_unbound')
            self.assertIsNone(parsed_v1['capture_id'])
