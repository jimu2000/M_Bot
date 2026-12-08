#!/usr/bin/env python3
"""Bot 侧安全审计修复（v2.26.3 审计 S2/S3/S4 与中/低项）的单元测试。

覆盖：grab_spec HMAC 签名与恢复验签、任务路径受信目录、
update_record 字段白名单、公开记录脱敏、凭据库原子写与权限自检、
通知去明文与 chat_id 白名单、固定密码强度、bark openssl 兜底删除、
CF 多副本清理、OCI 字段白名单与换行拒绝、key_file 限制、上传限制、
待确认过期、MCP 白名单与行长上限、子进程白名单环境、presets 分离。
假数据一律用占位符（ocid1.…xxxx / 203.0.113.x / aa:bb:…）。
"""

import asyncio
import json
import os
import stat
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from tgbot import config as bot_config
from tgbot import task_store
from tgbot._secure_io import (atomic_write_json, audit_file_mode,
                              cleanup_stale_temp_files,
                              redact_sensitive_text)


def _tmp_key_env(test):
    """把签名密钥指到临时文件（不碰真实 DATA_DIR）。"""
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    key_path = os.path.join(tmp.name, "task_signing.key")
    patcher = patch.dict(os.environ,
                         {"MBOT_TASK_SIGNING_KEY_FILE": key_path})
    patcher.start()
    test.addCleanup(patcher.stop)
    return key_path


def _allow_user(test, update, uid=123):
    """让 MagicMock update 通过 @require_allowed 白名单。"""
    update.effective_user.id = uid
    patcher = patch("tgbot.config.ALLOWED_USER_IDS", {uid})
    patcher.start()
    test.addCleanup(patcher.stop)
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    key_path = os.path.join(tmp.name, "task_signing.key")
    patcher = patch.dict(os.environ,
                         {"MBOT_TASK_SIGNING_KEY_FILE": key_path})
    patcher.start()
    test.addCleanup(patcher.stop)
    return key_path


