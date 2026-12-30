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
    # batch D (web): batch42 web/security, batch46 web/config,
    # batch47 web/sftp. Installer copies each crate binary to
    # rust-bin/<crate-dir>, hence the -core suffix here.
    "batch42": "batch42-core",
    "batch45": "batch45-core",
    "batch46": "batch46-core",
    "batch47": "batch47-core",
    # batchA (115-119): 26/103 ops wired at proven pure call sites
    # (see _WIRING / RUST-BRIDGE-WIRING.md); the rest stay
    # wired=False (shape divergence, side-effect calls markers,
    # secrets that must not cross, or no pure call site).
    "batch115": "batch115-core",
    "batch116": "batch116-core",
    "batch117": "batch117-core",
    "batch118": "batch118-core",
    "batch119": "batch119-core",
    # batch B (tgbot, batches 101-110/114): only ops proven pure at a
    # real tgbot call site and zero-mismatch vs the real Python fn
    # (see _WIRING batch B + rust/batchb_shadow_differential.py).
    # batch100/103/105/106/111 have no wired op here: every op either
    # carries calls/logs side-effect markers, mirrors stale text, or
    # has no pure consumed call site; they stay unregistered
    # (fail-closed) until their Rust result shape / spec is refreshed.
    "batch101": "batch101-core",
    "batch102": "batch102-core",
    "batch104": "batch104-core",
    "batch107": "batch107-core",
    "batch108": "batch108-core",
    "batch109": "batch109-core",
    "batch110": "batch110-core",
}
# 每模块只放行已接线的纯函数 op
_OPS = {
    "batch112": {"parse_config_bool", "parse_chat_value",
                 "clean_config_value", "unquote_env_value"},
    "batch114": {"normalize_lang", "translate_text", "menu_label"},
    "batch101": {"validate_proxy", "fmt_key_line"},
    "batch102": {"free_profile_name", "has_section_ci", "valid_pem",
                 "is_default_target"},
    "batch104": {"parse_hog_pid", "parse_kill_output",
                 "build_kill_command", "build_drop_caches"},
    "batch107": {"count_running", "password_expired", "read_version"},
    "batch108": {"service_status", "is_git_repo"},
    "batch109": {"validate_subdomain", "build_fqdn"},
    "batch110": {"parse_cpu_model", "parse_ipv6_disabled",
                 "parse_global_ipv6", "markup_equal"},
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
    # batch D (web): every op of the three crates is registered so
    # the wiring registry is complete; ops without a proven pure
    # call site (csrf secret ops, OCID/secret config ops,
    # request_validate, *_constants) stay wired=False fail-closed.
    "batch42": {"ip_blocked", "blocked_url", "blocked_host",
                "resolve_validated", "sanitize_error_text", "client_ip",
                "csrf_token", "verify_csrf", "content_disposition",
                "audit_line"},
    # batch45 web/deps: every op registered; 15 wired, the rest
    # (client_cache_clear cache-mutation race, deps_constants no
    # call site) stay wired=False fail-closed.
    "batch45": {"current_user_decision", "recent_auth_decision",
                "actor_role_info", "require_privileged",
                "require_admin", "regions_cache_hit", "region_codes",
                "region_counts", "effective_region", "validate_region",
                "client_key", "client_cache_clear", "oci_status",
                "error_response", "sanitized_error_response",
                "oci_error_response", "deps_constants"},
    "batch46": {"env_defaults", "read_secret", "persist_secret",
                "resolve_compartment", "env_compartments",
                "env_compartments_fallback", "effective_default_profile",
                "build_profiles", "profile_config", "region_label",
                "profile_needs_suffix", "profile_display_name",
                "web_config_constants"},
    "batch47": {"is_within", "safe_path", "validate_real_path",
                "parent_join_path", "reject_symlink", "is_text_file",
                "entry_decision", "sftp_error_response", "entry_info",
                "sort_entries", "upload_id_valid", "total_chunks",
                "received_bytes", "upload_progress", "stale_decision",
                "upload_owner_decision", "init_upload_validate",
                "chunk_validate", "request_validate", "sftp_constants"},
    # batchA: every op registered; only wired=True may run Rust.
    "batch115": {"boot_form_constants", "deploy_config", "new_boot_form",
                 "user_boot_form", "amd_boot_form", "parse_boot_int",
                 "toggle_boot_row", "custom_boot_value",
                 "boot_script_upload", "boot_ssh_key_paste",
                 "shape_note", "arch_for_shape", "image_region",
                 "resolve_boot_image", "delay_summary", "spec_for_form",
                 "ad_region", "region_mismatch", "validate_boot_form",
                 "display_name_for_shape", "build_boot_preset",
                 "form_from_preset", "root_password_shape",
                 "normalize_boot_script", "password_cloud_config",
                 "build_boot_user_data", "boot_labels", "format_boot_form",
                 "boot_option_label", "custom_selected_label",
                 "boot_form_keyboard", "boot_preset_summary"},
    "batch116": {"cloudflare_constants", "validate_cf_id", "safe_cf_path",
                 "cf_api_path", "cloudflare_error",
                 "cloudflare_client_init", "cf_http_client", "cf_request",
                 "parse_cf_response", "list_cf_paged", "list_cf_zones",
                 "get_cf_zone", "list_cf_records", "create_cf_record",
                 "update_cf_record", "delete_cf_record", "set_cf_proxied",
                 "validate_cf_fields", "close_cf_client", "get_cf_client",
                 "public_addresses", "ssl_expiry"},
    "batch117": {"traffic_guard_constants", "read_bark_config",
                 "load_bark_settings", "traffic_log", "run_command",
                 "safe_iface", "detect_iface", "sshd_config_files",
                 "detect_ssh_port", "ip_geo_info", "bark_notify",
                 "ip_tx_bytes", "vnstat_month_row", "monthly_tx_gib",
                 "rx_tx_gib", "iptables_backend", "ensure_circuit_chain",
                 "ensure_circuit_chain6", "circuit_chain_last",
                 "circuit_chain_broken", "save_iptables_rules",
                 "bark_server_ips", "trip_circuit", "reset_circuit",
                 "rate_limited", "safe_rate_value", "apply_rate_limit",
                 "reset_rate_limit", "run_selfheal", "traffic_check",
                 "traffic_status", "traffic_main"},
    "batch118": {"clouds_init_exports", "cloud_base_provider",
                 "aws_provider", "azure_provider", "do_provider",
                 "gcp_provider", "solusvm_provider",
                 "virtfusion_provider", "cloud_provider_method"},
    "batch119": {"version_key", "gh_command", "gh_json",
                 "fetch_repo_file", "changelog_section",
                 "tidy_changelog", "release_notes", "auto_release_main"},
}
# batchA crates (115-119) emit {ok,result} with schema_version/op
# echo present only on some crates (116 full, 117/118/119 no op,
# 115 neither); result is always a dict. Envelope acceptance for
# these modules only: ok strictly True, result dict, no unknown
# keys, and schema_version/op when present must match. The binary
# is still manifest-verified and the result still passes exact
# per-op _validate_batcha key/type/semantic checks.
_BATCHA_MODULES = {"batch115", "batch116", "batch117", "batch118",
                   "batch119"}
# batch B crates (101/102/104/107/108/109/110) emit a bare
# {ok,result:dict} envelope (no schema/op echo); batch114 echoes
# fully and keeps the strict path. Same acceptance rule as batchA:
# ok strictly True, result dict, no unknown keys, echo when present
# must match; result still passes exact _validate_batchb checks.
_BATCHB_MODULES = {"batch101", "batch102", "batch104", "batch107",
                   "batch108", "batch109", "batch110"}
# Legacy batch crates (batch2..batch119 shadow pool) speak a bare
# envelope: stdin {schema_version,op,input} (same as the bridge),
# stdout {ok:true,result:<bare value>} with no schema/op echo and
# result not necessarily a dict. Only the modules below are
# normalised to {"ok":True,"value":<result>} in _envelope_result;
# the binary is still manifest-verified (SHA256SUMS) before exec,
# and the wrapped value still passes the exact per-op _RESULT_SPEC
# type + _semantic_ok checks, so a drifted/hostile result is
# rejected and Python decides. Any other module keeps the strict
# echo envelope.
_LEGACY_BATCH_MODULES = {"batch42", "batch45", "batch46", "batch47"}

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
    # batch D legacy batch crates: bare {ok,result} envelope, no
    # schema/op echo (see _LEGACY_BATCH_MODULES); normalised here,
    # value still exact-type + semantic validated downstream.
    if module in (_BATCHA_MODULES | _BATCHB_MODULES) \
            and daemon_req_id is None \
            and isinstance(doc, dict) and doc.get("ok") is True \
            and isinstance(doc.get("result"), dict) \
            and set(doc) <= {"ok", "result", "schema_version", "op"} \
            and ("schema_version" not in doc
                 or (type(doc["schema_version"]) is int
                     and doc["schema_version"] == 1)) \
            and doc.get("op", op) == op:
        return doc["result"]
    if module in _LEGACY_BATCH_MODULES and daemon_req_id is None \
            and isinstance(doc, dict) and doc.get("ok") is True \
            and (set(doc) == {"ok", "result"}
                 or (set(doc) == {"schema_version", "op", "ok", "result"}
                     and type(doc.get("schema_version")) is int
                     and doc["schema_version"] == 1
                     and doc.get("op") == op)):
        return {"ok": True, "value": doc["result"]}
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
    # batch D (web): legacy bare result wrapped as value; exact
    # value type per op (bool is not int, enforced in _validate).
    ("batch42", "ip_blocked"): {"ok": bool, "value": bool},
    ("batch42", "blocked_url"): {"ok": bool, "value": list},
    ("batch42", "blocked_host"): {"ok": bool, "value": list},
    ("batch42", "resolve_validated"): {"ok": bool, "value": list},
    ("batch42", "sanitize_error_text"): {"ok": bool, "value": str},
    ("batch42", "client_ip"): {"ok": bool, "value": str},
    ("batch42", "csrf_token"): {"ok": bool, "value": str},
    ("batch42", "verify_csrf"): {"ok": bool, "value": bool},
    ("batch42", "content_disposition"): {"ok": bool, "value": str},
    ("batch42", "audit_line"): {"ok": bool, "value": str},
    ("batch45", "current_user_decision"): {"ok": bool, "value": list},
    ("batch45", "recent_auth_decision"): {"ok": bool, "value": list},
    ("batch45", "actor_role_info"): {"ok": bool, "value": dict},
    ("batch45", "require_privileged"): {"ok": bool, "value": list},
    ("batch45", "require_admin"): {"ok": bool, "value": list},
    ("batch45", "regions_cache_hit"): {"ok": bool, "value": bool},
    ("batch45", "region_codes"): {"ok": bool, "value": list},
    ("batch45", "region_counts"): {"ok": bool, "value": dict},
    ("batch45", "effective_region"): {"ok": bool, "value": str},
    ("batch45", "validate_region"): {"ok": bool, "value": list},
    ("batch45", "client_key"): {"ok": bool, "value": list},
    ("batch45", "client_cache_clear"): {"ok": bool, "value": list},
    ("batch45", "oci_status"): {"ok": bool, "value": int},
    ("batch45", "error_response"): {"ok": bool, "value": dict},
    ("batch45", "sanitized_error_response"): {"ok": bool, "value": dict},
    ("batch45", "oci_error_response"): {"ok": bool, "value": dict},
    ("batch45", "deps_constants"): {"ok": bool, "value": dict},
    ("batch46", "env_defaults"): {"ok": bool, "value": dict},
    ("batch46", "read_secret"): {"ok": bool, "value": str},
    ("batch46", "persist_secret"): {"ok": bool, "value": list},
    ("batch46", "resolve_compartment"): {"ok": bool, "value": str},
    ("batch46", "env_compartments"): {"ok": bool,
                                      "value": (dict, type(None))},
    ("batch46", "env_compartments_fallback"): {"ok": bool, "value": dict},
    ("batch46", "effective_default_profile"): {"ok": bool, "value": str},
    ("batch46", "build_profiles"): {"ok": bool, "value": dict},
    ("batch46", "profile_config"): {"ok": bool, "value": list},
    ("batch46", "region_label"): {"ok": bool, "value": str},
    ("batch46", "profile_needs_suffix"): {"ok": bool, "value": bool},
    ("batch46", "profile_display_name"): {"ok": bool, "value": str},
    ("batch46", "web_config_constants"): {"ok": bool, "value": dict},
    ("batch47", "is_within"): {"ok": bool, "value": bool},
    ("batch47", "safe_path"): {"ok": bool, "value": list},
    ("batch47", "validate_real_path"): {"ok": bool, "value": list},
    ("batch47", "parent_join_path"): {"ok": bool, "value": list},
    ("batch47", "reject_symlink"): {"ok": bool, "value": list},
    ("batch47", "is_text_file"): {"ok": bool, "value": bool},
    ("batch47", "entry_decision"): {"ok": bool, "value": list},
    ("batch47", "sftp_error_response"): {"ok": bool, "value": list},
    ("batch47", "entry_info"): {"ok": bool, "value": dict},
    ("batch47", "sort_entries"): {"ok": bool, "value": list},
    ("batch47", "upload_id_valid"): {"ok": bool, "value": bool},
    ("batch47", "total_chunks"): {"ok": bool, "value": int},
    ("batch47", "received_bytes"): {"ok": bool, "value": list},
    ("batch47", "upload_progress"): {"ok": bool, "value": dict},
    ("batch47", "stale_decision"): {"ok": bool, "value": str},
    ("batch47", "upload_owner_decision"): {"ok": bool, "value": list},
    ("batch47", "init_upload_validate"): {"ok": bool, "value": list},
    ("batch47", "chunk_validate"): {"ok": bool, "value": list},
    ("batch47", "request_validate"): {"ok": bool, "value": list},
    ("batch47", "sftp_constants"): {"ok": bool, "value": dict},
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


