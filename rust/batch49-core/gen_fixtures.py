#!/usr/bin/env python3
import json, pathlib
from batch49_pure_spec import dispatch

H = "203.0.113.10"
FP = "SHA256:FakeFingerprint0123456789abcd"
CASES = []
def add(name, op, inp):
    CASES.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

for i, args in enumerate([
        ("/fake/key", False, True), ("/fake/key", True, False),
        (None, False, True), (None, False, False), ("", False, True)]):
    add(f"kwargs-{i}", "connect_kwargs",
        {"host": H, "port": 16789, "username": "root", "key_path": args[0],
         "key_exists": args[1], "password_present": args[2]})
for i, args in enumerate([(None, FP, FP, False), (FP, FP, None, False),
                          (FP, "SHA256:other", FP, False),
                          (FP, FP, FP, True), ("", FP, FP, False)]):
    add(f"badhost-{i}", "bad_host_key_decision",
        {"got_fp": args[0], "pinned_fp": args[1], "expected_fp": args[2],
         "console": args[3]})
add("console-banner", "console_banner", {})
add("sysinfo-bytes", "fetch_sysinfo_text",
    {"raw": [76, 105, 110, 117, 120, 255], "is_bytes": True, "failed": False})
add("sysinfo-str", "fetch_sysinfo_text",
    {"raw": "Linux fake", "is_bytes": False, "failed": False})
add("sysinfo-failed", "fetch_sysinfo_text",
    {"raw": "x", "is_bytes": False, "failed": True})
add("sysinfo-num", "fetch_sysinfo_text",
    {"raw": 42, "is_bytes": False, "failed": False})
add("send-str", "send_decision", {"channel_present": True, "data": "ls -la\n"})
add("send-bytes", "send_decision",
    {"channel_present": True, "data": [104, 105, 10]})
add("send-absent", "send_decision", {"channel_present": False, "data": "x"})
add("send-unicode", "send_decision", {"channel_present": True, "data": "中文"})
for i, args in enumerate([(True, True, 5, None), (False, True, 5, None),
                          (True, False, 5, None), (True, True, 5, "err")]):
    add(f"recv-{i}", "recv_decision",
        {"channel_present": args[0], "ready": args[1], "data_len": args[2],
         "error": args[3]})
for i, args in enumerate([
        (True, True, False, True, True, True, True),
        (False, True, False, True, True, True, True),
        (True, False, False, True, True, True, True),
        (True, True, True, True, True, True, True),
        (True, True, False, True, False, True, True),
        (True, True, False, False, False, True, True),
        (True, True, False, True, True, True, False)]):
    add(f"active-{i}", "session_is_active",
        {"active": args[0], "channel_present": args[1], "closed": args[2],
         "transport_present": args[3], "transport_active": args[4],
         "proxy_present": args[5], "proxy_active": args[6]})
for i, c in enumerate([0, 19, 20, 21]):
    add(f"capacity-{i}", "manager_capacity", {"count": c})
add("record-ssh", "session_record",
    {"kind": "ssh", "host": H, "port": 22, "username": "root",
     "host_id": "host-fake", "creator": "alice", "banner": "hi\nthere\n",
     "now": 1000})
add("record-console", "session_record",
    {"kind": "console", "host": H, "port": 443, "username": "root",
     "host_id": "inst-fake", "creator": "bob", "banner": None, "now": 5})
ENT = [
    {"sid": "s1", "kind": "console", "host_id": "inst-1", "active": False,
     "creator": "alice"},
    {"sid": "s2", "kind": "console", "host_id": "inst-1", "active": True,
     "creator": "alice"},
    {"sid": "s3", "kind": "ssh", "host_id": "inst-1", "active": True,
     "creator": "bob"},
]
add("reuse-owned", "console_reuse_decision",
    {"entries": ENT, "instance_id": "inst-1", "creator": "alice"})
add("reuse-other", "console_reuse_decision",
    {"entries": ENT, "instance_id": "inst-1", "creator": "bob"})
add("reuse-create", "console_reuse_decision",
    {"entries": ENT, "instance_id": "inst-9", "creator": "alice"})
add("reuse-empty", "console_reuse_decision",
    {"entries": [], "instance_id": "inst-1", "creator": "alice"})
