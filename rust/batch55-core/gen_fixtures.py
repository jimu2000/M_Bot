#!/usr/bin/env python3
"""Generate fixtures.json from batch55_pure_spec (synthetic values only)."""
import json
import pathlib

import batch55_pure_spec as spec

HERE = pathlib.Path(__file__).parent
CASES = []


def add(op, case_name, **inp):
    CASES.append({"op": op, "name": case_name, "input": inp,
                  "expected": spec.OPS[op](inp)})


H1 = {"id": "aaa111", "name": "web", "host": "192.0.2.10", "port": 22,
      "username": "root", "auth_type": "password", "tags": [],
      "notes": "", "last_used": None}
H2 = {"id": "bbb222", "name": "db", "host": "db.example.com", "port": 2222,
      "username": "ubuntu", "auth_type": "key",
      "key_path": "/home/u/.ssh/id_ed25519", "tags": ["prod"],
      "notes": "n", "last_used": "2026-01-01T00:00:00+00:00"}

add("notify_chat_id", "bark", bark_chat_id=111, allowed_ids=[222])
add("notify_chat_id", "allowed", bark_chat_id=None, allowed_ids=[222, 333])
add("notify_chat_id", "empty", bark_chat_id=0, allowed_ids=[])
add("notify_chat_id", "none", bark_chat_id="", allowed_ids=None)

add("check_summary", "no-token", token_present=False, chat_id=1, results=[])
add("check_summary", "no-chat", token_present=True, chat_id=None, results=[])
add("check_summary", "empty", token_present=True, chat_id=1, results=[])
add("check_summary", "all-status", token_present=True, chat_id=9, results=[
    {"status": "healthy", "name": "a", "detail": "ok"},
    {"status": "recovered", "name": "b", "changes": 2, "ip": "192.0.2.5"},
    {"status": "exhausted", "instance_id": "i-1", "changes": 3},
    {"status": "unknown", "detail": "timeout"},
    {"status": "error", "name": "e", "detail": "boom"},
    {"status": "skipped", "name": "f", "detail": "off"}])
add("check_summary", "defaults", token_present=True, chat_id=9,
    results=[{"status": "recovered"}, {"status": "healthy"}])

add("gfw_status", "full", cfg={"enabled": {"i1": True},
                                "last_check": {"at": 1}},
    configured=True, key_masked="abcd***", interval=15)
add("gfw_status", "empty", cfg=None, configured=False, key_masked="",
    interval=None)
add("gfw_status", "falsy-parts", cfg={"enabled": {}, "last_check": None},
    configured=1, key_masked=None, interval=30)

add("gfw_key_route", "ok", key="  fakekey123  ", masked="fake***")
add("gfw_key_route", "short", key="abc", masked="")
add("gfw_key_route", "space", key="fake key123", masked="")
add("gfw_key_route", "tab", key="fakekey\t123", masked="")
add("gfw_key_route", "empty", key="", masked="")
add("gfw_key_route", "exact8", key="12345678", masked="1234***")

INST = [{"id": "i1", "display-name": "a", "shape": "VM.Standard.A1.Flex",
         "public-ip": "192.0.2.1", "lifecycle-state": "RUNNING",
         "extra": 1},
        {"id": "i2", "display-name": "b", "shape": "s",
         "public-ip": "192.0.2.2", "lifecycle-state": "STOPPED"},
        {"id": "i3", "display-name": "c", "shape": "s",
         "public-ip": "", "lifecycle-state": "RUNNING"},
        {"id": "i4", "lifecycle-state": "RUNNING",
         "public-ip": "192.0.2.4"}]
add("gfw_instances", "filter", profile="P2", region="ap-example-1",
    cli_region="ap-example-1", instances=INST, error_kind=None,
    error_text=None)
add("gfw_instances", "default-profile", profile=None, region=None,
    cli_region=None, instances=[], error_kind=None, error_text=None)
add("gfw_instances", "value-error", profile=None, region=None,
    cli_region=None, instances=[], error_kind="ValueError",
    error_text="bad profile")
add("gfw_instances", "oci-error", profile=None, region=None,
    cli_region=None, instances=[], error_kind="OCIError",
    error_text="boom")

add("gfw_toggle", "on", body={"instance_id": "i1", "profile": "P2",
                               "region": "r", "name": "a",
                               "ip": "192.0.2.1", "enabled": True},
    cfg={"enabled": {"i0": True}})
add("gfw_toggle", "off-empty-fields", body={"instance_id": "i1",
                                             "enabled": False}, cfg=None)
add("gfw_toggle", "missing-id", body={"enabled": True}, cfg={})
add("gfw_toggle", "space-id", body={"instance_id": " ", "enabled": True},
    cfg={})

add("gfw_check_now", "not-configured", configured=False, enabled={"i": True})
add("gfw_check_now", "none-on", configured=True, enabled={"i": False})
add("gfw_check_now", "empty-dict", configured=True, enabled={})
add("gfw_check_now", "ok", configured=True, enabled={"i": True})
add("gfw_check_now", "bool", configured=True, enabled=True)

add("hosts_file", "dir", data_dir="/srv/data")
add("hosts_file", "slash", data_dir="/srv/data/")
add("hosts_file", "empty", data_dir="")
add("hosts_file", "none", data_dir=None)

add("load_hosts", "ok", data=[H1, H2], load_error=None)
add("load_hosts", "oserror", data=[H1], load_error="OSError")
add("load_hosts", "valueerror", data=[H1], load_error="ValueError")
add("load_hosts", "non-list", data={"a": 1}, load_error=None)
add("load_hosts", "none", data=None, load_error=None)

