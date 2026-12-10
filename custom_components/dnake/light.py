"""灯光实体（256 开关灯/257 开关灯）：cmd On/Off（原生方言，实测回读翻转）。"""
from __future__ import annotations

import logging

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, LIGHT_TYPES
from .coordinator import DnakeCoordinator
from .entity import DnakeEntity
from .gateway import GatewayError

_LOGGER = logging.getLogger(__name__)


class DnakeLight(DnakeEntity, LightEntity):
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}

    def __init__(self, coordinator: DnakeCoordinator, profile) -> None:
        super().__init__(coordinator, profile, "light")

    @property
    def is_on(self) -> bool | None:
        state = self.reports.get("state")
        return None if state is None else int(state) == 1

    async def async_turn_on(self, **kwargs) -> None:
        await self._async_ctrl(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._async_ctrl(False)

    async def _async_ctrl(self, on: bool) -> None:
        p = self._profile
        try:
            if on:
                await self.coordinator.client.turn_on(p.dev_no, p.dev_ch)
            else:
                await self.coordinator.client.turn_off(p.dev_no, p.dev_ch)
        except GatewayError as err:
            raise HomeAssistantError(f"灯控制失败: {err}") from err
        await self.coordinator.async_request_refresh()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DnakeCoordinator = hass.data[DOMAIN][entry.entry_id]
    profiles = coordinator.supported_profiles(LIGHT_TYPES)
    _LOGGER.debug("dnake lights: %d", len(profiles))
    async_add_entities(DnakeLight(coordinator, p) for p in profiles)
