"""DNake 网关局域网协议客户端（纯协议层，不依赖 Home Assistant，便于独立测试）。

协议要点（本机固件 Z-GT-S01 V3.0.7 实测，8080 端口）：
- GET  /smart/iot.info                 -> {devIotName, gwIotName, udid, sdkVersion, ...}（Basic Auth）
- POST /route.cgi?api=request          -> 信封 {fromDev, toDev, data:{uuid, action, ...}}
    action=readDev, fields=state|profile, scope=all, index=分页页码（0 起，响应含 pageNo/totalPage）
    action=readScene, scope=all        -> sceneList
    action=ctrlDev, cmd=On|Off|Stop|GotoLiftPercent|AirCondition|AirHeater|AirFresh + 字段直填
- 成功判据 result=="ok"；失败 result=="no" + errno（103=命令/参数不被受理）。
- 单条写约 2 秒内回读稳定，快速连发会因网关队列延迟互相覆盖，故全部路由请求串行化。
"""
from __future__ import annotations

import asyncio
import base64
import logging
import time
import uuid
from dataclasses import dataclass, field

import aiohttp

_LOGGER = logging.getLogger(__name__)


class GatewayError(Exception):
    """网关返回业务错误（result != ok）。"""


class GatewayAuthError(GatewayError):
    """HTTP 401，账密错误。"""


class GatewayConnectionError(GatewayError):
    """连接/超时/非 JSON 响应。"""


@dataclass
class EndpointProfile:
    """一个可寻址端点（物理设备的一个通道）。"""

    dev_no: int
    dev_ch: int
    dev_type: int
    product_id: int | None = None
    ieee_addr: str = ""
    model_id: str = ""
    bus_type: int | None = None
    reports_profiles: dict = field(default_factory=dict)

    @property
    def key(self) -> tuple[int, int]:
        return (self.dev_no, self.dev_ch)


