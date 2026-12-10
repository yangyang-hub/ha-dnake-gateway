"""数据协调器：集中轮询全量状态，并缓存设备定义与场景清单。"""
from __future__ import annotations

import logging
import re
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.area_registry import async_get as async_get_area_registry
from homeassistant.helpers.entity_registry import (
    async_entries_for_config_entry,
    async_get as async_get_entity_registry,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .cloud import CloudError, DnakeCloudClient, find_area_name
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

# 实体 unique_id 形如 dnake_<种类>_<devNo>_<devCh>，末两段数字即端点键
_UNIQUE_ID_RE = re.compile(r"^dnake_.+_(\d+)_(\d+)$")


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
        self.cloud_rooms: dict[tuple[int, int], str] = {}
        self.cloud_areas_updated = 0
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
        """可选：用小狄云账号同步中文设备名与房间划分。

        失败只降级为编号名/不建区域，不阻塞 LAN 实体。
        """
        creds = self.cloud_credentials
        if not creds:
            return
        client = DnakeCloudClient(async_get_clientsession(self.hass))
        try:
            self.cloud_names, self.cloud_rooms = await client.fetch_names_and_rooms(
                creds[0], creds[1], self.profiles
            )
            self.cloud_error = None
        except CloudError as err:
            self.cloud_names = {}
            self.cloud_rooms = {}
            self.cloud_error = str(err)
            _LOGGER.warning("cloud name sync failed (fallback to local names): %s", err)

    def sync_cloud_areas(self) -> int:
        """按云端房间划分创建区域并归类本条目实体（在平台实体登记后调用）。

        已有同名或同后缀（带房屋名前缀）的区域直接复用；云端房间为准，未同步到
        房间的实体保持原区域。失败只告警不阻塞集成运行，计数可从诊断查看。
        """
        if not self.cloud_rooms:
            return 0
        try:
            area_reg = async_get_area_registry(self.hass)
            ent_reg = async_get_entity_registry(self.hass)
            existing = {a.name: a for a in area_reg.async_list_areas()}
            area_id_by_room: dict[str, str] = {}
            changed = 0
            for entry in async_entries_for_config_entry(ent_reg, self.entry.entry_id):
                match = _UNIQUE_ID_RE.match(entry.unique_id or "")
                if not match:
                    continue
                room = self.cloud_rooms.get((int(match.group(1)), int(match.group(2))))
                if not room:
                    continue
                area_id = area_id_by_room.get(room)
                if area_id is None:
                    matched = find_area_name(room, existing)
                    area = (
                        existing[matched]
                        if matched
                        else area_reg.async_get_or_create(room)
                    )
                    existing[area.name] = area
                    area_id = area.id
                    area_id_by_room[room] = area_id
                if entry.area_id != area_id:
                    ent_reg.async_update_entity(entry.entity_id, area_id=area_id)
                    changed += 1
            self.cloud_areas_updated = changed
            if changed:
                _LOGGER.info(
                    "cloud rooms synced: %d entities assigned to areas", changed
                )
            return changed
        except Exception as err:  # noqa: BLE001 - 区域同步是增强项，失败不得拖垮集成
            _LOGGER.warning("cloud area sync failed: %s", err)
            return 0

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
