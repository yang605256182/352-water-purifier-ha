"""Unofficial 352Life cloud client.

The 352 cloud is an Aliyun "Living Link" deployment.  The authentication
chain implemented here was derived from public reverse-engineering notes for
the 352Life Android app:

1. ``POST https://app.352air.com/api/v1/enduser/login`` -> 352 access token
2. OpenAccount ``loginbyoauth`` (authCode = 352 access token) -> OA session id
3. ``/account/createSessionByAuthCode`` -> Aliyun IoT token (~20 h)
4. ``/uc/listBindingByAccount`` -> bound devices
5. ``/thing/properties/get|set`` -> thing-model properties

Nothing here is officially supported by 352.  The endpoints or app
credentials can change without notice.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import formatdate
from typing import Any
from urllib.parse import quote, quote_plus

import aiohttp

from .const import (
    ALI_APP_KEY,
    ALI_APP_SECRET,
    API_BASE_URL,
    APP_ID_352,
    IOT_CREATE_SESSION,
    IOT_DEVICE_LIST,
    IOT_GATEWAY_HOST,
    IOT_PROPERTIES_GET,
    IOT_PROPERTIES_SET,
    IOT_THING_INFO,
    OA_HOST,
    OA_LEGACY_HOST,
    OA_LOGIN_PATH,
    USER_AGENT_352,
    USER_AGENT_GATEWAY,
)
from .properties import (
    device_category,
    device_display_name,
    device_firmware,
    device_model,
    normalize_properties,
    parse_online,
)

_LOGGER = logging.getLogger(__name__)

JSON_CONTENT_TYPE = "application/json; charset=utf-8"
OCTET_CONTENT_TYPE = "application/octet-stream; charset=utf-8"
FORM_CONTENT_TYPE = "application/x-www-form-urlencoded; charset=UTF-8"

DEFAULT_TIMEOUT = 20
IOT_TOKEN_DEFAULT_TTL = 20 * 3600
IOT_TOKEN_REFRESH_MARGIN = 300

_AUTH_CODES = {401, 403, 2459, 26101, 26102}
_AUTH_HINTS = (
    "token",
    "session",
    "identity",
    "login",
    "expired",
    "unauthorized",
    "forbidden",
)


class Water352Error(Exception):
    """Base error for the 352 cloud client."""


class Water352AuthError(Water352Error):
    """The account credentials or the cloud session are no longer valid."""


class Water352ConnectionError(Water352Error):
    """The cloud could not be reached or returned an invalid response."""


class Water352ApiError(Water352Error):
    """The cloud rejected an API call."""

    def __init__(self, code: int, message: str, *, path: str = "") -> None:
        self.code = code
        self.message = message
        self.path = path
        super().__init__(f"{path or 'API'} failed with code {code}: {message}")


@dataclass(slots=True)
class Device:
    """A device bound to the 352 account."""

    iot_id: str
    product_key: str = ""
    device_name: str = ""
    name: str = ""
    model: str = ""
    category: str = ""
    online: bool = True
    firmware_version: str | None = None
    supported_properties: set[str] = field(default_factory=set)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_binding(cls, item: Mapping[str, Any]) -> Device:
        iot_id = str(item.get("iotId", "")).strip()
        return cls(
            iot_id=iot_id,
            product_key=str(item.get("productKey") or ""),
            device_name=str(item.get("deviceName") or ""),
            name=device_display_name(item),
            model=device_model(item),
            category=device_category(item),
            online=parse_online(item.get("status"), default=True),
            firmware_version=device_firmware(item),
            raw=dict(item),
        )


# ---------------------------------------------------------------------------
# Signature helpers
# ---------------------------------------------------------------------------


def build_gateway_headers(
    *,
    path: str,
    query: Mapping[str, Any] | None = None,
    body: bytes | None = None,
    content_type: str,
    accept: str = JSON_CONTENT_TYPE,
    app_key: str = ALI_APP_KEY,
    app_secret: str = ALI_APP_SECRET,
    now: datetime | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    """Build signed Aliyun API Gateway headers.

    The signature follows the public API Gateway algorithm:

    ``POST\\nAccept\\nContent-MD5\\nContent-Type\\nDate\\n
    {sorted x-ca-* headers}\\n{path}[?{sorted raw query}]``

    Query values are signed in their original (URL-decoded) form and are
    URL-encoded only when the request URL is constructed.
    """
    query = query or {}
    moment = now or datetime.now(UTC)
    timestamp = str(int(moment.timestamp() * 1000))
    date_header = formatdate(moment.timestamp(), usegmt=True)
    nonce = nonce or str(uuid.uuid4())
    content_md5 = base64.b64encode(hashlib.md5(body).digest()).decode() if body else ""

    signed_headers = {
        "x-ca-key": app_key,
        "x-ca-nonce": nonce,
        "x-ca-timestamp": timestamp,
    }
    canonical_headers = "".join(
        f"{key}:{value}\n" for key, value in sorted(signed_headers.items())
    )
    canonical_query = "&".join(
        f"{key}={value}"
        for key, value in sorted(query.items())
        if value is not None and value != ""
    )
    string_to_sign = (
        f"POST\n{accept}\n{content_md5}\n{content_type}\n{date_header}\n"
        f"{canonical_headers}{path}"
    )
    if canonical_query:
        string_to_sign += f"?{canonical_query}"
    signature = base64.b64encode(
        hmac.new(
            app_secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            hashlib.sha1,
        ).digest()
    ).decode()

    headers = {
        "date": date_header,
        "x-ca-timestamp": timestamp,
        "x-ca-nonce": nonce,
        "user-agent": USER_AGENT_GATEWAY,
        "x-ca-key": app_key,
        "CA_VERSION": "1",
        "content-type": content_type,
        "accept": accept,
        # Capital X so the header is not part of the lowercase x-ca-* signature set.
        "X-Ca-Signature-Method": "HmacSHA1",
        "x-ca-signature": signature,
        "x-ca-signature-headers": ",".join(sorted(signed_headers)),
    }
    if content_md5:
        headers["content-md5"] = content_md5
    return headers


def _response_code(payload: Mapping[str, Any]) -> int:
    code = payload.get("code")
    if code is None:
        return 200 if payload.get("success") is True else -1
    try:
        return int(code)
    except (TypeError, ValueError):
        return -1


def _response_message(payload: Mapping[str, Any]) -> str:
    for key in ("message", "msg", "localizedMsg", "errorMessage"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    return "unknown error"


def _is_auth_error(code: int, message: str) -> bool:
    if code in _AUTH_CODES:
        return True
    lowered = message.casefold()
    if any(
        hint in lowered
        for hint in ("offline", "not exist", "not found", "device not")
    ):
        return False
    hints = any(hint in lowered for hint in _AUTH_HINTS)
    # 2001/2002 are ambiguous: they can mean an expired session *or* an
    # offline/unknown device.  Only rebuild auth when the message agrees.
    if code in {2001, 2002}:
        return hints
    return hints


def _brief(value: Any, limit: int = 300) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(value)
    return text[:limit]


def _find_key(node: Any, key: str) -> Any:
    if isinstance(node, Mapping):
        if key in node:
            return node[key]
        for value in node.values():
            found = _find_key(value, key)
            if found is not None:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _find_key(value, key)
            if found is not None:
                return found
    return None


def _walk_device_lists(node: Any):
    if isinstance(node, list):
        records = [
            item
            for item in node
            if isinstance(item, Mapping) and item.get("iotId")
        ]
        if records:
            yield records
        for value in node:
            yield from _walk_device_lists(value)
    elif isinstance(node, Mapping):
        for value in node.values():
            yield from _walk_device_lists(value)


def parse_devices(payload: Any) -> list[Device]:
    """Extract unique devices from an arbitrary binding-list response shape."""
    devices: dict[str, Device] = {}
    for records in _walk_device_lists(payload):
        for item in records:
            device = Device.from_binding(item)
            if device.iot_id:
                devices.setdefault(device.iot_id, device)
        if devices:
            break
    return list(devices.values())


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class Water352Client:
    """Async client for the 352Life cloud."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        account: str,
        password: str,
        *,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        self._session = session
        self._account = str(account).strip()
        self._password = str(password)
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._auth_lock = asyncio.Lock()
        self._access_token: str | None = None
        self._iot_token: str | None = None
        self._iot_expires_at: float = 0.0
        self._token_generation: int = 0

    @property
    def account(self) -> str:
        """Return the configured account (useful for diagnostics)."""
        return self._account

    # -- public API --------------------------------------------------------

    async def async_login(self) -> None:
        """Perform a complete login and establish an IoT session."""
        async with self._auth_lock:
            self._access_token = await self._async_login_352()
            self._iot_token = None
            self._iot_expires_at = 0.0
            await self._async_create_iot_session()

    async def async_ensure_session(
        self,
        *,
        force: bool = False,
        stale_generation: int | None = None,
    ) -> None:
        """Ensure a valid IoT token exists, rebuilding the chain if needed."""
        async with self._auth_lock:
            now = time.monotonic()
            if (
                force
                and stale_generation is not None
                and self._token_generation > stale_generation
            ):
                # Another task already rebuilt the session for this failure.
                return
            if not force and self._iot_token and now < self._iot_expires_at:
                return

            if not self._access_token:
                self._access_token = await self._async_login_352()

            try:
                await self._async_create_iot_session()
            except Water352AuthError:
                # The 352 access token may have expired before the IoT token.
                self._access_token = await self._async_login_352()
                await self._async_create_iot_session()

    async def async_list_devices(self) -> list[Device]:
        """Return all devices bound to the account."""
        await self.async_ensure_session()
        collected: dict[str, Device] = {}
        for page in range(1, 6):
            response = await self._async_iot(
                IOT_DEVICE_LIST,
                {"pageNo": page, "pageSize": 50},
            )
            batch = parse_devices(response)
            for device in batch:
                collected.setdefault(device.iot_id, device)
            if len(batch) < 50:
                break
        return list(collected.values())

    async def async_get_properties(self, iot_id: str) -> dict[str, Any]:
        """Read all thing-model properties for one device."""
        response = await self._async_iot(IOT_PROPERTIES_GET, {"iotId": iot_id})
        data = response.get("data")
        if isinstance(data, Mapping) and isinstance(data.get("properties"), Mapping):
            data = data["properties"]
        return normalize_properties(data)

    async def async_set_properties(self, iot_id: str, items: Mapping[str, Any]) -> None:
        """Write thing-model properties for one device."""
        await self._async_iot(
            IOT_PROPERTIES_SET,
            {"iotId": iot_id, "items": dict(items)},
        )

    async def async_counter_before(self, iot_id: str, field: str, midnight_ms: int):
        """Optional last known mL value before today's local midnight."""
        from .daily import historical_value
        end = midnight_ms - 1
        start = end - 6 * 86400000
        response = await self._async_iot(
            "/living/device/property/timeline/get",
            {"iotId":iot_id, "identifier":field, "start":start,"end":end,
             "limit":5,"order":"desc"}, api_ver="1.0.0", retry_auth=False,
        )
        return historical_value(response.get("data"),iot_id,field,start,end)

    async def async_get_tsl(self, iot_id: str) -> Any:
        """Fetch the actual property definitions, distinct from binding metadata."""
        result = await self._async_iot("/thing/tsl/get", {"iotId": iot_id}, api_ver="1.0.4")
        return result.get("data")

    async def async_invoke_flush(self, iot_id: str, identifier: str) -> None:
        """Invoke a confirmed argument-free flush action once."""
        await self._async_iot(
            "/thing/service/invoke", {"iotId": iot_id, "identifier": identifier, "args": {}},
            api_ver="1.0.5", retry_auth=False,
        )

    async def async_get_thing_info(self, iot_id: str) -> dict[str, Any]:
        """Fetch the TSL/thing info, returning ``{}`` when unavailable."""
        try:
            response = await self._async_iot(IOT_THING_INFO, {"iotId": iot_id})
        except Water352Error as err:
            _LOGGER.debug("Unable to fetch thing info for %s: %s", iot_id, err)
            return {}
        data = response.get("data")
        return dict(data) if isinstance(data, Mapping) else {}

    # -- 352 REST ----------------------------------------------------------

    def _mx_headers(self, path: str) -> dict[str, str]:
        timestamp = str(int(time.time()))
        sign = hashlib.md5(f"{APP_ID_352}{path}{timestamp}".encode()).hexdigest()
        return {
            "ts": timestamp,
            "sign": sign,
            "User-Agent": USER_AGENT_352,
            "Content-Type": "application/json;charset=utf-8",
        }

    async def _async_login_352(self) -> str:
        path = "/api/v1/enduser/login"
        payload = {"account": self._account, "password": self._password}
        response = await self._async_post_json(
            f"{API_BASE_URL}{path}",
            headers=self._mx_headers(path),
            json_body=payload,
        )
        code = _response_code(response)
        if code in (408, 429) or 500 <= code < 600:
            raise Water352ConnectionError(f"352 login temporarily unavailable ({code})")
        if code not in (0, 200):
            raise Water352AuthError(
                f"352 login failed ({code}): {_response_message(response)}"
            )
        data = response.get("data")
        token = data.get("access_token") if isinstance(data, Mapping) else None
        if not token:
            raise Water352AuthError(
                f"352 login returned no access_token: {_brief(response)}"
            )
        _LOGGER.debug("352 login succeeded for %s", self._account)
        return str(token)

    # -- OpenAccount / IoT -------------------------------------------------

    async def _async_oa_login(self, access_token: str) -> str:
        """Exchange the 352 token for an Aliyun OpenAccount session id."""
        risk_control = {
            "country": "CN",
            "authCode": access_token,
            "oauthPlateform": 23,
            "oauthAppKey": ALI_APP_KEY,
            "riskControlInfo": {
                "appVersion": "1070001",
                "USE_OA_PWD_ENCRYPT": "true",
                "utdid": "ffffffffffffffffffffffff",
                "netType": "wifi",
                "umidToken": "",
                "locale": "zh_CN",
                "appVersionName": "1.7.1",
                "deviceId": str(uuid.uuid4()),
                "routerMac": "02:00:00:00:00:00",
                "platformVersion": "36",
                "appAuthToken": "",
                "appID": "com.mxchip.project352",
                "signType": "RSA",
                "sdkVersion": "3.4.2",
                "model": "HA",
                "USE_H5_NC": "true",
                "platformName": "android",
                "brand": "HomeAssistant",
                "yunOSId": "",
            },
        }
        simple = {
            "oauthPlateform": 23,
            "oauthAppKey": ALI_APP_KEY,
            "authCode": access_token,
        }

        transport_failure = False
        for host, payload, form_body in (
            (OA_HOST, simple, False),
            (OA_LEGACY_HOST, risk_control, True),
        ):
            try:
                sid = await self._async_oa_login_at(
                    host, payload, form_body=form_body
                )
            except Water352Error as err:
                transport_failure |= isinstance(err, Water352ConnectionError)
                continue
            if sid:
                _LOGGER.debug("OpenAccount login succeeded via %s", host)
                return sid
        if transport_failure:
            # A failed transport during session renewal cannot establish that
            # credentials are invalid. Let the coordinator retry the read.
            raise Water352ConnectionError("OpenAccount temporarily unavailable")
        raise Water352AuthError("OpenAccount login failed")

    async def _async_oa_login_at(
        self,
        host: str,
        payload: Mapping[str, Any],
        *,
        form_body: bool = False,
    ) -> str:
        request_json = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        )
        if form_body:
            # Older OpenAccount deployments expect a form body and sign the
            # URL-decoded JSON as if it were a query string.
            response = await self._async_gateway(
                host,
                OA_LOGIN_PATH,
                query=None,
                sign_query={"loginByOauthRequest": request_json},
                body=(
                    "loginByOauthRequest=" + quote(request_json, safe="")
                ).encode(),
                content_type=FORM_CONTENT_TYPE,
                sign_body=False,
            )
        else:
            response = await self._async_gateway(
                host,
                OA_LOGIN_PATH,
                query={"loginByOauthRequest": request_json},
                body=None,
                content_type=FORM_CONTENT_TYPE,
            )
        sid = _find_key(response, "sid") or _find_key(response, "sessionId")
        if not sid:
            raise Water352AuthError(
                f"OpenAccount response has no sid: {_brief(response)}"
            )
        return str(sid)

    async def _async_create_iot_session(self) -> None:
        if not self._access_token:
            raise Water352AuthError("No 352 access token")
        sid = await self._async_oa_login(self._access_token)
        response = await self._async_iot(
            IOT_CREATE_SESSION,
            {
                "request": {
                    "authCode": sid,
                    "appKey": ALI_APP_KEY,
                    "accountType": "OA_SESSION",
                }
            },
            api_ver="1.0.4",
            with_token=False,
            retry_auth=False,
        )
        data = response.get("data")
        token = data.get("iotToken") if isinstance(data, Mapping) else None
        if not token:
            token = _find_key(response, "iotToken")
        if not token:
            raise Water352AuthError(
                f"createSession returned no iotToken: {_brief(response)}"
            )
        ttl = 72000
        if isinstance(data, Mapping):
            raw_ttl = data.get("iotTokenExpire") or data.get("expiresIn")
            try:
                ttl = float(raw_ttl) if raw_ttl is not None else ttl
            except (TypeError, ValueError):
                ttl = 72000
        if ttl > 1_000_000:
            ttl /= 1000
        ttl = min(max(ttl, 600), IOT_TOKEN_DEFAULT_TTL)
        self._iot_token = str(token)
        self._iot_expires_at = (
            time.monotonic() + ttl - IOT_TOKEN_REFRESH_MARGIN
        )
        self._token_generation += 1
        _LOGGER.debug("IoT session established (ttl=%ss)", int(ttl))

    async def _async_iot(
        self,
        path: str,
        params: Mapping[str, Any],
        *,
        api_ver: str = "1.0.2",
        with_token: bool = True,
        retry_auth: bool = True,
    ) -> dict[str, Any]:
        generation = self._token_generation
        if with_token:
            await self.async_ensure_session()
            if not self._iot_token:
                raise Water352AuthError("No IoT token available")
            generation = self._token_generation

        request: dict[str, Any] = {"apiVer": api_ver}
        if with_token:
            request["iotToken"] = self._iot_token
        payload = {
            "id": str(uuid.uuid4()),
            "version": "1.0",
            "request": request,
            "params": dict(params),
        }
        body = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        response = await self._async_gateway(
            IOT_GATEWAY_HOST,
            path,
            query={"x-ca-request-id": str(uuid.uuid4())},
            body=body,
            content_type=OCTET_CONTENT_TYPE,
        )
        code = _response_code(response)
        if code == 200:
            return response

        message = _response_message(response)
        if with_token and retry_auth and _is_auth_error(code, message):
            _LOGGER.debug(
                "IoT token rejected on %s (%s: %s); rebuilding session",
                path,
                code,
                message,
            )
            await self.async_ensure_session(
                force=True, stale_generation=generation
            )
            return await self._async_iot(
                path,
                params,
                api_ver=api_ver,
                with_token=with_token,
                retry_auth=False,
            )
        # A rejected token after the built-in refresh must reach HA reauth.
        # Do not confuse an ambiguous 2002 "device offline" with credentials.
        if with_token and code in _AUTH_CODES:
            raise Water352AuthError(f"352 session rejected (code {code})")
        raise Water352ApiError(code, message, path=path)

    # -- HTTP --------------------------------------------------------------

    async def _async_post_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        json_body: Mapping[str, Any],
    ) -> dict[str, Any]:
        try:
            async with self._session.post(
                url,
                headers=dict(headers),
                json=dict(json_body),
                timeout=self._timeout,
            ) as response:
                status = response.status
                text = await response.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise Water352ConnectionError(f"352 login request failed: {err}") from err

        if status in (401, 403):
            raise Water352AuthError(
                f"352 login rejected (HTTP {status}): {text[:200]}"
            )
        if status in (408, 429) or status >= 500:
            raise Water352ConnectionError(
                f"352 login server error (HTTP {status}): {text[:200]}"
            )
        if not text:
            raise Water352ConnectionError("352 login returned an empty response")
        try:
            payload = json.loads(text)
        except ValueError as err:
            raise Water352ConnectionError(
                f"352 login returned non-JSON (HTTP {status}): {text[:200]}"
            ) from err
        if not isinstance(payload, dict):
            raise Water352ConnectionError("352 login returned a non-object response")
        return payload

    async def _async_gateway(
        self,
        host: str,
        path: str,
        *,
        query: Mapping[str, Any] | None = None,
        sign_query: Mapping[str, Any] | None = None,
        body: bytes | None,
        content_type: str,
        sign_body: bool = True,
    ) -> dict[str, Any]:
        query = query or {}
        url = f"https://{host}{path}"
        if query:
            encoded = "&".join(
                f"{quote_plus(str(key))}={quote_plus(str(value))}"
                for key, value in sorted(query.items())
                if value is not None and value != ""
            )
            if encoded:
                url = f"{url}?{encoded}"

        headers = build_gateway_headers(
            path=path,
            query=sign_query if sign_query is not None else query,
            body=body if sign_body else None,
            content_type=content_type,
        )
        try:
            async with self._session.post(
                url,
                headers=headers,
                data=body,
                timeout=self._timeout,
            ) as response:
                status = response.status
                text = await response.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise Water352ConnectionError(
                f"Aliyun gateway request failed ({path}): {err}"
            ) from err

        if status in (401, 403):
            raise Water352AuthError(
                f"Aliyun gateway rejected the session (HTTP {status}): {text[:200]}"
            )
        if status in (408, 429) or status >= 500:
            raise Water352ConnectionError(
                f"Aliyun gateway error (HTTP {status}) on {path}: {text[:200]}"
            )
        if not text:
            raise Water352ConnectionError(
                f"Aliyun gateway returned an empty response on {path} (HTTP {status})"
            )
        try:
            payload = json.loads(text)
        except ValueError as err:
            raise Water352ConnectionError(
                f"Aliyun gateway returned non-JSON on {path} (HTTP {status}): "
                f"{text[:200]}"
            ) from err
        if not isinstance(payload, dict):
            raise Water352ConnectionError(
                f"Aliyun gateway returned a non-object response on {path}"
            )
        return payload
