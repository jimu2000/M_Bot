#!/usr/bin/env python3
import copy, json, pathlib
import batch98_pure_spec as spec
HERE = pathlib.Path(__file__).parent
INST = {"id": "ocid1.instance.oc1..aaaaaaa1", "name": "AMD_2026-01-01",
        "state": "RUNNING", "public-ip": "203.0.113.10"}
INST2 = {"id": "ocid1.instance.oc1..aaaaaaa2", "name": "ARM_2026-01-01",
         "state": "STOPPED", "public_ip": "203.0.113.11"}
INST3 = {"id": "ocid1.instance.oc1..aaaaaaa3", "name": "web",
         "state": "running", "public-ip": "203.0.113.12"}
INSTANCES = [INST, INST2, INST3]
STATUS_ON = {"enabled": True, "node": "203.0.113.99",
             "expires": "2026-01-01 08:30", "source": "203.0.113.0/24",
             "auto_off": 30, "files_ready": True, "missing": [],
             "panel_security": True}
STATUS_OFF = {"enabled": False, "files_ready": False,
              "missing": ["ipxe.efi"], "panel_security": False}
RESULT = {"summary": {"total": 2, "over": 1}, "accounts": [
    {"profile": "DEFAULT", "label": "新加坡", "ok": True, "over": True,
     "used_ocpu": 6, "cap_ocpu": 4, "used_mem": 36, "cap_mem": 24},
    {"profile": "ACCOUNT2", "profileLabel": "圣何塞", "ok": False,
     "error": "timeout"}]}
PLAN = {"feasible": True, "actions": [
    {"instance_id": INST["id"], "name": "AMD_2026-01-01",
     "from": "4核/24GB", "to": "2核/12GB"},
    {"id": INST3["id"], "from": "2核/12GB", "to": "1核/6GB"}]}
DOMAINS = [{"id": "dom-1", "name": "example.com", "active": True,
            "dkims": [{"selector": "oci", "state": "ACTIVE"}]},
           {"id": "dom-2", "domain": "example.org"}]
PLANS = [{"id": "plan-1", "shape": "VM.Standard.A1.Flex", "cron": "0 8 * * *",
          "ocpus": 1, "memory_gb": 6, "enabled": True},
         {"id": "plan-2", "shape": "VM.Standard.E2.1.Micro",
          "cron": "30 9 * * 1", "ocpus": 1, "memory": 1, "enabled": False}]