# batchA (115-119) exact per-op result schemas for wired ops.
# Variant key sets differ by ok True/False (error decision ops);
# calls/logs markers are accepted only as empty lists at top
# level (non-empty = the core plans a side effect: reject, Python
# decides) and rejected anywhere nested. Types strict (bool is
# not int); semantic bounds in _validate_batcha.
_BATCHA_SPEC = {
    ("batch115", "parse_boot_int"): (
        {"ok": bool, "value": int, "error": (str, _N)},),
    ("batch115", "shape_note"): (
        {"ok": bool, "shape": (str, _N), "cpu": (str, _N),
         "note": str},),
    ("batch115", "arch_for_shape"): (
        {"ok": bool, "arch": str, "shape": (str, _N)},),
    ("batch115", "image_region"): (
        {"ok": bool, "region": (str, _N), "placeholder": bool},),
    ("batch115", "delay_summary"): (
        {"ok": bool, "delays": list, "text": str},),
    ("batch115", "spec_for_form"): (
        {"ok": bool, "ocpus": int, "mem": int, "shape": (str, _N),
         "e2": bool},),
    ("batch115", "ad_region"): ({"ok": bool, "region": (str, _N)},),
    ("batch115", "region_mismatch"): (
        {"ok": bool, "mismatch": bool, "error": (str, _N),
         "ad_region": (str, _N)},),
    ("batch115", "display_name_for_shape"): (
        {"ok": bool, "name": str},),
    ("batch115", "normalize_boot_script"): (
        {"ok": bool, "text": str, "cloud_config": bool,
         "shebang": bool},),
    ("batch116", "validate_cf_id"): (
        {"ok": bool, "value": str},
        {"ok": bool, "error_type": str, "message": str,
         "calls": list}),
    ("batch116", "safe_cf_path"): (
        {"ok": bool, "path": str},
        {"ok": bool, "error_type": str, "message": str,
         "calls": list}),
    ("batch116", "cf_api_path"): (
        {"ok": bool, "path": str},
        {"ok": bool, "error_type": str, "message": str,
         "calls": list}),
    ("batch116", "cloudflare_client_init"): (
        {"ok": bool, "auth_mode": str, "headers": list,
         "timeout": int, "http_client": _N, "lazy": bool,
         "calls": list},
        {"ok": bool, "error": dict, "auth_mode": _N,
         "headers": list, "timeout": int, "http_client": _N,
         "lazy": bool, "calls": list}),
    ("batch116", "parse_cf_response"): (
        {"ok": bool, "status": int, "result": (dict, list, str,
         int, float, bool, _N), "result_info": (dict, _N),
         "payload": dict, "calls": list},
        {"ok": bool, "status": int, "error": dict, "codes": list,
         "calls": list}),
    ("batch116", "validate_cf_fields"): (
        {"ok": bool, "fields": dict},
        {"ok": bool, "error_type": str, "message": str,
         "calls": list}),
    ("batch116", "public_addresses"): (
        {"ok": bool, "domain": str, "addresses": list,
         "calls": list},
        {"ok": bool, "error": dict, "calls": list}),
    ("batch117", "load_bark_settings"): (
        {"ok": bool, "server": str, "device_present": bool,
         "enc_present": bool, "group": str, "calls": list,
         "logs": list},),
    ("batch117", "safe_iface"): (
        {"ok": bool, "iface": (str, _N), "calls": list,
         "logs": list},),
    ("batch117", "sshd_config_files"): (
        {"ok": bool, "files": list, "port": (int, _N),
         "calls": list, "logs": list},),
    ("batch117", "rx_tx_gib"): (
        {"ok": bool, "rx_gib": (int, float),
         "tx_gib": (int, float), "calls": list, "logs": list},),
    ("batch117", "circuit_chain_last"): (
        {"ok": bool, "last": (str, _N), "is_drop": bool,
         "calls": list, "logs": list},),
    ("batch117", "safe_rate_value"): (
        {"ok": bool, "rate": str, "valid": bool, "calls": list,
         "logs": list},),
    ("batch119", "version_key"): (
        {"ok": bool, "version": str, "tag": str, "matched": bool,
         "key": (list, _N), "calls": list, "logs": list},),
    ("batch119", "changelog_section"): (
        {"ok": bool, "version": str, "target_version": str,
         "found": bool, "date": (str, _N), "body": str,
         "sections": int, "calls": list, "logs": list},),
    ("batch119", "tidy_changelog"): (
        {"ok": bool, "version": str, "text": str, "removed": int,
         "calls": list, "logs": list},),
}
_BATCHA_CF_PATH_PARTS = ("zones", "dns_records")


def _batcha_cf_id_ok(v):
    return (isinstance(v, str) and len(v) == 32
            and all(c in "0123456789abcdef" for c in v))


def _batcha_cf_path_ok(v):
    if not isinstance(v, str) or not v or v.startswith("/"):
        return False
    parts = v.split("/")
    if parts[0] != "zones" or len(parts) > 4:
        return False
    if len(parts) >= 2 and not _batcha_cf_id_ok(parts[1]):
        return False
    if len(parts) >= 3 and parts[2] != "dns_records":
        return False
    if len(parts) == 4 and not _batcha_cf_id_ok(parts[3]):
        return False
    return True


def _batcha_error_ok(v, kinds):
    return (isinstance(v, dict)
            and set(v) == {"message", "kind", "retry_after"}
            and isinstance(v["message"], str)
            and len(v["message"]) <= 1024
            and v["kind"] in kinds
            and (v["retry_after"] is None
                 or (isinstance(v["retry_after"], (int, float))
                     and not isinstance(v["retry_after"], bool))))


def _validate_batcha(module, op, result):
    variants = _BATCHA_SPEC.get((module, op))
    if variants is None or not isinstance(result, dict):
        return False
    if not _is_plain_data(result):
        return False
    # side-effect markers: top-level calls/logs only when empty,
    # nested markers anywhere reject.
    rest = {}
    for key, value in result.items():
        if key in ("calls", "logs"):
            if value != []:
                return False
        else:
            rest[key] = value
    if _has_side_effect_markers(rest):
        return False
    spec = None
    for variant in variants:
        if set(result) == set(variant):
            spec = variant
            break
    if spec is None or not isinstance(result.get("ok"), bool):
        return False
    for key, types in spec.items():
        value = result[key]
        if isinstance(value, bool) and types is not bool and not (
                isinstance(types, tuple) and bool in types):
            return False
        if not isinstance(value, types):
            return False
        if isinstance(value, str) and (len(value) > 262144
                                       or "\x00" in value):
            return False
        if isinstance(value, list) and len(value) > 512:
            return False
        if isinstance(value, float) and (
                value != value or abs(value) == float("inf")):
            return False
    r = result
    if module == "batch115":
        if op == "parse_boot_int":
            return (r["error"] is None) is r["ok"] and (
                not r["ok"] or abs(r["value"]) < 10 ** 18)
        if op == "shape_note":
            return (r["ok"] and r["cpu"] in ("arm", "amd", None)
                    and r["shape"] in ("VM.Standard.A1.Flex",
                                       "VM.Standard.E2.1.Micro",
                                       None))
        if op == "arch_for_shape":
            return r["ok"] and r["arch"] in ("aarch64", "x86_64")
        if op in ("image_region", "ad_region"):
            region = r["region"]
            return r["ok"] and (region is None or (
                region and region == region.lower()
                and all(c.isascii() and (c.isalnum() or c == "-")
                        for c in region)))
        if op == "delay_summary":
            delays = r["delays"]
            return (r["ok"] and len(delays) <= 10
                    and all(type(v) is int and 0 <= v <= 86400
                            for v in delays)
                    and delays == sorted(delays))
        if op == "spec_for_form":
            return (r["ok"] and 0 < r["ocpus"] <= 1024
                    and 0 < r["mem"] <= 8192
                    and (not r["e2"] or (r["ocpus"], r["mem"])
                         == (1, 1)))
        if op == "region_mismatch":
            return (r["ok"]
                    and (r["error"] is None) is not r["mismatch"])
        if op == "display_name_for_shape":
            name = r["name"]
            return (r["ok"] and len(name) == 14
                    and name[:4] in ("ARM_", "AMD_")
                    and name[8] == "-" and name[11] == "-"
                    and (name[4:8] + name[9:11]
                         + name[12:]).isdigit())
        if op == "normalize_boot_script":
            return r["ok"] and len(r["text"]) <= 70000
    if module == "batch116":
        if op == "validate_cf_id":
            return (_batcha_cf_id_ok(r["value"]) if r["ok"]
                    else r["error_type"] == "ValueError")
        if op in ("safe_cf_path", "cf_api_path"):
            return (_batcha_cf_path_ok(r["path"]) if r["ok"]
                    else r["error_type"] == "ValueError")
        if op == "cloudflare_client_init":
            if r["ok"]:
                return (r["auth_mode"] in ("bearer", "x-auth")
                        and r["lazy"] and r["timeout"] == 30
                        and _str_list_ok(r["headers"], 4, 64)
                        and set(r["headers"]) <= {
                            "Authorization", "X-Auth-Key",
                            "X-Auth-Email"})
            return _batcha_error_ok(r["error"], {"config"})
        if op == "parse_cf_response":
            if not 100 <= r["status"] <= 599:
                return False
            if r["ok"]:
                return isinstance(r["payload"], dict)
            return (_batcha_error_ok(
                        r["error"], {"rate_limit", "auth",
                                     "not_found", "api"})
                    and all(type(v) is int for v in r["codes"])
                    and len(r["codes"]) <= 64)
        if op == "validate_cf_fields":
            if not r["ok"]:
                return r["error_type"] == "ValueError"
            fields = r["fields"]
            return (set(fields) == {"type", "name", "content"}
                    and fields["type"] in (
                        "A", "AAAA", "CNAME", "TXT", "MX", "NS",
                        "SRV", "CAA")
                    and isinstance(fields["name"], str)
                    and isinstance(fields["content"], str))
        if op == "public_addresses":
            if not r["ok"]:
                return _batcha_error_ok(
                    r["error"], {"api", "network"})
            return (_str_list_ok(r["addresses"], 64, 64)
                    and bool(r["addresses"]))
    if module == "batch117":
        if op == "load_bark_settings":
            return (r["ok"] and bool(r["server"])
                    and not any(c.isspace() for c in r["server"])
                    and not r["server"].endswith("/"))
        if op == "safe_iface":
            return r["ok"] is (r["iface"] is not None) and (
                r["iface"] is None or (
                    0 < len(r["iface"]) <= 15
                    and all(c.isascii()
                            and (c.isalnum() or c in "_.-")
                            for c in r["iface"])))
        if op == "sshd_config_files":
            return (r["ok"] and _str_list_ok(r["files"], 64, 256)
                    and (r["port"] is None
                         or 1 <= r["port"] <= 65535))
        if op == "rx_tx_gib":
            return (r["ok"] and 0 <= r["rx_gib"] <= 10 ** 7
                    and 0 <= r["tx_gib"] <= 10 ** 7)
        if op == "circuit_chain_last":
            return (r["ok"]
                    and r["is_drop"] is bool(
                        r["last"]
                        and r["last"].endswith("-j DROP")))
        if op == "safe_rate_value":
            rate = r["rate"]
            return (r["ok"] and any(
                rate.endswith(unit)
                and rate[:-len(unit)].isdigit()
                and int(rate[:-len(unit)]) > 0
                for unit in ("kbit", "mbit", "gbit")))
    if module == "batch119":
        if r["version"] != "3.56":
            return False
        if op == "version_key":
            return (r["ok"]
                    and r["matched"] is (r["key"] is not None)
                    and (r["key"] is None or (
                        len(r["key"]) == 3
                        and all(type(v) is int
                                and 0 <= v < 10 ** 9
                                for v in r["key"]))))
        if op == "changelog_section":
            return (r["ok"] and r["sections"] >= 0
                    and r["found"] is (r["sections"] > 0)
                    and len(r["body"]) <= 262144)
        if op == "tidy_changelog":
            return (r["ok"] and r["removed"] >= 0
                    and len(r["text"]) <= 262144)
    return False


