"""Resolve water purifier capabilities using the device's own Aliyun TSL."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field as datafield

from .properties import as_number

LABELS = {
    "ratio": "纯废比", "daily": "每日纯水量", "waste": "废水量",
    "volume": "单次出水量", "purity": "纯净设置", "flush": "手动冲洗",
    "ultra": "极净模式", "boost": "增强模式", "heat": "加热模式",
    "custom": "自定义出水量", "ratio_setting": "纯废比设置",
}
NAMES = {
    "ratio": ("纯废水比","纯废水比例","净废比","纯废比例","PureWasteRatio",
              "PureWaterRatio","WaterRatio","PureWasteWaterRatio","PureWaterWasteRatio","WasteWaterRatio"),
    "ratio_setting": ("设置纯废比","纯废比调节","纯废比模式","SetPureWasteRatio","WaterRatioSet","PureWasteRatioSet","RatioMode"),
    "daily": ("当日纯水量","今日净水量","日净水量","日纯水量","今日纯水量","每日净水量","当天纯水量",
              "DailyPureWater","DayPureWater","TodayPureWater","TodayPureWaterVolume","DailyPureWaterVolume","PureWaterToday"),
    "waste": ("废水总量","累计废水量","总废水量","今日废水量","每日废水量","WasteWater",
              "WasteWaterVolume","WasteWaterAmount","TotalWasteWater","DailyWasteWater","TodayWasteWater"),
    "volume": ("单次出水量设置","单次取水量","定量出水设置","出水量设置","定量取水设置",
               "SingleWaterVolume","SingleWaterAmount","SingleWaterOutput","WaterVolumeSet",
               "SetWaterVolume","SingleWaterLimit","DispenseVolumeSetting","SingleOutputVolume","SingleWaterVolumeSet"),
    "custom": ("自定义水量","自定义出水量设置","CustomWaterVolume","CustomWaterAmount","CustomOutputVolume"),
    "purity": ("纯净度设置","纯净值设置","纯水TDS设置","纯净设置值","PuritySetting","PureWaterSetting",
               "PuritySet","PureWaterSet","PureSetting","SetPureWaterTDS","TDSSetting","SetTDS"),
    "flush": ("手动冲洗开关","手动冲洗指令","手动冲洗滤芯","ManualFlush","ManualFlushSwitch","ManualWash",
              "ManualWashing","ManualFlushCommand","StartFlush","FlushCommand","ManualRinse","ManualClean"),
    "ultra": ("极净开关","极净模式开关","极净","UltraPureMode","UltraPureSwitch","UltraCleanMode",
              "SuperPureMode","DeepCleanMode","ExtremePureMode","SuperCleanSwitch","UltraPureModeSwitch"),
    "boost": ("增强开关","增强模式开关","增强","EnhancedMode","EnhanceMode","BoostMode","BoostSwitch",
              "EnhancedModeSwitch","StrengthenMode","EnhanceSwitch","TurboMode","StrongMode"),
    "heat": ("加热模式开关","加热开关","HeatingMode","HeatMode","HeatingModeSwitch","HeatSwitch",
             "HeatingSwitch","HeatingEnable","EnableHeating"),
}
AMOUNTS = {n: (f"{n}ml" if n < 1000 else f"{n//1000}L") for n in
           (200,400,600,800,1000,2000,3000,4000,5000)}
OPTIONS = {
    "volume": ["无限制", *AMOUNTS.values(), "自定义出水量"],
    "purity": ["不设置", *map(str,range(5,151,5))],
    "ratio_setting": ["自动","2：1","3：1","4：1"],
}
SWITCHES = ("ultra","boost","heat")
TOGGLES = ["关闭","开启"]


def norm(value):
    return re.sub(r"[\s_-]+", "", str(value)).casefold().replace("：",":").replace("∶",":")


def parse_model(payload):
    """Read nested JSON or JSON-text templates. Keep only capability metadata."""
    props, services = {}, {}
    def visit(node, depth=0):
        if depth > 8:
            return
        if isinstance(node, str) and node.strip().startswith(("{","[")):
            try:
                visit(json.loads(node), depth+1)
            except (ValueError, RecursionError):
                pass
        elif isinstance(node, list):
            for child in node:
                visit(child, depth+1)
        elif isinstance(node, dict):
            for key, target in (("properties",props),("services",services)):
                items = node.get(key)
                if isinstance(items, dict):
                    items = [dict(v,identifier=k) for k,v in items.items() if isinstance(v,dict)]
                if not isinstance(items,list):
                    continue
                for prop in items:
                    if not isinstance(prop,dict):
                        continue
                    name = prop.get("identifier")
                    if not isinstance(name,str) or not name:
                        continue
                    dtype = prop.get("dataType")
                    if not isinstance(dtype,dict):
                        dtype = {}
                    specs = dtype.get("specs",prop.get("specs",{}))
                    target[name] = dict(name=str(prop.get("name") or ""),
                        access=str(prop.get("accessMode") or "").lower(),
                        type=str(dtype.get("type") or "").lower(),
                        specs=specs if isinstance(specs,dict) else {},
                        no_args=prop.get("inputData") == [])
            for key in ("data","thingModel","tsl","thing","model","template","thingInfo","schema"):
                if key in node:
                    visit(node[key],depth+1)
    visit(payload)
    return props,services


def option(key, value):
    """Match labels only. Enum ordinal positions never imply a setting."""
    text = norm(value)
    if key in SWITCHES or key == "flush":
        if text in ("开启","开","打开","启用","启动","冲洗","执行","on","true","enable","start","是"):
            return "开启"
        if text in ("关闭","关","禁用","停止","off","false","disable","否"):
            return "关闭"
    if key == "volume":
        text = text.replace("毫升","ml").replace("升","l")
        if text in ("不限","不限制","无限制","不限量","unlimited"):
            return "无限制"
        if text in ("自定义","自定义出水量","自定义水量","custom"):
            return "自定义出水量"
        if re.fullmatch(r"\d+(?:\.\d+)?(?:ml|l)",text):
            return AMOUNTS.get(float(text[:-2]) if text.endswith("ml") else float(text[:-1])*1000)
    if key == "ratio_setting":
        if text in ("自动","自动调节","自动模式","智能","auto"):
            return "自动"
        if re.fullmatch("[234](:|比)1",text):
            return text[0]+"：1"
    if key == "purity":
        if text in ("不设置","未设置","不设","关闭","unset","off","无"):
            return "不设置"
        text = text.removesuffix("ppm").removesuffix("mg/l")
        if text in OPTIONS["purity"]:
            return text
    return None


def unit(spec):
    for value in (spec.get("unit"),spec.get("unitName")):
        result = {"ml":"ml","毫升":"ml","l":"L","升":"L","m³":"m³","m3":"m³","立方米":"m³"}.get(norm(value))
        if result:
            return result
    return None


@dataclass
class Feature:
    field: str = ""
    access: str = ""
    kind: str = ""
    codes: dict = datafield(default_factory=dict)
    unit: str | None = None
    bounds: tuple | None = None
    service: bool = False
    is_switch: bool = False
    source: str = "unmatched"

    @property
    def writable(self):
        return self.service or self.access in ("rw","wr","w","write","readwrite","learned")

    def allows(self,n):
        if not self.bounds or type(n) not in (int,float):
            return False
        low,high,step = self.bounds
        return low <= n <= high and abs((n-low)/step-round((n-low)/step)) < 1e-7

    def read(self,key,v):
        if v is None:
            return None
        if key in ("daily","waste"):
            num = as_number(v)
            if num is None or num < 0 or not self.unit or (num == 65535 and self.field not in ("TotalWasteWater","TotalPureWater")):
                return None
            return round(num*{"ml":0.001,"L":1,"m³":1000}[self.unit],6)
        if key == "custom":
            n = as_number(v)
            return n if self.allows(n) else None
        for label, raw in self.codes.items():
            if str(raw)==str(v) or (type(raw) is int and isinstance(v,bool) and raw==int(v)):
                return label
        if self.kind in ("bool","enum"):
            return None
        if key == "volume" and self.unit == "ml" and self.allows(as_number(v)) and as_number(v)>0:
            return AMOUNTS.get(as_number(v),"自定义出水量")
        if key in ("ratio","ratio_setting"):
            label = option("ratio_setting",v)
            if label:
                return label
            if key == "ratio" and not self.codes and (n:=as_number(v)) is not None and 0 < n <= 10:
                return f"{n:g}：1"
            return None
        return option(key,v)


def match(key, props):
    wanted = {norm(n) for n in (LABELS[key],*NAMES[key])}
    matches = [k for k,p in props.items() if norm(k) in wanted or
               norm(re.sub(r"[（(](?:m[lL]|L|升|毫升|ppm)[）)]$","",p.get("name",""))) in wanted]
    return matches[0] if len(matches)==1 else ""


def make(key, name, p):
    f = Feature(name,p.get("access",""),p.get("type",""),source="tsl" if p else "reported")
    f.is_switch = "开关" in p.get("name","") or "switch" in name.lower()
    spec = p.get("specs",{})
    f.unit = unit(spec)
    if not f.unit and (m:=re.search(r"[（(](m[lL]|L|升|毫升)[）)]$",p.get("name",""))):
        f.unit = unit({"unit":m[1]})
    low,high,step = (as_number(spec.get(n)) for n in ("min","max","step"))
    if low is not None and high is not None and high>low and step and step>0 and high<=1e12 and step>=1e-8:
        f.bounds = (low,high,step)
    if f.kind in ("bool","enum"):
        for code,value in spec.items():
            label = option(key,value)
            if label and re.fullmatch(r"-?\d+",str(code)):
                if label in f.codes:
                    f.codes.clear()
                    return f
                f.codes[label] = int(code)
        if f.kind=="bool" and not f.codes and not spec and (key in SWITCHES or key=="flush"):
            f.codes = {"关闭":0,"开启":1}
    elif key=="purity" and f.kind in ("int","float","double"):
        f.codes = {str(n):n for n in range(5,151,5) if f.allows(n)}
    elif key=="volume" and f.unit=="ml" and f.kind in ("int","float","double"):
        f.codes = {label:n for n,label in AMOUNTS.items() if f.allows(n)}
    elif (key in SWITCHES or key=="flush") and f.bounds==(0,1,1):
        f.codes = {"关闭":0,"开启":1}
    return f


def s130_template(props):
    # Product model may be only "净水器". Match the S130's actual TSL signature.
    return {"SetPureWasteRatio","OneTimeProducedWater","TDS_ALERT"} <= props.keys()


def bind_s130(result, props):
    """Apply only the aliases and sentinels specific to the observed S130."""
    for key, name, zero in (("volume","OneTimeProducedWater","无限制"),
                            ("purity","TDS_ALERT","不设置")):
        p = props[name]
        f = make(key,name,p)
        if f.kind != "int" or (key=="volume" and f.unit!="ml"):
            continue
        if f.allows(0):
            f.codes[zero] = 0
        f.source = "s130"
        result[key] = f
        if key=="volume" and f.bounds:
            result["custom"] = make("custom",name,p)
    if "TotalWasteWater" in props:
        result["waste"] = make("waste","TotalWasteWater",props["TotalWasteWater"])
    result["ratio_setting"] = make("ratio_setting","SetPureWasteRatio",props["SetPureWasteRatio"])
    if "PureWasteRatio" in props:
        result["ratio"] = make("ratio","PureWasteRatio",props["PureWasteRatio"])


def resolve(props, services, values, learned=None):
    merged = {**dict.fromkeys(values,{}),**props}
    result = {}
    for key in LABELS:
        name = match(key,merged)
        if name:
            result[key] = make(key,name,merged[name])
    heat = result.get("heat")
    if (heat and heat.source=="reported" and norm(heat.field) in ("heatingswitch","heatingenable","enableheating")
            and str(values.get(heat.field)) in ("0","1","True","False")):
        heat.access = "rw"
        heat.codes = {"关闭":0,"开启":1}
    if "ratio" in result and "ratio_setting" not in result:
        name = result["ratio"].field
        result["ratio_setting"] = make("ratio_setting",name,merged[name])
    if "ratio" not in result and "ratio_setting" in result:
        result["ratio"] = result["ratio_setting"]
    if "ratio" in result and result["ratio"].field == result["ratio_setting"].field:
        result["ratio"] = result["ratio_setting"]
    if "ratio" in result and result["ratio"].kind=="enum" and not result["ratio"].codes:
        actual = result["ratio"].field
        result["ratio"] = make("ratio_setting",actual,merged[actual])
    action = match("flush",services)
    if action and services[action].get("no_args"):
        result["flush"] = Feature(action,service=True,source="service")
    volume = result.get("volume")
    if volume and volume.unit=="ml" and volume.bounds and "custom" not in result and volume.kind in ("int","float","double"):
        result["custom"] = volume
    for key, saved in (learned or {}).items():
        if key not in LABELS or saved.get("field") not in merged:
            continue
        name = saved["field"]
        f = make(key,name,merged[name])
        if key in ("daily","waste"):
            f.unit = saved["unit"]
        else:
            if f.access and not f.writable:
                continue
            if any((label in f.codes and str(f.codes[label])!=str(raw)) or
                   (f.bounds and not f.allows(as_number(raw))) or
                   (f.kind=="enum" and str(raw) not in merged[name]["specs"])
                   for label,raw in saved["codes"].items()):
                continue
            f.access = "learned"
            f.codes.update(saved["codes"])
        f.source = "confirmed"
        result[key] = f
        if key=="ratio_setting" and ("ratio" not in result or result["ratio"].field==name):
            result["ratio"] = f
    if s130_template(props):
        bind_s130(result,props)
    return result


def learn(key, first, last, before, after, props, learned):
    """Bind a changed setting only when the pair has one unambiguous explanation."""
    from .properties import KNOWN_PROPERTY_KEYS, SUPPRESSED_PROPERTY_KEYS
    choices = OPTIONS.get(key, TOGGLES if key in SWITCHES else [])
    if before not in choices or after not in choices or before == after:
        raise ValueError("bad_pair")
    merged = {**dict.fromkeys(first,{}),**props}
    known = match(key,merged)
    if s130_template(props):
        known = {"volume":"OneTimeProducedWater","purity":"TDS_ALERT",
                 "ratio_setting":"SetPureWasteRatio"}.get(key,known)
    if not known and key=="ratio_setting":
        known = match("ratio",merged)
    previous = learned.get(key,{})
    known = previous.get("field") or known
    candidates = []
    for name, v in first.items():
        if name not in last or (known and name!=known):
            continue
        if name in SUPPRESSED_PROPERTY_KEYS or sensitive(name):
            continue
        if not known and name in KNOWN_PROPERTY_KEYS:
            continue
        if not known and any(match(k,{name:merged[name]}) for k in LABELS if k!=key):
            continue
        pair = [v,last[name]]
        if any(type(x) not in (int,bool,str) or not re.fullmatch(r"-?\d{1,6}|True|False",str(x)) for x in pair):
            continue
        if pair[0] == pair[1]:
            continue
        item = make(key,name,merged[name])
        if item.access and not item.writable:
            continue
        if not known and re.search("time|life|remain|temp|tds|error|status|state|total|flow|level|rssi|filter|count|code|alarm|fault",name,re.I):
            continue
        if any(binding.get("field")==name for k,binding in learned.items() if k!=key):
            continue
        if item.kind and item.kind not in ("int","float","double","enum","bool"):
            continue
        if item.kind=="enum" and any(str(x) not in merged[name]["specs"] for x in pair):
            continue
        candidates.append((item,pair))
    if len(candidates)!=1:
        raise ValueError("not_unique")
    item,pair = candidates[0]
    codes = dict(previous.get("codes",{}))
    for label,raw in zip((before,after),pair,strict=True):
        if item.bounds and not item.allows(as_number(raw)):
            raise ValueError("conflict")
        if label in item.codes and str(item.codes[label])!=str(raw):
            raise ValueError("conflict")
        if label in codes and str(codes[label])!=str(raw):
            raise ValueError("conflict")
        if any(other!=label and str(val)==str(raw) for other,val in {**item.codes,**codes}.items()):
            raise ValueError("conflict")
        codes[label] = raw
    return {"field":item.field, "codes":codes}


def sensitive(name):
    return re.search(r"password|secret|token|account|user|uuid|ssid|bssid|macaddr|deviceid|iotid|phone|serial|credential|wifi|address|location|imei|key$|^mac$|^sn$|^ip$",name,re.I)

def match_liters(key, samples, props, bindings):
    """Require two distinct App readings in litres and a single field/unit pair."""
    from .properties import KNOWN_PROPERTY_KEYS, SUPPRESSED_PROPERTY_KEYS
    if len(samples)!=2 or samples[0][0]==samples[1][0]:
        raise ValueError("same_volume")
    other = "daily" if key=="waste" else "waste"
    exclude = {bindings.get(other,{}).get("field")}
    candidates = []
    for field in samples[0][1]:
        if field in exclude or sensitive(field) or field in KNOWN_PROPERTY_KEYS or field in SUPPRESSED_PROPERTY_KEYS:
            continue
        if re.search(r"tds|temp|alarm|time|level|filter|life|fault|rssi|error|switch|mode|status|limit|volumeSet",field,re.I):
            continue
        p = props.get(field,{})
        if p.get("type") in ("enum","bool","text") or p.get("access") in ("w","rw"):
            continue
        if any(match(k,{field:p}) for k in LABELS if k!=key):
            continue
        for u,scale in (("ml",0.001),("L",1),("m³",1000)):
            if unit(p.get("specs",{})) not in (None,u):
                continue
            if all((n:=as_number(raw.get(field))) is not None and 0<=n<1e10 and n!=65535 and
                   abs(n*scale-app)<0.00500001 for app,raw in samples):
                candidates.append({"field":field,"unit":u})
    if len(candidates)!=1:
        raise ValueError("not_unique")
    return candidates[0]
