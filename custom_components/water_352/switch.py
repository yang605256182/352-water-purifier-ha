"""Switch entities for 352 Water Purifier."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from homeassistant.components.switch import (
    SwitchDeviceClass,
    SwitchEntity,
    SwitchEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Device
from .coordinator import Water352Coordinator
from .entity import Water352Entity
from .feature_entity import ModelEntity, flush_switch, profile, supported
from .features import SWITCHES
from .properties import as_bool, property_keys

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class Water352SwitchDescription(SwitchEntityDescription):
    """Describe one writable water-purifier switch."""


SWITCH_TYPES: tuple[Water352SwitchDescription, ...] = (
    Water352SwitchDescription(
        key="ChildLockSwitch",
        translation_key="child_lock",
        icon="mdi:lock-outline",
    ),
    Water352SwitchDescription(
        key="PowerSwitch",
        translation_key="power",
        device_class=SwitchDeviceClass.SWITCH,
        icon="mdi:power",
    ),
    Water352SwitchDescription(
        key="HeatingSwitch",
        translation_key="heating",
        icon="mdi:water-boiler",
    ),
    Water352SwitchDescription(
        key="KeepWarmSwitch",
        translation_key="keep_warm",
        icon="mdi:water-thermometer",
    ),
    Water352SwitchDescription(
        key="UVSwitch",
        translation_key="uv",
        icon="mdi:lightbulb-on-outline",
    ),
    Water352SwitchDescription(
        key="SterilizationSwitch",
        translation_key="sterilization",
        icon="mdi:shield-check-outline",
    ),
    Water352SwitchDescription(
        key="NightModeSwitch",
        translation_key="night_mode",
        icon="mdi:weather-night",
    ),
    Water352SwitchDescription(
        key="VoiceSwitch",
        translation_key="voice",
        icon="mdi:volume-high",
    ),
    Water352SwitchDescription(
        key="SmartModeSwitch",
        translation_key="smart_mode",
        icon="mdi:auto-fix",
    ),
    Water352SwitchDescription(
        key="AutoFlushSwitch",
        translation_key="auto_flush",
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
    """Create switches for writable properties."""
    coordinator: Water352Coordinator = entry.runtime_data
    entities: list[SwitchEntity] = []

    for device in coordinator.selected_devices:
        state = (coordinator.data or {}).get(device.iot_id)
        properties = state.properties if state else {}
        available = set(properties) | set(device.supported_properties)
        for key in SWITCHES:
            f = coordinator.feature(device.iot_id,key)
            if key == "heat" and not profile(device) and f.source=="reported":
                continue
            if supported(coordinator,device,key):
                entities.append(ModeSwitch(coordinator,device,key,"switch"))
        if flush_switch(coordinator.feature(device.iot_id,"flush")):
            entities.append(ModeSwitch(coordinator,device,"flush","switch"))
        for description in SWITCH_TYPES:
            if description.key=="HeatingSwitch" and (profile(device) or
                    coordinator.feature(device.iot_id,"heat").source not in ("reported","unmatched")):
                continue
            if _matches(description.key, available):
                entities.append(
                    Water352Switch(coordinator, device, description)
                )

    async_add_entities(entities)


class Water352Switch(Water352Entity, SwitchEntity):
    """A writable water-purifier switch."""

    entity_description: Water352SwitchDescription

    def __init__(
        self,
        coordinator: Water352Coordinator,
        device: Device,
        description: Water352SwitchDescription,
    ) -> None:
        super().__init__(coordinator, device, description.key, "switch")
        self.entity_description = description
        self._attr_translation_key = description.translation_key

    @property
    def is_on(self) -> bool | None:
        return as_bool(self.property_value(self.entity_description.key))

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_set_property(
            self._iot_id, self.entity_description.key, 1
        )

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_set_property(
            self._iot_id, self.entity_description.key, 0
        )


class ModeSwitch(ModelEntity,SwitchEntity):
    @property
    def is_on(self):
        value = self.decoded
        return None if value is None else value == "开启"

    async def async_turn_on(self,**kwargs):
        await self.write("开启")

    async def async_turn_off(self,**kwargs):
        await self.write("关闭")
