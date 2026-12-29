#!/usr/bin/env python3
"""Differential test: Rust machine-ops vs a Python reference that mirrors
the v3.61 production semantics op by op.

Sources mirrored (public tree):
  pin_check/drop_pin/require_pinned_env/ssh_ports_to_try/
  protected_dd_target/dd_password_ok/validate_public_key -> oci/dd_init.py
  (+ web/tasks.py fail-closed order, P0-16 password-login rule)
  sftp_arch/sftp_rule_allows_port -> oci/sftp_rescue.py
  tftp_allowlist/tftp_expired    -> oci/tftp_server.py (ipaddress/datetime)
  console_rsa_key_ok             -> oci/console.py
  cert_domain_ok/cert_status     -> web/routes/cert.py

Run: cargo build && python3 tests/differential.py
(If the debug binary is missing the script builds it first.)
"""
import base64
import ipaddress
import json
import os
import re
import struct
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BIN = os.environ.get(
    "MACHINE_OPS_BIN", os.path.join(ROOT, "target", "debug", "machine-ops"))

DD_SSH_PORT = 16789


# ---------------- Python reference ----------------

def _norm_fp(fp):
    return str(fp).replace(":", "").replace(" ", "").lower()


def _fmt_fp(fp):
    n = _norm_fp(fp)
    return ":".join(n[i:i + 2] for i in range(0, len(n), 2))


def ref_pin_check(inp):
    host, port = inp.get("host", ""), inp.get("port", 22)
    presented = _norm_fp(inp.get("presented_fingerprint") or "")
    expected = inp.get("expected_fingerprint")
    pinned = inp.get("pinned_fingerprint")
    pinned_norm = _norm_fp(pinned) if pinned is not None else None
    if inp.get("require_pinned", False) and expected is None:
        dec, reason, action, nxt = "reject", "require_pinned_missing", "keep", pinned_norm
    elif not presented:
        dec, reason, action, nxt = "reject", "missing_fingerprint", "keep", pinned_norm
    elif expected is not None:
        if presented == _norm_fp(expected):
            dec, reason, action, nxt = "accept", "expected_match", "keep", pinned_norm
        else:
            dec, reason, action, nxt = "reject", "expected_mismatch", "keep", pinned_norm
    elif not inp.get("store_present", True):
        dec, reason, action, nxt = "accept", "no_store", "none", None
    elif pinned is None:
        dec, reason, action, nxt = "accept", "first_pin", "pin", presented
    elif pinned_norm == presented:
        dec, reason, action, nxt = "accept", "pinned_match", "keep", presented
    else:
        dec, reason, action, nxt = "reject", "pinned_changed", "keep", pinned_norm
    return {"ok": True, "decision": dec, "reason_code": reason,
            "accepted": dec == "accept", "label": f"{host}:{port}",
            "fingerprint": presented, "fingerprint_display": _fmt_fp(presented),
            "pin_action": action, "next_pinned": nxt}


def ref_drop_pin(inp):
    host, port = inp.get("host", ""), inp.get("port", 22)
    entries = inp.get("entries") or []
    remaining = [e for e in entries
                 if not (e.get("host", "") == host and e.get("port", 22) == port)]
    dropped = len(remaining) != len(entries)
    return {"ok": True, "decision": "drop" if dropped else "noop",
            "reason_code": "dropped" if dropped else "not_found",
            "label": f"{host}:{port}", "dropped": dropped,
            "remaining_entries": remaining, "remaining_count": len(remaining)}


def ref_require_pinned_env(inp):
    require = (inp.get("env_value") or "").strip().lower() in ("1", "true", "yes", "on")
    return {"ok": True, "decision": "require" if require else "allow_tofu",
            "reason_code": "env_on" if require else "env_off",
            "require_pinned": require,
            "blocked": require and not inp.get("has_expected", True)}


def _validate_ssh_port(port):
    if isinstance(port, bool):
        raise ValueError("bool")
    value = int(str(port).strip())
    if value < 1 or value > 65535:
        raise ValueError("range")
    return value


def ref_ssh_ports_to_try(inp):
    default_port = inp.get("default_port") or DD_SSH_PORT
    recorded_raw = inp.get("recorded_port")
    recorded, reason = None, "default_order"
    if recorded_raw is not None and str(recorded_raw).strip() != "":
        try:
            recorded = _validate_ssh_port(recorded_raw)
            reason = "recorded_first"
        except (TypeError, ValueError):
            reason = "invalid_recorded_skipped"
    ports = []
    if recorded is not None:
        ports.append(recorded)
    for cand in (default_port, 22):
        if cand not in ports:
            ports.append(cand)
    return {"ok": True, "decision": "order", "reason_code": reason,
            "ports": ports, "recorded_port": recorded,
            "default_port": default_port}


def _parse_protected_env(raw):
    parts = [p.strip() for p in (raw or "").split(",") if p.strip()]
    if not parts:
        return set(), False
    if [p.lower() for p in parts] == ["none"]:
        return set(), True
    return set(parts), True


