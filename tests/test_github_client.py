import asyncio
import unittest

import httpx

from contribmatch.services.github_client import GitHubClient, GitHubError, GitHubRateLimitError


class GitHubClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_timeline_retains_the_first_page_if_the_last_page_times_out(self):
        events = [{'event': 'cross-referenced'}]
        calls = []

        async def respond(request):
            calls.append(request.url.params.get('page', '1'))
            if calls[-1] == '1':
                url = 'https://api.github.com/repos/o/r/issues/1/timeline'
                return httpx.Response(200, json=events, headers={
                    'Link': f'<{url}?page=2>; rel="next", <{url}?page=4>; rel="last"',
                })
            await asyncio.Event().wait()

        async with GitHubClient(token='', transport=httpx.MockTransport(respond)) as client:
            self.assertEqual(await client.issue_timeline('o/r', 1, timeout=0.05), (events, False))
        self.assertEqual(calls, ['1', '4'])

    async def test_pagination_filters_prs_before_limit_and_deduplicates(self):
        requests = []

        def handler(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(200, json=[{'id': 1, 'pull_request': {}}, {'id': 2}],
                    headers={'Link': '<https://api.github.com/repos/o/r/issues?page=2>; rel="next"'})
            self.assertEqual(request.url.params['page'], '2')
            return httpx.Response(200, json=[{'id': 2}, {'id': 3}, {'id': 4}])

        async with GitHubClient(token='', transport=httpx.MockTransport(handler)) as client:
            self.assertEqual(await client.get_issues('o/r', limit=2), [{'id': 2}, {'id': 3}])
        self.assertEqual(len(requests), 2)

    async def test_incremental_state_and_public_lookups(self):
        def handler(request):
            if request.url.path.endswith('/issues'):
                self.assertEqual(request.url.params['state'], 'all')
                self.assertEqual(request.url.params['direction'], 'asc')
                self.assertIn('since', request.url.params)
                return httpx.Response(200, json=[{'id': 1, 'state': 'closed'}])
            if request.url.path.endswith('/repos'):
                return httpx.Response(200, json=[{'id': 7}])
            return httpx.Response(200, json={'id': 7})

        async with GitHubClient(token='', transport=httpx.MockTransport(handler)) as client:
            self.assertEqual((await client.get_issues('o/r', since='2026-01-01T00:00:00Z'))[0]['state'], 'closed')
            self.assertEqual(await client.get_user('o'), {'id': 7})
            self.assertEqual(await client.get_repository('o/r'), {'id': 7})
            self.assertEqual(await client.get_user_repos('o'), [{'id': 7}])

    async def test_retry_after_is_respected(self):
        now, waits, calls = [100.0], [], []

        async def sleep(seconds):
            waits.append(seconds)
            now[0] += seconds

        def handler(request):
            calls.append(request)
            return (httpx.Response(429, headers={'Retry-After': '3'}) if len(calls) == 1
                    else httpx.Response(200, json={'id': 1}))

        async with GitHubClient(token='', transport=httpx.MockTransport(handler),
                                sleep=sleep, clock=lambda: now[0]) as client:
            await client.get_user('o')
        self.assertEqual(waits, [3])
        self.assertEqual(len(calls), 2)

    async def test_primary_rate_limit_does_not_retry_early(self):
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(403, headers={'X-RateLimit-Remaining': '0', 'X-RateLimit-Reset': '200'})

        async with GitHubClient(token='', transport=httpx.MockTransport(handler), clock=lambda: 100) as client:
            with self.assertRaises(GitHubRateLimitError) as caught:
                await client.get_user('o')
            self.assertEqual(caught.exception.retry_after, 101)
            with self.assertRaises(GitHubRateLimitError):
                await client.get_user('o')
        self.assertEqual(len(calls), 1)

    async def test_secondary_limit_without_header_requires_minute(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(403, json={'message': 'secondary rate limit'}))
        async with GitHubClient(token='', transport=transport) as client:
            with self.assertRaises(GitHubRateLimitError) as caught:
                await client.get_user('o')
            self.assertGreaterEqual(caught.exception.retry_after, 60)

    async def test_transient_retries_are_bounded(self):
        waits, calls = [], []

        async def sleep(seconds):
            waits.append(seconds)

        def handler(request):
            calls.append(request)
            if len(calls) == 1:
                raise httpx.ConnectError('network unavailable', request=request)
            return httpx.Response(503)

        async with GitHubClient(token='', transport=httpx.MockTransport(handler), sleep=sleep) as client:
            with self.assertRaisesRegex(GitHubError, 'HTTP 503'):
                await client.get_user('o')
        self.assertEqual(len(calls), 3)
        self.assertEqual(waits, [1, 2])

    async def test_auth_error_is_not_retried_or_leaked(self):
        calls = []

        def handler(request):
            calls.append(request)
            self.assertEqual(request.headers['Authorization'], 'Bearer secret')
            return httpx.Response(401, json={'message': 'secret'})

        async with GitHubClient(token='secret', transport=httpx.MockTransport(handler)) as client:
            with self.assertRaisesRegex(GitHubError, '^GitHub returned HTTP 401$'):
                await client.get_user('o')
        self.assertEqual(len(calls), 1)

    async def test_untrusted_pagination_and_redirect_are_blocked(self):
        for headers, status, data in [
            ({'Link': '<https://evil.example/issues>; rel="next"'}, 200, []),
            ({'Location': 'https://evil.example/repos'}, 301, None),
        ]:
            calls = []

            def handler(request):
                calls.append(request)
                return httpx.Response(status, headers=headers, json=data)

            async with GitHubClient(token='secret', transport=httpx.MockTransport(handler)) as client:
                with self.assertRaises(GitHubError):
                    await client.get_issues('o/r')
            self.assertEqual(len(calls), 1)

    async def test_same_origin_redirect_and_cycle_guard(self):
        calls = []

        def handler(request):
            calls.append(request)
            if len(calls) == 1:
                return httpx.Response(301, headers={'Location': '/repositories/1/issues'})
            return httpx.Response(200, json=[{'id': 1}])

        async with GitHubClient(token='', transport=httpx.MockTransport(handler)) as client:
            self.assertEqual(await client.get_issues('o/r'), [{'id': 1}])
        self.assertEqual(calls[-1].url.path, '/repositories/1/issues')

    async def test_zero_limit_and_input_validation(self):
        def handler(request):
            self.fail('Invalid inputs should not issue requests')

        async with GitHubClient(token='', transport=httpx.MockTransport(handler)) as client:
            self.assertEqual(await client.get_issues('o/r', limit=0), [])
            for repo in ('bad', '../repo', 'o/r?token=x'):
                with self.assertRaises(ValueError):
                    await client.get_issues(repo)
            with self.assertRaises(ValueError):
                await client.get_issues('o/r', since='yesterday')
            with self.assertRaises(ValueError):
                await client.get_issues('o/r', limit=-1)

    async def test_malformed_response_is_explicit(self):
        for data in ({'unexpected': True}, ['bad item']):
            async with GitHubClient(token='', transport=httpx.MockTransport(
                    lambda r: httpx.Response(200, json=data))) as client:
                with self.assertRaises(GitHubError):
                    await client.get_issues('o/r')


if __name__ == '__main__':
    unittest.main()
