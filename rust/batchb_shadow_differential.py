#!/usr/bin/env python3
"""Batch B shadow 双跑差分：tgbot 真实调用点三态比对。

对 _WIRING batch B 的 22 个 wired op（batch101/102/104/107/108/
109/110/114），逐例在 off / shadow / on 三态调用生产函数，断言
返回值完全一致；shadow 必须真的与 Rust 比较（compared 逐例 +1，
mismatch/invalid_result/run_failed 全程为 0），on 必须真的由
Rust 服务（served 逐例 +1）。守卫输入（语义差异只走 Python 的
形态）标注 expect_rust=False，断言不触发 Rust。

用法（先构建相关 crate）：
  export PATH=$HOME/.cargo/bin:$PATH
  for n in 101 102 104 107 108 109 110 114; do
    cargo build --release --offline \
      --manifest-path rust/batch$n-core/Cargo.toml; done
  python3 rust/batchb_shadow_differential.py

缺 telegram/paramiko 时用最小 stub 导入（纯函数不触碰它们）；
生产环境有真实依赖时走真实导入。
"""
import hashlib
import os
import shutil
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("MBOT_RUST_EXEC", None)
os.environ.pop("MBOT_RUST_EXEC_MODULES", None)


def _stub_missing():
    try:
        import telegram  # noqa: F401
        import paramiko  # noqa: F401
        return
    except ImportError:
        pass
    tg = types.ModuleType("telegram")
    tge = types.ModuleType("telegram.ext")
    tgr = types.ModuleType("telegram.error")
    tgh = types.ModuleType("telegram.helpers")

    class _B:
        def __init__(self, text=None, callback_data=None, url=None,
                     **kw):
            self.text = text
            self.callback_data = callback_data
            self.url = url

        def to_dict(self):
            data = {"text": self.text}
            if self.callback_data:
                data["callback_data"] = self.callback_data
            if self.url:
                data["url"] = self.url
            return data

    class _M:
        def __init__(self, rows=None):
            self.inline_keyboard = rows or []

        def to_dict(self):
            return {"inline_keyboard": [
                [b.to_dict() for b in row]
                for row in self.inline_keyboard]}

    class _Any:
        def __init__(self, *a, **kw):
            pass

        def __call__(self, *a, **kw):
            return _Any()

        def __getattr__(self, name):
            return _Any()

    tg.InlineKeyboardButton = _B
    tg.InlineKeyboardMarkup = _M
    tg.Update = object
    tg.BotCommand = object
    for name in ("Application", "CallbackQueryHandler",
                 "CommandHandler", "MessageHandler", "filters"):
        setattr(tge, name, _Any)
    tge.ContextTypes = types.SimpleNamespace(DEFAULT_TYPE=object)

    class BadRequest(Exception):
        pass

    tgr.BadRequest = BadRequest
    tgh.escape_markdown = lambda s, **kw: s
    pk = types.ModuleType("paramiko")
    pke = types.ModuleType("paramiko.ssh_exception")

    class NoValidConnectionsError(Exception):
        pass

    pke.NoValidConnectionsError = NoValidConnectionsError
    pk.ssh_exception = pke
    for name in ("MissingHostKeyPolicy", "SSHClient", "AutoAddPolicy",
                 "RejectPolicy", "RSAKey", "Ed25519Key", "ECDSAKey"):
        setattr(pk, name, _Any)
    sys.modules.update({
        "telegram": tg, "telegram.ext": tge, "telegram.error": tgr,
        "telegram.helpers": tgh, "paramiko": pk,
        "paramiko.ssh_exception": pke})


_stub_missing()

import rust_bridge  # noqa: E402
from tgbot import bind_domain as bd  # noqa: E402
from tgbot import client_ops as co  # noqa: E402
from tgbot import cpu_model as cm  # noqa: E402
from tgbot import handlers_client as hc  # noqa: E402
from tgbot import handlers_menu as hm  # noqa: E402
from tgbot import i18n  # noqa: E402
from tgbot import ipv6_toggle as iv  # noqa: E402
from tgbot import menu_tracker as mt  # noqa: E402

CASES = []  # (op, name, fn, expect_rust)


def case(op, name, fn, expect_rust=True):
    CASES.append((op, name, fn, expect_rust))


