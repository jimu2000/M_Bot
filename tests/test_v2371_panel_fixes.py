#!/usr/bin/env python3
"""v2.37.1 面板实测 bug 修复测试：SFTP 按钮 body 双重编码、裸可用域
CannotParseRequest、任务日志吞 OCI 错误码。

运行：python3 -m unittest tests.test_v2371_panel_fixes -v

根因（2026-12-06 面板实测）：
  1. rescue.js 四处先 JSON.stringify(body)，MBot.api 里又 stringify
     一次，服务端收到 JSON 字符串而非对象，Pydantic 422 拒收。
  2. 面板提交的可用域是不带租户前缀的 US-SANJOSE-1-AD-1，圣何塞
     租户唯一合法值是 amiO:US-SANJOSE-1-AD-1；_ad_region 对裸可用域
     返回 None，一致性校验放行，OCI launch 报 CannotParseRequest。
  3. 任务日志只剩分类文案“OCI 调用失败”，错误码只在服务端 journal。
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from oci.client import OCIError
from tgbot.boot_form import (
    region_of_availability_domain,
    validate_form,
)
from web import config
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes.create import (
    _ad_region,
    _normalize_availability_domain,
)
from oci.dd_init import DD_SSH_PORT
from web.tasks import TASKS, _oci_error_code

TEST_PASSWORD = "test-password-2371"
FAKE_INSTANCE = "ocid1.instance.oc1..testxxxx"
FAKE_SFTP_RESULT = {
    "sftp": {"address_text": f"sftp://root@203.0.113.1:{DD_SSH_PORT}/root/sftp-rescue"},
    "files": [{"name": "netboot.xyz.efi", "arch": "amd64", "size": 1197056}],
    "firewall": {"warnings": []},
}


class SftpStartApiTestCase(unittest.TestCase):
    """POST /api/rescue/sftp-start：普通对象体 / 双重编码体 / 空体 /
    非对象体（沿用 test_web_rescue 的登录模式）。"""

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
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._data_dir_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        TASKS.reset()
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def _mocks(self):
        return (patch("web.routes.rescue.resolve_profile",
                      return_value=(MagicMock(),
                                    "ocid1.compartment.oc1..x")),
                patch("web.routes.rescue.start_sftp_rescue",
                      return_value=FAKE_SFTP_RESULT))

    def test_dict_body_ok(self):
        resolve, start = self._mocks()
        with resolve, start as mock_start:
            r = self.client.post("/api/rescue/sftp-start",
                                 json={"instance_id": FAKE_INSTANCE})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["ok"])
            self.assertEqual(mock_start.call_args.kwargs["instance_id"],
                             FAKE_INSTANCE)

    def test_double_encoded_body_ok(self):
        """v2.37.0 的浏览器实际发来的就是这种体：必须 200，不能 422。"""
        resolve, start = self._mocks()
        double = json.dumps(json.dumps({"instance_id": FAKE_INSTANCE,
                                        "arch": "arm64"}))
        with resolve, start as mock_start:
            r = self.client.post(
                "/api/rescue/sftp-start", content=double,
                headers={"Content-Type": "application/json"})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["ok"])
            self.assertEqual(mock_start.call_args.kwargs["arch"], "arm64")

    def test_empty_body_400_requires_instance(self):
        """v2.43.12：instance_id 必填，空体直接 400，不调核心逻辑。"""
        resolve, start = self._mocks()
        with resolve, start as mock_start:
            r = self.client.post("/api/rescue/sftp-start", content=b"",
                                 headers={"Content-Type": "application/json"})
            self.assertEqual(r.status_code, 400)
            mock_start.assert_not_called()

    def test_non_object_body_422(self):
        resolve, _start = self._mocks()
        with resolve:
            r = self.client.post("/api/rescue/sftp-start",
                                 content=json.dumps([1, 2]),
                                 headers={"Content-Type": "application/json"})
            self.assertEqual(r.status_code, 422)

    def test_invalid_field_type_422(self):
        resolve, _start = self._mocks()
        with resolve:
            r = self.client.post("/api/rescue/sftp-start",
                                 json={"arch": {"not": "a-string"}})
            self.assertEqual(r.status_code, 422)

    def test_requires_login(self):
        self.client.cookies.clear()
        r = self.client.post("/api/rescue/sftp-start", json={})
        self.assertEqual(r.status_code, 401)


class AdRegionTestCase(unittest.TestCase):
    """可用域解析与补全（网页端 + 机器人端同步）。"""

    def test_ad_region_prefixed(self):
        self.assertEqual(_ad_region("wgwP:AP-SINGAPORE-1-AD-1"),
                         "ap-singapore-1")
        self.assertEqual(_ad_region("amiO:US-SANJOSE-1-AD-1"),
                         "us-sanjose-1")

    def test_ad_region_bare(self):
        """v2.37.0 以前裸可用域返回 None，校验直接放行。"""
        self.assertEqual(_ad_region("US-SANJOSE-1-AD-1"), "us-sanjose-1")
        self.assertEqual(_ad_region("AP-SINGAPORE-1-AD-1"),
                         "ap-singapore-1")

    def test_ad_region_invalid(self):
        self.assertIsNone(_ad_region(""))
        self.assertIsNone(_ad_region(None))
        self.assertIsNone(_ad_region("not-an-ad"))

    def test_normalize_prefixed_passthrough(self):
        self.assertEqual(
            _normalize_availability_domain("amiO:US-SANJOSE-1-AD-1",
                                           "API_USER_SJ", "us-sanjose-1"),
            "amiO:US-SANJOSE-1-AD-1")

    def test_normalize_bare_completed_from_plan(self):
        """裸可用域按 region plan 补全成完整可用域（实测的修复路径）。"""
        plan = {"availability_domain": "amiO:US-SANJOSE-1-AD-1"}
        with patch("web.routes.create.get_deploy_defaults",
                   return_value=plan):
            self.assertEqual(
                _normalize_availability_domain("US-SANJOSE-1-AD-1",
                                               "API_USER_SJ",
                                               "us-sanjose-1"),
                "amiO:US-SANJOSE-1-AD-1")

    def test_normalize_bare_no_plan_raises(self):
        with patch("web.routes.create.get_deploy_defaults",
                   return_value={}):
            with self.assertRaises(ValueError) as ctx:
                _normalize_availability_domain("US-SANJOSE-1-AD-1",
                                               "API_USER_SJ",
                                               "us-sanjose-1")
            self.assertIn("缺少租户前缀", str(ctx.exception))

    def test_normalize_bare_wrong_suffix_raises(self):
        plan = {"availability_domain": "wgwP:AP-SINGAPORE-1-AD-1"}
        with patch("web.routes.create.get_deploy_defaults",
                   return_value=plan):
            with self.assertRaises(ValueError):
                _normalize_availability_domain("US-SANJOSE-1-AD-1",
                                               "API_USER_SJ",
                                               "us-sanjose-1")

    def test_boot_form_region_of_ad_bare(self):
        self.assertEqual(
            region_of_availability_domain("US-SANJOSE-1-AD-1"),
            "us-sanjose-1")
        self.assertEqual(
            region_of_availability_domain("amiO:US-SANJOSE-1-AD-1"),
            "us-sanjose-1")

    def test_boot_form_bare_ad_rejected(self):
        """机器人端校验：裸可用域直接报错，不等 launch 再失败。"""
        deploy = {"availability_domain": "US-SANJOSE-1-AD-1",
                  "subnet_id": "ocid1.subnet.oc1..testxxxx",
                  "image_aarch64": "ocid1.image.oc1..testxxxx",
                  "image_x86_64": "ocid1.image.oc1..testxxxx",
                  "ssh_keys_file": "/nonexistent-keys.pub"}
        errors = validate_form({}, deploy=deploy, region="us-sanjose-1",
                               profile="API_USER_SJ")
        self.assertTrue(any("租户前缀" in e for e in errors),
                        f"应报裸可用域错误，实际：{errors}")


class OciErrorCodeTestCase(unittest.TestCase):
    """任务日志里的 OCI 错误码提取。"""

    def test_code_extracted(self):
        exc = OCIError("oci compute instance launch... 失败：OCI 调用失败。",
                       raw_output='{"code": "CannotParseRequest", '
                                  '"message": "Incorrectly formatted request."}')
        self.assertEqual(_oci_error_code(exc), "CannotParseRequest")

    def test_no_raw_output_returns_none(self):
        self.assertIsNone(_oci_error_code(OCIError("boom")))
        self.assertIsNone(_oci_error_code(ValueError("boom")))


class FrontendStaticTestCase(unittest.TestCase):
    """前端静态回归：rescue.js 不再双重编码，app.js 不再重复编码字符串体。"""

    def _read(self, rel):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), rel)
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_rescue_js_no_json_stringify(self):
        """v2.37.0 的根因：rescue.js 里 4 处 JSON.stringify + MBot.api
        再 stringify 一次。修后 rescue.js 里不应再有 JSON.stringify。
        同类问题也扫到 gfw.js（监控开关、保存密钥）与 instances.js
        （看门狗开关）各 2 处 / 1 处，一并改传原始对象。"""
        for rel in ("web/static/js/rescue.js",
                    "web/static/js/gfw.js",
                    "web/static/js/instances.js"):
            self.assertNotIn("body: JSON.stringify",
                             self._read(rel), rel)

    def test_app_js_string_body_passthrough(self):
        self.assertIn('typeof options.body === "string"',
                      self._read("web/static/js/app.js"))


if __name__ == "__main__":
    unittest.main()
