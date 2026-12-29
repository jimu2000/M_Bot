#!/usr/bin/env python3
"""Seeded fuzz differential: random inputs vs Python reference."""
import json
import os
import random
import string
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "python"))
from oci_readonly_reference import run_op  # noqa: E402

BINARY = os.environ.get(
    "OCI_READONLY_BINARY",
    os.path.join(ROOT, "target", "release", "oci-readonly"))
ALPHABET = string.ascii_letters + string.digits + "-._~/%:?#\\ &+=中文"


def rand_str(rng, n=16):
    return "".join(rng.choice(ALPHABET) for _ in range(rng.randrange(n + 1)))


def rand_case(rng):
    op = rng.choice(["build_request", "signing_material",
                     "parse_response", "pagination_decision"])
    if op == "build_request":
        inp = {"service": rng.choice(["compute", "identity", "usage",
                                      "bogus", rand_str(rng, 6)]),
               "region": rng.choice(["ap-singapore-1", "us-ashburn-1",
                                     rand_str(rng, 12)]),
               "method": rng.choice(["GET", "HEAD", "POST", "get"]),
               "path": "/" + rand_str(rng, 20),
               "query": {rand_str(rng, 6): rand_str(rng, 10)
                         for _ in range(rng.randrange(3))}}
    elif op == "signing_material":
        inp = {"method": rng.choice(["GET", "HEAD", "PUT"]),
               "request_target": "/" + rand_str(rng, 20),
               "host": rng.choice(["iaas.ap-singapore-1.oraclecloud.com",
                                   rand_str(rng, 15)]),
               "date": rng.choice(["Tue, 29 Dec 2026 10:42:24 GMT",
                                   rand_str(rng, 20)]),
               "tenancy_id": rand_str(rng, 12),
               "user_id": rand_str(rng, 12),
               "fingerprint": rng.choice(
                   ["aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99",
                    rand_str(rng, 20)]),
               "opc_request_id": rand_str(rng, 8)}
    elif op == "parse_response":
        body = rng.choice(['{"code":"NotFound","message":"x"}', "[1,2]",
                           '{"items":[]}', rand_str(rng, 30), "",
                           '{"code":"%s","message":"%s"}'
                           % (rand_str(rng, 10), rand_str(rng, 20))])
        inp = {"status": rng.choice([0, 200, 204, 400, 401, 403, 404,
                                     429, 500, 503, 999, -1]),
               "headers": {"opc-next-page": rand_str(rng, 8)},
               "body": body}
    else:
        inp = {"next_page": rand_str(rng, 8),
               "page": rng.randrange(0, 12),
               "max_pages": rng.randrange(0, 12),
               "seen_tokens": [rand_str(rng, 8)
                               for _ in range(rng.randrange(3))]}
    return {"schema_version": 1, "op": op, "input": inp}


def main():
    rng = random.Random(20261229)
    total = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    failed = 0
    for i in range(total):
        req = rand_case(rng)
        expected = run_op(req)
        proc = subprocess.run([BINARY], input=json.dumps(req).encode(),
                              capture_output=True, timeout=10)
        try:
            got = json.loads(proc.stdout.decode())["result"]
        except Exception:
            got = None
        if got != expected:
            failed += 1
            print(f"FAIL #{i} req={req}\n  expected={expected}\n  got={got}")
            if failed >= 5:
                break
    print(f"fuzz cases={total} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
