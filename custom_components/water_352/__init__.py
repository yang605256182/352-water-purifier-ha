"""352 Water Purifier integration setup.

The Home Assistant imports are deliberately kept inside the setup functions
so the cloud client (``api.py``) and the property catalogue can be imported by
unit tests and by ``tools/probe.py`` without a Home Assistant installation.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from .const import PLATFORMS

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant, ServiceCall
    from homeassistant.helpers.typing import ConfigType

    from .coordinator import Water352Coordinator

    Water352ConfigEntry = ConfigEntry[Water352Coordinator]
else:  # pragma: no cover - typing helper only
    Water352ConfigEntry = Any

_LOGGER = logging.getLogger(__name__)

async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register integration-wide actions."""
    await _async_register_services(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: Water352ConfigEntry
) -> bool:
    """Set up one 352 account."""
    from homeassistant.const import Platform
    from homeassistant.exceptions import ConfigEntryAuthFailed
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from .api import Water352Client
    from .const import CONF_ACCOUNT, CONF_PASSWORD
    from .coordinator import Water352Coordinator

    await _async_register_services(hass)

    account = entry.data.get(CONF_ACCOUNT)
    password = entry.data.get(CONF_PASSWORD)
    if not account or not password:
        raise ConfigEntryAuthFailed("The 352 account or password is missing")

    client = Water352Client(
        async_get_clientsession(hass),
        str(account),
        str(password),
    )
    coordinator = Water352Coordinator(hass, entry, client)
    from homeassistant.util import dt as dt_util
    from homeassistant.helpers.storage import Store

    coordinator.local_now = dt_util.now
    await coordinator.meters.async_load(Store(hass,1,f"water_352.daily.{entry.entry_id}"))
    entry.runtime_data = coordinator

    await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(
        entry, [Platform(platform) for platform in PLATFORMS]
    )
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: Water352ConfigEntry
) -> bool:
    """Unload a 352 account."""
    from homeassistant.const import Platform

    unload_ok = await hass.config_entries.async_unload_platforms(
        entry, [Platform(platform) for platform in PLATFORMS]
    )
    if unload_ok:
        coordinator = getattr(entry, "runtime_data", None)
        if coordinator is not None:
            await coordinator.async_shutdown()
    return unload_ok


async def _async_register_services(hass: HomeAssistant) -> None:
    import voluptuous as vol
    from homeassistant.exceptions import ServiceValidationError
    from homeassistant.helpers import device_registry as dr

    from .const import (
        ATTR_DEVICE_ID,
        ATTR_PROPERTY,
        ATTR_VALUE,
        DOMAIN,
        SERVICE_REFRESH,
        SERVICE_SET_PROPERTY,
    )
    from .properties import coerce_service_value

    if hass.services.has_service(DOMAIN, SERVICE_REFRESH):
        return

    set_property_schema = vol.Schema(
        {
            vol.Required(ATTR_DEVICE_ID): str,
            vol.Required(ATTR_PROPERTY): vol.All(
                str,
                vol.Length(min=1, max=64),
                vol.Match(r"^[A-Za-z0-9_]+$"),
            ),
            vol.Required(ATTR_VALUE): vol.Any(str, int, float, bool),
        }
    )

    async def async_refresh(call: ServiceCall) -> None:
        coordinators = [
            entry.runtime_data
            for entry in hass.config_entries.async_loaded_entries(DOMAIN)
            if getattr(entry, "runtime_data", None) is not None
        ]
        if coordinators:
            await asyncio.gather(
                *(
                    coordinator.async_request_refresh()
                    for coordinator in coordinators
                ),
                return_exceptions=False,
            )

    async def async_set_property(call: ServiceCall) -> None:
        device_id: str = call.data[ATTR_DEVICE_ID]
        property_key: str = call.data[ATTR_PROPERTY]
        value: Any = coerce_service_value(call.data[ATTR_VALUE])

        registry = dr.async_get(hass)
        device = registry.async_get(device_id)
        if device is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )
        iot_id = next(
            (
                identifier
                for domain, identifier in device.identifiers
                if domain == DOMAIN
            ),
            None,
        )
        if iot_id is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )

        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            coordinator = getattr(entry, "runtime_data", None)
            if coordinator is not None and (
                iot_id in coordinator.devices
                or iot_id in (coordinator.data or {})
            ):
                await coordinator.async_set_property(
                    iot_id, property_key, value
                )
                return

        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="device_not_found",
        )

    hass.services.async_register(DOMAIN, SERVICE_REFRESH, async_refresh)
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_PROPERTY,
        async_set_property,
        schema=set_property_schema,
    )

async def async_remove_entry(hass,entry):
    """Clean up local baselines when the user removes an account."""
    from homeassistant.helpers.storage import Store
    await Store(hass,1,f"water_352.daily.{entry.entry_id}").async_remove()
