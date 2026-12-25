#!/usr/bin/env python3
"""Randomized differential: Rust vs Python spec, 100 rounds x 11 ops."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch15_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch15-core"
random.seed(20261225)
STATES = ["RUNNING", "STOPPED", "TERMINATED", "PROVISIONING", "running", "", None]
SHAPES = ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro", None, "X.Y"]

def inst(i):
    d = {"id": f"ocid1.instance.oc1..fake{i:04d}",
         "lifecycle-state": random.choice(STATES),
         "state": random.choice(STATES), "shape": random.choice(SHAPES)}
    if random.random() < 0.7:
        d["display-name"] = random.choice(["甲机", "乙机", ""])
    if random.random() < 0.5:
        d["public-ip"] = "203.0.113.9"
    return d

def gen(op):
    if op == "oracle_menu_keyboard":
        return {"page": random.choice([0, 1, 2, 3, -1, "1", "x", None]),
                "states": random.choice([None, {}, {"bark": True},
                                         {"monitor": False, "tftp": True}]),
                "current_account": random.choice([None, "", "甲账号"])}
    if op == "instance_list_keyboard":
        return {"instances": [inst(i) for i in range(random.randint(0, 6))]}
    if op == "boot_confirm_keyboard":
        return {"preset": random.choice([None, {},
                    {"shape": "VM.Standard.E2.1.Micro"},
                    {"shape": "VM.Standard.E2.1.Micro", "target_cpu": "7j13"},
                    {"shape": "VM.Standard.A1.Flex"}]),
                "allowed_models": random.choice([[], ["7j13"], ["a", "b"]])}
    if op == "bark_keyboard":
        return {"enabled": random.choice([True, False, None]),
                "configured": random.choice([True, False])}
    if op == "gfw_keyboard":
        insts = [inst(i) for i in range(random.randint(0, 4))]
        return {"instances": insts,
                "enabled_ids": [x["id"] for x in insts if random.random() < 0.5],
                "configured": random.choice([True, False])}
    if op == "cost_guard_keyboard":
        return {"cfg": {"enabled": random.choice([True, False]),
                        "check_interval_hours": random.choice([1, 6, None]),
                        "action": random.choice(["alert_only", "auto", None]),
                        "order": random.choice(["downscale_delete",
                            "downscale_stop", "stop_direct",
                            "downscale_only", "x", None]),
                        "scope": random.choice(["include_free", "paid", None]),
                        "protected_last_downscale":
                            random.choice([True, False]),
                        "release_reserved_ip": random.choice([True, False]),
                        "delete_orphan_volumes": random.choice([True, False]),
                        "thresholds": {"a": random.choice([0, 1, 2.5])}},
                "profiles": [["a", "甲账号"], ["b", "乙账号"]]
                            [:random.randint(0, 2)]}
    if op == "cost_guard_confirm_keyboard":
        return {"what": random.choice(["toggle", "interval", None])}
    return {}

OPS = ["oracle_menu_keyboard", "instance_list_keyboard",
       "boot_preset_keyboard", "boot_confirm_keyboard", "bark_keyboard",
       "bark_genkey_confirm_keyboard", "bark_input_cancel_keyboard",
       "gfw_keyboard", "gfw_input_cancel_keyboard", "cost_guard_keyboard",
       "cost_guard_confirm_keyboard"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp},
            ensure_ascii=False), capture_output=True, text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} matched")
sys.exit(1 if fails else 0)
