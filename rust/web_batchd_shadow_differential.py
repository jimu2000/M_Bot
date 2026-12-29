#!/usr/bin/env python3
"""Batch D (web) shadow 双跑差分：真实 Python 调用点三态比对。

对 batch42 web/security 8 op、batch46 web/config 4 op、batch47
web/sftp 18 op（共 30 wired），逐例在 off / shadow / on 三态调用
生产函数，断言返回值（含异常类型+文案、副作用快照）完全一致；
shadow 必须真的与 Rust 比较（compared 逐例 >=1，mismatch /
invalid_result / run_failed 全程为 0），on 必须真的由 Rust 服务
（served 逐例 >=1）。守卫输入（语义差异只走 Python 的形态）标注
expect_rust=False，断言其不触发 Rust。未接线 13 op 断言 on 态
也不执行 Rust。DNS/SFTP/manager 均用合成假对象，不联网。

用法（先构建三个 crate）：
  export PATH=$HOME/.cargo/bin:$PATH
  for d in batch42-core batch46-core batch47-core; do
    cargo build --release --manifest-path rust/$d/Cargo.toml; done
  python3 rust/web_batchd_shadow_differential.py
需要生产依赖（fastapi/paramiko 等，见 requirements.txt）。
"""
import hashlib
import logging
import os
import shutil
import stat
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("MBOT_RUST_EXEC", None)
os.environ.pop("MBOT_RUST_EXEC_MODULES", None)
os.environ.setdefault("MBOT_WEB_DATA_DIR",
                      tempfile.mkdtemp(prefix="batchd-webdata-"))

import rust_bridge  # noqa: E402

CASES = []
SKIPPED = []


def case(op, name, fn, expect_rust=True):
    CASES.append((op, name, fn, expect_rust))


def capture(fn):
    try:
        return ("ok", fn())
    except Exception as exc:  # noqa: BLE001 - 差分比对异常形态
        return ("err", type(exc).__name__, str(exc))


# ---------------- batch42 web/security ----------------

