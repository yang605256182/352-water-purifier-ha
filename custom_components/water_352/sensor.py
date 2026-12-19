"""Sensor entities for 352 Water Purifier."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Device
from .coordinator import Water352Coordinator
from .entity import Water352Entity
from .feature_entity import ModelEntity, supported
from .properties import (
    as_error_code,
    as_number,
    as_percentage,
    as_rssi,
    as_tds,
    as_temperature,
    as_total_liters,
    json_scalar,
    prettify_property,
    property_keys,
    unknown_property_keys,
)

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class Water352SensorDescription(SensorEntityDescription):
    """Describe one water-purifier sensor."""

    value_fn: Callable[[Any], Any] | None = None
    sentinel_65535: bool = True


def _as_days(value: Any) -> int | None:
    number = as_number(value)
    if number is None or number < 0 or number == 65535:
        return None
    return round(number)


SENSOR_TYPES: tuple[Water352SensorDescription, ...] = (
    Water352SensorDescription(
        key="RawWaterTDS",
        translation_key="raw_water_tds",
        icon="mdi:water",
        native_unit_of_measurement="ppm",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=as_tds,
    ),
    Water352SensorDescription(
        key="FinishedWaterTDS",
        translation_key="finished_water_tds",
        icon="mdi:water-check",
        native_unit_of_measurement="ppm",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=as_tds,
    ),
    Water352SensorDescription(
        key="WaterTemperature",
        translation_key="water_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=as_temperature,
    ),
    Water352SensorDescription(
        key="HotWaterTemperature",
        translation_key="hot_water_temperature",
        icon="mdi:water-boiler",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=as_temperature,
    ),
    Water352SensorDescription(
        key="ColdWaterTemperature",
        translation_key="cold_water_temperature",
        icon="mdi:snowflake-thermometer",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=as_temperature,
    ),
    Water352SensorDescription(
        key="SetTemperature",
        translation_key="set_temperature",
        icon="mdi:thermometer-check",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=0,
        value_fn=as_temperature,
    ),
    Water352SensorDescription(
        key="KeepWarmTemperature",
        translation_key="keep_warm_temperature",
        icon="mdi:water-thermometer",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=0,
        value_fn=as_temperature,
    ),
    Water352SensorDescription(
        key="RawWaterTemperature",
        translation_key="raw_water_temperature",
        icon="mdi:thermometer-water",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=as_temperature,
    ),
    Water352SensorDescription(
        key="AmbientTemperature",
        translation_key="ambient_temperature",
        icon="mdi:home-thermometer",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=as_temperature,
    ),
    Water352SensorDescription(
        key="TotalPureWater",
        translation_key="total_pure_water",
        icon="mdi:water-plus",
        native_unit_of_measurement=UnitOfVolume.LITERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        value_fn=as_total_liters,
    ),
    Water352SensorDescription(
        key="FilterLifeTimePercent_1",
        translation_key="filter_life_1",
        icon="mdi:filter-outline",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=as_percentage,
    ),
    Water352SensorDescription(
        key="FilterLifeTimePercent_2",
        translation_key="filter_life_2",
        icon="mdi:filter-outline",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=as_percentage,
    ),
    Water352SensorDescription(
        key="FilterLifeTimePercent_3",
        translation_key="filter_life_3",
        icon="mdi:filter-outline",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=as_percentage,
    ),
    Water352SensorDescription(
        key="FilterLifeTimePercent_4",
        translation_key="filter_life_4",
        icon="mdi:filter-outline",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=as_percentage,
    ),
    Water352SensorDescription(
        key="FilterLifeTimeDays_1",
        translation_key="filter_days_1",
        icon="mdi:calendar-clock",
        native_unit_of_measurement=UnitOfTime.DAYS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_as_days,
    ),
    Water352SensorDescription(
        key="FilterLifeTimeDays_2",
        translation_key="filter_days_2",
        icon="mdi:calendar-clock",
        native_unit_of_measurement=UnitOfTime.DAYS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_as_days,
    ),
    Water352SensorDescription(
        key="FilterLifeTimeDays_3",
        translation_key="filter_days_3",
        icon="mdi:calendar-clock",
        native_unit_of_measurement=UnitOfTime.DAYS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_as_days,
    ),
    Water352SensorDescription(
        key="FilterLifeTimeDays_4",
        translation_key="filter_days_4",
        icon="mdi:calendar-clock",
        native_unit_of_measurement=UnitOfTime.DAYS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_as_days,
    ),
    Water352SensorDescription(
        key="WaterLevel",
        translation_key="water_level",
        icon="mdi:water-percent",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=as_percentage,
    ),
    Water352SensorDescription(
        key="WiFI_RSSI",
        translation_key="wifi_rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=as_rssi,
    ),
    Water352SensorDescription(
        key="ErrorCode",
        translation_key="error_code",
        icon="mdi:alert-circle-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=as_error_code,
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
    """Create sensors for every property the device advertises/reports."""
    coordinator: Water352Coordinator = entry.runtime_data
    entities: list[SensorEntity] = []

    for device in coordinator.selected_devices:
        state = (coordinator.data or {}).get(device.iot_id)
        properties = state.properties if state else {}
        available = set(properties) | set(device.supported_properties)

        if coordinator.use_counters(device.iot_id):
            entities.append(ActivitySensor(coordinator, device))
            entities.extend([DailyLiters(coordinator,device,"daily","每日纯水量"),
                             DailyLiters(coordinator,device,"daily_waste","每日废水量")])
            # The existing waste entity has lifetime statistics. Never change its meaning.
            total = Liters(coordinator,device,"waste","sensor")
            total._attr_name = "累计废水量"
            entities.append(total)
            keys = ("ratio",)
        else:
            keys = ("ratio","daily","waste")
        for key in keys:
            if supported(coordinator,device,key):
                cls = Ratio if key=="ratio" else Liters
                entities.append(cls(coordinator,device,key,"sensor"))
        for description in SENSOR_TYPES:
            if _matches(description.key, available):
                entities.append(
                    Water352Sensor(coordinator, device, description)
                )

        if coordinator.include_unknown:
            for key in sorted(unknown_property_keys(properties)):
                entities.append(
                    Water352UnknownSensor(coordinator, device, key)
                )

    async_add_entities(entities)


class ActivitySensor(Water352Entity, SensorEntity):
    """Plain state changes are visible in device Activity with default HA filters."""

    _attr_name = "最近活动"
    _attr_icon = "mdi:history"

    def __init__(self, coordinator: Water352Coordinator, device: Device) -> None:
        super().__init__(coordinator, device, "last_activity", "sensor")

    @property
    def native_value(self) -> str:
        tracker = self.coordinator.activities.get(self._iot_id)
        return tracker.label if tracker and tracker.label else "等待新活动"

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        tracker = self.coordinator.activities.get(self._iot_id)
        if not tracker or tracker.observed is None:
            return None
        return {
            "observed_at": tracker.observed.isoformat(),
            "source": tracker.source,
            "pure_water_delta_ml": tracker.delta_ml,
        }


class Water352Sensor(Water352Entity, SensorEntity):
    """A mapped water-purifier sensor."""

    entity_description: Water352SensorDescription

    def __init__(
        self,
        coordinator: Water352Coordinator,
        device: Device,
        description: Water352SensorDescription,
    ) -> None:
        super().__init__(coordinator, device, description.key, "sensor")
        self.entity_description = description
        self._attr_translation_key = description.translation_key

    @property
    def native_value(self) -> Any:
        value = self.property_value(self.entity_description.key)
        if value is None:
            return None
        if self.entity_description.sentinel_65535 and value == 65535:
            return None
        if self.entity_description.value_fn is not None:
            return self.entity_description.value_fn(value)
        return value


class Water352UnknownSensor(Water352Entity, SensorEntity):
    """Diagnostic sensor for a property this integration does not map yet."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:code-json"

    def __init__(
        self,
        coordinator: Water352Coordinator,
        device: Device,
        property_key: str,
    ) -> None:
        super().__init__(
            coordinator,
            device,
            f"unknown_{property_key}",
            "sensor",
        )
        self._property_key = property_key
        self._attr_name = prettify_property(property_key)

    @property
    def native_value(self) -> Any:
        return json_scalar(self.property_value(self._property_key))


class Ratio(ModelEntity,SensorEntity):
    @property
    def native_value(self):
        return self.decoded


class Liters(Ratio):
    _attr_native_unit_of_measurement = "L"
    _attr_device_class = SensorDeviceClass.WATER
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 3

class DailyLiters(Water352Entity,SensorEntity):
    _attr_native_unit_of_measurement = "L"
    _attr_device_class = SensorDeviceClass.WATER
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 3

    def __init__(self,c,device,key,name):
        super().__init__(c,device,key,"sensor")
        self.key = key
        self._attr_name = name

    @property
    def reading(self):
        return self.coordinator.daily.get(self._iot_id,{}).get(self.key,{})

    @property
    def native_value(self):
        return self.reading.get("liters")

    @property
    def extra_state_attributes(self):
        source = self.reading.get("source")
        return {"period":self.reading.get("date"),"source":source,
                "partial":source in ("first_sample_partial","reset_partial")}
