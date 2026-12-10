# 小狄管家 → Home Assistant → 米家 实现方案（借鉴社区集成协议，自研实现）

> 目标链路：狄耐克网关/子设备 →（自研 HA 集成）→ Home Assistant →（Matter 桥）→ 米家 App
> 依据：APK 静态分析（见 `dnake-ha-feasibility-analysis.md`）、社区集成 `YangLang116/ha_dnake_home` 源码与协议文档、HA 官方 Matter 文档、Home-Assistant-Matter-Hub（HAMH，RiDDiX 维护，Apache-2.0）。
> 原则：**协议事实可借鉴，代码不复制**。社区集成无 LICENSE（默认保留所有权利），其 endpoint/字段/类型表属于协议事实，照此自研；代码结构（单例、同步 requests、轮询分发）不沿用，全部按 HA 现代写法重写，并补齐其缺失的 switch / binary_sensor / scene 等平台。调试期可本地使用其 Node CLI 抓网关清单，不随本项目分发。
>
> **状态：实施前方案（历史）。** 正文为编码前设计稿：§2 的接口/方言与 §3.3/§3.5 的
> 轮询/控制写法已被 Phase 0 实测修正（见附录 B 与 `dnake-phase0-discovery.md`）；
> 标题与 §6 的「HA → Matter 桥 → 米家」目标已于 2026-12-10 实测结案——大陆区米家
> App 无 Matter 配对入口，该路线不可行（见 phase0 第 15 节），小爱语音改走官方
> Xiaomi Home 虚拟事件链路（phase0 第 16 节）。§4 的 Phase 4 不再执行。

## 1. 总体架构

```text
狄耐克子设备(灯/窗帘/空调/地暖/新风/插座/传感器/场景…)
        │  Zigbee/BLE/485 等网关侧协议
狄耐克智能家居网关
        │  局域网 HTTP（Basic Auth，与官方 App 的 route.cgi 同源）
        │    GET  /smart/iot.info        → fromDev/toDev
        │    GET  /smart/speDev.info     → 设备表 dl[]
        │    GET  /smart/speScene.info   → 场景表
        │    POST /route.cgi?api=request → {fromDev,toDev,data{uuid,action,devNo,devCh,cmd…}}
        ▼
Home Assistant ── custom_components/dnake/（本项目，aiohttp + DataUpdateCoordinator）
        │  实体：light / cover / climate / fan / switch / binary_sensor / sensor / scene
        ├─ HA 内自动化（与米家设备经 Xiaomi Home 集成汇聚，跨生态联动）
        ▼
Home-Assistant-Matter-Hub（独立 Add-on，Apache-2.0，TypeScript）
        │  按标签/区域白名单把选定实体发布为 Matter 桥接设备（本地 LAN，IPv6/mDNS）
        ▼
米家 App（Matter 控制器入网）→ 设备呈现 / 小爱语音 / 米家场景（以实测支持的类型为准）
```

备选与明确不采用的路径见第 6 节（官方 Xiaomi Home 集成方向相反、HA 官方 Matter 集成只能当控制器不能反向桥出，见第 6.1 节核查结论）。

## 2. 借鉴的网关协议（LAN 路线，已与 APK 交叉核对）

### 2.1 访问与认证
- 基址：`http://{网关IP}`；全部请求带 `Authorization: Basic base64(user:pass)` 与 JSON 头。默认账密以网关实际设置为准（社区文档默认 `admin/123456`，须以现场为准，不得假设）。
- 网关 HTTP 为明文，仅限家庭 LAN / IoT VLAN 使用（见第 8 节安全）。

### 2.2 接口清单
| 接口 | 方法 | 用途 | 关键字段 |
|---|---|---|---|
| `/smart/iot.info` | GET | 取得信封路由名 | `iotDeviceName`(fromDev)、`gwIotName`(toDev) |
| `/smart/speDev.info` | GET | 设备全量清单 | `dl[]`：`na` 名称、`nm` 设备号(devNo)、`ch` 通道(devCh)、`ty` 类型 |
| `/smart/speScene.info` | GET | 场景清单 | 字段以 Phase 0 实测为准（文档称 `nm` 为场景号） |
| `/smart/scene/{nm}.json` | GET | 场景详情/任务 | Phase 2 场景实现参考 |
| `/route.cgi?api=request` | POST | 状态查询与全部控制 | 信封见 2.3；成功判据 `result=="ok"` |

