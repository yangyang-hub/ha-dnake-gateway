"""气候实体：空调（1536/1537）与地暖（2048）。

空调方言（实测）：ctrlDev{cmd:"AirCondition", powerOn/airMode/temp/windSpeed/airSwing/airLoop 直填}，
温度为百分之一度原始值。airMode 原始可写值 {3,4,7,8} 的语义（制冷/制热/送风/除湿）
尚未定标（需开机观察或云端类型目录），定标前以 mode_<raw> 预设模式透传，不虚构语义。
地暖：ctrlDev{cmd:"AirHeater", powerOn/temp 直填}，单热模式。
"""
from __future__ import annotations

import logging

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
)
from homeassistant.components.climate.const import HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import AIRCONDITION_TYPES, AIR_MODE_RAW_VALUES, DOMAIN, HEATER_TYPES
from .coordinator import DnakeCoordinator
from .entity import DnakeEntity
from .gateway import GatewayError

_LOGGER = logging.getLogger(__name__)


def _temp_limits(profile) -> tuple[float, float]:
    rng = (profile.reports_profiles or {}).get("temp")
    if isinstance(rng, (list, tuple)) and len(rng) == 2:
        return float(rng[0]) / 100, float(rng[1]) / 100
    return 16.0, 30.0


def _centi(reports: dict, key: str) -> float | None:
    raw = reports.get(key)
    return None if raw is None else int(raw) / 100


class DnakeAirCondition(DnakeEntity, ClimateEntity):
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = (
        ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
        | ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.FAN_MODE
    )

    def __init__(self, coordinator: DnakeCoordinator, profile) -> None:
        super().__init__(coordinator, profile, "climate")
        self._min_temp, self._max_temp = _temp_limits(profile)
        modes = (profile.reports_profiles or {}).get("airMode") or AIR_MODE_RAW_VALUES
        self._raw_modes = [m for m in AIR_MODE_RAW_VALUES if m in modes] or list(AIR_MODE_RAW_VALUES)
        # 个别端点 profile 为空（实测 dev35-ch1），回退为本机型实测档位 [1,2,3,5]
        speeds = (profile.reports_profiles or {}).get("windSpeed") or [1, 2, 3, 5]
        self._fan_modes = [str(int(s)) for s in speeds]

    @property
    def hvac_modes(self) -> list[HVACMode]:
        # 原始模式语义未定标：开机态暂以 FAN_ONLY 之外不做断言，模式走 preset_mode 透传。
        return [HVACMode.OFF, HVACMode.FAN_ONLY]

    @property
    def hvac_mode(self) -> HVACMode:
        return HVACMode.FAN_ONLY if int(self.reports.get("powerOn", 0)) == 1 else HVACMode.OFF

    @property
    def preset_mode(self) -> str | None:
        raw = self.reports.get("airMode")
        return None if raw is None else f"mode_{int(raw)}"

    @property
    def preset_modes(self) -> list[str]:
        return [f"mode_{m}" for m in self._raw_modes]

    @property
    def fan_mode(self) -> str | None:
        raw = self.reports.get("windSpeed")
        return None if raw is None else str(int(raw))

    @property
    def fan_modes(self) -> list[str]:
        return list(self._fan_modes)

    @property
    def native_current_temperature(self) -> float | None:
        return _centi(self.reports, "tempIndoor")

    @property
    def native_target_temperature(self) -> float | None:
        return _centi(self.reports, "temp")

    @property
    def min_temp(self) -> float:
        return self._min_temp

    @property
    def max_temp(self) -> float:
        return self._max_temp

    @property
    def target_temperature_step(self) -> float:
        return 0.5

    async def async_turn_on(self) -> None:
        await self._async_ctrl({"powerOn": 1})

    async def async_turn_off(self) -> None:
        await self._async_ctrl({"powerOn": 0})

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self.async_turn_off()
            return
        raise HomeAssistantError("空调模式请通过预设模式(mode_*)选择，语义待定标")

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        try:
            raw_mode = int(preset_mode.removeprefix("mode_"))
        except ValueError as err:
            raise HomeAssistantError(f"未知预设模式: {preset_mode}") from err
        await self._async_ctrl({"airMode": raw_mode})

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._async_ctrl({"windSpeed": int(fan_mode)})

    async def async_set_temperature(self, **kwargs) -> None:
        temp = kwargs.get("temperature")
        if temp is None:
            return
        await self._async_ctrl({"temp": int(round(float(temp) * 100))})

    async def _async_ctrl(self, fields: dict) -> None:
        p = self._profile
        try:
            await self.coordinator.client.air_condition(p.dev_no, p.dev_ch, **fields)
        except GatewayError as err:
            raise HomeAssistantError(f"空调控制失败: {err}") from err
        await self.coordinator.async_request_refresh()


class DnakeHeater(DnakeEntity, ClimateEntity):
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_supported_features = (
        ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
        | ClimateEntityFeature.TARGET_TEMPERATURE
    )

    def __init__(self, coordinator: DnakeCoordinator, profile) -> None:
        super().__init__(coordinator, profile, "heater")
        self._min_temp, self._max_temp = _temp_limits(profile)

    @property
    def hvac_mode(self) -> HVACMode:
        return HVACMode.HEAT if int(self.reports.get("powerOn", 0)) == 1 else HVACMode.OFF

    @property
    def native_current_temperature(self) -> float | None:
        return _centi(self.reports, "tempIndoor")

    @property
    def native_target_temperature(self) -> float | None:
        return _centi(self.reports, "temp")

    @property
    def min_temp(self) -> float:
        return self._min_temp

    @property
    def max_temp(self) -> float:
        return self._max_temp

    @property
    def target_temperature_step(self) -> float:
        return 0.5

    async def async_turn_on(self) -> None:
        await self._async_ctrl({"powerOn": 1})

    async def async_turn_off(self) -> None:
        await self._async_ctrl({"powerOn": 0})

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.HEAT:
            await self.async_turn_on()
        elif hvac_mode == HVACMode.OFF:
            await self.async_turn_off()

    async def async_set_temperature(self, **kwargs) -> None:
        temp = kwargs.get("temperature")
        if temp is None:
            return
        await self._async_ctrl({"temp": int(round(float(temp) * 100))})

    async def _async_ctrl(self, fields: dict) -> None:
        p = self._profile
        try:
            await self.coordinator.client.air_heater(p.dev_no, p.dev_ch, **fields)
        except GatewayError as err:
            raise HomeAssistantError(f"地暖控制失败: {err}") from err
        await self.coordinator.async_request_refresh()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DnakeCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[ClimateEntity] = []
    entities.extend(
        DnakeAirCondition(coordinator, p)
        for p in coordinator.supported_profiles(AIRCONDITION_TYPES)
    )
    entities.extend(
        DnakeHeater(coordinator, p)
        for p in coordinator.supported_profiles(HEATER_TYPES)
    )
    _LOGGER.debug("dnake climates: %d", len(entities))
    async_add_entities(entities)
