#!/usr/bin/env python3
"""Batch109 pure spec: tgbot/bind_domain (VERSION 3.56, zh).

Shadow-pool mirror only. No network/file/env/system-time access; time and
Cloudflare results are inputs, side effects are calls/store markers.
Synthetic domains/IPs only; credentials appear as presence only.
"""
import copy
import re

LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
MAX_ZONES = 50
CACHE_TTL = 60


def truthy(v):
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v != 0
    if isinstance(v, (str, list, dict)):
        return len(v) > 0
    return bool(v)


def ss(v):
    if v is None:
        return ""
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, float) and v.is_integer() and abs(v) < 9e15:
        return str(int(v))
    if isinstance(v, (dict, list)):
        import json
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def lst(v):
    return v if isinstance(v, list) else []


def dct(v):
    return v if isinstance(v, dict) else {}


def num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def num_json(v):
    if v is None:
        return None
    if float(v).is_integer() and abs(v) < 9e15:
        return int(v)
    return v


def ekind(inp):
    return ss(inp.get("error_kind"))


def estage(inp):
    return ss(inp.get("error_stage"))


def err_text(inp, default="操作失败"):
    return ss(inp.get("error")) or default


def btn(text, cb):
    return {"text": text, "callback_data": cb}


def cancel_row():
    return [btn("❌ 取消", "bd:cancel")]


def norm_name(v):
    return ss(v).strip().lower().rstrip(".")


def rec_type(r):
    return (ss(dct(r).get("type")) or "A").upper()


def ttl_of(r, inp=None):
    t = dct(r).get("ttl")
    if not truthy(t) and inp is not None:
        t = inp.get("ttl")
    n = num(t)
    return num_json(n) if n else 1


def validate_subdomain(inp):
    raw = ss(inp.get("text", inp.get("subdomain", "")))
    value = raw.strip().lower().rstrip(".")
    valid = False
    if value == "@":
        valid = True
    elif value and len(value) <= 253:
        labels = value.split(".")
        if all(LABEL_RE.match(x) for x in labels):
            try:
                value.encode("idna")
                valid = True
            except Exception:
                valid = False
    return {"ok": True, "valid": valid, "value": value if valid else None,
            "normalized": value,
            "error": None if valid else "子域名格式不正确"}


def build_fqdn(inp):
    sub = norm_name(inp.get("sub", inp.get("subdomain", "")))
    zone = norm_name(inp.get("zone", inp.get("zone_name", "")))
    if sub in ("", "@"):
        fqdn = zone
    elif zone:
        fqdn = sub + "." + zone
    else:
        fqdn = sub
    return {"ok": True, "fqdn": fqdn, "value": fqdn, "sub": sub, "zone": zone}


def find_existing_record(inp):
    fqdn = norm_name(inp.get("fqdn"))
    for i, r in enumerate(lst(inp.get("records"))):
        r = dct(r)
        if rec_type(r) == "A" and norm_name(r.get("name")) == fqdn and fqdn:
            return {"ok": True, "found": True, "index": i, "record": r}
    return {"ok": True, "found": False, "index": None, "record": None}


def bind_record(inp):
    existing = inp.get("existing")
    existing = dct(existing) if isinstance(existing, dict) else None
    if existing is not None and not existing:
        existing = None
    ip = ss(inp.get("ip")).strip()
    fqdn = norm_name(inp.get("fqdn") or (existing or {}).get("name"))
    zone_id = ss(inp.get("zone_id") or (existing or {}).get("zone_id"))
    if existing is not None and ss(existing.get("content")).strip() == ip and ip:
        return {"ok": True, "status": "exists_same", "fqdn": fqdn, "ip": ip,
                "record": existing, "calls": [], "clear_cache": False}
    if existing is not None and not truthy(inp.get("overwrite")):
        return {"ok": True, "status": "conflict", "fqdn": fqdn, "ip": ip,
                "record": existing,
                "existing_content": ss(existing.get("content")).strip(),
                "calls": [], "clear_cache": False}
    if existing is not None:
        call = {"op": "update_record", "zone_id": zone_id,
                "record_id": ss(existing.get("id")), "type": "A",
                "name": fqdn, "content": ip,
                "proxied": truthy(existing.get("proxied")),
                "ttl": ttl_of(existing, inp)}
        rec = inp.get("updated")
        rec = dct(rec) if isinstance(rec, dict) and rec else {
            **existing, "name": fqdn, "content": ip,
            "proxied": call["proxied"], "ttl": call["ttl"]}
        return {"ok": True, "status": "updated", "fqdn": fqdn, "ip": ip,
                "record": rec, "calls": [call], "clear_cache": True}
    proxied = truthy(inp.get("proxied"))
    ttl = ttl_of({}, inp)
    call = {"op": "create_record", "zone_id": zone_id, "type": "A",
            "name": fqdn, "content": ip, "proxied": proxied, "ttl": ttl}
    rec = inp.get("created")
    rec = dct(rec) if isinstance(rec, dict) and rec else {
        "id": ss(inp.get("record_id")), "type": "A", "name": fqdn,
        "content": ip, "proxied": proxied, "ttl": ttl}
    return {"ok": True, "status": "created", "fqdn": fqdn, "ip": ip,
            "record": rec, "calls": [call], "clear_cache": True}


