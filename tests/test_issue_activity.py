import unittest
from datetime import datetime, timezone

from contribmatch.services.issue_activity import blocking_dependencies, issue_activity


class IssueActivityTests(unittest.TestCase):
    def test_blocking_dependencies_use_only_valid_open_issue_links(self):
        url = 'https://github.com/another/project/issues/7'
        result = blocking_dependencies([
            {'state': 'open', 'number': 7, 'html_url': 'https://github.com/Another/Project/issues/7'},
            {'state': 'open', 'number': 7, 'html_url': url},
            {'state': 'closed', 'number': 8, 'html_url': 'https://github.com/another/project/issues/8'},
            {'state': 'open', 'number': 9, 'html_url': 'https://example.com/not-a-github-issue'},
            {'state': 'open', 'number': 7, 'html_url': 'https://github.com/../repo/issues/7'},
        ], True, issue_open=True)
        self.assertEqual(result, {'coverage': 'partial', 'open_issue_urls': [url]})
        self.assertEqual(blocking_dependencies(None, False, issue_open=False)['coverage'], 'not_checked')
        self.assertEqual(blocking_dependencies(None, False, issue_open=True),
                         {'coverage': 'unavailable', 'open_issue_urls': []})

    def test_blocking_dependencies_validate_containers_completeness_and_closed_rows(self):
        self.assertEqual(blocking_dependencies([], True, issue_open=True),
                         {'coverage': 'complete', 'open_issue_urls': []})
        for truthy in (1, 'true', [True], {'ok': True}):
            with self.subTest(complete=truthy):
                self.assertEqual(blocking_dependencies([], truthy, issue_open=True),
                                 {'coverage': 'partial', 'open_issue_urls': []})
        for bad_container in ({}, '[]', 123, ('x',)):
            with self.subTest(items=bad_container):
                self.assertEqual(blocking_dependencies(bad_container, True, issue_open=True),
                                 {'coverage': 'partial', 'open_issue_urls': []})

        valid_open = {'state': 'open', 'number': 4, 'html_url': 'https://github.com/Org/Repo/issues/4'}
        valid_closed = {'state': 'closed', 'number': 2, 'html_url': 'https://github.com/Other/Repo/issues/2'}
        self.assertEqual(
            blocking_dependencies([valid_open, valid_closed], True, issue_open=True),
            {'coverage': 'complete', 'open_issue_urls': ['https://github.com/org/repo/issues/4']},
        )

        malformed_rows = [
            'not-a-dict',
            {'state': 'closed', 'number': 8, 'html_url': 'https://example.com/bad'},
            {'state': 'closed', 'number': 8, 'html_url': 'https://github.com/other/repo/issues/9'},
            {'state': 'closed', 'number': True, 'html_url': 'https://github.com/other/repo/issues/1'},
            {'state': 'open', 'number': 0, 'html_url': 'https://github.com/other/repo/issues/0'},
            {'state': 'open', 'number': 5, 'pull_request': {}, 'html_url': 'https://github.com/other/repo/issues/5'},
            {'state': 'open', 'number': 5, 'html_url': 'https://github.com/other/repo/issues/5?tab=1'},
            {'state': 'open', 'number': 5, 'html_url': 'https://github.com/other/repo/issues/5#frag'},
            {'state': 'open', 'number': 5, 'html_url': 'https://user@github.com/other/repo/issues/5'},
            {'state': 'open', 'number': 5, 'html_url': 'https://github.com:443/other/repo/issues/5'},
            {'state': 'open', 'number': 5, 'html_url': 'https://github.com/other/repo%2fx/issues/5'},
            {'state': 'open', 'number': 5, 'html_url': 'https://github.com/other/repo/issues/5\n'},
        ]
        for row in malformed_rows:
            with self.subTest(row=row):
                # Malformed row alone drops coverage to partial with no fabricated URLs.
                self.assertEqual(blocking_dependencies([row], True, issue_open=True),
                                 {'coverage': 'partial', 'open_issue_urls': []})
                # Valid open blocker survives alongside a malformed companion row.
                self.assertEqual(
                    blocking_dependencies([valid_open, row], True, issue_open=True),
                    {'coverage': 'partial', 'open_issue_urls': ['https://github.com/org/repo/issues/4']},
                )

    def test_activity_requires_verified_identity_and_respects_age_and_coverage(self):
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        with self.assertRaises(TypeError):
            issue_activity('2026-09-23T00:00:00Z', [], True, now)
        with self.assertRaises(ValueError):
            issue_activity(None, [], True, now, repo='../bad', number=1)
        with self.assertRaises(ValueError):
            issue_activity(None, [], True, now, repo='example/project', number=True)

        evidence = issue_activity('2026-09-23T00:00:00Z', None, False, now, repo='example/project', number=9)
        self.assertTrue(evidence['inactive_90_days'])
        self.assertEqual(evidence['timeline_coverage'], 'unavailable')
        self.assertFalse(
            issue_activity('2026-09-24T00:00:00Z', [], True, now, repo='example/project', number=9)['inactive_90_days']
        )
        self.assertIsNone(
            issue_activity('2027-01-01T00:00:00Z', [], True, now, repo='example/project', number=9)['inactive_90_days']
        )
        self.assertEqual(
            issue_activity(None, [], True, now, repo='example/project', number=9)['timeline_coverage'],
            'complete',
        )
        for truthy in (1, 'yes', [True]):
            with self.subTest(complete=truthy):
                self.assertEqual(
                    issue_activity(None, [], truthy, now, repo='example/project', number=9)['timeline_coverage'],
                    'partial',
                )
        for bad_container in ({}, 'events', 42):
            with self.subTest(events=bad_container):
                res = issue_activity(None, bad_container, True, now, repo='example/project', number=9)
                self.assertEqual(res['timeline_coverage'], 'partial')
                self.assertEqual(res['referencing_open_pull_requests'], [])
                self.assertEqual(res['recent_claim_comments'], [])

    def test_reports_open_references_and_recent_explicit_human_claims(self):
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        pull = 'https://github.com/other/project/pull/10'
        comment = 'https://github.com/example/project/issues/9#issuecomment-55'
        claim = dict(event='commented', user={'type': 'User', 'login': 'alice'}, created_at='2026-12-20T00:00:00Z',
                     body='I’m working on this now.', html_url='https://github.com/Example/Project/issues/9#issuecomment-55')
        reference = dict(event='cross-referenced', source={'issue': {
            'number': 10, 'pull_request': {}, 'state': 'open', 'html_url': 'https://github.com/Other/Project/pull/10'}})
        evidence = issue_activity(None, [
            reference,
            dict(reference, source={'issue': {'number': 10, 'pull_request': {}, 'state': 'open', 'html_url': pull}}),
            claim,
            dict(claim, html_url=comment + '1', body='Can I work on this?'),
            dict(claim, html_url=comment + '2', user={'type': 'Bot', 'login': 'helper-bot'}),
            dict(claim, html_url=comment + '3', created_at='2026-10-01T00:00:00Z'),
            dict(reference, source={'issue': {
                'number': 11, 'pull_request': {}, 'state': 'closed',
                'html_url': 'https://github.com/other/project/pull/11'}}),
            dict(event='cross-referenced', source={'issue': {
                'number': 12, 'state': 'open', 'html_url': 'https://github.com/other/project/issues/12'}}),
            dict(event='labeled', label={'name': 'good first issue'}),
            dict(event='unrecognized_future_event'),
        ], True, now, repo='example/project', number=9)
        self.assertEqual(evidence['referencing_open_pull_requests'], [pull])
        self.assertEqual(evidence['recent_claim_comments'], [comment])
        self.assertEqual(evidence['timeline_coverage'], 'complete')
        self.assertNotIn('alice', str(evidence))
        self.assertNotIn('working on this', str(evidence))

    def test_claim_age_window_boundaries_with_fixed_clock(self):
        now = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)
        base = dict(event='commented', user={'type': 'User', 'login': 'dev'}, body="I'm working on this")
        exact_now = dict(base, created_at='2026-12-22T12:00:00Z',
                         html_url='https://github.com/example/project/issues/9#issuecomment-1')
        exact_30d = dict(base, created_at='2026-11-22T12:00:00Z',
                         html_url='https://github.com/example/project/issues/9#issuecomment-2')
        over_30d = dict(base, created_at='2026-11-22T11:59:59Z',
                        html_url='https://github.com/example/project/issues/9#issuecomment-3')
        evidence = issue_activity(None, [exact_now, exact_30d, over_30d], True, now,
                                  repo='example/project', number=9)
        self.assertEqual(evidence['timeline_coverage'], 'complete')
        self.assertEqual(evidence['recent_claim_comments'], [
            'https://github.com/example/project/issues/9#issuecomment-1',
            'https://github.com/example/project/issues/9#issuecomment-2',
        ])

    def test_malformed_or_foreign_timeline_events_reduce_coverage_while_preserving_verified_positives(self):
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        valid_claim = dict(event='commented', user={'type': 'User', 'login': 'dev'},
                           created_at='2026-12-20T00:00:00Z', body='I am working on this',
                           html_url='https://github.com/example/project/issues/9#issuecomment-55')
        valid_pr = dict(event='cross-referenced', source={'issue': {
            'number': 10, 'pull_request': {}, 'state': 'open',
            'html_url': 'https://github.com/other/project/pull/10'}})

        malformed_events = [
            'not-a-dict',
            {'source': {}},
            {'event': ''},
            {'event': 123},
            dict(valid_claim, html_url='https://github.com/other/project/issues/9#issuecomment-77'),
            dict(valid_claim, html_url='https://github.com/example/project/issues/10#issuecomment-77'),
            dict(valid_claim, html_url='https://github.com/example/project/issues/9#issuecomment-07'),
            dict(valid_claim, html_url='https://github.com/example/project/issues/9?x=1#issuecomment-77'),
            dict(valid_claim, html_url='https://github.com/example/project/issues/9#issuecomment-77?x=1'),
            dict(valid_claim, html_url='https://github.com.evil.test/example/project/issues/9#issuecomment-77'),
            dict(valid_claim, html_url='https://user@github.com/example/project/issues/9#issuecomment-77'),
            dict(valid_claim, html_url='https://github.com:443/example/project/issues/9#issuecomment-77'),
            dict(valid_claim, html_url='https://github.com/example/project/issues/9#issuecomment-77\n'),
            dict(valid_claim, user={'type': 'User', 'login': '   '}),
            dict(valid_claim, user={'type': 'Unknown', 'login': 'dev'}),
            dict(valid_claim, user=None),
            dict(valid_claim, created_at='2026-12-23T00:00:00Z'),
            dict(valid_claim, created_at='not-a-date'),
            dict(valid_claim, body=None),
            {'event': 'cross-referenced', 'source': None},
            {'event': 'cross-referenced', 'source': {'issue': {'number': True, 'state': 'open', 'pull_request': {},
                                                               'html_url': 'https://github.com/a/b/pull/1'}}},
            {'event': 'cross-referenced', 'source': {'issue': {'number': 12, 'state': 'open', 'pull_request': {},
                                                               'html_url': 'https://github.com/a/b/pull/13'}}},
            {'event': 'cross-referenced', 'source': {'issue': {'number': 12, 'state': 'open', 'pull_request': 'bad',
                                                               'html_url': 'https://github.com/a/b/pull/12'}}},
            {'event': 'cross-referenced', 'source': {'issue': {'number': 12, 'state': 'closed', 'pull_request': {},
                                                               'html_url': 'https://example.com/a/b/pull/12'}}},
            {'event': 'cross-referenced', 'source': {'issue': {'number': 12, 'state': 'open',
                                                               'html_url': 'https://github.com/../b/issues/12'}}},
        ]
        for bad in malformed_events:
            with self.subTest(bad=bad):
                alone = issue_activity(None, [bad], True, now, repo='example/project', number=9)
                self.assertEqual(alone['timeline_coverage'], 'partial')
                self.assertEqual(alone['recent_claim_comments'], [])
                self.assertEqual(alone['referencing_open_pull_requests'], [])

                combined = issue_activity(None, [valid_claim, valid_pr, bad], True, now,
                                          repo='example/project', number=9)
                self.assertEqual(combined['timeline_coverage'], 'partial')
                self.assertEqual(combined['recent_claim_comments'], [valid_claim['html_url']])
                self.assertEqual(combined['referencing_open_pull_requests'], ['https://github.com/other/project/pull/10'])
