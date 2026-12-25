#!/usr/bin/env python3
"""Batch102 pure-logic spec: handlers_client middle2 (VERSION 3.52, zh).

OCI profile write/prepare pure logic. Synthetic profiles only;
credentials as presence only (pass_phrase / cf_token / cf_key / cf_email
never echoed), private key as first-line type only. Filesystem effects
are represented as calls/markers; content lines are inputs.
"""
import copy

REQUIRED_KEYS = ["user", "fingerprint", "tenancy", "region", "key_file"]
ALLOWED_KEYS = REQUIRED_KEYS + ["pass_phrase", "compartment",
                                "compartment_id", "security_token_file"]
DEFAULT_TARGET = "~/.oci/config"
LEGACY_PATH = "./oci_config"
SDK_PATH = "/root/.oci/config"
THREE_PATHS = [DEFAULT_TARGET, SDK_PATH, LEGACY_PATH]
DEFAULT_HOME = "~/.oci"


def _s(v):
    return v if isinstance(v, str) else ""


def _truthy(v):
    return bool(v)


def _present(v):
    """Credential presence: bool, {'present': bool}, or non-empty string."""
    if isinstance(v, dict):
        return bool(v.get("present"))
    if isinstance(v, str):
        return bool(v.strip())
    return bool(v)


def _profile_ok(name):
    if not name or not name[0].isascii() or not name[0].isalnum():
        return False
    return all(c.isascii() and (c.isalnum() or c in "_.-") for c in name)


def _normpath(p):
    """Lexical POSIX normpath (no filesystem, ~ kept as a component)."""
    p = _s(p)
    absolute = p.startswith("/")
    parts = []
    for comp in p.split("/"):
        if comp in ("", "."):
            continue
        if comp == "..":
            if parts and parts[-1] != "..":
                parts.pop()
            elif not absolute:
                parts.append(comp)
        else:
            parts.append(comp)
    out = ("/" if absolute else "") + "/".join(parts)
    if not out:
        out = "/" if absolute else "."
    return out


def _abspath(p, cwd=""):
    p = _s(p)
    if not p.startswith("/") and cwd:
        p = cwd.rstrip("/") + "/" + p
    return _normpath(p)


def _err_stage(inp):
    stage = inp.get("error_stage")
    if isinstance(stage, str) and stage:
        return stage
    if inp.get("error"):
        return "other"
    return None


def _fields(inp):
    f = inp.get("fields")
    return copy.deepcopy(f) if isinstance(f, dict) else {}


def _field_str(fields, key):
    v = fields.get(key)
    return v.strip() if isinstance(v, str) else ""


def _render_fields(fields):
    """Fields for output: pass_phrase reduced to presence."""
    out = {}
    for k, v in fields.items():
        if k == "pass_phrase":
            out[k] = {"present": _present(v)}
        else:
            out[k] = copy.deepcopy(v)
    return out


def _cfg_profiles(cfg):
    if isinstance(cfg, dict) and isinstance(cfg.get("profiles"), list):
        return [p for p in cfg["profiles"] if isinstance(p, str)]
    return []


# --- naming / existence ---------------------------------------------------
def free_profile_name(inp):
    base = _s(inp.get("base") or inp.get("profile"))
    taken_raw = inp.get("taken")
    taken = set()
    if isinstance(taken_raw, list):
        taken = {t for t in taken_raw if isinstance(t, str)}
    elif isinstance(taken_raw, dict):
        taken = set(taken_raw.keys())
    name = None
    # candidate search starts at base_2 (spec: n2起)
    if _profile_ok(base + "_2"):
        n = 2
        while f"{base}_{n}" in taken:
            n += 1
        name = f"{base}_{n}"
    return {"ok": True, "name": name, "base": base,
            "taken_count": len(taken)}


def _candidate_map(inp):
    """path -> {'sections': [...], 'error': bool} from candidates input."""
    out = {}
    cand = inp.get("candidates")
    if isinstance(cand, dict):
        for path, val in cand.items():
            out[path] = _candidate_entry(val)
    elif isinstance(cand, list):
        for item in cand:
            if isinstance(item, dict) and isinstance(item.get("path"), str):
                out[item["path"]] = _candidate_entry(item)
    if isinstance(inp.get("sections"), (list, dict)):
        path = _s(inp.get("path")) or DEFAULT_TARGET
        entry = _candidate_entry({"sections": inp["sections"],
                                  "error": inp.get("error")})
        out.setdefault(path, entry)
    return out


