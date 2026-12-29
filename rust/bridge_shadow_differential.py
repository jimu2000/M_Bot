#!/usr/bin/env python3
"""Batches 3/4/5 shadow 双跑差分：真实 Python 调用点三态比对。

对 _WIRING 中 wired=True 的 25 个 op（state-file 10 / oci-readonly 1 /
machine-ops 14），逐例在 off / shadow / on 三态调用生产函数，
断言返回值（含异常类型+文案、文件/store 副作用快照）完全一致；
shadow 必须真的与 Rust 比较（compared 计数逐例 +1，mismatch /
invalid_result / run_failed 全程为 0），on 必须真的由 Rust 服务
（served 逐例 +1）。守卫输入（语义差异只走 Python 的形态）单独
标注 expect_rust=False，断言其不触发 Rust 比较。未接线的 4 个 op
断言 on 态也不执行 Rust。

用法（先构建三个 crate）：
  export PATH=$HOME/.cargo/bin:$PATH
  for d in state-file oci-readonly machine-ops; do
    cargo build --release --manifest-path rust/$d/Cargo.toml; done
  python3 rust/bridge_shadow_differential.py
需要生产依赖（telegram/fastapi 等，见 requirements.txt）才能导入
boot_form / cert 调用点；缺依赖时对应例记为 skipped 并在结尾报出。
"""
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("MBOT_RUST_EXEC", None)
os.environ.pop("MBOT_RUST_EXEC_MODULES", None)

import rust_bridge  # noqa: E402

CASES = []  # (op, name, fn, expect_rust)
SKIPPED = []


def case(op, name, fn, expect_rust=True):
    CASES.append((op, name, fn, expect_rust))


def capture(fn):
    try:
        return ("ok", fn())
    except Exception as exc:  # noqa: BLE001 - 差分比对异常形态
        return ("err", type(exc).__name__, str(exc))


# ---------------- state-file ----------------

def _secure_io_cases():
    from tgbot import _secure_io as sio

    def atomic(path_suffix, mode=0o600):
        def run():
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, path_suffix)
                sio.atomic_write_text(path, "hello", mode=mode)
                with open(path, encoding="utf-8") as fh:
                    content = fh.read()
                return content, stat.S_IMODE(os.stat(path).st_mode)
        return run
    case("state-file/atomic_write_plan", "nested", atomic("a/b/f.json"))
    case("state-file/atomic_write_plan", "mode700",
         atomic("f.json", 0o700))
    case("state-file/atomic_write_plan", "wide-mode-guarded",
         atomic("f.json", 0o644), expect_rust=False)

    def audit(current, expected=0o600):
        def run():
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "secret.json")
                with open(path, "w") as fh:
                    fh.write("{}")
                os.chmod(path, current)
                result = sio.audit_file_mode(path, expected)
                return result, stat.S_IMODE(os.stat(path).st_mode)
        return run
    case("state-file/file_mode_plan", "audit-wide", audit(0o644))
    case("state-file/file_mode_plan", "audit-ok", audit(0o600))
    case("state-file/file_mode_plan", "audit-narrow", audit(0o400))

    def ensure(current, mode=0o700):
        def run():
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "data")
                os.makedirs(path)
                os.chmod(path, current)
                sio.ensure_dir_mode(path, mode)
                return stat.S_IMODE(os.stat(path).st_mode)
        return run
    case("state-file/file_mode_plan", "dir-wide", ensure(0o755))
    case("state-file/file_mode_plan", "dir-narrow", ensure(0o500))

    def stale():
        with tempfile.TemporaryDirectory() as tmp:
            old = time.time() - 90000
            for name, mtime in ((".mbot-old", old), (".mbot-new",
                                time.time()), ("keep.txt", old),
                                ("legacy.tmp", old)):
                path = os.path.join(tmp, name)
                with open(path, "w") as fh:
                    fh.write("x")
                os.utime(path, (mtime, mtime))
            removed = sio.cleanup_stale_temp_files(tmp)
            return removed, sorted(os.listdir(tmp))
    case("state-file/stale_temp_plan", "mixed", stale)


