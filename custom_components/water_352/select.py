"""Set output limits, purity and waste ratio. No water dispensing command."""
from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import HomeAssistantError
from .feature_entity import ModelEntity, supported
from .features import OPTIONS

PARALLEL_UPDATES = 0


async def async_setup_entry(hass,entry,async_add_entities):
    c = entry.runtime_data
    async_add_entities([Setting(c,d,k,"select") for d in c.selected_devices
                        for k in OPTIONS if supported(c,d,k)])


class Setting(ModelEntity,SelectEntity):
    @property
    def options(self):
        f = self.binding
        choices = [n for n in OPTIONS[self.key] if n in f.codes]
        if self.key=="volume" and f.unit=="ml" and f.bounds and "自定义出水量" not in choices:
            choices.append("自定义出水量")
        return choices or list(OPTIONS[self.key])

    @property
    def current_option(self):
        value = self.decoded
        return value if value in self.options else None

    async def async_select_option(self,option):
        if option=="自定义出水量" and option not in self.binding.codes:
            previous = self.coordinator.last_custom.get(self._iot_id)
            if previous is None:
                raise HomeAssistantError("请先在“自定义出水量”数字框中输入毫升数。以后选此项可恢复上次的自定义水量。")
            await self.coordinator.async_set_feature(self._iot_id,"custom",previous)
            return
        if option not in self.options:
            raise HomeAssistantError("该设备未提供此选项")
        await self.write(option)
