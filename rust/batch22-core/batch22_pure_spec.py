#!/usr/bin/env python3
"""Reconstructed pure-logic spec: oci/images (VERSION 3.42).
Mirror of老大 spec text; ambiguities in SPEC.md. Fake image OCIDs only.
select/resolve return [bool, value]."""


def ocid_region(image_id):
    if not isinstance(image_id, str):
        return None
    parts = image_id.split(".")
    if len(parts) < 4 or parts[:3] != ["ocid1", "image", "oc1"] or not parts[3]:
        return None
    return parts[3].lower()


def image_field(item, names):
    if not item or not isinstance(item, dict):
        item = {}
    for name in names or []:
        value = item.get(name)
        if value is not None:
            return value
    return None


def arch_from_name(name):
    if not isinstance(name, str):
        return None
    low = name.lower()
    if "aarch64" in low or "arm64" in low:
        return "aarch64"
    if "x86_64" in low or "amd64" in low:
        return "x86_64"
    return None


def select_region_image(images, region, arch, os_name, os_version):
    if arch not in ("aarch64", "x86_64"):
        return [False, f"未知的镜像架构：{arch!r}（只支持 aarch64 / x86_64）"]
    if not region or not str(region).strip():
        return [False, "未指定区域：无法按区域解析系统镜像"]
    region = str(region).strip().lower()
    if not isinstance(images, list):
        return [False, f"列出 {region} 区的 {os_name} {os_version} 镜像失败："
                       "镜像列表返回异常（不是列表）"]
    candidates = []
    for item in images:
        if not isinstance(item, dict):
            continue
        name = image_field(item, ["display-name", "display_name"])
        inferred = arch_from_name(name)
        if inferred is None and arch == "x86_64":
            inferred = "x86_64"
        if inferred != arch:
            continue
        image_id = image_field(item, ["id"])
        if not image_id:
            continue
        created = str(image_field(item, ["time-created", "time_created"]) or "")
        candidates.append((created, image_id))
    if not candidates:
        return [False, f"在 {region} 区找不到 {arch} 架构的 {os_name} {os_version} "
                       f"镜像：请确认该区域有该系统镜像，或先在 region_plans.json "
                       f"里给该账号+区域配好镜像 OCID。"]
    candidates.sort(key=lambda c: c[0])  # stable
    return [True, candidates[-1][1]]


def resolve_fallback(lookup_ok, lookup_value, lookup_error, region, fallback_id):
    if lookup_ok:
        return [True, lookup_value]
    fallback = fallback_id.strip() if isinstance(fallback_id, str) else ""
    if fallback and "xxxxxxxx" not in fallback:
        if ocid_region(fallback) == str(region).lower():
            return [True, fallback]
    return [False, f"{lookup_error}（fallback 镜像不是 {region} 区的有效 OCID，"
                   "未回落到异区镜像）"]


OPS = {
    "ocid_region": lambda i: ocid_region(i.get("image_id")),
    "image_field": lambda i: image_field(i.get("item"), i.get("names")),
    "arch_from_name": lambda i: arch_from_name(i.get("name")),
    "select_region_image": lambda i: select_region_image(
        i.get("images"), i.get("region"), i.get("arch"),
        i.get("os_name"), i.get("os_version")),
    "resolve_fallback": lambda i: resolve_fallback(
        i.get("lookup_ok"), i.get("lookup_value"), i.get("lookup_error"),
        i.get("region"), i.get("fallback_id")),
}


def run_op(op, inp):
    return OPS[op](inp)