class TestSecureIo(unittest.TestCase):

    def test_atomic_write_json_is_0600_and_no_tmp_left(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.json")
            atomic_write_json(path, {"a": 1})
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            with open(path) as f:
                self.assertEqual(json.load(f), {"a": 1})
            self.assertEqual(os.listdir(d), ["x.json"])

    def test_redact_ocid_ip_and_token(self):
        text = ("instance ocid1.instance.oc1..aaaabbbbcccc "
                "ip 203.0.113.10 token=secretvalue")
        out = redact_sensitive_text(text)
        self.assertNotIn("aaaabbbbcccc", out)
        self.assertIn("ocid1.…cccc", out)
        self.assertNotIn("203.0.113.10", out)
        self.assertNotIn("secretvalue", out)

    def test_audit_file_mode_tightens(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            path = f.name
        try:
            os.chmod(path, 0o644)
            self.assertTrue(audit_file_mode(path, 0o600))
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        finally:
            os.unlink(path)

    def test_cleanup_stale_tmp_only(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.path.join(d, "stale.tmp")
            fresh = os.path.join(d, "fresh.tmp")
            keep = os.path.join(d, "keep.json")
            for p in (old, fresh, keep):
                with open(p, "w") as f:
                    f.write("x")
            ancient = time.time() - 90000
            os.utime(old, (ancient, ancient))
            removed = cleanup_stale_temp_files(d, max_age_seconds=3600)
            self.assertEqual(removed, 1)
            self.assertFalse(os.path.exists(old))
            self.assertTrue(os.path.exists(fresh))
            self.assertTrue(os.path.exists(keep))


class TestGrabSpecSigning(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "tasks.json")
        _tmp_key_env(self)
        # P0-10（v2.43.2）：build_grab_spec 会把 notify 里的密码存进
        # 凭据库待取回条目；凭据文件也指到临时路径，不碰真实数据目录。
        self._cred_patch = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE",
            os.path.join(self._tmp.name, "instance_credentials.json"))
        self._cred_patch.start()
        self.addCleanup(self._cred_patch.stop)

    def _spec(self):
        return task_store.build_grab_spec(
            "DEFAULT", "ap-singapore-1", "ocid1.tenancy.oc1..xxxx",
            {"shape": "VM.Standard.A1.Flex", "display_name": "ARM_2026-01-06",
             "count": 1},
            {"chat_id": 654321, "root_password": "pw-test-123"})

    def test_sign_verify_roundtrip(self):
        spec = self._spec()
        self.assertIn("signature", spec)
        self.assertTrue(task_store.verify_grab_spec(spec))

    def test_tamper_fails_verify(self):
        spec = self._spec()
        spec["params"]["count"] = 99
        self.assertFalse(task_store.verify_grab_spec(spec))
        spec2 = self._spec()
        del spec2["signature"]
        self.assertFalse(task_store.verify_grab_spec(spec2))

    def test_update_record_resigns_after_successes_change(self):
        rec = task_store.create_record(self.path, "bot", "grab",
                                       status="running")
        spec = self._spec()
        task_store.update_record(self.path, rec["id"],
                                 fields={"grab_spec": spec})
        stored = task_store.get_record(self.path, rec["id"])["grab_spec"]
        self.assertTrue(task_store.verify_grab_spec(stored))
        # 抢到一台后改 successes 再写回：重签后仍能验过。
        stored["successes"] = [{"instance_id": "ocid1.instance.oc1..aaa1",
                                "attempts": 1, "releases": 0,
                                "elapsed_seconds": 3.0}]
        task_store.update_record(self.path, rec["id"],
                                 fields={"grab_spec": stored})
        stored2 = task_store.get_record(self.path, rec["id"])["grab_spec"]
        self.assertTrue(task_store.verify_grab_spec(stored2))
        self.assertEqual(len(stored2["successes"]), 1)

    def test_update_record_drops_unknown_fields(self):
        rec = task_store.create_record(self.path, "bot", "grab",
                                       status="running")
        updated = task_store.update_record(
            self.path, rec["id"],
            fields={"label": "ok", "evil_field": "x", "id": "forged"})
        self.assertEqual(updated["label"], "ok")
        self.assertEqual(updated["id"], rec["id"])
        self.assertNotIn("evil_field", updated)

    def test_public_record_strips_spec_and_redacts(self):
        rec = {"id": "bot-g1", "detail": "抢到 ocid1.instance.oc1..aaaabbbb",
               "logs": ["[00:00:01] ip 203.0.113.10 上线"],
               "grab_spec": self._spec()}
        view = task_store.public_record(rec)
        self.assertNotIn("grab_spec", view)
        self.assertNotIn("aaaabbbb", view["detail"])
        self.assertNotIn("203.0.113.10", view["logs"][0])
        self.assertNotIn("pw-test-123", json.dumps(view))

    def test_tasks_path_rejects_untrusted_dir(self):
        with patch.dict(os.environ,
                        {"MBOT_TASKS_FILE": "/etc/evil-tasks.json",
                         "MBOT_TASKS_ALLOWED_DIRS": ""}):
            with self.assertRaises(ValueError):
                task_store.tasks_path()

    def test_tasks_path_allows_whitelisted_dir(self):
        with patch.dict(os.environ,
                        {"MBOT_TASKS_FILE": "/tmp/ok-tasks.json",
                         "MBOT_TASKS_ALLOWED_DIRS": "/tmp"}):
            self.assertEqual(task_store.tasks_path(), "/tmp/ok-tasks.json")

    def test_resume_refuses_tampered_spec(self):
        import tgbot.handlers_extra as he
        from tgbot.services import TaskRegistry

        rec = task_store.create_record(self.path, "bot", "grab",
                                       status="running")
        spec = self._spec()
        task_store.update_record(self.path, rec["id"],
                                 fields={"grab_spec": spec})
        # 直接改文件，模拟篡改（签名随之失效）。
        records = task_store.load_records(self.path)
        records[0]["grab_spec"]["params"]["shape"] = "VM.Standard.E5.Flex"
        task_store._write_records_unlocked(self.path, records)
        registry = TaskRegistry(tasks_file=self.path, origin="bot")
        with patch.object(he, "TASKS", registry), \
                patch.object(he, "Grabber") as grabber_cls:
            he.resume_interrupted_grabs()
        grabber_cls.assert_not_called()
        self.assertEqual(
            task_store.get_record(self.path, rec["id"])["status"],
            "cancelled")


class TestInstanceCredentialsSecurity(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name,
                                 "instance_credentials.json")
        self._patch = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE", self.path)
        self._patch.start()
        self.addCleanup(self._patch.stop)
        import tgbot.instance_credentials as ic
        ic._AUDITED = True  # 自检单测里另测，这里不干扰
        self.ic = ic

    def test_save_is_atomic_0600_no_tmp_left(self):
        self.ic.save_credential("ocid1.instance.oc1..aaa1", "pw-test-123",
                                ip="203.0.113.10")
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        # M11：跨进程锁文件 instance_credentials.json.lock 是有意
        # 永久保留的（删锁文件会破坏他人正持有的 flock），本身不含
        # 数据；除它之外不得有临时文件残留。
        # P0-10（v2.43.2）：自动生成的凭据密钥文件 .credential_key
        # 及其锁文件同样是合法常驻文件（0600，不含密码本身）。
        self.assertEqual(sorted(os.listdir(self._tmp.name)),
                         [".credential_key", ".credential_key.lock",
                          "instance_credentials.json",
                          "instance_credentials.json.lock"])
        key_path = os.path.join(self._tmp.name, ".credential_key")
        self.assertEqual(stat.S_IMODE(os.stat(key_path).st_mode), 0o600)
        self.assertEqual(
            self.ic.get_root_password("ocid1.instance.oc1..aaa1"),
            "pw-test-123")

    def test_audit_tightens_wide_mode(self):
        self.ic.save_credential("ocid1.instance.oc1..aaa1", "pw-test-123")
        os.chmod(self.path, 0o644)
        self.ic._AUDITED = False
        self.assertTrue(self.ic.audit_credentials_file())
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_chmod_failure_raises_not_swallowed(self):
        with patch.object(os, "chmod",
                          side_effect=OSError("cannot chmod")):
            with self.assertRaises(OSError):
                self.ic.save_credential("ocid1.instance.oc1..aaa1",
                                        "pw-test-123")

    def test_password_strength(self):
        ok, _ = self.ic.validate_root_password_strength(
            "a1b2c3d4e5f6")
        self.assertTrue(ok)
        ok, reason = self.ic.validate_root_password_strength("short1")
        self.assertFalse(ok)
        self.assertIn("太短", reason)
        ok, _ = self.ic.validate_root_password_strength("abcdefghijkl")
        self.assertFalse(ok)  # 无数字
        ok, _ = self.ic.validate_root_password_strength("abc12345678`")
        self.assertFalse(ok)  # 反引号不允许
        ok, _ = self.ic.validate_root_password_strength("a1" * 16)
        self.assertTrue(ok)


class TestNotifySecurity(unittest.TestCase):

    def test_boot_notice_contains_password_and_port(self):
        # v2.40.0：用户 2026-12-07 明确要求开机成功通知里带 root 密码
        # 明文与 SSH 端口（方便收到通知直接登录），推翻 2026-11-29
        # 审计 S2“通知绝不含密码明文”的旧规则。旧断言（密码不在通知里）
        # 已随规则作废，改断言新行为。
        from tgbot import notify as notify_mod

        text = notify_mod.fmt_boot_success(
            "新加坡", "新加坡", "VM.Standard.A1.Flex", 1, 6, 47,
            [{"name": "ARM_2026-01-06", "public_ip": "203.0.113.10",
              "attempts": 1, "elapsed_seconds": 3.0}],
            root_password="pw-test-123", ssh_port=16789, dd=True)
        self.assertIn("pw-test-123", text)
        self.assertIn("root密码：pw-test-123", text)
        self.assertIn("SSH端口：16789", text)
        self.assertIn("正在 DD", text)

    def test_chat_id_outside_allowlist_refused(self):
        from tgbot import notify as notify_mod

        with patch.object(notify_mod, "ALLOWED_USER_IDS", {111}), \
                patch.object(notify_mod.urllib.request, "urlopen") as urlopen:
            ok, err, _mid = notify_mod.send_telegram_message_full(
                "T", 999, "hi")
        self.assertFalse(ok)
        self.assertIn("不在白名单", err)
        urlopen.assert_not_called()

    def test_notify_boot_success_text_has_password_and_port(self):
        # 同上：v2.40.0 起 TG/Bark 双通道通知正文都带密码与端口。
        from tgbot import notify as notify_mod

        with patch.object(notify_mod, "ALLOWED_USER_IDS", {1}), \
                patch.object(notify_mod, "send_telegram_message",
                             return_value=(True, "")) as tg, \
                patch.object(notify_mod, "send_bark",
                             return_value=(True, "")) as bark:
            notify_mod.notify_boot_success(
                "T", 1, "新加坡", "新加坡", "VM.Standard.A1.Flex",
                1, 6, 47,
                [{"name": "ARM_2026-01-06", "public_ip": "203.0.113.10",
                  "attempts": 1, "elapsed_seconds": 3.0}],
                root_password="pw-test-123", ssh_port=22, dd=False)
        self.assertIn("pw-test-123", tg.call_args[0][2])
        self.assertIn("root密码：pw-test-123", tg.call_args[0][2])
        self.assertIn("SSH端口：22", tg.call_args[0][2])
        self.assertIn("可以正常登录了", tg.call_args[0][2])
        self.assertIn("pw-test-123", bark.call_args[0][1])


class TestBootFormSummary(unittest.TestCase):

    def test_summary_never_prints_password(self):
        from tgbot import boot_form

        preset = {"shape": "VM.Standard.A1.Flex", "ocpus": 1,
                  "memory_gb": 6, "display_name": "ARM_2026-01-06",
                  "count": 1, "root_login": True,
                  "root_password": "pw-test-123",
                  "assign_public_ip": True}
        text = boot_form.fmt_boot_form_summary(preset, True, "")
        self.assertNotIn("pw-test-123", text)
        self.assertIn("已生成", text)

    def test_generate_rejects_weak_fixed_password(self):
        from tgbot import boot_form

        with patch.dict(os.environ,
                        {"MBOT_FIXED_ROOT_PASSWORD": "weak1"}):
            with self.assertRaises(ValueError):
                boot_form.generate_root_password()
        with patch.dict(os.environ,
                        {"MBOT_FIXED_ROOT_PASSWORD": "Abc123456789"}):
            self.assertEqual(boot_form.generate_root_password(),
                             "Abc123456789")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MBOT_FIXED_ROOT_PASSWORD", None)
            pw = boot_form.generate_root_password()
        self.assertEqual(len(pw), 32)


class TestBarkNoOpensslFallback(unittest.TestCase):

    def test_no_openssl_fallback_function(self):
        import tgbot.bark as bark_mod

        self.assertFalse(hasattr(bark_mod, "_encrypt_openssl"))

    def test_missing_cryptography_raises_helpful_error(self):
        import tgbot.bark as bark_mod

        with patch.object(bark_mod, "_encrypt_cryptography",
                          side_effect=ImportError("no crypto")):
            with self.assertRaises(RuntimeError) as ctx:
                bark_mod.encrypt_payload(b"hello", "K" * 32)
        self.assertIn("cryptography", str(ctx.exception))
        self.assertNotIn("openssl", str(ctx.exception).lower()
                         .replace("绝不走 openssl", ""))


class TestCfClearMultiCopy(unittest.TestCase):

    def test_clear_removes_file_and_oci_section(self):
        from tgbot import cf_config

        with tempfile.TemporaryDirectory() as d:
            cf_path = os.path.join(d, "cloudflare.json")
            with open(cf_path, "w") as f:
                json.dump({"api_token": "tok", "api_key": "",
                           "email": ""}, f)
            oci_path = os.path.join(d, "oci_config")
            with open(oci_path, "w") as f:
                f.write("[DEFAULT]\nuser = ocid1.user.oc1..xxxx\n\n"
                        "[cloudflare]\ncf_token = tok\n")
            result = cf_config.clear_cf_config(path=cf_path,
                                               oci_path=oci_path)
            self.assertTrue(result["file"])
            self.assertTrue(result["oci_section"])
            self.assertFalse(os.path.exists(cf_path))
            with open(oci_path) as f:
                content = f.read()
            self.assertIn("[DEFAULT]", content)
            self.assertNotIn("[cloudflare]", content)
            self.assertNotIn("tok", content)


class TestMbotConfigWhitelist(unittest.TestCase):

    def test_write_oci_config_rejects_unknown_key(self):
        import mbot_config

        cfg = {"oci": {"profiles": {"DEFAULT": {
            "user": "ocid1.user.oc1..xxxx", "region": "ap-singapore-1",
            "evil_key": "x"}}}}
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                mbot_config.write_oci_config(
                    cfg, os.path.join(d, "oci_config"))

    def test_write_oci_config_rejects_newline_value(self):
        import mbot_config

        cfg = {"oci": {"profiles": {"DEFAULT": {
            "user": "ocid1.user.oc1..xxxx\ninjected = 1",
            "region": "ap-singapore-1"}}}}
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                mbot_config.write_oci_config(
                    cfg, os.path.join(d, "oci_config"))

    def test_write_oci_config_allows_pass_phrase(self):
        import mbot_config

        cfg = {"oci": {"profiles": {"DEFAULT": {
            "user": "ocid1.user.oc1..xxxx",
            "fingerprint": "aa:bb", "key_file": "/root/1.pem",
            "tenancy": "ocid1.tenancy.oc1..xxxx",
            "region": "ap-singapore-1", "pass_phrase": "secret"}}}}
        with tempfile.TemporaryDirectory() as d:
            ini = os.path.join(d, "oci_config")
            self.assertTrue(mbot_config.write_oci_config(cfg, ini))
            with open(ini) as f:
                self.assertIn("pass_phrase = secret", f.read())


class TestHandlersClientSecurity(unittest.TestCase):

    def test_parse_rejects_unknown_key(self):
        import tgbot.handlers_client as hc

        text = ("[NEWACC]\nuser = ocid1.user.oc1..xxxx\n"
                "fingerprint = aa:bb\ntenancy = ocid1.tenancy.oc1..xxxx\n"
                "region = ap-singapore-1\nkey_file = /root/1.pem\n"
                "evil_key = 1\n")
        parsed = hc.parse_oci_config_text(text)
        self.assertIn("未知键", parsed["error"])

    def test_parse_rejects_newline_value(self):
        import tgbot.handlers_client as hc

        text = ("[NEWACC]\nuser = ocid1.user.oc1..xxxx\n"
                "fingerprint = aa:bb\ntenancy = ocid1.tenancy.oc1..xxxx\n"
                "region = ap-singapore-1\n"
                "key_file = /root/1.pem\n"
                "  injected = 1\n")
        parsed = hc.parse_oci_config_text(text)
        self.assertIsNotNone(parsed["error"])
        self.assertIn("换行", parsed["error"])

    def test_parse_rejects_non_pem_key_file(self):
        import tgbot.handlers_client as hc

        text = ("[NEWACC]\nuser = ocid1.user.oc1..xxxx\n"
                "fingerprint = aa:bb\ntenancy = ocid1.tenancy.oc1..xxxx\n"
                "region = ap-singapore-1\nkey_file = /root/1.key\n")
        parsed = hc.parse_oci_config_text(text)
        self.assertIn(".pem", parsed["error"])

    def test_normalize_rejects_non_pem(self):
        import tgbot.handlers_client as hc

        with self.assertRaises(ValueError):
            hc.normalize_oci_key_file("X", {"key_file": "/root/1.key"})

    def test_upload_text_too_long_rejected(self):
        import tgbot.handlers_client as hc

        update = MagicMock()
        context = MagicMock()
        context.user_data = {}
        _allow_user(self, update)
        with patch.object(hc, "_reply",
                          new=AsyncMock()) as reply:
            asyncio.run(hc._handle_uploadapi_text(
                update, context, "x" * (hc.UPLOAD_MAX_TEXT_CHARS + 1)))
        reply.assert_awaited_once()
        self.assertIn("过长", reply.await_args[0][2])

    def test_upload_document_bad_extension_rejected(self):
        import tgbot.handlers_client as hc

        update = MagicMock()
        update.effective_message.document.file_name = "config.exe"
        update.effective_message.document.file_size = 100
        context = MagicMock()
        context.user_data = {"ua_awaiting": True}
        _allow_user(self, update)
        with patch.object(hc, "_reply", new=AsyncMock()) as reply:
            asyncio.run(hc.handle_client_document(update, context))
        reply.assert_awaited_once()
        self.assertIn(".txt", reply.await_args[0][2])

    def test_upload_document_too_big_rejected(self):
        import tgbot.handlers_client as hc

        update = MagicMock()
        update.effective_message.document.file_name = "config.txt"
        update.effective_message.document.file_size = hc.UPLOAD_MAX_BYTES + 1
        context = MagicMock()
        context.user_data = {"ua_awaiting": True}
        _allow_user(self, update)
        with patch.object(hc, "_reply", new=AsyncMock()) as reply:
            asyncio.run(hc.handle_client_document(update, context))
        reply.assert_awaited_once()
        self.assertIn("过大", reply.await_args[0][2])

    def test_ua_pending_expired(self):
        import tgbot.handlers_client as hc

        update = MagicMock()
        update.callback_query.data = "ua:confirm"
        context = MagicMock()
        context.user_data = {"ua_pending": {
            "profiles": [{"profile": "X", "fields": {}}],
            "cloudflare": None,
            "created_at": time.monotonic() - 601}}
        _allow_user(self, update)
        with patch.object(hc, "_reply", new=AsyncMock()) as reply:
            asyncio.run(hc.uploadapi_callback(update, context))
        reply.assert_awaited_once()
        self.assertIn("过期", reply.await_args[0][2])
        self.assertNotIn("ua_pending", context.user_data)

    def test_audit_log_redacts_password_param(self):
        import tgbot.handlers_client as hc

        with self.assertLogs("tgbot.handlers_client", level="INFO") as logs:
            hc._audit_command(123, "host-1",
                              "deploy --password=hunter2 --token abc")
        joined = "\n".join(logs.output)
        self.assertNotIn("hunter2", joined)
        self.assertIn("123", joined)


class TestOciPendingExpiry(unittest.TestCase):

    def test_oci_pending_expired(self):
        import tgbot.handlers_menu as hm

        update = MagicMock()
        update.callback_query.data = "oci:confirm"
        update.callback_query.answer = AsyncMock()
        context = MagicMock()
        context.user_data = {"oci_pending": {
            "kind": "oci", "profiles": [], "cloudflare": None,
            "created_at": time.monotonic() - 601}}
        _allow_user(self, update)
        with patch.object(hm, "_reply", new=AsyncMock()) as reply:
            asyncio.run(hm.oci_callback(update, context))
        reply.assert_awaited_once()
        self.assertIn("过期", reply.await_args[0][2])


class TestBillingProtectList(unittest.TestCase):

    def test_ocid_protects(self):
        from tgbot import billing

        with patch.object(billing, "NEVER_STOP_OCIDS",
                          {"ocid1.instance.oc1..work1"}):
            self.assertTrue(billing.is_protected_instance(
                {"id": "ocid1.instance.oc1..work1",
                 "display-name": "other"}))

    def test_display_name_still_protects_with_warning(self):
        from tgbot import billing

        self.assertTrue(billing.is_protected_instance(
            {"id": "ocid1.instance.oc1..zzz",
             "display-name": "2026-11-12 02:26"}))
        self.assertFalse(billing.is_protected_instance(
            {"id": "ocid1.instance.oc1..zzz",
             "display-name": "random-name"}))


class TestClientOpsEnvAllowlist(unittest.TestCase):

    def test_subprocess_env_excludes_secrets(self):
        from tgbot import client_ops

        with patch.dict(os.environ,
                        {"MBOT_TELEGRAM_TOKEN": "secret-token",
                         "MBOT_FIXED_ROOT_PASSWORD": "secret-pw",
                         "CF_API_KEY": "secret-key",
                         "PATH": "/usr/bin:/bin", "HOME": "/root"}):
            env = client_ops._subprocess_env()
        self.assertNotIn("MBOT_TELEGRAM_TOKEN", env)
        self.assertNotIn("MBOT_FIXED_ROOT_PASSWORD", env)
        self.assertNotIn("CF_API_KEY", env)
        self.assertEqual(env["PATH"], "/usr/bin:/bin")
        self.assertEqual(env["HOME"], "/root")


class TestMcpServerSecurity(unittest.TestCase):

    def test_instance_detail_whitelist(self):
        import mcp_server

        detail = {"id": "ocid1.instance.oc1..aaa1",
                  "display-name": "test-1",
                  "shape": "VM.Standard.A1.Flex",
                  "lifecycle-state": "RUNNING",
                  "metadata": {"secret": "x"},
                  "defined-tags": {"k": "v"},
                  "shape-config": {"ocpus": 1},
                  "freeform-tags": {"a": "b"}}
        # M4：实例详情工具先校验调用方身份；测试环境服务端绑定
        # profile 未配置 API 用户，故直接给一个假调用方 OCID（未登
        # 记的调用方按只读处理，只读仍可读详情，测的是字段白名单）。
        with patch.object(mcp_server.oci_instance, "get_instance",
                          return_value={"data": detail}), \
                patch.object(mcp_server, "_make_client",
                             return_value=MagicMock()), \
                patch.object(mcp_server, "_server_actor_ocid",
                             return_value="ocid1.user.oc1..testxxxx"):
            result = mcp_server.oci_instance_detail(
                "ocid1.instance.oc1..aaa1")
        self.assertTrue(result["ok"])
        self.assertNotIn("metadata", result["data"])
        self.assertNotIn("defined-tags", result["data"])
        self.assertNotIn("freeform-tags", result["data"])
        self.assertEqual(result["data"]["display-name"], "test-1")

    def test_error_redacted(self):
        import mcp_server

        result = mcp_server._error_result(
            ValueError("bad ocid1.instance.oc1..aaaabbbb at 203.0.113.10"))
        self.assertNotIn("aaaabbbb", result["error"])
        self.assertNotIn("203.0.113.10", result["error"])

    def test_overlong_line_rejected(self):
        import io
        import mcp_server

        line = ("{\"jsonrpc\": \"2.0\", \"id\": 1, "
                "\"method\": \"tools/list\", \"params\": {}}")
        long_line = "x" * (mcp_server.MAX_REQUEST_LINE_CHARS + 1)
        out = io.StringIO()
        mcp_server.serve_stdio(io.StringIO(long_line + "\n" + line + "\n"),
                               out)
        responses = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual(responses[0]["error"]["code"], -32700)
        self.assertIn("超长", responses[0]["error"]["message"])
        self.assertEqual(responses[1]["result"]["tools"][0]["name"],
                         "oci_list_instances")

    def test_arg_too_long(self):
        import mcp_server

        with patch.object(mcp_server, "_make_client",
                          return_value=MagicMock()):
            result = mcp_server.oci_instance_detail("x" * 5000)
        self.assertFalse(result["ok"])
        self.assertIn("过长", result["error"])


class TestPaidProfilesAtomic(unittest.TestCase):

    def test_save_is_0600(self):
        from tgbot import paid_profiles

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "paid_profiles.json")
            with patch.object(paid_profiles, "PAID_PROFILES_FILE", path):
                paid_profiles.save_paid_profiles({"DEFAULT"})
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            with open(path) as f:
                self.assertEqual(json.load(f), {"paid": ["DEFAULT"]})


class TestCpuOsCacheAtomic(unittest.TestCase):
    """cpu_model / os_version 缓存写盘改为原子写 + 0600（S4 补漏）。

    两文件原先是直接 open("w")（cpu_model）或固定 ".tmp" 名
    （os_version），现在统一走 atomic_write_json。
    """

    def test_cpu_model_save_is_atomic_0600(self):
        from tgbot import cpu_model as cm

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "cpu_models.json")
            with patch.object(cm, "CPU_MODELS_FILE", path):
                cm.save_cpu_model("ocid1.instance.oc1..aaaa",
                                  "AMD EPYC 7J13")
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(
                    os.stat(os.path.dirname(path)).st_mode), 0o700)
                with open(path) as f:
                    data = json.load(f)
                self.assertEqual(data["ocid1.instance.oc1..aaaa"]["model"],
                                 "AMD EPYC 7J13")
                self.assertEqual(os.listdir(os.path.dirname(path)),
                                 ["cpu_models.json"])

    def test_os_version_save_is_atomic_0600_no_fixed_tmp(self):
        from tgbot import os_version as ov

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "os_versions.json")
            with patch.object(ov, "OS_VERSIONS_FILE", path):
                ov.save_os_version("ocid1.instance.oc1..aaaa",
                                   "Debian 13.7")
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
                with open(path) as f:
                    data = json.load(f)
                self.assertEqual(data["ocid1.instance.oc1..aaaa"]["version"],
                                 "Debian 13.7")
                # 不再留下固定名 .tmp 残留。
                self.assertEqual(os.listdir(d), ["os_versions.json"])

    def test_data_dir_makedirs_are_0700(self):
        from tgbot import cpu_policy as cp

        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "newdir")
            with patch.object(bot_config, "DATA_DIR", target):
                self.assertTrue(cp.save_cpu_policy(["7J13"]))
            self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o700)


