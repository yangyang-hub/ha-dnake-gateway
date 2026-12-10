# Phase 0 实测发现（示例部署网关）

> 时间：2026-12-09 起按时间顺序记录（各节标题自带日期）。初始探测（第 1–4 节）为只读
> （GET 与查询类 route 请求，未下发控制命令）；其后的控制测试均在用户在场确认下执行并已复原。
> 原始脱敏转储仅存于本地测试目录（不入库）：iot.info / readAllDevState / readProfile / readScene 等 JSON 与 Web UI 源码。所有口令与 `gwIotSecret` 不进入本文档。

## 1. 网关身份与端口拓扑

| 端口 | 服务 | 说明 |
|---|---|---|
| 80 | mini_httpd 对讲界面 | 标题 Smart Home And Intercom System，系统版本 2.0.0 20230314[907]；`/smart/*.info`、`/route.cgi` 均 404 |
| **8080** | **智能家居网关服务（newgw）** | Vue Web UI + API：`/smart/iot.info`、`/route.cgi?api=...`，Basic Auth（默认口令可用，无口令/错口令 401） |
| 1883 | MQTT | 网关本地 broker（LocalMqttLink 通道） |
| 9900 | Telnet | 固件维护口（未使用） |

- SDK 版本 `Z-GT-S01_V3.0.7_20250806`，Zigbee 协调器 `MG21-D_V3.2.2`（Silicon Labs）。
- 云 MQTT 实例与 APK 内置一致（`iot-06z00ipitit8kgb.mqtt.iothub.aliyuncs.com:1883`）。
- `iot.info` 返回 `devIotName(a_…)`、`gwIotName(g_…)`、`udid`、固件版本、`accountList=[a_…, d_…, a_builder]`。其中 `d_…` 为中央面板类账号。

## 2. 与社区集成的协议差异（本固件实测，重要）

| 项 | 社区 ha_dnake_home | 本网关实测 | 本项目取舍 |
|---|---|---|---|
| API 端口 | 80（默认） | **8080**（80 是对讲界面） | 配置项增加 port，默认 8080 |
| 设备表 | `GET /smart/speDev.info` 返回 `dl[{na,nm,ch,ty}]` | **404 不存在**；设备定义走 `readDev{fields:"profile",scope:"all"}` 返回 `devList[]` 物理设备 + `chList[]` | 用 profile 接口；无中文名（见第 4 节命名） |
| 全量状态 | `action:"readAllDevState"` | **返回 `{"result":"no","errno":103}`**；正确姿势是 `action:"readDev", fields:"state", scope:"all", index:0`（返回 `devList[]` 含 `reports`，带 `pageNo/totalPage` 分页） | 采用网关原生写法；轮询需处理分页 |
| 场景表 | 文档提 `/smart/speScene.info`，实现缺失 | 同样 404；正确姿势是 `action:"readScene", scope:"all"` 返回 `sceneList[]` | 采用 readScene |
| 灯控制 | `cmd:"on"/"off"`（小写） | 网关自带 UI 与场景任务均为 `cmd:"On"/"Off"`（首字母大写） | 以网关方言为准，控制测试验证后定稿 |
| 空调控制 | `cmd:"airCondition", oper:"setTemp/setMode/setFlow"` | 网关 UI 为 `cmd:"AirCondition"` 且 oper 名直填字段：`{airMode, temp, windSpeed, airSwing, airLoop, powerOn}`，温度为百分之一度原始值（如 2100=21.0℃） | 按 productId 分方言；本机两种空调（见第 3 节）均走网关方言验证 |
| 地暖/新风 | `oper+param` 结构 | `cmd:"AirHeater"/"AirFresh"`，字段直填（`powerOn` 为 0/1 整数、`temp`、`windSpeed`） | 同上 |

结论：**社区集成在本网关不能开箱直用**（端口、设备表、全量状态三处对不上）。这进一步确认了自研路线（协议层按网关原生 `readDev/readScene` + 方言可切换设计）的必要性；其类型表与命令词汇仍可参照。

## 3. 实际设备清单（25 个物理设备 / 60 个端点）

类型释义以网关自带 `devType.js` 为准（0x 前缀）。

