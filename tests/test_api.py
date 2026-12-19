"""Tests for the 352 cloud client."""

from __future__ import annotations

import json
from typing import Any

import pytest

from custom_components.water_352.api import (
    Water352ApiError,
    Water352AuthError,
    Water352Client,
)
from tests.fakes import FakeBackend, FakeSession, default_device


def _body(call: dict[str, Any]) -> dict[str, Any]:
    raw = call.get("data")
    if isinstance(raw, bytes):
        raw = raw.decode()
    return json.loads(raw)


async def test_full_auth_chain_and_device_list() -> None:
    backend = FakeBackend()
    session = FakeSession(backend)
    client = Water352Client(session, "13800138000", "secret")

    devices = await client.async_list_devices()

    assert [device.iot_id for device in devices] == ["iot-device-1"]
    assert devices[0].name == "厨房净水器"
    assert devices[0].category == "WaterPurifier"
    assert backend.auth_count == 1
    assert len(backend.calls) == 4

    login, oa, create, listing = backend.calls
    assert login["url"] == "https://app.352air.com/api/v1/enduser/login"
    assert login["json"] == {"account": "13800138000", "password": "secret"}
    assert "ts" in login["headers"] and "sign" in login["headers"]

    assert oa["url"].startswith("https://sdk.openaccount.aliyun.com")
    assert "loginByOauthRequest=" in oa["url"]
    assert oa["headers"]["x-ca-signature"]

    create_body = _body(create)
    assert create_body["request"] == {"apiVer": "1.0.4"}
    assert create_body["params"]["request"]["authCode"] == "oa-sid"
    assert create_body["params"]["request"]["accountType"] == "OA_SESSION"
    assert "iotToken" not in create_body["request"]

    list_body = _body(listing)
    assert list_body["request"]["iotToken"] == "iot-token-1"
    assert list_body["params"] == {"pageNo": 1, "pageSize": 50}


async def test_session_is_reused_between_polls() -> None:
    backend = FakeBackend()
    client = Water352Client(FakeSession(backend), "13800138000", "secret")

    await client.async_list_devices()
    calls_after_login = len(backend.calls)

    await client.async_list_devices()

    assert backend.auth_count == 1
    assert len(backend.calls) == calls_after_login + 1


async def test_expired_iot_token_is_rebuilt_and_request_retried() -> None:
    backend = FakeBackend(property_failures=1)
    client = Water352Client(FakeSession(backend), "13800138000", "secret")
    await client.async_list_devices()

    properties = await client.async_get_properties("iot-device-1")

    assert properties["FinishedWaterTDS"] == 12
    assert backend.auth_count == 2


async def test_openaccount_falls_back_to_legacy_form_endpoint() -> None:
    backend = FakeBackend(oa_primary_fails=True)
    client = Water352Client(FakeSession(backend), "13800138000", "secret")

    devices = await client.async_list_devices()

    assert [device.iot_id for device in devices] == ["iot-device-1"]
    legacy_calls = [
        call
        for call in backend.calls
        if call["url"].startswith("https://living-account.")
    ]
    assert len(legacy_calls) == 1
    assert legacy_calls[0]["data"].startswith(b"loginByOauthRequest=")
    assert "?" not in legacy_calls[0]["url"]


async def test_offline_device_does_not_trigger_reauth() -> None:
    backend = FakeBackend(offline=True)
    client = Water352Client(FakeSession(backend), "13800138000", "secret")
    await client.async_list_devices()

    with pytest.raises(Water352ApiError) as err:
        await client.async_get_properties("iot-device-1")

    assert err.value.code == 2002
    assert backend.auth_count == 1


async def test_bad_password_raises_auth_error() -> None:
    backend = FakeBackend(bad_password="wrong")
    client = Water352Client(FakeSession(backend), "13800138000", "wrong")

    with pytest.raises(Water352AuthError):
        await client.async_login()


async def test_set_properties_payload() -> None:
    backend = FakeBackend()
    client = Water352Client(FakeSession(backend), "13800138000", "secret")

    await client.async_set_properties("iot-device-1", {"ChildLockSwitch": 1})

    assert backend.set_calls == [
        {"iotId": "iot-device-1", "items": {"ChildLockSwitch": 1}}
    ]


async def test_device_list_pagination() -> None:
    devices = [
        {
            **default_device(),
            "iotId": f"iot-device-{index}",
            "deviceName": f"device-{index}",
        }
        for index in range(51)
    ]
    backend = FakeBackend(devices=devices, page_size=50)
    client = Water352Client(FakeSession(backend), "13800138000", "secret")

    result = await client.async_list_devices()

    assert len(result) == 51
    assert backend.page_requests == [1, 2]
