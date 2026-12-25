#!/usr/bin/env python3
import json, pathlib
from batch66_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

ZONE = "a" * 32
REC = "0123456789abcdef" * 2
ZONES = [{"id": ZONE, "name": "example.com"}]
RECORD = {"id": REC, "type": "A", "name": "www.example.com",
          "content": "192.0.2.10", "proxied": False, "ttl": 1}

for flags in [{}, {"instance_ok": False}, {"network_ok": False},
              {"cloudflare_ok": False}, {"cf_config_ok": False},
              {"extract_ok": False},
              {"instance_ok": False, "network_ok": False,
               "cloudflare_ok": False, "cf_config_ok": False,
               "extract_ok": False},
              {"cloudflare_ok": None, "cf_config_ok": 0}]:
    add("dns_import_fallbacks", flags)

for v in [ZONE, REC, "A" * 32, "a" * 31, "a" * 33, "g" * 32, "",
          None, 123, " " + ZONE, ZONE + " ", "abcdef0123456789" * 2]:
    add("valid_cf_id", {"value": v})
add("invalid_cf_id", {})
add("invalid_cf_id", {"zone_id": "secret-looking"})

for c, cl in [(True, True), (True, False), (False, True),
              (False, False), (None, None)]:
    add("get_cf_client", {"configured_present": c,
                          "client_present": cl})

for kind in ["config", "auth", "not_found", "rate_limit", "api",
              "other", "", None, 5]:
    add("cf_error_response", {"kind": kind})

INST = [{"ip": "192.0.2.10", "name": "web-1"},
        {"ip": "192.0.2.10", "name": "dup"},
        {"ip": "192.0.2.11", "name": ""},
        {"ip": "", "name": "noip"},
        {"public_ip": "192.0.2.12", "display-name": "web-2"},
        {"public-ip": "192.0.2.13", "name": "web-3"},
        "junk", {"name": "only-name"}]
for inp in [{"available": True, "instances": INST},
            {"available": False, "instances": INST},
            {"available": True, "instances": INST, "error": "boom"},
            {"instances": []}, {"instances": None},
            {"available": True, "instances": "nope"}]:
    add("bound_by_ip", inp)

for inp in [{"resolve_present": False},
            {"resolve_present": True, "source": None},
            {"resolve_present": True, "source": "file",
             "token_present": True, "email": "user@example.com",
             "masked": "u***@example.com"},
            {"resolve_present": True, "source": "env",
             "token_present": False, "email": "user@example.com",
             "masked": "u***@example.com"},
            {"resolve_present": True, "source": "oci_config",
             "token_present": False},
            {"resolve_present": True, "source": "",
             "token_present": True, "email": "",
             "masked": "u***@example.com"},
            {"source": "file", "token_present": True, "email": None,
             "masked": None}]:
    add("get_credentials_route", inp)

SAVE_OK = {"validate_present": True, "ok": True, "zones": ZONES}
for inp in [
        {**SAVE_OK, "body": {"mode": "token", "token_present": True}},
        {**SAVE_OK, "body": {"mode": "token", "token_present": False}},
        {**SAVE_OK, "body": {"mode": "token", "token_present": True},
         "token_has_space": True},
        {**SAVE_OK, "body": {"mode": "token", "token_present": True,
                             "token_has_space": True}},
        {**SAVE_OK, "body": {"mode": "key", "key_present": True,
                             "email": " user@example.com "},
         "email_valid": True},
        {**SAVE_OK, "body": {"mode": "key", "key_present": False,
                             "email": "user@example.com"},
         "email_valid": True},
        {**SAVE_OK, "body": {"mode": "key", "key_present": True,
                             "email": "user@example.com"},
         "key_has_space": True, "email_valid": True},
        {**SAVE_OK, "body": {"mode": "key", "key_present": True,
                             "email": "bad"}, "email_valid": False},
        {**SAVE_OK, "body": {"mode": "key", "key_present": True,
                             "email": "user@example.com"}},
        {**SAVE_OK, "ok": False,
         "body": {"mode": "token", "token_present": True}},
        {**SAVE_OK, "ok": False,
         "body": {"mode": "key", "key_present": True,
                  "email": "user@example.com"}, "email_valid": True},
        {"validate_present": False,
         "body": {"mode": "token", "token_present": True}},
        {**SAVE_OK, "body": {"mode": "weird", "key_present": True,
                             "email": "user@example.com"},
         "email_valid": True},
        {**SAVE_OK, "body": None},
        {**SAVE_OK, "zones": None,
         "body": {"mode": "token", "token_present": True}}]:
    add("save_credentials_route", inp)

