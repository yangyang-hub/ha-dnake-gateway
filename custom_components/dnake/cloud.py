"""狄耐克云客户端（仅用于同步中文设备名）。

依据 APK 静态分析（STANDARD 变体“小狄管家”）：
- 登录：POST /smarthome/oauth/token，表单 grant_type=password_app，client_id/secret 硬编码于 APK。
- 业务接口：POST JSON {"cipher": AES/ECB/Base64}，key 为 32 字符口令的 UTF-8 字节（AES-256）；
  响应为明文 {code, msg, data}，成功码 "200"。
- 请求头：Authorization: {token_type} {access_token}，appOrigin: dnake。
本模块不依赖 Home Assistant，便于离线单测。口令/令牌不写日志。
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re

import aiohttp
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.padding import PKCS7

from .gateway import EndpointProfile

_LOGGER = logging.getLogger(__name__)

CLOUD_BASE = "https://home.dnake.com"
CLIENT_ID = "smarthome_android"
# 客户端密钥硬编码于官方 APK（HttpConfig.getClientParamInfo, STANDARD 包）；仅用于 OAuth 登录换 token。
CLIENT_SECRET = "Dnake@Android2022"
_AES_KEY = b"0a42f19954864f40a82fa853deaa24b0"  # 32 字节 UTF-8（非 hex 解码），见 APK AesUtils/CommonUtils.AES_KEY
APP_ORIGIN = "dnake"


class CloudError(Exception):
    """云端业务错误。"""


class CloudAuthError(CloudError):
    """云端登录失败或令牌失效。"""


def aes_encrypt(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    padder = PKCS7(128).padder()
    padded = padder.update(raw) + padder.finalize()
    encryptor = Cipher(algorithms.AES(_AES_KEY), modes.ECB()).encryptor()
    cipher = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(cipher).decode()


def _norm_ieee(value: str | None) -> str:
    return re.sub(r"[^0-9a-f]", "", str(value or "").lower())


def build_device_names(
    cloud_devices: list[dict],
    profiles: dict[tuple[int, int], EndpointProfile],
) -> tuple[dict[tuple[int, int], str], list[dict]]:
    """把云端逻辑设备（DeviceBean）按多种键映射到 LAN 端点 (devNo, devCh)。

    优先级：gatewayDeviceInfo.devNo/devCh > extraJson.devNo/devCh > ieeeAddr + devUid 尾号通道。
    返回 (names, unmatched_cloud_devices)。
    """
    by_ieee: dict[str, list[EndpointProfile]] = {}
    for p in profiles.values():
        key = _norm_ieee(getattr(p, "ieee_addr", ""))
        if key:
            by_ieee.setdefault(key, []).append(p)
    for group in by_ieee.values():
        group.sort(key=lambda p: p.dev_ch)

    names: dict[tuple[int, int], str] = {}
    unmatched: list[dict] = []
    for dev in cloud_devices:
        name = str(dev.get("devName") or "").strip()
        if not name:
            continue
        target: tuple[int, int] | None = None

        gdi = dev.get("gatewayDeviceInfo") or {}
        if isinstance(gdi, dict) and gdi.get("devNo") is not None:
            try:
                target = (int(gdi["devNo"]), int(gdi.get("devCh", 1)))
            except (TypeError, ValueError):
                target = None

        if target is None:
            extra = dev.get("extraJson")
            if isinstance(extra, str) and extra.strip().startswith("{"):
                try:
                    parsed = json.loads(extra)
                except json.JSONDecodeError:
                    parsed = {}
                if isinstance(parsed, dict) and parsed.get("devNo") is not None:
                    try:
                        target = (int(parsed["devNo"]), int(parsed.get("devCh", 1)))
                    except (TypeError, ValueError):
                        target = None

        if target is None:
            group = by_ieee.get(_norm_ieee(dev.get("ieeeAddr")), [])
            if group:
                suffix = re.search(r"(\d+)\s*$", str(dev.get("devUid") or ""))
                if suffix:
                    wanted_ch = int(suffix.group(1))
                    for p in group:
                        if p.dev_ch == wanted_ch:
                            target = p.key
                            break
                if target is None and len(group) == 1:
                    target = group[0].key

        if target is not None and target in profiles and target not in names:
            names[target] = name
        else:
            unmatched.append(dev)
    return names, unmatched


class DnakeCloudClient:
    def __init__(self, session: aiohttp.ClientSession, timeout: int = 15) -> None:
        self._session = session
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._access_token = ""
        self._token_type = "Bearer"

    async def login(self, username: str, password: str) -> None:
        form = {
            "grant_type": "password_app",
            "username": username,
            "password": password,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        }
        try:
            async with self._session.post(
                CLOUD_BASE + "/smarthome/oauth/token",
                data=form,
                headers={"appOrigin": APP_ORIGIN},
                timeout=self._timeout,
            ) as resp:
                body = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise CloudError(f"cloud login request failed: {err}") from err
        account = body
        if isinstance(body, dict) and isinstance(body.get("data"), dict):
            account = body["data"]
        token = account.get("access_token") if isinstance(account, dict) else None
        if not token:
            code = account.get("code") if isinstance(account, dict) else None
            msg = account.get("msg") if isinstance(account, dict) else None
            raise CloudAuthError(f"cloud login rejected (code={code}, msg={msg})")
        self._access_token = token
        self._token_type = account.get("token_type") or "Bearer"

    async def _call(self, path: str, payload: dict | None = None) -> object:
        if not self._access_token:
            raise CloudAuthError("cloud not logged in")
        headers = {
            "Authorization": f"{self._token_type} {self._access_token}",
            "appOrigin": APP_ORIGIN,
        }
        try:
            async with self._session.post(
                CLOUD_BASE + "/" + path.lstrip("/"),
                json={"cipher": aes_encrypt(payload or {})},
                headers=headers,
                timeout=self._timeout,
            ) as resp:
                body = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise CloudError(f"cloud request {path} failed: {err}") from err
        if not isinstance(body, dict):
            raise CloudError(f"cloud request {path} unexpected response")
        code = str(body.get("code"))
        if code == "21333":  # Login expired（APK 未登录探测实测）
            raise CloudAuthError(f"cloud token expired for {path}")
        if code != "200":
            raise CloudError(f"cloud request {path} failed code={code} msg={body.get('msg')}")
        return body.get("data")

    async def fetch_house_ids(self) -> list[int]:
        data = await self._call("smarthome/app/house/v1/listUserHouse", {})
        houses = data if isinstance(data, list) else []
        ids: list[int] = []
        for h in houses:
            if isinstance(h, dict):
                raw = h.get("houseId", h.get("id"))
                try:
                    ids.append(int(raw))
                except (TypeError, ValueError):
                    continue
        return ids

    async def fetch_device_names(
        self,
        username: str,
        password: str,
        profiles: dict[tuple[int, int], EndpointProfile],
    ) -> dict[tuple[int, int], str]:
        await self.login(username, password)
        names: dict[tuple[int, int], str] = {}
        for house_id in await self.fetch_house_ids():
            data = await self._call(
                "smarthome/app/device/v1/listDevice", {"houseId": house_id}
            )
            devices = data if isinstance(data, list) else []
            house_names, unmatched = build_device_names(devices, profiles)
            for k, v in house_names.items():
                names.setdefault(k, v)
            if unmatched:
                _LOGGER.debug(
                    "cloud name mapping unmatched %d/%d devices (house=%s)",
                    len(unmatched), len(devices), house_id,
                )
            if names:
                break
        _LOGGER.info("cloud device names synced: %d", len(names))
        return names
