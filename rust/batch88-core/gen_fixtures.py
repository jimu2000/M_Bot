#!/usr/bin/env python3
import copy, json, pathlib
from batch88_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](copy.deepcopy(inp))})

INSTANCES = [
    {"id": "inst-1", "name": "甲机", "state": "RUNNING",
     "shape": "VM.Standard.A1.Flex", "ocpus": 2, "memory": 12,
     "ip": "203.0.113.20", "vnic_id": "vnic-1",
     "ipv6s": [{"id": "v6-1", "address": "2001:db8::1"}]},
    {"id": "inst-2", "name": "乙机", "state": "STOPPED",
     "shape": "VM.Standard.E2.1.Micro", "ip": "203.0.113.21"},
    {"id": "inst-3", "name": "丙机", "state": "RUNNING",
     "shape": "VM.Standard.A1.Flex", "has_vnic": False}]
VOLUMES = [
    {"id": "vol-1", "name": "boot-a", "size": 47, "state": "AVAILABLE",
     "ad": "AD-1", "created": "2026-12-01T10:00:00"},
    {"id": "vol-2", "name": "boot-b", "size": 100, "state": "TERMINATED"},
    {"id": "vol-3", "name": "orphan", "size": 50, "state": "AVAILABLE"}]
BACKUPS = [
    {"id": "bak-1", "name": "备份甲", "size": 47, "state": "AVAILABLE",
     "time_created": "2026-12-20T08:30:00"},
    {"id": "bak-2", "name": "备份乙", "size": 47, "state": "CREATING",
     "time_created": "2026-12-21T09:00:00"}]