### 2.3 信封与动作（与 App 内 `IotHelper.getCommand`/`Action` 常量逐字一致）
```json
{"fromDev":"<iotDeviceName>","toDev":"<gwIotName>",
 "data":{"uuid":"<uuid4>","action":"ctrlDev","devNo":32,"devCh":1,"cmd":"on"}}
```
- 查询：`readAllDevState`（全量，返回 `devList[]`）、`readDev`（单设备）、`readDevList`。
- 控制：`ctrlDev`（单设备）、`ctrlScene{sceneNo}`（场景，App 侧已确认存在；LAN route.cgi 是否受理须 Phase 0 实测，见 5.2 回退）。
- 状态匹配键：`(devType, devNo, devCh)`。

### 2.4 已知类型表（社区集成与协议文档，Phase 0 须以自家网关实测补全）
| ty/devType | 设备 | HA 平台（已有） | 控制要点 |
|---|---|---|---|
| 256 | 灯 | light | `cmd on/off`（仅开关；若实测带 level 字段再扩展亮度） |
| 514 | 窗帘 | cover | `cmd level, level 0~254` ↔ HA 0~100%；`cmd stop` |
| 16640 | 空调 | climate | `cmd airCondition`，`oper∈{powerOn,powerOff,setTemp(16~32),setMode(1热2冷3送风4除湿),setFlow(0~2),setSwing(0~3)}`，状态 `powerOn/mode/speed/swing/tempIndoor/tempDesire` |
| 17169 | 地暖 | climate | `cmd airHeater`，oper 同上子集，`setMode 0水暖/1电暖`，16~35℃ |
| 16924 | 新风 | fan | `cmd airFresh`，`setFlow 0~3`，状态 `powerOn/speed` |
| 18692 | 空气盒子 | sensor | 只读：`temp/humi` 原始值 /100、`pm2.5` 直读 |

### 2.5 从 APK 补齐的命令词汇（供扩展类型查表，`CommandCreator`/`Reports` 常量）
- 灯光类：`ctrlLightLevel`、`ctrlLightColorTemp`、`ctrlLightColor` 等（对应不同 ty 的调光/色温灯，非 256 型时启用）。
- 传感器报告键：`occupancy`、`personState`（人体/存在）、`illum/illumination`（照度）、`concnCO2`、`concnPM10/concnPM1Dot0`、`levelTVOC`、`batteryPercent`、`noiseLevel`、`lockState`、`alarmType`、`state`（门磁等开关量语义须实测）。
- 品类（App 界面模块）：plug（插座）、radar（雷达）、sensor、security（安防）、lock、clotheshorse（晾衣架）、music、ir（红外）、rtu（485）等——其 `ty` 与命令在 Phase 0 枚举后按类补齐，优先级见第 4 节。

## 3. 自研集成设计（custom_components/dnake/）

域名取 **`dnake`**（与社区集成的 `dnake_home` 区分，可并存对照、迁移后卸旧域）。`iot_class: local_polling`。

### 3.1 模块划分
```text
custom_components/dnake/
  __init__.py        # async_setup_entry：建 client+coordinator，forward platforms，注册卸载
  manifest.json      # requirements: []（用 HA 内置 aiohttp），version 自增，codeowners 自有账号
  config_flow.py     # 校验式建流 + OptionsFlow(轮询间隔) + ReauthFlow(401)
  const.py           # DOMAIN/PLATFORMS/类型表注册中心（见 3.4）
  gateway.py         # 纯协议层：GatewayClient（无 HA 依赖，可单测）
  coordinator.py     # DataUpdateCoordinator[(devType,devNo,devCh) -> 状态dict]
  entity.py          # DnakeEntity 基类：DeviceInfo(via_device=网关)、unique_id、available 联动 coordinator
  cloud.py           # 可选小狄云同步：中文设备名 + 房间划分（Zone）
  light.py  cover.py  climate.py  fan.py
  switch.py          # 新增（社区版缺失）
  binary_sensor.py   # 新增（社区版缺失）
  sensor.py          # 扩展（浮点缩放、多指标）
  scene.py           # 新增（社区版缺失）
  diagnostics.py     # 脱敏诊断下载（设备表+状态快照，供补类型表）
  strings.json / translations/{en,zh-Hans}.json
tests/               # 录制的网关响应夹具 + 协议/映射单元测试
```