def safe_unbind(inp):
    zone = dct(inp.get("zone"))
    zone_id = ss(inp.get("zone_id") or zone.get("id"))
    want_zone = ss(inp.get("expected_zone_id"))
    if want_zone and zone_id != want_zone:
        return {"ok": False, "status": "zone_not_found", "calls": [],
                "clear_cache": False, "error": "区域不存在"}
    rid = ss(inp.get("record_id"))
    target = None
    for r in lst(inp.get("records")):
        if ss(dct(r).get("id")) == rid and rid:
            target = dct(r)
            break
    if target is None and isinstance(inp.get("record"), dict):
        target = dct(inp.get("record"))
    if target is None or rec_type(target) != "A":
        return {"ok": False, "status": "record_not_found", "calls": [],
                "clear_cache": False, "error": "记录不存在"}
    ef = norm_name(inp.get("expected_fqdn"))
    if ef and norm_name(target.get("name")) != ef:
        return {"ok": False, "status": "name_mismatch", "target": target,
                "calls": [], "clear_cache": False, "error": "记录名称不一致"}
    ec = ss(inp.get("expected_content")).strip()
    if ec and ss(target.get("content")).strip() != ec:
        return {"ok": False, "status": "content_mismatch", "target": target,
                "calls": [], "clear_cache": False,
                "error": "记录内容不一致"}
    call = {"op": "delete_record", "zone_id": zone_id,
            "record_id": ss(target.get("id")) or rid}
    return {"ok": True, "status": "deleted", "target": target,
            "calls": [call], "clear_cache": True}


def sync_records(inp):
    old = ss(inp.get("old", inp.get("old_ip", ""))).strip()
    new = ss(inp.get("new", inp.get("new_ip", ""))).strip()
    base = {"ok": True, "old": old, "new": new, "updated": [],
            "failed": [], "errors": [], "calls": []}
    if not old or not new or old == new:
        return {**base, "status": "unchanged"}
    kind = ekind(inp)
    if kind or estage(inp) == "client":
        if kind == "config":
            return {**base, "ok": False, "status": "not_configured",
                    "errors": [{"zone": "*", "error": err_text(inp, "Cloudflare 未配置")}]}
        return {**base, "ok": False, "status": "failed",
                "errors": [{"zone": "*", "error": err_text(inp)}]}
    if truthy(inp.get("zones_error")) or estage(inp) == "zones":
        return {**base, "ok": False, "status": "failed",
                "errors": [{"zone": "*", "error": err_text(inp)}]}
    by_zone = dct(inp.get("records_by_zone"))
    results = list(lst(inp.get("update_results")))
    attempts = int(num(inp.get("attempts")) or 1)
    attempts = max(1, attempts)
    matched = 0
    for zone in lst(inp.get("zones")):
        zone = dct(zone)
        zid = ss(zone.get("id"))
        if not zid:
            continue
        zname = ss(zone.get("name")) or zid
        recs = by_zone.get(zid, by_zone.get(zname))
        if isinstance(recs, dict) and (recs.get("error") or recs.get("error_kind")):
            base["failed"].append({"zone": zname, "zone_id": zid,
                                   "error": ss(recs.get("error")) or "查询失败"})
            base["errors"].append({"zone": zname,
                                   "error": ss(recs.get("error")) or "查询失败"})
            matched += 1
            continue
        for r in lst(recs):
            r = dct(r)
            if rec_type(r) != "A" or ss(r.get("content")).strip() != old:
                continue
            matched += 1
            ok = False
            last_err = "更新失败"
            used = 0
            for _ in range(attempts):
                used += 1
                res = dct(results.pop(0)) if results else {}
                if res.get("error") or res.get("error_kind") or res.get("ok") is False:
                    last_err = ss(res.get("error")) or "更新失败"
                    continue
                ok = True
                break
            entry = {"zone": zname, "zone_id": zid,
                     "record_id": ss(r.get("id")),
                     "name": norm_name(r.get("name")), "content": new,
                     "proxied": truthy(r.get("proxied")),
                     "ttl": ttl_of(r), "attempts_used": used}
            base["calls"].append({"op": "update_record", **entry})
            if ok:
                base["updated"].append(entry)
            else:
                entry = {**entry, "error": last_err}
                base["failed"].append(entry)
                base["errors"].append({"zone": zname, "error": last_err})
    if base["failed"] and base["updated"]:
        status = "partial"
    elif base["failed"]:
        status = "failed"
    elif matched == 0:
        status = "no_records"
    else:
        status = "ok"
    base["status"] = status
    base["ok"] = status in ("ok", "no_records", "partial")
    base["matched"] = matched
    return base


def normalize_bind_instance(inp):
    inst = dct(inp.get("inst", inp.get("instance", inp)))
    if "inst" not in inp and "instance" not in inp and not any(
            k in inst for k in ("id", "name", "display_name", "public-ip",
                                "public_ip", "ip", "state")):
        inst = {}
    iid = ss(inst.get("id"))
    name = ss(inst.get("display_name") or inst.get("name") or iid)
    ip = ss(inst.get("public-ip") or inst.get("public_ip")
            or inst.get("ip")).strip()
    state = ss(inst.get("lifecycle-state") or inst.get("lifecycle_state")
               or inst.get("state"))
    return {"ok": True, "instance": {"id": iid, "name": name, "ip": ip,
                                     "state": state}}


