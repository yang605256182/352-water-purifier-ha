# 352 净水器 · Home Assistant v0.2.3

本版为 S130 增加「最近活动」，接入「正在制水」「正在冲洗」「缺水」三个二元传感器。沿用原有设备、实体 ID、控制选项、每日统计和短时断线保护。没有增加云端轮询次数。

## 更新和验收

1. 备份原有的 `/config/custom_components/water_352`，把备份放在 `custom_components` 以外。停止 HA 容器，用包内同名目录完整替换。确认其中有 `activity.py` 和版本为 0.2.3 的 `manifest.json`，再启动容器。无需删除集成或重新登录。回退时恢复备份并重启。
2. 首次成功刷新会建立基准。「最近活动」初始显示「等待新活动」。已有累计用量、上一次出水值和当日统计均不作为新活动。启动前的活动无法补录。
3. 等累计纯水量正常显示后，正常接一次水。默认每 60 秒刷新，建议等待一到两个轮询周期。先在设备页看「最近活动」，再到 HA「活动」中清除旧筛选，选择该设备或「最近活动」查看记录。
4. 即使两次刷新都为待机，只要累计纯水量增长，就会出现类似「13:42:10 新增纯水 446 mL」的文本。时间为 HA 本地观察时间，水量为整个轮询区间的增量，可能包含多次使用。该数字不能用于统计单次出水的次数或精确时长。
5. 若「最近活动」有变化而活动页为空，先检查 HA 的 Recorder 和 Activity（logbook）是否加载、时间窗口和实体筛选。若使用了 include/exclude，请确认新实体没有被过滤。不需要为此删除数据库。参考 [Home Assistant Activity 文档](https://www.home-assistant.io/integrations/logbook/)。
6. 若仍有问题，请下载诊断，仅反馈 `data.devices` 中对应设备的 `activity` 和 `availability`。其中 changes 是本次加载后生成的活动条数，last_source 表示最近一次依据，entities 表示 HA 实体状态类别。recorder_loaded 和 logbook_loaded 只表示组件已加载，不能证明具体实体未被筛选或数据库写入成功。

## 识别规则

- S130 的 WorkState 为 0、1、2、3 时依次表示待机、制水、冲洗、制水等待。WaterDepletionStatus 为 0 表示缺水，1 表示有水。优先使用设备直接上报的专用二元属性。未识别的状态码保持未知。
- 「最近活动」用没有计量单位的文本状态呈现工作状态变化和累计纯水量增长。相同水量发生在不同时间也能区分。HA 原有的 TDS、温度和累计用量实体继续用于历史曲线与统计。
- 仅观察有效的云端快照，忽略按钮点击、重复读数和累计值回退。失败或断线后重新建立基准。纯水累计量无增长、且两次轮询之间已经结束的短暂冲洗可能无法识别。保持原有统计逻辑，不从活动记录反推每日用量。
- 实机诊断仅提供一个时刻的状态。测试通过离线回放和模拟变化验证集成输出，家庭 HA 的活动页面仍需现场验收。

## 可用性和验收

- 成功读取过设备后，若发生短暂超时、会话连接失败、空属性或绑定列表临时缺项，保留该设备上一次的读数。在缓存期内，显示值可能滞后，集成会拒绝对该设备的新写入，包括加热、冲洗和通用属性服务。拒绝的指令不会排队或补发。
- 正常轮询间隔不变，默认 60 秒。首次临时失败后约 10 秒安排一次只读刷新，仍失败时再约 30 秒安排第二次。同账号的多个异常共用刷新任务。实际时间会受请求耗时、手动刷新和 HA 调度影响。
- 从首次临时失败起最多保留 90 秒，且距上次成功不超过一个配置轮询周期加 90 秒。重试不延长上限。持续失败后对应实体会变成不可用，成功读取后自动恢复。首次启动没有有效读数时不伪造数据。属性接口明确报离线、解绑或认证被拒绝时，不使用这段缓存。
- 用水统计仅在读到有效属性时更新。缓存不会作为新样本重复累计。设备列表缺项时不再向该设备查询属性或写入，等列表恢复再继续。
- 升级后观察正常使用期间的活动记录，建议至少覆盖一次之前出现问题的周期。不必断网或启动冲洗。若问题仍在，重启前到「设置 → 设备与服务 → 352 Water Purifier → 配置条目菜单 → 下载诊断」。只需反馈出问题的时间和 JSON 的 data.polling、data.devices 中对应设备的 availability 部分。

| 诊断字段 | 含义 |
| --- | --- |
| using_cache、remaining_seconds | 当前是否使用缓存及剩余秒数 |
| last_reason、last_api_code | 最近一次故障的环节、分类及可用的云端错误码 |
| consecutive_failures、total_failures | 连续失败次数、本次加载以来的累计失败次数 |
| recoveries、cache_expirations | 失败后恢复次数、缓存到期次数 |
| last_success_utc、last_failure_utc、last_recovery_utc | 最近成功、失败和恢复的 UTC 时间，北京时间需加 8 小时 |

这些计数仅在本次集成加载期间保存。短暂失败已自行恢复时，last_reason 仍保留供排查。

## Docker 升级

1. 备份原配置并停止 Home Assistant 容器。将原 `custom_components/water_352` 移到 `custom_components` 目录以外。
2. 把压缩包中的 `custom_components/water_352` 整个目录放入 HA 持久化配置。容器内应能找到 `/config/custom_components/water_352/manifest.json`，版本为 `0.2.3`。
3. 启动容器。保留现有集成条目，进入“设置 → 设备与服务 → 352 Water Purifier → 设备”。等待一次正常刷新即可，无需删除或重新添加设备。若要回退，停容器后恢复备份目录再启动。

## 每日统计

请在 HA 中确认时区与家里一致。设备只上报累计和单次水量。旧“废水量”保留原有实体 ID 和长期统计，名称改为“累计废水量”。仪表板请改选新增的 **每日废水量** 和原有的 **每日纯水量**。切勿直接把旧累计曲线当成当天数据。

每日升数取累计毫升数相对当天零点的增量，计数基准按设备保存，重启后恢复。查看实体属性 source 可以判断统计起点。

- `cloud_before_midnight` 使用云端零点前最后一次累计读数。
- `midnight_poll` 使用 HA 跨零点的相邻读数，误差与轮询间隔有关。
- `first_sample_partial` 表示没有可用历史，从本次首次有效读数起算，初值为 0，首日会漏计安装前的用量。
- `reset_partial` 表示检测到累计表回退，保留已记录的用量并从新读数继续计算。后两种情况均标记 `partial: true`。

## 本次验收

| 项目 | 使用方法 |
| --- | --- |
| 纯废比传感器 | S130 的 PureWasteRatio 为实测比例，可能带小数。SetPureWasteRatio 为控制选项，两者独立。 |
| 每日纯水量、每日废水量 | 以 L 显示，精度为 0.001 L。正常取水前后核对增量，勿把单次计数反复加到日用量中。 |
| 单次出水量 | 无限制、200ml、400ml、600ml、800ml、1L、2L、3L、4L、5L、自定义出水量。仅设置取水量，不发送开始放水指令。 |
| 自定义出水量 | 在“自定义出水量”数字框中直接输入毫升数，例如 350。0 按无限制处理。云端确认后，当前加载期间可从下拉框恢复上次的自定义值。预设值会显示为对应档位。 |
| 纯净设置 | 不设置、5 至 150，步长 5，共 31 项。按 TDS_ALERT 映射，原厂名称为“TDS 提醒设置值”。请与 App 核对提醒阈值，不代表直接改变出水 TDS。 |
| 纯废比控制 | 自动、2：1、3：1、4：1。 |
| 极净模式、增强模式、加热模式 | 三个独立开关。“加热模式”沿用旧版加热控制的实体标识。工作状态和设定开关分开显示。 |
| 手动冲洗 | 原厂定义为一次动作时用按钮，明确提供可开关的手动冲洗属性时用开关。仅有冲洗状态或自动冲洗时不下发指令。 |

请先核对读数和 352Life，再在设备空闲时测试一项常用设置。等云端回读后确认 HA 和 App 一致，再恢复原设置。新控件发送请求后约 2.5 秒安排回读，云端同步较慢时可等下一轮轮询。手动冲洗仅在现场确认设备适合冲洗时测试一次，避免反复点击。未实机核对前请勿接入自动化。

## 其他设备的选项学习与排查

设备会提供不同的数据模板。上表列出集成支持的选项，实际下拉框只开放已确认编码的选项。未确认属性或只读属性会限制控制，集成不会猜测“无限制”“不设置”或“自动”对应的数字。

1. 在 352 集成条目中打开“配置”，勾选“学习 352Life 的选项编码或核对水量单位”，选择设备和项目。
2. **选项或开关**。先看清 App 中的原值。进入对照页面后，只在 App 中改动这一项。等 App 显示更新，填写修改前后的选项并提交。按下一页提示在 App 中恢复原值，再提交复核。仅在能确认唯一变化且已恢复时保存。每次可记录一对，缺少的选项可以继续补录。手动冲洗不参与学习。
3. **水量**。如果能看到原始数值，请核对非零读数。例如原始数值 1500、App 为 1.5 L 时，选择原始单位 ml。如果属性名也未知，按提示在同一天正常取水前后各填一次 App 的升数。匹配有歧义时不保存。
4. 学习流程仅读取设备。保存后集成会重新加载。若记录有误，在相同入口选择“清除此设备的学习记录”，原有账号和其他设备不受影响。
5. 如果仍未识别，请在集成条目的菜单里选择“下载诊断”。优先提供对应设备的 `features`、`tsl`、`services` 和 `properties`，以及当时的 352Life 读数。分享前请检查隐私信息，无需提供账号、密码、令牌或 HA 配置。独立探测工具的完整输出可能带设备信息，请勿公开。

---


## 功能

- **UI 配置**：在 Home Assistant 中直接输入 352Life 账号密码，无需 YAML。
- **自动发现**：读取账号下所有设备，按净水器/净饮机筛选并选择要接入的设备。
- **云端轮询**：默认 60 秒刷新一次，可在 30–900 秒之间调整。
- **令牌自动续期**：IoT Token 过期时自动重建会话；密码变更会触发重新认证流程。
- **丰富实体**：TDS、水温、滤芯寿命/剩余天数、累计净水量、水箱水量、故障码、缺水/漏水等。
- **可写控制**：童锁、加热、保温、UV 杀菌、夜间模式、语音、设定温度等（取决于设备物模型）。
- **未知属性诊断**：一键把未映射的物模型属性生成为诊断传感器，方便适配新机型。
- **高级服务**：`water_352.set_property` 可直接写任意物模型属性。
- **诊断数据**：Home Assistant 诊断下载会自动脱敏账号、密码和设备 ID。
- **中英双语**：包含简体中文和英文翻译。
- **HACS 就绪**：标准 `custom_components` 目录结构、`hacs.json`、CI 校验工作流。

## 支持的设备

本集成面向 **绑定在 352Life App 账号下的净水/净饮设备**。实体按设备实际物模型
（TSL）和上报属性动态生成，因此新机型通常无需改代码即可出现基础传感器。

| 类型 | 型号 | 状态 |
| --- | --- | --- |
| 净饮机 | C925H / B425H | 社区报告可读取原水/纯水 TDS、水温、累计水量、滤芯寿命、水位等属性 |
| 净水器 | S100 / S106 / S130 | 预期支持，等待真机反馈 |
| 净水器 | K10 | 仅当设备绑定在 **352Life** 而非米家时可见 |
| 净饮机 | A418H | 预期支持，含加热/保温/设定温度类属性 |
| 其他 | 任何 352Life 净水设备 | 按物模型自动生成；未知属性可用诊断传感器查看 |

> 352 空气净化器、加湿器不在本集成范围内。空气净化器可关注社区项目
> [yymonday/ha-352-airpurifier](https://github.com/yymonday/ha-352-airpurifier)
> （局域网 UDP，与本项目无关）。
>
> 如果你的 K10 只接入了米家，本集成看不到它；需要先在 352Life 中绑定。

## 安装

### 方式一：HACS（需自行配置仓库）

1. 打开 HACS → 右上角菜单 → **自定义存储库 / Custom repositories**。
2. 仓库地址填写本项目地址，类别选择 **集成 / Integration**。
3. 在 HACS 中搜索 **352 Water Purifier** 并下载。
4. 重启 Home Assistant。

### 方式二：手动安装

把 `custom_components/water_352` 整个目录复制到 Home Assistant 配置目录：

```text
<HA 配置目录>/custom_components/water_352/
```

然后重启 Home Assistant。

### 配置

1. **设置 → 设备与服务 → 添加集成**。
2. 搜索 **352 Water Purifier**。
3. 输入 352Life App 的账号（手机号）和密码。
4. 如果账号下有多台设备，勾选要接入的净水器/净饮机。
5. 完成后会为每台设备创建设备卡片和实体。

> 账号密码保存在 Home Assistant 的配置条目中（`.storage/core.config_entries`，
> 明文 JSON）。建议使用独立密码，并限制 Home Assistant 配置目录的访问权限。
> 集成不会把密码发送到 352 以外的任何地方。

## 实体

实体是否出现取决于设备物模型和实际上报属性。常见实体如下：

### 传感器

| 实体 | 单位 | 说明 |
| --- | --- | --- |
| 原水 TDS | ppm | 进水 TDS |
| 纯水 TDS | ppm | 出水 TDS |
| 水温 | °C | 当前水温 |
| 热水温度 / 冷水温度 | °C | 净饮机冷热水温（如有） |
| 设定温度 / 保温温度 | °C | 净饮机设定值（如有） |
| 累计净水量 | L | 352 上报 mL，集成换算为升 |
| 复合滤芯寿命 | % | `FilterLifeTimePercent_1` |
| RO 滤芯寿命 | % | `FilterLifeTimePercent_2` |
| 后置滤芯寿命 | % | `FilterLifeTimePercent_3` |
| 滤芯剩余天数 | 天 | 设备上报天数时出现 |
| 水箱水量 | % | 净饮机水箱（如有） |
| 故障代码 | – | 诊断实体 |
| WiFi 信号 | dBm | 诊断实体，默认禁用 |

### 二进制传感器

缺水、漏水、滤芯到期、正在制水、正在加热、保温中、正在冲洗。

### 开关 / 数字

童锁、电源、加热、保温、UV 杀菌、杀菌、夜间模式、语音提示、智能模式、自动冲洗；
设定温度、保温温度。仅当设备支持对应属性时出现。

### 未知属性

在集成选项中打开 **创建未知属性的诊断传感器**，然后重新加载集成。所有未映射的
物模型属性会变成默认禁用的诊断传感器。把属性名和型号反馈到 issue，即可补充映射。

## 自动化示例

滤芯寿命低于 10% 时提醒：

```yaml
alias: 352 滤芯寿命提醒
triggers:
  - trigger: numeric_state
    entity_id: sensor.352_s130_composite_filter_life
    below: 10
actions:
  - action: notify.persistent_notification
    data:
      title: 352 滤芯需要更换
      message: >-
        厨房净水器复合滤芯剩余
        {{ states('sensor.352_s130_composite_filter_life') }}%，
        请尽快更换。
mode: single
```

纯水 TDS 异常时提醒：

```yaml
alias: 352 出水水质异常
triggers:
  - trigger: numeric_state
    entity_id: sensor.352_s130_pure_water_tds
    above: 50
    for: "00:10:00"
actions:
  - action: notify.persistent_notification
    data:
      title: 352 出水 TDS 偏高
      message: >-
        当前纯水 TDS 为
        {{ states('sensor.352_s130_pure_water_tds') }} ppm，
        请检查滤芯或管路。
mode: single
```

> 实体 ID 由设备名称和语言决定，请到 **开发者工具 → 状态** 中搜索 `352` 后替换示例。

## 服务

### `water_352.refresh`

立即刷新该账号下的所有设备。

```yaml
action: water_352.refresh
```

### `water_352.set_property`

直接向物模型写入属性，用于尚未内置成实体的高级控制。

```yaml
action: water_352.set_property
data:
  device_id: 0123456789abcdef0123456789abcdef  # 设备注册表 ID，不是 iotId
  property: ChildLockSwitch
  value: 1
```

`device_id` 可以在 **设置 → 设备与服务 → 设备** 打开设备后从 URL 获取，或在
**开发者工具 → 操作** 的设备选择器中选。布尔值支持 `1/0`、`true/false`，数字会自动转换。

常见的可尝试属性：`ChildLockSwitch`、`HeatingSwitch`、`KeepWarmSwitch`、
`SetTemperature`、`UVSwitch`、`NightModeSwitch`。写入失败会返回云端错误信息。

## 调试

### 日志

```yaml
logger:
  default: warning
  logs:
    custom_components.water_352: debug
```

重启后复现问题，在日志中搜索 `water_352`。提交 issue 时请附上脱敏后的日志。

### 独立探测工具

不安装 Home Assistant 也可以验证账号和物模型：

```bash
python3 -m venv .venv
.venv/bin/pip install aiohttp

export WATER352_ACCOUNT='13800138000'
export WATER352_PASSWORD='your-password'
.venv/bin/python tools/probe.py --include-tsl
```

输出包括设备列表、每台设备支持的属性、当前属性值。也可以直接写属性：

```bash
.venv/bin/python tools/probe.py \
  --device iot-device-id \
  --set ChildLockSwitch=1
```

> 建议用环境变量传密码，避免进入 shell 历史记录。

### 诊断下载

**设置 → 设备与服务 → 352 Water Purifier → 下载诊断**。诊断会脱敏账号、密码和
设备 ID，保留型号、属性名和状态，便于排查。

## 故障排查

| 现象 | 可能原因 / 处理 |
| --- | --- |
| `invalid_auth` | 账号或密码错误；确认能在 352Life App 登录；不支持短信验证码/第三方登录 |
| `no_devices` | 账号下没有设备；先在 352Life 绑定；K10 若只在米家则不可见 |
| `cannot_connect` | HA 无法访问 `app.352air.com` 或阿里云；检查 DNS、代理、防火墙 |
| 实体全部不可用 | 检查 352Life 在线状态和诊断的 availability，区分真实离线、认证失败和缓存到期 |
| 部分实体缺失 | 该型号没有对应属性；打开“未知属性诊断传感器”查看实际属性名 |
| 控制后状态回退 | 云端生效有 2–5 秒延迟；集成会乐观更新并在 2.5 秒后刷新 |
| 突然全部认证失败 | 352 接口或 App 凭证变更；查看 issue 或抓包反馈 |
| 升级 HA 后无法加载 | 确认 HA ≥ 2025.8；查看日志中的导入错误 |

352 云端**没有公开的局域网控制协议**，净水器只能云端轮询。实时性受限于轮询间隔，
不建议把间隔设得太低（默认 60 秒，最低 30 秒），以免触发风控。

## 工作原理

```mermaid
flowchart LR
    A[352Life 账号] --> B[352 REST<br/>app.352air.com]
    B --> C[阿里云 OpenAccount<br/>OAuth]
    C --> D[阿里云 IoT<br/>api.link.aliyun.com]
    D --> E[Water352Client]
    E --> F[Water352Coordinator<br/>轮询 + 令牌续期]
    F --> G[HA 实体]
```

认证链：

1. `POST /api/v1/enduser/login` 获取 352 access token。
2. OpenAccount `loginbyoauth` 用 access token 换取 OA session。
3. `createSessionByAuthCode` 换取阿里云 IoT Token（约 20 小时）。
4. `listBindingByAccount` 获取设备列表。
5. `thing/tsl/get` 读取设备功能定义。
6. `thing/properties/get|set` 读写物模型属性，明确支持无参数冲洗动作时使用服务调用。

签名、端点和属性表的细节见 [docs/PROTOCOL.md](docs/PROTOCOL.md)。

## 隐私与安全

- 集成只访问 `app.352air.com`、`api.link.aliyun.com`、`sdk.openaccount.aliyun.com`
  和 `living-account.cn-shanghai.aliyuncs.com`。
- 不做任何遥测，不向第三方发送账号或设备数据。
- 密码保存在 Home Assistant 配置条目中；IoT Token 只保存在内存。
- 诊断下载会脱敏账号、密码、设备 ID。
- 本项目使用官方 App 内置的阿里云 AppKey/AppSecret 完成 OAuth；这些凭证不是你的
  账号密码，但可能随 App 更新而变化。

## 开发

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements_test.txt

.venv/bin/ruff check .
.venv/bin/pytest -q
```

单元测试不需要安装 Home Assistant：`api.py`、`properties.py` 和测试用的假云端
都不依赖 HA。平台/配置流模块需要 Home Assistant 运行时，由 CI 的 hassfest 做静态校验。

目录结构：

```text
custom_components/water_352/
├── __init__.py          # 入口、服务注册
├── api.py               # 352 + 阿里云客户端（无 HA 依赖）
├── config_flow.py       # 配置 / 重新认证 / 选项
├── coordinator.py       # 轮询、令牌恢复、乐观更新
├── entity.py            # 实体基类
├── sensor.py
├── binary_sensor.py
├── switch.py
├── number.py
├── properties.py        # 物模型别名与值转换（无 HA 依赖）
├── diagnostics.py
├── manifest.json
├── services.yaml
├── strings.json
└── translations/
```

### 适配新属性

1. 在集成选项中启用“未知属性诊断传感器”，重新加载。
2. 找到诊断实体，记录属性名（例如 `NewFilterLife`）。
3. 在 `properties.py` 的 `SENSOR_PROPERTIES` 等字典中加入规范名与别名。
4. 在 `sensor.py` / `binary_sensor.py` / `switch.py` / `number.py` 中增加描述。
5. 在 `strings.json` 和 `translations/*.json` 中补充中英文名称。
6. 运行 `pytest` 和 `ruff`，提交 PR 并注明设备型号、固件版本和属性样本。

## 发布前检查

当前仓库中的 GitHub 地址和 `codeowners` 是占位符。发布到自己的 GitHub 前请替换：

- `custom_components/water_352/manifest.json` 中的 `codeowners`、`documentation`、`issue_tracker`
- `README.md` 中的仓库链接
- 可选：补充 `custom_components/water_352/brand/icon.png` 和 `logo.png`
- 在真实账号/设备上运行 `tools/probe.py` 并记录结果
- 打 tag 后创建 GitHub Release，HACS 才能显示版本更新

## 参考与致谢

协议研究参考了以下公开资料（仅参考协议事实，本项目为独立实现）：

- [yymonday/ha-352-airpurifier](https://github.com/yymonday/ha-352-airpurifier) — 352 空气净化器局域网 UDP 协议
- [geminiwen/hass-air352](https://github.com/geminiwen/hass-air352) — 352 云端认证链与物模型整理
- [q295273425/ha352](https://github.com/q295273425/ha352) — 较新的 352Life 认证链与净饮机属性
- [瀚思彼岸论坛：352 净化器接入 HA 抓包讨论](https://bbs.hassbian.com/forum.php?mod=viewthread&tid=25185)

## 免责声明

本项目按“现状”提供，不提供任何明示或暗示的担保。使用非官方接口可能违反 352 的服务
条款，并可能因云端变更而失效。因使用本项目造成的设备、账号或数据问题，由使用者自行承担。

## License

[MIT](LICENSE)
