#!/usr/bin/env python3
import copy, json, pathlib
import batch103_pure_spec as spec
HERE = pathlib.Path(__file__).parent
PROFILES = [
    {"profile": "DEFAULT", "region": "ap-singapore-1",
     "fields": {"user": "ocid1.user.oc1..synthetic1", "region": "ap-singapore-1",
                "key_file": "~/.oci/DEFAULT.pem"},
     "original_key_file": "/etc/oci/key.pem"},
    {"profile": "acct_2", "renamed_from": "acct", "region": "eu-frankfurt-1",
     "user": "ocid1.user.oc1..synthetic2", "key_file": "~/.oci/acct_2.pem",
     "key_ready": True},
]
RESULTS = [{"profile": "DEFAULT", "key_ready": False},
           {"profile": "acct_2", "key_ready": True}]
CF = {"token_present": True, "email_present": True}
BASE = {
 "uploadapi_command": {},
 "build_confirm_text": {"profiles": PROFILES, "skipped": ["dup"],
                        "cloudflare": CF, "cf_exists": False},
 "build_result_text": {"results": RESULTS, "target": "~/oci_config",
                       "cf_saved": True,
                       "added_vars": ["MBOT_COMPARTMENT_DEFAULT"]},
 "handle_uploadapi_text": {"text": "[DEFAULT]\nuser=synthetic\n",
                           "parsed": {"cloudflare": CF},
                           "prepared": {"profiles": PROFILES,
                                        "skipped": [{"profile": "dup"}]},
                           "cf_exists": False, "now": 1000},
 "uploadapi_callback": {"data": "ua:confirm",
                        "pending": {"profiles": PROFILES, "cloudflare": CF,
                                    "created_at": 1000},
                        "now": 1200, "commit_results": RESULTS,
                        "added_vars": ["MBOT_COMPARTMENT_ACCT_2",
                                       "MBOT_COMPARTMENT_DEFAULT"]},
 "handle_document": {"awaiting": True,
                     "document": {"file_name": "api.conf", "file_size": 128},
                     "raw": "[DEFAULT]\nuser=synthetic\n",
                     "prepared": {"profiles": PROFILES}, "now": 1000},
 "handle_text_input_dispatch": {"state": {"ua_awaiting": True},
                                "message_text": "hello"},
}
VARIANTS = [
 {}, {"profiles": []}, {"profiles": [PROFILES[0]]},
 {"profiles": [{"name": "x"}]}, {"skipped": []},
 {"skipped": [{"name": "a"}, {"reason": "重名"}, "b", ""]},
 {"cloudflare": None}, {"cf_exists": True},
 {"results": []}, {"results": [{"name": "only", "key_ready": True}]},
 {"cf_saved": "exists"}, {"cf_saved": "saved"}, {"cf_saved": False},
 {"added_vars": {"B_VAR": "1", "A_VAR": "2"}}, {"added_vars": []},
 {"target": "/root/oci_config"}, {"target": ""},
 {"text": ""}, {"text": "x" * 65537},
 {"parsed": {"error": "bad section"}}, {"prepared": {"error": "missing"}},
 {"prepared": {"profiles": [], "skipped": ["DEFAULT"]}},
 {"prepared": {"profiles": [], "cloudflare": CF}, "cf_exists": True},
 {"prepared": {"new": [PROFILES[1]]}},
 {"now": 1600}, {"now": 1601}, {"now": None},
 {"data": "ua:cancel"}, {"data": ""}, {"pending": {}},
 {"pending": {"profiles": [], "cloudflare": CF, "created_at": 1000}},
 {"pending": {"profiles": PROFILES, "created_at": "1000"}},
 {"error_stage": "value", "error_text": "unknown key"},
 {"error_stage": "os"}, {"error_stage": "cf"},
 {"error_stage": "compartments", "error_text": "readonly"},
 {"error_stage": "other"},
 {"awaiting": False}, {"document": None},
 {"document": {"file_name": "api.PEM", "file_size": 10}},
 {"document": {"file_name": "api.TXT", "file_size": 65537}},
 {"document": {"file_name": "", "file_size": "128"}},
 {"raw_len": 70000}, {"error_stage": "decode"},
 {"error_stage": "download"},
 {"state": {}}, {"state": {"pending_input": True, "cmd_awaiting": True}},
 {"state": {"bd_zone": "example.com", "ua_awaiting": True}},
 {"state": {"cmd_awaiting": True, "ua_awaiting": True}},
 {"state": {"pk_awaiting": True, "px_awaiting": True}},
 {"state": {"proxy_awaiting": True}}, {"message_text": ""},
]
if __name__ == "__main__":
    cases = []
    for op, base in BASE.items():
        for i, variant in enumerate(VARIANTS):
            inp = copy.deepcopy(base)
            inp.update(copy.deepcopy(variant))
            cases.append({"name": f"{op}-{i}", "op": op, "input": inp,
                          "expected": spec.OPS[op](copy.deepcopy(inp))})
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases), "fixtures")
