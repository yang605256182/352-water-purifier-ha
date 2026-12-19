"""Pure helpers for 352 water-purifier thing-model properties.

This module intentionally has no Home Assistant imports so it can be unit
tested (and reused by ``tools/probe.py``) without a Home Assistant runtime.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping
from typing import Any

# ---------------------------------------------------------------------------
# Canonical property catalogue
#
# Maps the canonical identifier used by this integration to alternate names
# seen in different 352 thing models.  Entity descriptions only use the
# canonical key; lookups fall back to the aliases below and, finally, to a
# case-insensitive match.
# ---------------------------------------------------------------------------

SENSOR_PROPERTIES: dict[str, tuple[str, ...]] = {
    "RawWaterTDS": ("RawTDS", "InputTDS", "RawWaterTds", "InWaterTDS", "RawTDSValue"),
    "FinishedWaterTDS": (
        "PureWaterTDS",
        "OutputTDS",
        "FinishedTDS",
        "OutWaterTDS",
        "PureTDS",
        "FinishedWaterTds",
    ),
    "WaterTemperature": ("WaterTemp", "CurrentWaterTemperature", "WaterTdsTemperature"),
    "HotWaterTemperature": ("HotWaterTemp", "HeatingTemperature", "HotTemperature"),
    "ColdWaterTemperature": ("ColdWaterTemp", "CoolTemperature"),
    "SetTemperature": ("SetTemp", "TargetTemperature", "TemperatureSet", "SettingTemperature"),
    "KeepWarmTemperature": ("KeepWarmTemp", "WarmTemperatureSet", "KeepTemperature"),
    "RawWaterTemperature": ("RawWaterTemp", "InWaterTemperature"),
    "AmbientTemperature": ("EnvironmentTemperature", "RoomTemperature", "AmbientTemp"),
    "TotalPureWater": (
        "TotalWater",
        "TotalPureWaterVolume",
        "TotalWaterVolume",
        "CumulativePureWater",
        "TotalPurifiedWater",
    ),
    "FilterLifeTimePercent_1": (
        "FilterLifePercent_1",
        "Filter1LifePercent",
        "FilterLifeTimePercent1",
    ),
    "FilterLifeTimePercent_2": (
        "FilterLifePercent_2",
        "Filter2LifePercent",
        "FilterLifeTimePercent2",
    ),
    "FilterLifeTimePercent_3": (
        "FilterLifePercent_3",
        "Filter3LifePercent",
        "FilterLifeTimePercent3",
    ),
    "FilterLifeTimePercent_4": (
        "FilterLifePercent_4",
        "Filter4LifePercent",
        "FilterLifeTimePercent4",
    ),
    "FilterLifeTimeDays_1": (
        "FilterLifeTime_1",
        "FilterLifeDay_1",
        "FilterDays_1",
        "FilterRemainingDays_1",
    ),
    "FilterLifeTimeDays_2": (
        "FilterLifeTime_2",
        "FilterLifeDay_2",
        "FilterDays_2",
        "FilterRemainingDays_2",
    ),
    "FilterLifeTimeDays_3": (
        "FilterLifeTime_3",
        "FilterLifeDay_3",
        "FilterDays_3",
        "FilterRemainingDays_3",
    ),
    "FilterLifeTimeDays_4": (
        "FilterLifeTime_4",
        "FilterLifeDay_4",
        "FilterDays_4",
        "FilterRemainingDays_4",
    ),
    "WaterLevel": (
        "surplusWater",
        "WaterBoxLevel",
        "TankLevel",
        "WaterLevelPercent",
        "WaterBoxPercent",
    ),
    "WiFI_RSSI": ("WiFi_RSSI", "WifiRssi", "RSSI", "WifiSignal", "WIFIRSSI"),
    "ErrorCode": ("FaultCode", "WarningCode", "Error", "ErrCode"),
}

BINARY_SENSOR_PROPERTIES: dict[str, tuple[str, ...]] = {
    "WaterShortage": ("WaterShortageStatus", "LackWater", "NoWater", "WaterLack"),
    "LeakWater": ("Leakage", "LeakStatus", "WaterLeak", "LeakWaterStatus"),
    "FilterExpired": ("FilterExpire", "FilterExpiredStatus", "FilterEnd"),
    "WaterMaking": ("MakingWater", "WaterProduction", "WaterMakingStatus"),
    "Heating": ("HeatingStatus", "IsHeating"),
    "KeepWarm": ("KeepWarmStatus", "IsKeepWarm"),
    "Flushing": ("FlushStatus", "IsFlushing"),
}

SWITCH_PROPERTIES: dict[str, tuple[str, ...]] = {
    "ChildLockSwitch": ("ChildLock", "ChildLockStatus", "LockSwitch"),
    "PowerSwitch": ("Power", "PowerStatus"),
    "HeatingSwitch": ("HeatingEnable", "EnableHeating"),
    "KeepWarmSwitch": ("KeepWarmEnable", "EnableKeepWarm"),
    "UVSwitch": ("UV", "UVEnable", "UvSwitch", "UvEnable"),
    "SterilizationSwitch": ("Sterilization", "SterilizeSwitch", "DisinfectionSwitch"),
    "NightModeSwitch": ("NightMode", "NightSwitch"),
    "VoiceSwitch": ("Voice", "VoiceEnable", "SoundSwitch"),
    "SmartModeSwitch": ("SmartMode", "SmartSwitch"),
    "AutoFlushSwitch": ("AutoFlush", "AutoFlushEnable"),
}

NUMBER_PROPERTIES: dict[str, tuple[str, ...]] = {
    "SetTemperature": SENSOR_PROPERTIES["SetTemperature"],
    "KeepWarmTemperature": SENSOR_PROPERTIES["KeepWarmTemperature"],
}

ALL_PROPERTIES: dict[str, tuple[str, ...]] = {
    **SENSOR_PROPERTIES,
    **BINARY_SENSOR_PROPERTIES,
    **SWITCH_PROPERTIES,
    **NUMBER_PROPERTIES,
}

# Properties that are pure transport noise and should never become entities.
SUPPRESSED_PROPERTY_KEYS = frozenset(
    {
        "timestamp",
        "time",
        "gmtModified",
        "lastUpdated",
        "updateTime",
        "version",
    }
)


def _alias_map() -> dict[str, tuple[str, ...]]:
    aliases: dict[str, tuple[str, ...]] = {}
    for key, values in ALL_PROPERTIES.items():
        aliases[key] = tuple(dict.fromkeys((key, *values)))
    return aliases


PROPERTY_ALIASES = _alias_map()

KNOWN_PROPERTY_KEYS = frozenset(
    key for values in PROPERTY_ALIASES.values() for key in values
)


def property_keys(key: str) -> tuple[str, ...]:
    """Return the canonical key followed by every accepted alias."""
    return PROPERTY_ALIASES.get(key, (key,))


def find_value(data: Mapping[str, Any], key: str) -> tuple[str | None, Any]:
    """Find ``key`` in a property map, returning ``(actual_key, value)``.

    Exact matches win, then documented aliases, then a case-insensitive match.
    ``(None, None)`` means the device did not report the property.
    """
    if key in data:
        return key, data[key]
    for alias in PROPERTY_ALIASES.get(key, ()):
        if alias in data:
            return alias, data[alias]
    wanted = {name.casefold() for name in property_keys(key)}
    for actual, value in data.items():
        if isinstance(actual, str) and actual.casefold() in wanted:
            return actual, value
    return None, None


def get_value(data: Mapping[str, Any], key: str, default: Any = None) -> Any:
    """Return a canonical property value or ``default``."""
    _, value = find_value(data, key)
    return default if value is None else value


def has_property(data: Mapping[str, Any], key: str) -> bool:
    """Return whether any canonical name/alias for ``key`` is present."""
    actual, _ = find_value(data, key)
    return actual is not None


def normalize_properties(raw: Any) -> dict[str, Any]:
    """Unwrap Aliyun ``{"value": ...}`` property envelopes."""
    if isinstance(raw, list):
        return _properties_from_list(raw)
    if not isinstance(raw, Mapping):
        return {}

    for key in ("properties", "propertyList", "items"):
        nested = raw.get(key)
        if isinstance(nested, Mapping) and key == "properties":
            raw = nested
            break
        if isinstance(nested, list):
            from_list = _properties_from_list(nested)
            if from_list:
                return from_list

    normalized: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            continue
        if isinstance(value, Mapping):
            for wrapper in ("value", "Value", "val"):
                if wrapper in value:
                    value = value[wrapper]
                    break
        normalized[key] = value
    return normalized


def _properties_from_list(items: Iterable[Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for item in items:
        if not isinstance(item, Mapping):
            continue
        identifier = (
            item.get("identifier")
            or item.get("name")
            or item.get("key")
        )
        if not isinstance(identifier, str) or not identifier:
            continue
        value = item.get("value", item.get("Value"))
        normalized[identifier] = value
    return normalized


# ---------------------------------------------------------------------------
# Value conversion
# ---------------------------------------------------------------------------


def as_number(value: Any) -> float | None:
    """Convert a cloud value to a finite float, or ``None``."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def as_int(value: Any) -> int | None:
    """Convert a cloud value to an int, or ``None``."""
    number = as_number(value)
    return None if number is None else round(number)


