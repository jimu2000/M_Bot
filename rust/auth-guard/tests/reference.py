#!/usr/bin/env python3
"""Python reference for auth-guard, mirroring web/auth.py semantics."""


def _keys(scope, username, ip):
    if scope == "reauth":
        keys = [f"__reauth__:{username or ''}"]
        if ip:
            keys.append(f"__reauth__:ip:{ip}")
    else:
        keys = [username or ""]
        if ip:
            keys.append(f"__ip__:{ip}")
    return keys


def _remaining(user_state, ip_state, ip, now):
    remaining = 0
    states = [user_state] + ([ip_state] if ip else [])
    for s in states:
        if s:
            remaining = max(remaining, int(s["locked_until"] - now))
    return max(0, remaining)


def _failure_one(state, now, threshold, base, cap):
    s = dict(state) if state else {"failures": 0, "locked_until": 0.0,
                                    "lock_level": 0}
    if s["locked_until"] > now:
        return state, 0.0
    s["failures"] += 1
    minutes = 0.0
    if s["failures"] >= threshold:
        minutes = min(base * (2 ** s["lock_level"]), cap)
        s["locked_until"] = now + minutes * 60
        s["lock_level"] += 1
        s["failures"] = 0
    return s, float(minutes)


def decide(inp):
    now = inp["now"]
    op = inp.get("op", "guard_check")
    out = {"schema_version": 1, "ok": True, "op": op}
    if op == "session_check":
        if not inp.get("token_present", False):
            valid, reason, delete = False, "no_token", False
        elif not inp.get("session_exists", False):
            valid, reason, delete = False, "not_found", False
        elif inp.get("session_expires", 0.0) <= now:
            valid, reason, delete = False, "expired", True
        elif (inp.get("session_password_version", 0)
              != inp.get("current_password_version", 0)):
            valid, reason, delete = False, "password_version_mismatch", True
        else:
            valid, reason, delete = True, "valid", False
        out.update(valid=valid, reason_code=reason, delete_session=delete,
                   username=inp.get("session_username", "") if valid else None)
        return out
    if op == "session_ttl":
        remember = inp.get("remember_me", False)
        ttl = (int(inp.get("remember_me_days", 30.0) * 24 * 3600) if remember
               else int(inp.get("session_expire_hours", 12.0) * 3600))
        out.update(ttl_seconds=ttl, expires_at=now + ttl,
                   remember_me=remember)
        return out

    scope = inp.get("scope", "login")
    username = inp.get("username", "")
    ip = inp.get("ip")
    user_state, ip_state = inp.get("user_state"), inp.get("ip_state")
    threshold = inp.get("threshold", 5)
    base = inp.get("base_minutes", 1.0)
    cap = inp.get("max_minutes", 30.0)
    out["keys"] = _keys(scope, username, ip)
    if op == "guard_failure":
        next_user, um = _failure_one(user_state, now, threshold, base, cap)
        if ip:
            next_ip, im = _failure_one(ip_state, now, threshold, base, cap)
        else:
            next_ip, im = ip_state, 0.0
        if um > 0 or im > 0:
            reason = "locked_now"
        elif (user_state and user_state["locked_until"] > now
              and (not ip or (ip_state and ip_state["locked_until"] > now))):
            reason = "already_locked_not_counted"
        else:
            reason = "failure_recorded"
        lock_minutes = max(um, im)
    elif op == "guard_success":
        next_user = None
        next_ip = None if scope == "reauth" else ip_state
        reason, lock_minutes = "cleared", 0.0
    else:
        next_user, next_ip = user_state, ip_state
        reason, lock_minutes = "check", 0.0
    remaining = _remaining(next_user, next_ip, ip, now)
    out.update(locked=remaining > 0, remaining_seconds=remaining,
               reason_code=reason, lock_minutes_applied=float(lock_minutes),
               next_state={"user_state": next_user, "ip_state": next_ip})
    return out
