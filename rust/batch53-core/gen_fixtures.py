#!/usr/bin/env python3
"""Generate fixtures.json from batch53_pure_spec (synthetic values only)."""
import json
import pathlib

import batch53_pure_spec as spec

HERE = pathlib.Path(__file__).parent
CASES = []


def add(op, name, **inp):
    CASES.append({"op": op, "name": name, "input": inp,
                  "expected": spec.OPS[op](inp)})


INST = "inst-example-1"
PROXY = "http://127.0.0.1:8080"
SOCKS = "socks5://127.0.0.1:1080"

# install_error
add("install_error", "plain", message="boom", log_tail=None, checks=None)
add("install_error", "log", message="boom", log_tail="tail", checks=None)
add("install_error", "checks", message="boom", log_tail=None,
    checks=[{"name": "ssh", "ok": False}])
add("install_error", "both", message="boom", log_tail="tail", checks=["x"])
add("install_error", "empty-extra", message="boom", log_tail="", checks=[])

# guard_status
GS = dict(instance_id=INST, profile="DEFAULT", region="ap-example-1",
          result={"installed": True, "version": "1"}, error=None)
add("guard_status", "ok", **GS)
add("guard_status", "no-profile", **{**GS, "profile": ""})
add("guard_status", "none-profile-region", **{**GS, "profile": None,
    "region": None})
add("guard_status", "spaced-id-kept", **{**GS, "instance_id": f" {INST} "})
add("guard_status", "missing", **{**GS, "instance_id": ""})
add("guard_status", "blank", **{**GS, "instance_id": "   "})
add("guard_status", "none-id", **{**GS, "instance_id": None})
add("guard_status", "error", **{**GS, "error": {"message": "ssh fail",
    "log_tail": "tail", "checks": ["a"]}})
add("guard_status", "error-str", **{**GS, "error": "ssh fail"})
add("guard_status", "result-ok-override", **{**GS, "result": {"ok": False,
    "installed": False}})

# guard_install
GI = dict(instance_id=INST, profile="DEFAULT", region=None, confirmed=False,
          preview={"steps": ["a", "b"]}, result={"installed": True},
          error=None)
add("guard_install", "preview", **GI)
add("guard_install", "confirmed", **{**GI, "confirmed": True})
add("guard_install", "preview-error", **{**GI, "error": {"message": "no"}})
add("guard_install", "install-error", **{**GI, "confirmed": True,
    "error": {"message": "no", "log_tail": "t"}})
add("guard_install", "missing", **{**GI, "instance_id": ""})
add("guard_install", "blank", **{**GI, "instance_id": " "})
add("guard_install", "no-profile", **{**GI, "profile": ""})

# plans
add("plans_list", "empty", plans=[])
add("plans_list", "some", plans=[{"id": "p1"}, {"id": "p2"}])
add("plans_list", "none", plans=None)
BODY = {"cron": "*/5 * * * *", "shape": "VM.Standard.A1.Flex", "ocpus": 1,
        "memory_gb": 6, "enabled": True, "profile": "DEFAULT",
        "availability_domain": "AD-1", "image_id": "img-example",
        "subnet_id": "subnet-example", "display_name": "ARM_example",
        "ssh_keys_file": "/srv/keys.pub", "target_cpu": None}
add("plan_create", "ok", body=BODY, plan={"id": "p1", **BODY}, error=None)
add("plan_create", "defaults", body={"cron": "0 * * * *", "shape": "S",
    "ocpus": 2, "memory_gb": 12}, plan={"id": "p2"}, error=None)
add("plan_create", "disabled", body={**BODY, "enabled": False},
    plan={"id": "p3"}, error=None)
add("plan_create", "error", body=BODY, plan=None, error="cron 非法")
add("plan_create", "empty-body", body={}, plan={"id": "p4"}, error=None)
add("plan_create", "none-body", body=None, plan=None, error="shape 必填")
add("plan_delete", "ok", plan_id="p1", deleted=True)
add("plan_delete", "missing", plan_id="p9", deleted=False)
add("plan_delete", "none-id", plan_id=None, deleted=False)
add("plan_toggle", "on", plan_id="p1", enabled=True,
    plan={"id": "p1", "enabled": True})
add("plan_toggle", "off", plan_id="p1", enabled=False,
    plan={"id": "p1", "enabled": False})
add("plan_toggle", "missing", plan_id="p9", enabled=True, plan=None)

# proxy file/status/set
add("proxy_file", "basic", data_dir="/srv/data")
add("proxy_file", "trailing", data_dir="/srv/data///")
add("proxy_file", "root", data_dir="/")
add("proxy_file", "empty", data_dir="")
add("proxy_file", "none", data_dir=None)
add("proxy_status", "env", env_proxy=PROXY, file_proxy=SOCKS)
add("proxy_status", "env-spaces", env_proxy=f" {PROXY} ", file_proxy=None)
add("proxy_status", "env-socks", env_proxy=SOCKS, file_proxy=None)
add("proxy_status", "env-bad-scheme", env_proxy="ftp://127.0.0.1",
    file_proxy=SOCKS)
add("proxy_status", "file", env_proxy="", file_proxy=SOCKS)
add("proxy_status", "none", env_proxy=None, file_proxy=None)
add("proxy_status", "env-blank", env_proxy="  ", file_proxy="")
add("proxy_set", "http", proxy=PROXY, blocked=False, reason=None,
    data_dir="/srv/data")
add("proxy_set", "socks-spaces", proxy=f" {SOCKS} ", blocked=False,
    reason=None, data_dir="/srv/data")
add("proxy_set", "clear", proxy="", blocked=False, reason=None,
    data_dir="/srv/data")
add("proxy_set", "clear-spaces", proxy="  ", blocked=True, reason="x",
    data_dir="/srv/data")
add("proxy_set", "bad-scheme", proxy="ftp://127.0.0.1", blocked=False,
    reason=None, data_dir="/srv/data")
add("proxy_set", "upper-scheme", proxy="HTTP://127.0.0.1:8080",
    blocked=False, reason=None, data_dir="/srv/data")
add("proxy_set", "blocked", proxy="http://169.254.169.254", blocked=True,
    reason="metadata 地址", data_dir="/srv/data")
add("proxy_set", "none", proxy=None, blocked=False, reason=None,
    data_dir=None)

# proxy routes
add("proxy_get_route", "env", status={"proxy": PROXY, "source": "env"})
add("proxy_get_route", "none", status={"proxy": None, "source": "none"})
add("proxy_get_route", "empty-status", status=None)
add("proxy_set_route", "file", proxy=PROXY, set_error=None,
    status={"proxy": PROXY, "source": "file"})
add("proxy_set_route", "env-warn", proxy=PROXY, set_error=None,
    status={"proxy": SOCKS, "source": "env"})
add("proxy_set_route", "clear", proxy="", set_error=None,
    status={"proxy": None, "source": "none"})
add("proxy_set_route", "error", proxy="ftp://x", set_error="代理地址必须以 http://、https:// 或 socks5:// 开头",
    status={"proxy": None, "source": "none"})

add("route_body_defaults", "defaults")
add("route_constants", "constants")

(HERE / "fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(CASES)} fixtures")