def norm_inst(inst):
    return normalize_bind_instance({"inst": inst})["instance"]


def collect_bindings(inp):
    instances = [norm_inst(x) for x in lst(inp.get("instances"))]
    by_ip = {}
    for inst in instances:
        if inst["ip"]:
            by_ip.setdefault(inst["ip"], [])
    zones = [dct(z) for z in lst(inp.get("zones"))]
    _mz = num(inp.get("max_zones"))
    max_zones = int(_mz) if _mz is not None else MAX_ZONES
    max_zones = max(0, max_zones)
    warnings = []
    total = len(zones)
    truncated = total > max_zones
    if truncated:
        warnings.append(f"区域过多，仅扫描前 {max_zones} 个（共 {total} 个）")
        zones = zones[:max_zones]
    _mw = num(inp.get("max_workers"))
    max_workers = int(_mw) if _mw is not None else 4
    workers = max(1, min(max_workers, len(zones))) if zones else 1
    if not by_ip:
        return {"ok": True, "bindings": {}, "instances": instances,
                "scanned": 0, "total_zones": total, "truncated": truncated,
                "workers": workers, "warnings": warnings}
    by_zone = dct(inp.get("records_by_zone"))
    scanned = 0
    for zone in zones:
        zid = ss(zone.get("id"))
        zname = ss(zone.get("name")) or zid
        if not zid:
            warnings.append("区域缺少 ID，已跳过")
            continue
        recs = by_zone.get(zid, by_zone.get(zname))
        if isinstance(recs, dict) and (recs.get("error") or recs.get("error_kind")):
            warnings.append(f"{zname} 查询失败：{ss(recs.get('error')) or '查询失败'}")
            continue
        scanned += 1
        for r in lst(recs):
            r = dct(r)
            content = ss(r.get("content")).strip()
            if rec_type(r) != "A" or content not in by_ip:
                continue
            by_ip[content].append({
                "fqdn": norm_name(r.get("name")), "zone_id": zid,
                "zone_name": zname, "record_id": ss(r.get("id")),
                "content": content, "proxied": truthy(r.get("proxied")),
                "ttl": ttl_of(r)})
    for ip in by_ip:
        by_ip[ip] = sorted(by_ip[ip], key=lambda d: d["fqdn"])
    out_instances = []
    for inst in instances:
        out_instances.append({**inst, "domains": by_ip.get(inst["ip"], [])})
    return {"ok": True, "bindings": by_ip, "instances": out_instances,
            "scanned": scanned, "total_zones": total,
            "truncated": truncated, "workers": workers,
            "warnings": warnings}


def domains_for_ip(inp):
    ip = ss(inp.get("ip")).strip()
    profile = ss(inp.get("profile"))
    key = f"{profile}/{ip}"
    now = num(inp.get("now")) or 0
    if not ip:
        return {"ok": True, "status": "no_ip", "ip": ip, "domains": [],
                "warnings": [], "cached": False, "key": key, "store": None}
    cache = dct(inp.get("cache"))
    entry = dct(cache.get(key))
    expires = num(entry.get("expires_at", entry.get("expires")))
    if entry and expires is not None and now < expires:
        return {"ok": True, "status": ss(entry.get("status")) or "ok",
                "ip": ip, "domains": copy.deepcopy(lst(entry.get("domains"))),
                "warnings": copy.deepcopy(lst(entry.get("warnings"))),
                "cached": True, "key": key, "store": None}
    if estage(inp) == "collect" or truthy(inp.get("error")):
        return {"ok": False, "status": "unknown", "ip": ip, "domains": [],
                "warnings": [err_text(inp, "查询失败")], "cached": False,
                "key": key, "store": None}
    result = inp.get("result")
    if isinstance(result, dict):
        domains = copy.deepcopy(lst(result.get("domains")))
        warnings = copy.deepcopy(lst(result.get("warnings")))
        status = ss(result.get("status"))
    elif isinstance(result, list):
        domains, warnings, status = copy.deepcopy(result), [], ""
    else:
        domains = copy.deepcopy(lst(inp.get("domains")))
        warnings = copy.deepcopy(lst(inp.get("warnings")))
        status = ss(inp.get("status"))
    if not status:
        status = "partial" if warnings else "ok"
    gen = num(inp.get("generation"))
    cur = num(inp.get("current_generation"))
    store = None
    if gen is None or cur is None or gen == cur:
        store = {"key": key, "entry": {
            "domains": domains, "warnings": warnings, "status": status,
            "expires_at": num_json(now + CACHE_TTL)}}
    return {"ok": True, "status": status, "ip": ip, "domains": domains,
            "warnings": warnings, "cached": False, "key": key,
            "store": store}


def clear_bind_cache(inp):
    state = dct(inp.get("state"))
    gen = int(num(state.get("generation", inp.get("generation"))) or 0) + 1
    return {"ok": True, "generation": gen, "cache": {}, "cleared": True,
            "state": {**state, "generation": gen, "cache": {}},
            "calls": [{"op": "clear_cache"}]}


