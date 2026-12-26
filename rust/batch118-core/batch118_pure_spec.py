#!/usr/bin/env python3
"""Batch118 pure spec: clouds small modules (VERSION 3.56, zh).

Synthetic cloud accounts/instances only; credentials are presence flags only.
Raw secret-looking values in kwargs/config are converted to *_present and
never echoed. Side effects: none (all provider methods are stubs).
"""
import copy

VERSION = "3.56"

# canonical, short alias, return type, return fields
METHODS = [
    ("list_instances", "list", "list",
     ["id", "name", "status", "region", "shape", "public_ip", "private_ip", "created_at"]),
    ("get_instance", "get", "instance_or_null",
     ["id", "name", "status", "region", "shape", "public_ip", "private_ip", "created_at"]),
    ("create_instance", "create", "instance",
     ["id", "name", "status", "region", "shape", "public_ip", "private_ip", "created_at"]),
    ("start_instance", "start", "bool", []),
    ("stop_instance", "stop", "bool", []),
    ("restart_instance", "restart", "bool", []),
    ("terminate_instance", "terminate", "bool", []),
    ("list_ips", "list_ips", "list_of_str", []),
    ("change_ip", "change_ip", "bool", []),
    ("list_volumes", "list_volumes", "list",
     ["id", "name", "size_gb", "status", "attached_instance_id"]),
    ("get_quota", "quota", "dict",
     ["provider", "region", "instance_limit", "instance_used", "cpu_limit",
      "cpu_used", "memory_limit_gb", "memory_used_gb", "disk_limit_gb", "disk_used_gb"]),
]
ABSTRACT_METHODS = [m[0] for m in METHODS]
METHOD_ALIASES = {}
for _canon, _short, _t, _f in METHODS:
    METHOD_ALIASES[_canon] = _canon
    METHOD_ALIASES[_short] = _canon

# field: (config key, kind secret|value, env names, default value or None)
PROVIDERS = [
    {"key": "aws", "class_name": "AWSProvider", "name": "aws", "display_name": "AWS",
     "module": "clouds.aws",
     "fields": [("access_key_id", "secret", ["AWS_ACCESS_KEY_ID"], None),
                ("secret_access_key", "secret", ["AWS_SECRET_ACCESS_KEY"], None),
                ("region", "value", ["AWS_REGION", "AWS_DEFAULT_REGION"], "us-east-1")],
     "required": ["access_key_id", "secret_access_key"]},
    {"key": "gcp", "class_name": "GCPProvider", "name": "gcp", "display_name": "GCP",
     "module": "clouds.gcp",
     "fields": [("credentials", "secret", ["GOOGLE_APPLICATION_CREDENTIALS"], None),
                ("project", "value", [], None),
                ("zone", "value", [], None)],
     "required": ["credentials", "project"]},
    {"key": "azure", "class_name": "AzureProvider", "name": "azure", "display_name": "Azure",
     "module": "clouds.azure",
     "fields": [("subscription_id", "secret", ["AZURE_SUBSCRIPTION_ID"], None),
                ("tenant_id", "secret", ["AZURE_TENANT_ID"], None),
                ("client_id", "secret", ["AZURE_CLIENT_ID"], None),
                ("client_secret", "secret", ["AZURE_CLIENT_SECRET"], None)],
     "required": ["subscription_id", "tenant_id", "client_id", "client_secret"]},
    {"key": "do", "class_name": "DigitalOceanProvider", "name": "do",
     "display_name": "DigitalOcean", "module": "clouds.do",
     "fields": [("token", "secret", ["DIGITALOCEAN_TOKEN"], None)],
     "required": ["token"]},
    {"key": "solusvm", "class_name": "SolusVMProvider", "name": "solusvm",
     "display_name": "SolusVM", "module": "clouds.solusvm",
     "fields": [("api_url", "secret", ["SOLUSVM_URL", "SOLUSVM_API_URL"], None),
                ("api_key", "secret", ["SOLUSVM_KEY", "SOLUSVM_API_KEY"], None),
                ("api_hash", "secret", ["SOLUSVM_HASH", "SOLUSVM_API_HASH"], None)],
     "required": ["api_url", "api_key", "api_hash"]},
    {"key": "vf", "class_name": "VirtFusionProvider", "name": "vf",
     "display_name": "VirtFusion", "module": "clouds.virtfusion",
     "fields": [("api_url", "secret", ["VIRTFUSION_API_URL", "VIRTFUSION_URL"], None),
                ("api_token", "secret", ["VIRTFUSION_API_TOKEN", "VIRTFUSION_TOKEN"], None)],
     "required": ["api_url", "api_token"]},
]
PROVIDER_BY_KEY = {p["key"]: p for p in PROVIDERS}
EXPORTS = ["CloudProvider"] + [p["class_name"] for p in PROVIDERS]

