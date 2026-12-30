#!/usr/bin/env python3
"""Batch45 (web/deps) shadow 双跑差分：真实 Python 调用点三态比对。

对 batch45 wired 15 op，逐例在 off / shadow / on 三态调用
web/deps.py 生产函数，断言返回值（含异常类型+状态+文案）完全
一致；shadow 必须真的与 Rust 比较（compared 逐例 >=1，
mismatch / invalid_result / run_failed 全程为 0），on 必须真的
由 Rust 服务（served 逐例 >=1）。守卫输入（只走 Python 的形态）
标注 expect_rust=False，断言其不触发 Rust。未接线 2 op
（client_cache_clear / deps_constants）断言 on 态也不执行 Rust。

fastapi / oci / web.config / web.auth / web.security 用合成 stub
（无网络、无真实凭据、无 OCID 跨桥断言靠 payload 设计），
web/deps.py 与 rust_bridge.py 本体为生产代码。

用法（先构建 crate）：
  export PATH=$HOME/.cargo/bin:$PATH
  cargo build --release --manifest-path rust/batch45-core/Cargo.toml
  python3 rust/web_batch45_shadow_differential.py
"""
import hashlib
import os
import shutil
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("MBOT_RUST_EXEC", None)
os.environ.pop("MBOT_RUST_EXEC_MODULES", None)


# ---------------- 合成 stub（在 import web.deps 前注入） ----------------

class HTTPException(Exception):
    def __init__(self, status_code=None, detail=None):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class JSONResponse:
    def __init__(self, status_code=None, content=None):
        self.status_code = status_code
        self.content = content


fastapi = types.ModuleType("fastapi")
fastapi.HTTPException = HTTPException
fastapi.Request = object
responses = types.ModuleType("fastapi.responses")
responses.JSONResponse = JSONResponse
fastapi.responses = responses
sys.modules["fastapi"] = fastapi
sys.modules["fastapi.responses"] = responses


class OCIError(Exception):
    pass


class OutOfCapacityError(OCIError):
    pass


class RateLimitError(OCIError):
    pass


class QuotaExceededError(OCIError):
    pass


class AuthError(OCIError):
    pass


class NotFoundError(OCIError):
    pass


class FakeOCIClient:
    def __init__(self, profile=None, region=None):
        self.profile = profile
        self.region = region

    def run(self, argv):
        return {"data": [
            {"region-name": "ap-singapore-1", "status": "READY"},
            {"region-name": "eu-frankfurt-1"},
            {"region-name": ""},
            {"other": 1},
            "junk",
            {"region-name": "ap-singapore-1"},
        ]}


oci_pkg = types.ModuleType("oci")
oci_pkg.__path__ = []
oci_client = types.ModuleType("oci.client")
for _name in ("OCIError", "OutOfCapacityError", "RateLimitError",
              "QuotaExceededError", "AuthError", "NotFoundError"):
    setattr(oci_client, _name, globals()[_name])
oci_client.OCIClient = FakeOCIClient
sys.modules["oci"] = oci_pkg
sys.modules["oci.client"] = oci_client

iam_state = {"actor": "ocid1.user.synthetic", "role": "super_admin",
             "fail": False}
iam_authz = types.ModuleType("oci.iam_authz")


def _resolve_actor_ocid(name):
    if iam_state["fail"]:
        raise RuntimeError("synthetic resolve failure")
    return iam_state["actor"]


iam_authz.resolve_actor_ocid = _resolve_actor_ocid
iam_roles = types.ModuleType("oci.iam_roles")
iam_roles.ROLE_LABELS = {
    "super_admin": "超级管理员",
    "iam_admin": "IAM 低权限管理员",
    "readonly": "只读用户",
    "bot_api": "Bot API 用户",
}
iam_roles.resolve_actor_role = lambda actor: iam_state["role"]
sys.modules["oci.iam_authz"] = iam_authz
sys.modules["oci.iam_roles"] = iam_roles

web_pkg = types.ModuleType("web")
web_pkg.__path__ = [os.path.join(ROOT, "web")]
sys.modules["web"] = web_pkg

config = types.ModuleType("web.config")
config.SESSION_COOKIE = "session"
config.DEFAULT_PROFILE = "prof-a"
config.PROFILES = {"prof-a": {}, "prof-b": {}}
_PROFILES = {
    "prof-a": {"region": "ap-singapore-1",
               "compartment_id": "ocid1.compartment.synthetic-a"},
    "prof-b": {"region": "eu-frankfurt-1",
               "compartment_id": "ocid1.compartment.synthetic-b"},
}


def _get_profile_config(profile=None):
    name = profile or config.DEFAULT_PROFILE
    if name not in _PROFILES:
        raise ValueError("unknown profile: %s" % name)
    return dict(_PROFILES[name])


config.get_profile_config = _get_profile_config
sys.modules["web.config"] = config
web_pkg.config = config

auth = types.ModuleType("web.auth")
auth.SESSIONS = {"tok-admin": "admin", "tok-empty": ""}
auth_state = {"fresh": True}


class _Reauth:
    @staticmethod
    def is_fresh(token, max_age_seconds=600):
        return auth_state["fresh"]