def _candidate_entry(val):
    if isinstance(val, list):
        return {"sections": [s for s in val if isinstance(s, str)],
                "error": False, "missing": False}
    if isinstance(val, dict):
        secs = val.get("sections")
        if isinstance(secs, dict):
            names = list(secs.keys())
        elif isinstance(secs, list):
            names = [s for s in secs if isinstance(s, str)]
        else:
            names = []
        return {"sections": names, "error": bool(val.get("error")),
                "missing": bool(val.get("missing"))}
    return {"sections": [], "error": False, "missing": True}


def profile_exists(inp):
    profile = _s(inp.get("profile"))
    path = _s(inp.get("path"))
    paths = [path] if path else list(THREE_PATHS)
    cand = _candidate_map(inp)
    checked = []
    found_in = None
    for p in paths:
        checked.append(p)
        entry = cand.get(p)
        if entry is None or entry["missing"] or entry["error"]:
            continue
        if profile in entry["sections"]:
            found_in = p
            break
    return {"ok": True, "exists": found_in is not None, "profile": profile,
            "checked": checked, "found_in": found_in}


def is_default_target(inp):
    managed = _s(inp.get("managed") or inp.get("managed_path")
                 or DEFAULT_TARGET)
    target = _s(inp.get("target") or inp.get("path") or DEFAULT_TARGET)
    cwd = _s(inp.get("cwd"))
    m_abs = _abspath(managed, cwd)
    t_abs = _abspath(target, cwd)
    if _err_stage(inp):
        return {"ok": True, "is_default": False, "managed": m_abs,
                "target": t_abs}
    return {"ok": True, "is_default": m_abs == t_abs, "managed": m_abs,
            "target": t_abs}


def _header_name(line):
    t = line.strip()
    if len(t) >= 2 and t[0] == "[" and t[-1] == "]":
        return t[1:-1].strip()
    return None


def remove_profile(inp):
    profile = _s(inp.get("profile"))
    path = inp.get("path")
    path = path if isinstance(path, str) and path else None
    target = path or DEFAULT_TARGET
    lines_in = inp.get("lines")
    if isinstance(lines_in, list):
        lines = [l if isinstance(l, str) else "" for l in lines_in]
        exists = True
    elif isinstance(inp.get("text"), str):
        lines = inp["text"].split("\n")
        exists = True
    else:
        lines = []
        exists = bool(inp.get("target_exists"))
    if inp.get("target_exists") is False:
        exists = False
    cfg = inp.get("cfg") if isinstance(inp.get("cfg"), dict) else {}
    profiles = _cfg_profiles(cfg)
    base = {"ok": True, "removed": False, "profile": profile,
            "target": target, "output_lines": lines,
            "output_text": "\n".join(lines), "calls": [],
            "cfg_profiles": profiles, "cfg_saved": False, "reason": None}
    if not exists:
        base["reason"] = "missing"
        return base
    stage = _err_stage(inp)
    if stage and path is not None:
        base["reason"] = "write_error"
        return base
    out = []
    skipping = False
    removed = False
    for line in lines:
        name = _header_name(line)
        if name is not None:
            if name == profile:
                skipping = True
                removed = True
                continue
            skipping = False
        if not skipping:
            out.append(line)
    if not removed:
        base["reason"] = "not_found"
        return base
    base.update(removed=True, output_lines=out,
                output_text="\n".join(out),
                calls=[f"atomic_write:{target}:0600"])
    is_default = inp.get("is_default")
    if is_default is None:
        is_default = path is None
    if path is None and is_default:
        if profile in profiles:
            profiles = [p for p in profiles if p != profile]
        base["cfg_profiles"] = profiles
        if stage == "os":
            base["calls"].append("cfg_save_failed_swallowed")
        else:
            base["cfg_saved"] = True
            base["calls"].append("cfg_save")
    return base


def has_section_ci(inp):
    section = _s(inp.get("section") or inp.get("profile") or "cloudflare")
    path = _s(inp.get("path")) or DEFAULT_TARGET
    secs = inp.get("sections")
    if isinstance(secs, dict):
        names = list(secs.keys())
    elif isinstance(secs, list):
        names = [s for s in secs if isinstance(s, str)]
    else:
        names = []
    if inp.get("path_exists") is False or _err_stage(inp):
        return {"ok": True, "has": False, "section": section, "path": path,
                "matched": None}
    matched = None
    for name in names:
        if name.lower() == section.lower():
            matched = name
            break
    return {"ok": True, "has": matched is not None, "section": section,
            "path": path, "matched": matched}


