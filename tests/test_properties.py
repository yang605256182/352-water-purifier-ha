"""Tests for the pure property/device helpers."""

from __future__ import annotations

from custom_components.water_352.properties import (
    as_bool,
    as_error_code,
    as_percentage,
    as_rssi,
    as_tds,
    as_temperature,
    as_total_liters,
    coerce_service_value,
    device_display_name,
    extract_tsl_properties,
    find_value,
    is_probably_water_device,
    is_water_device,
    normalize_properties,
    property_keys,
    unknown_property_keys,
)


def test_normalize_properties_unwraps_value_envelopes() -> None:
    raw = {
        "RawWaterTDS": {"value": 180, "time": 1},
        "FinishedWaterTDS": {"Value": 12},
        "ChildLockSwitch": 0,
        "Odd": {"nested": True},
    }

    assert normalize_properties(raw) == {
        "RawWaterTDS": 180,
        "FinishedWaterTDS": 12,
        "ChildLockSwitch": 0,
        "Odd": {"nested": True},
    }
    assert normalize_properties(None) == {}
    assert normalize_properties(
        {
            "propertyList": [
                {"identifier": "RawWaterTDS", "value": 180},
                {"identifier": "WaterTemperature", "value": 24.5},
            ]
        }
    ) == {"RawWaterTDS": 180, "WaterTemperature": 24.5}


def test_find_value_alias_and_case_insensitive_fallback() -> None:
    assert find_value({"PureWaterTDS": 9}, "FinishedWaterTDS") == (
        "PureWaterTDS",
        9,
    )
    assert find_value({"rawwatertds": 200}, "RawWaterTDS") == (
        "rawwatertds",
        200,
    )
    assert find_value({}, "RawWaterTDS") == (None, None)
    assert "PureWaterTDS" in property_keys("FinishedWaterTDS")


def test_value_conversion_filters_sentinels() -> None:
    assert as_tds("120") == 120
    assert as_tds(65535) is None
    assert as_tds(-1) is None
    assert as_temperature(25.55) == 25.6
    assert as_temperature(65535) is None
    assert as_percentage(101) is None
    assert as_percentage(47.5) == 47.5
    assert as_rssi(-55) == -55
    assert as_rssi(0) is None
    assert as_total_liters(123456) == 123.456
    assert as_error_code(0) == 0
    assert as_error_code("E3") == "E3"


def test_bool_and_service_value_coercion() -> None:
    assert as_bool(1) is True
    assert as_bool("off") is False
    assert as_bool(None) is None
    assert as_bool("unexpected") is None

    assert coerce_service_value("1") == 1
    assert coerce_service_value("1.5") == 1.5
    assert coerce_service_value("true") == 1
    assert coerce_service_value("false") == 0
    assert coerce_service_value("hello") == "hello"


def test_water_device_detection() -> None:
    assert is_water_device("WaterPurifier", "厨房净水器")
    assert is_water_device("WaterDispenser", "C925H")
    assert not is_water_device("AirPurifier", "352 X83")
    assert not is_water_device("Humidifier", "352 H70")
    assert is_probably_water_device("", "unknown model")
    assert not is_probably_water_device("AirPurifier", "352 X83")


def test_device_display_name() -> None:
    assert (
        device_display_name(
            {"nickname": "厨房", "productName": "352 S130"}
        )
        == "厨房"
    )
    assert (
        device_display_name(
            {"productName": "352 S130", "deviceName": "00:95:69:D7:9B:FE"}
        )
        == "352 S130 9BFE"
    )
    assert (
        device_display_name(
            {"productName": "352 S130", "deviceName": "kitchen-1"}
        )
        == "kitchen-1"
    )


def test_extract_tsl_properties_from_nested_and_json_payloads() -> None:
    payload = {
        "data": {
            "thingModel": {
                "properties": [
                    {"identifier": "RawWaterTDS"},
                    {"identifier": "ChildLockSwitch"},
                ]
            }
        }
    }
    assert extract_tsl_properties(payload) == {
        "RawWaterTDS",
        "ChildLockSwitch",
    }

    assert extract_tsl_properties(
        '{"properties": [{"name": "WaterTemperature"}]}'
    ) == {"WaterTemperature"}
    assert extract_tsl_properties("not json") == set()


def test_unknown_property_keys_excludes_catalogue_and_noise() -> None:
    data = {
        "RawWaterTDS": 1,
        "PureWaterTDS": 2,
        "ChildLockSwitch": 0,
        "NewModelFlag": True,
        "timestamp": 123,
    }

    assert unknown_property_keys(data) == {"NewModelFlag"}