| devNo | 型号 | bus | 端点（devType） |
|---|---|---|---|
| 1 | HA-GTW-MG21-D（网关自身） | 2 Zigbee | 768 协调器 |
| 3 | CAMCU_LGT_001 | 6 本地 | 256 灯 ×2 |
| 4 | CAMCU_MUSIC_001 | 6 本地 | 3840 背景音乐 |
| 5 | CAMCU_485_001 | 4 RS485 | 770 RS485 透传 |
| 20 | HA-CBIOV2-MG21C | 2 | 1024 场景面板 ×4 |
| 21/23/24/25/27/28/29/30/32 | HA-CBIOV2-MG21C（多路开关面板） | 2 | 256 灯为主（共 22 路），260 联控面板插在其中（21-3、26、31、49） |
| 26/31/49 | HA-CBIOV2-MG21C | 2 | 260 联控面板 ×7 |
| 33 | HA-PAT-MG21A | 2 | 770 RS485 透传 |
| 35 | AIR-CONDITIONER-RS485（Modbus 空调网关） | 4 | 1536 空调 ×5（productId 16640） |
| 36/37/38/39 | 3IN1-LAFFEY-RS485（三合一温控面板） | 4 | 每台：2048 地暖(productId 17157) + 1537 空调面板(productId 17408) + 1793 新风面板(productId 17665) |
| 40 | IAS-ZONE-RS485（安防区） | 4 | 3335 紧急按钮 + 3329 燃气探测器（均 `defenceOnOff=1` 布防中，`alarmTime=0`） |
| 41 | HA-CBIOV2-MG21C | 2 | 1792 新风面板 |

状态量纲实测：空调/地暖 `temp`、`tempIndoor` 为百分之一度（2100→21.0℃）；`windSpeed` 原始值含 5（自动档嫌疑，UI 列表仅 0/1/2，需控制测试定标）；`airMode` UI 定义 0自动/1制热/2制冷/3送风/4干，现网样本全为 3（送风），与 profile 的 `reportsProfiles.airMode[3,4,7,8]` 不一致，须以控制测试回读定标。灯光 256 共 24 路，23 关 1 开。测试部署当前无窗帘/插座计量/独立温湿度/门磁/人体传感器在网（固件类型表支持，属未安装）。

场景（`readScene scope=all`）：sceneNo 1–4 为灯光场景（任务为多路灯 On/Off，含 `transTime` 错峰 6s 步进），sceneNo 1000 为定时联动（已禁用）。场景名不在 LAN 响应内（见第 4 节）。

## 4. 命名问题

LAN 侧 profile/state 响应**不含设备中文名**：网关 Web UI 对未命名设备用「类型名-设备号-通道号」兜底（`devType.js` 类型名 + `devNo-devCh`）。App 显示的名来自云端配置。本项目的默认命名策略：按此规则生成可辨识名（如 `灯光-23-1`、`空调 35-3`），用户可在 HA 内改名；场景名用 `场景 1…4`，后续如接云可回填。**不虚构名称。**

## 5. 待控制测试定标的项（需用户在场确认后执行；结果见第 6/7/12/14 节）

1. 灯：`cmd=On/Off`（网关方言）对 256 型是否受理、回读 `state` 是否翻转（选 1 路当前关的灯开→关）。
2. 空调（dev35ch3，现关机，设温 25.0℃）：网关方言 `{cmd:"AirCondition", temp:2400}` 改温后回读；再试 `airMode` 设 2（制冷）回读原始值定标；风速档位回读。
3. 地暖/新风：取一台面板，如 dev36 ch1/ch3，设定温度/风速后回读（保持关机状态下改参数）。
4. 场景：触发 sceneNo 2（开灯场景）观察多路灯响应（耗时约 30s 级错峰），再触发 sceneNo 1 复原（关灯场景）——顺序与效果对其时段灯光有可见影响，须用户确认时机。
5. 确认后把方言结论写回 `const.py` 的类型表（按 productId 分支），再进 Phase 1 编码。

## 6. 灯光控制测试结果（2026-12-09，已执行，1 路：dev23 ch1，256 型）

