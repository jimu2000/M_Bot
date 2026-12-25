#!/usr/bin/env python3
import copy, json, pathlib
import batch99_pure_spec as spec
HERE = pathlib.Path(__file__).parent
SL = "ocid1.securitylist.oc1.ap-singapore-1.aaaaaaaasynth1"
BASE = {
 "handle_openport": {"panel_security_list_id": SL, "panel_port": 8080},
 "handle_clients": {"statuses": {"mbot-web": "active", "mbot-bot": "failed"}},
 "client_callback": {"data": "cl:restart:0"},
 "handle_restart": {},
 "handle_upgrade": {},
 "handle_oracleping": {},
 "handle_cfip": {},
 "oracle_dispatch_table": {},
 "dispatch_oracle_action": {"item": "boot"},
}
VARIANTS = [
 {},
 {"panel_security_list_id": "ocid1.securitylist.oc1..xxxxxxxx"},
 {"panel_security_list_id": ""}, {"panel_security_list_id": None},
 {"panel_security_list_id": SL}, {"security_list_id": SL},
 {"panel_port": 443}, {"panel_port": 0}, {"panel_port": "8443"},
 {"panel_port": "abc"}, {"panel_port": None}, {"port": 9000},
 {"statuses": {"mbot-web": {"state": "active"},
               "mbot-bot": {"status": "inactive"}}},
 {"statuses": [{"service": "mbot-web", "state": "active"},
               {"name": "mbot-bot", "status": "active"}]},
 {"statuses": {}}, {"statuses": None}, {"statuses": []},
 {"statuses": {"mbot-web": "activating"}},
 {"data": "cl:restart:1"}, {"data": "cl:restart:-1"},
 {"data": "cl:restart:-2"}, {"data": "cl:restart:2"},
 {"data": "cl:restart:-3"}, {"data": "cl:restart:x"},
 {"data": "cl:restart"}, {"data": "cl:what:0"}, {"data": "junk"},
 {"data": ""}, {"data": None},
 {"url": "https://example.com/ping"}, {"url": None},
 {"regionping_url": "https://example.org/"},
 {"item": "memballoon"}, {"item": "memclear"},
 {"item": "bootbackup-del"}, {"item": "openport"},
 {"item": "nope"}, {"item": ""}, {"item": None},
 {"action": "cfip"}, {"key": "oracleping"},
 {"table": {"boot": "custom.handler"}}, {"table": {}},
 {"table": {"boot": ""}}, {"table": None},
] + [{"item": k} for k in spec.DISPATCH_KEYS]
def main():
    cases = []
    for op, base in BASE.items():
        for i, var in enumerate(VARIANTS):
            inp = copy.deepcopy(base)
            inp.update(copy.deepcopy(var))
            cases.append({"name": f"{op}-{i}", "op": op, "input": inp,
                          "expected": spec.OPS[op](copy.deepcopy(inp))})
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases), "fixtures")
if __name__ == "__main__":
    main()
