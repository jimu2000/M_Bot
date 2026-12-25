#!/usr/bin/env python3
import json, pathlib
from batch15_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

add("menu-p0", "oracle_menu_keyboard", {"page": 0})
add("menu-p1", "oracle_menu_keyboard", {"page": 1})
add("menu-p2", "oracle_menu_keyboard", {"page": 2})
add("menu-clamp-hi", "oracle_menu_keyboard", {"page": 99})
add("menu-clamp-lo", "oracle_menu_keyboard", {"page": -3})
add("menu-bad-page", "oracle_menu_keyboard", {"page": "x"})
add("menu-account", "oracle_menu_keyboard",
    {"page": 0, "current_account": "甲账号"})
add("menu-states", "oracle_menu_keyboard",
    {"page": 0, "states": {"monitor": True, "autostart": False}})
add("menu-states-p2", "oracle_menu_keyboard",
    {"page": 2, "states": {"bark": True, "tftp": False,
                           "cost_guard": True, "traffic_guard": False,
                           "keepalive": True}})
add("menu-states-nondict", "oracle_menu_keyboard",
    {"page": 1, "states": "x", "current_account": ""})

INST = [
    {"id": "ocid1.instance.oc1..aaaa1111", "display-name": "甲机",
     "shape": "VM.Standard.A1.Flex", "public-ip": "203.0.113.9",
     "lifecycle-state": "RUNNING", "state": "RUNNING"},
    {"id": "ocid1.instance.oc1..bbbb2222",
     "shape": "VM.Standard.E2.1.Micro", "lifecycle-state": "STOPPED",
     "state": "STOPPED"},
    {"id": "ocid1.instance.oc1..cccc3333", "display-name": "丙机",
     "lifecycle-state": "TERMINATED", "state": "TERMINATED"},
    {"id": "ocid1.instance.oc1..dddd4444", "display-name": "丁机",
     "shape": "VM.Standard.A1.Flex", "lifecycle-state": "PROVISIONING"},
    {"id": "ocid1.instance.oc1..eeee5555", "display-name": "戊机",
     "shape": "VM.Standard.E2.1.Micro", "public-ip": "203.0.113.10",
     "lifecycle-state": "running", "state": "RUNNING"},
]
add("ilist-mixed", "instance_list_keyboard", {"instances": INST})
add("ilist-empty", "instance_list_keyboard", {"instances": []})
add("ilist-all-terminated", "instance_list_keyboard",
    {"instances": [INST[2]]})
add("ilist-nondict", "instance_list_keyboard",
    {"instances": ["x", {"lifecycle-state": "RUNNING"}]})
add("ilist-noip-state", "instance_list_keyboard",
    {"instances": [{"id": "ocid1.instance.oc1..ffff6666",
                    "lifecycle-state": "STOPPED", "state": "weird"}]})

add("boot-preset", "boot_preset_keyboard", {})
add("boot-confirm-e2-target", "boot_confirm_keyboard",
    {"preset": {"shape": "VM.Standard.E2.1.Micro", "target_cpu": "7j13"},
     "allowed_models": ["7j13", "7j14"]})
add("boot-confirm-e2-any", "boot_confirm_keyboard",
    {"preset": {"shape": "VM.Standard.E2.1.Micro"},
     "allowed_models": ["7j13"]})
add("boot-confirm-a1", "boot_confirm_keyboard",
    {"preset": {"shape": "VM.Standard.A1.Flex", "target_cpu": "x"},
     "allowed_models": ["7j13"]})
add("boot-confirm-none", "boot_confirm_keyboard", {"preset": None})
add("boot-confirm-empty-models", "boot_confirm_keyboard",
    {"preset": {"shape": "VM.Standard.E2.1.Micro", "target_cpu": True},
     "allowed_models": []})

add("bark-on", "bark_keyboard", {"enabled": True, "configured": True})
add("bark-off", "bark_keyboard", {"enabled": False, "configured": False})
add("bark-genkey", "bark_genkey_confirm_keyboard", {})
add("bark-cancel", "bark_input_cancel_keyboard", {})

add("gfw-configured", "gfw_keyboard",
    {"instances": INST[:2], "enabled_ids": [INST[0]["id"]],
     "configured": True})
add("gfw-unconfigured", "gfw_keyboard",
    {"instances": INST[1:3], "enabled_ids": [], "configured": False})
add("gfw-empty", "gfw_keyboard",
    {"instances": [], "enabled_ids": None, "configured": True})
add("gfw-cancel", "gfw_input_cancel_keyboard", {})

add("cg-full", "cost_guard_keyboard",
    {"cfg": {"enabled": True, "check_interval_hours": 1,
             "action": "alert_only", "order": "downscale_stop",
             "scope": "include_free", "protected_last_downscale": False,
             "release_reserved_ip": True, "delete_orphan_volumes": False,
             "thresholds": {"acct-a": 1, "acct-b": 2.5}},
     "profiles": [["acct-a", "甲账号"], ["acct-b", "乙账号"],
                  ["acct-c", "丙账号"]]})
add("cg-defaults", "cost_guard_keyboard", {"cfg": {}, "profiles": []})
add("cg-orders", "cost_guard_keyboard",
    {"cfg": {"order": "stop_direct", "scope": "paid_only",
             "action": "auto"}, "profiles": [["a", "甲"]]})
add("cg-order-unknown", "cost_guard_keyboard",
    {"cfg": {"order": "downscale_only", "thresholds": {"a": "x"}},
     "profiles": [["a", "甲"], ["b"]]})
add("cg-confirm", "cost_guard_confirm_keyboard", {"what": "toggle"})
add("cg-confirm-none", "cost_guard_confirm_keyboard", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
