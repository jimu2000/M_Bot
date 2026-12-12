#!/usr/bin/env python3
"""Web 面板启动盘缩容接口测试（v2.32.4）：方案预检、缩容换盘。

运行：python3 -m unittest tests.test_web_boot_shrink -v

注意：
  - TestClient + mock oci 函数，不碰真实 API。
  - 测试密码哈希在 setUpClass 里生成并 patch 进 web.config，
    不使用任何真实密码。
  - 全部占位符，不出现真实 OCID / IP。
  - 路由只做轻量校验（见 web/routes/boot_shrink.py 模块说明）：
    不查挂载关系——启动盘当数据盘挂在辅助机上时，面板的挂载
    查询显示 attached=false，会误判；盘是否真的挂在辅助机上
    由后台任务里的后端用 SSH lsblk 核实。
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from oci.dd_init import DD_SSH_PORT
from web import config
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes.instances import clear_instance_list_cache
from web.routes.volumes import clear_volumes_cache
from web.routes.boot_backups import clear_boot_backups_cache
from web.routes.objectstorage import clear_objectstorage_cache
from web.routes.quota import clear_quota_cache
from web.tasks import TASKS

# Placeholders (no real OCID / IP in tests). 占位符（测试里不出现真实 OCID / IP）。
FAKE_OLD_BV = "ocid1.bootvolume.oc1..oldxxxx"
FAKE_NEW_BV = "ocid1.bootvolume.oc1..newxxxx"
FAKE_BACKUP = "ocid1.bootvolumebackup.oc1..testxxxx"
FAKE_INSTANCE = "ocid1.instance.oc1..testxxxx"
FAKE_HELPER = "ocid1.instance.oc1..helperxxxx"
FAKE_AD = "FAKE:AP-SINGAPORE-1-AD-1"
FAKE_HELPER_IP = "203.0.113.10"
FAKE_TARGET_IP = "203.0.113.66"


def _fake_get_public_ip(cli, instance_id, *args, **kwargs):
    """按实例区分 IP：目标实例与辅助机返回不同 IP。

    回归测试用：expected_public_ip 必须是目标实例的 IP，
    绝不能是辅助机的 IP（曾有 bug 把辅助机 IP 传成目标 IP，
    导致开机校验 mismatch、误触发回滚）。
    """
    if instance_id == FAKE_INSTANCE:
        return FAKE_TARGET_IP
    return FAKE_HELPER_IP

TEST_PASSWORD = "test-password-for-bootshrink-only"

FAKE_BACKUP_DATA = {"id": FAKE_BACKUP,
                    "display-name": "test-shrink-backup",
                    "boot-volume-id": FAKE_OLD_BV, "size-in-gbs": 100,
                    "lifecycle-state": "AVAILABLE", "source-type": "MANUAL",
                    "type": "FULL",
                    "time-created": "2026-12-05T10:00:00+00:00"}

FAKE_OLD_VOLUME = {"id": FAKE_OLD_BV, "display-name": "old-boot-volume",
                   "size-in-gbs": 100, "lifecycle-state": "AVAILABLE",
                   "availability-domain": FAKE_AD}
FAKE_NEW_VOLUME = {"id": FAKE_NEW_BV, "display-name": "new-boot-volume",
                   "size-in-gbs": 47, "lifecycle-state": "AVAILABLE",
                   "availability-domain": FAKE_AD}

FAKE_TARGET_DETAIL = {"data": {
    "id": FAKE_INSTANCE, "display-name": "test-instance",
    "shape": "VM.Standard.A1.Flex", "lifecycle-state": "STOPPED",
    "availability-domain": FAKE_AD,
}}
FAKE_HELPER_DETAIL = {"data": {
    "id": FAKE_HELPER, "display-name": "helper-instance",
    "shape": "VM.Standard.A1.Flex", "lifecycle-state": "RUNNING",
    "availability-domain": FAKE_AD,
}}


def _good_body(**overrides):
    body = {"new_boot_volume_id": FAKE_NEW_BV,
            "old_boot_volume_id": FAKE_OLD_BV,
            "backup_id": FAKE_BACKUP,
            "helper_instance_id": FAKE_HELPER,
            "target_size_gb": 47,
            "delete_old_volume": True,
            "delete_backup": False,
            "confirm": True}
    body.update(overrides)
    return body


class BootShrinkWebTestCase(unittest.TestCase):
    """API 测试基类：建 app、临时 DATA_DIR、登录（同 test_web_boot_swap 模式）。"""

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
        clear_instance_list_cache()
        clear_volumes_cache()
        clear_quota_cache()
        clear_boot_backups_cache()
        clear_objectstorage_cache()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        TASKS.reset()
        self.client = TestClient(self.app)
        # CSRF 严格模式默认开启，写请求须带同站 Origin。
        self.client.headers.update({"Origin": "http://testserver"})
        self._login()

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def _login(self, username="admin", password=None):
        r = self.client.post("/api/auth/login",
                             json={"username": username,
                                   "password": password or TEST_PASSWORD})
        # 像浏览器一样取与会话绑定的 CSRF token，后续写请求自动带上。
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        return r


_REAL_EXISTS = os.path.exists


def _exists_no_guard_key(path, *args, **kwargs):
    # 主机隔离（v2.43.6）：.160 上 /root/.ssh/rbot_guard 真实存在，
    # 路由会优先用守护密钥、_instance_ssh_runner 多传 key_filename，
    # 只测密码路径的用例会因此失败；本用例里当作守护密钥不存在，
    # 其余路径委托真实 exists。
    if path == "/root/.ssh/rbot_guard":
        return False
    return _REAL_EXISTS(path, *args, **kwargs)


class TestShrinkBootVolumeApi(BootShrinkWebTestCase):
    """POST /api/instances/{id}/shrink-boot-volume。"""

    def _url(self):
        return f"/api/instances/{FAKE_INSTANCE}/shrink-boot-volume"

    def test_confirm_required(self):
        r = self.client.post(self._url(),
                             json=_good_body(confirm=False))
        self.assertEqual(r.status_code, 400)
        self.assertIn("confirm", r.json()["error"])

    def test_ids_required(self):
        r = self.client.post(self._url(),
                             json=_good_body(new_boot_volume_id=""))
        self.assertEqual(r.status_code, 400)
        self.assertIn("new_boot_volume_id", r.json()["error"])

    def test_target_size_must_be_positive(self):
        r = self.client.post(self._url(),
                             json=_good_body(target_size_gb=0))
        self.assertEqual(r.status_code, 400)
        self.assertIn("target_size_gb", r.json()["error"])
        r = self.client.post(self._url(),
                             json=_good_body(target_size_gb=-5))
        self.assertEqual(r.status_code, 400)

    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[{"data": dict(FAKE_TARGET_DETAIL["data"],
                                      **{"lifecycle-state": "RUNNING"})},
                        FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_running_instance_400(self, _mock_resolve, _mock_get):
        r = self.client.post(self._url(), json=_good_body())
        self.assertEqual(r.status_code, 400)
        self.assertIn("请先停止", r.json()["error"])

    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=dict(FAKE_BACKUP_DATA,
                             **{"lifecycle-state": "CREATING"}))
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_backup_not_available(self, _mock_resolve, _mock_get,
                                  _mock_backup):
        r = self.client.post(self._url(), json=_good_body())
        self.assertEqual(r.status_code, 400)
        self.assertIn("AVAILABLE", r.json()["error"])

    @patch("web.routes.boot_shrink.get_boot_volume",
           side_effect=[FAKE_OLD_VOLUME,
                        dict(FAKE_NEW_VOLUME, **{"size-in-gbs": 50})])
    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=FAKE_BACKUP_DATA)
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_new_size_mismatch(self, _mock_resolve, _mock_get,
                               _mock_backup, _mock_vol):
        r = self.client.post(self._url(), json=_good_body())
        self.assertEqual(r.status_code, 400)
        self.assertIn("目标大小", r.json()["error"])

    @patch("web.routes.boot_shrink.get_boot_volume",
           side_effect=[FAKE_OLD_VOLUME,
                        dict(FAKE_NEW_VOLUME, **{"size-in-gbs": 100})])
    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=FAKE_BACKUP_DATA)
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_new_size_not_smaller(self, _mock_resolve, _mock_get,
                                  _mock_backup, _mock_vol):
        r = self.client.post(self._url(),
                             json=_good_body(target_size_gb=100))
        self.assertEqual(r.status_code, 400)
        self.assertIn("不比旧启动盘", r.json()["error"])

    @patch("web.routes.boot_shrink.get_boot_volume",
           side_effect=[FAKE_OLD_VOLUME, FAKE_NEW_VOLUME])
    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=FAKE_BACKUP_DATA)
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL,
                        {"data": dict(FAKE_HELPER_DETAIL["data"],
                                      **{"lifecycle-state": "STOPPED"})}]
           )
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_helper_not_running(self, _mock_resolve, _mock_get,
                                _mock_backup, _mock_vol):
        r = self.client.post(self._url(), json=_good_body())
        self.assertEqual(r.status_code, 400)
        self.assertIn("辅助实例", r.json()["error"])

    @patch("web.routes.boot_shrink.start_bootshrink_task",
           side_effect=ValueError("这台实例正在缩容，请等它完成后再试。"))
    @patch("web.routes.boot_shrink._instance_ssh_runner",
           return_value=MagicMock())
    @patch("web.routes.boot_shrink._instance_root_password",
           return_value="fake-password")
    @patch("web.routes.boot_shrink.get_public_ip",
           return_value=FAKE_HELPER_IP)
    @patch("web.routes.boot_shrink.get_boot_volume",
           side_effect=[FAKE_OLD_VOLUME, FAKE_NEW_VOLUME])
    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=FAKE_BACKUP_DATA)
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_already_running_409(self, _mock_resolve, _mock_get,
                                 _mock_backup, _mock_vol, _mock_ip,
                                 _mock_pw, _mock_runner, _mock_start):
        r = self.client.post(self._url(), json=_good_body())
        self.assertEqual(r.status_code, 409)
        self.assertIn("正在缩容", r.json()["error"])

    @patch("web.routes.boot_shrink.os.path.exists",
           side_effect=_exists_no_guard_key)
    @patch("tgbot.instance_credentials.get_ssh_port",
           return_value=2222)
    @patch("web.routes.boot_shrink.start_bootshrink_task",
           return_value="b1")
    @patch("web.routes.boot_shrink._instance_ssh_runner",
           return_value=MagicMock())
    @patch("web.routes.boot_shrink._instance_root_password",
           return_value="fake-password")
    @patch("web.routes.boot_shrink.get_public_ip",
           side_effect=_fake_get_public_ip)
    @patch("web.routes.boot_shrink.get_boot_volume",
           side_effect=[FAKE_OLD_VOLUME, FAKE_NEW_VOLUME])
    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=FAKE_BACKUP_DATA)
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_success_starts_task(self, _mock_resolve, _mock_get,
                                 _mock_backup, _mock_vol, _mock_ip,
                                 _mock_pw, _mock_runner, mock_start,
                                 _mock_port, _mock_exists):
        r = self.client.post(self._url(),
                             json=_good_body(delete_backup=True))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["task_id"], "b1")
        self.assertEqual(body["instance_id"], FAKE_INSTANCE)
        mock_start.assert_called_once()
        args = mock_start.call_args.args
        # start_bootshrink_task(registry, cli, compartment_id,
        # instance_id, instance_name, params, ssh_runner, notify=...)
        self.assertEqual(args[3], FAKE_INSTANCE)
        self.assertEqual(args[4], "test-instance")
        params = args[5]
        self.assertEqual(params["new_boot_volume_id"], FAKE_NEW_BV)
        self.assertEqual(params["old_boot_volume_id"], FAKE_OLD_BV)
        self.assertEqual(params["backup_id"], FAKE_BACKUP)
        self.assertEqual(params["helper_instance_id"], FAKE_HELPER)
        self.assertEqual(params["target_size_gb"], 47)
        self.assertTrue(params["delete_old_volume"])
        self.assertTrue(params["delete_backup"])
        # 回归：expected_public_ip 必须是目标实例的 IP，绝不能是
        # 辅助机的 IP（否则后端开机校验 mismatch、误触发回滚）。
        self.assertEqual(params["expected_public_ip"], FAKE_TARGET_IP)
        self.assertNotEqual(params["expected_public_ip"], FAKE_HELPER_IP)
        # 缩容后开机验证的 SSH 探测端口：实例记录里存的端口优先。
        self.assertEqual(params["ssh_port"], 2222)
        # SSH runner 仍连辅助机（用辅助机的 IP）。
        # 守护密钥已配置时 runner 带 key_filename（v2.43.21 首次启动
        # 自动生成守护密钥后即如此）；未配置时只有密码。两种都接受，
        # 但 IP 与密码必须对。
        _mock_runner.assert_called_once()
        _call = _mock_runner.call_args
        self.assertEqual(_call.args, (FAKE_HELPER_IP, "fake-password"))
        self.assertTrue(set(_call.kwargs) <= {"key_filename",
                                              "instance_id"})
        self.assertTrue(callable(args[6]))

    @patch("tgbot.instance_credentials.get_ssh_port",
           return_value=None)
    @patch("web.routes.boot_shrink.start_bootshrink_task",
           return_value="b1")
    @patch("web.routes.boot_shrink._instance_ssh_runner",
           return_value=MagicMock())
    @patch("web.routes.boot_shrink._instance_root_password",
           return_value="fake-password")
    @patch("web.routes.boot_shrink.get_public_ip",
           side_effect=_fake_get_public_ip)
    @patch("web.routes.boot_shrink.get_boot_volume",
           side_effect=[FAKE_OLD_VOLUME, FAKE_NEW_VOLUME])
    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=FAKE_BACKUP_DATA)
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_success_no_recorded_port_passes_none(
            self, _mock_resolve, _mock_get,
            _mock_backup, _mock_vol, _mock_ip,
            _mock_pw, _mock_runner, mock_start, _mock_port):
        # 实例没记端口时 ssh_port 传 None，后端按默认端口 → 22 顺序探测。
        r = self.client.post(self._url(),
                             json=_good_body(delete_backup=True))
        self.assertEqual(r.status_code, 200)
        params = mock_start.call_args.args[5]
        self.assertIsNone(params["ssh_port"])


class TestShrinkPlanApi(BootShrinkWebTestCase):
    """GET /api/instances/{id}/shrink-boot-volume/plan。"""

    def _url(self, **query):
        params = {"new_boot_volume_id": FAKE_NEW_BV,
                  "old_boot_volume_id": FAKE_OLD_BV,
                  "backup_id": FAKE_BACKUP,
                  "helper_instance_id": FAKE_HELPER,
                  "target_size_gb": "47"}
        params.update(query)
        qs = "&".join(f"{k}={v}" for k, v in params.items())
        return f"/api/instances/{FAKE_INSTANCE}/shrink-boot-volume/plan?{qs}"

    @patch("web.routes.boot_shrink.total_boot_volume_gb",
           return_value=241)
    @patch("web.routes.boot_shrink.get_boot_volume",
           side_effect=[FAKE_OLD_VOLUME, FAKE_NEW_VOLUME])
    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=FAKE_BACKUP_DATA)
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_plan_happy_path(self, _mock_resolve, _mock_get,
                             _mock_backup, _mock_vol, _mock_total):
        # 不 mock 任何挂载查询：路由不查挂载关系（实测会误判），
        # plan 照常返回——本测试本身即证明这一点。
        r = self.client.get(self._url())
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["instance_name"], "test-instance")
        self.assertEqual(body["instance_state"], "STOPPED")
        self.assertEqual(body["old_size_gb"], 100)
        self.assertEqual(body["new_size_gb"], 47)
        self.assertEqual(body["helper_name"], "helper-instance")
        self.assertEqual(body["backup_name"], "test-shrink-backup")
        self.assertEqual(body["backup_state"], "AVAILABLE")
        self.assertEqual(body["backup_size_gb"], 100)
        self.assertTrue(body["delete_old_volume"])
        self.assertFalse(body["delete_backup"])
        self.assertIn("只有开机验证通过后才删", body["backup_note"])
        # 当前总量 241GB 已含新旧两盘，删旧盘后 241 - 100 = 141GB。
        self.assertEqual(body["singapore_total_after_gb"], 141)

    @patch("web.routes.boot_shrink.total_boot_volume_gb",
           return_value=241)
    @patch("web.routes.boot_shrink.get_boot_volume",
           side_effect=[FAKE_OLD_VOLUME, FAKE_NEW_VOLUME])
    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=FAKE_BACKUP_DATA)
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_plan_delete_backup_flag(self, _mock_resolve, _mock_get,
                                     _mock_backup, _mock_vol, _mock_total):
        r = self.client.get(self._url(delete_backup="true",
                                      delete_old_volume="false"))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["delete_backup"])
        self.assertFalse(body["delete_old_volume"])
        # 保留旧盘时总量不变（新盘已计在当前总量里）。
        self.assertEqual(body["singapore_total_after_gb"], 241)

    def test_plan_target_size_invalid(self):
        r = self.client.get(self._url(target_size_gb="abc"))
        self.assertEqual(r.status_code, 400)
        self.assertIn("target_size_gb", r.json()["error"])

    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=dict(FAKE_BACKUP_DATA,
                             **{"lifecycle-state": "CREATING"}))
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_plan_backup_not_available(self, _mock_resolve, _mock_get,
                                       _mock_backup):
        r = self.client.get(self._url())
        self.assertEqual(r.status_code, 400)
        self.assertIn("AVAILABLE", r.json()["error"])


class TestBootshrinkTaskRunner(unittest.TestCase):
    """web.tasks._run_bootshrink / start_bootshrink_task：任务状态与锁。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir = patch("web.config.DATA_DIR", self._tmp.name)
        self._data_dir.start()

    def tearDown(self):
        self._data_dir.stop()
        self._tmp.cleanup()
        from web import tasks as tasks_module
        tasks_module._BOOTSHRINK_RUNNING.clear()
        tasks_module._BOOTSWAP_RUNNING.clear()

    def _params(self, **overrides):
        params = {"new_boot_volume_id": FAKE_NEW_BV,
                  "old_boot_volume_id": FAKE_OLD_BV,
                  "backup_id": FAKE_BACKUP,
                  "helper_instance_id": FAKE_HELPER,
                  "target_size_gb": 47,
                  "delete_old_volume": True,
                  "delete_backup": False,
                  # expected_public_ip 是目标实例的 IP（不是辅助机的）。
                  "expected_public_ip": FAKE_TARGET_IP}
        params.update(overrides)
        return params

    def test_run_success_sets_done(self):
        from web.tasks import TaskRegistry, _run_bootshrink
        registry = TaskRegistry()
        task_id = registry.create("bootshrink", detail="启动盘缩容：test")
        cli = MagicMock()
        runner = MagicMock(return_value=(0, "", ""))
        with patch("web.tasks.shrink_boot_volume",
                   return_value={"old_boot_volume_id": FAKE_OLD_BV,
                                 "new_boot_volume_id": FAKE_NEW_BV,
                                 "rolled_back": False,
                                 "old_volume_deleted": True,
                                 "public_ip": FAKE_HELPER_IP,
                                 "target_size_gb": 47}) as mock_shrink:
            _run_bootshrink(registry, task_id, cli,
                            "ocid1.compartment.oc1..testxxxx",
                            FAKE_INSTANCE, "test-instance",
                            self._params(delete_backup=True), runner,
                            notify=None)
        mock_shrink.assert_called_once()
        kwargs = mock_shrink.call_args.kwargs
        self.assertTrue(kwargs["delete_backup"])
        self.assertTrue(kwargs["delete_old_volume"])
        self.assertEqual(kwargs["expected_public_ip"], FAKE_TARGET_IP)
        task = registry.get(task_id)
        self.assertEqual(task["status"], "done")
        self.assertEqual(task["result"]["instance_id"], FAKE_INSTANCE)
        self.assertTrue(task["result"]["old_volume_deleted"])
        self.assertEqual(task["result"]["target_size_gb"], 47)
        self.assertTrue(any("缩容成功" in log for log in task["logs"]))
        self.assertTrue(any("已删除，额度已释放" in log
                            for log in task["logs"]))

    def test_run_old_volume_delete_failed_warns(self):
        """删旧盘失败时任务仍 done，日志里警告手动删除。"""
        from web.tasks import TaskRegistry, _run_bootshrink
        registry = TaskRegistry()
        task_id = registry.create("bootshrink", detail="启动盘缩容：test")
        cli = MagicMock()
        with patch("web.tasks.shrink_boot_volume",
                   return_value={"old_boot_volume_id": FAKE_OLD_BV,
                                 "new_boot_volume_id": FAKE_NEW_BV,
                                 "rolled_back": False,
                                 "old_volume_deleted": False,
                                 "public_ip": None,
                                 "target_size_gb": 47}):
            _run_bootshrink(registry, task_id, cli,
                            "ocid1.compartment.oc1..testxxxx",
                            FAKE_INSTANCE, "test-instance",
                            self._params(), MagicMock(), notify=None)
        task = registry.get(task_id)
        self.assertEqual(task["status"], "done")
        self.assertFalse(task["result"]["old_volume_deleted"])
        self.assertTrue(any("自动删除失败" in log
                            for log in task["logs"]))

    def test_run_failure_sets_failed(self):
        from web.tasks import BootShrinkError, TaskRegistry, _run_bootshrink
        registry = TaskRegistry()
        task_id = registry.create("bootshrink", detail="启动盘缩容：test")
        cli = MagicMock()
        with patch("web.tasks.shrink_boot_volume",
                   side_effect=BootShrinkError("挂新盘失败",
                                               rolled_back=True)):
            _run_bootshrink(registry, task_id, cli,
                            "ocid1.compartment.oc1..testxxxx",
                            FAKE_INSTANCE, "test-instance",
                            self._params(), MagicMock(), notify=None)
        task = registry.get(task_id)
        self.assertEqual(task["status"], "failed")
        self.assertTrue(any("缩容失败" in log for log in task["logs"]))

    def test_run_generic_exception_sets_failed(self):
        from web.tasks import TaskRegistry, _run_bootshrink
        registry = TaskRegistry()
        task_id = registry.create("bootshrink", detail="启动盘缩容：test")
        cli = MagicMock()
        with patch("web.tasks.shrink_boot_volume",
                   side_effect=RuntimeError("boom")):
            _run_bootshrink(registry, task_id, cli,
                            "ocid1.compartment.oc1..testxxxx",
                            FAKE_INSTANCE, "test-instance",
                            self._params(), MagicMock(), notify=None)
        task = registry.get(task_id)
        self.assertEqual(task["status"], "failed")
        self.assertTrue(any("缩容失败" in log for log in task["logs"]))

    def test_start_twice_second_rejected(self):
        from web.tasks import TaskRegistry, start_bootshrink_task
        registry = TaskRegistry()
        cli = MagicMock()
        with patch("web.tasks.threading.Thread"):
            task_id = start_bootshrink_task(
                registry, cli, "ocid1.compartment.oc1..testxxxx",
                FAKE_INSTANCE, "test-instance", self._params(),
                MagicMock())
        self.assertTrue(task_id.startswith("web-b"))
        with self.assertRaises(ValueError) as ctx:
            start_bootshrink_task(
                registry, cli, "ocid1.compartment.oc1..testxxxx",
                FAKE_INSTANCE, "test-instance", self._params(),
                MagicMock())
        self.assertIn("正在缩容", str(ctx.exception))

    def test_start_rejected_when_bootswap_running(self):
        """同一实例正在换盘时，缩容同样拒绝（互斥）。"""
        from web import tasks as tasks_module
        from web.tasks import TaskRegistry, start_bootshrink_task
        tasks_module._BOOTSWAP_RUNNING.add(FAKE_INSTANCE)
        registry = TaskRegistry()
        cli = MagicMock()
        with self.assertRaises(ValueError) as ctx:
            start_bootshrink_task(
                registry, cli, "ocid1.compartment.oc1..testxxxx",
                FAKE_INSTANCE, "test-instance", self._params(),
                MagicMock())
        self.assertIn("正在换盘", str(ctx.exception))

    def test_lock_released_after_run(self):
        """线程体结束（无论成败）都要释放 per-instance 锁。"""
        from web import tasks as tasks_module
        from web.tasks import TaskRegistry, _run_bootshrink
        tasks_module._BOOTSHRINK_RUNNING.add(FAKE_INSTANCE)
        registry = TaskRegistry()
        task_id = registry.create("bootshrink", detail="启动盘缩容：test")
        cli = MagicMock()
        with patch("web.tasks.shrink_boot_volume",
                   side_effect=RuntimeError("boom")):
            _run_bootshrink(registry, task_id, cli,
                            "ocid1.compartment.oc1..testxxxx",
                            FAKE_INSTANCE, "test-instance",
                            self._params(), MagicMock(), notify=None)
        self.assertNotIn(FAKE_INSTANCE,
                         tasks_module._BOOTSHRINK_RUNNING)


