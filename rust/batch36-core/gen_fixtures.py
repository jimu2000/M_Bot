#!/usr/bin/env python3
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch36_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

for i, target in enumerate(["7J13", "", ["7J13", "7J13", ""], [None, 0, "x"],
                            [], None, 7, True, ["a", ["b"]]]):
    add(f"targets-{i}", "normalize_targets", {"target": target})

for i, (lo, hi) in enumerate([(20, 30), (30, 20), (25, 25), (None, 30),
                              (20, None), (0, 30), (20, 0), (10.5, 20.5),
                              (1, 2), (None, None)]):
    add(f"delay-{i}", "delay_range", {"min_delay": lo, "max_delay": hi})

for i, (rid, rc, assign) in enumerate([
        (None, None, True), (None, None, False), ("rsv-1", None, True),
        (None, True, True), ("", False, True), (None, None, None),
        (None, None, "yes")]):
    add(f"assign-{i}", "assign_public_decision",
        {"reserved_id": rid, "reserved_create": rc, "assign": assign})

NOW = 1798156800  # 2026-12-25T00:00:00Z
def inst(i, state, created):
    return {"id": i, "lifecycle-state": state, "time-created": created}

add("existing-newest", "find_existing", {"now_epoch": NOW, "items": [
    inst("inst-old", "RUNNING", "2026-12-24T23:50:00Z"),
    inst("inst-new", "PROVISIONING", "2026-12-25T00:00:00Z")]})
add("existing-edge-900", "find_existing", {"now_epoch": NOW + 900, "items": [
    inst("inst-a", "RUNNING", "2026-12-25T00:00:00Z")]})
add("existing-edge-901", "find_existing", {"now_epoch": NOW + 901, "items": [
    inst("inst-a", "RUNNING", "2026-12-25T00:00:00Z")]})
add("existing-future", "find_existing", {"now_epoch": NOW - 1, "items": [
    inst("inst-a", "RUNNING", "2026-12-25T00:00:00Z")]})
add("existing-unparseable-wins", "find_existing",
    {"now_epoch": NOW, "items": [
        inst("inst-a", "RUNNING", "2026-12-25T00:00:00Z"),
        inst("inst-b", "STARTING", "not-a-time")]})
add("existing-two-unparseable", "find_existing",
    {"now_epoch": NOW, "items": [
        inst("inst-a", "RUNNING", None),
        inst("inst-b", "RUNNING", "garbage")]})
add("existing-states", "find_existing", {"now_epoch": NOW, "items": [
    inst("inst-stop", "STOPPED", "2026-12-25T00:00:00Z"),
    inst("inst-term", "TERMINATED", "2026-12-25T00:00:00Z"),
    inst("inst-blank", "", "2026-12-24T23:59:00Z"),
    inst("inst-lower", "running", "2026-12-24T23:58:00Z")]})
add("existing-offset", "find_existing", {"now_epoch": NOW, "items": [
    inst("inst-a", "RUNNING", "2026-12-25T08:00:00+08:00")]})
add("existing-naive", "find_existing", {"now_epoch": NOW, "items": [
    inst("inst-a", "RUNNING", "2026-12-25T00:00:00")]})
add("existing-fraction", "find_existing", {"now_epoch": NOW, "items": [
    inst("inst-a", "RUNNING", "2026-12-24T23:59:59.500000Z")]})
add("existing-no-id", "find_existing", {"now_epoch": NOW, "items": [
    {"lifecycle-state": "RUNNING", "time-created": "2026-12-25T00:00:00Z"},
    inst("", "RUNNING", "2026-12-25T00:00:00Z")]})
add("existing-empty", "find_existing", {"now_epoch": NOW, "items": []})
add("existing-null-items", "find_existing",
    {"now_epoch": NOW, "items": None})
add("existing-bad-date", "find_existing", {"now_epoch": NOW, "items": [
    inst("inst-a", "RUNNING", "2026-02-30T00:00:00Z")]})
add("existing-leap", "find_existing", {"now_epoch": NOW, "items": [
    inst("inst-a", "RUNNING", "2024-02-29T00:00:00Z"),
    inst("inst-b", "RUNNING", "2026-12-25T00:00:00Z")]})

BASE = {"compartment_id": "comp-1", "availability_domain": "AD-1",
        "shape": "VM.Standard.A1.Flex", "image_id": "img-1",
        "subnet_id": "sub-1", "assign_public_ip": True,
        "display_name": "inst-a"}
