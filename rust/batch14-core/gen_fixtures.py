#!/usr/bin/env python3
import json, pathlib
from batch14_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})
for z in ["zone-fake-1", "z2", None, 7]:
    add(f"records-{z}", "domain_records_keyboard", {"zone_id": z})
    add(f"addtype-{z}", "domain_add_type_keyboard", {"zone_id": z})
add("addconfirm", "domain_add_confirm_keyboard", {"zone_id": "zone-fake-1"})
add("addcancel", "domain_add_cancel_keyboard", {"zone_id": "zone-fake-1"})
add("delconfirm", "domain_delete_confirm_keyboard", {"zone_id": "zone-fake-1", "idx": 3})
add("delconfirm-none", "domain_delete_confirm_keyboard", {})
recs = [
    {"type": "TXT", "name": "a.example.com", "content": "hello"},
    {"type": "A", "name": "b.example.com", "content": "203.0.113.9"},
    {"type": "A", "name": "c.example.com", "content": "203.0.113.10"},
    {"type": "AAAA", "name": "d.example.com", "content": "203.0.113.9"},
    {"name": "e.example.com"},
    {},
]
add("delpick-bound", "domain_delete_pick_keyboard",
    {"zone_id": "zone-fake-1", "records": recs,
     "bound_map": {"203.0.113.9": "甲机", "203.0.113.10": "乙机"}})
add("delpick-empty", "domain_delete_pick_keyboard",
    {"zone_id": "z", "records": [], "bound_map": {}})
add("delpick-nomap", "domain_delete_pick_keyboard",
    {"zone_id": "z", "records": recs})
many = [{"type": "A", "name": f"h{i}.example.com", "content": f"203.0.113.{i}"}
        for i in range(25)]
add("delpick-20", "domain_delete_pick_keyboard",
    {"zone_id": "z", "records": many, "bound_map": {"203.0.113.24": "尾机"}})
for gb in [200, 1024, 5120, 9216, 0, 1023, 2048, -1024, "350", "abc", None, 1.5, True]:
    add(f"threshold-{gb}", "fmt_threshold", {"gb": gb})
for a in ["notify", "block", "limit", "x", None, ""]:
    add(f"action-{a}", "traffic_action_label", {"action": a})
add("guard-default", "traffic_guard_keyboard", {"cfg": {}})
add("guard-on", "traffic_guard_keyboard",
    {"cfg": {"enabled": True, "action": "block", "notify_enabled": False,
             "threshold_gb": 1024, "instance_ids": ["i1", "i2"]}})
add("guard-presets", "traffic_guard_keyboard",
    {"cfg": {"action": "limit", "threshold_gb": 350},
     "presets": [350, 1024, 777]})
add("guard-presets-empty", "traffic_guard_keyboard",
    {"cfg": {"enabled": True}, "presets": []})
insts = [
    {"id": "ocid1.instance.oc1..aaaa1111", "display-name": "甲机"},
    {"id": "ocid1.instance.oc1..bbbb2222"},
    {},
]
add("scope-empty", "traffic_guard_scope_keyboard",
    {"instances": insts, "cfg": {}})
add("scope-some", "traffic_guard_scope_keyboard",
    {"instances": insts,
     "cfg": {"instance_ids": ["ocid1.instance.oc1..bbbb2222"]}})
add("scope-none", "traffic_guard_scope_keyboard", {})
add("keepalive", "keepalive_keyboard",
    {"instances": insts,
     "cfg": {"ocid1.instance.oc1..aaaa1111": True},
     "state": {"gave_up": ["ocid1.instance.oc1..bbbb2222"]}})
add("keepalive-empty", "keepalive_keyboard", {"instances": []})
add("ssl", "ssl_watch_keyboard",
    {"domains": ["example.com", "a.example.com"]})
add("ssl-empty", "ssl_watch_keyboard", {"domains": []})
add("ssl-cancel", "ssl_add_cancel_keyboard", {})
(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
