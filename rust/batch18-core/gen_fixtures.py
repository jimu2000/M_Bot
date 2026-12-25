#!/usr/bin/env python3
import json, pathlib
from batch18_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

DATA = {
    "i1": {"ip": "203.0.113.10", "root_password": "FakePass1234",
           "updated_at": "2026-12-20T00:00:00+00:00",
           "instance_name": "甲机", "ssh_port": 16789},
    "i2": {"ip": "203.0.113.11", "root_password": "enc:v1:fake",
           "updated_at": "2026-12-20T00:00:00+00:00",
           "instance_name": None, "ssh_port": None},
    "pending:abcd1234": {"ip": None, "root_password": "FakePass1234",
                          "updated_at": "2026-12-01T00:00:00+00:00",
                          "instance_name": "待抢", "ssh_port": 22,
                          "pending_grab": True},
}
NOW = 1766620800  # 2025-12-25T00:00:00Z approx fixture epoch

add("enc-yes", "is_encrypted", {"value": "enc:v1:fake"})
add("enc-no", "is_encrypted", {"value": "FakePass1234"})
add("enc-none", "is_encrypted", {"value": None})
add("enc-num", "is_encrypted", {"value": 123})

add("pw-ok", "validate_root_password_strength", {"password": "FakePass1234"})
add("pw-short", "validate_root_password_strength", {"password": "Fake123"})
add("pw-empty", "validate_root_password_strength", {"password": ""})
add("pw-none", "validate_root_password_strength", {"password": None})
add("pw-space", "validate_root_password_strength",
    {"password": "Fake Pass1234"})
add("pw-backtick", "validate_root_password_strength",
    {"password": "Fake`Pass1234"})
add("pw-backslash", "validate_root_password_strength",
    {"password": "Fake\\Pass1234"})
add("pw-nonascii", "validate_root_password_strength",
    {"password": "Fake密码123456"})
add("pw-nodigit", "validate_root_password_strength",
    {"password": "FakePassWord!!"})
add("pw-noletter", "validate_root_password_strength",
    {"password": "123456789012"})
add("pw-exact12", "validate_root_password_strength",
    {"password": "Abcdefgh1234"})

add("names-basic", "names_by_ip", {"data": DATA})
add("names-overwrite", "names_by_ip", {"data": {
    "a": {"ip": "203.0.113.10", "instance_name": "甲"},
    "b": {"ip": "203.0.113.10", "instance_name": "乙"},
    "c": {"ip": None, "instance_name": "丙"}, "d": "x"}})
add("names-none", "names_by_ip", {"data": None})

add("tail-long", "credential_tail", {"instance_id": "ocid1.instance.fakewxyz"})
add("tail-short", "credential_tail", {"instance_id": "ab"})
add("tail-none", "credential_tail", {"instance_id": None})
add("tail-empty", "credential_tail", {"instance_id": ""})

for i, p in enumerate([22, 16789, 0, 65535, 65536, -1, "22", " 22 ",
                       "22.0", 22.9, True, False, None, "abc", "1_0"]):
    add(f"port-{i}", "valid_port", {"port": p})

add("save-new", "save_credential",
    {"data": {}, "instance_id": "i9", "password": "FakePass1234",
     "ip": "203.0.113.19", "name": "新机", "ssh_port": 16789,
     "updated_at": "2026-12-25T00:00:00+00:00"})
add("save-keep-old", "save_credential",
    {"data": DATA, "instance_id": "i1", "password": "NewFake12345",
     "ip": None, "name": None, "ssh_port": None,
     "updated_at": "2026-12-25T00:00:00+00:00"})
add("save-bad-port-old", "save_credential",
    {"data": DATA, "instance_id": "i1", "password": "NewFake12345",
     "ip": "203.0.113.99", "name": "改名", "ssh_port": 99999,
     "updated_at": "2026-12-25T00:00:00+00:00"})
add("save-no-id", "save_credential",
    {"data": DATA, "instance_id": "", "password": "FakePass1234"})
add("save-no-pw", "save_credential",
    {"data": DATA, "instance_id": "i1", "password": ""})
add("save-data-none", "save_credential",
    {"data": None, "instance_id": "i9", "password": "FakePass1234",
     "updated_at": "2026-12-25T00:00:00+00:00"})

add("getport-ok", "get_ssh_port", {"entry": DATA["i1"]})
add("getport-none", "get_ssh_port", {"entry": DATA["i2"]})
add("getport-empty", "get_ssh_port", {"entry": None})
add("getport-str", "get_ssh_port", {"entry": {"ssh_port": "22"}})
add("getport-bad", "get_ssh_port", {"entry": {"ssh_port": 0}})

add("updport-change", "update_ssh_port",
    {"data": DATA, "instance_id": "i1", "ssh_port": 22,
     "ip": "203.0.113.50", "name": "乙机",
     "updated_at": "2026-12-25T00:00:00+00:00"})
