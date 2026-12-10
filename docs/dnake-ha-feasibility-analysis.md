# 小狄管家 App 逆向集成 Home Assistant 可行性深度分析

> **状态：实施前的历史分析（2026-12-09 静态分析）。** 路线 A（LAN 网关 HTTP）已按
> `dnake-phase0-discovery.md` 实测落地，文中第 7/8 节的实施建议、接口/方言假设已被
> Phase 0 实测与 `dnake-ha-implementation-plan.md` 附录 B 取代，勿直接按其执行；
> 本文件保留作 APK 静态证据与云协议还原的依据（如 OAuth/AES、TLS、ApiService 清单）。

> 样本：小狄管家 `com.dnake.cloud.ihome` v2.0.10.260610（versionCode 1020）
> SHA256：`1e690d9c613c6e13318f27e64c9b022c1f80dc0dea4d66778cea7a537c5c39b6`（与同目录旧方案记录一致）
> 方法：APK 静态分析（apktool 2.7.0 解包 smali + dex 字符串/Retrofit 注解全量导出）。
> 注：本环境 REA MCP 缺少 `REA_JADX_MCP_JAR` 环境注入，本次直接使用其同款引擎（apktool/JADX 位于 `~/.local/share/rea/`）完成，证据文件仅存本地（含 ApiService 全量接口表，不入库）。以下结论均为静态证据，未经真机/真账号动态验证的部分单独标注「未知」。

## 结论速览

**可以集成，且不需要从零逆向云协议。** 存在三条路线，风险/工作量递减：

| 路线 | 通道 | 状态 | 工作量 |
|---|---|---|---|
| A. 局域网网关 HTTP（推荐先试） | 网关 `POST /route.cgi?api=request`，Basic Auth | 已有社区 HA 集成在用（YangLang116/ha_dnake_home，31★，2026-06 仍有推送），覆盖 6 类设备 | 0.5 天验证；扩展传感器/场景约 3–7 天 |
| B. 云端 HTTPS API + 阿里云 MQTT | `home.dnake.com` OAuth+AES 请求体、设备三元组 MQTT | 协议已静态还原，未经动态验证 | 3–5 天起，有账号风控与固件差异风险 |
| C. 局域网直连网关 MQTT/UDP | 网关本地 MQTT 1883（无鉴权）、UDP 组播 5402 | App 内部通道，协议同 B | 1–2 天（需先拿到网关 IP 与本地 broker 行为验证） |

关键判断：设备控制与场景触发**从来不是 HTTP 接口**，而是一套传输无关的 JSON 指令协议
（`ctrlDev` / `ctrlScene`），同一份报文可走云 MQTT、局域网 MQTT/UDP/TCP、或网关 HTTP `route.cgi`。
早期桥接方案（已删除，见 git 历史）第 3 节「HTTP 轮询 `updateDevice` 做控制、场景执行入口抓包确认」的假设不成立（详见第 9 节纠正清单）。

## 1. 样本基线

- 113 MB，2967 个包内文件，4 个 dex（classes~classes4），仅 `arm64-v8a` 的 59 个 `.so`（含海康/萤石播放 SDK、百度语音、Bugly 等）。
- minSdk 24 / targetSdk 34；248 个 Activity。非 Flutter（Java/Kotlin + Retrofit/OkHttp3 + RxJava + fastjson + GreenDAO）。
- 应用配置 `assets/config/config.json` 内含三套马甲（dnake / xunfei / honeyLife），小狄对应：
  - 云基址 `https://home.dnake.com`
  - 阿里云 IoT 实例 `iot-06z00ipitit8kgb.mqtt.iothub.aliyuncs.com`，两个产品 Key（网关 `gv0rR…`、App 虚拟设备 `gv0r9…`，完整值见 config.json）
  - 推送极光 + 小米推送（仅手机通知，与控制无关）

## 2. 通信架构（三层）

```text
子设备（Zigbee/BLE/485/红外等）
   │
狄耐克网关 ─┬─ 局域网 HTTP  route.cgi / smart/*.info ── HA 集成（路线 A，已有人实现）
            ├─ 局域网 MQTT(网关IP:1883) / UDP 组播 238.9.9.1:5402 / TCP 5600 ── App 同网段直连（路线 C）
            └─ 阿里云 IoT MQTT（App 以虚拟设备身份接入）── App 异地控制（路线 B）
云端 home.dnake.com ── 账号 OAuth、房屋/设备/场景配置、告警与历史、IoT 三元组下发（登录后，无实时控制接口）
```

## 3. 云端 HTTPS API（home.dnake.com）—— 静态还原

