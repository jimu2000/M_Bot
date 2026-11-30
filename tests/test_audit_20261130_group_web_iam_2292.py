#!/usr/bin/env python3
"""v2.29.2 Web + IAM 核心组修补回归测试（原 brief H1/H2/M1/L1-L7，

ChatGPT 外部审计第 1 批：is_last_admin / delete_group 的 `or []`
fail-open、remove_user_from_group 自我移出依赖 caller_ocid 显式传入；
第 2 批：受保护名单 ocids 字段类型未校验（P2）、resolve_data_profile
调用点核查；第 3 批：串行控制台网关主机密钥未校验（P3）、
_write_known_host 读取失败按空文件处理（P3）、_detect_sysctl
输出白名单；第 5 批：SSRF 漏 IPv4-mapped IPv6（P2）、图形验证码
无全局上限/过期清理（P2）、Bark URL 校验下沉到保存层（P2）；
哨兵黑盒侦察 bot.136137.xyz（2026-01-07）：响应头去重、 CSP
script-src 去 'unsafe-inline'、robots.txt、favicon.ico。

运行：python3 -m unittest tests.test_audit_20261130_group_web_iam_2292 -v
"""

import json
import os
import re
import secrets
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import paramiko
from fastapi.testclient import TestClient

from oci import delete_lock as delete_lock_module
from oci.client import get_oci_proxy, validate_effective_oci_proxy
from oci.delete_lock import DELETE_LOCK, CrossProcessDeleteLock
from oci.iam import (
    add_user_to_group,
    delete_group,
    is_last_admin,
    remove_user_from_group,
)
from oci.iam_roles import (
    ROLES_STATUS_CORRUPT,
    ROLES_STATUS_MISSING,
    ROLES_STATUS_PRESENT,
    load_roles,
    load_roles_with_status,
    remove_role,
    save_roles,
    set_role,
)
from oci.protected_admins import (
    LIST_STATUS_CORRUPT,
    LIST_STATUS_MISSING,
    LIST_STATUS_PRESENT,
    add_protected_admin_ocid,
    is_protected_list_bootstrap_allowed,
    load_protected_admins_with_status,
    remove_protected_admin_ocid,
    save_protected_admin_ocids,
)
from tgbot import bark as bark_mod
from tgbot.ipv6_toggle import _detect_sysctl
from tgbot.monitoring import fetch_city_for_ip
from web import config as web_config
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.captcha import (
    CAPTCHA_MAX_STORED,
    CaptchaRateLimiter,
    CaptchaStore,
    CaptchaStoreFullError,
)
from web.routes import iam as iam_routes
from web.security import _ip_is_blocked, is_blocked_private_url
from web.ssh import (
    SSHSession,
    HostKeyChangedError,
    UnknownHostKeyError,
    _write_known_host,
    require_auth,
)

_TENANCY = "ocid1.tenancy.oc1..testtenant1"
_SUPER = "ocid1.user.oc1..testsuper0001"
_SUPER_BY_ROLE = "ocid1.user.oc1..testadmin0002"
_USER = "ocid1.user.oc1..testuser0001"
_USER2 = "ocid1.user.oc1..testuser0002"
_PROTECTED = frozenset({_SUPER})
_ADMIN_GROUP = {"id": "ocid1.group.oc1..admingrp01",
                "name": "Administrators"}
_DEV_GROUP = {"id": "ocid1.group.oc1..devgrp01",
              "name": "Developers"}
_CONSOLE_HOST = "instance-console.ap-singapore-1.oci.oraclecloud.com"
_CONSOLE_CONN_OCID = "ocid1.instanceconsoleconnection.oc1..consoletest"
_CONSOLE_INSTANCE_OCID = "ocid1.instance.oc1..consoletest"


def _admin_members(*user_ids):
    return [{"user-id": uid, "id": "ocid1.membership.oc1..m%s" % i}
            for i, uid in enumerate(user_ids)]


class FakeCLI:
    """最小 OCI 假客户端：SDK 组/成员 + CLI run。"""

    def __init__(self, groups=None, group_users=None):
        self.calls = []
        self.groups = groups if groups is not None else [
            dict(_ADMIN_GROUP), dict(_DEV_GROUP)]
        # group_users: {group_id: list | None | dict | Exception}
        self.group_users = group_users or {}

    def sdk_list_groups(self, tenancy_id):
        return list(self.groups)

    def sdk_list_group_users(self, compartment_id, group_id):
        value = self.group_users.get(group_id, [])
        if isinstance(value, Exception):
            raise value
        return value

    def run(self, args, timeout=None):
        self.calls.append(list(args))
        return {}


# ================= H1：共享删除锁 =================

