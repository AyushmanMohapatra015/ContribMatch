import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import httpx

from contribmatch.services.github_cache import GitHubReadCache
from contribmatch.services.github_client import GitHubClient, GitHubError
from contribmatch.services.repository_health import apply_repository_health, observe


def _metadata(repo='example/project', **overrides):
    data = {
        'full_name': repo,
        'private': False,
        'archived': False,
        'disabled': False,
        'pushed_at': '2026-12-03T00:00:00Z',
    }
    data.update(overrides)
    return data


def _issue(number, repo='example/project', **overrides):
    data = {
        'number': number,
        'html_url': f'https://github.com/{repo}/issues/{number}',
        'created_at': '2026-12-01T00:00:00Z',
        'author_association': 'NONE',
        'user': {'type': 'User', 'login': 'contributor'},
    }
    data.update(overrides)
    return data


def _comment(number, comment_id=101, repo='example/project', **overrides):
    data = {
        'html_url': f'https://github.com/{repo}/issues/{number}#issuecomment-{comment_id}',
        'created_at': '2026-12-03T00:00:00Z',
        'author_association': 'MEMBER',
        'user': {'type': 'User', 'login': 'maintainer'},
    }
    data.update(overrides)
    return data


class RepositoryHealthTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_human_repository_members_count_and_sample_is_bounded(self):
        now = datetime(2026, 12, 21, 5, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        with patch('contribmatch.services.repository_health.GitHubClient') as client:
            github = client.return_value.__aenter__.return_value
            github.get_repository = AsyncMock(return_value=_metadata('Example/Project'))
            github.recent_repository_issues = AsyncMock(return_value=[
                _issue(1, pull_request={}),
                _issue(2, html_url='https://GitHub.com/Example/Project/issues/2'),
                _issue(3),
                _issue(4),
            ])
            github.first_issue_comments = AsyncMock(side_effect=[
                ([_comment(2, 10, html_url='https://GitHub.com/Example/Project/issues/2#issuecomment-10')], True),
                ([
                    _comment(3, 11, user={'type': 'Bot', 'login': 'bot'}),
                    _comment(3, 12, user={'type': 'User', 'login': 'Contributor'}),
                    _comment(3, 13, author_association='CONTRIBUTOR'),
                ], True),
            ])
            signal = await observe('example/project', now)
            self.assertEqual(signal, {
                'recent_push': True,
                'sampled_issues': 2,
                'replied_within_week': 1,
                'observed_at': '2026-12-21T00:00:00Z',
                'sources': {
                    'repository_url': 'https://github.com/example/project',
                    'pushed_at': '2026-12-03T00:00:00Z',
                    'issues': [
                        {
                            'issue_url': 'https://github.com/example/project/issues/2',
                            'outcome': 'timely_member_reply',
                            'comments_coverage': 'complete',
                            'reply_url': 'https://github.com/example/project/issues/2#issuecomment-10',
                        },
                        {
                            'issue_url': 'https://github.com/example/project/issues/3',
                            'outcome': 'no_timely_member_reply_observed',
                            'comments_coverage': 'complete',
                            'reply_url': None,
                        },
                    ],
                },
            })
            self.assertEqual(github.first_issue_comments.await_count, 2)

    async def test_metadata_identity_and_flags_must_be_verified_before_reading_issues(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        invalid_payloads = [
            None,
            ['not', 'a', 'dict'],
            {},
            _metadata(full_name='other/project'),
            _metadata(full_name=None),
            _metadata(private=True),
            _metadata(private=None),
            _metadata(private=0),
            _metadata(archived=True),
            _metadata(archived='false'),
            _metadata(disabled=True),
            _metadata(disabled=None),
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                with patch('contribmatch.services.repository_health.GitHubClient') as client:
                    github = client.return_value.__aenter__.return_value
                    github.get_repository = AsyncMock(return_value=payload)
                    github.recent_repository_issues = AsyncMock(return_value=[])
                    github.first_issue_comments = AsyncMock(return_value=([], True))
                    self.assertIsNone(await observe('example/project', now))
                    github.recent_repository_issues.assert_not_awaited()
                    github.first_issue_comments.assert_not_awaited()

    async def test_malformed_nested_types_and_unhashable_fields_degrade_without_type_errors(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        malformed_issues = [
            None,
            'not-a-dict',
            _issue(True),
            _issue(0),
            _issue('2'),
            _issue(10, user=None),
            _issue(11, user=['list']),
            _issue(12, user='string'),
            _issue(13, user={'type': 'User', 'login': None}),
            _issue(14, user={'type': 'User', 'login': '   '}),
            _issue(15, user={'type': 'User', 'login': 42}),
            _issue(16, author_association=['NONE']),
            _issue(17, author_association={'role': 'NONE'}),
            _issue(18, created_at=None),
            _issue(19, created_at='2026-12-01T00:00:00'),
            _issue(20, created_at='2026-12-01T00:00:00+25:00'),
            _issue(21),
        ]
        malformed_comments = [
            None,
            'row',
            _comment(21, 1, user=None),
            _comment(21, 2, user=['list']),
            _comment(21, 3, user={'type': 'User', 'login': ''}),
            _comment(21, 4, user={'type': 'User', 'login': 99}),
            _comment(21, 5, user={'type': 'Unknown', 'login': 'maint'}),
            _comment(21, 6, author_association=['MEMBER']),
            _comment(21, 7, author_association={}),
            _comment(21, 8, created_at='not-a-timestamp'),
        ]
        with patch('contribmatch.services.repository_health.GitHubClient') as client:
            github = client.return_value.__aenter__.return_value
            github.get_repository = AsyncMock(return_value=_metadata(pushed_at=['invalid']))
            github.recent_repository_issues = AsyncMock(return_value=malformed_issues)
            github.first_issue_comments = AsyncMock(return_value=(malformed_comments, True))
            signal = await observe('example/project', now)
            self.assertEqual(signal, {
                'recent_push': False,
                'sampled_issues': 0,
                'replied_within_week': 0,
                'observed_at': '2026-12-21T00:00:00Z',
                'sources': {
                    'repository_url': 'https://github.com/example/project',
                    'pushed_at': None,
                    'issues': [{
                        'issue_url': 'https://github.com/example/project/issues/21',
                        'outcome': 'not_assessable',
                        'comments_coverage': 'partial',
                        'reply_url': None,
                    }],
                },
            })
            github.first_issue_comments.assert_awaited_once_with('example/project', 21)

    async def test_canonical_urls_deduplication_and_two_read_cap(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        issues = [
            _issue(1, html_url='https://github.com/other/project/issues/1'),
            _issue(2, html_url='https://github.com/example/project/pull/2'),
            _issue(3, html_url='https://user@github.com/example/project/issues/3'),
            _issue(4, html_url='https://github.com.evil.test/example/project/issues/4'),
            _issue(5, html_url='https://github.com/example/project/issues/5/extra'),
            _issue(6, html_url='https://github.com/example/project/issues/6?x=1'),
            _issue(7, html_url='http://github.com/example/project/issues/7'),
            _issue(8),
            _issue(8),  # duplicate number must not trigger a second comment read or count twice
            _issue(9),
            _issue(10),
        ]
        with patch('contribmatch.services.repository_health.GitHubClient') as client:
            github = client.return_value.__aenter__.return_value
            github.get_repository = AsyncMock(return_value=_metadata())
            github.recent_repository_issues = AsyncMock(return_value=issues)
            github.first_issue_comments = AsyncMock(side_effect=[
                ([
                    _comment(8, 1, html_url='https://github.com/example/project/issues/99#issuecomment-1'),
                    _comment(8, 2, html_url='https://github.com/other/project/issues/8#issuecomment-2'),
                    _comment(8, 3, html_url='https://github.com/example/project/issues/8#issuecomment-0'),
                    _comment(8, 4, html_url='https://github.com/example/project/issues/8#issuecomment-abc'),
                ], True),
                ([_comment(9, 5)], True),
            ])
            signal = await observe('example/project', now)
            self.assertEqual(signal, {
                'recent_push': True,
                'sampled_issues': 1,
                'replied_within_week': 1,
                'observed_at': '2026-12-21T00:00:00Z',
                'sources': {
                    'repository_url': 'https://github.com/example/project',
                    'pushed_at': '2026-12-03T00:00:00Z',
                    'issues': [
                        {
                            'issue_url': 'https://github.com/example/project/issues/8',
                            'outcome': 'not_assessable',
                            'comments_coverage': 'partial',
                            'reply_url': None,
                        },
                        {
                            'issue_url': 'https://github.com/example/project/issues/9',
                            'outcome': 'timely_member_reply',
                            'comments_coverage': 'complete',
                            'reply_url': 'https://github.com/example/project/issues/9#issuecomment-5',
                        },
                    ],
                },
            })
            self.assertEqual([call.args for call in github.first_issue_comments.await_args_list], [
                ('example/project', 8), ('example/project', 9),
            ])

    async def test_complete_incomplete_malformed_and_multiple_reply_provenance(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        cases = [
            # Complete empty list is an assessable negative sample.
            (([], True), (1, 0), 'no_timely_member_reply_observed', 'complete', None),
            # Incomplete or non-bool-True flags never count as negative.
            (([], False), (0, 0), 'not_assessable', 'partial', None),
            (([], 'false'), (0, 0), 'not_assessable', 'partial', None),
            (([], 1), (0, 0), 'not_assessable', 'partial', None),
            (([], None), (0, 0), 'not_assessable', 'partial', None),
            # Malformed row blocks negative conclusion even when complete=True.
            (([_comment(2, 1, html_url='https://github.com/other/project/issues/2#issuecomment-1')], True),
             (0, 0), 'not_assessable', 'partial', None),
            # Valid positive reply after malformed row on incomplete page stays positive with partial coverage.
            (([
                _comment(2, 1, html_url='https://github.com/other/project/issues/2#issuecomment-1'),
                _comment(2, 2),
            ], False), (1, 1), 'timely_member_reply', 'partial',
             'https://github.com/example/project/issues/2#issuecomment-2'),
            # Malformed row AFTER a valid reply still prevents a false complete-coverage label.
            (([
                _comment(2, 10),
                _comment(2, 11, user=None),
            ], True), (1, 1), 'timely_member_reply', 'partial',
             'https://github.com/example/project/issues/2#issuecomment-10'),
            # Multiple valid replies choose the first in response order; non-qualifying replies never become reply_url.
            (([
                _comment(2, 30, user={'type': 'Bot', 'login': 'ci-bot'}),
                _comment(2, 31, user={'type': 'User', 'login': 'Contributor'}),
                _comment(2, 32, created_at='2026-12-10T00:00:00Z'),
                _comment(2, 33),
                _comment(2, 34),
            ], True), (1, 1), 'timely_member_reply', 'complete',
             'https://github.com/example/project/issues/2#issuecomment-33'),
        ]
        for comment_response, expected_counts, expected_outcome, expected_coverage, expected_reply_url in cases:
            with self.subTest(comment_response=comment_response):
                with patch('contribmatch.services.repository_health.GitHubClient') as client:
                    github = client.return_value.__aenter__.return_value
                    github.get_repository = AsyncMock(return_value=_metadata())
                    github.recent_repository_issues = AsyncMock(return_value=[_issue(2)])
                    github.first_issue_comments = AsyncMock(return_value=comment_response)
                    signal = await observe('example/project', now)
                    self.assertEqual((signal['sampled_issues'], signal['replied_within_week']), expected_counts)
                    self.assertEqual(signal['sources']['issues'], [{
                        'issue_url': 'https://github.com/example/project/issues/2',
                        'outcome': expected_outcome,
                        'comments_coverage': expected_coverage,
                        'reply_url': expected_reply_url,
                    }])

    async def test_no_eligible_issues_reports_empty_issue_sources(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        with patch('contribmatch.services.repository_health.GitHubClient') as client:
            github = client.return_value.__aenter__.return_value
            github.get_repository = AsyncMock(return_value=_metadata())
            github.recent_repository_issues = AsyncMock(return_value=[
                _issue(1, pull_request={}),
                _issue(2, created_at='2026-12-20T00:00:00Z'),  # too recent (<7 days)
            ])
            github.first_issue_comments = AsyncMock(return_value=([], True))
            signal = await observe('example/project', now)
            self.assertEqual(signal, {
                'recent_push': True,
                'sampled_issues': 0,
                'replied_within_week': 0,
                'observed_at': '2026-12-21T00:00:00Z',
                'sources': {
                    'repository_url': 'https://github.com/example/project',
                    'pushed_at': '2026-12-03T00:00:00Z',
                    'issues': [],
                },
            })
            github.first_issue_comments.assert_not_awaited()

    async def test_exact_window_boundaries_and_future_or_reversed_timestamps(self):
        now = datetime(2026, 12, 21, 0, 0, 0, tzinfo=timezone.utc)

        # Push boundaries: exact 90 days (True + UTC), 90d+1s (False + verified old UTC),
        # future/naive/invalid (False + None).
        for pushed_at, expected_push, expected_pushed_iso in [
            ('2026-09-22T05:30:00+05:30', True, '2026-09-22T00:00:00Z'),
            ('2026-09-21T23:59:59Z', False, '2026-09-21T23:59:59Z'),
            ('2026-12-21T00:00:01Z', False, None),
            ('2026-12-20T00:00:00', False, None),
            ('2026-12-20T00:00:00+25:00', False, None),
        ]:
            with self.subTest(pushed_at=pushed_at):
                with patch('contribmatch.services.repository_health.GitHubClient') as client:
                    github = client.return_value.__aenter__.return_value
                    github.get_repository = AsyncMock(return_value=_metadata(pushed_at=pushed_at))
                    github.recent_repository_issues = AsyncMock(return_value=[])
                    signal = await observe('example/project', now)
                    self.assertEqual(signal['recent_push'], expected_push)
                    self.assertEqual(signal['sources']['pushed_at'], expected_pushed_iso)

        # Issue creation boundaries: 7d-1s (excluded), exact 7d (included), exact 90d (included),
        # 90d+1s (excluded), future (excluded).
        with patch('contribmatch.services.repository_health.GitHubClient') as client:
            github = client.return_value.__aenter__.return_value
            github.get_repository = AsyncMock(return_value=_metadata())
            github.recent_repository_issues = AsyncMock(return_value=[
                _issue(1, created_at='2026-12-14T00:00:01Z'),  # 6d23h59m59s -> excluded
                _issue(2, created_at='2026-12-14T00:00:00Z'),  # exact 7d -> included
                _issue(3, created_at='2026-09-22T00:00:00Z'),  # exact 90d -> included
                _issue(4, created_at='2026-09-21T23:59:59Z'),  # 90d+1s -> excluded
                _issue(5, created_at='2026-12-22T00:00:00Z'),  # future -> excluded
            ])
            github.first_issue_comments = AsyncMock(side_effect=[
                # Reply at exact 0s offset (same timestamp) -> timely
                ([_comment(2, 1, created_at='2026-12-14T00:00:00Z')], True),
                # Reply at exact 7d boundary with non-UTC offset (+05:30) -> timely
                ([_comment(3, 2, created_at='2026-09-29T05:30:00+05:30')], True),
            ])
            signal = await observe('example/project', now)
            self.assertEqual(signal, {
                'recent_push': True,
                'sampled_issues': 2,
                'replied_within_week': 2,
                'observed_at': '2026-12-21T00:00:00Z',
                'sources': {
                    'repository_url': 'https://github.com/example/project',
                    'pushed_at': '2026-12-03T00:00:00Z',
                    'issues': [
                        {
                            'issue_url': 'https://github.com/example/project/issues/2',
                            'outcome': 'timely_member_reply',
                            'comments_coverage': 'complete',
                            'reply_url': 'https://github.com/example/project/issues/2#issuecomment-1',
                        },
                        {
                            'issue_url': 'https://github.com/example/project/issues/3',
                            'outcome': 'timely_member_reply',
                            'comments_coverage': 'complete',
                            'reply_url': 'https://github.com/example/project/issues/3#issuecomment-2',
                        },
                    ],
                },
            })
            self.assertEqual([call.args for call in github.first_issue_comments.await_args_list], [
                ('example/project', 2), ('example/project', 3),
            ])

        # Reply 7d+1s (late -> valid negative), reversed (-1s -> invalid), future (now+1s -> invalid).
        for created_at, expected in [
            ('2026-12-08T00:00:01Z', (1, 0)),  # late but valid
            ('2026-11-30T23:59:59Z', (0, 0)),  # reversed before issue creation -> unassessable
            ('2026-12-21T00:00:01Z', (0, 0)),  # future after now -> unassessable
        ]:
            with self.subTest(reply_created_at=created_at):
                with patch('contribmatch.services.repository_health.GitHubClient') as client:
                    github = client.return_value.__aenter__.return_value
                    github.get_repository = AsyncMock(return_value=_metadata())
                    github.recent_repository_issues = AsyncMock(return_value=[_issue(2)])
                    github.first_issue_comments = AsyncMock(return_value=([_comment(2, 1, created_at=created_at)], True))
                    signal = await observe('example/project', now)
                    self.assertEqual((signal['sampled_issues'], signal['replied_within_week']), expected)

    async def test_integration_with_real_github_client_provenance_pagination_and_redirect(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        requests = []

        async def respond(request):
            requests.append(request.url.path)
            if request.url.path == '/repos/example/redirected':
                return httpx.Response(301, headers={'Location': 'https://api.github.com/repos/other/moved'})
            if request.url.path == '/repos/other/moved':
                return httpx.Response(200, json=_metadata('other/moved'))
            if request.url.path == '/repos/example/project':
                return httpx.Response(200, json=_metadata('Example/Project'))
            if request.url.path == '/repos/example/project/issues':
                return httpx.Response(200, json=[
                    _issue(1, html_url='https://github.com/other/project/issues/1'),
                    _issue(2),
                    _issue(3),
                    _issue(4),
                ])
            if request.url.path == '/repos/example/project/issues/2/comments':
                # Incomplete page (Link: next) without a timely reply -> not evaluated.
                return httpx.Response(
                    200,
                    json=[_comment(2, 10, user={'type': 'Bot', 'login': 'ci-bot'})],
                    headers={'Link': '<https://api.github.com/repos/example/project/issues/2/comments?page=2>; rel="next"'},
                )
            if request.url.path == '/repos/example/project/issues/3/comments':
                return httpx.Response(200, json=[_comment(3, 20), _comment(3, 21)])
            raise AssertionError(f'Unexpected request: {request.url}')

        def make_client(**options):
            return GitHubClient(transport=httpx.MockTransport(respond), **options)

        with patch('contribmatch.services.repository_health.GitHubClient', side_effect=make_client):
            self.assertIsNone(await observe('example/redirected', now))
            self.assertEqual(requests, ['/repos/example/redirected', '/repos/other/moved'])

            requests.clear()
            signal = await observe('example/project', now)
            self.assertEqual(signal, {
                'recent_push': True,
                'sampled_issues': 1,
                'replied_within_week': 1,
                'observed_at': '2026-12-21T00:00:00Z',
                'sources': {
                    'repository_url': 'https://github.com/example/project',
                    'pushed_at': '2026-12-03T00:00:00Z',
                    'issues': [
                        {
                            'issue_url': 'https://github.com/example/project/issues/2',
                            'outcome': 'not_assessable',
                            'comments_coverage': 'partial',
                            'reply_url': None,
                        },
                        {
                            'issue_url': 'https://github.com/example/project/issues/3',
                            'outcome': 'timely_member_reply',
                            'comments_coverage': 'complete',
                            'reply_url': 'https://github.com/example/project/issues/3#issuecomment-20',
                        },
                    ],
                },
            })
            self.assertEqual(requests, [
                '/repos/example/project',
                '/repos/example/project/issues',
                '/repos/example/project/issues/2/comments',
                '/repos/example/project/issues/3/comments',
            ])

    async def test_apply_repository_health_does_not_cache_rejected_observations_and_preserves_boost_and_cancellation(self):
        cache = GitHubReadCache(ttl=60, capacity=4, max_concurrent_loads=2)
        self.addAsyncCleanup(cache.close)

        def make_ranked():
            return [{
                'repo': 'example/project',
                'github_id': 1,
                'match_score': 0.5,
                'score_components': {'semantic': 0.5},
                'score_weights': {'semantic': 1.0},
                'explanation': 'Good match.',
            }]

        # Rejected (None) observation leaves scores/fields intact and is not cached.
        with patch('contribmatch.services.repository_health.observe', AsyncMock(return_value=None)) as mock_observe:
            original = make_ranked()
            result = await apply_repository_health(original, cache=cache)
            self.assertEqual(result, make_ranked())
            self.assertNotIn('repository_health', result[0])
            self.assertEqual(cache.entries, {})
            await apply_repository_health(make_ranked(), cache=cache)
            self.assertEqual(mock_observe.await_count, 2)

        # Legacy three-field mock passes through without fabricated timestamps/citations, applies exact boost,
        # and isolates cached dictionaries from caller mutation.
        valid_evidence = {'recent_push': True, 'sampled_issues': 2, 'replied_within_week': 1}
        with patch('contribmatch.services.repository_health.observe', AsyncMock(return_value=valid_evidence)) as mock_observe:
            boosted = await apply_repository_health(make_ranked(), cache=cache)
            expected_boost = 0.02 * 1.0 + 0.03 * 0.5
            self.assertAlmostEqual(boosted[0]['match_score'], 0.5 + 0.5 * expected_boost)
            self.assertEqual(boosted[0]['repository_health'], valid_evidence)
            self.assertNotIn('observed_at', boosted[0]['repository_health'])
            self.assertIn('The repository had a push in the past 90 days.', boosted[0]['explanation'])
            self.assertIn('Repository members replied within 7 days on 1 of 2 sampled issues.', boosted[0]['explanation'])
            boosted[0]['repository_health']['recent_push'] = False
            cached_again = await apply_repository_health(make_ranked(), cache=cache)
            self.assertTrue(cached_again[0]['repository_health']['recent_push'])
            self.assertEqual(mock_observe.await_count, 1)

        # Caller cancellation propagates and closes the underlying GitHubClient.
        entered = asyncio.Event()
        closed = False

        async def hang(_request):
            entered.set()
            await asyncio.Event().wait()

        def make_hanging_client(**options):
            client = GitHubClient(transport=httpx.MockTransport(hang), **options)
            orig_aclose = client.aclose

            async def tracked_aclose():
                nonlocal closed
                closed = True
                await orig_aclose()

            client.aclose = tracked_aclose
            return client

        with patch('contribmatch.services.repository_health.GitHubClient', side_effect=make_hanging_client):
            task = asyncio.create_task(apply_repository_health(make_ranked()))
            await asyncio.wait_for(entered.wait(), timeout=2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(closed)

    async def test_github_failure_leaves_rank_scores_intact(self):
        ranked = [{'repo': f'owner/repo{index}', 'github_id': index, 'match_score': .5}
                  for index in range(4)]
        with patch('contribmatch.services.repository_health.observe', side_effect=GitHubError('unavailable')) as check:
            self.assertEqual(await apply_repository_health(ranked), ranked)
            self.assertEqual(check.await_count, 2)

    async def test_saturated_and_closed_cache_preserve_scores_and_do_not_swallow_unexpected_errors(self):
        ranked = [{'repo': f'owner/repo{index}', 'github_id': index, 'match_score': .5}
                  for index in range(3)]
        cache = GitHubReadCache(ttl=60, capacity=1, max_concurrent_loads=1)
        self.addAsyncCleanup(cache.close)

        started = asyncio.Event()
        release = asyncio.Event()

        async def occupy():
            started.set()
            await release.wait()
            return {'recent_push': True, 'sampled_issues': 0, 'replied_within_week': 0}

        holder = asyncio.create_task(cache.get('other/repo', occupy, cache_if=lambda value: value is not None))
        await started.wait()

        try:
            with patch('contribmatch.services.repository_health.observe', new_callable=AsyncMock) as check:
                self.assertEqual(await apply_repository_health(ranked, cache=cache), ranked)
                check.assert_not_awaited()
        finally:
            release.set()
            await holder

        await cache.close()
        with patch('contribmatch.services.repository_health.observe', new_callable=AsyncMock) as check:
            self.assertEqual(await apply_repository_health(ranked, cache=cache), ranked)
            check.assert_not_awaited()

        fresh_cache = GitHubReadCache(ttl=60, capacity=2, max_concurrent_loads=2)
        self.addAsyncCleanup(fresh_cache.close)
        with patch('contribmatch.services.repository_health.observe', side_effect=RuntimeError('unexpected bug')):
            with self.assertRaises(RuntimeError):
                await apply_repository_health(ranked, cache=fresh_cache)
