"""Selected device capability diagnostics without account or binding records."""
from __future__ import annotations
import re

from .availability import GRACE_SECONDS, RETRY_DELAYS
from .features import LABELS, sensitive


def scalar(value):
    if type(value) in (int,float,bool) and abs(value)<10**10:
        return value
    if isinstance(value,str) and re.fullmatch(r"[-+.\d:：]{1,10}|true|false|on|off",value,re.I):
        return value
    return None


def metadata(raw):
    result = {}
    for k,prop in raw.items():
        if sensitive(k):
            continue
        result[k] = {a:prop[a] for a in ("name","access","type","no_args") if a in prop}
        if prop.get("specs"):
            result[k]["specs"] = {str(n):str(v)[:64] for n,v in prop["specs"].items()
                if re.fullmatch(r"-?\d{1,8}|min|max|step|unit|unitName",str(n))
                and type(v) in (int,float,str,bool)}
    return result


def activity_diagnostics(hass, coordinator, device_id):
    """Return only status categories, never custom entity names or time-of-use data."""
    tracker = coordinator.activities.get(device_id)
    result = {
        "supported": coordinator.use_counters(device_id),
        "changes": tracker.count if tracker else 0,
        "last_source": tracker.source if tracker else None,
    }
    if hass is None:
        return result
    from homeassistant.helpers import entity_registry as er

    from .const import DOMAIN

    registry = er.async_get(hass)
    result["recorder_loaded"] = "recorder" in hass.config.components
    result["logbook_loaded"] = "logbook" in hass.config.components
    entities = {}
    for domain, key in (
        ("sensor", "last_activity"),
        ("binary_sensor", "WaterMaking"),
        ("binary_sensor", "Flushing"),
        ("binary_sensor", "WaterShortage"),
    ):
        uid = f"{device_id}_{domain}_{key}"
        entity_id = registry.async_get_entity_id(domain, DOMAIN, uid)
        row = registry.async_get(entity_id) if entity_id else None
        state = hass.states.get(entity_id) if entity_id else None
        if row is None:
            category = "not_registered"
        elif row.disabled_by is not None:
            category = "disabled"
        elif state is None:
            category = "missing"
        elif state.state in ("unknown", "unavailable"):
            category = state.state
        else:
            category = "available"
        entities[key] = category
    result["entities"] = entities
    return result


async def async_get_config_entry_diagnostics(hass,entry):
    c = getattr(entry,"runtime_data",None)
    report = {"devices":[]}
    if c is None:
        return report
    report["polling"] = {
        "interval_seconds": c._interval_seconds,
        "grace_seconds": GRACE_SECONDS,
        "retry_delays_seconds": list(RETRY_DELAYS),
        "auth_failed": c._auth_failed,
    }
    for device in c.selected_devices:
        i = device.iot_id
        props,services = c.templates.get(i,({},{}))
        state = (c.data or {}).get(i)
        values = state.properties if state else {}
        features = {}
        for k,label in LABELS.items():
            f = c.feature(i,k)
            features[k] = dict(label=label,field=f.field,source=f.source,access=f.access,
                              unit=f.unit,options=list(f.codes),bounds=f.bounds)
        health = c.health.get(i)
        availability = health.diagnostics(c._clock()) if health else {}
        availability["last_success_utc"] = (
            state.last_success.isoformat() if state and state.last_success else None
        )
        report["devices"].append(dict(model=device.model,
            online=bool(state and state.online and c.last_update_success and not c._auth_failed),
            availability=availability, activity=activity_diagnostics(hass,c,i),
            features=features,daily=c.daily.get(i,{}),tsl=metadata(props),services=metadata(services),
            properties={k:scalar(v) for k,v in values.items() if not sensitive(k)}))
    return report
