"""窗帘实体（0x0202）：cmd On(开)/Off(关)/Stop，位置 cmd=GotoLiftPercent + liftPercent(0~100)。

状态键 liftPercent 为百分比（网关 Web UI 口径），无该键时回退 level(0~254) 换算。
本机暂无窗帘设备，代码按网关 UI 方言实现、未经真机验证，装机后需实测。
"""
from __future__ import annotations

import logging

from homeassistant.components.cover import CoverEntity, CoverEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, COVER_TYPES
from .coordinator import DnakeCoordinator
from .entity import DnakeEntity
from .gateway import GatewayError

_LOGGER = logging.getLogger(__name__)


class DnakeCover(DnakeEntity, CoverEntity):
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )

    def __init__(self, coordinator: DnakeCoordinator, profile) -> None:
        super().__init__(coordinator, profile, "cover")

    @property
    def current_cover_position(self) -> int | None:
        reports = self.reports
        if reports.get("liftPercent") is not None:
            return max(0, min(100, int(reports["liftPercent"])))
        if reports.get("level") is not None:
            return round(int(reports["level"]) / 254 * 100)
        return None

    @property
    def is_closed(self) -> bool | None:
        pos = self.current_cover_position
        return None if pos is None else pos == 0

    async def async_open_cover(self, **kwargs) -> None:
        await self._async_ctrl(lambda c: c.turn_on(self._profile.dev_no, self._profile.dev_ch))

    async def async_close_cover(self, **kwargs) -> None:
        await self._async_ctrl(lambda c: c.turn_off(self._profile.dev_no, self._profile.dev_ch))

    async def async_stop_cover(self, **kwargs) -> None:
        p = self._profile
        await self._async_ctrl(lambda c: c.cover_stop(p.dev_no, p.dev_ch))

    async def async_set_cover_position(self, **kwargs) -> None:
        position = int(kwargs.get("position", 0))
        p = self._profile
        await self._async_ctrl(
            lambda c: c.cover_set_percent(p.dev_no, p.dev_ch, position)
        )

    async def _async_ctrl(self, coro_factory) -> None:
        try:
            await coro_factory(self.coordinator.client)
        except GatewayError as err:
            raise HomeAssistantError(f"窗帘控制失败: {err}") from err
        await self.coordinator.async_request_refresh()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DnakeCoordinator = hass.data[DOMAIN][entry.entry_id]
    profiles = coordinator.supported_profiles(COVER_TYPES)
    _LOGGER.debug("dnake covers: %d", len(profiles))
    async_add_entities(DnakeCover(coordinator, p) for p in profiles)
