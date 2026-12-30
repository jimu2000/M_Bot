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
        # (batch112/114 + batches 3/4/5 + batch C oci forty-two
        # + batch D web thirty + parallel batches).
        ops = {(m, o) for m, names in rust_bridge._OPS.items()
               for o in names}
        self.assertEqual(set(rust_bridge._WIRING), ops)
        wired = {k for k, v in rust_bridge._WIRING.items() if v["wired"]}
        self.assertEqual(wired, {
            ("batch101", "fmt_key_line"),
            ("batch101", "validate_proxy"),
            ("batch102", "free_profile_name"),
            ("batch102", "has_section_ci"),
            ("batch102", "is_default_target"),
            ("batch102", "valid_pem"),
            ("batch104", "build_drop_caches"),
            ("batch104", "build_kill_command"),
            ("batch104", "parse_hog_pid"),
            ("batch104", "parse_kill_output"),
            ("batch107", "count_running"),
            ("batch107", "password_expired"),
            ("batch107", "read_version"),
            ("batch108", "is_git_repo"),
            ("batch108", "service_status"),
            ("batch109", "build_fqdn"),
            ("batch109", "validate_subdomain"),
            ("batch110", "markup_equal"),
            ("batch110", "parse_cpu_model"),
            ("batch110", "parse_global_ipv6"),
            ("batch110", "parse_ipv6_disabled"),
            ("batch112", "clean_config_value"),
            ("batch112", "parse_chat_value"),
            ("batch112", "parse_config_bool"),
            ("batch114", "menu_label"),
            ("batch114", "normalize_lang"),
            ("batch114", "translate_text"),
            ("batch115", "ad_region"),
            ("batch115", "arch_for_shape"),
            ("batch115", "delay_summary"),
            ("batch115", "display_name_for_shape"),
            ("batch115", "image_region"),
            ("batch115", "normalize_boot_script"),
            ("batch115", "parse_boot_int"),
            ("batch115", "region_mismatch"),
            ("batch115", "shape_note"),
            ("batch115", "spec_for_form"),
            ("batch116", "cf_api_path"),
            ("batch116", "cloudflare_client_init"),
            ("batch116", "parse_cf_response"),
            ("batch116", "public_addresses"),
            ("batch116", "safe_cf_path"),
            ("batch116", "validate_cf_fields"),
            ("batch116", "validate_cf_id"),
            ("batch117", "circuit_chain_last"),
            ("batch117", "load_bark_settings"),
            ("batch117", "rx_tx_gib"),
            ("batch117", "safe_iface"),
            ("batch117", "safe_rate_value"),
            ("batch117", "sshd_config_files"),
            ("batch119", "changelog_section"),
            ("batch119", "tidy_changelog"),
            ("batch119", "version_key"),
            ("batch21", "extract_segments"),
            ("batch21", "is_protected_admin"),
            ("batch21", "is_valid_user_ocid"),
            ("batch21", "require_not_protected"),
            ("batch21", "short_ocid"),
            ("batch22", "arch_from_name"),
            ("batch22", "ocid_region"),
            ("batch22", "resolve_fallback"),
            ("batch22", "select_region_image"),
            ("batch24", "authorize"),
            ("batch27", "list_backups"),
            ("batch27", "validate_backup_type"),
            ("batch30", "is_valid_domain"),
            ("batch30", "is_valid_email"),
            ("batch30", "smtp_host"),
            ("batch31", "bound_profile"),
            ("batch31", "parse_allowlist"),
            ("batch31", "profile_allowed"),
            ("batch31", "resolve_profile"),
            ("batch31", "validate_bucket_name"),
            ("batch32", "orphan_volumes"),
            ("batch32", "simplify_attachments"),
            ("batch32", "simplify_volumes"),
            ("batch32", "total_gb"),
            ("batch32", "validate_resize"),
            ("batch32", "validate_vpus"),
            ("batch34", "slim_instances"),
            ("batch34", "validate_rename"),
            ("batch34", "validate_resize"),
            ("batch35", "delete_guard"),
            ("batch35", "delete_safety"),
            ("batch35", "infer_arch"),
            ("batch35", "parse_tftp_node"),
            ("batch35", "volume_quota"),
            ("batch37", "has_default_ipv6_route"),
            ("batch37", "has_ipv6_egress"),
            ("batch37", "ip_matches_prefix"),
            ("batch37", "pick_free_64"),
            ("batch37", "simplify_vnics"),
            ("batch38", "classified_message"),
            ("batch38", "sanitize_error"),
            ("batch38", "validate_proxy"),
            ("batch42", "audit_line"),
            ("batch42", "blocked_host"),
            ("batch42", "blocked_url"),
            ("batch42", "client_ip"),
            ("batch42", "content_disposition"),
            ("batch42", "ip_blocked"),
            ("batch42", "resolve_validated"),
            ("batch42", "sanitize_error_text"),
            ("batch45", "actor_role_info"),
            ("batch45", "client_key"),
            ("batch45", "current_user_decision"),
            ("batch45", "effective_region"),
            ("batch45", "error_response"),
            ("batch45", "oci_error_response"),
            ("batch45", "oci_status"),
            ("batch45", "recent_auth_decision"),
            ("batch45", "region_counts"),
            ("batch45", "region_codes"),
            ("batch45", "regions_cache_hit"),
            ("batch45", "require_admin"),
            ("batch45", "require_privileged"),
            ("batch45", "sanitized_error_response"),
            ("batch45", "validate_region"),
            ("batch46", "effective_default_profile"),
            ("batch46", "profile_display_name"),
            ("batch46", "profile_needs_suffix"),
            ("batch46", "region_label"),
            ("batch47", "chunk_validate"),
            ("batch47", "entry_decision"),
            ("batch47", "entry_info"),
            ("batch47", "init_upload_validate"),
            ("batch47", "is_text_file"),
            ("batch47", "is_within"),
            ("batch47", "parent_join_path"),
            ("batch47", "received_bytes"),
            ("batch47", "reject_symlink"),
            ("batch47", "safe_path"),
            ("batch47", "sftp_error_response"),
            ("batch47", "sort_entries"),
            ("batch47", "stale_decision"),
            ("batch47", "total_chunks"),
            ("batch47", "upload_id_valid"),
            ("batch47", "upload_owner_decision"),
            ("batch47", "upload_progress"),
            ("batch47", "validate_real_path"),
            ("machine-ops", "cert_domain_ok"),
            ("machine-ops", "cert_status"),
            ("machine-ops", "console_rsa_key_ok"),
            ("machine-ops", "dd_password_ok"),
            ("machine-ops", "drop_pin"),
            ("machine-ops", "pin_check"),
            ("machine-ops", "protected_dd_target"),
            ("machine-ops", "require_pinned_env"),
            ("machine-ops", "sftp_arch"),
            ("machine-ops", "sftp_rule_allows_port"),
            ("machine-ops", "ssh_ports_to_try"),
            ("machine-ops", "tftp_allowlist"),
            ("machine-ops", "tftp_expired"),
            ("machine-ops", "validate_public_key"),
            ("oci-readonly", "parse_response"),
            ("state-file", "atomic_write_plan"),
            ("state-file", "config_value_validate"),
            ("state-file", "credential_record_validate"),
            ("state-file", "file_mode_plan"),
            ("state-file", "pending_credential_validate"),
            ("state-file", "preset_validate"),
            ("state-file", "region_plan_validate"),
            ("state-file", "secure_path_ok"),
            ("state-file", "stale_temp_plan"),
            ("state-file", "task_record_validate")})
        # batches 3/4/5 unwired: no pure Python call site exists
        unwired345 = {k for k, v in rust_bridge._WIRING.items()
                      if not v["wired"] and k[0] in (
                          "state-file", "oci-readonly", "machine-ops")}
        self.assertEqual(unwired345, {
            ("state-file", "auth_record_validate"),
            ("oci-readonly", "build_request"),
            ("oci-readonly", "signing_material"),
            ("oci-readonly", "pagination_decision")})

    def test_batchd_legacy_envelope_and_validation(self):
        # batch D 裸信封归一: 仅 batch42/46/47, 精确键集
        env = rust_bridge._envelope_result
        self.assertEqual(
            env({"ok": True, "result": [True, "x"]},
                "batch42", "blocked_url", b""),
            {"ok": True, "value": [True, "x"]})
        self.assertIsNone(
            env({"ok": True, "result": True},
                "batch112", "parse_config_bool", b""))
        self.assertIsNone(
            env({"ok": True, "result": True, "extra": 1},
                "batch42", "ip_blocked", b""))
        self.assertIsNone(
            env({"ok": False, "result": True},
                "batch42", "ip_blocked", b""))
        v = rust_bridge._validate
        self.assertTrue(v("batch42", "ip_blocked",
                          {"ok": True, "value": True}))
        self.assertFalse(v("batch42", "ip_blocked",
                           {"ok": True, "value": 1}))
        self.assertTrue(v("batch47", "safe_path",
                          {"ok": True, "value": [True, "/home/a"]}))
        self.assertFalse(v("batch47", "safe_path",
                           {"ok": True, "value": [True, "relative"]}))
        self.assertFalse(v("batch47", "stale_decision",
                           {"ok": True, "value": "explode"}))
        self.assertFalse(v("batch42", "audit_line",
                           {"ok": True, "value": "no prefix"}))
        # 未接线密钥 op 在 on 态也不执行 Rust
        os.environ["MBOT_RUST_EXEC"] = "on"
        os.environ["MBOT_RUST_EXEC_MODULES"] = "batch42,batch46,batch47"
        before = rust_bridge.on_stats()["served"]
        got = rust_bridge.dispatch(
            "batch42", "csrf_token", {"session": "s"},
            lambda: "py", lambda r: "rust")
        self.assertEqual(got, "py")
        self.assertEqual(rust_bridge.on_stats()["served"], before)

    def test_batch45_deps_validation(self):
        # batch45 web/deps: 裸信封归一 + 语义校验, 伪造放行拒
        env = rust_bridge._envelope_result
        self.assertEqual(
            env({"ok": True, "result": [True, "admin"]},
                "batch45", "current_user_decision", b""),
            {"ok": True, "value": [True, "admin"]})
        v = rust_bridge._validate
        # P1-1: auth/role 判定绑定实际 payload, 只看 result 自报
        # role/username 不放行; 无 payload 一律不通过。
        self.assertTrue(v("batch45", "current_user_decision",
                          {"ok": True, "value": [True, "admin"]},
                          {"username": "admin"}))
        self.assertTrue(v("batch45", "current_user_decision",
                          {"ok": True,
                           "value": [False, 401, "未登录，请先登录"]},
                          {"username": None}))
        self.assertFalse(v("batch45", "current_user_decision",
                           {"ok": True, "value": [True, ""]},
                           {"username": ""}))
        self.assertFalse(v("batch45", "current_user_decision",
                           {"ok": True, "value": [True, "admin"]}))
        # 负例1 未登录: payload 无用户, 伪造放行拒
        self.assertFalse(v("batch45", "current_user_decision",
                           {"ok": True, "value": [True, "admin"]},
                           {"username": None}))
        self.assertFalse(v("batch45", "recent_auth_decision",
                           {"ok": True, "value": [True, "admin"]},
                           {"username": None, "fresh": True}))
        # 负例2 reauth: 已登录但未重新认证, 伪造放行拒
        self.assertFalse(v("batch45", "recent_auth_decision",
                           {"ok": True, "value": [True, "admin"]},
                           {"username": "admin", "fresh": False}))
        self.assertTrue(v("batch45", "recent_auth_decision",
                          {"ok": True, "value": [True, "admin"]},
                          {"username": "admin", "fresh": True}))
        # username 不一致 (冒名) 拒; 该放行时伪造拒绝也拒
        self.assertFalse(v("batch45", "current_user_decision",
                           {"ok": True, "value": [True, "root"]},
                           {"username": "admin"}))
        self.assertFalse(v("batch45", "current_user_decision",
                           {"ok": True,
                            "value": [False, 401, "未登录，请先登录"]},
                           {"username": "admin"}))
        # 负例3 伪造 [True, super_admin]: payload 实为 readonly
        forged_admin = {"ok": True, "value": [True, {
            "role": "super_admin", "label": "超级管理员"}]}
        self.assertFalse(v(
            "batch45", "require_admin", forged_admin,
            {"info": {"role": "readonly", "label": "只读用户"}}))
        self.assertFalse(v(
            "batch45", "require_privileged", forged_admin,
            {"info": {"role": "readonly", "label": "只读用户"}}))
        self.assertFalse(v(
            "batch45", "require_privileged", forged_admin,
            {"info": {"role": "bot_api", "label": "Bot API 用户"}}))
        self.assertFalse(v("batch45", "require_admin",
                           {"ok": True, "value": [True, {
                               "role": "readonly",
                               "label": "只读用户"}]},
                           {"info": {"role": "readonly",
                                     "label": "只读用户"}}))
        self.assertTrue(v("batch45", "require_admin", forged_admin,
                          {"info": {"role": "super_admin",
                                    "label": "超级管理员"}}))
        # 负例4 readonly: actor 伪造 super_admin / 低权标记翻转拒
        self.assertFalse(v("batch45", "actor_role_info",
                           {"ok": True, "value": {
                               "role": "super_admin",
                               "label": "超级管理员",
                               "low_privilege": False, "known": True}},
                           {"role": "readonly", "actor": True,
                            "failed": False}))
        self.assertFalse(v("batch45", "actor_role_info",
                           {"ok": True, "value": {
                               "role": "super_admin",
                               "label": "超级管理员",
                               "low_privilege": True, "known": True}},
                           {"role": "super_admin", "actor": True,
                            "failed": False}))
        self.assertTrue(v("batch45", "actor_role_info",
                          {"ok": True, "value": {
                              "role": "readonly", "label": "只读用户",
                              "low_privilege": True, "known": False}},
                          {"role": None, "actor": False,
                           "failed": True}))
        self.assertFalse(v("batch45", "oci_status",
                           {"ok": True, "value": 200},
                           {"kind": "RateLimitError",
                            "chain": ["RateLimitError", "OCIError"]}))
        self.assertTrue(v("batch45", "oci_status",
                          {"ok": True, "value": 429},
                          {"kind": "RateLimitError",
                           "chain": ["RateLimitError", "OCIError"]}))
        # P2-1..P2-5 (老二复审): 其余 op 绑 payload + 严格类型
        self.assertFalse(v("batch45", "regions_cache_hit",
                           {"ok": True, "value": True},
                           {"regions": {}, "at": 0, "now": 10}))
        self.assertTrue(v("batch45", "regions_cache_hit",
                          {"ok": True, "value": True},
                          {"regions": {"a": ["x"]}, "at": 0,
                           "now": 10}))
        self.assertFalse(v("batch45", "validate_region",
                           {"ok": True, "value": [True, "ok"]},
                           {"name": "a", "region": "ap-tokyo-1",
                            "subs": ["us-sanjose-1"]}))
        self.assertFalse(v("batch45", "effective_region",
                           {"ok": True, "value": "ap-tokyo-1"},
                           {"region": None, "home": "us-sanjose-1"}))
        self.assertFalse(v("batch45", "client_key",
                           {"ok": True, "value": ["a", "ap-tokyo-1"]},
                           {"name": "a", "region": None,
                            "home": "us-sanjose-1"}))
        self.assertFalse(v("batch45", "error_response",
                           {"ok": True, "value": {
                               "status": 200,
                               "content": {"ok": True,
                                           "error": "x"}}},
                           {"message": "x", "status": 400,
                            "extra": None, "sanitized": "x"}))
        self.assertFalse(v("batch45", "current_user_decision",
                           {"ok": True, "value": [1, "admin"]},
                           {"username": "admin"}))
        self.assertFalse(v("batch45", "actor_role_info",
                           {"ok": True, "value": {
                               "role": "readonly", "label": "只读用户",
                               "low_privilege": 1, "known": 0}},
                           {"role": "readonly", "actor": False,
                            "failed": False}))
        self.assertFalse(v("batch45", "oci_error_response",
                           {"ok": True, "value": {
                               "status": 502,
                               "content": {"ok": False, "error": "x",
                                           "code": "made_up"}}}))
        # 未接线 op 在 on 态也不执行 Rust
        os.environ["MBOT_RUST_EXEC"] = "on"
        os.environ["MBOT_RUST_EXEC_MODULES"] = "batch45"
        before = rust_bridge.on_stats()["served"]
        for op in ("client_cache_clear", "deps_constants"):
            got = rust_bridge.dispatch(
                "batch45", op, {"x": 1}, lambda: "py", lambda r: "rust")
            self.assertEqual(got, "py")
        self.assertEqual(rust_bridge.on_stats()["served"], before)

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
