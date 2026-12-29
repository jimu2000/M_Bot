#!/usr/bin/env python3
"""batchA（115-119）shadow 双跑差分：真实 Python 调用点三态比对。

对 _WIRING 中 batch115-119 wired=True 的 26 个 op，逐例在
off / shadow / on 三态调用生产函数，断言返回值（含异常类型+
文案）完全一致；shadow 必须真的与 Rust 比较（compared 逐例
+1，mismatch/invalid_result/run_failed 全程为 0），on 必须
真的由 Rust 服务（served 逐例 +1）。守卫输入（规格重建与
生产语义不同、只走 Python 的形态）标注 expect_rust=False，
断言其不触发 Rust。未接线 77 个 op 断言 on 态也不执行 Rust。

用法（先构建五核）：
  export PATH=$HOME/.cargo/bin:$PATH
  for n in 115 116 117 118 119; do
    cargo build --release --manifest-path rust/batch$n-core/Cargo.toml
  done
  python3 rust/bridge_batchA_differential.py
需要生产依赖（telegram/httpx）导入 boot_form/cloudflare。
"""
import hashlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("MBOT_RUST_EXEC", None)
os.environ.pop("MBOT_RUST_EXEC_MODULES", None)

import rust_bridge  # noqa: E402

CASES = []  # (op, name, fn, expect_rust)


def case(op, name, fn, expect_rust=True):
    CASES.append((op, name, fn, expect_rust))


def capture(fn):
    try:
        return ("ok", fn())
    except Exception as exc:  # noqa: BLE001 - 差分比对异常形态
        return ("err", type(exc).__name__, str(exc))


def _boot_cases():
    from tgbot import boot_form as bf
    for name, raw, rust in (("ok", " 42 ", True),
                            ("neg", "-7", True),
                            ("alpha", "abc", True),
                            ("empty", "", True),
                            ("underscore-guarded", "1_0", False),
                            ("float-guarded", "1.5", False)):
        case("batch115/parse_boot_int", name,
             (lambda v: lambda: bf._parse_int(v, "选项"))(raw),
             expect_rust=rust)
    for name, cpu, rust in (("arm", "arm", True),
                            ("amd", "amd", True),
                            ("none", None, True),
                            ("intel-guarded", "intel", False),
                            ("custom-guarded", "VM.Standard.E5.Flex",
                             False)):
        case("batch115/shape_note", name,
             (lambda v: lambda: bf.resolve_shape({"cpu": v}))(cpu),
             expect_rust=rust)
        case("batch115/arch_for_shape", name,
             (lambda v: lambda: bf.resolve_arch({"cpu": v}))(cpu),
             expect_rust=cpu in (None, "arm", "amd", "intel"))
    for name, image, rust in (
            ("ok", "ocid1.image.oc1.AP-SINGAPORE-1.img1", True),
            ("placeholder", bf.IMAGE_PLACEHOLDER, True),
            ("none", None, True),
            ("short-guarded", "ocid1.image.oc1.ap-singapore-1",
             False)):
        case("batch115/image_region", name,
             (lambda v: lambda: bf._image_region(v))(image),
             expect_rust=rust)
    for name, delays, rust in (("pair", [20, 5], True),
                               ("single", [20], True),
                               ("empty", [], True),
                               ("float-guarded", [1.5], False)):
        case("batch115/delay_summary", name,
             (lambda v: lambda: bf.resolve_delay(
                 {"delays": list(v)}))(delays),
             expect_rust=rust)
    for name, form, rust in (
            ("amd", {"cpu": "amd", "ocpus": 4, "memory_gb": 24},
             True),
            ("arm", {"cpu": "arm", "ocpus": 2, "memory_gb": 12},
             True),
            ("intel-guarded", {"cpu": "intel"}, False),
            ("arm-unselected-guarded", {"cpu": "arm"}, False)):
        case("batch115/spec_for_form", name,
             (lambda v: lambda: bf.resolve_spec(dict(v)))(form),
             expect_rust=rust)
    for name, ad, rust in (
            ("prefixed", "wgwP:AP-SINGAPORE-1-AD-1", True),
            ("bare", "US-SANJOSE-1-AD-2", True),
            ("empty", "", True),
            ("no-suffix-guarded", "wgwP:AP-SINGAPORE-1", False)):
        case("batch115/ad_region", name,
             (lambda v: lambda:
              bf.region_of_availability_domain(v))(ad),
             expect_rust=rust)
    deploy = {"availability_domain": "wgwP:AP-SINGAPORE-1-AD-1"}
    for name, region, rust in (("mismatch", "eu-frankfurt-1", True),
                               ("match", "ap-singapore-1", True),
                               ("upper-guarded", "AP-SINGAPORE-1",
                                False)):
        case("batch115/region_mismatch", name,
             (lambda v: lambda: bf.deploy_region_mismatch(
                 deploy, v, "DEFAULT"))(region),
             expect_rust=rust)
    now = datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc)
    for name, shape in (("a1", bf.SHAPE_A1_FLEX),
                        ("e2", bf.SHAPE_E2_MICRO)):
        case("batch115/display_name_for_shape", name,
             (lambda v: lambda: bf.generate_display_name(
                 v, 1, 6, now=now))(shape))
    case("batch115/display_name_for_shape", "custom-guarded",
         lambda: bf.generate_display_name(
             "VM.Standard.E5.Flex", 1, 6, now=now)[:4],
         expect_rust=False)
    for name, script, rust in (
            ("plain", "echo hi", True),
            ("shebang", "#!/bin/sh\necho hi\n", True),
            ("cloud", "#cloud-config\npackages: []", True),
            ("empty", "  \n", True),
            ("leading-space-guarded", "  echo hi", False)):
        case("batch115/normalize_boot_script", name,
             (lambda v: lambda: bf._normalize_script(v))(script),
             expect_rust=rust)


