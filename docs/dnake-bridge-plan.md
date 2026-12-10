# 小狄管家（网关 + 传感器 / 场景）→ Home Assistant 个人桥接实现方案

> 状态：方案设计（待抓包验证）。字面意义的“装进米家 App”不可行，本方案以
> Home Assistant 为中枢汇聚小狄设备，米家设备同样接入 HA，在 HA 内做跨生态联动。
> 所有结论来自 APK 静态分析，动态行为以抓包为准。

## 1. 基线证据

- APK：`com.dnake.cloud.ihome`，`2.0.10.260610 (1020)`，minSdk 24 / targetSdk 34
- SHA256：`1e690d9c613c6e13318f27e64c9b022c1f80dc0dea4d66778cea7a537c5c39b6`
- 规模：2968 个包内文件，仅 `arm64-v8a`（59 个 `.so`），4 个 dex，14845 个类，非 Flutter
- 通信三件套：自有云 `https://home.dnake.com`（接口基址 `/tums/v1|v2`）＋ 阿里云 IoT
  MQTT（`iot-06z00ipitit8kgb.mqtt.iothub.aliyuncs.com`，标准协议）＋ 小米推送（仅手机通知）
- REA 证据仅存本地（包清单 / manifest＋字符串 / JADX 包分析，不入库）
- 分析环境：Temurin JDK 21（`~/.local/share/java`）、JADX MCP 0.7.1、
  apktool 2.7.0，均已就绪

## 2. 目标与非目标

**目标**

1. 网关下子设备（传感器、开关类）的状态进 HA：`sensor` / `binary_sensor` / `switch`。
2. 云端场景可触发：映射为 HA `scene` / `script`（`SceneTask{sceneNo, delayTime}`＋
   `SceneDeviceBean{configJson}` 结构简单）。
3. 云端联动（`addLinkage` 系）平移到 HA automation（可选二期）。
4. 米家设备通过 HA 侧集成接入，跨生态联动在 HA 内完成。

**非目标**

- 米家 App 内直接呈现小狄设备（平台不开放，做不到）。
- 可视对讲音视频、门锁远程开锁写入（高风险，默认只读；开锁仅预留设计位）。
- 网关局域网直连（`GwGatewayInfo.ip` 字段存在但无开放本地接口的证据，按纯云方案设计）。

## 3. 总体架构

```text
小狄传感器/子设备 ──(Zigbee/BLE/私有)── 狄耐克网关 ──┬── 阿里云 IoT MQTT ──┐
                                                     │                      │
                                              自有云 home.dnake.com         │
                                              (TUMS HTTP API)               │
                                                     │                      │
                                              ┌──────┴──────────────────────┴──┐
                                              │  桥接服务 (7×24 主机/Docker)  │
                                              │  - 云账号登录/刷新 token      │
                                              │  - MQTT 订阅状态 / HTTP 轮询  │
                                              │  - 场景触发 API 重放          │
                                              └──────────────┬───────────────┘
                                                             │ HA 集成
                                              ┌──────────────┴───────────────┐
                                              │ Home Assistant             │
                                              │ 小狄实体 ＋ 米家设备实体    │
                                              │ automation 跨生态联动      │
                                              └────────────────────────────┘
```

## 4. 分阶段实施

### Phase 0 — 环境准备（0.5 天）

- 7×24 主机：群晖 / 树莓派 / 旧电脑，装好 Docker ＋ Home Assistant。
- 抓包机：备用安卓机（或主力机）＋ mitmproxy，安装 CA 证书。
- 独立账号准备：建议用小狄 App 内“家庭成员邀请”建一个**专用桥接账号**，
  只授权需要的房屋/设备，避免主力账号 token 外泄。
- 验收：mitmproxy 能看到明文 API 流量（若遇到证书锁定，转备选：Hook/旧版本 App/模拟器）。

### Phase 1 — 接口清单与认证（0.5–1 天）

- 抓包复刻：`login` → `refreshToken/checkToken` → `getHouseList` →
  `getRealDeviceList/getDeviceList` → `findUserGateway`。
- 静态对照（`com.dnake.same.repository.api.ApiService`，132 方法，已全量导出）：
  - 账号：`login/logout/refreshToken/register/sendLoginCode/checkToken`
  - 房屋：`getHouseList/getHouse/syncHouseData/addHouseUser/transferHouseUser`
  - 设备：`getDeviceList/getRealDeviceList/updateDevice/updateRealDevice`
  - 网关：`findUserGateway/bindGateway/unbindGateway/checkGatewayBind/getGatewayConfig`
  - 场景联动：`getSceneList/addScene/deleteScene`、`getLinkageList/addLinkage/deleteLinkage`
  - 传感器历史：`getHumanSensorHistory/getFallRadarHistory/getHeartRadarHistory/getAvgHistoryList`
  - 告警：`getAlarmRecord/alarmUnreadCount`（可做 HA 事件）