def _task_store_cases():
    from tgbot import task_store

    def trusted(suffix):
        def run():
            with tempfile.TemporaryDirectory() as tmp:
                allowed = os.path.join(tmp, "data")
                os.makedirs(allowed)
                os.environ["MBOT_TASKS_ALLOWED_DIRS"] = allowed
                try:
                    return task_store._is_trusted_tasks_path(
                        os.path.join(tmp, suffix))
                finally:
                    os.environ.pop("MBOT_TASKS_ALLOWED_DIRS", None)
        return run
    case("state-file/secure_path_ok", "inside", trusted("data/tasks.json"))
    case("state-file/secure_path_ok", "outside", trusted("etc/tasks.json"))
    case("state-file/secure_path_ok", "prefix-evil",
         trusted("data-evil/tasks.json"))

    def cancel(status):
        def run():
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "tasks.json")
                record = {"id": "web-g1", "kind": "grab",
                          "status": status, "origin": "web",
                          "logs": ["a"], "result": None,
                          "created_at": 1767225600, "detail": "d",
                          "cancel_requested": False}
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump([record], fh)
                result = task_store.request_cancel(path, "web-g1")
                with open(path, encoding="utf-8") as fh:
                    saved = json.load(fh)
                return result, saved[0]["cancel_requested"]
        return run
    case("state-file/task_record_validate", "running", cancel("running"))
    case("state-file/task_record_validate", "done", cancel("done"))
    case("state-file/task_record_validate", "unknown", cancel("weird"))


def _credential_cases():
    from tgbot import instance_credentials as ic

    def port(value):
        def run():
            original = ic.get_credential
            ic.get_credential = lambda _id: {"ssh_port": value}
            try:
                return ic.get_ssh_port("ocid1.instance.example")
            finally:
                ic.get_credential = original
        return run
    case("state-file/credential_record_validate", "int", port(2222))
    case("state-file/credential_record_validate", "str", port("2222"))
    case("state-file/credential_record_validate", "bad-str", port("abc"))
    case("state-file/credential_record_validate", "range", port(70000))
    case("state-file/credential_record_validate", "underscore-guarded",
         port("2_222"), expect_rust=False)

    def pending(updated_at):
        def run():
            deleted = []
            orig_get = ic.get_credential
            orig_del = ic.delete_pending_credential
            ic.get_credential = lambda _k: {
                "pending_grab": True, "updated_at": updated_at,
                "root_password": "placeholder-pw"}
            ic.delete_pending_credential = \
                lambda ref: deleted.append(ref) or True
            try:
                result = ic.get_pending_credential("abcd1234ef")
                return result, deleted
            finally:
                ic.get_credential = orig_get
                ic.delete_pending_credential = orig_del
        return run
    fresh = datetime.now(timezone.utc).isoformat()
    stale = (datetime.now(timezone.utc)
             - timedelta(days=30)).isoformat()
    case("state-file/pending_credential_validate", "fresh",
         pending(fresh))
    case("state-file/pending_credential_validate", "stale",
         pending(stale))
    case("state-file/pending_credential_validate", "missing",
         pending(None))


def _config_cases():
    import mbot_config
    case("state-file/config_value_validate", "plain",
         lambda: mbot_config._require_single_line("  value  ", "k"))
    case("state-file/config_value_validate", "newline",
         lambda: mbot_config._require_single_line("a\nb", "k"))
    case("state-file/config_value_validate", "cr",
         lambda: mbot_config._require_single_line("a\rb", "k"))


def _region_preset_cases():
    try:
        from tgbot import boot_form, config as bot_config
    except Exception as exc:  # noqa: BLE001 - 缺依赖记 skipped
        SKIPPED.append("preset/region import: %s" % exc)
        return

    def region(plan, existing):
        def run():
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "region_plans.json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump({"P": {"ap-singapore-1": existing}}, fh)
                original = bot_config.REGION_PLANS_FILE
                bot_config.REGION_PLANS_FILE = path
                try:
                    return bot_config.save_region_plan(
                        "P", "ap-singapore-1", plan)
                finally:
                    bot_config.REGION_PLANS_FILE = original
        return run
    case("state-file/region_plan_validate", "fill-missing",
         region({"subnet_id": "ocid1.subnet.example",
                 "availability_domain": "wgwP:AP-SINGAPORE-1-AD-1"},
                {"subnet_id": "ocid1.subnet.manual"}))
    case("state-file/region_plan_validate", "empty-plan-values",
         region({"subnet_id": ""}, {}))

    def preset(count):
        def run():
            form = boot_form.form_from_preset({
                "shape": "VM.Standard.A1.Flex", "cpu": "arm",
                "os": "ubuntu", "count": count, "root_login": True,
                "startup_script": "#!/bin/sh\necho hi",
                "ssh_public_key": "ssh-ed25519 AAAA example"})
            return form["count"]
        return run
    case("state-file/preset_validate", "count3", preset(3))
    case("state-file/preset_validate", "count-missing", preset(None))
    case("state-file/preset_validate", "count0-guarded", preset(0),
         expect_rust=False)


