#!/usr/bin/env python3
"""Generate fixtures.json from the Python spec (expected values)."""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch42_pure_spec import dispatch, csrf_token

CASES = []


def add(name, op, inp):
    CASES.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})


# ip_blocked
for i, (ip, allow) in enumerate([
        ("10.0.0.5", False), ("172.16.0.1", False), ("172.31.255.254", False),
        ("172.32.0.1", False), ("192.168.1.1", False), ("169.254.1.1", False),
        ("127.0.0.1", False), ("127.5.0.1", True), ("0.0.0.0", False),
        ("0.1.2.3", False), ("100.64.0.1", False), ("100.127.255.1", False),
        ("100.128.0.1", False), ("203.0.113.7", False), ("198.51.100.9", False),
        ("::1", False), ("::1", True), ("fe80::1", False), ("febf::1", False),
        ("fec0::1", False), ("fc00::1", False), ("fdff::1", False),
        ("fe00::1", False), ("2001:db8::1", False),
        ("::ffff:127.0.0.1", True), ("::ffff:127.0.0.1", False),
        ("::ffff:10.1.2.3", False), ("::ffff:cb00:7107", False),
        ("not-an-ip", False), ("999.1.1.1", False), ("", False),
        (None, False), ("127.000.0.1", False), ("fe80::1%eth0", False)]):
    add(f"ip-{i}", "ip_blocked", {"ip": ip, "allow_loopback": allow})

# blocked_url / blocked_host / resolve_validated
URLS = [
    ("http://10.0.0.1/admin", False, True, None),
    ("https://example.com/path", False, True, ["203.0.113.7"]),
    ("https://example.com/path", False, True, None),
    ("https://example.com/path", False, False, None),
    ("https://example.com/path", False, True, ["203.0.113.7", "192.168.0.9"]),
    ("http://127.0.0.1:8080/", True, True, None),
    ("http://127.0.0.1:8080/", False, True, None),
    ("http://[::1]/", True, True, None),
    ("http://[::ffff:127.0.0.1]/", True, True, None),
    ("http://user:pass@EXAMPLE.com./x", False, True, ["198.51.100.9"]),
    ("", False, True, None),
    (None, False, True, None),
    ("example.com/no-scheme", False, True, ["203.0.113.7"]),
    ("//example.com/x", False, True, ["203.0.113.7"]),
    ("http://example.com:abc/", False, True, None),
    ("http://example.com:99999/", False, True, None),
    ("http://[::1/", False, True, None),
    ("ftp://192.168.1.1/x", False, True, None),
    ("  https://example.com/x  ", False, True, []),
]
for i, (url, allow, fc, resolved) in enumerate(URLS):
    add(f"url-{i}", "blocked_url",
        {"url": url, "allow_loopback": allow, "fail_closed": fc,
         "resolved": resolved})

HOSTS = [
    ("example.com", False, True, ["203.0.113.7"]),
    ("EXAMPLE.com", False, True, None),
    ("example.com", False, False, None),
    ("10.1.2.3", False, True, None),
    ("", False, True, None),
    ("   ", False, True, None),
    (None, False, True, None),
    ("example.com", False, True, ["10.0.0.8"]),
    ("127.0.0.1", True, True, []),
]
for i, (host, allow, fc, resolved) in enumerate(HOSTS):
    add(f"host-{i}", "blocked_host",
        {"host": host, "allow_loopback": allow, "fail_closed": fc,
         "resolved": resolved})

RESOLVES = [
    ("example.com", False, ["203.0.113.7", "203.0.113.7", "198.51.100.9"]),
    ("example.com", False, None),
    ("example.com", False, []),
    ("example.com", False, ["172.16.5.5"]),
    ("192.168.0.1", False, ["203.0.113.7"]),
    ("", False, ["203.0.113.7"]),
    ("example.com", True, ["127.0.0.1", "203.0.113.7"]),
]
for i, (host, allow, resolved) in enumerate(RESOLVES):
    add(f"resolve-{i}", "resolve_validated",
        {"host": host, "allow_loopback": allow, "resolved": resolved})

# sanitize
TEXTS = [
    "fail ocid1.instance.oc1.ap-singapore-1.aaaa1111bbbb end",
    "OCID1.INSTANCE.OC1.X uppercase not matched",
    "open /root/app/config.py failed",
    "path=/etc/mbot/state.json, next",
    "a/b relative stays",
    "/single stays",
    "mail admin+tag@example.com please",
    "two a@example.com b@test.example.org",
    "trailing dot a@example.com. end",
    "mixed ocid1.volume.oc1..fake123 /var/log/x.log u@example.net",
    "",
    None,
    "no secrets here",
    "url https://example.com/a/b in text",
    "win C:\\Users\\fake\\file.txt stays",
]
for i, text in enumerate(TEXTS):
    add(f"sanitize-{i}", "sanitize_error_text", {"text": text})

# client_ip
CLIENTS = [
    ("127.0.0.1", "203.0.113.1, 198.51.100.2", None),
    ("::1", "203.0.113.1", None),
    ("203.0.113.9", "198.51.100.2", None),
    ("127.0.0.1", "", None),
    ("127.0.0.1", None, None),
    ("127.0.0.1", "  , ,", None),
    (None, "203.0.113.1", None),
    ("", "203.0.113.1", None),
    ("198.51.100.1", "203.0.113.1, 203.0.113.2", ["198.51.100.1"]),
    ("198.51.100.1", "203.0.113.1", []),
]
for i, (direct, forwarded, trusted) in enumerate(CLIENTS):
    add(f"client-{i}", "client_ip",
        {"direct": direct, "forwarded": forwarded, "trusted": trusted})

# csrf (fake secret)
add("csrf-0", "csrf_token", {"session": "sess-fake-1", "secret": "fake-secret"})
add("csrf-1", "csrf_token", {"session": "", "secret": "fake-secret"})
add("csrf-2", "csrf_token", {"session": None, "secret": "fake-secret"})
add("csrf-3", "csrf_token", {"session": "sess-fake-1", "secret": None})
good = csrf_token("sess-fake-1", "fake-secret")
add("verify-0", "verify_csrf",
    {"session": "sess-fake-1", "token": good, "secret": "fake-secret"})
add("verify-1", "verify_csrf",
    {"session": "sess-fake-1", "token": "00" * 32, "secret": "fake-secret"})
add("verify-2", "verify_csrf",
    {"session": "", "token": good, "secret": "fake-secret"})
add("verify-3", "verify_csrf",
    {"session": "sess-fake-1", "token": "", "secret": "fake-secret"})
add("verify-4", "verify_csrf",
    {"session": "sess-fake-1", "token": good.upper(), "secret": "fake-secret"})

# content_disposition / audit
for i, name in enumerate([
        "report.pdf", "report 2026.pdf", "a'b.txt", 'a"b.txt', "a\\b.txt",
        "报告.pdf", "", None, "emoji-🚀.zip", "semi;colon.txt",
        "percent%.txt", "tilde~dash-dot_file.txt"]):
    add(f"disposition-{i}", "content_disposition", {"filename": name})

for i, (action, user, detail) in enumerate([
        ("login", "admin", "ok"), ("login", None, None),
        ("delete", "admin", ""), ("export", "", "file=report.pdf")]):
    add(f"audit-{i}", "audit_line",
        {"action": action, "username": user, "detail": detail})

out = pathlib.Path(__file__).parent / "fixtures.json"
out.write_text(json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(CASES)} fixtures -> {out}")
