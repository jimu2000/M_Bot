"""Rust 执行核桥（第一批：batch112 mbot_config / batch114 i18n 纯函数）。

开关 MBOT_RUST_EXEC=off（默认）/shadow/on，未知值按 off。
MBOT_RUST_EXEC_MODULES 必须显式列名才放行；未设/空字符串=不放行任何
模块（fail-closed，判定模块绝不默认开），未知/空段/重复条目忽略并告警。
shadow 双跑以 Python 结果为准，不一致只告警（限频、只记哈希不记原文）；
on 以 Rust 结果为准，任何失败回退 Python。副作用永远只由 Python 产生：
Rust result 出现 calls/logs 标记或结构不符一律拒绝并回退。
三态计数口径（与审计原文对齐）：执行器副作用（调用方拿到返回值后写配置/
发消息等）在 off/shadow/on 均为恰 1 次、只由 Python 产生；python_fn 是
已证明的纯计算（见 _WIRING 接线清单），off/shadow 执行 1 次，on 且 Rust
结果校验通过时 0 次（纯计算被 Rust 判定替代，不丢任何副作用），on 回退
时 1 次。未接线 op（_WIRING wired=False）三态一律只走 Python。

长驻模式（第六批）：MBOT_RUST_DAEMON=on/off（默认 off，未知值按 off）
只换传输、不换判定：on 时 daemon 已内嵌的已接线 op（握手 ping 的
ops 清单，须为 wired 清单的非空子集）走 rust/daemon 长驻子进程
（stdin/stdout NDJSON 行协议，复用同一 op 信封 + module/id），未内嵌
的已接线 op 直走每次 exec 核（不杀 daemon、不计 fallback）；daemon
失败（启动/握手/超时/协议错误/拒绝）回退每次 exec，再失败回退
Python；off 立即关掉长驻进程回到 exec（回滚开关）。daemon 二进制
同样走 rust-bin 白名单 + SHA256SUMS 验签，未验不执行。协议与盘点见
rust/daemon/README.md。
"""
import atexit
import hashlib
import json
import logging
import os
import selectors
import signal
import subprocess
import threading
import time

log = logging.getLogger("mbot.rust_bridge")

_INSTALL_ROOT = os.path.dirname(os.path.abspath(__file__))
_STDIN_CAP = 1024 * 1024
_STDOUT_CAP = 1024 * 1024
_STDERR_CAP = 64 * 1024
_TIMEOUT_ON = 2.0
_TIMEOUT_SHADOW = 0.5

# 模块 -> rust-bin 内二进制名（白名单映射，禁止 cwd/PATH 查找、禁止 env 覆盖路径）
_BINARIES = {
    "batch112": "batch112-core",
    "batch114": "batch114-core",
    # second batch decision cores (main added; shadow only until a call
    # point is wired and zero-mismatch is proven, never on by default)
    "instance-state": "instance-state",
    "quota-guard": "quota-guard",
    "scheduler-decision": "scheduler-decision",
    "tgroute": "tgroute",
    # batches 3/4/5 (v3.62): state-file / oci-readonly / machine-ops.
    # 25/29 ops wired at proven pure Python call sites (see _WIRING);
    # auth_record_validate / build_request / signing_material /
    # pagination_decision stay wired=False (no pure call site).
    "state-file": "state-file",
    "oci-readonly": "oci-readonly",
    "machine-ops": "machine-ops",
}
# 每模块只放行已接线的纯函数 op
_OPS = {
    "batch112": {"parse_config_bool", "parse_chat_value",
                 "clean_config_value", "unquote_env_value"},
    "batch114": {"normalize_lang", "translate_text"},
    "instance-state": {"decide"},
    "quota-guard": {"decide"},
    "scheduler-decision": {"decide"},
    "tgroute": {"route_callback", "parse_callback", "callback_tail_index",
                "callback_data_valid", "menu_key", "menu_number",
                "menu_callback", "menu_page_count", "menu_page"},
    "state-file": {"atomic_write_plan", "secure_path_ok", "file_mode_plan",
                   "stale_temp_plan", "credential_record_validate",
                   "pending_credential_validate", "task_record_validate",
                   "auth_record_validate", "preset_validate",
                   "region_plan_validate", "config_value_validate"},
    "oci-readonly": {"build_request", "signing_material",
                     "parse_response", "pagination_decision"},
    "machine-ops": {"pin_check", "drop_pin", "require_pinned_env",
                    "ssh_ports_to_try", "protected_dd_target",
                    "dd_password_ok", "validate_public_key", "sftp_arch",
                    "sftp_rule_allows_port", "tftp_allowlist",
                    "tftp_expired", "console_rsa_key_ok",
                    "cert_domain_ok", "cert_status"},
}

# Batches 3/4/5 result validation: allowed key set per module plus
# mandatory typed core fields; unknown keys / side-effect markers /
# oversize strings or lists are rejected (Python decides). Exact
# per-op schemas live in each crate README + differential fixtures.
_BATCH345_KEYS = {
    "state-file": {"ok", "valid", "issues", "warnings", "parent",
        "temp_dir", "basename", "temp_prefix", "file_mode",
        "file_mode_octal", "dir_mode", "dir_mode_octal", "create_parent",
        "replace", "chmod_after_replace", "temp_name_random", "trusted",
        "normalized_path", "matched_dir", "kind", "exists",
        "current_mode", "expected_mode", "expected_mode_octal",
        "target_mode", "action", "too_wide", "cutoff", "remove",
        "removed_count", "keep_count", "total_count",
        "normalized_ssh_port", "password_state", "is_pending", "has_ip",
        "has_instance_name", "ref_valid", "expired", "age_seconds",
        "expires_at_epoch", "ttl_seconds", "normalized_id",
        "normalized_kind", "normalized_status", "normalized_origin",
        "status", "origin", "is_terminal", "is_running",
        "cancel_requested", "log_count", "has_result", "has_grab_spec",
        "created_at", "summary_fields", "table", "required_fields",
        "missing_fields", "is_expired", "field_count", "known_shape",
        "normalized_count", "normalized_public_ip_mode", "has_image_id",
        "has_subnet_id", "has_availability_domain", "has_ssh_public_key",
        "has_startup_script", "profile", "region", "present_keys",
        "merged_keys", "added_keys", "kept_existing_keys",
        "missing_keys", "complete", "mode", "original_length",
        "cleaned_length", "would_change", "has_newline",
        "has_surrounding_space", "is_empty_after_clean"},
    "oci-readonly": {"ok", "op", "valid", "error", "host", "url_path",
        "canonical_query", "request_target", "key_id", "headers",
        "signing_string", "category", "retryable", "request_id",
        "next_page", "item_count", "error_code", "action", "reason"},
    "machine-ops": {"ok", "decision", "reason_code", "accepted",
        "label", "fingerprint", "fingerprint_display", "pin_action",
        "next_pinned", "dropped", "remaining_entries",
        "remaining_count", "require_pinned", "blocked", "ports",
        "recorded_port", "default_port", "protected", "configured",
        "allowed", "protected_count", "valid", "length", "classes",
        "uuid_like", "has_forbidden", "has_control",
        "keep_password_login", "disable_password_login_effective",
        "password_login_reason", "key_type",
        "normalized_key", "comment_present", "decoded_len", "arch",
        "file_name", "sha256", "size", "allows", "port_range_covers",
        "port", "protocol", "matched_index", "valid_entries",
        "invalid_entries", "expired", "enabled", "remaining_seconds",
        "auto_off_valid", "blob_present", "strict_valid", "domain",
        "acmeEnabled", "issuer", "notBefore", "notAfter", "source",
        "remainingHours", "status"},
}

_shadow_sem = threading.BoundedSemaphore(2)
# P1-3: every shadow outcome is counted here even when the log line is
# rate-limited or the run is skipped, so mismatches can never be漏记.
_shadow_stats = {"compared": 0, "mismatch": 0, "invalid_result": 0,
                 "extract_failed": 0, "run_failed": 0,
                 "skipped_rate": 0, "skipped_busy": 0}
_shadow_stats_lock = threading.Lock()


def _count(key):
    with _shadow_stats_lock:
        _shadow_stats[key] += 1


def shadow_stats():
    """Snapshot of shadow counters (compared/mismatch/skipped/...)."""
    with _shadow_stats_lock:
        return dict(_shadow_stats)