def get_cf_client(inp):
    if truthy(inp.get("configured")):
        return {"ok": True, "source": "configured", "client_present": True,
                "error": None}
    if truthy(inp.get("fallback")):
        return {"ok": True, "source": "fallback", "client_present": True,
                "error": None}
    return {"ok": False, "source": None, "client_present": False,
            "error_kind": "config", "error": "Cloudflare 未配置"}


CF_TEXTS = {
    "zh": {"cf_auth": "❌ Cloudflare 凭据未配置或无效，请先添加凭据。",
           "not_found": "❌ Cloudflare 资源不存在。",
           "rate_limit": "❌ Cloudflare 请求过于频繁，请稍后再试。",
           "cf_failed": "❌ Cloudflare 操作失败。"},
    "en": {"cf_auth": "❌ Cloudflare credentials are missing or invalid.",
           "not_found": "❌ Cloudflare resource not found.",
           "rate_limit": "❌ Cloudflare rate limit, try again later.",
           "cf_failed": "❌ Cloudflare operation failed."},
}


def cf_error_text(inp):
    kind = ekind(inp) or ss(inp.get("kind"))
    lang = "en" if ss(inp.get("lang")) == "en" else "zh"
    code = {"config": "cf_auth", "auth": "cf_auth",
            "not_found": "not_found",
            "rate_limit": "rate_limit"}.get(kind, "cf_failed")
    text = CF_TEXTS[lang][code]
    if truthy(inp.get("error")) and code == "cf_failed":
        text = text + " " + err_text(inp)
    return {"ok": True, "code": code, "kind": kind, "lang": lang,
            "text": text}


def zones_keyboard(zones, idx):
    rows = []
    for zidx, z in enumerate(zones):
        z = dct(z)
        label = ss(z.get("name") or z.get("id") or "?")
        status = ss(z.get("status"))
        if status and status != "active":
            label += f"（{status}）"
        rows.append([btn(label, f"bd:zone:{idx}:{zidx}")])
    rows.append(cancel_row())
    return rows


def bind_reply_helpers(inp):
    mode = ss(inp.get("mode") or inp.get("kind") or "zones")
    idx = ss(inp.get("idx", "0"))
    if mode == "zones":
        zones = lst(inp.get("zones"))
        return {"ok": True, "mode": mode, "text": "🌐 请选择要绑定的区域：",
                "keyboard": zones_keyboard(zones, idx), "calls": []}
    if mode == "cancel":
        return {"ok": True, "mode": mode, "text": "已取消。",
                "keyboard": [], "calls": [{"op": "clear_pending"}],
                "pending": None}
    if mode == "overwrite":
        fqdn = ss(inp.get("fqdn"))
        old = ss(inp.get("existing_content") or inp.get("old"))
        text = f"⚠️ {fqdn} 已指向 {old or '?'}，是否覆盖？"
        return {"ok": True, "mode": mode, "text": text,
                "keyboard": [[btn("✅ 覆盖", "bd:overwrite")], cancel_row()],
                "calls": []}
    if mode in ("clear_pending", "clear_zones"):
        return {"ok": True, "mode": mode, "text": "",
                "keyboard": [], "pending": None, "zones": [],
                "calls": [{"op": mode}]}
    return {"ok": True, "mode": mode, "text": "参数错误。",
            "keyboard": [], "calls": []}


def bind_start(inp):
    idx = inp.get("idx", 0)
    inst_raw = inp.get("inst", inp.get("instance"))
    calls = [{"op": "pop_pending_input"}]
    if not isinstance(inst_raw, dict) or not inst_raw:
        return {"ok": True, "status": "gone", "text": "实例不存在或已过期。",
                "keyboard": [[btn("⬅️ 返回", "o:menu")]], "calls": calls,
                "pending": None, "store": None}
    inst = norm_inst(inst_raw)
    name = inst["name"] or inst["id"][-4:]
    if not inst["ip"]:
        return {"ok": True, "status": "no_ip",
                "text": f"❌ {name} 没有公网 IP，无法绑定域名。",
                "keyboard": [[btn("⬅️ 返回", "o:menu")]], "calls": calls,
                "pending": None, "store": None}
    kind = ekind(inp)
    if kind == "config":
        return {"ok": True, "status": "no_credentials",
                "text": "❌ Cloudflare 凭据未配置，请先添加凭据。",
                "keyboard": [[btn("🔑 添加凭据", "cf:add")],
                             [btn("⬅️ 返回", "o:menu")]],
                "calls": calls, "pending": None, "store": None}
    if kind or estage(inp) in ("collect", "other"):
        cf = cf_error_text({**inp, "error_kind": kind or "other"})
        return {"ok": True, "status": cf["code"], "text": cf["text"],
                "keyboard": [[btn("⬅️ 返回", "o:menu")]], "calls": calls,
                "pending": None, "store": None}
    zones = lst(inp.get("zones"))
    if not zones:
        return {"ok": True, "status": "no_zones",
                "text": "❌ 没有可用的 Cloudflare 区域。",
                "keyboard": [[btn("⬅️ 返回", "o:menu")]], "calls": calls,
                "pending": None, "store": None}
    pending = {"idx": ss(idx), "ip": inst["ip"], "name": name,
               "instance_id": inst["id"]}
    return {"ok": True, "status": "pick_zone",
            "text": f"🌐 为 {name}（{inst['ip']}）绑定域名\n请选择区域：",
            "keyboard": zones_keyboard(zones, ss(idx)), "calls": calls,
            "pending": pending,
            "store": {"zones": zones, "pending": pending}}