### 3.2 GatewayClient（协议层）
- `aiohttp` + HA `async_get_clientsession`，BasicAuth，`timeout=10s`，禁止打印 auth 头/密码（修复社区版把 Base64 口令打 info 日志的问题）。
- `get_iot_info()`、`get_device_list()`、`get_scene_list()`、`request(data)`：自动注入 `uuid4` 与信封；`result!="ok"`/HTTP 401/超时分别抛 `GatewayError/Auth/Timeout`。
- 写操作串行化（`asyncio.Lock`）：网关嵌入式 HTTP 服务并发能力未知，轮询与控制、窗帘连续 `readDev` 不并发打爆。

### 3.3 Coordinator（状态层，替代社区版全局单例+手工分发）
- `update_interval` 默认 10s（可配，建议下限 5s），调用 `readAllDevState` 一次取全量，建 `(devType,devNo,devCh)→state` 字典。
- 失败保留上次数据并使实体 `available=False`（`coordinator.last_update_success`），恢复后自动可用；连续失败退避（Coordinator 默认重试 + 日志限频）。
- 实体均为 `should_poll=False` 的推送型（Coordinator 驱动 `async_write_ha_state`），修复社区版 cover 刷新中“一窗帘开合即整轮跳过”的 bug（应为逐设备跳过）。
- 初次加载全量设备表后建实体；设备增删以 `speDev.info` 重拉为准（提供手动刷新服务/重载入口即可，不做实时发现）。

### 3.4 类型注册表（补全的核心机制）
`DEVICE_TYPES: dict[int, DeviceTypeSpec]`，每型声明：HA 平台、状态键与缩放、控制命令构造器、binary_sensor 的 device_class 候选。未知 `ty` 不丢弃：落为带全量原始属性的通用 `sensor`（或 binary 视 `state` 键语义），并可通过诊断包回传补表——保证“先可见、后优雅”。

### 3.5 各平台实现要点
| 平台 | 状态键 | 控制 | 备注/对社区版的修正 |
|---|---|---|---|
| light | `state` 1/0 | `ctrlDev on/off`；若该 ty 状态含 `level` 则启用 brightness（0~254↔0~255） | 不默认假设调光 |
| cover | `level` 0~254 | `level ← position`；`stop`；开合中定时 `readDev` 单查（经同一把锁） | 修 `return→continue`；位置换算沿用协议口径 |
| climate(空调) | `powerOn/mode/speed/swing/tempIndoor/tempDesire` | `airCondition{oper,param}` 全集；无电时设模式按社区版做法补开机（先模式后开机，间隔 2s） | 模式表 0关1热2冷3送风4干 |
| climate(地暖) | 同上 | `airHeater`，预设模式=水暖/电暖 | 16~35℃ |
| fan(新风) | `powerOn/speed` | `airFresh setFlow 0~3`；百分比↔档位 | preset modes 同步 |
| **switch（新增）** | `state/powerOn`（实测为准） | `ctrlDev on/off` | 覆盖插座/继电器类 ty（Phase 0 定表） |
| **binary_sensor（新增）** | 门磁/人体/雷达的开关键（`state/occupancy/personState` 等实测） | 只读 | device_class 按语义映射 door/window/motion/occupancy/connectivity；HAMH 侧对应 Contact/Occupancy |
| sensor（扩展） | 温/湿/PM2.5/PM10/CO₂/TVOC/照度/电量 | 只读 | **浮点**保留（社区版 `int(x/100)` 截断小数，改为按型缩放并保留 1 位小数）；每指标独立实体、独立 unique_id |
| **scene（新增）** | — | `ctrlScene{sceneNo=nm}` → `async_activate()` | 场景清单取 `speScene.info`；不可达时回退见 5.2 |

门锁：仅当 Phase 0 确认存在只读状态（`lockState`/记录）时以 `binary_sensor(lock)` 或传感器呈现，**不开锁控制**，且在 HAMH 白名单中永久排除（见 6.3）。红外/音乐/晾衣架等长尾品类列入扩展 backlog，按 `CommandCreator` 词汇逐类补。

### 3.6 配置流
- 表单：网关 IP、用户名、密码、轮询间隔；提交即实测 `iot.info + speDev.info`，错误分别映射 `cannot_connect / invalid_auth`。
- `unique_id` 用 `gwIotName`+主机组合防重复添加；OptionsFlow 只改间隔；401 触发 ReauthFlow，不静默失败。

## 4. 分阶段计划