class TestPresetsSeparation(unittest.TestCase):

    def test_production_presets_deduped_no_password(self):
        import json as _json
        import re as _re
        from datetime import datetime as _datetime

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        presets_path = os.path.join(root, "tgbot", "presets.json")
        if not os.path.exists(presets_path):
            # presets.json 是部署数据（.gitignore，不进仓库）：
            # fresh clone 里没有，跳过而不是报错。
            self.skipTest("tgbot/presets.json 不存在（部署数据，未进仓库）")
        with open(presets_path) as f:
            prod = _json.load(f)
        # No entry may carry a root password.
        self.assertTrue(all("root_password" not in p for p in prod))
        # Dedup: no duplicate (display_name, saved_at) pairs.
        pairs = [(p.get("display_name"), p.get("saved_at")) for p in prod]
        self.assertEqual(len(pairs), len(set(pairs)))
        # The production entries must be present — by shape, not by
        # literal dates: the desensitization sync rewrites literal
        # 2026-11-* dates in test files, so pinning the exact
        # (name, saved_at) pairs breaks this test in the public repo
        # while the real presets.json keeps real dates. (Other test
        # files may append entries during a run — see
        # tests/test_web_grab_cpu.py — so no exact-count assertion.)
        names = [p.get("display_name") for p in prod]
        self.assertIn("e2-micro", names)
        arm = [n for n in names if isinstance(n, str)
               and _re.fullmatch(r"ARM_\d{4}-\d{2}-\d{2}", n)]
        self.assertGreaterEqual(len(arm), 3)
        for p in prod:
            name = p.get("display_name")
            if name == "e2-micro" or (
                    isinstance(name, str)
                    and _re.fullmatch(r"ARM_\d{4}-\d{2}-\d{2}", name)):
                # saved_at must be a valid ISO-8601 timestamp.
                _datetime.fromisoformat(p["saved_at"].replace("Z", "+00:00"))
        with open(os.path.join(
                root, "tests", "fixtures",
                "presets_test_data.json")) as f:
            fixture = _json.load(f)
        self.assertEqual(len(fixture), 71)