def _security_cases():
    from web import security as sec

    for ip, allow in (("10.0.0.5", False), ("172.31.255.1", False),
                      ("172.32.0.1", False), ("100.64.0.1", False),
                      ("203.0.113.7", False), ("127.0.0.1", True),
                      ("127.0.0.1", False), ("::1", True),
                      ("::ffff:127.0.0.1", True),
                      ("::ffff:10.0.0.1", False), ("fe80::1", False),
                      ("fd00::1", False), ("2001:db8::1", False),
                      ("not-an-ip", False), ("", False)):
        case("batch42/ip_blocked", ip or "empty",
             lambda ip=ip, allow=allow: sec._ip_is_blocked(ip, allow))
    case("batch42/ip_blocked", "zone-guarded",
         lambda: sec._ip_is_blocked("fe80::1%eth0"), expect_rust=False)
    case("batch42/ip_blocked", "int-guarded",
         lambda: sec._ip_is_blocked(2130706433), expect_rust=False)

    def fake_dns(mapping):
        orig = sec._dns_resolve
        sec._dns_resolve = lambda host: mapping.get(host)
        return orig

    def url_case(url, mapping, allow=False, fail_closed=False):
        def run():
            orig = fake_dns(mapping)
            try:
                return sec.is_blocked_private_url(url, allow, fail_closed)
            finally:
                sec._dns_resolve = orig
        return run

    case("batch42/blocked_url", "literal-private",
         url_case("http://10.0.0.1/admin", {}))
    case("batch42/blocked_url", "public-resolved",
         url_case("https://example.com/x",
                  {"example.com": ["203.0.113.7"]}))
    case("batch42/blocked_url", "resolved-private",
         url_case("https://example.com/x",
                  {"example.com": ["203.0.113.7", "192.168.1.1"]}))
    case("batch42/blocked_url", "dns-fail-closed",
         url_case("https://example.com/x", {}, fail_closed=True))
    case("batch42/blocked_url", "dns-fail-open",
         url_case("https://example.com/x", {}))
    case("batch42/blocked_url", "loopback-allowed",
         url_case("http://127.0.0.1:7890", {}, allow=True))
    case("batch42/blocked_url", "bad-port-guarded",
         url_case("http://example.com:bad/x",
                  {"example.com": ["203.0.113.7"]}),
         expect_rust=False)

    def host_case(host, mapping, allow=True, fail_closed=False):
        def run():
            orig = fake_dns(mapping)
            try:
                return sec.is_blocked_private_host(host, allow,
                                                   fail_closed)
            finally:
                sec._dns_resolve = orig
        return run

    case("batch42/blocked_host", "public",
         host_case("example.com", {"example.com": ["203.0.113.7"]}))
    case("batch42/blocked_host", "literal-private",
         host_case("192.168.0.1", {}))
    case("batch42/blocked_host", "dns-fail-closed",
         host_case("example.com", {}, fail_closed=True))
    case("batch42/blocked_host", "uppercase-guarded",
         host_case("EXAMPLE.com", {"EXAMPLE.com": ["203.0.113.7"]}),
         expect_rust=False)

    def resolve_case(host, mapping, allow=False):
        def run():
            orig = fake_dns(mapping)
            try:
                return sec.resolve_validated_ips(host, allow)
            finally:
                sec._dns_resolve = orig
        return run

    case("batch42/resolve_validated", "dedupe",
         resolve_case("example.com",
                      {"example.com": ["203.0.113.7", "203.0.113.7",
                                       "198.51.100.9"]}))
    case("batch42/resolve_validated", "private-raises",
         resolve_case("example.com",
                      {"example.com": ["10.0.0.1"]}))
    case("batch42/resolve_validated", "dns-fail-raises",
         resolve_case("example.com", {}))
    case("batch42/resolve_validated", "empty-raises",
         resolve_case("example.com", {"example.com": []}))

    for text in ("fail ocid1.instance.oc1.ap-singapore-1.aaaa1111 end",
                 "open /home/user/secret.txt failed",
                 "mail admin@example.com bounce",
                 "普通错误没有敏感信息",
                 "path /opt/mbot/data.json 与邮箱 a.b+c@x-y.example.org",
                 ""):
        case("batch42/sanitize_error_text", text[:16] or "empty",
             lambda text=text: sec.sanitize_error_text(text))
    case("batch42/sanitize_error_text", "combining-mark",
         lambda: sec.sanitize_error_text("e\u0301 /home/a/b"))

    def client_case(direct, forwarded, trusted):
        def run():
            req = types.SimpleNamespace(
                client=types.SimpleNamespace(host=direct),
                headers={"x-forwarded-for": forwarded})
            return sec.get_client_ip(req, trusted)
        return run

    case("batch42/client_ip", "trusted-xff-last",
         client_case("127.0.0.1", "203.0.113.1, 198.51.100.2",
                     ["127.0.0.1", "::1"]))
    case("batch42/client_ip", "untrusted-direct",
         client_case("203.0.113.9", "198.51.100.2", ["127.0.0.1"]))
    case("batch42/client_ip", "trusted-empty-xff",
         client_case("127.0.0.1", "", ["127.0.0.1"]))
    case("batch42/client_ip", "no-direct",
         client_case("", "198.51.100.2", ["127.0.0.1"]))

    for name in ("report.pdf", "报告 2026.pdf", 'a"b\\c.txt', "",
                 None, "résumé.txt"):
        case("batch42/content_disposition", str(name),
             lambda name=name: sec.content_disposition(name))

    def audit_case(action, user, detail):
        def run():
            records = []

            class H(logging.Handler):
                def emit(self, record):
                    records.append(record.getMessage())
            handler = H()
            sec.logger.addHandler(handler)
            old_level = sec.logger.level
            sec.logger.setLevel(logging.INFO)
            try:
                sec.audit_log(action, user, detail)
            finally:
                sec.logger.removeHandler(handler)
                sec.logger.setLevel(old_level)
            return records
        return run

    case("batch42/audit_line", "basic",
         audit_case("login", "admin", "ok"))
    case("batch42/audit_line", "no-user-empty-detail",
         audit_case("logout", None, ""))
    case("batch42/audit_line", "percent-detail",
         audit_case("upload", "admin", "100% done"))


