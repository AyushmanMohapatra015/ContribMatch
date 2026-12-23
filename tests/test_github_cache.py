import asyncio
import unittest
from unittest.mock import AsyncMock

from contribmatch.services.github_cache import GitHubReadCache


class GitHubReadCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_load_survives_caller_cancellation_and_expires(self):
        clock = [0]
        cache = GitHubReadCache(ttl=10, clock=lambda: clock[0])
        self.addAsyncCleanup(cache.close)
        started = asyncio.Event()
        release = asyncio.Event()

        async def load():
            started.set()
            await release.wait()
            return 'public'

        loader = AsyncMock(side_effect=load)
        task = asyncio.create_task(cache.get('repo', loader, cache_if=bool))
        await started.wait()
        other = asyncio.create_task(cache.get('repo', loader, cache_if=bool))
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        release.set()
        self.assertEqual(await other, 'public')
        self.assertEqual(await cache.get('repo', loader, cache_if=bool), 'public')
        self.assertEqual(loader.await_count, 1)
        clock[0] = 10
        self.assertEqual(await cache.get('repo', loader, cache_if=bool), 'public')
        self.assertEqual(loader.await_count, 2)

    async def test_errors_are_retryable_and_capacity_evicts_old_entries(self):
        cache = GitHubReadCache(ttl=10, capacity=1)
        self.addAsyncCleanup(cache.close)
        load = AsyncMock(side_effect=[RuntimeError('failed'), 'first', 'second', 'refetched'])
        with self.assertRaises(RuntimeError):
            await cache.get('first', load, cache_if=bool)
        self.assertEqual(await cache.get('first', load, cache_if=bool), 'first')
        await cache.get('second', load, cache_if=bool)
        self.assertEqual(await cache.get('first', load, cache_if=bool), 'refetched')