class TestSharedDeleteLock(unittest.TestCase):
    """H1：锁抽成 oci/delete_lock.py 后 Web 与 Bot 共用同一把锁."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

    def test_web_uses_shared_singleton(self):
        # Web 路由的 _DELETE_USER_LOCK 就是共享单例（同一把锁、同一锁文件）。
        self.assertIs(iam_routes._DELETE_USER_LOCK, DELETE_LOCK)
        self.assertIs(iam_routes._CrossProcessDeleteLock,
                      CrossProcessDeleteLock)

    def test_lock_blocks_flock_from_another_fd(self):
        import fcntl

        with DELETE_LOCK:
            fd = os.open(DELETE_LOCK._lock_path(), os.O_RDONLY)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)

    def test_lock_file_under_shared_data_dir_and_stable(self):
        with DELETE_LOCK:
            first = DELETE_LOCK._lock_path()
            self.assertTrue(first.startswith(self._tmp.name))
            self.assertTrue(os.path.exists(first))
            self.assertEqual(os.stat(first).st_mode & 0o777, 0o600)
        with DELETE_LOCK:
            self.assertEqual(DELETE_LOCK._lock_path(), first)
            self.assertTrue(os.path.exists(first))

    def test_chmod_failure_raises_and_lock_released(self):
        # L3：锁文件 chmod 0600 失败直接抛 OSError（fail-closed），
        # 且线程锁必须释放（之后还能正常拿锁，否则一次失败就永久死锁）。
        real_chmod = os.chmod

        def _chmod(path, mode, *args, **kwargs):
            if str(path).endswith(".lock"):
                raise OSError("chmod nope")
            return real_chmod(path, mode, *args, **kwargs)

        with patch.object(os, "chmod", side_effect=_chmod):
            with self.assertRaises(OSError):
                with DELETE_LOCK:
                    pass
        with DELETE_LOCK:
            pass  # 失败后锁已释放，能正常再拿

    def test_two_threads_serialize(self):
        # 同一进程内两线程进同一把锁必须串行（计数器断言不丢步）。
        counter = {"n": 0}
        barrier = threading.Barrier(2)

        def _work():
            barrier.wait(timeout=10)
            with DELETE_LOCK:
                seen = counter["n"]
                counter["n"] = seen + 1

        threads = [threading.Thread(target=_work) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(counter["n"], 2)


# ================= H2 + L2：角色表 / 名单文件锁 =================

class TestRoleTableLock(unittest.TestCase):
    """H2：set_role / remove_role 与名单 add/remove 持跨进程锁."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.roles_path = os.path.join(self._tmp.name, "iam_roles.json")
        self.list_path = os.path.join(self._tmp.name,
                                      "protected_admins.json")

    def _ocid(self, n):
        return "ocid1.user.oc1..concurrent%04d" % n

    def test_concurrent_set_role_no_lost_updates(self):
        # 16 个线程同时登记不同 OCID：无锁时读-改-写互相覆盖会丢条目，
        # 持锁后 16 条必须全在（审计模拟脚本第 0 次迭代即复现的丢更新）。
        barrier = threading.Barrier(16)
        errors = []

        def _work(n):
            try:
                barrier.wait(timeout=10)
                set_role(self._ocid(n), "readonly", path=self.roles_path)
            except Exception as exc:  # noqa: BLE001 - 收集后断言
                errors.append(exc)

        threads = [threading.Thread(target=_work, args=(n,))
                   for n in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(errors, [])
        roles = load_roles(self.roles_path)
        self.assertEqual(len(roles), 16)
        for n in range(16):
            self.assertEqual(roles[self._ocid(n)], "readonly")

    def test_concurrent_protected_list_adds_no_lost_updates(self):
        barrier = threading.Barrier(8)
        errors = []

        def _work(n):
            try:
                barrier.wait(timeout=10)
                add_protected_admin_ocid(self._ocid(n), self.list_path)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=_work, args=(n,))
                   for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(errors, [])
        ocids, status = load_protected_admins_with_status(self.list_path)
        self.assertEqual(status, LIST_STATUS_PRESENT)
        self.assertEqual(len(ocids), 8)

    def test_corrupt_roles_file_refuses_write_and_keeps_bytes(self):
        with open(self.roles_path, "w", encoding="utf-8") as f:
            f.write("{not json")
        before = open(self.roles_path, "rb").read()
        with self.assertRaises(ValueError):
            set_role(self._ocid(1), "readonly", path=self.roles_path)
        with self.assertRaises(ValueError):
            remove_role(self._ocid(1), path=self.roles_path)
        self.assertEqual(open(self.roles_path, "rb").read(), before)

    def test_corrupt_protected_list_refuses_write(self):
        with open(self.list_path, "w", encoding="utf-8") as f:
            f.write("{not json")
        with self.assertRaises(ValueError):
            add_protected_admin_ocid(self._ocid(1), self.list_path)
        with self.assertRaises(ValueError):
            remove_protected_admin_ocid(self._ocid(1), self.list_path)

    def test_roles_save_chmod_failure_raises(self):
        # L3：角色表写盘 chmod 0600 失败直接抛 OSError。
        set_role(self._ocid(1), "readonly", path=self.roles_path)
        real_chmod = os.chmod

        def _chmod(path, mode, *args, **kwargs):
            if os.path.abspath(str(path)) == os.path.abspath(
                    self.roles_path):
                raise OSError("chmod nope")
            return real_chmod(path, mode, *args, **kwargs)

        with patch.object(os, "chmod", side_effect=_chmod):
            with self.assertRaises(OSError):
                save_roles({_SUPER: "super_admin"}, path=self.roles_path)

    def test_protected_save_chmod_failure_raises(self):
        save_protected_admin_ocids({_SUPER}, self.list_path)
        real_chmod = os.chmod

        def _chmod(path, mode, *args, **kwargs):
            if os.path.abspath(str(path)) == os.path.abspath(
                    self.list_path):
                raise OSError("chmod nope")
            return real_chmod(path, mode, *args, **kwargs)

        with patch.object(os, "chmod", side_effect=_chmod):
            with self.assertRaises(OSError):
                save_protected_admin_ocids({_SUPER, _USER}, self.list_path)


class TestCredentialsLockChmodFailClosed(unittest.TestCase):
    """L3：凭据锁 chmod 失败直接抛错（与 atomic_write_json 看齐）。"""

    def test_locked_chmod_failure_raises(self):
        from tgbot import instance_credentials as creds

        real_chmod = os.chmod

        def _chmod(path, mode, *args, **kwargs):
            if str(path).endswith(".lock"):
                raise OSError("chmod nope")
            return real_chmod(path, mode, *args, **kwargs)

        with patch.object(os, "chmod", side_effect=_chmod):
            with self.assertRaises(OSError):
                with creds._locked():
                    pass


# ================= M1：组名解析 fail-closed =================

class TestResolveGroupNameFailClosed(unittest.TestCase):
    """M1：无 tenancy 时不再信任传入的 group_name."""

    def test_add_without_tenancy_and_spoofed_name_refused(self):
        # 谎报 group_name="Developers" + group_id=Administrators 的 OCID：
        # 无 tenancy 时旧代码原样返回传入名、授权按普通组放行；现拒绝。
        cli = FakeCLI()
        with self.assertRaises(ValueError) as ctx:
            add_user_to_group(cli, _USER, _ADMIN_GROUP["id"],
                              group_name="Developers",
                              caller_ocid=_SUPER,
                              protected_ocids=_PROTECTED)
        self.assertIn("无法确认目标组", str(ctx.exception))
        self.assertEqual(cli.calls, [])

    def test_add_with_tenancy_and_spoofed_name_refused(self):
        # 有 tenancy 时传入名与 OCI 真实组名不一致，同样拒绝。
        cli = FakeCLI()
        with self.assertRaises(ValueError):
            add_user_to_group(cli, _USER, _ADMIN_GROUP["id"],
                              group_name="Developers",
                              tenancy_id=_TENANCY, caller_ocid=_SUPER,
                              protected_ocids=_PROTECTED)
        self.assertEqual(cli.calls, [])

    def test_add_normal_caller_unaffected(self):
        # 正常调用方（tenancy + 真实组名）不受影响。
        cli = FakeCLI()
        add_user_to_group(cli, _USER, _DEV_GROUP["id"],
                          group_name="Developers",
                          tenancy_id=_TENANCY, caller_ocid=_SUPER,
                          protected_ocids=_PROTECTED)
        self.assertIn(["iam", "group", "add-user",
                       "--user-id", _USER,
                       "--group-id", _DEV_GROUP["id"]], cli.calls)


