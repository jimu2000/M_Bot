#!/usr/bin/env python3
"""本机防火墙 UFW 管理 + 防火墙页移动端重做（v3.68）测试。

全部 mock，不碰真实 ufw。覆盖解析、校验、防锁死守卫、路由两步
确认、模板含本机区且无内联 style、CSS 移动端堆叠。
"""

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from tests.test_web_dns import TEST_PASSWORD
from web import local_ufw
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import firewall as fw_routes

SAMPLE = """Status: active

     To                         Action      From
     --                         ------      ----
[ 1] 16789/tcp                  ALLOW IN    203.0.113.0/24             # ssh-whitelist
[ 2] 443/tcp                    ALLOW IN    Anywhere
[ 3] 443/tcp (v6)               ALLOW IN    Anywhere (v6)
[ 4] Anywhere                   REJECT IN   198.51.100.0/24            # scan pool
[ 5] 53/udp                     DENY OUT    Anywhere
"""

VERBOSE = """Status: active
Logging: on (low)
Default: deny (incoming), allow (outgoing), disabled (routed)
"""


class ParseTest(unittest.TestCase):
    def test_parse_numbered(self):
        data = local_ufw.parse_status_numbered(SAMPLE)
        self.assertTrue(data["active"])
        self.assertEqual(len(data["rules"]), 5)
        r1 = data["rules"][0]
        self.assertEqual(r1["spec"]["port"], 16789)
        self.assertEqual(r1["spec"]["source"], "203.0.113.0/24")
        self.assertTrue(r1["deletable"])
        self.assertTrue(data["rules"][2]["spec"]["v6"])
        self.assertIsNone(data["rules"][3]["spec"]["port"])
        self.assertFalse(data["rules"][4]["deletable"])  # OUT 不在面板删

    def test_parse_verbose_and_inactive(self):
        v = local_ufw.parse_status_verbose(VERBOSE)
        self.assertEqual((v["default_in"], v["default_out"]), ("deny", "allow"))
        self.assertFalse(local_ufw.parse_status_numbered("Status: inactive\n")["active"])


class ValidateTest(unittest.TestCase):
    def test_ok_and_bad(self):
        spec = local_ufw.validate_rule_input("allow", port=443, source="")
        self.assertEqual(spec["source"], "0.0.0.0/0")
        for kwargs in ({"action": "open", "port": 443},
                       {"action": "allow", "port": 0},
                       {"action": "allow", "port": 70000},
                       {"action": "allow", "port": 443, "source": "bad;rm"},
                       {"action": "allow", "port": None},
                       {"action": "allow", "port": 443, "protocol": "icmp"},
                       {"action": "allow", "port": 443, "comment": 'x"y'}):
            with self.assertRaises(ValueError):
                local_ufw.validate_rule_input(**kwargs)

    def test_argv_no_shell(self):
        spec = local_ufw.validate_rule_input(
            "allow", port=8443, source="203.0.113.0/24", comment="panel")
        with patch.object(local_ufw, "run_ufw",
                          return_value=(0, "Rule added", "")) as run:
            local_ufw.add_local_rule(spec)
        self.assertEqual(run.call_args[0][0],
                         ["allow", "proto", "tcp", "from", "203.0.113.0/24",
                          "to", "any", "port", "8443", "comment", "panel"])


class GuardTest(unittest.TestCase):
    def _status(self, rules, active=True):
        return {"installed": True, "active": active, "rules": rules}

    def test_enable_without_allow_refused(self):
        with patch.object(local_ufw, "local_status",
                          return_value=self._status([], active=False)), \
                patch.object(local_ufw, "run_ufw") as run:
            with self.assertRaises(ValueError):
                local_ufw.set_local_enabled(True)
            run.assert_not_called()

    def test_delete_last_allow_refused(self):
        rules = local_ufw.parse_status_numbered(
            "Status: active\n[ 1] 443/tcp  ALLOW IN  Anywhere\n")["rules"]
        spec = rules[0]["spec"]
        with patch.object(local_ufw, "local_status",
                          return_value=self._status(rules)), \
                patch.object(local_ufw, "run_ufw") as run:
            with self.assertRaises(ValueError):
                local_ufw.delete_local_rule(spec)
            run.assert_not_called()

    def test_delete_reject_segment_ok(self):
        rules = local_ufw.parse_status_numbered(SAMPLE)["rules"]
        with patch.object(local_ufw, "local_status",
                          return_value=self._status(rules)), \
                patch.object(local_ufw, "run_ufw",
                             return_value=(0, "Rule deleted", "")) as run:
            local_ufw.delete_local_rule(rules[3]["spec"])
        self.assertEqual(run.call_args[0][0],
                         ["delete", "reject", "from", "198.51.100.0/24",
                          "to", "any"])


class RouteTest(unittest.TestCase):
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
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        r = self.client.post("/api/auth/login",
                             json={"username": "admin",
                                   "password": TEST_PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        csrf = self.client.get("/api/auth/csrf-token").json()
        if csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = csrf["csrfToken"]

    def test_local_status_and_preview_no_write(self):
        fake = {"installed": True, "active": True, "rules": [],
                "default_in": "deny", "default_out": "allow",
                "logging": "on"}
        with patch.object(fw_routes, "local_status", return_value=fake):
            r = self.client.get("/api/firewall/local")
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["active"])
        with patch.object(fw_routes, "add_local_rule",
                          return_value="Rule added") as add, \
                patch.object(fw_routes, "local_status", return_value=fake):
            r = self.client.post("/api/firewall/local/rules",
                                 json={"action": "allow", "port": 8443})
            self.assertTrue(r.json()["needs_confirm"])
            add.assert_not_called()
            r = self.client.post(
                "/api/firewall/local/rules",
                json={"action": "allow", "port": 8443, "confirmed": True})
            self.assertEqual(r.status_code, 200, r.text)
            add.assert_called_once()

    def test_local_bad_input_400(self):
        r = self.client.post("/api/firewall/local/rules",
                             json={"action": "allow", "port": 99999})
        self.assertEqual(r.status_code, 400)

    def test_page_has_local_section_no_inline_style(self):
        r = self.client.get("/firewall")
        self.assertEqual(r.status_code, 200)
        self.assertIn("本机防火墙（UFW）", r.text)
        self.assertIn("fw-local-rules", r.text)
        self.assertNotIn('style="', r.text.split("本机防火墙")[1]
                         .split("</section>")[0])


class CssTest(unittest.TestCase):
    def test_mobile_stacking_present(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "web/static/css/pages-extra.css"),
                  encoding="utf-8") as f:
            css = f.read()
        self.assertIn(".fw-form-grid", css)
        self.assertIn("@media (max-width: 640px)", css)
        with open(os.path.join(root, "web/static/js/firewall.js"),
                  encoding="utf-8") as f:
            js = f.read()
        self.assertIn("/api/firewall/local", js)
        self.assertIn('class=\\"data\\"', js)  # 云规则表用 data 样式


if __name__ == "__main__":
    unittest.main()
