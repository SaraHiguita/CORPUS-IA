"""In-memory sliding-window rate limiter.

Limitation (documented in ARQUITECTURA.md): state is per process. With several
backend processes it must move to shared storage.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        """Registers a hit. Returns False when the limit is exceeded."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window_seconds:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self._hits) > 50_000:  # bound memory under abuse
                self._prune(now, window_seconds)
            return True

    def _prune(self, now: float, window_seconds: int) -> None:
        for k in [k for k, q in self._hits.items() if not q or q[-1] <= now - window_seconds]:
            del self._hits[k]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()