class TestTaskLogRedactionAtWrite(unittest.TestCase):
    """任务日志写盘时脱敏（v2.27.0 Bot 组补齐）：detail / log 进文件
    前先过滤 OCID / IP / Token 形态，不只靠公开视图脱敏。"""

    def test_update_record_redacts_detail_and_log_on_disk(self):
        path = os.path.join(tempfile.mkdtemp(), "tasks.json")
        rec = task_store.create_record(path, "bot", "grab", detail="init")
        task_store.update_record(
            path, rec["id"],
            detail="实例 ocid1.instance.oc1..xxxxxxxx 已开，IP 203.0.113.7",
            log="token=xxxx 连接 203.0.113.7")
        stored = task_store.get_record(path, rec["id"])
        self.assertNotIn("ocid1.instance.oc1..xxxxxxxx",
                         stored["detail"])
        self.assertNotIn("203.0.113.7", stored["detail"])
        self.assertNotIn("203.0.113.7", stored["logs"][0])
        self.assertNotIn("token=xxxx", stored["logs"][0])
        self.assertIn("已开", stored["detail"])


class TestRemoveOciProfileAtomic(unittest.TestCase):
    """删 profile 改原子写盘（v2.27.0 Bot 组补齐）：mkstemp +
    os.replace，0600，不留 .tmp，旧的直接 open("w") + 吞 chmod 失败已删。"""

    def test_remove_is_0600_and_keeps_other_sections(self):
        import tgbot.handlers_client as hc

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "oci_config")
            with open(path, "w", encoding="utf-8") as f:
                f.write("[KEEP]\nuser = ocid1.user.oc1..xxxx\n\n"
                        "[DROP]\nuser = ocid1.user.oc1..yyyy\n")
            os.chmod(path, 0o644)
            self.assertTrue(hc.remove_oci_profile("DROP", path))
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            with open(path, encoding="utf-8") as f:
                content = f.read()
            self.assertIn("[KEEP]", content)
            self.assertNotIn("[DROP]", content)
            self.assertEqual(os.listdir(d), ["oci_config"])


