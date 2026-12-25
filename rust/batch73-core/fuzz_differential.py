#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch73_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch73-core"
random.seed(73)
DOMAINS = ["a.example.com", "b.example.com", "bad_domain", "-x.com", None,
           "", "example.com"]
FILES = ["/home/u/.acme.sh/a.example.com/a.example.com.cer",
         "/home/u/.acme.sh/a.example.com_ecc/a.example.com.cer",
         "/etc/letsencrypt/live/a.example.com/fullchain.pem",
         "/etc/lego/certificates/a.example.com.crt",
         "/root/.lego/certificates/a.example.com.crt", "/etc/ssl/a.crt"]
TASK = {"id": "t1", "domain": "a.example.com", "status": "running",
        "output": "prev", "error": None, "started_at": 100,
        "finished_at": None}
PARSED = {"issuer": "Test CA", "not_before": "2026-01-01T00:00:00Z",
          "not_after": "2026-04-01T00:00:00Z"}


def gen(op):
    r = random.choice
    return {
        "domain": r(DOMAINS), "default_domain": r(DOMAINS),
        "found_domain": r(DOMAINS + ["bad_domain"]),
        "base": r(["/home/u", "/", "/etc/ssl", "rel", ""]),
        "path": r(["/home/u/x.cer", "/etc/ssl/a.crt", "/home/u2/x",
                   "/etc/letsencrypt/live/a.example.com/fullchain.pem",
                   "/etc/lego/certificates/a.example.com.crt", ""]),
        "isfile": r([True, False, None]), "enabled": r([True, False]),
        "home": r(["/home/u/.acme.sh", "/home/u/.acme.sh/", ""]),
        "live": r(["/etc/letsencrypt/live", ""]),
        "files": r([FILES, FILES[:2], [], None]),
        "matches": r([["/home/u/.acme.sh/b.example.com_ecc/b.example.com.cer",
                       "/home/u/.acme.sh/ca.cer"],
                      ["/etc/letsencrypt/live/b.example.com/fullchain.pem",
                       "/etc/letsencrypt/live/a.example.com/fullchain.pem"],
                      [], None]),
        "dirs": r([["/etc/lego/certificates", "/root/.lego/certificates"],
                   ["/etc/lego/certificates"], [], None]),
        "matches_by_dir": r([
            {"/etc/lego/certificates":
             ["/etc/lego/certificates/b.example.com.crt"]},
            {"/root/.lego/certificates":
             ["/root/.lego/certificates/a.example.com.crt"]}, {}, None]),
        "patterns": r([["/etc/nginx/conf.d/*.conf"], [], None]),
        "confs": r([{"/etc/nginx/conf.d/*.conf":
                     ["/etc/nginx/conf.d/b.conf", "/etc/nginx/conf.d/a.conf"]},
                    ["/etc/nginx/conf.d/a.conf"], {}, None]),
        "contents": r([
            {"/etc/nginx/conf.d/a.conf":
             " ssl_certificate /etc/ssl/a.crt;\n"
             " ssl_certificate_key /etc/ssl/a.key;\n",
             "/etc/nginx/conf.d/b.conf":
             "ssl_certificate /etc/ssl/b.crt ;\n"
             "ssl_certificate /etc/ssl/a.crt;\n"},
            {"/etc/nginx/conf.d/a.conf": None}, {}, None]),
        "exists": r([["/etc/ssl/a.crt"], ["/etc/ssl/a.crt", "/etc/ssl/b.crt"],
                     [], None]),
        "crypto_available": r([True, False, None]),
        "attrs": r([[{"value": "a.example.com"}], ["b.example.com"], [],
                    None]),
        "error_stage": r([None, "crypto", "os", "subprocess", "timeout"]),
        "error_text": r([None, "", "boom"]),
        "returncode": r([0, 1, 2, None]),
        "stdout": r(["CN=a.example.com,O=Org", "O=Org,CN=b.example.com",
                     "issuer=Test CA\nnotBefore=Jan  1 00:00:00 2026 GMT\n"
                     "notAfter=Apr  1 00:00:00 2026 GMT\n",
                     "ok\n", "", None]),
        "stderr": r(["err", "", None]),
        "cn": r(["c.example.com", None]),
        "paths": r([["/x/a.crt", "/x/b.crt"], [], None]),
        "found_domains": r([{"/x/a.crt": "a.example.com",
                             "/x/b.crt": "b.example.com"},
                            ["a.example.com", "b.example.com"], {}, None]),
        "results": r([{"acme": {"domain": "a.example.com", "path": "/a.cer"}},
                      {"nginx": {"domain": "n.example.com",
                                 "path": "/n.crt"}},
                      {"certbot": ["b.example.com", "/b.pem"]}, {}, None]),
        "issuer": r(["Test CA", None, ""]),
        "before": r(["2026-01-01T00:00:00Z", None]),
        "after": r(["2026-04-01T00:00:00Z", None]),
        "parsed_dates": r([{"not_before": "2025-01-01T00:00:00Z",
                            "not_after": "2025-04-01T00:00:00Z"}, {}, None]),
        "crypto_result": r([PARSED, None]),
        "openssl_result": r([PARSED, None]),
        "dt": r([1767225600, 0, -3600, "2026-12-25 18:30:05",
                 {"year": 2026, "month": 2, "day": 28, "hour": 1},
                 None, True]),
        "found": r([{"domain": "a.example.com", "path": "/x/a.cer",
                     "source": "acme.sh"},
                    {"domain": None, "path": None, "source": None},
                    {}, None]),
        "parsed": r([PARSED, {"issuer": "CA"}, None]),
        "now_epoch": r([1767225600, 1767225600 + 86400 * 95, 0, None]),
        "after_epoch": r([None, 1767225600 + 3600 * 200,
                          1767225600 - 5]),
        "before_iso": r([None, "2026-01-01T00:00:00Z"]),
        "after_iso": r([None, "2026-04-01T00:00:00Z"]),
        "acme_enabled": r([True, False, None]),
        "tasks": r([[TASK], [], None]),
        "task": r([TASK, {"id": "t9"}, None]),
        "task_id": r(["t1", "t2", None]),
        "id": r(["t1", "zz", None]),
        "now": r([100, 400, None]),
        "acme_sh": r(["/home/u/.acme.sh/acme.sh", None, ""]),
        "payload": r([{"status": "valid"}, {}, None]),
        "body": r([{"confirm": True, "domain": "a.example.com"},
                   {"confirm": True}, {"confirm": False}, {}, None]),
    }


fails = total = 0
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
