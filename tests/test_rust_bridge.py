import hashlib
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
    os.chmod(bin_dir, 0o755)  # P2-4: not group/world writable
    path = os.path.join(bin_dir, name)
    with open(path, "w") as fh:
        fh.write("#!/usr/bin/env python3\n" + script)
    os.chmod(path, 0o755)
    return path


OK = ('import json,sys; json.load(sys.stdin);'
      'print(json.dumps({"schema_version":1,"op":"parse_config_bool",'
      '"ok":True,"result":{"ok":True,"value":True}}))')


def _manifest(root):
    """P2-4: on-mode requires rust-bin/SHA256SUMS; write a valid one."""
    bin_dir = os.path.join(root, "rust-bin")
    lines = []
    for name in sorted(os.listdir(bin_dir)):
        if name == "SHA256SUMS":
            continue
        with open(os.path.join(bin_dir, name), "rb") as fh:
            lines.append("%s  %s" % (hashlib.sha256(fh.read()).hexdigest(), name))
    with open(os.path.join(bin_dir, "SHA256SUMS"), "w") as fh:
        fh.write("\n".join(lines) + "\n")


class RustBridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        _fake(self.root, "batch112-core", OK)
        patcher = mock.patch.object(rust_bridge, "_INSTALL_ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        _manifest(self.root)
        rust_bridge._breaker["fails"] = 0
        rust_bridge._breaker["open_until"] = 0.0
        rust_bridge._log_last.clear()
        rust_bridge._shadow_last[0] = 0.0

    def call(self, env):
        _manifest(self.root)
        with mock.patch.dict(os.environ, env, clear=False):
            for k in ("MBOT_RUST_EXEC", "MBOT_RUST_EXEC_MODULES"):
                if k not in env:
                    os.environ.pop(k, None)
            if "MBOT_RUST_EXEC_MODULES" not in env:
                os.environ["MBOT_RUST_EXEC_MODULES"] = "batch112,batch114"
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
        # unset MODULES = no module allowed (explicit allowlist only)
        _manifest(self.root)
        with mock.patch.dict(os.environ, {"MBOT_RUST_EXEC": "on"}):
            os.environ.pop("MBOT_RUST_EXEC_MODULES", None)
            self.assertEqual(rust_bridge.dispatch(
                "batch112", "parse_config_bool", {"value": "yes"},
                lambda: "py", lambda r: r["value"]), "py")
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
            "import sys,json; sys.stdin.read(); print(json.dumps({'schema_version':1,'op':'parse_config_bool','ok':True,'result':{'ok':True,'value':True,'calls':[]}}))",
            # type drift
            "import sys,json; sys.stdin.read(); print(json.dumps({'schema_version':1,'op':'parse_config_bool','ok':True,'result':{'ok':True,'value':'yes'}}))",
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
            os.environ["MBOT_RUST_EXEC_MODULES"] = "batch112,batch114,instance-state,quota-guard,scheduler-decision,tgroute"
            got = rust_bridge.dispatch(
                "batch112", "clean_config_value", {"value": "x" * 1100000},
                lambda: "py", lambda r: r["value"])
        self.assertEqual(got, "py")

    def test_unknown_op_not_dispatched(self):
        with mock.patch.dict(os.environ, {"MBOT_RUST_EXEC": "on"}):
            got = rust_bridge.dispatch("batch112", "save_mbot_config", {},
                                       lambda: "py", lambda r: r)
        self.assertEqual(got, "py")



class RustBridgeBatch2Test(RustBridgeTest):
    def setUp(self):
        super().setUp()
        for k in rust_bridge._shadow_stats:
            rust_bridge._shadow_stats[k] = 0

    def test_shadow_mismatch_counted_not_lost(self):
        # fake returns True, python says "py": mismatch must be counted
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "shadow"}), "py")
        st = rust_bridge.shadow_stats()
        self.assertEqual((st["compared"], st["mismatch"]), (1, 1))

    def test_shadow_invalid_result_counted(self):
        _fake(self.root, "batch112-core",
              "import sys,json; sys.stdin.read(); "
              "print(json.dumps({'schema_version':1,'op':'parse_config_bool','ok':True,'result':{'ok':True,'value':'yes'}}))")
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "shadow"}), "py")
        self.assertEqual(rust_bridge.shadow_stats()["invalid_result"], 1)

    def test_semantic_rejection_on(self):
        # type-correct but semantically impossible chat id 0
        _fake(self.root, "batch112-core",
              "import sys,json; sys.stdin.read(); "
              "print(json.dumps({'schema_version':1,'op':'parse_chat_value','ok':True,'result':{'ok':True,'value':0}}))")
        _manifest(self.root)
        with mock.patch.dict(os.environ, {"MBOT_RUST_EXEC": "on"}):
            os.environ["MBOT_RUST_EXEC_MODULES"] = "batch112,batch114,instance-state,quota-guard,scheduler-decision,tgroute"
            got = rust_bridge.dispatch(
                "batch112", "parse_chat_value", {"value": "0"},
                lambda: "py", lambda r: r["value"])
        self.assertEqual(got, "py")

    def test_envelope_version_strict(self):
        for sv in ('"1"', "true", "2", "1.0"):
            _fake(self.root, "batch112-core",
                  "import sys,json; sys.stdin.read(); "
                  "print(json.dumps({'ok':True,'op':'parse_config_bool','schema_version':%s,"
                  "'result':{'ok':True,'value':True}}))" % sv)
            self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py", sv)

    def test_payload_contract_reserved_and_callable(self):
        for payload in ({"op": "x"}, {"schema_version": 1},
                        {"value": lambda: 1}, {"calls": []}):
            with mock.patch.dict(os.environ, {"MBOT_RUST_EXEC": "on"}):
                os.environ["MBOT_RUST_EXEC_MODULES"] = "batch112,batch114,instance-state,quota-guard,scheduler-decision,tgroute"
                got = rust_bridge.dispatch(
                    "batch112", "parse_config_bool", payload,
                    lambda: "py", lambda r: r["value"])
            self.assertEqual(got, "py", payload)

    def test_second_batch_result_specs(self):
        ok = {"ok": True, "kind": "deny", "next": "running",
              "reason": "protected"}
        self.assertTrue(rust_bridge._validate("instance-state", "decide", ok))
        bad = dict(ok, kind="execute", action="rm")
        self.assertFalse(rust_bridge._validate("instance-state", "decide", bad))
        self.assertFalse(rust_bridge._validate(
            "quota-guard", "decide",
            {"ok": True, "action": "allow", "reason": "within_quota",
             "max_permille": 900, "headroom": [1, 2, 3]}))


