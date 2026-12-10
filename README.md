# DNake LAN Gateway for Home Assistant

将狄耐克（DNake）智能家居网关的 Zigbee / RS485 子设备通过**局域网 HTTP 协议**接入
Home Assistant 的自研自定义集成。协议与命令方言来自对网关固件与官方 App 的实测分析，
实现为原创代码（未复制社区集成 `ha_dnake_home` 的代码）。

*Clean-room Home Assistant custom integration for DNake smart-home gateways over the LAN:
lights, covers, climate/heating/fresh-air, switches, sensors, security binary sensors and scenes,
with optional cloud device-name sync and optional Xiaomi (小爱) voice control via hub virtual events.*

> 非官方项目，与 DNake / 狄耐克无隶属关系。商标归其权利人所有。

## 功能

- **局域网直连**：轮询网关状态并下发控制（`GET /smart/iot.info` +
  `POST /route.cgi?api=request` 信封，Basic Auth），不依赖云端即可控制设备。
- **支持的平台**：灯光（开关）、窗帘、空调、地暖、新风、通用开关/插座、
  空气盒子温湿度/PM2.5 传感器、安防区二值传感器（燃气/紧急按钮等，只读）、场景触发。
- **可选云端中文名与房间同步**：填写小狄云账号后，自动拉取 App 中的中文设备名并更新实体名，
  同时按小狄的房间划分（Zone）创建 HA 区域并归类实体（已有同名或带房屋名前缀的区域会复用）；
  留空则使用「类型-设备号-通道号」编号名且不建区域。凭据仅保存在本机 HA 配置中，日志不输出。
  注：区域划分以小狄房间为准，每次重载集成都会按云端房间更新实体区域，在 HA 里手动改区域会在下次重载时被覆盖——房间调整请在小狄管家内修改。
- **可选小爱语音控制**：经小米中枢虚拟事件 + 官方 Xiaomi Home 集成把语音指令（"打开/关闭\<限定名\>"）
  分发到本集成的灯等实体，模板与步骤见安装指南第 5 节。
- **配置流 + Reauth + OptionsFlow**：添加集成时连通性预检；401 触发重新认证；
  选项页可改轮询间隔与云账号（凭据变更自动重载）。
- **诊断**：下载诊断不含任何口令/令牌。

详细协议实测、设备清单与方言定标记录见 [`docs/`](docs/)：

| 文档 | 内容 |
|---|---|
| [`docs/dnake-ha-setup-guide.md`](docs/dnake-ha-setup-guide.md) | 安装、配置、验证、云名同步与小爱语音链路的操作指南（含自动化模板） |
| [`docs/dnake-phase0-discovery.md`](docs/dnake-phase0-discovery.md) | 网关端口拓扑、与社区集成的协议差异、灯/空调控制定标、HA 加载与云同步验收、二值传感器与场景实测、HAMH 结案与虚拟事件语音链路 |
| [`docs/dnake-ha-feasibility-analysis.md`](docs/dnake-ha-feasibility-analysis.md) | App 静态分析与云端 API 可行性结论 |
| [`docs/dnake-ha-implementation-plan.md`](docs/dnake-ha-implementation-plan.md) | 集成架构、实体映射与分阶段计划（含 Phase 0 修正附录） |
| [`docs/dnake-bridge-plan.md`](docs/dnake-bridge-plan.md) | 早期桥接方案（已被上述结论取代，仅存档） |

## 安装

### 手动安装

1. 将 `custom_components/dnake/` 复制到 Home Assistant 配置目录的 `custom_components/` 下；
2. 重启 Home Assistant；
3. 设置 → 设备与服务 → 添加集成 → 搜索 **DNake LAN Gateway**。

### HACS

仓库包含 `hacs.json`，可作为自定义仓库添加到 HACS（类别：Integration）后安装；
安装后重启 Home Assistant，再按手动安装第 3 步添加集成。HACS 上架不在本仓库维护范围内。

