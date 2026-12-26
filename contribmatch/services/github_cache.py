"""Short-lived, process-local cache for anonymous GitHub reads."""

import asyncio
import math
import time
from collections import OrderedDict


class GitHubCacheUnavailable(RuntimeError):
    """Raised when the read cache is saturated or closing/closed."""


class GitHubReadCache:
    def __init__(self, ttl, capacity=128, clock=time.monotonic, *, max_concurrent_loads=4):
        if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not math.isfinite(ttl) or ttl <= 0:
            raise ValueError('ttl must be a finite positive number')
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity <= 0:
            raise ValueError('capacity must be a positive integer')
        if (isinstance(max_concurrent_loads, bool) or not isinstance(max_concurrent_loads, int)
                or max_concurrent_loads <= 0):
            raise ValueError('max_concurrent_loads must be a positive integer')
        self.ttl = ttl
        self.capacity = capacity
        self.max_concurrent_loads = min(capacity, max_concurrent_loads)
        self.clock = clock
        self.entries = OrderedDict()
        self.pending = {}
        self._semaphore = asyncio.Semaphore(self.max_concurrent_loads)
        self._closed = False
        self._closing_task = None

    async def get(self, key, load, *, cache_if):
        if self._closed:
            raise GitHubCacheUnavailable('GitHub read cache is closed')
        entry = self.entries.get(key)
        if entry is not None:
            expires, value = entry
            if self.clock() < expires:
                self.entries.move_to_end(key)
                return value
            del self.entries[key]

        task = self.pending.get(key)
        if task is None:
            if len(self.pending) >= self.capacity:
                raise GitHubCacheUnavailable('GitHub read cache is saturated')
            task = asyncio.create_task(self._load(key, load, cache_if))
            self.pending[key] = task
            task.add_done_callback(self._observe_failure)
        return await asyncio.shield(task)

    async def _load(self, key, load, cache_if):
        try:
            async with self._semaphore:
                if self._closed:
                    raise GitHubCacheUnavailable('GitHub read cache is closed')
                value = await load()
            if not self._closed and cache_if(value):
                self.entries[key] = (self.clock() + self.ttl, value)
                self.entries.move_to_end(key)
                while len(self.entries) > self.capacity:
                    self.entries.popitem(last=False)
            return value
        finally:
            if self.pending.get(key) is asyncio.current_task():
                self.pending.pop(key, None)

    @staticmethod
    def _observe_failure(task):
        # A disconnected caller may leave nobody awaiting this task.
        if not task.cancelled():
            task.exception()

    async def _close_pending(self):
        while self.pending:
            tasks = list(self.pending.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for key, task in list(self.pending.items()):
                if task.done():
                    self.pending.pop(key, None)
        self.entries.clear()

    async def close(self):
        self._closed = True
        self.entries.clear()
        if not self.pending and self._closing_task is None:
            return
        if self._closing_task is None:
            self._closing_task = asyncio.create_task(self._close_pending())
            self._closing_task.add_done_callback(self._observe_failure)
        if not self._closing_task.done():
            await asyncio.shield(self._closing_task)