add("clean_host", "drop-password", data={
    "name": "web", "host": "192.0.2.10", "password": "fake-pass",
    "id": "x", "port": 22, "extra": 1})
add("clean_host", "order", data={"notes": "n", "host": "h", "name": "a"})
add("clean_host", "empty", data=None)

add("validate_host", "ok-password-pops-key", data={
    "name": "web", "host": "h", "auth_type": "password",
    "key_path": "/k"})
add("validate_host", "ok-key", data={
    "name": "web", "host": "h", "auth_type": "key", "key_path": "/k",
    "port": 65535})
add("validate_host", "defaults", data={"name": "web", "host": "h"})
add("validate_host", "no-name", data={"name": "  ", "host": "h"})
add("validate_host", "no-host", data={"name": "web", "host": ""})
add("validate_host", "port-zero", data={"name": "w", "host": "h",
                                         "port": 0})
add("validate_host", "port-big", data={"name": "w", "host": "h",
                                        "port": 65536})
add("validate_host", "port-str", data={"name": "w", "host": "h",
                                        "port": "22"})
add("validate_host", "port-bool", data={"name": "w", "host": "h",
                                         "port": True})
add("validate_host", "port-none", data={"name": "w", "host": "h",
                                         "port": None})
add("validate_host", "auth-bad", data={"name": "w", "host": "h",
                                        "auth_type": "token"})
add("validate_host", "auth-none", data={"name": "w", "host": "h",
                                         "auth_type": None})
add("validate_host", "key-no-path", data={"name": "w", "host": "h",
                                           "auth_type": "key",
                                           "key_path": " "})
add("validate_host", "order-name-first", data={"name": "", "host": "",
                                                "port": 0})

add("get_host_record", "found", hosts=[H1, H2], host_id="bbb222")
add("get_host_record", "missing", hosts=[H1], host_id="zzz")
add("get_host_record", "empty", hosts=None, host_id="aaa111")

add("create_host", "full", data={
    "name": "web", "host": "192.0.2.10", "password": "fake-pass"},
    uuid_hex="abcdef0123456789", hosts=[H2])
add("create_host", "key", data={
    "name": "db", "host": "db.example.com", "auth_type": "key",
    "key_path": "/k", "port": 2222, "username": "ubuntu",
    "tags": ["prod"], "notes": "n"},
    uuid_hex="0123456789abcdef", hosts=[])
add("create_host", "password-key-path-popped", data={
    "name": "w", "host": "h", "auth_type": "password", "key_path": "/k"},
    uuid_hex="abcdef0123456789", hosts=[])
add("create_host", "invalid", data={"name": "", "host": "h"},
    uuid_hex="abcdef0123456789", hosts=[H1])
add("create_host", "short-uuid", data={"name": "w", "host": "h"},
    uuid_hex="abc", hosts=None)

add("update_host", "rename", hosts=[H1, H2], host_id="aaa111",
    data={"name": "web2", "password": "fake-pass"})
add("update_host", "to-password-keeps-key", hosts=[H2], host_id="bbb222",
    data={"auth_type": "password"})
add("update_host", "to-key-no-path", hosts=[H1], host_id="aaa111",
    data={"auth_type": "key"})
add("update_host", "invalid-port", hosts=[H1], host_id="aaa111",
    data={"port": 70000})
add("update_host", "missing", hosts=[H1], host_id="zzz",
    data={"name": "x"})
add("update_host", "dup-first-only",
    hosts=[H1, {**H1, "name": "copy"}], host_id="aaa111",
    data={"name": "new"})

add("delete_host", "ok", hosts=[H1, H2], host_id="aaa111")
add("delete_host", "missing", hosts=[H1], host_id="zzz")
add("delete_host", "dup-all", hosts=[H1, H1, H2], host_id="aaa111")
add("delete_host", "empty", hosts=None, host_id="aaa111")

add("mark_used", "ok", hosts=[H1, H2], host_id="bbb222",
    now_iso="2026-12-25T09:00:00+00:00")
add("mark_used", "missing", hosts=[H1], host_id="zzz",
    now_iso="2026-12-25T09:00:00+00:00")

add("hosts_routes", "get", kind="GET", hosts=[H1], host=None, error=None,
    host_id=None, deleted=False)
add("hosts_routes", "post-ok", kind="POST", hosts=None, host=H1, error=None,
    host_id=None, deleted=False)
add("hosts_routes", "post-error", kind="POST", hosts=None, host=None,
    error="主机名（name）不能为空", host_id=None, deleted=False)
add("hosts_routes", "put-ok", kind="PUT", hosts=None, host=H1, error=None,
    host_id="aaa111", deleted=False)
add("hosts_routes", "put-missing", kind="PUT", hosts=None, host=None,
    error=None, host_id="zzz", deleted=False)
add("hosts_routes", "put-error-first", kind="PUT", hosts=None, host=None,
    error="bad", host_id="zzz", deleted=False)
add("hosts_routes", "delete-ok", kind="DELETE", hosts=None, host=None,
    error=None, host_id="aaa111", deleted=True)
add("hosts_routes", "delete-missing", kind="DELETE", hosts=None, host=None,
    error=None, host_id="zzz", deleted=False)

add("gfw_hosts_body_defaults", "defaults")
add("gfw_hosts_constants", "constants")

(HERE / "fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(CASES), "fixtures")