> 已在 `home-assistant:2026.12.1` 实测加载。代码使用了较新的 HA 实体 API
> （climate `native_*` 属性、`via_device_id` 等），旧版 HA 可能需要回退适配。

完整流程（配置字段、验证清单、故障速查、可选小爱语音链路）见
[`docs/dnake-ha-setup-guide.md`](docs/dnake-ha-setup-guide.md)。

### AI Agent 辅助安装（Skill）

仓库附带一份可复用的 Agent Skill：[`skills/dnake-ha-setup/SKILL.md`](skills/dnake-ha-setup/SKILL.md)。
把该目录复制到你所用 AI Agent 的技能目录（例如 OpenCode 的 `skills/dnake-ha-setup/`），
或直接把 SKILL.md 内容交给 Agent，即可让它按统一流程带你完成安装、配置、验证与可选的语音链路。
Skill 内置安全红线：凭据一律由你在 HA 界面亲自输入，Agent 不收集、不落盘、不回显。

## 配置

| 字段 | 说明 |
|---|---|
| 网关 IP | 智能家居网关局域网 IP（须与 HA 同网段） |
| 端口 | 默认 **8080**（实测固件；80 端口通常是对讲界面而非家居 API，以网关 Web UI 实际端口为准） |
| 用户名/密码 | 网关登录凭据（界面 401 即错误，走重新认证流程） |
| 轮询间隔 | 全量状态轮询秒数，建议 10，范围 5–300 |
| 小狄云账号/密码（可选） | 填入后从云端同步中文设备名与房间划分（自动建区域并归类实体）；两个都填才生效，留空仅用局域网编号名 |

云名同步仅在集成加载时执行一次（及凭据变更重载时）。在小狄 App 里改名后，
需在 HA 中重载该集成（或重启 HA）才会拉到新名字。

## 安全与隐私

详见 [`SECURITY.md`](SECURITY.md)。要点：

- 网关与云接口均为明文 HTTP/本地加密信封，**仅限可信局域网**，建议置于 IoT VLAN。
- 云账号密码只写入 HA 配置条目，不写日志、不进诊断；请勿把 `.storage/` 提交到任何仓库。
- 云客户端的 OAuth `client_id/secret` 与 AES 口令硬编码自官方公开分发的 APK
  （函数内注明出处），仅用于换取令牌与业务请求加密；厂商轮换后云同步可能失效，
  局域网控制不受影响。

## 已知限制

- 空调 `airMode` 原始值 `{3,4,7,8}` 的语义（制冷/制热/送风/除湿）待开机定标，
  当前透传为 `mode_<raw>` 预设模式；`windSpeed=5` 档位语义同样待定标。
- 安防区二值传感器的报警判定取 `alarmTime != 0`，未经触发实验定标（仅凭字段语义推定，布防状态只作属性展示）；若真报警后该值不自动归零，需按实际观察调整判定。
- 场景名 LAN 侧不存在，实体默认命名「场景 \<编号\>」（可在 HA 内改名）；调光/彩色灯类型未支持，仅开关灯。
- 经 Home-Assistant-Matter-Hub (HAMH) 暴露到**中国大陆区米家不可行**（实测：大陆区米家 App 无 Matter 配对入口，
  见 [`dnake-phase0-discovery.md`](docs/dnake-phase0-discovery.md) 第 15 节）；HAMH 官方支持的控制器为 Apple/Google/Alexa/SmartThings/Aqara Home。
- 门锁不做远程开锁。
- 单设备控制响应约 0.2s；空调类写入回读稳定约 2s（最终一致），客户端已串行化写入。

## 开发与测试

协议层与云客户端均为纯 Python 模块（HA 运行时提供 `aiohttp`/`cryptography`），
可离线单测：

```bash
python3 -m pip install aiohttp cryptography   # 或用已有虚拟环境
python3 tests/test_gateway.py
python3 tests/test_cloud.py
python3 -m py_compile custom_components/dnake/*.py
```

测试使用假会话与虚构设备清单，不连接真实网关/云端，不含任何真实凭据。

## 许可证

MIT，见 [`LICENSE`](LICENSE)。
