"""Tiny in-process login throttle (per process; move to Valkey when running multiple workers)."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException


class FailureLimiter:
    def __init__(self, max_failures: int = 5, window_seconds: int = 900) -> None:
        self.max, self.window = max_failures, window_seconds
        self._fails: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str) -> deque[float]:
        q, now = self._fails[key], time.monotonic()
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def check(self, key: str) -> None:
        if len(self._prune(key)) >= self.max:
            raise HTTPException(429, "Too many failed attempts. Try again later.")

    def fail(self, key: str) -> None:
        self._prune(key).append(time.monotonic())

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)


login_limiter = FailureLimiter()


# Account-security throttles (per process, like the login limiter).
register_limiter = FailureLimiter(max_failures=5, window_seconds=3600)      # every registration attempt counts; per client IP
forgot_limiter = FailureLimiter(max_failures=10, window_seconds=900)        # forgot-password requests per client IP
reset_limiter = FailureLimiter(max_failures=10, window_seconds=900)         # failed reset-token attempts per client IP
