#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch48_pure_spec import dispatch, OPS

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch48-core"
random.seed(48)
VALS = [None, "", "alice", 0, 1, True, False, "203.0.113.10", 22, 16789]
FPS = [None, "", "SHA256:AbC123", "abc123", "AA:BB", "sha256:xyz"]
TICKETS = {"t1": {"username": "alice", "expires": 500},
           "t2": {"username": "bob", "expires": 50}}
PEND = {"203.0.113.10:22": {"host": "203.0.113.10", "port": 22,
                             "key_type": "ssh-ed25519",
                             "fingerprint": "SHA256:AbC123",
                             "md5_fingerprint": "aa:bb", "expires": 900}}

def gen(op):
    r = random.choice
    if op == "build_banner":
        return {"sysinfo": r([None, "", "a", "a\nb\nc\nd", "\n x \n y "])}
    if op == "session_username":
        return {"session": r([None, "alice", {"username": "bob"}, {}, 3])}
    if op == "session_owned":
        return {"entry": r([None, {}, {"creator": "alice"}, {"creator": ""}]),
                "username": r(VALS)}
    if op == "ws_origin_allowed":
        return {"origin": r([None, "", "https://panel.example",
                             "https://evil.example", "x"]),
                "netloc": "panel.example"}
    if op == "require_auth_decision":
        return {"session": r([None, "alice", ""])}
    if op == "ticket_create":
        return {"tickets": TICKETS, "ticket": r(["t3", "t1"]),
                "username": "carol", "now": r([0, 50, 500])}
    if op == "ticket_consume":
        return {"tickets": TICKETS, "ticket": r(["t1", "t2", "no", ""]),
                "now": r([0, 50, 499, 500])}
    if op == "ws_auth_decision":
        return {"cookie_session": r([None, "dave"]),
                "protocols": r(["sess-a", "mbot-ticket-t1", "x, sess-a", ""]),
                "sessions": {"sess-a": "alice"}, "tickets": TICKETS,
                "now": r([0, 500])}
    if op == "host_key_error_message":
        return {"kind": r(["unknown", "changed", "x"]), "host": "203.0.113.10",
                "port": r([22, 16789]), "fp": r(FPS), "key_type": "ssh-ed25519"}
    if op == "host_key_fingerprints":
        return {"raw_bytes": [random.randint(0, 255) for _ in range(random.randint(0, 40))],
                "md5_bytes": [random.randint(0, 255) for _ in range(random.randint(0, 16))]}
    if op == "pending_filter":
        return {"data": PEND, "now": r([0, 899, 900])}
    if op == "pending_record":
        return {"host": "203.0.113.10", "port": r([22, 16789]),
                "key_b64": "AAAAfake", "key_type": "ssh-ed25519",
                "fp": r(FPS), "md5": "aa:bb", "now": r([0, 100])}
    if op == "pending_take":
        return {"records": PEND, "host": "203.0.113.10", "port": 22,
                "fp": r(FPS), "rebuild_ok": r([True, False])}
    if op == "pending_list":
        return {"records": PEND, "now": r([0, 1000])}
    if op == "normalize_fingerprint":
        return {"fp": r(FPS)}
    if op == "fingerprints_match":
        return {"a": r(FPS), "b": r(FPS)}
    if op == "expected_host_record":
        return {"host": r(VALS), "port": r([22, "16789", None, "x"]),
                "fp": r(FPS), "source": r([None, "manual", "auto"]),
                "instance": r([None, "inst-fake"]), "now": 7}
    if op == "classify_mismatch":
        return {"reinstalled": r([True, False, None])}
    if op == "known_hosts_name":
        return {"host": "203.0.113.10", "port": r([22, 16789, "22"])}
    if op == "known_hosts_write":
        return {"lines": ["203.0.113.10 ssh-ed25519 AAAAold\n", "\n"],
                "name": r(["203.0.113.10", "new.example"]),
                "key_type": "ssh-ed25519", "key_b64": "AAAAnew",
                "replace": r([True, False])}
    if op == "confirm_host_decision":
        return {"taken": r([None, {"x": 1}]), "written": r([True, False]),
                "expected_fp": r(FPS), "record_fp": r(FPS)}
    if op == "gateway_host_decision":
        return {"stored": r([[], [{"name": "h", "b64": "AAAA"}]]),
                "actual_name": "h", "actual_b64": r(["AAAA", "BBBB"]),
                "first_fp": r(FPS)}
    if op == "missing_host_decision":
        return {"expected_fp": r(FPS), "fp": r(FPS),
                "auto_trust": r([True, False])}
    if op == "hosts_parse":
        return {"data": r([None, [{"id": 1}], {"hosts": [{"id": 2}]}, {"x": 1}]),
                "exists": r([True, False])}
    if op == "get_host":
        return {"hosts": [{"id": 1}, {"name": "b"}], "id": r([1, "1", None, 9])}
    return {}

fails = 0
total = 0
for op in OPS:
    for _ in range(100):
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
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
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
