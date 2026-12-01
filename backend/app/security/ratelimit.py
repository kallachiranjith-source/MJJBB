"""Simple in-process sliding-window rate limiter (per client IP + route group).

Adequate for a single API process. When the API is scaled horizontally, move this to Redis.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float):
        self.limit = limit
        self.window = window_seconds
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and q[0] < now - self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, "rate limit exceeded")
        q.append(now)
        if len(self.hits) > 10_000:  # bound memory
            for k in [k for k, v in self.hits.items() if not v][:5000]:
                del self.hits[k]


login_limiter = RateLimiter(limit=10, window_seconds=300)
api_limiter = RateLimiter(limit=600, window_seconds=60)


async def limit_api(request: Request) -> None:
    api_limiter.check(request.client.host if request.client else "unknown")


async def limit_login(request: Request) -> None:
    login_limiter.check(request.client.host if request.client else "unknown")
