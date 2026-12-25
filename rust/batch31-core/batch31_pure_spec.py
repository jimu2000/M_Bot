#!/usr/bin/env python3
"""batch31 pure spec: oci/iam_profile_binding + objectstorage (VERSION 3.42).

Mirror of the spec relayed 2026-12-25; synthetic profile names only.
Pure logic: no network/file/env/time.
"""
import re

BUCKET_FIELDS = ["name", "time-created", "public-access-type", "storage-tier"]
OBJECT_FIELDS = ["name", "size", "time-created"]
_BUCKET_RE = re.compile(r"[a-z0-9][a-z0-9.\-]{0,62}")


def parse_allowlist(value):
    if not isinstance(value, str):
        return None
    items = [p.strip() for p in value.split(",")]
    items = [p for p in items if p]
    return items or None


def bound_profile(default, allowlist):
    if allowlist:
        if default and default in allowlist:
            return default
        return allowlist[0]
    return default or ""


def profile_allowed(profile, configured, allowlist):
    if not profile:
        return True
    if allowlist is not None:
        return profile in allowlist
    if configured is not None:
        return profile in configured
    return True


def resolve_profile(requested, default, configured, allowlist):
    if not requested:
        return [bound_profile(default, allowlist), None]
    s = requested.strip()
    if not profile_allowed(s, configured, allowlist):
        return [None,
                f"账号 {s} 不在服务端允许的账号白名单内，请使用面板配置的账号。"]
    return [s, None]


def extract_data(result):
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


def validate_bucket_name(name):
    if isinstance(name, str) and _BUCKET_RE.fullmatch(name):
        return [True, name]
    return [False,
            f"Bucket 名不合法：{name!r}（1-63 字符，小写字母/数字/点/横线，"
            "必须以字母或数字开头）"]


def _simplify(item, fields):
    item = item if isinstance(item, dict) else {}
    return {k: item.get(k) for k in fields}


def simplify_bucket(item):
    return _simplify(item, BUCKET_FIELDS)


def simplify_object(item):
    return _simplify(item, OBJECT_FIELDS)


def namespace_decision(namespace, fetched):
    if namespace:
        return [True, namespace]
    if isinstance(fetched, str) and fetched:
        return [True, fetched]
    return [False, "无法获取对象存储命名空间（SDK 返回异常）"]


def upload_validate(bucket, object_name, file_exists, file_path):
    ok, val = validate_bucket_name(bucket)
    if not ok:
        return [False, val]
    if not object_name or not isinstance(object_name, str):
        return [False, "对象名不能为空"]
    if not file_exists:
        return [False, f"上传文件不存在：{file_path}"]
    return [True, "ok"]


def dispatch(op, inp):
    if op == "parse_allowlist":
        return parse_allowlist(inp.get("value"))
    if op == "bound_profile":
        return bound_profile(inp.get("default"), inp.get("allowlist"))
    if op == "profile_allowed":
        return profile_allowed(inp.get("profile"), inp.get("configured"),
                               inp.get("allowlist"))
    if op == "resolve_profile":
        return resolve_profile(inp.get("requested"), inp.get("default"),
                               inp.get("configured"), inp.get("allowlist"))
    if op == "extract_data":
        return extract_data(inp.get("result"))
    if op == "validate_bucket_name":
        return validate_bucket_name(inp.get("name"))
    if op == "simplify_bucket":
        return simplify_bucket(inp.get("item"))
    if op == "simplify_object":
        return simplify_object(inp.get("item"))
    if op == "namespace_decision":
        return namespace_decision(inp.get("namespace"), inp.get("fetched"))
    if op == "upload_validate":
        return upload_validate(inp.get("bucket"), inp.get("object_name"),
                               inp.get("file_exists"), inp.get("file_path"))
    raise ValueError(op)
