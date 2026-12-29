#!/usr/bin/env python3
"""Batch B (tgbot batches 101-110/114) Rust wiring tests.

Covers the bridge registry/validation for the 22 wired ops without
needing built Rust binaries (fake script binaries + manifest, same
pattern as test_rust_bridge). Three-state proof against the real
binaries lives in rust/batchb_shadow_differential.py.
"""
import hashlib
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import rust_bridge  # noqa: E402

BATCHB_OPS = {
    ("batch101", "validate_proxy"), ("batch101", "fmt_key_line"),
    ("batch102", "free_profile_name"), ("batch102", "has_section_ci"),
    ("batch102", "valid_pem"), ("batch102", "is_default_target"),
    ("batch104", "parse_hog_pid"), ("batch104", "parse_kill_output"),
    ("batch104", "build_kill_command"),
    ("batch104", "build_drop_caches"),
    ("batch107", "count_running"), ("batch107", "password_expired"),
    ("batch107", "read_version"),
    ("batch108", "service_status"), ("batch108", "is_git_repo"),
    ("batch109", "validate_subdomain"), ("batch109", "build_fqdn"),
    ("batch110", "parse_cpu_model"),
    ("batch110", "parse_ipv6_disabled"),
    ("batch110", "parse_global_ipv6"), ("batch110", "markup_equal"),
    ("batch114", "menu_label"),
}
MODULES = ("batch101,batch102,batch104,batch107,batch108,"
           "batch109,batch110,batch114")


def _fake(root, name, script):
    bin_dir = os.path.join(root, "rust-bin")
    os.makedirs(bin_dir, exist_ok=True)
    os.chmod(bin_dir, 0o755)
    path = os.path.join(bin_dir, name)
    with open(path, "w") as fh:
        fh.write("#!/usr/bin/env python3\n" + script)
    os.chmod(path, 0o755)
    return path


def _manifest(root):
    bin_dir = os.path.join(root, "rust-bin")
    lines = []
    for name in sorted(os.listdir(bin_dir)):
        if name == "SHA256SUMS":
            continue
        with open(os.path.join(bin_dir, name), "rb") as fh:
            lines.append("%s  %s" % (
                hashlib.sha256(fh.read()).hexdigest(), name))
    with open(os.path.join(bin_dir, "SHA256SUMS"), "w") as fh:
        fh.write("\n".join(lines) + "\n")


class BatchBWiringTest(unittest.TestCase):
    def test_registry_complete_and_wired(self):
        for module, op in BATCHB_OPS:
            self.assertIn(op, rust_bridge._OPS[module])
            entry = rust_bridge._WIRING[(module, op)]
            self.assertTrue(entry["wired"], (module, op))
            self.assertIn("tgbot.", entry["site"])
            self.assertIn((module, op), rust_bridge._BATCHB_SPEC)
            if module != "batch114":
                self.assertEqual(
                    rust_bridge._BINARIES[module], module + "-core")
                self.assertIn(module, rust_bridge._BATCHB_MODULES)

    def test_unwired_batches_unregistered(self):
        # batch100/103/105/106/111: no op registered -> fail-closed
        for module in ("batch100", "batch103", "batch105",
                       "batch106", "batch111", "batch113"):
            self.assertNotIn(module, rust_bridge._BINARIES)
            self.assertNotIn(module, rust_bridge._OPS)

    def test_validate_rejects_markers_and_unknown_keys(self):
        good = {"ok": True, "valid": True, "error": None,
                "url": "socks5://127.0.0.1:1080"}
        self.assertTrue(rust_bridge._validate(
            "batch101", "validate_proxy", good))
        for bad in (dict(good, calls=[]), dict(good, logs=[]),
                    dict(good, extra=1), dict(good, valid=1),
                    {"ok": True}, dict(good, ok=False)):
            self.assertFalse(rust_bridge._validate(
                "batch101", "validate_proxy", bad), bad)

    def test_validate_semantic_bounds(self):
        self.assertFalse(rust_bridge._validate(
            "batch104", "parse_hog_pid", {"ok": True, "pid": -1}))
        self.assertFalse(rust_bridge._validate(
            "batch104", "build_drop_caches",
            {"ok": True, "command": "rm -rf /", "sudo": False}))
        self.assertFalse(rust_bridge._validate(
            "batch107", "count_running",
            {"ok": True, "running": 5, "total": 3}))
        self.assertFalse(rust_bridge._validate(
            "batch108", "service_status",
            {"ok": True, "state": "pwned"}))
        self.assertTrue(rust_bridge._validate(
            "batch114", "menu_label",
            {"ok": True, "text": "1. 开机(刷机)", "lang": "zh",
             "key": "menu.boot", "formatted": True, "source": "zh"}))


class BatchBDispatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        # bare {ok,result} envelope like the real batch101 crate
        _fake(self.root, "batch101-core",
              'import json,sys; json.load(sys.stdin);'
              'print(json.dumps({"ok":True,"result":'
              '{"ok":True,"valid":True,"error":None,'
              '"url":"socks5://127.0.0.1:1080"}}))')
        patcher = mock.patch.object(
            rust_bridge, "_INSTALL_ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        _manifest(self.root)
        rust_bridge._breaker["fails"] = 0
        rust_bridge._breaker["open_until"] = 0.0
        rust_bridge._shadow_last[0] = 0.0

    def call(self, mode, modules=MODULES):
        env = {"MBOT_RUST_EXEC": mode,
               "MBOT_RUST_EXEC_MODULES": modules}
        with mock.patch.dict(os.environ, env, clear=False):
            return rust_bridge.dispatch(
                "batch101", "validate_proxy",
                {"url": "socks5://127.0.0.1:1080"},
                lambda: "py", lambda r: r["valid"])

    def test_off_shadow_on(self):
        self.assertEqual(self.call("off"), "py")
        self.assertEqual(self.call("shadow"), "py")
        self.assertIs(self.call("on"), True)

    def test_module_not_allowlisted_fails_closed(self):
        self.assertEqual(self.call("on", modules="batch114"), "py")
        self.assertEqual(self.call("on", modules=""), "py")


if __name__ == "__main__":
    unittest.main()
