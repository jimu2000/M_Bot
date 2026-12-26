#!/usr/bin/env python3
"""菜单卡顿优化一批的测试：任务摘要/静态缓存+gzip/云报告复用/
TG 占位/OCI 缓存预热淘汰与负缓存。

覆盖：
  - A：task_store.summary_records（去 logs/result、limit+运行中全回、
    last_message）、mtime 缓存（文件没变不重解析、变了重读）、
    GET /api/tasks 摘要 + GET /api/tasks/{id} 全量。
  - B：?v=<哈希> 静态 immutable 长缓存、无哈希 no-cache、gzip。
  - C：handle_volumes/handle_cost 先占位 edit 查询中、结果就地
    edit；handle_cost 多账号并行（限 3 路、保序）。
  - D：cloudreport.summarize_profile 走 resolve_profile +
    cached_raw_* 共享缓存，a1/e2 传 instances= 复用同一份 raw。
  - F：oci_cache 预热 idle 淘汰、VNIC 单台失败负缓存退避。
"""

import asyncio
import json
import os
import secrets
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from tgbot import config as bot_config
from tgbot import task_store
import tgbot.handlers_extra as he
from web import oci_cache
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import cloudreport

TEST_PASSWORD = secrets.token_urlsafe(18)
TEST_USER_ID = 123456


def _record(task_id, status="done", logs=None, result=None, **extra):
    record = {"id": task_id, "kind": "grab", "status": status,
              "detail": "详情-%s" % task_id, "label": "任务-%s" % task_id,
              "logs": logs if logs is not None else ["日志1", "日志2"],
              "result": result, "created_at": 1700000000.0,
              "origin": "web", "cancel_requested": False}
    record.update(extra)
    return record


class TestTaskSummary(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "tasks.json")

    def test_summary_drops_big_fields_keeps_last_message(self):
        task_store._write_records_unlocked(self.path, [
            _record("web-g1", logs=["第一行", "最后一行"],
                    result={"big": "x" * 10000},
                    grab_spec={"secret": "nope"})])
        summaries, total = task_store.summary_records(self.path)
        self.assertEqual(total, 1)
        summary = summaries[0]
        self.assertNotIn("logs", summary)
        self.assertNotIn("result", summary)
        self.assertNotIn("grab_spec", summary)
        self.assertEqual(summary["last_message"], "最后一行")
        self.assertEqual(summary["message"], "最后一行")
        self.assertEqual(summary["log_count"], 2)
        self.assertTrue(summary["has_result"])
        self.assertEqual(summary["status"], "done")
        self.assertEqual(summary["label"], "任务-web-g1")

    def test_limit_recent_plus_all_running(self):
        records = [_record("web-g%d" % i) for i in range(10)]
        records[0]["status"] = "running"   # 最老的运行中不能被挤掉
        records[1]["status"] = "pending"
        task_store._write_records_unlocked(self.path, records)
        summaries, total = task_store.summary_records(self.path, limit=3)
        self.assertEqual(total, 10)
        ids = [s["id"] for s in summaries]
        self.assertEqual(ids, ["web-g0", "web-g1",
                               "web-g7", "web-g8", "web-g9"])

    def test_mtime_cache_skips_reparse_until_file_changes(self):
        task_store._write_records_unlocked(
            self.path, [_record("web-g1", detail="旧详情")])
        first = task_store.load_records(self.path)
        self.assertEqual(first[0]["detail"], "旧详情")
        # 原地改文件但恢复 mtime 且保持同大小：签名不变 -> 用缓存。
        stat = os.stat(self.path)
        with open(self.path, encoding="utf-8") as f:
            content = f.read()
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(content.replace("旧详情", "新详情"))
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertEqual(task_store.load_records(self.path)[0]["detail"],
                         "旧详情")
        # mtime 变了 -> 重读新内容。
        os.utime(self.path, ns=(stat.st_atime_ns,
                                stat.st_mtime_ns + 1_000_000))
        self.assertEqual(task_store.load_records(self.path)[0]["detail"],
                         "新详情")

    def test_cached_records_not_polluted_by_caller_mutation(self):
        task_store._write_records_unlocked(self.path, [_record("web-g1")])
        loaded = task_store.load_records(self.path)
        loaded[0]["logs"].append("污染")
        loaded[0]["status"] = "failed"
        again = task_store.load_records(self.path)
        self.assertEqual(again[0]["logs"], ["日志1", "日志2"])
        self.assertEqual(again[0]["status"], "done")


