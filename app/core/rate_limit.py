"""Simple in-memory rate limiting (per process). For production, use Redis + middleware."""
from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock
from typing import DefaultDict, Tuple


class SlidingWindowRateLimiter:
    """Fixed window per key: max `limit` calls per `window_seconds`."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._buckets: DefaultDict[str, list[float]] = defaultdict(list)

    def allow(self, key: str, *, limit: int, window_seconds: int = 60) -> Tuple[bool, int]:
        """
        Returns (allowed, remaining_in_window).
        """
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._buckets[key]
            bucket[:] = [t for t in bucket if t > cutoff]
            remaining = limit - len(bucket)
            if len(bucket) >= limit:
                return False, 0
            bucket.append(now)
            return True, remaining - 1


incident_register_limiter = SlidingWindowRateLimiter()