auth.REAUTH = _Reauth()
sys.modules["web.auth"] = auth

security = types.ModuleType("web.security")
security.get_client_ip = lambda request: "203.0.113.7"
security.sanitize_error_text = lambda text: (
    str(text).replace("ocid1.compartment.synthetic-a", "[redacted]"))
sys.modules["web.security"] = security

import rust_bridge  # noqa: E402
from web import deps  # noqa: E402

CASES = []


def case(op, name, fn, expect_rust=True):
    CASES.append((op, name, fn, expect_rust))


def normalize(value):
    if isinstance(value, JSONResponse):
        return ("json", value.status_code, value.content)
    if isinstance(value, FakeOCIClient):
        return ("client", value.profile, value.region)
    return value


def capture(fn):
    try:
        return ("ok", normalize(fn()))
    except HTTPException as exc:
        return ("http", exc.status_code, exc.detail,
                getattr(exc, "code", None))
    except Exception as exc:  # noqa: BLE001 - 差分比对异常形态
        return ("err", type(exc).__name__, str(exc))


class FakeRequest:
    def __init__(self, cookies):
        self.cookies = cookies


def _cases():
    # current_user_decision / recent_auth_decision
    for name, cookies in (("admin", {"session": "tok-admin"}),
                          ("no-cookie", {}),
                          ("bad-token", {"session": "nope"}),
                          ("empty-user", {"session": "tok-empty"})):
        case("batch45/current_user_decision", name,
             lambda c=cookies: deps.get_current_user(FakeRequest(c)))
    for name, cookies, fresh in (
            ("fresh", {"session": "tok-admin"}, True),
            ("stale", {"session": "tok-admin"}, False),
            ("anon", {}, False)):
        def _recent(c=cookies, f=fresh):
            auth_state["fresh"] = f
            return deps.require_recent_auth(FakeRequest(c))
        case("batch45/recent_auth_decision", name, _recent)

    # actor_role_info
    for role in ("super_admin", "iam_admin", "readonly", "bot_api",
                 "custom_role"):
        def _actor(r=role):
            iam_state.update(actor="ocid1.user.synthetic", role=r,
                             fail=False)
            return deps.get_profile_actor_role("prof-a")
        case("batch45/actor_role_info", role, _actor)

    def _actor_unknown():
        iam_state.update(actor="", role="readonly", fail=False)
        return deps.get_profile_actor_role("prof-a")
    case("batch45/actor_role_info", "actor-unknown", _actor_unknown)

    def _actor_failed():
        iam_state.update(fail=True)
        return deps.get_profile_actor_role("prof-a")
    case("batch45/actor_role_info", "resolve-failed", _actor_failed)

    # require_privileged / require_admin
    for role, label in (("super_admin", "超级管理员"),
                        ("iam_admin", "IAM 低权限管理员"),
                        ("readonly", "只读用户"),
                        ("bot_api", "Bot API 用户")):
        info = {"role": role, "role_label": label,
                "is_low_priv": role != "super_admin",
                "actor_known": True}
        for op, fn in (("require_privileged",
                        deps.require_privileged_profile),
                       ("require_admin", deps.require_admin_profile)):
            def _req(info=info, fn=fn):
                orig = deps.get_profile_actor_role
                deps.get_profile_actor_role = lambda profile=None: info
                try:
                    return fn("prof-a")
                finally:
                    deps.get_profile_actor_role = orig
            case("batch45/" + op, role, _req)

    # regions_cache_hit + region_codes（过期缓存 -> OCI 拉取路径）
    def _regions_fetch():
        deps._profile_regions = {}
        deps._profile_regions_at = 0
        config.PROFILES = {"prof-a": {}}
        try:
            return deps.get_profile_regions()
        finally:
            config.PROFILES = {"prof-a": {}, "prof-b": {}}
    case("batch45/regions_cache_hit+region_codes", "fetch",
         _regions_fetch)

    def _regions_hit():
        deps._profile_regions = {"prof-a": ["ap-singapore-1"]}
        deps._profile_regions_at = time.time()
        return deps.get_profile_regions()
    case("batch45/regions_cache_hit", "hit", _regions_hit)

    # region_counts
    def _counts():
        deps._profile_regions = {
            "prof-a": ["ap-singapore-1", "eu-frankfurt-1"],
            "prof-b": []}
        deps._profile_regions_at = time.time()
        return deps.get_region_counts()
    case("batch45/region_counts", "two-profiles", _counts)

    # effective_region
    case("batch45/effective_region", "explicit",
         lambda: deps.effective_region("prof-a", "eu-frankfurt-1"))
    case("batch45/effective_region", "home",
         lambda: deps.effective_region("prof-b"))
    case("batch45/effective_region", "empty-region",
         lambda: deps.effective_region("prof-a", ""))

    # validate_region + client_key
    def _client(profile, region):
        deps._profile_regions = {
            "prof-a": ["ap-singapore-1", "eu-frankfurt-1"]}
        deps._profile_regions_at = time.time()
        deps._OCI_CLIENTS.clear()
        return deps.get_oci_client(profile, region)
    case("batch45/validate_region+client_key", "subscribed",
         lambda: _client("prof-a", "eu-frankfurt-1"))
    case("batch45/validate_region", "unsubscribed",
         lambda: _client("prof-a", "us-ashburn-1"))
    case("batch45/client_key", "home-region",
         lambda: _client("prof-a", None))

    # oci_status / oci_error_response
    for exc in (NotFoundError("x"), AuthError("x"),
                RateLimitError("x"), QuotaExceededError("x"),
                OutOfCapacityError("x"), OCIError("x"),
                ValueError("x")):
        case("batch45/oci_status", type(exc).__name__,
             lambda e=exc: deps.oci_status(e))
        case("batch45/oci_error_response", type(exc).__name__,
             lambda e=exc: deps.oci_error_response(e))

    # error_response / sanitized_error_response
    case("batch45/error_response", "plain",
         lambda: deps.error_response("boom", status_code=400))
    case("batch45/error_response", "extra",
         lambda: deps.error_response(
             "full", status_code=409,
             extra={"full": True, "count": 3, "limit": 3}))
    case("batch45/error_response", "sanitized",
         lambda: deps.error_response(
             "bad ocid1.compartment.synthetic-a here",
             status_code=502))
    case("batch45/error_response", "extra-overrides",
         lambda: deps.error_response(
             "x", status_code=400, extra={"ok": True}))
    case("batch45/error_response", "bad-status-guarded",
         lambda: deps.error_response("x", status_code=0),
         expect_rust=False)
    case("batch45/sanitized_error_response", "default",
         lambda: deps.sanitized_error_response(OSError("secret path")))
    case("batch45/sanitized_error_response", "custom-fallback",
         lambda: deps.sanitized_error_response(
             OSError("x"), status_code=503, fallback="稍后再试"))
    case("batch45/sanitized_error_response", "none-fallback",
         lambda: deps.sanitized_error_response(
             OSError("x"), fallback=None))


