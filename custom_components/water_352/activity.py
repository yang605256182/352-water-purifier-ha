"""Per-device activities inferred only from successful S130 cloud reads."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .daily import counter
from .properties import as_number

WORK_STATES = {0: "待机", 1: "制水", 2: "冲洗", 3: "等待制水"}
BINARY_SOURCES = {
    "WaterMaking": "WorkState",
    "Flushing": "WorkState",
    "WaterShortage": "WaterDepletionStatus",
}


def work_state(raw: Any) -> int | None:
    code = as_number(raw)
    return int(code) if code in WORK_STATES else None


def binary_value(key: str, raw: Any) -> bool | None:
    """Only used for the S130 fallback when the direct property is absent."""
    if key == "WaterShortage":
        code = int(raw) if isinstance(raw, bool) else as_number(raw)
        return code == 0 if code in (0, 1) else None
    state = work_state(raw)
    if state is None:
        return None
    return state == {"WaterMaking": 1, "Flushing": 2}[key]


@dataclass
class Activity:
    """Keep a baseline separate from cached states, write echoes and day boundaries."""

    label: str | None = None
    observed: datetime | None = None
    source: str | None = None
    count: int = 0
    delta_ml: float | None = None
    _work: int | None = None
    _pure: float | None = None
    _low: float | None = None

    def interrupt(self) -> None:
        """Do not assign consumption across an unobserved outage to a new use."""
        self._work = self._pure = self._low = None

    def _increase(self, raw: Any) -> float | None:
        current = counter(raw)
        old = self._pure
        if current is not None and old is not None and current < old:
            # Ignore a transient low sample. Two consistent lows rebase the counter.
            if self._low is None or current < self._low:
                self._low = current
                return None
            old = None
        self._pure = current
        self._low = None
        if current is None or old is None or current <= old:
            return None
        return current - old

    def observe(self, props: dict[str, Any], now: datetime) -> None:
        before, self._work = self._work, work_state(props.get("WorkState"))
        amount = self._increase(props.get("TotalPureWater"))
        parts = []
        fields = []
        if before is not None and self._work is not None and before != self._work:
            fields.append("WorkState")
            if self._work == 0 and before in (1, 2):
                parts.append(f"{WORK_STATES[before]}结束")
            else:
                parts.append({0: "进入待机", 1: "开始制水", 2: "开始冲洗", 3: "等待制水"}[self._work])
        if amount is not None:
            fields.append("TotalPureWater")
            parts.append(f"新增纯水 {amount:.12g} mL")
        if not parts:
            return
        self.count += 1
        self.delta_ml = amount
        self.source = "+".join(fields)
        self.observed = now
        # A text state distinguishes repeated equal volumes in HA Activity.
        self.label = f"{now:%H:%M:%S} {'，'.join(parts)}"