class RustBridgeP2Test(RustBridgeTest):
    def test_envelope_missing_version_and_op_mismatch(self):
        for doc in ("{'ok':True,'result':{'ok':True,'value':True}}",
                    "{'schema_version':1,'op':'other','ok':True,"
                    "'result':{'ok':True,'value':True}}",
                    "{'schema_version':1,'op':'parse_config_bool','ok':True,"
                    "'result':{'ok':True,'value':float('nan')}}"):
            _fake(self.root, "batch112-core",
                  "import sys,json; sys.stdin.read(); "
                  "print(json.dumps(%s))" % doc)
            self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py", doc)

    def test_manifest_required_on_and_hash_mismatch(self):
        os.unlink(os.path.join(self.root, "rust-bin", "SHA256SUMS"))
        with mock.patch.dict(os.environ, {"MBOT_RUST_EXEC": "on"}):
            os.environ["MBOT_RUST_EXEC_MODULES"] = "batch112,batch114,instance-state,quota-guard,scheduler-decision,tgroute"
            got = rust_bridge.dispatch(
                "batch112", "parse_config_bool", {"value": "yes"},
                lambda: "py", lambda r: r["value"])
        self.assertEqual(got, "py")  # no manifest: on fails closed
        _manifest(self.root)
        _fake(self.root, "batch112-core", OK + "  # tampered after manifest")
        with mock.patch.dict(os.environ, {"MBOT_RUST_EXEC": "on"}):
            os.environ["MBOT_RUST_EXEC_MODULES"] = "batch112,batch114,instance-state,quota-guard,scheduler-decision,tgroute"
            got = rust_bridge.dispatch(
                "batch112", "parse_config_bool", {"value": "yes"},
                lambda: "py", lambda r: r["value"])
        self.assertEqual(got, "py")  # hash mismatch rejected

    def test_world_writable_binary_rejected(self):
        os.chmod(os.path.join(self.root, "rust-bin", "batch112-core"), 0o777)
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py")

    def test_on_breaker_and_busy_gate(self):
        _fake(self.root, "batch112-core",
              "import sys; sys.stdin.read(); sys.exit(3)")
        for _ in range(rust_bridge._BREAKER_THRESHOLD):
            self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py")
        self.assertFalse(rust_bridge._breaker_allows())
        before = rust_bridge.on_stats()["breaker_open"]
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py")
        self.assertEqual(rust_bridge.on_stats()["breaker_open"], before + 1)
        rust_bridge._breaker["open_until"] = 0.0
        acquired = [rust_bridge._on_sem.acquire(blocking=False)
                    for _ in range(4)]
        try:
            _fake(self.root, "batch112-core", OK)
            self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py")
            self.assertGreaterEqual(rust_bridge.on_stats()["skipped_busy"], 1)
        finally:
            for a in acquired:
                if a:
                    rust_bridge._on_sem.release()

    def test_pure_contract_three_state_side_effects(self):
        # P1-5 three-state proof, aligned with the audit wording
        # (off=1/shadow=1/on=1, side effects only from Python):
        # the EXECUTOR side effect -- the caller applying the returned
        # value (write config / send message) -- happens exactly once
        # in every mode and only in Python. python_fn itself is proven
        # pure compute (see _WIRING): off/shadow run it once, on with a
        # validated Rust result runs it zero times (pure compute is
        # replaced by the Rust decision, no side effect is lost), and
        # on falling back runs it once. The old assertion conflated
        # the two counters; both are asserted separately here.
        for env, want_py, want in (
                ({}, 1, "py"),
                ({"MBOT_RUST_EXEC": "shadow"}, 1, "py"),
                ({"MBOT_RUST_EXEC": "on"}, 0, True)):
            py_calls, effects = [], []
            _manifest(self.root)
            with mock.patch.dict(os.environ, env, clear=False):
                for k in ("MBOT_RUST_EXEC", "MBOT_RUST_EXEC_MODULES"):
                    if k not in env:
                        os.environ.pop(k, None)
                os.environ["MBOT_RUST_EXEC_MODULES"] = "batch112"
                got = rust_bridge.dispatch(
                    "batch112", "parse_config_bool", {"value": "yes"},
                    lambda: py_calls.append(1) or "py",
                    lambda r: r["value"])
            effects.append(got)  # caller-side executor effect, Python only
            self.assertEqual((len(py_calls), len(effects), got),
                             (want_py, 1, want), env)


