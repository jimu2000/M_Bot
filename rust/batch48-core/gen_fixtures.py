#!/usr/bin/env python3
import json, pathlib
from batch48_pure_spec import dispatch

H = "203.0.113.10"
FP = "SHA256:FakeFingerprint0123456789abcd"
CASES = []
def add(name, op, inp):
    CASES.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

add("banner-full", "build_banner", {"sysinfo": "Linux fake 6.8\nup 3 days\n/dev/sda1 50%\nMem 1G"})
add("banner-one", "build_banner", {"sysinfo": "only line"})
add("banner-empty", "build_banner", {"sysinfo": ""})
add("banner-none", "build_banner", {"sysinfo": None})
add("banner-blanks", "build_banner", {"sysinfo": "\n  \n first \n\nsecond\nthird "})
for i, s in enumerate([None, "alice", {"username": "bob"}, {"x": 1}, 42, ""]):
    add(f"sess-user-{i}", "session_username", {"session": s})
for i, (e, u) in enumerate([({"creator": "alice"}, "alice"),
                            ({"creator": "alice"}, "bob"),
                            ({"creator": ""}, "bob"), ({}, "bob"),
                            (None, "bob"), ("x", "bob")]):
    add(f"sess-owned-{i}", "session_owned", {"entry": e, "username": u})
for i, (o, n) in enumerate([("", "panel.example"), (None, "panel.example"),
                            ("https://panel.example", "panel.example"),
                            ("https://evil.example", "panel.example"),
                            ("https://panel.example:9527/x", "panel.example:9527"),
                            ("panel.example", "panel.example"),
                            ("  https://panel.example  ", "panel.example")]):
    add(f"origin-{i}", "ws_origin_allowed", {"origin": o, "netloc": n})
add("auth-none", "require_auth_decision", {"session": None})
add("auth-ok", "require_auth_decision", {"session": "alice"})
add("auth-empty", "require_auth_decision", {"session": ""})
T = {"old": {"username": "a", "expires": 100},
     "live": {"username": "b", "expires": 200}}
add("ticket-create", "ticket_create",
    {"tickets": T, "ticket": "t1", "username": "alice", "now": 150})
add("ticket-create-edge", "ticket_create",
    {"tickets": T, "ticket": "t2", "username": "alice", "now": 100})
add("ticket-create-none", "ticket_create",
    {"tickets": None, "ticket": "t3", "username": "alice", "now": 0})
add("ticket-consume-ok", "ticket_consume",
    {"tickets": T, "ticket": "live", "now": 150})
add("ticket-consume-expired", "ticket_consume",
    {"tickets": T, "ticket": "old", "now": 100})
add("ticket-consume-missing", "ticket_consume",
    {"tickets": T, "ticket": "nope", "now": 0})
add("ticket-consume-empty", "ticket_consume",
    {"tickets": T, "ticket": "", "now": 0})
SESS = {"sess-a": "alice"}
TK = {"tok1": {"username": "carol", "expires": 500}}
add("ws-cookie", "ws_auth_decision",
    {"cookie_session": "dave", "protocols": "sess-a", "sessions": SESS,
     "tickets": TK, "now": 100})
add("ws-session", "ws_auth_decision",
    {"cookie_session": None, "protocols": "other, sess-a", "sessions": SESS,
     "tickets": TK, "now": 100})
add("ws-ticket", "ws_auth_decision",
    {"cookie_session": None, "protocols": "mbot-ticket-tok1",
     "sessions": SESS, "tickets": TK, "now": 100})
add("ws-order", "ws_auth_decision",
    {"cookie_session": None, "protocols": "mbot-ticket-tok1, sess-a",
     "sessions": SESS, "tickets": TK, "now": 100})
add("ws-none", "ws_auth_decision",
    {"cookie_session": None, "protocols": "nope", "sessions": SESS,
     "tickets": TK, "now": 100})
add("ws-expired-ticket", "ws_auth_decision",
    {"cookie_session": None, "protocols": "mbot-ticket-tok1",
     "sessions": {}, "tickets": TK, "now": 500})
add("hk-unknown", "host_key_error_message",
    {"kind": "unknown", "host": H, "port": 22, "fp": FP,
     "key_type": "ssh-ed25519"})
add("hk-changed", "host_key_error_message",
    {"kind": "changed", "host": H, "port": 16789, "fp": FP,
     "key_type": "ssh-rsa"})
add("fp-empty", "host_key_fingerprints", {"raw_bytes": [], "md5_bytes": []})
add("fp-abc", "host_key_fingerprints",
    {"raw_bytes": [97, 98, 99], "md5_bytes": [0, 15, 255, 16]})
add("fp-none", "host_key_fingerprints", {"raw_bytes": None, "md5_bytes": None})
PEND = {"a:22": {"host": "a", "port": 22, "expires": 200},
        "b:22": {"host": "b", "port": 22, "expires": 100},
        "c:22": {"host": "c", "port": 22, "expires": True},
        "d:22": "junk"}
add("pending-filter", "pending_filter", {"data": PEND, "now": 100})
add("pending-filter-none", "pending_filter", {"data": None, "now": 100})
add("pending-record", "pending_record",
    {"host": H, "port": 22, "key_b64": "AAAAfake", "key_type": "ssh-ed25519",
     "fp": FP, "md5": "aa:bb", "now": 1000})
