"""Shared fakes for the 352 cloud client tests."""

from __future__ import annotations

import json
from typing import Any


class FakeResponse:
    """Minimal aiohttp response used with ``async with``."""

    def __init__(
        self,
        status: int = 200,
        payload: Any | None = None,
        *,
        text: str | None = None,
    ) -> None:
        self.status = status
        self.payload = {} if payload is None else payload
        self._text = text

    async def text(self) -> str:
        if self._text is not None:
            return self._text
        return json.dumps(self.payload, ensure_ascii=False)

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False


class FakeSession:
    """Minimal aiohttp ClientSession replacement."""

    def __init__(self, handler) -> None:
        self.handler = handler
        self.requests: list[dict[str, Any]] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"url": url, **kwargs})
        return self.handler(url, kwargs)


class FakeBackend:
    """Route-aware fake of the 352 + Aliyun clouds."""

    def __init__(
        self,
        devices: list[dict[str, Any]] | None = None,
        properties: dict[str, Any] | None = None,
        *,
        property_failures: int = 0,
        offline: bool = False,
        bad_password: str | None = None,
        page_size: int | None = None,
        oa_primary_fails: bool = False,
    ) -> None:
        self.devices = devices or [default_device()]
        self.properties = properties or default_properties()
        self.property_failures = property_failures
        self.offline = offline
        self.bad_password = bad_password
        self.page_size = page_size
        self.oa_primary_fails = oa_primary_fails
        self.calls: list[dict[str, Any]] = []
        self.auth_count = 0
        self.set_calls: list[dict[str, Any]] = []
        self.page_requests: list[int] = []

    def __call__(self, url: str, kwargs: dict[str, Any]) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})

        if url.endswith("/api/v1/enduser/login"):
            body = kwargs.get("json") or {}
            if self.bad_password and body.get("password") == self.bad_password:
                return FakeResponse(
                    200, {"code": 1001, "msg": "account or password error"}
                )
            return FakeResponse(
                200, {"code": 0, "data": {"access_token": "access-token"}}
            )

        if url.startswith("https://sdk.openaccount.aliyun.com"):
            if self.oa_primary_fails:
                return FakeResponse(
                    400, {"code": 400, "message": "unsupported oauth client"}
                )
            return FakeResponse(
                200,
                {"data": {"data": {"loginSuccessResult": {"sid": "oa-sid"}}}},
            )

        if url.startswith("https://living-account."):
            return FakeResponse(200, {"data": {"sid": "legacy-sid"}})

        if "createSessionByAuthCode" in url:
            self.auth_count += 1
            return FakeResponse(
                200,
                {
                    "code": 200,
                    "data": {
                        "iotToken": f"iot-token-{self.auth_count}",
                        "iotTokenExpire": 72000,
                    },
                },
            )

        if "listBindingByAccount" in url:
            body = _body(kwargs)
            page = int(body["params"].get("pageNo", 1))
            self.page_requests.append(page)
            if self.page_size is None:
                return FakeResponse(200, {"code": 200, "data": {"data": self.devices}})
            start = (page - 1) * self.page_size
            chunk = self.devices[start : start + self.page_size]
            return FakeResponse(200, {"code": 200, "data": {"data": chunk}})

        if "properties/get" in url:
            if self.property_failures > 0:
                self.property_failures -= 1
                return FakeResponse(
                    200, {"code": 401, "message": "iot token expired"}
                )
            if self.offline:
                return FakeResponse(
                    200, {"code": 2002, "message": "device offline"}
                )
            return FakeResponse(200, {"code": 200, "data": self.properties})

        if "properties/set" in url:
            body = _body(kwargs)
            self.set_calls.append(body["params"])
            return FakeResponse(200, {"code": 200, "data": {}})

        if "thing/info/get" in url:
            return FakeResponse(
                200,
                {
                    "code": 200,
                    "data": {
                        "properties": [
                            {"identifier": "RawWaterTDS"},
                            {"identifier": "ChildLockSwitch"},
                        ]
                    },
                },
            )

        raise AssertionError(f"Unexpected URL: {url}")


def _body(kwargs: dict[str, Any]) -> dict[str, Any]:
    raw = kwargs.get("data")
    if isinstance(raw, bytes):
        raw = raw.decode()
    return json.loads(raw)


def default_device() -> dict[str, Any]:
    return {
        "iotId": "iot-device-1",
        "productKey": "pk-1",
        "deviceName": "device-1",
        "nickname": "厨房净水器",
        "productName": "352 S130",
        "categoryKey": "WaterPurifier",
        "status": 1,
    }


def default_properties() -> dict[str, Any]:
    return {
        "RawWaterTDS": {"value": 180},
        "FinishedWaterTDS": {"value": 12},
        "WaterTemperature": {"value": 24.5},
        "TotalPureWater": {"value": 123456},
        "FilterLifeTimePercent_1": {"value": 88},
        "FilterLifeTimePercent_2": {"value": 47},
        "ChildLockSwitch": {"value": 0},
        "WiFi_RSSI": {"value": -55},
    }