# ---------------- batch46 web/config ----------------

def _config_cases():
    from web import config as cfg

    profiles_cases = (
        {},
        {"DEFAULT": {"region": "us-chicago-1"}},
        {"b": {"region": "us-chicago-1"},
         "a": {"region": "ap-singapore-1"}},
        {"b": {"region": "us-chicago-1"},
         "a": {"region": "us-sanjose-1"}},
        {"z": {"region": "ap-singapore-1"},
         "y": {"region": "ap-singapore-1"}},
    )
    for i, profiles in enumerate(profiles_cases):
        case("batch46/effective_default_profile", str(i),
             lambda profiles=profiles:
             cfg.effective_default_profile(
                 {k: dict(v, compartment_id="comp-fake")
                  for k, v in profiles.items()}))
    for region in ("ap-singapore-1", "us-sanjose-1", "xx-unknown-1",
                   ""):
        case("batch46/region_label", region or "empty",
             lambda region=region: cfg.get_region_label(region))

    def with_profiles(profiles, fn):
        def run():
            orig = dict(cfg.PROFILES)
            cfg.PROFILES.clear()
            cfg.PROFILES.update(
                {k: dict(v, compartment_id="comp-fake")
                 for k, v in profiles.items()})
            try:
                return fn()
            finally:
                cfg.PROFILES.clear()
                cfg.PROFILES.update(orig)
        return run

    same_region = {"prof-a": {"region": "ap-singapore-1"},
                   "prof-b": {"region": "ap-singapore-1"},
                   "prof-c": {"region": "us-chicago-1"}}
    case("batch46/profile_needs_suffix", "first",
         with_profiles(same_region,
                       lambda: cfg._needs_profile_suffix("prof-a")))
    case("batch46/profile_needs_suffix", "second",
         with_profiles(same_region,
                       lambda: cfg._needs_profile_suffix("prof-b")))
    case("batch46/profile_needs_suffix", "unknown-guarded",
         with_profiles(same_region,
                       lambda: cfg._needs_profile_suffix("prof-z")),
         expect_rust=False)
    case("batch46/profile_display_name", "suffix-count",
         with_profiles(same_region,
                       lambda: cfg.profile_display_name("prof-b", 3)))
    case("batch46/profile_display_name", "plain",
         with_profiles(same_region,
                       lambda: cfg.profile_display_name("prof-c")))
    case("batch46/profile_display_name", "count-one",
         with_profiles(same_region,
                       lambda: cfg.profile_display_name("prof-a", 1)))


# ---------------- batch47 web/sftp ----------------

class _Attr:
    def __init__(self, filename, mode, size=0, mtime=0):
        self.filename = filename
        self.st_mode = mode
        self.st_size = size
        self.st_mtime = mtime


class _FakeSftp:
    def __init__(self, normalize_map=None, stat_map=None,
                 lstat_mode=None, lstat_errno=None):
        self.normalize_map = normalize_map or {}
        self.stat_map = stat_map or {}
        self.lstat_mode = lstat_mode
        self.lstat_errno = lstat_errno

    def normalize(self, path):
        if path in self.normalize_map:
            value = self.normalize_map[path]
            if isinstance(value, Exception):
                raise value
            return value
        return path

    def stat(self, path):
        if path in self.stat_map:
            value = self.stat_map[path]
            if isinstance(value, Exception):
                raise value
            return value
        raise OSError(2, "no such file")

    def lstat(self, path):
        if self.lstat_errno is not None:
            raise OSError(self.lstat_errno, "lstat failed")
        return _Attr(os.path.basename(path), self.lstat_mode)