# ================= ChatGPT 第 1 批：`or []` fail-open =================

class TestMembersOrEmptyFailOpen(unittest.TestCase):
    """is_last_admin / delete_group 的 `or []` 已去掉：SDK 返回 None /
    非列表一律抛错拒绝，只有明确空列表才认定无成员。"""

    def test_is_last_admin_none_refused(self):
        cli = FakeCLI(group_users={_ADMIN_GROUP["id"]: None})
        with self.assertRaises(RuntimeError):
            is_last_admin(cli, _TENANCY, _USER)

    def test_is_last_admin_dict_refused(self):
        cli = FakeCLI(group_users={_ADMIN_GROUP["id"]: {"user-id": _USER}})
        with self.assertRaises(RuntimeError):
            is_last_admin(cli, _TENANCY, _USER)

    def test_is_last_admin_error_refused(self):
        cli = FakeCLI(group_users={
            _ADMIN_GROUP["id"]: RuntimeError("sdk boom")})
        with self.assertRaises(RuntimeError):
            is_last_admin(cli, _TENANCY, _USER)

    def test_is_last_admin_empty_list_ok(self):
        cli = FakeCLI(group_users={_ADMIN_GROUP["id"]: []})
        self.assertFalse(is_last_admin(cli, _TENANCY, _USER))

    def test_is_last_admin_single_member_is_last(self):
        cli = FakeCLI(group_users={
            _ADMIN_GROUP["id"]: _admin_members(_USER)})
        self.assertTrue(is_last_admin(cli, _TENANCY, _USER))

    def test_is_last_admin_two_members_not_last(self):
        cli = FakeCLI(group_users={
            _ADMIN_GROUP["id"]: _admin_members(_USER, _USER2)})
        self.assertFalse(is_last_admin(cli, _TENANCY, _USER))

    def test_delete_group_none_refused(self):
        cli = FakeCLI(group_users={_DEV_GROUP["id"]: None})
        with self.assertRaises(RuntimeError):
            delete_group(cli, _TENANCY, _DEV_GROUP["id"],
                         caller_ocid=_SUPER, protected_ocids=_PROTECTED)
        self.assertEqual(cli.calls, [])

    def test_delete_group_dict_refused(self):
        cli = FakeCLI(group_users={_DEV_GROUP["id"]: {"a": 1}})
        with self.assertRaises(RuntimeError):
            delete_group(cli, _TENANCY, _DEV_GROUP["id"],
                         caller_ocid=_SUPER, protected_ocids=_PROTECTED)
        self.assertEqual(cli.calls, [])

    def test_delete_group_empty_list_proceeds(self):
        cli = FakeCLI(group_users={_DEV_GROUP["id"]: []})
        delete_group(cli, _TENANCY, _DEV_GROUP["id"],
                     caller_ocid=_SUPER, protected_ocids=_PROTECTED)
        self.assertIn(["iam", "group", "delete",
                       "--group-id", _DEV_GROUP["id"], "--force"],
                      cli.calls)

    def test_delete_group_nonempty_refused(self):
        cli = FakeCLI(group_users={
            _DEV_GROUP["id"]: _admin_members(_USER)})
        with self.assertRaises(ValueError):
            delete_group(cli, _TENANCY, _DEV_GROUP["id"],
                         caller_ocid=_SUPER, protected_ocids=_PROTECTED)
        self.assertEqual(cli.calls, [])


# ================= ChatGPT 第 1 批：自我移出不依赖 caller_ocid =================

class TestSelfRemovalCallerResolution(unittest.TestCase):
    """remove_user_from_group 在核心层统一解析调用者身份."""

    def _cli(self):
        return FakeCLI(group_users={
            _ADMIN_GROUP["id"]: _admin_members(_SUPER_BY_ROLE, _USER)})

    def test_caller_none_no_profile_refused(self):
        # caller_ocid=None 且无 profile 可解析：无法确认是不是在移出
        # 自己，对 Administrators 组移除直接拒绝（旧代码直接跳过自查）。
        cli = self._cli()
        with self.assertRaises(ValueError) as ctx:
            remove_user_from_group(
                cli, _SUPER_BY_ROLE, _ADMIN_GROUP["id"],
                group_name="Administrators", tenancy_id=_TENANCY,
                caller_ocid=None, protected_ocids=frozenset(),
                roles={_SUPER_BY_ROLE: "super_admin"})
        self.assertIn("无法确认调用方身份", str(ctx.exception))
        self.assertEqual(cli.calls, [])

    def test_caller_none_profile_resolves_to_self_refused(self):
        # caller_ocid=None，但 profile 解析出的调用者就是目标本人：
        # super_admin 移自己出 Administrators 必须拒绝。
        cli = self._cli()
        with patch("oci.iam.get_profile_user_id",
                   return_value=_SUPER_BY_ROLE):
            with self.assertRaises(ValueError) as ctx:
                remove_user_from_group(
                    cli, _SUPER_BY_ROLE, _ADMIN_GROUP["id"],
                    group_name="Administrators", tenancy_id=_TENANCY,
                    caller_ocid=None, profile="DEFAULT",
                    protected_ocids=frozenset(),
                    roles={_SUPER_BY_ROLE: "super_admin"})
        self.assertIn("不能把自己移出", str(ctx.exception))
        self.assertEqual(cli.calls, [])

    def test_caller_none_profile_resolves_to_other_admin_ok(self):
        # caller_ocid=None，但 profile 解析出另一位 super_admin，
        # 且目标不是最后管理员：正常放行（profile 解析路径不断）。
        cli = self._cli()
        with patch("oci.iam.get_profile_user_id", return_value=_SUPER):
            remove_user_from_group(
                cli, _SUPER_BY_ROLE, _ADMIN_GROUP["id"],
                group_name="Administrators", tenancy_id=_TENANCY,
                caller_ocid=None, profile="DEFAULT",
                protected_ocids=frozenset(),
                roles={_SUPER_BY_ROLE: "super_admin"})
        self.assertEqual(len(cli.calls), 1)