def as_tds(value: Any) -> int | float | None:
    """TDS is reported in ppm and is normally an integer."""
    number = as_number(value)
    if number is None or number < 0 or number == 65535:
        return None
    return round(number) if number.is_integer() else round(number, 1)


def as_temperature(value: Any) -> float | None:
    """Convert a temperature in °C, filtering the 0xFFFF sentinel."""
    number = as_number(value)
    if number is None or number == 65535 or not -40 <= number <= 150:
        return None
    return round(number, 1)


def as_percentage(value: Any) -> float | None:
    """Convert a 0..100 percentage, or ``None`` when out of range."""
    number = as_number(value)
    if number is None or not 0 <= number <= 100:
        return None
    return round(number, 1)


def as_rssi(value: Any) -> int | None:
    """WiFi RSSI in dBm; positive values are not signal strengths."""
    number = as_number(value)
    if number is None or number >= 0 or number < -150:
        return None
    return round(number)


def as_total_liters(value: Any) -> float | None:
    """352 reports cumulative pure water in millilitres; expose litres."""
    number = as_number(value)
    if number is None or number < 0 or number == 65535:
        return None
    return round(number / 1000, 3)


def as_error_code(value: Any) -> int | str | None:
    """Error code may be numeric or a short string."""
    number = as_number(value)
    if number is not None:
        return int(number) if number.is_integer() else number
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


