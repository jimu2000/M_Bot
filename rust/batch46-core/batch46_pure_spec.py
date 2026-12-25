#!/usr/bin/env python3
"""batch46 pure spec — web/config pure logic (VERSION 3.42).

Mirror of the leader's spec (2026-12-25). Synthetic profile/OCID/fake
secret only. Shadow pool: not deployed, not hooked into execution.
Env dict keys / output keys are reconstruction assumptions (see SPEC.md).
"""

PLACEHOLDER = "ocid1.tenancy.oc1..xxxxxxxx"
DEFAULT_REGION = "ap-singapore-1"
SECRET_PREFIX = "MBOT_WEB_SECRET="
COMPARTMENT_PREFIX = "MBOT_COMPARTMENT_"
LEGACY_REGIONS = {"ACCOUNT2": "us-sanjose-1", "ACCOUNT3": "us-chicago-1"}
REGION_LABELS = {
    "ap-singapore-1": "新加坡",
    "ap-seoul-1": "首尔",
    "us-sanjose-1": "圣何塞",
    "us-chicago-1": "芝加哥",
}


def _dict(v):
    return v if isinstance(v, dict) else {}


def _str(v):
    return v if isinstance(v, str) else str(v)


def env_defaults(env):
    env = _dict(env)
    trusted_raw = env.get("MBOT_TRUSTED_PROXIES") or "127.0.0.1,::1"
    trusted = [p.strip() for p in _str(trusted_raw).split(",") if p.strip()]
    matomo_url = _str(env.get("MBOT_MATOMO_URL") or "").rstrip("/")
    if matomo_url:
        matomo_url += "/"
    return {
        "admin_user": env.get("MBOT_ADMIN_USER") or "admin",
        "admin_note": env.get("MBOT_ADMIN_NOTE") or "",
        "admin_password_hash": env.get("MBOT_ADMIN_PASSWORD_HASH") or "",
        "clarity_id": env.get("MBOT_CLARITY_ID") or "",
        "matomo_site_id": env.get("MBOT_MATOMO_SITE_ID") or "",
        "minilytics_id": env.get("MBOT_MINILYTICS_ID") or "",
        "panel_name": env.get("MBOT_PANEL_NAME") or "",
        "csrf_enabled": env.get("MBOT_CSRF_ENABLED", "1") != "0",
        "captcha_enabled": env.get("MBOT_CAPTCHA_ENABLED") == "1",
        "scheduler_enabled": env.get("MBOT_SCHEDULER_ENABLED") == "1",
        "trusted_proxies": trusted,
        "matomo_url": matomo_url,
        "panel_url": _str(env.get("MBOT_PANEL_URL") or "").rstrip("/"),
    }


def _secret_value(stripped_line):
    return stripped_line[len(SECRET_PREFIX):].strip().strip("\"'")


def read_secret(lines):
    if not isinstance(lines, list):
        return ""
    for line in lines:
        if not isinstance(line, str):
            continue
        s = line.strip()
        if s.startswith(SECRET_PREFIX):
            value = _secret_value(s)
            if value:
                return value
    return ""


def persist_secret(lines, secret, exists):
    if not exists:
        return [False, lines]
    lines = lines if isinstance(lines, list) else []
    out = []
    replaced = False
    for line in lines:
        if isinstance(line, str) and line.strip().startswith(SECRET_PREFIX):
            if _secret_value(line.strip()):
                return [False, lines]
            if not replaced:
                out.append(f"{SECRET_PREFIX}{secret}")
                replaced = True
            # subsequent empty-value lines are dropped
            continue
        out.append(line)
    if not replaced:
        out.append(f"{SECRET_PREFIX}{secret}")
    return [True, out]


def resolve_compartment(name, file_profiles, env_value):
    if env_value and env_value != PLACEHOLDER:
        return env_value
    prof = _dict(file_profiles).get(name) if isinstance(name, str) else None
    if isinstance(prof, dict):
        return prof.get("tenancy") or ""
    return ""


def env_compartments(lines):
    if lines is None:
        return None
    result = {}
    if not isinstance(lines, list):
        return result
    for line in lines:
        if not isinstance(line, str):
            continue
        s = line.strip()
        if s.startswith(COMPARTMENT_PREFIX) and "=" in s:
            name, _, value = s[len(COMPARTMENT_PREFIX):].partition("=")
            value = value.strip().strip("\"'")
            if name and value:
                result[name] = value
    return result


def env_compartments_fallback(env):
    result = {}
    for key, value in _dict(env).items():
        if isinstance(key, str) and key.startswith(COMPARTMENT_PREFIX) and value:
            result[key[len(COMPARTMENT_PREFIX):]] = value
    return result


