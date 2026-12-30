#!/usr/bin/env python3
"""mbark 双推（tgbot/mbark.py + send_bark 层挂载）单元测试。

口径：所有推主人的 Bark 同时 publish 到 mbark topic
muse-alerts，不排除验证码类；未配置静默跳过，失败不影响
Bark 原通道返回值。HTTP 层全部 mock，不真发。
"""

import importlib.util
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from tgbot import bark as bark_mod
from tgbot import mbark as mbark_mod

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ok_response(status=200):
    resp = MagicMock()
    resp.status = status
    resp.read.return_value = b'{"code":200,"data":{"id":1}}'
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


class TestPublishMuseAlert(unittest.TestCase):

    def test_unconfigured_skips_without_network(self):
        env = {"MBARK_ALERTS_FILE": "/nonexistent/.mbark_alerts"}
        with patch.dict(os.environ, env, clear=False), \
                patch.object(mbark_mod.urllib.request, "urlopen") as op:
            os.environ.pop("MBARK_PUB_TOKEN", None)
            os.environ.pop("MBARK_SERVER", None)
            ok, err = mbark_mod.publish_muse_alert("t", "b")
        self.assertFalse(ok)
        self.assertIn("未配置", err)
        op.assert_not_called()

    def test_publish_posts_to_topic_with_bearer_and_idempotency(self):
        env = {"MBARK_SERVER": "https://mbark.example.com",
               "MBARK_PUB_TOKEN": "test-pub-token",
               "MBOT_DISABLE_MBARK": "",
               "MBOT_ALLOW_ALERT_PUSH": "1"}
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.header_items())
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            return _ok_response()

        with patch.dict(os.environ, env), \
                patch.object(mbark_mod.urllib.request, "urlopen",
                             side_effect=fake_urlopen):
            ok, err = mbark_mod.publish_muse_alert(
                "⚠️ 告警", "正文", group="oracle-billing")
        self.assertTrue(ok, err)
        self.assertEqual(
            captured["url"],
            "https://mbark.example.com/topic/muse-alerts/publish")
        headers = {k.lower(): v for k, v in captured["headers"].items()}
        self.assertEqual(headers["authorization"],
                         "Bearer test-pub-token")
        self.assertTrue(headers.get("idempotency-key"))
        self.assertEqual(captured["payload"]["title"], "[test] ⚠️ 告警")
        self.assertEqual(captured["payload"]["group"], "oracle-billing")

    def test_http_failure_returns_error_without_token(self):
        env = {"MBARK_SERVER": "https://mbark.example.com",
               "MBARK_PUB_TOKEN": "test-pub-token",
               "MBOT_DISABLE_MBARK": "",
               "MBOT_ALLOW_ALERT_PUSH": "1"}
        with patch.dict(os.environ, env), \
                patch.object(mbark_mod.urllib.request, "urlopen",
                             return_value=_ok_response(status=500)):
            ok, err = mbark_mod.publish_muse_alert("t", "b")
        self.assertFalse(ok)
        self.assertIn("500", err)
        self.assertNotIn("test-pub-token", err)


class TestSendBarkDualPush(unittest.TestCase):

    def test_dual_push_even_when_bark_disabled(self):
        cfg = {"enabled": False, "url": "", "key": ""}
        with patch.object(bark_mod, "_mbark_dual_push") as dual:
            ok, err = bark_mod.send_bark("验证码", "123456", config=cfg)
        self.assertFalse(ok)
        self.assertIn("未开启", err)
        dual.assert_called_once_with("验证码", "123456",
                                     group=bark_mod.BARK_GROUP)

    def test_mbark_failure_does_not_change_bark_result(self):
        cfg = {"enabled": False, "url": "", "key": ""}
        with patch.object(bark_mod, "_mbark_dual_push",
                          side_effect=RuntimeError("boom")):
            ok, err = bark_mod.send_bark("t", "b", config=cfg)
        self.assertFalse(ok)
        self.assertIn("未开启", err)
        with patch.object(mbark_mod, "publish_muse_alert",
                          return_value=(False, "mbark HTTP 500")):
            self.assertFalse(mbark_mod.dual_push("t", "b"))