# --- append block -----------------------------------------------------------
def append_block(inp):
    block = _s(inp.get("block"))
    path = _s(inp.get("path") or inp.get("target")) or DEFAULT_TARGET
    parent = _s(inp.get("parent")) or (
        path.rsplit("/", 1)[0] if "/" in path else ".")
    calls = [f"makedirs:{parent}:0700", f"flock:{path}.lock",
             "append_block_locked"]
    return {"ok": True, "target": path, "parent": parent,
            "lock": path + ".lock", "block_lines": block.count("\n") + 1
            if block else 0, "calls": calls}


def append_block_locked(inp):
    block = _s(inp.get("block"))
    target = _s(inp.get("target") or inp.get("path")) or DEFAULT_TARGET
    legacy = _s(inp.get("legacy_path")) or LEGACY_PATH
    sdk = _s(inp.get("sdk_path")) or SDK_PATH
    cwd = _s(inp.get("cwd"))
    existing = _s(inp.get("existing"))
    base = {"ok": True, "appended": False, "target": target,
            "source": None, "copied_from": None, "sep": "",
            "content": existing, "calls": [], "reason": None}
    if _abspath(target, cwd) == _abspath(legacy, cwd):
        base["reason"] = "same_as_legacy"
        return base
    source = None
    if inp.get("legacy_exists"):
        source = legacy
    elif inp.get("sdk_exists"):
        source = sdk
    base["source"] = source
    is_default = inp.get("is_default")
    if is_default is None:
        is_default = _abspath(target, cwd) == _abspath(DEFAULT_TARGET, cwd)
    calls = []
    if is_default and not inp.get("target_exists") and source:
        base["copied_from"] = source
        calls.append(f"copy:{source}->{target}")
        if not existing and isinstance(inp.get("source_content"), str):
            existing = inp["source_content"]
    if not existing:
        sep = ""
    elif existing.endswith("\n\n"):
        sep = ""
    elif existing.endswith("\n"):
        sep = "\n"
    else:
        sep = "\n\n"
    block_out = block if block.endswith("\n") or not block else block + "\n"
    content = existing + sep + block_out
    calls.append(f"append:{target}")
    calls.append(f"chmod:{target}:0600")
    base.update(appended=True, sep=sep, content=content, calls=calls)
    return base


def commit_cf(inp):
    cf = inp.get("cloudflare") if isinstance(inp.get("cloudflare"), dict) \
        else {}
    token = _present(cf.get("token_present", cf.get("token",
                                                     cf.get("cf_token"))))
    key = _present(cf.get("key_present", cf.get("key",
                                                 cf.get("cf_key",
                                                        cf.get("cf_account_key")))))
    email = _present(cf.get("email_present", cf.get("email",
                                                     cf.get("cf_email"))))
    path = inp.get("path")
    path = path if isinstance(path, str) and path else None
    target = path or DEFAULT_TARGET
    base = {"ok": True, "status": "empty", "saved": False, "target": target,
            "lines": [], "calls": [],
            "present": {"token": token, "key": key, "email": email}}
    if not (token or (key and email)):
        return base
    has_target = bool(inp.get("has_target"))
    if path is None and not inp.get("target_exists"):
        if inp.get("has_legacy") or inp.get("has_sdk"):
            has_target = True
    if has_target:
        base["status"] = "exists"
        return base
    lines = ["[cloudflare]"]
    if token:
        lines.append("cf_token=***")
    if key:
        lines.append("cf_key=***")
    if email:
        lines.append("cf_email=***")
    base.update(status="saved", saved=True, lines=lines,
                calls=[f"append_block:{target}"])
    return base


