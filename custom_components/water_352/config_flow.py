"""Config and options flow for 352 Water Purifier."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import Device, Water352AuthError, Water352Client, Water352ConnectionError, Water352Error
from .const import (
    CONF_ACCOUNT,
    CONF_DEVICES,
    CONF_INCLUDE_UNKNOWN,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .features import LABELS, OPTIONS, SWITCHES, TOGGLES, learn, match_liters
from .properties import as_number, is_probably_water_device, mask_account


class Water352ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the UI configuration flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._account: str = ""
        self._password: str = ""
        self._devices: list[Device] = []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            self._account = str(user_input[CONF_ACCOUNT]).strip()
            self._password = str(user_input[CONF_PASSWORD])
            try:
                self._devices = await self._async_fetch_devices(
                    self._account, self._password
                )
            except Water352AuthError:
                errors["base"] = "invalid_auth"
            except Water352ConnectionError:
                errors["base"] = "cannot_connect"
            except Water352Error:
                errors["base"] = "unknown"
            else:
                if not self._devices:
                    errors["base"] = "no_devices"
                elif not any(self._is_water(d) for d in self._devices):
                    errors["base"] = "no_water_devices"
                elif len(self._devices) == 1:
                    return await self._async_finish([self._devices[0].iot_id])
                else:
                    return await self.async_step_select_devices()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ACCOUNT): TextSelector(
                        TextSelectorConfig(
                            type=TextSelectorType.TEL,
                            autocomplete="username",
                        )
                    ),
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(
                            type=TextSelectorType.PASSWORD,
                            autocomplete="current-password",
                        )
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_select_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if not self._devices:
            return self.async_abort(reason="no_devices")

        if user_input is not None:
            selected = {
                str(device_id)
                for device_id in user_input.get(CONF_DEVICES, [])
            }
            chosen = [
                device for device in self._devices if device.iot_id in selected
            ]
            if not chosen:
                errors["base"] = "no_devices_selected"
            elif not any(self._is_water(device) for device in chosen):
                errors["base"] = "no_water_devices"
            else:
                return await self._async_finish(
                    [device.iot_id for device in chosen]
                )

        defaults = [
            device.iot_id for device in self._devices if self._is_water(device)
        ] or [device.iot_id for device in self._devices]

        return self.async_show_form(
            step_id="select_devices",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICES, default=defaults): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                {
                                    "value": device.iot_id,
                                    "label": self._device_label(device),
                                }
                                for device in self._devices
                            ],
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders={
                "account": mask_account(self._account),
                "count": str(len(self._devices)),
            },
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        account = str(entry.data.get(CONF_ACCOUNT, ""))
        errors: dict[str, str] = {}

        if user_input is not None:
            password = str(user_input[CONF_PASSWORD])
            try:
                await self._async_fetch_devices(account, password)
            except Water352AuthError:
                errors["base"] = "invalid_auth"
            except Water352ConnectionError:
                errors["base"] = "cannot_connect"
            except Water352Error:
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data={**entry.data, CONF_PASSWORD: password},
                    reason="reauth_successful",
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(
                            type=TextSelectorType.PASSWORD,
                            autocomplete="current-password",
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders={"account": mask_account(account)},
        )

    async def _async_finish(self, selected: list[str]) -> ConfigFlowResult:
        await self.async_set_unique_id(f"{DOMAIN}:{self._account.casefold()}")
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=f"352 · {mask_account(self._account)}",
            data={
                CONF_ACCOUNT: self._account,
                CONF_PASSWORD: self._password,
            },
            options={
                CONF_DEVICES: selected,
                CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
                CONF_INCLUDE_UNKNOWN: False,
            },
        )

    async def _async_fetch_devices(
        self, account: str, password: str
    ) -> list[Device]:
        client = Water352Client(
            async_get_clientsession(self.hass), account, password
        )
        return await client.async_list_devices()

    @staticmethod
    def _is_water(device: Device) -> bool:
        return is_probably_water_device(device.category, device.name)

    @staticmethod
    def _device_label(device: Device) -> str:
        model = device.model or device.category or "352"
        return f"{device.name} · {model}"

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return Water352OptionsFlow()


class Water352OptionsFlow(OptionsFlowWithReload):
    """Manage the polling interval and selected devices."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        coordinator = getattr(self.config_entry, "runtime_data", None)
        if coordinator is None:
            return self.async_abort(reason="no_devices")
        devices = list(coordinator.devices.values())
        if not devices:
            return self.async_abort(reason="no_devices")

        errors: dict[str, str] = {}
        current = self.config_entry.options

        if user_input is not None:
            selected = {
                str(device_id)
                for device_id in user_input.get(CONF_DEVICES, [])
            }
            chosen = [device for device in devices if device.iot_id in selected]
            if not chosen:
                errors["base"] = "no_devices_selected"
            elif not any(
                is_probably_water_device(device.category, device.name)
                for device in chosen
            ):
                errors["base"] = "no_water_devices"
            else:
                self.pending_options = {
                    **current,
                    CONF_DEVICES: [d.iot_id for d in chosen],
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_INCLUDE_UNKNOWN: bool(user_input.get(CONF_INCLUDE_UNKNOWN, False)),
                }
                if user_input.get("learn_settings"):
                    return await self.async_step_feature()
                return self.async_create_entry(title="",data=self.pending_options)

        valid_ids = {device.iot_id for device in devices}
        defaults = [
            device_id
            for device_id in (current.get(CONF_DEVICES) or [])
            if device_id in valid_ids
        ]
        if not defaults:
            defaults = [
                device.iot_id
                for device in devices
                if is_probably_water_device(device.category, device.name)
            ] or [device.iot_id for device in devices]

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICES, default=defaults): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                {
                                    "value": device.iot_id,
                                    "label": Water352ConfigFlow._device_label(device),
                                }
                                for device in devices
                            ],
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    ),
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=int(
                            current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL,
                            max=MAX_SCAN_INTERVAL,
                            step=10,
                            unit_of_measurement="s",
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Optional("learn_settings",default=False): BooleanSelector(),
                    vol.Optional(
                        CONF_INCLUDE_UNKNOWN,
                        default=bool(current.get(CONF_INCLUDE_UNKNOWN, False)),
                    ): BooleanSelector(),
                }
            ),
            errors=errors,
        )

    async def async_step_feature(self, user_input=None):
        c = self.config_entry.runtime_data
        devices = {k:c.devices[k].name for k in self.pending_options[CONF_DEVICES] if k in c.devices}
        keys = {k:LABELS[k] for k in (*OPTIONS,*SWITCHES,"daily","waste")}
        keys["reset"] = "清除此设备的学习记录"
        if user_input:
            self.did = user_input["target"]
            self.feature_key = user_input["setting"]
            self.saved = dict(self.pending_options.get("mappings",{}))
            self.bindings = dict(self.saved.get(self.did,{}))
            if self.feature_key=="reset":
                self.saved.pop(self.did,None)
                return self._finish_learning()
            if self.feature_key in ("daily","waste"):
                if c.use_counters(self.did):
                    return self.async_abort(reason="daily_counters")
                return await self.async_step_units()
            try:
                self.first = await c.client.async_get_properties(self.did)
            except Water352Error:
                return self.async_abort(reason="read_error")
            if not self.first:
                return self.async_abort(reason="read_error")
            return await self.async_step_pair()
        return self.async_show_form(step_id="feature",data_schema=vol.Schema({
            vol.Required("target",default=next(iter(devices))):vol.In(devices),
            vol.Required("setting"):vol.In(keys)}))

    def _finish_learning(self):
        self.pending_options["mappings"] = self.saved
        return self.async_create_entry(title="",data=self.pending_options)

    async def async_step_units(self,user_input=None):
        c = self.config_entry.runtime_data
        f = c.feature(self.did,self.feature_key)
        if not f.field:
            self.samples = []
            return await self.async_step_liters()
        if user_input:
            self.bindings[self.feature_key] = {"field":f.field,"unit":user_input["unit"]}
            self.saved[self.did] = self.bindings
            return self._finish_learning()
        state = (c.data or {}).get(self.did)
        raw = state.properties.get(f.field) if state else None
        return self.async_show_form(step_id="units",data_schema=vol.Schema({
            vol.Required("unit"):vol.In(["ml","L","m³"])}),
            description_placeholders={"name":LABELS[self.feature_key],"field":f.field,"raw":str(raw)})

    async def async_step_pair(self,user_input=None):
        c = self.config_entry.runtime_data
        key = self.feature_key
        errors = {}
        if user_input:
            try:
                last = await c.client.async_get_properties(self.did)
                record = learn(key,self.first,last,user_input["before"],user_input["after"],
                               c.templates.get(self.did,({},{}))[0],self.bindings)
            except Water352Error:
                errors["base"] = "read_error"
            except ValueError as err:
                errors["base"] = str(err)
            else:
                self.record = record
                self.original = user_input["before"]
                return await self.async_step_verify()
        opts = OPTIONS.get(key,TOGGLES)
        learned = "、".join(self.bindings.get(key,{}).get("codes",{})) or "无"
        return self.async_show_form(step_id="pair",data_schema=vol.Schema({
            vol.Required("before"):vol.In(opts),vol.Required("after"):vol.In(opts)}),
            description_placeholders={"name":LABELS[key],"learned":learned},errors=errors)

    async def async_step_verify(self,user_input=None):
        errors = {}
        if user_input is not None:
            try:
                current = await self.config_entry.runtime_data.client.async_get_properties(self.did)
            except Water352Error:
                errors["base"] = "read_error"
            else:
                if current.get(self.record["field"]) == self.record["codes"][self.original]:
                    self.bindings[self.feature_key] = self.record
                    self.saved[self.did] = self.bindings
                    return self._finish_learning()
                errors["base"] = "not_restored"
        return self.async_show_form(step_id="verify",data_schema=vol.Schema({}),errors=errors,
            description_placeholders={"name":LABELS[self.feature_key],"original":self.original})

    async def async_step_liters(self,user_input=None):
        c = self.config_entry.runtime_data
        errors = {}
        if user_input is not None:
            n = as_number(user_input.get("liters"))
            if n is None or not 0<=n<=100000:
                errors["base"] = "bad_volume"
            else:
                try:
                    raw = await c.client.async_get_properties(self.did)
                except Water352Error:
                    errors["base"] = "read_error"
                else:
                    if not self.samples:
                        self.samples.append((n,raw))
                    else:
                        try:
                            found = match_liters(self.feature_key,[*self.samples,(n,raw)],
                                c.templates.get(self.did,({},{}))[0],self.bindings)
                        except ValueError as err:
                            errors["base"] = str(err)
                        else:
                            self.bindings[self.feature_key] = found
                            self.saved[self.did] = self.bindings
                            return self._finish_learning()
        return self.async_show_form(step_id="liters",data_schema=vol.Schema({vol.Required("liters"):str}),
            description_placeholders={"name":LABELS[self.feature_key],"index":str(1+len(self.samples))},errors=errors)
