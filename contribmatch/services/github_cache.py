"""Short-lived, process-local cache for anonymous GitHub reads."""

import asyncio
import time
from collections import OrderedDict


class GitHubReadCache:
    def __init__(self, ttl, capacity=128, clock=time.monotonic):
        self.ttl = ttl
        self.capacity = capacity
        self.clock = clock
        self.entries = OrderedDict()
        self.pending = {}

    async def get(self, key, load, *, cache_if):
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
                return await load()
            task = asyncio.create_task(self._load(key, load, cache_if))
            self.pending[key] = task
            task.add_done_callback(self._observe_failure)
        return await asyncio.shield(task)

    async def _load(self, key, load, cache_if):
        try:
            value = await load()
            if cache_if(value):
                self.entries[key] = (self.clock() + self.ttl, value)
                if len(self.entries) > self.capacity:
                    self.entries.popitem(last=False)
            return value
        finally:
            self.pending.pop(key, None)

    @staticmethod
    def _observe_failure(task):
        # A disconnected caller may leave nobody awaiting this task.
        if not task.cancelled():
            task.exception()

    async def close(self):
        tasks = list(self.pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.pending.clear()
        self.entries.clear()
