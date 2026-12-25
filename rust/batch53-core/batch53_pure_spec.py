#!/usr/bin/env python3
"""batch53 pure-logic spec: web/routes/security_guard+plans+settings.

VERSION 3.42 (老大规格 2026-12-25 17:41 CST). Synthetic instance/profile/proxy.
Shadow pool only: no network/file/env/time; side effects as markers.
Envelope handled by runner/Rust: {schema_version:1, op, input}.
"""

PLAN_FIELDS = ["cron", "shape", "ocpus", "memory_gb", "enabled", "profile",
               "availability_domain", "image_id", "subnet_id", "display_name",
               "ssh_keys_file", "target_cpu"]
PROXY_SCHEMES = ("http://", "https://", "socks5://")


def _text(v):
    if isinstance(v, str):
        return v
    if not v:
        return ""
    return str(v)


def _err(status, msg, **extra):
    out = {"status": status, "body": {"ok": False, "error": msg}}
    out.update(extra)
    return out


def _merged(result):
    body = dict(result) if isinstance(result, dict) else {"result": result}
    body["ok"] = True
    return body


def install_error(i):
    body = {"ok": False, "error": i.get("message")}
    if i.get("log_tail"):
        body["log_tail"] = i["log_tail"]
    if i.get("checks"):
        body["checks"] = i["checks"]
    return {"status": 502, "body": body}


def _downstream_error(error, call):
    e = error if isinstance(error, dict) else {"message": error}
    out = install_error({"message": e.get("message"),
                         "log_tail": e.get("log_tail"),
                         "checks": e.get("checks")})
    out["call"] = call
    return out


def guard_status(i):
    if not _text(i.get("instance_id")).strip():
        return _err(400, "缺少 instance_id（要探测的实例）。", call=None)
    # instance_id passed original (not stripped); profile or None; region as-is.
    call = {"instance_id": i.get("instance_id"),
            "profile": i.get("profile") or None,
            "region": i.get("region")}
    if i.get("error"):
        return _downstream_error(i["error"], call)
    return {"status": 200, "body": _merged(i.get("result")), "call": call}


def guard_install(i):
    if not _text(i.get("instance_id")).strip():
        return _err(400, "缺少 instance_id（要装防护的实例）。", call=None)
    confirmed = bool(i.get("confirmed"))
    call = {"instance_id": i.get("instance_id"),
            "profile": i.get("profile") or None,
            "region": i.get("region"),
            "mode": "install" if confirmed else "preview"}
    if i.get("error"):
        return _downstream_error(i["error"], call)
    if not confirmed:
        return {"status": 200,
                "body": {"ok": True, "needs_confirm": True,
                         "preview": i.get("preview")},
                "call": call}
    return {"status": 200, "body": _merged(i.get("result")), "call": call}


def plans_list(i):
    return {"status": 200, "body": {"ok": True, "plans": i.get("plans")}}


def plan_create(i):
    body = i.get("body") if isinstance(i.get("body"), dict) else {}
    call = {f: body.get(f) for f in PLAN_FIELDS}
    if "enabled" not in body:
        call["enabled"] = True
    if i.get("error"):
        return _err(400, i["error"], refresh=False, call=call)
    return {"status": 201, "refresh": True,
            "body": {"ok": True, "plan": i.get("plan")}, "call": call}


def plan_delete(i):
    if not i.get("deleted"):
        return _err(404, f"抢机计划不存在：{i.get('plan_id')}", refresh=False)
    return {"status": 200, "refresh": True,
            "body": {"ok": True, "plan_id": i.get("plan_id")}}


def plan_toggle(i):
    call = {"plan_id": i.get("plan_id"), "enabled": i.get("enabled")}
    if i.get("plan") is None:
        return _err(404, f"抢机计划不存在：{i.get('plan_id')}",
                    refresh=False, call=call)
    return {"status": 200, "refresh": True,
            "body": {"ok": True, "plan": i.get("plan")}, "call": call}


