#!/usr/bin/env python3
"""开关 CSS 回归测试（v3.7）。

根因：pages-extra.css 的 `.form-row label{display:block}` 与 base.css 的
`.form-group label{display:block}` 特异性（0,1,1）高于裸 `.switch`（0,1,0），
把开关 label 的 inline-flex 压成 block，.switch-track span 塌陷，
只剩圆钮绝对定位压在标签文字上（创建实例页 5 个开关全中招）。

修复：base.css 用 `label.switch`（0,1,1 且后加载）+ .switch-track
display:inline-block 双保险。本测试锁住这两条，防止回退。
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


class TestSwitchCss(unittest.TestCase):
    def test_label_switch_outranks_form_row_label(self):
        base = _read("web/static/css/base.css")
        self.assertRegex(
            base,
            r"label\.switch\s*\{[^}]*display:\s*inline-flex",
            "开关必须是 label.switch + inline-flex，否则被 .form-row label 压成 block",
        )
        self.assertNotRegex(
            base,
            r"(?m)^\.switch\s*\{",
            "裸 .switch 特异性不够，不许回退",
        )

    def test_switch_track_not_collapsed(self):
        base = _read("web/static/css/base.css")
        m = re.search(r"\.switch-track\s*\{([^}]*)\}", base)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("display: inline-block", body)
        self.assertIn("width: 40px", body)
        self.assertIn("flex-shrink: 0", body)

    def test_all_switch_labels_in_create_page(self):
        html = _read("web/templates/create.html")
        switches = re.findall(r'<label class="switch"', html)
        self.assertEqual(len(switches), 5, "创建页应有 5 个开关行")
        tracks = re.findall(r'class="switch-track"', html)
        self.assertEqual(len(tracks), 5)


if __name__ == "__main__":
    unittest.main()
