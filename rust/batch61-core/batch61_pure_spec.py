"""Batch61 pure-logic spec mirror: web/routes/volumes (VERSION 3.42).

Synthetic profile/OCID only. Side effects (cache clears) are markers.
"""
ATTACHED = ("ATTACHED", "ATTACHING")
TTL = 30


def _d(v):
    return v if isinstance(v, dict) else {}


def _l(v):
    return v if isinstance(v, list) else []


def _num(v):
    if isinstance(v, bool):
        return int(v)
    return v if isinstance(v, (int, float)) else 0


def _key_str(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "True" if v else "False"
    return v if isinstance(v, str) else str(v)


def _err_resp(stage, text):
    if isinstance(stage, str) and stage.endswith("_oci"):
        return {"status": 502,
                "body": {"ok": False, "error": f"<oci_error:{text or ''}>"}}
    return {"status": 400, "body": {"ok": False, "error": text}}


def clear_volumes_cache(inp):
    cache = _l(inp.get("cache"))
    profile = inp.get("profile")
    if profile is None:
        return []
    out = []
    for e in cache:
        key = _d(e).get("key")
        if isinstance(key, list) and key and key[0] == profile:
            continue
        out.append(e)
    return out


def attachment_map(inp):
    ads = []
    for v in _l(inp.get("volumes")):
        ad = _d(v).get("availability-domain")
        if ad and ad not in ads:
            ads.append(ad)
    results = _d(inp.get("results"))
    mapping = {}
    for ad in ads:
        entry = _d(results.get(ad))
        if entry.get("error"):
            continue
        for att in _l(entry.get("attachments")):
            if isinstance(att, dict):
                mapping[_key_str(att.get("boot-volume-id"))] = att
    return {"ads": ads, "attachments": mapping}


def instance_name_map(inp):
    if inp.get("error"):
        return {}
    out = {}
    for inst in _l(inp.get("instances")):
        if isinstance(inst, dict):
            out[_key_str(inst.get("id"))] = inst.get("display-name")
    return out


def _format_volume(volume, attachment, instance_name):
    v = _d(volume)
    att = attachment if isinstance(attachment, dict) else None
    att_state = att.get("lifecycle-state") if att else None
    instance_id = (att.get("instance-id") if att else None) \
        or v.get("instance-id")
    return {
        "volumeId": v.get("id"),
        "attachmentId": att.get("id") if att else None,
        "displayName": v.get("display-name"),
        "sizeInGBs": v.get("size-in-gbs"),
        "vpusPerGB": v.get("vpus-per-gb"),
        "lifecycleState": v.get("lifecycle-state"),
        "instanceId": instance_id,
        "instanceName": instance_name,
        "attached": att_state in ATTACHED,
        "attachmentState": att_state,
        "availabilityDomain": v.get("availability-domain"),
        "timeCreated": v.get("time-created"),
        "id": v.get("id"),
        "display-name": v.get("display-name"),
        "size-in-gbs": v.get("size-in-gbs"),
        "vpus-per-gb": v.get("vpus-per-gb"),
        "lifecycle-state": v.get("lifecycle-state"),
        "availability-domain": v.get("availability-domain"),
        "time-created": v.get("time-created"),
    }


def format_volume(inp):
    return _format_volume(inp.get("volume"), inp.get("attachment"),
                          inp.get("instance_name"))


def format_volumes(inp):
    attachments = _d(inp.get("attachments"))
    names = _d(inp.get("names"))
    out = []
    for v in _l(inp.get("volumes")):
        vol = _d(v)
        att = attachments.get(_key_str(vol.get("id")))
        att = att if isinstance(att, dict) else None
        instance_id = (att.get("instance-id") if att else None) \
            or vol.get("instance-id")
        out.append(_format_volume(vol, att,
                                  names.get(_key_str(instance_id))))
    return {"workers": 2, "volumes": out}


def _cache_lookup(cache, key, now):
    for e in _l(cache):
        entry = _d(e)
        if entry.get("key") == key and _num(now) < _num(entry.get("expires")):
            return entry
    return None


def _cache_store(cache, key, expires, payload):
    out, replaced = [], False
    for e in _l(cache):
        if _d(e).get("key") == key and not replaced:
            out.append({"key": key, "expires": expires, "payload": payload})
            replaced = True
        else:
            out.append(e)
    if not replaced:
        out.append({"key": key, "expires": expires, "payload": payload})
    return out


def volumes_payload(inp):
    cache = _l(inp.get("cache"))
    key = [inp.get("profile"), inp.get("region"), "list"]
    now = _num(inp.get("now"))
    if not inp.get("refresh"):
        hit = _cache_lookup(cache, key, now)
        if hit is not None:
            return {"cached": True, "payload": hit.get("payload"),
                    "cache": cache}
    payload = {"ok": True, "profile": inp.get("profile"),
               "region": inp.get("region"),
               "volumes": _l(inp.get("volumes"))}
    return {"cached": False, "payload": payload,
            "cache": _cache_store(cache, key, now + TTL, payload)}


def _list_route(inp, orphans):
    stage = inp.get("error_stage")
    if stage:
        return _err_resp(stage, inp.get("error_text"))
    profile_name = inp.get("profile") or inp.get("default_profile")
    region = inp.get("cli_region") or inp.get("region")
    volumes = _l(_d(inp.get("payload")).get("volumes"))
    if orphans:
        volumes = [v for v in volumes
                   if _d(v).get("lifecycleState") == "AVAILABLE"
                   and not _d(v).get("attached")]
    return {"status": 200,
            "body": {"ok": True, "profile": profile_name, "region": region,
                     "volumes": volumes},
            "cache_key": [profile_name, region, "list"],
            "refresh": bool(inp.get("refresh"))}


def orphans_route(inp):
    return _list_route(inp, True)


def volumes_list_route(inp):
    return _list_route(inp, False)


def volume_detail_route(inp):
    cache = _l(inp.get("cache"))
    profile_name = inp.get("profile") or inp.get("default_profile")
    region = inp.get("cli_region") or inp.get("region")
    key = [profile_name, region, f"detail:{inp.get('volume_id')}"]
    now = _num(inp.get("now"))
    if not inp.get("refresh"):
        hit = _cache_lookup(cache, key, now)
        if hit is not None:
            return {"status": 200, "body": hit.get("payload"),
                    "cached": True, "cache": cache}
    stage = inp.get("error_stage")
    if stage:
        resp = _err_resp(stage, inp.get("error_text"))
        resp["cached"] = False
        resp["cache"] = cache
        return resp
    payload = {"ok": True, "volume": inp.get("volume")}
    return {"status": 200, "body": payload, "cached": False,
            "cache": _cache_store(cache, key, now + TTL, payload)}


def _clear_markers(inp, extra):
    profile = inp.get("profile") or inp.get("default_profile")
    markers = [{"cache": "volumes", "profile": profile}]
    if extra:
        markers.append({"cache": "cloudreport"})
        markers.append({"cache": "quota", "profile": profile})
    return markers


def volume_resize_route(inp):
    stage = inp.get("error_stage")
    if stage and not str(stage).startswith("resize_"):
        resp = _err_resp(stage, inp.get("error_text"))
        resp["clear"] = []
        return resp
    current = inp.get("current")
    if isinstance(current, dict):
        current_gb = current.get("size-in-gbs")
        if current_gb is None:
            current_gb = current.get("sizeInGBs")
    else:
        current_gb = current
    size = inp.get("size")
    if current_gb is not None and isinstance(size, (int, float)) \
            and not isinstance(size, bool) \
            and isinstance(current_gb, (int, float)) \
            and not isinstance(current_gb, bool) and size <= current_gb:
        return {"status": 400,
                "body": {"ok": False,
                         "error": f"新容量 {size}GB 必须大于当前容量 "
                                  f"{current_gb}GB"},
                "clear": []}
    if stage:
        resp = _err_resp(stage, inp.get("error_text"))
        resp["clear"] = []
        return resp
    return {"status": 200,
            "body": {"ok": True, "volume": inp.get("volume")},
            "clear": _clear_markers(inp, True)}


def volume_vpus_route(inp):
    stage = inp.get("error_stage")
    if stage:
        resp = _err_resp(stage, inp.get("error_text"))
        resp["clear"] = []
        return resp
    return {"status": 200,
            "body": {"ok": True, "volume": inp.get("volume")},
            "clear": _clear_markers(inp, False),
            "underlying_validation": "vpus"}


def volume_delete_route(inp):
    stage = inp.get("error_stage")
    if stage:
        resp = _err_resp(stage, inp.get("error_text"))
        resp["clear"] = []
        return resp
    return {"status": 200,
            "body": {"ok": True, "volume_id": inp.get("volume_id")},
            "clear": _clear_markers(inp, True)}


def volumes_body_required(inp):
    return {"resize": {"size_in_gbs": "int", "required": ["size_in_gbs"]},
            "vpus": {"vpus_per_gb": "int", "required": ["vpus_per_gb"]}}


def volumes_constants(inp):
    return {"cache_ttl": TTL, "attached_states": list(ATTACHED),
            "workers": 2,
            "routes": [
                {"method": "GET", "path": "/api/volumes/orphans"},
                {"method": "GET", "path": "/api/volumes"},
                {"method": "GET", "path": "/api/volumes/{volume_id}"},
                {"method": "POST",
                 "path": "/api/volumes/{volume_id}/resize"},
                {"method": "POST", "path": "/api/volumes/{volume_id}/vpus"},
                {"method": "DELETE", "path": "/api/volumes/{volume_id}"},
            ]}


OPS = {
    "clear_volumes_cache": clear_volumes_cache,
    "attachment_map": attachment_map,
    "instance_name_map": instance_name_map,
    "format_volume": format_volume,
    "format_volumes": format_volumes,
    "volumes_payload": volumes_payload,
    "orphans_route": orphans_route,
    "volumes_list_route": volumes_list_route,
    "volume_detail_route": volume_detail_route,
    "volume_resize_route": volume_resize_route,
    "volume_vpus_route": volume_vpus_route,
    "volume_delete_route": volume_delete_route,
    "volumes_body_required": volumes_body_required,
    "volumes_constants": volumes_constants,
}
