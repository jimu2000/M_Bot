#!/usr/bin/env python3
import json
from batch4_pure_spec import dispatch, confirm_target_tail

cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, json.loads(json.dumps(inp)))})

for a in ["delgroup", "delpolicy", "rmgroup", "terminate", "resetadminpw",
          "start", "dd", "rename", "unknown", "", None]:
    add(f"classify-{a}", "action_classify", {"action": a})
for t in ["ocid1.instance.oc1..abcdef123456", "short", "", None,
          "---...---", "a-b_c.d/e", "12345678", "123456789",
          "目标-éè-abcdef123456", "éè中文", "café-12345678"]:
    add(f"tail-{t}", "confirm_target_tail", {"target_id": t})
add("cb-tail", "build_confirm_callback",
    {"action": "terminate", "idx": 3, "target_id": "ocid1.x.abcdef123456"})
add("cb-notail", "build_confirm_callback",
    {"action": "start", "idx": 0, "target_id": ""})
add("cb-null", "build_confirm_callback",
    {"action": "stop", "idx": 1, "target_id": None})
add("reg-new", "register_pending",
    {"pending": {}, "action": "terminate", "idx": 2,
     "target_id": "id-abcdef123456", "target_name": "vm1", "now": 1000})
add("reg-overwrite", "register_pending",
    {"pending": {"terminate:2": {"target_id": "old", "target_name": "o",
                                  "created_at": 1}, "start:0": {"x": 1}},
     "action": "terminate", "idx": 2, "target_id": "newid12345678",
     "target_name": "vm2", "now": 2000})
add("reg-null-pending", "register_pending",
    {"pending": None, "action": "delvol", "idx": 5,
     "target_id": "vol12345678", "target_name": None, "now": 10})

TID = "ocid1.instance.oc1..abcdef123456"
TAIL = confirm_target_tail(TID)
def pend(created=1000, tid=TID):
    return {"terminate:2": {"target_id": tid, "target_name": "vm1",
                            "created_at": created}}
add("val-ok-consume", "validate_pending",
    {"pending": pend(), "action": "terminate", "idx": 2, "tail": TAIL,
     "consume": True, "now": 1100})
add("val-ok-keep", "validate_pending",
    {"pending": pend(), "action": "terminate", "idx": 2, "tail": TAIL,
     "consume": False, "now": 1100})
add("val-ttl-600", "validate_pending",
    {"pending": pend(), "action": "terminate", "idx": 2, "tail": TAIL,
     "consume": True, "now": 1600})
add("val-ttl-601", "validate_pending",
    {"pending": pend(), "action": "terminate", "idx": 2, "tail": TAIL,
     "consume": True, "now": 1601})
add("val-missing", "validate_pending",
    {"pending": {}, "action": "terminate", "idx": 2, "tail": TAIL,
     "consume": True, "now": 1100})
add("val-wrong-idx", "validate_pending",
    {"pending": pend(), "action": "terminate", "idx": 9, "tail": TAIL,
     "consume": True, "now": 1100})
add("val-tail-mismatch", "validate_pending",
    {"pending": pend(), "action": "terminate", "idx": 2, "tail": "zzzzzzzz",
     "consume": True, "now": 1100})
add("val-tail-empty", "validate_pending",
    {"pending": pend(), "action": "terminate", "idx": 2, "tail": "",
     "consume": True, "now": 1100})
add("val-no-target", "validate_pending",
    {"pending": pend(tid=""), "action": "terminate", "idx": 2, "tail": TAIL,
     "consume": True, "now": 1100})
add("val-no-created", "validate_pending",
    {"pending": {"terminate:2": {"target_id": TID, "target_name": "v"}},
     "action": "terminate", "idx": 2, "tail": TAIL, "consume": True,
     "now": 601})
add("val-replay-after-consume", "validate_pending",
    {"pending": {}, "action": "terminate", "idx": 2, "tail": TAIL,
     "consume": True, "now": 1200})

for until, now in [(1600, 1599), (1600, 1600), (1600, 1601), (None, 0),
                   (0, -1), (100, 50)]:
    add(f"reauth-{until}-{now}", "is_reauth_valid",
        {"until": until, "now": now})
for now in [0, 1000, 1700000000]:
    add(f"mark-{now}", "mark_reauth", {"now": now})

KB = {"inline_keyboard": [[{"text": "a", "callback_data": "x"}]]}
for name, old, new in [
        ("none-none", None, None), ("none-empty", None, {}),
        ("none-empty-kb", None, {"inline_keyboard": []}),
        ("empty-emptykb", {}, {"inline_keyboard": []}),
        ("kb-kb", KB, json.loads(json.dumps(KB))),
        ("kb-none", KB, None),
        ("kb-diff", KB, {"inline_keyboard": [[{"text": "b"}]]}),
        ("str-str", "x", "x"), ("str-none", "x", None),
        ("num-num", 1, 1), ("dict-other", {"a": 1}, {"a": 1}),
        ("kb-null", {"inline_keyboard": None}, None)]:
    add(f"markup-{name}", "markup_equal", {"old": old, "new": new})

with open("fixtures.json", "w", encoding="utf-8") as f:
    json.dump(cases, f, ensure_ascii=False, indent=1)
print(len(cases), "cases")
