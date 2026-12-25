#!/usr/bin/env python3
import json, pathlib
from batch71_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

PEM = "-----BEGIN RSA PRIVATE KEY-----\nfakefake\n-----END RSA PRIVATE KEY-----"
PROFILES = [{"name": "P1", "region": "ap-singapore-1", "label": "main"},
            {"name": "P2", "region": "us-ashburn-1"}]
STORE = [{"id": "t1", "expires": 700, "profiles": [{"profile": "P9"}], "cf": None},
         {"id": "t2", "expires": 50, "profiles": [], "cf": {"present": True}}]

for inp in [{}, {"token": "tk", "now": 100},
            {"token": "tk", "now": 100, "expire": 60,
             "profiles": [{"profile": "P1"}], "cf": {"present": True}},
            {"store": STORE, "token": "t1", "now": 0, "expire": 10},
            {"store": STORE, "token": "t3", "now": 5.5, "expire": 0},
            {"now": "x", "expire": None}]:
    add("pending_create", inp)
for inp in [{"store": STORE, "id": "t1", "now": 699},
            {"store": STORE, "id": "t1", "now": 700},
            {"store": STORE, "id": "t2", "now": 10},
            {"store": STORE, "id": "nope", "now": 0},
            {"store": STORE, "id": "", "now": 0},
            {"store": STORE, "id": None, "now": 0},
            {"store": [], "id": "t1", "now": 0}]:
    add("pending_consume", inp)
add("pending_reset", {"store": STORE})
for inp in [{"text": PEM, "parse_results": {"RSA": "ok"}},
            {"text": PEM, "parse_results": {"RSA": "ssh", "Ed25519": "ok"}},
            {"text": PEM, "parse_results": {"RSA": "ssh", "Ed25519": "ssh",
                                            "ECDSA": "ok"}},
            {"text": PEM, "parse_results": {"RSA": "os", "Ed25519": "ok"}},
            {"text": PEM, "parse_results": {"RSA": "value"}},
            {"text": PEM, "parse_results": {"RSA": "ssh"}},
            {"text": PEM, "parse_results": {"import_error": True, "RSA": "ok"}},
            {"text": PEM, "parse_results": {"RSA": "import_error"}},
            {"text": "-----BEGIN CERTIFICATE-----\nx\n-----END CERTIFICATE-----",
             "parse_results": {"RSA": "ok"}},
            {"text": PEM, "decode_error": True, "parse_results": {"RSA": "ok"}},
            {"text": "", "parse_results": {"RSA": "ok"}},
            {"text": None, "parse_results": None}]:
    add("is_private_key", inp)
for inp in [{"home": "/home/u", "target": "/home/u/.ssh/k.pem"},
            {"home": "/home/u", "target": "/home/u"},
            {"home": "/home/u/", "target": "/home/u2/k.pem"},
            {"home": "/home/u", "target": "/etc/k.pem"},
            {"home": "/home/u", "target": "/home/u/../u/k.pem"},
            {"home": "/", "target": "/k.pem"},
            {"home": "", "target": "/k.pem"},
            {"home": "/home/u", "target": ""},
            {"home": "home/u", "target": "home/u/k.pem"}]:
    add("key_under_home", inp)
for inp in [{"parsed": {"P1": {"key_file": "/home/u/a.pem"}, "P2": {},
                         "P3": "/home/u/c.pem", "P4": 7}},
            {"parsed": {"P1": {"key_file": "/x"}}, "error": "boom"},
            {"parsed": None}, {}]:
    add("configured_key_files", inp)
for inp in [{"home": "ap-singapore-1",
             "codes": ["us-ashburn-1", "ap-singapore-1", "eu-frankfurt-1",
                       "us-ashburn-1", ""],
             "labels": {"us-ashburn-1": "Ashburn"}},
            {"home": None, "codes": ["b", "a"]},
            {"home": "x", "codes": []},
            {"codes": None}]:
    add("ordered_regions", inp)
for inp in [
    {"profiles": PROFILES, "default": "P1", "counts": {"P1": 3},
     "regions": {"P1": [{"code": "ap-singapore-1", "label": "SG",
                          "isHome": True}]},
     "key_files": {"P1": "/home/u/a.pem", "P2": "/home/u/b.pem"},
     "exists": {"P1": True, "P2": False},
     "labels": {"P2": "second"}, "display": {"P1": "Main acct"}},
    {"profiles": [], "default": None},
    {"profiles": [{"name": "PX"}], "default": "PX",
     "exists": ["/home/u/x.pem"], "key_files": {"PX": "/home/u/x.pem"}},
    {"profiles": PROFILES, "default": "P2"},
]:
    add("list_profiles_route", inp)
for inp in [{"profile": "P1", "profiles": PROFILES,
             "info": {"role": "admin", "region": "ap-singapore-1"}},
            {"profile": "PX", "profiles": PROFILES, "info": {"role": "x"}},
            {"profile": "P1", "profiles": ["P1", "P2"]},
            {"profile": None, "profiles": []}]:
    add("profile_role_route", inp)
for inp in [{"mbot_present": False, "before": [], "after": []},
            {"mbot_present": True, "error_text": "cfg bad"},
            {"mbot_present": True, "before": ["P1", "P2"],
             "after": ["P2", "P3"]},
            {"mbot_present": True, "before": ["P1"], "after": ["P1"]},
            {"mbot_present": True, "before": [], "after": ["P2", "P1"]}]:
    add("refresh_profiles_route", inp)
