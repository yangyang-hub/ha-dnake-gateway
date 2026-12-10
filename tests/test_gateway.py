"""GatewayClient 单元测试（假会话，脱敏夹具形态与真实网关响应一致）。

运行：python3 tests/test_gateway.py -v
（aiohttp 在 HA 运行时内置；本地测试需自备 aiohttp。）
"""
import asyncio
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "custom_components"))

# 按文件直接加载协议模块，绕开包 __init__ 对 homeassistant 的依赖（HA 运行时无此问题）
import importlib.util as _ilu  # noqa: E402

_spec = _ilu.spec_from_file_location(
    "dnake_gateway_under_test",
    Path(__file__).resolve().parent.parent / "custom_components" / "dnake" / "gateway.py",
)
_mod = _ilu.module_from_spec(_spec)
sys.modules[_spec.name] = _mod
_spec.loader.exec_module(_mod)
GatewayAuthError = _mod.GatewayAuthError
GatewayClient = _mod.GatewayClient
GatewayError = _mod.GatewayError


class FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload

    async def json(self, content_type=None):
        return self._payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    """按请求顺序回放预设响应，并记录发出的报文。"""

    def __init__(self, responses):
        self._responses = list(responses)
        self.sent = []

    def _next(self, kind, url, **kwargs):
        self.sent.append((kind, url, kwargs))
        if not self._responses:
            raise AssertionError(f"unexpected {kind} {url}")
        return FakeResponse(*self._responses.pop(0))

    def get(self, url, **kwargs):
        return self._next("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self._next("POST", url, **kwargs)


IOT_INFO = {
    "devIotName": "a_testdev",
    "gwIotName": "g_testgw",
    "udid": "deadbeef",
    "sdkVersion": "Z-GT-S01_V3.0.7_20250806",
}

PROFILE_PAGE = {
    "pageNo": 1,
    "totalPage": 1,
    "result": "ok",
    "devList": [
        {
            "devNo": 23,
            "modelId": "HA-CBIOV2-MG21C",
            "busType": 2,
            "chList": [
                {"devCh": 1, "devType": 256, "reports": ["state"]},
                {"devCh": 3, "devType": 256, "reports": ["state"]},
            ],
        }
    ],
}


def make_client(responses):
    session = FakeSession(responses)
    return GatewayClient(session, "192.0.2.1", 8080, "admin", "x"), session


class TestGatewayClient(unittest.IsolatedAsyncioTestCase):
    async def test_get_iot_info_and_profiles(self):
        client, session = make_client([(200, IOT_INFO), (200, PROFILE_PAGE)])
        await client.get_iot_info()
        profiles = await client.fetch_profiles()
        self.assertEqual([p.key for p in profiles], [(23, 1), (23, 3)])
        self.assertTrue(all(p.dev_type == 256 for p in profiles))
        self.assertEqual(session.sent[0][1], "http://192.0.2.1:8080/smart/iot.info")
        route_payload = session.sent[1][2]["json"]
        self.assertEqual(route_payload["fromDev"], "a_testdev")
        self.assertEqual(route_payload["toDev"], "g_testgw")
        self.assertEqual(route_payload["data"]["action"], "readDev")
        self.assertIn("uuid", route_payload["data"])

    async def test_fetch_states_pagination(self):
        page1 = {"pageNo": 1, "totalPage": 2, "result": "ok",
                 "devList": [{"devNo": 23, "devCh": 1, "devType": 256, "reports": {"state": 1}}]}
        page2 = {"pageNo": 2, "totalPage": 2, "result": "ok",
                 "devList": [{"devNo": 23, "devCh": 3, "devType": 256, "reports": {"state": 0}}]}
        client, _ = make_client([(200, IOT_INFO), (200, page1), (200, page2)])
        await client.get_iot_info()
        states = await client.fetch_states()
        self.assertEqual(states, {(23, 1): {"state": 1}, (23, 3): {"state": 0}})

    async def test_turn_on_uses_native_dialect(self):
        client, session = make_client([(200, IOT_INFO), (200, {"result": "ok"})])
        await client.get_iot_info()
        await client.turn_on(23, 1)
        data = session.sent[1][2]["json"]["data"]
        self.assertEqual(data["action"], "ctrlDev")
        self.assertEqual(data["cmd"], "On")  # 本机固件只受理大写 On/Off

    async def test_air_condition_direct_fields(self):
        client, session = make_client([(200, IOT_INFO), (200, {"result": "ok"})])
        await client.get_iot_info()
        await client.air_condition(35, 3, temp=2400, windSpeed=2)
        data = session.sent[1][2]["json"]["data"]
        self.assertEqual(data["cmd"], "AirCondition")
        self.assertEqual(data["temp"], 2400)
        self.assertEqual(data["windSpeed"], 2)
        self.assertNotIn("oper", data)

    async def test_rejected_errno_raises(self):
        client, _ = make_client([(200, IOT_INFO), (200, {"result": "no", "errno": 103})])
        await client.get_iot_info()
        with self.assertRaises(GatewayError):
            await client.turn_on(23, 1)

    async def test_ctrl_scene_payload(self):
        client, session = make_client([(200, IOT_INFO), (200, {"result": "ok"})])
        await client.get_iot_info()
        await client.ctrl_scene(3)
        data = session.sent[1][2]["json"]["data"]
        self.assertEqual(data["action"], "ctrlScene")
        self.assertEqual(data["sceneNo"], 3)

    async def test_wait_for_state_until_cache_flips(self):
        # 网关缓存滞后：前两次回读仍为旧值 1，第三次翻到期望 0
        stale = (200, {"result": "ok", "reports": {"state": 1}})
        fresh = (200, {"result": "ok", "reports": {"state": 0}})
        client, session = make_client([(200, IOT_INFO), stale, stale, fresh])
        await client.get_iot_info()
        reports = await client.wait_for_state(
            23, 1, 256, lambda r: r.get("state") == 0, timeout=5, interval=0
        )
        self.assertEqual(reports, {"state": 0})
        self.assertEqual(len(session.sent), 4)  # iot.info + 3 次单点回读

    async def test_wait_for_state_timeout_returns_none(self):
        stale = (200, {"result": "ok", "reports": {"state": 1}})
        client, _ = make_client([(200, IOT_INFO), stale])
        await client.get_iot_info()
        reports = await client.wait_for_state(
            23, 1, 256, lambda r: r.get("state") == 0, timeout=0, interval=0
        )
        self.assertIsNone(reports)

    async def test_auth_error(self):
        client, _ = make_client([(401, {})])
        with self.assertRaises(GatewayAuthError):
            await client.get_iot_info()


if __name__ == "__main__":
    unittest.main()