- 输出：`api-map.md`（方法→URL→参数→脱敏示例），全部打码 token 后保存。
- 验收：脱离手机，用脚本独立完成登录＋拉取设备列表。

### Phase 2 — 状态通道选型（1–2 天）

- 路线 A（优先）：MQTT 直连。App 含 `GetDeviceTriadRequestHAndler`，
  登录后向云申请设备三元组，直连阿里云实例订阅状态。标准协议，最实时。
- 路线 B（保底）：HTTP 轮询 `getRealDeviceList`＋历史接口（30–60s 间隔，
  注意服务端限流）。
- 验收：拔插/触发一个传感器，5s（MQTT）或 1 轮询周期内 HA 状态翻转。

### Phase 3 — 控制与场景（2–3 天）

- 开关类设备：抓包找到单设备控制接口（`updateDevice/updateRealDevice` 或子设备专有接口），
  逐一验证开/关/读回。
- 场景：找场景执行入口（列表接口已有 `getSceneList`，执行入口抓包确认），
  映射为 HA `script`（带参数）或 `scene`。
- 原则：先只读＋场景触发；门锁**不开远程写入**，最多暴露状态与开锁记录
 （`getUnlockRecord/getLockCatEyeRecord`）。
- 验收：HA 内可稳定触发 3 个真实场景，连续 72h 无 token 失效。

### Phase 4 — HA 自定义集成（1 周兼职）

- 实现 `custom_components/dnake/`：`config_flow`（账号＋房屋选择）、
  `sensor/binary_sensor/switch/scene` 平台、token 自动刷新、MQTT 重连、
  失败退避与日志脱敏。
- 配置与密钥全部走 HA credential 存储，不落明文。
- 验收：重启 HA/断网重连自愈；README 写清 entity 命名与限制。

### Phase 5 — 米家侧汇聚与联动（2–3 天）

- 米家设备经 HA 现有集成接入（官方/社区 Xiaomi 集成均可，按当时可用版本选）。
- 在 HA 内写 automation（如：小狄门磁打开 → 米家灯/插座动作；小狄场景 → 米家设备）。
- 验收：3 条端到端联动可演示，延迟达标。

## 5. HA 实体映射（初版）

| 小狄侧 | HA 实体 | 通道 |
|---|---|---|
| 门磁/人体/存在雷达 | `binary_sensor` | MQTT/轮询 |
| 温湿度等数值 | `sensor` | 轮询历史接口 |
| 开关/插座/窗帘电机 | `switch`/`cover`（按实际能力定） | 控制接口重放 |
| 云端场景 | `script` | 执行入口重放 |
| 门锁状态/开锁记录 | `sensor`（只读）＋事件 | 记录接口 |
| 告警未读数 | `sensor` | `alarmUnreadCount` |

## 6. 风险与对策

| 风险 | 对策 |
|---|---|
| 证书锁定导致抓包失败 | 换旧版 App / 虚拟机 + Frida；静态 Retrofit 注解兜底 |
| 请求签名/加密 | 先静态找签名函数（`CheckTokenCallback` 周边），再动态跟 |
| App 升级接口变更 | 桥接层做版本探测＋失败告警；README 标注适配版本 2.0.10 |
| 账号/封号风险 | 专用低权限成员账号；只读优先；官方出集成功能即迁移 |
| 7×24 主机中断 | Docker 自启＋HA Watchdog＋断线告警 |

## 7. 里程碑与工作量

- M1（第 1 周）：M1＝独立脚本登录＋设备列表（Go/No-Go 门）。
- M2（第 2–3 周）：状态实时进 HA。
- M3（第 4 周）：场景可触发＋3 条米家联动演示。
- 总计：兼职约 3–4 周；M1 失败则止损（改走涂鸦/萤石等官方集成覆盖部分设备）。

## 8. 附录

- 工具链：`npx -y rea-agents@6.5.0 {inspect-android-package,decode-android-resources,search-android-classes,inspect-android-class,inspect-android-method}`
- 必需环境：`JAVA_HOME`（Temurin 21）、`REA_JADX_MCP_JAR`（0.7.1 已校验）、
  `REA_APKTOOL_COMMAND`（2.7.0）——均已持久化进 opencode MCP 配置。
- 隐私红线：抓包/token/udid/`gwIotName` 等只存本地，文档与日志一律脱敏；
  不索取、不传输真实账号密码。
