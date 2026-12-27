import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rust_bridge


def _fake(root, name, script):
    bin_dir = os.path.join(root, "rust-bin")
    os.makedirs(bin_dir, exist_ok=True)
    path = os.path.join(bin_dir, name)
    with open(path, "w") as fh:
        fh.write("#!/usr/bin/env python3\n" + script)
    os.chmod(path, 0o755)
    return path


OK = ('import json,sys; json.load(sys.stdin);'
      'print(json.dumps({"ok":True,"result":{"ok":True,"value":True}}))')


class RustBridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        _fake(self.root, "batch112-core", OK)
        patcher = mock.patch.object(rust_bridge, "_INSTALL_ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        rust_bridge._log_last.clear()
        rust_bridge._shadow_last[0] = 0.0

    def call(self, env):
        with mock.patch.dict(os.environ, env, clear=False):
            for k in ("MBOT_RUST_EXEC", "MBOT_RUST_EXEC_MODULES"):
                if k not in env:
                    os.environ.pop(k, None)
            return rust_bridge.dispatch(
                "batch112", "parse_config_bool", {"value": "yes"},
                lambda: "py", lambda r: r["value"])

    def test_off_and_unknown_mode(self):
        self.assertEqual(self.call({}), "py")
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "bogus"}), "py")

    def test_on_and_shadow(self):
        self.assertIs(self.call({"MBOT_RUST_EXEC": "on"}), True)
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "shadow"}), "py")

    def test_modules_fail_closed(self):
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "on",
                                    "MBOT_RUST_EXEC_MODULES": ""}), "py")
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "on",
                                    "MBOT_RUST_EXEC_MODULES": "nope,,batch112,batch112"}), True)
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "on",
                                    "MBOT_RUST_EXEC_MODULES": "batch114"}), "py")

    def test_missing_binary_fallback(self):
        os.unlink(os.path.join(self.root, "rust-bin", "batch112-core"))
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py")

    def test_symlink_escape_rejected(self):
        outside = os.path.join(self.root, "evil")
        with open(outside, "w") as fh:
            fh.write("#!/bin/sh\necho hi\n")
        os.chmod(outside, 0o755)
        link = os.path.join(self.root, "rust-bin", "batch112-core")
        os.unlink(link)
        os.symlink(outside, link)
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py")

    def test_bad_outputs_fallback(self):
        scripts = [
            "import sys; sys.stdin.read(); print('not json')",
            "import sys; sys.stdin.read(); print('{\"ok\":false}')",
            # side-effect marker must be rejected
            "import sys,json; sys.stdin.read(); print(json.dumps({'ok':True,'result':{'ok':True,'value':True,'calls':[]}}))",
            # type drift
            "import sys,json; sys.stdin.read(); print(json.dumps({'ok':True,'result':{'ok':True,'value':'yes'}}))",
            "import sys; sys.stdin.read(); sys.exit(3)",
        ]
        for script in scripts:
            _fake(self.root, "batch112-core", script)
            self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py", script)

    def test_stdout_cap_and_timeout(self):
        _fake(self.root, "batch112-core",
              "import sys; sys.stdin.read(); sys.stdout.write('x'*2000000)")
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py")
        _fake(self.root, "batch112-core",
              "import sys,time; sys.stdin.read(); time.sleep(5)")
        with mock.patch.object(rust_bridge, "_TIMEOUT_ON", 0.3):
            self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py")

    def test_stderr_cap(self):
        _fake(self.root, "batch112-core",
              "import sys; sys.stdin.read(); sys.stderr.write('e'*200000)")
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py")

    def test_stdin_cap(self):
        with mock.patch.dict(os.environ, {"MBOT_RUST_EXEC": "on"}):
            os.environ.pop("MBOT_RUST_EXEC_MODULES", None)
            got = rust_bridge.dispatch(
                "batch112", "clean_config_value", {"value": "x" * 1100000},
                lambda: "py", lambda r: r["value"])
        self.assertEqual(got, "py")

    def test_unknown_op_not_dispatched(self):
        with mock.patch.dict(os.environ, {"MBOT_RUST_EXEC": "on"}):
            got = rust_bridge.dispatch("batch112", "save_mbot_config", {},
                                       lambda: "py", lambda r: r)
        self.assertEqual(got, "py")


if __name__ == "__main__":
    unittest.main()
