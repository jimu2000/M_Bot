#!/usr/bin/env python3
"""Generate fixtures.json from the Python spec (expected values)."""
import json, pathlib
from batch38_pure_spec import dispatch

CASES = []
def add(name, op, inp):
    CASES.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

V = "validate_cli_args"
add("cli-basic", V, {"args": ["compute", "instance", "list",
    "--compartment-id", "comp-1", "--all"], "allow_insecure": False})
add("cli-eq", V, {"args": ["--region=ap-fake-1", "--json"],
                  "allow_insecure": False})
add("cli-positional", V, {"args": ["network", "vnic", "get",
    "--vnic-id", "vnic-1"], "allow_insecure": False})
add("cli-empty", V, {"args": [], "allow_insecure": False})
add("cli-nonlist", V, {"args": "--all", "allow_insecure": False})
add("cli-empty-item", V, {"args": ["compute", ""], "allow_insecure": False})
add("cli-nonstring-item", V, {"args": ["compute", 42],
                              "allow_insecure": False})
add("cli-null-item", V, {"args": [None], "allow_insecure": False})
add("cli-unknown", V, {"args": ["--evil-flag", "x"],
                       "allow_insecure": False})
add("cli-unknown-eq", V, {"args": ["--evil=1"], "allow_insecure": False})
add("cli-single-dash", V, {"args": ["-"], "allow_insecure": False})
add("cli-double-dash", V, {"args": ["--"], "allow_insecure": False})
add("cli-no-check-denied", V, {"args": ["--no-check-certificate"],
                               "allow_insecure": False})
add("cli-no-check-allowed", V, {"args": ["--no-check-certificate"],
                                "allow_insecure": True})
add("cli-no-check-allowed-eq-dash", V,
    {"args": ["--no-check-certificate=-x"], "allow_insecure": True})
add("cli-no-check-denied-eq", V, {"args": ["--no-check-certificate=true"],
                                  "allow_insecure": False})
add("cli-bool-eq-dash", V, {"args": ["--json=-x"], "allow_insecure": False})
add("cli-bool-eq-value", V, {"args": ["--json=true"],
                             "allow_insecure": False})
add("cli-value-eq-empty", V, {"args": ["--name="], "allow_insecure": False})
add("cli-value-eq-dash", V, {"args": ["--limit=-1"],
                             "allow_insecure": False})
add("cli-value-eq-dashword", V, {"args": ["--name=-foo"],
                                 "allow_insecure": False})
add("cli-missing-value", V, {"args": ["compute", "--name"],
                             "allow_insecure": False})
add("cli-next-dash", V, {"args": ["--name", "--json"],
                         "allow_insecure": False})
add("cli-next-nonstring", V, {"args": ["--limit", 5],
                              "allow_insecure": False})
add("cli-next-empty-consumed", V, {"args": ["--name", "", "--json"],
                                   "allow_insecure": False})
add("cli-value-then-bool", V, {"args": ["--shape", "VM.Standard.Fake",
    "--no-retry", "--query", "data.id", "--raw-output"],
    "allow_insecure": False})
add("cli-allow-truthy", V, {"args": ["--no-check-certificate"],
                            "allow_insecure": 1})
add("cli-quote-repr", V, {"args": ["--evil'x"], "allow_insecure": False})

S = "sanitize_error"
add("san-ocid", S, {"text": "fail ocid1.instance.oc1.fake.aaaa1111 end"})
add("san-ocid-upper", S, {"text": "OCID1.FAKE.AAAA1111 bad"})
add("san-ip", S, {"text": "from 203.0.113.9 refused"})
add("san-ip-999", S, {"text": "host 999.1.1.1 down"})
add("san-ip-long-tail", S, {"text": "ip 1.2.3.4444 stays"})
add("san-ip-extra-group", S, {"text": "ip 203.0.113.7.5 here"})
add("san-bearer", S, {"text": "Authorization: Bearer faketoken123 end"})
add("san-bearer-upper-ws", S, {"text": "BEARER  tok-1.2_3, next"})
add("san-combined", S, {"text": "ocid1.fake.aaaa at 198.51.100.7 "
                                 "Bearer faketoken123"})
add("san-none", S, {"text": None})
add("san-plain", S, {"text": "plain error text"})
add("san-bearer-no-ws", S, {"text": "Bearerabc stays"})
add("san-ocid-bare", S, {"text": "ocid1. stays"})

