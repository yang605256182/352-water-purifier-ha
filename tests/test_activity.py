"""Synthetic S130 snapshots, coordinator, device entities and activity diagnostics."""

import json
import sys
import unittest
from datetime import UTC, datetime, timedelta
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from custom_components.water_352.activity import Activity, binary_value
from custom_components.water_352.api import Device, Water352ConnectionError
from custom_components.water_352.diagnostics import async_get_config_entry_diagnostics
from tests.test_coordinator import load_coordinator
from tests.test_daily import template
from tests.test_s130 import platforms

NOW = datetime(2026, 12, 16, 8, 10, 0, tzinfo=UTC)


class ReadingTests(unittest.TestCase):
    def test_four_work_codes(self):
        for value, making, flushing in [(0, False, False), (1, True, False),
                                        (2, False, True), (3, False, False)]:
            self.assertIs(binary_value("WaterMaking", str(value)), making)
            self.assertIs(binary_value("Flushing", value), flushing)
        for bad in (None, -1, True, "n/a", 1.5, "NaN", 4):
            self.assertIsNone(binary_value("WaterMaking", bad))

    def test_water_present_is_not_shortage(self):
        self.assertIs(binary_value("WaterShortage", 1), False)
        self.assertIs(binary_value("WaterShortage", "0"), True)
        self.assertIsNone(binary_value("WaterShortage", 2))

    def test_invalid_and_reset(self):
        activity = Activity()
        for total in (1000, 0, 1000, None, "nan", 1000, 0, 10):
            activity.observe({"TotalPureWater": total}, NOW)
        self.assertEqual(activity.count, 0)
        activity.observe({"TotalPureWater": 151}, NOW)
        self.assertEqual(activity.delta_ml, 141)

    def test_device_isolation(self):
        first, second = Activity(), Activity()
        first.observe({"TotalPureWater": 500}, NOW)
        second.observe({"TotalPureWater": 50}, NOW)
        first.observe({"TotalPureWater": 650}, NOW)
        self.assertEqual(first.delta_ml, 150)
        self.assertIsNone(second.label)


class DeviceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = NOW
        self.raw = dict(WorkState=0, TotalPureWater=100000, TotalWasteWater=10000,
                        OnePureWater=200, OneWaterTime=8, WaterDepletionStatus=1,
                        TDS_ALERT=0, OneTimeProducedWater=0, SetPureWasteRatio=0)
        self.client = NS(
            async_get_thing_info=AsyncMock(return_value={}),
            async_get_tsl=AsyncMock(return_value=template()),
            async_counter_before=AsyncMock(return_value=None),
            async_ensure_session=AsyncMock(), async_get_properties=AsyncMock(return_value=self.raw),
            async_list_devices=AsyncMock(return_value=[Device("secret", model="净水器")]),
        )
        self.entry = NS(entry_id="test", options={})
        self.c = load_coordinator(lambda *a: lambda: None)(NS(), self.entry, self.client)
        self.entry.runtime_data = self.c
        self.c.local_now = lambda: self.now
        await self.poll()
        entities = []
        for platform in platforms(include_binary=True)[:-1]:
            await platform.async_setup_entry(None, self.entry, entities.extend)
        self.items = {e._attr_unique_id.removeprefix("secret_"): e for e in entities}
        self.assertEqual(len(entities), len(self.items))
        self.event = self.items["sensor_last_activity"]

    async def poll(self, **updates):
        self.now += timedelta(seconds=60)
        self.raw.update(updates)
        self.c.data = await self.c._async_update_data()

    async def asyncTearDown(self):
        await self.c.async_shutdown()

    async def test_first_sample_and_repeated_polls(self):
        self.assertEqual(self.event.native_value, "等待新活动")
        self.assertTrue(self.event.available)
        self.assertIsNone(self.event.extra_state_attributes)
        await self.poll(OnePureWater=600, OneWaterTime=15, RawWaterTDS=145)
        self.assertEqual(self.event.native_value, "等待新活动")
        self.assertEqual(self.c.activities["secret"].count, 0)

    async def test_short_uses_between_two_idle_polls(self):
        await self.poll(TotalPureWater=100446)
        first = self.event.native_value
        self.assertIn("新增纯水 446 mL", first)
        self.assertEqual(self.event.extra_state_attributes["source"], "TotalPureWater")
        self.assertFalse(self.items["binary_sensor_WaterMaking"].is_on)
        await self.poll()
        self.assertEqual(self.event.native_value, first)
        await self.poll(TotalPureWater=100892)
        self.assertNotEqual(first, self.event.native_value)
        self.assertEqual(self.c.activities["secret"].count, 2)
        self.assertEqual(self.items["sensor_daily"].native_value, 0.892)

    async def test_start_flush_wait_and_direct_priority(self):
        await self.poll(WorkState=1)
        self.assertTrue(self.items["binary_sensor_WaterMaking"].is_on)
        self.assertIn("开始制水", self.event.native_value)
        await self.poll(WorkState=2, WaterDepletionStatus="0")
        self.assertTrue(self.items["binary_sensor_Flushing"].is_on)
        self.assertTrue(self.items["binary_sensor_WaterShortage"].is_on)
        self.assertIn("开始冲洗", self.event.native_value)
        await self.poll(WorkState=3)
        self.assertFalse(self.items["binary_sensor_WaterMaking"].is_on)
        self.assertIn("等待制水", self.event.native_value)
        await self.poll(WorkState=1, WaterMaking=0)
        self.assertFalse(self.items["binary_sensor_WaterMaking"].is_on)

    async def test_cache_and_recovery_do_not_replay(self):
        await self.poll(WorkState=2)
        previous = self.event.native_value
        self.client.async_get_properties.side_effect = Water352ConnectionError("offline")
        await self.poll()
        self.assertTrue(self.event.available)
        self.client.async_get_properties.side_effect = None
        await self.poll(WorkState=0, TotalPureWater=101000)
        self.assertEqual(self.event.native_value, previous)
        await self.poll(TotalPureWater=101010)
        self.assertEqual(self.event.extra_state_attributes["pure_water_delta_ml"], 10)

    async def test_health_diagnostics(self):
        await self.poll(TotalPureWater=100550)
        helper = ModuleType("homeassistant.helpers")
        registry = NS(async_get_entity_id=lambda *args: "sensor.private",
                      async_get=lambda key: NS(disabled_by=None))
        helper.entity_registry = NS(async_get=lambda hass: registry)
        hass = NS(config=NS(components={"recorder", "logbook"}),
                  states={"sensor.private": NS(state=self.event.native_value)})
        with patch.dict(sys.modules, {"homeassistant.helpers": helper}):
            report = await async_get_config_entry_diagnostics(hass, self.entry)
        data = report["devices"][0]["activity"]
        self.assertEqual(data["changes"], 1)
        self.assertEqual(data["entities"]["last_activity"], "available")
        self.assertTrue(data["recorder_loaded"] and data["logbook_loaded"])
        self.assertNotIn("private", json.dumps(data))
        self.assertNotIn("secret", json.dumps(data))
