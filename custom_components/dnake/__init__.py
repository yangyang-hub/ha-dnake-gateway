"""DNake LAN 网关集成入口：按配置条目隔离的 client/coordinator，转发平台。"""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.device_registry import async_get as async_get_device_registry

from .const import CONF_CLOUD_PASSWORD, CONF_CLOUD_USERNAME, DOMAIN, PLATFORMS
from .coordinator import DnakeCoordinator
from .gateway import GatewayAuthError, GatewayConnectionError, GatewayError

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = DnakeCoordinator(hass, entry)
    try:
        await coordinator.async_setup()
        await coordinator.async_config_entry_first_refresh()
    except GatewayAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except GatewayError as err:
        raise ConfigEntryNotReady(f"gateway not ready: {err}") from err

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    # 注册网关父设备（子设备经 via_device_id 挂靠）
    registry = async_get_device_registry(hass)
    info = coordinator.client.info
    gateway_device = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"gateway_{info.get('udid', 'unknown')}")},
        manufacturer="DNake",
        model=str(info.get("sdkVersion") or "SmartHomeGateway"),
        name="DNake 智能家居网关",
    )
    coordinator.gateway_device_id = gateway_device.id

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # 平台实体已登记：按小狄房间同步创建区域并归类（无云房间时为空操作）
    coordinator.sync_cloud_areas()
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """OptionsFlow 保存后：云凭据变化则重载条目（重新拉云名），仅间隔变化则热更新。"""
    coordinator: DnakeCoordinator | None = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return
    new_creds = (
        str(entry.options.get(CONF_CLOUD_USERNAME) or "").strip(),
        str(entry.options.get(CONF_CLOUD_PASSWORD) or ""),
    )
    old_creds = coordinator.loaded_cloud_creds or ("", "")
    if new_creds != old_creds:
        hass.async_create_task(hass.config_entries.async_reload(entry.entry_id))
        return
    from datetime import timedelta

    coordinator.update_interval = timedelta(
        seconds=entry.options.get("scan_interval", entry.data.get("scan_interval", 10))
    )


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok
