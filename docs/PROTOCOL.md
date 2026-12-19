# 352 净水器云端协议笔记

本文记录本集成使用的 352Life 云端链路、阿里云 API Gateway 签名和净水器物模型。
内容来自社区对 352Life Android APK 的公开逆向资料，并经过本项目的单元测试约束。

> 这不是 352 官方文档。接口、AppKey/AppSecret 和物模型都可能随 App/固件更新而变化。
> 请仅用于自己账号下的设备，并遵守 352 的服务条款。

## 1. 链路总览

```text
352Life App 账号
      │
      ▼
POST https://app.352air.com/api/v1/enduser/login
      │  access_token
      ▼
Aliyun OpenAccount loginbyoauth
      │  OA sid
      ▼
POST https://api.link.aliyun.com/account/createSessionByAuthCode
      │  iotToken (~20h)
      ▼
POST /uc/listBindingByAccount          # 设备列表
POST /thing/properties/get             # 读属性
POST /thing/properties/set             # 写属性
```

净水器**没有可用的局域网协议**。352 App 的实时属性推送走阿里云 ACCS（基于
SPDY/HTTP2 的私有长连接），无法用 Python 复刻，因此本集成采用云端轮询。

## 2. 应用凭证

从 352Life Android APK（`com.mxchip.project352`）提取：

| 项目 | 值 |
| --- | --- |
| 352 APPID | `8d5018f2bc0f11ea8e6388e9fe5ac5b6` |
| 352 API Base | `https://app.352air.com` |
| 阿里云 Android AppKey | `27554844` |
| 阿里云 Android AppSecret | 见 `custom_components/water_352/const.py` |
| 阿里云 API Gateway | `api.link.aliyun.com` |
| OpenAccount（新） | `sdk.openaccount.aliyun.com` |
| OpenAccount（旧） | `living-account.cn-shanghai.aliyuncs.com` |

AppSecret 是官方 App 内置的公共凭证，不是用户密码。它可能随 App 更新失效。

## 3. 352 登录

```http
POST /api/v1/enduser/login
Content-Type: application/json;charset=utf-8
User-Agent: 352Life/1.8.0
ts: <unix seconds>
sign: md5(APPID + path + ts)

{"account": "<phone>", "password": "<password>"}
```

响应：

```json
{
  "code": 0,
  "data": {
    "access_token": "...",
    "refresh_token": "...",
    "air_token": "...",
    "expires_at": "..."
  }
}
```

`code` 可能是 `0` 或 `200`。`access_token` 用于下一步 OpenAccount OAuth。

## 4. OpenAccount OAuth

### 4.1 新端点（优先）

```http
POST https://sdk.openaccount.aliyun.com/api/prd/loginbyoauth.json
Content-Type: application/x-www-form-urlencoded; charset=UTF-8
Accept: application/json; charset=UTF-8
```

`loginByOauthRequest` 作为 **query 参数**（JSON，紧凑格式）：

```json
{
  "oauthPlateform": 23,
  "oauthAppKey": "27554844",
  "authCode": "<352 access_token>"
}
```

### 4.2 旧端点（回退）

```http
POST https://living-account.cn-shanghai.aliyuncs.com/api/prd/loginbyoauth.json
```

参数除上述字段外，还需要 `country` 和完整的 `riskControlInfo`：

```json
{
  "country": "CN",
  "authCode": "<352 access_token>",
  "oauthPlateform": 23,
  "oauthAppKey": "27554844",
  "riskControlInfo": {
    "appVersion": "1070001",
    "USE_OA_PWD_ENCRYPT": "true",
    "utdid": "ffffffffffffffffffffffff",
    "netType": "wifi",
    "umidToken": "",
    "locale": "zh_CN",
    "appVersionName": "1.7.1",
    "deviceId": "<uuid>",
    "routerMac": "02:00:00:00:00:00",
    "platformVersion": "36",
    "appAuthToken": "",
    "appID": "com.mxchip.project352",
    "signType": "RSA",
    "sdkVersion": "3.4.2",
    "model": "HA",
    "USE_H5_NC": "true",
    "platformName": "android",
    "brand": "HomeAssistant",
    "yunOSId": ""
  }
}
```

响应中递归查找 `sid`（或 `sessionId`）。

> 新端点不接受时，集成会自动用旧端点重试一次。如果两者都失败，通常是
> AppSecret/OAuth 流程已变更。

## 5. 阿里云 API Gateway 签名

所有 `api.link.aliyun.com` 请求使用 HMAC-SHA1 签名。

```text
StringToSign =
  "POST" + "\n" +
  Accept + "\n" +
  Content-MD5 + "\n" +
  Content-Type + "\n" +
  Date + "\n" +
  {按 key 排序的 x-ca-* 头，每行 "key:value\n"} +
  Path + ["?" + 按 key 排序的原始 query]
```

要点：

