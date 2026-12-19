"""Synthetic TSL, HA platform, App learning and cloud request tests, all offline."""
import asyncio
import importlib
import json
import sys
import unittest
from dataclasses import make_dataclass
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from custom_components.water_352.api import Device, Water352Client
from custom_components.water_352.features import OPTIONS, learn, match_liters, parse_model, resolve
from custom_components.water_352.diagnostics import async_get_config_entry_diagnostics
from tests.test_coordinator import load_coordinator


def prop(field,name,kind,specs,access="rw"):
    return dict(identifier=field, name=name, accessMode=access, dataType=dict(type=kind,specs=specs))


def model():
    return {"properties":[
        prop("p1","纯废比","enum",{"19":"自动","10":"2:1","20":"3：1","30":"4:1"}),
        prop("p2","每日纯水量","int",{"unit":"mL"},"r"),
        prop("p3","废水量","float",{"unit":"L"},"r"),
        prop("p4","单次出水量","enum",{str(i+10):n for i,n in enumerate(OPTIONS["volume"])}),
        prop("p5","纯净设置","enum",{str(i+1):n for i,n in enumerate(OPTIONS["purity"])}),
        prop("p6","极净模式","bool",{"0":"开","1":"关"}),
        prop("p7","增强模式","bool",{"0":"关闭","1":"开启"}),
        prop("p8","加热模式","bool",{"0":"关闭","1":"开启"}),
        prop("p9","自定义出水量","int",dict(unit="ml",min=50,max=4500,step=50))],
        "services":[dict(identifier="wash",name="手动冲洗",inputData=[])]}


class TSL(unittest.TestCase):
    def test_nested_and_encoded(self):
        p,s=parse_model({"tsl":json.dumps(model())})
        features=resolve(p,s,{})
        self.assertEqual(len(features),11)
        for k,v in OPTIONS.items():
            self.assertEqual(list(features[k].codes),v)
        self.assertEqual(features["ratio"].read("ratio",19),"自动")
        self.assertEqual(features["purity"].read("purity",5),"20")
        self.assertEqual(features["volume"].read("volume",15),"1L")
        self.assertEqual(features["daily"].read("daily",1250),1.25)
        self.assertEqual(features["waste"].read("waste",3.5),3.5)
        self.assertEqual(features["ultra"].read("ultra",0),"开启")
        self.assertTrue(features["flush"].service)

    def test_volume_pair(self):
        a={"X1":300,"X2":200,"TotalPureWater":300,"RSSI":-67}
        b={"X1":500,"X2":400,"TotalPureWater":500,"RSSI":-60}
        self.assertEqual(match_liters("daily",[(0.3,a),(0.5,b)],{},{}),{"unit":"ml","field":"X1"})
        with self.assertRaises(ValueError):
            match_liters("waste",[(0.3,a),(0.5,b)],{},{"daily":{"field":"X1"}})
        with self.assertRaises(ValueError):
            match_liters("daily",[(0.3,dict(a,X3=300)),(0.5,dict(b,X3=500))],{},{})

    def test_missing_template(self):
        f=resolve({}, {}, {"HeatingSwitch":1,"ExtremePureMode":1,"Power":0,"DailyPureWater":100})
        self.assertEqual(f["heat"].read("heat",1),"开启")
        self.assertTrue(f["heat"].writable)
        self.assertFalse(f["ultra"].writable)
        self.assertIsNone(f["daily"].read("daily",100))
        f=resolve({}, {}, {"DailyPureWater":100},{"daily":{"field":"DailyPureWater","unit":"ml"}})
        self.assertEqual(f["daily"].read("daily",100),0.1)

    def test_unknown(self):
        f=resolve({}, {}, {"DailyPureWater":123, "Heating":1, "FlushStatus":1, "AutoFlushSwitch":0})
        self.assertEqual(set(f),{"daily"})
        self.assertIsNone(f["daily"].read("daily",123))
        self.assertFalse(resolve({},{"ManualFlush":{"no_args":False}},{}))

    def test_readonly(self):
        p,s=parse_model({"properties":[prop("SetTDS","纯净设置","int",dict(min=0,max=150,step=5),"r")]})
        f=resolve(p,s,{"SetTDS":5})
        self.assertFalse(f["purity"].writable)
        with self.assertRaises(ValueError):
            learn("purity",{"SetTDS":5},{"SetTDS":10},"5","10",p,{})

    def test_numeric(self):
        p,s=parse_model({"properties":[prop("SingleWaterVolume","量","int",dict(unit="ml",min=0,max=5000,step=10)),
                    prop("SetTDS","设定","int",dict(min=0,max=150,step=5))]})
        f=resolve(p,s,{})
        self.assertNotIn("无限制",f["volume"].codes)
        self.assertNotIn("不设置",f["purity"].codes)
        self.assertEqual(len(f["purity"].codes),30)
        self.assertEqual(f["custom"].read("custom",230),230)
        self.assertEqual(f["custom"].read("custom",200),200)
        self.assertEqual(f["volume"].read("volume",230),"自定义出水量")
        self.assertIsNone(f["custom"].read("custom",227))

    def test_learn(self):
        a={"X7":17,"RawWaterTDS":122}
        b={"X7":11,"RawWaterTDS":118}
        known={"ratio_setting":learn("ratio_setting",a,b,"自动","2：1",{}, {})}
        f=resolve({}, {}, b, known)
        self.assertEqual(f["ratio_setting"].codes,{"自动":17,"2：1":11})
        self.assertEqual(f["ratio"].read("ratio",11),"2：1")
        with self.assertRaises(ValueError):
            learn("boost",{**a,"X8":1},{**b,"X8":0},"关闭","开启",{}, {})
        with self.assertRaises(ValueError):
            learn("boost",a,a,"关闭","开启",{}, {})
        with self.assertRaises(ValueError):
            learn("ratio_setting",a,b,"3：1","4：1",{}, known)


