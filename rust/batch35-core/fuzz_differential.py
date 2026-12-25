#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch35_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch35-core"
random.seed(35)
OPS = ["parse_tftp_node", "volume_quota", "backups_by_source",
       "delete_safety", "delete_guard", "is_orphan_volume",
       "orphan_total_gb", "infer_arch", "efi_commands", "diskless_plan"]
IPS = ["203.0.113.7", "2001:db8::1", "::", "fe80::1%eth0", "010.0.0.1",
       "999.1.1.1", "1::2::3", "example.com", "", None,
       "::ffff:203.0.113.1", "1:2:3:4:5:6:7:8", "12345::"]
STATES = ["AVAILABLE", "CREATING", "TERMINATED", None]


def backup(i):
    return {"id": f"bk-{i}",
            "display-name": random.choice([f"备份{i}", "", None]),
            "boot-volume-id": random.choice(["vol-1", "vol-2", None]),
            "lifecycle-state": random.choice(STATES),
            "size-in-gbs": random.choice([47, 50, None, 47.5])}


def gen(op):
    if op == "parse_tftp_node":
        return {"raw": random.choice(IPS)}
    if op == "volume_quota":
        vals = [0, 47, 141, 200, 250, 47.5, None, True]
        return {"used": random.choice(vals),
                "needed": random.choice(vals)}
    if op in ("backups_by_source", "delete_safety"):
        return {"backups": [backup(i) for i in range(random.randint(0, 3))],
                "volume_id": random.choice(["vol-1", "vol-2", None])}
    if op == "delete_guard":
        return {"confirm": random.choice([True, False, None, 1]),
                "allow_source": random.choice([True, False, None]),
                "is_source": random.choice([True, False, None]),
                "warning": random.choice(["", "W", None])}
    if op == "is_orphan_volume":
        return {"detail": {"id": random.choice(["vol-1", None, ""]),
                           "source-details": random.choice([
                               {"type": "bootVolumeBackup"},
                               {"type": "image"}, None, {}])},
                "attached_ids": random.choice(
                    [[], ["vol-1"], ["vol-2"], None])}
    if op == "orphan_total_gb":
        return {"orphans": [backup(i)
                            for i in range(random.randint(0, 3))]}
    if op == "infer_arch":
        return {"arch": random.choice(
                    ["amd", "x86_64", "arm64", "aarch64", "", None,
                     "sparc", " AMD "]),
                "shape": random.choice(
                    ["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro",
                     "VM.Custom", None, ""])}
    if op == "efi_commands":
        return {"arch": random.choice(["amd64", "arm64", None, ""]),
                "shape": random.choice(
                    ["VM.Standard.A1.Flex", "VM.Standard.E4.Flex", None]),
                "tftp_server": random.choice(
                    ["203.0.113.7", "2001:db8::7", None, ""])}
    return {"detail": {"display-name": random.choice(["inst-a", "", None]),
                       "lifecycle-state": random.choice(
                           ["RUNNING", "STOPPED", None])},
            "instance_id": "inst-1",
            "has_boot": random.choice([True, False, None]),
            "backups": [backup(i) for i in range(random.randint(0, 3))]}


fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        want = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op, "input": inp},
                               ensure_ascii=False))
        total += 1
        try:
            got = json.loads(p.stdout).get("result")
        except Exception:
            got = None
        if p.returncode != 0 or got != want:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "want", want)
print(f"fuzz {total - fails}/{total} passed")
sys.exit(1 if fails else 0)
