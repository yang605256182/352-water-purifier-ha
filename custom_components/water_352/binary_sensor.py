"""Binary sensors for 352 Water Purifier."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .activity import BINARY_SOURCES, binary_value
from .api import Device
from .coordinator import Water352Coordinator
from .entity import Water352Entity
from .properties import as_bool, property_keys

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class Water352BinarySensorDescription(BinarySensorEntityDescription):
    """Describe one water-purifier binary sensor."""


BINARY_SENSOR_TYPES: tuple[Water352BinarySensorDescription, ...] = (
    Water352BinarySensorDescription(
        key="WaterShortage",
        translation_key="water_shortage",
        device_class=BinarySensorDeviceClass.PROBLEM,
        icon="mdi:water-off",
    ),
    Water352BinarySensorDescription(
        key="LeakWater",
        translation_key="leak_water",
        device_class=BinarySensorDeviceClass.PROBLEM,
        icon="mdi:water-alert",
    ),
    Water352BinarySensorDescription(
        key="FilterExpired",
        translation_key="filter_expired",
        device_class=BinarySensorDeviceClass.PROBLEM,
        icon="mdi:filter-remove-outline",
    ),
    Water352BinarySensorDescription(
        key="WaterMaking",
        translation_key="water_making",
        device_class=BinarySensorDeviceClass.RUNNING,
        icon="mdi:water-sync",
    ),
    Water352BinarySensorDescription(
        key="Heating",
        translation_key="heating",
        device_class=BinarySensorDeviceClass.HEAT,
        icon="mdi:water-boiler",
    ),
    Water352BinarySensorDescription(
        key="KeepWarm",
        translation_key="keep_warm",
        device_class=BinarySensorDeviceClass.HEAT,
        icon="mdi:water-thermometer",
    ),
    Water352BinarySensorDescription(
        key="Flushing",
        translation_key="flushing",
        device_class=BinarySensorDeviceClass.RUNNING,
        icon="mdi:water-pump",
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
    """Create binary sensors for reported properties."""
    coordinator: Water352Coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = []

    for device in coordinator.selected_devices:
        state = (coordinator.data or {}).get(device.iot_id)
        properties = state.properties if state else {}
        available = set(properties) | set(device.supported_properties)
        for description in BINARY_SENSOR_TYPES:
            source = BINARY_SOURCES.get(description.key)
            if _matches(description.key, available) or (
                source and coordinator.use_counters(device.iot_id) and _matches(source, available)
            ):
                entities.append(
                    Water352BinarySensor(coordinator, device, description)
                )

    async_add_entities(entities)


class Water352BinarySensor(Water352Entity, BinarySensorEntity):
    """A mapped binary sensor."""

    entity_description: Water352BinarySensorDescription

    def __init__(
        self,
        coordinator: Water352Coordinator,
        device: Device,
        description: Water352BinarySensorDescription,
    ) -> None:
        super().__init__(
            coordinator, device, description.key, "binary_sensor"
        )
        self.entity_description = description
        self._attr_translation_key = description.translation_key

    @property
    def is_on(self) -> bool | None:
        key = self.entity_description.key
        direct = self.property_value(key)
        if direct is not None:
            return as_bool(direct)
        source = BINARY_SOURCES.get(key)
        if source and self.coordinator.use_counters(self._iot_id):
            return binary_value(key, self.property_value(source))
        return None
