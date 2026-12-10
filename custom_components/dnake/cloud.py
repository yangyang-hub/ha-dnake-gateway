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


def _ieee_groups(
    profiles: dict[tuple[int, int], EndpointProfile],
) -> dict[str, list[EndpointProfile]]:
    by_ieee: dict[str, list[EndpointProfile]] = {}
    for p in profiles.values():
        key = _norm_ieee(getattr(p, "ieee_addr", ""))
        if key:
            by_ieee.setdefault(key, []).append(p)
    for group in by_ieee.values():
        group.sort(key=lambda p: p.dev_ch)
    return by_ieee


def _endpoint_for_device(
    dev: dict,
    by_ieee: dict[str, list[EndpointProfile]],
) -> tuple[int, int] | None:
    """云端逻辑设备（DeviceBean）-> LAN 端点键。

    优先级：gatewayDeviceInfo.devNo/devCh > extraJson.devNo/devCh > ieeeAddr + devUid 尾号通道。
    """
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
    return target


def build_device_names(
    cloud_devices: list[dict],
    profiles: dict[tuple[int, int], EndpointProfile],
) -> tuple[dict[tuple[int, int], str], list[dict]]:
    """把云端逻辑设备映射到 LAN 端点并取中文名。返回 (names, unmatched_cloud_devices)。"""
    by_ieee = _ieee_groups(profiles)
    names: dict[tuple[int, int], str] = {}
    unmatched: list[dict] = []
    for dev in cloud_devices:
        name = str(dev.get("devName") or "").strip()
        if not name:
            continue
        target = _endpoint_for_device(dev, by_ieee)
        if target is not None and target in profiles and target not in names:
            names[target] = name
        else:
            unmatched.append(dev)
    return names, unmatched


def build_zone_index(house_info: object) -> dict[str, str]:
    """houseInfo 响应 -> {zoneUid: 区域显示名}。

    小狄层级为 房屋 -> Floor（楼层，floorName） -> Zone（房间，zoneName），
    DeviceBean 以 zoneUid 归属房间。zoneList 可能在顶层，也可能嵌套在每层
    floorList[].zoneList 里，两处都收。同一房间名跨楼层时用「楼层名 房间名」区分。
    """
    if not isinstance(house_info, dict):
        return {}
    for key in ("houseInfo", "data"):
        nested = house_info.get(key)
        if isinstance(nested, dict) and ("floorList" in nested or "zoneList" in nested):
            house_info = nested
            break

    floor_names: dict[str, str] = {}
    zones: dict[str, tuple[str, str]] = {}

    def add_zone(zone: object, floor_uid: str = "") -> None:
        if not isinstance(zone, dict):
            return
        uid = str(zone.get("zoneUid") or "").strip()
        name = str(zone.get("zoneName") or "").strip()
        if uid and name and uid not in zones:
            zones[uid] = (name, str(zone.get("floorUid") or floor_uid or ""))

    for floor in house_info.get("floorList") or []:
        if not isinstance(floor, dict):
            continue
        floor_uid = str(floor.get("floorUid") or "")
        floor_name = str(floor.get("floorName") or "").strip()
        if floor_uid and floor_name:
            floor_names[floor_uid] = floor_name
        for zone in floor.get("zoneList") or []:
            add_zone(zone, floor_uid)
    for zone in house_info.get("zoneList") or []:
        add_zone(zone)

    floors_by_name: dict[str, set[str]] = {}
    for name, floor_uid in zones.values():
        floors_by_name.setdefault(name, set()).add(floor_uid)
    return {
        uid: (
            f"{floor_names[fuid]} {name}"
            if len(floors_by_name[name]) > 1 and floor_names.get(fuid)
            else name
        )
        for uid, (name, fuid) in zones.items()
    }


def build_device_rooms(
    cloud_devices: list[dict],
    profiles: dict[tuple[int, int], EndpointProfile],
    zones_by_uid: dict[str, str],
) -> dict[tuple[int, int], str]:
    """按 DeviceBean.zoneUid 把设备映射到房间名（端点映射策略同设备名）。"""
    if not zones_by_uid:
        return {}
    by_ieee = _ieee_groups(profiles)
    rooms: dict[tuple[int, int], str] = {}
    for dev in cloud_devices:
        room = zones_by_uid.get(str(dev.get("zoneUid") or "").strip())
        if not room:
            continue
        target = _endpoint_for_device(dev, by_ieee)
        if target is not None and target in profiles and target not in rooms:
            rooms[target] = room
    return rooms


def find_area_name(room_name: str, existing_names) -> str | None:
    """在已有区域名中找与云端房间名匹配者。

    精确同名优先；其次匹配以「 房间名」结尾的带前缀区域名（如用户按房屋名前缀
    建的区域），多命中取最短名。无匹配返回 None（由调用方创建新区域）。
    """
    names = list(existing_names)
    if room_name in names:
        return room_name
    suffix = [n for n in names if n.endswith(" " + room_name)]
    if not suffix:
        return None
    return sorted(suffix, key=lambda n: (len(n), n))[0]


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

    async def fetch_house_info(self, house_id: int) -> dict:
        """房屋详情（HouseInfo：floorList/zoneList），失败抛 CloudError 由调用方降级。"""
        data = await self._call(
            "smarthome/app/house/v1/houseInfo", {"houseId": house_id}
        )
        return data if isinstance(data, dict) else {}

    async def fetch_names_and_rooms(
        self,
        username: str,
        password: str,
        profiles: dict[tuple[int, int], EndpointProfile],
    ) -> tuple[dict[tuple[int, int], str], dict[tuple[int, int], str]]:
        """同步设备中文名与房间划分（DeviceBean.zoneUid -> Zone）。

        房间拉取失败只降级为空映射，不影响已同步的中文名。
        """
        await self.login(username, password)
        names: dict[tuple[int, int], str] = {}
        rooms: dict[tuple[int, int], str] = {}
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
                try:
                    zones = build_zone_index(await self.fetch_house_info(house_id))
                    rooms = build_device_rooms(devices, profiles, zones)
                except CloudError as err:
                    _LOGGER.warning("cloud room sync failed (names kept): %s", err)
                break
        _LOGGER.info(
            "cloud device names synced: %d, rooms synced: %d", len(names), len(rooms)
        )
        return names, rooms

    async def fetch_device_names(
        self,
        username: str,
        password: str,
        profiles: dict[tuple[int, int], EndpointProfile],
    ) -> dict[tuple[int, int], str]:
        """兼容旧调用：只取中文名。"""
        names, _rooms = await self.fetch_names_and_rooms(username, password, profiles)
        return names
