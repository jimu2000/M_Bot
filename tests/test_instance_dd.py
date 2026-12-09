#!/usr/bin/env python3
"""一键 DD 的单元测试（v2.43.8+，只改 staging；一键 DD 取代已删的“重置镜像”）。

覆盖：
  - 保护拒绝：面板本机与哨兵按公网 IP 拒绝（真实 IP 从服务端环境变量
    MBOT_PROTECTED_DD_IPS 读，绝不进仓库；测试用文档网段夹具 patch 保护集合）；
  - 默认值：Debian 13、密码登录保持开启（disable_password_login=False）、
    IPv6 关闭、加 guard 公钥、装安全加固；触发端口取自凭据库（无记录时 22），
    新端口默认 DD_SSH_PORT（16789）；
  - 密码：留空用凭据库、两处都没有 400、非法密码 400；
  - 并发：已有进行中 DD / 换 IP 任务时 409；
  - DD 禁用：ValueError；未运行 / 无公网 IP：ValueError；
  - dd_done 后存凭据、防火墙清旧端口、notify_dd_done、任务仍 running；
    init_done 后任务 done；触发失败后任务 failed + notify_dual；
  - 路由：confirm 缺失 / 名不符 400、保护 403、并发 409、成功 200 带 task_id；
    不带重新认证也能调通（2026-12-09 用户定：只留实例名确认）；
    已删的 /reinstall 路由返回 404；
  - 触发端口：默认 22、传参走指定端口；
  - 机器人：点一键DD 直接发确认消息挂“确认 DD”按钮（不再打字输实例名，
    不再二次确认）、点确认后启动、无密码时补问、有密码时不问、
    保护 / 409 回复；键盘含“一键DD”且无“重装系统”；
  - 前端：模板含 #dd-modal 与字段、instances.js 含 dd 接线（一键 DD 在原来
    “重置镜像”的位置）、i18n 键齐全；重装标记（弹窗/按钮/i18n 键）已清零。

运行：python3 -m unittest tests.test_instance_dd -v
全部占位符，不出现真实 OCID / IP（夹具只用文档网段 203.0.113.0/24）。
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import ANY, AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import oci.dd_init as dd_init
from oci.dd_init import DD_SSH_PORT, trigger_dd_via_ssh
from web.auth import hash_password
from web.tasks import (
    InstanceTaskConflict,
    ProtectedInstanceError,
    TaskRegistry,
    start_instance_dd,
)

# Placeholders (no real OCID / IP in tests; fixtures use only the
# documentation range 203.0.113.0/24, which the desensitization scan
# excludes). 占位符（测试里不出现真实 OCID / IP；夹具只用文档网段
# 203.0.113.0/24，脱敏扫描排除该网段）。
FAKE_INSTANCE = "ocid1.instance.oc1..testxxxx"
FAKE_IP = "203.0.113.10"
# 受保护实例的测试替身 IP（文档网段）：测试里 patch 保护集合为这两项。
TEST_PROTECTED_1 = "203.0.113.200"
TEST_PROTECTED_2 = "203.0.113.201"
# DD 密码只允许字母数字与 -（validate_dd_password 禁 ! 等字符）。
VALID_PASSWORD = "DdTestPass0123456789abcdefghij"
INVALID_PASSWORD = "bad pass!"


# ---------------------------------------------------------------------------
# 保护识别
# ---------------------------------------------------------------------------

class TestIsProtectedDdTarget(unittest.TestCase):
    def setUp(self):
        self._patch = patch(
            "oci.dd_init.PROTECTED_DD_PUBLIC_IPS",
            frozenset({TEST_PROTECTED_1, TEST_PROTECTED_2}))
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_protected_ips(self):
        self.assertTrue(dd_init.is_protected_dd_target(TEST_PROTECTED_1))
        self.assertTrue(dd_init.is_protected_dd_target(TEST_PROTECTED_2))

    def test_normal_ip_not_protected(self):
        self.assertFalse(dd_init.is_protected_dd_target(FAKE_IP))
        self.assertFalse(dd_init.is_protected_dd_target("203.0.113.99"))
        self.assertFalse(dd_init.is_protected_dd_target(None))
        self.assertFalse(dd_init.is_protected_dd_target(""))


# ---------------------------------------------------------------------------
# 后端入口 web.tasks.start_instance_dd
# ---------------------------------------------------------------------------

class StartInstanceDdTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.registry = TaskRegistry(
            tasks_file=os.path.join(self._tmp.name, "tasks.json"))
        self.cli = MagicMock()
        self.cli.region = "ap-singapore-1"
        self._patches = []

        def _patch(target, **kwargs):
            p = patch(target, **kwargs)
            self._patches.append(p)
            return p.start()

        self.mock_trigger = _patch("web.tasks.start_dd_trigger_and_init")
        self.mock_payload = _patch(
            "web.tasks._dd_security_payload",
            return_value=([], "script", ["ssh-ed25519 AAAA guard"], []))
        self.mock_resolve = _patch("web.tasks.resolve_root_password",
                                   return_value=VALID_PASSWORD)
        self.mock_port = _patch("web.tasks.get_ssh_port", return_value=None)
        self.mock_fw = _patch("web.tasks.sync_ssh_port_firewall_for_dd")
        self.mock_done = _patch("web.tasks.notify_dd_done")
        self.mock_dual = _patch("web.tasks.notify_dual")
        self.mock_save = _patch("web.tasks.save_credential")
        self.mock_delos = _patch("web.tasks.delete_os_version")
        self._dd_enabled = patch("web.tasks.DD_ENABLED", True)
        self._dd_enabled.start()
        self.addCleanup(self._dd_enabled.stop)
        # 受保护集合 patch 成文档网段替身 IP（真实 IP 从服务端 env 读，不进测试）。
        self._protected_patch = patch(
            "oci.dd_init.PROTECTED_DD_PUBLIC_IPS",
            frozenset({TEST_PROTECTED_1, TEST_PROTECTED_2}))
        self._protected_patch.start()
        self.addCleanup(self._protected_patch.stop)

    def _start(self, **kwargs):
        params = dict(name="test-a1", public_ip=FAKE_IP,
                      lifecycle_state="RUNNING",
                      shape="VM.Standard.A1.Flex",
                      region_code="ap-singapore-1",
                      token="tok", chat_id=123)
        params.update(kwargs)
        return start_instance_dd(self.registry, self.cli, FAKE_INSTANCE,
                                 **params)

    def test_happy_path_defaults(self):
        """默认值：密码登录开、IPv6 关、guard 公钥、装安全加固、触发端口 22、新端口 16789。"""
        task_id = self._start()
        task = self.registry.get(task_id)
        self.assertEqual(task["kind"], "dd")
        self.assertEqual(task["status"], "running")
        self.mock_trigger.assert_called_once()
        _args, kwargs = self.mock_trigger.call_args
        self.assertEqual(kwargs["disable_password_login"], False)
        self.assertEqual(kwargs["enable_ipv6"], False)
        self.assertEqual(kwargs["ssh_keys"], ["ssh-ed25519 AAAA guard"])
        self.assertEqual(kwargs["user_ssh_keys"], [])
        self.assertEqual(kwargs["trigger_ssh_port"], 22)
        self.assertEqual(kwargs["port"], DD_SSH_PORT)
        self.assertEqual(kwargs["instance_name"], "test-a1")
        # DD 前先放行新端口。
        self.mock_fw.assert_called_once_with(
            self.cli, FAKE_INSTANCE, DD_SSH_PORT, log=ANY)

    def test_recorded_port_used_for_trigger_and_new_system(self):
        """凭据库记了当前 SSH 端口时，触发与新系统都用它。"""
        self.mock_port.return_value = 16789
        task_id = self._start()
        self.assertIsNotNone(self.registry.get(task_id))
        _args, kwargs = self.mock_trigger.call_args
        self.assertEqual(kwargs["trigger_ssh_port"], 16789)
        self.assertEqual(kwargs["port"], 16789)

    def test_typed_password_used(self):
        self._start(root_password=VALID_PASSWORD)
        _args, kwargs = self.mock_trigger.call_args
        self.assertEqual(kwargs["password"] if "password" in kwargs
                         else _args[1], VALID_PASSWORD)
        self.mock_resolve.assert_not_called()

    def test_no_password_anywhere_raises(self):
        self.mock_resolve.return_value = None
        with self.assertRaisesRegex(ValueError, "root 密码"):
            self._start()
        self.mock_trigger.assert_not_called()

    def test_invalid_password_raises(self):
        with self.assertRaisesRegex(ValueError, "不符合 DD 要求"):
            self._start(root_password=INVALID_PASSWORD)
        self.mock_trigger.assert_not_called()

    def test_protected_instance_refused(self):
        for ip in (TEST_PROTECTED_1, TEST_PROTECTED_2):
            with self.subTest(ip=ip):
                with self.assertRaises(ProtectedInstanceError):
                    self._start(public_ip=ip)
        self.mock_trigger.assert_not_called()

    def test_not_running_refused(self):
        with self.assertRaisesRegex(ValueError, "未运行"):
            self._start(lifecycle_state="STOPPED")
        self.mock_trigger.assert_not_called()

    def test_no_public_ip_refused(self):
        with self.assertRaisesRegex(ValueError, "公网 IP"):
            self._start(public_ip=None)
        self.mock_trigger.assert_not_called()

    def test_dd_disabled_refused(self):
        with patch("web.tasks.DD_ENABLED", False):
            with self.assertRaisesRegex(ValueError, "DD 已暂停维护"):
                self._start()
        self.mock_trigger.assert_not_called()

    def test_blocking_change_ip_task_conflicts(self):
        # label 含实例 OCID（public_record 只脱敏 detail 不脱敏 label，
        # 与 test_change_ip_rejects_concurrent_running 同款写法）。
        blocking = self.registry.create(
            "change-ip", detail=f"换 IP {FAKE_INSTANCE}",
            label=f"换 IP · {FAKE_INSTANCE}")
        self.registry.set_status(blocking, "running")
        with self.assertRaises(InstanceTaskConflict):
            self._start()
        self.mock_trigger.assert_not_called()

    def test_blocking_dd_task_conflicts(self):
        blocking = self.registry.create(
            "dd", detail=f"DD {FAKE_INSTANCE}", label=f"DD · {FAKE_INSTANCE}")
        self.registry.set_status(blocking, "running")
        with self.assertRaises(InstanceTaskConflict):
            self._start()
        self.mock_trigger.assert_not_called()

    def test_finished_task_does_not_block(self):
        old = self.registry.create(
            "change-ip", detail=f"换 IP {FAKE_INSTANCE}",
            label=f"换 IP · {FAKE_INSTANCE}")
        self.registry.set_status(old, "done")
        task_id = self._start()
        self.assertIsNotNone(self.registry.get(task_id))

    def _on_event(self):
        self._start()
        _args, kwargs = self.mock_trigger.call_args
        return kwargs["on_event"]

    def test_dd_done_saves_credential_and_notifies(self):
        on_event = self._on_event()
        on_event("dd_done", "DD 完成")
        self.mock_delos.assert_called_once_with(FAKE_INSTANCE)
        self.mock_save.assert_called_once_with(
            FAKE_INSTANCE, VALID_PASSWORD, ip=FAKE_IP,
            instance_name="test-a1", ssh_port=DD_SSH_PORT)
        self.mock_done.assert_called_once()
        args, _kwargs = self.mock_done.call_args
        self.assertEqual(args[0], "tok")
        self.assertEqual(args[1], 123)
        self.assertIn("test-a1", args[2])
        # dd_done 后任务仍 running，等 init_done 才 done。
        task = self.registry.list()[0]
        self.assertEqual(task["status"], "running")
        self.assertEqual(task["result"]["ssh_port"], DD_SSH_PORT)

    def test_init_done_marks_done_and_notifies(self):
        on_event = self._on_event()
        on_event("init_done", "初始化完成")
        self.mock_dual.assert_called_once()
        args, _kwargs = self.mock_dual.call_args
        self.assertEqual(args[0], "tok")
        self.assertEqual(args[1], 123)
        self.assertEqual(self.registry.list()[0]["status"], "done")

    def test_trigger_failed_marks_failed_and_notifies(self):
        on_event = self._on_event()
        on_event("dd_trigger_failed", "触发失败")
        self.mock_dual.assert_called_once()
        self.assertEqual(self.registry.list()[0]["status"], "failed")


# ---------------------------------------------------------------------------
# 路由 POST /api/instances/{id}/dd
# ---------------------------------------------------------------------------

class DdApiTestCase(unittest.TestCase):
    """API 测试基类：建 app、临时 DATA_DIR、登录（同 test_web_instance_ops 模式）。"""

    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password("test-admin-pass"))
        cls._hash_patcher.start()
        from web.app import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._data_dir_patcher.start()
        from web.routes.instances import clear_instance_list_cache
        from web.routes.volumes import clear_volumes_cache
        from web.routes.cloudreport import clear_cloud_report_cache
        from web.routes.quota import clear_quota_cache
        from web.routes.boot_backups import clear_boot_backups_cache
        from web.routes.objectstorage import clear_objectstorage_cache
        from web.auth import LOGIN_GUARD, SESSIONS
        from web.tasks import TASKS
        clear_instance_list_cache()
        clear_volumes_cache()
        clear_cloud_report_cache()
        clear_quota_cache()
        clear_boot_backups_cache()
        clear_objectstorage_cache()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        TASKS.reset()
        for _target in (
                "oci.client.OCIClient.sdk_list_instances",
                "oci.client.OCIClient.sdk_list_boot_volumes",
                "oci.client.OCIClient.sdk_list_vnic_attachments"):
            _p = patch(_target, return_value=[])
            _p.start()
            self.addCleanup(_p.stop)
        from fastapi.testclient import TestClient
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self._login()
        # 2026-12-09 用户定：一键 DD 只留实例名确认，不再要求
        # 10 分钟内重新认证——这里只登录、不调 /api/auth/reauth。

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def _login(self):
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": "test-admin-pass"})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]

    def _dd_body(self, **kwargs):
        body = {"confirm": True, "confirm_name": "instance-a1"}
        body.update(kwargs)
        return body


class TestDdApi(DdApiTestCase):
    """POST /api/instances/{id}/dd。"""

    FAKE_A1_DETAIL = {"data": {"id": FAKE_INSTANCE,
                               "display-name": "instance-a1",
                               "shape": "VM.Standard.A1.Flex",
                               "lifecycle-state": "RUNNING"}}

    @patch("web.routes.instances.start_instance_dd", return_value="task-1")
    @patch("web.routes.instances.get_instance")
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_IP)
    def test_dd_success(self, mock_ip, mock_get, mock_start):
        mock_get.return_value = self.FAKE_A1_DETAIL
        r = self.client.post(f"/api/instances/{FAKE_INSTANCE}/dd",
                             json=self._dd_body())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["task_id"], "task-1")
        self.assertEqual(r.json()["action"], "dd")
        mock_start.assert_called_once()
        _args, kwargs = mock_start.call_args
        self.assertEqual(kwargs["name"], "instance-a1")
        self.assertEqual(kwargs["public_ip"], FAKE_IP)
        self.assertEqual(kwargs["lifecycle_state"], "RUNNING")

    @patch("web.routes.instances.start_instance_dd", return_value="task-1")
    @patch("web.routes.instances.get_instance")
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_IP)
    def test_dd_no_reauth_needed(self, mock_ip, mock_get, mock_start):
        # 2026-12-09 用户定：一键 DD 只留实例名确认，不再要求重新认证。
        # setUp 只登录、不调 /api/auth/reauth，这里直接调 DD 必须 200 建任务。
        mock_get.return_value = self.FAKE_A1_DETAIL
        r = self.client.post(f"/api/instances/{FAKE_INSTANCE}/dd",
                             json=self._dd_body())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["task_id"], "task-1")
        mock_start.assert_called_once()

    @patch("web.routes.instances.start_instance_dd", return_value="task-1")
    @patch("web.routes.instances.get_instance")
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_IP)
    def test_dd_with_typed_password(self, mock_ip, mock_get, mock_start):
        mock_get.return_value = self.FAKE_A1_DETAIL
        r = self.client.post(
            f"/api/instances/{FAKE_INSTANCE}/dd",
            json=self._dd_body(root_password=VALID_PASSWORD))
        self.assertEqual(r.status_code, 200, r.text)
        _args, kwargs = mock_start.call_args
        self.assertEqual(kwargs["root_password"], VALID_PASSWORD)

    def test_dd_without_confirm_400(self):
        r = self.client.post(f"/api/instances/{FAKE_INSTANCE}/dd",
                             json={"confirm": False,
                                   "confirm_name": "instance-a1"})
        self.assertEqual(r.status_code, 400)

    @patch("web.routes.instances.get_instance")
    def test_dd_name_mismatch_400(self, mock_get):
        mock_get.return_value = self.FAKE_A1_DETAIL
        r = self.client.post(f"/api/instances/{FAKE_INSTANCE}/dd",
                             json=self._dd_body(confirm_name="wrong-name"))
        self.assertEqual(r.status_code, 400)

    @patch("web.routes.instances.start_instance_dd",
           side_effect=ProtectedInstanceError("受保护"))
    @patch("web.routes.instances.get_instance")
    @patch("web.routes.instances.get_public_ip", return_value=TEST_PROTECTED_1)
    def test_dd_protected_403(self, mock_ip, mock_get, mock_start):
        mock_get.return_value = self.FAKE_A1_DETAIL
        r = self.client.post(f"/api/instances/{FAKE_INSTANCE}/dd",
                             json=self._dd_body())
        self.assertEqual(r.status_code, 403, r.text)

    @patch("web.routes.instances.start_instance_dd",
           side_effect=InstanceTaskConflict("正忙"))
    @patch("web.routes.instances.get_instance")
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_IP)
    def test_dd_conflict_409(self, mock_ip, mock_get, mock_start):
        mock_get.return_value = self.FAKE_A1_DETAIL
        r = self.client.post(f"/api/instances/{FAKE_INSTANCE}/dd",
                             json=self._dd_body())
        self.assertEqual(r.status_code, 409, r.text)

    @patch("web.routes.instances.start_instance_dd",
           side_effect=ValueError("无密码"))
    @patch("web.routes.instances.get_instance")
    @patch("web.routes.instances.get_public_ip", return_value=FAKE_IP)
    def test_dd_value_error_400(self, mock_ip, mock_get, mock_start):
        mock_get.return_value = self.FAKE_A1_DETAIL
        r = self.client.post(f"/api/instances/{FAKE_INSTANCE}/dd",
                             json=self._dd_body())
        self.assertEqual(r.status_code, 400, r.text)

    def test_reinstall_route_gone_404(self):
        """“重置镜像”已删：/reinstall 路由不存在。"""
        r = self.client.post(f"/api/instances/{FAKE_INSTANCE}/reinstall",
                             json={"confirm": True,
                                   "confirm_name": "instance-a1"})
        self.assertEqual(r.status_code, 404)

    @patch("web.routes.pages.DD_ENABLED", True)
    def test_instances_page_contains_dd_modal(self):
        r = self.client.get("/instances")
        self.assertEqual(r.status_code, 200)
        html = r.text
        self.assertIn('id="dd-modal"', html)
        self.assertIn('id="dd-form"', html)
        self.assertIn('id="dd-confirm-name"', html)
        self.assertIn('id="dd-root-password"', html)
        self.assertNotIn('id="reinstall-modal"', html)
        self.assertNotIn('id="reinstall-form"', html)


# ---------------------------------------------------------------------------
# 触发端口
# ---------------------------------------------------------------------------

class TestTriggerPort(unittest.TestCase):
    def setUp(self):
        self._orig = dd_init.DD_ENABLED
        dd_init.DD_ENABLED = True
        self.addCleanup(setattr, dd_init, "DD_ENABLED", self._orig)

    def _connect_calls(self, **kwargs):
        with patch("oci.dd_init._ssh_connect",
                   side_effect=Exception("refused")) as connect:
            ok, message = trigger_dd_via_ssh(
                FAKE_IP, "b" * 32, timeout=0,
                sleep=lambda s: None, **kwargs)
        self.assertFalse(ok)
        return connect

    def test_default_trigger_port_is_22(self):
        connect = self._connect_calls()
        args, _kwargs = connect.call_args
        self.assertEqual(args[0], FAKE_IP)
        self.assertEqual(args[1], 22)

    def test_explicit_trigger_port_used(self):
        connect = self._connect_calls(trigger_port=16789)
        args, _kwargs = connect.call_args
        self.assertEqual(args[1], 16789)


# ---------------------------------------------------------------------------
# 机器人端
# ---------------------------------------------------------------------------

TEST_USER_ID = 123456
TEST_CHAT_ID = 654321

import tgbot.handlers_extra as he
from tgbot import config as bot_config
from tgbot.confirm import UNMIGRATED_CONFIRM_ACTIONS
from tgbot.keyboards import instance_actions_keyboard

BOT_FAKE_INSTANCE = {"id": "ocid1.instance.oc1..aaaa",
                     "display-name": "test-a1",
                     "shape": "VM.Standard.A1.Flex",
                     "lifecycle-state": "RUNNING"}


def make_update(text=None, callback_data=None):
    """mock Update：reply_text / query.answer / query.edit_message_text
    都是 AsyncMock；text 非空时模拟用户发的文字消息。"""
    update = MagicMock()
    update.effective_user.id = TEST_USER_ID
    update.effective_chat.id = TEST_CHAT_ID
    update.effective_message = MagicMock()
    update.effective_message.reply_text = AsyncMock()
    update.effective_message.text = text
    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        update.callback_query = query
    else:
        update.callback_query = None
    return update


def make_context():
    context = MagicMock()
    context.user_data = {}
    context.bot_data = {}
    context.bot = MagicMock()
    context.bot.send_message = AsyncMock()
    context.bot.delete_message = AsyncMock()
    context.bot.edit_message_text = AsyncMock()
    return context


def reply_text_of(update):
    """取 update 上 reply_text 最后一次调用的文本（没调过返回 None）。"""
    mock = update.effective_message.reply_text
    if not mock.await_args_list:
        return None
    args, _kwargs = mock.await_args_list[-1]
    return args[0] if args else None


def reply_markup_of(update):
    mock = update.effective_message.reply_text
    if not mock.await_args_list:
        return None
    _args, kwargs = mock.await_args_list[-1]
    return kwargs.get("reply_markup")


def last_reply_text(update, context):
    """_reply 可能走 reply_text 或 query.edit_message_text：都查一遍。"""
    text = reply_text_of(update)
    if text:
        return text
    query = update.callback_query
    if query is not None and query.edit_message_text.await_args_list:
        args, kwargs = query.edit_message_text.await_args_list[-1]
        return kwargs.get("text") or (args[0] if args else None)
    if context.bot.send_message.await_args_list:
        args, kwargs = context.bot.send_message.await_args_list[-1]
        return kwargs.get("text") or (args[2] if len(args) > 2 else None)
    return None


class BotDdTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._allowed = patch.object(bot_config, "ALLOWED_USER_IDS",
                                     {TEST_USER_ID})
        self._allowed.start()
        self.addCleanup(self._allowed.stop)
        self.tasks = TaskRegistry()
        self._tasks_patch = patch.object(he, "TASKS", self.tasks)
        self._tasks_patch.start()
        self.addCleanup(self._tasks_patch.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._cred_patch = patch(
            "tgbot.instance_credentials.CREDENTIALS_FILE",
            os.path.join(self._tmp.name, "instance_credentials.json"))
        self._cred_patch.start()
        self.addCleanup(self._cred_patch.stop)
        self._cli_patch = patch.object(bot_config, "get_oci_client",
                                       return_value=MagicMock())
        self._cli_patch.start()
        self.addCleanup(self._cli_patch.stop)

    def _instances_context(self):
        context = make_context()
        context.user_data["instances"] = [BOT_FAKE_INSTANCE]
        return context

    async def test_handle_dd_prompt_sends_confirm_with_button(self):
        # 2026-12-09 用户定：机器人不再让打字输实例名——点一键DD 直接发
        # 确认消息（实例名、警告、默认值）挂“确认 DD”按钮，点一下就启动。
        update = make_update(callback_data="i:dd:0")
        context = self._instances_context()
        context.user_data["pending_idx"] = "0"
        await he.handle_dd_prompt(update, context)
        self.assertNotIn("pending_input", context.user_data)
        text = reply_text_of(update)
        self.assertIn("test-a1", text)
        self.assertIn("Debian 13", text)
        self.assertIn("不可恢复", text)
        self.assertIn("公网 IP", text)
        markup = reply_markup_of(update)
        callbacks = [b.callback_data for row in markup.inline_keyboard
                     for b in row]
        self.assertIn("c:dd:0", callbacks)

    async def test_handle_dd_prompt_no_instance(self):
        update = make_update(callback_data="i:dd:0")
        context = make_context()
        context.user_data["pending_idx"] = "0"
        await he.handle_dd_prompt(update, context)
        self.assertIn("请先在实例列表里选一台实例",
                      reply_text_of(update))

    async def test_confirm_dd_starts(self):
        update = make_update(callback_data="c:dd:0")
        context = self._instances_context()
        with patch.object(he, "resolve_root_password",
                          return_value=VALID_PASSWORD), \
                patch.object(he, "start_instance_dd",
                             return_value="task-123") as mock_start:
            handled = await he.handle_confirm("dd", "0", update, context)
        self.assertTrue(handled)
        mock_start.assert_called_once()
        _args, kwargs = mock_start.call_args
        self.assertEqual(kwargs["name"], "test-a1")
        self.assertIsNone(kwargs["root_password"])
        text = last_reply_text(update, context)
        self.assertIn("task-123", text)
        self.assertIn("已开始", text)

    async def test_confirm_dd_no_password_asks_for_password(self):
        update = make_update(callback_data="c:dd:0")
        context = self._instances_context()
        with patch.object(he, "resolve_root_password", return_value=None), \
                patch.object(he, "start_instance_dd") as mock_start:
            handled = await he.handle_confirm("dd", "0", update, context)
        self.assertTrue(handled)
        mock_start.assert_not_called()
        self.assertEqual(context.user_data["pending_input"],
                         {"kind": "dd_password", "idx": "0"})
        text = last_reply_text(update, context)
        self.assertIn("root 密码", text)

    async def test_text_input_dd_password_starts(self):
        update = make_update(text=VALID_PASSWORD)
        context = self._instances_context()
        context.user_data["pending_input"] = {"kind": "dd_password",
                                              "idx": "0"}
        with patch.object(he, "start_instance_dd",
                          return_value="task-9") as mock_start:
            await he.text_input_callback(update, context)
        mock_start.assert_called_once()
        _args, kwargs = mock_start.call_args
        self.assertEqual(kwargs["root_password"], VALID_PASSWORD)
        self.assertNotIn("pending_input", context.user_data)

    async def test_confirm_dd_protected(self):
        update = make_update(callback_data="c:dd:0")
        context = self._instances_context()
        with patch.object(he, "resolve_root_password",
                          return_value=VALID_PASSWORD), \
                patch.object(he, "start_instance_dd",
                             side_effect=ProtectedInstanceError("受保护")):
            handled = await he.handle_confirm("dd", "0", update, context)
        self.assertTrue(handled)
        text = last_reply_text(update, context)
        self.assertIn("受保护实例", text)

    async def test_confirm_dd_busy(self):
        update = make_update(callback_data="c:dd:0")
        context = self._instances_context()
        with patch.object(he, "resolve_root_password",
                          return_value=VALID_PASSWORD), \
                patch.object(he, "start_instance_dd",
                             side_effect=InstanceTaskConflict("正忙")):
            handled = await he.handle_confirm("dd", "0", update, context)
        self.assertTrue(handled)
        text = last_reply_text(update, context)
        self.assertIn("正在跑 DD / 换 IP 任务", text)

    def test_keyboard_has_dd_no_reinstall(self):
        """一键 DD 在原来“重装系统”的位置（改名旁），重装入口已删。"""
        keyboard = instance_actions_keyboard(0, "RUNNING")
        callbacks = [b.callback_data for row in keyboard.inline_keyboard
                     for b in row]
        self.assertIn("i:dd:0", callbacks)
        self.assertNotIn("i:reinstall:0", callbacks)
        labels = [b.text for row in keyboard.inline_keyboard for b in row]
        self.assertTrue(any("一键DD" in label for label in labels))
        self.assertFalse(any("重装系统" in label for label in labels))

    def test_dd_unmigrated_reinstall_removed(self):
        self.assertIn("dd", UNMIGRATED_CONFIRM_ACTIONS)
        self.assertNotIn("reinstall", UNMIGRATED_CONFIRM_ACTIONS)


# ---------------------------------------------------------------------------
# 前端静态标记
# ---------------------------------------------------------------------------

class TestFrontendMarkers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _read(self, rel):
        with open(os.path.join(self.root, rel), encoding="utf-8") as f:
            return f.read()

    def test_template_dd_modal(self):
        html = self._read("web/templates/instances.html")
        for marker in ('id="dd-modal"', 'id="dd-form"',
                       'id="dd-confirm-name"', 'id="dd-root-password"',
                       'id="dd-name"', 'instances.dd_hint',
                       'instances.confirm_dd'):
            self.assertIn(marker, html)
        for gone in ('id="reinstall-modal"', 'id="reinstall-form"',
                     'instances.reinstall'):
            self.assertNotIn(gone, html)

    def test_js_dd_wiring_replaces_reinstall(self):
        js = self._read("web/static/js/instances.js")
        self.assertIn('data-act="dd"', js)
        self.assertIn("/dd", js)
        self.assertIn('getElementById("dd-form")', js)
        # 2026-12-09 用户定：一键 DD 提交不再包 withReauth（只留实例名
        # 确认）；批量 / 终止 / 换 IP 仍包（见 test_change_ip_reauth_v2437）。
        dd_submit = js[js.index('getElementById("dd-form")'):
                       js.index('getElementById("btn-copy-console")')]
        self.assertNotIn("withReauth", dd_submit)
        self.assertIn("await MBot.api(MBot.withProfile(", dd_submit)
        # 一键 DD 在原来“重置镜像”的位置（修复按钮之后、IP 管理之前），
        # 重装按钮 / 分支 / 提交处理已清零。
        self.assertLess(js.index('data-act="repair"'),
                        js.index('data-act="dd"'))
        self.assertLess(js.index('data-act="dd"'),
                        js.index('data-act="ip-manage"'))
        self.assertNotIn('data-act="reinstall"', js)
        self.assertNotIn("reinstallTarget", js)
        self.assertNotIn("reinstall-modal", js)
        self.assertNotIn("/reinstall", js)

    def test_web_i18n_dd_keys_no_reinstall(self):
        i18n = self._read("web/static/js/i18n.js")
        for key in ("instances.dd", "instances.dd_btn",
                    "instances.dd_prefix", "instances.dd_suffix",
                    "instances.dd_defaults", "instances.dd_password_label",
                    "instances.dd_password_hint", "instances.dd_confirm_label",
                    "instances.dd_hint", "instances.confirm_dd",
                    "instances.dd_name_mismatch", "instances.dd_submitted",
                    "instances.dd_failed", "instances.terminate_hint",
                    "instances.terminate_name_mismatch"):
            self.assertIn(key, i18n)
        self.assertNotIn("instances.reinstall", i18n)
        self.assertNotIn("instances.confirm_reinstall", i18n)

    def test_bot_i18n_dd_keys_no_reinstall(self):
        i18n = self._read("tgbot/i18n.py")
        for key in ('"dd.pick_first"', '"dd.prompt"',
                    '"dd.confirm_button"',
                    '"dd.started"', '"dd.protected"', '"dd.busy"',
                    '"dd.need_password"', '"instances.action_dd"'):
            self.assertIn(key, i18n)
        self.assertNotIn('"reinstall.', i18n)
        self.assertNotIn('"instances.action_reinstall"', i18n)

    def test_reinstall_function_and_route_removed(self):
        instance_src = self._read("oci/instance.py")
        self.assertNotIn("reinstall_instance", instance_src)
        routes_src = self._read("web/routes/instances.py")
        self.assertNotIn("reinstall_instance", routes_src)
        self.assertNotIn("/reinstall", routes_src)
        self.assertNotIn("ReinstallBody", routes_src)


if __name__ == "__main__":
    unittest.main()
