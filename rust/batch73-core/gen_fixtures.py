#!/usr/bin/env python3
import json, pathlib
from batch73_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

for d in ["a.example.com", "example.com", "a", "a-b.c-d.example.com",
          "-bad.com", "bad-.com", "bad.com-", ".bad.com", "bad.com.",
          "bad_domain.com", "", None, 123, "a" * 254, "a" * 253,
          "a..b.com", "xn--nxasmq6b.example"]:
    add("valid_domain", {"domain": d})
for inp in [{"base": "/home/u", "path": "/home/u/x.cer"},
            {"base": "/home/u/", "path": "/home/u"},
            {"base": "/home/u", "path": "/home/u2/x"},
            {"base": "/", "path": "/etc/x"},
            {"base": "/home/u", "path": "/home/u/../etc/x"},
            {"base": "rel/dir", "path": "rel/dir/x"},
            {"base": "", "path": "x"}, {"base": "/a//b", "path": "/a/b/c"},
            {"base": "//srv", "path": "//srv/x"}, {}]:
    add("within_dir", inp)
for inp in [{"isfile": True}, {"isfile": False}, {"enabled": True}, {}]:
    add("acme_enabled", inp)

HOME = "/home/u/.acme.sh"
for inp in [
        {"domain": "a.example.com", "home": HOME,
         "files": [HOME + "/a.example.com/a.example.com.cer"]},
        {"domain": "a.example.com", "home": HOME,
         "files": [HOME + "/a.example.com_ecc/a.example.com.cer"]},
        {"domain": "a.example.com", "home": HOME, "files": []},
        {"domain": "bad_domain", "home": HOME, "files": []},
        {"domain": None, "home": HOME,
         "matches": [HOME + "/b.example.com_ecc/b.example.com.cer",
                     HOME + "/ca.cer",
                     HOME + "/a.example.com/a.example.com.cer"]},
        {"domain": "", "home": HOME, "matches": [HOME + "/ca.cer"]},
        {"domain": None, "home": HOME, "matches": []}]:
    add("find_acme_cert", inp)
LIVE = "/etc/letsencrypt/live"
for inp in [
        {"domain": "a.example.com", "live": LIVE,
         "files": [LIVE + "/a.example.com/fullchain.pem"]},
        {"domain": "a.example.com", "live": LIVE, "files": []},
        {"domain": "../etc", "live": LIVE, "files": []},
        {"domain": None, "live": LIVE,
         "matches": [LIVE + "/b.example.com/fullchain.pem",
                     LIVE + "/a.example.com/fullchain.pem"]},
        {"domain": None, "live": LIVE, "matches": []}]:
    add("find_certbot_cert", inp)
for inp in [
        {"domain": "a.example.com", "dirs": ["/etc/lego/certificates"],
         "files": ["/etc/lego/certificates/a.example.com.crt"]},
        {"domain": "a.example.com",
         "dirs": ["/etc/lego/certificates", "/root/.lego/certificates"],
         "files": ["/root/.lego/certificates/a.example.com.crt"]},
        {"domain": "bad_domain", "dirs": ["/etc/lego/certificates"],
         "files": []},
        {"domain": "a.example.com", "dirs": ["/etc/lego/certificates"],
         "files": []},
        {"domain": None, "dirs": ["/etc/lego/certificates",
                                  "/root/.lego/certificates"],
         "matches_by_dir": {"/root/.lego/certificates":
                            ["/root/.lego/certificates/b.example.com.crt"]}},
        {"domain": None, "dirs": ["/etc/lego/certificates"],
         "matches_by_dir": {"/etc/lego/certificates":
                            ["/etc/lego/certificates/b.example.com.crt",
                             "/etc/lego/certificates/a.example.com.crt"]}},
        {"domain": None, "matches_by_dir": {}}]:
    add("find_lego_cert", inp)

CONF = {"/etc/nginx/conf.d/a.conf":
        "server {\n ssl_certificate /etc/ssl/a.crt;\n"
        " ssl_certificate_key /etc/ssl/a.key;\n}\n",
        "/etc/nginx/conf.d/b.conf":
        "ssl_certificate    /etc/ssl/b.crt ;\n"
        "ssl_certificate /etc/ssl/a.crt;\n# ssl_certificate /etc/ssl/c.crt;\n",
        "/etc/nginx/sites-enabled/x": None}