# Batch B (tgbot batches 101-110/114) exact result schemas:
# (required keys, {allowed key: types}). Unknown keys / side-effect
# markers / oversize strings or lists are rejected (Python decides).
# Only the consumed field is extracted at each call site; echo fields
# (command/timeout/unit/...) are type-checked but never consumed,
# so known spec drift in them (e.g. service_status unit mbot-web,
# parse_cpu_model command) cannot reach production behaviour.
_BATCHB_SPEC = {
    ("batch101", "validate_proxy"): (
        {"ok", "valid"},
        {"ok": bool, "valid": bool, "error": (str, _N), "url": str}),
    ("batch101", "fmt_key_line"): (
        {"ok", "text"},
        {"ok": bool, "text": str, "label": str, "key_type": str,
         "comment": str}),
    ("batch102", "free_profile_name"): (
        {"ok", "name"},
        {"ok": bool, "name": (str, _N), "base": str,
         "taken_count": int}),
    ("batch102", "has_section_ci"): (
        {"ok", "has"},
        {"ok": bool, "has": bool, "section": str, "path": str,
         "matched": (str, _N)}),
    ("batch102", "valid_pem"): (
        {"ok", "valid"}, {"ok": bool, "valid": bool}),
    ("batch102", "is_default_target"): (
        {"ok", "is_default"},
        {"ok": bool, "is_default": bool, "managed": str,
         "target": str}),
    ("batch104", "parse_hog_pid"): (
        {"ok", "pid"}, {"ok": bool, "pid": (int, _N)}),
    ("batch104", "parse_kill_output"): (
        {"ok", "killed"}, {"ok": bool, "killed": bool}),
    ("batch104", "build_kill_command"): (
        {"ok", "command"},
        {"ok": bool, "pid": (int, _N), "error": (str, _N),
         "command": str}),
    ("batch104", "build_drop_caches"): (
        {"ok", "command"},
        {"ok": bool, "command": str, "sudo": bool}),
    ("batch107", "count_running"): (
        {"ok", "running", "total"},
        {"ok": bool, "running": int, "total": int}),
    ("batch107", "password_expired"): (
        {"ok", "expired"},
        {"ok": bool, "path": str, "ttl": (int, float),
         "age": (int, float), "expired": bool}),
    ("batch107", "read_version"): (
        {"ok", "version"}, {"ok": bool, "version": str}),
    ("batch108", "service_status"): (
        {"ok", "state"},
        {"ok": bool, "service": str, "unit": str, "cmd": list,
         "timeout": int, "state": str, "error_kind": str,
         "error": str}),
    ("batch108", "is_git_repo"): (
        {"ok", "value"},
        {"ok": bool, "path": str, "cmd": list, "timeout": int,
         "value": bool}),
    ("batch109", "validate_subdomain"): (
        {"ok", "valid", "normalized"},
        {"ok": bool, "valid": bool, "value": (str, _N),
         "normalized": str, "error": (str, _N)}),
    ("batch109", "build_fqdn"): (
        {"ok", "fqdn"},
        {"ok": bool, "fqdn": str, "value": str, "sub": str,
         "zone": str}),
    ("batch110", "parse_cpu_model"): (
        {"ok", "model"},
        {"ok": bool, "model": (str, _N), "value": (str, _N),
         "command": str, "timeout": int}),
    ("batch110", "parse_ipv6_disabled"): (
        {"ok", "disabled"},
        {"ok": bool, "disabled": (bool, _N), "value": (bool, _N)}),
    ("batch110", "parse_global_ipv6"): (
        {"ok", "address"},
        {"ok": bool, "address": (str, _N), "value": (str, _N)}),
    ("batch110", "markup_equal"): (
        {"ok", "equal"},
        {"ok": bool, "equal": bool, "value": bool,
         "old": (list, _N), "new": (list, _N)}),
    ("batch114", "menu_label"): (
        {"ok", "text", "lang", "key", "formatted", "source"},
        {"ok": bool, "text": str, "lang": str, "key": str,
         "formatted": bool, "source": str}),
}


def _validate_batchb(module, op, result):
    entry = _BATCHB_SPEC.get((module, op))
    if entry is None or _has_side_effect_markers(result):
        return False
    required, spec = entry
    if not required <= set(result) <= set(spec) \
            or result.get("ok") is not True \
            or not _is_plain_data(result):
        return False
    for key, value in result.items():
        types = spec[key]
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
    # semantic bounds on the consumed field (P1-4 style)
    if op == "parse_hog_pid":
        return r["pid"] is None or 0 < r["pid"] <= 2 ** 31
    if op == "build_kill_command":
        return r["command"].startswith("kill ") \
            and r["command"].endswith("echo GONE") \
            and "\n" not in r["command"]
    if op == "build_drop_caches":
        return r["command"] in (
            "sync; echo 3 > /proc/sys/vm/drop_caches",
            "sync; sudo sh -c 'echo 3 > /proc/sys/vm/drop_caches'")
    if op == "count_running":
        return 0 <= r["running"] <= r["total"] <= 100000
    if op == "service_status":
        return r["state"] in ("active", "inactive", "failed",
                              "activating", "deactivating",
                              "reloading", "unknown")
    if op == "validate_subdomain":
        return not r["valid"] or (
            r["normalized"] == "@"
            or (0 < len(r["normalized"]) <= 253
                and r["normalized"] == r["normalized"].lower()))
    if op == "build_fqdn":
        return 0 < len(r["fqdn"]) <= 253 and "\n" not in r["fqdn"] \
            and " " not in r["fqdn"]
    if op == "parse_cpu_model":
        return r["model"] is None or 0 < len(r["model"]) <= 64
    if op == "parse_global_ipv6":
        return r["address"] is None or (
            ":" in r["address"] and len(r["address"]) <= 45
            and all(c in "0123456789abcdefABCDEF:."
                    for c in r["address"]))
    if op == "free_profile_name":
        return r["name"] is None or (
            0 < len(r["name"]) <= 128
            and all(c.isascii() and (c.isalnum() or c in "_.-")
                    for c in r["name"]))
    if op == "menu_label":
        return r["lang"] in ("zh", "en") \
            and r["source"] in ("zh", "en", "missing_key",
                                "missing_zh") \
            and r["key"].startswith("menu.")
    if op == "read_version":
        return 0 < len(r["version"]) <= 64 \
            and "\n" not in r["version"]
    return True


def _validate(module, op, result, payload=None):
    if (module, op) in _BATCHB_SPEC:
        return _validate_batchb(module, op, result)
    if module in _BATCHA_MODULES:
        return _validate_batcha(module, op, result)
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
    return _semantic_ok(module, op, result, payload)


def _semantic_ok(module, op, result, payload=None):
    """P1-4: value-domain checks, not just types. A type-correct but
    semantically impossible result (empty lang tag, negative/absurd chat
    id, control chars in cleaned value, inconsistent flags) is rejected
    and Python decides."""
    if module in globals().get("_BATCHC_MODULES", ()):
        return _batchc_semantic_ok(module, op, result["value"])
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
    if module in _LEGACY_BATCH_MODULES:
        return _web_semantic_ok(module, op, result["value"], payload)
    return True


def _plain_str_ok(v, max_len=1024 * 1024):
    return isinstance(v, str) and len(v) <= max_len and "\x00" not in v


def _decision_list_ok(v, ok_len, err_len):
    # [True, ...] / [False, ...] decision lists from batch crates
    if not isinstance(v, list) or not v or type(v[0]) is not bool:
        return False
    return len(v) == (ok_len if v[0] else err_len)


_ACTOR_ROLE_LABELS = {
    "super_admin": "超级管理员",
    "iam_admin": "IAM 低权限管理员",
    "readonly": "只读用户",
    "bot_api": "Bot API 用户",
}