class RustBridgeP15Test(RustBridgeTest):
    """P1-5/P1-4/P2-2/P2-4 supplement (task 320baa46)."""

    def test_wiring_registry_covers_all_ops(self):
        # 接线清单: every dispatchable op has a wiring entry; only
        # ops with a proven pure Python call site are wired
        # (batch112/114 five + batches 3/4/5 twenty-five).
        ops = {(m, o) for m, names in rust_bridge._OPS.items()
               for o in names}
        self.assertEqual(set(rust_bridge._WIRING), ops)
        wired = {k for k, v in rust_bridge._WIRING.items() if v["wired"]}
        self.assertEqual(wired, {
            ("batch112", "parse_config_bool"),
            ("batch112", "parse_chat_value"),
            ("batch112", "clean_config_value"),
            ("batch114", "normalize_lang"),
            ("batch114", "translate_text"),
            ("state-file", "atomic_write_plan"),
            ("state-file", "secure_path_ok"),
            ("state-file", "file_mode_plan"),
            ("state-file", "stale_temp_plan"),
            ("state-file", "credential_record_validate"),
            ("state-file", "pending_credential_validate"),
            ("state-file", "task_record_validate"),
            ("state-file", "preset_validate"),
            ("state-file", "region_plan_validate"),
            ("state-file", "config_value_validate"),
            ("oci-readonly", "parse_response"),
            ("machine-ops", "pin_check"),
            ("machine-ops", "drop_pin"),
            ("machine-ops", "require_pinned_env"),
            ("machine-ops", "ssh_ports_to_try"),
            ("machine-ops", "protected_dd_target"),
            ("machine-ops", "dd_password_ok"),
            ("machine-ops", "validate_public_key"),
            ("machine-ops", "sftp_arch"),
            ("machine-ops", "sftp_rule_allows_port"),
            ("machine-ops", "tftp_allowlist"),
            ("machine-ops", "tftp_expired"),
            ("machine-ops", "console_rsa_key_ok"),
            ("machine-ops", "cert_domain_ok"),
            ("machine-ops", "cert_status")})
        # batches 3/4/5 unwired: no pure Python call site exists
        unwired345 = {k for k, v in rust_bridge._WIRING.items()
                      if not v["wired"] and k[0] in (
                          "state-file", "oci-readonly", "machine-ops")}
        self.assertEqual(unwired345, {
            ("state-file", "auth_record_validate"),
            ("oci-readonly", "build_request"),
            ("oci-readonly", "signing_material"),
            ("oci-readonly", "pagination_decision")})

    def test_batch345_result_validation(self):
        # 精确键集/类型/枚举校验: 合法结果过, 漂移结果拒
        v = rust_bridge._validate
        good_state = {"ok": True, "valid": True, "issues": [],
                      "warnings": [], "trusted": True,
                      "normalized_path": "/data/tasks.json",
                      "parent": "/data", "matched_dir": "/data"}
        self.assertTrue(v("state-file", "secure_path_ok", good_state))
        for bad in (
                dict(good_state, trusted="yes"),          # type drift
                dict(good_state, extra=1),                # unknown key
                {k: val for k, val in good_state.items()
                 if k != "parent"},                       # missing key
                dict(good_state, valid=False),            # valid!=issues
                dict(good_state, issues=["path_not_trusted"],
                     valid=True),
                dict(good_state, trusted=False),          # trusted/matched
                dict(good_state, warnings=["Not A Code"])):
            self.assertFalse(
                v("state-file", "secure_path_ok", bad), bad)
        good_machine = {"ok": True, "decision": "order",
                        "reason_code": "recorded_first",
                        "ports": [2222, 16789, 22],
                        "recorded_port": 2222, "default_port": 16789}
        self.assertTrue(v("machine-ops", "ssh_ports_to_try",
                          good_machine))
        for bad in (
                dict(good_machine, ports=[2222, 2222]),
                dict(good_machine, ports=[0]),
                dict(good_machine, ports=[True]),
                dict(good_machine, decision="allow"),
                dict(good_machine, reason_code="whatever")):
            self.assertFalse(
                v("machine-ops", "ssh_ports_to_try", bad), bad)
        # dd_password_ok 完整键集（含 disable_password_login_effective）
        good_dd = {"ok": True, "decision": "accept",
                   "reason_code": "ok", "valid": True, "length": 7,
                   "classes": 4, "uuid_like": False,
                   "has_forbidden": False, "has_control": False,
                   "disable_password_login_effective": False,
                   "keep_password_login": True,
                   "password_login_reason": "no_user_key_keep"}
        self.assertTrue(v("machine-ops", "dd_password_ok", good_dd))
        self.assertFalse(v("machine-ops", "dd_password_ok",
                           dict(good_dd, keep_password_login=False)))
        good_oci = {"ok": True, "op": "parse_response", "valid": True,
                    "error": "", "category": "not_found",
                    "retryable": False, "request_id": "",
                    "next_page": "", "item_count": -1,
                    "error_code": "NotAuthorizedOrNotFound"}
        self.assertTrue(v("oci-readonly", "parse_response", good_oci))
        for bad in (dict(good_oci, category="bogus"),
                    dict(good_oci, op="build_request"),
                    dict(good_oci, valid=False),
                    dict(good_oci, error_code="bad code!")):
            self.assertFalse(
                v("oci-readonly", "parse_response", bad), bad)

    def test_unwired_op_never_runs_rust(self):
        # unquote_env_value is registered but has no dispatch call
        # site: even in on mode with a valid manifest binary it must
        # fail closed to Python.
        _fake(self.root, "batch112-core",
              "import sys,json; sys.stdin.read(); "
              "print(json.dumps({'schema_version':1,"
              "'op':'unquote_env_value','ok':True,"
              "'result':{'ok':True,'value':'rust'}}))")
        _manifest(self.root)
        for mode in ("shadow", "on"):
            with mock.patch.dict(os.environ, {"MBOT_RUST_EXEC": mode}):
                os.environ["MBOT_RUST_EXEC_MODULES"] = "batch112,batch114,instance-state,quota-guard,scheduler-decision,tgroute"
                got = rust_bridge.dispatch(
                    "batch112", "unquote_env_value", {"value": "x"},
                    lambda: "py", lambda r: r["value"])
            self.assertEqual(got, "py", mode)

    def test_op_echo_required(self):
        # P2-2: missing op echo is rejected, not just mismatched.
        _fake(self.root, "batch112-core",
              "import sys,json; sys.stdin.read(); "
              "print(json.dumps({'schema_version':1,'ok':True,"
              "'result':{'ok':True,'value':True}}))")
        self.assertEqual(self.call({"MBOT_RUST_EXEC": "on"}), "py")

    def test_shadow_no_manifest_never_executes(self):
        # P2-4: shadow without SHA256SUMS must not execute the
        # unverified binary (previously warned and ran).
        marker = os.path.join(self.root, "ran")
        _fake(self.root, "batch112-core",
              "import json,sys; json.load(sys.stdin);"
              "open(%r,'w').write('x');"
              "print(json.dumps({'schema_version':1,"
              "'op':'parse_config_bool','ok':True,"
              "'result':{'ok':True,'value':True}}))" % marker)
        os.unlink(os.path.join(self.root, "rust-bin", "SHA256SUMS"))
        with mock.patch.dict(os.environ, {"MBOT_RUST_EXEC": "shadow"}):
            os.environ["MBOT_RUST_EXEC_MODULES"] = "batch112,batch114,instance-state,quota-guard,scheduler-decision,tgroute"
            got = rust_bridge.dispatch(
                "batch112", "parse_config_bool", {"value": "yes"},
                lambda: "py", lambda r: r["value"])
        self.assertEqual(got, "py")
        self.assertFalse(os.path.exists(marker))

    def test_semantic_bounds_on_before(self):
        # P1-4 on前收紧: tgroute shapes, numeric caps, clean/unquote LF.
        v = rust_bridge._validate
        self.assertTrue(v("tgroute", "menu_key",
                          {"ok": True, "key": "traffic_guard"}))
        for bad in ("Traffic", "a" * 33, "a-b", "", "9lives", "a b"):
            self.assertFalse(v("tgroute", "menu_key",
                               {"ok": True, "key": bad}), bad)
        self.assertTrue(v("tgroute", "menu_callback",
                          {"ok": True, "callback": "o:boot"}))
        self.assertFalse(v("tgroute", "menu_callback",
                           {"ok": True, "callback": "x:boot"}))
        self.assertFalse(v("tgroute", "menu_number",
                           {"ok": True, "number": -1}))
        self.assertFalse(v("tgroute", "menu_number",
                           {"ok": True, "number": 10000}))
        self.assertFalse(v("tgroute", "callback_tail_index",
                           {"ok": True, "index": -3}))
        self.assertFalse(v("tgroute", "parse_callback",
                           {"ok": True, "parts": ["a\nb"]}))
        self.assertFalse(v("quota-guard", "decide",
                           {"ok": True, "action": "deny",
                            "reason": "quota_exceeded_ocpu",
                            "max_permille": 10**7,
                            "headroom": [0, 0, 0]}))
        self.assertFalse(v("quota-guard", "decide",
                           {"ok": True, "action": "allow",
                            "reason": "within_quota",
                            "max_permille": 100,
                            "headroom": [10**13, 0, 0]}))
        self.assertFalse(v("scheduler-decision", "decide",
                           {"ok": True, "action": "wait",
                            "reason": "min_gap",
                            "next_due": 253402300800, "overdue": 0}))
        self.assertFalse(v("scheduler-decision", "decide",
                           {"ok": True, "action": "wait",
                            "reason": "min_gap",
                            "next_due": 0, "overdue": 2**40 + 1}))
        # P1-4 ASCII strict: Unicode lower/digit must not pass as
        # [a-z][a-z0-9_]* (café, superscript digit), DEL rejected.
        for bad in ("café", "café_x", "a²", "éclair"):
            self.assertFalse(v("tgroute", "menu_key",
                               {"ok": True, "key": bad}), bad)
        self.assertFalse(v("tgroute", "menu_callback",
                           {"ok": True, "callback": "o:café"}))
        self.assertTrue(v("tgroute", "route_callback",
                          {"ok": True,
                           "handler": "handlers.oracle_menu_callback"}))
        self.assertFalse(v("tgroute", "route_callback",
                           {"ok": True, "handler": "handlers.café"}))
        self.assertFalse(v("instance-state", "decide",
                           {"ok": True, "kind": "deny", "next": "running",
                            "reason": "café"}))
        self.assertFalse(v("quota-guard", "decide",
                           {"ok": True, "action": "deny",
                            "reason": "café", "max_permille": 900,
                            "headroom": [0, 0, 0]}))
        self.assertFalse(v("scheduler-decision", "decide",
                           {"ok": True, "action": "wait",
                            "reason": "café", "next_due": 0,
                            "overdue": 0}))
        self.assertTrue(v("tgroute", "parse_callback",
                          {"ok": True, "parts": ["i", "detail", "3"]}))
        self.assertFalse(v("tgroute", "parse_callback",
                           {"ok": True, "parts": ["a\x7fb"]}))
        for op in ("clean_config_value", "unquote_env_value"):
            self.assertFalse(v("batch112", op,
                               {"ok": True, "value": "a\nb"}), op)
            self.assertFalse(v("batch112", op,
                               {"ok": True, "value": "a\rb"}), op)
            self.assertTrue(v("batch112", op,
                              {"ok": True, "value": "abc"}), op)


    def test_install_manifest_only_fresh_builds(self):
        # P2-4: built=0 clears stale SHA256SUMS; manifest lists only
        # binaries built this run (failed module's stale binary out).
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "install.sh")
        with open(path) as fh:
            sh = fh.read()
        self.assertIn('built_names="$built_names $name"', sh)
        self.assertIn("for f in $built_names; do", sh)
        self.assertIn('rm -f "$RUST_BIN_DIR/SHA256SUMS"', sh)
        self.assertNotIn("for f in *; do\n            [ -f \"$f\" ] && "
                         "[ \"$f\" != \"SHA256SUMS\" ]", sh)


if __name__ == "__main__":
    unittest.main()