def ref_protected_dd_target(inp):
    env_ips, env_configured = _parse_protected_env(inp.get("protected_env"))
    import_time = set(inp.get("import_time_ips") or [])
    configured = env_configured or bool(import_time)
    all_ips = import_time | env_ips
    protected = (inp.get("public_ip") or "").strip() in all_ips
    if not configured:
        dec, reason, allowed = "deny", "not_configured_fail_closed", False
    elif protected:
        dec, reason, allowed = "deny", "protected", False
    elif not all_ips:
        dec, reason, allowed = "allow", "explicit_none", True
    else:
        dec, reason, allowed = "allow", "not_protected", True
    return {"ok": True, "decision": dec, "reason_code": reason,
            "protected": protected, "configured": configured,
            "allowed": allowed, "protected_count": len(all_ips)}


_FORBIDDEN = set("'\"`:;| &$`\\<>(){}[]!#*?~\n\r\t ")


def ref_dd_password_ok(inp):
    pw = inp.get("password") or ""
    has_forbidden = bool(set(pw) & _FORBIDDEN)
    has_control = any(ord(c) < 0x20 or ord(c) == 0x7f for c in pw)
    if not pw:
        valid, reason = False, "empty"
    elif has_forbidden:
        valid, reason = False, "forbidden_char"
    elif has_control:
        valid, reason = False, "control_char"
    else:
        valid, reason = True, "ok"
    classes = sum([
        any(c.islower() and c.isascii() for c in pw),
        any(c.isupper() and c.isascii() for c in pw),
        any(c.isdigit() and c.isascii() for c in pw),
        any(not (c.isascii() and c.isalnum()) for c in pw),
    ])
    parts = pw.split("-")
    uuid_like = len(parts) == 5 and all(
        len(p) == n and all(c in "0123456789abcdefABCDEF" for c in p)
        for p, n in zip(parts, (8, 4, 4, 4, 12)))
    disable_opt = inp.get("disable_password_login", True)
    if disable_opt is None:
        disable_opt = True
    user_keys = inp.get("user_keys_present") or 0
    if not disable_opt:
        effective, login_reason = False, "disabled_by_option"
    elif user_keys <= 0:
        effective, login_reason = False, "no_user_key_keep"
    else:
        effective, login_reason = True, "user_key_present_disable"
    return {"ok": True, "decision": "accept" if valid else "reject",
            "reason_code": reason, "valid": valid, "length": len(pw),
            "classes": classes, "uuid_like": uuid_like,
            "has_forbidden": has_forbidden, "has_control": has_control,
            "disable_password_login_effective": effective,
            "keep_password_login": not effective,
            "password_login_reason": login_reason}


_SSH_KEY_RE = re.compile(
    r"^(ssh-rsa|ssh-ed25519|ecdsa-sha2-nistp256|ecdsa-sha2-nistp384"
    r"|ecdsa-sha2-nistp521|sk-ssh-ed25519@openssh\.com"
    r"|sk-ecdsa-sha2-nistp256@openssh\.com)"
    r"[ \t]+([A-Za-z0-9+/]{16,}={0,2})"
    r"(?:[ \t]+([^\x00-\x1f\x7f]+))?$")

_CURVES = {
    "nistp256": (
        int("ffffffff00000001000000000000000000000000ffffffffffffffffffffffff", 16),
        int("ffffffff00000001000000000000000000000000fffffffffffffffffffffffc", 16),
        int("5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b", 16), 32),
    "nistp384": (
        int("fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffeffffffff0000000000000000ffffffff", 16),
        int("fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffeffffffff0000000000000000fffffffc", 16),
        int("b3312fa7e23ee7e4988e056be3f82d19181d9c6efe8141120314088f5013875ac656398d8a2ed19d2a85c8edd3ec2aef", 16), 48),
    "nistp521": (
        (1 << 521) - 1, (1 << 521) - 4,
        int("0051953eb9618e1c9a1f929a21a0b68540eea2da725b99b315f3b8b489918ef109e156193951ec7e937b1652c0bd3bb1bf073573df883d2c34f1ef451fd46b503f00", 16), 66),
}


def _wire_fields(decoded):
    fields, offset = [], 0
    while offset < len(decoded):
        if offset + 4 > len(decoded):
            raise ValueError("truncated")
        size = int.from_bytes(decoded[offset:offset + 4], "big")
        offset += 4
        if size > len(decoded) - offset:
            raise ValueError("overrun")
        fields.append(decoded[offset:offset + size])
        offset += size
    return fields


def _ecdsa_ok(curve, point):
    prime, a, b, coord = _CURVES[curve]
    if len(point) != 1 + 2 * coord or point[:1] != b"\x04":
        return False
    x = int.from_bytes(point[1:1 + coord], "big")
    y = int.from_bytes(point[1 + coord:], "big")
    return 0 <= x < prime and 0 <= y < prime and \
        (y * y - (x * x * x + a * x + b)) % prime == 0


def _mpint(value):
    if not value or value[0] & 0x80:
        raise ValueError("negative/empty")
    if len(value) > 1 and value[0] == 0 and not value[1] & 0x80:
        raise ValueError("redundant zero")
    return int.from_bytes(value, "big")


def _app_ok(v):
    return bool(v) and len(v) <= 255 and all(0x20 <= x != 0x7f for x in v)


