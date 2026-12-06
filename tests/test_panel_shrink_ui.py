#!/usr/bin/env python3
"""M_Bot 面板引导卷缩容的两步确认 UI 回归测试。

用 tests/dom_harness.js 跑真实的 i18n.js + app.js + volumes.js
（stub DOM / fetch），覆盖：
  - 缩容按钮只出现在挂载了实例的启动盘行上；
  - 点缩容打开表单、第一步不发任何写请求；
  - 点“下一步”拉只读方案，第二步展示确切方案（备份名/大小、是否删
    备份、安全网说明、新加坡总量），仍不发写请求；
  - 返回/取消重置已确认状态（再点“下一步”会重新拉方案）；
  - 第二步确认提交缩容（confirm=true、delete_backup 透传），任务
    轮询到 done 显示日志与结果；
  - “验证通过后删除备份”默认不勾选，勾选后 plan 与 POST 都带
    delete_backup=true；
  - 实例运行中时方案页提示先停机、确认按钮禁用，不提交。

后端接口的测试在 web/routes/boot_shrink.py 的配套测试里（路由与
后台任务由另一位 agent 负责）；这里只测面板 UI。

运行：python3 -m unittest tests.test_panel_shrink_ui -v

注意：全部占位符，不出现真实 OCID / IP / 租户名。
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
HARNESS = os.path.join(ROOT, "tests", "dom_harness.js")

# Placeholders (no real OCIDs / IPs in tests). 占位符（测试里不出现真实 OCID / IP）。
RUNNING_ID = "ocid1.instance.oc1..testrunning"
STOPPED_ID = "ocid1.instance.oc1..teststopped"
OLD_VOLUME_ID = "ocid1.bootvolume.oc1..testvol100"
NEW_VOLUME_ID = "ocid1.bootvolume.oc1..testvol047"
BACKUP_ID = "ocid1.bootvolumebackup.oc1..testbackup"

PROFILES = {
    "profiles": [
        {"name": "DEFAULT", "displayName": "新加坡",
         "region": "ap-singapore-1",
         "regions": [{"code": "ap-singapore-1", "label": "新加坡",
                      "isHome": True}]},
    ],
    "default": "DEFAULT",
}

HELPER = {"id": RUNNING_ID, "name": "TEST-AMD-01",
          "shape": "VM.Standard.E2.1.Micro", "state": "RUNNING",
          "publicIp": "203.0.113.10"}
TARGET = {"id": STOPPED_ID, "name": "TEST-ARM-01",
          "shape": "VM.Standard.A1.Flex", "state": "STOPPED"}

OLD_VOLUME = {"volumeId": OLD_VOLUME_ID, "displayName": "TEST-VOL-100",
              "sizeInGBs": 100, "vpusPerGB": 10,
              "lifecycleState": "AVAILABLE",
              "instanceId": STOPPED_ID, "instanceName": "TEST-ARM-01"}
NEW_VOLUME = {"volumeId": NEW_VOLUME_ID, "displayName": "TEST-VOL-47",
              "sizeInGBs": 47, "vpusPerGB": 10,
              "lifecycleState": "AVAILABLE"}
BACKUP = {"backupId": BACKUP_ID, "displayName": "TEST-BACKUP-100",
          "bootVolumeId": OLD_VOLUME_ID, "sizeInGBs": 100,
          "lifecycleState": "AVAILABLE", "type": "FULL",
          "timeCreated": "2026-12-05T04:00:00.000Z"}

PLAN = {
    "ok": True, "instance_name": "TEST-ARM-01",
    "instance_state": "STOPPED", "old_size_gb": 100, "new_size_gb": 47,
    "helper_name": "TEST-AMD-01", "backup_name": "TEST-BACKUP-100",
    "backup_state": "AVAILABLE", "backup_size_gb": 100,
    "delete_old_volume": True, "delete_backup": False,
    "backup_note": "备份是安全网，只有开机验证通过后才删，验证没通过不删。",
    "singapore_total_after_gb": 141}

SHRINK_FETCH = {
    "GET /api/profiles": PROFILES,
    "GET /api/volumes": {"volumes": [OLD_VOLUME]},
    "GET /api/volumes/orphans": {"orphans": [NEW_VOLUME]},
    "GET /api/boot-backups": {"backups": [BACKUP]},
    "GET /api/boot-backups/quota": {"paid": False, "count": 1,
                                    "limit": 5, "full": False},
    "GET /api/instances": {"instances": [HELPER, TARGET]},
    "GET /api/instances/" + STOPPED_ID + "/shrink-boot-volume/plan": PLAN,
    "POST /api/instances/" + STOPPED_ID + "/shrink-boot-volume": {
        "ok": True, "instance_id": STOPPED_ID, "task_id": "task-123",
        "message": "启动盘缩容已开始，进度请在任务页查看"},
    "GET /api/tasks/task-123": {"__sequence": [
        {"ok": True, "task": {"status": "running",
                              "logs": ["① 确认 helper 磁盘并检查已用空间…"]}},
        {"ok": True, "task": {
            "status": "done",
            "logs": ["① 确认 helper 磁盘并检查已用空间…",
                     "缩容成功：新盘 …vol047（47GB），"
                     "旧盘 …vol100（已删除，额度已释放）。"],
            "result": {"target_size_gb": 47,
                       "public_ip": "203.0.113.10"}}},
    ]},
}


def run_scenario(scenario):
    """Run one harness scenario, return the parsed JSON output."""
    with tempfile.NamedTemporaryFile("w", suffix=".json",
                                    delete=False) as f:
        json.dump(scenario, f)
        path = f.name
    try:
        out = subprocess.run([NODE, HARNESS, path],
                             capture_output=True, text=True,
                             timeout=60, check=True)
    finally:
        os.unlink(path)
    return json.loads(out.stdout)


def op_results(run, op):
    return [r for r in run["results"] if r["op"] == op]


def op_value(run, op, index=0):
    values = op_results(run, op)
    return values[index]["value"] if values else None


def fetch_calls(run, method=None, part=None):
    calls = run["fetchCalls"]
    if method is not None:
        calls = [c for c in calls if c["method"] == method]
    if part is not None:
        calls = [c for c in calls if part in c["url"]]
    return calls


def open_shrink_steps():
    """打开缩容表单的标准前置步骤：加载、点缩容按钮、等辅助实例下拉填好。"""
    return [
        {"op": "domContentLoaded"},
        {"op": "wait", "ms": 100},
        {"op": "tbodyClick", "tbody": "volume-tbody",
         "act": "shrink", "rowId": OLD_VOLUME_ID},
        {"op": "wait", "ms": 100},
    ]


def pick_all_steps():
    """在表单里选好辅助实例 / 新盘 / 备份（均为第一项）。"""
    return [
        {"op": "setSelect", "id": "shrink-helper", "value": RUNNING_ID},
        {"op": "setSelect", "id": "shrink-new-volume",
         "value": NEW_VOLUME_ID},
        {"op": "setSelect", "id": "shrink-backup", "value": BACKUP_ID},
    ]


class TestShrinkButton(unittest.TestCase):
    """缩容按钮只出现在挂载了实例的启动盘行上。"""

    def test_shrink_button_on_mounted_row_only(self):
        run = run_scenario({
            "page": "volumes",
            "fetch": SHRINK_FETCH,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "read", "id": "volume-tbody",
                       "prop": "innerHTML"},
                      {"op": "read", "id": "orphan-tbody",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        volume_html = op_value(run, "read", 0)
        orphan_html = op_value(run, "read", 1)
        self.assertIn('data-act="shrink"', volume_html)
        self.assertNotIn('data-act="shrink"', orphan_html)
        self.assertEqual(op_value(run, "errors"), [])


class TestShrinkForm(unittest.TestCase):
    """点缩容打开表单：第一步不发任何写请求。"""

    def test_open_form_fills_fields_and_posts_nothing(self):
        run = run_scenario({
            "page": "volumes",
            "fetch": SHRINK_FETCH,
            "steps": open_shrink_steps() + [
                {"op": "read", "id": "shrink-modal", "prop": "hidden"},
                {"op": "read", "id": "shrink-step-form", "prop": "hidden"},
                {"op": "read", "id": "shrink-step-plan", "prop": "hidden"},
                {"op": "read", "id": "shrink-intro",
                 "prop": "textContent"},
                {"op": "read", "id": "shrink-helper", "prop": "innerHTML"},
                {"op": "read", "id": "shrink-new-volume",
                 "prop": "innerHTML"},
                {"op": "read", "id": "shrink-backup", "prop": "innerHTML"},
                {"op": "read", "id": "shrink-target-size",
                 "prop": "value"},
                {"op": "read", "id": "shrink-delete-old",
                 "prop": "checked"},
                {"op": "read", "id": "shrink-delete-backup",
                 "prop": "checked"},
                {"op": "fetchCalls"},
                {"op": "errors"}],
        })
        reads = op_results(run, "read")
        self.assertFalse(reads[0]["value"])   # shrink-modal 打开
        self.assertFalse(reads[1]["value"])   # 表单步骤可见
        self.assertTrue(reads[2]["value"])    # 方案步骤隐藏
        self.assertIn("TEST-ARM-01", reads[3]["value"])
        self.assertIn("TEST-VOL-100", reads[3]["value"])
        self.assertIn("TEST-AMD-01", reads[4]["value"])
        self.assertIn("TEST-VOL-47", reads[5]["value"])
        self.assertIn("TEST-BACKUP-100", reads[6]["value"])
        self.assertEqual(reads[7]["value"], 47)
        self.assertTrue(reads[8]["value"])    # 删旧盘默认勾选
        self.assertFalse(reads[9]["value"])   # 删备份默认不勾选
        self.assertEqual(fetch_calls(run, method="POST"), [])
        self.assertEqual(op_value(run, "errors"), [])


class TestShrinkPlan(unittest.TestCase):
    """第一步“下一步”拉只读方案，第二步展示确切方案，仍不发写请求。"""

    def test_plan_step_shows_exact_plan_and_posts_nothing(self):
        run = run_scenario({
            "page": "volumes",
            "fetch": SHRINK_FETCH,
            "steps": open_shrink_steps() + pick_all_steps() + [
                {"op": "fireClick", "id": "btn-shrink-plan"},
                {"op": "wait", "ms": 100},
                {"op": "read", "id": "shrink-step-plan", "prop": "hidden"},
                {"op": "read", "id": "shrink-step-form", "prop": "hidden"},
                {"op": "read", "id": "shrink-plan-body",
                 "prop": "innerHTML"},
                {"op": "read", "id": "btn-shrink-confirm",
                 "prop": "disabled"},
                {"op": "fetchCalls"},
                {"op": "errors"}],
        })
        reads = op_results(run, "read")
        self.assertFalse(reads[0]["value"])   # 方案步骤可见
        self.assertTrue(reads[1]["value"])    # 表单步骤隐藏
        plan_html = reads[2]["value"]
        self.assertIn("TEST-ARM-01", plan_html)
        self.assertIn("100 GB → 47 GB", plan_html)
        self.assertIn("TEST-AMD-01", plan_html)
        self.assertIn("TEST-BACKUP-100", plan_html)
        self.assertIn("100 GB", plan_html)
        self.assertIn("141 GB", plan_html)
        self.assertIn("保留", plan_html)
        self.assertIn("备份是安全网", plan_html)
        self.assertFalse(reads[3]["value"])   # 已停机，确认按钮可用
        gets = fetch_calls(run, method="GET", part="shrink-boot-volume/plan")
        self.assertEqual(len(gets), 1)
        self.assertIn("delete_backup=false", gets[0]["url"])
        self.assertIn("delete_old_volume=true", gets[0]["url"])
        self.assertIn("target_size_gb=47", gets[0]["url"])
        self.assertEqual(fetch_calls(run, method="POST"), [])
        self.assertEqual(op_value(run, "errors"), [])

    def test_back_resets_armed_state_and_refetches_plan(self):
        run = run_scenario({
            "page": "volumes",
            "fetch": SHRINK_FETCH,
            "steps": open_shrink_steps() + pick_all_steps() + [
                {"op": "fireClick", "id": "btn-shrink-plan"},
                {"op": "wait", "ms": 100},
                {"op": "fireClick", "id": "btn-shrink-back"},
                {"op": "read", "id": "shrink-step-form", "prop": "hidden"},
                {"op": "read", "id": "shrink-step-plan", "prop": "hidden"},
                {"op": "fireClick", "id": "btn-shrink-plan"},
                {"op": "wait", "ms": 100},
                {"op": "fetchCalls"},
                {"op": "errors"}],
        })
        reads = op_results(run, "read")
        self.assertFalse(reads[0]["value"])   # 返回后表单可见
        self.assertTrue(reads[1]["value"])    # 方案已重置隐藏
        gets = fetch_calls(run, method="GET", part="shrink-boot-volume/plan")
        self.assertEqual(len(gets), 2)        # 再点“下一步”重新拉方案
        self.assertEqual(op_value(run, "errors"), [])

    def test_running_instance_plan_disables_confirm(self):
        fetch = dict(SHRINK_FETCH)
        running_plan = dict(PLAN, instance_state="RUNNING")
        fetch["GET /api/instances/" + STOPPED_ID
              + "/shrink-boot-volume/plan"] = running_plan
        run = run_scenario({
            "page": "volumes",
            "fetch": fetch,
            "steps": open_shrink_steps() + pick_all_steps() + [
                {"op": "fireClick", "id": "btn-shrink-plan"},
                {"op": "wait", "ms": 100},
                {"op": "read", "id": "shrink-plan-body",
                 "prop": "innerHTML"},
                {"op": "read", "id": "btn-shrink-confirm",
                 "prop": "disabled"},
                {"op": "fireClick", "id": "btn-shrink-confirm"},
                {"op": "wait", "ms": 100},
                {"op": "fetchCalls"},
                {"op": "errors"}],
        })
        reads = op_results(run, "read")
        self.assertIn("请先停止实例", reads[0]["value"])
        self.assertTrue(reads[1]["value"])    # 确认按钮禁用
        self.assertEqual(fetch_calls(run, method="POST"), [])
        self.assertEqual(op_value(run, "errors"), [])


class TestShrinkSubmit(unittest.TestCase):
    """第二步确认提交缩容，任务轮询到 done 显示日志与结果。"""

    def test_confirm_posts_and_polls_to_done(self):
        run = run_scenario({
            "page": "volumes",
            "fetch": SHRINK_FETCH,
            "steps": open_shrink_steps() + pick_all_steps() + [
                {"op": "fireClick", "id": "btn-shrink-plan"},
                {"op": "wait", "ms": 100},
                {"op": "fireClick", "id": "btn-shrink-confirm"},
                {"op": "wait", "ms": 100},
                {"op": "read", "id": "shrink-task-id",
                 "prop": "textContent"},
                {"op": "read", "id": "shrink-task-logs",
                 "prop": "textContent"},
                {"op": "wait", "ms": 3200},
                {"op": "read", "id": "shrink-task-logs",
                 "prop": "textContent"},
                {"op": "read", "id": "shrink-task-result",
                 "prop": "textContent"},
                {"op": "fetchCalls"},
                {"op": "toasts"},
                {"op": "errors"}],
        })
        reads = op_results(run, "read")
        self.assertEqual(reads[0]["value"], "task-123")
        self.assertIn("确认 helper 磁盘", reads[1]["value"])
        self.assertIn("缩容成功", reads[2]["value"])
        self.assertIn("缩容完成", reads[3]["value"])
        posts = fetch_calls(run, method="POST",
                            part="shrink-boot-volume")
        self.assertEqual(len(posts), 1)
        body = posts[0]["body"]
        self.assertTrue(body["confirm"])
        self.assertEqual(body["target_size_gb"], 47)
        self.assertEqual(body["new_boot_volume_id"], NEW_VOLUME_ID)
        self.assertEqual(body["old_boot_volume_id"], OLD_VOLUME_ID)
        self.assertEqual(body["backup_id"], BACKUP_ID)
        self.assertEqual(body["helper_instance_id"], RUNNING_ID)
        self.assertTrue(body["delete_old_volume"])
        self.assertFalse(body["delete_backup"])
        task_gets = fetch_calls(run, method="GET", part="/api/tasks/")
        self.assertEqual(len(task_gets), 2)   # running -> done 两次轮询
        toasts = op_value(run, "toasts")
        self.assertTrue(any(t["cls"].endswith("success") for t in toasts))
        self.assertEqual(op_value(run, "errors"), [])

    def test_delete_backup_checked_flows_to_plan_and_post(self):
        run = run_scenario({
            "page": "volumes",
            "fetch": SHRINK_FETCH,
            "steps": open_shrink_steps() + [
                {"op": "setChecked", "id": "shrink-delete-backup",
                 "value": True},
            ] + pick_all_steps() + [
                {"op": "fireClick", "id": "btn-shrink-plan"},
                {"op": "wait", "ms": 100},
                {"op": "read", "id": "shrink-plan-body",
                 "prop": "innerHTML"},
                {"op": "fireClick", "id": "btn-shrink-confirm"},
                {"op": "wait", "ms": 100},
                {"op": "fetchCalls"},
                {"op": "errors"}],
        })
        plan_html = op_value(run, "read", 0)
        self.assertIn("验证通过后删除", plan_html)
        gets = fetch_calls(run, method="GET", part="shrink-boot-volume/plan")
        self.assertEqual(len(gets), 1)
        self.assertIn("delete_backup=true", gets[0]["url"])
        posts = fetch_calls(run, method="POST",
                            part="shrink-boot-volume")
        self.assertEqual(len(posts), 1)
        self.assertTrue(posts[0]["body"]["delete_backup"])
        self.assertEqual(op_value(run, "errors"), [])

    def test_submit_409_shows_already_running(self):
        fetch = dict(SHRINK_FETCH)
        fetch["POST /api/instances/" + STOPPED_ID
              + "/shrink-boot-volume"] = {
            "__status": 409,
            "__body": {"ok": False, "error": "这台实例正在缩容，请等它完成后再试。"}}
        run = run_scenario({
            "page": "volumes",
            "fetch": fetch,
            "steps": open_shrink_steps() + pick_all_steps() + [
                {"op": "fireClick", "id": "btn-shrink-plan"},
                {"op": "wait", "ms": 100},
                {"op": "fireClick", "id": "btn-shrink-confirm"},
                {"op": "wait", "ms": 100},
                {"op": "read", "id": "shrink-step-plan", "prop": "hidden"},
                {"op": "toasts"},
                {"op": "errors"}],
        })
        reads = op_results(run, "read")
        self.assertFalse(reads[0]["value"])   # 409 后仍留在方案步骤
        toasts = op_value(run, "toasts")
        self.assertTrue(any("已有缩容任务在进行" in t["text"]
                            for t in toasts))
        self.assertEqual(op_value(run, "errors"), [])


if __name__ == "__main__":
    unittest.main()