def append_profile(inp):
    profile = _s(inp.get("profile"))
    fields = _fields(inp)
    path = inp.get("path")
    path = path if isinstance(path, str) and path else None
    target = path or DEFAULT_TARGET
    cfg = inp.get("cfg") if isinstance(inp.get("cfg"), dict) else {}
    profiles = _cfg_profiles(cfg)
    base = {"ok": True, "written": False, "status": None,
            "profile": profile, "target": target, "lines": [],
            "calls": [], "cfg_profiles": profiles, "cfg_saved": False,
            "error": None, "error_stage": None}
    unknown = [k for k in fields if k not in ALLOWED_KEYS]
    if unknown:
        base.update(status="value_error", error_stage="value",
                    error=f"未知字段：{', '.join(unknown)}")
        return base
    for k, v in fields.items():
        if isinstance(v, str) and ("\n" in v or "\r" in v):
            base.update(status="value_error", error_stage="value",
                        error=f"字段 {k} 的值不能包含换行。")
            return base
    if not _profile_ok(profile):
        base.update(status="value_error", error_stage="value",
                    error=f"profile 名不合法：{profile}")
        return base
    exists = bool(inp.get("exists_target")) if path is not None \
        else bool(inp.get("exists_any"))
    if exists:
        base["status"] = "exists"
        return base
    lines = [f"[{profile}]"]
    for k in ALLOWED_KEYS:
        if k not in fields:
            continue
        if k == "pass_phrase":
            if _present(fields[k]):
                lines.append("pass_phrase=***")
            continue
        v = fields[k]
        lines.append(f"{k}={v.strip() if isinstance(v, str) else v}")
    base.update(written=True, status="written", lines=lines,
                calls=[f"append_block:{target}"])
    is_default = inp.get("is_default")
    if is_default is None:
        is_default = path is None
    if path is None and is_default:
        if profile and profile not in profiles:
            profiles = profiles + [profile]
        base["cfg_profiles"] = profiles
        if _err_stage(inp) == "os":
            base["calls"].append("cfg_save_failed_swallowed")
        else:
            base["cfg_saved"] = True
            base["calls"].append("cfg_save")
    return base


# --- key file ---------------------------------------------------------------
def _expand_home(p, home):
    if p == "~":
        parent = home.rsplit("/", 1)[0] if "/" in home else "~"
        return parent
    if p.startswith("~/"):
        parent = home.rsplit("/", 1)[0] if "/" in home else "~"
        return parent + p[1:]
    return p


def normalize_key_file(inp):
    profile = _s(inp.get("profile"))
    fields = _fields(inp)
    home = _s(inp.get("home")) or DEFAULT_HOME
    original = _field_str(fields, "key_file") or _s(inp.get("key_file")).strip()
    base = {"ok": True, "valid": False, "profile": profile,
            "original": original, "key_file": None,
            "fields": _render_fields(fields), "renamed": False,
            "error": None}
    if not original or not original.lower().endswith(".pem"):
        base["error"] = "key_file 必须是 .pem 文件。"
        return base
    expanded = _expand_home(original, home)
    home_norm = _normpath(home)
    exp_norm = _normpath(expanded)
    if exp_norm == home_norm or exp_norm.startswith(home_norm + "/"):
        normalized = original
    else:
        normalized = f"{home}/{profile}.pem"
    new_fields = copy.deepcopy(fields)
    new_fields["key_file"] = normalized
    base.update(valid=True, key_file=normalized,
                fields=_render_fields(new_fields),
                renamed=normalized != original)
    return base


def valid_pem(inp):
    first = _s(inp.get("first_line") or inp.get("line")).strip()
    if _err_stage(inp):
        return {"ok": True, "valid": False}
    valid = first.startswith("-----BEGIN") and "PRIVATE KEY-----" in first
    return {"ok": True, "valid": valid}


def maybe_copy_key(inp):
    original = _s(inp.get("original")).strip()
    new = _s(inp.get("new")).strip()
    home = _s(inp.get("home")) or DEFAULT_HOME
    state = inp.get("state") if isinstance(inp.get("state"), dict) else {}

    def flag(name, default=False):
        if name in inp:
            return bool(inp[name])
        return bool(state.get(name, default))

    base = {"ok": True, "copied": False, "original": original, "new": new,
            "reason": None, "calls": []}
    if flag("new_is_link"):
        base["reason"] = "new_is_link"
        return base
    if flag("new_exists"):
        base.update(copied=True, reason="exists")
        return base
    if not flag("original_exists", True):
        base["reason"] = "original_missing"
        return base
    if flag("original_is_link"):
        base["reason"] = "original_is_link"
        return base
    if not original.lower().endswith(".pem") or \
            not new.lower().endswith(".pem"):
        base["reason"] = "not_pem"
        return base
    expanded = _normpath(_expand_home(new, home))
    home_norm = _normpath(home)
    if not (expanded == home_norm or expanded.startswith(home_norm + "/")):
        base["reason"] = "outside_home"
        return base
    valid = inp.get("valid")
    if valid is None:
        valid = state.get("valid", True)
    if not valid:
        base["reason"] = "invalid_pem"
        return base
    if _err_stage(inp) == "os":
        base["reason"] = "os_error"
        return base
    base.update(copied=True, reason="copied",
                calls=[f"copy:{original}->{new}", f"chmod:{new}:0600"])
    return base