| 步骤 | 请求 | 结果 |
|---|---|---|
| 回读初始 | `readDev{devNo:23,devCh:1,devType:256}` | `result:ok`，`reports.state=0`，耗时 ~182ms |
| 开灯（网关方言） | `ctrlDev{cmd:"On"}` | `result:ok`，~270ms |
| 回读 | 同上 | `state=1`（翻转确认） |
| 关灯（网关方言） | `ctrlDev{cmd:"Off"}` | `result:ok`，~194ms；回读 `state=0`（已复原） |
| 开灯（社区小写方言） | `ctrlDev{cmd:"on"}` | **`result:"no", errno:103`**，状态未变（保持 0） |

结论：本固件只受理网关原生方言 `On/Off`（首字母大写）；社区集成的 `on/off` 小写方言在本机不可用。单设备读响应 ~75–182ms，控制响应 ~194–270ms，轮询/控制延迟无问题。灯的方言定标完成；空调/地暖/新风/场景仍待定标（见第 5 节清单）。

## 7. 空调控制测试结果（2026-12-09，dev35 ch3，1536 型 Modbus 空调，全程关机，结束已复原）

初始：`powerOn=0, airMode=3, temp=2500(25.0℃), tempIndoor=2000(20.0℃), windSpeed=1`。

| 测试 | 请求 | 结果 |
|---|---|---|
| 设温（原生字段） | `{cmd:"AirCondition", temp:2400}` | ok，回读 temp=2400 ✓；恢复 2500 后回读终值 2500 ✓（百分之一度量纲确认） |
| 风速（原生字段） | `{cmd:"AirCondition", windSpeed:3}` | ok，回读 3 ✓，恢复 1 ✓ |
| 模式 2（Web UI 列表值） | `{cmd:"AirCondition", airMode:2}` | **`result:"no", errno:103`**，未生效 |
| 模式 4/7/8（逐个，关机下） | `airMode:4` / `7` / `8` | 均 ok，回读稳定在设定值；`{3,4,7,8}` 为该 productId 可写集合（与 profile `reportsProfiles.airMode` 一致） |
| 社区方言 | `{cmd:"airCondition", oper:"setTemp", param:23}` | `errno:103` 拒绝 |
| 原生 cmd + oper 形式 | `{cmd:"AirCondition", oper:"setTemp", param:2300}` | `errno:103` 拒绝 |

写入时序：单条写入约 2 秒内回读稳定；快速连发会因网关队列延迟出现回读滞后（曾出现设定值被后一条覆盖的假象）。客户端须串行化写操作并以回读（最终一致）为准，轮询间隔 5–10s 足以覆盖。

**未定标**：`airMode` 原始值 {3,4,7,8} 对应 制冷/制热/送风/除湿 的语义（Web UI 通用列表 0自动/1热/2冷/3送风/4干 与该 productId 的值域不符，2 被拒即证明不可直接套用）；云端 `deviceTypeList` 目录需登录令牌（未登录返回 Login expired），关机改参数无法定标语义。须在用户在场时开机实测（选未占用房间，逐模式开机观察回读/体感）或登录云拉目录后定标。实现上先按原始值透传枚举、UI 标签待定标后命名。

## 8. 对实现方案的修正摘要（已同步至 dnake-ha-implementation-plan.md 附录）

- 端口可配，默认 8080；bridge/HA 主机与网关同网段直连。
- 设备表/状态/场景一律走 route 信封的 `readDev(profile/state)` 与 `readScene`，分页处理；弃 `/smart/speDev.info` 与 `readAllDevState` 动作名（保留对后者的兼容探测：若回 `errno:103` 自动切原生写法——实际上本机直接用原生）。
- 命令方言按网关 UI 口径（cmd 首字母大写系 + oper 字段直填 + centi 量纲），社区版 oper/param 方言仅作另一 productId 分支的候选，不作默认。
- 实体命名采用类型+编号兜底，用户改名；场景名同理。

## 9. Phase 1 实施状态（2026-12-09）

自研集成已落盘 `custom_components/dnake/`（domain `dnake`）：`gateway.py` 协议层（原生 `readDev/readScene` 分页、字段直填控制、全路由串行化）、`coordinator.py`、`config_flow.py`（建流实测 + Reauth + Options）、平台 light/cover/climate/fan/switch/sensor（本节时点 Phase 2 的 binary_sensor/scene 未包含，后续见第 10/13/14 节补齐）。

