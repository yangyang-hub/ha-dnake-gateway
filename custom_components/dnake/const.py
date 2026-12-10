"""DNake LAN 网关集成常量与设备类型表。

类型释义来自网关自带 Web UI 的 devType.js（与官方 App 的 Reports/Command 常量交叉核对）。
命令方言以本机固件（Z-GT-S01 V3.0.7）网关 Web UI 实测为准：
路由信封 POST /route.cgi?api=request，动作 ctrlDev + 字段直填。
"""
from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "dnake"
PLATFORMS: list[Platform] = [
    Platform.LIGHT,
    Platform.COVER,
    Platform.CLIMATE,
    Platform.FAN,
    Platform.SWITCH,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SCENE,
]

DEFAULT_PORT = 8080
DEFAULT_SCAN_INTERVAL = 10
MIN_SCAN_INTERVAL = 5
MAX_SCAN_INTERVAL = 300
REQUEST_TIMEOUT = 15

# 控制后等待网关 reports 缓存翻转的回读确认（实测滞后可达数秒）
CTRL_CONFIRM_TIMEOUT = 15.0
CTRL_CONFIRM_INTERVAL = 1.0

# devType -> 中文类型名（实体命名兜底用，LAN 协议本身不带设备名）
TYPE_LABELS: dict[int, str] = {
    0x0100: "灯光",
    0x0101: "开关灯",
    0x0102: "调光灯",
    0x0103: "彩色灯",
    0x0104: "联控面板",
    0x0202: "窗帘",
    0x0300: "Zigbee协调器",
    0x0302: "485透传",
    0x0400: "场景面板",
    0x0600: "空调",
    0x0601: "空调面板",
    0x0700: "新风",
    0x0701: "新风面板",
    0x0800: "地暖",
    0x0900: "开关",
    0x0A00: "插座",
    0x0A01: "计量插座",
    0x0B00: "声光报警器",
    0x0C00: "温湿度",
    0x0C01: "温度",
    0x0C02: "湿度",
    0x0C04: "人体存在",
    0x0C05: "空气检测",
    0x0D01: "燃气探测器",
    0x0D02: "人体红外",
    0x0D03: "门磁",
    0x0D04: "红外幕帘",
    0x0D05: "水浸传感器",
    0x0D06: "烟感",
    0x0D07: "紧急按钮",
    0x0E00: "门锁",
    0x0F00: "背景音乐",
}

# 个人部署命名覆盖（可选；协议无设备名，默认按“类型-设备号-通道”兜底，也可填云账号同步中文名）。
# 开源版保持为空——请勿将个人房间命名提交入库；本地部署可自行在此填写 (devNo, devCh) -> 名称。
NAME_OVERRIDES: dict[tuple[int, int], str] = {}

LIGHT_TYPES = {0x0100, 0x0101}          # 开关灯（实测 0x0100）
COVER_TYPES = {0x0202}
AIRCONDITION_TYPES = {0x0600, 0x0601}   # 空调 / 空调联动面板（RS485 Modbus 与面板共用 AirCondition 方言）
HEATER_TYPES = {0x0800}
FRESH_AIR_TYPES = {0x0700, 0x0701}
SWITCH_TYPES = {0x0900, 0x0A00, 0x0A01}
AIR_BOX_TYPES = {0x4904}                # 18692 空气盒子（社区协议口径：temp/humi 为百分之一量纲）
# 报警/感知型二值通道（只读）。实测装机：0x0D01 燃气、0x0D07 紧急按钮（IAS-ZONE-RS485）；
# 其余为类型表已定义、装机后自动生效。声光报警器 0x0B00 为执行器，不在此列。
BINARY_SENSOR_TYPES = {0x0C04, 0x0D01, 0x0D02, 0x0D03, 0x0D04, 0x0D05, 0x0D06, 0x0D07}

# 不建实体的类型：网关自身协调器、485 透传模块、墙面场景面板、联控面板按键、无状态报告的背景音乐。
# 其控制能力（场景面板按键等）不在 HA 呈现范围内，Phase 2 再按需处理。
SKIP_TYPES = {0x0300, 0x0302, 0x0400, 0x0104, 0x0F00}

# 空调 airMode 可写原始值（Phase 0 实测：0/1/2 被拒，{3,4,7,8} 受理）。
# 原始值与 制冷/制热/送风/除湿 的语义对应关系待开机定标，定标前透传为 mode_N 预设。
AIR_MODE_RAW_VALUES = [3, 4, 7, 8]

CONF_HOST = "host"
CONF_PORT = "port"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_CLOUD_USERNAME = "cloud_username"
CONF_CLOUD_PASSWORD = "cloud_password"