# ---------------- oci-readonly ----------------

def _oci_cases():
    from oci import client
    texts = [
        "Out of host capacity for shape VM.Standard.A1.Flex",
        "TooManyRequests: slow down",
        "LimitExceeded: service limits reached",
        "NotAuthorizedOrNotFound (404)",
        "NotAuthenticated: bad signature",
        "NotFound: no such instance",
        "something entirely different",
        '{"code": "NotFound"}',  # JSON 形只走 Python
    ]
    for i, text in enumerate(texts):
        case("oci-readonly/parse_response", "text%d" % i,
             (lambda t: lambda: client.classify_error(t).__name__)(text),
             expect_rust=not text.startswith("{"))


# ---------------- machine-ops ----------------

class _FakeKey:
    def __init__(self, fp):
        self._fp = fp

    def get_fingerprint(self):
        return self._fp


def _machine_cases():
    from oci import console, dd_init, sftp_rescue, tftp_server

    def pin(store_seed, expected=None, fp=b"\x01\x02\x03"):
        def run():
            store = dict(store_seed) if store_seed is not None else None
            result = dd_init._pin_host_key(
                store, ("203.0.113.10", 22), _FakeKey(fp),
                expected=expected)
            return result, store
        return run
    case("machine-ops/pin_check", "first", pin({}))
    case("machine-ops/pin_check", "match",
         pin({("203.0.113.10", 22): "010203"}))
    case("machine-ops/pin_check", "changed",
         pin({("203.0.113.10", 22): "aabbcc"}))
    case("machine-ops/pin_check", "expected-ok",
         pin({}, expected="01:02:03"))
    case("machine-ops/pin_check", "expected-bad",
         pin({}, expected="ff:ff"))
    case("machine-ops/pin_check", "no-store", pin(None))
    case("machine-ops/pin_check", "empty-fp", pin({}, fp=b""))

    def drop():
        store = {("203.0.113.10", 22): "aa",
                 ("203.0.113.10", 16789): "bb"}
        result = dd_init._drop_host_key(store, "203.0.113.10", 22)
        return result, sorted(store)
    case("machine-ops/drop_pin", "drop-one", drop)
    case("machine-ops/drop_pin", "missing",
         lambda: dd_init._drop_host_key(
             {("203.0.113.10", 16789): "bb"}, "203.0.113.10", 22))

    def require(value):
        def run():
            os.environ[dd_init.DD_REQUIRE_PINNED_FINGERPRINT_ENV] = value
            try:
                return dd_init._require_pinned_fingerprint()
            finally:
                os.environ.pop(
                    dd_init.DD_REQUIRE_PINNED_FINGERPRINT_ENV, None)
        return run
    case("machine-ops/require_pinned_env", "on", require("yes"))
    case("machine-ops/require_pinned_env", "off", require("0"))

    for name, recorded in (("none", None), ("int", 2222),
                           ("str", "2222"), ("bad", "abc"),
                           ("underscore", "16_789"), ("bool", True),
                           ("float", 22.0), ("port22", 22)):
        case("machine-ops/ssh_ports_to_try", name,
             (lambda v: lambda: dd_init.ssh_ports_to_try(v))(recorded))

    def protected(env_value, ip):
        def run():
            if env_value is None:
                os.environ.pop("MBOT_PROTECTED_DD_IPS", None)
            else:
                os.environ["MBOT_PROTECTED_DD_IPS"] = env_value
            try:
                return dd_init.is_protected_dd_target(ip)
            finally:
                os.environ.pop("MBOT_PROTECTED_DD_IPS", None)
        return run
    case("machine-ops/protected_dd_target", "hit",
         protected("203.0.113.10,198.51.100.7", "203.0.113.10"))
    case("machine-ops/protected_dd_target", "miss",
         protected("203.0.113.10", "198.51.100.7"))
    case("machine-ops/protected_dd_target", "explicit-none",
         protected("none", "203.0.113.10"))
    case("machine-ops/protected_dd_target", "unconfigured",
         protected(None, "203.0.113.10"))

    for name, pw in (("uuid-like",
                      "123e4567-e89b-12d3-a456-426614174000"),
                     ("forbidden", "abc;def"), ("control", "abc\x01def"),
                     ("empty", "")):
        case("machine-ops/dd_password_ok", name,
             (lambda v: lambda: dd_init.validate_dd_password(v))(pw),
             expect_rust=bool(pw))

    good_key = ("ssh-ed25519 "
                "AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5"
                "C9okWi0dh2l9GKJl example@host")
    for name, key in (("good", good_key), ("padded", "  " + good_key),
                      ("bad-type", "ssh-foo AAAA"),
                      ("bad-blob", "ssh-ed25519 AAAA"),
                      ("empty", "")):
        case("machine-ops/validate_public_key", name,
             (lambda v: lambda: dd_init.validate_ssh_public_key(v))(key))

    for name, shape in (("a1", "VM.Standard.A1.Flex"),
                        ("e2", "VM.Standard.E2.1.Micro"),
                        ("arm64", "arm64"), ("unknown", "something"),
                        ("none", None)):
        case("machine-ops/sftp_arch", name,
             (lambda v: lambda: (sftp_rescue.arch_file(v) or {})
              .get("arch"))(shape))

    rules = [
        {"protocol": "6", "source": "0.0.0.0/0",
         "tcp-options": {"destination-port-range":
                         {"min": 22, "max": 22}}},
        {"protocol": "17", "source": "0.0.0.0/0"},
        {"protocol": "all", "source": "10.0.0.0/8"},
        {"protocol": 6, "source": "0.0.0.0"},
    ]
    for i, rule in enumerate(rules):
        case("machine-ops/sftp_rule_allows_port", "rule%d" % i,
             (lambda r: lambda: sftp_rescue._rule_allows_port(r, 22)
              )(rule))

    for name, ip, allow in (
            ("hit", "203.0.113.10", ["203.0.113.0/24"]),
            ("miss", "198.51.100.7", ["203.0.113.0/24"]),
            ("empty", "203.0.113.10", []),
            ("bad-ip", "not-an-ip", ["0.0.0.0/0"]),
            ("v6", "2001:db8::1", ["2001:db8::/32"])):
        case("machine-ops/tftp_allowlist", name,
             (lambda i, a: lambda: tftp_server._is_in_allowlist(i, a)
              )(ip, allow))

    def expired(state):
        mgr = tftp_server.TFTPManager.__new__(tftp_server.TFTPManager)
        return mgr._is_expired(state)
    future = (datetime.now(timezone.utc)
              + timedelta(hours=1)).isoformat()
    past = (datetime.now(timezone.utc)
            - timedelta(hours=1)).isoformat()
    case("machine-ops/tftp_expired", "active",
         lambda: expired({"enabled": True, "expires_at": future,
                          "auto_off_minutes": 30}))
    case("machine-ops/tftp_expired", "expired",
         lambda: expired({"enabled": True, "expires_at": past}))
    case("machine-ops/tftp_expired", "disabled",
         lambda: expired({"enabled": False, "expires_at": past}))
    case("machine-ops/tftp_expired", "missing-expiry",
         lambda: expired({"enabled": True, "expires_at": None}))

    for name, text in (("rsa", "ssh-rsa AAAA example"),
                       ("ed", "ssh-ed25519 AAAA"), ("empty", "  ")):
        case("machine-ops/console_rsa_key_ok", name,
             (lambda v: lambda: console.validate_rsa_public_key(v))(text))