# P2-5: on-path concurrency gate + circuit breaker. Busy/open breaker
# falls back to Python immediately instead of piling up threads behind a
# hung Rust binary (each call may take _TIMEOUT_ON).
_on_sem = threading.BoundedSemaphore(4)
_on_stats = {"served": 0, "fallback": 0, "skipped_busy": 0,
             "breaker_open": 0, "run_failed": 0}
_breaker = {"fails": 0, "open_until": 0.0}
_breaker_lock = threading.Lock()
_BREAKER_THRESHOLD = 5
_BREAKER_COOLDOWN = 60.0


def on_stats():
    with _shadow_stats_lock:
        return dict(_on_stats)


def _on_count(key):
    with _shadow_stats_lock:
        _on_stats[key] += 1


def _breaker_allows():
    with _breaker_lock:
        return time.monotonic() >= _breaker["open_until"]


def _breaker_record(ok):
    with _breaker_lock:
        if ok:
            _breaker["fails"] = 0
            _breaker["open_until"] = 0.0
        else:
            _breaker["fails"] += 1
            if _breaker["fails"] >= _BREAKER_THRESHOLD:
                _breaker["open_until"] = time.monotonic() + _BREAKER_COOLDOWN
                _breaker["fails"] = 0


_log_lock = threading.Lock()
_log_last = {}
_shadow_rate_lock = threading.Lock()
_shadow_last = [0.0]


def _warn_rate_limited(key, msg, *args):
    now = time.monotonic()
    with _log_lock:
        if now - _log_last.get(key, 0.0) < 60.0:
            return
        _log_last[key] = now
    log.warning(msg, *args)


def mode():
    raw = os.environ.get("MBOT_RUST_EXEC", "off").strip().lower()
    if raw in ("off", "shadow", "on"):
        return raw
    _warn_rate_limited("mode", "MBOT_RUST_EXEC 未知值 %r，按 off 处理", raw)
    return "off"


def _modules():
    raw = os.environ.get("MBOT_RUST_EXEC_MODULES")
    if raw is None:
        return set()  # fail-closed: explicit allowlist required
    allowed = set()
    for part in raw.split(","):
        name = part.strip()
        if not name:
            continue
        if name not in _BINARIES:
            _warn_rate_limited("mod:" + name,
                               "MBOT_RUST_EXEC_MODULES 未知模块 %r，已忽略", name)
            continue
        allowed.add(name)
    return allowed


def _rust_bin_path(name, label):
    """rust-bin 内白名单二进制路径 + 验签（exec 核与 daemon 共用）。"""
    bin_dir = os.path.realpath(os.path.join(_INSTALL_ROOT, "rust-bin"))
    path = os.path.realpath(os.path.join(bin_dir, name))
    # 软链解析后仍须在 rust-bin 内
    if os.path.dirname(path) != bin_dir:
        _warn_rate_limited("path:" + label, "rust 二进制路径逃逸 rust-bin: %s", label)
        return None
    if not os.path.isfile(path) or not os.access(path, os.X_OK):
        return None
    if not _binary_trusted(label, bin_dir, path):
        return None
    return path


def _binary_path(module):
    name = _BINARIES.get(module)
    if not name:
        return None
    return _rust_bin_path(name, module)


# P2-4: binary trust. rust-bin/SHA256SUMS ("<sha256>  <name>" lines,
# written at install time by install.sh setup_rust_default) is verified
# before exec; a present manifest with a missing/mismatched entry, or a
# group/world-writable bin dir or binary, rejects the binary. No
# manifest: BOTH shadow and on fail closed to Python -- an unverified
# binary is never executed, not even to gather shadow evidence.
_manifest_cache = {}


def _manifest(bin_dir):
    mpath = os.path.join(bin_dir, "SHA256SUMS")
    try:
        st = os.stat(mpath)
    except OSError:
        return None
    key = (mpath, st.st_mtime_ns, st.st_size)
    if key in _manifest_cache:
        return _manifest_cache[key]
    entries = {}
    try:
        with open(mpath, encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) == 2 and len(parts[0]) == 64:
                    entries[parts[1].lstrip("*")] = parts[0].lower()
    except OSError:
        entries = {}
    _manifest_cache.clear()
    _manifest_cache[key] = entries
    return entries


def _binary_trusted(module, bin_dir, path):
    for target in (bin_dir, path):
        try:
            if os.stat(target).st_mode & 0o022:
                _warn_rate_limited(
                    "perm:" + module,
                    "rust-bin 目录/二进制组或全局可写，拒绝 %s", module)
                return False
        except OSError:
            return False
    entries = _manifest(bin_dir)
    if entries is None:
        _warn_rate_limited(
            "manifest:" + module,
            "rust-bin 无 SHA256SUMS 清单，%s 回退 Python（未验二进制不执行）%s",
            mode(), module)
        return False
    want = entries.get(os.path.basename(path))
    if not want:
        _warn_rate_limited("manifest:" + module,
                           "SHA256SUMS 无 %s 条目，拒绝", module)
        return False
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
    except OSError:
        return False
    if h.hexdigest() != want:
        _warn_rate_limited("hash:" + module,
                           "rust 二进制哈希与清单不符，拒绝 %s", module)
        return False
    return True


def _reject_constant(name):
    raise ValueError("non-finite JSON constant: " + name)


def _hash(data):
    return hashlib.sha256(data).hexdigest()[:12]


def _envelope_result(doc, module, op, raw, daemon_req_id=None):
    """P2-2 信封校验（exec/daemon 共用）：schema_version 严格 int 1、
    op 回显必带且一致、ok 严格 True、result 为 dict、未知键拒绝。
    daemon 额外要求 module/id 回显一致（防流失步串话）。"""
    if isinstance(doc, dict):
        sv = doc.get("schema_version")
        if type(sv) is not int or sv != 1:
            _warn_rate_limited("envver:%s:%s" % (module, op),
                               "rust 信封 schema_version 缺失/不符 %s/%s",
                               module, op)
            return None
        if doc.get("op") != op:
            _warn_rate_limited("envop:%s:%s" % (module, op),
                               "rust 信封 op 回显不符 %s/%s", module, op)
            return None
        if daemon_req_id is not None and (
                doc.get("module") != module
                or doc.get("id") != daemon_req_id
                or type(doc.get("id")) is not int):
            _warn_rate_limited("envdaemon:%s:%s" % (module, op),
                               "rust daemon 信封 module/id 回显不符 %s/%s",
                               module, op)
            return None
    allowed = {"ok", "result", "schema_version", "op"}
    if daemon_req_id is not None:
        allowed |= {"module", "id"}
    if not isinstance(doc, dict) or doc.get("ok") is not True \
            or not isinstance(doc.get("result"), dict) \
            or not set(doc) <= allowed:
        _warn_rate_limited("env:%s:%s" % (module, op),
                           "rust 信封不符 %s/%s out_hash=%s", module, op,
                           _hash(raw))
        return None
    return doc["result"]