def as_bool(value: Any) -> bool | None:
    """Interpret common cloud boolean encodings."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().casefold()
    if text in {"1", "true", "on", "yes", "open", "opened", "enable", "enabled"}:
        return True
    if text in {"0", "false", "off", "no", "close", "closed", "disable", "disabled"}:
        return False
    return None


def json_scalar(value: Any) -> str | int | float | None:
    """Make an arbitrary property value usable as a sensor state."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)[:255]
    except (TypeError, ValueError):
        return str(value)


def coerce_service_value(value: str | int | float | bool) -> Any:
    """Turn the text input of ``water_352.set_property`` into a typed value."""
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    lowered = text.casefold()
    if lowered in {"true", "on", "yes"}:
        return 1
    if lowered in {"false", "off", "no"}:
        return 0
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    if text[:1] in {"{", "["}:
        try:
            return json.loads(text)
        except ValueError:
            pass
    return text


# ---------------------------------------------------------------------------
# Device metadata helpers
# ---------------------------------------------------------------------------


def parse_online(status: Any, *, default: bool = True) -> bool:
    """Parse the binding-list status field."""
    if status is None:
        return default
    if isinstance(status, bool):
        return status
    text = str(status).strip().casefold()
    if text in {"1", "true", "online", "connected", "on"}:
        return True
    if text in {"0", "false", "offline", "disconnected", "off"}:
        return False
    return default


