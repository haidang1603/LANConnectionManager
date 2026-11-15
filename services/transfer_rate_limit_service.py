"""
services/transfer_rate_limit_service.py - Phase 04 Token-Bucket transfer rate limiting
using decimal bytes/sec units (B/s, KB/s = 1000 B/s, MB/s = 1,000,000 B/s).
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Dict, Optional


class TokenBucket:
    """Thread-safe Token Bucket rate limiter (decimal bytes/second)."""

    def __init__(self, rate_bps: int):
        """Initialize bucket. `rate_bps <= 0` means unlimited."""
        self._lock = threading.Lock()
        self._rate_bps = max(0, int(rate_bps))
        self._capacity = float(max(self._rate_bps, 65536)) if self._rate_bps > 0 else 0.0
        self._tokens = self._capacity
        self._last_refill = time.monotonic()

    @property
    def rate_bps(self) -> int:
        with self._lock:
            return self._rate_bps

    def set_rate(self, rate_bps: int) -> None:
        with self._lock:
            self._rate_bps = max(0, int(rate_bps))
            self._capacity = float(max(self._rate_bps, 65536)) if self._rate_bps > 0 else 0.0
            self._tokens = min(self._tokens, self._capacity)
            self._last_refill = time.monotonic()

    def consume(
        self,
        num_bytes: int,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> bool:
        """Consume `num_bytes` tokens, sleeping in short intervals if needed.

        Returns False if cancelled before tokens became available, True otherwise.
        """
        if num_bytes <= 0:
            return True

        remaining = float(num_bytes)
        while remaining > 0:
            if cancel_check and cancel_check():
                return False

            with self._lock:
                if self._rate_bps <= 0:
                    return True
                now = time.monotonic()
                elapsed = max(0.0, now - self._last_refill)
                self._last_refill = now
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate_bps)

                if self._tokens >= remaining:
                    self._tokens -= remaining
                    return True

                if self._tokens > 0:
                    remaining -= self._tokens
                    self._tokens = 0.0

                wait_time = min(remaining / self._rate_bps, 0.05)

            time.sleep(max(0.002, wait_time))

        return True


class TransferRateLimitService:
    """Manages global and per-user TokenBucket rate limiters for concurrent transfers."""

    # Decimal unit multipliers
    UNIT_BPS = 1
    UNIT_KBPS = 1_000
    UNIT_MBPS = 1_000_000

    def __init__(self, global_rate_bps: int = 0):
        self._lock = threading.Lock()
        self._global_bucket = TokenBucket(global_rate_bps)
        self._user_buckets: Dict[str, TokenBucket] = {}

    def set_global_rate(self, rate_bps: int) -> None:
        self._global_bucket.set_rate(rate_bps)

    def get_user_bucket(self, user_id: Optional[int], direction: str, rate_bps: int) -> Optional[TokenBucket]:
        if user_id is None or rate_bps <= 0:
            return None
        key = f"{user_id}:{direction.upper()}"
        with self._lock:
            bucket = self._user_buckets.get(key)
            if bucket is None:
                bucket = TokenBucket(rate_bps)
                self._user_buckets[key] = bucket
            elif bucket.rate_bps != rate_bps:
                bucket.set_rate(rate_bps)
            return bucket

    def throttle(
        self,
        num_bytes: int,
        user_id: Optional[int] = None,
        direction: str = "UPLOAD",
        user_rate_bps: int = 0,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> bool:
        """Apply both per-user and global rate limits for a transfer chunk."""
        user_bucket = self.get_user_bucket(user_id, direction, user_rate_bps)
        if user_bucket is not None:
            if not user_bucket.consume(num_bytes, cancel_check=cancel_check):
                return False
        if self._global_bucket.rate_bps > 0:
            if not self._global_bucket.consume(num_bytes, cancel_check=cancel_check):
                return False
        return True

    def clear_user_buckets(self, user_id: int) -> None:
        with self._lock:
            for k in [k for k in self._user_buckets if k.startswith(f"{user_id}:")]:
                self._user_buckets.pop(k, None)
