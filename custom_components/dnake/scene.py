"""场景实体：readScene 清单（排除禁用场景）→ ctrlScene 触发。

HA 2026.12 起场景基类为 BaseScene，服务 scene.turn_on 调用 _async_activate；
激活成功后记录激活时间戳并刷新状态（与核心 Scene 的 final 实现一致）。

实测（Phase 2）：POST /route.cgi 的 ctrlScene(sceneNo) 即时受理并返回 ok，
链接任务在网关侧异步执行；无需 Web UI 信封的 httptimeout 字段。
LAN 无场景名，实体以「场景 <sceneNo>」命名（可在 HA 内改名）。
scene1000 为禁用的定时联动（enable=0），不建实体。
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.scene import BaseScene
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import DnakeCoordinator
from .gateway import GatewayError

_LOGGER = logging.getLogger(__name__)


class DnakeScene(BaseScene):
    _attr_icon = "mdi:lightbulb"

    def __init__(self, coordinator: DnakeCoordinator, scene_no: int) -> None:
        self._coordinator = coordinator
        self._scene_no = scene_no
        self._attr_unique_id = f"dnake_scene_{scene_no}"
        self._attr_name = f"场景 {scene_no}"

    async def _async_activate(self, **kwargs: Any) -> None:
        try:
            await self._coordinator.client.ctrl_scene(self._scene_no)
        except GatewayError as err:
            raise HomeAssistantError(f"场景触发失败: {err}") from err
        self._async_record_activation()
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DnakeCoordinator = hass.data[DOMAIN][entry.entry_id]
    scenes = [
        DnakeScene(coordinator, int(s["sceneNo"]))
        for s in coordinator.scenes
        if s.get("sceneNo") is not None and s.get("enable", 1) != 0
    ]
    _LOGGER.debug("dnake scenes: %d", len(scenes))
    async_add_entities(scenes)
