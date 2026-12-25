#!/usr/bin/env python3
"""Random differential fuzz: Rust vs Python spec, 100 rounds x 6 ops."""
import json, pathlib, random, subprocess, sys
from batch9_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch9-core"
random.seed(42)
WORDS = ["hello", "token=fake-1", "ip 198.51.100.9", "ocid1.instance.oc1.x.fake1234",
         "secret: fake-s", "password='fake-p'", "plain", "api_key=fake-k,",
         "bearer=fake-b", "x=1", "10.0.0.1", "ocid1.volume.oc1..zz99"]
def rnd_text(): return " ".join(random.choice(WORDS) for _ in range(random.randint(0, 4)))
def rnd_record():
    r = {}
    for k in ["kind", "status", "detail", "label", "logs", "result", "created_at", "origin", "cancel_requested", "grab_spec", "extra"]:
        if random.random() < 0.5:
            r[k] = random.choice([None, "", 0, "x", [rnd_text()], {"a": 1}, True, rnd_text()])
    return r
def rnd_grab():
    return {k: random.choice([None, "", 0, 3, 1.5, "fake"]) for k in
            ["instance_id", "attempts", "releases", "elapsed_seconds", "cpu_model"] if random.random() < 0.8}
CASES = {
    "redact_sensitive_text": lambda: {"text": rnd_text()},
    "normalize": lambda: {"record": rnd_record(), "now": random.choice([0, 1000, "t"])},
    "public_record": lambda: {"record": rnd_record()},
    "grab_success_to_dict": lambda: {"result": rnd_grab()},
    "grab_success_from_dict": lambda: {"data": rnd_grab()},
    "stamp": lambda: {"message": rnd_text(), "time_text": random.choice(["12:00", "", "2026-01-01"])},
}
fails = total = 0
for _ in range(100):
    for op, gen in CASES.items():
        inp = gen(); total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], input=json.dumps({"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False),
                           capture_output=True, text=True, timeout=30)
        try: got = json.loads(p.stdout).get("result")
        except Exception: got = None
        if p.returncode != 0 or got != expected:
            fails += 1; print("FAIL", op, inp, "got", got, "expected", expected)
print(f"{total-fails}/{total} matched")
sys.exit(1 if fails else 0)