class _AppTestCase(unittest.TestCase):
    """建 app + 登录的公共基类（静态/任务接口共用）。"""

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
        self.addCleanup(self._tmp.cleanup)
        self._data_dir_patcher = patch("web.config.DATA_DIR",
                                       self._tmp.name)
        self._data_dir_patcher.start()
        self.addCleanup(self._data_dir_patcher.stop)
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})
        csrf = self.client.get("/api/auth/csrf-token").json()
        if csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = csrf["csrfToken"]


class TestTasksApiSummary(_AppTestCase):
    def test_list_summary_detail_full(self):
        path = os.path.join(self._tmp.name, "tasks.json")
        task_store._write_records_unlocked(path, [
            _record("web-g%d" % i, logs=["行"] * 50,
                    result={"data": "y" * 5000}) for i in range(5)])
        resp = self.client.get("/api/tasks?limit=2")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["total"], 5)
        self.assertEqual(len(body["tasks"]), 2)
        self.assertNotIn("logs", body["tasks"][0])
        self.assertNotIn("result", body["tasks"][0])
        # 详情保持全量。
        detail = self.client.get("/api/tasks/web-g4")
        self.assertEqual(detail.status_code, 200)
        task = detail.json()["task"]
        self.assertEqual(len(task["logs"]), 50)
        self.assertIn("result", task)


