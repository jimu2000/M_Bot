#!/usr/bin/env python3
import copy, json, pathlib
import batch106_pure_spec as spec
HERE = pathlib.Path(__file__).parent
INST = {"id": "ocid1.instance.oc1..synthetic1", "display_name": "ARM_1",
        "shape": "VM.Standard.A1.Flex", "state": "RUNNING",
        "public-ip": "203.0.113.10"}
INST2 = {"id": "ocid1.instance.oc1..synthetic2", "name": "AMD_1",
         "shape": "VM.Standard.E2.1.Micro", "state": "STOPPED",
         "public_ip": "203.0.113.11"}
BASE = {
 "cpu_deduped": {"id": INST["id"], "host": "203.0.113.10", "tasks": {},
                 "cooldown": {}, "now": 1000, "model": "AMD EPYC synthetic"},
 "clear_cpu_pending": {"state": {"_cpu_pending_msg": 7, "other": "keep"}},
 "refresh_cpu_later": {"pending": 7, "message_id": 7,
                       "model": "AMD EPYC synthetic",
                       "os_version": "Debian 13", "detail": INST,
                       "ip": "203.0.113.10", "state": {"_cpu_pending_msg": 7},
                       "idx": 0, "lang": "zh",
                       "domains": ["example.com"],
                       "password_present": True},
 "detail_callback": {"data": "i:detail:0", "inst": INST, "lang": "zh",
                     "pair": {"detail": INST, "ip": "203.0.113.10"},
                     "domain": ["example.com"], "cpu_cached": False,
                     "host": "203.0.113.10", "os_cached": "Debian 13",
                     "password_present": True, "message_id": 7},
 "action_callback": {"data": "i:action:terminate:0", "inst": INST,
                     "lang": "zh", "dispatch_handled": True},
 "confirm_callback": {"data": "confirm:terminate:0", "inst": INST,
                      "lang": "zh", "extra_handled": True,
                      "validate": True, "confirmed_id": INST["id"]},
 "cancel_callback": {"lang": "zh"},
 "unknown_command": {"lang": "zh"},
 "error_handler": {"error": "boom", "chat": {"id": 42},
                   "message": {"id": 7}, "lang": "zh",
                   "notify_error": False},
}
VARIANTS = [
 {},
 {"lang": "en"}, {"lang": "fr"}, {"lang": None},
 {"id": ""}, {"id": None}, {"host": ""}, {"now": 0}, {"now": None},
 {"model": None}, {"model": ""}, {"model": "Intel synthetic"},
 {"tasks": {INST["id"]: {"model": "cached task"}}},
 {"tasks": {INST["id"]: True}},
 {"cooldown": {INST["id"]: {"until": 2000, "model": "cool model"}}},
 {"cooldown": {INST["id"]: {"until": 500}}},
 {"cooldown": 2000}, {"cached_model": "cached model"},
 {"error_stage": "detect"}, {"error_stage": "model"},
 {"error_stage": "os", "os_cached": "Ubuntu 24.04"},
 {"error_stage": "bad_request", "error": "message is not modified"},
 {"error_stage": "bad_request", "error": "message to edit not found"},
 {"error_stage": "bad_request", "error": "chat not found"},
 {"error_stage": "profile", "profile_error": "bad profile"},
 {"error_stage": "validate", "validate_error": "validate failed"},
 {"error_stage": "dispatch", "error": "dispatch failed"},
 {"error_stage": "other", "error": "other failed",
  "detail_error": "detail failed"},
 {"error_stage": "not_modified", "error": "not modified"},
 {"error_stage": "message_gone"},
 {"error": "query is too old"}, {"error": "message to edit not found"},
 {"notify_error": True}, {"chat": None}, {"message": None},
 {"state": {}}, {"state": None}, {"pending": 9}, {"pending": None},
 {"message_id": None}, {"message_id": 9},
 {"inst": None}, {"inst": INST2},
 {"inst": {"id": "ocid1.instance.oc1..synthetic9",
           "display_name": "a<b>&\"c\"", "state": "RUNNING"}},
 {"detail": None}, {"detail": INST2}, {"pair": None},
 {"pair": [INST2, "203.0.113.11"]},
 {"domain": []}, {"domains": [{"name": "example.org"}]},
 {"error_stage": "domain"}, {"error_stage": "ip"},
 {"cpu_cached": "AMD EPYC synthetic"},
 {"cpu_cached": {"model": "Intel synthetic"}},
 {"password_present": False}, {"idx": "2"}, {"idx": None},
 {"data": "i:detail:1"}, {"data": "i:action:start:0"},
 {"data": "i:action:stop:0"}, {"data": "i:action:restart:0"},
 {"data": "i:action:ip:0"}, {"data": "i:action:resize:0"},
 {"data": "i:action:bootbackup-del:0"},
 {"data": "i:action:unknown:0"}, {"data": "confirm:start:0"},
 {"data": "confirm:stop:0"}, {"data": "confirm:delvol:1:tail"},
 {"data": ""}, {"data": "x"},
 {"dispatch_handled": False}, {"extra_handled": False},
 {"validate": False}, {"validate": {"ok": False, "error": "no"}},
 {"confirmed_id": "ocid1.instance.oc1..other"},
 {"confirmed_id": ""}, {"tail": INST["id"]},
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