验证结果：
- 语法检查通过；协议层单元测试 6 例通过（`tests/test_gateway.py`，含分页、大小写方言、errno 拒绝、401）。
- 真机冒烟（真实会话直连本网关）：`iot.info` 正常，配置端点 59、状态端点 60（状态多 1 个 770 透传通道，实体以配置为准）、场景 [1,2,3,4,1000]；经客户端 `turn_on/turn_off` 对 dev23-1 的开/关闭环回读正常并已复原关。
- 预计在 HA 生成实体：灯 24、空调 9、地暖 4、新风 5（通道计量），共 42；面板按键/协调器/透传/场景选择器与未定标类型在 Phase 2 处理。
- 未验证：HA 运行时实际加载（本机无 HA 环境，需在你的 HA 实例上复制安装后确认）；`airMode` 语义与 `windSpeed=5` 档位语义待开机定标。

## 10. HA 实际加载验证（2026-12-10，本机 Docker）

- 环境：Docker，`homeassistant/home-assistant:2026.12.1`，host 网络（网关与 HA 同网段直连，用户部署路径因人而异）。
- 安装方式：`custom_components/dnake/` 复制入配置目录；配置条目以备份原存储后写入条目（等价 UI 添加：host=<gateway-ip>、port=8080、scan_interval=10，unique_id 为网关 gwIotName）。
- 结果：重启后无 dnake 报错，生成实体 **42**（light 24、climate 13、fan 5），设备登记 17（网关 1 + 物理设备 16，子设备经 `via_device_id` 挂靠网关）。
- 2026.12 弃用接口已修复：climate 改 `native_*` 属性、传感器密度单位、设备挂靠改 `via_device_id`；复验后仅剩通用的“自定义集成未测试”提醒。
- 小米中枢 <hub-ip>:8086 经只读探测为“米家自动化极客版”控制台静态前端（miot-spec 模板/自动化编辑系），前端包内未见 Matter 入网/配对逻辑；与 HA 集成无关。HAMH 桥后续实测已结案（见第 15 节）。

## 11. 云端中文名同步（2026-12-10 已实现并激活）

- 背景确认：LAN 侧无设备中文名（profile/`smart_virdev.conf`/`fields` 各视图均无，详见第 4 节排查结论与本轮复核）；中文名只存在于小狄云账号的 `listDevice`（DeviceBean.devName，含 `gatewayDeviceInfo{devNo,devCh}` 可与 LAN 端点精确对位）。
- 实现：新增 `cloud.py`——OAuth `password_app` 登录（STANDARD 变体 client_id=`smarthome_android`）+ `{"cipher":AES/ECB/Base64}` 请求体（口令取自 APK AES_KEY）+ `listUserHouse`/`listDevice`，按 gatewayDeviceInfo → extraJson(devNo/devCh) → ieeeAddr+devUid尾号 三级策略映射名字；配置流与选项流新增可选云账号字段，凭据变化自动重载条目，失败只降级编号名并写诊断状态（不记口令/令牌）。
- 验证：云单测 6 例通过（登录表单、AES 往返、三种映射策略、拒绝分支）；以假账号打真实云登录返回 `code=21325 用户名或密码错误`，证明客户端凭证与端点正确。
- 上线验收（2026-12-10）：用户在 HA 选项页填入云凭据后，协调器同步映射 57 个中文名（云设备 58 个，1 个协调器通道未映射），实体名已全部更新为云端中文名（灯光/空调类示例名同步成功；测试端点 dev30-3 的云名为“过道灯”）。期间修复两个真实 bug：选项流 `self._config_entry` 在 HA 2026.12 改名导致 500；云凭据变更监听与已更新 options 自比导致不重载（改为与启动快照对比）。

## 12. 开关状态“弹回”问题与回读确认修法（2026-12-10）

- 现象：HA 内关灯（实物已熄灭）后，界面先显示关闭、随即弹回“开”，约 4–5 秒后才自行变回关。
- 根因：网关 `reports` 是子设备上报后才更新的缓存，控制返回时缓存仍是旧值；灯实体控制后立即全量刷新，会读到旧值并以此定版。再叠加轮询间隔（10s）与协调器 debouncer cooldown（HA 默认 10s）的量化延迟，纠正被推迟数秒。命令方言与轮询本身无误（实物响应正常、网关回读随后即为新值、日志无刷新失败）。
- 修法：灯/开关下发 On/Off 后，用 `GatewayClient.wait_for_state` 每 1s 单点回读等待缓存翻转（超时 15s），确认后合并单点状态直接推送界面；超时才走全量刷新兜底。已在真机验证不再弹回，单测覆盖翻转等待与超时返回。

