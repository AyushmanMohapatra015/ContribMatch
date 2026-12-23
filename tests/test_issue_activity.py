import unittest
from datetime import datetime, timezone

from contribmatch.services.issue_activity import blocking_dependencies, issue_activity


class IssueActivityTests(unittest.TestCase):
    def test_blocking_dependencies_use_only_valid_open_issue_links(self):
        url = 'https://github.com/another/project/issues/7'
        result = blocking_dependencies([
            {'state': 'open', 'html_url': url}, {'state': 'open', 'html_url': url},
            {'state': 'closed', 'html_url': 'https://github.com/another/project/issues/8'},
            {'state': 'open', 'html_url': 'https://example.com/not-a-github-issue'},
            {'state': 'open', 'html_url': 'https://github.com/../repo/issues/7'},
        ], True, issue_open=True)
        self.assertEqual(result, {'coverage': 'partial', 'open_issue_urls': [url]})
        self.assertEqual(blocking_dependencies(None, False, issue_open=False)['coverage'], 'not_checked')

    def test_activity_respects_age_and_timeline_coverage(self):
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        evidence = issue_activity('2026-09-23T00:00:00Z', None, False, now)
        self.assertTrue(evidence['inactive_90_days'])
        self.assertEqual(evidence['timeline_coverage'], 'unavailable')
        self.assertIsNone(issue_activity('2027-01-01T00:00:00Z', [], True, now)['inactive_90_days'])

    def test_reports_open_references_and_recent_explicit_human_claims(self):
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        pull = 'https://github.com/example/project/pull/10'
        comment = 'https://github.com/example/project/issues/9#issuecomment-55'
        claim = dict(event='commented', user={'type': 'User'}, created_at='2026-12-20T00:00:00Z',
                     body='I’m working on this now.', html_url=comment)
        reference = dict(event='cross-referenced', source={'issue': {
            'pull_request': {}, 'state': 'open', 'html_url': pull}})
        evidence = issue_activity(None, [reference, reference, claim,
            dict(claim, html_url=comment + '1', body='Can I work on this?'),
            dict(claim, html_url=comment + '2', user={'type': 'Bot'}),
            dict(claim, html_url=comment + '3', created_at='2026-10-01T00:00:00Z'),
            dict(reference, source={'issue': {'pull_request': {}, 'state': 'closed', 'html_url': pull + '1'}}),
        ], False, now)
        self.assertEqual(evidence['referencing_open_pull_requests'], [pull])
        self.assertEqual(evidence['recent_claim_comments'], [comment])
        self.assertEqual(evidence['timeline_coverage'], 'partial')