class TestGuardPublicKeyEnvAllowlist(unittest.TestCase):
    """cpu_policy 的 ssh-keygen 子进程只拿白名单环境变量
    （v2.27.0 Bot 组补齐；client_ops 已有白名单，这里是漏掉的一处）。"""

    def test_ssh_keygen_gets_allowlisted_env_only(self):
        from tgbot import cpu_policy

        proc = MagicMock()
        proc.returncode = 0
        proc.stdout = "ssh-ed25519 AAAAxxxx\n"
        with tempfile.TemporaryDirectory() as tmpdir:
            priv = os.path.join(tmpdir, "guard")
            with open(priv, "w", encoding="utf-8") as f:
                f.write("fake private key")
            with patch("tgbot.config.GUARD_SSH_KEY", priv), \
                    patch.dict(os.environ,
                               {"MBOT_TELEGRAM_TOKEN": "xxxx",
                                "MBOT_FIXED_ROOT_PASSWORD": "xxxx"}), \
                    patch.object(cpu_policy.subprocess, "run",
                                 return_value=proc) as mock_run:
                self.assertEqual(cpu_policy.get_guard_public_key(),
                                 "ssh-ed25519 AAAAxxxx")
            env = mock_run.call_args[1]["env"]
            self.assertNotIn("MBOT_TELEGRAM_TOKEN", env)
            self.assertNotIn("MBOT_FIXED_ROOT_PASSWORD", env)
            self.assertIn("PATH", env)


