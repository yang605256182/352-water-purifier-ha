"""Data update coordinator for the 352 Water Purifier integration."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .activity import Activity
from .api import (
    Device,
    Water352AuthError,
    Water352Client,
    Water352Error,
)
from .availability import (
    GRACE_SECONDS, RETRY_DELAYS, EmptySnapshot, MissingBinding, ReadHealth, failure_reason,
)
from .const import (
    CONF_DEVICES,
    CONF_INCLUDE_UNKNOWN,
    CONF_SCAN_INTERVAL,
    DEFAULT_DEVICE_REFRESH_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .properties import extract_tsl_properties, find_value
from .features import parse_model, resolve, Feature, s130_template
from .daily import DailyMeters

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class DeviceState:
    """Last known state of one device."""

    online: bool
    properties: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    last_success: datetime | None = None


class Water352Coordinator(DataUpdateCoordinator[dict[str, DeviceState]]):
    """Poll the 352 cloud for every selected water device."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: Water352Client,
    ) -> None:
        interval = _scan_interval(entry)
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=interval),
            config_entry=entry,
        )
        self.client = client
        self.devices: dict[str, Device] = {}
        self.include_unknown = bool(
            entry.options.get(CONF_INCLUDE_UNKNOWN, False)
        )
        self._selected = frozenset(
            str(device_id)
            for device_id in entry.options.get(CONF_DEVICES, ())
        )
        self._device_refresh_interval = timedelta(
            seconds=DEFAULT_DEVICE_REFRESH_INTERVAL
        )
        self._last_device_refresh: datetime | None = None
        self._device_info_loaded: set[str] = set()
        self._model_retry = {}
        self.meters = DailyMeters(client)
        self.daily = {}
        self.counter_devices = set()
        self.last_custom = {}
        self.local_now = lambda: datetime.now(UTC)
        self.templates = {}
        self.features = {}
        self.learned = entry.options.get("mappings", {})
        self._write_locks: dict[str, asyncio.Lock] = {}
        self._cancel_pending_refresh: dict[str, Any] = {}

        self._clock = time.monotonic
        self._interval_seconds = interval
        self.health: dict[str, ReadHealth] = {}
        self.activities: dict[str, Activity] = {}
        self._expiry_timers: dict[str, Any] = {}
        self._cancel_retry = None
        self._missing: set[str] = set()
        self._closing = False
        self._auth_failed = False

    async def _async_update_data(self) -> dict[str, DeviceState]:
        try:
            return await self._read_account()
        except Water352AuthError as err:
            self._auth_failed = True
            self._stop_recovery()
            for tracker in self.activities.values():
                tracker.interrupt()
            for health in self.health.values():
                health.invalidate()
            raise ConfigEntryAuthFailed("352 authentication failed") from err

    async def _read_account(self) -> dict[str, DeviceState]:
        stage = "session"
        try:
            await self.client.async_ensure_session()
            stage = "device_list"
            await self._async_refresh_device_list_if_needed()
        except Water352AuthError:
            raise
        except (Water352Error, TimeoutError, OSError) as err:
            if not self.data or self._auth_failed:
                raise UpdateFailed("352 account temporarily unavailable") from err
            data = {i: self._failed(i, err, stage) for i in self.data}
            self._plan_retry()
            return data

        devices = self.selected_devices
        if not devices:
            raise UpdateFailed(
                "No 352 water purifier is selected. Open the integration "
                "options and select at least one device."
            )
        present = [d for d in devices if d.iot_id not in self._missing]
        await self._async_enrich_devices(present)
        polls = await asyncio.gather(
            *(self._async_poll_device(d) for d in present), return_exceptions=True
        )
        for result in polls:
            if isinstance(result, (Water352AuthError, asyncio.CancelledError)):
                raise result
        results = {d.iot_id: r for d, r in zip(present, polls, strict=True)}
        data: dict[str, DeviceState] = {}
        for device in devices:
            i = device.iot_id
            if i in self._missing:
                data[i] = self._failed(i, MissingBinding(), "device_list")
                continue
            result = results[i]
            if isinstance(result, Exception):
                data[i] = self._failed(i, result, "properties")
                continue
            self._cancel_expiry(i)
            health = self.health.setdefault(i, ReadHealth())
            if self.use_counters(i):
                tracker = self.activities.setdefault(i, Activity())
                if (health.last_good is not None
                        and self._clock() - health.last_good > self._interval_seconds + GRACE_SECONDS):
                    tracker.interrupt()
                tracker.observe(result.properties, self.local_now())
            health.success(self._clock())
            data[i] = result

        # First setup must never claim a successful connection with no snapshot.
        if not self.data and all(
            not state.online and state.error not in ("device_offline", "unbound")
            for state in data.values()
        ):
            raise UpdateFailed("No valid 352 property data on initial refresh")
        self._auth_failed = False
        self._plan_retry()
        return data

    async def _async_poll_device(self, device: Device) -> DeviceState:
        i = device.iot_id
        properties = await self.client.async_get_properties(i)
        if not isinstance(properties, dict) or not any(
            isinstance(k, str) and k and v is not None and v != "" and v != [] and v != {}
            for k, v in properties.items()
        ):
            raise EmptySnapshot()
        self.features[i] = resolve(*self.templates.get(i, ({}, {})),
                                   properties, self.learned.get(i))
        if s130_template(properties):
            self.counter_devices.add(i)
        if self.use_counters(i):
            self.daily[i] = await self.meters.async_update(i, properties, self.local_now())
            volume = self.feature(i, "volume")
            raw = properties.get(volume.field)
            if (volume.field == "OneTimeProducedWater"
                    and volume.read("volume", raw) == "自定义出水量"):
                self.last_custom[i] = float(raw)
        return DeviceState(online=True, properties=dict(properties), last_success=datetime.now(UTC))

    def _failed(self, i: str, exc: Exception, stage: str) -> DeviceState:
        if i in self.activities:
            self.activities[i].interrupt()
        old = (self.data or {}).get(i)
        health = self.health.setdefault(i, ReadHealth())
        now = self._clock()
        health.fail(exc, stage, now, self._interval_seconds)
        if not old or not old.online or not old.last_success:
            health.invalidate()
        cached = health.deadline is not None
        if not cached:
            self._cancel_expiry(i)
        elif i not in self._expiry_timers and not self._closing:
            self._arm_expiry(i, health.deadline)
        if health.failures == 1:
            _LOGGER.debug("352 read failed (%s), cache=%s", health.last_problem, cached)
        return DeviceState(
            online=cached, properties=dict(old.properties) if old else {},
            error=failure_reason(exc), last_success=old.last_success if old else None,
        )

    def _cancel_expiry(self, i: str) -> None:
        if cancel := self._expiry_timers.pop(i, None):
            cancel()

    def _arm_expiry(self, i: str, deadline: float) -> None:
        @callback
        def expire(_now):
            health = self.health.get(i)
            if self._closing or not health or health.deadline != deadline:
                return
            self._expiry_timers.pop(i, None)
            if self._clock() < deadline:
                self._arm_expiry(i, deadline)
                return
            health.expire()
            state = (self.data or {}).get(i)
            if state is not None and state.error and state.online:
                self.data = {**self.data, i: DeviceState(
                    online=False, properties=state.properties,
                    error=state.error, last_success=state.last_success,
                )}
                # Do not record a fake successful poll or move HA's polling timer.
                self.async_update_listeners()

        self._expiry_timers[i] = async_call_later(
            self.hass, max(0, deadline - self._clock()), expire
        )

    def _plan_retry(self) -> None:
        delays = [
            RETRY_DELAYS[h.failures - 1] for h in self.health.values()
            if h.deadline is not None and 1 <= h.failures <= len(RETRY_DELAYS)
        ]
        if not delays or self._closing:
            if self._cancel_retry:
                self._cancel_retry()
                self._cancel_retry = None
            return
        if self._cancel_retry:
            return

        @callback
        def retry(_now):
            self._cancel_retry = None
            if not self._closing and any(h.deadline is not None for h in self.health.values()):
                self.hass.async_create_task(self.async_request_refresh())

        self._cancel_retry = async_call_later(self.hass, min(delays), retry)

    def _stop_recovery(self) -> None:
        if self._cancel_retry:
            self._cancel_retry()
            self._cancel_retry = None
        for cancel in self._expiry_timers.values():
            cancel()
        self._expiry_timers.clear()

    def _ensure_writable(self, i: str) -> None:
        state = (self.data or {}).get(i)
        if (self._closing or self._auth_failed or i in self._missing
                or not self.last_update_success or not state or not state.online):
            raise HomeAssistantError("设备离线，未发送命令")
        if state.error:
            raise HomeAssistantError("352 云端状态暂未更新，请刷新成功后再操作，未发送命令")

    # -- device list / TSL -------------------------------------------------

    async def _async_refresh_device_list_if_needed(self) -> None:
        now = datetime.now(UTC)
        if (
            self.devices
            and not self._missing
            and self._last_device_refresh is not None
            and now - self._last_device_refresh < self._device_refresh_interval
        ):
            return

        try:
            devices = await self.client.async_list_devices()
        except Water352AuthError:
            raise
        except (Water352Error, TimeoutError, OSError):
            if not self.devices or self._missing:
                raise
            # The binding lookup is optional when property reads still work.
            # Retry it next poll rather than treating this as a new device list.
            _LOGGER.debug("352 device list temporarily unavailable, using cached bindings")
            return

        previous_devices = self.devices
        current = {d.iot_id: d for d in devices if d.iot_id}
        if not current and not previous_devices:
            raise UpdateFailed("352 returned no device bindings")
        self._missing = {i for i in previous_devices if self._is_selected(i) and i not in current}
        for i, device in current.items():
            if previous := previous_devices.get(i):
                device.supported_properties = previous.supported_properties
                device.firmware_version = previous.firmware_version or device.firmware_version
        # Never poll or control a missing binding. Keep its old entity identity
        # until the directory is successfully read, including after grace expires.
        self.devices = {**current, **{i: previous_devices[i] for i in self._missing}}
        self._last_device_refresh = now
        _LOGGER.debug("352 account has %d device(s)", len(self.devices))

    async def _async_enrich_devices(self, devices: list[Device]) -> None:
        pending = [
            device
            for device in devices
            if device.iot_id not in self._device_info_loaded
            and (device.iot_id not in self._model_retry or self._model_retry[device.iot_id] <= datetime.now(UTC))
        ]
        if not pending:
            return

        semaphore = asyncio.Semaphore(3)

        async def enrich(device: Device) -> None:
            async with semaphore:
                info = await self.client.async_get_thing_info(device.iot_id)
                props, services = parse_model(info)
                try:
                    template = await self.client.async_get_tsl(device.iot_id)
                except Water352Error:
                    _LOGGER.debug("352 TSL unavailable, using reported attributes")
                else:
                    defined, actions = parse_model(template)
                    props.update(defined)
                    services.update(actions)
                self.templates[device.iot_id] = props, services
                device.supported_properties = extract_tsl_properties(info) | set(props)
                if not device.firmware_version and isinstance(info, dict):
                    firmware = info.get("firmwareVersion") or info.get("version")
                    if isinstance(firmware, str) and firmware:
                        device.firmware_version = firmware
                if props or services:
                    self._device_info_loaded.add(device.iot_id)
                else:
                    self._model_retry[device.iot_id] = datetime.now(UTC) + timedelta(minutes=15)

        await asyncio.gather(*(enrich(device) for device in pending), return_exceptions=True)

    # -- writes ------------------------------------------------------------

    def use_counters(self,device_id):
        props = self.templates.get(device_id,({},{}))[0]
        return s130_template(props) or device_id in self.counter_devices or device_id in self.meters.records

    def feature(self, device_id, key):
        return self.features.get(device_id, {}).get(key, Feature())

    async def async_set_feature(self, device_id, key, choice=None):
        """Do not publish requested values as measured state. Read back after the write."""
        lock = self._write_locks.setdefault(device_id, asyncio.Lock())
        async with lock:
            self._ensure_writable(device_id)
            f = self.feature(device_id, key)
            if not f.writable or not f.field:
                raise HomeAssistantError("没有确认该属性可写，请查看集成诊断")
            try:
                if f.service and key == "flush":
                    await self.client.async_invoke_flush(device_id, f.field)
                else:
                    if key == "custom":
                        if f.unit != "ml" or not f.allows(choice) or choice <= 0:
                            raise HomeAssistantError("自定义水量超出设备范围或步长不符")
                        value = int(choice) if float(choice).is_integer() else choice
                    elif choice in f.codes:
                        value = f.codes[choice]
                    else:
                        raise HomeAssistantError("未确认该选项编码，请在集成配置中学习")
                    await self.client.async_set_properties(device_id, {f.field: value})
            except Water352Error as err:
                raise HomeAssistantError("352 云端未确认命令，请在 App 中核对") from err
            self._schedule_post_write_refresh(device_id)

    async def async_set_property(
        self, iot_id: str, key: str, value: Any
    ) -> None:
        """Write one property and optimistically update local state."""
        if iot_id not in self.devices and iot_id not in (self.data or {}):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )
        state = (self.data or {}).get(iot_id)
        actual_key = key
        if state is not None:
            reported_key, _ = find_value(state.properties, key)
            if reported_key is not None:
                actual_key = reported_key

        lock = self._write_locks.setdefault(iot_id, asyncio.Lock())
        async with lock:
            self._ensure_writable(iot_id)
            try:
                await self.client.async_set_properties(
                    iot_id, {actual_key: value}
                )
            except Water352AuthError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="auth_expired",
                    translation_placeholders={"error": str(err)},
                ) from err
            except Water352Error as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="cannot_set_property",
                    translation_placeholders={"property": key, "error": str(err)},
                ) from err

        if state is not None:
            state.properties[actual_key] = value
            state.properties[key] = value
            self.async_update_listeners()
        self._schedule_post_write_refresh(iot_id)

    @callback
    def _schedule_post_write_refresh(self, iot_id: str) -> None:
        cancel = self._cancel_pending_refresh.pop(iot_id, None)
        if cancel is not None:
            cancel()

        @callback
        def _refresh(_now: datetime) -> None:
            self._cancel_pending_refresh.pop(iot_id, None)
            self.hass.async_create_task(self.async_request_refresh())

        self._cancel_pending_refresh[iot_id] = async_call_later(
            self.hass, 2.5, _refresh
        )

    async def async_shutdown(self) -> None:
        """Cancel delayed refreshes when the entry is unloaded."""
        self._closing = True
        self._stop_recovery()
        for cancel in self._cancel_pending_refresh.values():
            cancel()
        self._cancel_pending_refresh.clear()
        if self.meters.store is not None:
            await self.meters.store.async_save(self.meters.records)
        await super().async_shutdown()

    # -- helpers -----------------------------------------------------------

    def _is_selected(self, iot_id: str) -> bool:
        return not self._selected or iot_id in self._selected

    @property
    def selected_devices(self) -> list[Device]:
        """Return the devices enabled in the config entry options."""
        return [
            device
            for device in self.devices.values()
            if self._is_selected(device.iot_id)
        ]


def _scan_interval(entry: ConfigEntry) -> int:
    try:
        interval = int(
            entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
    except (TypeError, ValueError):
        return DEFAULT_SCAN_INTERVAL
    return max(MIN_SCAN_INTERVAL, min(MAX_SCAN_INTERVAL, interval))