def bind_pick_zone(inp):
    pending = dct(inp.get("pending"))
    zones = lst(inp.get("zones"))
    idx = ss(inp.get("idx", pending.get("idx", "")))
    zidx = num(inp.get("zidx"))
    zidx = int(zidx) if zidx is not None else -1
    if not pending or ss(pending.get("idx")) != idx or zidx < 0 \
            or zidx >= len(zones):
        return {"ok": True, "status": "expired", "text": "选择已过期。",
                "keyboard": [[btn("⬅️ 返回", "o:menu")]], "calls": [],
                "pending": None}
    zone = dct(zones[zidx])
    new_pending = {**pending, "zone_id": ss(zone.get("id")),
                   "zone_name": ss(zone.get("name") or zone.get("id")),
                   "awaiting_input": True}
    return {"ok": True, "status": "input",
            "text": f"✏️ 请输入要绑定的子域名（区域 {new_pending['zone_name']}，"
                    "根域名填 @）：",
            "keyboard": [cancel_row()], "calls": [],
            "pending": new_pending}


def bind_overwrite(inp):
    pending = dct(inp.get("pending"))
    existing = pending.get("existing")
    existing = dct(existing) if isinstance(existing, dict) else {}
    fqdn = ss(pending.get("fqdn"))
    if not existing and not pending.get("existing_id"):
        return {"ok": True, "status": "expired", "text": "选择已过期。",
                "keyboard": [[btn("⬅️ 返回", "o:menu")]], "calls": [],
                "pending": None, "clear_cache": False}
    if not fqdn:
        return {"ok": True, "status": "expired", "text": "选择已过期。",
                "keyboard": [[btn("⬅️ 返回", "o:menu")]], "calls": [],
                "pending": None, "clear_cache": False}
    kind = ekind(inp)
    if kind or estage(inp):
        cf = cf_error_text({**inp, "error_kind": kind or "other"})
        return {"ok": True, "status": cf["code"], "text": cf["text"],
                "keyboard": [cancel_row()], "calls": [],
                "pending": pending, "clear_cache": False}
    ip = ss(pending.get("ip")).strip()
    call = {"op": "update_record", "zone_id": ss(pending.get("zone_id")),
            "record_id": ss(existing.get("id") or pending.get("existing_id")),
            "type": "A", "name": fqdn, "content": ip,
            "proxied": truthy(existing.get("proxied",
                                            pending.get("proxied"))),
            "ttl": ttl_of(existing, pending)}
    old = ss(existing.get("content") or pending.get("existing_content"))
    return {"ok": True, "status": "done_updated",
            "text": f"✅ 已更新 {fqdn}：{old or '?'} → {ip}",
            "keyboard": [[btn("⬅️ 返回", "o:menu")]],
            "calls": [call, {"op": "clear_pending"}, {"op": "clear_cache"}],
            "pending": None, "clear_cache": True}


def bind_retry_keyboard(inp):
    return {"ok": True, "text": ss(inp.get("text")) or "同步失败，可重试。",
            "keyboard": [[btn("🔄 重试同步", "bd:resync")], cancel_row()],
            "calls": []}


def bind_resync(inp):
    pending = dct(inp.get("pending"))
    old = ss(pending.get("old", inp.get("old", ""))).strip()
    new = ss(pending.get("new", inp.get("new", ""))).strip()
    if not old or not new:
        return {"ok": True, "status": "expired", "text": "选择已过期。",
                "keyboard": [[btn("⬅️ 返回", "o:menu")]], "calls": [],
                "pending": None}
    result = dct(inp.get("result"))
    if not result:
        result = sync_records({**inp, "old": old, "new": new})
    failed = lst(result.get("failed"))
    errors = lst(result.get("errors"))
    if failed or ss(result.get("status")) in ("failed", "partial"):
        names = "、".join(ss(dct(f).get("name") or dct(f).get("zone"))
                           for f in failed) or "-"
        first = ss(dct(errors[0]).get("error")) if errors else "同步失败"
        return {"ok": True, "status": ss(result.get("status")) or "failed",
                "text": f"❌ 同步失败：{names}\n{first}",
                "keyboard": bind_retry_keyboard({})["keyboard"],
                "calls": [], "pending": pending, "result": result}
    updated = lst(result.get("updated"))
    names = "、".join(ss(dct(u).get("name")) for u in updated) or "-"
    return {"ok": True, "status": ss(result.get("status")) or "ok",
            "text": f"✅ 已同步：{names}",
            "keyboard": [[btn("⬅️ 返回", "o:menu")]],
            "calls": [{"op": "clear_pending"}], "pending": None,
            "result": result}


def parse_int(s):
    try:
        return int(ss(s))
    except ValueError:
        return -1