- `Date` 头参与签名，格式 `Fri, 02 Jan 2026 03:04:05 GMT`。
- 有 body 时计算 `Content-MD5`，并作为头参与签名。
- 只签小写 `x-ca-*` 头：`x-ca-key`、`x-ca-nonce`、`x-ca-timestamp`。
- `X-Ca-Signature-Method` 使用大写 `X`，不参与签名。
- query 值参与签名时保持 JSON 原文（URL 解码后的形式），实际 URL 才做 `quote_plus`。
- `x-ca-signature-headers` 列出参与签名的头名，逗号分隔。
- `CA_VERSION: 1` 不参与签名。

伪代码：

```python
content_md5 = base64(md5(body)) if body else ""
canonical_headers = "".join(
    f"{k}:{v}\n" for k, v in sorted(signed_headers.items())
)
canonical_query = "&".join(
    f"{k}={v}" for k, v in sorted(query.items()) if v
)
sts = (
    f"POST\n{accept}\n{content_md5}\n{content_type}\n{date}\n"
    f"{canonical_headers}{path}"
)
if canonical_query:
    sts += f"?{canonical_query}"
signature = base64(hmac_sha1(app_secret, sts))
```

实现与固定测试向量见 `api.py::build_gateway_headers` 和
`tests/test_signature.py`。

## 6. IoT 请求格式

`api.link.aliyun.com` 的 body 是 JSON，`Content-Type` 使用
`application/octet-stream; charset=utf-8`，并带一个 `x-ca-request-id` query。

```json
{
  "id": "<uuid>",
  "version": "1.0",
  "request": {
    "apiVer": "1.0.2",
    "iotToken": "<iotToken>"
  },
  "params": { }
}
```

创建会话时 `apiVer` 为 `1.0.4`，且不带 `iotToken`：

```json
{
  "id": "<uuid>",
  "version": "1.0",
  "request": { "apiVer": "1.0.4" },
  "params": {
    "request": {
      "authCode": "<OA sid>",
      "appKey": "27554844",
      "accountType": "OA_SESSION"
    }
  }
}
```

响应 `data.iotToken` 通常 20 小时有效；`data.iotTokenExpire` 可能缺失，缺失时按
20 小时处理并提前 5 分钟刷新。

## 7. 设备与属性接口

### 7.1 设备列表

```json
{"pageNo": 1, "pageSize": 50}
```

响应中设备可能在 `data.data`、`data.list` 或更深层；本集成会递归寻找带 `iotId`
的记录，并按 `iotId` 去重。

常见字段：

| 字段 | 说明 |
| --- | --- |
| `iotId` | 设备唯一 ID |
| `productKey` | 阿里云产品 Key |
| `deviceName` | 设备名/MAC |
| `nickname` | 用户在 App 中设置的名称 |
| `productName` | 产品/型号名 |
| `categoryKey` | 品类，如 `WaterPurifier` |
| `status` | `1`/`0` 或 `online`/`offline` |

### 7.2 读属性

```json
{"iotId": "<iotId>"}
```

响应通常是：

```json
{
  "code": 200,
  "data": {
    "RawWaterTDS": {"value": 180, "time": 1760000000000},
    "FinishedWaterTDS": {"value": 12}
  }
}
```

本集成兼容：

- 直接的 `{key: value}`；
- `{key: {"value": ...}}`；
- `{"properties": {...}}`；
- `{"propertyList": [{"identifier": ..., "value": ...}]}`；
- `[{"identifier": ..., "value": ...}]`。

### 7.3 写属性

```json
{
  "iotId": "<iotId>",
  "items": {"ChildLockSwitch": 1}
}
```

写操作返回 `code: 200` 即成功；实际设备生效通常有 2–5 秒延迟。

## 8. 净水器物模型

以下属性名来自 352Life APK 和社区实测。不同型号可能使用别名；集成会按
`properties.py` 中的别名表匹配，并做大小写不敏感回退。

### 8.1 传感器

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `RawWaterTDS` | int | 原水 TDS（ppm） |
| `FinishedWaterTDS` | int | 纯水 TDS（ppm） |
| `WaterTemperature` | double | 水温（°C） |
| `HotWaterTemperature` | double | 热水温度（°C） |
| `ColdWaterTemperature` | double | 冷水温度（°C） |
| `SetTemperature` | int | 设定温度（°C） |
| `KeepWarmTemperature` | int | 保温温度（°C） |
| `TotalPureWater` | int | 累计净水量（mL） |
| `WaterLevel` / `surplusWater` | int | 水箱水量（%） |
| `FilterLifeTimePercent_1..4` | int | 滤芯寿命（%） |
| `FilterLifeTime_1..4` | int | 滤芯剩余天数（如设备上报） |
| `WiFI_RSSI` | int | WiFi 信号（dBm，负数） |
| `ErrorCode` | int/string | 故障码 |

`65535`（0xFFFF）表示传感器预热/无效，集成会过滤为 `None`。

### 8.2 二进制状态

| 属性 | 说明 |
| --- | --- |
| `WaterShortage` | 缺水 |
| `LeakWater` | 漏水 |
| `FilterExpired` | 滤芯到期 |
| `WaterMaking` | 正在制水 |
| `Heating` | 正在加热 |
| `KeepWarm` | 保温中 |
| `Flushing` | 正在冲洗 |

