"""Number entities for 352 Water Purifier."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Device
from .coordinator import Water352Coordinator
from .entity import Water352Entity
from .feature_entity import ModelEntity
from .properties import as_number, property_keys

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class Water352NumberDescription(NumberEntityDescription):
    """Describe one numeric water-purifier setting."""


NUMBER_TYPES: tuple[Water352NumberDescription, ...] = (
    Water352NumberDescription(
        key="SetTemperature",
        translation_key="set_temperature",
        icon="mdi:thermometer-check",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=35,
        native_max_value=100,
        native_step=1,
        mode=NumberMode.SLIDER,
    ),
    Water352NumberDescription(
        key="KeepWarmTemperature",
        translation_key="keep_warm_temperature",
        icon="mdi:water-thermometer",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=35,
        native_max_value=95,
        native_step=1,
        mode=NumberMode.SLIDER,
    ),
)


def _matches(key: str, available: Iterable[str]) -> bool:
    lowered = {name.casefold() for name in available}
    return any(name.casefold() in lowered for name in property_keys(key))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create number entities for writable properties."""
    coordinator: Water352Coordinator = entry.runtime_data
    entities: list[NumberEntity] = []

    for device in coordinator.selected_devices:
        state = (coordinator.data or {}).get(device.iot_id)
        properties = state.properties if state else {}
        available = set(properties) | set(device.supported_properties)
        f = coordinator.feature(device.iot_id,"custom")
        if f.writable and f.bounds and f.unit=="ml" and f.bounds[0]>=0:
            entities.append(CustomAmount(coordinator,device,"custom","number"))
        for description in NUMBER_TYPES:
            if _matches(description.key, available):
                entities.append(
                    Water352Number(coordinator, device, description)
                )

    async_add_entities(entities)


class Water352Number(Water352Entity, NumberEntity):
    """A writable numeric setting."""

    entity_description: Water352NumberDescription

    def __init__(
        self,
        coordinator: Water352Coordinator,
        device: Device,
        description: Water352NumberDescription,
    ) -> None:
        super().__init__(coordinator, device, description.key, "number")
        self.entity_description = description
        self._attr_translation_key = description.translation_key

    @property
    def native_value(self) -> float | None:
        return as_number(self.property_value(self.entity_description.key))

    async def async_set_native_value(self, value: float) -> None:
        description = self.entity_description
        rounded: Any = round(value, 1)
        if float(rounded).is_integer():
            rounded = int(rounded)
        await self.coordinator.async_set_property(
            self._iot_id, description.key, rounded
        )


class CustomAmount(ModelEntity,NumberEntity):
    _attr_native_unit_of_measurement = "mL"
    _attr_mode = NumberMode.BOX

    def __init__(self,*args):
        super().__init__(*args)
        low,high,step = self.binding.bounds
        self._attr_native_min_value = low or step
        self._attr_native_max_value = high
        self._attr_native_step = step

    @property
    def native_value(self):
        value = self.decoded
        return value if value and value > 0 else None

    async def async_set_native_value(self,value):
        await self.write(value)
