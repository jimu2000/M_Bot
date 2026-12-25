#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch71_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch71-core"
random.seed(71)
PEM = "-----BEGIN RSA PRIVATE KEY-----\nfake\n-----END RSA PRIVATE KEY-----"
PROFILES = [{"name": "P1", "region": "ap-singapore-1"},
            {"name": "P2", "region": "us-ashburn-1"}]
STORE = [{"id": "t1", "expires": 700, "profiles": [], "cf": None},
         {"id": "t2", "expires": 50, "profiles": [], "cf": {"present": True}}]
PENDING = {"profiles": [{"profile": "P3", "key_file": "/home/u/c.pem",
                         "under_home": True},
                        {"profile": "P4", "key_file": "/home/u/d.pem",
                         "under_home": False}],
           "cf": {"present": True}}


def gen(op):
    r = random.choice
    return {
        "store": r([STORE, [], None]),
        "token": r(["tk", "", None]),
        "id": r(["t1", "t2", "nope", "", None]),
        "now": r([0, 100, 699, 700, 5.5, None]),
        "expire": r([600, 60, 0, None]),
        "profiles": r([PROFILES, ["P1", "P2"], [], None,
                       [{"profile": "P3", "key_file": "/home/u/c.pem",
                         "under_home": True}]]),
        "cf": r([None, {"present": True},
                 {"token_present": True, "email_present": True}, {}]),
        "text": r([PEM, "", None, "-----BEGIN CERTIFICATE-----x-----END-----"]),
        "decode_error": r([True, False, None]),
        "parse_results": r([{"RSA": "ok"}, {"RSA": "ssh", "Ed25519": "ok"},
                            {"RSA": "os"}, {"import_error": True}, {}, None]),
        "home": r(["/home/u", "/home/u/", "/", "", None, "ap-singapore-1"]),
        "target": r(["/home/u/a.pem", "/etc/a.pem", "/home/u", "", None]),
        "parsed": r([{"P1": {"key_file": "/home/u/a.pem"}, "P2": {}},
                     {"error": "parse boom"}, {}, None]),
        "error": r([None, "boom"]),
        "codes": r([["us-ashburn-1", "ap-singapore-1"], [], None]),
        "labels": r([{"P2": "second"}, {"us-ashburn-1": "Ashburn"}, {}, None]),
        "default": r(["P1", None]),
        "counts": r([{"P1": 3}, {}, None]),
        "regions": r([{"P1": [{"code": "x"}]}, {}, None]),
        "key_files": r([{"P1": "/home/u/a.pem"}, {}, None]),
        "exists": r([{"P1": True, "P3": True}, ["/home/u/a.pem"], True,
                     False, None]),
        "display": r([{"P1": "Main"}, {}, None]),
        "profile": r(["P1", "P2", "PX", None]),
        "info": r([{"role": "admin"}, {}, None]),
        "mbot_present": r([True, False, None]),
        "before": r([["P1", "P2"], [], None]),
        "after": r([["P2", "P3"], ["P1"], [], None]),
        "error_text": r([None, "", "boom"]),
        "under_home": r([True, False, None]),
        "raw_len": r([100, 16384, 16385, 65537, None]),
        "is_key": r([True, False, None]),
        "error_stage": r([None, "write_os", "commit_os", "commit_value"]),
        "doomed": r(["/home/u/a.pem", None, True]),
        "config_removed": r([True, False, None]),
        "env_removed": r([True, False, None]),
        "remaining": r([[{"name": "P2", "key_file": "/home/u/b.pem"}],
                        [{"name": "P2", "key_file": "/home/u/a.pem"}], [],
                        None]),
        "unlink_error": r([None, "busy"]),
        "text_input": r(["[P3]\nuser=x", "  ", "", None]),
        "file_present": r([True, False, None]),
        "filename": r(["config", "", None]),
        "file_text": r(["[P3]\nuser=y", "", None]),
        "new": r([[{"profile": "P3", "region": "ap-singapore-1",
                    "key_file": "/home/u/c.pem", "renamed_from": "P3-old"}],
                  [], None]),
        "skipped": r([["P1"], [], None]),
        "prep_error": r([None, "prep boom"]),
        "masked": r(["a***@example.com", None]),
        "pending_id": r(["pend1", None]),
        "pending": r([PENDING, None, {"profiles": [], "cf": None}]),
        "uploads": r([{"P3": {"len": 100, "is_key": True}},
                      {"P3": {"len": 20000, "is_key": True}},
                      {"P4": {"len": 10, "is_key": False}}, {}, None]),
        "results": r([{"added": ["P3", "P4"], "committed": ["P3", "P4"]},
                      {"added": ["P3"]}, {}, None]),
        "cf_status": r(["ok", "failed", None]),
        "compartments": r([{"P3": "c1", "P4": "c2"}, ["P4", "P3"],
                           "error", None]),
    }


fails = 0
total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False)
        p = subprocess.run([str(BIN)], input=payload, capture_output=True,
                           text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, p.returncode, p.stdout.strip()[:400],
                  "expected", json.dumps(expected, ensure_ascii=False)[:400],
                  "input", payload[:400])
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