### 8.3 可写属性

| 属性 | 值 | 说明 |
| --- | --- | --- |
| `ChildLockSwitch` | 0/1 | 童锁 |
| `PowerSwitch` | 0/1 | 电源 |
| `HeatingSwitch` | 0/1 | 加热 |
| `KeepWarmSwitch` | 0/1 | 保温 |
| `UVSwitch` | 0/1 | UV 杀菌 |
| `SterilizationSwitch` | 0/1 | 杀菌 |
| `NightModeSwitch` | 0/1 | 夜间模式 |
| `VoiceSwitch` | 0/1 | 语音提示 |
| `SmartModeSwitch` | 0/1 | 智能模式 |
| `AutoFlushSwitch` | 0/1 | 自动冲洗 |
| `SetTemperature` | 35–100 | 设定温度 |
| `KeepWarmTemperature` | 35–95 | 保温温度 |

可写属性是否真正可用取决于设备物模型；集成只对 TSL 声明或实际上报的属性创建实体。

## 9. 错误与恢复

| 情况 | 处理 |
| --- | --- |
| IoT Token 失效（401/2459/26101/26102 或 token/session 关键词） | 清除 token，重建完整认证链，最多重试一次 |
| 设备离线（2001/2002 + offline/not found 消息） | 标记该设备不可用，不影响其他设备 |
| 单台设备 API 失败 | 保留上次属性，设备标记离线，账号继续轮询 |
| 全部设备失败 | 协调器抛出 `UpdateFailed`，HA 自动重试 |
| 账号密码失效 | 抛出 `ConfigEntryAuthFailed`，HA 启动重新认证流程 |
| 云端 5xx / 非 JSON / 超时 | 抛出连接错误，HA 按退避重试 |

## 10. 为什么不用局域网 / MQTT

- 352 空气净化器（X50/X83 等）有局域网 UDP 协议，但净水器不适用。
- APK 中有 ALCS/CoAP 局域网认证代码，但净水器未暴露可用入口。
- 352 App 的属性推送走阿里云 ACCS（SPDY/HTTP2 私有协议），需要淘宝闭源
  ACCS 客户端和 EMAS 设备注册，Python 无法可靠复刻。
- MQTT 仅用于设备拓扑管理，尝试 `combine/login` 会触发 `427 device connect in elsewhere`。

因此云端轮询是当前最稳定的方案。默认 60 秒，最低 30 秒，最高 900 秒。

## 11. 抓包/验证方法

- Android：apktool 解包，修改 `network_security_config.xml` 信任用户证书，
  重新签名安装；`adb shell settings put global http_proxy <host>:<port>`。
- iOS：Surge/Charles 开启 MITM，信任证书，代理到手机。
- MITM hostname：`*.352air.com`、`api.link.aliyun.com`、
  `sdk.openaccount.aliyun.com`、`living-account.cn-shanghai.aliyuncs.com`。
- 注意：MITM 会干扰 Python 的 HTTPS 证书校验；抓包时关闭代理或使用独立环境。

## 12. 参考资料

- [geminiwen/hass-air352](https://github.com/geminiwen/hass-air352)
- [q295273425/ha352](https://github.com/q295273425/ha352)
- [yymonday/ha-352-airpurifier](https://github.com/yymonday/ha-352-airpurifier)
- [瀚思彼岸论坛讨论帖](https://bbs.hassbian.com/forum.php?mod=viewthread&tid=25185)
- [阿里云 API Gateway 签名文档](https://help.aliyun.com/document_detail/143207.html)

## 13. 0.2.0 功能发现

- [读取功能模板](https://help.aliyun.com/zh/document_detail/177847.html) 使用 `/thing/tsl/get`，版本 1.0.4，参数为本账号绑定的 iotId。解析属性 identifier、name、accessMode、dataType.specs 和服务 inputData。模板缺失时保留原有轮询。
- 仅在明确定义了无参数手动冲洗服务时使用 `/thing/service/invoke` 1.0.5。写属性复用既有接口，新增控制只使用云端上报字段或明确声明的可写字段。
- `tests/test_s130.py` 中的标识符、枚举值和范围都是合成测试数据。不能视作 S130 实机协议表。

## 14. S130 实机模板映射

| 字段 | 用途 |
| --- | --- |
| SetPureWasteRatio | 下拉框仅写 0、2、3、4，0 对应自动调节。保留其他状态字段，不联动写入 WasteWaterAdjustStatus。 |
| PureWasteRatio | 只读的实际比例，可带小数。 |
| OneTimeProducedWater | 单次制水设置，单位 mL。0 按无限制处理，直接写预设或自定义毫升数。 |
| TDS_ALERT | 可写提醒阈值，按应用侧选项收窄为 0 或 5–150 的 5 倍数。0 按不设置处理。 |
| TotalPureWater、TotalWasteWater | 毫升累计表。优先从[设备属性历史接口](https://help.aliyun.com/zh/document_detail/177837.html)查询当地零点前的最后一份读数，接口路径为 /living/device/property/timeline/get，版本 1.0.0。历史不可用时回退到本地基准。 |
