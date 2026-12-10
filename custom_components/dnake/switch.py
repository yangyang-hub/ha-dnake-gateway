"""通用开关/插座实体（0x0900 开关、0x0A00 插座）：cmd On/Off（与灯同方言）。"""
from __future__ import annotations

import logging

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SWITCH_TYPES
from .coordinator import DnakeCoordinator
from .entity import DnakeEntity
from .gateway import GatewayError

_LOGGER = logging.getLogger(__name__)


class DnakeSwitch(DnakeEntity, SwitchEntity):
    def __init__(self, coordinator: DnakeCoordinator, profile) -> None:
        super().__init__(coordinator, profile, "switch")

    @property
    def is_on(self) -> bool | None:
        reports = self.reports
        raw = reports.get("state", reports.get("powerOn"))
        return None if raw is None else int(raw) == 1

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
            raise HomeAssistantError(f"开关控制失败: {err}") from err
        await self.coordinator.async_request_refresh()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DnakeCoordinator = hass.data[DOMAIN][entry.entry_id]
    profiles = coordinator.supported_profiles(SWITCH_TYPES)
    _LOGGER.debug("dnake switches: %d", len(profiles))
    async_add_entities(DnakeSwitch(coordinator, p) for p in profiles)
