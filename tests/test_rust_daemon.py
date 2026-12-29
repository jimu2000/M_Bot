"""第六批长驻 daemon 桥测试：MBOT_RUST_DAEMON 开关/回退/回滚。

daemon 内嵌已接线热 op 子集（5 个），桥按握手 ops 清单路由：
清单外已接线 op（如三/四/五批）直走 exec 核、不杀 daemon。

三路可区分：daemon served -> True，exec 回退 -> False，Python -> "py"
（parse_config_bool, extract=value）。假 daemon 是行协议 Python 脚本；
真二进制用例在 rust/daemon/target/release 存在时跑（差分全量见
rust/daemon/run_differential.py）。
"""
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rust_bridge

WIRED_OPS = ["batch112/parse_config_bool", "batch112/parse_chat_value",
             "batch112/clean_config_value", "batch114/normalize_lang",
             "batch114/translate_text"]

EXEC_FALSE = ('import json,sys; json.load(sys.stdin);'
              'print(json.dumps({"schema_version":1,'
              '"op":"parse_config_bool","ok":True,'
              '"result":{"ok":True,"value":False}}))')


def _fake_daemon(behavior, count_file):
    return (
        "import json,sys\n"
        "open(%r,'a').write('spawn\\n')\n"
        "for line in sys.stdin:\n"
        "    req=json.loads(line)\n"
        "    mod,op,rid=req.get('module'),req.get('op'),req.get('id')\n"
        "    if mod=='_daemon' and op=='ping':\n"
        "        ops=%r\n"
        "        print(json.dumps({'schema_version':1,'module':mod,"
        "'op':op,'ok':True,'id':rid,'result':{'ok':True,"
        "'daemon':'mbot-daemon','protocol':1,'ops':ops}}),flush=True)\n"
        "        continue\n"
        "%s\n"
    ) % (count_file, WIRED_OPS if behavior != "bad_ops" else WIRED_OPS + ["bogus/op"],
         {
             "ok": "    print(json.dumps({'schema_version':1,'module':mod,"
                   "'op':op,'ok':True,'id':rid,'result':{'ok':True,"
                   "'value':True}}),flush=True)",
             "bad_ops": "    print(json.dumps({'schema_version':1,"
                        "'module':mod,'op':op,'ok':True,'id':rid,"
                        "'result':{'ok':True,'value':True}}),flush=True)",
             "crash": "    sys.exit(3)",
             "refuse": "    print(json.dumps({'schema_version':1,"
                       "'module':mod,'op':op,'ok':False,'id':rid,"
                       "'error':{'code':'unsupported_op',"
                       "'message':'no'}}),flush=True)",
             "garbage": "    print('not json',flush=True)",
             "wrong_id": "    print(json.dumps({'schema_version':1,"
                         "'module':mod,'op':op,'ok':True,'id':9999,"
                         "'result':{'ok':True,'value':True}}),flush=True)",
             "hang": "    import time; time.sleep(30)",
         }[behavior])


class RustDaemonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.bin_dir = os.path.join(self.root, "rust-bin")
        os.makedirs(self.bin_dir)
        os.chmod(self.bin_dir, 0o755)
        self.count_file = os.path.join(self.root, "spawns")
        self._install("batch112-core", "#!/usr/bin/env python3\n"
                      + EXEC_FALSE + "\n")
        patcher = mock.patch.object(rust_bridge, "_INSTALL_ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(rust_bridge._daemon_shutdown)
        rust_bridge._daemon_shutdown()
        rust_bridge._daemon["cooldown_until"] = 0.0
        for key in rust_bridge._daemon_stats:
            rust_bridge._daemon_stats[key] = 0
        rust_bridge._breaker["fails"] = 0
        rust_bridge._breaker["open_until"] = 0.0
        rust_bridge._log_last.clear()
        rust_bridge._shadow_last[0] = 0.0
        self._manifest()

    def _install(self, name, content):
        path = os.path.join(self.bin_dir, name)
        with open(path, "w") as fh:
            fh.write(content)
        os.chmod(path, 0o755)
        return path

    def _install_daemon(self, behavior="ok"):
        self._install("daemon", "#!/usr/bin/env python3\n"
                      + _fake_daemon(behavior, self.count_file))
        self._manifest()

    def _manifest(self):
        lines = []
        for name in sorted(os.listdir(self.bin_dir)):
            if name == "SHA256SUMS":
                continue
            with open(os.path.join(self.bin_dir, name), "rb") as fh:
                lines.append("%s  %s" % (
                    hashlib.sha256(fh.read()).hexdigest(), name))
        with open(os.path.join(self.bin_dir, "SHA256SUMS"), "w") as fh:
            fh.write("\n".join(lines) + "\n")

    def _spawns(self):
        try:
            with open(self.count_file) as fh:
                return len(fh.read().splitlines())
        except OSError:
            return 0

    def call(self, env):
        with mock.patch.dict(os.environ, env, clear=False):
            for key in ("MBOT_RUST_EXEC", "MBOT_RUST_EXEC_MODULES",
                        "MBOT_RUST_DAEMON"):
                if key not in env:
                    os.environ.pop(key, None)
            os.environ.setdefault("MBOT_RUST_EXEC_MODULES",
                                  "batch112,batch114")
            return rust_bridge.dispatch(
                "batch112", "parse_config_bool", {"value": "yes"},
                lambda: "py", lambda r: r["value"])

    def test_daemon_off_by_default_never_spawns(self):
        self._install_daemon()
        self.assertIs(self.call({"MBOT_RUST_EXEC": "on"}), False)  # exec
        self.assertEqual(self._spawns(), 0)
        # unknown value also off
        self.assertIs(self.call({"MBOT_RUST_EXEC": "on",
                                 "MBOT_RUST_DAEMON": "bogus"}), False)
        self.assertEqual(self._spawns(), 0)

    def test_daemon_on_serves_and_reuses_one_process(self):
        self._install_daemon()
        env = {"MBOT_RUST_EXEC": "on", "MBOT_RUST_DAEMON": "on"}
        for _ in range(3):
            self.assertIs(self.call(env), True)  # daemon, not exec
        self.assertEqual(self._spawns(), 1)
        self.assertEqual(rust_bridge.daemon_stats()["served"], 3)
        self.assertEqual(rust_bridge.daemon_stats()["fallback_exec"], 0)

    def test_daemon_missing_falls_back_exec_with_cooldown(self):
        env = {"MBOT_RUST_EXEC": "on", "MBOT_RUST_DAEMON": "on"}
        self.assertIs(self.call(env), False)  # no daemon binary -> exec
        self.assertEqual(rust_bridge.daemon_stats()["fallback_exec"], 1)
        # binary appears during cooldown: still exec, no spawn attempt
        self._install_daemon()
        self.assertIs(self.call(env), False)
        self.assertEqual(self._spawns(), 0)
        self.assertGreaterEqual(
            rust_bridge.daemon_stats()["cooldown_skips"], 1)
        # cooldown over: daemon takes over
        rust_bridge._daemon["cooldown_until"] = 0.0
        self.assertIs(self.call(env), True)
        self.assertEqual(self._spawns(), 1)

    def test_daemon_failures_fall_back_exec(self):
        for behavior in ("crash", "refuse", "garbage", "wrong_id",
                         "bad_ops"):
            with self.subTest(behavior=behavior):
                rust_bridge._daemon_shutdown()
                rust_bridge._daemon["cooldown_until"] = 0.0
                self._install_daemon(behavior)
                env = {"MBOT_RUST_EXEC": "on", "MBOT_RUST_DAEMON": "on"}
                self.assertIs(self.call(env), False)  # exec fallback
                self.assertIsNone(rust_bridge._daemon["proc"])

    def test_unembedded_wired_op_goes_exec_daemon_stays(self):
        # daemon 内嵌 5 op；state-file 已接线但未内嵌 -> exec 核，
        # daemon 不被杀、不计 fallback、served 不增
        self._install_daemon()
        self._install("state-file", "#!/usr/bin/env python3\n"
                      "import json,sys; json.load(sys.stdin);"
                      "print(json.dumps({'schema_version':1,"
                      "'op':'config_value_validate','ok':True,"
                      "'result':{'ok':True,'valid':True,'issues':[],"
                      "'warnings':[],'mode':'single_line',"
                      "'original_length':1,'cleaned_length':1,"
                      "'would_change':False,'has_newline':False,"
                      "'has_surrounding_space':False,"
                      "'is_empty_after_clean':False}}))\n")
        self._manifest()
        env = {"MBOT_RUST_EXEC": "on", "MBOT_RUST_DAEMON": "on"}
        self.assertIs(self.call(env), True)  # daemon serves batch112
        with mock.patch.dict(os.environ, dict(
                env, MBOT_RUST_EXEC_MODULES="state-file")):
            got = rust_bridge.dispatch(
                "state-file", "config_value_validate", {"value": "x"},
                lambda: "py", lambda r: r["has_newline"])
        self.assertIs(got, False)  # exec 核结果
        self.assertIsNotNone(rust_bridge._daemon["proc"])
        self.assertEqual(rust_bridge.daemon_stats()["served"], 1)
        self.assertEqual(rust_bridge.daemon_stats()["fallback_exec"], 0)
        self.assertIs(self.call(env), True)  # daemon 仍可服务

    def test_daemon_hang_times_out_to_exec(self):
        self._install_daemon("hang")
        with mock.patch.dict(os.environ, {"MBOT_RUST_DAEMON": "on"}):
            result = rust_bridge._run("batch112", "parse_config_bool",
                                      {"value": "yes"}, timeout=0.3)
        self.assertEqual(result, {"ok": True, "value": False})  # exec
        self.assertIsNone(rust_bridge._daemon["proc"])

    def test_daemon_toggle_off_closes_process(self):
        self._install_daemon()
        env_on = {"MBOT_RUST_EXEC": "on", "MBOT_RUST_DAEMON": "on"}
        self.assertIs(self.call(env_on), True)
        self.assertIsNotNone(rust_bridge._daemon["proc"])
        # rollback: off -> exec result and daemon process closed
        self.assertIs(self.call({"MBOT_RUST_EXEC": "on"}), False)
        self.assertIsNone(rust_bridge._daemon["proc"])

    def test_shadow_with_daemon_counts_mismatch(self):
        self._install_daemon()  # daemon True, python "py" -> mismatch
        for key in rust_bridge._shadow_stats:
            rust_bridge._shadow_stats[key] = 0
        env = {"MBOT_RUST_EXEC": "shadow", "MBOT_RUST_DAEMON": "on"}
        self.assertEqual(self.call(env), "py")
        self.assertEqual(rust_bridge.shadow_stats()["mismatch"], 1)
        self.assertEqual(rust_bridge.daemon_stats()["served"], 1)

    def test_daemon_unverified_binary_never_runs(self):
        self._install_daemon()
        os.unlink(os.path.join(self.bin_dir, "SHA256SUMS"))
        env = {"MBOT_RUST_EXEC": "on", "MBOT_RUST_DAEMON": "on"}
        # no manifest: daemon and exec both refuse -> Python
        self.assertEqual(self.call(env), "py")
        self.assertEqual(self._spawns(), 0)

    @unittest.skipUnless(
        os.path.isfile(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "rust", "daemon", "target", "release", "mbot-daemon")),
        "real daemon binary not built")
    def test_real_daemon_all_wired_ops(self):
        src = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "rust", "daemon", "target", "release", "mbot-daemon")
        dst = os.path.join(self.bin_dir, "daemon")
        shutil.copyfile(src, dst)
        os.chmod(dst, 0o755)
        self._manifest()
        env = {"MBOT_RUST_EXEC": "on", "MBOT_RUST_DAEMON": "on",
               "MBOT_RUST_EXEC_MODULES": "batch112,batch114"}
        cases = [
            ("batch112", "parse_config_bool", {"value": "yes"}, True),
            ("batch112", "parse_chat_value", {"value": "-100123"}, -100123),
            ("batch112", "clean_config_value", {"value": " a\r\nb "}, "ab"),
            ("batch114", "normalize_lang", {"value": "中文"}, "zh"),
        ]
        with mock.patch.dict(os.environ, env):
            for module, op, payload, want in cases:
                got = rust_bridge.dispatch(
                    module, op, payload, lambda: "py",
                    lambda r: r.get("value", r.get("lang")))
                self.assertEqual(got, want, "%s/%s" % (module, op))
            text = rust_bridge.dispatch(
                "batch114", "translate_text",
                {"lang": "en", "key": "common.back", "kwargs": {}},
                lambda: "py", lambda r: r["text"])
            self.assertIn("Back", text)
        self.assertEqual(rust_bridge.daemon_stats()["served"], 5)
        self.assertEqual(rust_bridge.daemon_stats()["fallback_exec"], 0)


if __name__ == "__main__":
    unittest.main()