add("launch-full", "grabber_launch_args", {"cfg": {
    **BASE, "ssh_keys_file": "/tmp/key.pub", "ocpus": 2, "memory_gb": 12,
    "boot_volume_size_gb": 47, "assign_ipv6": True,
    "user_data_file": "/tmp/user-data.sh"}})
add("launch-minimal", "grabber_launch_args", {"cfg": BASE})
add("launch-e2", "grabber_launch_args", {"cfg": {
    **BASE, "shape": "VM.Standard.E2.1.Micro", "assign_public_ip": False,
    "ocpus": 1, "memory_gb": 1}})
add("launch-flex-no-memory", "grabber_launch_args", {"cfg": {
    **BASE, "ocpus": 2}})
add("launch-boot-zero", "grabber_launch_args", {"cfg": {
    **BASE, "boot_volume_size_gb": 0}})
add("launch-empty-cfg", "grabber_launch_args", {"cfg": {}})
add("launch-null-cfg", "grabber_launch_args", {"cfg": None})

for i, (shape, oc, mem, boot) in enumerate([
        ("VM.Standard.E2.1.Micro", None, None, None),
        ("VM.Standard.A1.Flex", 2, 12, 47),
        ("VM.Standard.A1.Flex", None, None, None),
        ("VM.Standard.A1.Flex", 0, 0, 0),
        ("VM.Standard.E4.Flex", 2, 12, 47),
        (None, 2, 12, 47),
        ("VM.Standard.A1.Flex", 4, 24, 100)]):
    add(f"checks-{i}", "quota_checks",
        {"shape": shape, "ocpus": oc, "memory": mem, "boot_size": boot})

A1 = "VM.Standard.A1.Flex"
add("verify-ok", "verify_quota", {"shape": A1, "checks_results": [
    {"kind": "limits", "limit_name": "standard-a1-core-count", "need": 2,
     "unit": "核", "avail": 2, "used": 2},
    {"kind": "limits", "limit_name": "standard-a1-memory-count", "need": 12,
     "unit": "GB", "avail": 12, "used": 12},
    {"kind": "storage", "limit_name": "boot-volume-gb", "need": 47,
     "unit": "GB", "used_gb": 141, "limit_gb": 200}]})
add("verify-core-short", "verify_quota", {"shape": A1, "checks_results": [
    {"kind": "limits", "limit_name": "standard-a1-core-count", "need": 2,
     "unit": "核", "avail": 1, "used": 3}]})
add("verify-storage-short", "verify_quota", {"shape": A1, "checks_results": [
    {"kind": "limits", "limit_name": "standard-a1-core-count", "need": 1,
     "unit": "核", "avail": 3, "used": 1},
    {"kind": "storage", "limit_name": "boot-volume-gb", "need": 47,
     "unit": "GB", "used_gb": 180, "limit_gb": 200}]})
add("verify-storage-error", "verify_quota", {"shape": A1, "checks_results": [
    {"kind": "storage", "need": 47, "error": "boom"}]})
add("verify-limits-error", "verify_quota", {"shape": A1, "checks_results": [
    {"kind": "limits", "limit_name": "standard-a1-core-count",
     "error": "denied"}]})
add("verify-unlisted", "verify_quota",
    {"shape": "VM.Standard.E4.Flex", "checks_results": []})
add("verify-null-shape", "verify_quota",
    {"shape": None, "checks_results": []})
add("verify-empty-results", "verify_quota",
    {"shape": A1, "checks_results": []})
add("verify-avail-null", "verify_quota", {"shape": A1, "checks_results": [
    {"kind": "limits", "limit_name": "standard-a1-core-count", "need": 1,
     "unit": "核", "avail": None, "used": 4}]})
add("verify-storage-float", "verify_quota", {"shape": A1, "checks_results": [
    {"kind": "storage", "need": 47, "used_gb": 141.5, "limit_gb": 200}]})

for i, (a, s) in enumerate([(100, 3600), (None, None), (0, 0), (-1, -5),
                            ("inf", 60), (10, "inf"), (1, 1.5),
                            (True, False)]):
    add(f"caps-{i}", "normalize_caps",
        {"max_attempts": a, "max_seconds": s})

add("constants", "grabber_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
