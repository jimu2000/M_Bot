#!/usr/bin/env python3
import copy, json, pathlib
import batch97_pure_spec as spec
HERE = pathlib.Path(__file__).parent
INST = {"id": "ocid1.instance.oc1..aaaaaaa1", "name": "AMD_2026-01-01",
        "state": "RUNNING", "public-ip": "203.0.113.10"}
INST2 = {"id": "ocid1.instance.oc1..aaaaaaa2", "name": "ARM_2026-01-01",
         "state": "STOPPED", "public_ip": "203.0.113.11"}
INST3 = {"id": "ocid1.instance.oc1..aaaaaaa3", "name": "web",
         "state": "running", "public-ip": "203.0.113.12", "protected": True}
INSTANCES = [INST, INST2, INST3]
BUCKETS = [{"name": "backup-a", "id": "bucket-0001",
            "created": "2026-01-02T03:04:05Z", "tier": "Standard"},
           {"name": "logs", "id": "bucket-0002", "created": "2026-02-03"}]
OBJECTS = [{"name": "a.tar.gz", "size": 1024}, {"name": "b.txt", "size": 0},
           {"size": 55}]
PLANS = [{"id": "plan-1", "shape": "VM.Standard.A1.Flex", "cron": "0 8 * * *",
          "ocpus": 1, "memory_gb": 6, "enabled": True},
         {"id": "plan-2", "shape": "VM.Standard.E2.1.Micro",
          "cron": "30 9 * * 1", "ocpus": 1, "memory": 1, "enabled": False}]
PENDING = {"instance_id": INST["id"], "name": INST["name"], "port": 443,
           "kind": "all", "profile": "DEFAULT", "region": "ap-singapore-1"}
BASE = {
 "add_ingress_rule": {"current": {"ingress-security-rules": [
     {"source": "203.0.113.0/24", "protocol": "6", "is-stateless": False,
      "tcp-options": {"destination-port-range": {"min": 22, "max": 22}}}]},
   "security_list_id": "ocid1.securitylist.oc1..aaaaaaa1", "port": 443,
   "source": "0.0.0.0/0"},
 "fmt_bucket_list": {"buckets": BUCKETS},
 "fmt_object_list": {"bucket": BUCKETS[0], "objects": OBJECTS},
 "fmt_plan_list": {"plans": PLANS},
 "fmt_client_status": {"statuses": {"mbot-web": "active",
                                    "mbot-bot": {"state": "inactive"}}},
 "bucket_keyboard": {"buckets": BUCKETS},
 "object_keyboard": {"objects": OBJECTS},
 "plan_keyboard": {"plans": PLANS},
 "client_keyboard": {},
 "handle_objectstorage": {"buckets": BUCKETS},
 "objectstorage_callback": {"data": "os:objects:0", "buckets": BUCKETS,
                            "objects": OBJECTS},
 "handle_email_prompt": {},
 "fw_source_kinds": {},
 "handle_firewall": {"instances": INSTANCES},
 "firewall_callback": {"data": "fw:kind:all", "instances": INSTANCES,
                       "pending": PENDING, "profile": "DEFAULT",
                       "region": "ap-singapore-1",
                       "server_ip": "203.0.113.99"},
 "fw_kind_keyboard": {},
 "fw_preview": {"pending": PENDING, "normalized": "0.0.0.0/0",
                "preview": {"describe": "TCP 443 ← 0.0.0.0/0"}},
 "handle_security_guard": {"instances": INSTANCES, "lang": "zh"},
 "sg_checks_summary": {"checks": {"done": True, "cron": True,
                                  "guard_files": False, "baselines": True}},
 "security_guard_callback": {"data": "sg:go", "instances": INSTANCES,
   "pending": PENDING, "profile": "DEFAULT", "region": "ap-singapore-1",
   "result": {"checks": {"done": True, "cron": True, "guard_files": True,
                         "baselines": True},
              "host": "203.0.113.10", "port": 16789, "log_tail": "ok"},
   "lang": "zh"},
}
VARIANTS = [
 {}, {"error_stage": "egress", "error_text": "egress down"},
 {"error_stage": "normalize", "error_text": "bad cidr"},
 {"error_stage": "preview", "error_text": "preview boom"},
 {"error_stage": "security_install", "error_text": "install boom"},
 {"error_stage": "other", "error_text": "boom"},
 {"error": "plain error"},
 {"buckets": []}, {"buckets": None}, {"objects": []}, {"objects": None},
 {"plans": []}, {"instances": []}, {"instances": None},
 {"instances": [INST2]}, {"lang": "en"}, {"lang": "zh"},
 {"data": "os:back"}, {"data": "os:delobj:0"}, {"data": "os:delobj:-1"},
 {"data": "os:delobj:9"}, {"data": "os:delobj:x"}, {"data": "os:delbucket:1"},
 {"data": "os:delbucket:-1"}, {"data": "os:objects:9"},
 {"data": "os:unknown:0"}, {"data": "os:objects"}, {"data": "junk"},
 {"data": "fw:list"}, {"data": "fw:inst:0"}, {"data": "fw:inst:9"},
 {"data": "fw:inst:x"}, {"data": "fw:kind:browser"},
 {"data": "fw:kind:custom"}, {"data": "fw:kind:server"},
 {"data": "fw:kind:all"}, {"data": "fw:kind:nope"}, {"data": "fw:what"},
 {"data": "sg:list"}, {"data": "sg:inst:0"}, {"data": "sg:inst:2"},
 {"data": "sg:inst:9"}, {"data": "sg:inst:x"}, {"data": "sg:go"},
 {"data": "sg:what"},
 {"pending": {}}, {"pending": None},
 {"pending": {"instance_id": INST["id"], "name": "AMD_2026-01-01"}},
 {"protected": True},
 {"port": 22, "source": "203.0.113.0/24"}, {"port": 0}, {"port": 70000},
 {"port": "8443"}, {"port": "x"}, {"current": None}, {"current": {}},
 {"current": {"data": {"ingress-security-rules": []}}},
 {"source": None},
 {"statuses": {}}, {"statuses": None},
 {"statuses": [{"id": "mbot-web", "state": "active"}]},
 {"checks": {}}, {"checks": {"done": False, "extra": True}},
 {"preview": {"already": True}}, {"preview": {"shared_warning": "⚠️ 共享安全列表"}},
 {"preview": {"error": "oci boom"}}, {"already": True},
 {"normalized": "203.0.113.0/24"}, {"normalized": None},
 {"server_ip": "203.0.113.99/32"}, {"server_ip": None},
 {"result": {"checks": {"done": True}, "log_tail": "x" * 2000}},
 {"result": {"log_tail": "tail fail"}},
 {"list_result": [{"name": "only.txt", "size": 3}]},
 {"bucket": {}}, {"bucket": None},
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
