#!/usr/bin/env python3
"""C-14 / C-19 回归测试：DNS ID 路径穿越 + 提取凭据接口异常外泄。

运行（隔离目录，避免与其他并行组冲突）：
  mkdir -p /tmp/mbot-test-home-grpA /tmp/mbot-test-web-data-grpA
  cd ~/workspace/rbot-clone
  HOME=/tmp/mbot-test-home-grpA \
  MBOT_WEB_DATA_DIR=/tmp/mbot-test-web-data-grpA \
  .venv/bin/python -m unittest tests.test_dns_path_validation -v

约定：
  - 绝不对真实 Cloudflare 发请求：客户端用 httpx.MockTransport，
    路由层用 MagicMock 客户端；测试数据只用文档保留值。
  - 坏 ID 必须在任何 HTTP 请求发出之前就被拒绝（handler 一次
    都不能被调到），且最终 URL 恒为预期的 dns_records 路径。
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from clouds.cloudflare import (
    CloudflareClient,
    _safe_path,
    _validate_api_path,
    _validate_cf_id,
)
from fastapi.testclient import TestClient

from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import dns as dns_routes

FAKE_TOKEN = "fake-token-xxxxxxxx"
VALID_ZONE_ID = "0123456789abcdef0123456789abcdef"
VALID_ZONE_ID_2 = "abcdef0123456789abcdef0123456789"
VALID_RECORD_ID = "fedcba9876543210fedcba9876543210"

# C-14 攻击 / 非法输入：穿越、编码穿越、分隔符、非十六进制、错长度。
BAD_IDS = [
    "..",
    "../..",
    "%2e%2e",
    "%252e%252e",
    "abc/def",
    "abc\\def",
    "..\\..",
    "..%2f..",
    "",
    "zone-id-123",
    "0123456789ABCDEF0123456789ABCDEF",  # 大写十六进制也不接受
    "0123456789abcdef0123456789abcde",  # 31 位
    "0123456789abcdef0123456789abcdef0",  # 33 位
    "0123456789abcdef0123456789abcdefg",  # 含非十六进制字符 g
    None,
    123,
]


def _ok(result, total_pages=1, page=1):
    return {
        "success": True,
        "errors": [],
        "messages": [],
        "result": result,
        "result_info": {
            "page": page,
            "per_page": 50,
            "total_pages": total_pages,
            "count": len(result) if isinstance(result, list) else 1,
            "total_count": len(result) if isinstance(result, list) else 1,
        },
    }


def _record(record_id=VALID_RECORD_ID, name="www.example.com",
            content="203.0.113.10", proxied=False, ttl=1):
    return {
        "id": record_id,
        "type": "A",
        "name": name,
        "content": content,
        "proxied": proxied,
        "ttl": ttl,
        "zone_id": VALID_ZONE_ID,
        "zone_name": "example.com",
    }


def _make_client(calls):
    """挂 MockTransport 的客户端；每次请求都记进 calls，不发真实请求。"""
    client = CloudflareClient(api_token=FAKE_TOKEN)

    def handler(request):
        calls.append((request.method, str(request.url)))
        # List endpoints return an array; single-record endpoints a dict.
        if request.method == "GET" and request.url.path.endswith(
                "/dns_records"):
            return httpx.Response(200, json=_ok([_record()]))
        return httpx.Response(200, json=_ok(_record()))

    client._client = httpx.Client(
        transport=httpx.MockTransport(handler),
        headers=client._auth_headers,
        timeout=client.timeout,
    )
    return client


class TestSafePathHelper(unittest.TestCase):
    """_safe_path / _validate_cf_id / _validate_api_path 集中校验点。"""

    def test_valid_id_builds_path(self):
        self.assertEqual(
            _safe_path("/zones/{zone_id}/dns_records/{record_id}",
                       zone_id=VALID_ZONE_ID, record_id=VALID_RECORD_ID),
            f"/zones/{VALID_ZONE_ID}/dns_records/{VALID_RECORD_ID}")

    def test_validate_cf_id_accepts_32_lower_hex(self):
        self.assertEqual(_validate_cf_id(VALID_ZONE_ID, "zone_id"),
                         VALID_ZONE_ID)

    def test_validate_cf_id_rejects_bad_ids(self):
        for bad in BAD_IDS:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    _validate_cf_id(bad, "zone_id")

    def test_safe_path_rejects_bad_ids(self):
        for bad in BAD_IDS:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    _safe_path("/zones/{zone_id}/dns_records/{record_id}",
                               zone_id=VALID_ZONE_ID, record_id=bad)
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        _safe_path("/zones/{zone_id}/dns_records",
                                   zone_id=bad)

    def test_validate_api_path_allowlist(self):
        for path in ("/zones",
                     f"/zones/{VALID_ZONE_ID}",
                     f"/zones/{VALID_ZONE_ID}/dns_records",
                     f"/zones/{VALID_ZONE_ID}/dns_records/{VALID_RECORD_ID}"):
            with self.subTest(path=path):
                self.assertEqual(_validate_api_path(path), path)
        for path in (f"/zones/{VALID_ZONE_ID}/dns_records/..",
                     f"/zones/{VALID_ZONE_ID}/dns_records/../..",
                     "/zones/..",
                     f"/zones/{VALID_ZONE_ID}/dns_records/%2e%2e",
                     f"/zones/{VALID_ZONE_ID}/dns_records/abc/def",
                     "/zones/0123456789ABCDEF0123456789ABCDEF",
                     "/client/v4/zones",
                     ""):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    _validate_api_path(path)


class TestClientRejectsBadIds(unittest.TestCase):
    """客户端全部方法：坏 ID 一律 ValueError，且不发出任何 HTTP 请求。"""

    def _assert_no_request(self, fn):
        for bad in BAD_IDS:
            with self.subTest(bad=bad):
                calls = []
                client = _make_client(calls)
                with self.assertRaises(ValueError):
                    fn(client, bad)
                self.assertEqual(calls, [], "坏 ID 不应发出任何 HTTP 请求")

    def test_get_zone_rejects_bad_ids(self):
        self._assert_no_request(lambda c, bad: c.get_zone(bad))

    def test_list_dns_records_rejects_bad_zone_id(self):
        self._assert_no_request(lambda c, bad: c.list_dns_records(bad))

    def test_create_dns_record_rejects_bad_zone_id(self):
        self._assert_no_request(
            lambda c, bad: c.create_dns_record(
                bad, "A", "www.example.com", "203.0.113.10"))

    def test_update_dns_record_rejects_bad_ids(self):
        self._assert_no_request(
            lambda c, bad: c.update_dns_record(
                VALID_ZONE_ID, bad, "A", "www.example.com", "203.0.113.10"))
        self._assert_no_request(
            lambda c, bad: c.update_dns_record(
                bad, VALID_RECORD_ID, "A", "www.example.com", "203.0.113.10"))

    def test_delete_dns_record_rejects_bad_ids(self):
        # The C-14 case: record_id=".." must never become DELETE /zones/<id>.
        self._assert_no_request(
            lambda c, bad: c.delete_dns_record(VALID_ZONE_ID, bad))
        self._assert_no_request(
            lambda c, bad: c.delete_dns_record(bad, VALID_RECORD_ID))

    def test_set_proxied_rejects_bad_ids(self):
        self._assert_no_request(
            lambda c, bad: c.set_proxied(VALID_ZONE_ID, bad, True))
        self._assert_no_request(
            lambda c, bad: c.set_proxied(bad, VALID_RECORD_ID, True))

    def test_request_layer_rejects_hand_built_traversal_path(self):
        """_request 第二层：即使绕过 _safe_path 手拼路径也不放行。"""
        calls = []
        client = _make_client(calls)
        for path in (
                f"/zones/{VALID_ZONE_ID}/dns_records/..",
                f"/zones/{VALID_ZONE_ID}/dns_records/../..",
                "/zones/..",
                f"/zones/{VALID_ZONE_ID}/dns_records/%2e%2e"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    client._request("DELETE", path)
        self.assertEqual(calls, [])

    def test_list_paged_layer_rejects_bad_path(self):
        calls = []
        client = _make_client(calls)
        with self.assertRaises(ValueError):
            client._list_paged(f"/zones/{VALID_ZONE_ID}/dns_records/..")
        self.assertEqual(calls, [])


class TestClientValidIdsHitExpectedUrl(unittest.TestCase):
    """合法 ID：mock httpx 断言最终 URL 恒为预期的 dns_records 路径。"""

    def test_get_zone_url(self):
        calls = []
        client = _make_client(calls)
        client.get_zone(VALID_ZONE_ID)
        self.assertEqual(calls, [("GET", "https://api.cloudflare.com"
                                  f"/client/v4/zones/{VALID_ZONE_ID}")])

    def test_list_dns_records_url(self):
        calls = []
        client = _make_client(calls)
        client.list_dns_records(VALID_ZONE_ID)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "GET")
        self.assertTrue(calls[0][1].startswith(
            "https://api.cloudflare.com/client/v4/zones/"
            f"{VALID_ZONE_ID}/dns_records?"))

    def test_create_dns_record_url(self):
        calls = []
        client = _make_client(calls)
        client.create_dns_record(VALID_ZONE_ID, "A", "www.example.com",
                                 "203.0.113.10")
        self.assertEqual(calls, [("POST", "https://api.cloudflare.com"
                                  f"/client/v4/zones/{VALID_ZONE_ID}"
                                  "/dns_records")])

    def test_update_dns_record_url(self):
        calls = []
        client = _make_client(calls)
        client.update_dns_record(VALID_ZONE_ID, VALID_RECORD_ID, "A",
                                 "www.example.com", "203.0.113.20")
        self.assertEqual(calls, [("PUT", "https://api.cloudflare.com"
                                  f"/client/v4/zones/{VALID_ZONE_ID}"
                                  f"/dns_records/{VALID_RECORD_ID}")])

    def test_delete_dns_record_url(self):
        calls = []
        client = _make_client(calls)
        self.assertTrue(client.delete_dns_record(VALID_ZONE_ID,
                                                 VALID_RECORD_ID))
        self.assertEqual(calls, [("DELETE", "https://api.cloudflare.com"
                                  f"/client/v4/zones/{VALID_ZONE_ID}"
                                  f"/dns_records/{VALID_RECORD_ID}")])

    def test_set_proxied_urls(self):
        calls = []
        client = _make_client(calls)
        client.set_proxied(VALID_ZONE_ID, VALID_RECORD_ID, True)
        expected = ("https://api.cloudflare.com/client/v4/zones/"
                    f"{VALID_ZONE_ID}/dns_records/{VALID_RECORD_ID}")
        self.assertEqual(calls, [("GET", expected), ("PUT", expected)])


TEST_PASSWORD = "test-password"


class DnsRouteValidationTestCase(unittest.TestCase):
    """路由层：坏 ID 返回 400 且不调客户端；合法 ID 正常放行。"""

    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch("web.config.ADMIN_PASSWORD_HASH",
                                  hash_password(TEST_PASSWORD))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        # Isolate the SQLite auth DB: without this, LOGIN_GUARD.reset() /
        # SESSIONS.reset() hit the shared default DATA_DIR, and a test
        # process running in parallel can wipe this client's session
        # mid-test (intermittent 401s on write requests).
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._data_dir_patcher.start()
        self.addCleanup(self._data_dir_patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)
        # CSRF strict mode: TestClient sends no Origin by default, so
        # every /api/* write would 403; give the client a same-site
        # Origin like a browser.
        self.client.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        self.cf = MagicMock()
        self.cf.delete_dns_record.return_value = True
        self.cf.list_dns_records.return_value = []
        self._cf_patch = patch.object(dns_routes, "get_client",
                                      return_value=self.cf)
        self._cf_patch.start()
        self.addCleanup(self._cf_patch.stop)
        self._cf_cfg_patch = patch.object(
            dns_routes, "get_configured_cf_client", return_value=self.cf)
        self._cf_cfg_patch.start()
        self.addCleanup(self._cf_cfg_patch.stop)

    def test_http_bad_zone_id_400_and_client_not_called(self):
        for bad in ("not-a-hex-id", "0123456789ABCDEF0123456789ABCDEF",
                    "0123456789abcdef0123456789abcde"):
            with self.subTest(bad=bad):
                r = self.client.get(f"/api/dns/zones/{bad}/records")
                self.assertEqual(r.status_code, 400)
                self.assertEqual(r.json()["error"], "无效的 Zone 或记录 ID")
        self.cf.list_dns_records.assert_not_called()

    def test_http_bad_record_id_400_and_client_not_called(self):
        for bad in ("not-a-hex-id", "zone-id-123"):
            with self.subTest(bad=bad):
                r = self.client.delete(
                    f"/api/dns/zones/{VALID_ZONE_ID}/records/{bad}")
                self.assertEqual(r.status_code, 400)
                self.assertEqual(r.json()["error"], "无效的 Zone 或记录 ID")
        self.cf.delete_dns_record.assert_not_called()

    def test_http_valid_ids_pass_through(self):
        r = self.client.delete(
            f"/api/dns/zones/{VALID_ZONE_ID}/records/{VALID_RECORD_ID}")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["deleted"])
        self.cf.delete_dns_record.assert_called_once_with(
            VALID_ZONE_ID, VALID_RECORD_ID)

    def test_route_function_rejects_traversal_ids_directly(self):
        """直接调路由函数：.. / ../.. / %2e%2e / %252e%252e / 斜杠 /
        反斜杠一律 400（经 HTTP 时这些值可能被客户端规范化，故直调）。"""
        for bad in ("..", "../..", "%2e%2e", "%252e%252e",
                    "abc/def", "abc\\def", "..\\.."):
            with self.subTest(bad=bad):
                resp = dns_routes.delete_record(
                    VALID_ZONE_ID, bad, username="admin")
                self.assertEqual(resp.status_code, 400)
                self.assertEqual(json.loads(resp.body)["error"],
                                 "无效的 Zone 或记录 ID")
                resp = dns_routes.delete_record(
                    bad, VALID_RECORD_ID, username="admin")
                self.assertEqual(resp.status_code, 400)
        self.cf.delete_dns_record.assert_not_called()

    def test_route_function_rejects_bad_zone_in_list_create_update_proxied(
            self):
        body = {"type": "A", "name": "www.example.com",
                "content": "203.0.113.10"}
        for fn in (
                lambda: dns_routes.list_records("..", username="admin"),
                lambda: dns_routes.create_record(
                    "..", dns_routes.DnsRecordBody(**body),
                    username="admin"),
                lambda: dns_routes.update_record(
                    VALID_ZONE_ID, "..", dns_routes.DnsRecordBody(**body),
                    username="admin"),
                lambda: dns_routes.set_proxied(
                    VALID_ZONE_ID, "..", dns_routes.ProxiedBody(proxied=True),
                    username="admin")):
            resp = fn()
            self.assertEqual(resp.status_code, 400)
        self.cf.list_dns_records.assert_not_called()
        self.cf.create_dns_record.assert_not_called()
        self.cf.update_dns_record.assert_not_called()
        self.cf.set_proxied.assert_not_called()

    def test_route_function_value_error_from_client_becomes_400(self):
        """客户端抛 ValueError（第二层校验）时路由同样转 400，不 500。"""
        self.cf.delete_dns_record.side_effect = ValueError(
            "无效的 Cloudflare record_id")
        resp = dns_routes.delete_record(
            VALID_ZONE_ID, VALID_RECORD_ID, username="admin")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(json.loads(resp.body)["error"],
                         "无效的 Zone 或记录 ID")


class TestExtractEndpointNoLeak(DnsRouteValidationTestCase):
    """C-19：提取接口失败时响应只含固定文案，不含主机/端口/路径细节。"""

    def test_oci_lookup_failure_leaks_nothing(self):
        detail = ("SSH connect failed 203.0.113.10:16789 "
                  "[Errno 111] Connection refused /root/1.sh")
        with patch.object(dns_routes, "get_oci_client",
                          return_value=MagicMock()), \
                patch.object(dns_routes, "get_public_ip",
                             side_effect=Exception(detail)):
            r = self.client.post("/api/dns/credentials/extract",
                                 json={"instance_id":
                                       "ocid1.instance.oc1..fake"})
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.json()["error"],
                         "查不到该实例的公网 IP，请稍后再试")
        for leaked in ("203.0.113.10", "16789", "/root", "Errno",
                       "Connection refused", "SSH"):
            self.assertNotIn(leaked, r.text)

    def test_extract_cf_error_text_leaks_nothing(self):
        # tgbot/cf_config.py 的 extract_cf_from_host 会把 paramiko
        # 原始异常拼进 error 文本；经此端点时原文只进服务端日志。
        raw_error = ("SSH 连接失败：[Errno 111] Connection refused "
                     "203.0.113.10:16789 /usr/local/etc/xray/1.sh")
        with patch.object(dns_routes, "get_oci_client",
                          return_value=MagicMock()), \
                patch.object(dns_routes, "get_public_ip",
                             return_value="203.0.113.10"), \
                patch.object(dns_routes, "host_for_ip",
                             return_value={"host": "203.0.113.10"}), \
                patch.object(dns_routes, "extract_cf_from_host",
                             return_value=(None, None, raw_error)):
            r = self.client.post("/api/dns/credentials/extract",
                                 json={"instance_id":
                                       "ocid1.instance.oc1..fake"})
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.json()["error"], "提取凭据失败，请稍后再试")
        for leaked in ("203.0.113.10", "16789", "/usr/local/etc/xray",
                       "Errno", "Connection refused", "SSH 连接失败"):
            self.assertNotIn(leaked, r.text)


if __name__ == "__main__":
    unittest.main()