add("updport-same-noip", "update_ssh_port",
    {"data": DATA, "instance_id": "i1", "ssh_port": 16789,
     "ip": None, "name": "不应改名",
     "updated_at": "2026-12-25T00:00:00+00:00"})
add("updport-same-withip", "update_ssh_port",
    {"data": DATA, "instance_id": "i1", "ssh_port": 16789,
     "ip": "203.0.113.51", "name": None,
     "updated_at": "2026-12-25T00:00:00+00:00"})
add("updport-new", "update_ssh_port",
    {"data": {}, "instance_id": "i9", "ssh_port": 22,
     "ip": "203.0.113.19", "name": "新机",
     "updated_at": "2026-12-25T00:00:00+00:00"})
add("updport-bad", "update_ssh_port",
    {"data": DATA, "instance_id": "i1", "ssh_port": 70000})
add("updport-none", "update_ssh_port",
    {"data": DATA, "instance_id": "i1", "ssh_port": None})
add("updport-noid", "update_ssh_port",
    {"data": DATA, "instance_id": "", "ssh_port": 22})

add("updIp-ok", "update_ip",
    {"data": DATA, "instance_id": "i1", "ip": "203.0.113.60",
     "updated_at": "2026-12-25T00:00:00+00:00"})
add("updIp-missing", "update_ip",
    {"data": DATA, "instance_id": "nope", "ip": "203.0.113.60",
     "updated_at": "2026-12-25T00:00:00+00:00"})
add("updIp-noip", "update_ip",
    {"data": DATA, "instance_id": "i1", "ip": "",
     "updated_at": "2026-12-25T00:00:00+00:00"})

add("del-ok", "delete_credential", {"data": DATA, "instance_id": "i2"})
add("del-missing", "delete_credential", {"data": DATA, "instance_id": "nope"})
add("del-noid", "delete_credential", {"data": DATA, "instance_id": ""})

add("prune-keep-i1", "prune_credentials",
    {"data": DATA, "keep_ids": ["i1"]})
add("prune-keep-none", "prune_credentials",
    {"data": DATA, "keep_ids": []})
add("prune-keep-all", "prune_credentials",
    {"data": DATA, "keep_ids": ["i1", "i2", "pending:abcd1234"]})
add("prune-data-none", "prune_credentials",
    {"data": None, "keep_ids": ["i1"]})

add("pkey", "pending_key", {"ref": "abcd1234"})

add("pexp-old", "pending_expired",
    {"entry": {"updated_at": "2026-12-01T00:00:00+00:00"},
     "now_epoch": NOW + 365 * 86400, "max_age": None})
add("pexp-fresh", "pending_expired",
    {"entry": {"updated_at": "2026-12-24T00:00:00Z"},
     "now_epoch": 1766620800 + 86400, "max_age": 604800})
add("pexp-naive", "pending_expired",
    {"entry": {"updated_at": "2025-12-18T00:00:00"},
     "now_epoch": NOW, "max_age": 604800})
add("pexp-offset", "pending_expired",
    {"entry": {"updated_at": "2025-12-18T08:00:01+08:00"},
     "now_epoch": NOW, "max_age": 604800})
add("pexp-boundary", "pending_expired",
    {"entry": {"updated_at": "2025-12-18T00:00:00+00:00"},
     "now_epoch": NOW, "max_age": 604800})
add("pexp-bad", "pending_expired",
    {"entry": {"updated_at": "not-a-date"}, "now_epoch": NOW,
     "max_age": 1})
add("pexp-nonstr", "pending_expired",
    {"entry": {"updated_at": 123}, "now_epoch": NOW, "max_age": 1})
add("pexp-nondict", "pending_expired",
    {"entry": None, "now_epoch": NOW, "max_age": 1})
add("pexp-frac", "pending_expired",
    {"entry": {"updated_at": "2025-12-17T23:59:59.500Z"},
     "now_epoch": NOW, "max_age": 604800})

add("pprune-basic", "prune_pending",
    {"data": dict(DATA, **{"pending:fresh123": {
        "updated_at": "2026-12-24T00:00:00+00:00"}}),
     "now_epoch": NOW + 365 * 86400, "max_age": 604800})
add("pprune-none-expired", "prune_pending",
    {"data": DATA, "now_epoch": NOW, "max_age": 604800 * 100})

add("ref-ok", "valid_pending_ref", {"ref": "abcd1234"})
add("ref-short", "valid_pending_ref", {"ref": "abc123"})
add("ref-long", "valid_pending_ref", {"ref": "a" * 65})
add("ref-chars", "valid_pending_ref", {"ref": "ab-c_d1234"})
add("ref-bad", "valid_pending_ref", {"ref": "ab cd1234"})
add("ref-none", "valid_pending_ref", {"ref": None})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
