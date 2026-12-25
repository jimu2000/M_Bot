#!/usr/bin/env python3
"""Batch71 pure spec: web/routes/profiles (VERSION 3.42).
Synthetic profile / fake PEM shape only; credentials presence only.
Side effects are markers (call/clear/write).
"""


def truthy(v):
    return bool(v)


def s(v):
    return v if isinstance(v, str) else ""


def d(v):
    return v if isinstance(v, dict) else {}


def lst(v):
    return v if isinstance(v, list) else []


def py_str(v):
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, str):
        return v
    return str(v)


def num(v):
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        return v
    return 0


def err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def profile_names(profiles):
    out = []
    for p in lst(profiles):
        if isinstance(p, dict):
            out.append(p.get("name"))
        else:
            out.append(p)
    return out


def pending_create(inp):
    store = [dict(e) for e in lst(inp.get("store")) if isinstance(e, dict)]
    token = inp.get("token") or "<token>"
    expire = inp.get("expire")
    expire = 600 if expire is None else num(expire)
    expires = num(inp.get("now")) + expire
    store = [e for e in store if e.get("id") != token]
    store.append({"id": token, "expires": expires,
                  "profiles": inp.get("profiles"), "cf": inp.get("cf")})
    return {"token": token, "expires": expires, "store": store}


def pending_consume(inp):
    store = [dict(e) for e in lst(inp.get("store")) if isinstance(e, dict)]
    pid = inp.get("id")
    if not truthy(pid):
        return {"item": None, "store": store}
    item = None
    rest = []
    for e in store:
        if item is None and e.get("id") == pid:
            item = e
        else:
            rest.append(e)
    if item is None or num(item.get("expires")) <= num(inp.get("now")):
        return {"item": None, "store": rest}
    return {"item": {"profiles": item.get("profiles"), "cf": item.get("cf"),
                     "expires": item.get("expires")},
            "store": rest}


def pending_reset(inp):
    return {"store": [], "cleared": True}


def is_private_key(inp):
    if truthy(inp.get("decode_error")):
        return False
    text = s(inp.get("text"))
    if "-----BEGIN" not in text or "PRIVATE KEY-----" not in text \
            or "-----END" not in text:
        return False
    results = d(inp.get("parse_results"))
    if truthy(results.get("import_error")):
        return False
    for kind in ("RSA", "Ed25519", "ECDSA"):
        r = results.get(kind)
        if r == "ok":
            return True
        if r in ("os", "value"):
            return False
        if r == "import_error":
            return False
        # ssh / missing / other: continue
    return False


def _norm_path(p):
    p = s(p).strip()
    absolute = p.startswith("/")
    parts = []
    for seg in p.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    out = "/".join(parts)
    if absolute:
        out = "/" + out
    return out or ("/" if absolute else ".")


def key_under_home(inp):
    home = _norm_path(inp.get("home"))
    target = _norm_path(inp.get("target"))
    if not truthy(s(inp.get("home")).strip()) or not truthy(s(inp.get("target")).strip()):
        return False
    if target == home:
        return True
    prefix = home if home.endswith("/") else home + "/"
    return target.startswith(prefix)


def configured_key_files(inp):
    if truthy(inp.get("error")):
        return {}
    out = {}
    for name, v in d(inp.get("parsed")).items():
        if isinstance(v, dict):
            out[name] = v.get("key_file") or ""
        elif isinstance(v, str):
            out[name] = v
        else:
            out[name] = ""
    return out


def ordered_regions(inp):
    home = inp.get("home")
    labels = d(inp.get("labels"))
    codes = []
    for c in lst(inp.get("codes")):
        if truthy(c) and c not in codes:
            codes.append(c)
    ordered = []
    if truthy(home):
        ordered.append(home)
    for c in sorted([c for c in codes if c != home], key=py_str):
        ordered.append(c)
    return [{"code": c, "label": labels.get(c) or c, "isHome": c == home}
            for c in ordered]


def _exists_for(exists, name, key):
    if isinstance(exists, dict):
        if name in exists:
            return truthy(exists.get(name))
        return truthy(exists.get(key))
    if isinstance(exists, list):
        return key in exists
    return truthy(exists)


def list_profiles_route(inp):
    counts = d(inp.get("counts"))
    regions = d(inp.get("regions"))
    key_files = d(inp.get("key_files"))
    labels = d(inp.get("labels"))
    display = d(inp.get("display"))
    exists = inp.get("exists")
    out = []
    for p in lst(inp.get("profiles")):
        p = d(p)
        name = p.get("name")
        key = key_files.get(name) or p.get("key_file") or ""
        label = p.get("label") or labels.get(name) or name
        out.append({
            "name": name, "region": p.get("region"), "label": label,
            "count": counts.get(name, 0), "regions": regions.get(name) or [],
            "display": display.get(name) or label, "key_file": key,
            "ready": bool(key and _exists_for(exists, name, key)),
        })
    return {"status": 200,
            "body": {"ok": True, "default": inp.get("default"), "profiles": out},
            "call": {"reload": True, "counts": True, "regions": True,
                     "key_files": True}}