接口定义类 `com.dnake.same.repository.api.ApiService`，共 **132 个方法**（127 POST + 3 GET + 2 个 `@Url` 动态地址），另有 Third/TpLink/YS/DDing/Ir 等子接口类。

### 3.1 认证：OAuth2 表单 + 硬编码客户端凭证
- 登录 `POST smarthome/oauth/token`（`@FormUrlEncoded`），参数：`grant_type=password_app`、`username`、`password`、`client_id=smarthome_android`、`client_secret=<硬编码于 HttpConfig.getClientParamInfo>`（已脱敏，完整值在 APK 内可提取）。
- 刷新同端点 `grant_type=refresh_token`；校验 `POST smarthome/oauth/check_token`（`token` 字段）。
- 响应 `AccountBean{access_token, refresh_token, token_type, scope}`；后续请求头 `Authorization: {token_type} {access_token}`，另带 `appOrigin: dnake`、`Accept-Language`，无 Bearer 字面量硬编码（取服务端 token_type）。

### 3.2 请求体加密：`{"cipher": "..."}`
- 几乎全部业务 POST 统一构造：`BaseModel.createBody(obj)` → fastjson 序列化 → `AesUtils.encrypt(key, json)` → `{"cipher":"<base64>"}`。
- 算法：**AES/ECB/PKCS5Padding**，key 为 32 字符十六进制串的 UTF-8 字节（AES-256，硬编码于 `HttpRepository.createBody`，已脱敏）；Base64 无换行。
- 响应走普通 Gson 转换器（`BaseResponse{code,msg,data}`），**响应不加密**，且 dnake 代码内无 `AesUtils.decrypt` 调用。
- 含义：桥接端复刻加密极容易（Python `cryptography` 三行）；但仅靠 endpoint 清单猜不出此格式——这是旧方案漏掉的最大坑。

### 3.3 TLS：信任所有证书
- `network/HttpHelper.create()` 使用 `SslUtils.getSslSocketFactory()`（无证书参数）→ `prepareTrustManager(空)` 返回 null → 回退 `UnSafeTrustManager`（空 `checkServerTrusted`）；dnake 自研代码中无 `CertificatePinner`、无自定义 HostnameVerifier。
- 含义：**mitmproxy 用普通 CA 即可抓明文**（主机名校验仍走 OkHttp 默认，代理证书需含 `home.dnake.com`），无需 Frida/Root 破 pinning。注意萤石/阿里云 SDK 各自 TLS 栈，不在此列。

### 3.4 接口分组（与 HA 的相关性）
| 分组 | 关键端点 | HA 用途 |
|---|---|---|
| 房屋/成员 | `listUserHouse`、`houseInfo`、`addRelation`（邀请成员） | houseId；`houseInfo` 现用于拉取房间划分（Floor/Zone，见 phase0 第 17 节） |
| 设备配置 | `listDevice`/`listRealDevice`、`modifyDevice`/`batchModifyDevice`、子设备增删 | 设备清单（逻辑设备 DeviceBean 与真实拓扑 RealDeviceBean 两层） |
| 网关 | `findUserGateway`、`bindGateway`、`gatewayBoundInfo` | 网关清单与三元组 |
| 设备登录 | `deviceLogin{houseId, sn}` → `IotConfigBean` | 下发 App 与网关双三元组（见第 4 节） |
| 场景/联动 | `scene/v1/list|addScene|deleteScene`、`linkage/v1/*` | 仅配置 CRUD，**无执行端点** |
| 状态历史/告警 | `deviceStatus/v1/getHumanSensorHistory`、`getAvgHistoryList`、`getUnlockHistory`、`alarm/v1/listAlarmRecord|countUnread` | 人体/雷达历史、开锁记录、告警（可做只读实体/事件） |

`/tums/open/developerService/v1/*` 两个端点属于 **TP-Link 商用云**（`api-smbcloud.tp-link.com.cn`，见 `TpLinkApiService`），与狄耐克云无关——旧方案把基址写为 `/tums/v1|v2` 是误判。

## 4. IoT 指令协议（控制与状态的真正通道）

### 4.1 报文信封与动作
所有控制/查询经 `IotHelper.send → IotManager.execute`，信封由 `IotHelper.getCommand()` 构造：

```json
{"data": {"action":"ctrlDev","devNo":32,"devCh":1,"cmd":"on","uuid":"<随机>"},
 "fromDev":"a_<App虚拟设备名>", "toDev":"g_<网关名>"}
```