### Phase 0 — 发现与去风险（0.5–1 天，先于编码）
1. 本地用社区 JS CLI（仅调试，不分发）对自家网关跑：`iot-info / devices / states`，并对每个设备补 `read --dev-no --dev-ch`；
2. 产出自家版类型表：`speDev.info` 全量 `ty` 清单、每型的状态键与缩放（尤其传感器/插座/雷达类）、`speScene.info` 字段；
3. 验证 `ctrlScene` 经 `route.cgi` 是否受理（用一个无害场景试触发；若拒绝，启用 5.2 回退——按 `scene/{nm}.json` 任务自行以 `ctrlDev` 展开执行）；
4. **并行做米家腿验证（与本集成解耦）**：在 HA 建一个虚拟灯（template/light 或 helper），装 HAMH 建桥，试把该灯在米家 App 添加——先验证“米家账户/手机/App 版本/网络”这一关（见 6.2），失败则全案止损点提前暴露。

**门禁**：网关 LAN 接口不可达（无 `/smart/*.info` 或账密不对且不可改）→ 转云路线（`dnake-ha-feasibility-analysis.md` 第 7 节 Phase 2），本方案暂停。

### Phase 1 — MVP（2–3 天）
完成第 3 节骨架：gateway/coordinator/config_flow + light/cover/climate(空调+地暖)/fan/sensor(空气盒子浮点版)。验收：与社区版同等 6 类设备可用、开关与状态在 1 个轮询周期内一致、重启自愈。

### Phase 2 — 补齐（2–4 天，按 Phase 0 类型表裁剪）
switch、binary_sensor、sensor 扩展指标、scene 平台、门锁只读（可选）。验收：自家每台设备都有实体（未知型至少有原始 sensor），场景可从 HA 触发。

### Phase 3 — 加固（1–2 天）
诊断下载、README（中文，注明网络前提与轮询负载）、夹具测试（`result!=ok`、401、超时、窗帘开合中、未知 ty）、多轮 72h 稳定性观察、网关密码轮换的 Reauth 演练。

### Phase 4 — 米家腿（0.5 天搭建 + 迭代）
HAMH 安装与桥接配置 `dnake` 标签白名单 → 米家入网 → 按第 6.4 节验收清单逐项确认（呈现、控制、小爱语音、米家场景触发条件）。不通过时按 6.2 的分支决策（换区账号/Aqara 中转/放弃米家呈现只保留 HA 中枢）逐一尝试，每条设 0.5 天上限。

## 5. 关键回退设计

### 5.1 网关 LAN 不通 → 云路线
复用已还原的云协议（OAuth 表单 + `{"cipher":AES/ECB}` 请求体 + `deviceLogin` 双三元组 + 阿里云 MQTT AliLink），此为第二套 `GatewayClient` 实现，实体层不变。工作量 3–5 天（见可行性分析报告）。

### 5.2 `ctrlScene` 不被 route.cgi 受理 → 场景展开执行
解析 `/smart/scene/{nm}.json` 的任务列表，逐项以 `ctrlDev` 下发（注意时序/延时任务须用 HA script 承接，`asyncio.sleep` 串行）。此路径仅作回退，并需在 README 标注与网关原生场景的差异（如条件联动场景不可展开）。

### 5.3 轮询延迟不满足传感器及时性
先用原生 `readDev{fields:"state",scope:"all"}` 短间隔（5s）；仍不足时Phase 2.5 评估订阅网关本地 MQTT 推送（`cmtDevStat`，见可行性报告 4.2 节），需网关确认本地 broker 主题后另行设计，不在本期承诺。

## 6. HA → 米家（Matter 桥）专项

### 6.1 先排除两个误解（官方文档核查）
- **Xiaomi Home 官方集成方向相反**：它是把米家设备导入 HA（云登录小米账号、MIoT 属性映射），不把 HA 实体送进米家；官方仓库讨论区亦有用户问“何时能把 HA 设备加进米家 App”，无官方反向通道。
- **HA 官方 Matter 集成也不能反向桥出**：官方文档明示 HA 是 Matter 控制器（fabric 参与方），“cannot turn existing devices within Home Assistant into Matter compatible devices”。即：装官方 Matter 集成只能让 HA 控制 Matter 设备，不能把小狄实体发布出去。

