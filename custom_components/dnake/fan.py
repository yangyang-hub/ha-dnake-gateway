"""新风实体（1792/1793）：ctrlDev{cmd:"AirFresh", powerOn(0/1)/windSpeed 直填}。

风速原始值经 profile.reportsProfiles.windSpeed 列出，上报值域含 5（疑似自动档），
语义待定标；Phase 1 以预设模式透传原始档位，不虚构百分比。
"""
from __future__ import annotations

import logging

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, FRESH_AIR_TYPES
from .coordinator import DnakeCoordinator
from .entity import DnakeEntity
from .gateway import GatewayError

_LOGGER = logging.getLogger(__name__)


class DnakeFreshAir(DnakeEntity, FanEntity):
    _attr_supported_features = (
        FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF | FanEntityFeature.PRESET_MODE
    )

    def __init__(self, coordinator: DnakeCoordinator, profile) -> None:
        super().__init__(coordinator, profile, "fresh")
        speeds = (profile.reports_profiles or {}).get("windSpeed") or [1, 2, 3]
        self._speeds = [int(s) for s in speeds]

    @property
    def is_on(self) -> bool | None:
        raw = self.reports.get("powerOn")
        return None if raw is None else int(raw) == 1

    @property
    def preset_mode(self) -> str | None:
        raw = self.reports.get("windSpeed")
        return None if raw is None else str(int(raw))

    @property
    def preset_modes(self) -> list[str]:
        return [str(s) for s in self._speeds]

    async def async_turn_on(
        self, percentage: int | None = None, preset_mode: str | None = None, **kwargs
    ) -> None:
        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
        await self._async_ctrl({"powerOn": 1})

    async def async_turn_off(self, **kwargs) -> None:
        await self._async_ctrl({"powerOn": 0})

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self._async_ctrl({"windSpeed": int(preset_mode)})

    async def _async_ctrl(self, fields: dict) -> None:
        p = self._profile
        try:
            await self.coordinator.client.air_fresh(p.dev_no, p.dev_ch, **fields)
        except GatewayError as err:
            raise HomeAssistantError(f"新风控制失败: {err}") from err
        await self.coordinator.async_request_refresh()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DnakeCoordinator = hass.data[DOMAIN][entry.entry_id]
    profiles = coordinator.supported_profiles(FRESH_AIR_TYPES)
    _LOGGER.debug("dnake fresh-air fans: %d", len(profiles))
    async_add_entities(DnakeFreshAir(coordinator, p) for p in profiles)