class Entity:
    def __init__(self,c):
        self.coordinator=c
    @classmethod
    def __class_getitem__(cls,item):
        return cls
    available=True


def platforms(*, include_binary=False):
    modules={}
    def add(name,**attrs):
        modules[name]=ModuleType(name)
        vars(modules[name]).update(attrs)
    description=make_dataclass("Description",[(k,object,None) for k in
        "key translation_key icon device_class native_unit_of_measurement state_class suggested_display_precision entity_category entity_registry_enabled_default native_min_value native_max_value native_step mode".split()],frozen=True,kw_only=True)
    kind=NS(TEMPERATURE="temp",WATER="water",SIGNAL_STRENGTH="signal",SWITCH="switch",DIAGNOSTIC="diag",
            LITERS="L",CELSIUS="C",DAYS="days",SLIDER="slider",BOX="box",TOTAL_INCREASING="total",MEASUREMENT="measurement")
    add("homeassistant")
    add("homeassistant.core",HomeAssistant=object,callback=lambda f:f)
    add("homeassistant.config_entries",ConfigEntry=object,ConfigFlow=type("ConfigFlow",(),{
        "__init_subclass__":classmethod(lambda cls,**kw:None)}),OptionsFlow=object,ConfigFlowResult=dict,
        OptionsFlowWithReload=type("Options",(),dict(async_show_form=lambda self,**kw:kw,
            async_create_entry=lambda self,**kw:kw)))
    add("homeassistant.const",UnitOfTemperature=kind,UnitOfVolume=kind,UnitOfTime=kind,
        PERCENTAGE="%",SIGNAL_STRENGTH_DECIBELS_MILLIWATT="dBm",EntityCategory=kind,CONF_PASSWORD="password")
    add("homeassistant.components")
    add("homeassistant.helpers")
    add("homeassistant.helpers.update_coordinator",CoordinatorEntity=Entity)
    add("homeassistant.helpers.device_registry",DeviceInfo=dict)
    add("homeassistant.helpers.entity_platform",AddEntitiesCallback=object)
    add("homeassistant.exceptions",HomeAssistantError=Exception)
    add("homeassistant.helpers.aiohttp_client",async_get_clientsession=lambda h:None)
    add("homeassistant.helpers.selector",**{k:object for k in
        "BooleanSelector NumberSelector NumberSelectorConfig NumberSelectorMode SelectSelector SelectSelectorConfig SelectSelectorMode TextSelector TextSelectorConfig TextSelectorType".split()})
    add("voluptuous",In=lambda x:x,Schema=lambda x:x,Required=lambda x,**kw:x)
    root="custom_components.water_352."
    add(root+"coordinator",DeviceState=object,Water352Coordinator=object)
    names=("sensor","switch","select","number","button")
    if include_binary:
        names += ("binary_sensor",)
        kind.PROBLEM, kind.RUNNING, kind.HEAT = "problem", "running", "heat"
    for k in names:
        cls="".join(part.title() for part in k.split("_"))
        add("homeassistant.components."+k,**{cls+"Entity":type(cls,(),{}),cls+"EntityDescription":description,
            cls+"DeviceClass":kind,cls+"Mode":kind,cls+"StateClass":kind})
    with patch.dict(sys.modules,modules):
        return [importlib.import_module(root+k) for k in (*names,"config_flow")]


