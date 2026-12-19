"""Tests for binding-record parsing."""

from __future__ import annotations

from custom_components.water_352.api import parse_devices


def test_parse_devices_nested_and_deduplicated() -> None:
    payload = {
        "code": 200,
        "data": {
            "data": [
                {
                    "iotId": "iot-1",
                    "productKey": "pk",
                    "deviceName": "00:95:69:D7:9B:FE",
                    "nickname": "厨房净水器",
                    "productName": "352 S130",
                    "categoryKey": "WaterPurifier",
                    "status": "1",
                },
                {
                    "iotId": "iot-1",
                    "productName": "duplicate",
                },
            ]
        },
    }

    devices = parse_devices(payload)

    assert len(devices) == 1
    device = devices[0]
    assert device.iot_id == "iot-1"
    assert device.name == "厨房净水器"
    assert device.model == "352 S130"
    assert device.online is True


def test_parse_devices_offline_and_flat_list() -> None:
    devices = parse_devices(
        [
            {
                "iotId": "iot-2",
                "productName": "352 C925H",
                "categoryKey": "WaterPurifier",
                "status": "0",
            }
        ]
    )

    assert len(devices) == 1
    assert devices[0].online is False


def test_parse_devices_empty_payload() -> None:
    assert parse_devices({}) == []
    assert parse_devices({"code": 200, "data": {}}) == []