LIST = [
    {"sid": "b", "host": H, "port": 22, "username": "root", "host_id": "h1",
     "kind": None, "created_at": 200, "created_iso": "t2",
     "last_iso": "t3", "active": True, "ws_connected": True,
     "creator": "alice"},
    {"sid": "a", "host": H, "port": 16789, "username": "root",
     "host_id": "h2", "kind": "console", "created_at": 100,
     "created_iso": "t1", "last_iso": "t1", "active": False,
     "ws_connected": False, "creator": "bob"},
    {"sid": "c", "host": H, "port": 22, "username": "root", "host_id": None,
     "kind": "ssh", "created_at": 100, "created_iso": "t1",
     "last_iso": "t4", "active": True, "ws_connected": False,
     "creator": ""},
]
add("list-all", "list_sessions", {"entries": LIST, "username": None})
add("list-alice", "list_sessions", {"entries": LIST, "username": "alice"})
IDLE = [
    {"sid": "idle", "last_active": 0, "ws_connected": True,
     "disconnected_at": None, "active": True},
    {"sid": "grace", "last_active": 9999, "ws_connected": False,
     "disconnected_at": 0, "active": True},
    {"sid": "dead", "last_active": 9999, "ws_connected": True,
     "disconnected_at": None, "active": False},
    {"sid": "live", "last_active": 9999, "ws_connected": True,
     "disconnected_at": None, "active": True},
    {"sid": "grace-live", "last_active": 9999, "ws_connected": False,
     "disconnected_at": 9900, "active": True},
]
add("cleanup", "cleanup_idle", {"entries": IDLE, "now": 10000})
add("append", "append_output", {"buffer": ["a\n"], "text": "b\nc"})
add("append-none", "append_output", {"buffer": None, "text": "x\n"})
add("snapshot", "output_snapshot", {"buffer": ["a\n", "b"], "exists": True})
add("snapshot-missing", "output_snapshot",
    {"buffer": ["a"], "exists": False})
add("ticket-resp", "ticket_response", {"username": "alice", "ticket": "t1"})
add("ticket-resp-empty", "ticket_response", {"username": None, "ticket": "t2"})
for i, args in enumerate([(H, 22, FP, True), ("", 22, FP, True),
                          (H, 22, None, True), (H, None, FP, False),
                          (H, 0, FP, True)]):
    add(f"confirm-{i}", "confirm_request",
        {"host": args[0], "port": args[1], "fp": args[2],
         "confirmed": args[3]})
add("expected-req", "expected_request",
    {"host": H, "port": None, "fp": FP, "source": None,
     "instance": "inst-fake"})
add("expected-req-bad", "expected_request",
    {"host": None, "port": 22, "fp": FP, "source": "auto", "instance": None})
add("expected-list", "expected_list",
    {"data": {"b": {"host": "b.example", "port": 22},
              "a": {"host": "a.example", "port": 16789},
              "c": {"host": "a.example", "port": 22}, "d": "junk"}})
add("expected-list-junk", "expected_list", {"data": [1, 2]})
add("hk-resp-unknown", "host_key_response",
    {"kind": "unknown", "host": H, "port": 22, "fp": FP,
     "key_type": "ssh-ed25519", "expected": None, "reasons": None,
     "sanitized": "未知主机密钥"})
add("hk-resp-changed", "host_key_response",
    {"kind": "changed", "host": H, "port": 22, "fp": FP,
     "key_type": "ssh-rsa", "expected": "SHA256:old", "reasons": None,
     "sanitized": "主机密钥已变更"})
REC = {"host": H, "username": "root", "port": 16789, "key_path": "/fake/k"}
add("connect-record", "connect_request",
    {"body": {"host_id": "h1"}, "record": REC, "blocked": False,
     "reason": None})
add("connect-missing-record", "connect_request",
    {"body": {"host_id": "h9"}, "record": None, "blocked": False,
     "reason": None})
add("connect-body", "connect_request",
    {"body": {"host": H, "username": "ubuntu", "port": 22}, "record": None,
     "blocked": False, "reason": None})
add("connect-blocked", "connect_request",
    {"body": {"host": "10.0.0.5", "username": "root"}, "record": None,
     "blocked": True, "reason": "内网段"})
add("connect-no-host", "connect_request",
    {"body": {}, "record": None, "blocked": False, "reason": None})
add("connect-record-empty-user", "connect_request",
    {"body": {"host_id": "h1"},
     "record": {"host": H, "username": "", "port": 22},
     "blocked": False, "reason": None})
