#!/usr/bin/env python3
"""v3.75 防火墙页头两行：账号|区域一行，云/本机标签一行，无横滚。

此前账号+区域+标签+刷新挤一行 nowrap+横向滚动，390px 手机上
整页被撑出横向滚动（2026-12-30 截图）。两行后每行 flex 等分、
min-width:0；390px 真渲染实测 documentElement.scrollWidth == 390。
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class FirewallTwoRowsTest(unittest.TestCase):
    def test_template_two_rows_order(self):
        html = (ROOT / "web/templates/firewall.html").read_text()
        row_selects = html.index("fw-head-row-selects")
        row_tabs = html.index("fw-head-row-tabs")
        self.assertLess(row_selects, html.index("profile-select"))
        self.assertLess(html.index("profile-select"),
                        html.index("region-select"))
        self.assertLess(html.index("region-select"), row_tabs)
        self.assertLess(row_tabs, html.index("fw-tab-cloud"))
        self.assertLess(html.index("fw-tab-cloud"),
                        html.index("fw-tab-local"))
        self.assertLess(html.index("fw-tab-local"),
                        html.index("btn-refresh-firewall"))

    def test_css_no_nowrap_no_horizontal_scroll(self):
        css = (ROOT / "web/static/css/pages-extra.css").read_text()
        fw = css[css.index(".fw-head {"):css.index(".fw-intro")]
        self.assertIn("flex-direction: column", fw)
        self.assertNotIn("flex-wrap: nowrap", fw)
        self.assertNotIn("overflow-x: auto", fw)
        self.assertNotIn("min-width: 168px", css)
        self.assertNotIn("min-width: 148px", css)
        # 两行等分 + 可收缩，长选项名截断不撑宽。
        self.assertIn(".fw-head-row-selects .fw-field { flex: 1 1 0;",
                      css)
        self.assertIn(".fw-tab { flex: 1 1 0;", css)
        self.assertIn("text-overflow: ellipsis", css)


if __name__ == "__main__":
    unittest.main()
