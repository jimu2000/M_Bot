#!/usr/bin/env python3
import copy, json, pathlib
import batch102_pure_spec as spec
HERE = pathlib.Path(__file__).parent
FIELDS = {"user": "ocid1.user.oc1..synthetic", "fingerprint": "aa:bb:cc",
          "tenancy": "ocid1.tenancy.oc1..synthetic",
          "region": "ap-singapore-1", "key_file": "/etc/oci/key.pem",
          "pass_phrase": {"present": True}}
LINES = ["[DEFAULT]", "user=u1", "", "[OTHER]", "user=u2", "region=r2",
         "[cloudflare]", "cf_token=***"]
PROFILES = [{"profile": "DEFAULT", "fields": FIELDS,
             "original_key_file": "/etc/oci/key.pem",
             "key_file": "~/.oci/DEFAULT.pem"}]
BASE = {
 "free_profile_name": {"base": "DEFAULT", "taken": ["DEFAULT", "DEFAULT_2"]},
 "profile_exists": {"profile": "DEFAULT", "candidates": {
     "~/.oci/config": ["OTHER"], "/root/.oci/config": ["DEFAULT"]}},
 "is_default_target": {"managed": "~/.oci/config",
                       "target": "~/.oci/./config"},
 "remove_profile": {"profile": "OTHER", "lines": LINES,
                    "cfg": {"profiles": ["DEFAULT", "OTHER"]}},
 "has_section_ci": {"section": "cloudflare",
                    "sections": ["DEFAULT", "CloudFlare"]},
 "append_block": {"block": "[NEW]\nuser=u3\n", "path": "~/.oci/config"},
 "append_block_locked": {"block": "[NEW]\nuser=u3\n",
                         "target": "~/.oci/config",
                         "legacy_exists": True, "target_exists": False,
                         "existing": "[DEFAULT]\nuser=u1\n"},
 "commit_cf": {"cloudflare": {"token_present": True},
               "target_exists": True, "has_target": False},
 "append_profile": {"profile": "NEW", "fields": FIELDS,
                    "cfg": {"profiles": ["DEFAULT"]}},
 "normalize_key_file": {"profile": "DEFAULT", "fields": FIELDS,
                        "home": "~/.oci"},
 "valid_pem": {"first_line": "-----BEGIN PRIVATE KEY-----"},
 "maybe_copy_key": {"original": "/etc/oci/key.pem",
                    "new": "~/.oci/DEFAULT.pem", "valid": True,
                    "state": {"original_exists": True}},
 "prepare_profiles": {"profiles": [{"profile": "DEFAULT",
                                    "fields": FIELDS, "missing": []}],
                      "identities": [], "names": ["DEFAULT"],
                      "known": True, "exists": {"DEFAULT": True}},
 "commit_profiles": {"profiles": PROFILES, "key_ready": True},
 "add_compartments": {"profiles": PROFILES, "env": {},
                      "existing": ["MBOT_COMPARTMENT_DEFAULT=old", "X=1"]},
}
VARIANTS = [
 {},
 {"profile": "OTHER"}, {"profile": "new-profile.1"}, {"profile": "bad name"},
 {"profile": ""}, {"base": "acct", "taken": ["acct_2", "acct_3"]},
 {"base": "bad base", "taken": []},
 {"path": "/root/.oci/config"}, {"path": "./oci_config"},
 {"path": None}, {"target": "./oci_config"},
 {"target": "~/.oci/../.oci/config"}, {"cwd": "/home/synthetic"},
 {"managed": "/home/synthetic/.oci/config",
  "target": ".oci/config", "cwd": "/home/synthetic"},
 {"candidates": {"~/.oci/config": {"error": True},
                 "/root/.oci/config": {"missing": True},
                 "./oci_config": ["DEFAULT", "OTHER"]}},
 {"candidates": [{"path": "~/.oci/config", "sections": {"DEFAULT": {}}}]},
 {"sections": {"DEFAULT": {}, "cloudflare": {}}},
 {"sections": []}, {"section": "CLOUDFLARE"}, {"path_exists": False},
 {"lines": ["[DEFAULT]", "user=u1"]},
 {"lines": ["[OTHER]", "user=u2", "[DEFAULT]", "user=u1"]},
 {"text": "[DEFAULT]\nuser=u1\n[OTHER]\nuser=u2"},
 {"target_exists": False}, {"target_exists": True},
 {"is_default": False}, {"is_default": True},
 {"cfg": {"profiles": []}}, {"cfg": {}},
 {"error_stage": "os"}, {"error_stage": "value"},
 {"error_stage": "other"}, {"error": "synthetic failure"},
 {"block": "[X]\nuser=ux"}, {"block": ""},
 {"existing": ""}, {"existing": "[DEFAULT]\nuser=u1"},
 {"existing": "[DEFAULT]\nuser=u1\n\n"},
 {"legacy_exists": False, "sdk_exists": True},
 {"legacy_exists": False, "sdk_exists": False},
 {"source_content": "[LEGACY]\nuser=ul\n"},
 {"cloudflare": {"key_present": True, "email_present": True}},
 {"cloudflare": {"key_present": True}},
 {"cloudflare": {}}, {"has_target": True},
 {"has_legacy": True, "target_exists": False},
 {"has_sdk": True, "target_exists": False},
 {"fields": {**FIELDS, "key_file": "~/.oci/key.pem"}},
 {"fields": {**FIELDS, "key_file": "~/.oci/sub/key.PEM"}},
 {"fields": {**FIELDS, "key_file": "key.txt"}},
 {"fields": {**FIELDS, "unknown_key": "x"}},
 {"fields": {**FIELDS, "region": "r1\nr2"}},
 {"fields": {"user": "u", "tenancy": "t"}},
 {"fields": {}},
 {"exists_target": True}, {"exists_any": True},
 {"home": "/home/synthetic/.oci"},
 {"first_line": "-----BEGIN RSA PRIVATE KEY-----"},
 {"first_line": "-----BEGIN CERTIFICATE-----"}, {"first_line": ""},
 {"original": "/etc/oci/key.txt"}, {"new": "/tmp/key.pem"},
 {"new": "~/.oci/../key.pem"},
 {"state": {"new_is_link": True}}, {"state": {"new_exists": True}},
 {"state": {"original_exists": False}},
 {"state": {"original_is_link": True}}, {"valid": False},
 {"identities": ["ocid1.tenancy.oc1..synthetic|ocid1.user.oc1..synthetic"]},
 {"known": False}, {"known": ["DEFAULT"]}, {"exists": False},
 {"names": []}, {"names": ["DEFAULT", "DEFAULT_2"]},
 {"profiles": [{"profile": "A", "fields": FIELDS, "missing": ["region"]}]},
 {"profiles": [{"profile": "A", "fields": FIELDS, "missing": []},
               {"profile": "B", "fields": {**FIELDS, "user": "u2"},
                "missing": []}]},
 {"append_results": [{"status": "exists"}]},
 {"append_results": [{"status": "value_error", "error": "未知字段：x"}]},
 {"key_ready": False}, {"key_ready": {"DEFAULT": False}},
 {"env": {"MBOT_COMPARTMENT_DEFAULT": "ocid1.compartment.oc1..synthetic"}},
 {"env_path": "web/.env"}, {"existing": []},
 {"parent": "~/.oci"},
]

def main():
    cases = []
    for op, base in BASE.items():
        for i, variant in enumerate(VARIANTS):
            inp = copy.deepcopy(base)
            inp.update(copy.deepcopy(variant))
            cases.append({"name": f"{op}#{i}", "op": op, "input": inp,
                          "expected": spec.OPS[op](copy.deepcopy(inp))})
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(cases)} fixtures")

if __name__ == "__main__":
    main()