def proxy_file(i):
    base = _text(i.get("data_dir")).rstrip("/")
    return f"{base}/oci_proxy.json" if base else "oci_proxy.json"


def proxy_status(i):
    env = _text(i.get("env_proxy")).strip()
    if env and env.startswith(PROXY_SCHEMES):
        return {"proxy": env, "source": "env"}
    if i.get("file_proxy"):
        return {"proxy": i["file_proxy"], "source": "file"}
    return {"proxy": None, "source": "none"}


def proxy_set(i):
    proxy = _text(i.get("proxy")).strip()
    if proxy and not proxy.startswith(PROXY_SCHEMES):
        return [False, "代理地址必须以 http://、https:// 或 socks5:// 开头"]
    check = None
    if proxy:
        check = {"allow_loopback": True, "fail_closed": True}
        if i.get("blocked"):
            return [False, f"代理地址被拒绝：{i.get('reason')}"]
    return {"ok": True, "proxy": proxy,
            "file": proxy_file({"data_dir": i.get("data_dir")}),
            "content": {"proxy": proxy}, "atomic": True, "chmod": 384,
            "clear": not proxy, "check": check}


def proxy_get_route(i):
    status = i.get("status") if isinstance(i.get("status"), dict) else {}
    return {"status": 200, "body": _merged(status)}


def proxy_set_route(i):
    if i.get("set_error"):
        return _err(400, i["set_error"])
    status = i.get("status") if isinstance(i.get("status"), dict) else {}
    proxy = _text(i.get("proxy")).strip() or None
    message = "代理已更新，立即生效"
    if status.get("source") == "env":
        message += ("（注意：环境变量 MBOT_OCI_PROXY 已设置且优先级更高，"
                    "当前实际生效的仍是环境变量里的代理）")
    return {"status": 200,
            "body": {"ok": True, "proxy": proxy,
                     "source": status.get("source"),
                     "effectiveProxy": status.get("proxy"),
                     "message": message}}


def route_body_defaults(i):
    return {
        "install": {"instance_id": "", "profile": "", "region": None,
                    "confirmed": False},
        "plan": {"cron": None, "shape": None, "ocpus": None,
                 "memory_gb": None, "enabled": True, "profile": None,
                 "availability_domain": None, "image_id": None,
                 "subnet_id": None, "display_name": None,
                 "ssh_keys_file": None, "target_cpu": None},
        "plan_required": ["cron", "shape", "ocpus", "memory_gb"],
        "toggle": {"enabled": None},
        "toggle_required": ["enabled"],
        "oci_proxy": {"proxy": ""},
    }


def route_constants(i):
    return {
        "routes": [
            {"method": "GET", "path": "/api/security-guard/status"},
            {"method": "POST", "path": "/api/security-guard/install"},
            {"method": "GET", "path": "/api/plans"},
            {"method": "POST", "path": "/api/plans"},
            {"method": "DELETE", "path": "/api/plans/{plan_id}"},
            {"method": "POST", "path": "/api/plans/{plan_id}/toggle"},
            {"method": "GET", "path": "/api/settings/oci-proxy"},
            {"method": "POST", "path": "/api/settings/oci-proxy"},
        ],
        "plan_create_status": 201,
        "proxy_schemes": list(PROXY_SCHEMES),
        "proxy_file": "oci_proxy.json",
        "proxy_chmod": 384,
    }


OPS = {
    "install_error": install_error,
    "guard_status": guard_status,
    "guard_install": guard_install,
    "plans_list": plans_list,
    "plan_create": plan_create,
    "plan_delete": plan_delete,
    "plan_toggle": plan_toggle,
    "proxy_file": proxy_file,
    "proxy_status": proxy_status,
    "proxy_set": proxy_set,
    "proxy_get_route": proxy_get_route,
    "proxy_set_route": proxy_set_route,
    "route_body_defaults": route_body_defaults,
    "route_constants": route_constants,
}