class TestBarkGenkeyAudit(unittest.TestCase):
    """Bark Key 生成记审计日志（v2.27.0 Bot 组补齐）：只记用户，
    Key 值绝不进日志；Key 仍只在回复里显示一次。"""

    def test_genkey_go_logs_audit_without_key_value(self):
        import tgbot.handlers_extra as he

        update = MagicMock()
        update.callback_query.data = "bark:genkey:go"
        update.effective_chat.id = 654321
        update.effective_user.id = 123
        context = MagicMock()
        context.user_data = {}
        context.bot.send_photo = AsyncMock()
        cfg = {"url": "", "key": "", "enabled": False, "chat_id": None}

        def _load():
            return dict(cfg)

        def _save(c, path=None):
            cfg.update(c)

        _allow_user(self, update)
        with patch.object(he, "load_bark_config",
                          side_effect=_load), \
                patch.object(he, "save_bark_config",
                             side_effect=_save), \
                patch.object(he, "_reply", new=AsyncMock()), \
                self.assertLogs("tgbot.handlers_extra",
                                level="INFO") as logs:
            asyncio.run(he.bark_callback(update, context))
        self.assertEqual(len(cfg["key"]), 32)
        joined = "\n".join(logs.output)
        self.assertIn("Bark Key 已重新生成", joined)
        self.assertIn("123", joined)
        self.assertNotIn(cfg["key"], joined)


