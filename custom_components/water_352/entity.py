"""Shared entity base class for 352 Water Purifier."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Device
from .const import DOMAIN, MANUFACTURER
from .coordinator import DeviceState, Water352Coordinator
from .properties import find_value


class Water352Entity(CoordinatorEntity[Water352Coordinator]):
    """Base class for entities belonging to one cloud device."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: Water352Coordinator,
        device: Device,
        key: str,
        platform: str,
    ) -> None:
        super().__init__(coordinator)
        self._iot_id = device.iot_id
        self._device = device
        self._attr_unique_id = f"{device.iot_id}_{platform}_{key}"

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.iot_id)},
            manufacturer=MANUFACTURER,
            name=device.name,
            model=device.model,
            sw_version=device.firmware_version,
            serial_number=device.device_name or None,
        )

    @property
    def device_state(self) -> DeviceState | None:
        """Return the latest coordinator snapshot for this device."""
        return (self.coordinator.data or {}).get(self._iot_id)

    @property
    def available(self) -> bool:
        """A device is available only while the cloud reports it online."""
        state = self.device_state
        return bool(
            super().available
            and state is not None
            and state.online
        )

    def property_value(self, key: str, default: Any = None) -> Any:
        """Read a canonical property from the latest snapshot."""
        state = self.device_state
        if state is None:
            return default
        _, value = find_value(state.properties, key)
        return default if value is None else value

    def has_property(self, key: str) -> bool:
        """Return whether the device currently reports a property."""
        state = self.device_state
        if state is None:
            return False
        actual, _ = find_value(state.properties, key)
        return actual is not None
