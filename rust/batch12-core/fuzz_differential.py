#!/usr/bin/env python3
import json, pathlib, random, subprocess
from batch12_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE/"target"/"release"/"mbot-batch12-core"
random.seed(42)
STATES = ["RUNNING", "STOPPED", "TERMINATED", "PROVISIONING", "running", "stopped", "", None]
def make(op):
    if op in ("main_menu_keyboard", "batch_action_keyboard"):
        return {}
    if op == "instance_actions_keyboard":
        return {"idx": random.randint(0, 9), "state": random.choice(STATES)}
    if op == "batch_select_keyboard":
        n = random.randint(0, 5)
        return {"instances": [
                    {"display-name": random.choice(["甲", "乙", "", None]),
                     "id": random.choice(["ocid1.instance.oc1..aaaa1111", "xy", "", None]),
                     "lifecycle-state": random.choice(STATES)}
                    for _ in range(n)],
                "selected": random.sample(range(6), random.randint(0, 3))}
    if op == "confirm_keyboard":
        return {"action": random.choice(["stop", "terminate", "dd", "resize"]),
                "idx": random.randint(0, 9),
                "confirm_text": random.choice([None, "", "✅ 确认"]),
                "target_id": random.choice(
                    [None, "", "ocid1.instance.oc1..aaaa1234wxyz", "---", "中文abc123"])}
    return {"tasks": [{"id": random.choice([1, 2, "x9", None]),
                       "label": random.choice(["甲任务", "", None])}
                      for _ in range(random.randint(0, 4))],
            "filter": random.choice(["running", "failed", "success", "all", "x", None])}
ops = ["main_menu_keyboard", "instance_actions_keyboard", "batch_select_keyboard",
       "batch_action_keyboard", "confirm_keyboard", "fmt_task_list"]
fails = total = 0
for _ in range(100):
    for op in ops:
        inp = make(op); total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True, timeout=30,
            input=json.dumps({"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False))
        try: got = json.loads(p.stdout).get("result")
        except Exception: got = None
        if p.returncode != 0 or got != expected:
            fails += 1; print("FAIL", op, inp, "got", got, "want", expected)
print(f"fuzz {total-fails}/{total} matched")
raise SystemExit(1 if fails else 0)