# ================= ChatGPT 第 2 批 P2：名单 ocids 结构校验 =================

class TestProtectedListStructure(unittest.TestCase):
    """P2：ocids 字段必须存在且为 list，非法条目即判 CORRUPT."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "protected_admins.json")

    def _write(self, data):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def _bootstrap(self, enabled):
        return patch.dict(
            os.environ,
            {"MBOT_PROTECTED_ADMINS_BOOTSTRAP": "1" if enabled else "0"})

    def test_ocids_string_is_corrupt(self):
        self._write({"version": 1, "ocids": "not-a-list"})
        ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_CORRUPT)
        self.assertEqual(ocids, frozenset())
        with self._bootstrap(True):
            self.assertFalse(
                is_protected_list_bootstrap_allowed(self.path))

    def test_ocids_dict_is_corrupt(self):
        self._write({"version": 1, "ocids": {"a": 1}})
        _ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_CORRUPT)
        with self._bootstrap(True):
            self.assertFalse(
                is_protected_list_bootstrap_allowed(self.path))

    def test_ocids_number_is_corrupt(self):
        self._write({"version": 1, "ocids": 42})
        _ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_CORRUPT)

    def test_ocids_missing_is_corrupt(self):
        self._write({"version": 1})
        _ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_CORRUPT)
        with self._bootstrap(True):
            self.assertFalse(
                is_protected_list_bootstrap_allowed(self.path))

    def test_list_with_illegal_entry_is_corrupt(self):
        self._write({"version": 1, "ocids": [_SUPER, "alice"]})
        _ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_CORRUPT)
        with self._bootstrap(True):
            self.assertFalse(
                is_protected_list_bootstrap_allowed(self.path))

    def test_valid_empty_list_is_present_and_bootstrap_allowed(self):
        self._write({"version": 1, "ocids": []})
        ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_PRESENT)
        self.assertEqual(ocids, frozenset())
        with self._bootstrap(True):
            self.assertTrue(
                is_protected_list_bootstrap_allowed(self.path))
        with self._bootstrap(False):
            self.assertFalse(
                is_protected_list_bootstrap_allowed(self.path))

    def test_missing_file_bootstrap_allowed_only_with_switch(self):
        _ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_MISSING)
        with self._bootstrap(True):
            self.assertTrue(
                is_protected_list_bootstrap_allowed(self.path))
        with self._bootstrap(False):
            self.assertFalse(
                is_protected_list_bootstrap_allowed(self.path))

    def test_broken_json_is_corrupt(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        _ocids, status = load_protected_admins_with_status(self.path)
        self.assertEqual(status, LIST_STATUS_CORRUPT)
        with self._bootstrap(True):
            self.assertFalse(
                is_protected_list_bootstrap_allowed(self.path))


# ================= ChatGPT 第 2 批：resolve_data_profile 调用点核查 =================

class TestResolveDataProfileCallers(unittest.TestCase):
    """核查：生产代码里 resolve_data_profile() 的每个调用点都传了
    configured_profiles 或显式 allowlist——默认分支（两者都为 None
    时任意非空 profile 都放行）绝不能被生产入口走到。"""

    def test_all_production_callers_pass_allowlist(self):
        import ast

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        search_dirs = [os.path.join(root, "oci"),
                       os.path.join(root, "web"),
                       os.path.join(root, "tgbot")]
        search_files = [os.path.join(root, "mcp_server.py")]
        for base in search_dirs:
            for dirpath, _dirnames, filenames in os.walk(base):
                for name in filenames:
                    if name.endswith(".py"):
                        search_files.append(os.path.join(dirpath, name))
        callers = []
        for path in search_files:
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = None
                if isinstance(func, ast.Name):
                    name = func.id
                elif isinstance(func, ast.Attribute):
                    name = func.attr
                if name != "resolve_data_profile":
                    continue
                keywords = {kw.arg for kw in node.keywords}
                # 位置参数第 3 个就是 configured_profiles，第 4 个是
                # allowlist；关键字同理。两者都不传时默认分支会放行
                # 任意非空 profile，生产入口绝不能走到那里。
                passed = (len(node.args) >= 3
                          or "configured_profiles" in keywords
                          or "allowlist" in keywords)
                callers.append((path, node.lineno, passed))
        self.assertTrue(callers, "生产代码里找不到 resolve_data_profile 调用点")
        for path, lineno, passed in callers:
            self.assertTrue(
                passed,
                "调用点未传 configured_profiles/allowlist：%s:%s"
                % (path, lineno))

# ================= L4：启动时校验生效代理 =================

class TestStartupProxyValidation(unittest.TestCase):
    """L4：启动时对生效代理（无论来源）跑 SSRF 校验，非法拒绝使用."""

    def setUp(self):
        from oci import client as client_module

        self._client_module = client_module
        client_module._REJECTED_PROXIES.clear()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.missing_file = os.path.join(self._tmp.name, "oci_proxy.json")

    def tearDown(self):
        self._client_module._REJECTED_PROXIES.clear()

    def test_env_proxy_to_private_net_rejected(self):
        with patch.dict(os.environ,
                        {"MBOT_OCI_PROXY": "http://10.0.0.5:8080"}):
            ok, proxy, _reason = validate_effective_oci_proxy(
                proxy_file=self.missing_file)
            self.assertFalse(ok)
            self.assertEqual(proxy, "http://10.0.0.5:8080")
            # 拒绝后 get_oci_proxy 不再返回它（拒绝使用代理）。
            self.assertIsNone(get_oci_proxy(proxy_file=self.missing_file))

    def test_file_proxy_to_private_net_rejected(self):
        with open(self.missing_file, "w", encoding="utf-8") as f:
            json.dump({"proxy": "http://192.168.1.1:8080"}, f)
        with patch.dict(os.environ, {"MBOT_OCI_PROXY": ""}):
            ok, _proxy, _reason = validate_effective_oci_proxy(
                proxy_file=self.missing_file)
            self.assertFalse(ok)
            self.assertIsNone(get_oci_proxy(proxy_file=self.missing_file))

    def test_loopback_proxy_allowed(self):
        with patch.dict(os.environ,
                        {"MBOT_OCI_PROXY": "http://127.0.0.1:7890"}):
            ok, proxy, _reason = validate_effective_oci_proxy(
                proxy_file=self.missing_file)
            self.assertTrue(ok)
            self.assertEqual(proxy, "http://127.0.0.1:7890")
            self.assertEqual(get_oci_proxy(proxy_file=self.missing_file),
                             "http://127.0.0.1:7890")

    def test_no_proxy_ok(self):
        with patch.dict(os.environ, {"MBOT_OCI_PROXY": ""}):
            ok, proxy, _reason = validate_effective_oci_proxy(
                proxy_file=self.missing_file)
            self.assertTrue(ok)
            self.assertIsNone(proxy)


# ================= L5：WebSSH demo 检查 fail-closed =================

class _ExplodingName:
    """比较时抛错的名字对象：旧代码的 except Exception: pass 会把它
    吞掉并放行 demo 用户；新代码必须让异常透出来、绝不放行。"""

    def __eq__(self, other):
        raise RuntimeError("boom in demo name comparison")

    def __hash__(self):
        return 1


class TestRequireAuthDemoFailClosed(unittest.TestCase):
    """L5：require_auth 的 demo 检查 fail-closed."""

    def _request(self):
        return SimpleNamespace(cookies={"mbot_session": "tok"})

    def test_demo_user_blocked(self):
        from fastapi import HTTPException

        with patch("web.ssh.session_store", {"tok": "demo"}), \
                patch("web.config.DEMO_MODE", True):
            with self.assertRaises(HTTPException) as ctx:
                require_auth(self._request())
            self.assertEqual(ctx.exception.status_code, 403)

    def test_demo_check_exception_does_not_pass(self):
        # DEMO_USERNAME 比较时抛错：旧代码吞掉异常放行，现必须抛错。
        with patch("web.ssh.session_store", {"tok": "demo"}), \
                patch("web.config.DEMO_MODE", True), \
                patch("web.demo_data.DEMO_USERNAME", _ExplodingName()):
            with self.assertRaises(RuntimeError):
                require_auth(self._request())

    def test_non_demo_user_passes_in_demo_mode(self):
        with patch("web.ssh.session_store", {"tok": "admin"}), \
                patch("web.config.DEMO_MODE", True):
            self.assertEqual(require_auth(self._request()), "admin")

    def test_demo_user_passes_when_demo_mode_off(self):
        with patch("web.ssh.session_store", {"tok": "demo"}), \
                patch("web.config.DEMO_MODE", False):
            self.assertEqual(require_auth(self._request()), "demo")

    def test_no_session_401(self):
        from fastapi import HTTPException

        with patch("web.ssh.session_store", {}):
            with self.assertRaises(HTTPException) as ctx:
                require_auth(self._request())
            self.assertEqual(ctx.exception.status_code, 401)


# ================= L6：演示模式下 reauth 被拦截 =================

class TestDemoReauthBlocked(unittest.TestCase):
    """L6：POST /api/auth/reauth 进 DEMO_BLOCKED_PREFIXES."""

    @classmethod
    def setUpClass(cls):
        cls._password = secrets.token_urlsafe(16)
        cls._demo_patcher = patch("web.config.DEMO_MODE", True)
        cls._demo_patcher.start()
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password(cls._password))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()
        cls._demo_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR",
                                       self._tmp.name)
        self._data_dir_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def test_demo_user_reauth_blocked(self):
        resp = self.client.post("/api/auth/login",
                                json={"username": "demo",
                                      "password": "demo"})
        self.assertEqual(resp.status_code, 200, resp.text)
        resp = self.client.post("/api/auth/reauth",
                                json={"password": "demo"})
        self.assertEqual(resp.status_code, 403, resp.text)

    def test_admin_reauth_still_works_in_demo_mode(self):
        resp = self.client.post("/api/auth/login",
                                json={"username": "admin",
                                      "password": self._password})
        self.assertEqual(resp.status_code, 200, resp.text)
        resp = self.client.post("/api/auth/reauth",
                                json={"password": self._password})
        self.assertEqual(resp.status_code, 200, resp.text)


# ================= L7：监控外联不跟随重定向 =================

class TestMonitoringNoRedirect(unittest.TestCase):
    """L7：fetch_city_for_ip 用拒绝重定向的 opener."""

    def test_redirect_returns_unknown_region(self):
        def _boom(*args, **kwargs):
            raise urllib.error.HTTPError(
                "http://evil.example/", 302, "redirect", {}, None)

        opener = MagicMock()
        opener.open.side_effect = _boom
        with patch("urllib.request.build_opener",
                   return_value=opener):
            self.assertEqual(fetch_city_for_ip("8.8.8.8"), "未知地区")

    def test_success_still_returns_city(self):
        resp = MagicMock()
        resp.read.return_value = (
            b'{"status": "success", "city": "Singapore"}')
        resp.__enter__.return_value = resp
        opener = MagicMock()
        opener.open.return_value = resp
        with patch("urllib.request.build_opener",
                   return_value=opener):
            self.assertEqual(fetch_city_for_ip("8.8.8.8"), "Singapore")


# ================= ChatGPT 第 3 批 P3：控制台网关主机密钥 =================

class TestConsoleGatewayHostKey(unittest.TestCase):
    """P3：connect_console 内层 Transport 也验网关主机密钥."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._kh_patch = patch(
            "web.ssh.KNOWN_HOSTS_PATH",
            Path(self._tmp.name) / "known_hosts")
        self._kh_patch.start()
        self.addCleanup(self._kh_patch.stop)
        self._data_patch = patch("web.ssh.DATA_DIR", Path(self._tmp.name))
        self._data_patch.start()
        self.addCleanup(self._data_patch.stop)
        self._gateway_key = paramiko.RSAKey.generate(1024)
        self._other_key = paramiko.RSAKey.generate(1024)

    def _mocks(self, gateway_key):
        proxy = MagicMock()
        proxy.is_active.return_value = True
        proxy.get_remote_server_key.return_value = gateway_key
        forward = MagicMock()
        forward.closed = False
        proxy.open_channel.return_value = forward
        client = MagicMock()
        shell = MagicMock()
        shell.closed = False
        client.invoke_shell.return_value = shell
        transport = MagicMock()
        transport.is_active.return_value = True
        client.get_transport.return_value = transport
        return proxy, forward, client, shell

    def _connect(self, proxy, client):
        with patch.object(paramiko, "Transport",
                          return_value=proxy), \
                patch.object(paramiko, "SSHClient",
                             return_value=client), \
                patch("web.ssh._load_console_private_key",
                      return_value=MagicMock()):
            session = SSHSession()
            return session.connect_console(
                _CONSOLE_HOST, 443, _CONSOLE_CONN_OCID,
                _CONSOLE_INSTANCE_OCID)

    def test_unknown_gateway_key_refused_before_auth(self):
        # known_hosts 里没有网关条目：记待确认并抛 UnknownHostKeyError，
        # 认证绝不能发出去。
        proxy, _forward, client, _shell = self._mocks(self._gateway_key)
        with self.assertRaises(UnknownHostKeyError):
            self._connect(proxy, client)
        proxy.auth_publickey.assert_not_called()
        proxy.open_channel.assert_not_called()
        proxy.close.assert_called_once()

    def test_known_gateway_key_allowed(self):
        _write_known_host(_CONSOLE_HOST, 443, self._gateway_key)
        proxy, _forward, client, shell = self._mocks(self._gateway_key)
        banner = self._connect(proxy, client)
        proxy.auth_publickey.assert_called_once()
        client.connect.assert_called_once()
        self.assertIn("串行控制台", banner)

    def test_changed_gateway_key_refused(self):
        _write_known_host(_CONSOLE_HOST, 443, self._gateway_key)
        proxy, _forward, client, _shell = self._mocks(self._other_key)
        with self.assertRaises(HostKeyChangedError):
            self._connect(proxy, client)
        proxy.auth_publickey.assert_not_called()
        proxy.open_channel.assert_not_called()


