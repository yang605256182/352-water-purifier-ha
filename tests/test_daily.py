"""Regression checks for the 352 S130 schema, no real identifiers or readings."""
import json
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

from custom_components.water_352.daily import DailyMeters, historical_value
from custom_components.water_352.api import Device, Water352Client, Water352ConnectionError
from custom_components.water_352.features import parse_model, resolve, OPTIONS
from tests.test_s130 import platforms, prop
from tests.test_coordinator import load_coordinator


def template():
    return dict(properties=[
        prop("SetPureWasteRatio","设置纯废比","enum",{"0":"自动调节","1":"1比1","2":"2比1","3":"3比1","4":"4比1"}),
        prop("PureWasteRatio","纯废比","double",dict(min="0",max="100",step="0.01"),"r"),
        prop("WasteWaterAdjustStatus","废水调节状态","bool",{"0":"手动","1":"自动"}),
        prop("OneTimeProducedWater","单次制水设置","int",dict(min="0",max="65536",step="1",unit="mL")),
        prop("TDS_ALERT","TDS提醒设置值","int",dict(min="0",max="255",step="5")),
        prop("TotalPureWater","总纯水出水量","double",dict(unit="mL"),"r"),
        prop("TotalWasteWater","总废水出水量","double",dict(unit="mL"),"r"),
        prop("OnePureWater","单次纯水量","int",dict(unit="mL"),"r"),
        prop("OneWasteWater","单次废水量","int",dict(unit="mL"),"r")])