def _run_exec(module, op, body, timeout):
    """跑 Rust 二进制（每次 exec），返回 result dict 或 None。"""
    path = _binary_path(module)
    if path is None:
        return None
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
    try:
        proc = subprocess.Popen(
            [path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, shell=False, env=env,
            cwd=os.path.dirname(path), start_new_session=True)
    except OSError as exc:
        _warn_rate_limited("spawn:" + module, "rust 启动失败 %s: %s", module, exc)
        return None
    out, err = bytearray(), bytearray()
    deadline = time.monotonic() + timeout
    sel = selectors.DefaultSelector()
    for stream, buf, cap in ((proc.stdout, out, _STDOUT_CAP),
                             (proc.stderr, err, _STDERR_CAP)):
        os.set_blocking(stream.fileno(), False)
        sel.register(stream, selectors.EVENT_READ, (buf, cap))
    oversize = False
    try:
        proc.stdin.write(body)
        proc.stdin.close()
        while sel.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(path, timeout)
            for key, _ in sel.select(remaining):
                buf, cap = key.data
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    sel.unregister(key.fileobj)
                    continue
                buf += chunk
                if len(buf) > cap:
                    oversize = True
                    raise subprocess.TimeoutExpired(path, timeout)
        proc.wait(timeout=max(0.1, deadline - time.monotonic()))
    except (subprocess.TimeoutExpired, OSError, BrokenPipeError) as exc:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
        _warn_rate_limited(
            "run:%s:%s" % (module, op),
            "rust 调用失败 %s/%s oversize=%s err_len=%d err_hash=%s: %s",
            module, op, oversize, len(err), _hash(bytes(err)), type(exc).__name__)
        return None
    finally:
        sel.close()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                stream.close()
            except Exception:
                pass
    if proc.returncode != 0:
        _warn_rate_limited("rc:%s:%s" % (module, op),
                           "rust 非零退出 %s/%s rc=%s err_len=%d err_hash=%s",
                           module, op, proc.returncode, len(err), _hash(bytes(err)))
        return None
    try:
        # parse_constant: Python json accepts NaN/Infinity by default;
        # a decision result must never carry non-finite numbers (P1-4).
        doc = json.loads(bytes(out).decode("utf-8"),
                         parse_constant=_reject_constant)
    except (ValueError, UnicodeDecodeError):
        _warn_rate_limited("json:%s:%s" % (module, op),
                           "rust 输出非 JSON %s/%s out_hash=%s", module, op, _hash(bytes(out)))
        return None
    return _envelope_result(doc, module, op, bytes(out))


# ---- 长驻 daemon 传输（第六批）：MBOT_RUST_DAEMON=on 才启用 ----
# install.sh 把 rust/daemon 构建产物按目录名落到 rust-bin/daemon 并写
# SHA256SUMS，与 exec 核同一验签路径。daemon 内嵌已接线热 op 子集
# （现为第一/二批 5 个）；握手 ping 核对 ops 清单是非空、且为 wired
# 清单子集（多报未知 op = 二进制与桥清单不一致，拒绝启用），桥按
# 清单路由：清单内走长驻，清单外已接线 op 直走 exec 核，判定语义
# 不因传输降级。旧二进制缺新 op 时新 op 自动走 exec，不静默吞掉。
_DAEMON_BINARY = "daemon"
_DAEMON_COOLDOWN = 60.0
_DAEMON_SKIP = object()  # op 未内嵌 daemon：直走 exec，非失败
_daemon_lock = threading.Lock()
_daemon = {"proc": None, "buf": bytearray(), "next_id": 1,
           "cooldown_until": 0.0, "owner_pid": None, "ops": frozenset()}
_daemon_stats = {"served": 0, "refused": 0, "failed": 0,
                 "fallback_exec": 0, "spawned": 0, "cooldown_skips": 0}


def daemon_mode():
    raw = os.environ.get("MBOT_RUST_DAEMON", "off").strip().lower()
    if raw in ("on", "off"):
        return raw
    _warn_rate_limited("daemon_mode",
                       "MBOT_RUST_DAEMON 未知值 %r，按 off 处理", raw)
    return "off"


def daemon_stats():
    with _shadow_stats_lock:
        return dict(_daemon_stats)


def _daemon_count(key):
    with _shadow_stats_lock:
        _daemon_stats[key] += 1


def _daemon_kill_locked():
    """调用方须持 _daemon_lock。杀进程组并清状态（不设冷却）。"""
    proc = _daemon["proc"]
    _daemon["proc"] = None
    _daemon["buf"] = bytearray()
    _daemon["owner_pid"] = None
    _daemon["ops"] = frozenset()
    if proc is None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        proc.wait(timeout=2)
    except Exception:
        pass
    for stream in (proc.stdin, proc.stdout):
        try:
            stream.close()
        except Exception:
            pass


def _daemon_fail_locked():
    _daemon_kill_locked()
    _daemon["cooldown_until"] = time.monotonic() + _DAEMON_COOLDOWN
    _daemon_count("failed")


def _daemon_shutdown():
    """关长驻进程（atexit / 回滚 off / 测试清理）；幂等。"""
    with _daemon_lock:
        if _daemon["owner_pid"] not in (None, os.getpid()):
            # fork 后子进程不杀父进程的 daemon，只丢弃引用
            _daemon["proc"] = None
            _daemon["buf"] = bytearray()
            _daemon["owner_pid"] = None
            _daemon["ops"] = frozenset()
            return
        _daemon_kill_locked()


atexit.register(_daemon_shutdown)


def _daemon_readline_locked(deadline):
    """读一行响应（bytes，不含换行）；超时/EOF/超限返回 None。
    调用方须持 _daemon_lock；多余字节留缓冲供下一请求。"""
    buf = _daemon["buf"]
    proc = _daemon["proc"]
    sel = selectors.DefaultSelector()
    try:
        sel.register(proc.stdout, selectors.EVENT_READ)
        while True:
            idx = buf.find(b"\n")
            if idx >= 0:
                line = bytes(buf[:idx])
                del buf[:idx + 1]
                return line if len(line) <= _STDOUT_CAP else None
            if len(buf) > _STDOUT_CAP:
                return None
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not sel.select(remaining):
                return None
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                return None  # EOF: daemon 已退出
            buf += chunk
    except OSError:
        return None
    finally:
        sel.close()


def _daemon_request_locked(module, op, payload, timeout):
    """发一请求读一响应。返回 (status, result)：
    served=result dict；refused=daemon 在同步状态下拒绝（ok=false
    信封回显一致）；failed=传输/协议失败（已杀进程并冷却）。"""
    proc = _daemon["proc"]
    req_id = _daemon["next_id"]
    _daemon["next_id"] = req_id + 1
    line = json.dumps({"schema_version": 1, "module": module, "op": op,
                       "input": payload, "id": req_id},
                      ensure_ascii=False).encode("utf-8") + b"\n"
    try:
        proc.stdin.write(line)
        proc.stdin.flush()
    except (OSError, BrokenPipeError):
        _daemon_fail_locked()
        return "failed", None
    raw = _daemon_readline_locked(time.monotonic() + timeout)
    if raw is None:
        _warn_rate_limited("daemon_run:%s:%s" % (module, op),
                           "rust daemon 超时/EOF/超限 %s/%s，回退 exec",
                           module, op)
        _daemon_fail_locked()
        return "failed", None
    try:
        doc = json.loads(raw.decode("utf-8"),
                         parse_constant=_reject_constant)
    except (ValueError, UnicodeDecodeError):
        _warn_rate_limited("daemon_json:%s:%s" % (module, op),
                           "rust daemon 输出非 JSON %s/%s out_hash=%s",
                           module, op, _hash(raw))
        _daemon_fail_locked()
        return "failed", None
    if isinstance(doc, dict) and doc.get("ok") is False \
            and doc.get("module") == module and doc.get("op") == op \
            and doc.get("id") == req_id and type(doc.get("id")) is int \
            and type(doc.get("schema_version")) is int \
            and doc.get("schema_version") == 1 \
            and isinstance(doc.get("error"), dict):
        # 同步拒绝（如 unsupported_op）：流未失步，但说明二进制与
        # 本桥 op 清单不一致，冷却期内直走 exec，避免逐请求拒绝。
        _warn_rate_limited("daemon_refused:%s:%s" % (module, op),
                           "rust daemon 拒绝 %s/%s code=%s，回退 exec",
                           module, op, doc["error"].get("code"))
        _daemon_kill_locked()
        _daemon["cooldown_until"] = time.monotonic() + _DAEMON_COOLDOWN
        _daemon_count("refused")
        return "refused", None
    result = _envelope_result(doc, module, op, raw, daemon_req_id=req_id)
    if result is None:
        _daemon_fail_locked()
        return "failed", None
    if module != "_daemon":
        _daemon_count("served")
    return "served", result


def _daemon_spawn_locked(timeout):
    """启动并握手。成功 True；失败已清理+冷却，返回 False。"""
    path = _rust_bin_path(_DAEMON_BINARY, "daemon")
    if path is None:
        _daemon["cooldown_until"] = time.monotonic() + _DAEMON_COOLDOWN
        _daemon_count("failed")
        return False
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
    try:
        proc = subprocess.Popen(
            [path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, shell=False, env=env,
            cwd=os.path.dirname(path), start_new_session=True)
    except OSError as exc:
        _warn_rate_limited("daemon_spawn", "rust daemon 启动失败: %s", exc)
        _daemon["cooldown_until"] = time.monotonic() + _DAEMON_COOLDOWN
        _daemon_count("failed")
        return False
    _daemon["proc"] = proc
    _daemon["buf"] = bytearray()
    _daemon["owner_pid"] = os.getpid()
    _daemon["next_id"] = 1
    _daemon_count("spawned")
    status, result = _daemon_request_locked("_daemon", "ping", {}, timeout)
    wired = {"%s/%s" % key for key, v in _WIRING.items() if v["wired"]}
    ops = result.get("ops") if isinstance(result, dict) else None
    ops_ok = (isinstance(ops, list) and bool(ops)
              and all(isinstance(o, str) for o in ops)
              and len(set(ops)) == len(ops)
              and set(ops) <= wired)
    if status != "served" or result.get("daemon") != "mbot-daemon" \
            or result.get("protocol") != 1 or not ops_ok:
        _warn_rate_limited("daemon_ping",
                           "rust daemon 握手失败/ops 非 wired 子集，"
                           "回退 exec")
        if _daemon["proc"] is not None:
            _daemon_fail_locked()
        return False
    _daemon["ops"] = frozenset(ops)
    return True


def _run_daemon(module, op, payload, timeout):
    """长驻传输。返回 result dict；_DAEMON_SKIP=op 未内嵌（直走
    exec，非失败）；None=daemon 失败（调用方回退 exec 并计数）。"""
    with _daemon_lock:
        if _daemon["proc"] is not None \
                and _daemon["owner_pid"] != os.getpid():
            # fork 后继承的管道不属于本进程：丢弃引用，自己另起
            _daemon["proc"] = None
            _daemon["buf"] = bytearray()
            _daemon["owner_pid"] = None
            _daemon["ops"] = frozenset()
        if _daemon["proc"] is not None \
                and _daemon["proc"].poll() is not None:
            _daemon_fail_locked()  # 已退出：冷却后回退 exec
            return None
        if _daemon["proc"] is None:
            if time.monotonic() < _daemon["cooldown_until"]:
                _daemon_count("cooldown_skips")
                return None
            if not _daemon_spawn_locked(timeout):
                return None
        if "%s/%s" % (module, op) not in _daemon["ops"]:
            return _DAEMON_SKIP
        _status, result = _daemon_request_locked(
            module, op, payload, timeout)
        return result


def _run(module, op, payload, timeout):
    """Rust 判定入口：daemon=on 先长驻，失败回退 exec；off 纯 exec
    并关掉长驻进程（回滚）。返回 result dict 或 None（回退 Python）。"""
    body = json.dumps({"schema_version": 1, "op": op, "input": payload},
                      ensure_ascii=False).encode("utf-8")
    if len(body) > _STDIN_CAP:
        _warn_rate_limited("stdin:" + module,
                           "rust stdin 超 1MiB，%s/%s 回退", module, op)
        return None
    if daemon_mode() == "on":
        result = _run_daemon(module, op, payload, timeout)
        if result is _DAEMON_SKIP:
            pass  # 未内嵌 op 直走 exec，不算 daemon 失败
        elif result is not None:
            return result
        else:
            _daemon_count("fallback_exec")
    elif _daemon["proc"] is not None:
        _daemon_shutdown()
    return _run_exec(module, op, body, timeout)


def _has_side_effect_markers(obj, depth=0):
    if depth > 8:
        return True
    if isinstance(obj, dict):
        if "calls" in obj or "logs" in obj:
            return True
        return any(_has_side_effect_markers(v, depth + 1) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_side_effect_markers(v, depth + 1) for v in obj)
    return False


# result 深校验：每 op 允许键与值类型，防类型漂移/副作用标记带出
_RESULT_SPEC = {
    ("batch112", "parse_config_bool"): {"ok": bool, "value": bool},
    ("batch112", "parse_chat_value"): {"ok": bool, "value": (int, str)},
    ("batch112", "clean_config_value"): {"ok": bool, "value": str},
    ("batch112", "unquote_env_value"): {"ok": bool, "value": str},
    ("batch114", "normalize_lang"): {"ok": bool, "lang": (str, type(None)),
                                     "normalized": bool},
    ("batch114", "translate_text"): {"ok": bool, "text": str, "lang": str,
                                     "formatted": bool, "source": str},
    ("instance-state", "decide"): {"ok": bool, "kind": str, "next": str,
                                   "reason": str},
    ("quota-guard", "decide"): {"ok": bool, "action": str, "reason": str,
                                "max_permille": int, "headroom": list},
    ("scheduler-decision", "decide"): {"ok": bool, "action": str,
                                       "reason": str, "next_due": int,
                                       "overdue": int},
    ("tgroute", "route_callback"): {"ok": bool, "handler": (str, type(None))},
    ("tgroute", "parse_callback"): {"ok": bool, "parts": list},
    ("tgroute", "callback_tail_index"): {"ok": bool,
                                         "index": (int, type(None))},
    ("tgroute", "callback_data_valid"): {"ok": bool, "valid": bool},
    ("tgroute", "menu_key"): {"ok": bool, "key": (str, type(None))},
    ("tgroute", "menu_number"): {"ok": bool, "number": (int, type(None))},
    ("tgroute", "menu_callback"): {"ok": bool,
                                   "callback": (str, type(None))},
    ("tgroute", "menu_page_count"): {"ok": bool, "count": int},
    ("tgroute", "menu_page"): {"ok": bool, "items": list},
}


# Batches 3/4/5 exact per-op result schemas (key set + field types).
# Types: bool/int/str/list/dict strict (bool is not int); float fields
# accept int or float (JSON numbers); (T, type(None)) is nullable.
_N = type(None)
_STATE_COMMON = {"ok": bool, "valid": bool, "issues": list,
                 "warnings": list}
_OCI_COMMON = {"ok": bool, "op": str, "valid": bool, "error": str}
_MACHINE_COMMON = {"ok": bool, "decision": str, "reason_code": str}
_BATCH345_SPEC = {
    ("state-file", "atomic_write_plan"): dict(
        _STATE_COMMON, parent=str, temp_dir=str, basename=str,
        temp_prefix=str, file_mode=int, file_mode_octal=str,
        dir_mode=int, dir_mode_octal=str, create_parent=bool,
        replace=bool, chmod_after_replace=bool, temp_name_random=bool),
    ("state-file", "secure_path_ok"): dict(
        _STATE_COMMON, trusted=bool, normalized_path=(str, _N),
        parent=(str, _N), matched_dir=(str, _N)),
    ("state-file", "file_mode_plan"): dict(
        _STATE_COMMON, kind=str, exists=bool,
        current_mode=(int, _N), expected_mode=int,
        expected_mode_octal=str, target_mode=(int, _N), action=str,
        too_wide=bool),
    ("state-file", "stale_temp_plan"): dict(
        _STATE_COMMON, cutoff=(int, float), remove=list,
        removed_count=int, keep_count=int, total_count=int),
    ("state-file", "credential_record_validate"): dict(
        _STATE_COMMON, normalized_ssh_port=(int, _N), password_state=str,
        is_pending=bool, has_ip=bool, has_instance_name=bool),
    ("state-file", "pending_credential_validate"): dict(
        _STATE_COMMON, ref_valid=bool, expired=bool,
        age_seconds=(int, float, _N),
        expires_at_epoch=(int, float, _N), ttl_seconds=(int, float)),
    ("state-file", "task_record_validate"): dict(
        _STATE_COMMON, normalized_id=(str, _N),
        normalized_kind=(str, _N), normalized_status=(str, _N),
        normalized_origin=(str, _N), is_terminal=bool, is_running=bool,
        cancel_requested=bool, log_count=int, has_result=bool,
        has_grab_spec=bool, created_at=(int, float, _N),
        summary_fields=list),
    ("state-file", "auth_record_validate"): dict(
        _STATE_COMMON, table=str, required_fields=list,
        missing_fields=list, is_expired=(bool, _N)),
    ("state-file", "preset_validate"): dict(
        _STATE_COMMON, field_count=int, known_shape=bool,
        normalized_count=(int, _N), normalized_public_ip_mode=(str, _N),
        normalized_ssh_port=(int, _N), has_image_id=bool,
        has_subnet_id=bool, has_availability_domain=bool,
        has_ssh_public_key=bool, has_startup_script=bool),
    ("state-file", "region_plan_validate"): dict(
        _STATE_COMMON, profile=str, region=str, present_keys=list,
        merged_keys=list, added_keys=list, kept_existing_keys=list,
        missing_keys=list, complete=bool),
    ("state-file", "config_value_validate"): dict(
        _STATE_COMMON, mode=str, original_length=int,
        cleaned_length=int, would_change=bool, has_newline=bool,
        has_surrounding_space=bool, is_empty_after_clean=bool),
    ("oci-readonly", "build_request"): dict(
        _OCI_COMMON, host=str, url_path=str, canonical_query=str,
        request_target=str),
    ("oci-readonly", "signing_material"): dict(
        _OCI_COMMON, key_id=str, headers=str, signing_string=str),
    ("oci-readonly", "parse_response"): dict(
        _OCI_COMMON, category=str, retryable=bool, request_id=str,
        next_page=str, item_count=int, error_code=str),
    ("oci-readonly", "pagination_decision"): dict(
        _OCI_COMMON, action=str, reason=str),
    ("machine-ops", "pin_check"): dict(
        _MACHINE_COMMON, accepted=bool, label=str, fingerprint=str,
        fingerprint_display=str, pin_action=str, next_pinned=(str, _N)),
    ("machine-ops", "drop_pin"): dict(
        _MACHINE_COMMON, label=str, dropped=bool,
        remaining_entries=list, remaining_count=int),
    ("machine-ops", "require_pinned_env"): dict(
        _MACHINE_COMMON, require_pinned=bool, blocked=bool),
    ("machine-ops", "ssh_ports_to_try"): dict(
        _MACHINE_COMMON, ports=list, recorded_port=(int, _N),
        default_port=int),
    ("machine-ops", "protected_dd_target"): dict(
        _MACHINE_COMMON, protected=bool, configured=bool, allowed=bool,
        protected_count=int),
    ("machine-ops", "dd_password_ok"): dict(
        _MACHINE_COMMON, valid=bool, length=int, classes=int,
        uuid_like=bool, has_forbidden=bool, has_control=bool,
        disable_password_login_effective=bool, keep_password_login=bool,
        password_login_reason=str),
    ("machine-ops", "validate_public_key"): dict(
        _MACHINE_COMMON, valid=bool, key_type=(str, _N),
        normalized_key=(str, _N), comment_present=bool,
        decoded_len=(int, _N)),
    ("machine-ops", "sftp_arch"): dict(
        _MACHINE_COMMON, arch=(str, _N), file_name=(str, _N),
        size=(int, _N), sha256=(str, _N)),
    ("machine-ops", "sftp_rule_allows_port"): dict(
        _MACHINE_COMMON, allows=bool, port=int, protocol=str,
        port_range_covers=bool),
    ("machine-ops", "tftp_allowlist"): dict(
        _MACHINE_COMMON, allowed=bool, matched_index=(int, _N),
        valid_entries=int, invalid_entries=int),
    ("machine-ops", "tftp_expired"): dict(
        _MACHINE_COMMON, expired=bool, enabled=bool,
        remaining_seconds=(int, _N), auto_off_valid=(bool, _N)),
    ("machine-ops", "console_rsa_key_ok"): dict(
        _MACHINE_COMMON, valid=bool, key_type=(str, _N),
        blob_present=bool, strict_valid=bool,
        normalized_key=(str, _N)),
    ("machine-ops", "cert_domain_ok"): dict(
        _MACHINE_COMMON, valid=bool, domain=(str, _N), length=int),
    ("machine-ops", "cert_status"): dict(
        _MACHINE_COMMON, acmeEnabled=bool, domain=(str, _N),
        issuer=(str, _N), notBefore=(str, _N), notAfter=(str, _N),
        remainingHours=(int, _N), status=str, source=(str, _N)),
}
# decision/reason enums per machine-ops op (crate README contract)
_MACHINE_ENUMS = {
    "pin_check": ({"accept", "reject"},
                  {"require_pinned_missing", "missing_fingerprint",
                   "expected_match", "expected_mismatch", "no_store",
                   "first_pin", "pinned_match", "pinned_changed"}),
    "drop_pin": ({"drop", "noop"}, {"dropped", "not_found"}),
    "require_pinned_env": ({"require", "allow_tofu"},
                           {"env_on", "env_off"}),
    "ssh_ports_to_try": ({"order"},
                         {"recorded_first", "default_order",
                          "invalid_recorded_skipped"}),
    "protected_dd_target": ({"allow", "deny"},
                            {"not_configured_fail_closed", "protected",
                             "explicit_none", "not_protected"}),
    "dd_password_ok": ({"accept", "reject"},
                       {"ok", "empty", "forbidden_char", "control_char"}),
    "validate_public_key": ({"accept", "reject"},
                            {"ok", "empty", "bad_format", "bad_base64",
                             "non_canonical_base64", "blob_too_long",
                             "wire_format", "type_mismatch",
                             "ed25519_invalid", "rsa_invalid",
                             "ecdsa_invalid", "sk_ed25519_invalid",
                             "sk_ecdsa_invalid"}),
    "sftp_arch": ({"select", "none"},
                  {"exact_arch", "shape_a1", "shape_x86", "unknown",
                   "empty"}),
    "sftp_rule_allows_port": ({"allow", "deny"},
                              {"ok", "protocol", "source", "port_range"}),
    "tftp_allowlist": ({"allow", "deny"},
                       {"matched", "empty_allowlist", "no_match",
                        "invalid_client_ip"}),
    "tftp_expired": ({"disabled", "active", "expired"},
                     {"disabled", "missing_or_invalid_expiry", "expired",
                      "not_yet_expired"}),
    "console_rsa_key_ok": ({"accept", "reject"},
                           {"ok", "empty", "not_rsa"}),
    "cert_domain_ok": ({"accept", "reject"},
                       {"ok", "empty", "too_long", "bad_format"}),
    "cert_status": ({"none", "valid", "expiring", "expired"},
                    {"no_cert", "parse_failed", "valid", "expiring",
                     "expired"}),
}
_REGION_PLAN_KEYS = {"availability_domain", "subnet_id", "image_aarch64",
                     "image_x86_64", "ol_aarch64", "ol_x86_64"}


def _machine_code_ok(value):
    # issues/warnings entries: stable machine codes, optional :suffix
    if not isinstance(value, str) or not 0 < len(value) <= 160:
        return False
    head, sep, tail = value.partition(":")
    if not _ascii_ident_ok(head, 64):
        return False
    return not sep or (bool(tail) and all(
        0x21 <= ord(c) <= 0x7E for c in tail))


def _str_list_ok(value, max_len=512, item_max=8192):
    return (isinstance(value, list) and len(value) <= max_len and all(
        isinstance(v, str) and len(v) <= item_max and "\x00" not in v
        for v in value))


def _validate_batch345(module, op, result):
    spec = _BATCH345_SPEC.get((module, op))
    if spec is None or _has_side_effect_markers(result):
        return False
    if set(result) != set(spec) or result.get("ok") is not True:
        return False
    if not _is_plain_data(result):
        return False
    for key, types in spec.items():
        value = result[key]
        if isinstance(value, bool) and types is not bool and not (
                isinstance(types, tuple) and bool in types):
            return False
        if not isinstance(value, types):
            return False
        if isinstance(value, str) and (len(value) > 8192
                                       or "\x00" in value):
            return False
        if isinstance(value, list) and len(value) > 512:
            return False
        if isinstance(value, float) and (
                value != value or abs(value) == float("inf")):
            return False
    r = result
    if module == "state-file":
        if not (_str_list_ok(r["issues"], 128, 160)
                and _str_list_ok(r["warnings"], 128, 160)
                and all(_machine_code_ok(v)
                        for v in r["issues"] + r["warnings"])):
            return False
        if r["valid"] is not (not r["issues"]):
            return False
        if op == "atomic_write_plan":
            return (0 <= r["file_mode"] <= 0o777
                    and r["dir_mode"] == 0o700
                    and r["temp_prefix"] in (
                        ".mbot-", ".cf-config-", ".task-", ".bark-",
                        ".paid-", ".monitor-", ".mbot-config-")
                    and r["replace"] and r["chmod_after_replace"]
                    and r["temp_name_random"])
        if op == "secure_path_ok":
            return r["trusted"] is (r["matched_dir"] is not None)
        if op == "file_mode_plan":
            return (r["kind"] in ("file", "dir")
                    and r["action"] in ("none", "chmod", "create")
                    and 0 <= r["expected_mode"] <= 0o777
                    and (r["current_mode"] is None
                         or 0 <= r["current_mode"] <= 0o777)
                    and (r["target_mode"] is None
                         or 0 <= r["target_mode"] <= 0o777))
        if op == "stale_temp_plan":
            return (_str_list_ok(r["remove"], 512, 1024)
                    and all("/" not in n and n not in ("", ".", "..")
                            and not any(ord(c) < 0x20 or ord(c) == 0x7F
                                        for c in n)
                            for n in r["remove"])
                    and len(set(r["remove"])) == len(r["remove"])
                    and r["removed_count"] == len(r["remove"])
                    and r["keep_count"] + r["removed_count"]
                    == r["total_count"] and r["total_count"] >= 0)
        if op in ("credential_record_validate", "preset_validate"):
            port = r["normalized_ssh_port"]
            if port is not None and not 1 <= port <= 65535:
                return False
            if op == "credential_record_validate":
                return r["password_state"] in (
                    "absent", "encrypted", "plaintext")
            return (r["field_count"] >= 0
                    and (r["normalized_count"] is None
                         or 1 <= r["normalized_count"] <= 10)
                    and r["normalized_public_ip_mode"] in (
                        "ephemeral", "reserved_existing", "reserved_new",
                        None))
        if op == "pending_credential_validate":
            return r["ttl_seconds"] >= 0
        if op == "task_record_validate":
            return (r["normalized_status"] in (
                        "pending", "running", "done", "failed",
                        "cancelled", None)
                    and r["normalized_origin"] in ("bot", "web", None)
                    and r["log_count"] >= 0
                    and _str_list_ok(r["summary_fields"], 32, 64)
                    and r["is_running"] is (
                        r["normalized_status"] in ("pending", "running"))
                    and r["is_terminal"] is (
                        r["normalized_status"] in (
                            "done", "failed", "cancelled")))
        if op == "auth_record_validate":
            return (_str_list_ok(r["required_fields"], 32, 64)
                    and _str_list_ok(r["missing_fields"], 32, 64))
        if op == "region_plan_validate":
            return all(
                _str_list_ok(r[k], 16, 64)
                and set(r[k]) <= _REGION_PLAN_KEYS
                for k in ("present_keys", "merged_keys", "added_keys",
                          "kept_existing_keys", "missing_keys"))
        if op == "config_value_validate":
            return (r["mode"] in ("clean", "single_line")
                    and r["original_length"] >= 0
                    and r["cleaned_length"] >= 0
                    and r["is_empty_after_clean"]
                    is (r["cleaned_length"] == 0))
        return True
    if module == "oci-readonly":
        if r["op"] != op or r["valid"] is not (r["error"] == ""):
            return False
        if r["error"] and not _ascii_ident_ok(r["error"], 64):
            return False
        if op == "parse_response":
            return (r["category"] in (
                        "ok", "capacity", "rate_limit", "quota",
                        "not_found", "auth", "error")
                    and r["item_count"] >= -1
                    and (not r["error_code"] or all(
                        c.isascii() and (c.isalnum() or c in "_.-")
                        for c in r["error_code"])))
        if op == "pagination_decision":
            return (r["action"] in ("continue", "stop")
                    and r["reason"] in (
                        "no_next_page", "token_loop",
                        "max_pages_reached", "has_next_page",
                        "invalid_input"))
        return True
    # machine-ops
    decisions, reasons = _MACHINE_ENUMS[op]
    if r["decision"] not in decisions or r["reason_code"] not in reasons:
        return False
    if op == "pin_check":
        return (r["accepted"] is (r["decision"] == "accept")
                and r["pin_action"] in ("pin", "keep", "none"))
    if op == "drop_pin":
        entries = r["remaining_entries"]
        return (r["dropped"] is (r["decision"] == "drop")
                and r["remaining_count"] == len(entries)
                and all(isinstance(e, dict)
                        and set(e) <= {"host", "port", "fingerprint"}
                        for e in entries))
    if op == "require_pinned_env":
        return (r["require_pinned"] is (r["decision"] == "require")
                and (not r["blocked"] or r["require_pinned"]))
    if op == "ssh_ports_to_try":
        ports = r["ports"]
        return (1 <= len(ports) <= 3
                and all(type(v) is int and 1 <= v <= 65535 for v in ports)
                and len(set(ports)) == len(ports)
                and 1 <= r["default_port"] <= 65535
                and (r["recorded_port"] is None
                     or 1 <= r["recorded_port"] <= 65535))
    if op == "protected_dd_target":
        return (r["allowed"] is (r["decision"] == "allow")
                and r["protected_count"] >= 0
                and (not r["protected"] or not r["allowed"]))
    if op == "dd_password_ok":
        return (r["valid"] is (r["decision"] == "accept")
                and r["length"] >= 0 and 0 <= r["classes"] <= 4
                and r["keep_password_login"]
                is not r["disable_password_login_effective"]
                and r["password_login_reason"] in (
                    "disabled_by_option", "no_user_key_keep",
                    "user_key_present_disable"))
    if op in ("validate_public_key", "console_rsa_key_ok",
              "cert_domain_ok"):
        if r["valid"] is not (r["decision"] == "accept"):
            return False
        if op == "cert_domain_ok":
            return r["length"] >= 0
        return ((r["normalized_key"] is not None) is r["valid"]
                and (r["normalized_key"] is None or not any(
                    ord(c) < 0x20 or ord(c) == 0x7F
                    for c in r["normalized_key"])))
    if op == "sftp_arch":
        if r["arch"] is None:
            return (r["decision"] == "none" and r["file_name"] is None
                    and r["size"] is None and r["sha256"] is None)
        return (r["arch"] in ("amd64", "arm64")
                and r["decision"] == "select" and r["size"] > 0
                and len(r["sha256"]) == 64 and all(
                    c in "0123456789abcdef" for c in r["sha256"]))
    if op == "sftp_rule_allows_port":
        return (r["allows"] is (r["decision"] == "allow")
                and 1 <= r["port"] <= 65535)
    if op == "tftp_allowlist":
        return (r["allowed"] is (r["decision"] == "allow")
                and r["allowed"] is (r["matched_index"] is not None)
                and r["valid_entries"] >= 0
                and r["invalid_entries"] >= 0)
    if op == "tftp_expired":
        if r["expired"] is not (r["decision"] == "expired"):
            return False
        if r["decision"] == "active":
            return (r["remaining_seconds"] is not None
                    and r["remaining_seconds"] >= 0)
        return True
    if op == "cert_status":
        return (r["status"] == r["decision"]
                and r["source"] in ("acme.sh", "certbot", "lego",
                                    "nginx", None)
                and (r["status"] != "none"
                     or r["remainingHours"] is None)
                and (r["status"] != "expired"
                     or r["remainingHours"] < 0)
                and (r["status"] != "expiring"
                     or 0 <= r["remainingHours"] < 168)
                and (r["status"] != "valid"
                     or r["remainingHours"] >= 168))
    return True


def _validate(module, op, result):
    if module in _BATCH345_KEYS:
        return _validate_batch345(module, op, result)
    spec = _RESULT_SPEC.get((module, op))
    if spec is None or _has_side_effect_markers(result):
        return False
    if set(result) != set(spec) or result.get("ok") is not True:
        return False
    for key, types in spec.items():
        value = result[key]
        # bool 是 int 子类，int 字段不接受 bool
        if types is int or (isinstance(types, tuple) and int in types):
            if isinstance(value, bool):
                return False
        if not isinstance(value, types):
            return False
    if (module, op) == ("batch114", "normalize_lang") \
            and result["lang"] not in ("zh", "en", None):
        return False
    return _semantic_ok(module, op, result)


def _semantic_ok(module, op, result):
    """P1-4: value-domain checks, not just types. A type-correct but
    semantically impossible result (empty lang tag, negative/absurd chat
    id, control chars in cleaned value, inconsistent flags) is rejected
    and Python decides."""
    if (module, op) == ("batch112", "parse_chat_value"):
        v = result["value"]
        if isinstance(v, int):
            return -(2 ** 63) <= v < 2 ** 63 and v != 0
        return 0 < len(v) <= 128 and v == v.strip() and not any(
            ord(c) < 0x20 for c in v)
    if (module, op) in (("batch112", "clean_config_value"),
                        ("batch112", "unquote_env_value")):
        # P1-4 on前收紧: a cleaned/unquoted config value is single-line;
        # CR/LF would be config-line injection when written back.
        v = result["value"]
        return (len(v) <= 1024 * 1024 and "\x00" not in v
                and "\r" not in v and "\n" not in v)
    if (module, op) == ("batch114", "normalize_lang"):
        # normalized flag must agree with lang presence
        return result["normalized"] is (result["lang"] is not None)
    if (module, op) == ("batch114", "translate_text"):
        if result["lang"] not in ("zh", "en"):
            return False
        if result["source"] not in ("zh", "en", "missing_key", "missing_zh"):
            return False
        return "\x00" not in result["text"]
    if (module, op) == ("instance-state", "decide"):
        return (result["kind"] in ("allow", "noop", "deny")
                and result["next"] in ("stopped", "starting", "running",
                                       "stopping", "terminated", "failed",
                                       "unknown")
                and _reason_ok(result["reason"]))
    if (module, op) == ("quota-guard", "decide"):
        head = result["headroom"]
        # P1-4 bounds: permille is used*1000/limit (deny may exceed
        # 1000, cap at 1000x); headroom is limit-used in cores/MB/GB,
        # cap magnitude well above any real quota.
        if len(head) != 3 or any(type(v) is not int
                                 or not -10**12 <= v <= 10**12
                                 for v in head):
            return False
        if not 0 <= result["max_permille"] <= 10**6:
            return False
        if not _reason_ok(result["reason"]):
            return False
        if result["action"] == "allow":
            return result["max_permille"] < 750
        if result["action"] == "warn_allow":
            return result["max_permille"] >= 750
        return result["action"] == "deny"
    if (module, op) == ("scheduler-decision", "decide"):
        # P1-4 bounds: next_due is epoch seconds (cap year 9999),
        # overdue is a duration in seconds (cap ~34 years).
        return (result["action"] in ("run", "wait", "skip")
                and _reason_ok(result["reason"])
                and 0 <= result["overdue"] <= 2**40
                and 0 <= result["next_due"] <= 253402300799)
    if module == "tgroute":
        # P1-4 on前收紧: menu keys/callbacks are static identifiers
        # (ORACLE_MENU keys, "o:<key>"), numbers are menu indices,
        # callback_data is at most 64 bytes. Anything outside these
        # shapes is semantically impossible and Python decides.
        if op == "parse_callback":
            parts = result["parts"]
            return (len(parts) <= 32 and all(
                isinstance(v, str) and len(v) <= 64
                and not any(ord(c) < 0x20 or ord(c) == 0x7F
                            for c in v) for v in parts))
        if op == "callback_tail_index":
            v = result["index"]
            return v is None or 0 <= v <= 10**9
        if op == "menu_key":
            return result["key"] is None or _menu_key_ok(result["key"])
        if op == "menu_number":
            v = result["number"]
            return v is None or 1 <= v <= 9999
        if op == "menu_callback":
            v = result["callback"]
            return v is None or (v.startswith("o:")
                                 and _menu_key_ok(v[2:]))
        if op == "menu_page":
            items = result["items"]
            return len(items) <= 64 and all(
                isinstance(v, list) and len(v) == 2
                and type(v[0]) is int and 1 <= v[0] <= 9999
                and isinstance(v[1], str) and _menu_key_ok(v[1])
                for v in items)
        if op == "menu_page_count":
            return 1 <= result["count"] <= 1000
        if op == "route_callback" and result["handler"] is not None:
            h = result["handler"]
            return _ascii_ident_ok(h, 128, allow_dot=True)
    return True


def _ascii_ident_ok(value, max_len, allow_dot=False):
    # P1-4 ASCII strict: Unicode-aware lower/digit checks accept
    # e.g. "café" / "a²"; identifiers here are [a-z][a-z0-9_]*
    # only (handler names additionally allow "." separators).
    return (isinstance(value, str) and 0 < len(value) <= max_len
            and "a" <= value[0] <= "z"
            and all("a" <= c <= "z" or "0" <= c <= "9" or c == "_"
                    or (allow_dot and c == ".") for c in value))


def _reason_ok(reason):
    return _ascii_ident_ok(reason, 64)


def _menu_key_ok(key):
    return _ascii_ident_ok(key, 32)


# P1-5: pure-function contract, enforced not just documented. Payload must
# be a JSON object of plain data (no callables/objects), must not carry
# reserved envelope keys or side-effect markers; extract() output must be
# plain JSON data too. Any violation falls back to Python (on) / is counted
# and dropped (shadow), never executed.
_RESERVED_KEYS = {"schema_version", "version", "op", "ok", "result", "error"}


def _is_plain_data(obj, depth=0):
    if depth > 8:
        return False
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return True
    if isinstance(obj, list):
        return all(_is_plain_data(v, depth + 1) for v in obj)
    if isinstance(obj, dict):
        return all(isinstance(k, str) and _is_plain_data(v, depth + 1)
                   for k, v in obj.items())
    return False


def _payload_ok(payload):
    return (isinstance(payload, dict) and _is_plain_data(payload)
            and not (_RESERVED_KEYS & set(payload))
            and not _has_side_effect_markers(payload))


# P1-5 wiring registry (接线清单, machine-checkable): every op in _OPS
# must appear here with its Python call site and purity basis. Only
# wired=True ops may ever run Rust; registered-but-unwired ops (no call
# site yet) fail closed to Python in every mode, so shadow/on can never
# be enabled for an op whose python_fn purity has not been proven at a
# real call site. Full per-op proof: docs in REPORT / wiring table.
#   python_fn purity: the _py closures below only transform their
#   arguments (no I/O, no globals mutated, no logging); all side
#   effects (config write-back, message send, ...) happen in the
#   Python caller AFTER dispatch returns, exactly once per call in
#   off/shadow/on alike. Rust only returns a plain-data decision.
_WIRING = {
    ("batch112", "parse_config_bool"):
        {"wired": True, "site": "mbot_config._parse_bool",
         "pure": "str/bool -> bool membership test"},
    ("batch112", "parse_chat_value"):
        {"wired": True, "site": "mbot_config._parse_chat_id",
         "pure": "str -> int|str, int() parse only"},
    ("batch112", "clean_config_value"):
        {"wired": True, "site": "mbot_config._clean_value",
         "pure": "str -> stripped single-line str"},
    ("batch112", "unquote_env_value"):
        {"wired": False, "site": "mbot_config._unquote_env_value (direct, not via dispatch)",
         "pure": "unproven at a dispatch call site; fail-closed"},
    ("batch114", "normalize_lang"):
        {"wired": True, "site": "tgbot.i18n.normalize_lang",
         "pure": "str -> zh|en|None table lookup"},
    ("batch114", "translate_text"):
        {"wired": True, "site": "tgbot.i18n.t (_t_py)",
         "pure": "STRINGS dict lookup + str.format, no I/O"},
    ("instance-state", "decide"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("quota-guard", "decide"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("scheduler-decision", "decide"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("tgroute", "route_callback"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("tgroute", "parse_callback"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("tgroute", "callback_tail_index"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("tgroute", "callback_data_valid"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("tgroute", "menu_key"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("tgroute", "menu_number"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("tgroute", "menu_callback"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("tgroute", "menu_page_count"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
    ("tgroute", "menu_page"):
        {"wired": False, "site": "none yet",
         "pure": "decision core only; fail-closed until wired"},
}
# Batches 3/4/5 wiring (v3.62): 25/29 ops wired at proven pure
# Python call sites. Pattern per site: IO/clock/env/store reads stay
# in Python BEFORE dispatch; python_fn is a pure closure over plain
# data already read; extract() takes the decision field(s) the
# caller actually consumes; every side effect (write/chmod/unlink/
# store mutation/raise/message) happens in Python AFTER dispatch,
# exactly once in off/shadow/on. Inputs where Rust semantics are
# known to differ from Python (unicode digits/whitespace, exotic
# ISO forms, JSON-shaped error text, ...) are guarded at the site
# and stay on the Python path. Full table: RUST-BRIDGE-WIRING.md.
_WIRING.update({
    ("state-file", "atomic_write_plan"):
        {"wired": True, "site": "tgbot._secure_io.atomic_write_text",
         "pure": "path+mode -> (parent,temp_dir,mode) plan; mkstemp/"
                 "replace/chmod stay Python"},
    ("state-file", "secure_path_ok"):
        {"wired": True, "site": "tgbot.task_store._is_trusted_tasks_path",
         "pure": "realpath-resolved path+dirs -> trusted bool "
                 "(resolution stays Python)"},
    ("state-file", "file_mode_plan"):
        {"wired": True,
         "site": "tgbot._secure_io.audit_file_mode/ensure_dir_mode",
         "pure": "kind+current+expected mode -> action; chmod Python"},
    ("state-file", "stale_temp_plan"):
        {"wired": True, "site": "tgbot._secure_io.cleanup_stale_temp_files",
         "pure": "scanned entries+now -> remove list; unlink Python"},
    ("state-file", "credential_record_validate"):
        {"wired": True, "site": "tgbot.instance_credentials.get_ssh_port",
         "pure": "stored ssh_port -> normalized port|None; only the "
                 "port crosses, never password/IP/name"},
    ("state-file", "pending_credential_validate"):
        {"wired": True,
         "site": "tgbot.instance_credentials.get_pending_credential",
         "pure": "ref+updated_at+now -> expired bool; delete Python"},
    ("state-file", "task_record_validate"):
        {"wired": True, "site": "tgbot.task_store.request_cancel",
         "pure": "record shape flags/counts -> is_running; log/result/"
                 "grab_spec content never crosses"},
    ("state-file", "auth_record_validate"):
        {"wired": False, "site": "none: web/auth_store.py has no "
         "record-shape validation function (SQLite schema enforces); "
         "no pure call site to consume the decision",
         "pure": "unproven at a dispatch call site; fail-closed"},
    ("state-file", "preset_validate"):
        {"wired": True, "site": "tgbot.boot_form.form_from_preset",
         "pure": "preset (script/key content redacted to presence) "
                 "-> normalized_count consumed as form count"},
    ("state-file", "region_plan_validate"):
        {"wired": True, "site": "tgbot.config.save_region_plan",
         "pure": "plan+existing -> added_keys; merge/write Python"},
    ("state-file", "config_value_validate"):
        {"wired": True, "site": "mbot_config._require_single_line",
         "pure": "value -> has_newline; raise/strip stay Python"},
    ("oci-readonly", "build_request"):
        {"wired": False, "site": "none: Python never builds OCI HTTP "
         "requests (SDK/CLI does); no pure call site",
         "pure": "unproven at a dispatch call site; fail-closed"},
    ("oci-readonly", "signing_material"):
        {"wired": False, "site": "none: Python never signs OCI "
         "requests itself (SDK/CLI holds the key); wiring would "
         "invent a signing path",
         "pure": "unproven at a dispatch call site; fail-closed"},
    ("oci-readonly", "parse_response"):
        {"wired": True, "site": "oci.client.classify_error",
         "pure": "error text (non-JSON) -> category -> exception "
                 "class; status=0, headers empty"},
    ("oci-readonly", "pagination_decision"):
        {"wired": False, "site": "none: pagination is inside "
         "oci.pagination.list_call_get_all_results; Python sees no "
         "next-page token to decide on",
         "pure": "unproven at a dispatch call site; fail-closed"},
    ("machine-ops", "pin_check"):
        {"wired": True, "site": "oci.dd_init._pin_host_key",
         "pure": "presented/expected/pinned fp -> accept+pin_action; "
                 "store write/raise Python"},
    ("machine-ops", "drop_pin"):
        {"wired": True, "site": "oci.dd_init._drop_host_key",
         "pure": "store entries -> dropped bool; del stays Python"},
    ("machine-ops", "require_pinned_env"):
        {"wired": True, "site": "oci.dd_init._require_pinned_fingerprint",
         "pure": "env value (read by Python) -> require bool"},
    ("machine-ops", "ssh_ports_to_try"):
        {"wired": True, "site": "oci.dd_init.ssh_ports_to_try",
         "pure": "recorded port -> ordered port list"},
    ("machine-ops", "protected_dd_target"):
        {"wired": True, "site": "oci.dd_init.is_protected_dd_target",
         "pure": "public_ip+env+import set -> protected bool; "
                 "configured/fail-closed gate stays Python"},
    ("machine-ops", "dd_password_ok"):
        {"wired": True, "site": "oci.dd_init.validate_dd_password",
         "pure": "password via stdin pipe only (never argv/log/"
                 "result) -> valid+reason; raise stays Python"},
    ("machine-ops", "validate_public_key"):
        {"wired": True, "site": "oci.dd_init.validate_ssh_public_key",
         "pure": "key line -> normalized key|None; specific error "
                 "message re-derived by Python on reject"},
    ("machine-ops", "sftp_arch"):
        {"wired": True, "site": "oci.sftp_rescue.arch_file",
         "pure": "arch/shape -> arch; spec lookup stays Python"},
    ("machine-ops", "sftp_rule_allows_port"):
        {"wired": True, "site": "oci.sftp_rescue._rule_allows_port",
         "pure": "rule subset+port -> allows bool"},
    ("machine-ops", "tftp_allowlist"):
        {"wired": True, "site": "oci.tftp_server._is_in_allowlist",
         "pure": "client_ip+allowlist -> allowed bool"},
    ("machine-ops", "tftp_expired"):
        {"wired": True, "site": "oci.tftp_server.TFTPManager._is_expired",
         "pure": "enabled+expires_at+now -> expired bool"},
    ("machine-ops", "console_rsa_key_ok"):
        {"wired": True, "site": "oci.console.validate_rsa_public_key",
         "pure": "key text -> valid+key_type+normalized; raise Python"},
    ("machine-ops", "cert_domain_ok"):
        {"wired": True, "site": "web.routes.cert._is_valid_domain",
         "pure": "domain -> valid bool"},
    ("machine-ops", "cert_status"):
        {"wired": True, "site": "web.routes.cert.get_cert_status",
         "pure": "parsed cert fields+now -> status dict; file "
                 "search/parse stay Python"},
})


def dispatch(module, op, payload, python_fn, extract):
    """纯函数双跑入口。python_fn() 返回 Python 结果；extract(result) 取 Rust 值。"""
    current = mode()
    if current == "off" or module not in _modules() or op not in _OPS.get(module, ()):
        return python_fn()
    if not _WIRING.get((module, op), {}).get("wired"):
        # P1-5: no proven pure call site -> never run Rust for this op.
        _warn_rate_limited("unwired:%s:%s" % (module, op),
                           "rust op 未接线（纯判定未证明）%s/%s，回退 Python",
                           module, op)
        if current == "shadow":
            _count("invalid_result")
        return python_fn()
    if not _payload_ok(payload):
        _warn_rate_limited("payload:%s:%s" % (module, op),
                           "rust payload 违反纯函数契约 %s/%s，回退 Python",
                           module, op)
        if current == "shadow":
            _count("invalid_result")
        return python_fn()
    if current == "shadow":
        result_py = python_fn()
        # shadow 并发闸 + 全局限频（≥100ms 间隔），忙则跳过，绝不拖慢生产
        now = time.monotonic()
        with _shadow_rate_lock:
            if now - _shadow_last[0] < 0.1:
                _count("skipped_rate")
                return result_py
            _shadow_last[0] = now
        if not _shadow_sem.acquire(blocking=False):
            _count("skipped_busy")
            return result_py
        try:
            result = _run(module, op, payload, _TIMEOUT_SHADOW)
        finally:
            _shadow_sem.release()
        if result is None:
            _count("run_failed")
        elif not _validate(module, op, result):
            _count("invalid_result")
            _warn_rate_limited("invalid:%s:%s" % (module, op),
                               "rust shadow result 校验失败 %s/%s", module, op)
        else:
            try:
                rust_value = extract(result)
            except Exception:
                _count("extract_failed")
                _warn_rate_limited("extract:%s:%s" % (module, op),
                                   "rust shadow extract 失败 %s/%s", module, op)
                return result_py
            if not _is_plain_data(rust_value):
                _count("invalid_result")
                return result_py
            _count("compared")
            # type-strict compare: True != 1, 1 != "1" (bool is int subclass)
            if type(rust_value) is not type(result_py) or rust_value != result_py:
                _count("mismatch")
                _warn_rate_limited(
                    "diff:%s:%s" % (module, op),
                    "rust shadow 不一致 %s/%s py_hash=%s rust_hash=%s stats=%s",
                    module, op,
                    _hash(json.dumps(result_py, ensure_ascii=False, default=str).encode()),
                    _hash(json.dumps(rust_value, ensure_ascii=False, default=str).encode()),
                    shadow_stats())
        return result_py
    # on (P2-5 gate + breaker: never pile up behind a hung binary)
    if not _breaker_allows():
        _on_count("breaker_open")
        _on_count("fallback")
        return python_fn()
    if not _on_sem.acquire(blocking=False):
        _on_count("skipped_busy")
        _on_count("fallback")
        return python_fn()
    try:
        result = _run(module, op, payload, _TIMEOUT_ON)
    finally:
        _on_sem.release()
    if result is not None and _validate(module, op, result):
        try:
            value = extract(result)
        except Exception:
            _breaker_record(False)
            _on_count("fallback")
            return python_fn()
        if _is_plain_data(value):
            _breaker_record(True)
            _on_count("served")
            return value
    _breaker_record(False)
    _on_count("run_failed")
    _on_count("fallback")
    return python_fn()