for inp in [
        {"patterns": ["/etc/nginx/conf.d/*.conf"],
         "confs": {"/etc/nginx/conf.d/*.conf":
                   ["/etc/nginx/conf.d/b.conf", "/etc/nginx/conf.d/a.conf"]},
         "contents": CONF, "exists": ["/etc/ssl/a.crt", "/etc/ssl/b.crt"]},
        {"patterns": ["/etc/nginx/conf.d/*.conf",
                      "/etc/nginx/sites-enabled/*"],
         "confs": {"/etc/nginx/conf.d/*.conf": ["/etc/nginx/conf.d/a.conf"],
                   "/etc/nginx/sites-enabled/*":
                   ["/etc/nginx/sites-enabled/x"]},
         "contents": CONF, "exists": ["/etc/ssl/b.crt"]},
        {"confs": ["/etc/nginx/conf.d/b.conf"], "contents": CONF},
        {"patterns": [], "confs": {}, "contents": {}}]:
    add("nginx_cert_paths", inp)

for inp in [
        {"crypto_available": True, "attrs": [{"value": "a.example.com"}]},
        {"crypto_available": True, "attrs": ["a.example.com"]},
        {"crypto_available": True, "attrs": [],
         "stdout": "CN=b.example.com,O=Org"},
        {"crypto_available": True, "error_stage": "crypto",
         "attrs": [{"value": "a.example.com"}],
         "stdout": "O=Org,CN=b.example.com"},
        {"crypto_available": False, "stdout": "CN=a.example.com"},
        {"crypto_available": False, "stdout": "subject=CN=a.example.com"},
        {"crypto_available": False, "returncode": 1,
         "stdout": "CN=a.example.com"},
        {"crypto_available": False, "error_stage": "os"},
        {"crypto_available": False, "error_stage": "subprocess"},
        {"crypto_available": False, "stdout": "O=Org"}]:
    add("cert_common_name", inp)
for inp in [
        {"path": "/etc/letsencrypt/live/a.example.com/fullchain.pem"},
        {"path": "/etc/lego/certificates/a.example.com.crt"},
        {"path": "/etc/ssl/server.pem", "cn": "c.example.com"},
        {"path": "/etc/letsencrypt/live", "cn": "c.example.com"},
        {"path": "", "cn": None}]:
    add("domain_from_cert_path", inp)
for inp in [
        {"domain": "b.example.com", "paths": ["/x/a.crt", "/x/b.crt"],
         "found_domains": {"/x/a.crt": "a.example.com",
                           "/x/b.crt": "b.example.com"}},
        {"domain": None, "paths": ["/x/a.crt"],
         "found_domains": [None]},
        {"domain": "z.example.com", "paths": ["/x/a.crt"],
         "found_domains": ["a.example.com"]},
        {"paths": [], "found_domains": {}}]:
    add("find_nginx_cert", inp)
for inp in [
        {"results": {"acme": {"domain": "a.example.com", "path": "/a.cer"},
                     "nginx": {"domain": "n.example.com", "path": "/n.crt"}}},
        {"results": {"acme": None,
                     "certbot": ["b.example.com", "/b.pem"],
                     "lego": {"domain": "l.example.com", "path": "/l.crt"}}},
        {"results": {"lego": {"domain": "l.example.com", "path": "/l.crt"}}},
        {"results": {"nginx": {"domain": "n.example.com", "path": "/n.crt"}}},
        {"results": {}}]:
    add("find_any_cert", inp)
for inp in [{"issuer": "Test CA", "before": "2026-01-01T00:00:00Z",
             "after": "2026-04-01T00:00:00Z"},
            {"issuer": None}, {}]:
    add("parse_crypto_cert", inp)
SSL_OUT = ("issuer=C=US, O=Test CA, CN=Test CA\n"
           "subject=CN=a.example.com\n"
           "notBefore=Jan  1 00:00:00 2026 GMT\n"
           "notAfter=Apr  1 00:00:00 2026 GMT\n")
for inp in [{"returncode": 0, "stdout": SSL_OUT},
            {"returncode": 1, "stdout": SSL_OUT},
            {"stdout": "issuer=CA\nnotBefore=bad\n"
                       "notAfter=Apr  1 00:00:00 2026 GMT\n"},
            {"stdout": "notBefore=Jan  1 00:00:00 2026 GMT\n"
                       "notAfter=Apr  1 00:00:00 2026 GMT\n"},
            {"stdout": SSL_OUT,
             "parsed_dates": {"not_before": "2025-01-01T00:00:00Z",
                              "not_after": "2025-04-01T00:00:00Z"}},
            {"stdout": ""}]:
    add("parse_openssl_cert", inp)
PARSED = {"issuer": "Test CA", "not_before": "2026-01-01T00:00:00Z",
          "not_after": "2026-04-01T00:00:00Z"}
for inp in [{"crypto_available": True, "crypto_result": PARSED,
             "openssl_result": None},
            {"crypto_available": True, "error_stage": "crypto",
             "crypto_result": PARSED, "openssl_result": PARSED},
            {"crypto_available": False, "openssl_result": PARSED},
            {"crypto_available": False, "error_stage": "os",
             "openssl_result": PARSED},
            {"crypto_available": False, "error_stage": "subprocess"}]:
    add("parse_cert", inp)