def profile_role_route(inp):
    profile = inp.get("profile")
    if profile not in profile_names(inp.get("profiles")):
        return err(400, "未知账号：%s" % py_str(profile))
    body = {"ok": True, "profile": profile}
    body.update(d(inp.get("info")))
    return {"status": 200, "body": body, "call": {"role": True}}


def refresh_profiles_route(inp):
    if not truthy(inp.get("mbot_present")):
        return err(500, "统一配置加载失败，无法刷新")
    if truthy(inp.get("error_text")):
        return err(500, "重新读取配置失败：%s" % py_str(inp.get("error_text")))
    before = profile_names(inp.get("before"))
    after = profile_names(inp.get("after"))
    added = sorted([x for x in set(after) if x not in set(before)], key=py_str)
    removed = sorted([x for x in set(before) if x not in set(after)], key=py_str)
    profiles = sorted(after, key=py_str)
    return {"status": 200,
            "body": {"ok": True, "profiles": profiles, "count": len(profiles),
                     "added": added, "removed": removed,
                     "bot_restart": bool(added or removed)},
            "call": {"bootstrap": True, "reload": True, "clear_cache": True}}


def upload_key_route(inp):
    profile = inp.get("profile")
    if profile not in profile_names(inp.get("profiles")):
        return err(404, "没有这个账号：%s" % py_str(profile))
    target = inp.get("target")
    if not truthy(target):
        return err(400, "账号「%s」的配置里没有 key_file" % py_str(profile))
    if not truthy(inp.get("under_home")):
        return err(400, "私钥路径不在 home 下，拒绝写入")
    if num(inp.get("raw_len")) > 16384:
        return err(400, "私钥文件超过 16KB")
    if not truthy(inp.get("is_key")):
        return err(400, "上传的不是可用私钥文件（需含 -----BEGIN ... "
                        "PRIVATE KEY-----且能实际解析）")
    if inp.get("error_stage") == "write_os":
        return err(500, "写入私钥失败：%s" % py_str(inp.get("error_text")))
    return {"status": 200,
            "body": {"ok": True, "profile": profile, "key_file": target,
                     "ready": True},
            "call": {"read_limit": 16385, "makedirs_parent": True,
                     "atomic_replace": True, "chmod": 384}}


def delete_profile_route(inp):
    profile = inp.get("profile")
    profiles = profile_names(inp.get("profiles"))
    if profile not in profiles:
        return err(404, "没有这个账号：%s" % py_str(profile))
    if len(profiles) <= 1:
        return err(400, "至少保留一个账号")
    doomed = inp.get("doomed")
    remaining_keys = []
    for r in lst(inp.get("remaining")):
        if isinstance(r, dict):
            if truthy(r.get("key_file")):
                remaining_keys.append(r.get("key_file"))
        elif truthy(r):
            remaining_keys.append(r)
    key_removed = bool(truthy(doomed) and truthy(inp.get("under_home"))
                       and doomed not in remaining_keys
                       and truthy(inp.get("exists"))
                       and not truthy(inp.get("unlink_error")))
    return {"status": 200,
            "body": {"ok": True, "profile": profile,
                     "config_removed": truthy(inp.get("config_removed")),
                     "env_removed": truthy(inp.get("env_removed")),
                     "key_removed": key_removed, "bot_restart": True},
            "call": {"remove_config": True,
                     "remove_env": "MBOT_COMPARTMENT_%s" % py_str(profile),
                     "reload": True, "clear_cache": profile}}


def parse_profiles_route(inp):
    text = s(inp.get("text_input")).strip()
    if truthy(inp.get("file_present")) and truthy(inp.get("filename")):
        if num(inp.get("raw_len")) > 65536:
            return err(400, "配置文件超过 64KB")
        if truthy(inp.get("decode_error")):
            return err(400, "配置文件不是 UTF-8 文本")
        file_text = s(inp.get("file_text")).strip()
        if file_text:
            text = file_text
    if not text:
        return err(400, "请粘贴 config 文本或上传 config 文件")
    parsed = d(inp.get("parsed"))
    if truthy(parsed.get("error")):
        return err(400, py_str(parsed.get("error")))
    if truthy(inp.get("prep_error")):
        return err(400, py_str(inp.get("prep_error")))
    new = [d(e) for e in lst(inp.get("new"))]
    cf = inp.get("cf") if "cf" in inp else parsed.get("cf")
    if not new and not truthy(cf):
        return err(400, "没有可添加的新账号（全部已存在）")
    labels = d(inp.get("labels"))
    exists = inp.get("exists")
    items = []
    renamed = []
    for e in new:
        name = e.get("profile") or e.get("name")
        key = e.get("key_file") or ""
        items.append({"profile": name, "region": e.get("region"),
                      "label": e.get("label") or labels.get(name) or name,
                      "key_file": key,
                      "ready": bool(key and _exists_for(exists, name, key))})
        if truthy(e.get("renamed_from")):
            renamed.append({"from": e.get("renamed_from"), "to": name})
    if truthy(cf):
        cfd = d(cf)
        cloudflare = {"present": True,
                      "token_present": bool(cfd.get("token_present")
                                            or cfd.get("token")),
                      "email_masked": inp.get("masked")
                      if (cfd.get("email_present") or cfd.get("email")) else None}
    else:
        cloudflare = None
    return {"status": 200,
            "body": {"ok": True,
                     "pending_id": inp.get("pending_id") or "<pending>",
                     "profiles": items, "skipped": lst(inp.get("skipped")),
                     "renamed": renamed, "cloudflare": cloudflare},
            "call": {"create_pending": True, "read_limit": 65537}}


