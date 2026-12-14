"""In-memory token-bucket rate limiting per client key."""
import threading
import time
from typing import Dict, Tuple


class TokenBucketLimiter:
    def __init__(self, per_hour: int, burst: int) -> None:
        self.per_hour = max(1, per_hour)
        self.burst = max(1, burst)
        self.rate_per_second = self.per_hour / 3600.0
        self._buckets: Dict[str, Tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: float = None) -> Tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        now = time.time() if now is None else now
        with self._lock:
            tokens, last = self._buckets.get(key, (float(self.burst), now))
            elapsed = max(0.0, now - last)
            tokens = min(float(self.burst), tokens + elapsed * self.rate_per_second)
            if tokens >= 1.0:
                self._buckets[key] = (tokens - 1.0, now)
                return True, 0
            deficit = 1.0 - tokens
            retry_after = max(1, int(deficit / self.rate_per_second) + 1)
            self._buckets[key] = (tokens, now)
            return False, retry_after

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
