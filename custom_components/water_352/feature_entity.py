"""Shared capability handling for 352Life model-dependent entities."""
from .entity import Water352Entity
from .features import LABELS, OPTIONS, SWITCHES, TOGGLES


def profile(device):
    return "s130" in (device.name + " " + device.model + " " + str(device.raw.get("productName",""))).casefold()


def supported(c, device, key):
    return bool(c.feature(device.iot_id,key).field) or profile(device)


def flush_switch(f):
    return (not f.service and f.is_switch and
            all(label in f.codes for label in TOGGLES))


class ModelEntity(Water352Entity):
    def __init__(self,c,device,key,platform):
        super().__init__(c, device, "HeatingSwitch" if key=="heat" else key, platform)
        self.key = key
        self._attr_name = LABELS["ratio" if key=="ratio_setting" else key]

    @property
    def binding(self):
        return self.coordinator.feature(self._iot_id,self.key)

    @property
    def decoded(self):
        f = self.binding
        if not self.device_state:
            return None
        return f.read(self.key,self.device_state.properties.get(f.field))

    @property
    def available(self):
        if not super().available:
            return False
        f = self.binding
        if self.key in ("daily","waste","ratio"):
            return True
        if not f.writable:
            return False
        if self.key == "flush":
            return f.service or "开启" in f.codes
        if self.key in SWITCHES:
            return all(n in f.codes for n in TOGGLES)
        if self.key in OPTIONS:
            return bool(f.codes)
        return f.unit=="ml" and bool(f.bounds)

    @property
    def extra_state_attributes(self):
        return {"source":self.binding.source, "property":self.binding.field or None}

    async def write(self,value):
        await self.coordinator.async_set_feature(self._iot_id,self.key,value)
