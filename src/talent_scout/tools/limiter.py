"""Rate limiting, per-run call budget, and circuit breaker utilities."""

from __future__ import annotations

import threading
import time


class BudgetExceededError(RuntimeError):
    """Raised when a run exceeds its configured external API call budget."""


class CircuitOpenError(RuntimeError):
    """Raised when the circuit breaker opens after consecutive upstream failures."""


class TokenBucketLimiter:
    """Thread-safe token bucket rate limiter."""

    def __init__(self, rate_per_second: float = 1.0, capacity: int = 5) -> None:
        if rate_per_second <= 0 or capacity <= 0:
            raise ValueError("rate_per_second and capacity must be positive")
        self._rate = rate_per_second
        self._capacity = float(capacity)
        self._tokens = float(capacity)
        self._last_refill = time.monotonic()
        self._lock = threading.Lock()

    def acquire(self) -> float:
        """Acquire one token, sleeping if needed. Returns wait time in seconds."""
        waited = 0.0
        while True:
            with self._lock:
                now = time.monotonic()
                elapsed = now - self._last_refill
                if elapsed > 0:
                    self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                    self._last_refill = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return waited
                deficit = 1.0 - self._tokens
                sleep_for = deficit / self._rate
            time.sleep(sleep_for)
            waited += sleep_for


class CallBudget:
    """Tracks API calls within a single run and enforces a hard cap."""

    def __init__(self, max_calls: int = 10) -> None:
        self.max_calls = max_calls
        self.used_calls = 0
        self._lock = threading.Lock()

    def consume(self) -> None:
        with self._lock:
            if self.used_calls >= self.max_calls:
                raise BudgetExceededError(
                    f"Per-run API call budget exhausted ({self.used_calls}/{self.max_calls})"
                )
            self.used_calls += 1


class CircuitBreaker:
    """Simple consecutive-failure circuit breaker."""

    def __init__(self, failure_threshold: int = 3, reset_timeout: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self._failures = 0
        self._opened_at: float | None = None

    def check(self) -> None:
        if self._opened_at is None:
            return
        if time.monotonic() - self._opened_at >= self.reset_timeout:
            self._failures = 0
            self._opened_at = None
            return
        raise CircuitOpenError("Adzuna circuit breaker is open after repeated failures")

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self.failure_threshold:
            self._opened_at = time.monotonic()
