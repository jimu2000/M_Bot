#!/usr/bin/env python3
"""M_Bot 面板 7 个 UI bug 修复的回归测试（2026-11-28 卸盘救机时浏览器实测发现）。

用 tests/dom_harness.js 跑真实的 i18n.js + app.js + 页面脚本（stub
DOM / fetch），覆盖 bug 1（停止按钮与状态码文案）、bug 2（详情立即
反馈）、bug 4（启动卷备份按钮静默失效）、bug 5（备份 ID 列与复制）、
bug 6（下拉选项直接点）、bug 7（实例/启动盘页并行加载与轻量 CPU 接口）。
后端接口的测试在 test_web_boot_backup.py、test_web_boot_backup_instance.py
（备份名字/类型透传、增量满额 400）与 test_web_api.py::TestCpuModelApi
（GET /api/instances/cpu-models）。

运行：python3 -m unittest tests.test_panel_ui_fixes -v

注意：全部占位符，不出现真实 OCID / IP / 租户名。
"""

import json
import os
import re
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
VOLUME_ID = "ocid1.bootvolume.oc1..testvol001"
BACKUP_ID = "ocid1.bootvolumebackup.oc1..testabcdef123456"

PROFILES = {
    "profiles": [
        {"name": "DEFAULT", "displayName": "新加坡",
         "region": "ap-singapore-1",
         "regions": [{"code": "ap-singapore-1", "label": "新加坡",
                      "isHome": True}]},
        {"name": "ACCOUNT2", "displayName": "圣何塞",
         "region": "us-sanjose-1",
         "regions": [{"code": "us-sanjose-1", "label": "圣何塞",
                      "isHome": True}]},
    ],
    "default": "DEFAULT",
}

INSTANCES = [
    {"id": RUNNING_ID, "display-name": "TEST-AMD-01",
     "shape": "VM.Standard.E2.1.Micro", "lifecycle-state": "RUNNING",
     "shape-config": {"ocpus": 1, "memory-in-gbs": 1},
     "time-created": "2026-11-28T00:00:00.000Z"},
    {"id": STOPPED_ID, "display-name": "TEST-ARM-01",
     "shape": "VM.Standard.A1.Flex", "lifecycle-state": "STOPPED",
     "shape-config": {"ocpus": 1, "memory-in-gbs": 6},
     "time-created": "2026-11-28T01:00:00.000Z"},
]

# The volume record carries ONLY volumeId (no dual-written id): that is
# exactly the shape that made findVolume miss and the backup button do
# nothing. 卷记录只有 volumeId、没有双写 id：正是让 findVolume 查不到、
# 备份按钮静默无反应的那种形状。
VOLUME = {"volumeId": VOLUME_ID, "displayName": "TEST-VOL-01",
          "sizeInGBs": 50, "vpusPerGB": 10,
          "lifecycleState": "AVAILABLE",
          "instanceId": RUNNING_ID, "instanceName": "TEST-AMD-01"}

BACKUP = {"backupId": BACKUP_ID, "displayName": "TEST-BACKUP-01",
          "bootVolumeId": VOLUME_ID, "sizeInGBs": 50,
          "lifecycleState": "AVAILABLE", "type": "FULL",
          "timeCreated": "2026-11-28T04:00:00.000Z"}

INSTANCE_DETAIL = {
    "instance": {"id": RUNNING_ID, "display-name": "TEST-AMD-01",
                 "shape": "VM.Standard.E2.1.Micro",
                 "lifecycle-state": "RUNNING",
                 "shape-config": {"ocpus": 1, "memory-in-gbs": 1},
                 "availability-domain": "AD-1",
                 "time-created": "2026-11-28T00:00:00.000Z"},
    "cpu_model": None,
    "public_ip": "203.0.113.10",
    "private_ip": "10.0.0.5",
    "ipv6_addresses": [],
    "boot_volume_size_gbs": 50,
    "boot_volume_vpus_per_gb": 10,
}

# Fake serial-console connection string (placeholder OCIDs only).
# 串行控制台连接命令（占位 OCID）。
CONSOLE_CONNECTION_STRING = (
    "ssh -o ProxyCommand='ssh -W %h:%p -p 443 "
    "ocid1.instanceconsoleconnection.oc1..testconn@"
    "instance-console.ap-singapore-1.oci.oraclecloud.com' "
    "ocid1.instance.oc1..testrunning")

INSTANCES_FETCH = {
    "GET /api/profiles": PROFILES,
    "GET /api/instances": {"instances": INSTANCES},
    "GET /api/volumes": {"volumes": []},
}

