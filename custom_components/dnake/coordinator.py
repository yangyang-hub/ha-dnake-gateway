"""数据协调器：集中轮询全量状态，并缓存设备定义与场景清单。"""
from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .cloud import CloudError, DnakeCloudClient
from .const import (
    CONF_CLOUD_PASSWORD,
    CONF_CLOUD_USERNAME,
    DOMAIN,
    NAME_OVERRIDES,
    SKIP_TYPES,
    TYPE_LABELS,
)
from .gateway import EndpointProfile, GatewayAuthError, GatewayClient, GatewayError

_LOGGER = logging.getLogger(__name__)

StateMap = dict[tuple[int, int], dict]


class DnakeCoordinator(DataUpdateCoordinator[StateMap]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=entry.data.get("scan_interval", 10)),
        )
        self.entry = entry
        # 启动时的云凭据快照：OptionsFlow 保存后 opts 已更新，必须与快照比才能测出变化
        self.loaded_cloud_creds: tuple[str, str] | None = self.cloud_credentials
        self.client = GatewayClient(
            async_get_clientsession(hass),
            host=entry.data["host"],
            port=entry.data.get("port", 8080),
            username=entry.data["username"],
            password=entry.data["password"],
        )
        self.profiles: dict[tuple[int, int], EndpointProfile] = {}
        self.scenes: list[dict] = []
        self.gateway_device_id: str | None = None
        self.cloud_names: dict[tuple[int, int], str] = {}
        self.cloud_error: str | None = None

    @property
    def cloud_credentials(self) -> tuple[str, str] | None:
        """合并 data+options 后的云账号凭据（空视为未配置）。"""
        merged = {**self.entry.data, **self.entry.options}
        username = str(merged.get(CONF_CLOUD_USERNAME) or "").strip()
        password = str(merged.get(CONF_CLOUD_PASSWORD) or "")
        return (username, password) if username and password else None

    async def async_setup(self) -> None:
        """首次加载：网关信息 + 设备定义 + 场景清单（状态由 first_refresh 拉取）。"""
        await self.client.get_iot_info()
        profiles = await self.client.fetch_profiles()
        self.profiles = {p.key: p for p in profiles}
        try:
            self.scenes = await self.client.fetch_scenes()
        except GatewayError as err:  # 场景清单失败不阻塞设备实体
            _LOGGER.warning("fetch scenes failed: %s", err)
            self.scenes = []
        await self._async_sync_cloud_names()

    async def _async_sync_cloud_names(self) -> None:
        """可选：用小狄云账号同步中文设备名。失败只降级为编号名，不阻塞 LAN 实体。"""
        creds = self.cloud_credentials
        if not creds:
            return
        client = DnakeCloudClient(async_get_clientsession(self.hass))
        try:
            self.cloud_names = await client.fetch_device_names(
                creds[0], creds[1], self.profiles
            )
            self.cloud_error = None
        except CloudError as err:
            self.cloud_names = {}
            self.cloud_error = str(err)
            _LOGGER.warning("cloud name sync failed (fallback to local names): %s", err)

    async def _async_update_data(self) -> StateMap:
        try:
            return await self.client.fetch_states()
        except GatewayAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except GatewayError as err:
            raise UpdateFailed(str(err)) from err

    def state_of(self, dev_no: int, dev_ch: int) -> dict:
        return (self.data or {}).get((dev_no, dev_ch), {})

    def apply_reports(self, key: tuple[int, int], reports: dict) -> None:
        """把单端点确认回读合并进协调器数据并立即推送（界面不等下一轮全量轮询）。"""
        data: StateMap = {k: dict(v) for k, v in (self.data or {}).items()}
        merged = dict(data.get(key) or {})
        merged.update(reports)
        data[key] = merged
        self.async_set_updated_data(data)

    def endpoint_name(self, profile: EndpointProfile) -> str:
        cloud_name = self.cloud_names.get(profile.key)
        if cloud_name:
            return cloud_name
        override = NAME_OVERRIDES.get(profile.key)
        if override:
            return override
        label = TYPE_LABELS.get(profile.dev_type, "设备")
        return f"{label}-{profile.dev_no}-{profile.dev_ch}"

    def supported_profiles(self, dev_types: set[int]) -> list[EndpointProfile]:
        return [
            p
            for p in self.profiles.values()
            if p.dev_type in dev_types and p.dev_type not in SKIP_TYPES
        ]