for inp in [{"resolve_present": False, "clear_present": True,
             "source": "file"},
            {"resolve_present": True, "clear_present": False,
             "source": "file"},
            {"source": "file"}, {"source": "oci_config"},
            {"source": "env"}, {"source": None}, {"source": ""}]:
    add("delete_credentials_route", inp)

EX = {"body": {"instance_id": "inst-1", "profile": "DEFAULT",
               "region": "ap-singapore-1"},
      "public_ip": "192.0.2.10", "host_present_result": True,
      "key_present": True, "email": "user@example.com", "ok": True,
      "zones": ZONES, "masked": "u***@example.com"}
for inp in [EX,
            {**EX, "extract_present": False},
            {**EX, "validate_present": False},
            {**EX, "ip_present": False},
            {**EX, "host_present": False},
            {**EX, "error_stage": "client"},
            {**EX, "error_stage": "ip_error"},
            {**EX, "error_stage": "other"},
            {**EX, "public_ip": ""},
            {**EX, "public_ip": None},
            {**EX, "host_present_result": None},
            {**EX, "host_present_result": False},
            {**EX, "extract_error": True},
            {**EX, "extract_error": "raw secret detail"},
            {**EX, "ok": False},
            {**EX, "key_present": False, "email": "  "},
            {**EX, "body": {"instance_id": "inst-2"}}]:
    add("extract_credentials_route", inp)

for inp in [{"zones": ZONES}, {"zones": []}, {"zones": None},
            {"zones": ZONES, "kind": "auth"},
            {"zones": ZONES, "kind": "rate_limit"},
            {"zones": ZONES, "kind": ""}]:
    add("list_zones_route", inp)

RECORDS = [RECORD,
           {"id": "b" * 32, "type": "a", "name": "api.example.com",
            "content": " 192.0.2.12 "},
           {"id": "c" * 32, "type": "CNAME", "name": "alias",
            "content": "192.0.2.10"},
           {"id": "d" * 32, "type": "A", "name": "other",
            "content": "198.51.100.9"},
           {"id": "e" * 32, "name": "notype", "content": "192.0.2.10"},
           "junk", None]
BOUND = {"192.0.2.10": "web-1", "192.0.2.12": "web-2"}
for inp in [{"zone_id": ZONE, "records": RECORDS, "bound": BOUND},
            {"zone_id": ZONE, "type": "A", "name": "www",
             "records": RECORDS, "bound": BOUND},
            {"zone_id": "bad", "records": RECORDS, "bound": BOUND},
            {"zone_id": ZONE, "records": None, "bound": BOUND},
            {"zone_id": ZONE, "records": RECORDS, "bound": None},
            {"zone_id": ZONE, "records": RECORDS,
             "error_stage": "value"},
            {"zone_id": ZONE, "records": RECORDS,
             "error_stage": "cf", "kind": "not_found"},
            {"zone_id": ZONE, "records": RECORDS,
             "error_stage": "cf", "kind": "api"},
            {"zone_id": ZONE, "records": "nope", "bound": BOUND}]:
    add("list_records_route", inp)

BODY = {"type": "A", "name": "www", "content": "192.0.2.10",
        "proxied": True, "ttl": 120}
for op in ["create_record_route", "update_record_route"]:
    for inp in [{"zone_id": ZONE, "record_id": REC, "body": BODY,
                 "record": RECORD},
                {"zone_id": ZONE, "record_id": REC,
                 "body": {"type": "TXT", "name": "@",
                          "content": "hello"}, "record": None},
                {"zone_id": "bad", "record_id": REC, "body": BODY,
                 "record": RECORD},
                {"zone_id": ZONE, "record_id": "bad", "body": BODY,
                 "record": RECORD},
                {"zone_id": ZONE, "record_id": REC, "body": BODY,
                 "error_stage": "value"},
                {"zone_id": ZONE, "record_id": REC, "body": BODY,
                 "error_stage": "cf", "kind": "auth"},
                {"zone_id": ZONE, "record_id": REC, "body": None,
                 "record": RECORD}]:
        add(op, inp)

for op, extra in [("delete_record_route", {}),
                  ("set_proxied_route", {"proxied": True,
                                         "record": RECORD}),
                  ("set_proxied_route", {"proxied": False,
                                         "record": RECORD})]:
    for inp in [{"zone_id": ZONE, "record_id": REC, **extra},
                {"zone_id": "bad", "record_id": REC, **extra},
                {"zone_id": ZONE, "record_id": "bad", **extra},
                {"zone_id": ZONE, "record_id": REC,
                 "error_stage": "value", **extra},
                {"zone_id": ZONE, "record_id": REC,
                 "error_stage": "cf", "kind": "rate_limit", **extra}]:
        add(op, inp)

add("dns_body_defaults", {})
add("dns_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