# ================= ChatGPT 第 3 批 P3：known_hosts 读失败禁覆盖 =================

class _FakeKnownHostKey:
    """_write_known_host 测试用的假主机密钥（与 test_web_ssh 同款）。"""

    def __init__(self, raw=b"\x01\x02\x03\x04", name="ssh-ed25519"):
        self._raw = raw
        self._name = name

    def get_name(self):
        return self._name

    def asbytes(self):
        return self._raw


class TestWriteKnownHostReadFailure(unittest.TestCase):
    """P3：_write_known_host 读取失败直接抛错，原文件原样不动."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._kh = Path(self._tmp.name) / "known_hosts"
        self._patch = patch("web.ssh.KNOWN_HOSTS_PATH", self._kh)
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_read_failure_raises_and_keeps_old_file(self):
        _write_known_host("203.0.113.10", 22,
                          _FakeKnownHostKey(b"\x01\x01"))
        before = self._kh.read_text(encoding="utf-8")
        with patch.object(Path, "read_text",
                          side_effect=OSError("disk gone")):
            with self.assertRaises(OSError):
                _write_known_host("203.0.113.11", 22,
                                  _FakeKnownHostKey(b"\x02\x02"))
        self.assertEqual(self._kh.read_text(encoding="utf-8"), before)

    def test_missing_file_still_starts_empty(self):
        self.assertTrue(_write_known_host(
            "203.0.113.10", 22, _FakeKnownHostKey(b"\x01\x01")))
        self.assertTrue(self._kh.exists())


# ================= ChatGPT 第 3 批：_detect_sysctl 白名单 =================

class TestDetectSysctlAllowlist(unittest.TestCase):
    """_detect_sysctl 只接受 /sbin/sysctl 或 sysctl，其他格式拒绝."""

    def _run(self, output, code=0):
        def _fake(cmd):
            return code, output, ""

        return _fake

    def test_accepts_sbin_sysctl(self):
        self.assertEqual(
            _detect_sysctl(self._run("/sbin/sysctl\n")), "/sbin/sysctl")

    def test_accepts_bare_sysctl(self):
        self.assertEqual(_detect_sysctl(self._run("sysctl\n")), "sysctl")

    def test_rejects_other_absolute_path(self):
        self.assertIsNone(
            _detect_sysctl(self._run("/usr/bin/sysctl\n")))
        self.assertIsNone(
            _detect_sysctl(self._run("/usr/local/bin/sysctl\n")))

    def test_rejects_command_injection(self):
        self.assertIsNone(
            _detect_sysctl(self._run("sysctl; id\n")))
        self.assertIsNone(
            _detect_sysctl(self._run("/sbin/sysctl -w foo=1\n")))
        self.assertIsNone(
            _detect_sysctl(self._run("sysctl\n/bin/evil\n")))

    def test_rejects_empty_and_failure(self):
        self.assertIsNone(_detect_sysctl(self._run("")))
        self.assertIsNone(_detect_sysctl(self._run("/sbin/sysctl\n", 1)))


# ================= 第 5 批：SSRF 漏 IPv4-mapped IPv6 =================

class TestSsrfIpv4Mapped(unittest.TestCase):
    """第 5 批 P2：::ffff:<IPv4> 映射地址必须按 IPv4 走黑名单。"""

    def test_mapped_private_literals_blocked(self):
        for url in ("http://[::ffff:127.0.0.1]/",
                    "http://[::ffff:10.0.0.1]/",
                    "http://[::ffff:169.254.169.254]/"):
            blocked, _reason = is_blocked_private_url(url)
            self.assertTrue(blocked, url)

    def test_mapped_public_allowed(self):
        blocked, _reason = is_blocked_private_url(
            "http://[::ffff:8.8.8.8]/")
        self.assertFalse(blocked)
        blocked, _reason = is_blocked_private_url(
            "http://[2606:4700:4700::1111]/")
        self.assertFalse(blocked)

    def test_ip_is_blocked_unwraps_mapped(self):
        self.assertTrue(_ip_is_blocked("::ffff:127.0.0.1"))
        self.assertTrue(_ip_is_blocked("::ffff:10.0.0.1"))
        self.assertTrue(_ip_is_blocked("::ffff:192.168.1.1"))
        self.assertFalse(_ip_is_blocked("::ffff:8.8.8.8"))
        # allow_loopback 时映射回环与明文回环同等待遇（放行）。
        self.assertFalse(_ip_is_blocked("::ffff:127.0.0.1",
                                        allow_loopback=True))

    def test_dns_resolved_mapped_blocked(self):
        real_getaddrinfo = socket.getaddrinfo

        def _fake(host, port, *args, **kwargs):
            if host == "mapped.example.com":
                return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "",
                         ("::ffff:127.0.0.1", 0, 0, 0))]
            if host == "mapped-public.example.com":
                return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "",
                         ("::ffff:8.8.8.8", 0, 0, 0))]
            return real_getaddrinfo(host, port, *args, **kwargs)

        with patch("web.security.socket.getaddrinfo",
                   side_effect=_fake):
            blocked, _reason = is_blocked_private_url(
                "http://mapped.example.com/")
            self.assertTrue(blocked)
            blocked, _reason = is_blocked_private_url(
                "http://mapped-public.example.com/")
            self.assertFalse(blocked)

    def test_bark_fallback_unwraps_mapped(self):
        # tgbot/bark.py 的内联兜底（web.security 不可用时）同款处理。
        with self.assertRaises(ValueError):
            bark_mod._resolve_validated_ips_fallback("::ffff:10.0.0.1")
        self.assertEqual(
            bark_mod._resolve_validated_ips_fallback("::ffff:8.8.8.8"),
            ["::ffff:8.8.8.8"])


# ================= 第 5 批：验证码上限与过期清理 =================

class TestCaptchaCapAndCleanup(unittest.TestCase):
    """第 5 批 P2：create 批量清过期 + 全局上限；限流表定期清过期。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, "auth.db")

    def tearDown(self):
        self._tmp.cleanup()

    def _count(self, table):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(
                f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            conn.close()

    def _insert_expired_captchas(self, count):
        """直接插已过期的验证码行（不用 expire_seconds=0 的 create，
        那样下一条 create 会先清掉上一条，永远攒不够数）。"""
        CaptchaStore(db_path=self.db_path).reset()  # 触发建表
        conn = sqlite3.connect(self.db_path)
        try:
            for i in range(count):
                conn.execute(
                    "INSERT INTO captchas (captcha_id, answer, expires)"
                    " VALUES (?,?,?)",
                    (f"expired-{i}", "ABCDE", time.time() - 10))
            conn.commit()
        finally:
            conn.close()

    def test_create_batch_deletes_expired(self):
        self._insert_expired_captchas(3)
        self.assertEqual(self._count("captchas"), 3)
        fresh = CaptchaStore(db_path=self.db_path)
        fresh.create()
        # 3 条过期被批量清掉，只剩新生成的 1 条。
        self.assertEqual(self._count("captchas"), 1)

    def test_create_refuses_when_full(self):
        store = CaptchaStore(db_path=self.db_path, max_stored=2)
        store.create()
        store.create()
        with self.assertRaises(CaptchaStoreFullError):
            store.create()
        self.assertEqual(self._count("captchas"), 2)

    def test_create_clears_expired_before_cap_check(self):
        self._insert_expired_captchas(2)
        # 2 条都已过期：新 create 先清过期再数数，不应报满。
        store = CaptchaStore(db_path=self.db_path, max_stored=2)
        store.create()
        self.assertEqual(self._count("captchas"), 1)

    def test_rate_limiter_check_cleans_stale_rows(self):
        limiter = CaptchaRateLimiter(db_path=self.db_path)
        limiter.cleanup_expired()  # 触发建表
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                "INSERT INTO captcha_rate (client_key, window_start, count)"
                " VALUES (?,?,?)", ("203.0.113.4", time.time() - 3600, 20))
            conn.commit()
        finally:
            conn.close()
        self.assertTrue(limiter.check("9.9.9.9")[0])
        self.assertEqual(self._count("captcha_rate"), 1)

    def test_rate_limiter_cleanup_expired(self):
        limiter = CaptchaRateLimiter(db_path=self.db_path)
        limiter.cleanup_expired()  # 触发建表
        conn = sqlite3.connect(self.db_path)
        try:
            for i, key in enumerate(("1.1.1.1", "2.2.2.2")):
                conn.execute(
                    "INSERT INTO captcha_rate "
                    "(client_key, window_start, count) VALUES (?,?,?)",
                    (key, time.time() - 3600, 1))
            conn.execute(
                "INSERT INTO captcha_rate (client_key, window_start, count)"
                " VALUES (?,?,?)", ("3.3.3.3", time.time(), 1))
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(limiter.cleanup_expired(), 2)
        self.assertEqual(self._count("captcha_rate"), 1)