- `ctrlDev(devNo:int, devCh:int, cmd:String)`（`CommandCreator` 有按设备品类的全量封装：灯 on/off、调光 level/亮度、色温颜色、窗帘 level/tilt、空调 `cmd=airCondition, oper=powerOn/setTemp/setMode/setFlow/setSwing, param=`、地暖 `airHeater`、新风 `airFresh`、插座、阀门、红外学习/发送、门锁用户/周计划、音乐、晾衣架等；完整对照在 `CommandCreator.smali`）。
- `ctrlScene(sceneNo:int)` → `{"action":"ctrlScene","sceneNo":N}`（另有 enable 变体）；`sceneNo` 来自云 `getSceneList`（`SceneBean.sceneNo`）或网关场景文件。
- 查询：`readDev`、`readAllDevState`（已知 LAN 集成在用）、`readDevList`、`readGwInfo` 等（`Action` 常量 125 个）。
- 无响应主动推送（`IotManager.onReceive` 分发键）：`cmtDevStat`（设备状态）、`cmtDevInfo`、`cmtSceneNo`、`cmtAlarm`、`cmtLockEvt/cmtLockAlarm`、`cmtGwInfo`；请求类响应靠 `uuid`/`ack` 关联。
- 状态字段散见于 `Reports` 常量（`state/level/powerOn/mode/speed/tempIndoor/occupancy/personState/illum/batteryPercent/lockState/alarmType/concnPM2Dot5…` 209 个）与 `DeviceBean{devType,devNo(经extraJson/modelId),reportJson,reports}`。

### 4.2 四种传输（`IotManager.execute` 同时向所有可用链路扇出发送）
| 链路 | 实现 | 鉴权/参数 | 备注 |
|---|---|---|---|
| AliLink（主力远程） | 阿里云 LinkSDK | App 虚拟设备三元组（`deviceLogin` 下发，`IotConfigBean.devIot*`），主题 `/{appKey}/{appName}/user/publish` 发布、`/user/subscribe` 订阅 | 标准阿里云 MQTT 签名（securemode=2, hmac-sha256）可复刻；亦存在 `GetDeviceTriadRequestHAndler` 动态取三元组路径，未用为主路径 |
| RemoteMqttLink | Paho 直连 `iot-06…:1883` | 连接时**未设置用户名/密码**，clientId 分支传空 | 疑似遗留/兜底通道，静态看不合阿里云鉴权规范，**不应作为自研依据**，需动态验证 |
| LocalMqttLink | Paho 连网关局域网 broker | `tcp://{网关IP}:1883`，clientId=`android_<时间戳>`，无鉴权；主题用网关三元组（发布走网关的 subscribe、订阅走 publish，命名互换） | 路线 C 的核心；网关 IP 经 UDP discover 的 `GwGatewayInfo.ip` 获得 |
| UdpLink / TcpLink | UDP 组播 `238.9.9.1:5402` + 广播、TCP 5600 | TCP 有 `DMCT` 帧头与 `CipherTool` 自定义字节加扰（key 见 `IotConstant.KEY`） | 发现/局域网直连用；HA 侧优先级低于 LocalMqtt/HTTP |

### 4.3 网关局域网 HTTP（路线 A 的依据，独立于 App 逆向结论）
App 自身即调用局域网网关 HTTP（如 `TemplateManageViewModel` 拼 `{gatewayUrl}/route.cgi?api=allconfig.get` 拉网关全量配置，`GatewayApiService` 以 `@Url` 动态地址实现）。社区集成据此整理了网关侧接口（`docs/api.md`）：

- `GET /smart/iot.info` → `{iotDeviceName, gwIotName}`（即信封 from/to）
- `GET /smart/speDev.info` → 设备数组 `dl[{nm=devNo, ch=devCh, ty=devType, 名称…}]`
- `GET /smart/speScene.info`、`/smart/scene/{nm}.json` → 场景
- `POST /route.cgi?api=request` → 上述信封，Basic Auth（厂商默认示例账密以铭牌/工程模式为准）

与 App 内 `Action/Cmd` 常量逐字对应（`readAllDevState/readDev/ctrlDev/ctrlScene`），证明路线 A 与官方协议同源。

## 5. 现有 Home Assistant 集成核查（搜索结论）