BASE = {
    "profiles": ["DEFAULT", "B"], "counts": {"DEFAULT": 2, "B": 1},
    "labels": {"DEFAULT": "主账号", "B": "备用账号"},
    "profile": "DEFAULT", "current": "DEFAULT",
    "current_profile": "DEFAULT", "current_region": "ap-singapore-1",
    "home": "ap-singapore-1", "home_region": "ap-singapore-1",
    "region": "ap-singapore-1",
    "regions": [{"code": "ap-singapore-1", "name": "新加坡"},
                {"code": "us-ashburn-1", "name": "阿什本"}],
    "results": {"DEFAULT": {"name": "租户甲",
                            "home_region": "ap-singapore-1",
                            "description": "主租户", "total": 3,
                            "running": 2},
                "B": {"name": "租户乙", "home_region": "us-ashburn-1"}},
    "tasks": [{"id": "t1", "kind": "grab", "label": "抢机甲",
               "status": "running"},
              {"id": "t2", "kind": "change-ip", "label": "换IP乙",
               "status": "pending"},
              {"id": "t3", "kind": "dd", "label": "DD丙",
               "status": "done"}],
    "task": {"id": "t2", "kind": "change-ip", "label": "换IP乙",
             "status": "running"},
    "data": "t:filter:running", "filter": "running",
    "chat": 1001, "query": True, "idx": 0, "inst": INSTANCES[0],
    "instances": INSTANCES, "current_ip": "203.0.113.20",
    "segments": ["203.0.113.", "198.51.100.", "192.0.2."],
    "prefix": "203.0.113.",
    "reserved": [{"id": "rip-1", "address": "203.0.113.30",
                  "state": "AVAILABLE"},
                 {"id": "rip-2", "address": "203.0.113.31",
                  "state": "AVAILABLE", "instance_id": "inst-1"}],
    "ips": {"inst-1": "203.0.113.20"},
    "result": {"ip": "203.0.113.40"},
    "entries": [{"id": "rip-1", "address": "203.0.113.30"}],
    "targets": [{"name": "甲机", "vnic_id": "vnic-1",
                 "instance_id": "inst-1",
                 "public_ip": "203.0.113.20"}],
    "target": {"name": "甲机", "vnic_id": "vnic-1",
               "instance_id": "inst-1", "public_ip": "203.0.113.20"},
    "host": "203.0.113.20", "created": {"address": "2001:db8::2"},
    "address": "2001:db8::2", "report": {"ok": True,
                                         "address": "2001:db8::2"},
    "volumes": VOLUMES, "vol": VOLUMES[0],
    "orphans": [VOLUMES[2]], "total": 197,
    "backups": BACKUPS, "backup": BACKUPS[0],
    "quota": {"count": 2, "limit": 5, "full": False},
    "paid": False, "attachment": {"id": "att-1", "volume_id": "vol-1"},
    "oldest": BACKUPS[1], "selected": [0], "title": "🗑️ 甲机 的备份：",
    "token_present": True, "name": "甲机", "root": "/srv/mbot",
    "cancelled": True, "duplicate": False,
}
OVERRIDES = [
    {}, {"data": "t:filter:all"}, {"data": "t:filter:done"},
    {"data": "t:filter:failed"}, {"data": "t:filter:bad"},
    {"data": "t:cancel:t2"}, {"cancelled": False},
    {"progress": True}, {"task": {"id": "t1", "kind": "grab",
                                  "label": "抢机甲"}},
    {"data": "p:switch:B"}, {"data": "p:switch:DEFAULT"},
    {"regions": [{"code": "ap-singapore-1", "name": "新加坡"}]},
    {"regions": []}, {"duplicate": True},
    {"error_stage": "value", "error_text": "配置错误"},
    {"set_error": "写入失败"}, {"data": "p:region:B:us-ashburn-1"},
    {"data": "p:region:B:eu-frankfurt-1"}, {"data": "p:region:B"},
    {"current_region": "us-ashburn-1"}, {"reload_error": "重载失败"},
    {"query": False}, {"edit_error": True}, {"chat": None},
    {"profiles": []}, {"results": {"DEFAULT": None, "B": {"error": "超时"}}},
    {"errors": {"B": "查询超时"}},
    {"segments": []}, {"error_stage": "other", "error_text": "失败"},
    {"error_stage": "toggle", "error_text": "直连失败"},
    {"prefix": "203.0.113.0/24"}, {"prefix": "999.1"},
    {"prefix": ""}, {"prefix": "2001:db8::/32"},
    {"core_error": True}, {"data": "cip:1"}, {"data": "cip:9"},
    {"inst": None, "instances": []}, {"idx": 1}, {"idx": 9},
    {"reserved": []}, {"instances": []},
    {"data": "ip_delete:0"}, {"entries": []},
    {"data": "v6:create:0"}, {"data": "v6:delete:0"},
    {"targets": []}, {"host": None},
    {"report": {"ok": False, "error": "额度不足"}},
    {"inst": INSTANCES[1]}, {"inst": {"id": "x", "name": "丁机",
                                      "shape": "VM.Standard3.Flex"}},
    {"data": "r:4:24:0"}, {"data": "r:bad"},
    {"volumes": []}, {"vol": VOLUMES[1]}, {"vol": None, "volumes": []},
    {"data": "v:detail:0"}, {"data": "v:volsize:0:100"},
    {"data": "v:volsize:0:47"}, {"data": "v:volsize:bad"},
    {"paid": True}, {"quota": {"count": 5, "limit": 5, "full": True}},
    {"quota": {"count": 5, "limit": 5}, "oldest": None},
    {"backup": BACKUPS[1]}, {"backup": None, "backups": []},
    {"data": "bb:restore:0"}, {"data": "bb:delete:1"},
    {"attachment": None}, {"selected": []}, {"selected": [0, 1]},
    {"selected": [9]}, {"data": "ib:mst:1"}, {"data": "ib:mst:9"},
    {"data": "ib:mst:x"}, {"backups": []},
]
for op in OPS:
    for ov in OVERRIDES:
        inp = copy.deepcopy(BASE)
        inp.update(copy.deepcopy(ov))
        add(op, inp)
(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