class TestStaticCacheAndGzip(_AppTestCase):
    def test_hashed_asset_immutable_unhashed_no_cache(self):
        from web.routes.pages import ASSET_VERSION
        hashed = self.client.get(
            "/static/js/tasks.js?v=%s" % ASSET_VERSION)
        self.assertEqual(hashed.status_code, 200)
        self.assertEqual(hashed.headers.get("cache-control"),
                         "public, max-age=31536000, immutable")
        plain = self.client.get("/static/js/tasks.js")
        self.assertEqual(plain.headers.get("cache-control"), "no-cache")
        # ?v= 不是哈希形态不给长缓存（防 ?v=1 钉死旧文件一年）。
        fake = self.client.get("/static/js/tasks.js?v=1")
        self.assertEqual(fake.headers.get("cache-control"), "no-cache")
        # 形态像哈希但不是当前内容哈希也不给（防伪造 ?v= 投毒
        # immutable 缓存一年，审计回归）。
        forged = self.client.get("/static/js/tasks.js?v=abcdef123456")
        self.assertEqual(forged.headers.get("cache-control"), "no-cache")

    def test_gzip_for_large_asset(self):
        resp = self.client.get(
            "/static/js/i18n.js?v=abcdef123456",
            headers={"Accept-Encoding": "gzip"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("content-encoding"), "gzip")
        # httpx 已自动解压，正文仍是完整 JS。
        self.assertGreater(len(resp.content), 100000)


class TestCloudReportReuse(unittest.TestCase):
    def test_summarize_uses_shared_cache_and_reuses_instances(self):
        raw_instances = [
            {"id": "ocid1.instance.a", "display-name": "a",
             "shape": "VM.Standard.A1.Flex", "lifecycle-state": "RUNNING",
             "time-created": "2026-11-26T00:00:00Z",
             "shape-config": {"ocpus": 1, "memory-in-gbs": 6}}]
        raw_volumes = [
            {"id": "ocid1.bootvolume.a", "display-name": "boot-a",
             "size-in-gbs": 47, "lifecycle-state": "AVAILABLE",
             "availability-domain": "AD-1",
             "time-created": "2026-11-26T00:00:00Z"}]
        cli = MagicMock()
        cli.profile = "DEFAULT"
        cli.region = "ap-singapore-1"
        profiles = {"DEFAULT": {"region": "ap-singapore-1",
                                "compartment_id": "ocid1.tenancy.x"}}
        with patch("web.config.PROFILES", profiles), \
                patch.object(cloudreport, "resolve_profile",
                             return_value=(cli, "ocid1.tenancy.x")) as m_res, \
                patch.object(cloudreport, "cached_raw_instances",
                             return_value=raw_instances) as m_insts, \
                patch.object(cloudreport, "cached_raw_boot_volumes",
                             return_value=raw_volumes) as m_vols, \
                patch.object(cloudreport, "get_a1_usage",
                             return_value={"ocpu_used": 1, "ocpu_limit": 4,
                                           "memory_used_gb": 6,
                                           "memory_limit_gb": 24}) as m_a1, \
                patch.object(cloudreport, "get_e2_usage",
                             return_value={"count": 0,
                                           "limit": 2}) as m_e2:
            group = cloudreport.summarize_profile("DEFAULT")
        m_res.assert_called_once_with("DEFAULT")
        m_insts.assert_called_once_with(cli, "ocid1.tenancy.x",
                                        refresh=False)
        m_vols.assert_called_once_with(cli, "ocid1.tenancy.x",
                                       refresh=False)
        # a1/e2 吃同一份 raw instances，不再各查一次实例列表。
        self.assertIs(m_a1.call_args.kwargs["instances"], raw_instances)
        self.assertIs(m_e2.call_args.kwargs["instances"], raw_instances)
        self.assertEqual(group["instances"]["total"], 1)
        self.assertEqual(group["volumes"], {"count": 1, "totalGB": 47})


def _make_update(callback_data="o:volumes"):
    update = MagicMock()
    update.effective_user.id = TEST_USER_ID
    update.effective_chat.id = 654321
    update.effective_message = MagicMock()
    update.effective_message.reply_text = AsyncMock()
    query = MagicMock()
    query.data = callback_data
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.message = MagicMock()
    query.message.message_id = 777
    query.message.text = "菜单"
    query.message.reply_markup = None
    update.callback_query = query
    return update


def _make_context():
    context = MagicMock()
    context.user_data = {}
    context.bot_data = {}
    context.bot = MagicMock()
    context.bot.send_message = AsyncMock()
    context.bot.delete_message = AsyncMock()
    return context


def _edit_texts(update):
    return [call.args[0] for call in
            update.callback_query.edit_message_text.await_args_list]


class TestTgLoadingPlaceholder(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        allowed = patch.object(bot_config, "ALLOWED_USER_IDS",
                               {TEST_USER_ID})
        allowed.start()
        self.addCleanup(allowed.stop)

    async def test_volumes_placeholder_then_result_edit(self):
        volumes = [{"id": "ocid1.bootvolume.v1", "display-name": "boot-a",
                    "size-in-gbs": 50, "lifecycle-state": "AVAILABLE",
                    "availability-domain": "AD-1"}]
        update = _make_update("o:volumes")
        context = _make_context()
        with patch.object(he, "list_boot_volumes", return_value=volumes), \
                patch.object(he, "list_orphan_boot_volumes",
                             return_value=[]), \
                patch.object(he, "total_boot_volume_gb", return_value=50):
            await he.handle_volumes(update, context)
        update.callback_query.answer.assert_awaited()
        texts = _edit_texts(update)
        self.assertGreaterEqual(len(texts), 2)
        self.assertIn("查询", texts[0])          # 先占位
        self.assertIn("可用 1 块", texts[-1])     # 结果就地 edit
        update.effective_message.reply_text.assert_not_awaited()

    async def test_cost_parallel_and_placeholder(self):
        profiles = {
            name: {"region": "ap-singapore-1",
                   "compartment_id": "ocid1.tenancy.%s" % name}
            for name in ("DEFAULT", "ACCOUNT2", "ACCOUNT3")}

        def _slow_fetch(cli, compartment_id, granularity):
            time.sleep(0.3)
            return [{"computed-amount": "1.00", "currency": "SGD"}]

        update = _make_update("o:cost")
        context = _make_context()
        start = time.monotonic()
        with patch.object(bot_config, "PROFILES", profiles), \
                patch.object(he, "get_profile_region_counts",
                             return_value={}), \
                patch.object(bot_config, "get_oci_client",
                             return_value=MagicMock()), \
                patch.object(he, "fetch_usage_summary",
                             side_effect=_slow_fetch):
            await he.handle_cost(update, context)
        elapsed = time.monotonic() - start
        # 3 账号各 0.3s：串行 0.9s，并行（限 3 路）远小于串行。
        self.assertLess(elapsed, 0.75, "耗时 %.2fs，疑似串行" % elapsed)
        texts = _edit_texts(update)
        self.assertIn("查询", texts[0])
        self.assertIn("合计：3.00 SGD", texts[-1])


class _FakeCli:
    def __init__(self):
        self.profile = "DEFAULT"
        self.region = "ap-singapore-1"
        self.list_instances_calls = 0
        self.get_vnic_ids = []

    def sdk_list_instances(self, compartment_id):
        self.list_instances_calls += 1
        return [{"id": "ocid1.instance.a"}]

    def sdk_list_vnic_attachments(self, compartment_id):
        return [{"instance-id": "ocid1.instance.a",
                 "vnic-id": "ocid1.vnic.ok"},
                {"instance-id": "ocid1.instance.a",
                 "vnic-id": "ocid1.vnic.denied"}]

    def sdk_get_vnic(self, vnic_id):
        self.get_vnic_ids.append(vnic_id)
        if vnic_id.endswith("denied"):
            raise RuntimeError("NotAuthorizedOrNotFound")
        return {"is-primary": True, "public-ip": "203.0.113.10"}


class TestOciCacheEvictionAndNegative(unittest.TestCase):
    def setUp(self):
        oci_cache.clear_oci_cache()
        self.addCleanup(oci_cache.clear_oci_cache)

    def test_prewarm_evicts_idle_entry(self):
        cli = _FakeCli()
        oci_cache.cached_raw_instances(cli, "ocid1.compartment.x")
        key = ("DEFAULT", "ap-singapore-1", "ocid1.compartment.x",
               "instances")
        with oci_cache._CACHE_LOCK:
            entry = oci_cache._CACHE[key]
            entry["expires"] = time.monotonic() + 1
            entry["last_access"] = (
                time.monotonic()
                - oci_cache.OCI_CACHE_PREWARM_IDLE_SECONDS - 1)
        self.assertEqual(oci_cache._prewarm_once(), 0)
        self.assertNotIn(key, oci_cache._CACHE)
        self.assertEqual(cli.list_instances_calls, 1)

    def test_vnic_failure_negative_cache(self):
        cli = _FakeCli()
        mapping = oci_cache.cached_vnic_public_ips(
            cli, "ocid1.compartment.x")
        self.assertIsNone(mapping["ocid1.vnic.denied"]["public-ip"])
        self.assertEqual(cli.get_vnic_ids.count("ocid1.vnic.denied"), 1)
        # 过期后普通刷新：denied 在负缓存退避期内跳过，不重打；
        # ok 正常重查。手动 refresh=True 则绕过负缓存重试 denied。
        key = ("DEFAULT", "ap-singapore-1", "ocid1.compartment.x",
               "vnic_public_ips")
        with oci_cache._CACHE_LOCK:
            oci_cache._CACHE[key]["expires"] = time.monotonic() - 1
        oci_cache.cached_vnic_public_ips(cli, "ocid1.compartment.x")
        self.assertEqual(cli.get_vnic_ids.count("ocid1.vnic.denied"), 1)
        self.assertEqual(cli.get_vnic_ids.count("ocid1.vnic.ok"), 2)
        oci_cache.cached_vnic_public_ips(cli, "ocid1.compartment.x",
                                         refresh=True)
        self.assertEqual(cli.get_vnic_ids.count("ocid1.vnic.denied"), 2)


class TestAuditRegressions(unittest.TestCase):
    """2026-12-26 安全审计回归：嵌套污染/label 截断/脱敏/旧值上限。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "tasks.json")
        oci_cache.clear_oci_cache()
        self.addCleanup(oci_cache.clear_oci_cache)

    def test_nested_mutation_does_not_pollute_cache(self):
        task_store._write_records_unlocked(self.path, [
            _record("web-g1", result={"nested": {"v": 1}},
                    grab_spec={"secret": "s"})])
        loaded = task_store.load_records(self.path)
        loaded[0]["result"]["nested"]["v"] = 999
        loaded[0]["grab_spec"]["secret"] = "pwn"
        again = task_store.load_records(self.path)
        self.assertEqual(again[0]["result"], {"nested": {"v": 1}})
        self.assertEqual(again[0]["grab_spec"], {"secret": "s"})

    def test_summary_label_truncated_and_bearer_ipv6_redacted(self):
        record = _record(
            "web-g1", label="L" * 100000,
            logs=["Authorization: Bearer abcdefghij0123456789 "
                  "from 2400:3200::1 at 12:34:56"])
        summary = task_store.summary_record(record)
        self.assertLessEqual(len(summary["label"]), 500)
        self.assertNotIn("abcdefghij0123456789", summary["message"])
        self.assertNotIn("2400:3200::1", summary["message"])
        self.assertIn("12:34:56", summary["message"])

    def test_negative_cache_stale_value_has_age_cap(self):
        cli = _FakeCli()
        oci_cache.cached_raw_instances(cli, "ocid1.compartment.x")
        key = ("DEFAULT", "ap-singapore-1", "ocid1.compartment.x",
               "instances")
        with oci_cache._CACHE_LOCK:
            # 旧值已过期远超容忍上限 + 负缓存退避中：抛错不返旧值。
            oci_cache._CACHE[key]["expires"] = (
                time.monotonic()
                - oci_cache.OCI_CACHE_NEGATIVE_MAX_SECONDS - 60)
            oci_cache._CACHE[key]["negative_until"] = (
                time.monotonic() + 60)
            oci_cache._CACHE[key]["error"] = RuntimeError("OCI down")
        with self.assertRaises(RuntimeError):
            oci_cache.cached_raw_instances(cli, "ocid1.compartment.x")


if __name__ == "__main__":
    unittest.main()
