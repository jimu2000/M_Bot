#!/usr/bin/env python3
"""batch44 pure spec: web/oci_cache (VERSION 3.42).

Cache is a list of entries {key:[profile,region,compartment,kind],
expires, value, cli, compartment_id}. Synthetic profile/IP only.
Time is an input; no network/file/env/time access.
"""
import copy

TTL = 30
PREWARM_AHEAD = 10
KINDS = ["instances", "boot_volumes", "vnic_attachments", "vnic_public_ips"]


def _entries(cache):
    return copy.deepcopy(cache) if isinstance(cache, list) else []


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) or isinstance(v, bool)


def _num(v):
    return float(v) if _is_num(v) else None


def make_key(profile, region, compartment, kind):
    return [profile, region, compartment, kind]


def cache_get(cache, key, refresh, now):
    if refresh:
        return None
    now_n = _num(now)
    for entry in _entries(cache):
        if isinstance(entry, dict) and entry and entry.get("key") == key:
            exp = _num(entry.get("expires"))
            if now_n is not None and exp is not None and now_n < exp:
                return entry.get("value")
            return None
    return None


def cache_put(cache, key, value, cli, compartment, now):
    entries = _entries(cache)
    now_n = now if _is_num(now) else 0
    new_entry = {"key": copy.deepcopy(key), "expires": now_n + TTL,
                 "value": copy.deepcopy(value), "cli": copy.deepcopy(cli),
                 "compartment_id": copy.deepcopy(compartment)}
    for i, entry in enumerate(entries):
        if isinstance(entry, dict) and entry.get("key") == key:
            entries[i] = new_entry
            return entries
    entries.append(new_entry)
    return entries


def cache_clear(cache, profile):
    if profile is None:
        return []
    kept = []
    for entry in _entries(cache):
        key = entry.get("key") if isinstance(entry, dict) else None
        if isinstance(key, list) and key and key[0] == profile:
            continue
        kept.append(entry)
    return kept


def cached_decision(cache, key, refresh, now):
    value = cache_get(cache, key, refresh, now)
    if value is not None:
        return ["hit", value]
    return ["load"]


def prewarm_due(cache, now):
    now_n = _num(now)
    due = []
    for entry in _entries(cache):
        if not isinstance(entry, dict):
            continue
        exp = _num(entry.get("expires"))
        if entry.get("cli") is not None and exp is not None \
                and now_n is not None and exp - now_n <= PREWARM_AHEAD:
            due.append({"key": entry.get("key"), "cli": entry.get("cli"),
                        "compartment_id": entry.get("compartment_id")})
    return due


def prewarm_success_count(results):
    count = 0
    for item in results if isinstance(results, list) else []:
        if isinstance(item, dict) and item.get("kind") in KINDS \
                and item.get("success"):
            count += 1
    return count


def vnic_ids(attachments):
    ids = []
    for item in attachments if isinstance(attachments, list) else []:
        if isinstance(item, dict):
            vid = item.get("vnic-id")
            if vid and vid not in ids:
                ids.append(vid)
    return ids


def _py_str(v):
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    return str(v)


def vnic_mapping(ids, results):
    mapping = {}
    id_list = ids if isinstance(ids, list) else []
    res_list = results if isinstance(results, list) else []
    for vid, result in zip(id_list, res_list):
        if isinstance(result, dict) and result.get("success"):
            vnic = result.get("vnic") or {}
            if not isinstance(vnic, dict):
                vnic = {}
            mapping[_py_str(vid) if not isinstance(vid, str) else vid] = {
                "is-primary": bool(vnic.get("is-primary")),
                "public-ip": vnic.get("public-ip")}
        else:
            mapping[_py_str(vid) if not isinstance(vid, str) else vid] = {
                "is-primary": False, "public-ip": None}
    return mapping


def singleflight_decision(inflight, key):
    current = copy.deepcopy(inflight) if isinstance(inflight, list) else []
    if key in current:
        return ["waiter", current]
    return ["leader", current + [copy.deepcopy(key)]]


def cache_constants():
    return {"ttl": TTL, "prewarm_interval": 10, "prewarm_ahead": PREWARM_AHEAD,
            "workers": 5, "kinds": list(KINDS)}


def dispatch(op, inp):
    g = lambda k: inp.get(k)
    if op == "make_key":
        return make_key(g("profile"), g("region"), g("compartment"), g("kind"))
    if op == "cache_get":
        return cache_get(g("cache"), g("key"), g("refresh"), g("now"))
    if op == "cache_put":
        return cache_put(g("cache"), g("key"), g("value"), g("cli"),
                         g("compartment"), g("now"))
    if op == "cache_clear":
        return cache_clear(g("cache"), g("profile"))
    if op == "cached_decision":
        return cached_decision(g("cache"), g("key"), g("refresh"), g("now"))
    if op == "prewarm_due":
        return prewarm_due(g("cache"), g("now"))
    if op == "prewarm_success_count":
        return prewarm_success_count(g("results"))
    if op == "vnic_ids":
        return vnic_ids(g("attachments"))
    if op == "vnic_mapping":
        return vnic_mapping(g("ids"), g("results"))
    if op == "singleflight_decision":
        return singleflight_decision(g("inflight"), g("key"))
    if op == "cache_constants":
        return cache_constants()
    raise KeyError(op)