def _cases():
    # batch101
    case("batch101/validate_proxy", "socks5",
         lambda: hc.validate_proxy_url("socks5://127.0.0.1:1080"))
    case("batch101/validate_proxy", "https",
         lambda: hc.validate_proxy_url("https://proxy.example:8443"))
    case("batch101/validate_proxy", "creds-guarded",
         lambda: hc.validate_proxy_url("socks5://user:pass@h:1080"),
         expect_rust=False)
    case("batch101/validate_proxy", "bad-scheme",
         lambda: hc.validate_proxy_url("ftp://h"), expect_rust=False)
    case("batch101/fmt_key_line", "ed25519",
         lambda: hc.fmt_ssh_key_line(
             {"key": "ssh-ed25519 AAAAC3SyntheticMaterial0001 a@b"}, 0))
    case("batch101/fmt_key_line", "no-comment",
         lambda: hc.fmt_ssh_key_line({"key": "ssh-rsa AAAABBBB"}, 2))
    # batch102
    case("batch102/free_profile_name", "taken",
         lambda: hc._free_profile_name("DEFAULT",
                                       {"DEFAULT", "DEFAULT_2"}))
    case("batch102/free_profile_name", "free",
         lambda: hc._free_profile_name("acct", {"acct_2", "acct_3"}))
    case("batch102/has_section_ci", "match", lambda: _has_section())
    case("batch102/valid_pem", "pem", lambda: _valid_pem(True))
    case("batch102/valid_pem", "cert", lambda: _valid_pem(False))
    case("batch102/is_default_target", "default",
         lambda: hc._is_default_oci_config_target())
    # batch104
    case("batch104/parse_hog_pid", "noisy",
         lambda: hc.parse_memhog_pid("nohup: ignoring input\n4242\n"))
    case("batch104/parse_hog_pid", "none",
         lambda: hc.parse_memhog_pid("no pid here"))
    case("batch104/parse_hog_pid", "unicode-guarded",
         lambda: hc.parse_memhog_pid("１２"), expect_rust=False)
    case("batch104/parse_kill_output", "killed",
         lambda: hc.parse_kill_output("KILLED"))
    case("batch104/parse_kill_output", "gone",
         lambda: hc.parse_kill_output("GONE"))
    case("batch104/build_kill_command", "pid",
         lambda: hc.build_kill_command(4242))
    case("batch104/build_drop_caches", "sudo",
         lambda: hc.build_drop_caches_command(True))
    case("batch104/build_drop_caches", "plain",
         lambda: hc.build_drop_caches_command(False))
    # batch107
    case("batch107/count_running", "mixed", lambda: _count_running())
    case("batch107/password_expired", "fresh",
         lambda: _password_expired(age=10))
    case("batch107/password_expired", "stale",
         lambda: _password_expired(age=90000))
    case("batch107/password_expired", "missing",
         lambda: hm.admin_password_file_expired(
             "/nonexistent/mbot-admin-password"),
         expect_rust=False)
    case("batch107/read_version", "version",
         lambda: _read_version("3.63\n"))
    case("batch107/read_version", "empty", lambda: _read_version(""))
    # batch108 (subprocess captured by Python; stub _run)
    case("batch108/service_status", "active",
         lambda: _service_status("active\n", 0))
    case("batch108/service_status", "bogus",
         lambda: _service_status("bogus\n", 3))
    case("batch108/is_git_repo", "true", lambda: _is_git(0, "true\n"))
    case("batch108/is_git_repo", "false", lambda: _is_git(1, ""))
    # batch109
    case("batch109/validate_subdomain", "www",
         lambda: bd.validate_subdomain("www"))
    case("batch109/validate_subdomain", "root",
         lambda: bd.validate_subdomain("@"))
    case("batch109/validate_subdomain", "bad",
         lambda: bd.validate_subdomain("-bad-"))
    case("batch109/validate_subdomain", "idna-guarded",
         lambda: bd.validate_subdomain("münchen"), expect_rust=False)
    case("batch109/build_fqdn", "www",
         lambda: bd.build_fqdn("www", "example.com"))
    case("batch109/build_fqdn", "root",
         lambda: bd.build_fqdn("@", "example.com"))
    case("batch109/build_fqdn", "upper-guarded",
         lambda: bd.build_fqdn("www", "EXAMPLE.com"),
         expect_rust=False)
    # batch110
    case("batch110/parse_cpu_model", "epyc",
         lambda: cm.parse_cpu_model(
             "model name : AMD EPYC 7763 64-Core Processor"))
    case("batch110/parse_cpu_model", "ampere",
         lambda: cm.parse_cpu_model("Model name: Ampere(R) Altra(R)"))
    case("batch110/parse_cpu_model", "bare-guarded",
         lambda: cm.parse_cpu_model("Neoverse-N1"),
         expect_rust=False)
    case("batch110/parse_ipv6_disabled", "one",
         lambda: iv.parse_sysctl_disabled("1\n"))
    case("batch110/parse_ipv6_disabled", "zero",
         lambda: iv.parse_sysctl_disabled("0"))
    case("batch110/parse_ipv6_disabled", "garbage-guarded",
         lambda: iv.parse_sysctl_disabled("yes"), expect_rust=False)
    case("batch110/parse_global_ipv6", "global",
         lambda: iv.parse_global_ipv6(
             "inet6 fe80::1/64 scope link\n"
             "inet6 2001:db8::10/64 scope global"))
    case("batch110/parse_global_ipv6", "none",
         lambda: iv.parse_global_ipv6("inet6 fe80::1/64 scope link"))
    case("batch110/markup_equal", "equal", lambda: _markup(True))
    case("batch110/markup_equal", "diff", lambda: _markup(False))
    case("batch110/markup_equal", "none-guarded",
         lambda: mt._markup_equal(None, {"inline_keyboard": []}),
         expect_rust=False)
    # batch114
    for key in ("boot", "instances", "domains", "nope"):
        for lang in ("zh", "en"):
            case("batch114/menu_label", "%s/%s" % (key, lang),
                 lambda k=key, l=lang: i18n.menu_item_label(k, l))