for i, kind in enumerate(["FileNotFound", "Auth", "SSH", "OSError",
                          "timeout", "weird"]):
    add(f"connect-err-{i}", "connect_error",
        {"kind": kind, "sanitized": "fake detail"})
for i, args in enumerate([(True, False), (False, True), (False, False)]):
    add(f"inst-pw-{i}", "instance_password_decision",
        {"fixed_present": args[0], "stored_present": args[1]})
add("attempts-success", "instance_attempts",
    {"results": [{"port": 16789, "outcome": "ssh_error", "error": "timeout"},
                 {"port": 22, "outcome": "success"}],
     "recorded_port": 16789})
add("attempts-hostkey", "instance_attempts",
    {"results": [{"port": 16789, "outcome": "host_key"}],
     "recorded_port": 16789})
add("attempts-auth", "instance_attempts",
    {"results": [{"port": 16789, "outcome": "auth"},
                 {"port": 22, "outcome": "auth"}],
     "recorded_port": 16789})
add("attempts-auth-norecord", "instance_attempts",
    {"results": [{"port": 16789, "outcome": "auth"}], "recorded_port": None})
add("attempts-ssh-fail", "instance_attempts",
    {"results": [{"port": 16789, "outcome": "ssh_error", "error": "refused"}],
     "recorded_port": None})
add("attempts-empty", "instance_attempts",
    {"results": [], "recorded_port": 22})
OCID = "ocid1.instance.oc1.ap-singapore-1.fake123abc"
add("parse-console", "parse_console_command",
    {"text": f"ssh -p 443 {OCID}@instance-console.ap-singapore-1.oci.oraclecloud.com"})
add("parse-console-proxy", "parse_console_command",
    {"text": f"ssh -o ProxyCommand='ssh -W %h:%p -p 2222 {OCID}@instance-console.us-chicago-1.oci.oraclecloud.com' x"})
add("parse-console-empty", "parse_console_command", {"text": "  "})
add("parse-console-no-user", "parse_console_command", {"text": "ssh -p 443"})
add("parse-console-bad-host", "parse_console_command",
    {"text": f"ssh {OCID}@evil.example.com"})
add("parse-console-no-ocid", "parse_console_command",
    {"text": "ssh user@instance-console.ap-seoul-1.oci.oraclecloud.com"})
add("key-path-env", "console_key_path",
    {"env_value": "/fake/id_rsa.pub", "home": "/home/fake", "exists": True})
add("key-path-default", "console_key_path",
    {"env_value": None, "home": "/home/fake", "exists": True})
add("key-path-missing", "console_key_path",
    {"env_value": None, "home": "/home/fake", "exists": False})
add("candidates", "console_key_candidates",
    {"resolved": "/fake/key", "home": "/home/fake",
     "existing": ["/home/fake/.ssh/id_rsa", "/fake/key"]})
add("candidates-dedupe", "console_key_candidates",
    {"resolved": "/home/fake/.ssh/id_rsa", "home": "/home/fake",
     "existing": ["/home/fake/.ssh/id_rsa", "/home/fake/.ssh/id_ed25519"]})
for i, kind in enumerate(["parse", "auth", "ssh"]):
    add(f"console-err-{i}", "console_error",
        {"kind": kind, "sanitized": "fake"})
for i, args in enumerate([(True, True, False, "out"), (False, True, False, "o"),
                          (True, False, False, "o"), (True, True, True, "o"),
                          (True, True, False, None)]):
    add(f"access-{i}", "session_access",
        {"exists": args[0], "owned": args[1], "closed": args[2],
         "output": args[3]})
for i, args in enumerate([(True, True, True, True), (False, True, True, True),
                          (True, False, True, True), (True, True, False, True),
                          (True, True, True, False)]):
    add(f"ws-{i}", "ws_decision",
        {"auth_present": args[0], "origin_allowed": args[1],
         "entry_exists": args[2], "owned": args[3]})
for i, msg in enumerate([
        {"type": "input", "data": "ls\n"}, {"type": "input", "data": ""},
        {"type": "resize", "cols": 120, "rows": 40},
        {"type": "resize"}, {"type": "resize", "cols": "x"},
        {"type": "ping"}, {"type": "nope"}, None]):
    add(f"ws-msg-{i}", "ws_message_decision", {"msg": msg})
add("ws-output", "ws_output_payload", {"data_b64": "aGk="})
add("ws-closed", "ws_closed_payload", {})

pathlib.Path(__file__).with_name("fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(CASES))
