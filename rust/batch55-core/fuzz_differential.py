#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch55_pure_spec import OPS

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch55-core"
random.seed(55)
B = [True, False]
HOSTS = [[], [{"id": "aaa111", "name": "web", "host": "192.0.2.10",
               "auth_type": "password"}],
         [{"id": "bbb222", "name": "db", "host": "db.example.com",
           "auth_type": "key", "key_path": "/k"},
          {"id": "aaa111", "name": "web", "host": "h"}], None]
DATA = [{}, {"name": "web", "host": "192.0.2.10"},
        {"name": "", "host": "h"}, {"name": "w", "host": "h", "port": 0},
        {"name": "w", "host": "h", "port": "22"},
        {"name": "w", "host": "h", "auth_type": "key"},
        {"name": "w", "host": "h", "auth_type": "key", "key_path": "/k"},
        {"name": "w", "host": "h", "auth_type": "password",
         "key_path": "/k", "password": "fake"},
        {"name": "w", "host": "h", "auth_type": "token"}, None]


def gen(op):
    r = random.choice
    if op == "notify_chat_id":
        return {"bark_chat_id": r([None, 0, 111, ""]),
                "allowed_ids": r([[], [222], None])}
    if op == "check_summary":
        return {"token_present": r(B), "chat_id": r([None, 0, 9]),
                "results": [{"status": r(["healthy", "recovered",
                                           "exhausted", "unknown",
                                           "error", "skipped", None]),
                             "name": r(["a", "", None]),
                             "instance_id": r(["i1", None]),
                             "detail": r(["ok", "", None]),
                             "changes": r([0, 2, None]),
                             "ip": r(["192.0.2.5", None])}
                            for _ in range(r([0, 1, 3]))]}
    if op == "gfw_status":
        return {"cfg": r([None, {}, {"enabled": {"i": True}},
                          {"enabled": {}, "last_check": {"at": 1}}]),
                "configured": r(B), "key_masked": r(["", "abcd***", None]),
                "interval": r([None, 15, 30])}
    if op == "gfw_key_route":
        return {"key": r(["", "abc", "12345678", "fake key123",
                          " fakekey123 ", None]),
                "masked": r(["", "fake***"])}
    if op == "gfw_instances":
        return {"profile": r([None, "DEFAULT", "P2"]),
                "region": r([None, "ap-example-1"]),
                "cli_region": r([None, "ap-example-1"]),
                "instances": [{"id": "i%d" % k, "display-name": "n",
                               "shape": "s",
                               "public-ip": r(["192.0.2.1", "", None]),
                               "lifecycle-state": r(["RUNNING", "STOPPED"])}
                              for k in range(r([0, 2, 4]))],
                "error_kind": r([None, "ValueError", "OCIError"]),
                "error_text": r([None, "boom"])}
    if op == "gfw_toggle":
        return {"body": {"instance_id": r(["i1", "", None, " "]),
                         "profile": r(["P2", "", None]),
                         "region": r(["r", None]), "name": r(["a", None]),
                         "ip": r(["192.0.2.1", None]), "enabled": r(B)},
                "cfg": r([None, {}, {"enabled": {"i0": True}}])}
    if op == "gfw_check_now":
        return {"configured": r(B),
                "enabled": r([{}, {"i": True}, {"i": False}, True, False,
                              [], [True]])}
    if op == "hosts_file":
        return {"data_dir": r(["/srv/data", "/srv/data/", "", None])}
    if op == "load_hosts":
        return {"data": r([None, [], [{"id": "a"}], {}]),
                "load_error": r([None, "OSError", "ValueError"])}
    if op == "clean_host":
        return {"data": r(DATA)}
    if op == "validate_host":
        return {"data": r(DATA)}
    if op == "get_host_record":
        return {"hosts": r(HOSTS), "host_id": r(["aaa111", "bbb222", "z"])}
    if op == "create_host":
        return {"data": r(DATA),
                "uuid_hex": r(["abcdef0123456789", "abc", None]),
                "hosts": r(HOSTS)}
    if op == "update_host":
        return {"hosts": r(HOSTS), "host_id": r(["aaa111", "bbb222", "z"]),
                "data": r(DATA)}
    if op == "delete_host":
        return {"hosts": r(HOSTS), "host_id": r(["aaa111", "z", None])}
    if op == "mark_used":
        return {"hosts": r(HOSTS), "host_id": r(["aaa111", "z"]),
                "now_iso": "2026-12-25T09:00:00+00:00"}
    if op == "hosts_routes":
        return {"kind": r(["GET", "POST", "PUT", "DELETE", "PATCH"]),
                "hosts": r(HOSTS), "host": r([None, {"id": "a"}]),
                "error": r([None, "bad"]), "host_id": r(["aaa111", "z"]),
                "deleted": r(B)}
    return {}


def main():
    ops = sorted(OPS)
    total = fails = 0
    for _ in range(100):
        for op in ops:
            inp = gen(op)
            expected = OPS[op](json.loads(json.dumps(inp)))
            payload = json.dumps({"schema_version": 1, "op": op,
                                  "input": inp}, ensure_ascii=False)
            p = subprocess.run([str(BIN)], input=payload,
                               capture_output=True, text=True, timeout=30)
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


if __name__ == "__main__":
    main()