## 13. Phase 2 进展：安防区二值传感器与空调模式定标复核（2026-12-10）

- 二值传感器（只读）：盘点确认当前装机未被支持的端点只有 IAS-ZONE-RS485 的两路——0x0D07 紧急按钮、0x0D01 燃气探测器，reports 为 `{alive, alarmTime, defenceTime, defenceOnOff}`。网关 Web UI（DEF.js）以 `defenceOnOff` 为“状态”（布防开关，cmd DefenceOn/Off），但布防中不等于报警中；本集成取 `alarmTime != 0` 为报警信号，`defenceOnOff/defenceTime/alarmTime/alive` 作属性展示，且**不提供布防/撤防控制**。`alarmTime` 语义未经触发实验定标（不做燃气/紧急按钮的真实触发测试），若报警后不自动归零，需在实体属性中观察后调整判定（时间戳窗口等）。
- 通用二值类型（装机后自动生效）：0x0C04 人体存在、0x0D02 人体红外、0x0D03 门磁、0x0D04 红外幕帘、0x0D05 水浸、0x0D06 烟感；无 alarmTime 时回退 state/powerOn 判定。
- 空调 `airMode` 定标复核：登录云端后核查两条路径均无枚举语义——`deviceTypeList`（GET）只是添加设备菜单树，`listDevice` 的 AC 设备 reports/configs 只有字段名。`{3,4,7,8}` 语义仍须开机实测，保持 `mode_<raw>` 透传。
- 场景：本节时点 `ctrlScene` 仍未实测（触发含多路灯具错峰动作），须用户在场选当时段验证路由受理后再建 scene 平台（已于第 14 节完成实测与平台）。

## 14. 场景触发实测与 scene 平台（2026-12-10）

- 任务结构（`readScene` 的 `linkage[]`）：scene1 全关 22 路（transTime 0–126s 步进 6s）、scene2 开 6 路（≤30s）、scene3 开 5 路（≤24s）、scene4 开 6 路（≤30s）、scene1000 禁用定时联动（单任务 AirCondition，enable=0）。
- 实测（用户在场，选最短的 scene3）：快照全关状态下 `ctrlScene{sceneNo:3}` 经 route.cgi **0.1s 即返回 ok**（网关侧异步执行链接任务，无需 Web UI 信封的 httptimeout 字段）；约 3s 后轮询回读 5 路目标灯全部翻转为开，用户现场确认 5 路灯**同时亮起**——即链接任务的 `transTime` 错峰在本路径不生效，网关近乎即时执行全部任务。随后按快照逐路复原关，最终与快照一致、无其他灯变化。HA 场景实体激活路径同步验证通过。
- 场景平台：按 `readScene` 清单建实体（排除 enable=0 的 1000），命名「场景 <sceneNo>」（LAN 无场景名）。HA 2026.12 场景基类为 `BaseScene`，服务调用 `_async_activate`，激活成功后 `_async_record_activation()` 记录时间戳。

## 15. HAMH → 米家（大陆区）实测结论：走不通（2026-12-10 结案）

- 部署：本机 HA 为 Docker Standalone（无 Supervisor），用 HAMH 官方 Docker 镜像以 host 网络运行（数据目录留存本机，容器已停用保留）。桥（仅暴露 1 路灯）启动正常：mDNS 可配对广播、5540/UDP 监听均确认无误，HAMH 侧无故障。
- 失败点在控制器侧，实测事实：① Matter 首次配网必须手机与桥同局域网，**不能远程添加**；② 米家 App 通用扫码提示“无法识别二维码”（不解析 Matter 配对码）；③ **中国大陆区米家 App「添加设备」页没有 Matter 入口**（与公开渠道信息一致：该能力在国际版 App/非国区服务器才完整），故大陆区米家无法作 Matter 控制器配对第三方桥。内置中枢的路由器网关（蓝牙 Mesh 中枢）也未改变该结论，Wi-Fi 桥配对本就不需要 Thread 边界路由器，门槛在 App 区域策略。
- 结论：`DNake → HA → HAMH → 大陆区米家` 路线在当前区域策略下不可行，结案。HAMH 官方支持的控制器为 Apple Home / Google Home / Alexa / SmartThings / Aqara Home；若日后引入这些生态中的控制器，同一局域网下按 HAMH 桥配对流程即可（容器保留配置可直接重启复用）。

