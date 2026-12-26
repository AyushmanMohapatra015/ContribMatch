import asyncio
import unittest
from unittest.mock import AsyncMock

from contribmatch.services.github_cache import GitHubCacheUnavailable, GitHubReadCache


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

    async def test_constructor_validation_and_backwards_compatible_defaults(self):
        default_cache = GitHubReadCache(10)
        self.addAsyncCleanup(default_cache.close)
        self.assertEqual((default_cache.ttl, default_cache.capacity, default_cache.max_concurrent_loads), (10, 128, 4))

        small_cache = GitHubReadCache(ttl=10, capacity=1)
        self.addAsyncCleanup(small_cache.close)
        self.assertEqual(small_cache.max_concurrent_loads, 1)

        for bad_ttl in (0, -1, float('inf'), float('nan'), True, '10'):
            with self.assertRaises(ValueError):
                GitHubReadCache(bad_ttl)
        for bad_capacity in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                GitHubReadCache(10, capacity=bad_capacity)
        for bad_limit in (0, -2, False, 2.5):
            with self.assertRaises(ValueError):
                GitHubReadCache(10, max_concurrent_loads=bad_limit)

    async def test_capacity_and_concurrency_limits_bound_work_and_keep_hits_and_coalescing(self):
        clock = [0]
        cache = GitHubReadCache(ttl=10, capacity=3, clock=lambda: clock[0], max_concurrent_loads=2)
        self.addAsyncCleanup(cache.close)

        started = {key: asyncio.Event() for key in ('k1', 'k2', 'k3', 'k4')}
        release = {key: asyncio.Event() for key in ('k1', 'k2', 'k3', 'k4')}
        calls = {'k1': 0, 'k2': 0, 'k3': 0, 'k4': 0}
        active = 0
        max_active = 0

        def make_loader(key):
            async def load():
                nonlocal active, max_active
                calls[key] += 1
                active += 1
                max_active = max(max_active, active)
                started[key].set()
                try:
                    await release[key].wait()
                    return f'val:{key}'
                finally:
                    active -= 1
            return load

        t1 = asyncio.create_task(cache.get('k1', make_loader('k1'), cache_if=bool))
        t2 = asyncio.create_task(cache.get('k2', make_loader('k2'), cache_if=bool))
        await asyncio.gather(started['k1'].wait(), started['k2'].wait())

        t3 = asyncio.create_task(cache.get('k3', make_loader('k3'), cache_if=bool))
        await asyncio.sleep(0)
        self.assertEqual(len(cache.pending), 3)
        self.assertEqual(active, 2)
        self.assertFalse(started['k3'].is_set())

        # Saturation rejects new distinct key without invoking loader.
        with self.assertRaises(GitHubCacheUnavailable):
            await cache.get('k4', make_loader('k4'), cache_if=bool)
        self.assertEqual(calls['k4'], 0)

        # Coalescing on both active and queued keys still succeeds at capacity.
        t1_join = asyncio.create_task(cache.get('k1', make_loader('k1'), cache_if=bool))
        t3_join = asyncio.create_task(cache.get('k3', make_loader('k3'), cache_if=bool))

        # Releasing k1 frees one semaphore slot so queued k3 starts.
        release['k1'].set()
        self.assertEqual(await t1, 'val:k1')
        self.assertEqual(await t1_join, 'val:k1')
        await started['k3'].wait()
        self.assertEqual(max_active, 2)

        # Saturate pending again with k4 (queued); valid cache hit on k1 still works without loading.
        t4 = asyncio.create_task(cache.get('k4', make_loader('k4'), cache_if=bool))
        await asyncio.sleep(0)
        self.assertEqual(len(cache.pending), 3)
        self.assertEqual(await cache.get('k1', make_loader('k1'), cache_if=bool), 'val:k1')
        self.assertEqual(calls['k1'], 1)

        release['k2'].set()
        release['k3'].set()
        release['k4'].set()
        self.assertEqual(await asyncio.gather(t2, t3, t3_join, t4), ['val:k2', 'val:k3', 'val:k3', 'val:k4'])
        self.assertEqual(max_active, 2)
        self.assertEqual(calls, {'k1': 1, 'k2': 1, 'k3': 1, 'k4': 1})
        self.assertEqual(cache.pending, {})

    async def test_waiter_cancellation_while_queued_preserves_shared_load(self):
        cache = GitHubReadCache(ttl=10, capacity=2, max_concurrent_loads=1)
        self.addAsyncCleanup(cache.close)

        k1_started = asyncio.Event()
        k1_release = asyncio.Event()
        k2_calls = 0

        async def load_k1():
            k1_started.set()
            await k1_release.wait()
            return 'v1'

        async def load_k2():
            nonlocal k2_calls
            k2_calls += 1
            return 'v2'

        t1 = asyncio.create_task(cache.get('k1', load_k1, cache_if=bool))
        await k1_started.wait()

        t2_a = asyncio.create_task(cache.get('k2', load_k2, cache_if=bool))
        t2_b = asyncio.create_task(cache.get('k2', load_k2, cache_if=bool))
        await asyncio.sleep(0)
        self.assertEqual(k2_calls, 0)

        # Cancel first waiter before k2 acquires a concurrency slot.
        t2_a.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await t2_a

        k1_release.set()
        self.assertEqual(await t1, 'v1')
        self.assertEqual(await t2_b, 'v2')
        self.assertEqual(k2_calls, 1)
        self.assertEqual(cache.pending, {})

    async def test_loader_error_rejected_value_and_predicate_error_release_capacity_and_permits(self):
        cache = GitHubReadCache(ttl=10, capacity=1, max_concurrent_loads=1)
        self.addAsyncCleanup(cache.close)

        with self.assertRaises(RuntimeError):
            await cache.get('k', AsyncMock(side_effect=RuntimeError('boom')), cache_if=bool)
        self.assertEqual(cache.pending, {})
        self.assertEqual(cache.entries, {})

        rejected = await cache.get('k', AsyncMock(return_value='skip'), cache_if=lambda _: False)
        self.assertEqual(rejected, 'skip')
        self.assertEqual(cache.pending, {})
        self.assertEqual(cache.entries, {})

        def bad_predicate(_value):
            raise ValueError('bad predicate')

        with self.assertRaises(ValueError):
            await cache.get('k', AsyncMock(return_value='value'), cache_if=bad_predicate)
        self.assertEqual(cache.pending, {})
        self.assertEqual(cache.entries, {})

        # Neither capacity nor semaphore permit leaked; a fresh load succeeds and caches.
        fresh = AsyncMock(return_value='ok')
        self.assertEqual(await cache.get('k', fresh, cache_if=bool), 'ok')
        self.assertEqual(await cache.get('k', fresh, cache_if=bool), 'ok')
        self.assertEqual(fresh.await_count, 1)

    async def test_close_is_terminal_idempotent_cancels_active_and_queued_and_blocks_racing_gets(self):
        cache = GitHubReadCache(ttl=10, capacity=3, max_concurrent_loads=1)
        await cache.get('cached', AsyncMock(return_value='hit'), cache_if=bool)

        k1_started = asyncio.Event()
        cleanup_entered = asyncio.Event()
        allow_cleanup = asyncio.Event()
        k2_loader = AsyncMock(return_value='never')
        racing_loader = AsyncMock(return_value='never')

        async def load_k1():
            k1_started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleanup_entered.set()
                await allow_cleanup.wait()

        t1 = asyncio.create_task(cache.get('k1', load_k1, cache_if=bool))
        await k1_started.wait()
        t2 = asyncio.create_task(cache.get('k2', k2_loader, cache_if=bool))
        await asyncio.sleep(0)

        close1 = asyncio.create_task(cache.close())
        close2 = asyncio.create_task(cache.close())
        await cleanup_entered.wait()

        # Terminal state is visible before shutdown finishes; hits and new gets both fail immediately.
        with self.assertRaises(GitHubCacheUnavailable):
            await cache.get('cached', racing_loader, cache_if=bool)
        with self.assertRaises(GitHubCacheUnavailable):
            await cache.get('k3', racing_loader, cache_if=bool)
        self.assertEqual(racing_loader.await_count, 0)

        allow_cleanup.set()
        await asyncio.gather(close1, close2)

        with self.assertRaises(asyncio.CancelledError):
            await t1
        with self.assertRaises(asyncio.CancelledError):
            await t2
        self.assertEqual(k2_loader.await_count, 0)
        self.assertEqual(cache.entries, {})
        self.assertEqual(cache.pending, {})

        # Repeated close is idempotent and cache remains closed.
        await cache.close()
        with self.assertRaises(GitHubCacheUnavailable):
            await cache.get('k4', racing_loader, cache_if=bool)
        self.assertEqual(racing_loader.await_count, 0)
