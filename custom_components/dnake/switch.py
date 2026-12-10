"""通用开关/插座实体（0x0900 开关、0x0A00 插座）：cmd On/Off（与灯同方言）。"""
from __future__ import annotations

import logging

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SWITCH_TYPES
from .coordinator import DnakeCoordinator
from .entity import DnakeEntity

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
        expected = 1 if on else 0

        def _matches(reports: dict) -> bool:
            raw = reports.get("state", reports.get("powerOn"))
            return raw is not None and int(raw) == expected

        await self._async_ctrl_onoff(on, "开关", _matches)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DnakeCoordinator = hass.data[DOMAIN][entry.entry_id]
    profiles = coordinator.supported_profiles(SWITCH_TYPES)
    _LOGGER.debug("dnake switches: %d", len(profiles))
    async_add_entities(DnakeSwitch(coordinator, p) for p in profiles)