class TestCaptchaFullReturns503(unittest.TestCase):
    """第 5 批 P2：验证码存储满时取码接口返回 503（不是 500）。"""

    @classmethod
    def setUpClass(cls):
        cls._password = "test-admin-password"
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password(cls._password))
        cls._hash_patcher.start()
        cls._captcha_patcher = patch("web.config.CAPTCHA_ENABLED", True)
        cls._captcha_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()
        cls._captcha_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR",
                                       self._tmp.name)
        self._data_dir_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def test_captcha_full_returns_503(self):
        db_path = os.path.join(self._tmp.name, "auth.db")
        store = CaptchaStore(db_path=db_path, max_stored=1)
        store.create()
        with patch("web.captcha.CAPTCHAS", store):
            resp = self.client.get("/api/auth/captcha")
        self.assertEqual(resp.status_code, 503, resp.text)
        self.assertIn("繁忙", resp.json()["error"])


# ================= 第 5 批：Bark URL 校验下沉到保存层 =================

class TestBarkSaveValidation(unittest.TestCase):
    """第 5 批 P2：save_bark_config 保存前校验最终 URL。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmp.name, "bark.json")

    def tearDown(self):
        self._tmp.cleanup()

    def _cfg(self, url):
        return {"url": url, "key": "K" * 32, "enabled": False,
                "chat_id": None}

    def test_save_public_url_ok(self):
        bark_mod.save_bark_config(
            self._cfg("https://api.day.app/FAKEDEVICEKEY123/"), self.path)
        self.assertEqual(
            bark_mod.load_bark_config(self.path)["url"],
            "https://api.day.app/FAKEDEVICEKEY123/")

    def test_save_empty_url_ok_key_only(self):
        bark_mod.save_bark_config(self._cfg(""), self.path)
        self.assertEqual(bark_mod.load_bark_config(self.path)["url"], "")

    def test_save_private_url_refused_and_not_written(self):
        with self.assertRaises(ValueError):
            bark_mod.save_bark_config(
                self._cfg("http://192.168.1.10/x/"), self.path)
        self.assertFalse(os.path.exists(self.path))

    def test_save_mapped_ipv6_url_refused(self):
        with self.assertRaises(ValueError):
            bark_mod.save_bark_config(
                self._cfg("http://[::ffff:127.0.0.1]/x/"), self.path)
        self.assertFalse(os.path.exists(self.path))

    def test_save_unresolvable_domain_refused_fail_closed(self):
        # 本沙箱 DNS 对任意域名都返回 198.18.x.x 出口地址（见
        # web/security.py 注释），假域名测不出解析失败：直接 mock
        # getaddrinfo 抛错，验 fail-closed 分支。
        with patch("web.security.socket.getaddrinfo",
                   side_effect=socket.gaierror("Name or service not known")):
            with self.assertRaises(ValueError):
                bark_mod.save_bark_config(
                    self._cfg("https://does-not-exist.invalid/x/"),
                    self.path)
        self.assertFalse(os.path.exists(self.path))

    def test_save_non_http_scheme_refused(self):
        with self.assertRaises(ValueError):
            bark_mod.save_bark_config(
                self._cfg("ftp://example.com/x/"), self.path)
        self.assertFalse(os.path.exists(self.path))

    def test_save_refused_leaves_existing_file_unchanged(self):
        bark_mod.save_bark_config(
            self._cfg("https://api.day.app/FAKEDEVICEKEY123/"), self.path)
        before = Path(self.path).read_bytes()
        with self.assertRaises(ValueError):
            bark_mod.save_bark_config(
                self._cfg("http://10.0.0.5/x/"), self.path)
        self.assertEqual(Path(self.path).read_bytes(), before)


class TestBarkSaveValidationWeb(unittest.TestCase):
    """第 5 批 P2：已有 URL 非法时，toggle / 生成 Key / 只提交 Key
    也拒绝落盘（400），不只新 URL 路由校验。"""

    _password = "test-admin-password"
    _bad_url = "http://192.168.1.10/x/"
    _key = "0123456789abcdef0123456789abcdef"

    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password(cls._password))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._cfg_patcher = patch.object(
            bark_mod, "BARK_CONFIG_FILE",
            os.path.join(self._tmp.name, "bark.json"))
        self._cfg_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": self._password})

    def tearDown(self):
        self._cfg_patcher.stop()
        self._tmp.cleanup()

    def _seed_bad_url_directly(self):
        # 绕开 save_bark_config 直接写盘：模拟审计前经 Bot 存下的
        # 旧非法地址（Bot 提交地址以前只查协议头）。
        with open(bark_mod.BARK_CONFIG_FILE, "w",
                  encoding="utf-8") as f:
            json.dump({"url": self._bad_url, "key": self._key,
                       "enabled": False, "chat_id": None}, f)

    def test_toggle_refused_with_bad_stored_url(self):
        self._seed_bad_url_directly()
        resp = self.client.post("/api/bark/toggle",
                                json={"enabled": True})
        self.assertEqual(resp.status_code, 400, resp.text)
        self.assertIn("Bark 地址", resp.json()["error"])

    def test_generate_key_refused_with_bad_stored_url(self):
        self._seed_bad_url_directly()
        resp = self.client.post("/api/bark/generate-key")
        self.assertEqual(resp.status_code, 400, resp.text)

    def test_key_only_config_refused_with_bad_stored_url(self):
        self._seed_bad_url_directly()
        resp = self.client.post("/api/bark/config",
                                json={"key": "A" * 32})
        self.assertEqual(resp.status_code, 400, resp.text)


# ================= 哨兵侦察（2026-01-07）：响应头去重 + CSP 收紧
# ================= + robots.txt + favicon =================

class TestSentinelHeadersAndAssets(unittest.TestCase):
    """哨兵黑盒侦察 bot.136137.xyz（2026-01-07 06:17）：同一响应里
    X-Frame-Options 同时有 DENY 与 SAMEORIGIN、nosniff 重复；
    CSP script-src 含 'unsafe-inline'；robots.txt 与 favicon.ico 404。"""

    _password = "test-admin-password"

    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch(
            "web.config.ADMIN_PASSWORD_HASH",
            hash_password(cls._password))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR",
                                       self._tmp.name)
        self._data_dir_patcher.start()
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)

    def tearDown(self):
        self._data_dir_patcher.stop()
        self._tmp.cleanup()

    def _login(self):
        resp = self.client.post(
            "/api/auth/login",
            json={"username": "admin", "password": self._password})
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_security_headers_appear_once(self):
        resp = self.client.get("/login")
        self.assertEqual(resp.status_code, 200, resp.text)
        headers = resp.headers
        self.assertEqual(headers.get_list("x-frame-options"), ["DENY"])
        self.assertEqual(headers.get_list("x-content-type-options"),
                         ["nosniff"])
        self.assertEqual(headers.get_list("referrer-policy"),
                         ["no-referrer"])

    def test_csp_script_src_has_no_unsafe_inline(self):
        resp = self.client.get("/login")
        csp = resp.headers.get("content-security-policy", "")
        self.assertIn("script-src", csp)
        script_src = csp.split("script-src")[1].split(";")[0]
        self.assertNotIn("'unsafe-inline'", script_src)
        self.assertIn("'self'", script_src)

    def test_no_inline_scripts_in_rendered_pages(self):
        # 登录页（独立模板）与总览页（继承 base.html）都不应再有
        # 内联 <script>：CSP 去掉 'unsafe-inline' 后内联脚本会被拦。
        resp = self.client.get("/login")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertNotIn("<script>", resp.text)
        self.assertNotIn("<script type=", resp.text)
        self._login()
        resp = self.client.get("/overview")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertNotIn("<script>", resp.text)
        self.assertNotIn("<script type=", resp.text)
        # 外联的主题初始化脚本仍在（首屏主题不闪烁）。
        self.assertIn("theme-init.js", resp.text)

    def test_external_loader_scripts_serve(self):
        for name in ("theme-init.js", "clarity-loader.js",
                     "matomo-loader.js"):
            resp = self.client.get(f"/static/js/{name}")
            self.assertEqual(resp.status_code, 200, name)
            self.assertIn("text/javascript", resp.headers["content-type"])
        # loader 文件里仍含真正的加载目标（链路没断：页面只剩 loader
        # 标签，标签 URL 在这里）。
        resp = self.client.get("/static/js/clarity-loader.js")
        self.assertIn("clarity.ms/tag/", resp.text)
        resp = self.client.get("/static/js/matomo-loader.js")
        self.assertIn("matomo.js", resp.text)

    def test_robots_txt(self):
        resp = self.client.get("/robots.txt")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.text, "User-agent: *\nDisallow: /\n")
        # 不暴露任何路径（连 /api/ 前缀都不写）。
        self.assertNotIn("/api", resp.text)

    def test_favicon_ico(self):
        resp = self.client.get("/favicon.ico")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertIn("image/png", resp.headers["content-type"])
        self.assertTrue(resp.content.startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