def _cert_cases():
    try:
        from web.routes import cert
    except Exception as exc:  # noqa: BLE001
        SKIPPED.append("cert import: %s" % exc)
        return
    for name, domain in (("good", "panel.example.com"),
                         ("bad", "-bad-.example.com"),
                         ("path", "../etc/passwd"),
                         ("newline-guarded", "a.example.com\n")):
        case("machine-ops/cert_domain_ok", name,
             (lambda v: lambda: cert._is_valid_domain(v))(domain),
             expect_rust="\n" not in domain)

    def status(days):
        def run():
            now = datetime.now(timezone.utc)
            parsed = {"issuer": "Example CA",
                      "notBefore": now - timedelta(days=10),
                      "notAfter": now + timedelta(days=days, hours=12, minutes=30)}
            orig_find = cert.find_cert_file_any
            orig_parse = cert.parse_cert
            cert.find_cert_file_any = lambda domain=None: (
                "panel.example.com", "/tmp/cert.pem", "acme.sh")
            cert.parse_cert = lambda path: parsed
            try:
                result = cert.get_cert_status("panel.example.com")
                # notBefore/notAfter 随运行时刻漂移，只比判定字段
                return {k: result[k] for k in
                        ("status", "remainingHours", "domain",
                         "source", "issuer")}
            finally:
                cert.find_cert_file_any = orig_find
                cert.parse_cert = orig_parse
        return run
    case("machine-ops/cert_status", "valid", status(60))
    case("machine-ops/cert_status", "expiring", status(3))
    case("machine-ops/cert_status", "expired", status(-5))