VOLUMES_FETCH = {
    "GET /api/profiles": PROFILES,
    "GET /api/volumes": {"volumes": [VOLUME]},
    "GET /api/volumes/orphans": {"orphans": []},
    "GET /api/boot-backups": {"backups": [BACKUP]},
    "GET /api/boot-backups/quota": {"paid": False, "count": 1,
                                    "limit": 5, "full": False},
    "POST /api/boot-backups": {
        "ok": True,
        "backup": {"backupId": "ocid1.bootvolumebackup.oc1..testnew001",
                   "displayName": "my-vol-backup",
                   "lifecycle-state": "CREATING"},
        "count": 2, "limit": 5},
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


class TestBug1StopButtonAndStateCodes(unittest.TestCase):
    """Bug 1：停止按钮文案“关机”→“停止/Stop”，状态文案中文翻译→OCI 原始码。"""

    def test_zh_stop_button_and_raw_state_codes(self):
        run = run_scenario({
            "page": "instances",
            "fetch": INSTANCES_FETCH,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        grid = op_value(run, "read")
        self.assertIn("停止", grid)
        self.assertIn("STOPPED", grid)
        self.assertIn("RUNNING", grid)
        self.assertNotIn("关机", grid)
        self.assertNotIn("停止中", grid)
        self.assertNotIn("已停止", grid)
        self.assertNotIn("运行中", grid)
        self.assertEqual(op_value(run, "errors"), [])

    def test_en_stop_button_and_raw_state_codes(self):
        run = run_scenario({
            "page": "instances",
            "seedStorage": {"mbot-lang": "en"},
            "fetch": INSTANCES_FETCH,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        grid = op_value(run, "read")
        self.assertIn("Stop", grid)
        self.assertIn("STOPPED", grid)
        self.assertIn("RUNNING", grid)
        self.assertNotIn("关机", grid)
        self.assertNotIn("停止", grid)
        self.assertNotIn("停止中", grid)
        self.assertNotIn("已停止", grid)
        self.assertNotIn("运行中", grid)
        self.assertEqual(op_value(run, "errors"), [])


class TestBug2DetailOpensImmediately(unittest.TestCase):
    """Bug 2：点实例名立即开弹窗填“加载中…”，不等详情接口回来。"""

    def test_detail_modal_opens_before_fetch_returns(self):
        fetch = dict(INSTANCES_FETCH)
        fetch["GET /api/instances/" + RUNNING_ID] = dict(
            INSTANCE_DETAIL, __delay=400)
        run = run_scenario({
            "page": "instances",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "detail", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "read", "id": "detail-modal",
                       "prop": "hidden"},
                      {"op": "read", "id": "detail-name",
                       "prop": "textContent"},
                      {"op": "read", "id": "detail-state",
                       "prop": "textContent"},
                      {"op": "wait", "ms": 600},
                      {"op": "read", "id": "detail-state",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        reads = op_results(run, "read")
        # Immediately after the click (detail fetch still in flight):
        # the modal is already open with the name and a loading state.
        # 点完立即（详情接口还在飞）：弹窗已打开，有名字、状态是加载中。
        self.assertFalse(reads[0]["value"])
        self.assertEqual(reads[1]["value"], "TEST-AMD-01")
        self.assertEqual(reads[2]["value"], "加载中…")
        # Once the detail fetch returns, the state badge shows the raw code.
        # 接口回来后状态徽标显示原始码。
        self.assertIn("RUNNING", reads[3]["value"])
        self.assertEqual(op_value(run, "errors"), [])


class TestDetailRootPassword(unittest.TestCase):
    """v2.24.0：实例详情“SSH连接密码”行——默认隐藏、点击复制；没存密码时显示“填写密码可以直连SSH”。"""

    def _fetch(self, password_response):
        fetch = dict(INSTANCES_FETCH)
        fetch["GET /api/instances/" + RUNNING_ID] = INSTANCE_DETAIL
        fetch["GET /api/instances/" + RUNNING_ID + "/password"] = \
            password_response
        return fetch

    def _open_detail_steps(self):
        return [{"op": "domContentLoaded"},
                {"op": "wait", "ms": 100},
                {"op": "tbodyClick", "tbody": "instance-grid",
                 "act": "detail", "rowId": RUNNING_ID,
                 "rowAttr": "data-instance-id"},
                {"op": "wait", "ms": 150},
                {"op": "read", "id": "detail-root-password",
                 "prop": "textContent"},
                {"op": "fireClick", "id": "detail-root-password"},
                {"op": "wait", "ms": 50},
                {"op": "copied"},
                {"op": "fetchCalls"},
                {"op": "errors"}]

    def test_detail_shows_masked_password_no_copy(self):
        # S2（2026-11-29 审计）：详情只显示掩码，密码永不进浏览器，
        # 点击不再复制（无可复制的密码）。
        run = run_scenario({
            "page": "instances",
            "fetch": self._fetch({"ok": True,
                                  "has_root_password": True}),
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "detail", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 150},
                      {"op": "read", "id": "detail-root-password",
                       "prop": "textContent"},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        reads = op_results(run, "read")
        # Saved: the cell shows "已保存" (no mask bullets, no password).
        # 已存时格子显示“已保存”，真密码不进 DOM。
        self.assertEqual(reads[0]["value"], "已保存")
        # The password endpoint is fetched only for this one instance.
        # 密码接口只为这一台实例拉一次。
        self.assertTrue(fetch_calls(run, "GET", "/password"))
        self.assertEqual(op_value(run, "errors"), [])

    def test_detail_shows_not_saved_when_no_password(self):
        # No password saved: the detail cell shows an input + Save directly
        # (not the old "填写密码可以直连SSH" text) so the user can fill it
        # in right here; the saved password enables one-click SSH and rescue.
        # 没存密码时详情格直接显示输入框 + 保存（不是旧的“填写密码可以直连SSH”
        # 文字），用户可直接在这里补填；填了密码才能直连 SSH 和救机。
        run = run_scenario({
            "page": "instances",
            "fetch": self._fetch({"ok": True,
                                  "has_root_password": False}),
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "detail", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 150},
                      {"op": "read", "id": "detail-root-password",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        cell = op_value(run, "read")
        self.assertIn("data-detail-password-input", cell)
        self.assertIn("保存", cell)
        self.assertNotIn("填写密码可以直连SSH", cell)
        self.assertEqual(op_value(run, "errors"), [])

    def test_detail_input_saves_password(self):
        # Type a password in the detail input and click Save: it POSTs to
        # the same password endpoint and the cell turns into the masked
        # display; the card list is refreshed too.
        # 在详情输入框里输密码点保存：调同一个密码接口，格子变掩码显示，
        # 卡片列表也刷新。
        fetch = self._fetch({"ok": True, "has_root_password": False})
        fetch["POST /api/instances/" + RUNNING_ID + "/password"] = \
            {"ok": True}
        run = run_scenario({
            "page": "instances",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "detail", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 150},
                      {"op": "setInput", "id": "detail-password-input",
                       "value": "pw-detail-123"},
                      {"op": "fireClick", "id": "detail-save-password-btn"},
                      {"op": "wait", "ms": 100},
                      {"op": "read", "id": "detail-root-password",
                       "prop": "textContent"},
                      {"op": "fetchCalls"},
                      {"op": "toasts"},
                      {"op": "errors"}],
        })
        # S2：保存后格子显示“已保存”（不再是掩码圆点）。
        self.assertEqual(op_value(run, "read"), "已保存")
        posts = fetch_calls(run, "POST", "/password")
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["body"]["root_password"], "pw-detail-123")
        toasts = op_value(run, "toasts")
        self.assertTrue(any(t["cls"].endswith("success") for t in toasts))
        self.assertEqual(op_value(run, "errors"), [])


class TestCardRootPassword(unittest.TestCase):
    """卡片“SSH连接密码”行（公网 IP 下一行）：默认隐藏、带复制按钮；没存密码时直接显示输入框 + 保存；实例名后有“（查看实例详情）”。"""

    def _fetch(self, password_response):
        fetch = dict(INSTANCES_FETCH)
        fetch["GET /api/instances/" + RUNNING_ID + "/password"] = \
            password_response
        return fetch

    def test_card_shows_masked_password_and_edit_button(self):
        # S2（2026-11-29 审计）：密码只在创建当次显示一次，之后前端只拿
        # has_root_password 布尔，不再有复制按钮、密码永不进浏览器。
        run = run_scenario({
            "page": "instances",
            "fetch": self._fetch({"ok": True,
                                  "has_root_password": True}),
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 600},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        grid = op_value(run, "read")
        # Password row is on the card, below the public IP row, masked.
        # 密码行在卡片上（公网 IP 下一行），默认只显示掩码。
        self.assertIn("SSH连接密码", grid)
        self.assertIn("••••••••", grid)
        # No copy button any more: the saved password never leaves the
        # server after creation. 不再有复制按钮：密码创建后不再离开服务端。
        self.assertNotIn('data-act="copy-password"', grid)
        self.assertIn('data-act="edit-password"', grid)
        # Instance name carries an explicit "(view instance details)" link.
        # 实例名后有“（查看实例详情）”。
        self.assertIn("(查看实例详情)", grid)
        # The password endpoint is fetched per visible instance.
        # 密码接口为每台可见实例拉一次。
        self.assertTrue(fetch_calls(run, "GET", "/password"))
        self.assertEqual(op_value(run, "errors"), [])

    def test_card_shows_not_saved_when_no_password(self):
        # No password saved: the card shows the input + Save directly (no
        # extra click on the edit button) so the user can fill it in right
        # here; the saved password enables one-click SSH and rescue.
        # 没存密码时卡片直接显示输入框 + 保存（不用先点编辑），用户可直接
        # 在这里补填；填了密码才能直连 SSH 和救机。
        run = run_scenario({
            "page": "instances",
            "fetch": self._fetch({"ok": True,
                                  "has_root_password": False}),
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 600},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        grid = op_value(run, "read")
        self.assertIn("SSH连接密码", grid)
        self.assertIn('data-password-input="ocid1.instance.oc1..testrunning"',
                      grid)
        self.assertIn("保存", grid)
        self.assertNotIn("填写密码可以直连SSH", grid)
        self.assertEqual(op_value(run, "errors"), [])

    def test_card_edit_button_present_when_saved_and_when_not_saved(self):
        # Saved password: edit button (modify). No password saved: no edit
        # button — the input is already shown directly.
        # 已存密码有编辑按钮（修改）；未存没有编辑按钮——输入框已经直接显示。
        run = run_scenario({
            "page": "instances",
            "fetch": self._fetch({"ok": True,
                                  "has_root_password": True}),
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 600},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        grid = op_value(run, "read")
        self.assertIn('data-act="edit-password"', grid)
        self.assertEqual(op_value(run, "errors"), [])

        run = run_scenario({
            "page": "instances",
            "fetch": self._fetch({"ok": True,
                                  "has_root_password": False}),
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 600},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        grid = op_value(run, "read")
        self.assertNotIn('data-act="edit-password"', grid)
        self.assertIn('data-password-input="ocid1.instance.oc1..testrunning"',
                      grid)
        self.assertEqual(op_value(run, "errors"), [])

    def test_card_edit_shows_input_and_cancel_restores(self):
        run = run_scenario({
            "page": "instances",
            "fetch": self._fetch({"ok": True,
                                  "has_root_password": True}),
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 600},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "edit-password", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 50},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "cancel-password", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 50},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        edited = op_value(run, "read", 0)
        # Editing shows an input + save/cancel; the real password is never
        # in the DOM (the input is never prefilled with it).
        # 点编辑后格子变输入框 + 保存/取消；真密码绝不进 DOM（输入框不预填）。
        self.assertIn('data-password-input="ocid1.instance.oc1..testrunning"',
                      edited)
        self.assertIn("保存", edited)
        self.assertIn("取消", edited)
        self.assertNotIn("pw-test-123", edited)
        # Cancel restores the masked display + edit button.
        # 点取消回到掩码显示 + 编辑按钮。
        restored = op_value(run, "read", 1)
        self.assertIn("••••••••", restored)
        self.assertIn('data-act="edit-password"', restored)
        self.assertEqual(op_value(run, "errors"), [])

    def test_card_save_empty_shows_error_and_posts_nothing(self):
        # No password saved: the input is already shown directly, so Save
        # can be clicked without first opening edit mode. Empty password is
        # rejected in the UI; no POST is sent.
        # 没存密码时输入框已经直接显示，点保存不用先开编辑态。空密码在前端
        # 就被拦住，不发 POST。
        run = run_scenario({
            "page": "instances",
            "fetch": self._fetch({"ok": True,
                                  "has_root_password": False}),
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 600},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "save-password", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 50},
                      {"op": "toasts"},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        # Empty password is rejected in the UI; no POST is sent.
        # 空密码在前端就被拦住，不发 POST。
        toasts = op_value(run, "toasts")
        self.assertTrue(any("密码不能为空" in (t.get("text") or "")
                            for t in toasts),
                        toasts)
        self.assertEqual(fetch_calls(run, "POST", "/password"), [])
        self.assertEqual(op_value(run, "errors"), [])

    def test_card_shows_delete_button_only_when_saved(self):
        # v2.30.0：已存密码的卡片在掩码后面显示“编辑密码”“删除密码”两
        # 个按钮；没存密码时两个都不显示（输入框已经直接在那里）。
        # 密码格是 flex-wrap，宽卡按钮跟在掩码后面、窄卡自动换行，
        # 不用缩写成“编辑/删除”。
        run = run_scenario({
            "page": "instances",
            "fetch": self._fetch({"ok": True,
                                  "has_root_password": True}),
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 600},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        grid = op_value(run, "read")
        self.assertIn("••••••••", grid)
        self.assertIn('data-act="edit-password"', grid)
        self.assertIn("编辑密码", grid)
        self.assertIn('data-act="delete-password"', grid)
        self.assertIn("删除密码", grid)
        self.assertEqual(op_value(run, "errors"), [])

        run = run_scenario({
            "page": "instances",
            "fetch": self._fetch({"ok": True,
                                  "has_root_password": False}),
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 600},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        grid = op_value(run, "read")
        self.assertNotIn('data-act="edit-password"', grid)
        self.assertNotIn('data-act="delete-password"', grid)
        self.assertEqual(op_value(run, "errors"), [])

    def test_card_delete_confirms_then_deletes(self):
        # 点删除先弹确认框（提示只删面板/机器人里存的那份，VPS 密码不动），
        # 点确认才发 DELETE，删完卡片回到补填输入框。
        fetch = self._fetch({"ok": True, "has_root_password": True})
        fetch["DELETE /api/instances/" + RUNNING_ID + "/password"] = \
            {"ok": True}
        run = run_scenario({
            "page": "instances",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 600},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "delete-password", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 50},
                      {"op": "modalState"},
                      {"op": "modalClick", "act": "ok"},
                      {"op": "wait", "ms": 100},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "toasts"},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        modal = op_results(run, "modalState")[0]
        self.assertEqual(modal["open"], 1)
        self.assertIn("删除SSH连接密码", modal["body"])
        self.assertIn("VPS", modal["body"])
        self.assertIn("不会变", modal["body"])
        # Confirm sends the DELETE and the card goes back to the fill-in
        # input (no mask, no delete button any more).
        # 点确认发 DELETE，卡片回到补填输入框（无掩码、无删除按钮）。
        self.assertTrue(fetch_calls(run, "DELETE", "/password"))
        grid = op_value(run, "read")
        self.assertIn('data-password-input="ocid1.instance.oc1..testrunning"',
                      grid)
        self.assertNotIn("••••••••", grid)
        self.assertNotIn('data-act="delete-password"', grid)
        toasts = op_value(run, "toasts")
        self.assertTrue(any("已删除" in (t.get("text") or "")
                            for t in toasts),
                        toasts)
        self.assertEqual(op_value(run, "errors"), [])

    def test_card_delete_cancel_keeps_password(self):
        # 点删除后在确认框点取消：不发 DELETE，卡片仍显示掩码与按钮。
        fetch = self._fetch({"ok": True, "has_root_password": True})
        fetch["DELETE /api/instances/" + RUNNING_ID + "/password"] = \
            {"ok": True}
        run = run_scenario({
            "page": "instances",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 600},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "delete-password", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 50},
                      {"op": "modalClick", "act": "cancel"},
                      {"op": "wait", "ms": 100},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        self.assertEqual(fetch_calls(run, "DELETE", "/password"), [])
        grid = op_value(run, "read")
        self.assertIn("••••••••", grid)
        self.assertIn('data-act="delete-password"', grid)
        self.assertEqual(op_value(run, "errors"), [])


class TestBug4BackupButton(unittest.TestCase):
    """Bug 4：启动卷“备份”按钮点了没反应（findVolume 只认 id，不认 volumeId）。"""

    def test_backup_opens_dialog_and_creates_with_name_and_type(self):
        run = run_scenario({
            "page": "volumes",
            "fetch": VOLUMES_FETCH,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "tbodyClick", "tbody": "volume-tbody",
                       "act": "backup", "rowId": VOLUME_ID},
                      {"op": "modalState"},
                      {"op": "modalInput", "selector": ".backup-name-input",
                       "value": "my-vol-backup"},
                      {"op": "modalInput", "selector": ".backup-type-select",
                       "value": "INCREMENTAL"},
                      {"op": "modalClick", "act": "ok"},
                      {"op": "wait", "ms": 100},
                      {"op": "fetchCalls"},
                      {"op": "toasts"},
                      {"op": "errors"}],
        })
        modal = op_results(run, "modalState")[0]
        self.assertEqual(modal["open"], 1)
        # The dialog pre-fills the default name "<volume>-backup-YYYYMMDD-HHMM".
        # 确认框预填默认名“<卷名>-backup-年月日-时分”。
        self.assertRegex(modal["nameValue"] or "",
                         r"^TEST-VOL-01-backup-\d{8}-\d{4}$")
        self.assertTrue(modal["hasFull"])
        self.assertTrue(modal["hasIncr"])
        posts = fetch_calls(run, method="POST", part="/api/boot-backups")
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["body"]["boot_volume_id"], VOLUME_ID)
        self.assertEqual(posts[0]["body"]["display_name"], "my-vol-backup")
        self.assertEqual(posts[0]["body"]["type"], "INCREMENTAL")
        toasts = op_value(run, "toasts")
        self.assertTrue(any(t["cls"].endswith("success") for t in toasts))
        self.assertEqual(op_value(run, "errors"), [])

    def test_missing_volume_toasts_instead_of_silence(self):
        fetch = dict(VOLUMES_FETCH)
        fetch["GET /api/volumes"] = {"volumes": []}
        run = run_scenario({
            "page": "volumes",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "tbodyClick", "tbody": "volume-tbody",
                       "act": "backup", "rowId": VOLUME_ID},
                      {"op": "toasts"},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        toasts = op_value(run, "toasts")
        self.assertTrue(any("找不到启动卷" in t["text"] for t in toasts))
        self.assertEqual(fetch_calls(run, method="POST",
                                     part="/api/boot-backups"), [])
        self.assertEqual(op_value(run, "errors"), [])


class TestBug5BackupIdColumn(unittest.TestCase):
    """Bug 5：备份列表加“备份 ID”列（截断显示），点备份名/ID 复制完整 ID。"""

    def test_backup_row_shows_truncated_id_and_copies_full_id(self):
        run = run_scenario({
            "page": "volumes",
            "fetch": VOLUMES_FETCH,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "read", "id": "backup-tbody",
                       "prop": "innerHTML"},
                      {"op": "copyIdClick", "tbody": "backup-tbody",
                       "rowId": BACKUP_ID},
                      {"op": "wait", "ms": 50},
                      {"op": "copied"},
                      {"op": "errors"}],
        })
        html = op_value(run, "read")
        self.assertIn("data-copy-id", html)
        self.assertIn(BACKUP_ID, html)
        # Truncated display: only the last 12 chars, with an ellipsis.
        # 截断显示：只留后 12 位，带省略号。
        self.assertIn("…abcdef123456", html)
        self.assertEqual(op_value(run, "copied"), BACKUP_ID)
        self.assertEqual(op_value(run, "errors"), [])


class TestBug6SelectOptionClick(unittest.TestCase):
    """Bug 6：直接点账号下拉的选项就能切换（不再只认 select 事件）。"""

    def test_clicking_option_switches_account(self):
        run = run_scenario({
            "page": "volumes",
            "fetch": VOLUMES_FETCH,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "selectClickOption", "id": "profile-select",
                       "value": "ACCOUNT2"},
                      {"op": "wait", "ms": 100},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        click = op_results(run, "selectClickOption")[0]
        self.assertEqual(click["value"], "ACCOUNT2")
        # The switch re-loads the lists for the new account.
        # 切换后按新账号重新拉列表。
        self.assertTrue(any("profile=ACCOUNT2" in c["url"]
                            for c in run["fetchCalls"]))
        self.assertEqual(op_value(run, "errors"), [])


class TestBug7LoadingSpeed(unittest.TestCase):
    """Bug 7：启动盘页三路并行拉；实例页 CPU 补拉走轻量接口，不重拉列表。"""

    def test_volumes_loads_lists_in_parallel(self):
        fetch = dict(VOLUMES_FETCH)
        fetch["GET /api/volumes"] = dict({"volumes": [VOLUME]}, __delay=300)
        run = run_scenario({
            "page": "volumes",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "fetchCalls"},
                      {"op": "wait", "ms": 400},
                      {"op": "errors"}],
        })
        urls = [c["url"] for c in run["fetchCalls"]]
        # At ~100ms the volume list is still in flight (300ms delay), yet
        # the backup list must already have been requested: the three lists
        # go out in parallel instead of one after another.
        # 约 100ms 时卷列表还在飞（延迟 300ms），备份列表必须已经发出去：
        # 三路并行，而不是一路由完再发下一路。
        self.assertTrue(any("/api/volumes" in u for u in urls))
        self.assertTrue(any("/api/boot-backups" in u for u in urls))
        self.assertEqual(op_value(run, "errors"), [])

    def test_instances_cpu_refresh_uses_light_endpoint(self):
        fetch = dict(INSTANCES_FETCH)
        fetch["GET /api/instances/cpu-models"] = {
            "cpu_models": {RUNNING_ID: "AMD EPYC 7J13"}}
        run = run_scenario({
            "page": "instances",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "fetchCalls"},
                      {"op": "wait", "ms": 5200},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        first = op_results(run, "fetchCalls")[0]["value"]
        list_calls = [c for c in first
                      if c["method"] == "GET" and "/api/instances" in c["url"]
                      and "cpu-models" not in c["url"]
                      and "/password" not in c["url"]]
        self.assertEqual(len(list_calls), 1)
        self.assertFalse(any("refresh=1" in c["url"] for c in first))
        self.assertFalse(any("cpu-models" in c["url"] for c in first))
        second = op_results(run, "fetchCalls")[1]["value"]
        cpu_calls = [c for c in second
                     if c["method"] == "GET" and "cpu-models" in c["url"]]
        self.assertEqual(len(cpu_calls), 1)
        # Still exactly one full list fetch: the refetch did not re-pull the list.
        # 全量列表仍只拉了一次：补拉没有重拉列表。
        list_calls_after = [c for c in second
                            if c["method"] == "GET"
                            and "/api/instances" in c["url"]
                            and "cpu-models" not in c["url"]
                            and "/password" not in c["url"]]
        self.assertEqual(len(list_calls_after), 1)
        self.assertEqual(op_value(run, "errors"), [])


class TestNormKeepsCpuModel(unittest.TestCase):
    """norm() 必须保留 cpuModel：API 返回真实型号时卡片显示它；没型号的 E2 显示“未检测”，绝不回落成 7J13（没验明的 E2 可能是 7742/7551，抢机时查不到型号会暂留）。"""

    def test_card_shows_real_model_and_unknown_when_unmeasured(self):
        fetch = {
            "GET /api/profiles": PROFILES,
            "GET /api/instances": {"instances": [
                {"id": RUNNING_ID, "name": "TEST-AMD-7551",
                 "shape": "VM.Standard.E2.1.Micro", "state": "RUNNING",
                 "ocpus": 1, "memoryInGBs": 1, "publicIp": "203.0.113.10",
                 "timeCreated": "2026-11-28T00:00:00.000Z",
                 "cpuModel": "AMD EPYC 7551"},
                {"id": STOPPED_ID, "name": "TEST-AMD-UNKNOWN",
                 "shape": "VM.Standard.E2.1.Micro", "state": "STOPPED",
                 "ocpus": 1, "memoryInGBs": 1, "publicIp": None,
                 "timeCreated": "2026-11-28T01:00:00.000Z"},
            ]},
            "GET /api/volumes": {"volumes": []},
        }
        run = run_scenario({
            "page": "instances",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        grid = op_value(run, "read")
        self.assertIn("AMD EPYC 7551", grid)
        # The instance without cpuModel shows 未检测, never a guessed 7J13. 没型号的那台显示“未检测”，绝不猜成 7J13。
        self.assertEqual(grid.count("AMD EPYC 7J13"), 0)
        self.assertIn("未检测", grid)
        self.assertEqual(op_value(run, "errors"), [])

    def test_normalize_cpu_model_and_a1_shape(self):
        # normalizeCpuModel：实测型号原样显示；脏数据（null/空串/空白/
        # Unknown/N/A）一律显示“未检测”。isA1Shape：只有真正的 A1
        # 形状（VM.STANDARD.A1 或裸 "A1"）才显示免费额度标签，形状里
        # 只是含有 "A1" 子串（如 XA1）不算 A1。每个实例都带 osVersion，
        # 这样“未检测”只来自 CPU 型号那一行（系统版本那行缺值时也
        # 会显示“未检测”，会干扰计数）。
        fetch = {
            "GET /api/profiles": PROFILES,
            "GET /api/instances": {"instances": [
                {"id": "ocid1.instance.oc1..test7742",
                 "name": "T-7742", "shape": "VM.Standard.E2.1.Micro",
                 "state": "RUNNING", "ocpus": 1, "memoryInGBs": 1,
                 "publicIp": "203.0.113.11", "osVersion": "Debian 13",
                 "timeCreated": "2026-11-28T00:00:00.000Z",
                 "cpuModel": "AMD EPYC 7742"},
                {"id": "ocid1.instance.oc1..test7j13",
                 "name": "T-7J13", "shape": "VM.Standard.E2.1.Micro",
                 "state": "RUNNING", "ocpus": 1, "memoryInGBs": 1,
                 "publicIp": "203.0.113.12", "osVersion": "Debian 13",
                 "timeCreated": "2026-11-28T00:00:00.000Z",
                 "cpuModel": "AMD EPYC 7J13"},
                {"id": "ocid1.instance.oc1..testnull",
                 "name": "T-NULL", "shape": "VM.Standard.E2.1.Micro",
                 "state": "STOPPED", "ocpus": 1, "memoryInGBs": 1,
                 "publicIp": None, "osVersion": "Debian 13",
                 "timeCreated": "2026-11-28T01:00:00.000Z",
                 "cpuModel": None},
                {"id": "ocid1.instance.oc1..testempty",
                 "name": "T-EMPTY", "shape": "VM.Standard.E2.1.Micro",
                 "state": "STOPPED", "ocpus": 1, "memoryInGBs": 1,
                 "publicIp": None, "osVersion": "Debian 13",
                 "timeCreated": "2026-11-28T01:00:00.000Z",
                 "cpuModel": ""},
                {"id": "ocid1.instance.oc1..testspace",
                 "name": "T-SPACE", "shape": "VM.Standard.E2.1.Micro",
                 "state": "STOPPED", "ocpus": 1, "memoryInGBs": 1,
                 "publicIp": None, "osVersion": "Debian 13",
                 "timeCreated": "2026-11-28T01:00:00.000Z",
                 "cpuModel": " "},
                {"id": "ocid1.instance.oc1..testunknown",
                 "name": "T-UNKNOWN", "shape": "VM.Standard.E2.1.Micro",
                 "state": "STOPPED", "ocpus": 1, "memoryInGBs": 1,
                 "publicIp": None, "osVersion": "Debian 13",
                 "timeCreated": "2026-11-28T01:00:00.000Z",
                 "cpuModel": "Unknown"},
                {"id": "ocid1.instance.oc1..testna",
                 "name": "T-NA", "shape": "VM.Standard.E2.1.Micro",
                 "state": "STOPPED", "ocpus": 1, "memoryInGBs": 1,
                 "publicIp": None, "osVersion": "Debian 13",
                 "timeCreated": "2026-11-28T01:00:00.000Z",
                 "cpuModel": "N/A"},
                {"id": "ocid1.instance.oc1..testa1",
                 "name": "T-A1", "shape": "VM.Standard.A1.Flex",
                 "state": "STOPPED", "ocpus": 1, "memoryInGBs": 6,
                 "publicIp": None, "osVersion": "Debian 13",
                 "timeCreated": "2026-11-28T02:00:00.000Z"},
                {"id": "ocid1.instance.oc1..testxa1",
                 "name": "T-XA1", "shape": "VM.Standard.XA1.Flex",
                 "state": "STOPPED", "ocpus": 1, "memoryInGBs": 1,
                 "publicIp": None, "osVersion": "Debian 13",
                 "timeCreated": "2026-11-28T03:00:00.000Z"},
            ]},
            "GET /api/volumes": {"volumes": []},
        }
        run = run_scenario({
            "page": "instances",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "errors"}],
        })
        grid = op_value(run, "read")
        # Count CPU labels via the data-cpu-model="1" marker, not a plain
        # "未检测" count: the card's OS row also shows 未检测 for every
        # instance (norm() does not pass osVersion through — a separate,
        # out-of-scope display bug), so a plain count mixes the two rows.
        # 用 data-cpu-model="1" 定位只数 CPU 型号那一行：卡片的系统版本
        # 那行也会显示“未检测”（norm() 没把 osVersion 传过去，是另外
        # 一个不在本次范围的显示问题），直接数“未检测”会把两行混在一起。
        # Real measured models pass through unchanged. 实测型号原样显示。
        self.assertEqual(
            grid.count('data-cpu-model="1">AMD EPYC 7742</span>'), 1)
        # The only 7J13 in the grid is the truly measured one; no
        # unmeasured instance gets a guessed 7J13. 唯一的 7J13 是实测
        # 的那台，未检测的实例绝不猜成 7J13。
        self.assertEqual(
            grid.count('data-cpu-model="1">AMD EPYC 7J13</span>'), 1)
        self.assertEqual(grid.count("AMD EPYC 7J13"), 1)
        # Dirty/missing models (null/""/" "/Unknown/N/A) plus the
        # non-A1 XA1 shape all show 未检测. 脏数据与未检测、以及非 A1
        # 的 XA1 形状，一律显示“未检测”。
        self.assertEqual(
            grid.count('data-cpu-model="1">未检测</span>'), 6)
        # Only the real A1 shape gets the free-tier label. 只有真 A1
        # 才显示免费额度标签。
        self.assertEqual(
            grid.count('data-cpu-model="1">A1配额内免费</span>'), 1)
        self.assertEqual(op_value(run, "errors"), [])


class TestTerminalCloseButton(unittest.TestCase):
    """终端页“关闭此SSH窗口”：关当前会话并离开终端页；没有会话时也要离开。"""

    def _run(self, **extra):
        scenario = {
            "page": "terminal",
            "fetch": {},
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 50},
                      {"op": "fireClick", "id": "btn-close-tab"},
                      {"op": "wait", "ms": 100},
                      {"op": "nav"},
                      {"op": "errors"}],
        }
        scenario.update(extra)
        return run_scenario(scenario)

    def test_no_session_direct_open_goes_to_instances(self):
        # Directly opened (no history): fall back to the instance list.
        # 直接打开（没有上一页）：回实例列表。
        run = self._run(historyLength=1)
        nav = op_results(run, "nav")[0]
        self.assertEqual(nav["href"], "/instances")
        self.assertFalse(nav["historyBack"])
        self.assertEqual(op_value(run, "errors"), [])

    def test_no_session_with_history_goes_back(self):
        # Came from the instance list: history.back(). 从实例列表来的：回上一页。
        run = self._run(historyLength=2)
        nav = op_results(run, "nav")[0]
        self.assertEqual(nav["href"], "")
        self.assertTrue(nav["historyBack"])
        self.assertEqual(op_value(run, "errors"), [])

    def test_with_session_closes_it_then_leaves(self):
        # One-click SSH opened a session; closing ends it server-side
        # (DELETE /api/ssh/sessions/<id>) and then leaves the page.
        # 一键 SSH 已开会话；关闭时先调接口关掉服务端会话，再离开页面。
        run = run_scenario({
            "page": "terminal",
            "historyLength": 1,
            "locationSearch": "?instance=" + RUNNING_ID +
                              "&profile=DEFAULT&region=ap-singapore-1"
                              "&host=203.0.113.10",
            "fetch": {"POST /api/ssh/connect-instance":
                      {"session_id": "sid-9", "username": "root",
                       "host": "203.0.113.10"}},
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "fireClick", "id": "btn-close-tab"},
                      {"op": "wait", "ms": 100},
                      {"op": "nav"},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        nav = op_results(run, "nav")[0]
        self.assertEqual(nav["href"], "/instances")
        self.assertFalse(nav["historyBack"])
        deletes = [c for c in op_value(run, "fetchCalls")
                   if c["method"] == "DELETE"
                   and "/api/ssh/sessions/sid-9" in c["url"]]
        self.assertEqual(len(deletes), 1)
        self.assertEqual(op_value(run, "errors"), [])


class TestConsoleDirectConnectDoubleClick(unittest.TestCase):
    """串行控制台“直接连接”防重复点击（Bug 1 前端）：点两下只发一个
    POST，第二下因按钮已禁用被忽略；否则两个 POST 会在同一个 OCI 控制
    台连接上开两个 SSH 客户端，OCI 会踢掉一个（"Another ssh client
    has connected."）。"""

    def test_double_click_posts_once(self):
        fetch = dict(INSTANCES_FETCH)
        fetch["GET /api/instances/" + RUNNING_ID + "/console"] = {
            "ok": True, "instance_id": RUNNING_ID,
            "console": {"connection-string": CONSOLE_CONNECTION_STRING,
                        "lifecycle-state": "ACTIVE",
                        "fingerprint": "SHA256:test"},
        }
        fetch["POST /api/ssh/connect-console"] = {
            "session_id": "sid-9",
            "host": "instance-console.ap-singapore-1.oci.oraclecloud.com",
            "username": "ocid1.instanceconsoleconnection.oc1..testconn",
            "port": 443, "instance_id": RUNNING_ID,
            "__delay": 400,
        }
        run = run_scenario({
            "page": "instances",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "console", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 150},
                      {"op": "fireClick", "id": "btn-connect-console"},
                      {"op": "fireClick", "id": "btn-connect-console"},
                      # CSRF：MBot.api 写请求前先异步取 X-CSRF-Token，POST
                      # 比点按晚一个微任务；等一等再读 fetchCalls。
                      {"op": "wait", "ms": 100},
                      {"op": "read", "id": "btn-connect-console",
                       "prop": "disabled"},
                      {"op": "fetchCalls"},
                      {"op": "wait", "ms": 600},
                      {"op": "fetchCalls"},
                      {"op": "nav"},
                      {"op": "errors"}],
        })
        reads = op_results(run, "read")
        # The button is disabled as soon as the first click fires, while
        # the POST is still in flight. 第一下点完、POST 还在飞时按钮已禁用。
        self.assertTrue(reads[0]["value"])

        def _posts(index):
            return [c for c in op_value(run, "fetchCalls", index)
                    if c["method"] == "POST"
                    and "/api/ssh/connect-console" in c["url"]]
        # Exactly one POST while the first is still in flight, and still
        # one after the delayed response returns. POST 还在飞时只有一个，
        # 延迟响应回来后仍只有一个。
        self.assertEqual(len(_posts(0)), 1)
        self.assertEqual(len(_posts(1)), 1)
        nav = op_results(run, "nav")[0]
        self.assertIn("/terminal?session=sid-9", nav["href"])
        self.assertEqual(op_value(run, "errors"), [])


class TestConsoleHostKeyConfirm(unittest.TestCase):
    """串行控制台直连首次连接 409 unknown_host_key（v2.31.1）：前端须弹
    指纹确认框，确认后调 /api/ssh/known-hosts/confirm 再重连一次；
    点取消则只报一次错、不重连。之前前端只 toast 报错，没有任何确认
    入口，首次连新实例的控制台永远走不通。"""

    def _fetch(self, connect_console):
        fetch = dict(INSTANCES_FETCH)
        fetch["GET /api/instances/" + RUNNING_ID + "/console"] = {
            "ok": True, "instance_id": RUNNING_ID,
            "console": {"connection-string": CONSOLE_CONNECTION_STRING,
                        "lifecycle-state": "ACTIVE",
                        "fingerprint": "SHA256:test"},
        }
        fetch["POST /api/ssh/connect-console"] = connect_console
        return fetch

    def test_confirm_and_retry(self):
        fetch = self._fetch({
            "__sequence": [
                {"__status": 409, "__body": {
                    "ok": False,
                    "error": "未知主机密钥：ocid1.instance.oc1..testrunning:22（ecdsa-sha2-nistp256 SHA256:fakefp），请核对指纹后确认",
                    "code": "unknown_host_key",
                    "host": "ocid1.instance.oc1..testrunning",
                    "port": 22,
                    "fingerprint": "SHA256:fakefp",
                    "key_type": "ecdsa-sha2-nistp256"}},
                {"session_id": "sid-9",
                 "host": "instance-console.ap-singapore-1.oci.oraclecloud.com",
                 "username": "ocid1.instanceconsoleconnection.oc1..testconn",
                 "port": 443, "instance_id": RUNNING_ID},
            ],
        })
        run = run_scenario({
            "page": "instances",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "console", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 150},
                      {"op": "fireClick", "id": "btn-connect-console"},
                      {"op": "wait", "ms": 150},
                      {"op": "modalState"},
                      {"op": "modalClick", "act": "ok"},
                      {"op": "wait", "ms": 200},
                      {"op": "fetchCalls"},
                      {"op": "nav"},
                      {"op": "errors"}],
        })
        modal = op_results(run, "modalState")[0]
        self.assertEqual(modal["open"], 1)
        self.assertIn("SHA256:fakefp", modal["body"])
        self.assertIn("ocid1.instance.oc1..testrunning", modal["body"])
        calls = op_value(run, "fetchCalls")
        connects = [c for c in calls
                    if c["method"] == "POST"
                    and "/api/ssh/connect-console" in c["url"]]
        self.assertEqual(len(connects), 2)
        confirms = [c for c in calls
                    if c["method"] == "POST"
                    and "/api/ssh/known-hosts/confirm" in c["url"]]
        self.assertEqual(len(confirms), 1)
        self.assertEqual(confirms[0]["body"], {
            "host": "ocid1.instance.oc1..testrunning", "port": 22,
            "fingerprint": "SHA256:fakefp", "force": False})
        nav = op_results(run, "nav")[0]
        self.assertIn("/terminal?session=sid-9", nav["href"])
        self.assertEqual(op_value(run, "errors"), [])

    def test_blocking_modal_has_no_cancel_and_blocks_retry(self):
        """v2.43.11：主机密钥确认改成阻塞式——只留一个“确认并连接”，
        没有取消、没有 ×；点取消（桩按钮无监听）什么都不发生：弹窗
        仍开着、不重连、不确认、不报错，下一步走不了。"""
        fetch = self._fetch({
            "__status": 409, "__body": {
                "ok": False,
                "error": "未知主机密钥：ocid1.instance.oc1..testrunning:22（ecdsa-sha2-nistp256 SHA256:fakefp），请核对指纹后确认",
                "code": "unknown_host_key",
                "host": "ocid1.instance.oc1..testrunning",
                "port": 22,
                "fingerprint": "SHA256:fakefp",
                "key_type": "ecdsa-sha2-nistp256"},
        })
        run = run_scenario({
            "page": "instances",
            "fetch": fetch,
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 100},
                      {"op": "tbodyClick", "tbody": "instance-grid",
                       "act": "console", "rowId": RUNNING_ID,
                       "rowAttr": "data-instance-id"},
                      {"op": "wait", "ms": 150},
                      {"op": "fireClick", "id": "btn-connect-console"},
                      {"op": "wait", "ms": 150},
                      {"op": "modalState"},
                      {"op": "modalClick", "act": "cancel"},
                      {"op": "wait", "ms": 150},
                      {"op": "modalState"},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        modal = op_results(run, "modalState")[0]
        self.assertEqual(modal["open"], 1)
        self.assertIn("SHA256:fakefp", modal["body"])
        # 阻塞式：没有取消按钮、没有 ×，只有确认按钮。
        self.assertNotIn('data-act="cancel"', modal["body"])
        self.assertNotIn("modal-close", modal["body"])
        self.assertIn("确认并连接", modal["body"])
        # 点取消后弹窗仍开着（第二次 modalState 也开着）。
        modal2 = op_results(run, "modalState")[1]
        self.assertEqual(modal2["open"], 1)
        calls = op_value(run, "fetchCalls")
        connects = [c for c in calls
                    if c["method"] == "POST"
                    and "/api/ssh/connect-console" in c["url"]]
        self.assertEqual(len(connects), 1)
        confirms = [c for c in calls
                    if c["method"] == "POST"
                    and "/api/ssh/known-hosts/confirm" in c["url"]]
        self.assertEqual(len(confirms), 0)
        self.assertEqual(op_value(run, "errors"), [])


class TestConsoleLoginPromptPoke(unittest.TestCase):
    """串行控制台登录提示（Bug 2）：经 ?session= 打开控制台标签时，首次
    WS 连上后自动发一个回车唤出 login 提示，不用用户先按回车。"""

    def test_console_tab_pokes_enter_once_on_connect(self):
        run = run_scenario({
            "page": "terminal",
            "locationSearch": "?session=sid-9",
            "fetch": {},
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 150},
                      {"op": "wsSends"},
                      {"op": "errors"}],
        })
        sends = [json.loads(s) for s in op_value(run, "wsSends")]
        # A resize first, then exactly one bare "\r" to wake getty.
        # 先发 resize，再发一个回车唤醒 getty，且只发一次。
        self.assertEqual(sends[0]["type"], "resize")
        pokes = [s for s in sends
                 if s.get("type") == "input" and s.get("data") == "\r"]
        self.assertEqual(len(pokes), 1)
        self.assertEqual(op_value(run, "errors"), [])


class TestConsoleAutoLogin(unittest.TestCase):
    """串行控制台自动登录：经 ?session= + ?instance= 打开时，用保存的
    开机 root 密码自动输 login / Password 提示；密码不对时只问一次
    修改后的密码。"""

    def _run(self, fetch, steps):
        return run_scenario({
            "page": "terminal",
            "locationSearch": "?session=sid-9&console_instance=" + RUNNING_ID,
            "fetch": fetch,
            "steps": steps,
        })

    def test_auto_login_disabled_no_root_or_password(self):
        # S2（2026-11-29 审计）：密码创建后不再发给浏览器，串行控制台
        # 自动登录已停用；即使已存密码，也只发唤醒回车，不自动输 root/密码。
        fetch = {
            "GET /api/instances/" + RUNNING_ID + "/password": {
                "ok": True, "has_root_password": True,
            },
        }
        run = self._run(fetch, [
            {"op": "domContentLoaded"},
            {"op": "wait", "ms": 150},
            {"op": "wsReceive", "data": "Debian GNU/Linux 13\\r\\nlogin: "},
            {"op": "wait", "ms": 50},
            {"op": "wsSends"},
            {"op": "wsReceive", "data": "Password: "},
            {"op": "wait", "ms": 50},
            {"op": "wsSends"},
            {"op": "errors"},
        ])
        sends = [json.loads(s) for s in op_value(run, "wsSends", 0)]
        self.assertNotIn({"type": "input", "data": "root\\r"}, sends)
        sends2 = [json.loads(s) for s in op_value(run, "wsSends", 1)]
        # Only the bare getty poke '\r' may appear; no root, no password.
        # 只允许唤醒回车，不自动输 root/密码。
        typed = [s for s in sends2
                 if s.get("type") == "input" and s.get("data") != "\r"]
        self.assertEqual(typed, [])
        self.assertEqual(op_value(run, "errors"), [])

    def test_no_saved_password_types_nothing(self):
        fetch = {
            "GET /api/instances/" + RUNNING_ID + "/password": {
                "ok": True, "has_root_password": False,
            },
        }
        run = self._run(fetch, [
            {"op": "domContentLoaded"},
            {"op": "wait", "ms": 150},
            {"op": "wsReceive", "data": "Debian GNU/Linux 13\r\nlogin: "},
            {"op": "wait", "ms": 50},
            {"op": "wsSends"},
            {"op": "errors"},
        ])
        sends = [json.loads(s) for s in op_value(run, "wsSends")]
        # No saved password: only the resize + the getty poke, no root.
        # 没存密码：只有 resize 与唤醒回车，不自动输 root。
        typed = [s for s in sends
                 if s.get("type") == "input" and s.get("data") == "root\r"]
        self.assertEqual(typed, [])
        self.assertEqual(op_value(run, "errors"), [])


class TestProfileRegionSwitch(unittest.TestCase):
    """v2.29.3：切账号/区域时列表不再卡住。

    回归：instances.js 的 render() 在 loading 分支里用了未定义的 esc
    （esc 只在卡片 map 回调里局部定义），切账号/区域时先 render() 再
    loadInstances()，render() 一抛错整个 handler 中断、请求根本没发出，
    列表永远停在旧账号上；loadInstances() 的 catch 里也是裸 esc，加载
    失败时同样抛错、连报错都显示不出来。修法：render() 开头定义 esc，
    catch 里改用 MBot.escapeHtml。"""

    PROFILES_3 = {
        "profiles": [
            {"name": "API_USER_CHI", "displayName": "芝加哥",
             "region": "us-chicago-1",
             "regions": [{"code": "us-chicago-1", "label": "芝加哥",
                          "isHome": True}]},
            {"name": "API_USER_SG", "displayName": "新加坡（3 个区）",
             "region": "ap-singapore-1",
             "regions": [{"code": "ap-singapore-1", "label": "新加坡",
                          "isHome": True},
                         {"code": "ap-seoul-1", "label": "首尔",
                          "isHome": False},
                         {"code": "us-sanjose-1", "label": "圣何塞",
                          "isHome": False}]},
            {"name": "API_USER_SJ", "displayName": "圣何塞",
             "region": "us-sanjose-1",
             "regions": [{"code": "us-sanjose-1", "label": "圣何塞",
                          "isHome": True}]},
        ],
        "default": "API_USER_SG",
    }

    def _inst(self, inst_id, name, region):
        return {"id": inst_id, "name": name, "shape": "VM.Standard.A1.Flex",
                "state": "RUNNING", "ocpus": 1, "memoryInGBs": 6,
                "publicIp": "203.0.113.10", "region": region,
                "timeCreated": "2026-11-28T00:00:00.000Z"}

    def test_switch_profile_reloads_list(self):
        sj = self._inst("ocid1.instance.oc1..sjtest", "SJ-TEST-01",
                        "us-sanjose-1")
        sg = self._inst("ocid1.instance.oc1..sgtest", "SG-TEST-01",
                        "ap-singapore-1")
        run = run_scenario({
            "page": "instances",
            "seedStorage": {"cloud_active_profile": "API_USER_SJ"},
            "fetch": {
                "GET /api/profiles": self.PROFILES_3,
                "GET /api/instances?profile=API_USER_SJ": {
                    "ok": True, "profile": "API_USER_SJ",
                    "region": "us-sanjose-1", "instances": [sj]},
                "GET /api/instances?profile=API_USER_SG": {
                    "ok": True, "profile": "API_USER_SG",
                    "region": "ap-singapore-1", "instances": [sg]},
                "GET /api/instances?profile=API_USER_SG&region=ap-seoul-1": {
                    "ok": True, "profile": "API_USER_SG",
                    "region": "ap-seoul-1", "instances": []},
                "GET /api/instances": {"ok": True, "instances": []},
                "GET /api/volumes": {"volumes": []},
                "GET /api/instances/cpu-models": {"cpu_models": {}},
            },
            "steps": [{"op": "domContentLoaded"},
                      {"op": "wait", "ms": 150},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "setSelect", "id": "profile-select",
                       "value": "API_USER_SG"},
                      {"op": "wait", "ms": 150},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "setSelect", "id": "region-select",
                       "value": "ap-seoul-1"},
                      {"op": "wait", "ms": 150},
                      {"op": "read", "id": "instance-grid",
                       "prop": "innerHTML"},
                      {"op": "fetchCalls"},
                      {"op": "errors"}],
        })
        reads = op_results(run, "read")
        # 初始在圣何塞账号上，显示 SJ 的实例。
        self.assertIn("SJ-TEST-01", reads[0]["value"])
        # 切到新加坡账号：发新请求、列表换成 SG 的实例。
        self.assertIn("SG-TEST-01", reads[1]["value"])
        self.assertNotIn("SJ-TEST-01", reads[1]["value"])
        # 再切到首尔区：该区没有实例，列表为空。
        self.assertNotIn("SG-TEST-01", reads[2]["value"])
        self.assertNotIn("SJ-TEST-01", reads[2]["value"])
        urls = [c["url"] for c in fetch_calls(run)]
        self.assertTrue(any("profile=API_USER_SG&region=ap-singapore-1"
                            in u for u in urls))
        self.assertTrue(any("profile=API_USER_SG&region=ap-seoul-1"
                            in u for u in urls))
        self.assertEqual(op_value(run, "errors"), [])


if __name__ == "__main__":
    unittest.main()
