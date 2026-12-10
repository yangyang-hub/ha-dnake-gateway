"""实体基类：统一 DeviceInfo（网关为父设备，物理设备为子设备）与命名。"""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DnakeCoordinator
from .gateway import EndpointProfile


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