def _has_section():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "config")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("[DEFAULT]\nuser=x\n[CloudFlare]\ntoken=y\n")
        return hc._has_section_ci(path, "cloudflare")


def _valid_pem(ok):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "key.pem")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("-----BEGIN PRIVATE KEY-----\n" if ok
                     else "-----BEGIN CERTIFICATE-----\n")
        return hc._is_valid_pem_file(path)


def _count_running():
    orig = hm.list_instances
    hm.list_instances = lambda cli, comp: [
        {"lifecycle-state": "RUNNING"},
        {"lifecycle-state": "STOPPED"},
        {"lifecycle-state": "RUNNING"}]
    orig_client = hm.bot_config.get_oci_client
    orig_comp = hm.bot_config.get_compartment_id
    hm.bot_config.get_oci_client = lambda profile=None: object()
    hm.bot_config.get_compartment_id = lambda profile=None: "comp"
    try:
        return hm._count_running_instances("DEFAULT")
    finally:
        hm.list_instances = orig
        hm.bot_config.get_oci_client = orig_client
        hm.bot_config.get_compartment_id = orig_comp


def _password_expired(age):
    import time
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "pw")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x")
        old = time.time() - age
        os.utime(path, (old, old))
        return hm.admin_password_file_expired(path, ttl_seconds=86400)


def _read_version(content):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "VERSION")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        return hm.read_panel_version(path)


class _Result:
    def __init__(self, returncode, stdout):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = ""


def _service_status(stdout, rc):
    orig = co._run
    co._run = lambda cmd, timeout: _Result(rc, stdout)
    try:
        return co.service_status(co.WEB_SERVICE)
    finally:
        co._run = orig


def _is_git(rc, stdout):
    orig = co._run
    co._run = lambda cmd, timeout: _Result(rc, stdout)
    try:
        return co.is_git_repo("/tmp")
    finally:
        co._run = orig


def _markup(equal):
    def kb(cb):
        return {"inline_keyboard": [[
            {"text": "实例", "callback_data": cb},
            {"text": "返回", "callback_data": "o:menu"}]]}
    return mt._markup_equal(kb("o:instances"),
                            kb("o:instances" if equal else "o:other"))


def setup_binaries():
    tmp = tempfile.mkdtemp(prefix="batchb-rust-bin-")
    bin_dir = os.path.join(tmp, "rust-bin")
    os.makedirs(bin_dir)
    os.chmod(bin_dir, 0o755)
    names = []
    for n in (101, 102, 104, 107, 108, 109, 110, 114):
        src = os.path.join(
            ROOT, "rust", "batch%d-core" % n, "target", "release",
            "mbot-batch%d-core" % n)
        if not os.path.isfile(src):
            raise SystemExit(
                "missing %s; build batch%d-core first" % (src, n))
        name = "batch%d-core" % n
        shutil.copyfile(src, os.path.join(bin_dir, name))
        os.chmod(os.path.join(bin_dir, name), 0o755)
        names.append(name)
    lines = []
    for name in names:
        with open(os.path.join(bin_dir, name), "rb") as fh:
            lines.append("%s  %s" % (
                hashlib.sha256(fh.read()).hexdigest(), name))
    with open(os.path.join(bin_dir, "SHA256SUMS"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    rust_bridge._INSTALL_ROOT = tmp
    return tmp


def capture(fn):
    try:
        return ("ok", fn())
    except Exception as exc:  # noqa: BLE001
        return ("err", type(exc).__name__, str(exc))


def main():
    _cases()
    tmp = setup_binaries()
    failures = []
    compared = served = 0
    modules = ("batch101,batch102,batch104,batch107,batch108,"
               "batch109,batch110,batch114")
    try:
        for op, name, fn, expect_rust in CASES:
            results = {}
            for mode in ("off", "shadow", "on"):
                os.environ["MBOT_RUST_EXEC"] = mode
                os.environ["MBOT_RUST_EXEC_MODULES"] = modules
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
    print("shadow stats: %r" % (stats,))
    if failures:
        print("FAILURES:")
        for failure in failures:
            print(" -", failure)
        return 1
    print("batch B shadow differential: PASS (zero mismatch)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
