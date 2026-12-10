"""云客户端单测：登录表单、AES 请求体、设备名映射策略（假会话）。

运行：python3 tests/test_cloud.py -v
（aiohttp/cryptography 在 HA 运行时内置；本地测试需自备同名依赖。）
"""
import base64
import json
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = ROOT / "custom_components" / "dnake"

# 在无 HA 环境下按模块文件加载 dnake.gateway / dnake.cloud（绕开包 __init__ 的 HA 依赖）
import importlib.util as _ilu  # noqa: E402

_pkg = types.ModuleType("dnake")
_pkg.__path__ = [str(PKG_DIR)]
sys.modules["dnake"] = _pkg


def _load(name: str, filename: str):
    spec = _ilu.spec_from_file_location(name, PKG_DIR / filename)
    mod = _ilu.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_gateway = _load("dnake.gateway", "gateway.py")
_cloud = _load("dnake.cloud", "cloud.py")

EndpointProfile = _gateway.EndpointProfile
build_device_names = _cloud.build_device_names
DnakeCloudClient = _cloud.DnakeCloudClient
CloudAuthError = _cloud.CloudAuthError
aes_encrypt = _cloud.aes_encrypt
_AES_KEY = _cloud._AES_KEY


def aes_decrypt(cipher_b64: str) -> dict:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.padding import PKCS7

    raw = base64.b64decode(cipher_b64)
    dec = Cipher(algorithms.AES(_AES_KEY), modes.ECB()).decryptor()
    padded = dec.update(raw) + dec.finalize()
    unpadder = PKCS7(128).unpadder()
    plain = unpadder.update(padded) + unpadder.finalize()
    return json.loads(plain.decode("utf-8"))


class FakeResp:
    def __init__(self, payload, status=200):
        self._p = payload
        self.status = status

    async def json(self, content_type=None):
        return self._p

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeSession:
    def __init__(self, responses):
        self._res = list(responses)
        self.sent = []

    def post(self, url, **kwargs):
        self.sent.append((url, kwargs))
        if not self._res:
            raise AssertionError(f"unexpected POST {url}")
        return FakeResp(self._res.pop(0))

    def get(self, url, **kwargs):  # pragma: no cover
        raise AssertionError("cloud client should not GET")


def profile(no, ch, typ, ieee=""):
    return EndpointProfile(
        dev_no=no, dev_ch=ch, dev_type=typ, ieee_addr=ieee, model_id="HA-CBIOV2-MG21C"
    )


class TestNameMapping(unittest.TestCase):
    def test_gateway_device_info_mapping(self):
        profiles = {(30, 3): profile(30, 3, 256), (23, 1): profile(23, 1, 256)}
        devices = [
            {"devName": "过道灯", "devType": "256",
             "gatewayDeviceInfo": {"devNo": 30, "devCh": 3}},
            {"devName": "示例客厅灯", "devType": "256",
             "gatewayDeviceInfo": {"devNo": 23, "devCh": 1}},
        ]
        names, unmatched = build_device_names(devices, profiles)
        self.assertEqual(names, {(30, 3): "过道灯", (23, 1): "示例客厅灯"})
        self.assertEqual(unmatched, [])

    def test_ieee_and_uid_suffix_fallback(self):
        profiles = {
            (7, 1): profile(7, 1, 256, ieee="00124b0001234567"),
            (7, 2): profile(7, 2, 256, ieee="00124b0001234567"),
        }
        devices = [
            {"devName": "灯A", "ieeeAddr": "0012:4B00:0123:4567", "devUid": "dev-2"},
        ]
        names, unmatched = build_device_names(devices, profiles)
        self.assertEqual(names, {(7, 2): "灯A"})

    def test_extra_json_fallback(self):
        profiles = {(9, 2): profile(9, 2, 256)}
        devices = [
            {"devName": "玄关示例灯", "extraJson": json.dumps({"devNo": 9, "devCh": 2})},
        ]
        names, _ = build_device_names(devices, profiles)
        self.assertEqual(names, {(9, 2): "玄关示例灯"})


class TestCloudClient(unittest.IsolatedAsyncioTestCase):
    async def test_login_form_and_call_cipher(self):
        session = FakeSession([
            {"access_token": "tok123", "token_type": "Bearer", "refresh_token": "r"},
            {"code": "200", "msg": "ok", "data": [{"houseId": 42}]},
            {"code": "200", "msg": "ok", "data": [
                {"devName": "过道灯", "gatewayDeviceInfo": {"devNo": 30, "devCh": 3}}
            ]},
        ])
        client = DnakeCloudClient(session)
        profiles = {(30, 3): profile(30, 3, 256)}
        names = await client.fetch_device_names("user@example.com", "pw", profiles)
        self.assertEqual(names, {(30, 3): "过道灯"})

        login_url, login_kw = session.sent[0]
        self.assertTrue(login_url.endswith("/smarthome/oauth/token"))
        self.assertEqual(login_kw["data"]["grant_type"], "password_app")
        self.assertEqual(login_kw["data"]["client_id"], "smarthome_android")

        _url, call_kw = session.sent[2]
        self.assertEqual(call_kw["json"].keys(), {"cipher"})
        self.assertEqual(aes_decrypt(call_kw["json"]["cipher"]), {"houseId": 42})
        self.assertEqual(call_kw["headers"]["Authorization"], "Bearer tok123")
        self.assertEqual(call_kw["headers"]["appOrigin"], "dnake")

    async def test_login_rejected(self):
        session = FakeSession([{"code": "401", "msg": "invalid"}])
        client = DnakeCloudClient(session)
        with self.assertRaises(CloudAuthError):
            await client.login("u", "bad")

    async def test_aes_roundtrip(self):
        cipher = aes_encrypt({"houseId": 7, "name": "示例房屋"})
        self.assertEqual(aes_decrypt(cipher), {"houseId": 7, "name": "示例房屋"})


if __name__ == "__main__":
    unittest.main()