def _cf_cases():
    from clouds import cloudflare as cf
    zone = "0123456789abcdef0123456789abcdef"
    record = "fedcba9876543210fedcba9876543210"
    for name, value in (("ok", zone), ("bad", ".."),
                        ("upper", zone.upper())):
        case("batch116/validate_cf_id", name,
             (lambda v: lambda: cf._validate_cf_id(v, "zone_id")
              )(value))
    for name, path, rust in (
            ("zones", "/zones", True),
            ("record", "/zones/%s/dns_records/%s" % (zone, record),
             True),
            ("traversal", "/zones/../dns_records", True),
            ("no-slash-guarded", "zones", False)):
        case("batch116/safe_cf_path", name,
             (lambda v: lambda: cf._validate_api_path(v))(path),
             expect_rust=rust)
    case("batch116/cf_api_path", "ok",
         lambda: cf._safe_path(
             "/zones/{zone_id}/dns_records/{record_id}",
             zone_id=zone, record_id=record))
    case("batch116/cf_api_path", "bad-id",
         lambda: cf._safe_path("/zones/{zone_id}",
                               zone_id="bad"))
    case("batch116/cf_api_path", "missing-id",
         lambda: cf._safe_path("/zones/{zone_id}"))

    def client(**kwargs):
        def run():
            keep = {k: os.environ[k] for k in
                    ("MBOT_RUST_EXEC", "MBOT_RUST_EXEC_MODULES")
                    if k in os.environ}
            with mock.patch.dict(os.environ, keep, clear=True):
                return cf.CloudflareClient(**kwargs).auth_mode
        return run
    case("batch116/cloudflare_client_init", "token",
         client(api_token="placeholder-token"))
    case("batch116/cloudflare_client_init", "api-key",
         client(api_key="placeholder-key",
                email="user@example.com"))
    case("batch116/cloudflare_client_init", "none", client())

    class Resp:
        def __init__(self, status, payload, text="",
                     headers=None):
            self.status_code = status
            self._payload = payload
            self.text = text
            self.headers = headers or {}

        def json(self):
            if self._payload is None:
                raise ValueError("no json")
            return self._payload

    parse = cf.CloudflareClient._parse_response
    responses = [
        ("ok", Resp(200, {"success": True,
                          "result": {"id": zone}}), True),
        ("auth", Resp(403, {"success": False, "errors": [
            {"code": 9109, "message": "bad auth"}]}), True),
        ("not-found-code", Resp(200, {"success": False,
                                      "errors": [
                                          {"code": 7003,
                                           "message": "no route"}
                                      ]}), True),
        ("rate", Resp(429, {"success": False, "errors": []},
                      headers={"Retry-After": "30"}), True),
        ("api", Resp(500, {"success": False, "errors": [
            {"code": 1000, "message": "boom"}]}), True),
        ("success-500-guarded",
         Resp(500, {"success": True, "result": {}}), False),
        ("bad-json", Resp(502, None, text="bad gateway"), True),
    ]
    for name, resp, rust in responses:
        case("batch116/parse_cf_response", name,
             (lambda v: lambda: parse(v, "/zones"))(resp),
             expect_rust=rust)
    for name, fields, rust in (
            ("ok", ("TXT", "example.com", "v=spf1 -all"), True),
            ("bad-type", ("BOGUS", "example.com", "x"), True),
            ("empty-name", ("A", " ", "192.0.2.1"), True),
            ("lower-guarded", ("txt", "example.com", "x"), False)):
        case("batch116/validate_cf_fields", name,
             (lambda v: lambda:
              cf.CloudflareClient._validate_record_fields(*v)
              or "ok")(fields),
             expect_rust=rust)

    def public(addresses):
        def run():
            infos = [(None, None, None, None, (a, 0))
                     for a in addresses]
            with mock.patch.object(
                    cf.socket, "getaddrinfo",
                    return_value=infos):
                return cf._public_endpoint_addresses(
                    "example.com")
        return run
    case("batch116/public_addresses", "public",
         public(["8.8.8.8", "2606:4700:4700::1111"]))
    case("batch116/public_addresses", "private",
         public(["10.0.0.1"]))
    case("batch116/public_addresses", "metadata",
         public(["169.254.169.254"]))
    case("batch116/public_addresses", "divergent-v6-guarded",
         public(["64:ff9b::8.8.8.8"]), expect_rust=False)