# --- prepare / commit ---------------------------------------------------------
def _parsed_profiles(inp):
    parsed = inp.get("parsed")
    profiles = inp.get("profiles")
    if isinstance(profiles, list) and profiles:
        return [p for p in profiles if isinstance(p, dict)]
    if isinstance(parsed, dict):
        if isinstance(parsed.get("profiles"), list) and \
                parsed["profiles"] and \
                isinstance(parsed["profiles"][0], dict):
            return [p for p in parsed["profiles"] if isinstance(p, dict)]
        return [{"profile": parsed.get("profile"),
                 "fields": parsed.get("fields") or {},
                 "missing": parsed.get("missing") or []}]
    return []


def prepare_profiles(inp):
    items = _parsed_profiles(inp)
    identities_raw = inp.get("identities")
    identities = set()
    if isinstance(identities_raw, list):
        for it in identities_raw:
            if isinstance(it, str):
                identities.add(it)
            elif isinstance(it, dict):
                identities.add(f"{_s(it.get('tenancy')).strip()}|"
                               f"{_s(it.get('user')).strip()}")
    names_raw = inp.get("names") or inp.get("taken")
    taken = set()
    if isinstance(names_raw, list):
        taken = {n for n in names_raw if isinstance(n, str)}
    known_raw = inp.get("known")
    exists_raw = inp.get("exists")
    home = _s(inp.get("home")) or DEFAULT_HOME
    prepared, skipped = [], []
    if items:
        first_missing = items[0].get("missing")
        if isinstance(first_missing, list) and first_missing:
            return {"ok": True, "prepared": [], "skipped": [],
                    "error": "缺少字段：" + ", ".join(
                        str(m) for m in first_missing),
                    "taken": sorted(taken)}
    for item in items:
        profile = _s(item.get("profile"))
        fields = item.get("fields") if isinstance(item.get("fields"), dict) \
            else {}
        tenancy = _field_str(fields, "tenancy")
        user = _field_str(fields, "user")
        if f"{tenancy}|{user}" in identities:
            skipped.append({"profile": profile, "reason": "identity_exists"})
            continue
        if isinstance(exists_raw, dict):
            exists = bool(exists_raw.get(profile))
        else:
            exists = bool(exists_raw)
        final = profile
        renamed = False
        if exists or profile in taken:
            if isinstance(known_raw, list):
                known = profile in known_raw
            elif isinstance(known_raw, dict):
                known = bool(known_raw.get(profile))
            else:
                known = bool(known_raw)
            if not known:
                skipped.append({"profile": profile,
                                "reason": "exists_unknown"})
                continue
            free = free_profile_name({"base": profile, "taken": sorted(taken)})
            if not free["name"]:
                skipped.append({"profile": profile,
                                "reason": "no_free_name"})
                continue
            final = free["name"]
            renamed = True
        norm = normalize_key_file({"profile": final, "fields": fields,
                                   "home": home})
        out_fields = copy.deepcopy(fields)
        original_key = _field_str(fields, "key_file")
        if norm["valid"]:
            out_fields["key_file"] = norm["key_file"]
        taken.add(final)
        prepared.append({
            "profile": final, "original_profile": profile,
            "renamed": renamed, "fields": _render_fields(out_fields),
            "original_key_file": original_key,
            "key_file": out_fields.get("key_file", "")})
    return {"ok": True, "prepared": prepared, "skipped": skipped,
            "error": "", "taken": sorted(taken)}


