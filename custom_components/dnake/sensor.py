"""传感器实体（Phase 1：空气盒子 18692，温/湿/PM2.5）。

量纲：temp/humi 为百分之一度/百分比原始值，pm2.5 直读（社区协议与本机同族固件口径）。
保留浮点（不截断为整数）。本机暂无此类设备，装机后为空平台，设备增配后自动生效。
开关型传感器（门磁/人体/燃气等）留待 Phase 2 的 binary_sensor 平台。
"""
from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfDensity, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import AIR_BOX_TYPES, DOMAIN
from .coordinator import DnakeCoordinator
from .entity import DnakeEntity
from .gateway import EndpointProfile

_LOGGER = logging.getLogger(__name__)


class _BaseAirBoxSensor(DnakeEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _report_key: str = ""
    _scale: float = 1.0

    def __init__(self, coordinator: DnakeCoordinator, profile: EndpointProfile, pfx: str, suffix: str) -> None:
        super().__init__(coordinator, profile, pfx)
        self._attr_name = f"{coordinator.endpoint_name(profile)}{suffix}"

    @property
    def native_value(self) -> float | None:
        raw = self.reports.get(self._report_key)
        return None if raw is None else float(raw) * self._scale


class DnakeTemperatureSensor(_BaseAirBoxSensor):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _report_key = "temp"
    _scale = 0.01

    def __init__(self, coordinator, profile) -> None:
        super().__init__(coordinator, profile, "temp", "(温度)")


class DnakeHumiditySensor(_BaseAirBoxSensor):
    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_native_unit_of_measurement = PERCENTAGE
    _report_key = "humi"
    _scale = 0.01

    def __init__(self, coordinator, profile) -> None:
        super().__init__(coordinator, profile, "humi", "(湿度)")


class DnakePM25Sensor(_BaseAirBoxSensor):
    _attr_device_class = SensorDeviceClass.PM25
    _attr_native_unit_of_measurement = UnitOfDensity.MICROGRAMS_PER_CUBIC_METER
    _report_key = "pm2.5"
    _scale = 1.0

    def __init__(self, coordinator, profile) -> None:
        super().__init__(coordinator, profile, "pm25", "(PM2.5)")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DnakeCoordinator = hass.data[DOMAIN][entry.entry_id]
    profiles = coordinator.supported_profiles(AIR_BOX_TYPES)
    entities: list[SensorEntity] = []
    for p in profiles:
        entities.extend(
            [
                DnakeTemperatureSensor(coordinator, p),
                DnakeHumiditySensor(coordinator, p),
                DnakePM25Sensor(coordinator, p),
            ]
        )
    _LOGGER.debug("dnake air-box sensors: %d", len(entities))
    async_add_entities(entities)