def bind_callback(inp):
    data = ss(inp.get("data"))
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 and parts[0] == "bd" else ""
    out = {"ok": True, "action": action or "param", "idx": None,
           "zidx": None, "calls": [{"op": "answer"}],
           "text": "", "keyboard": [], "pending": dct(inp.get("pending")) or None}
    if action == "start":
        out["idx"] = parse_int(parts[2]) if len(parts) > 2 else -1
        out["dispatch"] = "bind_start"
    elif action == "zone":
        out["idx"] = parse_int(parts[2]) if len(parts) > 2 else -1
        out["zidx"] = parse_int(parts[3]) if len(parts) > 3 else -1
        out["dispatch"] = "bind_pick_zone"
    elif action == "resync":
        out["dispatch"] = "bind_resync"
    elif action == "overwrite":
        out["dispatch"] = "bind_overwrite"
    elif action == "cancel":
        out.update({"dispatch": "cancel", "text": "已取消。",
                    "pending": None})
        out["calls"].append({"op": "clear_pending"})
    else:
        out.update({"action": "param", "dispatch": None, "text": "参数错误。"})
    return out


def bind_text_input(inp):
    pending = dct(inp.get("pending"))
    if not pending or not (pending.get("zone_id") or pending.get("zone_name")):
        return {"ok": True, "handled": False, "status": "no_pending",
                "text": "", "keyboard": [], "calls": [],
                "pending": pending or None}
    text = ss(inp.get("text")).strip()
    v = validate_subdomain({"text": text})
    if not v["valid"]:
        return {"ok": True, "handled": True, "status": "invalid",
                "text": "❌ 子域名格式不正确，请重新输入（根域名填 @）：",
                "keyboard": [cancel_row()], "calls": [], "pending": pending}
    fqdn = build_fqdn({"sub": v["value"],
                       "zone": pending.get("zone_name")})["fqdn"]
    kind = ekind(inp)
    if kind or estage(inp):
        cf = cf_error_text({**inp, "error_kind": kind or "other"})
        return {"ok": True, "handled": True, "status": cf["code"],
                "text": cf["text"], "keyboard": [cancel_row()], "calls": [],
                "pending": pending, "fqdn": fqdn}
    existing = inp.get("record", inp.get("existing"))
    if existing is None and lst(inp.get("records")):
        existing = find_existing_record(
            {"records": inp.get("records"), "fqdn": fqdn})["record"]
    res = bind_record({"existing": existing, "ip": pending.get("ip"),
                       "fqdn": fqdn, "zone_id": pending.get("zone_id"),
                       "overwrite": False,
                       "created": inp.get("created"),
                       "proxied": inp.get("proxied"), "ttl": inp.get("ttl")})
    if res["status"] == "conflict":
        ex = dct(res["record"])
        new_pending = {**pending, "fqdn": fqdn, "existing": ex,
                       "existing_id": ss(ex.get("id")),
                       "existing_content": res["existing_content"],
                       "proxied": truthy(ex.get("proxied")),
                       "ttl": ttl_of(ex)}
        return {"ok": True, "handled": True, "status": "conflict",
                "text": f"⚠️ {fqdn} 已指向 {res['existing_content'] or '?'}，"
                        f"是否覆盖为 {ss(pending.get('ip'))}？",
                "keyboard": [[btn("✅ 覆盖", "bd:overwrite")], cancel_row()],
                "calls": [], "pending": new_pending, "fqdn": fqdn}
    verb = "已存在" if res["status"] == "exists_same" else "已绑定"
    return {"ok": True, "handled": True, "status": res["status"],
            "text": f"✅ {verb} {fqdn} → {ss(pending.get('ip'))}",
            "keyboard": [[btn("⬅️ 返回", "o:menu")]],
            "calls": res["calls"] + [{"op": "clear_pending"}],
            "pending": None, "fqdn": fqdn, "clear_cache": res["clear_cache"]}


def fetch_bind_instances(inp):
    if estage(inp) == "fetch" or truthy(inp.get("error")):
        return {"ok": False, "status": "load_failed", "instances": [],
                "error": err_text(inp, "实例列表加载失败")}
    out = []
    for raw in lst(inp.get("instances")):
        inst = norm_inst(raw)
        if inst["state"].upper() in ("TERMINATED", "TERMINATING"):
            continue
        out.append(inst)
    return {"ok": True, "status": "ok", "instances": out, "error": None}


def overview_instances(result):
    insts = lst(result.get("instances"))
    if insts:
        return [dct(x) for x in insts]
    bindings = dct(result.get("bindings"))
    return [{"id": "", "name": ip, "ip": ip, "state": "",
             "domains": lst(domains)} for ip, domains in bindings.items()]