def device_display_name(item: Mapping[str, Any]) -> str:
    """Best friendly name from an account binding record."""
    for key in ("nickname", "deviceNickname", "alias"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()

    product = _first_text(item, ("productName", "productModel", "model")) or "352 净水器"
    device_name = _first_text(item, ("deviceName", "deviceId"))
    if device_name:
        if re.fullmatch(r"[0-9A-Fa-f:.-]{12,}", device_name):
            compact = re.sub(r"[^0-9A-Fa-f]", "", device_name)
            return f"{product} {compact[-4:]}"
        return device_name
    return product


def device_model(item: Mapping[str, Any]) -> str:
    """Return the model/product name shown on the device card."""
    return (
        _first_text(item, ("productModel", "model", "productName", "categoryKey"))
        or "352"
    )


def device_category(item: Mapping[str, Any]) -> str:
    """Return the thing-model category key."""
    return _first_text(item, ("categoryKey", "category", "thingType", "categoryName")) or ""


def device_firmware(item: Mapping[str, Any]) -> str | None:
    """Return a firmware version when the cloud exposes one."""
    return _first_text(item, ("firmwareVersion", "fwVersion", "swVersion", "version"))


def _first_text(item: Mapping[str, Any], keys: Iterable[str]) -> str | None:
    for key in keys:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


_WATER_HINTS = (
    "water",
    "净水",
    "净饮",
    "饮水",
    "纯水",
    "drink",
    "purif",
)
_NON_WATER_HINTS = (
    "airpurif",
    "air purif",
    "humidif",
    "加湿",
    "净化器",
    "fan",
)


def is_water_device(category: str, name: str = "") -> bool:
    """Heuristically decide whether a binding record is a water device."""
    text = f"{category} {name}".casefold()
    if any(hint in text for hint in _NON_WATER_HINTS):
        return False
    return any(hint in text for hint in _WATER_HINTS)


def is_probably_water_device(category: str, name: str = "") -> bool:
    """Like :func:`is_water_device`, but unknown categories are accepted.

    This keeps the config flow usable when 352 adds a new ``categoryKey`` that
    this integration has not seen yet.
    """
    if not category.strip():
        return True
    return is_water_device(category, name)


def prettify_property(key: str) -> str:
    """Turn ``FilterLifeTimePercent_1`` into ``Filter Life Time Percent 1``."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", key)
    return re.sub(r"[_\-.]+", " ", spaced).strip() or key


def extract_tsl_properties(info: Any) -> set[str]:
    """Extract property identifiers from a ``/thing/info/get`` response."""
    if isinstance(info, str):
        try:
            info = json.loads(info)
        except ValueError:
            return set()

    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            properties = node.get("properties")
            if isinstance(properties, list):
                for prop in properties:
                    if isinstance(prop, Mapping):
                        identifier = prop.get("identifier") or prop.get("name") or prop.get("key")
                        if isinstance(identifier, str) and identifier:
                            found.add(identifier)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(info)
    return found


def mask_account(account: str) -> str:
    """Mask a phone/account for UI and diagnostics."""
    text = str(account)
    if len(text) <= 4:
        return "****"
    if len(text) <= 7:
        return f"{text[:2]}***{text[-2:]}"
    return f"{text[:3]}****{text[-2:]}"


def mask_identifier(value: str) -> str:
    """Mask a cloud device identifier for diagnostics."""
    text = str(value)
    if len(text) <= 8:
        return "****"
    return f"{text[:4]}…{text[-4:]}"


def unknown_property_keys(data: Mapping[str, Any]) -> set[str]:
    """Return observed properties that no catalog entry/alias covers."""
    return {
        key
        for key in data
        if isinstance(key, str)
        and key not in KNOWN_PROPERTY_KEYS
        and key not in SUPPRESSED_PROPERTY_KEYS
    }
