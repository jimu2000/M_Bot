#!/usr/bin/env python3
"""主机密钥首次连接自动比对（v2.43.11）的测试。

运行：python3 -m unittest tests.test_host_key_auto -v
或：   python3 -m unittest discover -s tests -k host_key_auto -v

只用 203.0.113.x（TEST-NET-3 文档段）与假密钥，绝不连真实主机。
"""
import base64
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import paramiko

import web.ssh as ssh_module
from web.ssh import (ConfirmingHostKeyPolicy, HostKeyChangedError,
                     UnknownHostKeyError, _fingerprints_match,
                     _host_key_error_response, classify_host_key_mismatch,
                     clear_expected_host_key, get_expected_host_key,
                     host_key_fingerprint, record_expected_host_key)

TEST_HOST = "203.0.113.10"


class _FakeKey:
    """paramiko PKey 的最小替身：asbytes / get_fingerprint / get_name。"""

    def __init__(self, blob=b"fake-host-key-bytes", name="ssh-ed25519"):
        self._blob = blob
        self._name = name

    def asbytes(self):
        return self._blob

    def get_fingerprint(self):
        return hashlib.md5(self._blob).digest()

    def get_name(self):
        return self._name


class HostKeyAutoTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._data_patch = patch("web.ssh.DATA_DIR", Path(self._tmp.name))
        self._data_patch.start()
        # KNOWN_HOSTS_PATH 在模块导入时已按旧 DATA_DIR 算好，测试里
        # 只测预期指纹表与 policy 逻辑，不依赖 known_hosts 写盘路径。
        self.addCleanup(self._data_patch.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_fingerprint_normalize_and_match(self):
        fp = "SHA256:AbC123"
        self.assertTrue(_fingerprints_match(fp, "sha256:abc123"))
        self.assertTrue(_fingerprints_match("SHA256:AbC123", "AbC123"))
        self.assertFalse(_fingerprints_match(fp, "SHA256:AbC124"))
        self.assertFalse(_fingerprints_match(fp, ""))
        self.assertFalse(_fingerprints_match(None, fp))

    def test_classify_mismatch_lists_three_specific_reasons(self):
        reasons = classify_host_key_mismatch("SHA256:old", "SHA256:new")
        codes = [r["code"] for r in reasons]
        self.assertEqual(codes, ["reinstall", "ip_reused", "mitm"])
        for reason in reasons:
            self.assertTrue(reason["zh"])
            self.assertTrue(reason["en"])

    def test_record_get_clear_expected_host_key(self):
        self.assertIsNone(get_expected_host_key(TEST_HOST, 2222))
        record_expected_host_key(TEST_HOST, 2222, "SHA256:abc",
                                 source="oci-create",
                                 instance_id="ocid1.instance.test")
        got = get_expected_host_key(TEST_HOST, 2222)
        self.assertEqual(got["fingerprint"], "SHA256:abc")
        self.assertEqual(got["source"], "oci-create")
        self.assertTrue(clear_expected_host_key(TEST_HOST, 2222))
        self.assertIsNone(get_expected_host_key(TEST_HOST, 2222))

    def test_policy_auto_accepts_matching_expected_fingerprint(self):
        key = _FakeKey()
        fp, _md5 = host_key_fingerprint(key)
        record_expected_host_key(TEST_HOST, 2222, fp, source="manual")
        policy = ConfirmingHostKeyPolicy(TEST_HOST, 2222)
        # 一致：直接返回（不抛错），并写进 known_hosts。
        with patch("web.ssh._write_known_host") as write_mock:
            policy.missing_host_key(None, f"{TEST_HOST}:2222", key)
        write_mock.assert_called_once()
        self.assertEqual(write_mock.call_args.args[:2], (TEST_HOST, 2222))

    def test_policy_blocks_mismatching_expected_fingerprint(self):
        key = _FakeKey()
        record_expected_host_key(TEST_HOST, 2222, "SHA256:expected-old",
                                 source="oci-create")
        policy = ConfirmingHostKeyPolicy(TEST_HOST, 2222)
        with self.assertRaises(HostKeyChangedError) as ctx:
            policy.missing_host_key(None, f"{TEST_HOST}:2222", key)
        exc = ctx.exception
        self.assertEqual(exc.expected_fingerprint, "SHA256:expected-old")
        self.assertEqual([r["code"] for r in exc.mismatch_reasons],
                         ["reinstall", "ip_reused", "mitm"])

    def test_policy_unknown_without_expected_still_raises(self):
        key = _FakeKey()
        policy = ConfirmingHostKeyPolicy(TEST_HOST, 2222)
        with self.assertRaises(UnknownHostKeyError):
            policy.missing_host_key(None, f"{TEST_HOST}:2222", key)

    def test_host_key_error_response_includes_mismatch_reasons(self):
        exc = HostKeyChangedError(
            TEST_HOST, 2222, "SHA256:new", "ssh-ed25519",
            expected_fingerprint="SHA256:old")
        resp = _host_key_error_response(exc)
        self.assertEqual(resp.status_code, 409)
        import json
        body = json.loads(resp.body.decode("utf-8"))
        self.assertEqual(body["code"], "host_key_changed")
        self.assertEqual(body["expected_fingerprint"], "SHA256:old")
        self.assertEqual([r["code"] for r in body["mismatch_reasons"]],
                         ["reinstall", "ip_reused", "mitm"])


class TGHostKeyPendingTest(unittest.TestCase):
    """TG 端：HostKeyPendingError 文案含具体原因，确认键盘只有一按钮。"""

    def test_pending_text_and_single_button(self):
        from tgbot.handlers_client import (HostKeyPendingError,
                                           host_key_confirm_keyboard,
                                           host_key_pending_text)
        exc = HostKeyPendingError(TEST_HOST, 2222, "SHA256:new",
                                  "ssh-ed25519",
                                  expected_fingerprint="SHA256:old",
                                  changed=True)
        text = host_key_pending_text(exc)
        self.assertIn("原指纹：SHA256:old", text)
        self.assertIn("重装", text)
        self.assertIn("中间人", text)
        keyboard = host_key_confirm_keyboard(TEST_HOST, 2222, "SHA256:new")
        rows = keyboard.inline_keyboard
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]), 1)
        import hashlib
        token = hashlib.sha256(
            f"{TEST_HOST}:2222:SHA256:new".encode()).hexdigest()[:16]
        self.assertEqual(rows[0][0].callback_data,
                         f"hk:confirm:{token}")
        self.assertIn("确认并连接", rows[0][0].text)


    def test_old_button_rejected_new_button_confirms(self):
        import asyncio
        from unittest.mock import AsyncMock, MagicMock, patch
        import tgbot.handlers_client as hc
        pending = {"host": TEST_HOST, "port": 2222,
                   "fingerprint": "SHA256:new2", "changed": False}
        context = MagicMock()
        context.user_data = {"hk_pending": pending}
        context.bot.send_message = AsyncMock()
        update = MagicMock()
        update.effective_chat.id = 1
        update.effective_message.reply_text = AsyncMock()
        old = hc.host_key_confirm_keyboard(
            TEST_HOST, 2222, "SHA256:old").inline_keyboard[0][0]
        update.callback_query.data = old.callback_data
        update.callback_query.answer = AsyncMock()
        with patch.object(hc, "confirm_host_key",
                          return_value=True) as confirm:
            asyncio.run(hc.hostkey_callback(update, context))
            confirm.assert_not_called()
            new = hc.host_key_confirm_keyboard(
                TEST_HOST, 2222, "SHA256:new2").inline_keyboard[0][0]
            update.callback_query.data = new.callback_data
            asyncio.run(hc.hostkey_callback(update, context))
            confirm.assert_called_once()


if __name__ == "__main__":
    unittest.main()
