#!/usr/bin/env python3
import copy, json, pathlib
import batch112_pure_spec as spec
HERE = pathlib.Path(__file__).parent
PROFILE = {"user": "ocid1.user.oc1..example", "fingerprint": "aa:bb:cc",
           "tenancy": "ocid1.tenancy.oc1..example", "region": "ap-singapore-1",
           "key_file": "/root/.oci/example.pem", "pass_phrase": "fake-pass"}
CONFIG = {"oci": {"profiles": {"DEFAULT": PROFILE,
                               "ACCOUNT2": {**PROFILE, "region": "us-sanjose-1"}}},
          "cloudflare": {"email": "fake@example.com", "key": "fake-cf-key"},
          "bark": {"url": "https://api.day.app/fake", "key": "0" * 32,
                   "enabled": True, "chat": 42, "extra": "x"},
          "azure": {"profiles": {"az1": {"tenant": "fake"}}},
          "ssh": {"values": {"port": "16789"}},
          "solusvm": {"profiles": {}, "values": {"host": "example.com"}}}
LINES = ["# BEGIN oci", "[DEFAULT]", "user=ocid1.user.oc1..example",
         "region=ap-singapore-1", "key_file=/root/.oci/example.pem",
         "# END oci", "cf_email=fake@example.com", "cf_key=fake-cf-key",
         "# BEGIN bark", "url=https://api.day.app/fake", "enabled=true",
         "chat=42", "# END bark", "# BEGIN ssh", "port=16789", "# END ssh"]
BASE = {
 "mbot_config_constants": {},
 "legacy_env_paths": {"root": "/opt/mbot", "home": "/root"},
 "legacy_txt_paths": {"root": "/opt/mbot", "home": "/root"},
 "home_config_path": {"home": "/root"},
 "resolve_config_path": {"env": {}, "home": "/root", "root": "/opt/mbot",
                         "exists": ["/root/M_bot_config.conf"]},
 "empty_config": {},
 "parse_config_bool": {"value": "yes"},
 "parse_chat_value": {"value": " 42 "},
 "parse_config_block": {"lines": LINES},
 "parse_ini_profiles": {"lines": ["[DEFAULT]", "user=u1", "region=r1",
                                  "[cloudflare]", "cf_email=fake@example.com"]},
 "load_mbot_config": {"lines": LINES},
 "clean_config_value": {"value": " a\r\nb "},
 "require_config_value": {"value": " ok "},
 "profile_lines": {"profiles": {"DEFAULT": PROFILE}},
 "flat_block_lines": {"values": {"b": "2", "a": "1", "_x": "skip"}},
 "bark_block_lines": {"bark": CONFIG["bark"]},
 "reserved_block": {"block": "solusvm", "data": {"values": {"host": "example.com"}}},
 "save_mbot_config": {"config": CONFIG, "path": "/root/M_bot_config.conf"},
 "apply_config_env": {"config": CONFIG, "env": {"CF_EMAIL": "keep@example.com"}},
 "write_oci_ini": {"config": CONFIG, "path": "/root/oci_config"},
 "unquote_env_value": {"value": "'fake\\'key'"},
 "default_bark_path": {"env": {"MBOT_WEB_DATA_DIR": "/data/web"}, "home": "/root"},
 "migrate_legacy_config": {
     "env_lines": ["export CF_EMAIL=fake@example.com", "CF_KEY='fake-cf-key'",
                   "MBOT_TOKEN=fake-token", "# comment"],
     "oci_lines": ["[DEFAULT]", "user=u1", "[cloudflare]", "cf_key=other-fake"],
     "bark_data": {"url": "https://api.day.app/fake", "key": "0" * 32,
                   "enabled": True, "chat": 42}},
 "oci_write_path": {"env": {}, "root": "/root", "home": "/root"},
 "resolve_oci_path": {"env": {}, "root": "/root", "home": "/root",
                      "exists": ["/root/.oci/config"]},
 "migrate_install_config": {"env": {}, "home": "/home/fake", "root": "/opt/mbot",
                            "exists": ["/opt/mbot/M_bot_config.conf"],
                            "is_file": True},
 "bootstrap_mbot_config": {"env": {}, "home": "/root", "root": "/opt/mbot",
                           "exists": ["/root/M_bot_config.conf"],
                           "state": {"target_exists": True, "config": CONFIG}},
}
VARIANTS = [
 {}, {"error_stage": "os"}, {"error_stage": "file_not_found"},
 {"error_stage": "ini"}, {"error_stage": "value"},
 {"env": {"MBOT_CONFIG": "~/custom.conf"}},
 {"env": {"RBOT_CONFIG": "/tmp/legacy.conf", "MBOT_OCI_CONFIG": "~/oci.ini"}},
 {"env": {"OCI_CONFIG": "/tmp/oci_config"}},
 {"home": "/home/fake", "root": "/srv/mbot"},
 {"exists": []}, {"exists": {"/root/M_bot_config.conf": True}},
 {"exists": ["/opt/mbot/M_bot_config.conf", "/root/oci_config"]},
 {"value": "true"}, {"value": "off"}, {"value": 0}, {"value": 7},
 {"value": "a\nb"}, {"value": '"quoted"'}, {"value": None},
 {"lines": []}, {"lines": ["[ACCOUNT2]", "user=u2", "unknown_key=x"]},
 {"lines": ["not ini at all"]},
 {"lines": "cf_email=fake@example.com\nbark_enabled=yes\nbark_chat=99"},
 {"config": {}}, {"config": {"oci": {"profiles": {"B": {"user": "u"}}}}},
 {"profiles": {"Z": {"region": "r", "_hidden": "x", "bogus": "y"}}},
 {"profiles": {}},
 {"values": {}}, {"bark": {}}, {"bark": {"enabled": False}},
 {"block": "azure", "data": {}}, {"block": "ssh", "data": "nope"},
 {"path": "/tmp/out.conf"},
 {"env_lines": [], "oci_lines": [], "bark_data": {}},
 {"state": {"target_exists": False, "txt_lines": [LINES]}},
 {"state": {"target_exists": False,
            "env_lines": [["export CF_EMAIL=fake@example.com"]]}},
 {"errors": {"save": "os", "oci_write": "os"}},
 {"is_link": True}, {"is_file": False},
 {"data_dir": "~/data"},
]
cases = []
for op, base in BASE.items():
    for i, var in enumerate(VARIANTS):
        inp = copy.deepcopy(base)
        inp.update(copy.deepcopy(var))
        cases.append({"name": f"{op}-{i}", "op": op, "input": inp,
                      "expected": spec.OPS[op](copy.deepcopy(inp))})
if __name__ == "__main__":
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases), "fixtures")
