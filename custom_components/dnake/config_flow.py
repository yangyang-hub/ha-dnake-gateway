"""配置流：建流时实测网关（iot.info + 设备表可读才算通过），401 走重新认证。"""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .cloud import CloudAuthError, CloudError, DnakeCloudClient
from .const import (
    CONF_CLOUD_PASSWORD,
    CONF_CLOUD_USERNAME,
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .gateway import GatewayAuthError, GatewayClient, GatewayConnectionError

_LOGGER = logging.getLogger(__name__)


async def _validate(hass, data: dict[str, Any]) -> dict:
    client = GatewayClient(
        async_get_clientsession(hass),
        host=data[CONF_HOST],
        port=data.get(CONF_PORT, DEFAULT_PORT),
        username=data["username"],
        password=data["password"],
    )
    info = await client.get_iot_info()
    await client.fetch_profiles()  # 能读设备表才算鉴权与协议都通
    return info


async def _validate_cloud(hass, username: str, password: str) -> str | None:
    """云账号预检：返回 'auth'（账密错）/ 'conn'（网络问题）/ None（通过）。"""
    client = DnakeCloudClient(async_get_clientsession(hass))
    try:
        await client.login(username, password)
        await client.fetch_house_ids()
    except CloudAuthError:
        return "auth"
    except CloudError as err:
        _LOGGER.warning("cloud precheck failed (non-fatal): %s", err)
        return "conn"
    return None


def _schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): int,
            vol.Required("username", default=defaults.get("username", "admin")): str,
            vol.Required("password", default=defaults.get("password", "")): str,
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): vol.All(int, vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)),
            vol.Optional(
                CONF_CLOUD_USERNAME, default=defaults.get(CONF_CLOUD_USERNAME, "")
            ): str,
            vol.Optional(
                CONF_CLOUD_PASSWORD, default=defaults.get(CONF_CLOUD_PASSWORD, "")
            ): str,
        }
    )


class DNakeConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                info = await _validate(self.hass, user_input)
            except GatewayAuthError:
                errors["base"] = "invalid_auth"
            except GatewayConnectionError:
                errors["base"] = "cannot_connect"
            else:
                cloud_user = str(user_input.get(CONF_CLOUD_USERNAME) or "").strip()
                cloud_pass = str(user_input.get(CONF_CLOUD_PASSWORD) or "")
                if cloud_user and cloud_pass:
                    cloud_err = await _validate_cloud(self.hass, cloud_user, cloud_pass)
                    if cloud_err == "auth":
                        errors["base"] = "cloud_invalid_auth"
                if not errors:
                    await self.async_set_unique_id(info.get("gwIotName") or user_input[CONF_HOST])
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title="DNake 网关", data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input or {}), errors=errors
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        reauth_entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**reauth_entry.data, **user_input}
            try:
                await _validate(self.hass, data)
            except GatewayAuthError:
                errors["base"] = "invalid_auth"
            except GatewayConnectionError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(reauth_entry, data_updates=data)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required("password", default=""): str,
                    vol.Optional("username", default=reauth_entry.data.get("username", "admin")): str,
                },
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> DNakeOptionsFlow:
        return DNakeOptionsFlow()


class DNakeOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        merged = {**self.config_entry.data, **self.config_entry.options}
        current = merged.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(
                        int, vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)
                    ),
                    vol.Optional(
                        CONF_CLOUD_USERNAME,
                        default=merged.get(CONF_CLOUD_USERNAME, ""),
                    ): str,
                    vol.Optional(
                        CONF_CLOUD_PASSWORD,
                        default=merged.get(CONF_CLOUD_PASSWORD, ""),
                    ): str,
                }
            ),
        )