def bind_overview(inp):
    result = dct(inp.get("result"))
    status = ss(inp.get("status") or result.get("status"))
    lang = "en" if ss(inp.get("lang")) == "en" else "zh"
    title = "🌐 Domain bindings" if lang == "en" else "🌐 域名绑定总览"
    lines = [title]
    if status == "not_configured":
        lines.append("❌ Cloudflare 凭据未配置。")
        return {"ok": True, "status": status,
                "text": "\n".join(lines)[:4000]}
    if status == "error":
        lines.append("❌ 查询失败：" + err_text(inp, ss(result.get("error")) or "查询失败"))
        return {"ok": True, "status": status,
                "text": "\n".join(lines)[:4000]}
    for w in lst(result.get("warnings")):
        lines.append(f"⚠️ {ss(w)}")
    insts = overview_instances(result)
    if not insts:
        lines.append("暂无实例。")
    for inst in insts:
        name = ss(inst.get("name") or inst.get("id") or "?")
        ip = ss(inst.get("ip"))
        state = ss(inst.get("state"))
        lines.append(f"🖥️ {name} {ip or '-'} {state}".rstrip())
        domains = lst(inst.get("domains"))
        if domains:
            lines.append("  🔗 " + "、".join(
                ss(dct(d).get("fqdn") or dct(d).get("name")) for d in domains))
        elif not ip:
            lines.append("  （无公网 IP）")
        elif status not in ("", "ok"):
            lines.append("  （未知）")
        else:
            lines.append("  （未绑定）")
    lines.append("点实例查看详情/绑定/解绑。")
    return {"ok": True, "status": status or "ok",
            "text": "\n".join(lines)[:4000]}


def handle_domains(inp):
    fetched = fetch_bind_instances(inp)
    if not fetched["ok"]:
        return {"ok": True, "status": "load_failed",
                "text": "❌ 实例列表加载失败：" + fetched["error"],
                "keyboard": [[btn("⬅️ 返回", "o:menu")]],
                "calls": [], "store": None, "result": None}
    instances = fetched["instances"]
    kind = ekind(inp)
    result_in = inp.get("result")
    if kind == "config":
        status = "not_configured"
        result = {"instances": [{**i, "domains": []} for i in instances],
                  "bindings": {}, "warnings": [], "status": status}
    elif kind or estage(inp) == "collect":
        status = "error"
        result = {"instances": [{**i, "domains": []} for i in instances],
                  "bindings": {}, "warnings": [], "status": status,
                  "error": err_text(inp, "查询失败")}
    elif isinstance(result_in, dict) and result_in:
        result = copy.deepcopy(result_in)
        if not lst(result.get("instances")):
            bindings = dct(result.get("bindings"))
            result["instances"] = [
                {**i, "domains": lst(bindings.get(i["ip"]))}
                for i in instances]
        status = ss(result.get("status")) or (
            "partial" if lst(result.get("warnings")) else "ok")
        result["status"] = status
    else:
        result = collect_bindings({**inp, "instances": instances})
        status = "partial" if result["warnings"] else "ok"
        result = {**result, "status": status}
    rows = []
    for idx, inst in enumerate(overview_instances(result)):
        label = ss(inst.get("name") or inst.get("id") or "?")
        rows.append([btn(f"🖥️ {label}", f"dom:inst:{idx}")])
    rows.append([btn("⬅️ 返回", "o:menu")])
    overview = bind_overview({"result": result, "status": status,
                              "error": inp.get("error"),
                              "lang": inp.get("lang")})
    return {"ok": True, "status": status, "text": overview["text"],
            "keyboard": rows, "calls": [{"op": "store_instances"}],
            "store": {"instances": instances, "result": result,
                      "status": status},
            "result": result}


def bind_detail(inp):
    result = dct(inp.get("result"))
    status = ss(inp.get("status") or result.get("status"))
    insts = overview_instances(result)
    idx = num(inp.get("idx"))
    idx = int(idx) if idx is not None else -1
    if idx < 0 or idx >= len(insts):
        return {"ok": True, "status": "expired", "text": "选择已过期。",
                "keyboard": [[btn("⬅️ 返回列表", "dom:list")]], "calls": []}
    inst = insts[idx]
    name = ss(inst.get("name") or inst.get("id") or "?")
    ip = ss(inst.get("ip"))
    lines = [f"🌐 {name}", f"IP：{ip or '-'}"]
    if ss(inst.get("state")):
        lines.append(f"状态：{ss(inst.get('state'))}")
    domains = lst(inst.get("domains"))
    rows = [[btn("➕ 绑定域名", f"bd:start:{idx}")]]
    if domains:
        for didx, d in enumerate(domains):
            fqdn = ss(dct(d).get("fqdn") or dct(d).get("name"))
            lines.append(f"🔗 {fqdn}")
            rows.append([btn(f"🔓 解绑 {fqdn}", f"dom:unbind:{idx}:{didx}")])
    elif status not in ("", "ok"):
        lines.append("绑定状态未知（部分查询失败）。" if status == "partial"
                     else "绑定状态未知。")
    elif not ip:
        lines.append("无公网 IP，无法绑定。")
    else:
        lines.append("尚未绑定域名。")
    lines.append("绑定后 DNS 记录指向该实例公网 IP。")
    rows.append([btn("⬅️ 返回列表", "dom:list")])
    return {"ok": True, "status": status or "ok", "idx": idx,
            "text": "\n".join(lines)[:4000], "keyboard": rows, "calls": []}