UP = {"profile": "P1", "profiles": ["P1", "P2"],
      "target": "/home/u/a.pem", "under_home": True, "raw_len": 100,
      "is_key": True}
for inp in [UP, {**UP, "profile": "PX"}, {**UP, "target": ""},
            {**UP, "target": None}, {**UP, "under_home": False},
            {**UP, "raw_len": 16384}, {**UP, "raw_len": 16385},
            {**UP, "is_key": False},
            {**UP, "error_stage": "write_os", "error_text": "disk full"}]:
    add("upload_key_route", inp)
DEL = {"profile": "P1", "profiles": ["P1", "P2"],
       "doomed": "/home/u/a.pem", "config_removed": True,
       "env_removed": False, "remaining": [{"name": "P2",
                                            "key_file": "/home/u/b.pem"}],
       "under_home": True, "exists": True}
for inp in [DEL, {**DEL, "profile": "PX"},
            {**DEL, "profiles": ["P1"]},
            {**DEL, "remaining": [{"name": "P2",
                                    "key_file": "/home/u/a.pem"}]},
            {**DEL, "under_home": False}, {**DEL, "exists": False},
            {**DEL, "unlink_error": "busy"}, {**DEL, "doomed": None}]:
    add("delete_profile_route", inp)
NEW = [{"profile": "P3", "region": "ap-singapore-1",
        "key_file": "/home/u/c.pem", "renamed_from": "P3-old"},
       {"profile": "P4", "region": "us-ashburn-1", "label": "four"}]
for inp in [
    {"text_input": "[P3]\nuser=ocid1.user.oc1..aaaaaaa"},
    {"text_input": "  ", "file_present": True, "filename": "config",
     "raw_len": 100, "file_text": "[P3]\nuser=x", "new": NEW,
     "skipped": ["P1"], "exists": {"P3": True},
     "labels": {"P3": "three"}, "pending_id": "pend1"},
    {"text_input": "[P3]", "new": NEW,
     "cf": {"token_present": True, "email_present": True},
     "masked": "a***@example.com", "pending_id": "pend2"},
    {"text_input": "[P3]", "new": [], "cf": {"token_present": True}},
    {"text_input": "[P3]", "new": []},
    {"text_input": "", "file_present": True, "filename": "config",
     "raw_len": 65537, "file_text": "[P3]"},
    {"text_input": "", "file_present": True, "filename": "config",
     "raw_len": 10, "decode_error": True, "file_text": "[P3]"},
    {"text_input": "[bad", "parsed": {"error": "parse boom"}, "new": NEW},
    {"text_input": "[P3]", "prep_error": "prep boom", "new": NEW},
    {"text_input": "[P3]", "new": NEW, "cf": {"email": "x@example.com"},
     "masked": "x***@example.com"},
]:
    add("parse_profiles_route", inp)
PENDING = {"profiles": [{"profile": "P3", "key_file": "/home/u/c.pem",
                         "under_home": True},
                        {"profile": "P4", "key_file": "/home/u/d.pem",
                         "under_home": True}],
           "cf": {"present": True}}
for inp in [
    {"pending": None},
    {"pending": PENDING,
     "uploads": {"P3": {"len": 100, "is_key": True}},
     "results": {"added": ["P3", "P4"], "committed": ["P3", "P4"]},
     "cf_status": "ok", "compartments": {"P4": "c2", "P3": "c1"},
     "exists": {"P4": True}},
    {"pending": PENDING, "uploads": {"P3": {"len": 20000, "is_key": True}}},
    {"pending": PENDING, "uploads": {"P4": {"len": 10, "is_key": False}}},
    {"pending": PENDING, "error_stage": "commit_os",
     "error_text": "read-only"},
    {"pending": {"profiles": [{"profile": "P3", "key_file": "/etc/c.pem",
                               "under_home": False},
                              {"profile": "P4", "key_file": "",
                               "under_home": True},
                              {"profile": "P5", "key_file": "/home/u/e.pem",
                               "under_home": True, "write_error": "io"}],
                 "cf": None},
     "results": {"added": ["P3", "P4", "P5"],
                 "committed": ["P3", "P4", "P5"]},
     "compartments": "error"},
    {"pending": PENDING,
     "results": {"added": ["P3"], "committed": ["P3"],
                 "pem_candidates": [{"profile": "P4",
                                     "key_file": "/home/u/d.pem",
                                     "under_home": True}]},
     "cf_status": "failed"},
    {"pending": {"profiles": [], "cf": None}, "results": {}},
]:
    add("commit_profiles_route", inp)
add("profiles_constants", {})
for n in range(12):
    add("ordered_regions", {"home": f"r{n}", "codes": [f"r{n+2}", f"r{n+1}"]})
    add("key_under_home", {"home": "/home/u", "target": f"/home/u/k{n}.pem"})
    add("pending_create", {"token": f"tok{n}", "now": n * 10, "expire": 30})
    add("is_private_key", {"text": PEM,
                           "parse_results": {"RSA": "ssh" if n % 2 else "ok",
                                             "Ed25519": "ok"}})
(HERE / "fixtures.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
print(len(cases), "fixtures")