def setup_binaries():
    tmp = tempfile.mkdtemp(prefix="mbot-rust-bin-")
    bin_dir = os.path.join(tmp, "rust-bin")
    os.makedirs(bin_dir)
    os.chmod(bin_dir, 0o755)
    lines = []
    for name in ("state-file", "oci-readonly", "machine-ops"):
        src = os.path.join(ROOT, "rust", name, "target", "release",
                           name)
        if not os.path.isfile(src):
            raise SystemExit(
                "missing %s; build first: cargo build --release "
                "--manifest-path rust/%s/Cargo.toml" % (src, name))
        dst = os.path.join(bin_dir, name)
        shutil.copyfile(src, dst)
        os.chmod(dst, 0o755)
        with open(dst, "rb") as fh:
            lines.append("%s  %s" % (
                hashlib.sha256(fh.read()).hexdigest(), name))
    with open(os.path.join(bin_dir, "SHA256SUMS"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    rust_bridge._INSTALL_ROOT = tmp
    return tmp


def main():
    _secure_io_cases()
    _task_store_cases()
    _credential_cases()
    _config_cases()
    _region_preset_cases()
    _oci_cases()
    _machine_cases()
    _cert_cases()

    tmp = setup_binaries()
    failures = []
    compared = served = 0
    try:
        for op, name, fn, expect_rust in CASES:
            results = {}
            for mode in ("off", "shadow", "on"):
                os.environ["MBOT_RUST_EXEC"] = mode
                os.environ["MBOT_RUST_EXEC_MODULES"] = (
                    "state-file,oci-readonly,machine-ops")
                rust_bridge._shadow_last[0] = 0.0
                rust_bridge._breaker["fails"] = 0
                rust_bridge._breaker["open_until"] = 0.0
                before_shadow = rust_bridge.shadow_stats()
                before_on = rust_bridge.on_stats()
                results[mode] = capture(fn)
                if mode == "shadow":
                    after = rust_bridge.shadow_stats()
                    delta = after["compared"] \
                        - before_shadow["compared"]
                    compared += delta
                    # 嵌套调用点（如写盘内 atomic_write_plan）
                    # 可使 delta>1；shadow 限频跳过不算失败
                    if expect_rust and delta < 1:
                        failures.append(
                            "%s/%s shadow compared delta=%d"
                            % (op, name, delta))
                    if not expect_rust and delta != 0:
                        failures.append(
                            "%s/%s guarded case compared in shadow"
                            % (op, name))
                if mode == "on":
                    after = rust_bridge.on_stats()
                    delta = after["served"] - before_on["served"]
                    served += delta
                    if expect_rust and delta < 1:
                        failures.append(
                            "%s/%s on served delta=%d"
                            % (op, name, delta))
                    if not expect_rust and delta != 0:
                        failures.append(
                            "%s/%s guarded case served in on"
                            % (op, name))
            if not (results["off"] == results["shadow"]
                    == results["on"]):
                failures.append("%s/%s three-state mismatch: %r"
                                % (op, name, results))
        # 未接线 op：on 态也绝不执行 Rust
        os.environ["MBOT_RUST_EXEC"] = "on"
        for module, op in (("state-file", "auth_record_validate"),
                           ("oci-readonly", "build_request"),
                           ("oci-readonly", "signing_material"),
                           ("oci-readonly", "pagination_decision")):
            before = rust_bridge.on_stats()["served"]
            got = rust_bridge.dispatch(
                module, op, {"table": "sessions"}, lambda: "py",
                lambda r: "rust")
            if got != "py" or rust_bridge.on_stats()["served"] != before:
                failures.append("unwired %s/%s ran Rust" % (module, op))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("MBOT_RUST_EXEC", None)
        os.environ.pop("MBOT_RUST_EXEC_MODULES", None)

    stats = rust_bridge.shadow_stats()
    for key in ("mismatch", "invalid_result", "extract_failed",
                "run_failed"):
        if stats[key]:
            failures.append("shadow %s=%d" % (key, stats[key]))
    ops = sorted({op for op, _n, _f, _e in CASES})
    print("ops covered: %d (%s)" % (len(ops), ", ".join(ops)))
    print("cases: %d, shadow compared: %d, on served: %d"
          % (len(CASES), compared, served))
    print("shadow stats: %s" % stats)
    print("on stats: %s" % rust_bridge.on_stats())
    if SKIPPED:
        print("SKIPPED: %s" % SKIPPED)
    if failures:
        print("FAILURES (%d):" % len(failures))
        for failure in failures:
            print(" -", failure)
        return 1
    print("shadow differential: ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