class TestSshExecKeyAuth(unittest.TestCase):
    """_ssh_exec_password 密钥认证：只允许密钥登录的辅助机（如 .35）。

    回归（2026-12-05 实测）：.35 的 sshd 关了密码登录
    （PasswordAuthentication no），且守护密钥当时未授权，
    面板密码 SSH 在第 ① 步就失败。修复后先试密钥、再试密码，
    且认证失败不被后端口的 TCP 失败掩盖。
    """

    def setUp(self):
        self._key = tempfile.NamedTemporaryFile(
            prefix="fake-guard-key-", delete=False)
        self._key.write(b"fake-key")
        self._key.close()
        self.key_path = self._key.name

    def tearDown(self):
        os.unlink(self.key_path)

    def _run(self, script, key_filename=None, password="pw"):
        """script：每次 connect 调用的行为列表，元素为 None（成功）
        或要抛的异常实例。返回 (fake_client, result_or_exception)。"""
        import paramiko

        from tgbot.ipv6_toggle import IPv6ToggleError
        from web.routes.instances import _ssh_exec_password

        fake = _FakeSSHClient(script)
        with patch("paramiko.SSHClient", return_value=fake), \
                patch("web.ssh.INSTANCE_SSH_PORTS", [DD_SSH_PORT, 22]):
            try:
                result = _ssh_exec_password(
                    "203.0.113.35", password, "echo hi",
                    key_filename=key_filename)
                return fake, result, None
            except IPv6ToggleError as exc:
                return fake, None, exc

    def test_key_tried_first(self):
        """给了密钥时先试密钥，不走密码。"""
        fake, result, exc = self._run([], key_filename=self.key_path)
        self.assertIsNone(exc)
        self.assertEqual(result[0], 0)
        self.assertEqual(len(fake.connect_calls), 1)
        call = fake.connect_calls[0]
        self.assertEqual(call["port"], DD_SSH_PORT)
        self.assertEqual(call.get("key_filename"), self.key_path)
        self.assertNotIn("password", call)

    def test_key_rejected_falls_back_to_password(self):
        """密钥被拒（只允许 publickey 时报 BadAuthenticationType）
        后回落到密码，且能成功。"""
        import paramiko

        script = [paramiko.BadAuthenticationType(
            "Bad authentication type", ["publickey"])]
        fake, result, exc = self._run(script, key_filename=self.key_path)
        self.assertIsNone(exc)
        self.assertEqual(result[0], 0)
        self.assertEqual(len(fake.connect_calls), 2)
        self.assertEqual(fake.connect_calls[0].get("key_filename"),
                         self.key_path)
        self.assertEqual(fake.connect_calls[1].get("password"), "pw")

    def test_auth_failure_not_masked_by_port22_refusal(self):
        """默认端口上认证失败（两种方式都被拒）后，22 端口 TCP 不通
        也不应掩盖认证失败：报错应是认证失败，不是连接失败。"""
        import paramiko

        script = [paramiko.BadAuthenticationType(
                       "Bad authentication type", ["publickey"]),
                  paramiko.BadAuthenticationType(
                      "Bad authentication type", ["publickey"]),
                  paramiko.SSHException("Unable to connect to port 22")]
        _fake, _result, exc = self._run(script,
                                        key_filename=self.key_path)
        self.assertIsNotNone(exc)
        self.assertIn("认证失败", str(exc))
        self.assertNotIn("连接失败", str(exc))

    def test_no_key_no_password_raises(self):
        """既没密钥又没密码时直接报错，不尝试连接。"""
        fake, result, exc = self._run([], key_filename=None,
                                      password="")
        self.assertIsNone(result)
        self.assertIsNotNone(exc)
        self.assertIn("未提供密码或密钥", str(exc))
        self.assertEqual(fake.connect_calls, [])

    def test_host_key_changed_reported_clearly(self):
        """已存主机密钥变了（如辅助机重装）时报“主机密钥已变更”
        并给新指纹，不当成普通连接失败（否则会误导去查 22 端口）。

        回归（2026-12-05 实测）：.35 的主机密钥已换，面板
        known_hosts 里还是旧密钥，paramiko 在认证前抛
        BadHostKeyException，旧代码把它当连接失败、还被 22 端口
        不通的报错盖掉。
        """
        import paramiko

        got_key = paramiko.RSAKey.generate(1024)
        expected_key = paramiko.RSAKey.generate(1024)
        script = [paramiko.BadHostKeyException(
            "203.0.113.35", got_key, expected_key)]
        with patch("web.ssh._record_pending_host_key") as mock_record:
            fake, result, exc = self._run(
                script, key_filename=self.key_path)
        self.assertIsNone(result)
        self.assertIsNotNone(exc)
        self.assertIn("主机密钥已变更", str(exc))
        self.assertNotIn("连接失败", str(exc))
        # 新指纹要写进待确认列表（面板 Web SSH 里可核对确认）。
        mock_record.assert_called_once()
        # 只连了一次就明说，不再换端口瞎试。
        self.assertEqual(len(fake.connect_calls), 1)