def bind_unbind_confirm(inp):
    result = dct(inp.get("result"))
    insts = overview_instances(result)
    idx = num(inp.get("idx"))
    idx = int(idx) if idx is not None else -1
    didx = num(inp.get("didx"))
    didx = int(didx) if didx is not None else -1
    domain = None
    if 0 <= idx < len(insts):
        domains = lst(insts[idx].get("domains"))
        if 0 <= didx < len(domains):
            domain = dct(domains[didx])
    if not domain or not ss(domain.get("zone_id")) \
            or not ss(domain.get("record_id")):
        return {"ok": True, "status": "expired", "text": "选择已过期。",
                "keyboard": [[btn("⬅️ 返回列表", "dom:list")]],
                "calls": [], "pending": None}
    fqdn = ss(domain.get("fqdn") or domain.get("name"))
    pending = {"zone_id": ss(domain.get("zone_id")),
               "record_id": ss(domain.get("record_id")), "fqdn": fqdn,
               "content": ss(domain.get("content")), "idx": idx,
               "didx": didx}
    return {"ok": True, "status": "confirm",
            "text": f"⚠️ 确认解绑 {fqdn}（{pending['content'] or '-'}）？",
            "keyboard": [[btn("✅ 确认解绑", "dom:unbind_yes")],
                         [btn("❌ 取消", f"dom:inst:{idx}")]],
            "calls": [], "pending": pending}


def bind_unbind_yes(inp):
    pending = dct(inp.get("pending"))
    calls = [{"op": "pop_pending"}]
    if not pending.get("zone_id") or not pending.get("record_id"):
        return {"ok": True, "status": "expired", "text": "选择已过期。",
                "keyboard": [[btn("⬅️ 返回列表", "dom:list")],
                             [btn("⬅️ 返回", "o:menu")]],
                "calls": calls, "pending": None, "clear_cache": False}
    kind = ekind(inp)
    if kind or estage(inp):
        cf = cf_error_text({**inp, "error_kind": kind or "other"})
        return {"ok": True, "status": cf["code"], "text": cf["text"],
                "keyboard": [[btn("⬅️ 返回列表", "dom:list")]],
                "calls": calls, "pending": None, "clear_cache": False}
    if lst(inp.get("records")):
        res = safe_unbind({
            "zone_id": pending.get("zone_id"),
            "records": inp.get("records"),
            "record_id": pending.get("record_id"),
            "expected_fqdn": pending.get("fqdn"),
            "expected_content": pending.get("content")})
        if not res["ok"]:
            return {"ok": True, "status": res["status"],
                    "text": "❌ " + res["error"],
                    "keyboard": [[btn("⬅️ 返回列表", "dom:list")]],
                    "calls": calls, "pending": None, "clear_cache": False}
        calls += res["calls"]
    else:
        calls.append({"op": "delete_record",
                      "zone_id": ss(pending.get("zone_id")),
                      "record_id": ss(pending.get("record_id"))})
    calls.append({"op": "clear_cache"})
    return {"ok": True, "status": "done",
            "text": f"✅ 已解绑 {ss(pending.get('fqdn'))}",
            "keyboard": [[btn("⬅️ 返回列表", "dom:list")],
                         [btn("⬅️ 返回", "o:menu")]],
            "calls": calls, "pending": None, "clear_cache": True}


def domains_callback(inp):
    data = ss(inp.get("data"))
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 and parts[0] == "dom" else ""
    out = {"ok": True, "action": action or "param", "idx": None,
           "didx": None, "calls": [{"op": "answer"}], "text": "",
           "keyboard": []}
    if action == "list":
        out["dispatch"] = "handle_domains"
    elif action == "inst":
        out["idx"] = parse_int(parts[2]) if len(parts) > 2 else -1
        out["dispatch"] = "bind_detail"
    elif action == "unbind":
        out["idx"] = parse_int(parts[2]) if len(parts) > 2 else -1
        out["didx"] = parse_int(parts[3]) if len(parts) > 3 else -1
        out["dispatch"] = "bind_unbind_confirm"
    elif action == "unbind_yes":
        out["dispatch"] = "bind_unbind_yes"
    else:
        out.update({"action": "param", "dispatch": None, "text": "参数错误。"})
    return out


OPS = {
    "validate_subdomain": validate_subdomain,
    "build_fqdn": build_fqdn,
    "find_existing_record": find_existing_record,
    "bind_record": bind_record,
    "safe_unbind": safe_unbind,
    "sync_records": sync_records,
    "normalize_bind_instance": normalize_bind_instance,
    "collect_bindings": collect_bindings,
    "domains_for_ip": domains_for_ip,
    "clear_bind_cache": clear_bind_cache,
    "get_cf_client": get_cf_client,
    "cf_error_text": cf_error_text,
    "bind_reply_helpers": bind_reply_helpers,
    "bind_start": bind_start,
    "bind_pick_zone": bind_pick_zone,
    "bind_overwrite": bind_overwrite,
    "bind_retry_keyboard": bind_retry_keyboard,
    "bind_resync": bind_resync,
    "bind_callback": bind_callback,
    "bind_text_input": bind_text_input,
    "fetch_bind_instances": fetch_bind_instances,
    "bind_overview": bind_overview,
    "handle_domains": handle_domains,
    "bind_detail": bind_detail,
    "bind_unbind_confirm": bind_unbind_confirm,
    "bind_unbind_yes": bind_unbind_yes,
    "domains_callback": domains_callback,
}
