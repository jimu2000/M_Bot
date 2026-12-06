#!/usr/bin/env python3
"""M_Bot v2.38.0: rescue-page shrink tutorial regression tests.

Covers: the zh/en static fragments exist and carry the full tutorial
(17 sections + appendix), contain no real values (placeholders only),
and are wired into the rescue page (card + i18n keys + rescue.js loader
that follows the panel language switch).

Run: python3 -m unittest tests.test_shrink_tutorial -v

Note: all literals below are placeholders, no real OCIDs / IPs / domains.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


# Same leak patterns as the build script: any hit means a real value
# slipped into a fragment that ships in the panel. 占位符（<...>）不在此列。
LEAK_RES = [
    re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    re.compile(r"ocid1\.[a-z0-9.]+[A-Za-z0-9]"),
    re.compile(r"136137|youu\.eu\.org|pvip\.eu\.org|iooc\.eu\.org|jimaa"),
    re.compile(r"\b(?:163\.192|129\.150|129\.159|149\.130)\b"),
    re.compile(r"2a02:[0-9a-fA-F:]+"),
    re.compile(r"ARM_2026|srv28164|1admin"),
]

ZH_HEADINGS = ["结论先行", "缩容是什么", "开始前：先查四项额度",
               "预缩文件系统到 44G", "面板操作三：提交缩容",
               "五步全程与实测耗时", "常见问题", "附录：命令速查"]
EN_HEADINGS = ["Bottom Line", "What Shrink Does",
               "Before You Start: Check Four Quotas",
               "Pre-Shrink the Filesystem", "Submit the Shrink",
               "Five Steps and Measured Timings",
               "FAQ", "Appendix: CLI Quick Reference"]

SHRINK_I18N_KEYS = ["rescue.shrink_title", "rescue.shrink_note",
                    "rescue.shrink_show", "rescue.shrink_hide",
                    "rescue.shrink_load_failed"]


class TestShrinkTutorialFragments(unittest.TestCase):
    """Static fragments: full content, redacted, panel-styled."""

    def test_fragments_exist_and_cover_all_sections(self):
        for lang, headings in (("zh", ZH_HEADINGS), ("en", EN_HEADINGS)):
            html = read(f"web/static/docs/shrink-tutorial-{lang}.html")
            for h in headings:
                self.assertIn(h, html, f"{lang} fragment missing section: {h}")
            self.assertEqual(html.count("<h2>"), 18,
                             f"{lang} fragment should have 18 h2 sections")

    def test_fragments_have_no_real_values(self):
        for lang in ("zh", "en"):
            html = read(f"web/static/docs/shrink-tutorial-{lang}.html")
            for rx in LEAK_RES:
                m = rx.search(html)
                if m is not None:
                    self.fail(f"{lang} fragment leaks a real value: "
                              f"{rx.pattern!r} -> {m.group(0)!r}")

    def test_fragments_avoid_coraza_trigger_phrase(self):
        # v2.38.1 回归：教程引用 OCI 报错原文时，逐字短语 "must be greater
        # than or equal to" 正好是 CRS php-errors.data 第 2046 行，
        # Coraza 规则 953100（PHP 信息泄露，severity error = 异常分 4）
        # 在响应体里命中，959100 按出站阈值 4 直接拦截——浏览器点开教程
        # 得 HTTP 403，而直连 127.0.0.1:9527 的 curl 却是 200（不走 nginx）。
        # 引用的报错现改用 "≥" 简写；短语一旦回来，本测试先失败。
        for lang in ("zh", "en"):
            html = read(f"web/static/docs/shrink-tutorial-{lang}.html")
            self.assertNotIn("greater than or equal to", html,
                             f"{lang} fragment contains a Coraza 953100 "
                             f"trigger phrase")

    def test_fragments_tables_are_panel_styled(self):
        for lang in ("zh", "en"):
            html = read(f"web/static/docs/shrink-tutorial-{lang}.html")
            self.assertEqual(html.count('<div class="table-wrap">'
                                        '<table class="data">'), 5,
                             f"{lang} fragment should wrap 5 tables")
            body = html.split("-->", 1)[1]  # skip the header comment
            self.assertNotIn("<html>", body)
            self.assertNotIn("<body>", body)
            self.assertIn('<div class="shrink-tutorial">', body)


class TestShrinkTutorialWiring(unittest.TestCase):
    """Rescue page wiring: card, i18n keys, loader, styles."""

    def test_rescue_page_has_tutorial_card(self):
        html = read("web/templates/rescue.html")
        self.assertIn('id="btn-shrink-tutorial"', html)
        self.assertIn('id="shrink-tutorial"', html)
        self.assertIn('data-i18n="rescue.shrink_title"', html)
        self.assertIn('data-i18n="rescue.shrink_note"', html)

    def test_i18n_keys_have_zh_and_en(self):
        js = read("web/static/js/i18n.js")
        for key in SHRINK_I18N_KEYS:
            m = re.search(re.escape(f'"{key}"') + r": \{ zh: \"(.+?)\", en: \"(.+?)\" \}",
                          js)
            self.assertIsNotNone(m, f"i18n.js missing {key}")
            self.assertTrue(m.group(1).strip(), f"{key} zh empty")
            self.assertTrue(m.group(2).strip(), f"{key} en empty")

    def test_rescue_js_loads_fragment_by_language(self):
        js = read("web/static/js/rescue.js")
        self.assertIn('/static/docs/shrink-tutorial-" + lang + ".html', js)
        self.assertIn("mbot-lang-change", js)
        self.assertIn("setShrinkOpen", js)
        self.assertNotIn("confirm(", js.replace("window.confirm", ""),
                         "tutorial loader must not use confirm()")

    def test_tutorial_css_scoped(self):
        css = read("web/static/css/base.css")
        self.assertIn(".shrink-tutorial h2", css)
        self.assertIn(".shrink-tutorial pre", css)


if __name__ == "__main__":
    unittest.main()
