"""Daily deltas for S130's lifetime mL counters, independent of the HA recorder."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

from .api import Water352Error
from .properties import as_number

COUNTERS = {"daily": "TotalPureWater", "daily_waste": "TotalWasteWater"}


def counter(value):
    n = as_number(value)
    return n if n is not None and 0 <= n <= 1e17 else None


def historical_value(payload, device, field, start, end):
    """Return the last reading in the requested interval for this device only."""
    if not isinstance(payload, dict) or not isinstance(payload.get("items"),list):
        return None
    found = {}
    for row in payload["items"]:
        if not isinstance(row,dict) or row.get("property",field) != field:
            continue
        if row.get("iotid",row.get("iotId",device)) != device:
            continue
        stamp = as_number(row.get("timestamp",row.get("modifytime")))
        if stamp is None or not start <= stamp <= end:
            continue
        value = row.get("data")
        if isinstance(value,str) and value.strip().startswith("{"):
            try:
                value = json.loads(value)
            except (ValueError,RecursionError):
                continue
        if isinstance(value,dict):
            value = value.get("value",value.get(field))
        if (number:=counter(value)) is not None:
            found[stamp] = number
    return found[max(found)] if found else None


class DailyMeters:
    """Persist each device/day independently, including incomplete first days."""

    def __init__(self,client):
        self.client = client
        self.records = {}
        self.store = None

    async def async_load(self, store):
        self.store = store
        self.records = await store.async_load() or {}

    async def async_update(self, device: str, raw: dict, now: datetime):
        old = self.records.get(device,{})
        day = now.date().isoformat()
        midnight = now.replace(hour=0,minute=0,second=0,microsecond=0,fold=0).timestamp()

        async def compute(key,field):
            current = counter(raw.get(field))
            if current is None:
                return None
            prev = old.get(key,{})
            if prev.get("date")==day:
                # Account for an unexpected reset only after a second low sample.
                result = dict(prev)
                if current < prev["last"]:
                    if "low" not in prev or current < prev["low"]:
                        result["low"] = current
                        return result
                    result["source"] = "reset_partial"
                    delta = current - prev["low"]
                else:
                    delta = current - prev["last"]
                result.pop("low",None)
                result["ml"] += delta
            else:
                base = None
                try:
                    async with asyncio.timeout(4):
                        base = await self.client.async_counter_before(device,field,int(midnight*1000))
                except (Water352Error, TimeoutError, OSError, ValueError):
                    pass
                source = "cloud_before_midnight"
                if base is None or base > current:
                    # A recent sample either side of midnight is accurate to one poll.
                    if (0 <= midnight-prev.get("at",0) <= 1000 and
                            now.timestamp()-midnight <= 1000 and prev["last"] <= current):
                        base,source = prev["last"],"midnight_poll"
                    else:
                        base,source = current,"first_sample_partial"
                result = {"date":day,"source":source,"ml":current-base}
            result.update(last=current,at=now.timestamp())
            return result

        fresh = await asyncio.gather(*(compute(k,v) for k,v in COUNTERS.items()))
        changed = dict(old)
        for key,record in zip(COUNTERS,fresh,strict=True):
            if record is not None:
                changed[key] = record
        self.records[device] = changed
        # Persist deltas immediately on HA shutdown; debounce ordinary flash writes.
        # No write for every idle poll. Save a recent sample just before midnight.
        substantive = any(
            any(r.get(k) != old.get(key,{}).get(k) for k in ("date","source","ml","last","low"))
            for key,r in changed.items()
        )
        if self.store is not None and (substantive or (now.hour==23 and now.minute>=44 and changed!=old)):
            self.store.async_delay_save(lambda:self.records,30)
        return {k:{"liters":round(v["ml"]/1000,6), "date":v["date"],"source":v["source"]}
                for k,v in zip(COUNTERS,fresh,strict=True) if v is not None}
