"""实体基类：统一 DeviceInfo（网关为父设备，物理设备为子设备）与命名。"""
from __future__ import annotations

from collections.abc import Callable

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CTRL_CONFIRM_INTERVAL, CTRL_CONFIRM_TIMEOUT, DOMAIN
from .coordinator import DnakeCoordinator
from .gateway import EndpointProfile, GatewayError


class DnakeEntity(CoordinatorEntity[DnakeCoordinator]):
    # 实体名独立完整呈现（设备名仅作设备登记名，不拼进实体名）
    _attr_has_entity_name = False

    def __init__(
        self,
        coordinator: DnakeCoordinator,
        profile: EndpointProfile,
        platform_pfx: str,
    ) -> None:
        super().__init__(coordinator)
        self._profile = profile
        self._attr_unique_id = (
            f"dnake_{platform_pfx}_{profile.dev_no}_{profile.dev_ch}"
        )
        self._attr_name = coordinator.endpoint_name(profile)

    @property
    def profile(self) -> EndpointProfile:
        return self._profile

    @property
    def reports(self) -> dict:
        return self.coordinator.state_of(self._profile.dev_no, self._profile.dev_ch)

    async def _async_ctrl_onoff(
        self, on: bool, label: str, matches: Callable[[dict], bool]
    ) -> None:
        """开关类控制：下发 On/Off 后等网关缓存翻转（matches 判定），再推送界面。

        网关 reports 由子设备上报更新，控制返回时缓存可能仍为旧值；不等翻转就
        全量刷新会把 HA 状态翻回旧值（实测滞后数秒，界面“弹回”后自愈）。
        确认超时则走全量刷新，由下一轮轮询纠正。
        """
        p = self._profile
        try:
            if on:
                await self.coordinator.client.turn_on(p.dev_no, p.dev_ch)
            else:
                await self.coordinator.client.turn_off(p.dev_no, p.dev_ch)
        except GatewayError as err:
            raise HomeAssistantError(f"{label}控制失败: {err}") from err
        reports = await self.coordinator.client.wait_for_state(
            p.dev_no,
            p.dev_ch,
            p.dev_type,
            matches,
            timeout=CTRL_CONFIRM_TIMEOUT,
            interval=CTRL_CONFIRM_INTERVAL,
        )
        if reports is not None:
            self.coordinator.apply_reports(p.key, reports)
        else:
            await self.coordinator.async_request_refresh()

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, f"dev{self._profile.dev_no}")},
            name=self._profile.model_id or f"设备 {self._profile.dev_no}",
            manufacturer="DNake",
            model=self._profile.model_id or None,
            via_device_id=self.coordinator.gateway_device_id,
        )

    @property
    def gateway_device_info(self) -> DeviceInfo:
        info = self.coordinator.client.info
        return DeviceInfo(
            identifiers={(DOMAIN, f"gateway_{info.get('udid', 'unknown')}")},
            name="DNake 智能家居网关",
            manufacturer="DNake",
            model=str(info.get("sdkVersion") or "SmartHomeGateway"),
        )