def commit_profiles(inp):
    profiles = inp.get("profiles")
    profiles = [p for p in profiles if isinstance(p, dict)] \
        if isinstance(profiles, list) else []
    results_in = inp.get("append_results")
    key_ready_raw = inp.get("key_ready")
    results, calls = [], []
    error = None
    committed = 0
    for idx, item in enumerate(profiles):
        profile = _s(item.get("profile"))
        fields = item.get("fields") if isinstance(item.get("fields"), dict) \
            else {}
        key_file = _s(item.get("key_file")) or _field_str(fields, "key_file")
        original = _s(item.get("original_key_file")) or \
            _s(item.get("original"))
        if isinstance(results_in, dict):
            res = results_in.get(profile)
        elif isinstance(results_in, list) and idx < len(results_in):
            res = results_in[idx]
        else:
            res = None
        if isinstance(res, dict):
            status = _s(res.get("status")) or (
                "written" if res.get("written") else "exists")
            res_error = res.get("error")
        elif isinstance(res, str):
            status, res_error = res, None
        else:
            status, res_error = "written", None
        if res_error or status == "value_error":
            error = _s(res_error) or "append_profile 失败"
            results.append({"profile": profile, "status": "error",
                            "written": False, "copied": False,
                            "key_file": key_file})
            calls.append(f"append_profile:{profile}:error")
            break
        written = status == "written"
        if isinstance(key_ready_raw, dict):
            ready = bool(key_ready_raw.get(profile))
        elif key_ready_raw is None:
            ready = True
        else:
            ready = bool(key_ready_raw)
        copied = bool(ready and original and key_file
                      and original != key_file)
        if copied:
            calls.append(f"maybe_copy:{original}->{key_file}")
        calls.append(f"append_profile:{profile}:{status}")
        if written:
            committed += 1
        results.append({"profile": profile, "status": status,
                        "written": written, "copied": copied,
                        "key_file": key_file})
    return {"ok": True, "results": results, "committed": committed,
            "error": error, "calls": calls}


def add_compartments(inp):
    profiles = inp.get("profiles")
    profiles = [p for p in profiles if isinstance(p, dict)] \
        if isinstance(profiles, list) else []
    env = inp.get("env") if isinstance(inp.get("env"), dict) else {}
    env_path = _s(inp.get("env_path")) or ".env"
    existing = inp.get("existing")
    if isinstance(existing, list):
        lines = [l if isinstance(l, str) else "" for l in existing]
        exists = True
    elif isinstance(existing, str):
        lines = existing.split("\n")
        exists = True
    else:
        lines, exists = [], bool(inp.get("env_exists"))
    updates, skipped = {}, []
    for item in profiles:
        profile = _s(item.get("profile"))
        fields = item.get("fields") if isinstance(item.get("fields"), dict) \
            else {}
        tenancy = _field_str(fields, "tenancy") or \
            _s(item.get("tenancy")).strip()
        var = "MBOT_COMPARTMENT_" + "".join(
            c.upper() if c.isascii() and c.isalnum() else "_"
            for c in profile)
        if var in env and _s(env.get(var)).strip():
            skipped.append({"profile": profile, "var": var,
                            "reason": "env_present"})
            continue
        if not tenancy:
            skipped.append({"profile": profile, "var": var,
                            "reason": "empty_tenancy"})
            continue
        updates[var] = tenancy
    if not updates:
        return {"ok": True, "updates": {}, "env_path": env_path,
                "lines": lines, "saved": False, "skipped": skipped,
                "calls": []}
    kept = []
    if exists:
        for line in lines:
            if any(line.startswith(var + "=") for var in updates):
                continue
            kept.append(line)
    out_lines = kept + [f"{var}={val}" for var, val in updates.items()]
    saved = _err_stage(inp) != "os"
    calls = [f"write_env:{env_path}"] if saved \
        else ["write_env_failed_swallowed"]
    return {"ok": True, "updates": updates, "env_path": env_path,
            "lines": out_lines, "saved": saved, "skipped": skipped,
            "calls": calls}


OPS = {
    "free_profile_name": free_profile_name,
    "profile_exists": profile_exists,
    "is_default_target": is_default_target,
    "remove_profile": remove_profile,
    "has_section_ci": has_section_ci,
    "append_block": append_block,
    "append_block_locked": append_block_locked,
    "commit_cf": commit_cf,
    "append_profile": append_profile,
    "normalize_key_file": normalize_key_file,
    "valid_pem": valid_pem,
    "maybe_copy_key": maybe_copy_key,
    "prepare_profiles": prepare_profiles,
    "commit_profiles": commit_profiles,
    "add_compartments": add_compartments,
}
