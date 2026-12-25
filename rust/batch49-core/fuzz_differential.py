#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch49_pure_spec import dispatch, OPS

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch49-core"
random.seed(49)
H = "203.0.113.10"
FP = "SHA256:FakeFingerprint0123456789abcd"
VALS = [None, "", "alice", 0, 1, True, False, H, 22, 16789]
ENT = [
    {"sid": "s1", "kind": "console", "host_id": "inst-1", "active": True,
     "creator": "alice", "host": H, "port": 443, "username": "root",
     "created_at": 100, "created_iso": "t1", "last_iso": "t2",
     "last_active": 9000, "ws_connected": False, "disconnected_at": 0},
    {"sid": "s2", "kind": "ssh", "host_id": "h1", "active": False,
     "creator": "bob", "host": H, "port": 22, "username": "root",
     "created_at": 50, "created_iso": "t0", "last_iso": "t1",
     "last_active": 0, "ws_connected": True, "disconnected_at": None},
]
OCID = "ocid1.instance.oc1.ap-singapore-1.fake123abc"


def gen(op):
    r = random.choice
    if op == "connect_kwargs":
        return {"host": H, "port": r([22, 16789]), "username": "root",
                "key_path": r([None, "/fake/key", ""]),
                "key_exists": r([True, False]),
                "password_present": r([True, False])}
    if op == "bad_host_key_decision":
        return {"got_fp": r([None, FP, ""]), "pinned_fp": r([FP, "SHA256:x"]),
                "expected_fp": r([None, FP]), "console": r([True, False])}
    if op == "fetch_sysinfo_text":
        return {"raw": r(["Linux", [65, 66, 255], 42, None]),
                "is_bytes": r([True, False]), "failed": r([True, False])}
    if op == "send_decision":
        return {"channel_present": r([True, False]),
                "data": r(["ls\n", [104, 105], "中文", ""])}
    if op == "recv_decision":
        return {"channel_present": r([True, False]),
                "ready": r([True, False]), "data_len": r([0, 5]),
                "error": r([None, "err"])}
    if op == "session_is_active":
        return {k: r([True, False]) for k in
                ("active", "channel_present", "closed", "transport_present",
                 "transport_active", "proxy_present", "proxy_active")}
    if op == "manager_capacity":
        return {"count": r([0, 19, 20, 30])}
    if op == "session_record":
        return {"kind": r(["ssh", "console"]), "host": H, "port": 22,
                "username": "root", "host_id": "h1", "creator": "alice",
                "banner": r([None, "a\nb\n", "x"]), "now": 100}
    if op == "console_reuse_decision":
        return {"entries": ENT, "instance_id": r(["inst-1", "inst-9"]),
                "creator": r(["alice", "bob"])}
    if op == "list_sessions":
        return {"entries": ENT, "username": r([None, "alice", "bob"])}
    if op == "cleanup_idle":
        return {"entries": ENT, "now": r([0, 10000])}
    if op == "append_output":
        return {"buffer": r([None, ["a\n"]]), "text": r(["b\nc", "", None])}
    if op == "output_snapshot":
        return {"buffer": r([["a\n", "b"], None]),
                "exists": r([True, False])}
    if op == "ticket_response":
        return {"username": r(VALS), "ticket": "t1"}
    if op == "confirm_request":
        return {"host": r([H, "", None]), "port": r([22, None, 0]),
                "fp": r([FP, None]), "confirmed": r([True, False])}
    if op == "expected_request":
        return {"host": r([H, None]), "port": r([22, None]),
                "fp": r([FP, ""]), "source": r([None, "auto"]),
                "instance": r([None, "inst-fake"])}
    if op == "expected_list":
        return {"data": r([None, {}, {"a": {"host": "a", "port": 22},
                                      "b": {"host": "b", "port": 1}}])}
    if op == "host_key_response":
        return {"kind": r(["unknown", "changed"]), "host": H, "port": 22,
                "fp": FP, "key_type": "ssh-ed25519",
                "expected": r([None, FP]), "reasons": r([None, []]),
                "sanitized": "fake"}
    if op == "connect_request":
        return {"body": r([{}, {"host_id": "h1"},
                           {"host": H, "username": "root"}]),
                "record": r([None, {"host": H, "username": "root",
                                    "port": 16789, "key_path": "/fake/k"}]),
                "blocked": r([True, False]), "reason": "内网段"}
    if op == "connect_error":
        return {"kind": r(["FileNotFound", "Auth", "SSH", "OSError"]),
                "sanitized": "fake"}
    if op == "instance_password_decision":
        return {"fixed_present": r([True, False]),
                "stored_present": r([True, False])}
    if op == "instance_attempts":
        return {"results": r([
            [], [{"port": 22, "outcome": "success"}],
            [{"port": 16789, "outcome": "auth"}],
            [{"port": 16789, "outcome": "host_key"}],
            [{"port": 16789, "outcome": "ssh_error", "error": "x"}]]),
            "recorded_port": r([None, 22, 16789])}
    if op == "parse_console_command":
        return {"text": r([
            "", "ssh -p 443",
            f"ssh {OCID}@instance-console.ap-seoul-1.oci.oraclecloud.com",
            f"ssh {OCID}@evil.example.com",
            "ssh user@instance-console.ap-seoul-1.oci.oraclecloud.com"])}
    if op == "console_key_path":
        return {"env_value": r([None, "/fake/id.pub"]),
                "home": "/home/fake", "exists": r([True, False])}
    if op == "console_key_candidates":
        return {"resolved": r([None, "/fake/key",
                               "/home/fake/.ssh/id_rsa"]),
                "home": "/home/fake",
                "existing": ["/home/fake/.ssh/id_rsa", "/fake/key"]}
    if op == "console_error":
        return {"kind": r(["parse", "auth", "ssh"]), "sanitized": "fake"}
    if op == "session_access":
        return {"exists": r([True, False]), "owned": r([True, False]),
                "closed": r([True, False]), "output": r([None, "out"])}
    if op == "ws_decision":
        return {k: r([True, False]) for k in
                ("auth_present", "origin_allowed", "entry_exists", "owned")}
    if op == "ws_message_decision":
        return {"msg": r([None, {"type": "input", "data": "x"},
                          {"type": "input", "data": ""},
                          {"type": "resize", "cols": 100, "rows": 30},
                          {"type": "resize", "cols": "x"},
                          {"type": "ping"}, {"type": "nope"}])}
    if op == "ws_output_payload":
        return {"data_b64": r(["aGk=", "", None])}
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