def _strict_eq(a, b):
    """整值等值 + 精确类型 (bool != int, int != float), 递归。"""
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(
            _strict_eq(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return set(a) == set(b) and all(
            _strict_eq(a[k], b[k]) for k in a)
    return a == b


def _batch45_auth_bound(op, v, payload):
    """P1-1: auth/role 判定必须绑定实际输入 payload。

    只验 result 自报形状不够：伪造 [True, "super_admin"] 之类结果
    能越过未登录/reauth/readonly 门。这里按 payload 的
    username/fresh/role/label/actor/failed 逐项硬核对，放行与
    拒绝两个方向都须与真实输入一致；payload 缺失/形状不对一律
    不通过（dispatch 恒传 payload，校验失败回退 Python 判定）。
    """
    if not isinstance(payload, dict):
        return False
    if op == "current_user_decision":
        if set(payload) != {"username"}:
            return False
        username = payload["username"]
        if username is not None and not isinstance(username, str):
            return False
        if username:
            return _strict_eq(v, [True, username])
        return _strict_eq(v, [False, 401, "未登录，请先登录"])
    if op == "recent_auth_decision":
        if set(payload) != {"username", "fresh"}:
            return False
        username = payload["username"]
        fresh = payload["fresh"]
        if (username is not None and not isinstance(username, str)) \
                or type(fresh) is not bool:
            return False
        if not username:
            return _strict_eq(v, [False, 401, "未登录，请先登录"])
        if not fresh:
            return _strict_eq(v, [False, 403, {
                "code": "reauth_required",
                "detail": "敏感操作需要重新认证：请重新输入登录密码确认身份"}])
        return _strict_eq(v, [True, username])
    if op == "actor_role_info":
        if set(payload) != {"role", "actor", "failed"}:
            return False
        role = payload["role"]
        if type(payload["actor"]) is not bool \
                or type(payload["failed"]) is not bool:
            return False
        if payload["failed"]:
            return _strict_eq(v, {"role": "readonly", "label": "只读用户",
                                  "low_privilege": True, "known": False})
        if not isinstance(role, str) or not 0 < len(role) <= 64:
            return False
        return _strict_eq(v, {"role": role,
                              "label": _ACTOR_ROLE_LABELS.get(role, role),
                              "low_privilege": role != "super_admin",
                              "known": payload["actor"]})
    if op in ("require_privileged", "require_admin"):
        if set(payload) != {"info"} \
                or not isinstance(payload["info"], dict) \
                or set(payload["info"]) != {"role", "label"}:
            return False
        role = payload["info"]["role"]
        label = payload["info"]["label"]
        if not isinstance(role, str) or not isinstance(label, str):
            return False
        allowed = role not in ("readonly", "bot_api") \
            if op == "require_privileged" else role == "super_admin"
        if allowed:
            return _strict_eq(v, [True, {"role": role, "label": label}])
        if op == "require_privileged":
            detail = ("当前 Oracle 账号权限不足（角色：%s）："
                      "该操作需要管理员权限的 Oracle 账号，"
                      "请切换账号或请管理员授权" % label)
        else:
            detail = ("当前 Oracle 账号权限不足（角色：%s）："
                      "该敏感操作只有超级管理员账号可以执行，"
                      "请切换账号或请管理员授权" % label)
        return _strict_eq(v, [False, 403, detail])
    return True


def _web_semantic_ok(module, op, v, payload=None):
    """Batch D value-domain checks: shapes, enums, bounds, no NUL.

    A type-correct but impossible value (relative safe_path,
    percent out of range, unknown stale action, audit line without
    the AUDIT prefix) is rejected and Python decides."""
    if isinstance(v, str):
        if not _plain_str_ok(v):
            return False
    elif isinstance(v, (list, dict)):
        if _has_side_effect_markers(v) or not _is_plain_data(v):
            return False
        stack = [v]
        while stack:
            cur = stack.pop()
            if isinstance(cur, str) and not _plain_str_ok(cur):
                return False
            if isinstance(cur, list):
                if len(cur) > 100000:
                    return False
                stack.extend(cur)
            elif isinstance(cur, dict):
                if len(cur) > 100000:
                    return False
                stack.extend(cur.values())
    if (module, op) in (("batch42", "blocked_url"),
                        ("batch42", "blocked_host")):
        return (len(v) == 2 and type(v[0]) is bool
                and _plain_str_ok(v[1], 4096))
    if (module, op) == ("batch42", "resolve_validated"):
        if len(v) != 2 or type(v[0]) is not bool:
            return False
        if v[0]:
            return (isinstance(v[1], list) and 0 < len(v[1]) <= 1024
                    and all(_plain_str_ok(x, 128) for x in v[1]))
        return _plain_str_ok(v[1], 4096)
    if (module, op) == ("batch42", "client_ip"):
        return len(v) <= 128 and not any(c in v for c in " ,\t\r\n")
    if (module, op) == ("batch42", "content_disposition"):
        return v.startswith('attachment; filename="') and \
            "; filename*=UTF-8''" in v and "\r" not in v and "\n" not in v
    if (module, op) == ("batch42", "audit_line"):
        return v.startswith("AUDIT user=") and " action=" in v
    if module == "batch45":
        # web/deps decisions: exact shapes/enums/bounds; a forged
        # allow decision or out-of-enum status is rejected and
        # Python decides (auth/role guards are security triggers).
        if op in ("current_user_decision", "recent_auth_decision",
                  "actor_role_info", "require_privileged",
                  "require_admin"):
            # P1-1: 不只看 result 自报 role/username，必须与实际
            # payload 输入逐项一致才算通过（见 _batch45_auth_bound）。
            return _batch45_auth_bound(op, v, payload)
        # P2-1/P2-2/P2-3/P2-4 (老二复审): 其余 batch45 op 同样
        # 绑定实际 payload 整值核对, payload 缺失/形状不对回退
        # Python, 伪造 hit/区域/状态码/错误响应均不放行。
        if not isinstance(payload, dict):
            return False
        if op == "regions_cache_hit":
            if set(payload) != {"regions", "at", "now"} \
                    or not isinstance(payload["regions"], dict) \
                    or type(payload["at"]) not in (int, float) \
                    or type(payload["now"]) not in (int, float):
                return False
            expected = bool(payload["regions"]) and \
                payload["now"] - payload["at"] < 3600
            return type(v) is bool and v is expected
        if op == "region_codes":
            if set(payload) != {"data"} \
                    or not isinstance(payload["data"], list):
                return False
            expected = [item.get("region-name")
                        for item in payload["data"]
                        if isinstance(item, dict)
                        and item.get("region-name")]
            return _strict_eq(v, expected)
        if op == "region_counts":
            if set(payload) != {"regions"} \
                    or not isinstance(payload["regions"], dict) \
                    or not all(isinstance(c, list)
                               for c in payload["regions"].values()):
                return False
            return _strict_eq(v, {name: len(codes) for name, codes
                                  in payload["regions"].items()})
        if op == "effective_region":
            if set(payload) != {"region", "home"}:
                return False
            return _strict_eq(v, payload["region"] or payload["home"])
        if op == "validate_region":
            if set(payload) != {"name", "region", "subs"} \
                    or not isinstance(payload["subs"], list):
                return False
            if payload["region"] and payload["subs"] \
                    and payload["region"] not in payload["subs"]:
                return _strict_eq(v, [False, "账号 %s 未订阅该区域：%s"
                                      % (payload["name"],
                                         payload["region"])])
            return _strict_eq(v, [True, "ok"])
        if op == "client_key":
            if set(payload) != {"name", "region", "home"}:
                return False
            return _strict_eq(v, [payload["name"],
                                  payload["region"] or payload["home"]])
        if op in ("oci_status", "oci_error_response"):
            # 按 deps _py 的 isinstance 判定顺序 (dict 序) 以
            # MRO 名链绑定: 首个命中的已知类决定状态/分类。
            if set(payload) != {"kind", "chain"} \
                    or not isinstance(payload["chain"], list) \
                    or not all(isinstance(c, str)
                               for c in payload["chain"]):
                return False
            table = (("NotFoundError", 404, "not_found"),
                     ("AuthError", 502, "oci_auth_error"),
                     ("RateLimitError", 429, "oci_rate_limited"),
                     ("QuotaExceededError", 409, "quota_exceeded"),
                     ("OutOfCapacityError", 503, "out_of_capacity"),
                     ("OCIError", 502, "oci_error"))
            status, code = 502, "oci_error"
            for name, st, cd in table:
                if name in payload["chain"]:
                    status, code = st, cd
                    break
            if op == "oci_status":
                return type(v) is int and v == status
            return (isinstance(v, dict)
                    and set(v) == {"status", "content"}
                    and type(v["status"]) is int
                    and v["status"] == status
                    and isinstance(v["content"], dict)
                    and set(v["content"]) == {"ok", "error", "code"}
                    and v["content"]["ok"] is False
                    and _plain_str_ok(v["content"]["error"], 256)
                    and v["content"]["code"] == code)
        if op == "error_response":
            if set(payload) != {"message", "status", "extra",
                                "sanitized"} \
                    or type(payload["status"]) is not int \
                    or not isinstance(payload["sanitized"], str) \
                    or not (payload["extra"] is None
                            or isinstance(payload["extra"], dict)):
                return False
            content = {"ok": False, "error": payload["sanitized"]}
            if payload["extra"]:
                content.update(payload["extra"])
            return _strict_eq(v, {"status": payload["status"],
                                  "content": content})
        if op == "sanitized_error_response":
            if set(payload) != {"status", "fallback"} \
                    or type(payload["status"]) is not int \
                    or not (payload["fallback"] is None
                            or isinstance(payload["fallback"], str)):
                return False
            text = "操作失败" if payload["fallback"] is None \
                else payload["fallback"]
            return _strict_eq(v, {"status": payload["status"],
                                  "content": {
                                      "ok": False, "error": text,
                                      "code": "operation_failed"}})
        return True
    if module == "batch46":
        # profile/region display strings: short, single-line
        return len(v) <= 256 and "\r" not in v and "\n" not in v \
            if isinstance(v, str) else True
    if module == "batch47":
        if op in ("safe_path", "validate_real_path", "parent_join_path"):
            if not isinstance(v, list) or not v or type(v[0]) is not bool:
                return False
            if v[0]:
                return (len(v) == 2 and _plain_str_ok(v[1], 8192)
                        and v[1].startswith("/"))
            if op == "safe_path":
                return len(v) == 2 and _plain_str_ok(v[1], 4096)
            # validate/parent error form is [False, 403, msg]
            return (len(v) == 3 and v[1] == 403
                    and _plain_str_ok(v[2], 4096))
        if op == "reject_symlink":
            return v == [True] or (len(v) == 2 and v[0] is False
                                   and (_plain_str_ok(v[1], 4096)
                                        or type(v[1]) is int))
        if op == "entry_decision":
            return v == [True] or (len(v) == 3 and v[0] is False
                                   and v[1] in (403, 404)
                                   and _plain_str_ok(v[2], 4096))
        if op == "sftp_error_response":
            return (len(v) == 2 and v[0] in (400, 403, 404, 502)
                    and _plain_str_ok(v[1], 8192))
        if op == "entry_info":
            return (set(v) == {"name", "size", "mtime", "mode",
                               "is_symlink", "is_dir", "broken",
                               "outside", "permissions"}
                    and _plain_str_ok(v["name"], 4096)
                    and type(v["size"]) is int and v["size"] >= 0
                    and type(v["mtime"]) is int and v["mtime"] >= 0
                    and type(v["mode"]) is int
                    and all(type(v[k]) is bool for k in
                            ("is_symlink", "is_dir", "broken", "outside"))
                    and _plain_str_ok(v["permissions"], 32))
        if op == "sort_entries":
            return all(isinstance(e, dict)
                       and set(e) == {"name", "is_dir"}
                       and _plain_str_ok(e["name"], 4096)
                       and type(e["is_dir"]) is bool for e in v)
        if op == "total_chunks":
            return 0 <= v <= 1000000
        if op == "received_bytes":
            return (len(v) == 2 and type(v[0]) is int and v[0] >= 0
                    and isinstance(v[1], list)
                    and all(type(x) is int and x >= 0 for x in v[1]))
        if op == "upload_progress":
            return (set(v) == {"uploadId", "filename", "receivedBytes",
                               "totalBytes", "percent", "chunksReceived",
                               "totalChunks", "status"}
                    and _plain_str_ok(v["uploadId"], 128)
                    and (v["filename"] is None
                         or _plain_str_ok(v["filename"], 4096))
                    and type(v["receivedBytes"]) is int
                    and v["receivedBytes"] >= 0
                    and type(v["totalBytes"]) is int
                    and v["totalBytes"] >= 0
                    and isinstance(v["percent"], (int, float))
                    and not isinstance(v["percent"], bool)
                    and 0 <= v["percent"] <= 100000
                    and type(v["chunksReceived"]) is int
                    and v["chunksReceived"] >= 0
                    and type(v["totalChunks"]) is int
                    and 0 <= v["totalChunks"] <= 1000000
                    and v["status"] in ("complete", "uploading"))
        if op == "stale_decision":
            return v in ("skip", "keep", "delete")
        if op == "upload_owner_decision":
            return v == [True] or (len(v) == 3 and v[0] is False
                                   and v[1] == 404
                                   and _plain_str_ok(v[2], 4096))
        if op == "init_upload_validate":
            if v and v[0] is True:
                return (len(v) == 2 and isinstance(v[1], dict)
                        and set(v[1]) == {"filename", "totalChunks",
                                          "chunkSize"}
                        and _plain_str_ok(v[1]["filename"], 4096)
                        and type(v[1]["totalChunks"]) is int
                        and 0 < v[1]["totalChunks"] <= 1000000
                        and v[1]["chunkSize"] == 1024 * 1024)
            return (len(v) == 3 and v[0] is False
                    and v[1] in (400, 413)
                    and _plain_str_ok(v[2], 4096))
        if op == "chunk_validate":
            return v == [True] or (len(v) == 3 and v[0] is False
                                   and v[1] == 400
                                   and _plain_str_ok(v[2], 4096))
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


# Batch D wiring (web): batch42 web/security 8/10, batch46
# web/config 4/13, batch47 web/sftp 18/20 = 30 ops wired at proven
# pure call sites. Same pattern: IO/DNS/clock/store reads in Python
# BEFORE dispatch; python_fn pure closure over plain data already
# read; extract() takes the consumed decision; side effects
# (raise/log/rmtree/write) in Python AFTER, exactly once in
# off/shadow/on. Secrets never cross: csrf_token/verify_csrf would
# need SESSION_SECRET + session token in the subprocess, and the
# batch46 secret/compartment ops would carry the session secret or
# compartment OCIDs, so they stay wired=False. *_constants and
# request_validate have no single pure call site. Full table:
# RUST-BRIDGE-WIRING.md (batch D section).
_WIRING.update({
    ("batch42", "ip_blocked"):
        {"wired": True, "site": "web.security._ip_is_blocked",
         "pure": "ip str+allow_loopback -> blocked bool; zone-id/"
                 "non-str guarded to Python"},
    ("batch42", "blocked_url"):
        {"wired": True, "site": "web.security.is_blocked_private_url",
         "pure": "url+DNS results resolved by Python -> (blocked,"
                 "reason); DNS/log stay Python; bad port/non-ASCII "
                 "guarded to Python"},
    ("batch42", "blocked_host"):
        {"wired": True, "site": "web.security.is_blocked_private_host",
         "pure": "host+DNS results resolved by Python -> (blocked,"
                 "reason); uppercase/non-ASCII guarded to Python"},
    ("batch42", "resolve_validated"):
        {"wired": True, "site": "web.security.resolve_validated_ips",
         "pure": "host+DNS results resolved by Python -> deduped "
                 "IPs or error text; raise stays Python"},
    ("batch42", "sanitize_error_text"):
        {"wired": True, "site": "web.security.sanitize_error_text",
         "pure": "text -> redacted text; chars where Python \\w "
                 "differs from Rust alphanumeric guarded to Python"},
    ("batch42", "client_ip"):
        {"wired": True, "site": "web.security.get_client_ip",
         "pure": "direct+XFF+trusted list read by Python -> client "
                 "IP; non-ASCII XFF guarded to Python"},
    ("batch42", "csrf_token"):
        {"wired": False, "site": "none: would send SESSION_SECRET "
         "+ session token to the Rust subprocess; master secret "
         "never crosses",
         "pure": "fail-closed by design"},
    ("batch42", "verify_csrf"):
        {"wired": False, "site": "none: would send SESSION_SECRET "
         "+ session token to the Rust subprocess; master secret "
         "never crosses",
         "pure": "fail-closed by design"},
    ("batch42", "content_disposition"):
        {"wired": True, "site": "web.security.content_disposition",
         "pure": "filename str/None -> RFC5987 header value"},
    ("batch42", "audit_line"):
        {"wired": True, "site": "web.security.audit_log",
         "pure": "action/user/detail -> AUDIT line; logger call "
                 "stays Python exactly once"},
    ("batch46", "env_defaults"):
        {"wired": False, "site": "none: env dict may carry secrets; "
         "no pure call site consumes it",
         "pure": "fail-closed"},
    ("batch46", "read_secret"):
        {"wired": False, "site": "none: reads the session secret; "
         "secret never crosses",
         "pure": "fail-closed by design"},
    ("batch46", "persist_secret"):
        {"wired": False, "site": "none: writes the session secret; "
         "secret never crosses",
         "pure": "fail-closed by design"},
    ("batch46", "resolve_compartment"):
        {"wired": False, "site": "none: compartment OCID would "
         "cross both ways",
         "pure": "fail-closed"},
    ("batch46", "env_compartments"):
        {"wired": False, "site": "none: env lines carry compartment "
         "OCIDs",
         "pure": "fail-closed"},
    ("batch46", "env_compartments_fallback"):
        {"wired": False, "site": "none: env dict carries compartment "
         "OCIDs",
         "pure": "fail-closed"},
    ("batch46", "effective_default_profile"):
        {"wired": True, "site": "web.config.effective_default_profile",
         "pure": "redacted profiles {name:{region}} -> default name; "
                 "compartment_id never crosses"},
    ("batch46", "build_profiles"):
        {"wired": False, "site": "none: result carries compartment "
         "OCIDs",
         "pure": "fail-closed"},
    ("batch46", "profile_config"):
        {"wired": False, "site": "none: result carries compartment "
         "OCID",
         "pure": "fail-closed"},
    ("batch46", "region_label"):
        {"wired": True, "site": "web.config.get_region_label",
         "pure": "region str -> display label; non-str guarded"},
    ("batch46", "profile_needs_suffix"):
        {"wired": True, "site": "web.config._needs_profile_suffix",
         "pure": "redacted profiles+name -> bool; unknown name "
                 "guarded to Python (raises there)"},
    ("batch46", "profile_display_name"):
        {"wired": True, "site": "web.config.profile_display_name",
         "pure": "redacted profiles+name+count -> display name; "
                 "unknown name/non-int count guarded to Python"},
    ("batch46", "web_config_constants"):
        {"wired": False, "site": "none: constants table, no call "
         "site consumes a decision",
         "pure": "fail-closed"},
    ("batch47", "is_within"):
        {"wired": True, "site": "web.sftp._is_within",
         "pure": "home+path -> bool; home='/' and '//' guarded to "
                 "Python (normpath quirk differs)"},
    ("batch47", "safe_path"):
        {"wired": True, "site": "web.sftp.resolve_safe_path",
         "pure": "home+requested -> [ok,path|error]; raise stays "
                 "Python; root/'//' guarded"},
    ("batch47", "validate_real_path"):
        {"wired": True, "site": "web.sftp._resolve_real_path",
         "pure": "home+real (normalize by Python) -> decision; "
                 "raise stays Python"},
    ("batch47", "parent_join_path"):
        {"wired": True, "site": "web.sftp._resolve_parent",
         "pure": "home+real_parent (normalize by Python)+safe -> "
                 "joined path decision; raise stays Python"},
    ("batch47", "reject_symlink"):
        {"wired": True, "site": "web.sftp._reject_target_symlink",
         "pure": "lstat mode/errno read by Python -> allow/symlink/"
                 "reraise; raise stays Python"},
    ("batch47", "is_text_file"):
        {"wired": True, "site": "web.sftp._is_text_file",
         "pure": "filename -> bool; non-ASCII extension guarded"},
    ("batch47", "entry_decision"):
        {"wired": True, "site": "web.sftp._get_entry",
         "pure": "exists/owned/username_given booleans -> decision; "
                 "session record never crosses"},
    ("batch47", "sftp_error_response"):
        {"wired": True, "site": "web.sftp._sftp_error",
         "pure": "exc kind/errno/action/sanitized text -> "
                 "[status,detail]; logging stays Python"},
    ("batch47", "entry_info"):
        {"wired": True, "site": "web.sftp._entry_info",
         "pure": "attr fields+stat/normalize outcomes read by "
                 "Python -> entry dict (outside renamed "
                 "outside_home, mode dropped)"},
    ("batch47", "sort_entries"):
        {"wired": True, "site": "web.sftp.api_sftp_list",
         "pure": "redacted {name,is_dir} list -> name order; "
                 "duplicate names guarded to Python"},
    ("batch47", "upload_id_valid"):
        {"wired": True, "site": "web.sftp._upload_dir",
         "pure": "upload_id str -> bool; raise stays Python"},
    ("batch47", "total_chunks"):
        {"wired": True, "site": "web.sftp._total_chunks",
         "pure": "int size -> chunk count; non-int guarded"},
    ("batch47", "received_bytes"):
        {"wired": True, "site": "web.sftp._received_bytes",
         "pure": "scanned part sizes/indexes -> [bytes,indexes]; "
                 "disk scan stays Python"},
    ("batch47", "upload_progress"):
        {"wired": True, "site": "web.sftp._upload_progress",
         "pure": "id+meta size/filename+scanned parts -> progress "
                 "dict; percent rounding boundary guarded"},
    ("batch47", "stale_decision"):
        {"wired": True, "site": "web.sftp._cleanup_stale_uploads",
         "pure": "name/created/mtime/now read by Python -> "
                 "skip/keep/delete; rmtree stays Python"},
    ("batch47", "upload_owner_decision"):
        {"wired": True, "site": "web.sftp._get_upload_or_404",
         "pure": "session equality redacted to match/other -> "
                 "decision; session id never crosses"},
    ("batch47", "init_upload_validate"):
        {"wired": True, "site": "web.sftp.api_sftp_upload_init",
         "pure": "filename+size -> validated basename/chunks or "
                 "[status,error]; mkdir/meta write stay Python"},
    ("batch47", "chunk_validate"):
        {"wired": True, "site": "web.sftp.api_sftp_upload_chunk",
         "pure": "total/index/data_len (read by Python) -> "
                 "decision; file write stays Python"},
    ("batch47", "request_validate"):
        {"wired": False, "site": "none: validation is scattered "
         "across route handlers, no single pure call site",
         "pure": "fail-closed"},
    ("batch47", "sftp_constants"):
        {"wired": False, "site": "none: constants table, no call "
         "site consumes a decision",
         "pure": "fail-closed"},
})

# Batch D2 wiring (web/deps): batch45 15/17 wired at proven pure
# call sites in web/deps.py. Session/reauth store reads, IAM actor
# resolution, config reads, clock reads and OCI calls stay Python
# BEFORE dispatch; raise/log/JSONResponse/client-cache mutation in
# Python AFTER, exactly once in off/shadow/on. Secrets never cross:
# session token, actor OCID (bool only), compartment OCID and raw
# exception text stay in Python. client_cache_clear would need a
# cache snapshot whose kept-list cannot be applied race-free to the
# live client cache, and deps_constants has no consuming call site;
# both stay wired=False. Full table: RUST-BRIDGE-WIRING.md.
_WIRING.update({
    ("batch45", "current_user_decision"):
        {"wired": True, "site": "web.deps.get_current_user",
         "pure": "username (session read by Python) -> allow/401 "
                 "decision; token never crosses, raise stays Python"},
    ("batch45", "recent_auth_decision"):
        {"wired": True, "site": "web.deps.require_recent_auth",
         "pure": "username+fresh bool (stores read by Python) -> "
                 "allow/401/403 decision; raise stays Python"},
    ("batch45", "actor_role_info"):
        {"wired": True, "site": "web.deps.get_profile_actor_role",
         "pure": "role+actor-known bool+failed bool (IAM resolve by "
                 "Python) -> role info; actor OCID never crosses, "
                 "log stays Python"},
    ("batch45", "require_privileged"):
        {"wired": True, "site": "web.deps.require_privileged_profile",
         "pure": "{role,label} -> allow/403 decision; raise stays "
                 "Python"},
    ("batch45", "require_admin"):
        {"wired": True, "site": "web.deps.require_admin_profile",
         "pure": "{role,label} -> allow/403 decision; raise stays "
                 "Python"},
    ("batch45", "regions_cache_hit"):
        {"wired": True, "site": "web.deps.get_profile_regions",
         "pure": "cached regions+at+now (clock by Python) -> hit "
                 "bool; OCI fetch/cache write stay Python"},
    ("batch45", "region_codes"):
        {"wired": True, "site": "web.deps.get_profile_regions",
         "pure": "redacted [{region-name}] (OCI call by Python, "
                 "tenancy/compartment never crosses) -> code list"},
    ("batch45", "region_counts"):
        {"wired": True, "site": "web.deps.get_region_counts",
         "pure": "{profile:[codes]} -> {profile:count}"},
    ("batch45", "effective_region"):
        {"wired": True, "site": "web.deps.effective_region",
         "pure": "region+home (config read by Python) -> effective "
                 "region str"},
    ("batch45", "validate_region"):
        {"wired": True, "site": "web.deps.get_oci_client",
         "pure": "name+region+subscribed list -> ok/error decision; "
                 "raise stays Python"},
    ("batch45", "client_key"):
        {"wired": True, "site": "web.deps.get_oci_client",
         "pure": "name+region+home -> [name,effective region]; "
                 "client cache mutation stays Python"},
    ("batch45", "client_cache_clear"):
        {"wired": False, "site": "none: kept-list from a snapshot "
         "cannot be applied race-free to the live OCIClient cache",
         "pure": "fail-closed"},
    ("batch45", "oci_status"):
        {"wired": True, "site": "web.deps.oci_status",
         "pure": "exc class name+MRO names (no exc text) -> HTTP "
                 "status enum"},
    ("batch45", "error_response"):
        {"wired": True, "site": "web.deps.error_response",
         "pure": "sanitized text (sanitize by Python, raw message "
                 "never crosses)+status+extra -> {status,content}; "
                 "JSONResponse stays Python"},
    ("batch45", "sanitized_error_response"):
        {"wired": True, "site": "web.deps.sanitized_error_response",
         "pure": "status+fallback -> {status,content}; exc text "
                 "never crosses, log stays Python"},
    ("batch45", "oci_error_response"):
        {"wired": True, "site": "web.deps.oci_error_response",
         "pure": "exc class name+MRO names -> classified "
                 "{status,content}; exc text never crosses, log "
                 "stays Python"},
    ("batch45", "deps_constants"):
        {"wired": False, "site": "none: constants table, no call "
         "site consumes a decision",
         "pure": "fail-closed"},
})

# ---- batch C (oci): batch21/22/24/27/30/31/32/34/35/37/38 ----
# Every op of the eleven oci crates is registered (registry complete);
# only ops wired at a proven pure Python call site in oci/ are
# wired=True (42). The rest stay wired=False fail-closed: no pure
# call site, a duplicate of an already-wired machine-ops/oci-readonly
# op, a hot-path transform, or a decision whose inputs Python cannot
# supply without inventing behaviour (see RUST-BRIDGE-WIRING.md).
# These crates now echo schema_version+op (patched main.rs); the
# legacy bare envelope path in _envelope_result also accepts that
# echoed form and still wraps result as {"ok":True,"value":...}.
_BINARIES.update({
    "batch21": "batch21-core", "batch22": "batch22-core",
    "batch24": "batch24-core", "batch27": "batch27-core",
    "batch30": "batch30-core", "batch31": "batch31-core",
    "batch32": "batch32-core", "batch34": "batch34-core",
    "batch35": "batch35-core", "batch37": "batch37-core",
    "batch38": "batch38-core",
})
_LEGACY_BATCH_MODULES |= {
    "batch21", "batch22", "batch24", "batch27", "batch30", "batch31",
    "batch32", "batch34", "batch35", "batch37", "batch38"}
_OPS.update({
    "batch21": {"parse_public_ip_ranges", "extract_segments",
                "cache_status", "load_decision", "is_valid_user_ocid",
                "short_ocid", "parse_protected_admin_list",
                "bootstrap_allowed", "is_protected_admin",
                "require_not_protected", "caller_may_manage",
                "filter_protected_users"},
    "batch22": {"ocid_region", "image_field", "arch_from_name",
                "select_region_image", "resolve_fallback"},
    "batch24": {"action_label", "role_allowed", "authorize",
                "billing_allowed"},
    "batch27": {"extract_data", "simplify_backup", "is_counted_backup",
                "default_backup_name", "list_backups", "backup_quota",
                "validate_backup_type", "wait_decision",
                "retry_decision"},
    "batch30": {"extract_list", "is_valid_email", "is_valid_domain",
                "simplify_sender", "simplify_domain", "simplify_dkim",
                "active_dkim", "dns_records", "smtp_host",
                "ensure_dkim_decision"},
    "batch31": {"parse_allowlist", "bound_profile", "profile_allowed",
                "resolve_profile", "extract_data",
                "validate_bucket_name", "simplify_bucket",
                "simplify_object", "namespace_decision",
                "upload_validate"},
    "batch32": {"simplify_boot_volume", "simplify_volumes",
                "simplify_attachments", "orphan_volumes", "total_gb",
                "validate_resize", "validate_vpus"},
    "batch34": {"slim_instances", "state_of", "validate_rename",
                "validate_resize", "batch_summary", "find_by_name",
                "launch_args", "action_args"},
    "batch35": {"parse_tftp_node", "volume_quota", "backups_by_source",
                "delete_safety", "delete_guard", "is_orphan_volume",
                "orphan_total_gb", "infer_arch", "efi_commands",
                "diskless_plan"},
    "batch37": {"simplify_vnics", "public_ip_of", "simplify_public_ips",
                "unbound_reserved", "simplify_private_ips",
                "primary_of", "instance_ipv6",
                "has_default_ipv6_route", "has_ipv6_egress",
                "pick_free_64", "ip_matches_prefix",
                "validate_ipv6_create", "attach_public_ips"},
    "batch38": {"validate_cli_args", "sanitize_error",
                "classified_message", "classify_error",
                "validate_proxy", "snake_to_kebab",
                "proxy_env_decision"},
})
_NT = type(None)
_ANY = (str, int, float, bool, list, dict, _NT)
_RESULT_SPEC.update({
    ("batch21", "parse_public_ip_ranges"): {"ok": bool, "value": (dict, _NT)},
    ("batch21", "extract_segments"): {"ok": bool, "value": list},
    ("batch21", "cache_status"): {"ok": bool, "value": list},
    ("batch21", "load_decision"): {"ok": bool, "value": list},
    ("batch21", "is_valid_user_ocid"): {"ok": bool, "value": bool},
    ("batch21", "short_ocid"): {"ok": bool, "value": str},
    ("batch21", "parse_protected_admin_list"): {"ok": bool, "value": list},
    ("batch21", "bootstrap_allowed"): {"ok": bool, "value": bool},
    ("batch21", "is_protected_admin"): {"ok": bool, "value": bool},
    ("batch21", "require_not_protected"): {"ok": bool, "value": list},
    ("batch21", "caller_may_manage"): {"ok": bool, "value": bool},
    ("batch21", "filter_protected_users"): {"ok": bool, "value": list},
    ("batch22", "ocid_region"): {"ok": bool, "value": (str, _NT)},
    ("batch22", "image_field"): {"ok": bool, "value": _ANY},
    ("batch22", "arch_from_name"): {"ok": bool, "value": (str, _NT)},
    ("batch22", "select_region_image"): {"ok": bool, "value": list},
    ("batch22", "resolve_fallback"): {"ok": bool, "value": list},
    ("batch24", "action_label"): {"ok": bool, "value": str},
    ("batch24", "role_allowed"): {"ok": bool, "value": bool},
    ("batch24", "authorize"): {"ok": bool, "value": list},
    ("batch24", "billing_allowed"): {"ok": bool, "value": list},
    ("batch27", "extract_data"): {"ok": bool, "value": _ANY},
    ("batch27", "simplify_backup"): {"ok": bool, "value": dict},
    ("batch27", "is_counted_backup"): {"ok": bool, "value": bool},
    ("batch27", "default_backup_name"): {"ok": bool, "value": str},
    ("batch27", "list_backups"): {"ok": bool, "value": list},
    ("batch27", "backup_quota"): {"ok": bool, "value": dict},
    ("batch27", "validate_backup_type"): {"ok": bool, "value": list},
    ("batch27", "wait_decision"): {"ok": bool, "value": list},
    ("batch27", "retry_decision"): {"ok": bool, "value": str},
    ("batch30", "extract_list"): {"ok": bool, "value": list},
    ("batch30", "is_valid_email"): {"ok": bool, "value": bool},
    ("batch30", "is_valid_domain"): {"ok": bool, "value": bool},
    ("batch30", "simplify_sender"): {"ok": bool, "value": dict},
    ("batch30", "simplify_domain"): {"ok": bool, "value": dict},
    ("batch30", "simplify_dkim"): {"ok": bool, "value": dict},
    ("batch30", "active_dkim"): {"ok": bool, "value": (dict, _NT)},
    ("batch30", "dns_records"): {"ok": bool, "value": list},
    ("batch30", "smtp_host"): {"ok": bool, "value": list},
    ("batch30", "ensure_dkim_decision"): {"ok": bool, "value": list},
    ("batch31", "parse_allowlist"): {"ok": bool, "value": (list, _NT)},
    ("batch31", "bound_profile"): {"ok": bool, "value": str},
    ("batch31", "profile_allowed"): {"ok": bool, "value": bool},
    ("batch31", "resolve_profile"): {"ok": bool, "value": list},
    ("batch31", "extract_data"): {"ok": bool, "value": _ANY},
    ("batch31", "validate_bucket_name"): {"ok": bool, "value": list},
    ("batch31", "simplify_bucket"): {"ok": bool, "value": dict},
    ("batch31", "simplify_object"): {"ok": bool, "value": dict},
    ("batch31", "namespace_decision"): {"ok": bool, "value": list},
    ("batch31", "upload_validate"): {"ok": bool, "value": list},
    ("batch32", "simplify_boot_volume"): {"ok": bool, "value": dict},
    ("batch32", "simplify_volumes"): {"ok": bool, "value": list},
    ("batch32", "simplify_attachments"): {"ok": bool, "value": list},
    ("batch32", "orphan_volumes"): {"ok": bool, "value": list},
    ("batch32", "total_gb"): {"ok": bool, "value": (int, float)},
    ("batch32", "validate_resize"): {"ok": bool, "value": list},
    ("batch32", "validate_vpus"): {"ok": bool, "value": list},
    ("batch34", "slim_instances"): {"ok": bool, "value": list},
    ("batch34", "state_of"): {"ok": bool, "value": (str, _NT)},
    ("batch34", "validate_rename"): {"ok": bool, "value": list},
    ("batch34", "validate_resize"): {"ok": bool, "value": list},
    ("batch34", "batch_summary"): {"ok": bool, "value": dict},
    ("batch34", "find_by_name"): {"ok": bool, "value": (dict, _NT)},
    ("batch34", "launch_args"): {"ok": bool, "value": list},
    ("batch34", "action_args"): {"ok": bool, "value": (list, _NT)},
    ("batch35", "parse_tftp_node"): {"ok": bool, "value": (str, _NT)},
    ("batch35", "volume_quota"): {"ok": bool, "value": dict},
    ("batch35", "backups_by_source"): {"ok": bool, "value": list},
    ("batch35", "delete_safety"): {"ok": bool, "value": dict},
    ("batch35", "delete_guard"): {"ok": bool, "value": list},
    ("batch35", "is_orphan_volume"): {"ok": bool, "value": bool},
    ("batch35", "orphan_total_gb"): {"ok": bool, "value": (int, float)},
    ("batch35", "infer_arch"): {"ok": bool, "value": (str, _NT)},
    ("batch35", "efi_commands"): {"ok": bool, "value": list},
    ("batch35", "diskless_plan"): {"ok": bool, "value": dict},
    ("batch37", "simplify_vnics"): {"ok": bool, "value": list},
    ("batch37", "public_ip_of"): {"ok": bool, "value": (str, _NT)},
    ("batch37", "simplify_public_ips"): {"ok": bool, "value": list},
    ("batch37", "unbound_reserved"): {"ok": bool, "value": list},
    ("batch37", "simplify_private_ips"): {"ok": bool, "value": list},
    ("batch37", "primary_of"): {"ok": bool, "value": list},
    ("batch37", "instance_ipv6"): {"ok": bool, "value": (str, _NT)},
    ("batch37", "has_default_ipv6_route"): {"ok": bool, "value": bool},
    ("batch37", "has_ipv6_egress"): {"ok": bool, "value": bool},
    ("batch37", "pick_free_64"): {"ok": bool, "value": (str, _NT)},
    ("batch37", "ip_matches_prefix"): {"ok": bool, "value": list},
    ("batch37", "validate_ipv6_create"): {"ok": bool, "value": list},
    ("batch37", "attach_public_ips"): {"ok": bool, "value": list},
    ("batch38", "validate_cli_args"): {"ok": bool, "value": list},
    ("batch38", "sanitize_error"): {"ok": bool, "value": str},
    ("batch38", "classified_message"): {"ok": bool, "value": str},
    ("batch38", "classify_error"): {"ok": bool, "value": str},
    ("batch38", "validate_proxy"): {"ok": bool, "value": list},
    ("batch38", "snake_to_kebab"): {"ok": bool, "value": _ANY},
    ("batch38", "proxy_env_decision"): {"ok": bool, "value": dict},
})

_BATCHC_MODULES = {"batch21", "batch22", "batch24", "batch27",
                   "batch30", "batch31", "batch32", "batch34",
                   "batch35", "batch37", "batch38"}
# [bool, str] decision pairs (write-guard triggers: Python raises /
# executes exactly once after dispatch, in every mode).
_BATCHC_PAIR_STR = {
    ("batch21", "require_not_protected"),
    ("batch22", "select_region_image"), ("batch22", "resolve_fallback"),
    ("batch24", "authorize"), ("batch27", "validate_backup_type"),
    ("batch30", "smtp_host"), ("batch31", "validate_bucket_name"),
    ("batch34", "validate_rename"), ("batch34", "validate_resize"),
    ("batch38", "validate_proxy")}


def _batchc_semantic_ok(module, op, v):
    """batch C value-domain checks beyond exact type (P1-4)."""
    if not _is_plain_data(v) or _has_side_effect_markers(v):
        return False
    if isinstance(v, str):
        if len(v) > 1024 * 1024 or "\x00" in v:
            return False
    if isinstance(v, list) and len(v) > 10000:
        return False
    if (module, op) in _BATCHC_PAIR_STR:
        return (len(v) == 2 and type(v[0]) is bool
                and isinstance(v[1], str) and len(v[1]) <= 8192
                and "\x00" not in v[1])
    if (module, op) in (("batch32", "validate_resize"),
                        ("batch32", "validate_vpus")):
        if len(v) != 2 or type(v[0]) is not bool:
            return False
        if v[0]:
            return type(v[1]) is int and 1 <= v[1] <= 10 ** 9 and (
                op != "validate_vpus" or v[1] in (10, 20, 30))
        return isinstance(v[1], str) and len(v[1]) <= 8192
    if (module, op) == ("batch31", "resolve_profile"):
        return (len(v) == 2
                and (v[0] is None or isinstance(v[0], str))
                and (v[1] is None or isinstance(v[1], str))
                and (v[0] is None) is not (v[1] is None)
                or v == ["", None])
    if (module, op) == ("batch37", "ip_matches_prefix"):
        return (len(v) == 2 and type(v[0]) is bool
                and (v[1] is None or isinstance(v[1], str)))
    if (module, op) == ("batch35", "delete_guard"):
        if len(v) != 2 or type(v[0]) is not bool:
            return False
        if v[0]:
            return (isinstance(v[1], dict)
                    and set(v[1]) == {"deleted", "was_backup_source"}
                    and v[1]["deleted"] is True
                    and type(v[1]["was_backup_source"]) is bool)
        return isinstance(v[1], str) and len(v[1]) <= 8192
    if (module, op) == ("batch35", "volume_quota"):
        return (set(v) == {"ok", "used_gb", "remaining_gb", "needed_gb"}
                and type(v["ok"]) is bool
                and all(type(v[k]) in (int, float)
                        and abs(v[k]) <= 10 ** 9
                        for k in ("used_gb", "remaining_gb", "needed_gb")))
    if (module, op) == ("batch35", "delete_safety"):
        return (set(v) == {"is_backup_source", "backups", "warning"}
                and type(v["is_backup_source"]) is bool
                and isinstance(v["backups"], list)
                and len(v["backups"]) <= 10000
                and isinstance(v["warning"], str)
                and v["is_backup_source"] is bool(v["backups"])
                and bool(v["warning"]) is bool(v["backups"]))
    if (module, op) == ("batch22", "arch_from_name"):
        return v in ("aarch64", "x86_64", None)
    if (module, op) == ("batch35", "infer_arch"):
        return v in ("amd", "arm", None)
    if (module, op) == ("batch21", "short_ocid"):
        return v.startswith("…") and len(v) <= 8
    if (module, op) == ("batch21", "extract_segments"):
        return all(isinstance(x, str) and ":" not in x
                   and len(x) <= 64 for x in v)
    if (module, op) == ("batch32", "total_gb"):
        return type(v) in (int, float) and 0 <= v <= 10 ** 9
    if (module, op) == ("batch31", "parse_allowlist"):
        return v is None or all(isinstance(x, str) and x
                                and len(x) <= 256 for x in v)
    if (module, op) == ("batch27", "validate_backup_type"):
        return True  # pair shape above; value checked by caller enum
    return True


def _batchc_wiring():
    wired = {
        ("batch21", "extract_segments"):
            "oci.public_ip_ranges._extract_segments",
        ("batch21", "is_valid_user_ocid"):
            "oci.protected_admins.is_valid_user_ocid",
        ("batch21", "short_ocid"): "oci.protected_admins.short_ocid",
        ("batch21", "is_protected_admin"):
            "oci.protected_admins.is_protected_admin",
        ("batch21", "require_not_protected"):
            "oci.protected_admins.require_not_protected_admin",
        ("batch22", "ocid_region"): "oci.images._ocid_region",
        ("batch22", "arch_from_name"):
            "oci.instance.image_arch_from_name",
        ("batch22", "select_region_image"):
            "oci.images.get_region_image (post-list selection)",
        ("batch22", "resolve_fallback"):
            "oci.images.resolve_region_image_id (fallback guard)",
        ("batch24", "authorize"):
            "oci.iam_authz.authorize_iam_action (IAM write guard)",
        ("batch27", "list_backups"):
            "oci.boot_backup.list_boot_volume_backups (post-list)",
        ("batch27", "validate_backup_type"):
            "oci.boot_backup.validate_backup_type (create guard)",
        ("batch30", "is_valid_email"): "oci.email.is_valid_email",
        ("batch30", "is_valid_domain"): "oci.email.is_valid_domain",
        ("batch30", "smtp_host"): "oci.email.smtp_host_for_region",
        ("batch31", "parse_allowlist"):
            "oci.iam_profile_binding.parse_profile_allowlist",
        ("batch31", "bound_profile"):
            "oci.iam_profile_binding.server_bound_profile",
        ("batch31", "profile_allowed"):
            "oci.iam_profile_binding.is_profile_allowed",
        ("batch31", "resolve_profile"):
            "oci.iam_profile_binding.resolve_data_profile",
        ("batch31", "validate_bucket_name"):
            "oci.objectstorage._validate_bucket_name (write guard)",
        ("batch32", "simplify_volumes"): "oci.volume.list_volumes",
        ("batch32", "simplify_attachments"):
            "oci.volume.list_boot_volume_attachments",
        ("batch32", "orphan_volumes"):
            "oci.volume.list_orphan_boot_volumes (post-list filter)",
        ("batch32", "total_gb"):
            "oci.volume.total_boot_volume_gb (post-list sum)",
        ("batch32", "validate_resize"):
            "oci.volume.resize_boot_volume (write guard)",
        ("batch32", "validate_vpus"):
            "oci.volume.update_boot_volume_vpus (write guard)",
        ("batch34", "slim_instances"): "oci.instance.slim_instances",
        ("batch34", "validate_rename"):
            "oci.instance.rename_instance (write guard)",
        ("batch34", "validate_resize"):
            "oci.instance.resize_instance (write guard)",
        ("batch35", "parse_tftp_node"): "oci.rescue._parse_tftp_node",
        ("batch35", "volume_quota"):
            "oci.rescue.check_volume_quota (post-usage decision)",
        ("batch35", "delete_safety"):
            "oci.rescue.check_delete_volume_safety (post-list)",
        ("batch35", "delete_guard"):
            "oci.rescue.delete_boot_volume_guarded (delete guard)",
        ("batch35", "infer_arch"): "oci.rescue._infer_arch",
        ("batch37", "simplify_vnics"): "oci.network.list_vnics",
        ("batch37", "has_default_ipv6_route"):
            "oci.network._has_ipv6_default_route",
        ("batch37", "has_ipv6_egress"):
            "oci.network._has_ipv6_egress_rule",
        ("batch37", "pick_free_64"): "oci.network._pick_free_ipv6_64",
        ("batch37", "ip_matches_prefix"):
            "oci.network.ip_matches_prefix",
        ("batch38", "sanitize_error"): "oci.client.sanitize_error_text",
        ("batch38", "classified_message"):
            "oci.client._classified_message",
        ("batch38", "validate_proxy"): "oci.client.validate_proxy_url",
    }
    reasons = {
        "parse_public_ip_ranges": "JSON parse of a fetched/cached file; "
            "Python owns fetch+cache IO, no separate pure site",
        "cache_status": "cache file stat/clock decision inside "
            "_load_segments/get_cache_status; no isolated pure site",
        "load_decision": "fetch/cache orchestration, IO interleaved",
        "parse_protected_admin_list": "file read+status inside "
            "load_protected_admins_with_status; corrupt/missing "
            "fail-closed handling stays Python",
        "bootstrap_allowed": "env+status decision inside "
            "caller_may_manage_admins/resolve_actor_role, not isolated",
        "caller_may_manage": "status/bootstrap/allow_empty semantics "
            "span protected_admins+iam_roles; no single pure site",
        "filter_protected_users": "list filtering reads the protected "
            "list from disk when not injected; user dicts may carry "
            "non-plain values",
        "image_field": "trivial field pick inside select_region_image, "
            "already covered by that op; per-field dispatch is waste",
        "action_label": "label table lookup inside authorize, covered "
            "by the authorize op",
        "role_allowed": "role matrix inside authorize, covered by "
            "the authorize op",
        "billing_allowed": "authorize_billing_read delegates to "
            "authorize_iam_action; covered by the authorize op",
        "extract_data": "trivial unwrap at many SDK/CLI sites, values "
            "may be non-plain; no single decision site",
        "simplify_backup": "inside list_backups op",
        "is_counted_backup": "inside list_backups op",
        "default_backup_name": "clock read is the decision input; "
            "name formatting alone has no guard value",
        "backup_quota": "quota tuple built from list_backups result "
            "in Python; spec dict shape differs from the real tuple",
        "wait_decision": "polling loop with sleep/clock in Python; "
            "state fetch interleaved",
        "retry_decision": "retry loop around a write call; attempt "
            "state and last-error raising stay Python",
        "extract_list": "trivial unwrap, values may be non-plain",
        "simplify_sender": "inline dict shaping in list_senders; "
            "no list-level op in the crate",
        "simplify_domain": "per-item shaping, would spawn per domain",
        "simplify_dkim": "per-item shaping, would spawn per DKIM",
        "active_dkim": "DKIM selection inside ensure_dkim with "
            "create/write interleaved",
        "dns_records": "record building inside dkim_dns_records; "
            "spec record shape is reconstructed, not proven vs real",
        "ensure_dkim_decision": "create-DKIM write decision; Python "
            "must re-check domain state before the write anyway",
        "simplify_bucket": "inline shaping in list_buckets",
        "simplify_object": "inline shaping in list_objects",
        "namespace_decision": "namespace fetch IO interleaved",
        "upload_validate": "file existence stat is Python IO; bucket "
            "name guard already wired separately",
        "simplify_boot_volume": "per-item shaping inside "
            "simplify_boot_volumes; no list-level crate op",
        "state_of": "trivial field pick after SDK get",
        "batch_summary": "summary of executed batch writes; results "
            "are produced by Python execution, not a pre-decision",
        "find_by_name": "scan over slim_instances output in Python",
        "launch_args": "CLI argv building for a write; Python "
            "executes, argv must stay Python-owned",
        "action_args": "CLI argv building for instance writes; "
            "Python-owned",
        "backups_by_source": "inside delete_safety op",
        "is_orphan_volume": "orphan detail check inside rescue "
            "planning with attachment IO interleaved",
        "orphan_total_gb": "sum over orphan list already produced "
            "by Python listing",
        "efi_commands": "EFI guide text generation, display only",
        "diskless_plan": "rescue plan text/decision with instance "
            "detail IO interleaved; spec shape reconstructed",
        "public_ip_of": "primary-VNIC pick over simplify_vnics "
            "output in Python",
        "simplify_public_ips": "inline shaping in list_public_ips "
            "with assigned-entity rename; no proven guard value",
        "unbound_reserved": "filter over list_public_ips output",
        "simplify_private_ips": "inline shaping in list_private_ips",
        "primary_of": "primary pick with raise sites spread across "
            "network write paths",
        "instance_ipv6": "first-address pick over SDK list output",
        "validate_ipv6_create": "CLI argv building for a write; "
            "Python-owned",
        "attach_public_ips": "parallel public-IP fetch orchestration, "
            "IO interleaved and mutates instances in place",
        "validate_cli_args": "CLI argv allowlist is a security "
            "boundary; the 84+12 arg tables are reconstructed from "
            "v3.42 and must not drift from the Python table",
        "classify_error": "duplicate of wired oci-readonly/"
            "parse_response at oci.client.classify_error",
        "snake_to_kebab": "hot SDK-dict transform with identity-"
            "sharing semantics; per-call exec would slow every read",
        "proxy_env_decision": "env/proxy use-time checks interleaved "
            "with process env reads in Python",
    }
    out = {}
    for module, ops in _OPS.items():
        if module not in _BATCHC_MODULES:
            continue
        for op in ops:
            if (module, op) in wired:
                out[(module, op)] = {
                    "wired": True, "site": wired[(module, op)],
                    "pure": "plain-data decision; IO/clock/env reads "
                            "before dispatch, side effects (raise/"
                            "write/delete) in Python after, once"}
            else:
                out[(module, op)] = {
                    "wired": False,
                    "site": "none: " + reasons.get(
                        op, "no proven pure call site"),
                    "pure": "unproven at a dispatch call site; "
                            "fail-closed"}
    return out


# Batch B wiring (tgbot batches 101-110/114): 22 ops wired at proven
# pure tgbot call sites; differential vs the REAL Python functions
# (fixture inputs deduped + edges, consumed field only) 277/277
# zero mismatch, three-state shadow/on proof in
# rust/batchb_shadow_differential.py. Pattern per site: IO/clock/
# env/store reads stay in Python BEFORE dispatch; payload is plain
# data already read (secrets never cross: proxy URLs with "@"
# credentials, private-key text, OCI config text stay Python);
# error text is re-derived by Python, only the decision crosses;
# every side effect happens in Python AFTER dispatch, exactly once
# in off/shadow/on. Inputs where Rust semantics differ from Python
# are guarded at the site and stay on the Python path (guard noted
# per op). Unwired remainder of batch100-114: calls/logs marker
# ops (all of batch100/106/111), stale-text mirrors (welcome/help/
# oracle_menu/action_verb/guard_label/cf_error/build_result_text),
# secret-bearing payloads (parse_oci_config/extract_oci_block),
# bogus spec (validate_pasted_key: valid=true for garbage), and
# ops with no pure consumed call site -- all unregistered here,
# hence fail-closed in every mode.
_WIRING.update({
    ("batch101", "validate_proxy"):
        {"wired": True, "site": "tgbot.handlers_client.validate_proxy_url",
         "pure": "url -> valid bool; error text re-derived Python; "
                 "guard: no '@' credentials, no whitespace, "
                 "non-empty host part (Rust is stricter there)"},
    ("batch101", "fmt_key_line"):
        {"wired": True, "site": "tgbot.handlers_client.fmt_ssh_key_line",
         "pure": "public-key entry+idx -> display line; guard: "
                 "idx int>=0, entry.key str"},
    ("batch102", "free_profile_name"):
        {"wired": True, "site": "tgbot.handlers_client._free_profile_name",
         "pure": "base+taken names -> first free BASE_n; guard: "
                 "base in [A-Za-z0-9_.-]+ (other bases never match "
                 "PROFILE_NAME_RE and Python loops forever)"},
    ("batch102", "has_section_ci"):
        {"wired": True, "site": "tgbot.handlers_client._has_section_ci",
         "pure": "section names already read by Python -> "
                 "case-insensitive membership bool"},
    ("batch102", "valid_pem"):
        {"wired": True, "site": "tgbot.handlers_client._is_valid_pem_file",
         "pure": "first line already read by Python -> PEM header "
                 "bool; file content beyond line 1 never crosses"},
    ("batch102", "is_default_target"):
        {"wired": True,
         "site": "tgbot.handlers_client._is_default_oci_config_target",
         "pure": "abspath(managed)==abspath(target) decided on "
                 "paths already resolved by Python"},
    ("batch104", "parse_hog_pid"):
        {"wired": True, "site": "tgbot.handlers_client.parse_memhog_pid",
         "pure": "command output -> pid|None; guard: ASCII and "
                 "digit runs <=15 (Python int() accepts unicode "
                 "digits / unbounded ints, Rust does not)"},
    ("batch104", "parse_kill_output"):
        {"wired": True, "site": "tgbot.handlers_client.parse_kill_output",
         "pure": "command output -> 'KILLED' membership bool"},
    ("batch104", "build_kill_command"):
        {"wired": True, "site": "tgbot.handlers_client.build_kill_command",
         "pure": "pid -> kill command string; guard: pid int>0 "
                 "(Python int() coercion stays Python)"},
    ("batch104", "build_drop_caches"):
        {"wired": True,
         "site": "tgbot.handlers_client.build_drop_caches_command",
         "pure": "use_sudo bool -> one of two fixed command strings"},
    ("batch107", "count_running"):
        {"wired": True,
         "site": "tgbot.handlers_menu._count_running_instances",
         "pure": "lifecycle-state values only (ids/names stripped "
                 "by Python) -> RUNNING count; OCI call stays Python"},
    ("batch107", "password_expired"):
        {"wired": True,
         "site": "tgbot.handlers_menu.admin_password_file_expired",
         "pure": "mtime/now/ttl already read by Python -> "
                 "(now-mtime)>ttl; missing file stays Python, "
                 "path never crosses (payload path='')"},
    ("batch107", "read_version"):
        {"wired": True, "site": "tgbot.handlers_menu.read_panel_version",
         "pure": "VERSION content already read by Python -> "
                 "stripped version or fallback; read error Python"},
    ("batch108", "service_status"):
        {"wired": True, "site": "tgbot.client_ops.service_status",
         "pure": "systemctl stdout already captured by Python -> "
                 "allowlisted state; service mapped web/bot, "
                 "subprocess stays Python"},
    ("batch108", "is_git_repo"):
        {"wired": True, "site": "tgbot.client_ops.is_git_repo",
         "pure": "git returncode/stdout already captured -> bool; "
                 "path never crosses (payload path='')"},
    ("batch109", "validate_subdomain"):
        {"wired": True, "site": "tgbot.bind_domain.validate_subdomain",
         "pure": "text -> (valid, normalized|None); guard: ASCII "
                 "input (IDNA encode stays Python)"},
    ("batch109", "build_fqdn"):
        {"wired": True, "site": "tgbot.bind_domain.build_fqdn",
         "pure": "sub+zone -> fqdn; guard: sub non-empty, zone "
                 "lowercase ASCII without trailing dot (Rust "
                 "normalises, Python concatenates verbatim)"},
    ("batch110", "parse_cpu_model"):
        {"wired": True, "site": "tgbot.cpu_model.parse_cpu_model",
         "pure": "cpuinfo text -> short model|None; guard: text "
                 "contains ':' (Rust parses bare model names, "
                 "Python requires a 'model name :' line)"},
    ("batch110", "parse_ipv6_disabled"):
        {"wired": True, "site": "tgbot.ipv6_toggle.parse_sysctl_disabled",
         "pure": "sysctl output -> disabled bool; guard: stripped "
                 "output in {0,1} (Rust returns null otherwise, "
                 "Python False)"},
    ("batch110", "parse_global_ipv6"):
        {"wired": True, "site": "tgbot.ipv6_toggle.parse_global_ipv6",
         "pure": "ip -6 addr output -> first scope-global address; "
                 "guard: scope-global lines carry /prefix (Rust "
                 "matches without, Python regex requires it)"},
    ("batch110", "markup_equal"):
        {"wired": True, "site": "tgbot.menu_tracker._markup_equal",
         "pure": "two inline keyboards already to_dict()-ed by "
                 "Python -> equality bool; guard: both non-empty, "
                 "button keys subset of text/callback_data/url "
                 "(Rust normalises, Python compares verbatim)"},
    ("batch114", "menu_label"):
        {"wired": True, "site": "tgbot.i18n.menu_item_label",
         "pure": "menu key+lang -> label text (54 keys x zh/en "
                 "differential zero mismatch)"},
})
_WIRING.update(_batchc_wiring())


# batchA wiring (115-119): 26/103 wired. Pattern as batches 3/4/5:
# IO/clock/env/DNS/subprocess reads stay Python BEFORE dispatch;
# python_fn is a pure closure over plain data already read;
# extract takes only the decision field(s) the caller consumes;
# side effects (raise/mutation/log/message) happen in Python
# AFTER dispatch exactly once. Guarded inputs where the
# reconstructed Rust spec diverges from production Python
# (form/config shapes, Unicode digits/whitespace, label text,
# chain/state names, ...) stay on the Python path; guards are
# written at each call site. Full table: RUST-BRIDGE-WIRING.md.
_BATCHA_WIRED = {
    ("batch115", "parse_boot_int"):
        ("tgbot.boot_form._parse_int",
         "ascii int str -> [ok,value]; error text stays Python"),
    ("batch115", "shape_note"):
        ("tgbot.boot_form.resolve_shape",
         "cpu arm/amd/None -> shape; note text stays Python, "
         "intel/custom guarded (spec E4 vs actual E2/custom)"),
    ("batch115", "arch_for_shape"):
        ("tgbot.boot_form.resolve_arch",
         "cpu arm/amd/intel/None -> arch"),
    ("batch115", "image_region"):
        ("tgbot.boot_form._image_region",
         "well-formed image OCID/placeholder -> region|None"),
    ("batch115", "delay_summary"):
        ("tgbot.boot_form.resolve_delay",
         "int delays -> [min,max]; summary text not consumed"),
    ("batch115", "spec_for_form"):
        ("tgbot.boot_form.resolve_spec",
         "amd or arm+int ocpus/mem -> [ocpus,mem]"),
    ("batch115", "ad_region"):
        ("tgbot.boot_form.region_of_availability_domain",
         "AD with -AD-<n> suffix -> region; other forms Python"),
    ("batch115", "region_mismatch"):
        ("tgbot.boot_form.deploy_region_mismatch",
         "AD+lowercase region -> mismatch bool; text Python"),
    ("batch115", "display_name_for_shape"):
        ("tgbot.boot_form.generate_display_name",
         "A1/E2 + Python-read clock epoch -> ARM_/AMD_ date name"),
    ("batch115", "normalize_boot_script"):
        ("tgbot.boot_form._normalize_script",
         "script with only newline edges -> normalized text"),
    ("batch116", "validate_cf_id"):
        ("clouds.cloudflare._validate_cf_id",
         "value -> ok bool; raise text stays Python"),
    ("batch116", "safe_cf_path"):
        ("clouds.cloudflare._validate_api_path",
         "path -> ok bool; raise stays Python"),
    ("batch116", "cf_api_path"):
        ("clouds.cloudflare._safe_path",
         "whitelist template+ids -> path|None; raise Python"),
    ("batch116", "cloudflare_client_init"):
        ("clouds.cloudflare.CloudflareClient.__init__",
         "credential presence only -> auth_mode|None; secret "
         "headers/env reads stay Python"),
    ("batch116", "parse_cf_response"):
        ("clouds.cloudflare.CloudflareClient._parse_response",
         "status+payload+headers read by Python -> kind; "
         "message/retry_after/raise stay Python"),
    ("batch116", "validate_cf_fields"):
        ("clouds.cloudflare.CloudflareClient._validate_record_fields",
         "uppercase type+name+content -> ok bool; raise Python"),
    ("batch116", "public_addresses"):
        ("clouds.cloudflare._public_endpoint_addresses",
         "DNS resolved by Python -> all-public bool; raise "
         "Python, divergent IPv6 special ranges guarded"),
    ("batch117", "load_bark_settings"):
        ("scripts.oracle_traffic_guard.load_bark_settings",
         "env/file server values + presence -> server; device/"
         "enc secrets never cross"),
    ("batch117", "safe_iface"):
        ("scripts.oracle_traffic_guard._safe_iface",
         "iface name -> name|eth0 fallback"),
    ("batch117", "sshd_config_files"):
        ("scripts.oracle_traffic_guard._read_sshd_port_files",
         "config contents read by Python -> first Port|None"),
    ("batch117", "rx_tx_gib"):
        ("scripts.oracle_traffic_guard.get_monthly_rx_tx_gb",
         "found row, exact 3-decimal GiB -> [rx,tx]"),
    ("batch117", "circuit_chain_last"):
        ("scripts.oracle_traffic_guard._chain_last_rule",
         "iptables -S output read by Python -> last rule line"),
    ("batch117", "safe_rate_value"):
        ("scripts.oracle_traffic_guard._safe_rate_limit",
         "rate str -> rate|1600kbit fallback"),
    ("batch119", "version_key"):
        ("scripts.auto_release.ver_key",
         "ascii tag -> [x,y,z]|None"),
    ("batch119", "changelog_section"):
        ("scripts.auto_release.changelog_section",
         "changelog text+version -> [date,body]"),
    ("batch119", "tidy_changelog"):
        ("scripts.auto_release._tidy",
         "body without blank-line collapse -> tidied text"),
}
_BATCHA_UNWIRED = {
    "batch115": {
        "boot_form_constants": "constants only; no call site, "
            "option sets diverge from production",
        "deploy_config": "deploy/env/plan shape diverges; env "
            "and region-plan IO in Python, no scalar decision",
        "new_boot_form": "spec form shape (mem/disk/key_mode/"
            "root_mode/pubip) != production form (memory_gb/"
            "disk_gb/ssh_key/root_login/public_ip_mode)",
        "user_boot_form": "spec form shape diverges (see "
            "new_boot_form); DD_ENABLED read in Python",
        "amd_boot_form": "spec form shape diverges (see "
            "new_boot_form)",
        "toggle_boot_row": "mutates production form in place; "
            "spec form shape and pubip/key semantics diverge",
        "custom_boot_value": "mutates production form in place; "
            "spec form shape diverges",
        "boot_script_upload": "script content/name semantics "
            "diverge (production script is {name,content} dict, "
            "char cap not byte cap)",
        "boot_ssh_key_paste": "calls marker for key validation; "
            "production validation already wired via "
            "machine-ops/validate_public_key",
        "resolve_boot_image": "image lookup calls marker; "
            "deploy shape and error text diverge",
        "validate_boot_form": "lookup calls marker; spec "
            "first-error vs production error list, form shape "
            "diverges",
        "build_boot_preset": "lookup calls marker; preset shape "
            "diverges, display name/clock in Python",
        "form_from_preset": "spec form shape diverges; count "
            "already wired via state-file/preset_validate",
        "root_password_shape": "randomness + fixed-password env "
            "in Python; no decision to consume",
        "password_cloud_config": "root password must not cross; "
            "template diverges from production cloud-config",
        "build_boot_user_data": "root password/script must not "
            "cross as values; template/startup path diverge",
        "boot_labels": "label text reconstructed, diverges "
            "from production i18n strings",
        "format_boot_form": "form text/labels diverge from "
            "production i18n rendering",
        "boot_option_label": "label/callback text diverges "
            "from production keyboard rendering",
        "custom_selected_label": "label/callback text diverges "
            "from production keyboard rendering",
        "boot_form_keyboard": "keyboard rows/labels diverge "
            "from production InlineKeyboardMarkup",
        "boot_preset_summary": "summary text/labels diverge "
            "from production i18n rendering",
    },
    "batch116": {
        "cloudflare_constants": "constants only; no call site "
            "consumes a decision",
        "cloudflare_error": "exception constructor; no pure "
            "decision consumed at a call site",
        "cf_http_client": "httpx client creation side effect "
            "(calls marker, auth headers carry secrets)",
        "cf_request": "HTTP request side effect (calls marker); "
            "Python must send, auth headers carry secrets",
        "list_cf_paged": "HTTP paging side effect (calls "
            "marker); page loop is the request itself",
        "list_cf_zones": "HTTP side effect (calls marker)",
        "get_cf_zone": "HTTP side effect (calls marker)",
        "list_cf_records": "HTTP side effect (calls marker); "
            "record field zone_name vs spec created_on",
        "create_cf_record": "HTTP write side effect (calls "
            "marker)",
        "update_cf_record": "HTTP write side effect (calls "
            "marker)",
        "delete_cf_record": "HTTP write side effect (calls "
            "marker)",
        "set_cf_proxied": "HTTP read+write side effect (calls "
            "marker)",
        "close_cf_client": "httpx close side effect (calls "
            "marker)",
        "get_cf_client": "env credential read + construction; "
            "auth decision already wired in client_init",
        "ssl_expiry": "TLS connect side effect (calls marker); "
            "cert parse/clock in Python",
    },
    "batch117": {
        "traffic_guard_constants": "constants diverge (bark/"
            "state/log paths, chain name, iface candidates)",
        "read_bark_config": "parsed config contains Bark "
            "secrets; must not cross, read calls marker",
        "traffic_log": "print+file append side effect (calls "
            "marker)",
        "run_command": "subprocess side effect (calls marker)",
        "detect_iface": "subprocess + /sys reads (calls "
            "marker); candidate list diverges",
        "detect_ssh_port": "ss/sshd subprocess (calls marker); "
            "file-parse part wired via sshd_config_files",
        "ip_geo_info": "curl network side effect (calls marker)",
        "bark_notify": "Bark POST + encryption IV (calls "
            "marker); credentials must not cross",
        "ip_tx_bytes": "subprocess side effect (calls marker)",
        "vnstat_month_row": "vnstat subprocess (calls marker); "
            "row selection not separable from the command",
        "monthly_tx_gib": "unhealthy path logs marker + "
            "VNSTAT_HEALTH mutation/log in Python",
        "iptables_backend": "missing-iptables logs marker; "
            "which() lookup in Python, no separable decision",
        "ensure_circuit_chain": "iptables write side effect "
            "(calls marker); chain name diverges",
        "ensure_circuit_chain6": "ip6tables write side effect "
            "(calls marker); chain name diverges",
        "circuit_chain_broken": "mismatch logs marker; chain "
            "name and exact last-rule format diverge",
        "save_iptables_rules": "netfilter-persistent side "
            "effect (calls marker)",
        "bark_server_ips": "DNS resolution side effect (calls "
            "marker)",
        "trip_circuit": "iptables/Bark/state side effects "
            "(calls+logs markers); rule set diverges",
        "reset_circuit": "iptables/state side effects (calls+"
            "logs markers)",
        "rate_limited": "tc subprocess (calls marker)",
        "apply_rate_limit": "tc/Bark side effects (calls+logs "
            "markers); burst value diverges",
        "reset_rate_limit": "tc side effect (calls+logs markers)",
        "run_selfheal": "bash subprocess side effect (calls "
            "marker); selfheal path diverges",
        "traffic_check": "state file/Bark/trip side effects "
            "(calls marker); state fields diverge",
        "traffic_status": "status text + live reads diverge "
            "from production show_status",
        "traffic_main": "CLI dispatch side effects (calls "
            "marker)",
    },
    "batch118": {
        "clouds_init_exports": "import side effects; no call "
            "site consumes an exports decision",
        "cloud_base_provider": "ABC instantiation error; no "
            "pure decision consumed, method names diverge "
            "(list_public_ips/change_public_ip)",
        "aws_provider": "config stores credentials (must not "
            "cross); region env/default diverge (no AWS_REGION, "
            "no us-east-1 default in production)",
        "azure_provider": "config stores credentials (must not "
            "cross); no configured/missing decision consumed",
        "do_provider": "config stores token (must not cross); "
            "no configured/missing decision consumed",
        "gcp_provider": "credentials_path/project/zone config; "
            "field name diverges, no decision consumed",
        "solusvm_provider": "config stores api_key/api_hash "
            "(must not cross); env names diverge",
        "virtfusion_provider": "config stores api_token (must "
            "not cross); env names diverge (VIRT_FUSION_*)",
        "cloud_provider_method": "NotImplemented text and "
            "method names diverge from production stubs",
    },
    "batch119": {
        "gh_command": "gh subprocess side effect (calls marker)",
        "gh_json": "gh subprocess side effect (calls marker)",
        "fetch_repo_file": "gh subprocess side effect (calls "
            "marker)",
        "release_notes": "notes template diverges from "
            "production; production fetches changelogs via gh",
        "auto_release_main": "gh/tempfile/print side effects "
            "(calls+logs markers); release flow diverges",
    },
}


def _batcha_wiring():
    out = {}
    for module in sorted(_BATCHA_MODULES):
        for op in sorted(_OPS[module]):
            key = (module, op)
            if key in _BATCHA_WIRED:
                site, pure = _BATCHA_WIRED[key]
                out[key] = {"wired": True, "site": site,
                            "pure": pure}
            else:
                out[key] = {
                    "wired": False,
                    "site": "none: " + _BATCHA_UNWIRED[module][op],
                    "pure": "unproven at a dispatch call site; "
                            "fail-closed"}
    return out


_WIRING.update(_batcha_wiring())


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
        elif not _validate(module, op, result, payload):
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
    if result is not None and _validate(module, op, result, payload):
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
