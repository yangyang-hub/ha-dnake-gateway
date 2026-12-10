"""二值传感器实体（Phase 2）：安防区燃气/紧急按钮等报警型通道，只读不上行控制。

信号口径（本机 IAS-ZONE-RS485 实测 reports）：
- alarmTime != 0 视为报警中/曾报警（字段语义未经触发实验定标，见 docs 第 13 节）；
- 无 alarmTime 的机型回退 state/powerOn（1=触发）。
布防状态（defenceOnOff）仅作属性展示，不作为报警信号（布防中≠报警中）。
本集成不提供布防/撤防控制（DefenceOn/Off），避免误触安防。
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import BINARY_SENSOR_TYPES, DOMAIN
from .coordinator import DnakeCoordinator
from .entity import DnakeEntity
from .gateway import EndpointProfile

_LOGGER = logging.getLogger(__name__)

_DEVICE_CLASS_BY_TYPE: dict[int, BinarySensorDeviceClass] = {
    0x0C04: BinarySensorDeviceClass.PRESENCE,  # 人体存在
    0x0D01: BinarySensorDeviceClass.GAS,       # 燃气探测器
    0x0D02: BinarySensorDeviceClass.MOTION,    # 人体红外
    0x0D03: BinarySensorDeviceClass.OPENING,   # 门磁
    0x0D04: BinarySensorDeviceClass.MOTION,    # 红外幕帘
    0x0D05: BinarySensorDeviceClass.MOISTURE,  # 水浸
    0x0D06: BinarySensorDeviceClass.SMOKE,     # 烟感
    0x0D07: BinarySensorDeviceClass.SAFETY,    # 紧急按钮
}


def _alarm_is_on(reports: dict) -> bool | None:
    """报警判定：优先 alarmTime，再回退 state/powerOn。"""
    if "alarmTime" in reports:
        return int(reports["alarmTime"] or 0) != 0
    for key in ("state", "powerOn"):
        if key in reports:
            return int(reports[key]) == 1
    return None


class DnakeBinarySensor(DnakeEntity, BinarySensorEntity):
    def __init__(self, coordinator: DnakeCoordinator, profile: EndpointProfile) -> None:
        super().__init__(coordinator, profile, "binary_sensor")
        device_class = _DEVICE_CLASS_BY_TYPE.get(profile.dev_type)
        if device_class is not None:
            self._attr_device_class = device_class

    @property
    def is_on(self) -> bool | None:
        return _alarm_is_on(self.reports)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        reports = self.reports
        attrs: dict[str, Any] = {}
        for key in ("defenceOnOff", "defenceTime", "alarmTime", "alive"):
            if key in reports:
                attrs[key] = reports[key]
        return attrs


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DnakeCoordinator = hass.data[DOMAIN][entry.entry_id]
    profiles = coordinator.supported_profiles(BINARY_SENSOR_TYPES)
    _LOGGER.debug("dnake binary sensors: %d", len(profiles))
    async_add_entities(DnakeBinarySensor(coordinator, p) for p in profiles)
