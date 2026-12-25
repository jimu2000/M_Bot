#!/usr/bin/env python3
import json, pathlib, random, subprocess, sys
from batch14_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch14-core"
random.seed(20261225)
ZONES = ["zone-fake-1", "z2", None, 7]
IPS = ["203.0.113.9", "203.0.113.10", "203.0.113.11"]
def insts():
    return [{"id": f"ocid1.instance.oc1..fake{i:04d}",
             **({"display-name": f"机{i}"} if random.random() < .5 else {})}
            for i in range(random.randint(0, 4))]
def gen(op):
    if op in ("domain_records_keyboard", "domain_add_type_keyboard",
              "domain_add_confirm_keyboard", "domain_add_cancel_keyboard"):
        return {"zone_id": random.choice(ZONES)}
    if op == "domain_delete_pick_keyboard":
        recs = [{"type": random.choice(["A", "TXT", "AAAA", None]),
                 "name": random.choice(["a.example.com", None, "b.example.com"]),
                 "content": random.choice(IPS + ["hello"])}
                for _ in range(random.randint(0, 25))]
        return {"zone_id": "zone-fake-1", "records": recs,
                "bound_map": {ip: "甲机" for ip in IPS if random.random() < .5}}
    if op == "domain_delete_confirm_keyboard":
        return {"zone_id": random.choice(ZONES), "idx": random.randint(0, 9)}
    if op == "fmt_threshold":
        return {"gb": random.choice([200, 1024, 2048, 0, -1024, "350",
                                     "abc", None, 1.5, True, 9216])}
    if op == "traffic_action_label":
        return {"action": random.choice(["notify", "block", "limit", "x", None])}
    if op == "traffic_guard_keyboard":
        cfg = {"enabled": random.random() < .5,
               "action": random.choice(["notify", "block", "limit", "x"]),
               "threshold_gb": random.choice([200, 1024, 350, None]),
               "instance_ids": ["i1"] * random.randint(0, 3)}
        if random.random() < .7:
            cfg["notify_enabled"] = random.random() < .5
        inp = {"cfg": cfg}
        if random.random() < .5:
            inp["presets"] = random.sample([200, 350, 1024, 5120, 9216, 777],
                                           random.randint(0, 4))
        return inp
    if op == "traffic_guard_scope_keyboard":
        ii = insts()
        return {"instances": ii,
                "cfg": {"instance_ids": [x["id"] for x in ii
                                         if random.random() < .5]}}
    if op == "keepalive_keyboard":
        ii = insts()
        return {"instances": ii,
                "cfg": {x["id"]: random.random() < .5 for x in ii},
                "state": {"gave_up": [x["id"] for x in ii
                                      if random.random() < .5]}}
    if op == "ssl_watch_keyboard":
        return {"domains": [f"d{i}.example.com"
                            for i in range(random.randint(0, 4))]}
    return {}
OPS = ["domain_records_keyboard", "domain_add_type_keyboard",
       "domain_add_confirm_keyboard", "domain_add_cancel_keyboard",
       "domain_delete_pick_keyboard", "domain_delete_confirm_keyboard",
       "fmt_threshold", "traffic_action_label", "traffic_guard_keyboard",
       "traffic_guard_scope_keyboard", "keepalive_keyboard",
       "ssl_watch_keyboard", "ssl_add_cancel_keyboard"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True, timeout=30,
                           input=json.dumps({"schema_version": 1, "op": op,
                                             "input": inp}, ensure_ascii=False))
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} matched")
sys.exit(1 if fails else 0)