def _traffic_cases():
    spec = importlib.util.spec_from_file_location(
        "oracle_traffic_guard_tpl",
        os.path.join(ROOT, "scripts", "oracle_traffic_guard.py"))
    tg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tg)

    def bark(env, file_text):
        def run():
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "bark.env")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(file_text)
                server, device, enc = tg.load_bark_settings(
                    path=path, environ=env)
                return server, bool(device), bool(enc)
        return run
    case("batch117/load_bark_settings", "env",
         bark({"BARK_SERVER": "https://bark.example.com",
               "BARK_KEY": "placeholder"},
              "BARK_SERVER=https://file.example.com\n"))
    case("batch117/load_bark_settings", "file",
         bark({}, "BARK_SERVER=https://file.example.com\n"
                  "BARK_ENC_KEY=placeholder\n"))
    case("batch117/load_bark_settings", "default", bark({}, ""))
    case("batch117/load_bark_settings", "trailing-slash-guarded",
         bark({"BARK_SERVER": "https://bark.example.com/"}, ""),
         expect_rust=False)
    for name, iface, rust in (("ok", "eth0", True),
                              ("bad", "bad iface!", True),
                              ("none", None, True),
                              ("long-guarded",
                               "verylonginterfacename0", False),
                              ("dash-guarded", "-eth0", False)):
        case("batch117/safe_iface", name,
             (lambda v: lambda: tg._safe_iface(v))(iface),
             expect_rust=rust)

    def sshd(drop_lines, main_text):
        def run():
            with tempfile.TemporaryDirectory() as tmp:
                drop_dir = os.path.join(
                    tmp, "etc", "ssh", "sshd_config.d")
                os.makedirs(drop_dir)
                paths = []
                for i, text in enumerate(drop_lines):
                    path = os.path.join(
                        drop_dir, "%02d.conf" % (10 + i * 10))
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(text)
                    paths.append(path)
                real_open = open

                def fake_open(path, *args, **kwargs):
                    if path == "/etc/ssh/sshd_config":
                        return io.StringIO(main_text)
                    return real_open(path, *args, **kwargs)

                with mock.patch.object(
                        tg.glob, "glob",
                        return_value=sorted(paths)), \
                        mock.patch("builtins.open", fake_open):
                    return tg._read_sshd_port_files()
        return run
    case("batch117/sshd_config_files", "drop-in",
         sshd(["#Port 2222\n", "Port 16789\n"], "Port 22\n"))
    case("batch117/sshd_config_files", "main",
         sshd(["# comment\n"], "Port 2222\n"))
    case("batch117/sshd_config_files", "none",
         sshd([], "#Port 22\n"))
    case("batch117/sshd_config_files", "equals-guarded",
         sshd(["Port=16789\n"], "Port 22\n"), expect_rust=False)

    def rx_tx(rx, tx, found=True):
        def run():
            orig = tg._vnstat_month_row
            tg._vnstat_month_row = lambda: (rx, tx, found)
            try:
                return tg.get_monthly_rx_tx_gb()
            finally:
                tg._vnstat_month_row = orig
        return run
    gib = 1024 ** 3
    case("batch117/rx_tx_gib", "exact",
         rx_tx(80 * gib, 120 * gib + gib // 8))
    case("batch117/rx_tx_gib", "zero", rx_tx(0, 0))
    case("batch117/rx_tx_gib", "inexact-guarded",
         rx_tx(12345, 67890), expect_rust=False)
    case("batch117/rx_tx_gib", "not-found-guarded",
         rx_tx(None, None, found=False), expect_rust=False)

    def chain(out, rc=0):
        def run():
            orig = tg.run_cmd_argv
            tg.run_cmd_argv = lambda argv: (rc, out, "")
            try:
                return tg._chain_last_rule("iptables")
            finally:
                tg.run_cmd_argv = orig
        return run
    case("batch117/circuit_chain_last", "drop",
         chain("-N TRAFFIC_GUARD\n"
               "-A TRAFFIC_GUARD -o eth0 -j DROP"))
    case("batch117/circuit_chain_last", "return",
         chain("-A TRAFFIC_GUARD -j RETURN"))
    case("batch117/circuit_chain_last", "failed",
         chain("", rc=1), expect_rust=False)

    def rate(value):
        def run():
            orig = tg.RATE_LIMIT
            tg.RATE_LIMIT = value
            try:
                return tg._safe_rate_limit()
            finally:
                tg.RATE_LIMIT = orig
        return run
    for name, value, rust in (("ok", "800kbit", True),
                              ("bad", "fast", True),
                              ("upper-guarded", "800KBIT", False),
                              ("zero-guarded", "0kbit", False)):
        case("batch117/safe_rate_value", name, rate(value),
             expect_rust=rust)


def _release_cases():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import auto_release as ar
    for name, tag, rust in (("ok", "v3.63.0", True),
                            ("bad", "release-1", True),
                            ("space-guarded", " v1.2.3", False)):
        case("batch119/version_key", name,
             (lambda v: lambda: ar.ver_key(v))(tag),
             expect_rust=rust)
    text = ("# Changelog\n\n## [3.63.0] - 2026-12-29\n"
            "- **升版到 v3.63.0**\n- 新增甲\n\n"
            "## [3.63.0] - 2026-12-30\n- 补充乙\n\n"
            "## [3.62.0] - 2026-12-28\n- 旧功能\n")
    case("batch119/changelog_section", "multi",
         lambda: ar.changelog_section(text, "3.63.0"))
    case("batch119/changelog_section", "missing",
         lambda: ar.changelog_section(text, "9.9.9"))
    case("batch119/changelog_section", "trailing-guarded",
         lambda: ar.changelog_section(
             "## [1.2.3] - 2026-01-01 extra\n- a\n", "1.2.3"),
         expect_rust=False)
    case("batch119/tidy_changelog", "ok",
         lambda: ar._tidy("- **升版到 v3.63.0**\n- 新增甲\n"
                          "- **Version bump to v3.63.0**\n"
                          "- Added A"))
    case("batch119/tidy_changelog", "blank-collapse-guarded",
         lambda: ar._tidy("- a\n\n\n- b"), expect_rust=False)


def setup_binaries():
    tmp = tempfile.mkdtemp(prefix="mbot-rust-bin-a-")
    bin_dir = os.path.join(tmp, "rust-bin")
    os.makedirs(bin_dir)
    os.chmod(bin_dir, 0o755)
    lines = []
    for n in (115, 116, 117, 118, 119):
        name = "batch%d-core" % n
        src = os.path.join(ROOT, "rust", name, "target",
                           "release", "mbot-" + name)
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
    _boot_cases()
    _cf_cases()
    _traffic_cases()
    _release_cases()
    wired = {"%s/%s" % key for key, v in rust_bridge._WIRING.items()
             if v["wired"] and key[0] in rust_bridge._BATCHA_MODULES}
    covered = {op for op, _n, _f, _e in CASES}
    failures = []
    if covered != wired:
        failures.append("wired ops not covered: %s extra: %s"
                        % (sorted(wired - covered),
                           sorted(covered - wired)))
    tmp = setup_binaries()
    compared = served = 0
    try:
        for op, name, fn, expect_rust in CASES:
            results = {}
            for mode in ("off", "shadow", "on"):
                os.environ["MBOT_RUST_EXEC"] = mode
                os.environ["MBOT_RUST_EXEC_MODULES"] = (
                    "batch115,batch116,batch117,batch118,batch119")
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
        # 未接线 op：on 态也绝不执行 Rust（77 个全查）
        os.environ["MBOT_RUST_EXEC"] = "on"
        unwired = [key for key, v in rust_bridge._WIRING.items()
                   if not v["wired"]
                   and key[0] in rust_bridge._BATCHA_MODULES]
        for module, op in sorted(unwired):
            before = rust_bridge.on_stats()["served"]
            got = rust_bridge.dispatch(
                module, op, {}, lambda: "py", lambda r: "rust")
            if got != "py" \
                    or rust_bridge.on_stats()["served"] != before:
                failures.append("unwired %s/%s ran Rust"
                                % (module, op))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("MBOT_RUST_EXEC", None)
        os.environ.pop("MBOT_RUST_EXEC_MODULES", None)

    stats = rust_bridge.shadow_stats()
    for key in ("mismatch", "invalid_result", "extract_failed",
                "run_failed"):
        if stats[key]:
            failures.append("shadow %s=%d" % (key, stats[key]))
    print("ops covered: %d (%s)"
          % (len(covered), ", ".join(sorted(covered))))
    print("cases: %d, shadow compared: %d, on served: %d"
          % (len(CASES), compared, served))
    print("shadow stats: %s" % stats)
    print("on stats: %s" % rust_bridge.on_stats())
    if failures:
        print("FAILURES (%d):" % len(failures))
        for failure in failures:
            print(" -", failure)
        return 1
    print("batchA shadow differential: ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