M = "classified_message"
for nm in ["OutOfCapacityError", "RateLimitError", "QuotaExceededError",
           "AuthError", "NotFoundError", "OCIError", "SomethingElse"]:
    add(f"msg-{nm}", M, {"name": nm})
add("msg-none", M, {"name": None})

C = "classify_error"
add("cls-capacity", C, {"text": "Out of host capacity."})
add("cls-capacity-name", C, {"text": "OutOfCapacity raised"})
add("cls-rate", C, {"text": "TooManyRequests"})
add("cls-429", C, {"text": "HTTP 429 slow down"})
add("cls-limit", C, {"text": "LimitExceeded: too many"})
add("cls-quota", C, {"text": "QuotaExceededError"})
add("cls-service-limits", C, {"text": "hit service limits today"})
add("cls-notauth-or-notfound", C, {"text": "NotAuthorizedOrNotFound"})
add("cls-notauthenticated", C, {"text": "NotAuthenticated"})
add("cls-notauthorized", C, {"text": "NotAuthorized to do that"})
add("cls-notfound", C, {"text": "NotFound: thing"})
add("cls-404", C, {"text": "got 404 back"})
add("cls-unknown", C, {"text": "mystery failure"})
add("cls-lowercase", C, {"text": "out of host capacity"})
add("cls-precedence", C, {"text": "429 and LimitExceeded"})

P = "validate_proxy"
add("proxy-http", P, {"proxy": "http://203.0.113.1:8080"})
add("proxy-https-noport", P, {"proxy": "https://proxy.example.com"})
add("proxy-socks5-ipv6", P, {"proxy": "socks5://[2001:db8::1]:1080"})
add("proxy-empty", P, {"proxy": ""})
add("proxy-spaces", P, {"proxy": "   "})
add("proxy-nonstring", P, {"proxy": 8080})
add("proxy-ftp", P, {"proxy": "ftp://203.0.113.1"})
add("proxy-upper-scheme", P, {"proxy": "HTTP://203.0.113.1"})
add("proxy-userinfo", P, {"proxy": "http://user@203.0.113.1:8080"})
add("proxy-pass-only", P, {"proxy": "http://:fakepass@203.0.113.1"})
add("proxy-empty-userinfo", P, {"proxy": "http://@203.0.113.1:8080"})
add("proxy-missing-host", P, {"proxy": "http://:8080"})
add("proxy-missing-host-bare", P, {"proxy": "http://"})
add("proxy-port-alpha", P, {"proxy": "http://203.0.113.1:abc"})
add("proxy-port-zero", P, {"proxy": "http://203.0.113.1:0"})
add("proxy-port-big", P, {"proxy": "http://203.0.113.1:65536"})
add("proxy-port-max", P, {"proxy": "http://203.0.113.1:65535"})
add("proxy-port-trailing-colon", P, {"proxy": "http://203.0.113.1:"})
add("proxy-strip-ok", P, {"proxy": "  http://203.0.113.1:3128  "})
add("proxy-path-query", P, {"proxy": "http://203.0.113.1:8080/p?q=1"})

K = "snake_to_kebab"
add("kebab-flat", K, {"value": {"display_name": "x", "size_in_gbs": 47}})
add("kebab-nested", K, {"value": {"a_b": {"c_d": [{"e_f": 1}]}}})
add("kebab-collision", K, {"value": {"a_b": 1, "a-b": 2}})
add("kebab-list", K, {"value": [{"x_y": 1}, "s_s", 5, None]})
add("kebab-scalar", K, {"value": "keep_me"})
add("kebab-empty", K, {"value": {}})

E = "proxy_env_decision"
add("env-ok", E, {"proxy": "http://203.0.113.1:8080",
                  "valid": True, "use_ok": True})
add("env-original-unstripped", E, {"proxy": " http://203.0.113.1:8080 ",
                                   "valid": True, "use_ok": True})
add("env-none", E, {"proxy": None, "valid": True, "use_ok": True})
add("env-empty", E, {"proxy": "", "valid": True, "use_ok": True})
add("env-invalid", E, {"proxy": "http://203.0.113.1",
                       "valid": False, "use_ok": True})
add("env-use-not-ok", E, {"proxy": "http://203.0.113.1",
                          "valid": True, "use_ok": False})

out = pathlib.Path(__file__).parent / "fixtures.json"
out.write_text(json.dumps(CASES, ensure_ascii=False, indent=1),
               encoding="utf-8")
print(f"{len(CASES)} fixtures written")
