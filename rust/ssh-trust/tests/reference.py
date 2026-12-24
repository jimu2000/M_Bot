#!/usr/bin/env python3
"""Python reference for ssh-trust, mirroring oci/dd_init.py semantics:
_normalize_fingerprint / _pin_host_key / _drop_host_key /
_require_pinned_fingerprint / validate_ssh_public_key / _format_fingerprint.
"""
import base64
import re

_SSH_KEY_RE = re.compile(
    r"^(ssh-rsa|ssh-ed25519|ecdsa-sha2-nistp256|ecdsa-sha2-nistp384"
    r"|ecdsa-sha2-nistp521|sk-ssh-ed25519@openssh\.com"
    r"|sk-ecdsa-sha2-nistp256@openssh\.com)"
    r"[ \t]+([A-Za-z0-9+/]{16,}={0,2})"
    r"(?:[ \t]+([^\x00-\x1f\x7f]+))?$")


def _norm(fp):
    if fp is None:
        return ""
    return str(fp).replace(":", "").replace(" ", "").lower()


def _fmt(fp):
    n = _norm(fp)
    return ":".join(n[i:i + 2] for i in range(0, len(n), 2))


def _validate_key(raw):
    key = (raw or "").strip()
    if not key:
        return False, "empty", None
    m = _SSH_KEY_RE.match(key)
    if m is None:
        # key_type reported when a whitelisted type prefix is present
        kt = None
        for t in ("sk-ssh-ed25519@openssh.com",
                  "sk-ecdsa-sha2-nistp256@openssh.com",
                  "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384",
                  "ecdsa-sha2-nistp521", "ssh-ed25519", "ssh-rsa"):
            if key.startswith(t) and key[len(t):len(t) + 1] in (" ", "\t"):
                kt = t
                break
        return False, "bad_format", kt
    blob = m.group(2)
    try:
        decoded = base64.b64decode(blob + "=" * (-len(blob) % 4),
                                   validate=True)
    except Exception:
        return False, "bad_base64", m.group(1)
    if len(decoded) < 4:
        return False, "too_short", m.group(1)
    return True, "ok", m.group(1)


def decide(inp):
    op = inp.get("op", "pin_check")
    out = {"schema_version": 1, "ok": True, "op": op}
    if op == "pin_check":
        host, port = inp.get("host", ""), inp.get("port", 22)
        presented = _norm(inp.get("presented_fingerprint", ""))
        expected = inp.get("expected_fingerprint")
        pinned = inp.get("pinned_fingerprint")
        pinned_norm = _norm(pinned) if pinned is not None else None
        if inp.get("require_pinned", False) and expected is None:
            decision, reason, action, nxt = \
                "reject", "require_pinned_missing", "keep", pinned_norm
        elif not presented:
            decision, reason, action, nxt = \
                "reject", "missing_fingerprint", "keep", pinned_norm
        elif expected is not None:
            if presented == _norm(expected):
                decision, reason, action, nxt = \
                    "accept", "expected_match", "keep", pinned_norm
            else:
                decision, reason, action, nxt = \
                    "reject", "expected_mismatch", "keep", pinned_norm
        elif not inp.get("store_present", True):
            decision, reason, action, nxt = "accept", "no_store", "none", None
        elif pinned is None:
            decision, reason, action, nxt = \
                "accept", "first_pin", "pin", presented
        elif pinned_norm == presented:
            decision, reason, action, nxt = \
                "accept", "pinned_match", "keep", presented
        else:
            decision, reason, action, nxt = \
                "reject", "pinned_changed", "keep", pinned_norm
        out.update(decision=decision, reason_code=reason,
                   label=f"{host}:{port}", fingerprint=presented,
                   fingerprint_display=_fmt(presented), pin_action=action,
                   next_pinned=nxt)
    elif op == "drop_pin":
        host, port = inp.get("host", ""), inp.get("port", 22)
        entries = inp.get("entries") or []
        remaining = [e for e in entries
                     if not (e.get("host", "") == host
                             and e.get("port", 22) == port)]
        dropped = len(remaining) != len(entries)
        out.update(decision="drop" if dropped else "noop",
                   reason_code="dropped" if dropped else "not_found",
                   label=f"{host}:{port}", dropped=dropped,
                   remaining_entries=remaining)
    elif op == "require_pinned_env":
        require = (inp.get("env_value") or "").strip().lower() in (
            "1", "true", "yes", "on")
        out.update(decision="require" if require else "allow_tofu",
                   reason_code="env_on" if require else "env_off",
                   require_pinned=require)
    elif op == "validate_public_key":
        raw = inp.get("public_key", "")
        valid, reason, kt = _validate_key(raw)
        out.update(decision="accept" if valid else "reject",
                   reason_code=reason, valid=valid, key_type=kt,
                   normalized_key=raw.strip() if valid else None)
    elif op == "format_fingerprint":
        fp = inp.get("fingerprint", "")
        n = _norm(fp)
        out.update(decision="format",
                   reason_code="empty" if not n else "ok",
                   fingerprint=n, fingerprint_display=_fmt(fp))
    return out