class TestControls(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.raw=dict(SetPureWasteRatio=0,PureWasteRatio=3.65,OneTimeProducedWater=0,TDS_ALERT=0,
                      TotalPureWater=10000,TotalWasteWater=3000,OneWasteWater=20,OnePureWater=60)
        self.client=NS(async_set_properties=AsyncMock(),async_get_thing_info=AsyncMock(return_value={}),
                       async_get_tsl=AsyncMock(return_value=template()),async_counter_before=AsyncMock(return_value=None),
                       async_ensure_session=AsyncMock(),async_get_properties=AsyncMock(return_value=self.raw),
                       async_list_devices=AsyncMock(return_value=[Device("d",model="净水器")]))
        e=NS(entry_id="mock",options={})
        c=self.c=load_coordinator(lambda *args:lambda:None)(NS(),e,self.client)
        e.runtime_data=c
        c.last_update_success=True
        c.data=await c._async_update_data()
        ents=[]
        for platform in platforms()[:-1]:
            await platform.async_setup_entry(None,e,ents.extend)
        self.entities={ent._attr_unique_id[2:]:ent for ent in ents}
        self.assertEqual(len(self.entities),len(ents))

    async def test_defaults_and_all_writes(self):
        for k,v in (("ratio_setting","自动"),("purity","不设置"),("volume","无限制")):
            ent=self.entities["select_"+k]
            self.assertTrue(ent.available)
            self.assertEqual(ent.options,OPTIONS[k])
            self.assertEqual(ent.current_option,v)
        self.assertEqual(self.entities["sensor_ratio"].native_value,"3.65：1")
        for k,field,pairs in [
                ("volume","OneTimeProducedWater",zip(OPTIONS["volume"][:-1],[0,200,400,600,800,1000,2000,3000,4000,5000])),
                ("purity","TDS_ALERT",zip(OPTIONS["purity"],range(0,151,5))),
                ("ratio_setting","SetPureWasteRatio",zip(OPTIONS["ratio_setting"],[0,2,3,4]))]:
            for label,code in pairs:
                await self.entities["select_"+k].async_select_option(label)
                self.client.async_set_properties.assert_awaited_with("d",{field:code})

    async def test_custom_and_guards(self):
        m=self.entities
        for n in (0,2.5,65537):
            with self.assertRaises(Exception):
                await m["number_custom"].async_set_native_value(n)
        self.client.async_set_properties.assert_not_awaited()
        await m["number_custom"].async_set_native_value(375)
        self.client.async_set_properties.assert_awaited_with("d",{"OneTimeProducedWater":375})
        self.raw["OneTimeProducedWater"]=375
        self.c.data=await self.c._async_update_data()
        self.assertEqual(m["select_volume"].current_option,"自定义出水量")
        self.raw["OneTimeProducedWater"]=200
        self.c.data=await self.c._async_update_data()
        await m["select_volume"].async_select_option("自定义出水量")
        self.client.async_set_properties.assert_awaited_with("d",{"OneTimeProducedWater":375})

    async def test_separate_meters(self):
        m=self.entities
        self.assertEqual(m["sensor_waste"].native_value,3)
        self.assertEqual(m["sensor_daily_waste"].native_value,0)
        self.assertTrue(m["sensor_daily_waste"].extra_state_attributes["partial"])
        self.raw.update(TotalWasteWater=3200,TotalPureWater=10800)
        self.c.data=await self.c._async_update_data()
        self.assertEqual(m["sensor_daily_waste"].native_value,0.2)
        self.assertEqual(m["sensor_daily"].native_value,0.8)

    def test_legacy_overrides(self):
        p,s=parse_model(template())
        f=resolve(p,s,self.raw,{"waste":{"field":"OneWasteWater","unit":"L"},
                               "purity":{"field":"WasteWaterAdjustStatus","codes":{"5":1}}})
        self.assertEqual(f["waste"].field,"TotalWasteWater")
        self.assertEqual(f["purity"].field,"TDS_ALERT")


class TestDaily(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now=datetime(2026,12,12,13,10,tzinfo=ZoneInfo("Asia/Shanghai"))
        self.client=NS(async_counter_before=AsyncMock(return_value=None))
        self.m=DailyMeters(self.client)

    async def test_history_and_restart(self):
        self.client.async_counter_before.return_value=12345
        v=await self.m.async_update("d",{"TotalPureWater":13000},self.now)
        self.assertEqual(v["daily"]["liters"],0.655)
        midnight=int(datetime(2026,12,11,16,tzinfo=ZoneInfo("UTC")).timestamp()*1000)
        self.client.async_counter_before.assert_awaited_once_with("d","TotalPureWater",midnight)
        again=DailyMeters(self.client)
        await again.async_load(NS(async_load=AsyncMock(return_value=json.loads(json.dumps(self.m.records))),async_delay_save=Mock()))
        v=await again.async_update("d",{"TotalPureWater":13600},self.now+timedelta(minutes=10))
        self.assertEqual(v["daily"]["liters"],1.255)
        self.assertEqual(self.client.async_counter_before.await_count,1)

    async def test_midnight_and_gap(self):
        now=self.now.replace(hour=23,minute=59)
        self.client.async_counter_before.side_effect=Water352ConnectionError("offline")
        for t,n,expected,source in [(now,400000,0,"first_sample_partial"),
                (now+timedelta(minutes=2),400100,0.1,"midnight_poll"),
                (now+timedelta(days=2),402000,0,"first_sample_partial")]:
            v=await self.m.async_update("d",{"TotalWasteWater":n},t)
            self.assertEqual(v["daily_waste"]["liters"],expected)
            self.assertEqual(v["daily_waste"]["source"],source)

    async def test_no_spikes(self):
        for n,expected in [(70000,0),(71000,1),(0,1),(71100,1.1),(30,1.1),(130,1.2)]:
            v=await self.m.async_update("d",{"TotalWasteWater":n},self.now)
            self.assertEqual(v["daily_waste"]["liters"],expected)
        self.assertEqual(await self.m.async_update("d",{},self.now),{})

    async def test_filtered_timeline(self):
        rows=[dict(timestamp=t,data=str(t)) for t in (2,5,4,9)]
        rows.append(dict(timestamp=6,iotid="another",data="80000"))
        self.assertEqual(historical_value({"items":rows},"d","TotalPureWater",1,8),5)
        c=Water352Client(None,"mock","mock")
        c._async_iot=AsyncMock(return_value={"data":{"items":rows}})
        self.assertEqual(await c.async_counter_before("d","TotalPureWater",9),5)
        self.assertEqual(c._async_iot.await_args.args[1]["end"],8)