def _sftp_cases():
    from web import sftp as sf

    for home, path in (("/home/a", "/home/a/b"), ("/home/a", "/home/a"),
                       ("/home/a", "/home/ab"), ("/home/a", "/etc"),
                       ("/home/a/", "/home/a/b/c")):
        case("batch47/is_within", path,
             lambda home=home, path=path: sf._is_within(home, path))
    case("batch47/is_within", "root-guarded",
         lambda: sf._is_within("/", "/etc"), expect_rust=False)

    for requested in (None, "", ".", "x/y", "a/../b", "/home/a/x",
                      "../etc", "/etc/passwd", "a/../../etc"):
        case("batch47/safe_path", str(requested),
             lambda requested=requested:
             sf.resolve_safe_path("/home/a", requested))

    case("batch47/validate_real_path", "inside",
         lambda: sf._resolve_real_path(
             _FakeSftp({"/home/a/link": "/home/a/real"}),
             "/home/a", "/home/a/link"))
    case("batch47/validate_real_path", "escape",
         lambda: sf._resolve_real_path(
             _FakeSftp({"/home/a/link": "/etc"}),
             "/home/a", "/home/a/link"))
    case("batch47/parent_join_path", "inside",
         lambda: sf._resolve_parent(
             _FakeSftp({"/home/a/dir": "/home/a/dir"}),
             "/home/a", "/home/a/dir/file.txt"))
    case("batch47/parent_join_path", "escape",
         lambda: sf._resolve_parent(
             _FakeSftp({"/home/a/dir": "/etc"}),
             "/home/a", "/home/a/dir/file.txt"))

    case("batch47/reject_symlink", "regular",
         lambda: sf._reject_target_symlink(
             _FakeSftp(lstat_mode=stat.S_IFREG | 0o644),
             "/home/a", "/home/a/f") or "allow")
    case("batch47/reject_symlink", "symlink",
         lambda: sf._reject_target_symlink(
             _FakeSftp(lstat_mode=stat.S_IFLNK | 0o777),
             "/home/a", "/home/a/f"))
    case("batch47/reject_symlink", "missing",
         lambda: sf._reject_target_symlink(
             _FakeSftp(lstat_errno=2), "/home/a", "/home/a/f")
         or "allow")
    case("batch47/reject_symlink", "other-errno",
         lambda: sf._reject_target_symlink(
             _FakeSftp(lstat_errno=13), "/home/a", "/home/a/f"))

    for name in ("a.py", "a.PY", "noext", "a.exe", ".hidden",
                 "archive.tar.gz"):
        case("batch47/is_text_file", name,
             lambda name=name: sf._is_text_file(name))

    def entry_case(entry, username, owned):
        def run():
            orig_get = sf.manager.get
            orig_owned = sf._session_owned_by
            sf.manager.get = lambda sid: entry
            sf._session_owned_by = lambda e, u: owned
            try:
                return sf._get_entry("sess-fake", username) is entry
            finally:
                sf.manager.get = orig_get
                sf._session_owned_by = orig_owned
        return run

    case("batch47/entry_decision", "ok",
         entry_case({"x": 1}, "admin", True))
    case("batch47/entry_decision", "missing",
         entry_case(None, "admin", False))
    case("batch47/entry_decision", "not-owned",
         entry_case({"x": 1}, "admin", False))
    case("batch47/entry_decision", "no-username",
         entry_case({"x": 1}, None, False))

    import paramiko
    for exc in (PermissionError(13, "denied /home/a/secret"),
                FileNotFoundError(2, "no"),
                OSError(13, "denied"), OSError(39, "not empty"),
                OSError(17, "exists"), OSError(5, "io /home/a/x"),
                paramiko.SSHException("closed"),
                ValueError("weird")):
        case("batch47/sftp_error_response", type(exc).__name__
             + str(getattr(exc, "errno", "")),
             lambda exc=exc: (lambda e: (e.status_code, e.detail))(
                 sf._sftp_error(exc, "列目录")))

    case("batch47/entry_info", "file",
         lambda: sf._entry_info(
             _FakeSftp(), "/home/a", "/home/a",
             _Attr("f.txt", stat.S_IFREG | 0o644, 12, 100)))
    case("batch47/entry_info", "dir",
         lambda: sf._entry_info(
             _FakeSftp(), "/home/a", "/home/a",
             _Attr("d", stat.S_IFDIR | 0o755, 0, 100)))
    case("batch47/entry_info", "symlink-inside",
         lambda: sf._entry_info(
             _FakeSftp({"/home/a/link": "/home/a/real"},
                       {"/home/a/link": _Attr(
                           "real", stat.S_IFDIR | 0o755)}),
             "/home/a", "/home/a",
             _Attr("link", stat.S_IFLNK | 0o777, 4, 100)))
    case("batch47/entry_info", "symlink-outside-broken",
         lambda: sf._entry_info(
             _FakeSftp({"/home/a/link": "/etc"}),
             "/home/a", "/home/a",
             _Attr("link", stat.S_IFLNK | 0o777, 4, 100)))

    def sort_case():
        # 走 api_sftp_list 的排序段等价逻辑：直接调 dispatch 包装
        # 的生产路径在路由里，这里用假 manager/sftp 全程走路由。
        orig_entry = sf._get_entry
        orig_sftp = sf._get_sftp
        orig_home = sf._get_home
        orig_touch = sf.manager.touch
        attrs = [_Attr("b.txt", stat.S_IFREG | 0o644),
                 _Attr("A.txt", stat.S_IFREG | 0o644),
                 _Attr("zdir", stat.S_IFDIR | 0o755),
                 _Attr("adir", stat.S_IFDIR | 0o755)]

        class ListSftp(_FakeSftp):
            def listdir_attr(self, path):
                return list(attrs)
        sf._get_entry = lambda sid, username=None: {}
        sf._get_sftp = lambda entry: ListSftp()
        sf._get_home = lambda entry, sftp: "/home/a"
        sf.manager.touch = lambda sid: None
        try:
            result = sf.api_sftp_list("sess-fake", None,
                                      _session={"username": "admin"})
            return [e["name"] for e in result["entries"]]
        finally:
            sf._get_entry = orig_entry
            sf._get_sftp = orig_sftp
            sf._get_home = orig_home
            sf.manager.touch = orig_touch
    case("batch47/sort_entries", "dirs-first", sort_case)

    for uid in ("0123456789abcdef0123456789abcdef",
                "0123456789ABCDEF0123456789ABCDEF", "short",
                "../etc/passwd"):
        def uid_case(uid=uid):
            orig = sf.config.DATA_DIR
            sf.config.DATA_DIR = "/tmp/batchd-data"
            try:
                return os.path.basename(sf._upload_dir(uid))
            finally:
                sf.config.DATA_DIR = orig
        case("batch47/upload_id_valid", uid[:12], uid_case)

    for size in (0, 1, 1024 * 1024, 1024 * 1024 + 1, 100 * 1024 * 1024):
        case("batch47/total_chunks", str(size),
             lambda size=size: sf._total_chunks(size))

    def upload_env(parts, meta):
        """建临时上传目录，返回 (cleanup, upload_id, meta)。"""
        tmp = tempfile.mkdtemp(prefix="batchd-upload-")
        orig = sf.config.DATA_DIR
        sf.config.DATA_DIR = tmp
        uid = "0123456789abcdef0123456789abcdef"
        directory = sf._upload_dir(uid)
        os.makedirs(directory)
        for index, size in parts.items():
            with open(os.path.join(directory, "%d.part" % index),
                      "wb") as fh:
                fh.write(b"x" * size)
        return tmp, orig, uid, meta

    def received_case():
        tmp, orig, uid, meta = upload_env(
            {0: 100, 2: 50}, {"chunks": [0, 1, 2], "size": 300})
        try:
            return sf._received_bytes(uid, meta)
        finally:
            sf.config.DATA_DIR = orig
            shutil.rmtree(tmp, ignore_errors=True)
    case("batch47/received_bytes", "partial", received_case)

    def progress_case():
        tmp, orig, uid, meta = upload_env(
            {0: 1024 * 1024, 1: 10},
            {"chunks": [0, 1], "size": 1024 * 1024 + 10,
             "filename": "f.bin"})
        try:
            return sf._upload_progress(uid, meta)
        finally:
            sf.config.DATA_DIR = orig
            shutil.rmtree(tmp, ignore_errors=True)
    case("batch47/upload_progress", "complete", progress_case)

    def progress_partial():
        tmp, orig, uid, meta = upload_env(
            {0: 333}, {"chunks": [0], "size": 1000,
                       "filename": "f.bin"})
        try:
            return sf._upload_progress(uid, meta)
        finally:
            sf.config.DATA_DIR = orig
            shutil.rmtree(tmp, ignore_errors=True)
    case("batch47/upload_progress", "partial", progress_partial)

    def stale_case():
        tmp = tempfile.mkdtemp(prefix="batchd-stale-")
        orig = sf.config.DATA_DIR
        sf.config.DATA_DIR = tmp
        try:
            root = sf._uploads_dir()
            os.makedirs(root)
            now = time.time()
            keep = "a" * 32
            delete = "b" * 32
            skip = "not-an-upload"
            for name, created in ((keep, now), (delete, now - 90000)):
                os.makedirs(os.path.join(root, name))
                sf._save_upload_meta(name, {"createdAt": created})
            os.makedirs(os.path.join(root, skip))
            sf._cleanup_stale_uploads()
            return sorted(os.listdir(root))
        finally:
            sf.config.DATA_DIR = orig
            shutil.rmtree(tmp, ignore_errors=True)
    case("batch47/stale_decision", "keep-delete-skip", stale_case)

    def owner_case(meta, session):
        def run():
            orig = sf._load_upload_meta
            sf._load_upload_meta = lambda uid: meta
            try:
                return sf._get_upload_or_404(session, "x" * 32) is meta
            finally:
                sf._load_upload_meta = orig
        return run
    case("batch47/upload_owner_decision", "owner",
         owner_case({"sessionId": "sess-fake"}, "sess-fake"))
    case("batch47/upload_owner_decision", "other",
         owner_case({"sessionId": "sess-other"}, "sess-fake"))
    case("batch47/upload_owner_decision", "missing",
         owner_case(None, "sess-fake"))

    def init_case(filename, size):
        def run():
            orig_entry = sf._get_entry
            orig_sftp = sf._get_sftp
            orig_home = sf._get_home
            orig_touch = sf.manager.touch
            orig_data = sf.config.DATA_DIR
            tmp = tempfile.mkdtemp(prefix="batchd-init-")
            sf.config.DATA_DIR = tmp
            sf._get_entry = lambda sid, username=None: {}
            sf._get_sftp = lambda entry: _FakeSftp()
            sf._get_home = lambda entry, sftp: "/home/a"
            sf.manager.touch = lambda sid: None
            try:
                body = sf.ChunkUploadInitRequest(
                    filename=filename, size=size, path=None)
                result = sf.api_sftp_upload_init(
                    "sess-fake", body,
                    _session={"username": "admin"})
                return (result["ok"], result["chunkSize"],
                        result["totalChunks"])
            finally:
                sf._get_entry = orig_entry
                sf._get_sftp = orig_sftp
                sf._get_home = orig_home
                sf.manager.touch = orig_touch
                sf.config.DATA_DIR = orig_data
                shutil.rmtree(tmp, ignore_errors=True)
        return run
    case("batch47/init_upload_validate", "ok",
         init_case("dir/f.bin", 2500000))
    case("batch47/init_upload_validate", "bad-name",
         init_case("..", 100))
    case("batch47/init_upload_validate", "too-big",
         init_case("f.bin", 101 * 1024 * 1024))
    case("batch47/init_upload_validate", "zero-size",
         init_case("f.bin", 0))

    def chunk_case(data_len):
        def run():
            orig_entry = sf._get_entry
            orig_touch = sf.manager.touch
            orig_data = sf.config.DATA_DIR
            tmp = tempfile.mkdtemp(prefix="batchd-chunk-")
            sf.config.DATA_DIR = tmp
            sf._get_entry = lambda sid, username=None: {}
            sf.manager.touch = lambda sid: None
            try:
                uid = "c" * 32
                directory = sf._upload_dir(uid)
                os.makedirs(directory)
                meta = {"uploadId": uid, "sessionId": "sess-fake",
                        "filename": "f.bin", "size": 10,
                        "chunkSize": sf.CHUNK_UPLOAD_SIZE,
                        "path": "/home/a", "createdAt": time.time(),
                        "chunks": []}
                sf._save_upload_meta(uid, meta)
                upload = types.SimpleNamespace(
                    file=types.SimpleNamespace(
                        read=lambda n: b"x" * min(n, data_len)))
                result = sf.api_sftp_upload_chunk(
                    "sess-fake", uid, 0, file=upload,
                    _session={"username": "admin"})
                return (result["ok"], result["receivedBytes"],
                        result["status"])
            finally:
                sf._get_entry = orig_entry
                sf.manager.touch = orig_touch
                sf.config.DATA_DIR = orig_data
                shutil.rmtree(tmp, ignore_errors=True)
        return run
    case("batch47/chunk_validate", "exact", chunk_case(10))
    case("batch47/chunk_validate", "short", chunk_case(5))
    case("batch47/chunk_validate", "long", chunk_case(11))