def _validate_key(raw):
    """(valid, reason, key_type, decoded_len) mirroring validate_ssh_public_key."""
    key = (raw or "").strip()
    if not key:
        return False, "empty", None, None
    m = _SSH_KEY_RE.match(key)
    if m is None:
        kt = None
        for t in ("sk-ssh-ed25519@openssh.com",
                  "sk-ecdsa-sha2-nistp256@openssh.com",
                  "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384",
                  "ecdsa-sha2-nistp521", "ssh-ed25519", "ssh-rsa"):
            if key.startswith(t) and key[len(t):len(t) + 1] in (" ", "\t"):
                kt = t
                break
        return False, "bad_format", kt, None
    kt, blob = m.group(1), m.group(2)
    try:
        decoded = base64.b64decode(blob + "=" * (-len(blob) % 4), validate=True)
    except Exception:
        return False, "bad_base64", kt, None
    if base64.b64encode(decoded).decode().rstrip("=") != blob.rstrip("="):
        return False, "non_canonical_base64", kt, len(decoded)
    if len(decoded) > 16384:
        return False, "blob_too_long", kt, len(decoded)
    try:
        fields = _wire_fields(decoded)
    except ValueError:
        return False, "wire_format", kt, len(decoded)
    if not fields or fields[0] != kt.encode():
        return False, "type_mismatch", kt, len(decoded)
    rest = fields[1:]
    if kt == "ssh-ed25519":
        ok = len(rest) == 1 and len(rest[0]) == 32 and any(rest[0])
        reason = "ok" if ok else "ed25519_invalid"
    elif kt == "ssh-rsa":
        try:
            ok = len(rest) == 2
            if ok:
                e, mod = _mpint(rest[0]), _mpint(rest[1])
                ok = (e >= 3 and e % 2 == 1 and e.bit_length() <= 33
                      and mod % 2 == 1 and 1024 <= mod.bit_length() <= 16384)
        except ValueError:
            ok = False
        reason = "ok" if ok else "rsa_invalid"
    elif kt.startswith("ecdsa-sha2-"):
        curve = kt[len("ecdsa-sha2-"):]
        ok = len(rest) == 2 and rest[0] == curve.encode() and _ecdsa_ok(curve, rest[1])
        reason = "ok" if ok else "ecdsa_invalid"
    elif kt == "sk-ssh-ed25519@openssh.com":
        ok = (len(rest) == 2 and len(rest[0]) == 32 and any(rest[0])
              and _app_ok(rest[1]))
        reason = "ok" if ok else "sk_ed25519_invalid"
    else:
        ok = (len(rest) == 3 and rest[0] == b"nistp256"
              and _app_ok(rest[2]) and _ecdsa_ok("nistp256", rest[1]))
        reason = "ok" if ok else "sk_ecdsa_invalid"
    return ok, reason, kt, len(decoded)


def ref_validate_public_key(inp):
    raw = inp.get("public_key") or ""
    valid, reason, kt, dlen = _validate_key(raw)
    trimmed = raw.strip()
    comment = valid and len([t for t in re.split(r"[ \t]", trimmed) if t]) > 2
    return {"ok": True, "decision": "accept" if valid else "reject",
            "reason_code": reason, "valid": valid, "key_type": kt,
            "normalized_key": trimmed if valid else None,
            "comment_present": bool(comment), "decoded_len": dlen}


_BOOT = {
    "amd64": ("netboot.xyz.efi", 1197056,
              "41c0761e437b774581e6e81efdee0d8040c4cf91a7f694ffcc05695450b8ac1d"),
    "arm64": ("netboot.xyz-arm64.efi", 1198080,
              "d1a3e05303a05bca1cee67f8ca1feb4fd2141245580785b9eba43b034a37e8ed"),
}


def ref_sftp_arch(inp):
    raw = inp.get("arch_or_shape")
    if not raw:
        arch, reason = None, "empty"
    else:
        key = str(raw).strip().lower()
        if key in ("arm64", "aarch64", "arm"):
            arch, reason = "arm64", "exact_arch"
        elif key in ("amd64", "x86_64", "x86-64", "x64", "x86", "amd"):
            arch, reason = "amd64", "exact_arch"
        elif "A1" in str(raw).strip().upper():
            arch, reason = "arm64", "shape_a1"
        elif re.search(r"\b(E2|E3|E4|E5|OPTIMIZED\d*)\b",
                       str(raw).strip().upper()):
            arch, reason = "amd64", "shape_x86"
        else:
            arch, reason = None, "unknown"
    spec = _BOOT.get(arch) if arch else None
    return {"ok": True, "decision": "select" if spec else "none",
            "reason_code": reason, "arch": arch,
            "file_name": spec[0] if spec else None,
            "size": spec[1] if spec else None,
            "sha256": spec[2] if spec else None}


def ref_sftp_rule_allows_port(inp):
    rule, port = inp["rule"], inp["port"]
    protocol = str(rule.get("protocol"))
    tcp_opts = rule.get("tcp-options") or {}
    port_range = tcp_opts.get("destination-port-range")
    if not port_range:
        covers = True
    else:
        try:
            covers = int(port_range.get("min", 0)) <= port <= int(
                port_range.get("max", 65535))
        except (TypeError, ValueError):
            covers = False
    if protocol not in ("6", "all"):
        allows, reason = False, "protocol"
    elif (rule.get("source") or "") not in ("0.0.0.0/0", "0.0.0.0"):
        allows, reason = False, "source"
    elif not covers:
        allows, reason = False, "port_range"
    else:
        allows, reason = True, "ok"
    return {"ok": True, "decision": "allow" if allows else "deny",
            "reason_code": reason, "allows": allows, "port": port,
            "protocol": protocol, "port_range_covers": covers}