def commit_profiles_route(inp):
    pending = inp.get("pending")
    if not truthy(pending):
        return err(400, "确认已过期或无效，请重新解析")
    pending = d(pending)
    entries = [d(e) for e in lst(pending.get("profiles"))]
    uploads = d(inp.get("uploads"))
    for e in entries:
        name = e.get("profile") or e.get("name")
        up = uploads.get(name)
        if not isinstance(up, dict):
            continue
        if num(up.get("len")) > 16384:
            return err(400, "profile「%s」的私钥文件超过 16KB" % py_str(name))
        if not truthy(up.get("is_key")):
            return err(400, "profile「%s」上传的不是可用私钥文件（需含 "
                            "-----BEGIN ... PRIVATE KEY----- 且能实际解析）"
                       % py_str(name))
    if inp.get("error_stage") in ("commit_value", "commit_os"):
        return err(500, "写入配置失败：%s" % py_str(inp.get("error_text")))
    results = d(inp.get("results"))
    added = lst(results.get("added")) or lst(results.get("committed")) \
        or [(e.get("profile") or e.get("name")) for e in entries]
    committed = lst(results.get("committed")) or list(added)
    candidates = lst(results.get("pem_candidates")) or entries
    pem_failed = []
    pem_written = []
    for c in candidates:
        c = d(c)
        name = c.get("profile") or c.get("name")
        if name not in committed:
            continue
        key = c.get("key_file")
        if not truthy(key) or not truthy(c.get("under_home", True)):
            pem_failed.append(name)
        elif truthy(c.get("write_error")):
            pem_failed.append(name)
        else:
            pem_written.append(name)
    if truthy(pending.get("cf")):
        cloudflare = {"status": inp.get("cf_status") or "ok"}
    else:
        cloudflare = {"status": "skipped"}
    compartments = inp.get("compartments")
    if isinstance(compartments, dict):
        comp = sorted(compartments.keys(), key=py_str)
    elif isinstance(compartments, list):
        comp = sorted(compartments, key=py_str)
    else:
        comp = []
    exists = inp.get("exists")
    by_name = {(e.get("profile") or e.get("name")): e for e in entries}
    keys = []
    for name in added:
        key = d(by_name.get(name)).get("key_file") or ""
        keys.append({"profile": name, "key_file": key,
                     "ready": bool(name in pem_written
                                   or (key and _exists_for(exists, name, key)))})
    return {"status": 200,
            "body": {"ok": True, "added": added, "keys": keys,
                     "pem_failed": pem_failed, "cloudflare": cloudflare,
                     "compartments": comp,
                     "restart": bool(inp.get("results"))},
            "call": {"commit": True, "pem_written": pem_written,
                     "read_limit": 16385}}


def profiles_constants(inp):
    return {
        "pending_expire": 600, "config_max_bytes": 65536,
        "pem_max_bytes": 16384, "token_len": 24,
        "routes": [
            {"method": "GET", "path": "/api/profiles"},
            {"method": "GET", "path": "/api/profiles/{profile}/role"},
            {"method": "POST", "path": "/api/profiles/refresh"},
            {"method": "POST", "path": "/api/profiles/{profile}/key"},
            {"method": "DELETE", "path": "/api/profiles/{profile}"},
            {"method": "POST", "path": "/api/profiles/parse"},
            {"method": "POST", "path": "/api/profiles/commit"},
        ],
    }


OPS = {
    "pending_create": pending_create, "pending_consume": pending_consume,
    "pending_reset": pending_reset, "is_private_key": is_private_key,
    "key_under_home": key_under_home,
    "configured_key_files": configured_key_files,
    "ordered_regions": ordered_regions,
    "list_profiles_route": list_profiles_route,
    "profile_role_route": profile_role_route,
    "refresh_profiles_route": refresh_profiles_route,
    "upload_key_route": upload_key_route,
    "delete_profile_route": delete_profile_route,
    "parse_profiles_route": parse_profiles_route,
    "commit_profiles_route": commit_profiles_route,
    "profiles_constants": profiles_constants,
}