class TestTrafficGuardDualPush(unittest.TestCase):
    """实例侧流量卫士脚本：send_bark_notification 先双推 mbark。"""

    def _load(self):
        path = os.path.join(ROOT, "scripts", "oracle_traffic_guard.py")
        spec = importlib.util.spec_from_file_location(
            "oracle_traffic_guard_mbark", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_send_bark_notification_dual_pushes_first(self):
        mod = self._load()
        with patch.object(mod, "send_mbark_notification") as dual, \
                patch.object(mod, "load_bark_settings",
                             return_value=("https://api.day.app", "", "")):
            mod.send_bark_notification("熔断", "正文")
        dual.assert_called_once_with("熔断", "正文")

    def test_mbark_unconfigured_is_silent(self):
        mod = self._load()
        env = {"MBARK_ALERTS_FILE": "/nonexistent/.mbark_alerts"}
        with patch.dict(os.environ, env), \
                patch.object(mod.urllib.request, "urlopen") as op:
            os.environ.pop("MBARK_PUB_TOKEN", None)
            os.environ.pop("MBARK_SERVER", None)
            mod.send_mbark_notification("t", "b")  # 不抛、不发请求
        op.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class TestRenderMbarkAlertsFile(unittest.TestCase):
    """安装流程下发 /root/.mbark_alerts 的渲染（600，KEY=value）。"""

    def test_configured_renders_key_value(self):
        env = {"MBARK_SERVER": "https://mbark.example.com/",
               "MBARK_PUB_TOKEN": "test-pub-token",
               "MBOT_DISABLE_MBARK": "",
               "MBOT_ALLOW_ALERT_PUSH": "1"}
        with patch.dict(os.environ, env):
            content = mbark_mod.render_mbark_alerts_file()
        self.assertEqual(
            content,
            "MBARK_SERVER=https://mbark.example.com\n"
            "MBARK_PUB_TOKEN=test-pub-token\n")

    def test_unconfigured_and_disabled_render_none(self):
        env = {"MBARK_ALERTS_FILE": "/nonexistent/.mbark_alerts",
               "MBOT_DISABLE_MBARK": "",
               "MBOT_ALLOW_ALERT_PUSH": "1"}
        with patch.dict(os.environ, env):
            os.environ.pop("MBARK_PUB_TOKEN", None)
            os.environ.pop("MBARK_SERVER", None)
            self.assertIsNone(mbark_mod.render_mbark_alerts_file())
        env = {"MBARK_SERVER": "https://mbark.example.com",
               "MBARK_PUB_TOKEN": "test-pub-token",
               "MBOT_DISABLE_MBARK": "1"}
        with patch.dict(os.environ, env):
            self.assertIsNone(mbark_mod.render_mbark_alerts_file())


class TestGuardIdempotencyKey(unittest.TestCase):
    """guard 双推 Idempotency-Key = 主机+标题+正文哈希（防重试扇出）。"""

    def test_traffic_guard_idem_is_content_hash(self):
        import hashlib
        import socket
        mod = TestTrafficGuardDualPush()._load()
        env = {"MBARK_SERVER": "https://mbark.example.com",
               "MBARK_PUB_TOKEN": "test-pub-token",
               "MBOT_DISABLE_MBARK": "",
               "MBOT_ALLOW_ALERT_PUSH": "1"}
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["headers"] = {
                k.lower(): v for k, v in req.header_items()}
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            return _ok_response()

        with patch.dict(os.environ, env), \
                patch.object(mod.urllib.request, "urlopen",
                             side_effect=fake_urlopen):
            self.assertTrue(
                mod.send_mbark_notification("熔断", "正文"))
        want = hashlib.sha256(
            f"{socket.gethostname()}|熔断|正文".encode()).hexdigest()
        self.assertEqual(captured["headers"]["idempotency-key"], want)
        self.assertEqual(captured["payload"]["host"],
                         socket.gethostname())
        self.assertEqual(captured["payload"]["source"],
                         "oracle_traffic_guard")

    def test_shell_guards_use_host_title_body_hash(self):
        for name in ("vps_security_guard.sh", "mbot_guard_selfheal.sh"):
            with open(os.path.join(ROOT, "scripts", name),
                      encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn(
                'idem=$(printf \'%s\' "$HOST_ID|$title|$body" '
                '| sha256sum', text, name)
            self.assertIn("/topic/muse-alerts/publish", text, name)


class TestSecurityInstallMbarkPayload(unittest.TestCase):
    """安全防护安装：mbark 凭据与 Bark 独立下发（600）。"""

    def test_mbark_only_payload(self):
        from web import security_install
        from tgbot import bark as bark_pkg
        env = {"MBARK_SERVER": "https://mbark.example.com",
               "MBARK_PUB_TOKEN": "test-pub-token",
               "MBOT_DISABLE_MBARK": "",
               "MBOT_ALLOW_ALERT_PUSH": "1"}
        with patch.dict(os.environ, env), \
                patch.object(bark_pkg, "load_bark_config",
                             return_value={}):
            payloads, bark_key, mbark_token = \
                security_install._bark_payloads()
        self.assertEqual(bark_key, "")
        self.assertEqual(mbark_token, "test-pub-token")
        self.assertEqual(len(payloads), 1)
        name, remote, mode, content = payloads[0]
        self.assertEqual((name, remote, mode),
                         (".mbark_alerts", "/root/.mbark_alerts", 0o600))
        self.assertIn(b"MBARK_PUB_TOKEN=test-pub-token", content)