def ref_tftp_allowlist(inp):
    client_ip = inp.get("client_ip") or ""
    allowlist = inp.get("allowlist") or []
    try:
        addr = ipaddress.ip_address(client_ip)
    except ValueError:
        addr = None
    matched, valid_n, invalid_n = None, 0, 0
    for i, entry in enumerate(allowlist):
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            invalid_n += 1
            continue
        valid_n += 1
        if matched is None and addr is not None and addr in network:
            matched = i
    allowed = matched is not None
    if allowed:
        reason = "matched"
    elif addr is None:
        reason = "invalid_client_ip"
    elif not allowlist:
        reason = "empty_allowlist"
    else:
        reason = "no_match"
    return {"ok": True, "decision": "allow" if allowed else "deny",
            "reason_code": reason, "allowed": allowed,
            "matched_index": matched, "valid_entries": valid_n,
            "invalid_entries": invalid_n}


def _parse_iso(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00")
                                          .replace("z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def ref_tftp_expired(inp):
    enabled = bool(inp.get("enabled", False))
    minutes = inp.get("auto_off_minutes")
    auto_off_valid = None if minutes is None else (
        isinstance(minutes, int) and not isinstance(minutes, bool)
        and 5 <= minutes <= 480)
    expires = _parse_iso(inp.get("expires_at"))
    if not enabled:
        expired, dec, reason, remaining = False, "disabled", "disabled", None
    elif expires is None:
        expired, dec, reason, remaining = \
            True, "expired", "missing_or_invalid_expiry", None
    else:
        now = _parse_iso(inp.get("now_iso"))
        remaining = int((expires - now).total_seconds() // 1)
        if now >= expires:
            expired, dec, reason = True, "expired", "expired"
        else:
            expired, dec, reason = False, "active", "not_yet_expired"
    return {"ok": True, "decision": dec, "reason_code": reason,
            "expired": expired, "enabled": enabled,
            "remaining_seconds": remaining, "auto_off_valid": auto_off_valid}


def ref_console_rsa_key_ok(inp):
    raw = inp.get("key_text") or ""
    text = raw.strip()
    key_type = text.split(None, 1)[0] if text else None
    if not text:
        valid, reason = False, "empty"
    elif key_type != "ssh-rsa":
        valid, reason = False, "not_rsa"
    else:
        valid, reason = True, "ok"
    strict_valid = _validate_key(raw)[0]
    return {"ok": True, "decision": "accept" if valid else "reject",
            "reason_code": reason, "valid": valid, "key_type": key_type,
            "blob_present": len(text.split()) >= 2,
            "strict_valid": strict_valid,
            "normalized_key": text if valid else None}


_DOMAIN_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$")


def ref_cert_domain_ok(inp):
    domain = inp.get("domain")
    if not domain:
        valid, reason, length = False, "empty", 0
    elif len(domain) > 253:
        valid, reason, length = False, "too_long", len(domain)
    else:
        valid = _DOMAIN_RE.match(domain) is not None
        reason, length = ("ok" if valid else "bad_format"), len(domain)
    return {"ok": True, "decision": "accept" if valid else "reject",
            "reason_code": reason, "valid": valid, "domain": domain,
            "length": length}


def _iso_z(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ref_cert_status(inp):
    acme = bool(inp.get("acme_enabled", False))

    def none(reason, domain, source):
        return {"ok": True, "decision": "none", "reason_code": reason,
                "acmeEnabled": acme, "domain": domain, "issuer": None,
                "notBefore": None, "notAfter": None, "remainingHours": None,
                "status": "none", "source": source}

    if not inp.get("cert_present", False):
        return none("no_cert", None, None)
    if not inp.get("parse_ok", False):
        return none("parse_failed", inp.get("domain"), inp.get("source"))
    not_before = _parse_iso(inp.get("not_before_iso"))
    not_after = _parse_iso(inp.get("not_after_iso"))
    now = _parse_iso(inp.get("now_iso"))
    remaining_hours = int((not_after - now).total_seconds() // 3600)
    if remaining_hours < 0:
        status = "expired"
    elif remaining_hours < 7 * 24:
        status = "expiring"
    else:
        status = "valid"
    return {"ok": True, "decision": status, "reason_code": status,
            "acmeEnabled": acme, "domain": inp.get("domain"),
            "issuer": inp.get("issuer"), "notBefore": _iso_z(not_before),
            "notAfter": _iso_z(not_after),
            "remainingHours": remaining_hours, "status": status,
            "source": inp.get("source")}


REFERENCE = {
    "pin_check": ref_pin_check,
    "drop_pin": ref_drop_pin,
    "require_pinned_env": ref_require_pinned_env,
    "ssh_ports_to_try": ref_ssh_ports_to_try,
    "protected_dd_target": ref_protected_dd_target,
    "dd_password_ok": ref_dd_password_ok,
    "validate_public_key": ref_validate_public_key,
    "sftp_arch": ref_sftp_arch,
    "sftp_rule_allows_port": ref_sftp_rule_allows_port,
    "tftp_allowlist": ref_tftp_allowlist,
    "tftp_expired": ref_tftp_expired,
    "console_rsa_key_ok": ref_console_rsa_key_ok,
    "cert_domain_ok": ref_cert_domain_ok,
    "cert_status": ref_cert_status,
}


# ---------------- case generation ----------------

def _field(data):
    if isinstance(data, str):
        data = data.encode()
    return struct.pack(">I", len(data)) + data


def _key_line(kt, fields, comment=None):
    blob = base64.b64encode(b"".join(_field(f) for f in fields)).decode()
    return f"{kt} {blob}" + (f" {comment}" if comment else "")


def _ecdsa_point(curve, seed_x):
    prime, a, b, coord = _CURVES[curve]
    x = seed_x
    while True:
        rhs = (pow(x, 3, prime) + a * x + b) % prime
        y = pow(rhs, (prime + 1) // 4, prime)  # p % 4 == 3 for all three
        if y * y % prime == rhs:
            return b"\x04" + x.to_bytes(coord, "big") + y.to_bytes(coord, "big")
        x += 1


def _mpint_bytes(value):
    raw = value.to_bytes((value.bit_length() + 7) // 8 or 1, "big")
    return b"\x00" + raw if raw[0] & 0x80 else raw


def public_key_cases():
    cases = []
    ed = bytes(range(1, 33))
    cases.append(_key_line("ssh-ed25519", ["ssh-ed25519", ed]))
    cases.append(_key_line("ssh-ed25519", ["ssh-ed25519", ed], "user@host"))
    cases.append("  " + _key_line("ssh-ed25519", ["ssh-ed25519", ed]) + "  ")
    cases.append(_key_line("ssh-ed25519", ["ssh-ed25519", bytes(32)]))  # zero
    cases.append(_key_line("ssh-ed25519", ["ssh-ed25519", ed[:31]]))
    cases.append(_key_line("ssh-ed25519", ["ssh-ed25519", ed + b"x"]))
    cases.append(_key_line("ssh-ed25519", ["ssh-rsa", ed]))  # type mismatch
    cases.append(_key_line("ssh-ed25519", ["ssh-ed25519", ed, b"extra"]))
    cases.append("ssh-ed25519 " + "A" * 28)  # fake AAAA key
    cases.append("ssh-ed25519 short")
    cases.append("ssh-dss " + "A" * 40)
    cases.append("")
    cases.append("   ")
    cases.append(_key_line("ssh-ed25519", ["ssh-ed25519", ed]) + "\nssh-rsa AAAA")
    cases.append(_key_line("ssh-ed25519", ["ssh-ed25519", ed], "bad\x01comment"))
    # canonical-encoding: flip a pad bit in the final base64 char
    line = _key_line("ssh-ed25519", ["ssh-ed25519", bytes(range(1, 32))])
    kt, blob = line.split(" ")
    cases.append(f"{kt} {blob.rstrip('=')}")  # omitted padding is fine
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    if blob.endswith("="):
        core = blob.rstrip("=")
        flipped = core[:-1] + alphabet[alphabet.index(core[-1]) ^ 1]
        cases.append(f"{kt} {flipped}")  # non-canonical or different key
    cases.append(f"{kt} {blob}===")
    cases.append(f"{kt} {blob[:-3]}")  # truncated blob
    # RSA
    modulus = (1 << 2046) + 12345
    cases.append(_key_line("ssh-rsa", ["ssh-rsa", _mpint_bytes(65537),
                                       _mpint_bytes(modulus)], "rsa"))
    cases.append(_key_line("ssh-rsa", ["ssh-rsa", _mpint_bytes(3),
                                       _mpint_bytes((1 << 1023) + 1)]))
    cases.append(_key_line("ssh-rsa", ["ssh-rsa", _mpint_bytes(2),
                                       _mpint_bytes(modulus)]))  # even exp
    cases.append(_key_line("ssh-rsa", ["ssh-rsa", _mpint_bytes(1),
                                       _mpint_bytes(modulus)]))  # exp < 3
    cases.append(_key_line("ssh-rsa", ["ssh-rsa", _mpint_bytes(65537),
                                       _mpint_bytes(modulus + 1)]))  # even mod
    cases.append(_key_line("ssh-rsa", ["ssh-rsa", _mpint_bytes(65537),
                                       _mpint_bytes((1 << 512) + 1)]))  # small
    cases.append(_key_line("ssh-rsa", ["ssh-rsa", b"\x00\x03",
                                       _mpint_bytes(modulus)]))  # redundant 0
    cases.append(_key_line("ssh-rsa", ["ssh-rsa", b"\x83",
                                       _mpint_bytes(modulus)]))  # negative
    cases.append(_key_line("ssh-rsa", ["ssh-rsa", _mpint_bytes(65537)]))
    # ECDSA all curves + off-curve + wrong curve name
    for curve in ("nistp256", "nistp384", "nistp521"):
        point = _ecdsa_point(curve, 7)
        cases.append(_key_line(f"ecdsa-sha2-{curve}",
                               [f"ecdsa-sha2-{curve}", curve, point]))
        bad = bytearray(point)
        bad[-1] ^= 1
        cases.append(_key_line(f"ecdsa-sha2-{curve}",
                               [f"ecdsa-sha2-{curve}", curve, bytes(bad)]))
        cases.append(_key_line(f"ecdsa-sha2-{curve}",
                               [f"ecdsa-sha2-{curve}", "nistp256", point]))
        cases.append(_key_line(f"ecdsa-sha2-{curve}",
                               [f"ecdsa-sha2-{curve}", curve, b"\x03" + point[1:]]))
    # sk-* keys
    cases.append(_key_line("sk-ssh-ed25519@openssh.com",
                           ["sk-ssh-ed25519@openssh.com", ed, b"ssh:"]))
    cases.append(_key_line("sk-ssh-ed25519@openssh.com",
                           ["sk-ssh-ed25519@openssh.com", ed, b""]))
    cases.append(_key_line("sk-ssh-ed25519@openssh.com",
                           ["sk-ssh-ed25519@openssh.com", ed, b"a" * 256]))
    p256 = _ecdsa_point("nistp256", 11)
    cases.append(_key_line("sk-ecdsa-sha2-nistp256@openssh.com",
                           ["sk-ecdsa-sha2-nistp256@openssh.com", "nistp256",
                            p256, b"ssh:"]))
    cases.append(_key_line("sk-ecdsa-sha2-nistp256@openssh.com",
                           ["sk-ecdsa-sha2-nistp256@openssh.com", "nistp384",
                            p256, b"ssh:"]))
    cases.append(None)
    return [{"public_key": c} for c in cases]


def all_cases():
    cases = []  # (op, input)

    def add(op, inputs):
        cases.extend((op, i) for i in inputs)

    fps = ["aa:bb:cc", "AABBCC", "aa bb", "", "  ", "11:22:33:44"]
    pin_inputs = []
    for presented in fps:
        pin_inputs.append({"host": "198.51.100.7", "port": 16789,
                           "presented_fingerprint": presented})
        pin_inputs.append({"presented_fingerprint": presented,
                           "pinned_fingerprint": "aa:bb:cc"})
        pin_inputs.append({"presented_fingerprint": presented,
                           "expected_fingerprint": "aabbcc"})
        pin_inputs.append({"presented_fingerprint": presented,
                           "expected_fingerprint": ""})
        pin_inputs.append({"presented_fingerprint": presented,
                           "store_present": False})
        pin_inputs.append({"presented_fingerprint": presented,
                           "require_pinned": True})
        pin_inputs.append({"presented_fingerprint": presented,
                           "require_pinned": True,
                           "expected_fingerprint": "aabbcc",
                           "pinned_fingerprint": "9999"})
    pin_inputs.append({"host": "h", "port": 22,
                       "presented_fingerprint": "ABCDEF0123",
                       "pinned_fingerprint": ""})
    add("pin_check", pin_inputs)

    entries = [{"host": "198.51.100.7", "port": 22, "fingerprint": "aa"},
               {"host": "198.51.100.7", "port": 16789, "fingerprint": "bb"},
               {"host": "203.0.113.9", "port": 22, "fingerprint": "cc"}]
    add("drop_pin", [
        {"host": "198.51.100.7", "port": 22, "entries": entries},
        {"host": "198.51.100.7", "port": 16789, "entries": entries},
        {"host": "198.51.100.7", "port": 2222, "entries": entries},
        {"host": "198.51.100.7", "port": 22, "entries": []},
        {"host": "198.51.100.7", "port": 22},
        {"host": "198.51.100.7", "entries": entries},
        {"host": "", "port": 22, "entries": [{"host": "", "port": 22}]},
        {"host": "198.51.100.7", "port": 22,
         "entries": entries + [entries[0]]},
    ])

    add("require_pinned_env", [
        {"env_value": v, "has_expected": h}
        for v in [None, "", "1", "true", "TRUE", " yes ", "on", "0",
                  "false", "off", "2", "enabled"]
        for h in (True, False)])

    add("ssh_ports_to_try", [
        {}, {"recorded_port": None}, {"recorded_port": ""},
        {"recorded_port": "  "}, {"recorded_port": 22},
        {"recorded_port": 16789}, {"recorded_port": 2222},
        {"recorded_port": "2222"}, {"recorded_port": " 2222 "},
        {"recorded_port": "+2222"}, {"recorded_port": "02222"},
        {"recorded_port": "16_789"}, {"recorded_port": 0},
        {"recorded_port": 65535}, {"recorded_port": 65536},
        {"recorded_port": -1}, {"recorded_port": True},
        {"recorded_port": 22.0}, {"recorded_port": "22.0"},
        {"recorded_port": "bogus"}, {"recorded_port": "22x"},
        {"recorded_port": 2222, "default_port": 2200},
        {"recorded_port": 22, "default_port": 22},
        {"default_port": 22},
    ])

    protected_ips = ["198.51.100.7", "203.0.113.9"]
    add("protected_dd_target", [
        {"public_ip": ip, "protected_env": env, "import_time_ips": imp}
        for ip in ["198.51.100.7", " 198.51.100.7 ", "192.0.2.55", "", None]
        for env, imp in [
            ("", []), (None, []), ("none", []), ("NONE", []),
            (" none ", []), ("198.51.100.7,203.0.113.9", []),
            ("198.51.100.7, 203.0.113.9,", []), ("none,198.51.100.7", []),
            ("", protected_ips), ("none", protected_ips),
            ("203.0.113.9", ["198.51.100.7"]),
        ]])

    passwords = [None, "", "Abc-123", "550e8400-e29b-41d4-a716-446655440000",
                 "550E8400-E29B-41D4-A716-446655440000", "a", "abc",
                 "ABC123", "p@ss.w0rd_%^=+,/xyz", "has space", "semi;colon",
                 "quote'x", 'dquote"x', "dollar$x", "back\\slash",
                 "pipe|x", "amp&x", "lt<x", "gt>x", "paren(x)", "brace{x}",
                 "bracket[x]", "bang!x", "hash#x", "star*x", "quest?x",
                 "tilde~x", "colon:x", "tab\tx", "new\nline", "ctrl\x01x",
                 "del\x7fx", "café-123", "under_score-1.2"]
    add("dd_password_ok", [
        {"password": pw, "disable_password_login": d,
         "user_keys_present": k}
        for pw in passwords
        for d, k in [(True, 0), (True, 1), (False, 0), (False, 2)]])

    add("validate_public_key", public_key_cases())

    add("sftp_arch", [{"arch_or_shape": v} for v in [
        None, "", " ", "arm64", "aarch64", "ARM", " amd64 ", "x86_64",
        "x86-64", "x64", "x86", "amd", "VM.Standard.A1.Flex",
        "VM.Standard.E2.1.Micro", "VM.Standard.E3.Flex", "VM.Standard.E4.Flex",
        "VM.Standard.E5.Flex", "VM.Optimized3.Flex", "VM.Standard3.Flex",
        "BM.Standard.E2.64", "a1", "E2", "E22", "XE2", "E2X", "OPTIMIZED",
        "unknown-shape", "VM.Standard.A1.E2", "flex", "arm64x",
    ]])

    def rule(protocol="6", source="0.0.0.0/0", rng="missing"):
        r = {"protocol": protocol, "source": source}
        if rng != "missing":
            r["tcp-options"] = {"destination-port-range": rng}
        return r

    rule_cases = []
    for protocol in ["6", "all", "17", "1", "", None, 6, 6.0, 17, True]:
        rule_cases.append({"rule": rule(protocol), "port": 16789})
    for source in ["0.0.0.0/0", "0.0.0.0", "10.0.0.0/8", "", None,
                   "::/0", "0.0.0.0/1"]:
        rule_cases.append({"rule": rule(source=source), "port": 16789})
    for rng in [None, {}, {"min": 16789, "max": 16789},
                {"min": 1, "max": 65535}, {"min": 0, "max": 65535},
                {"min": 16790, "max": 20000}, {"min": 10000, "max": 16788},
                {"min": 16789}, {"max": 16789}, {"min": "16789", "max": "16789"},
                {"min": None, "max": 16789}, {"min": "x", "max": 16789},
                {"min": True, "max": 65535}, {"min": 16789.9, "max": 16789.9},
                {"min": 20000, "max": 10000}]:
        rule_cases.append({"rule": rule(rng=rng), "port": 16789})
    rule_cases.append({"rule": rule(protocol="all",
                                    rng={"min": 22, "max": 22}), "port": 16789})
    rule_cases.append({"rule": rule(), "port": 22})
    rule_cases.append({"rule": rule(rng={"min": 22, "max": 22}), "port": 22})
    add("sftp_rule_allows_port", rule_cases)


    allowlist_cases = []
    clients = ["203.0.113.9", "198.51.100.7", "10.1.2.3", "192.168.1.5",
               "::1", "2001:db8::1", "fe80::1%eth0", "not-an-ip", "",
               "010.0.0.1", "1.2.3", "203.0.113.256"]
    lists = [[], ["0.0.0.0/0"], ["203.0.113.0/24"], ["203.0.113.9"],
             ["203.0.113.9/32"], ["10.0.0.0/8"], ["192.168.1.0/24"],
             ["::/0"], ["::1/128"], ["2001:db8::/32"], ["fe80::/10"],
             ["bogus", "203.0.113.0/24"], ["bogus", "also-bad"],
             ["203.0.113.99/24"], ["203.0.113.0/255.255.255.0"],
             ["203.0.113.0/33"], ["203.0.113.0/-1"], ["2001:db8::/129"]]
    for client in clients:
        for lst in lists:
            allowlist_cases.append({"client_ip": client, "allowlist": lst})
    add("tftp_allowlist", allowlist_cases)

    now = "2026-12-29T20:00:00Z"
    add("tftp_expired", [
        {"enabled": e, "expires_at": exp, "now_iso": now,
         "auto_off_minutes": m}
        for e, exp in [
            (False, None), (False, "2026-12-29T19:00:00Z"),
            (True, None), (True, ""), (True, "garbage"),
            (True, "2026-12-29T19:59:59Z"), (True, "2026-12-29T20:00:00Z"),
            (True, "2026-12-29T20:00:01Z"), (True, "2026-12-29T20:30:00Z"),
            (True, "2026-12-29T21:00:00+01:00"),
            (True, "2026-12-29 20:30:00"),
            (True, "2026-12-29T20:30:00.500000Z"),
            (True, "2026-13-01T00:00:00Z"), (True, "2026-02-30T00:00:00Z"),
        ]
        for m in [None, 30, 30.0, 5, 480, 4, 481, 0, True, "30"]])

    rsa_line = _key_line("ssh-rsa", ["ssh-rsa", _mpint_bytes(65537),
                                     _mpint_bytes((1 << 2046) + 12345)])
    ed_line = _key_line("ssh-ed25519", ["ssh-ed25519", bytes(range(1, 33))])
    add("console_rsa_key_ok", [{"key_text": v} for v in [
        None, "", "   ", rsa_line, "  " + rsa_line + "  ", ed_line,
        "ssh-rsa", "ssh-rsa garbage", "ssh-rsa AAAA comment",
        "ssh-ed25519 AAAA", "ecdsa-sha2-nistp256 AAAA", "SSH-RSA AAAA",
        "ssh-rsa\tAAAA", "xssh-rsa AAAA",
    ]])

    add("cert_domain_ok", [{"domain": v} for v in [
        None, "", "example.com", "a", "a.b", "sub.example.co.uk",
        "EXAMPLE.COM", "a..b", "a.-b", "-example.com", "example.com-",
        ".example.com", "example.com.", "exa mple.com", "example/com",
        "example\\com", "../etc", "exam_ple.com", "example.com:443",
        "a" * 253, "a" * 254, "a" * 63 + ".com", "éxample.com",
        "example..com", "0example.com", "example.c0m",
    ]])

    cert_base = {"cert_present": True, "parse_ok": True,
                 "acme_enabled": True, "domain": "example.com",
                 "source": "acme.sh", "issuer": "CN=Test CA",
                 "not_before_iso": "2026-12-01T00:00:00Z",
                 "now_iso": "2026-12-29T00:00:00Z"}
    cert_cases = [
        {**cert_base, "not_after_iso": na} for na in [
            "2027-03-01T00:00:00Z", "2027-01-05T00:00:00Z",
            "2027-01-04T23:59:59Z", "2026-12-29T00:00:00Z",
            "2026-12-28T23:59:59Z", "2026-12-29T00:59:59Z",
            "2026-12-29T01:00:00Z", "2027-01-05T01:00:00+01:00",
        ]]
    cert_cases += [
        {**cert_base, "cert_present": False,
         "not_after_iso": "2027-03-01T00:00:00Z"},
        {**cert_base, "parse_ok": False,
         "not_after_iso": "2027-03-01T00:00:00Z"},
        {**cert_base, "acme_enabled": False, "source": "nginx",
         "not_after_iso": "2027-03-01T00:00:00Z"},
        {**cert_base, "source": "certbot", "issuer": None,
         "not_after_iso": "2026-12-30T00:00:00Z"},
        {**cert_base, "source": "lego",
         "not_before_iso": "2026-12-01T08:00:00+08:00",
         "not_after_iso": "2027-03-01T08:00:00+08:00"},
    ]
    add("cert_status", cert_cases)
    return cases


ERROR_CASES = [
    ("not json", None),
    (json.dumps({"schema_version": 2, "op": "pin_check", "input": {}}), None),
    (json.dumps({"schema_version": 1, "op": "nope", "input": {}}), None),
    (json.dumps({"schema_version": 1, "op": "pin_check",
                 "input": {"evil": 1}}), None),
    (json.dumps({"schema_version": 1, "op": "pin_check",
                 "input": {"port": "22"}}), None),
    (json.dumps({"schema_version": 1, "op": "pin_check", "input": {}}),
     "extra_field_placeholder"),  # replaced below with a real extra field
    # A rejected dd_password_ok call must not echo the password anywhere.
    (json.dumps({"schema_version": 1, "op": "dd_password_ok",
                 "input": {"password": "Sup3r-Secret-Value", "evil": 1}}),
     "Sup3r-Secret-Value"),
]
ERROR_CASES[5] = (
    json.dumps({"schema_version": 1, "op": "pin_check", "input": {},
                "extra": 1}), None)


def ensure_binary():
    if os.path.isfile(BIN):
        return
    subprocess.run(["cargo", "build"], cwd=ROOT, check=True)


def main():
    ensure_binary()
    cases = all_cases()
    bad = 0
    per_op = {}
    for op, inp in cases:
        per_op[op] = per_op.get(op, 0) + 1
        expected = REFERENCE[op](inp)
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp})
        proc = subprocess.run([BIN], input=payload, capture_output=True,
                              text=True)
        try:
            envelope = json.loads(proc.stdout)
        except ValueError:
            envelope = None
        got = envelope.get("result") if envelope else None
        if (proc.returncode != 0 or not envelope or envelope.get("ok") is not True
                or envelope.get("schema_version") != 1
                or envelope.get("op") != op or got != expected):
            bad += 1
            if bad <= 10:
                print(f"MISMATCH {op} input={inp!r}\n  rust={got!r} "
                      f"rc={proc.returncode} stderr={proc.stderr.strip()!r}\n"
                      f"  py  ={expected!r}")
    # Error envelope: exit 2, ok:false, no secret echo.
    err_bad = 0
    for payload, secret in ERROR_CASES:
        proc = subprocess.run([BIN], input=payload, capture_output=True,
                              text=True)
        try:
            envelope = json.loads(proc.stdout)
        except ValueError:
            envelope = {}
        if (proc.returncode != 2 or envelope.get("ok") is not False
                or envelope.get("schema_version") != 1
                or (secret and secret in proc.stdout + proc.stderr)):
            err_bad += 1
            print(f"ERROR-CASE FAIL rc={proc.returncode} out={proc.stdout!r}")
    # 1MiB cap.
    proc = subprocess.run([BIN], input=" " * (1024 * 1024 + 1),
                          capture_output=True, text=True)
    if proc.returncode != 2:
        err_bad += 1
        print(f"ERROR-CASE FAIL oversized rc={proc.returncode}")
    total_err = len(ERROR_CASES) + 1
    print("per-op cases:", " ".join(f"{k}={per_op[k]}" for k in REFERENCE))
    print(f"differential {len(cases) - bad}/{len(cases)} passed; "
          f"error envelope {total_err - err_bad}/{total_err} passed")
    return 1 if bad or err_bad else 0


if __name__ == "__main__":
    sys.exit(main())
