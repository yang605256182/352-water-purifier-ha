"""Exercise the real coordinator against a minimal HA listener/timer contract."""
import asyncio
import importlib.util
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, patch


def callback(fn):
    fn.runs_on_loop = True
    return fn


class TestAuthErrorForHA(Exception):
    __test__ = False


class RefreshFailed(Exception):
    pass


class CoordinatorBase:
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, hass, *args, **kwargs):
        self.hass = hass
        self.data = {}
        self.polls = 0
        self.stopped = False
        self.last_update_success = True
        self.notifications = 0

    def async_update_listeners(self):
        self.notifications += 1

    def async_add_listener(self, fn):
        self._schedule_refresh()

    def _schedule_refresh(self):
        self.polls += 1

    async def async_shutdown(self):
        self.stopped = True

    async def async_request_refresh(self):
        self.polls += 1


def load_coordinator(later):
    modules = {}
    def module(name, **attrs):
        obj = modules[name] = ModuleType(name)
        vars(obj).update(attrs)
    module("homeassistant")
    module("homeassistant.config_entries", ConfigEntry=object)
    module("homeassistant.core", HomeAssistant=object, callback=callback)
    module("homeassistant.exceptions", ConfigEntryAuthFailed=TestAuthErrorForHA, HomeAssistantError=Exception)
    module("homeassistant.helpers")
    module("homeassistant.helpers.event", async_call_later=later)
    module("homeassistant.helpers.update_coordinator", DataUpdateCoordinator=CoordinatorBase,
           UpdateFailed=RefreshFailed)
    path = Path(__file__).parents[1]/"custom_components/water_352/coordinator.py"
    name = "custom_components.water_352._test_coordinator"
    spec = importlib.util.spec_from_file_location(name, path)
    obj = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {**modules, name:obj}):
        spec.loader.exec_module(obj)
    return obj.Water352Coordinator


class TestCoordinator(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.timers = []
        def later(hass, delay, fn):
            self.assertEqual(delay, 2.5)
            self.assertTrue(getattr(fn, "runs_on_loop", False))
            self.timers.append(fn)
            return lambda: self.timers.remove(fn)
        self.tasks = []
        hass = SimpleNamespace(async_create_task=lambda coro:self.tasks.append(asyncio.create_task(coro)))
        entry = SimpleNamespace(options={},entry_id="local-test")
        self.client = SimpleNamespace(async_set_properties=AsyncMock())
        self.c = load_coordinator(later)(hass,entry,self.client)
        self.c.devices = {"dev1":object(), "dev2":object()}
        self.c.data = {i:SimpleNamespace(online=True, error=None, properties={})
                       for i in self.c.devices}

    def test_first_listener(self):
        self.c.async_add_listener(lambda:None)
        self.assertEqual(self.c.polls,1)
        self.assertFalse(self.timers)

    async def test_coalescing_and_independent_devices(self):
        for device in ("dev1","dev1","dev2"):
            await self.c.async_set_property(device,"test",1)
        self.assertEqual(self.client.async_set_properties.await_count,3)
        self.assertEqual(len(self.timers),2)
        for fn in self.timers:
            fn(None)
        await asyncio.gather(*self.tasks)
        self.assertFalse(self.c._cancel_pending_refresh)
        self.assertEqual(self.c.polls,2)

    async def test_shutdown(self):
        await self.c.async_set_property("dev1","test",1)
        await self.c.async_shutdown()
        self.assertTrue(self.c.stopped)
        self.assertFalse(self.timers)
        self.assertFalse(self.c._cancel_pending_refresh)