class Runtime(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.timers=[]
        self.client=NS(async_set_properties=AsyncMock(),async_invoke_flush=AsyncMock(),
            async_get_thing_info=AsyncMock(return_value={}),async_get_tsl=AsyncMock(return_value=json.dumps(model())),
            async_ensure_session=AsyncMock(),async_list_devices=AsyncMock(return_value=[Device("sensitiveID",model="S130")]),
            async_get_properties=AsyncMock(return_value=dict(p1=19,p2=1450,p3=2,p4=11,p5=1,p6=0,p7=0,p8=1,p9=550,Token="secret")))
        self.entry=NS(entry_id="test",options={})
        self.c=c=load_coordinator(lambda h,d,f:self.timers.append(f) or (lambda:None))(NS(),self.entry,self.client)
        c.last_update_success=True
        self.entry.runtime_data=c
        c.data=await c._async_update_data()
        *platform,self.flow=platforms()
        self.items={}
        for mod in platform:
            entities=[]
            await mod.async_setup_entry(None,self.entry,entities.extend)
            for ent in entities:
                self.assertNotIn(ent._attr_unique_id,self.items)
                self.items[ent._attr_unique_id]=ent

    def ent(self,platform,key):
        return self.items["sensitiveID_"+platform+"_"+key]

    async def test_entities(self):
        self.assertEqual(len(self.items),11)
        self.assertTrue(all(e.available for e in self.items.values()))
        self.assertEqual(self.ent("sensor","ratio").native_value,"自动")
        self.assertAlmostEqual(self.ent("sensor","daily").native_value,1.45)
        self.assertEqual(self.ent("sensor","waste").native_value,2)
        self.assertTrue(self.ent("switch","HeatingSwitch").is_on)
        for k,choices in OPTIONS.items():
            self.assertEqual(self.ent("select",k).options,choices)
        info=json.dumps(await async_get_config_entry_diagnostics(None,self.entry))
        self.assertNotIn("secret",info)
        self.assertNotIn("sensitiveID",info)
        self.assertIn("ratio_setting",info)

    async def test_writes(self):
        for key,label,expected in [("ratio_setting","4：1",{"p1":30}),("purity","150",{"p5":31}),
                ("volume","自定义出水量",{"p4":20}),("volume","无限制",{"p4":10})]:
            await self.ent("select",key).async_select_option(label)
            self.client.async_set_properties.assert_awaited_with("sensitiveID",expected)
        self.assertEqual(self.ent("select","ratio_setting").current_option,"自动")
        await self.ent("switch","ultra").async_turn_on()
        self.client.async_set_properties.assert_awaited_with("sensitiveID",{"p6":0})
        await self.ent("switch","boost").async_turn_on()
        self.client.async_set_properties.assert_awaited_with("sensitiveID",{"p7":1})
        await self.ent("switch","HeatingSwitch").async_turn_off()
        self.client.async_set_properties.assert_awaited_with("sensitiveID",{"p8":0})
        await self.ent("number","custom").async_set_native_value(250)
        self.client.async_set_properties.assert_awaited_with("sensitiveID",{"p9":250})
        await self.ent("button","flush").async_press()
        self.client.async_invoke_flush.assert_awaited_once_with("sensitiveID","wash")
        self.assertTrue(self.timers)

    async def test_guards(self):
        for val in (0,75,5000,float("nan")):
            with self.assertRaises(Exception):
                await self.ent("number","custom").async_set_native_value(val)
        with self.assertRaises(Exception):
            await self.ent("select","purity").async_select_option("6")
        self.c.data["sensitiveID"].online=False
        with self.assertRaises(Exception):
            await self.ent("switch","boost").async_turn_on()
        self.client.async_set_properties.assert_not_awaited()

    async def test_learning_wizard(self):
        flow=self.flow.Water352OptionsFlow()
        flow.config_entry=self.entry
        flow.pending_options={"devices":["sensitiveID"]}
        self.client.async_get_properties.side_effect=[{"p6":1},{"p6":0},{"p6":0},{"p6":1}]
        self.assertEqual((await flow.async_step_feature({"target":"sensitiveID","setting":"ultra"}))["step_id"],"pair")
        self.assertEqual((await flow.async_step_pair({"before":"关闭","after":"开启"}))["step_id"],"verify")
        self.assertIn("base",(await flow.async_step_verify({}))["errors"])
        result=await flow.async_step_verify({})
        self.assertEqual(result["data"]["mappings"]["sensitiveID"]["ultra"]["codes"]["开启"],0)
        self.client.async_set_properties.assert_not_awaited()

    async def test_api(self):
        c=Water352Client(None,"account","pw")
        c._async_iot=AsyncMock(return_value={"data":model()})
        self.assertEqual(await c.async_get_tsl("id"),model())
        c._async_iot.assert_awaited_with("/thing/tsl/get",{"iotId":"id"},api_ver="1.0.4")
        await c.async_invoke_flush("id","wash")
        c._async_iot.assert_awaited_with("/thing/service/invoke",
            {"iotId":"id","identifier":"wash","args":{}},api_ver="1.0.5",retry_auth=False)

    async def test_all_options(self):
        for key, labels in OPTIONS.items():
            for label in labels:
                await self.ent("select",key).async_select_option(label)
        self.assertEqual(self.client.async_set_properties.await_count,46)
        self.client.async_invoke_flush.assert_not_awaited()

    async def test_missing_template_recovery(self):
        from custom_components.water_352.api import Water352ConnectionError
        self.c._device_info_loaded.clear()
        self.client.async_get_tsl.side_effect=Water352ConnectionError("temporary")
        self.c.data=await self.c._async_update_data()
        self.assertTrue(self.c.data["sensitiveID"].online)
        self.assertFalse(self.ent("button","flush").available)
        with self.assertRaisesRegex(Exception,"确认"):
            await self.ent("button","flush").async_press()
        self.client.async_invoke_flush.assert_not_awaited()
        self.assertIn("sensitiveID",self.c._model_retry)
        self.c._model_retry.clear()
        self.client.async_get_tsl.side_effect=None
        self.c.data=await self.c._async_update_data()
        self.assertTrue(self.ent("button","flush").available)