| 项目 | 状态 | 覆盖 | 评价 |
|---|---|---|---|
| **YangLang116/ha_dnake_home** | 维护中（2026-06-11 推送，31★/12 forks，HACS 可装） | 灯(ty256)、窗帘(514)、空调(16640)、地暖(17169)、新风(16924)、空气盒子(18692)；轮询 `readAllDevState`/`readDev` | **先装它验证网关**。短板：无传感器/插座/场景实体；同步 `requests` + 全局单例，非 HA 最佳实践；仓库无 LICENSE，代码不宜直接抄用分发，宜参照协议自研重写 |
| wslsq/dnake_ac_lan | 已弃坑（作者声明迁移至上项） | 同系前身 | 仅作历史参考 |
| xswxm/home-assistant-dnake | 已归档（2025-05-17） | 门禁开门/电梯、室内机呼叫推送、RTSP | 对讲/门禁类需求可参考其抓包记录，不建议直接用 |

萤石摄像头部分：App 内含萤石 SDK 与 YS API（`open.ys7.com` 的设备状态/布防接口），HA 有官方/社区 Ezviz 集成，**单独接入即可，不必经小狄**。涂鸦子设备（云端 `tuya/v1/ctrlDevice` 代理）、DDing/博联门锁（`thirddevice/v1/token`）同理，各有第三方通道，优先级低。

## 6. 可行性分级（按目标能力）

| 能力 | 判定 | 依据 |
|---|---|---|
| 灯/窗帘/空调/地暖/新风/空气盒进 HA | ✅ 现成可用（路线 A） | 社区集成已在真实网关运行 |
| 开关/插座类 `switch`、传感器 `binary_sensor/sensor`（门磁/人体/存在雷达/温湿度/电量） | 🟡 协议可做，需补类型表 | `ctrlDev` 通用 + `readAllDevState`/推送字段（`occupancy/personState/illum/batteryPercent…`）齐全；缺各 `ty/devType` 与状态键的真实样本 |
| 云端场景触发 → HA `scene/script` | 🟡 可做 | `ctrlScene{sceneNo}` 一行报文；需从云列表或网关 `speScene.info` 取 sceneNo 清单 |
| 实时状态（秒级） | 🟡 两条路 | 轮询 readAllDevState（简单，秒~分钟级延迟）或订阅推送 `cmtDevStat`（云 MQTT 或本地 MQTT，免轮询） |
| 门锁状态/开锁记录只读 | 🟢 可做（只读） | 云 `getUnlockHistory`、`lockState` 报告、`cmtLockEvt` 推送 |
| 远程开锁 | 🔴 不做 | App 走 DDing/Tuya 第三方 token + 锁端安全通道，风险与复杂度都最高 |
| 室内机视频/对讲、门禁呼叫 | 🔴 非本次范围 | 海康/萤石私有 SDK（59 个 .so 中的大头），另有归档项目参考 |
| 摄像头画面 | 🟢 走萤石现成集成 | 与小狄无关 |

## 7. 推荐实施路线

**Phase 0 — 30 分钟 Go/No-Go（路线 A 验证）**
在 HA 经 HACS 装 `YangLang116/ha_dnake_home`，填网关 IP 与网关账密（默认 admin/123456 以网关铭牌/工程模式为准），看灯/空调等是否出现并可控。
- 通过 → Phase 1。失败（网关无 80 端口 HTTP / 非默认密码且改不了 / 固件无 `/smart/*.info`）→ Phase 2。

**Phase 1 — 自研 LAN 集成（推荐终态）**
以社区集成的协议文档为参照、代码自研重写 `custom_components/dnake/`：
- HA 标准异步骨架（`DataUpdateCoordinator` 或推送、ConfigFlow、实体唯一 ID = `{devNo}_{devCh}`）。
- 设备发现：`speDev.info` 全量 `ty` 枚举；对未知类型先落为 `sensor` 原始状态，再按真实样本逐类升格为 light/cover/climate/fan/switch/binary_sensor。
- 控制：`ctrlDev` 按 `CommandCreator` 的 cmd/oper/param 对照表实现（静态可查全量）。
- 场景：`speScene.info` + `ctrlScene` → HA `scene`（或 `script` 带参数）。
- 状态：先轮询 `readAllDevState`（可配间隔）；有余力再订阅网关本地 MQTT 的推送主题替换轮询。
- 云端历史/告警如需补充（人体历史、开锁记录），按第 3 节复刻 OAuth+AES 调 `deviceStatus/*`，只读。

**Phase 2 — 云路线（Phase 0 失败时）**
1. 复刻登录（OAuth 表单）+ 请求体 AES/ECB → `listUserHouse` → `findUserGateway` → `deviceLogin{houseId,sn}` 取双三元组；
2. 按阿里云 MQTT 规范实现签名直连（securemode=2, hmac-sha256；topic `/{appKey}/{appName}/user/publish|subscribe`），收发同一信封 JSON；
3. 或退而求其次：纯 HTTPS 轮询 `listDevice` 的 `reportJson` 是否新鲜（静态无法确认，须登录实测）+ 场景只能另寻通道（云端无执行接口，此路对控制不成立）。