### 6.2 可行路径：HAMH 桥 → 米家
社区项目 **Home-Assistant-Matter-Hub**（RiDDiX 维护的 t0bst4r 原作继任者，TypeScript，Apache-2.0，2026 年仍在高频更新）以附加组件形式模拟 Matter 桥，把选定 HA 实体发布到任意 Matter 控制器（官方列举 Apple/Google/Alexa/SmartThings/**Aqara Home**）。终点换成米家的前提：米家 App 必须能作为 Matter 控制器完成入网——公开实测（2024 起，国际版米家）显示可发现 Wi‑Fi Matter 设备并扫码/输码入网；但存在地区与版本坑：国区服务器下 Android 手动输码曾失败、iOS 曾出现“多模网关 2 与手机不在同一 Wi‑Fi”类错误、国内销售的多模网关 2 有锁区。后继结果须以自家手机/账号/路由器实测为准（Phase 0 并行验证）。

备选分支（按序试、每条设上限）：
1. 米家**国际版** App + Wi‑Fi Matter 扫码入网（首选）；
2. 切到非国区米家服务器入网（注意：小米账号的设备区隔离可能使既有国区米家设备不可见，需用户事先确认可接受）；
3. 经 **Aqara Home** 作 Matter 控制器中转（HAMH 官方支持 Aqara Home；之后能否再进米家取决于 Aqara 分享能力，实测为准）；
4. 放弃米家 App 呈现：终态停在 HA 中枢（小狄+米家云设备在 HA 内联动，语音走 HA Assist）。巴法云等云中继因隐私与延迟不进主线。

### 6.3 暴露白名单（HAMH 桥按标签 `dnake` + 区域过滤）
| HA 实体 | HAMH 映射（官方支持表） | 米家呈现预期 |
|---|---|---|
| light | OnOff/Dimmable/ColorTemp/ExtendedColor Light（按 features） | 大概率识别为灯 |
| switch | OnOffPlugInUnit | 大概率识别为插座/开关 |
| cover | WindowCovering（位置） | 视米家品类支持，Phase 4 实测 |
| climate | Thermostat / Room Air Conditioner | 视支持；无 `heat_cool` 时不应强发 Auto（HAMH 已按 modes 适配） |
| fan | Fan（转速/预设） | 视支持 |
| binary_sensor | Contact / Occupancy / OnOff Sensor（按 device_class） | 门磁/人存类大概率可作触发源，须在米家场景里验证 |
| sensor | 温/湿各为独立设备（HAMH v2.1 起拆分，注意房间里会多出湿度小设备）、PM2.5/CO₂/TVOC 空气质量、照度、 电量 | 以米家支持的读数为准，其余仅 HA 内使用 |
| scene | OnOffPlugInUnit（开=激活，状态恒 off） | 米家侧显示为一个开关型“场景”，命名加后缀区分 |

**安全红线**：门锁/开锁相关实体**不进桥**；桥的过滤用精确标签而非全量 `dnake` 域通配后人工删（默认拒绝、逐个放行）。HAMH Web/API 在新版要求登录配置，启用其鉴权并仅在可信 LAN 使用。

### 6.4 米家腿验收清单
- [ ] HAMH 桥在米家 App 中完成入网（扫码或输码），且 HA 重启/桥重启后免重配自连；
- [ ] 灯、开关在米家可开关（回读状态一致）；场景“开关”可触发真实场景；
- [ ] 窗帘位置、空调模式/温度、新风档位至少各验证 1 台（不支持的类型从白名单移除，不强凑）；
- [ ] 门磁/人存传感器状态在米家可见，且能被米家自动化用作触发条件（若不能，记录为已知限制）；
- [ ] 小爱同学语音控制灯/场景各试 1 次（取决于米家对该设备类型的识别）。

### 6.5 网络前提
HAOS/Supervisor 环境（HAMH 附加组件；纯 Docker 亦可，配置更繁），IPv6 自动开启（Matter mDNS 依赖），手机与 HA、桥同网段；若网关与 HA 需跨 VLAN，`route.cgi` 与 Matter/mDNS 都要放行——建议小狄网关与 HA 置于同一 IoT 网段。

## 7. 测试计划
- 夹具测试：Phase 0 脱敏录制的 `iot.info / speDev.info / speScene.info / readAllDevState / readDev` 与各控制正响应。
- 单元：信封构造与 uuid 注入、`result!=ok` 分支、温湿缩放、窗帘 0~254↔0~100% 边界、climate 模式映射表、场景 nm 映射、未知 ty 回退通用 sensor。
- 集成手测：每平台至少 1 台真机全动作（开关/调温/开合/停/场景激活）+ 拔网关断连恢复 + 改密 Reauth。
- 稳定性：72h 轮询无内存增长、无认证刷屏日志（日志不含口令）。

## 8. 安全与合规
- 仅家庭 LAN/VLAN 内使用明文 HTTP 网关接口；密码经 HA 配置入口保存，不写入仓库、不进日志、不进诊断包（诊断只出设备表与状态）。
- 远程开锁不实现；门锁只读且不进 Matter 桥。
- 协议为官方 App 同源接口的个人自用复刻；不分发社区集成代码。云同步客户端含 APK 硬编码的 OAuth 客户端凭证与 AES 口令（仅用于登录换取令牌，用户账号密码不落盘、不进日志，见 `cloud.py` 与 README 安全节）。
- HAMH 为 Apache-2.0，可放心以附加组件方式使用其官方版本，不魔改分发。

## 附录：相对社区版的变更对照
| 维度 | 社区 ha_dnake_home | 本方案 |
|---|---|---|
| 骨架 | 全局单例 + 同步 requests + 手工分发 | 按条目隔离的 aiohttp client + DataUpdateCoordinator |
| 平台 | light/cover/climate/fan/空气盒sensor | + switch/binary_sensor/扩展sensor/scene（+门锁只读可选） |
| 校验 | 配置流不测连通性 | 建流实测 iot.info，Options/Reauth 齐全 |
| 日志 | 打印 Basic 口令 | 全脱敏 |
| 已知 bug | cover 整轮跳过；温湿 int 截断；fan 绝对导入 | 逐项修复 |
| 场景 | 文档有端点、实现缺失 | speScene + ctrlScene（含展开回退） |
| 米家腿 | 无 | HAMH 桥 + 白名单 + 验收清单（独立验证、失败可降级） |

## 附录 B：Phase 0 实测修正（示例部署，详见 dnake-phase0-discovery.md）

1. **端口**：智能家居 API 在 **8080**（80 为对讲界面 mini_httpd）；配置项加 port，默认 8080。
2. **设备表/状态/场景**：`/smart/speDev.info`、`/smart/speScene.info` 在本固件 404；改走 route 信封 `readDev{fields:"profile"|"state", scope:"all", index:0}`（含分页 `pageNo/totalPage`）与 `readScene{scope:"all"}`。社区版的 `action:"readAllDevState"` 在本固件返回 `errno:103`，不可作为默认（可作兼容探测后自动切换）。
3. **命令方言**：以网关自带 Web UI 为准——灯 `cmd:"On"/"Off"`；空调 `cmd:"AirCondition"` + 字段直填（`airMode/temp/windSpeed/airSwing/airLoop/powerOn`），温度为百分之一度原始值；地暖 `cmd:"AirHeater"`、新风 `cmd:"AirFresh"` 同理。社区版 `oper+param` 方言仅作其他 productId 的候选分支，经控制测试定标后写入类型表。
4. **测试部署设备构成**：25 物理设备/60 端点——灯 256×24、联控面板 260×7、场景面板 1024×4、Modbus 空调 1536×5、三合一面板（地暖 2048 + 空调面板 1537 + 新风面板 1793）×4、新风面板 1792×1、485 透传 770×3、背景音乐 3840×1、安防区（燃气 3329 + 紧急按钮 3335）×2、协调器 768×1。无窗帘/插座/独立传感器在网。场景 4 个（全灯光）+ 1 个禁用定时联动。
5. **命名**：LAN profile/state 不含中文名，默认按 Web UI 规则命名（类型名-设备号-通道号），用户在 HA 内改名。
6. **已定标（灯+空调，2026-12-09）**：灯 `ctrlDev{cmd:"On"/"Off"}` 受理且回读翻转（控制 ~200–270ms、单读 ~75–182ms），小写 `on` 被拒（`errno:103`）。空调（dev35ch3，关机测）：原生字段方言 `{cmd:"AirCondition", temp:2400}` 设温（百分之一度）与 `{windSpeed:3}` 均回读生效；`oper/param` 两种形式均被拒（103）；`airMode` 可写集合为 {3,4,7,8}（UI 通用列表的 2 被拒），单写约 2s 回读稳定、连发须串行。**待定标**：`airMode` {3,4,7,8} 的语义（须开机观察或登录云 `deviceTypeList` 目录，未登录返回 Login expired）；`windSpeed` 含 5 的档位语义。
