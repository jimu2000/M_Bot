#!/usr/bin/env python3
"""Reconstructed pure-logic spec: config (VERSION 3.42).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
Fixtures use fake OCIDs only.
"""
import re

PLACEHOLDER = "ocid1.tenancy.oc1..xxxxxxxx"
REGION_LABELS = {
    "ap-singapore-1": "新加坡",
    "ap-seoul-1": "首尔",
    "us-sanjose-1": "圣何塞",
    "us-chicago-1": "芝加哥",
}
_SAFE_RE = re.compile(r"[A-Za-z0-9_@%+=:,./-]+")


def _d(v):
    return v if isinstance(v, dict) else {}


def _get(profiles, name):
    profiles = _d(profiles)
    if isinstance(name, str) and name in profiles:
        return profiles[name]
    return None


def region_label(code):
    if isinstance(code, str) and code in REGION_LABELS:
        return REGION_LABELS[code]
    return code


def resolve_compartment(profile, file_profiles, env_value):
    if env_value and env_value != PLACEHOLDER:
        return env_value
    cfg = _d(_get(file_profiles, profile))
    return cfg.get("tenancy") or ""


def parse_env_compartments(lines):
    out = {}
    if not isinstance(lines, list):
        return out
    prefix = "MBOT_COMPARTMENT_"
    for raw in lines:
        line = str(raw).strip()
        if not line.startswith(prefix) or "=" not in line:
            continue
        name, _, value = line[len(prefix):].partition("=")
        value = value.strip().strip("\"'")
        if name and value:
            out[name] = value
    return out


def effective_default_profile(profiles):
    profiles = _d(profiles)
    if not profiles:
        return ""
    if "DEFAULT" in profiles:
        return "DEFAULT"
    sg = [n for n, c in profiles.items()
          if _d(c).get("region") == "ap-singapore-1"]
    if sg:
        return sorted(sg)[0]
    return sorted(profiles)[0]


def quote_env_value(value):
    text = str(value)
    if not text:
        return "''"
    if _SAFE_RE.fullmatch(text):
        return text
    return "'" + text.replace("'", "'\"'\"'") + "'"


def profile_needs_suffix(name, profiles):
    profiles = _d(profiles)
    region = _d(_get(profiles, name)).get("region")
    for other, cfg in profiles.items():
        if _d(cfg).get("region") == region:
            return other != name
    return False


def _display_name(name, profiles, region_count, list_style):
    region = _d(_get(profiles, name)).get("region")
    text = f"{region_label(region)}"
    if profile_needs_suffix(name, profiles):
        text += f"·{name}"
    if (isinstance(region_count, (int, float))
            and not isinstance(region_count, bool)
            and region_count and region_count > 1):
        if list_style:
            text += f"、{region_count} 个区"
        else:
            text += f"（{region_count} 个区）"
    return text


def profile_display_name(name, profiles, region_count):
    return _display_name(name, profiles, region_count, False)


def profile_display_name_list(name, profiles, region_count):
    return _display_name(name, profiles, region_count, True)


def pick_subnet(subnets):
    if not isinstance(subnets, list):
        return None
    avail = [s for s in subnets
             if isinstance(s, dict)
             and s.get("lifecycle-state") == "AVAILABLE"]
    if not avail:
        return None
    for s in avail:
        if "public" in str(s.get("display-name") or "").lower():
            return s
    if len(avail) == 1:
        return avail[0]
    return None


def is_allowed(user_id, allowed):
    if not allowed:
        return False
    try:
        return user_id in allowed
    except TypeError:
        return False


def get_profile_config(profile, profiles, default_profile):
    profiles = _d(profiles)
    name = profile or default_profile
    if isinstance(name, str) and name in profiles:
        return profiles[name]
    return f"未知 profile：{name}（已配置：{', '.join(profiles)}）"


def dispatch(op, inp):
    inp = _d(inp)
    if op == "resolve_compartment":
        return resolve_compartment(inp.get("profile"),
                                   inp.get("file_profiles"),
                                   inp.get("env_value"))
    if op == "parse_env_compartments":
        return parse_env_compartments(inp.get("lines"))
    if op == "effective_default_profile":
        return effective_default_profile(inp.get("profiles"))
    if op == "quote_env_value":
        return quote_env_value(inp.get("value"))
    if op == "profile_needs_suffix":
        return profile_needs_suffix(inp.get("name"), inp.get("profiles"))
    if op == "profile_display_name":
        return profile_display_name(inp.get("name"), inp.get("profiles"),
                                    inp.get("region_count"))
    if op == "profile_display_name_list":
        return profile_display_name_list(inp.get("name"),
                                         inp.get("profiles"),
                                         inp.get("region_count"))
    if op == "pick_subnet":
        return pick_subnet(inp.get("subnets"))
    if op == "is_allowed":
        return is_allowed(inp.get("user_id"), inp.get("allowed"))
    if op == "get_profile_config":
        return get_profile_config(inp.get("profile"), inp.get("profiles"),
                                  inp.get("default_profile"))
    raise ValueError(f"unknown op {op}")