for inp in [{"dt": 1767225600}, {"dt": 0}, {"dt": -1},
            {"dt": {"year": 2026, "month": 12, "day": 25, "hour": 18,
                    "minute": 30, "second": 5}},
            {"dt": "2026-12-25 18:30:05"}, {"dt": "2026-12-25T18:30:05Z"},
            {"epoch": 1767225600}, {"dt": None}, {"dt": True}]:
    add("cert_iso", inp)

FOUND = {"domain": "a.example.com", "path": "/x/a.example.com.cer",
         "source": "acme.sh"}
NOW = 1767225600  # 2026-01-01T00:00:00Z
for inp in [
        {"domain": "a.example.com", "acme_enabled": True, "found": FOUND,
         "parsed": PARSED, "now_epoch": NOW},
        {"domain": None, "default_domain": "a.example.com",
         "acme_enabled": False, "found": FOUND, "parsed": PARSED,
         "now_epoch": NOW + 89 * 86400},
        {"domain": "a.example.com", "found": FOUND, "parsed": PARSED,
         "now_epoch": NOW + 91 * 86400},
        {"domain": "a.example.com", "found": {"domain": None, "path": None,
                                             "source": None},
         "parsed": None, "now_epoch": NOW},
        {"domain": None, "found": FOUND, "parsed": None, "now_epoch": NOW},
        {"found": FOUND, "parsed": PARSED, "now_epoch": NOW,
         "after_epoch": NOW + 167 * 3600},
        {"found": FOUND, "parsed": PARSED, "now_epoch": NOW,
         "after_epoch": NOW + 168 * 3600},
        {"found": FOUND, "parsed": PARSED, "now_epoch": NOW,
         "after_epoch": NOW - 1},
        {"found": FOUND, "parsed": {"issuer": "CA"}, "now_epoch": NOW}]:
    add("cert_status", inp)

TASK = {"id": "t1", "domain": "a.example.com", "status": "running",
        "output": "", "error": None, "started_at": 100, "finished_at": None}
for inp in [{"tasks": [], "domain": "a.example.com", "task_id": "t1",
             "now": 100},
            {"tasks": [TASK], "domain": "b.example.com", "now": 200},
            {"tasks": [TASK], "domain": "a.example.com", "task_id": "t1",
             "now": 300}]:
    add("renew_registry_create", inp)
for inp in [{"tasks": [TASK], "id": "t1"}, {"tasks": [TASK], "id": "zz"},
            {"tasks": [], "id": "t1"}]:
    add("renew_registry_get", inp)
for inp in [{"tasks": [TASK]}, {"tasks": []}, {}]:
    add("renew_registry_reset", inp)
for inp in [
        {"task": TASK, "acme_sh": "/home/u/.acme.sh/acme.sh",
         "returncode": 0, "stdout": "ok\n", "stderr": "", "now": 400},
        {"task": TASK, "returncode": 2, "stdout": "out", "stderr": "err",
         "now": 400},
        {"task": {**TASK, "output": "prev"}, "error_stage": "timeout",
         "now": 400},
        {"task": TASK, "error_stage": "os", "error_text": "not found",
         "now": 400},
        {"task": TASK, "returncode": 0, "stdout": "x" * 10005, "now": 400}]:
    add("run_renew", inp)
for inp in [{"domain": "a.example.com", "payload": {"status": "valid"}},
            {"domain": "bad_domain", "payload": {}},
            {"domain": "a" * 260 + ".com", "payload": {"status": "valid"}},
            {"domain": None, "payload": {"status": "none"}}]:
    add("cert_status_route", inp)
for inp in [
        {"body": {"confirm": True, "domain": "a.example.com"},
         "found_domain": "a.example.com", "acme_enabled": True,
         "task": {"id": "t9"}},
        {"body": {"confirm": False}, "found_domain": "a.example.com",
         "acme_enabled": True},
        {"body": {"confirm": True, "domain": "bad_domain"},
         "found_domain": "a.example.com", "acme_enabled": True},
        {"body": {"confirm": True}, "default_domain": "a.example.com",
         "found_domain": None, "acme_enabled": True},
        {"body": {"confirm": True}, "found_domain": "bad_domain",
         "acme_enabled": True},
        {"body": {"confirm": True}, "found_domain": "a.example.com",
         "acme_enabled": False},
        {"body": {"confirm": True}, "found_domain": "a.example.com",
         "acme_enabled": True}]:
    add("cert_renew_route", inp)
for inp in [{"id": "t1", "task": TASK}, {"id": "zz", "task": None}]:
    add("cert_renew_status_route", inp)
add("cert_body_defaults", {})
add("cert_constants", {})
for n in range(10):
    add("valid_domain", {"domain": f"host{n}.example.com"})
    add("cert_status", {"found": FOUND, "parsed": PARSED,
                        "now_epoch": NOW + n * 86400 * 10})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
