"""诊断下载：不含任何口令/令牌（云状态只报计数与错误类型）。"""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    AIRCONDITION_TYPES,
    AIR_BOX_TYPES,
    BINARY_SENSOR_TYPES,
    COVER_TYPES,
    DOMAIN,
    FRESH_AIR_TYPES,
    HEATER_TYPES,
    LIGHT_TYPES,
    SWITCH_TYPES,
)
from .coordinator import DnakeCoordinator

_SUPPORTED = (
    LIGHT_TYPES
    | COVER_TYPES
    | AIRCONDITION_TYPES
    | HEATER_TYPES
    | FRESH_AIR_TYPES
    | SWITCH_TYPES
    | AIR_BOX_TYPES
    | BINARY_SENSOR_TYPES
)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    coordinator: DnakeCoordinator = hass.data[DOMAIN][entry.entry_id]
    gateway_info = {
        k: v
        for k, v in coordinator.client.info.items()
        if "secret" not in k.lower() and "token" not in k.lower()
    }
    unsupported = [
        {"dev_no": p.dev_no, "dev_ch": p.dev_ch, "dev_type": p.dev_type}
        for p in coordinator.profiles.values()
        if p.dev_type not in _SUPPORTED
    ]
    return {
        "gateway": gateway_info,
        "host": entry.data.get("host"),
        "port": entry.data.get("port"),
        "endpoint_count": len(coordinator.profiles),
        "scene_nos": [s.get("sceneNo") for s in coordinator.scenes],
        "cloud_configured": coordinator.cloud_credentials is not None,
        "cloud_names_synced": len(coordinator.cloud_names),
        "cloud_rooms_synced": len(coordinator.cloud_rooms),
        "cloud_areas_updated": coordinator.cloud_areas_updated,
        "cloud_error": coordinator.cloud_error,
        "unsupported_endpoints": unsupported,
    }
