"""batchA（115-119）接线注册表/校验/fail-closed 测试。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import rust_bridge  # noqa: E402

WIRED = {
    ("batch115", "parse_boot_int"), ("batch115", "shape_note"),
    ("batch115", "arch_for_shape"), ("batch115", "image_region"),
    ("batch115", "delay_summary"), ("batch115", "spec_for_form"),
    ("batch115", "ad_region"), ("batch115", "region_mismatch"),
    ("batch115", "display_name_for_shape"),
    ("batch115", "normalize_boot_script"),
    ("batch116", "validate_cf_id"), ("batch116", "safe_cf_path"),
    ("batch116", "cf_api_path"),
    ("batch116", "cloudflare_client_init"),
    ("batch116", "parse_cf_response"),
    ("batch116", "validate_cf_fields"),
    ("batch116", "public_addresses"),
    ("batch117", "load_bark_settings"),
    ("batch117", "safe_iface"),
    ("batch117", "sshd_config_files"),
    ("batch117", "rx_tx_gib"),
    ("batch117", "circuit_chain_last"),
    ("batch117", "safe_rate_value"),
    ("batch119", "version_key"),
    ("batch119", "changelog_section"),
    ("batch119", "tidy_changelog"),
}


class BatchAWiringTest(unittest.TestCase):
    def test_registry_complete(self):
        ops = {(m, o) for m in rust_bridge._BATCHA_MODULES
               for o in rust_bridge._OPS[m]}
        self.assertEqual(len(ops), 103)
        self.assertTrue(ops <= set(rust_bridge._WIRING))
        wired = {k for k in ops if rust_bridge._WIRING[k]["wired"]}
        self.assertEqual(wired, WIRED)
        self.assertEqual(set(rust_bridge._BATCHA_SPEC), WIRED)
        # batch118 全 fail-closed（无纯判定消费点）
        self.assertFalse(any(
            rust_bridge._WIRING[("batch118", o)]["wired"]
            for o in rust_bridge._OPS["batch118"]))

    def test_validate_positive_and_negative(self):
        v = rust_bridge._validate
        self.assertTrue(v("batch115", "parse_boot_int",
                          {"ok": True, "value": 42, "error": None}))
        self.assertTrue(v("batch115", "parse_boot_int",
                          {"ok": False, "value": 0,
                           "error": "请输入整数"}))
        # 守卫域外形态（intel/custom）校验层亦拒绝
        self.assertFalse(v("batch115", "shape_note",
                           {"ok": True,
                            "shape": "VM.Standard.E4.Flex",
                            "cpu": "intel", "note": "x"}))
        # calls 非空 = 副作用标记，拒绝
        self.assertFalse(v("batch116", "validate_cf_id",
                           {"ok": False, "error_type": "ValueError",
                            "message": "x",
                            "calls": [{"call": "request"}]}))
        self.assertTrue(v("batch116", "validate_cf_id",
                          {"ok": False, "error_type": "ValueError",
                           "message": "x", "calls": []}))
        # 未知键/类型漂移拒绝
        self.assertFalse(v("batch119", "version_key",
                           {"ok": True, "version": "3.56",
                            "tag": "v1.2.3", "matched": True,
                            "key": [1, 2, 3], "calls": [],
                            "logs": [], "extra": 1}))
        self.assertFalse(v("batch117", "safe_iface",
                           {"ok": True, "iface": None,
                            "calls": [], "logs": []}))
        # 未接线 op 无校验规格
        self.assertFalse(v("batch118", "aws_provider",
                           {"ok": True}))

    def test_unwired_never_runs_rust(self):
        with unittest.mock.patch.dict(
                os.environ,
                {"MBOT_RUST_EXEC": "on",
                 "MBOT_RUST_EXEC_MODULES":
                 "batch115,batch116,batch117,batch118,batch119"}):
            for module, op in (("batch115", "toggle_boot_row"),
                               ("batch116", "cf_request"),
                               ("batch117", "trip_circuit"),
                               ("batch118", "aws_provider"),
                               ("batch119", "gh_command")):
                before = rust_bridge.on_stats()["served"]
                got = rust_bridge.dispatch(
                    module, op, {}, lambda: "py",
                    lambda r: "rust")
                self.assertEqual(got, "py", (module, op))
                self.assertEqual(
                    rust_bridge.on_stats()["served"], before)

    def test_envelope_variants(self):
        result = {"ok": True, "value": 1, "error": None}
        for doc in ({"ok": True, "result": result},
                    {"ok": True, "schema_version": 1,
                     "result": result},
                    {"ok": True, "schema_version": 1,
                     "op": "parse_boot_int", "result": result}):
            self.assertEqual(
                rust_bridge._envelope_result(
                    doc, "batch115", "parse_boot_int", b""),
                result)
        for doc in ({"ok": True, "schema_version": 2,
                     "result": result},
                    {"ok": True, "op": "other", "result": result},
                    {"ok": True, "result": result, "extra": 1},
                    {"ok": False, "result": result}):
            self.assertIsNone(
                rust_bridge._envelope_result(
                    doc, "batch115", "parse_boot_int", b""))


if __name__ == "__main__":
    unittest.main()
