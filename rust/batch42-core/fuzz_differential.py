#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch42_pure_spec import dispatch, csrf_token
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch42-core"
random.seed(42)
OPS = ["ip_blocked", "blocked_url", "blocked_host", "resolve_validated",
       "sanitize_error_text", "client_ip", "csrf_token", "verify_csrf",
       "content_disposition", "audit_line"]
IPS = ["10.0.0.5", "172.16.3.4", "172.32.0.1", "192.168.0.1", "127.0.0.1",
       "127.9.9.9", "0.0.0.0", "100.64.1.1", "100.128.0.1", "203.0.113.7",
       "198.51.100.9", "::1", "fe80::5", "fd12::1", "2001:db8::9",
       "::ffff:10.0.0.1", "::ffff:127.0.0.1", "::ffff:cb00:7107",
       "junk", "", None, "999.0.0.1", "example.com"]
HOSTS = ["example.com", "EXAMPLE.com", "10.0.0.1", "127.0.0.1", "[::1]",
         "", "  ", None, "sub.example.org", "203.0.113.7"]
URLS = ["https://example.com/x", "http://10.0.0.1/", "http://127.0.0.1:8080/",
        "http://[::1]/", "http://[::ffff:10.0.0.1]/", "//example.com/x",
        "example.com/x", "", None, "http://example.com:bad/",
        "http://user@example.com:443/a?b=c", "ftp://192.168.1.1/"]
TEXTS = ["ocid1.instance.oc1.ap-singapore-1.aaaa1111 failed",
         "at /root/app/x.py line 3", "mail a.b@example.com",
         "path /var/log/mbot/app.log, user x@y.example.org",
         "nothing", "", None, "a/b/c", "/a/b", "x /a/ y",
         "ocid1.volume.oc1..fake123", "UPPER OCID1.X.OC1.Y",
         "two /etc/a.conf /etc/b.conf end"]
NAMES = ["report.pdf", "a b.txt", "报告.pdf", "", None, "a'b\"c\\d.txt",
         "emoji-🚀.zip", "semi;colon%.txt"]
VALS = ["", "x", None, 0, 1, True, False]


def gen(op):
    if op == "ip_blocked":
        return {"ip": random.choice(IPS),
                "allow_loopback": random.choice([True, False])}
    if op in ("blocked_url", "blocked_host", "resolve_validated"):
        resolved = random.choice(
            [None, [], ["203.0.113.7"], ["10.0.0.1"],
             ["203.0.113.7", "203.0.113.7", "198.51.100.9"],
             ["127.0.0.1"], ["::1"]])
        base = {"allow_loopback": random.choice([True, False]),
                "fail_closed": random.choice([True, False]),
                "resolved": resolved}
        if op == "blocked_url":
            return {"url": random.choice(URLS), **base}
        if op == "blocked_host":
            return {"host": random.choice(HOSTS), **base}
        return {"host": random.choice(HOSTS),
                "allow_loopback": base["allow_loopback"],
                "resolved": resolved}
    if op == "sanitize_error_text":
        return {"text": random.choice(TEXTS)}
    if op == "client_ip":
        return {"direct": random.choice(
                    ["127.0.0.1", "::1", "203.0.113.9", "", None]),
                "forwarded": random.choice(
                    ["203.0.113.1", "203.0.113.1, 198.51.100.2", "", None,
                     " , "]),
                "trusted": random.choice(
                    [None, [], ["127.0.0.1"], ["203.0.113.9"]])}
    if op == "csrf_token":
        return {"session": random.choice(["sess-fake", "", None, "s2"]),
                "secret": random.choice(["fake-secret", None, "other-fake"])}
    if op == "verify_csrf":
        session = random.choice(["sess-fake", "", None])
        token = random.choice(
            [csrf_token("sess-fake", "fake-secret"), "00" * 32, "", None])
        return {"session": session, "token": token, "secret": "fake-secret"}
    if op == "content_disposition":
        return {"filename": random.choice(NAMES)}
    return {"action": random.choice(["login", "delete", "export"]),
            "username": random.choice(["admin", "", None]),
            "detail": random.choice(["ok", "", None, "file=x"])}


fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        expected = dispatch(op, inp)
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False)
        p = subprocess.run([str(BIN)], input=payload, capture_output=True,
                           text=True, timeout=30)
        total += 1
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