def setup_binaries():
    tmp = tempfile.mkdtemp(prefix="mbot-rust-bin-")
    bin_dir = os.path.join(tmp, "rust-bin")
    os.makedirs(bin_dir)
    os.chmod(bin_dir, 0o755)
    lines = []
    for name in ("batch42-core", "batch46-core", "batch47-core"):
        src = os.path.join(ROOT, "rust", name, "target", "release",
                           "mbot-" + name)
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
    _security_cases()
    _config_cases()
    _sftp_cases()

    tmp = setup_binaries()
    failures = []
    compared = served = 0
    try:
        for op, name, fn, expect_rust in CASES:
            results = {}
            for mode in ("off", "shadow", "on"):
                os.environ["MBOT_RUST_EXEC"] = mode
                os.environ["MBOT_RUST_EXEC_MODULES"] = (
                    "batch42,batch46,batch47")
                rust_bridge._shadow_last[0] = 0.0
                rust_bridge._breaker["fails"] = 0
                rust_bridge._breaker["open_until"] = 0.0
                before_shadow = rust_bridge.shadow_stats()
                before_on = rust_bridge.on_stats()
                results[mode] = capture(fn)
                if mode == "shadow":
                    after = rust_bridge.shadow_stats()
                    delta = after["compared"] - before_shadow["compared"]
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
                    after = rust_bridge.on_stats()
                    delta = after["served"] - before_on["served"]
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
        for module, op in (("batch42", "csrf_token"),
                           ("batch42", "verify_csrf"),
                           ("batch46", "read_secret"),
                           ("batch46", "persist_secret"),
                           ("batch46", "resolve_compartment"),
                           ("batch46", "env_compartments"),
                           ("batch46", "build_profiles"),
                           ("batch46", "profile_config"),
                           ("batch46", "env_defaults"),
                           ("batch46", "env_compartments_fallback"),
                           ("batch46", "web_config_constants"),
                           ("batch47", "request_validate"),
                           ("batch47", "sftp_constants")):
            before = rust_bridge.on_stats()["served"]
            got = rust_bridge.dispatch(
                module, op, {"x": 1}, lambda: "py", lambda r: "rust")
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
    if failures:
        print("FAILURES (%d):" % len(failures))
        for failure in failures:
            print(" -", failure)
        return 1
    print("ALL PASS: shadow zero mismatch")
    return 0


if __name__ == "__main__":
    sys.exit(main())