def _profile_region(profiles, name):
    prof = _dict(profiles).get(name) if isinstance(name, str) else None
    if isinstance(prof, dict):
        return prof.get("region")
    return None


def effective_default_profile(profiles):
    profiles = _dict(profiles)
    if not profiles:
        return ""
    if "DEFAULT" in profiles:
        return "DEFAULT"
    for name in sorted(profiles):
        if _profile_region(profiles, name) == DEFAULT_REGION:
            return name
    return sorted(profiles)[0]


def build_profiles(file_profiles, env_comp):
    file_profiles = _dict(file_profiles)
    env_comp = _dict(env_comp)

    def resolve(name):
        return resolve_compartment(name, file_profiles, env_comp.get(name))

    def region_for(name):
        return (_profile_region(file_profiles, name)
                or LEGACY_REGIONS.get(name) or DEFAULT_REGION)

    result = {}
    env_default = env_comp.get("DEFAULT")
    if "DEFAULT" in file_profiles or (env_default
                                      and env_default != PLACEHOLDER):
        result["DEFAULT"] = {
            "region": _profile_region(file_profiles, "DEFAULT")
            or DEFAULT_REGION,
            "compartment_id": resolve("DEFAULT") or PLACEHOLDER,
        }
    for name in sorted(env_comp):
        if name == "DEFAULT":
            continue
        compartment = resolve(name)
        if not compartment:
            continue
        result[name] = {"region": region_for(name),
                        "compartment_id": compartment}
    for name in sorted(file_profiles):
        if name in result:
            continue
        compartment = resolve(name)
        if not compartment:
            continue
        result[name] = {"region": region_for(name),
                        "compartment_id": compartment}
    if not result:
        result["DEFAULT"] = {"region": DEFAULT_REGION,
                             "compartment_id": PLACEHOLDER}
    return result


def profile_config(profiles, profile, default):
    profiles = _dict(profiles)
    name = profile or default
    if isinstance(name, str) and name in profiles:
        return [True, profiles[name]]
    return [False,
            f"未知 profile：{name}（已配置：{', '.join(profiles)}）"]


def region_label(region):
    if isinstance(region, str):
        return REGION_LABELS.get(region, region)
    return region


def profile_needs_suffix(profiles, name):
    profiles = _dict(profiles)
    if not isinstance(name, str) or name not in profiles:
        return False
    region = _profile_region(profiles, name)
    for other in profiles:
        if _profile_region(profiles, other) == region:
            return other != name
    return False


def profile_display_name(profiles, name, count):
    label = region_label(_profile_region(profiles, name))
    text = _str(label)
    if profile_needs_suffix(profiles, name):
        text += f"·{name}"
    if isinstance(count, (int, float)) and not isinstance(count, bool) \
            and count > 1:
        text += f"（{count} 个区）"
    return text


def web_config_constants():
    return {
        "host": "127.0.0.1",
        "port": 9527,
        "lockout_threshold": 5,
        "lockout_base_minutes": 1,
        "lockout_max_minutes": 30,
        "session_hours": 12,
        "remember_days": 30,
        "cookie_name": "mbot_session",
        "default_region": DEFAULT_REGION,
        "placeholder": PLACEHOLDER,
        "legacy_regions": dict(LEGACY_REGIONS),
        "region_labels": dict(REGION_LABELS),
    }


def dispatch(op, inp):
    g = lambda k: inp.get(k)
    if op == "env_defaults":
        return env_defaults(g("env"))
    if op == "read_secret":
        return read_secret(g("lines"))
    if op == "persist_secret":
        return persist_secret(g("lines"), g("secret"), g("exists"))
    if op == "resolve_compartment":
        return resolve_compartment(g("name"), g("file_profiles"),
                                   g("env_value"))
    if op == "env_compartments":
        return env_compartments(g("lines"))
    if op == "env_compartments_fallback":
        return env_compartments_fallback(g("env"))
    if op == "effective_default_profile":
        return effective_default_profile(g("profiles"))
    if op == "build_profiles":
        return build_profiles(g("file_profiles"), g("env_compartments"))
    if op == "profile_config":
        return profile_config(g("profiles"), g("profile"), g("default"))
    if op == "region_label":
        return region_label(g("region"))
    if op == "profile_needs_suffix":
        return profile_needs_suffix(g("profiles"), g("name"))
    if op == "profile_display_name":
        return profile_display_name(g("profiles"), g("name"), g("count"))
    if op == "web_config_constants":
        return web_config_constants()
    raise KeyError(op)