class _FakeChannel:
    def __init__(self, exit_code=0):
        self._exit_code = exit_code

    def recv_exit_status(self):
        return self._exit_code


class _FakeStream:
    def __init__(self, text="", exit_code=0):
        self._text = text
        self.channel = _FakeChannel(exit_code)

    def read(self):
        return self._text.encode("utf-8")


class _FakeSSHClient:
    """记录 connect 参数、按脚本决定每次 connect 的成败。"""

    def __init__(self, script):
        self.script = script
        self.connect_calls = []

    def load_host_keys(self, path):
        pass

    def set_missing_host_key_policy(self, policy):
        pass

    def connect(self, **kwargs):
        self.connect_calls.append(kwargs)
        idx = len(self.connect_calls) - 1
        if idx < len(self.script):
            entry = self.script[idx]
            if entry is not None:
                raise entry

    def exec_command(self, command, timeout=None):
        return (None, _FakeStream("ok-out"), _FakeStream(""))

    def close(self):
        pass


class TestShrinkBootVolumeKeyAuth(BootShrinkWebTestCase):
    """POST 缩容接口：守护密钥作为 SSH 认证方式。"""

    def _url(self):
        return f"/api/instances/{FAKE_INSTANCE}/shrink-boot-volume"

    def _post(self, **overrides):
        return self.client.post(self._url(), json=_good_body(**overrides))

    @patch("web.routes.boot_shrink.start_bootshrink_task",
           return_value="b1")
    @patch("web.routes.boot_shrink._instance_ssh_runner",
           return_value=MagicMock())
    @patch("web.routes.boot_shrink._instance_root_password",
           return_value="fake-password")
    @patch("web.routes.boot_shrink.get_public_ip",
           side_effect=_fake_get_public_ip)
    @patch("web.routes.boot_shrink.get_boot_volume",
           side_effect=[FAKE_OLD_VOLUME, FAKE_NEW_VOLUME])
    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=FAKE_BACKUP_DATA)
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_guard_key_passed_to_runner(self, _mock_resolve, _mock_get,
                                        _mock_backup, _mock_vol, _mock_ip,
                                        _mock_pw, mock_runner, _mock_start):
        """配置了守护密钥时，runner 要带上 key_filename。"""
        key_file = tempfile.NamedTemporaryFile(
            prefix="fake-guard-key-", delete=False)
        key_file.close()
        try:
            with patch("web.routes.boot_shrink.bot_config.GUARD_SSH_KEY",
                       key_file.name):
                r = self._post()
            self.assertEqual(r.status_code, 200)
            mock_runner.assert_called_once_with(
                FAKE_HELPER_IP, "fake-password",
                key_filename=key_file.name, instance_id=FAKE_HELPER)
        finally:
            os.unlink(key_file.name)

    @patch("web.routes.boot_shrink.start_bootshrink_task",
           return_value="b1")
    @patch("web.routes.boot_shrink._instance_ssh_runner",
           return_value=MagicMock())
    @patch("web.routes.boot_shrink._instance_root_password",
           return_value="")
    @patch("web.routes.boot_shrink.get_public_ip",
           side_effect=_fake_get_public_ip)
    @patch("web.routes.boot_shrink.get_boot_volume",
           side_effect=[FAKE_OLD_VOLUME, FAKE_NEW_VOLUME])
    @patch("web.routes.boot_shrink.get_boot_volume_backup",
           return_value=FAKE_BACKUP_DATA)
    @patch("web.routes.boot_shrink.get_instance",
           side_effect=[FAKE_TARGET_DETAIL, FAKE_HELPER_DETAIL])
    @patch("web.routes.boot_shrink.resolve_profile",
           return_value=(MagicMock(), "ocid1.compartment.oc1..testxxxx"))
    def test_no_password_but_guard_key_ok(self, _mock_resolve, _mock_get,
                                          _mock_backup, _mock_vol, _mock_ip,
                                          _mock_pw, mock_runner, _mock_start):
        """没存密码但有守护密钥时也能启动（密钥-only 的辅助机）。"""
        key_file = tempfile.NamedTemporaryFile(
            prefix="fake-guard-key-", delete=False)
        key_file.close()
        try:
            with patch("web.routes.boot_shrink.bot_config.GUARD_SSH_KEY",
                       key_file.name):
                r = self._post()
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["ok"])
            mock_runner.assert_called_once_with(
                FAKE_HELPER_IP, "",
                key_filename=key_file.name, instance_id=FAKE_HELPER)
        finally:
            os.unlink(key_file.name)


if __name__ == "__main__":
    unittest.main()