PENDING = {"kind": "server", "profile": "DEFAULT", "region": "ap-singapore-1"}
BASE = {
 "tftp_operator": {"user": {"username": "vega", "full_name": "Vega",
                            "id": 42}},
 "tftp_status_lines": {"status": STATUS_ON},
 "tftp_minutes_keyboard": {"prefix": "tf:on"},
 "tftp_resolve_source": {"pending": PENDING, "cli_present": True,
   "fw": {"subnet_id": "ocid1.subnet.oc1..aaaaaaa1"},
   "subnet": {"cidr-block": "10.0.0.0/24"},
   "server_ip": "203.0.113.99"},
 "handle_tftp": {"status": STATUS_OFF},
 "tftp_callback": {"data": "tf:on:30", "status": STATUS_OFF,
   "instances": INSTANCES, "pending": PENDING, "profile": "DEFAULT",
   "region": "ap-singapore-1", "server_ip": "203.0.113.99",
   "node_ip": "203.0.113.99", "cli_present": True,
   "fw": {"subnet_id": "ocid1.subnet.oc1..aaaaaaa1"},
   "subnet": {"cidr_block": "10.0.1.0/24"}},
 "a1_resolver": {"profile": "DEFAULT",
                 "cfg": {"compartment": "ocid1.compartment.oc1..aaaaaaa1"}},
 "a1_list_instances_args": {},
 "fmt_a1_audit": {"result": RESULT},
 "handle_a1_audit": {"result": RESULT,
                     "profiles": ["DEFAULT", "ACCOUNT2"]},
 "a1_callback": {"data": "a1:down:DEFAULT", "result": RESULT,
   "raw_instances": [{"id": INST3["id"], "display_name": "web"}],
   "plan": PLAN, "chat_id": 1001},
 "run_a1_downscale": {"profile": "DEFAULT", "plan": PLAN,
                      "token_present": True, "chat_id": 1001},
 "handle_email_domains": {"domains": DOMAINS},
 "email_domains_callback": {"data": "em:detail:0", "domains": DOMAINS,
   "status": {"active": True,
              "dkims": [{"selector": "oci", "state": "ACTIVE"}]}},
 "handle_plans": {"plans": PLANS},
 "plan_callback": {"data": "pl:toggle:plan-1", "plan": PLANS[0],
                   "plans": PLANS},
}
VARIANTS = [
 {}, {"error_stage": "resolve", "error_text": "resolve down"},
 {"error_stage": "list", "error_text": "list down"},
 {"error_stage": "execute", "error_text": "resize boom"},
 {"error_stage": "notify", "error_text": "notify boom"},
 {"error_stage": "other", "error_text": "boom"},
 {"error": "plain error"}, {"notify_error": True},
 {"user": None}, {"user": {}}, {"user": {"full_name": "Vega G"}},
 {"user": {"id": 7}},
 {"status": STATUS_ON}, {"status": STATUS_OFF}, {"status": {}},
 {"status": None},
 {"status": {"enabled": True, "files_ready": True, "missing": ["a.efi"],
             "panel_security": True}},
 {"prefix": "tf:on:custom"}, {"prefix": None},
 {"pending": {"kind": "all"}}, {"pending": {"kind": "custom",
                                            "source": "203.0.113.0/24"}},
 {"pending": {"kind": "custom"}},
 {"pending": {"kind": "instance", "instance_id": INST["id"],
              "name": "AMD_2026-01-01"}},
 {"pending": {"kind": "bogus"}}, {"pending": {}}, {"pending": None},
 {"cli_present": False}, {"fw": {}}, {"subnet": {}},
 {"server_ip": None}, {"server_ip": "203.0.113.99/32"},
 {"normalized": "198.51.100.0/24"},
 {"data": "tf:list"}, {"data": "tf:off"},
 {"data": "tf:kind:server"}, {"data": "tf:kind:all"},
 {"data": "tf:kind:custom"}, {"data": "tf:kind:instance"},
 {"data": "tf:kind:nope"}, {"data": "tf:inst:0"}, {"data": "tf:inst:1"},
 {"data": "tf:inst:9"}, {"data": "tf:inst:x"}, {"data": "tf:inst:-1"},
 {"data": "tf:on:15"}, {"data": "tf:on:60"}, {"data": "tf:on:45"},
 {"data": "tf:on:x"}, {"data": "tf:what"}, {"data": "junk"},
 {"instances": []}, {"instances": [INST2]}, {"instances": None},
 {"result": {}}, {"result": None},
 {"result": {"accounts": {"DEFAULT": {"over": False, "used": 2}}}},
 {"profiles": []}, {"profiles": ["ACCOUNT2", "DEFAULT"]},
 {"data": "a1:down:ACCOUNT2"}, {"data": "a1:down:NOPE"},
 {"data": "a1:what:DEFAULT"}, {"data": "a1:down"},
 {"plan": {"feasible": False, "reason": "无可降配实例"}},
 {"plan": {"feasible": True, "actions": []}}, {"plan": None},
 {"token_present": False}, {"chat_id": None},
 {"domains": []}, {"domains": None},
 {"data": "em:list"}, {"data": "em:new"}, {"data": "em:detail:1"},
 {"data": "em:detail:9"}, {"data": "em:detail:x"},
 {"data": "em:detail:-1"}, {"data": "em:del:0"}, {"data": "em:del:9"},
 {"data": "em:what:0"},
 {"status": {"active": False, "dkims": []}}, {"status": {}},
 {"plans": []}, {"plans": None},
 {"data": "pl:toggle:plan-2", "plan": PLANS[1]},
 {"data": "pl:delete:plan-1"}, {"data": "pl:delete:plan-2",
                                 "plan": PLANS[1]},
 {"data": "pl:toggle:nope", "plan": None},
 {"data": "pl:what:plan-1"}, {"data": "pl:toggle"}, {"data": "junk"},
 {"updated": PLANS},
 {"cfg": {}}, {"cfg": None}, {"profile": None},
]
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
