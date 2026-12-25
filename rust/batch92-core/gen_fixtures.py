#!/usr/bin/env python3
import copy, json, pathlib
import batch92_pure_spec as spec
HERE = pathlib.Path(__file__).parent
INST = {"id": "ocid1.instance.oc1..aaaaaaa1", "name": "ARM_2026-01-01",
        "state": "RUNNING", "shape": "VM.Standard.A1.Flex",
        "public_ip": "203.0.113.10"}
USER = {"id": "ocid1.user.oc1..aaaaaaa1", "name": "api_user",
        "email": "api@example.com", "state": "ACTIVE"}
BACKUP = {"id": "ocid1.bootvolumebackup.oc1..aaaaaaa1", "name": "boot-1",
          "state": "AVAILABLE", "size": 47}
BASE = {
 "text_input_dispatch": {"pending": {"kind": "rename", "idx": 0}, "text": " ARM_new ", "chat": 42},
 "reauth_text_input": {"password_present": True},
 "guard_threshold_input": {"text": "5120", "cfg": {"enabled": True}, "chat": 42},
 "ssl_text_input": {"text": "Example.COM.", "cfg": {"domains": []}, "chat": 42},
 "bark_url_text_input": {"text": "https://api.day.app/push", "cfg": {}, "chat": 42},
 "bark_key_text_input": {"text_len": 32, "cfg": {}, "chat": 42},
 "gfw_key_text_input": {"text": "synthetic-gfw-key", "cfg": {}},
 "email_sender_input": {"text": "sender@example.com"},
 "fw_port_input": {"text": "8080", "pending": {"instance": INST["id"], "name": INST["name"]}},
 "fw_source_input": {"kind": "custom", "text": "203.0.113.0/24",
   "pending": {"instance": INST["id"], "name": INST["name"], "port": 8080}},
 "tf_cidr_input": {"text": "203.0.113.0/24", "profile": "DEFAULT", "region": "ap-singapore-1"},
 "em_domain_input": {"text": "example.com", "domain": {"name": "example.com"},
   "dkim": {"selector": "mbot"}, "created": True,
   "records": [{"type": "TXT", "name": "mbot._domainkey", "content": "v=DKIM1; p=synthetic"},
               {"type": "MX", "name": "@", "content": "mail.example.com"}]},
 "user_text_input": {"kind": "desc", "text": "synthetic user", "user": USER},
 "cf_text_input": {"kind": "token", "text": "synthetic-token", "valid": True,
   "zones": [{"id": "zone1", "name": "example.com"}]},
 "dns_text_input": {"kind": "name", "text": "www"},
 "add_lowpriv_input": {"kind": "name", "text": "billing_user", "draft": {}},
 "add_user_input": {"kind": "email", "text": "new@example.com", "draft": {"name": "new_user"}},
 "add_admin_input": {"kind": "name", "text": "admin2", "admin": {}},
 "restore_name_input": {"text": "默认", "backup": BACKUP, "idx": 0},
 "instance_input_guard": {"idx": 0, "inst": INST, "pending": {"kind": "rename"}},
 "changeip_prefix_input": {"text": "203.0.113.", "idx": 0, "draft": {}, "valid": True},
 "changeip_retries_input": {"text": "-", "idx": 0,
   "draft": {"name": INST["name"], "prefix": "203.0.113."},
   "current_ip": "203.0.113.10"},
 "rename_input": {"text": "ARM_renamed", "idx": 0},
 "dd_password_input": {"idx": 0, "password_present": True},
 "unknown_text_input": {"text": "hello"},
 "text_input_constants": {},
}
VARIANTS = [
 {}, {"error_stage": "other", "error_text": "boom"},
 {"error_stage": "value", "error_text": "bad value"},
 {"pending": None}, {"pending": {}}, {"bd_zone": True},
 {"pending": {"kind": "boot_script"}}, {"pending": {"kind": "reauth"}},
 {"pending": {"kind": "unknown_kind"}}, {"chat": None},
 {"text": ""}, {"text": "   "}, {"text": "-"}, {"text": "跳过"},
 {"text": "skip"}, {"text": "0"}, {"text": "-1"}, {"text": "abc"},
 {"text": "65536"}, {"text": "200"}, {"text": "201"}, {"text": "1.5"},
 {"text": "not-an-email"}, {"text": "a@b.co"}, {"valid": False},
 {"valid": True}, {"cfg": {}}, {"cfg": {"domains": ["example.com"]}},
 {"text": "ftp://example.com"}, {"text": "http://example.com"},
 {"text_len": 31}, {"text_len": 0}, {"text": "x" * 32},
 {"text": "short"}, {"text": "has space key"},
 {"pending": {"instance": None}}, {"pending": {"instance": INST["id"], "port": 22, "name": "x"}},
 {"kind": "browser", "client_ip": "203.0.113.99"},
 {"kind": "email", "text": "user@example.com"},
 {"kind": "upload", "text": "-----BEGIN PUBLIC KEY----- synthetic",
  "key": {"fingerprint": "aa:bb", "state": "ACTIVE"}},
 {"kind": "upload", "text": "not pem"},
 {"kind": "deluser", "text": "api_user"}, {"kind": "deluser", "text": "wrong"},
 {"user": None}, {"protected": True}, {"denied": True},
 {"denied": "❌ 无权限（合成）"},
 {"kind": "key", "text": "synthetic-key", "draft": {}},
 {"kind": "email", "text": "cf@example.com", "draft": {"key_present": True},
  "valid": True, "masked": "c***@example.com", "zones": []},
 {"kind": "email", "text": "cf@example.com", "draft": {}, "valid": True},
 {"kind": "content", "text": "203.0.113.20"},
 {"kind": "name", "text": "bad name!"}, {"kind": "name", "text": "ok.name-1"},
 {"draft": {"name": "someone"}}, {"admin": {"name": "admin2"}},
 {"backup": None}, {"text": "default"}, {"text": "x" * 300},
 {"inst": None}, {"idx": 3}, {"password_present": False},
 {"created": False}, {"dkim": None}, {"records": []},
 {"current_ip": None}, {"name": "other"},
]
cases = []
for op, base in BASE.items():
    for i, var in enumerate(VARIANTS):
        inp = copy.deepcopy(base); inp.update(copy.deepcopy(var))
        cases.append({"name": f"{op}-{i}", "op": op, "input": inp,
                      "expected": spec.dispatch(op, copy.deepcopy(inp))})
(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
