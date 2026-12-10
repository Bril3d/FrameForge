from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from typing import Any


class SlidingWindowRateLimiter:
    """Sliding-window rate limiter using Redis sorted sets with bounded in-memory fallback."""

    def __init__(
        self,
        *,
        window_seconds: int = 60,
        max_tracked_keys: int = 10_000,
    ) -> None:
        self._window_seconds = window_seconds
        self._max_tracked_keys = max_tracked_keys
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def check_and_consume(
        self,
        *,
        key: str,
        limit: int,
        redis_pool: Any | None = None,
    ) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds) for the given bucket key."""
        if redis_pool is not None:
            try:
                now_ms = int(time.time() * 1000)
                window_start_ms = now_ms - (self._window_seconds * 1000)
                redis_key = f"ff:rl:{key}"
                async with redis_pool.pipeline(transaction=True) as pipe:
                    pipe.zremrangebyscore(redis_key, 0, window_start_ms)
                    pipe.zcard(redis_key)
                    results = await pipe.execute()
                current_count = int(results[1])
                if current_count >= limit:
                    return False, max(1, self._window_seconds // 2)
                async with redis_pool.pipeline(transaction=True) as pipe:
                    pipe.zadd(redis_key, {f"{now_ms}-{current_count}": now_ms})
                    pipe.expire(redis_key, self._window_seconds + 5)
                    await pipe.execute()
                return True, 0
            except Exception:
                # Fail open to local in-memory limiter if Redis hiccups rather than crashing API.
                pass

        now = time.monotonic()
        cutoff = now - self._window_seconds
        async with self._lock:
            if len(self._buckets) >= self._max_tracked_keys and key not in self._buckets:
                oldest_key = next(iter(self._buckets))
                del self._buckets[oldest_key]
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(self._window_seconds - (now - bucket[0])) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0
