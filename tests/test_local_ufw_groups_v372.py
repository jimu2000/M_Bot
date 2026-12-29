#!/usr/bin/env python3
"""本机 UFW 规则分类分组折叠 + 紧凑一行（v3.72）测试。

覆盖后端分类口径（Fail2Ban / 手动 / SSH 白名单 / 放行）与计数、
前端分组折叠渲染（大组默认折叠、计数、筛选自动展开）、紧凑一行
小删除按钮（不再大红按钮平铺）。
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from web import local_ufw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SAMPLE = """Status: active

     To                         Action      From
     --                         ------      ----
[ 1] Anywhere                   REJECT IN   198.51.100.9        # by Fail2Ban after 5 attempts against sshd
[ 2] Anywhere                   REJECT IN   198.51.100.10       # by Fail2Ban after 5 attempts against sshd
[ 3] Anywhere                   REJECT IN   198.51.100.0/24     # manual ban SSH scan pool 2026-12-30
[ 4] 16789/tcp                  ALLOW IN    203.0.113.0/16      # ssh-whitelist-20261230
[ 5] 16789/tcp                  ALLOW IN    203.0.114.0/16      # ssh-whitelist-20261230
[ 6] 16789/tcp                  ALLOW IN    203.0.115.0/16      # ssh-whitelist-20261230
[ 7] 443/tcp                    ALLOW IN    Anywhere
[ 8] 22/tcp                     LIMIT IN    Anywhere
"""


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


class ClassifyTest(unittest.TestCase):
    def test_categories_and_counts(self):
        data = local_ufw.parse_status_numbered(SAMPLE)
        self.assertEqual(
            [r["category"] for r in data["rules"]],
            ["fail2ban", "fail2ban", "manual", "ssh_whitelist",
             "ssh_whitelist", "ssh_whitelist", "allow", "allow"])
        self.assertEqual(
            [(g["key"], g["label"], g["count"]) for g in data["groups"]],
            [("allow", "放行", 2), ("manual", "手动", 1),
             ("ssh_whitelist", "SSH 白名单", 3),
             ("fail2ban", "Fail2Ban 封禁", 2)])
        self.assertEqual(sum(g["count"] for g in data["groups"]),
                         len(data["rules"]))

    def test_priority_and_fallback(self):
        # Fail2Ban 备注优先于动作；白名单优先于放行；其余拒绝归手动。
        self.assertEqual(local_ufw.classify_rule("ALLOW", "by Fail2Ban x"),
                         "fail2ban")
        self.assertEqual(local_ufw.classify_rule("ALLOW", "ssh-whitelist"),
                         "ssh_whitelist")
        self.assertEqual(local_ufw.classify_rule("DENY", ""), "manual")
        self.assertEqual(local_ufw.classify_rule("LIMIT", ""), "allow")
        self.assertEqual(local_ufw.group_counts([])[0]["count"], 0)


class FrontendTest(unittest.TestCase):
    def test_grouped_collapsed_render(self):
        js = _read("web/static/js/firewall.js")
        self.assertIn("LOCAL_GROUPS", js)
        self.assertIn('key: "fail2ban", label: "Fail2Ban 封禁", open: false', js)
        self.assertIn('key: "ssh_whitelist", label: "SSH 白名单", open: false', js)
        self.assertIn('key: "allow", label: "放行", open: true', js)
        self.assertIn('key: "manual", label: "手动", open: true', js)
        self.assertIn("<details class=\\\"fw-group\\\"", js)
        self.assertIn("fw-group-count", js)
        # 筛选自动展开命中组、清空恢复默认折叠。
        self.assertIn("data-default-open", js)
        self.assertIn("group.open = q ? shown > 0", js)

    def test_compact_row_small_delete(self):
        js = _read("web/static/js/firewall.js")
        self.assertIn('class=\\"btn btn-sm fw-del\\"', js)
        self.assertNotIn("btn-danger\\\" data-delete-local", js)
        css = _read("web/static/css/pages-extra.css")
        self.assertIn(".fw-group-head", css)
        self.assertIn(".fw-del", css)
        self.assertIn("flex-wrap: nowrap", css)
        self.assertIn("white-space: nowrap", css)
        # 手机端删除按钮不再全宽大红。
        self.assertIn(".fw-rule .btn { width: auto;", css)
        self.assertNotIn(".fw-rule .btn { width: 100%;", css)


if __name__ == "__main__":
    unittest.main()
