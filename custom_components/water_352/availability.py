"""Bounded, per-device grace for transient 352 cloud read failures."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from .api import Water352ApiError, Water352ConnectionError

GRACE_SECONDS = 90
RETRY_DELAYS = (10, 30)


class EmptySnapshot(Water352ConnectionError):
    """No usable property was returned by the read endpoint."""


class MissingBinding(Water352ConnectionError):
    """Device missing from the current account listing."""


def failure_reason(exc: Exception) -> str:
    """Return only safe categories, never login responses or device IDs."""
    if isinstance(exc, MissingBinding):
        return "missing_binding"
    if isinstance(exc, EmptySnapshot):
        return "empty_properties"
    if isinstance(exc, Water352ApiError):
        # 2002 is ambiguous. Check the message rather than the code alone.
        message = exc.message.casefold()
        if any(x in message for x in (
            "device offline", "device is offline", "device_offline",
            "设备离线", "设备已离线", "设备不在线",
        )) or message.strip() == "offline":
            return "device_offline"
        if any(x in message for x in ("not bound", "unbound", "未绑定", "已解绑")):
            return "unbound"
        return "api_error"
    if isinstance(exc, (TimeoutError, Water352ConnectionError, OSError)):
        return "connection"
    return "read_error"


@dataclass(slots=True)
class ReadHealth:
    """Deadlines use a monotonic clock. Wall-clock timestamps are for diagnostics."""

    last_good: float | None = None
    deadline: float | None = None
    failures: int = 0
    failures_total: int = 0
    recovered: int = 0
    expired: int = 0
    last_problem: str | None = None
    last_code: int | None = None
    last_failure_at: str | None = None
    last_recovery_at: str | None = None

    def success(self, now: float) -> None:
        if self.failures:
            self.recovered += 1
            self.last_recovery_at = datetime.now(UTC).isoformat()
        self.failures = 0
        self.deadline = None
        self.last_good = now

    def fail(self, exc: Exception, stage: str, now: float, interval: int) -> None:
        reason = failure_reason(exc)
        self.failures += 1
        self.failures_total += 1
        self.last_problem = f"{stage}/{reason}"
        self.last_code = exc.code if isinstance(exc, Water352ApiError) else None
        self.last_failure_at = datetime.now(UTC).isoformat()
        if reason in ("device_offline", "unbound"):
            self.invalidate()
        elif self.last_good is not None and self.deadline is None:
            # A retry, a delayed poll or a manual refresh cannot renew this lease.
            self.deadline = min(now, self.last_good + interval) + GRACE_SECONDS
        if self.deadline is not None and self.deadline <= now:
            self.expire()

    def invalidate(self) -> None:
        self.last_good = self.deadline = None

    def expire(self) -> None:
        if self.deadline is not None:
            self.expired += 1
        self.invalidate()

    def diagnostics(self, now: float) -> dict:
        return {
            "using_cache": self.deadline is not None and now < self.deadline,
            "remaining_seconds": max(0, round(self.deadline - now, 1)) if self.deadline else 0,
            "consecutive_failures": self.failures,
            "total_failures": self.failures_total,
            "recoveries": self.recovered,
            "cache_expirations": self.expired,
            "last_reason": self.last_problem,
            "last_api_code": self.last_code,
            "last_failure_utc": self.last_failure_at,
            "last_recovery_utc": self.last_recovery_at,
        }
