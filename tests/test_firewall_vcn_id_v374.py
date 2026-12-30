#!/usr/bin/env python3
"""v3.74: --vcn-id 进 OCI CLI 白名单 + 防火墙账号/区域下拉不挤窄。"""
import pathlib
import unittest

from oci.client import _CLI_VALUE_FLAGS, _validate_cli_args

ROOT = pathlib.Path(__file__).resolve().parents[1]


class VcnIdAllowlistTest(unittest.TestCase):
    def test_vcn_id_allowed(self):
        self.assertIn("--vcn-id", _CLI_VALUE_FLAGS)
        checked = _validate_cli_args([
            "network", "security-list", "list",
            "--compartment-id", "comp1", "--vcn-id", "vcn1", "--all"])
        self.assertIn("--vcn-id", checked)

    def test_rust_spec_in_sync(self):
        for rel in ("rust/batch38-core/batch38_pure_spec.py",
                    "rust/batch38-core/src/main.rs"):
            self.assertIn("--vcn-id", (ROOT / rel).read_text(), rel)

    def test_dropdown_not_squeezed(self):
        # v3.74 曾用 min-width 168/148px 防挤窄，但一行布局在 390px
        # 把整页撑出横滚；v3.75 改两行等分（见 test_firewall_two_rows_v375）。
        css = (ROOT / "web/static/css/pages-extra.css").read_text()
        self.assertIn(".fw-head-row-selects .fw-field { flex: 1 1 0;",
                      css)


if __name__ == "__main__":
    unittest.main()
