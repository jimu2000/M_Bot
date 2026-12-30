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

    def test_dropdown_min_width(self):
        css = (ROOT / "web/static/css/pages-extra.css").read_text()
        self.assertIn("min-width: 168px", css)
        self.assertIn("#region-select { min-width: 148px; }", css)


if __name__ == "__main__":
    unittest.main()