class GatewayClient:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        username: str,
        password: str,
        timeout: int = 15,
    ) -> None:
        self._session = session
        self._base = f"http://{host}:{port}"
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self._headers = {"Authorization": f"Basic {token}"}
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._lock = asyncio.Lock()
        self.info: dict = {}
        self._from_dev = ""
        self._to_dev = ""

    # ---- 基础请求 -------------------------------------------------------
    async def _get_json(self, path: str) -> dict:
        try:
            async with self._session.get(
                self._base + path, headers=self._headers, timeout=self._timeout
            ) as resp:
                if resp.status == 401:
                    raise GatewayAuthError("gateway auth failed (401)")
                if resp.status != 200:
                    raise GatewayConnectionError(f"GET {path} -> HTTP {resp.status}")
                return await resp.json(content_type=None)
        except GatewayError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise GatewayConnectionError(str(err)) from err

    async def _route(self, data: dict) -> dict:
        """发送一条 route 信封请求（自动注入 uuid 与 from/to），返回解包后的响应。"""
        if not self._from_dev:
            await self.get_iot_info()
        payload_data = dict(data)
        payload_data.setdefault("uuid", uuid.uuid4().hex)
        payload = {"fromDev": self._from_dev, "toDev": self._to_dev, "data": payload_data}
        async with self._lock:
            try:
                async with self._session.post(
                    self._base + "/route.cgi?api=request",
                    json=payload,
                    headers=self._headers,
                    timeout=self._timeout,
                ) as resp:
                    if resp.status == 401:
                        raise GatewayAuthError("gateway auth failed (401)")
                    if resp.status != 200:
                        raise GatewayConnectionError(f"route -> HTTP {resp.status}")
                    body = await resp.json(content_type=None)
            except GatewayError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                raise GatewayConnectionError(str(err)) from err
        # 网关 Web UI 的 request_json 会解包 resp.data；本固件直读响应在顶层，两种都兼容。
        inner = body.get("data") if isinstance(body, dict) else None
        if isinstance(inner, dict) and ("devList" in inner or "result" in inner):
            return inner
        return body

    @staticmethod
    def _require_ok(resp: dict, what: str) -> dict:
        if resp.get("result") not in (None, "ok"):
            raise GatewayError(f"{what} rejected: errno={resp.get('errno')} resp={resp!r}")
        return resp

    # ---- 查询 -----------------------------------------------------------
    async def get_iot_info(self) -> dict:
        info = await self._get_json("/smart/iot.info")
        self.info = info
        self._from_dev = info.get("devIotName", "")
        self._to_dev = info.get("gwIotName", "")
        if not self._from_dev or not self._to_dev:
            raise GatewayConnectionError(f"iot.info missing device names: {sorted(info)}")
        return info

    async def _read_dev_all(self, fields: str) -> list[dict]:
        """分页拉取 readDev 全量（fields=state 或 profile）。"""
        merged: list[dict] = []
        index = 0
        while True:
            resp = await self._route(
                {"action": "readDev", "fields": fields, "scope": "all", "index": index}
            )
            self._require_ok(resp, f"readDev({fields})")
            merged.extend(resp.get("devList") or [])
            page_no = resp.get("pageNo", 1)
            total_page = resp.get("totalPage", 1)
            if not isinstance(total_page, int) or page_no >= total_page or index > 50:
                break
            index += 1
        return merged

    async def fetch_states(self) -> dict[tuple[int, int], dict]:
        """全量状态：{(devNo, devCh): reports}。"""
        dev_list = await self._read_dev_all("state")
        return {
            (int(d["devNo"]), int(d["devCh"])): dict(d.get("reports") or {})
            for d in dev_list
            if "devNo" in d and "devCh" in d
        }

    async def fetch_profiles(self) -> list[EndpointProfile]:
        """全量设备定义（物理设备×通道展开为端点）。"""
        dev_list = await self._read_dev_all("profile")
        endpoints: list[EndpointProfile] = []
        for dev in dev_list:
            dev_no = int(dev.get("devNo", 0))
            for ch in dev.get("chList") or []:
                endpoints.append(
                    EndpointProfile(
                        dev_no=dev_no,
                        dev_ch=int(ch.get("devCh", 0)),
                        dev_type=int(ch.get("devType", 0)),
                        product_id=ch.get("productId") or dev.get("productId"),
                        ieee_addr=str(dev.get("ieeeAddr") or ""),
                        model_id=str(dev.get("modelId") or ""),
                        bus_type=dev.get("busType"),
                        reports_profiles=dict(ch.get("reportsProfiles") or {}),
                    )
                )
        return endpoints

    async def fetch_scenes(self) -> list[dict]:
        resp = await self._route({"action": "readScene", "scope": "all"})
        self._require_ok(resp, "readScene")
        return list(resp.get("sceneList") or [])

    async def read_single_state(self, dev_no: int, dev_ch: int, dev_type: int) -> dict:
        resp = await self._route(
            {"action": "readDev", "devNo": dev_no, "devCh": dev_ch, "devType": dev_type}
        )
        self._require_ok(resp, "readDev(single)")
        return dict(resp.get("reports") or {})

    async def wait_for_state(
        self,
        dev_no: int,
        dev_ch: int,
        dev_type: int,
        predicate,
        timeout: float = 15.0,
        interval: float = 1.0,
    ) -> dict | None:
        """控制后轮询单端点回读，直到 predicate(reports) 为真或超时（返回 None）。

        网关 reports 是子设备上报后才更新的缓存：继电器已动作但缓存仍为旧值时
        立即全量刷新会把界面翻回旧状态，故控制方应等缓存翻转后再刷新。
        """
        deadline = time.monotonic() + timeout
        while True:
            try:
                reports = await self.read_single_state(dev_no, dev_ch, dev_type)
                if predicate(reports):
                    return reports
            except GatewayAuthError:
                raise
            except GatewayError:
                pass  # 瞬时失败继续等，超时后由上层走全量刷新兜底
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            await asyncio.sleep(min(interval, remaining))

    # ---- 控制（网关原生字段直填方言）------------------------------------
    async def ctrl_dev(self, dev_no: int, dev_ch: int, **fields) -> None:
        data = {"action": "ctrlDev", "devNo": dev_no, "devCh": dev_ch}
        data.update(fields)
        resp = await self._route(data)
        self._require_ok(resp, f"ctrlDev{fields}")

    async def turn_on(self, dev_no: int, dev_ch: int) -> None:
        await self.ctrl_dev(dev_no, dev_ch, cmd="On")

    async def turn_off(self, dev_no: int, dev_ch: int) -> None:
        await self.ctrl_dev(dev_no, dev_ch, cmd="Off")

    async def cover_stop(self, dev_no: int, dev_ch: int) -> None:
        await self.ctrl_dev(dev_no, dev_ch, cmd="Stop")

    async def cover_set_percent(self, dev_no: int, dev_ch: int, percent: int) -> None:
        await self.ctrl_dev(
            dev_no, dev_ch, cmd="GotoLiftPercent", liftPercent=int(percent)
        )

    async def air_condition(self, dev_no: int, dev_ch: int, **fields) -> None:
        """空调：字段直填 powerOn(0/1)/airMode/temp(百分之一度)/windSpeed/airSwing/airLoop。"""
        await self.ctrl_dev(dev_no, dev_ch, cmd="AirCondition", **fields)

    async def air_heater(self, dev_no: int, dev_ch: int, **fields) -> None:
        """地暖：字段直填 powerOn(0/1)/temp(百分之一度)。"""
        await self.ctrl_dev(dev_no, dev_ch, cmd="AirHeater", **fields)

    async def air_fresh(self, dev_no: int, dev_ch: int, **fields) -> None:
        """新风：字段直填 powerOn(0/1)/windSpeed。"""
        await self.ctrl_dev(dev_no, dev_ch, cmd="AirFresh", **fields)

    async def ctrl_scene(self, scene_no: int) -> None:
        """场景触发。尚未实测：网关 Web UI 在信封层额外带 httptimeout=18，Phase 2 实测时补。"""
        data = {"action": "ctrlScene", "sceneNo": int(scene_no)}
        resp = await self._route(data)
        self._require_ok(resp, "ctrlScene")