## 8. HA 实体映射（建议）

| 小狄侧 | HA 实体 | 通道 |
|---|---|---|
| 灯具 ty=256 | `light` | route.cgi ctrlDev on/off、level/色温按机型 |
| 窗帘 ty=514 | `cover` | cmd=level/stop |
| 空调 16640 / 地暖 17169 | `climate` | airCondition/airHeater oper+param |
| 新风 16924 | `fan` | airFresh setFlow |
| 插座/开关类（ty 待枚举） | `switch` | ctrlDev on/off |
| 门磁/人体/雷达/187xx 类传感器 | `binary_sensor` + 数值 `sensor` | readAllDevState / cmtDevStat / 云历史 |
| 空气盒子 18692 等环境 | `sensor`（温/湿/PM2.5/CO₂/照度/电量） | reports 字段，注意 /100 缩放类约定 |
| 云端/网关场景 | `scene` | ctrlScene{sceneNo} |
| 门锁 | `sensor`(lockState) + 事件（开锁记录） | 只读 |
| 告警未读 | `sensor` | 云 alarm countUnread（可选二期） |

## 9. 对早期桥接方案的纠正清单（该方案已删除，保留本节作纠正依据）

1. ❌「基址 `/tums/v1|v2`」→ ✅ `home.dnake.com` + `smarthome/...` 路径；`/tums/*` 是 TP-Link 云。
2. ❌「场景触发 API 重放 / updateDevice 做单设备控制」→ ✅ 云 API 无执行/控制端点；控制走 IoT JSON 协议（ctrlDev/ctrlScene）经 MQTT/UDP/TCP/route.cgi。
3. ❌「GetDeviceTriadRequestHandler 登录后申请三元组」→ ✅ 主路径是 REST `deviceLogin(houseId, sn)` 下发 App+网关双三元组；该 Handler 类存在但非必经。
4. ❌ 缺「请求体 AES 加密」→ ✅ `{"cipher": AES/ECB+Base64}`，key 硬编码于 APK（第 3.2 节）。
5. ❌「证书锁定可能需 Frida」→ ✅ 主 HTTP 栈为信任所有证书且无 pinning，mitmproxy 直接可抓。
6. ❌「无开放本地接口证据，按纯云设计」→ ✅ 网关 LAN HTTP（route.cgi + /smart/*.info）真实存在且 App 在用，社区 HA 集成已基于此运行。
7. ❌ 时间估算 3–4 周纯自研 → ✅ 路线 A 可半天内验证、覆盖 6 类设备；自研云路线才是 3–5 天起。

## 10. 风险与未知项（须真机/真账号验证）

- 用户网关固件是否开放 LAN HTTP、管理员密码是否为默认（工程模式可查/可改，勿直接改默认密码后仍按文档接入）。
- `speDev.info` 的完整 `ty` 清单与每类 `readDev` 状态键、缩放系数（当前仅知社区集成的 6 类）。
- 云端 `listDevice.reportJson` 的时效性（决定纯轮询开关状态是否可行）。
- 阿里云 MQTT 签名细节与 LinkSDK 的 topic 路由（网关如何收到 App publish 的消息）：标准方案存在，但首次联调需抓 App 一次完整收发对齐。
- 账号风控：建议用「家庭成员邀请」建低权限专用账号；OAuth 客户端凭证硬编码意味着服务端随时可轮换、接口随时可变，桥接须做版本探测与失败告警。
- 合规面：仅限个人自用逆向学习；不分发含硬编码凭证的代码，不做开锁写入。

## 附录：证据索引

- 解包产物仅存本地（manifest/资源与 smali 全量，不入库）
- 接口全量表仅存本地（132 方法，不入库）
- 关键类：`same/repository/api/ApiService.smali`、`same/repository/HttpRepository.smali`（login/createBody）、`base/BaseModel.smali`（AES 信封）、`utils/AesUtils.smali`、`network/HttpHelper.smali` + `SslUtils*.smali`（TLS）、`iot/IotHelper.smali` / `iot/IotManager.smali` / `iot/utils/CommandCreator.smali` / `iot/constant/{Action,Command,Reports}.smali`、`iot/IotLibsManager.smali`（主题拼接）、`same/service/IotService.smali`（三元组装配）
- 社区集成：`https://github.com/YangLang116/ha_dnake_home`（README 与 `docs/api.md` 在线核对）
