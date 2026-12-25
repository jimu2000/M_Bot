#!/usr/bin/env python3
"""Random differential fuzz vs Python spec."""
import copy, json, pathlib, random, subprocess, sys
from batch4_pure_spec import dispatch, confirm_target_tail
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target/release/mbot-batch4-core"
rng = random.Random(20261225)
ACTIONS = ["delgroup", "terminate", "start", "rename", "bogus", "", "dd"]
IDS = ["ocid1.instance.oc1..abcdef123456", "x", "", None, "a-b-123456789",
       "vol.99998888", "目标-éè-abcdef123456", "éè中文"]
fails = total = 0
for i in range(100):
    act, idx, tid = rng.choice(ACTIONS), rng.randint(0, 5), rng.choice(IDS)
    now = rng.choice([0, 1000, 1600, 1601, 5000])
    pend = {}
    if rng.random() < 0.8:
        pend[f"{act}:{idx}"] = {"target_id": tid, "target_name": "v",
                                "created_at": rng.choice([0, 400, 1000])}
    tail = rng.choice([confirm_target_tail(tid), "", "zzzzzzzz", None])
    kb = rng.choice([None, {}, {"inline_keyboard": []},
                     {"inline_keyboard": [[{"text": str(rng.randint(0,2))}]]},
                     "x", 1])
    cases = [
        ("action_classify", {"action": act}),
        ("confirm_target_tail", {"target_id": tid}),
        ("build_confirm_callback", {"action": act, "idx": idx, "target_id": tid}),
        ("register_pending", {"pending": copy.deepcopy(pend), "action": act,
                              "idx": idx, "target_id": tid,
                              "target_name": "n", "now": now}),
        ("validate_pending", {"pending": copy.deepcopy(pend), "action": act,
                              "idx": idx, "tail": tail,
                              "consume": rng.random() < 0.5, "now": now}),
        ("is_reauth_valid", {"until": rng.choice([None, 0, 1600]), "now": now}),
        ("mark_reauth", {"now": now}),
        ("markup_equal", {"old": kb, "new": rng.choice([None, {}, kb])}),
    ]
    for op, inp in cases:
        total += 1
        expected = dispatch(op, copy.deepcopy(inp))
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} matched")
sys.exit(1 if fails else 0)
