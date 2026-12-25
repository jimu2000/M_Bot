#!/usr/bin/env python3
import json, pathlib
from batch9_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
C = []
def add(name, op, inp): C.append({"name": name, "op": op, "input": inp, "expected": dispatch(op, inp)})
R = "redact_sensitive_text"
for i, t in enumerate([
    "", None, "plain text no secrets",
    "id ocid1.instance.oc1.ap-fake-1.aaaaaaaafake1234 end",
    "ocid1.volume.oc1..fake9999",
    "ip 198.51.100.23 and 10.0.0.1 done",
    "token=fake-token-123", "Token: fake123", "api_key = 'fake-key-1'",
    'api-key="fake-key-2"', "apikey:fake3", "password=fake-pw, next",
    "passwd: fake-pw2}", "secret='fake-secret']", "bearer=fake-bearer",
    "BEARER: fake-upper", "x token = fake spaced y",
    "ocid1.instance.oc1.x.fake1234 ip 192.0.2.9 token=fake-t",
    "token=ocid1.instance.oc1.x.fake1234",
    "password=198.51.100.7",
    "no kv here token word only", "token=", "my_token=fake-sub", "xtoken=fake-sub2",
    "multi token=a1 secret=b2 password=c3",
    '{"token": "fake-json"}', "ip 999.999.999.999 shape",
    "ocid1. short", "trailing ocid1.instance.oc1.x.ab",
]):
    add(f"redact-{i}", R, {"text": t})
N = "normalize"
add("norm-empty", N, {"record": {}, "now": 1000})
add("norm-none", N, {"record": None, "now": 1000})
add("norm-falsy-kept", N, {"record": {"kind": "", "status": "", "detail": None, "label": "", "logs": None, "result": 0, "created_at": 0, "origin": "", "cancel_requested": True}, "now": 1000})
add("norm-partial", N, {"record": {"kind": "grab", "extra": 1}, "now": "2026-01-01"})
add("norm-full", N, {"record": {"kind": "k", "status": "running", "detail": "d", "label": "l", "logs": ["a"], "result": {"x": 1}, "created_at": 5, "origin": "bot", "cancel_requested": False, "grab_spec": {"a": 1}}, "now": 9})
P = "public_record"
add("pub-none", P, {"record": None})
add("pub-empty", P, {"record": {}})
add("pub-grab-spec", P, {"record": {"id": 1, "grab_spec": {"secret": "x"}, "detail": "token=fake-1 ip 198.51.100.2", "logs": ["ocid1.instance.oc1.x.fake1234", 42, None]}})
add("pub-no-detail", P, {"record": {"id": 2, "detail": 5, "logs": "notalist"}})
add("pub-clean", P, {"record": {"detail": "hello", "logs": []}})
G = "grab_success_to_dict"
add("grab-to-full", G, {"result": {"instance_id": "fake-id", "attempts": 3, "releases": 1, "elapsed_seconds": 12.5, "cpu_model": "FakeCPU", "extra": 9}})
add("grab-to-missing", G, {"result": {"instance_id": "fake-id"}})
add("grab-to-none", G, {"result": None})
F = "grab_success_from_dict"
add("grab-from-full", F, {"data": {"instance_id": "fake-id", "attempts": 3, "releases": 1, "elapsed_seconds": 12.5, "cpu_model": "FakeCPU"}})
add("grab-from-empty", F, {"data": {}})
add("grab-from-falsy", F, {"data": {"instance_id": "", "attempts": 0, "releases": None, "elapsed_seconds": 0, "cpu_model": ""}})
add("grab-from-none", F, {"data": None})
S = "stamp"
add("stamp-basic", S, {"message": "hello", "time_text": "12:00:00"})
add("stamp-empty", S, {"message": "", "time_text": "2026-01-01 00:00"})
(HERE / "fixtures.json").write_text(json.dumps(C, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(C), "fixtures")