## 16. 官方 Xiaomi Home 集成 + 中枢虚拟事件语音链路（2026-12-10 已验证）

- 方向：用小米官方 `Xiaomi Home` 集成把米家设备（子设备与中枢网关）导入 HA。中枢网关（内置中枢的路由器机型同理）在 HA 里有「虚拟事件发生」事件实体与「产生虚拟事件」通知实体。
- 链路：小爱语音（经米家手动控制的语音训练）或米家手动控制点击 → 中枢产生命名虚拟事件 → 官方集成经中枢本地通道把事件推到 HA，事件实体的属性 `事件名称` 即事件名字符串（状态值为触发时间戳，故同名事件重复触发也产生状态变化、不哑火）→ HA 自动化按事件名分发执行本集成实体的动作。
- 自动化触发写法：`platform: state` 监听事件实体 + 模板条件 `state_attr(实体, '事件名称') == '<事件名>'`；实测 HA 内侧事件到达至动作落地约 0.3s，米家侧点击/语音到事件到 HA 为秒级。反向复位可选用该通知实体发送任意事件名（本链路不需要复位也能重复触发）。
- 一例负载故障定性：某一路灯经语音链路与网关直连均出现“实物短亮后自灭/不亮、但 HA 与网关缓存显示开”（同面板其他路灯正常）。开关模块回报的是继电器状态、无法感知负载真亮灭，判定为该路灯具/通道硬件问题，与语音链路和本集成无关，软件不可修复，须查灯具与接线。

## 17. 云端房间（Zone）同步与区域创建（2026-12-10 已实现并验证）

- APK 类字段复核（`com.dnake.bean.db`）：小狄层级为 房屋（HouseBean）→ Floor（`floorUid/floorName`）→ Zone（`zoneUid/zoneName/floorUid`），`DeviceBean` 以 `zoneUid` 归属房间；无单独的 listZone/listFloor 端点，房间清单在 `smarthome/app/house/v1/houseInfo{houseId}` 的响应（HouseInfo：`floorList[].zoneList` + 顶层 `zoneList`）中，本集成两处都收。
- 实现：`cloud.py` 新增 `build_zone_index/build_device_rooms/find_area_name` 与 `fetch_names_and_rooms`（houseInfo 拉取失败只降级为空房间映射，不影响中文名）；协调器同步 `cloud_rooms` 后，在平台实体登记完成时按房间建区域（`AreaRegistry.async_get_or_create`，已有同名或以「 房间名」结尾的带前缀区域复用）并给实体写 `area_id`（云端房间为准；无房间的实体如场景保持原区域）。诊断新增 `cloud_rooms_synced/cloud_areas_updated` 计数（不带房间名）。
- 本机验收（2026-12-10）：云端同步设备名 57、房间 57，实体按小狄 Zone 落位到对应区域（此前手工区域中归属与小狄不一致的实体被云端划分纠正）；重启后日志干净，实体数不变。

## 18. 空调关机参数复验（2026-12-10，dev35-ch3，用户在场选定仅关机参数）

