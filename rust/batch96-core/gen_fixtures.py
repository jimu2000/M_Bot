#!/usr/bin/env python3
import copy, json, pathlib
import batch96_pure_spec as spec
HERE = pathlib.Path(__file__).parent
INST = {"id": "ocid1.instance.oc1..aaaaaaa1", "name": "AMD_2026-01-01",
        "state": "RUNNING", "public-ip": "203.0.113.10"}
INST2 = {"id": "ocid1.instance.oc1..aaaaaaa2", "name": "ARM_2026-01-01",
         "state": "STOPPED", "public_ip": "203.0.113.11"}
INST3 = {"id": "ocid1.instance.oc1..aaaaaaa3", "name": "web",
         "state": "RUNNING", "public-ip": "203.0.113.12", "protected": True}
INSTANCES = [INST, INST2, INST3]
BASE = {
 "check_instances_job": {"monitor": {"on": True, "chat": 1001, "autostart": True},
   "instances": INSTANCES,
   "last_states": {INST["id"]: "STOPPED", INST2["id"]: "STOPPED"}},
 "watchdog_patrol": {"now": 100000, "last": 90000, "guard_present": True,
   "chat": 1001, "profiles": [{"name": "DEFAULT", "region": "ap-singapore-1"}],
   "instances_by_region": {"ap-singapore-1": INSTANCES},
   "probe_results": {INST["id"]: {"error_stage": "probe", "error_text": "key mismatch"}}},
 "monitor_rules_step": {"rules": [{"name": "流量规则", "enabled": True,
     "stop_notify": True, "auto_stop": True, "threshold_gb": 900,
     "used_gb": 950.5, "instance_ids": [INST["id"]]}],
   "chat_id": 1001, "instances": INSTANCES,
   "changes": [{"id": INST2["id"], "name": INST2["name"],
                "prev": "RUNNING", "state": "STOPPED"}]},
 "traffic_guard_step": {"profiles": [
   {"name": "DEFAULT", "instances": INSTANCES},
   {"name": "ACCOUNT2"}, {"name": "ACCOUNT3", "instances": INSTANCES}]},
 "traffic_guard_profile": {"cfg": {"enabled": True, "chat": 1001,
     "action": "block", "threshold_gb": 9000},
   "profile": "DEFAULT", "instances": INSTANCES, "used_gb": 9500.25,
   "should": True},
 "keepalive_step": {"cfg": {"targets": [INST2["id"], INST["id"]],
     "max_failures": 3},
   "state": {"chat": 1001, "failures": {INST2["id"]: 1}, "gave_up": []},
   "instances": INSTANCES},
 "daily_report_job": {"daily": {"on": True, "chat": 1001},
   "summary": {"profile": "DEFAULT", "monthly": "本月用量：1.23 SGD"},
   "items": ["实例 3 台", "流量正常"]},
 "ssl_check_job": {"cfg": {"domains": ["example.com", "example.org"],
     "chat": 1001, "reminded": []},
   "check_ready": True,
   "results": {"example.com": {"days": 7}, "example.org": {"days": 60}}},
 "billing_check_job": {"outcome": {"results": [
     {"profile": "DEFAULT", "has_paid": True, "stopped": ["paid-1"],
      "stop_errors": [], "paid_running": ["paid-2"],
      "live_ids": {INST["id"]: True},
      "alerts": [{"profile": "DEFAULT", "amount": "1.23", "currency": "SGD"}]}]},
   "prune_result": {"removed": ["old-1"]}, "chat_id": 1001},
}
VARIANTS = [
 {}, {"error_stage": "list", "error_text": "oci down"},
 {"error_stage": "attach", "error_text": "attach down"},
 {"error_stage": "start", "error_text": "capacity"},
 {"error_stage": "probe", "error_text": "ssh timeout"},
 {"error_stage": "summary", "error_text": "summary boom"},
 {"error_stage": "send", "error_text": "tg down"},
 {"error_stage": "other", "error_text": "boom"},
 {"monitor": {"on": False, "chat": 1001}},
 {"monitor": {"on": True}},
 {"monitor": {"on": True, "chat": 1001, "autostart": False}},
 {"instances": []}, {"instances": None},
 {"last_states": {}}, {"step_errors": {"traffic": "t fail", "cost": True}},
 {"now": 100000, "last": 99000}, {"now": 100000, "last": None},
 {"guard_present": False}, {"chat": None},
 {"probe_results": {}}, {"probe_results": {INST["id"]: {"error_text": "timeout", "network_only": True}}},
 {"records": {"status": "installing"}},
 {"records": {"status": "failed", "updated_at": 99000}},
 {"records": {"status": "failed", "updated_at": "bad"}},
 {"records": {"status": "failed", "updated_at": 1000}},
 {"should_notify": False}, {"should_notify": True},
 {"instances_by_region": {"ap-singapore-1": {"error": "list fail"}}},
 {"regions": ["ap-singapore-1", "us-ashburn-1"]},
 {"rules": []}, {"rules": [{"enabled": False}]},
 {"rules": [{"name": "r", "enabled": True, "threshold_gb": 10, "used_gb": None}]},
 {"rules": [{"name": "r", "enabled": True, "threshold_gb": 10, "used_gb": 5}]},
 {"chat_id": None}, {"changes": []},
 {"prev_states": {INST["id"]: "STOPPED", INST2["id"]: "RUNNING"}},
 {"stop_error": "stop boom"},
 {"profiles": []}, {"profiles": [{"name": "DEFAULT"}]},
 {"cfg": {"enabled": False}}, {"cfg": {"enabled": True, "action": "notify", "threshold_gb": 100}},
 {"cfg": {"enabled": True, "action": "limit", "threshold_gb": 100, "notify": False}},
 {"cfg": {"enabled": True, "action": "block", "threshold_gb": 100, "instance_ids": [INST["id"]]}},
 {"profile": "ACCOUNT2", "instances": None},
 {"profile": "ACCOUNT2", "instances": None, "fetched_instances": INSTANCES},
 {"used_gb": None}, {"should": False}, {"monitor_chat": 2002},
 {"run_result": {"ok": ["AMD_2026-01-01"], "failed": ["web"]}},
 {"run_result": {"error": "ssh fail"}},
 {"cfg": {"targets": []}},
 {"cfg": {"targets": [INST2["id"]], "max_failures": 2},
  "state": {"chat": 1001, "failures": {INST2["id"]: 1}, "gave_up": []}},
 {"state": {"failures": {}, "gave_up": [INST2["id"]]}},
 {"skip_ids": [INST2["id"], INST["id"]]},
 {"start_results": {INST2["id"]: {"error": "capacity"}}},
 {"daily": {"on": False, "chat": 1001}}, {"daily": {"on": True}},
 {"daily": {"on": True}, "notify_chat": 3003},
 {"summary": {"text": "自定义报告"}, "items": []},
 {"items": [{"text": "条目一"}, "条目二"]},
 {"cfg": {"domains": [], "chat": 1001}},
 {"cfg": {"domains": ["example.com"], "reminded": ["example.com"]},
  "results": {"example.com": {"days": 90}}},
 {"results": {"example.com": {"days": -3}, "example.org": {"days": 0}}},
 {"results": [{"domain": "example.com", "days": 1},
              {"domain": "example.org", "error": "tls fail"}]},
 {"check_ready": False},
 {"outcome": {"results": []}},
 {"outcome": {"results": [{"profile": "DEFAULT", "error": "billing down",
                            "alerts": ["告警一"]}]}},
 {"outcome": {"results": [{"profile": "DEFAULT", "alerts": []}]}},
 {"prune_result": {"error": "prune fail"}},
 {"prune_result": {"removed": []}},
]
def main():
    cases = []
    for op, base in BASE.items():
        for i, var in enumerate(VARIANTS):
            inp = copy.deepcopy(base); inp.update(copy.deepcopy(var))
            cases.append({"name": f"{op}#{i}", "op": op, "input": inp,
                          "expected": spec.OPS[op](copy.deepcopy(inp))})
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases))
if __name__ == "__main__":
    main()