REC = {f"{H}:22": {"host": H, "port": 22, "key_type": "ssh-ed25519",
                   "fingerprint": FP, "md5_fingerprint": "aa:bb",
                   "expires": 1600}}
add("pending-take-ok", "pending_take",
    {"records": REC, "host": H, "port": 22, "fp": FP, "rebuild_ok": True})
add("pending-take-rebuild-fail", "pending_take",
    {"records": REC, "host": H, "port": 22, "fp": FP, "rebuild_ok": False})
add("pending-take-fp-mismatch", "pending_take",
    {"records": REC, "host": H, "port": 22, "fp": "SHA256:other",
     "rebuild_ok": True})
add("pending-take-missing", "pending_take",
    {"records": REC, "host": "198.51.100.9", "port": 22, "fp": FP,
     "rebuild_ok": True})
add("pending-list", "pending_list", {"records": REC, "now": 1000})
add("pending-list-empty", "pending_list", {"records": {}, "now": 0})
for i, fp in enumerate([None, "", "SHA256:AbC:dEf ", "abc def",
                        "sha256:SHA256:AbC", "AA:BB:CC"]):
    add(f"norm-fp-{i}", "normalize_fingerprint", {"fp": fp})
for i, (a, b) in enumerate([("SHA256:AbC", "abc"), ("SHA256:AbC", "abd"),
                            ("", ""), (None, "abc"), ("aa:bb", "AABB")]):
    add(f"fp-match-{i}", "fingerprints_match", {"a": a, "b": b})
add("expected-ok", "expected_host_record",
    {"host": H, "port": "16789", "fp": FP, "source": None,
     "instance": "inst-fake", "now": 123})
add("expected-no-host", "expected_host_record",
    {"host": "", "port": 22, "fp": FP, "source": "manual",
     "instance": None, "now": 0})
add("expected-no-fp", "expected_host_record",
    {"host": H, "port": 22, "fp": None, "source": "manual",
     "instance": None, "now": 0})
add("classify", "classify_mismatch", {"reinstalled": True})
add("classify-false", "classify_mismatch", {"reinstalled": False})
add("known-22", "known_hosts_name", {"host": H, "port": 22})
add("known-alt", "known_hosts_name", {"host": H, "port": 16789})
LINES = [f"{H} ssh-ed25519 AAAAold\n", "other.example ssh-rsa AAAAx\n", "\n"]
add("known-write-new", "known_hosts_write",
    {"lines": LINES, "name": "new.example", "key_type": "ssh-ed25519",
     "key_b64": "AAAAnew", "replace": False})
add("known-write-hit-noreplace", "known_hosts_write",
    {"lines": LINES, "name": H, "key_type": "ssh-ed25519",
     "key_b64": "AAAAnew", "replace": False})
add("known-write-replace", "known_hosts_write",
    {"lines": LINES, "name": H, "key_type": "ssh-ed25519",
     "key_b64": "AAAAnew", "replace": True})
for i, args in enumerate([(None, True, FP, FP), ({"x": 1}, False, FP, FP),
                          ({"x": 1}, True, FP, FP),
                          ({"x": 1}, True, FP, "SHA256:other"),
                          ({"x": 1}, True, None, FP)]):
    add(f"confirm-{i}", "confirm_host_decision",
        {"taken": args[0], "written": args[1], "expected_fp": args[2],
         "record_fp": args[3]})
STORED = [{"name": H, "b64": "AAAAold"}]
add("gateway-pass", "gateway_host_decision",
    {"stored": STORED, "actual_name": H, "actual_b64": "AAAAold",
     "first_fp": FP})
add("gateway-changed", "gateway_host_decision",
    {"stored": STORED, "actual_name": H, "actual_b64": "AAAAnew",
     "first_fp": FP})
add("gateway-unknown", "gateway_host_decision",
    {"stored": [], "actual_name": H, "actual_b64": "AAAAnew",
     "first_fp": FP})
for i, args in enumerate([(FP, FP, False), (FP, "SHA256:x", False),
                          (None, FP, True), (None, FP, False)]):
    add(f"missing-{i}", "missing_host_decision",
        {"expected_fp": args[0], "fp": args[1], "auto_trust": args[2]})
add("hosts-dict", "hosts_parse",
    {"data": {"hosts": [{"id": 1}, {"id": 2}]}, "exists": True})
add("hosts-list", "hosts_parse", {"data": [{"id": 1}], "exists": True})
add("hosts-missing-file", "hosts_parse", {"data": [{"id": 1}], "exists": False})
add("hosts-junk", "hosts_parse", {"data": {"x": 1}, "exists": True})
HOSTS = [{"id": 1, "name": "a"}, {"name": "b"}, {"id": "3", "name": "c"}]
add("get-host-num", "get_host", {"hosts": HOSTS, "id": 1})
add("get-host-str", "get_host", {"hosts": HOSTS, "id": "3"})
add("get-host-none-id", "get_host", {"hosts": HOSTS, "id": None})
add("get-host-missing", "get_host", {"hosts": HOSTS, "id": 99})
add("constants", "ssh_constants", {})

pathlib.Path(__file__).with_name("fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(CASES))