- 只读盘点补充：1537 空调面板（productId 17408）`airMode` 可写 `[3,4,7]`（无 8，与 1536 不同）、`windSpeed [1,2,3,5]`；新风 1793 报告多出 `ptcHeat/freshMode/freshLoop` 三字段（profile 未列可写、集成未使用），地暖 2048 设温范围 16–35℃；dev35-ch1 的 `reportsProfiles` 为空。
- 关机复验（初始 `powerOn=0, airMode=3, temp=2500, windSpeed=1, airSwing=0, airLoop=0`，全程保持关机）：`temp 2400`、`windSpeed 2/5`、`airMode 4/7/8` 均受理且回读一致；`windSpeed 0`、`airMode 2`、`temp 3100`（超 profile 上限 3000）均被网关拒绝（errno 103，不钳制），状态不变——网关按 profile 校验写入。
- 新结论：`airSwing=1`、`airLoop=1` 同样被拒——二字段不在该 productId 的 profile 可写列表内（只读报告）。Web UI 通用列表（模式热1/冷2、风速 0/1/2、风向 0–3）与本机型 profile 不符、不可套用。现有集成未暴露摆风/循环，无代码影响。
- 复原：逐项写回初始值后终读与初始快照完全一致（含室温未漂移）。
- 顺修：空调面板/Modbus 端点 profile 为空时的风速档位回退由 `[1,2,3]` 改为实测 `[1,2,3,5]`（climate.py）。
- 仍未验：开机后 `airMode {3,4,7,8}` 语义与 `windSpeed=5` 语义、1537/2048/1792/1793 三类方言写入受理（须另选设备与时机）。

## 19. 三合一面板关机参数验证（2026-12-10，dev36，用户在场选定）

- 地暖 2048（ch1）：`temp` 基准+100、上限 3500、下限 1600 均受理回读一致；1500/3600 越界与 profile 外 `windSpeed` 字段均被拒（errno 103）；复原 1900 OK。
- 空调面板 1537（ch2）：`temp+100`、`windSpeed=5`、`airMode 4/7` 受理；`airMode=8` 被拒（确认可写集仅 `[3,4,7]`）、`airSwing=1` 与 `temp=3100` 被拒，与 1536 同口径。
- 新风 1793（ch3）：`windSpeed 1/2` 受理，`5/0` 被拒；`freshMode=1`、`freshLoop=1`、`ptcHeat=1` 均被拒——三字段对该机型只读，集成仅用 `powerOn/windSpeed` 的取舍正确。
- 异常与处置：ch2 快速连写复原时出现瞬态坏值（`temp=25000`）且 `airMode` 写回 3 后被回读顶回 7；改慢速单写后连续 3 次回读稳定在 3，复原完成（其余字段终值与初始一致，全程关机）。教训：485 面板通道写入须留稳定间隔，单次回读命中不等终值；人类在 HA 中的操作间隔远大于测试连发，实际风险低。
- 仍未验：1792（dev41-ch1）写入、开机模式语义与风速 5 语义、`powerOn=1` 开机回读时序。

## 20. 新风 1792 与开机类验证（2026-12-10，用户确认全测）

- 1792（dev41-ch1）关机扫描：`windSpeed` 0/1/2/3/4/5/6 全部受理回读，profile 的 `[1,2,3]` 不是可写集（与 1793 网关强校验不同，该型号 productId 为空、疑似面板直通）；`powerOn=0` 幂等写 OK；复原风速 3。
- 1792 开机（约 100s，逐档 20s）：风速 1/2/3/5 时 `powerOn=1` 保持、回读跟随；写 `windSpeed=0` 后 `powerOn` 翻 0——0 在该机为停机档。风速 5 与 3 的实际风量差异待现场体感确认（回读只是缓存跟随）。
- 1793 开机（dev36-ch3，逐档 15s）：开机保持；风速 2 回读滞后（15s 后仍显示 1）；首个关机写回读仍为 `powerOn=1`，慢速重试后连续回读确认关机。与第 19 节 AC 面板异常同源：485 三合一面板通道须多读确认/重试，单次发送成功不等终值。
- 地暖开机（dev36-ch1，设温 2400 运行 90s）：`powerOn=1` 与设温稳定，`tempIndoor` 保持 19.0℃（地暖升温慢，短时无变化），关机复原 OK，地面体感待现场反馈。
- 空调模式定标第一测（dev35-ch3，1536）：`airMode=3`、设温 1600、风速 2 开机 90s，`tempIndoor` 由 21.0℃ 降至 20.0℃ 后稳定，`errorCode=0`，关机复原 OK；出风冷/热/风感待现场反馈后定性，4/7/8 尚未测。
- 集成侧候选改进：climate/fan/heater 的 `_async_ctrl` 目前是单写后全量刷新（灯已有 `wait_for_state`）；面板通道的关机/模式翻转滞后可重现，建议后续比照灯的回读确认机制处理。
