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
"""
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
    # Registered for shadow evidence only; every op is wired=False
    # until a proven pure Python call site exists (fail-closed).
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
        "keep_password_login", "password_login_reason", "key_type",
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


def _binary_path(module):
    name = _BINARIES.get(module)
    if not name:
        return None
    bin_dir = os.path.realpath(os.path.join(_INSTALL_ROOT, "rust-bin"))
    path = os.path.realpath(os.path.join(bin_dir, name))
    # 软链解析后仍须在 rust-bin 内
    if os.path.dirname(path) != bin_dir:
        _warn_rate_limited("path:" + module, "rust 二进制路径逃逸 rust-bin: %s", module)
        return None
    if not os.path.isfile(path) or not os.access(path, os.X_OK):
        return None
    if not _binary_trusted(module, bin_dir, path):
        return None
    return path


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


def _run(module, op, payload, timeout):
    """跑 Rust 二进制，返回 result dict 或 None（任何失败）。"""
    path = _binary_path(module)
    if path is None:
        return None
    body = json.dumps({"schema_version": 1, "op": op, "input": payload},
                      ensure_ascii=False).encode("utf-8")
    if len(body) > _STDIN_CAP:
        _warn_rate_limited("stdin:" + module, "rust stdin 超 1MiB，%s/%s 回退", module, op)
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
    # P2-2 envelope: schema_version AND op echo are both required;
    # schema_version must be strict int 1 (bool/float/str/missing
    # rejected, no version drift) and op must match the requested op
    # exactly (missing/mismatched rejected). Every bridge-registered
    # main emits both fields (batch112/114 + instance-state/quota-guard/
    # scheduler-decision/tgroute); unknown keys rejected.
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
    if not isinstance(doc, dict) or doc.get("ok") is not True \
            or not isinstance(doc.get("result"), dict) \
            or not set(doc) <= {"ok", "result", "schema_version", "op"}:
        _warn_rate_limited("env:%s:%s" % (module, op),
                           "rust 信封不符 %s/%s out_hash=%s", module, op, _hash(bytes(out)))
        return None
    return doc["result"]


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


def _validate(module, op, result):
    if module in _BATCH345_KEYS:
        if _has_side_effect_markers(result):
            return False
        if not set(result) <= _BATCH345_KEYS[module]:
            return False
        if result.get("ok") is not True or not _is_plain_data(result):
            return False
        for v in result.values():
            if isinstance(v, str) and (len(v) > 8192 or "\x00" in v):
                return False
            if isinstance(v, list) and len(v) > 512:
                return False
        if module == "state-file":
            return (type(result.get("valid")) is bool
                    and isinstance(result.get("issues"), list)
                    and isinstance(result.get("warnings"), list))
        if module == "oci-readonly":
            if result.get("op") != op or type(result.get("valid")) is not bool:
                return False
            if op == "parse_response" and result.get("category") not in (
                    "ok", "capacity", "rate_limit", "quota", "not_found",
                    "auth", "error"):
                return False
            if op == "pagination_decision" and result.get("action") not in (
                    "continue", "stop"):
                return False
            return True
        return (isinstance(result.get("decision"), str)
                and _ascii_ident_ok(result.get("reason_code"), 64))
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
# Batches 3/4/5: registered, unwired (no proven pure call site yet;
# differential-proven crates, Python still executes every action).
for _m in ("state-file", "oci-readonly", "machine-ops"):
    for _o in sorted(_OPS[_m]):
        _WIRING[(_m, _o)] = {"wired": False, "site": "none yet",
                             "pure": "decision core only; fail-closed until wired"}
del _m, _o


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
