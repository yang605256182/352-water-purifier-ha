"""Deterministic regression tests for outages. No live account or network."""
import asyncio
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from custom_components.water_352.api import (
    Device, Water352ApiError, Water352AuthError, Water352Client, Water352ConnectionError,
)
from custom_components.water_352.diagnostics import async_get_config_entry_diagnostics
from tests.fakes import FakeBackend, FakeSession
from tests.test_coordinator import RefreshFailed, TestAuthErrorForHA, load_coordinator
from tests.test_daily import template
from tests.test_s130 import platforms


class TestOutages(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = 0
        self.events = []
        self.tasks = []
        self.raw = {
            "PowerSwitch": 1, "RawWaterTDS": 171, "TotalPureWater": 12345,
            "TotalWasteWater": 5353, "TDS_ALERT": 20, "SetPureWasteRatio": 0,
            "OneTimeProducedWater": 200, "PureWasteRatio": 3.7,
        }
        self.client = NS(
            async_ensure_session=AsyncMock(),
            async_list_devices=AsyncMock(return_value=[Device("privateId",model="S130")]),
            async_get_thing_info=AsyncMock(return_value={}),
            async_get_tsl=AsyncMock(return_value=template()),
            async_get_properties=AsyncMock(return_value=self.raw),
            async_counter_before=AsyncMock(return_value=None),
            async_set_properties=AsyncMock(), async_invoke_flush=AsyncMock(),
        )
        hass = NS(async_create_task=lambda coro:self.tasks.append(asyncio.create_task(coro)))
        self.entry = NS(entry_id="mock",options={})
        self.c = self.entry.runtime_data = load_coordinator(self.later)(hass,self.entry,self.client)
        self.c._clock = lambda: self.now
        self.c.async_request_refresh = self.refresh
        await self.refresh()

    def later(self,hass,delay,fn):
        self.assertTrue(fn.runs_on_loop)
        event = NS(at=self.now+delay, fn=fn, active=True)
        self.events.append(event)
        return lambda: setattr(event,"active",False)

    @property
    def due(self):
        return sorted(e.at for e in self.events if e.active)

    async def advance(self,to):
        while self.due and min(self.due) <= to:
            self.now = min(self.due)
            for event in list(self.events):
                if event.active and event.at == self.now:
                    event.active = False
                    event.fn(None)
            if self.tasks:
                await asyncio.gather(*self.tasks)
                self.tasks.clear()
        self.now = to

    async def refresh(self):
        try:
            self.c.data = await self.c._async_update_data()
            self.c.last_update_success = True
        except Exception:
            self.c.last_update_success = False
            raise

    @property
    def state(self):
        return self.c.data["privateId"]

    async def test_transient_retains_entities_then_recovers(self):
        entities = []
        for platform in platforms()[:-1]:
            await platform.async_setup_entry(None,self.entry,entities.extend)
        active = [ent for ent in entities if ent.available]
        self.assertGreater(len(active),4)
        success = self.state.last_success
        saved = dict(self.state.properties)
        saved_daily = json.dumps(self.c.meters.records,sort_keys=True)
        self.now = 60
        self.client.async_get_properties.side_effect = [
            Water352ConnectionError("secret"),dict(self.raw,TotalPureWater=13345),
        ]
        await self.refresh()
        self.assertTrue(all(ent.available for ent in active))
        self.assertTrue(self.state.online)
        self.assertEqual(self.state.properties,saved)
        self.assertEqual(self.state.last_success,success)
        self.assertEqual(json.dumps(self.c.meters.records,sort_keys=True),saved_daily)
        self.assertEqual(self.due,[70,150])
        with self.assertRaisesRegex(Exception,"未发送"):
            await self.c.async_set_property("privateId","PowerSwitch",0)
        for key in ("flush","purity","volume"):
            with self.assertRaisesRegex(Exception,"未发送"):
                await self.c.async_set_feature("privateId",key,"20")
        self.client.async_invoke_flush.assert_not_called()
        self.client.async_set_properties.assert_not_called()
        await self.advance(70)
        self.assertTrue(all(ent.available for ent in active))
        self.assertIsNone(self.state.error)
        self.assertEqual(self.due,[])
        self.assertEqual(self.c.daily["privateId"]["daily"]["liters"],1)
        diag = await async_get_config_entry_diagnostics(None,self.entry)
        health = diag["devices"][0]["availability"]
        self.assertFalse(health["using_cache"])
        self.assertEqual(health["recoveries"],1)
        self.assertEqual(health["last_reason"],"properties/connection")
        self.assertNotIn("secret",json.dumps(diag))
        self.assertNotIn("privateId",json.dumps(diag))
        await self.advance(151)
        self.assertTrue(self.state.online)

    async def test_repeated_failures_cannot_extend_grace(self):
        self.now = 60
        self.client.async_get_properties.side_effect = TimeoutError()
        await self.refresh()
        await self.advance(70)
        self.assertEqual(self.due,[100,150])
        await self.advance(100)
        self.assertEqual(self.due,[150])
        self.assertEqual(self.client.async_get_properties.await_count,4)
        await self.advance(149)
        await self.refresh()
        self.assertTrue(self.state.online)
        self.assertEqual(self.due,[150])
        await self.advance(150)
        self.assertFalse(self.state.online)
        self.assertEqual(self.c.notifications,1)
        self.assertEqual(self.due,[])
        await self.refresh()
        self.assertFalse(self.state.online)
        self.assertEqual(self.due,[])
        self.client.async_get_properties.side_effect = None
        await self.refresh()
        self.assertTrue(self.state.online)
        self.assertEqual(self.c.health["privateId"].expired,1)

    async def test_overdue_cache_not_reused(self):
        self.now = 300
        self.client.async_get_properties.side_effect = Water352ConnectionError()
        await self.refresh()
        self.assertFalse(self.state.online)
        self.assertEqual(self.due,[])

    async def test_account_failure_retry_and_cancel(self):
        self.client.async_ensure_session.side_effect = Water352ConnectionError("secret")
        await self.refresh()
        self.assertTrue(self.state.online)
        self.assertEqual(self.c.health["privateId"].last_problem,"session/connection")
        self.assertEqual(self.due,[10,90])
        self.client.async_ensure_session.side_effect = None
        await self.refresh()
        self.assertIsNone(self.state.error)
        self.assertEqual(self.due,[])
        await self.advance(100)
        self.assertEqual(self.client.async_get_properties.await_count,2)

    async def test_invalid_properties_are_not_measurements(self):
        for value in ({},None,{"x":None},{"items":[]},{"properties":{}},[]):
            self.client.async_get_properties.return_value = value
            await self.refresh()
            self.assertTrue(self.state.online)
            self.assertEqual(self.state.error,"empty_properties")
            self.assertEqual(self.state.properties,self.raw)
        self.client.async_get_properties.return_value = {"PowerSwitch":0}
        await self.refresh()
        self.assertEqual(self.state.properties,{"PowerSwitch":0})
        self.assertIsNone(self.state.error)

    async def test_empty_list_does_not_remove_entities(self):
        self.c._last_device_refresh = None
        self.client.async_list_devices.return_value = []
        await self.refresh()
        self.assertTrue(self.state.online)
        self.assertEqual(self.state.error,"missing_binding")
        self.assertEqual(self.client.async_get_properties.await_count,1)
        self.client.async_list_devices.return_value = [Device("privateId",model="S130")]
        await self.advance(10)
        self.assertTrue(self.state.online)
        self.assertIsNone(self.state.error)
        self.assertEqual(self.client.async_get_properties.await_count,2)

    async def test_device_list_exception_does_not_hide_current_readings(self):
        self.c._last_device_refresh = None
        self.client.async_list_devices.side_effect = Water352ConnectionError()
        self.raw["RawWaterTDS"] = 104
        await self.refresh()
        self.assertEqual(self.state.properties["RawWaterTDS"],104)
        self.assertIsNone(self.state.error)

    async def test_another_device_independent(self):
        self.c._last_device_refresh = None
        self.client.async_list_devices.return_value.append(Device("other"))
        async def read(i):
            if i == "privateId":
                raise Water352ApiError(500,"gateway")
            return {"PowerSwitch":1}
        self.client.async_get_properties.side_effect = read
        await self.refresh()
        self.assertTrue(self.c.data["other"].online)
        self.assertTrue(self.state.online)
        await self.advance(91)
        self.assertFalse(self.state.online)
        self.assertTrue(self.c.data["other"].online)
        await self.c.async_set_property("other","PowerSwitch",0)
        self.client.async_set_properties.assert_awaited_once()

    async def test_explicit_offline_and_unbound(self):
        for msg in ("device offline","device is offline","设备不在线","已解绑"):
            self.client.async_get_properties.side_effect = Water352ApiError(2002,msg)
            await self.refresh()
            self.assertFalse(self.state.online)
            self.assertFalse(self.due)
            self.client.async_get_properties.side_effect = Water352ConnectionError("temporary")
            await self.refresh()
            self.assertFalse(self.state.online)
            self.client.async_get_properties.side_effect = None
            await self.refresh()
            self.assertTrue(self.state.online)

    async def test_auth_is_not_cached(self):
        self.client.async_get_properties.side_effect = Water352ConnectionError()
        await self.refresh()
        self.client.async_get_properties.side_effect = Water352AuthError("secret")
        with self.assertRaises(TestAuthErrorForHA):
            await self.refresh()
        self.assertEqual(self.due,[])
        self.assertFalse(self.c.last_update_success)
        self.client.async_ensure_session.side_effect = Water352AuthError("secret")
        with self.assertRaises(TestAuthErrorForHA):
            await self.refresh()

    async def test_session_transport_is_not_an_auth_failure(self):
        client = Water352Client(None,"example","example")
        client._async_oa_login_at = AsyncMock(side_effect=Water352ConnectionError("timeout"))
        with self.assertRaises(Water352ConnectionError):
            await client._async_oa_login("test")
        self.assertEqual(client._async_oa_login_at.await_count,2)
        client._async_oa_login_at.side_effect = Water352AuthError("rejected")
        with self.assertRaises(Water352AuthError):
            await client._async_oa_login("test")

    async def test_token_rejected_twice(self):
        backend = FakeBackend(property_failures=2)
        client = Water352Client(FakeSession(backend),"example","example")
        with self.assertRaises(Water352AuthError):
            await client.async_get_properties("iot-device-1")
        self.assertEqual(backend.auth_count,2)

    async def test_shutdown_cancels_retries(self):
        self.client.async_get_properties.side_effect = Water352ConnectionError()
        await self.refresh()
        await self.c.async_shutdown()
        self.assertFalse(self.due)
        await self.advance(200)
        self.assertEqual(self.client.async_get_properties.await_count,2)

    async def test_no_data_at_startup(self):
        self.c.data = {}
        self.client.async_get_properties.return_value = {}
        with self.assertRaises(RefreshFailed):
            await self.refresh()
        self.assertFalse(self.due)

    async def test_cancelled_poll(self):
        self.client.async_get_properties.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.refresh()
        self.assertFalse(self.due)