def setup_binaries():
    tmp = tempfile.mkdtemp(prefix="mbot-rust-bin-")
    bin_dir = os.path.join(tmp, "rust-bin")
    os.makedirs(bin_dir)
    os.chmod(bin_dir, 0o755)
    src = os.path.join(ROOT, "rust", "batch45-core", "target",
                       "release", "mbot-batch45-core")
    if not os.path.isfile(src):
        raise SystemExit(
            "missing %s; build first: cargo build --release "
            "--manifest-path rust/batch45-core/Cargo.toml" % src)
    dst = os.path.join(bin_dir, "batch45-core")
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o755)
    with open(dst, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    with open(os.path.join(bin_dir, "SHA256SUMS"), "w") as fh:
        fh.write("%s  batch45-core\n" % digest)
    rust_bridge._INSTALL_ROOT = tmp
    return tmp


def main():
    _cases()
    tmp = setup_binaries()
    failures = []
    compared = served = 0
    try:
        for op, name, fn, expect_rust in CASES:
            results = {}
            for mode in ("off", "shadow", "on"):
                os.environ["MBOT_RUST_EXEC"] = mode
                os.environ["MBOT_RUST_EXEC_MODULES"] = "batch45"
                rust_bridge._shadow_last[0] = 0.0
                rust_bridge._breaker["fails"] = 0
                rust_bridge._breaker["open_until"] = 0.0
                before_shadow = rust_bridge.shadow_stats()
                before_on = rust_bridge.on_stats()
                results[mode] = capture(fn)
                if mode == "shadow":
                    delta = (rust_bridge.shadow_stats()["compared"]
                             - before_shadow["compared"])
                    compared += delta
                    if expect_rust and delta < 1:
                        failures.append(
                            "%s/%s shadow compared delta=%d"
                            % (op, name, delta))
                    if not expect_rust and delta != 0:
                        failures.append(
                            "%s/%s guarded case compared in shadow"
                            % (op, name))
                if mode == "on":
                    delta = (rust_bridge.on_stats()["served"]
                             - before_on["served"])
                    served += delta
                    if expect_rust and delta < 1:
                        failures.append(
                            "%s/%s on served delta=%d" % (op, name, delta))
                    if not expect_rust and delta != 0:
                        failures.append(
                            "%s/%s guarded case served in on" % (op, name))
            if not (results["off"] == results["shadow"]
                    == results["on"]):
                failures.append("%s/%s three-state mismatch: %r"
                                % (op, name, results))
        # 未接线 op：on 态也绝不执行 Rust
        os.environ["MBOT_RUST_EXEC"] = "on"
        for op in ("client_cache_clear", "deps_constants"):
            before = rust_bridge.on_stats()["served"]
            got = rust_bridge.dispatch(
                "batch45", op, {"x": 1}, lambda: "py", lambda r: "rust")
            if got != "py" or rust_bridge.on_stats()["served"] != before:
                failures.append("unwired batch45/%s ran Rust" % op)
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
    if failures:
        print("FAILURES (%d):" % len(failures))
        for failure in failures:
            print(" -", failure)
        return 1
    print("ALL PASS: shadow zero mismatch")
    return 0


if __name__ == "__main__":
    sys.exit(main())
