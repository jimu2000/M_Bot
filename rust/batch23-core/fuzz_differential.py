#!/usr/bin/env python3
import json, pathlib, random, subprocess, sys
from batch23_pure_spec import run_op
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch23-core"
random.seed(20261225)
U = ["ocid1.user.oc1..aaaa1111", "ocid1.user.oc1..bbbb2222",
     "ocid1.user.oc1..cccc3333", "bad", "", None,
     " ocid1.user.oc1..dddd4444", "ocid1.user.oc1..eeee5555 "]
ROLES = ["super_admin", "iam_admin", "readonly", "bot_api", "bad", None, ""]

def rand_roles():
    if random.random() < 0.15:
        return None
    return {random.choice([u for u in U if isinstance(u, str)]):
            random.choice(ROLES) for _ in range(random.randint(0, 4))}

def gen(op):
    if op == "role_label":
        return {"role": random.choice(ROLES + [0, 5])}
    if op == "parse_roles":
        data = random.choice([{"roles": rand_roles() or {}}, {"roles": []},
                              {}, None, "x", {"roles": rand_roles()}])
        return {"data": data, "file_missing": random.choice([True, False])}
    if op in ("clean_roles", "roles_payload"):
        return {"roles": rand_roles()}
    if op == "set_role":
        return {"roles": rand_roles(),
                "status": random.choice(["present", "missing", "corrupt"]),
                "ocid": random.choice(U), "role": random.choice(ROLES)}
    if op == "remove_role":
        return {"roles": rand_roles(),
                "status": random.choice(["present", "missing", "corrupt"]),
                "ocid": random.choice(U)}
    return {"actor": random.choice(U),
            "protected": random.choice(
                [None, [], [U[0]], [U[1], U[2]]]),
            "status": random.choice(["present", "missing", "corrupt"]),
            "bootstrap": random.choice([True, False]),
            "allow_empty": random.choice([True, False]),
            "roles": rand_roles()}

OPS = ["role_label", "parse_roles", "clean_roles", "roles_payload",
       "set_role", "remove_role", "resolve_actor_role"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = run_op(op, inp)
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
print(f"fuzz {total-fails}/{total} matched")
sys.exit(1 if fails else 0)