SECRET_HINTS = ("secret", "token", "password", "passwd", "api_key", "apikey",
                "api_hash", "credential", "private_key", "access_key")


def truthy(v):
    return v not in (None, False, 0, 0.0, "", [], {})


def s(v):
    return v if isinstance(v, str) else ""


def strip(v):
    return s(v).strip()


def d(v):
    return v if isinstance(v, dict) else {}


def sanitize(value):
    """Deep copy, converting secret-looking raw values to *_present flags."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            key = k if isinstance(k, str) else str(k)
            low = key.lower()
            if any(h in low for h in SECRET_HINTS) and not low.endswith("_present"):
                out[key + "_present"] = truthy(v)
            else:
                out[key] = sanitize(v)
        return out
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    return copy.deepcopy(value)


def return_shapes():
    return {canon: {"type": t, "fields": list(fields)}
            for canon, _short, t, fields in METHODS}


def not_implemented_message(display, method):
    return "%s provider 尚未实现：%s" % (display, method)


def methods_table(display):
    return {canon: {"abstract": True, "implemented": False,
                    "error_type": "NotImplementedError",
                    "message": not_implemented_message(display, canon)}
            for canon in ABSTRACT_METHODS}


def clouds_init_exports(inp):
    providers = [{"key": p["key"], "name": p["name"], "display_name": p["display_name"],
                  "class_name": p["class_name"], "module": p["module"]}
                 for p in PROVIDERS]
    modules = {"CloudProvider": "clouds.base"}
    for p in PROVIDERS:
        modules[p["class_name"]] = p["module"]
    return {"ok": True, "version": VERSION, "exports": list(EXPORTS),
            "__all__": list(EXPORTS), "modules": modules,
            "providers": providers, "calls": [], "logs": []}


def cloud_base_provider(inp):
    config = sanitize(d(inp.get("config")))
    msg = ("Can't instantiate abstract class CloudProvider with abstract methods "
           + ", ".join(ABSTRACT_METHODS))
    return {"ok": True, "class_name": "CloudProvider", "name": None,
            "display_name": None, "abstract": True, "instantiable": False,
            "instantiate_error_type": "TypeError", "instantiate_error": msg,
            "config": config, "config_copied": True,
            "abstract_methods": list(ABSTRACT_METHODS),
            "return_shapes": return_shapes(), "calls": [], "logs": []}


def _args_present(inp):
    raw = inp.get("args_present")
    if isinstance(raw, list):
        return {strip(x): True for x in raw if strip(x)}
    return d(raw)


def _field_present(field, inp, kwargs, env, top_present, vf_first=False):
    """Return (present, source) for a secret/presence field."""
    args = _args_present(inp)
    # VirtFusion: kwargs copy + setdefault -> existing kwargs key wins,
    # even over the explicit api_url argument.
    checks = []
    if vf_first:
        checks.append(("kwargs", field in kwargs or (field + "_present") in kwargs,
                       kwargs.get(field + "_present", kwargs.get(field))))
    checks.append(("arg", field in args or (field + "_present") in args
                   or (top_present is not None and field in top_present),
                   args.get(field + "_present", args.get(
                       field, (top_present or {}).get(field)))))
    if not vf_first:
        checks.append(("kwargs", field in kwargs or (field + "_present") in kwargs,
                       kwargs.get(field + "_present", kwargs.get(field))))
    for source, present_key, value in checks:
        if present_key and truthy(value):
            return True, source
        if present_key and vf_first and source == "kwargs":
            # setdefault: key exists (even empty) blocks arg/env fallback
            return False, "kwargs"
    return None, None


def build_provider(p, inp):
    kwargs = d(inp.get("kwargs"))
    env = d(inp.get("env"))
    top_present = {}
    if p["key"] == "do" and "token_present" in inp:
        top_present["token"] = inp.get("token_present")
    if p["key"] == "vf" and "api_url_present" in inp:
        top_present["api_url"] = inp.get("api_url_present")

    field_keys = {f[0] for f in p["fields"]}
    config = {}
    # extras from kwargs first (sanitized), provider fields overwrite below
    for k, v in kwargs.items():
        if k in field_keys or (isinstance(k, str) and k.endswith("_present")
                               and k[:-8] in field_keys):
            continue
        config.update(sanitize({k: v}))

    fields = {}
    missing = []
    for field, kind, env_names, default in p["fields"]:
        if kind == "secret":
            present, source = _field_present(field, inp, kwargs, env, top_present, p["key"] == "vf")
            if present is None:
                for env_name in env_names:
                    if truthy(env.get(env_name)):
                        present, source = True, "env:" + env_name
                        break
            if present is None:
                present, source = False, "missing"
            fields[field] = {"present": present, "source": source,
                             "env": list(env_names)}
            config[field + "_present"] = present
            if field in p["required"] and not present:
                missing.append(field)
        else:
            value, source = None, "missing"
            args = _args_present(inp)
            candidates = [("arg", inp.get(field, args.get(field))),
                          ("kwargs", kwargs.get(field))]
            for src, cand in candidates:
                if strip(cand):
                    value, source = strip(cand), src
                    break
            if value is None:
                for env_name in env_names:
                    if strip(env.get(env_name)):
                        value, source = strip(env.get(env_name)), "env:" + env_name
                        break
            if value is None and default is not None:
                value, source = default, "default"
            fields[field] = {"value": value, "source": source, "env": list(env_names)}
            config[field] = value
            if field in p["required"] and not value:
                missing.append(field)

    return {"ok": True, "provider": p["key"], "class_name": p["class_name"],
            "name": p["name"], "display_name": p["display_name"],
            "module": p["module"], "config": config, "fields": fields,
            "required": list(p["required"]), "missing": missing,
            "configured": not missing,
            "abstract_methods": list(ABSTRACT_METHODS),
            "methods": methods_table(p["display_name"]),
            "calls": [], "logs": []}


def aws_provider(inp):
    return build_provider(PROVIDER_BY_KEY["aws"], inp)


def azure_provider(inp):
    return build_provider(PROVIDER_BY_KEY["azure"], inp)


def do_provider(inp):
    return build_provider(PROVIDER_BY_KEY["do"], inp)


def gcp_provider(inp):
    return build_provider(PROVIDER_BY_KEY["gcp"], inp)


def solusvm_provider(inp):
    return build_provider(PROVIDER_BY_KEY["solusvm"], inp)


def virtfusion_provider(inp):
    return build_provider(PROVIDER_BY_KEY["vf"], inp)


def _resolve_provider(raw):
    key = strip(raw).lower()
    if key in ("base", "cloudprovider", "cloud_provider"):
        return "base"
    for p in PROVIDERS:
        aliases = {p["key"], p["name"], p["display_name"].lower(),
                   p["class_name"].lower()}
        if p["key"] == "do":
            aliases |= {"digitalocean", "digital_ocean"}
        if p["key"] == "vf":
            aliases |= {"virtfusion", "virt_fusion"}
        if key in aliases:
            return p["key"]
    return None


def cloud_provider_method(inp):
    provider_key = _resolve_provider(inp.get("provider"))
    method_raw = strip(inp.get("method")).lower()
    method = METHOD_ALIASES.get(method_raw)
    if provider_key is None:
        return {"ok": False, "error_type": "ValueError",
                "error": "未知云服务商：%s" % strip(inp.get("provider")),
                "provider": None, "method": method, "calls": [], "logs": []}
    if method is None:
        return {"ok": False, "error_type": "ValueError",
                "error": "未知方法：%s" % strip(inp.get("method")),
                "provider": provider_key, "method": None, "calls": [], "logs": []}
    shape = return_shapes()[method]
    if provider_key == "base":
        base = cloud_base_provider(inp)
        return {"ok": True, "provider": "base", "class_name": "CloudProvider",
                "name": None, "display_name": None, "method": method,
                "implemented": False, "raises": "TypeError",
                "message": base["instantiate_error"], "return_shape": shape,
                "configured": False, "missing": [], "calls": [], "logs": []}
    built = build_provider(PROVIDER_BY_KEY[provider_key], inp)
    return {"ok": True, "provider": provider_key,
            "class_name": built["class_name"], "name": built["name"],
            "display_name": built["display_name"], "method": method,
            "implemented": False, "raises": "NotImplementedError",
            "message": not_implemented_message(built["display_name"], method),
            "return_shape": shape, "configured": built["configured"],
            "missing": built["missing"], "calls": [], "logs": []}


OPS = {
    "clouds_init_exports": clouds_init_exports,
    "cloud_base_provider": cloud_base_provider,
    "aws_provider": aws_provider,
    "azure_provider": azure_provider,
    "do_provider": do_provider,
    "gcp_provider": gcp_provider,
    "solusvm_provider": solusvm_provider,
    "virtfusion_provider": virtfusion_provider,
    "cloud_provider_method": cloud_provider_method,
}
