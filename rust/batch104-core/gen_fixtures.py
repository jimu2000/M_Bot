#!/usr/bin/env python3
import copy, json, pathlib
import batch104_pure_spec as spec
HERE = pathlib.Path(__file__).parent
INST = {"id": "ocid1.instance.oc1..synthetic1", "display_name": "ARM_1",
        "shape": "VM.Standard.A1.Flex", "state": "RUNNING",
        "public-ip": "203.0.113.10"}
INST2 = {"id": "ocid1.instance.oc1..synthetic2", "name": "AMD_1",
         "shape": "VM.Standard.E2.1.Micro", "state": "STOPPED",
         "public_ip": "203.0.113.11"}
HOGS = {INST["id"]: {"pid": 4242, "host": "203.0.113.10",
                     "started": "2026-12-25T20:00:00"}}
RECORD = {"pid": 4242, "host": "203.0.113.10",
          "started": "2026-12-25T20:00:00"}
TARGET = {"host": "203.0.113.10", "port": 22, "username": "root",
          "key_present": True, "source": "hosts"}
BASE = {
 "build_memhog_command": {"fraction": 0.25},
 "parse_hog_pid": {"output": "nohup: ignoring input\n4242\n"},
 "build_kill_command": {"pid": 4242},
 "parse_kill_output": {"output": "KILLED"},
 "build_drop_caches": {"sudo": False},
 "load_hogs": {"data": HOGS},
 "save_hogs": {"records": HOGS},
 "record_hog": {"records": {}, "id": INST["id"], "pid": 4242,
                "host": "203.0.113.10", "now": "2026-12-25T20:00:00"},
 "remove_hog": {"records": HOGS, "id": INST["id"]},
 "resolve_mem_target": {"public_ip": "203.0.113.10",
                        "hosts": [{"host": "203.0.113.10", "port": 2222,
                                   "username": "ubuntu",
                                   "key_path": "~/.ssh/synthetic.pem"}],
                        "defaults": {"port": 22, "username": "root",
                                     "key_present": True}},
 "start_hog": {"result": {"exit_status": 0, "stdout": "4242\n",
                          "stderr": ""}, "timeout": 30},
 "clear_hog": {"pid": 4242, "sudo": False,
               "kill_result": {"exit_status": 0, "stdout": "KILLED"},
               "drop_result": {"exit_status": 0, "stdout": ""},
               "timeout": 30},
 "mem_pick_keyboard": {"instances": [INST, INST2], "prefix": "mh",
                       "hogs": HOGS},
 "mem_confirm_keyboard": {"prefix": "mh", "idx": 0,
                          "text": "✅ 确认占用 25%"},
 "load_running_instances": {"instances": [INST, INST2]},
 "handle_memballoon": {"running": [INST, INST2], "hogs": HOGS},
 "memballoon_callback": {"data": "mh:pick:1", "inst": INST2,
                         "record": None},
 "memballoon_go": {"inst": INST2, "name": "AMD_1", "hogs": {},
                   "target": TARGET, "pid": 4243},
 "handle_memclear": {"running": [INST, INST2], "hogs": HOGS},
 "memclear_callback": {"data": "mc:pick:0", "inst": INST,
                       "record": RECORD},
 "memclear_go": {"inst": INST, "name": "ARM_1", "record": RECORD,
                 "target": TARGET,
                 "result": {"killed": True, "drop_ok": True,
                            "drop_output": ""},
                 "removed": True},
}
VARIANTS = [
 {},
 {"fraction": 0.5}, {"fraction": 0.1}, {"fraction": 1}, {"fraction": 0},
 {"fraction": "0.3"}, {"fraction": "bad"}, {"fraction": None},
 {"output": "4242"}, {"output": "  99 \n"}, {"output": "GONE"},
 {"output": ""}, {"output": "abc\n123\nxyz"}, {"output": "KILLED\n"},
 {"pid": "4242"}, {"pid": None}, {"pid": "x"}, {"pid": 0},
 {"sudo": True}, {"sudo": 1},
 {"data": None}, {"data": []}, {"data": {}}, {"error": "read failed"},
 {"records": None}, {"records": []}, {"id": "missing"}, {"id": ""},
 {"now": 1766664000}, {"now": None}, {"host": ""},
 {"public_ip": ""}, {"public_ip": "203.0.113.99"}, {"hosts": None},
 {"hosts": []},
 {"hosts": [{"host": "203.0.113.10", "key_present": True}]},
 {"hosts": [{"host": "203.0.113.10", "port": 0, "username": "",
             "key_path": "/root/.ssh/synthetic.pem"}]},
 {"defaults": {}}, {"defaults": {"user": "opc", "port": "2200"}},
 {"result": {"exit_status": 1, "stdout": "out", "stderr": "err"}},
 {"result": {"code": 2, "stdout": "", "stderr": ""}},
 {"result": {"exit_status": 0, "stdout": "no pid", "stderr": ""}},
 {"result": {"killed": False, "drop_ok": False, "drop_output": "denied"}},
 {"result": {"killed": True, "drop_success": True, "output": "ok"}},
 {"timeout": 5}, {"timeout": None}, {"timeout": 0},
 {"kill_result": {"stdout": "GONE"}},
 {"drop_result": {"exit_status": 1, "stderr": "permission denied"}},
 {"drop_result": None}, {"kill_result": "KILLED"},
 {"instances": []}, {"instances": [INST2]},
 {"instances": [{"id": "abcd1234", "state": "RUNNING"}]},
 {"prefix": "mc"}, {"prefix": ""}, {"idx": 3}, {"idx": "2"},
 {"text": ""}, {"hogs": {}},
 {"running": []}, {"running": [INST2]},
 {"data": "mh:go:0"}, {"data": "mc:go:0"}, {"data": "mh:pick:0"},
 {"data": "mc:pick:1"}, {"data": "mh:bad:0"}, {"data": ""},
 {"data": "mh:pick:x"}, {"inst": None}, {"record": RECORD},
 {"record": None}, {"record": {}},
 {"name": ""}, {"target": {"host": "203.0.113.10", "username": "ubuntu"}},
 {"target": {"error": "实例没有公网 IP"}},
 {"error_stage": "remote", "error": "ssh timeout"},
 {"error_stage": "other", "error": "resolve failed"},
 {"removed": False},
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
