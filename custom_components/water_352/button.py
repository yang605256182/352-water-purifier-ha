"""One-shot flush. Never use automatic flushing or flush status as a command."""
from homeassistant.components.button import ButtonEntity
from .feature_entity import ModelEntity, flush_switch, supported

PARALLEL_UPDATES = 0


async def async_setup_entry(hass,entry,async_add_entities):
    c=entry.runtime_data
    async_add_entities([Flush(c,d,"flush","button") for d in c.selected_devices
        if supported(c,d,"flush") and not flush_switch(c.feature(d.iot_id,"flush"))])


class Flush(ModelEntity,ButtonEntity):
    _attr_icon="mdi:water-sync"

    async def async_press(self):
        await self.write("开启")
