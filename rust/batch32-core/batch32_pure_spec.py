#!/usr/bin/env python3
"""batch32 pure spec: oci/volume (VERSION 3.42). Synthetic disks only."""

BOOT_FIELDS = ["id", "display-name", "size-in-gbs", "lifecycle-state",
               "availability-domain", "time-created"]
VOLUME_FIELDS = ["id", "display-name", "size-in-gbs", "lifecycle-state"]
ATTACH_FIELDS = ["boot-volume-id", "instance-id", "lifecycle-state"]


def _get(item, key):
    return item.get(key) if isinstance(item, dict) else None


def simplify_boot_volume(item):
    out = {k: _get(item, k) for k in BOOT_FIELDS}
    if _get(item, "instance-id"):
        out["instance-id"] = _get(item, "instance-id")
    if _get(item, "vpus-per-gb") is not None:
        out["vpus-per-gb"] = _get(item, "vpus-per-gb")
    return out


def simplify_volumes(items):
    if not isinstance(items, list):
        items = []
    return [{k: _get(it, k) for k in VOLUME_FIELDS} for it in items]


def simplify_attachments(items, include_id):
    if not isinstance(items, list):
        items = []
    out = []
    for it in items:
        row = {k: _get(it, k) for k in ATTACH_FIELDS}
        if include_id:
            row["id"] = _get(it, "id")
        out.append(row)
    return out


def orphan_volumes(volumes, attachments):
    if not isinstance(volumes, list):
        volumes = []
    if not isinstance(attachments, list):
        attachments = []
    attached = {_get(a, "boot-volume-id") for a in attachments
                if _get(a, "lifecycle-state") in ("ATTACHED", "ATTACHING")}
    return [v for v in volumes
            if _get(v, "lifecycle-state") == "AVAILABLE"
            and _get(v, "id") not in attached
            and not _get(v, "instance-id")]


def total_gb(volumes):
    if not isinstance(volumes, list):
        volumes = []
    total = 0
    for v in volumes:
        if _get(v, "lifecycle-state") not in ("TERMINATING", "TERMINATED"):
            size = _get(v, "size-in-gbs") or 0
            total += size if isinstance(size, (int, float)) else 0
    return total


def _py_int(value):
    """Python int() approximation. Returns int or None on failure."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return int(value)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        sign = 1
        if s[0] in "+-":
            sign = -1 if s[0] == "-" else 1
            s = s[1:]
        if not s or s.startswith("_") or s.endswith("_") or "__" in s:
            return None
        digits = s.replace("_", "")
        if not digits.isdigit() or not digits.isascii():
            return None
        return sign * int(digits)
    return None


def validate_resize(size):
    n = _py_int(size)
    if n is None or n <= 0:
        return [False, f"size_in_gbs 必须为正整数，收到 {size!r}"]
    return [True, n]


def validate_vpus(value):
    n = _py_int(value)
    if n is None:
        return [False, f"vpus_per_gb 必须是整数，收到 {value!r}"]
    if n not in (10, 20, 30):
        return [False, f"vpus_per_gb 必须是 (10, 20, 30) 之一，收到 {n}"]
    return [True, n]


def dispatch(op, inp):
    if op == "simplify_boot_volume":
        return simplify_boot_volume(inp.get("item"))
    if op == "simplify_volumes":
        return simplify_volumes(inp.get("items"))
    if op == "simplify_attachments":
        return simplify_attachments(inp.get("items"), inp.get("include_id"))
    if op == "orphan_volumes":
        return orphan_volumes(inp.get("volumes"), inp.get("attachments"))
    if op == "total_gb":
        return total_gb(inp.get("volumes"))
    if op == "validate_resize":
        return validate_resize(inp.get("size"))
    if op == "validate_vpus":
        return validate_vpus(inp.get("value"))
    raise ValueError(op)