class TestOciUploadLimits(unittest.TestCase):
    """/oci 入口与 /uploadapi 同限（v2.27.0 Bot 组补齐）：文件大小 /
    扩展名 / 粘贴文本长度，之前 /oci 三项全无。"""

    def test_oci_text_too_long_rejected(self):
        import tgbot.handlers_menu as hm

        update = MagicMock()
        context = MagicMock()
        context.user_data = {"oci_awaiting": True}
        _allow_user(self, update)
        with patch.object(hm, "_reply", new=AsyncMock()) as reply:
            asyncio.run(hm._handle_oci_config_text(
                update, context,
                "x" * (hm.UPLOAD_MAX_TEXT_CHARS + 1)))
        reply.assert_awaited_once()
        self.assertIn("过长", reply.await_args[0][2])

    def test_oci_document_bad_extension_rejected(self):
        import tgbot.handlers_menu as hm

        update = MagicMock()
        update.effective_message.document.file_name = "config.exe"
        update.effective_message.document.file_size = 100
        context = MagicMock()
        context.user_data = {"oci_awaiting": True}
        _allow_user(self, update)
        with patch.object(hm, "_reply", new=AsyncMock()) as reply:
            asyncio.run(hm.handle_oci_document(update, context))
        reply.assert_awaited_once()
        self.assertIn(".txt", reply.await_args[0][2])

    def test_oci_document_too_big_rejected(self):
        import tgbot.handlers_menu as hm

        update = MagicMock()
        update.effective_message.document.file_name = "config.txt"
        update.effective_message.document.file_size = (
            hm.UPLOAD_MAX_BYTES + 1)
        context = MagicMock()
        context.user_data = {"oci_awaiting": True}
        _allow_user(self, update)
        with patch.object(hm, "_reply", new=AsyncMock()) as reply:
            asyncio.run(hm.handle_oci_document(update, context))
        reply.assert_awaited_once()
        self.assertIn("过大", reply.await_args[0][2])


if __name__ == "__main__":
    unittest.main()
