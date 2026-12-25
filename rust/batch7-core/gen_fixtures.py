#!/usr/bin/env python3
import json, pathlib
from batch7_pure_spec import dispatch

CASES = []
def add(name, op, inp):
    CASES.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

add("default-0", "default_config", {})
for i, cfg in enumerate([
    {}, None, {"api_token": "fake-token-1"},
    {"api_token": "", "api_key": "fake-key-1", "email": "a@example.com"},
    {"api_key": "fake-key-1"}, {"email": "a@example.com"},
    {"api_key": "", "email": "a@example.com"},
    {"api_token": 0, "api_key": "k", "email": "e"},
    {"api_token": "t", "api_key": "", "email": ""},
    "nope", {"api_token": [], "api_key": "k", "email": "e"},
]):
    add(f"configured-{i}", "cf_configured", {"cfg": cfg})
    add(f"authmode-{i}", "cf_auth_mode", {"cfg": cfg})
for i, e in enumerate([
    None, "", "no-at-sign", "alice@example.com", "a@example.com",
    "@example.com", "bob.smith@sub.example.org", "x@y@z.example",
    "éclair@example.com", 123,
]):
    add(f"mask-{i}", "mask_cf_email", {"email": e})
for i, args in enumerate([
    (False, "t", "k", "e"), (True, "t", "", ""), (True, "", "k", "e"),
    (True, "", "k", ""), (True, "", "", "e"), (True, "", "", ""),
    (None, "t", "k", "e"), (1, None, None, None),
]):
    add(f"precheck-{i}", "validate_precheck", {
        "client_available": args[0], "api_token": args[1],
        "api_key": args[2], "email": args[3]})
for i, t in enumerate([
    "",
    "CF_Key=fake-key-aaa\nCF_Email=alice@example.com\n",
    "export CF_Key='fake-key-bbb'\nexport CF_Email=\"bob@example.com\"\n",
    "  CF_Key = fake-key-ccc  \n",
    "CF_Key=first-fake\nCF_Key=second-fake\n",
    "# CF_Key=commented-fake\nOTHER=1\n",
    "CF_Key=\nCF_Email=\n",
    "echo CF_Key=notassign-fake\n",
    "CF_Email=only@example.com",
    None,
    "export CF_Email=carol@example.com # trailing\n",
]):
    add(f"extract-{i}", "extract_cf_from_script", {"text": t})
for i, (c, lang) in enumerate([
    (True, "zh"), (False, "zh"), (True, "en"), (False, "en"),
    (True, None), (False, "fr"), (1, "en"), (0, "zh"),
]):
    add(f"guard-{i}", "guard_key_label", {"configured": c, "lang": lang})

pathlib.Path(__file__).with_name("fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(CASES), "cases")
