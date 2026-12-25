#!/usr/bin/env python3
"""Random differential fuzz vs Python spec (synthetic fake data)."""
import json, pathlib, random, subprocess, sys
from batch8_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch8-core"
rng = random.Random(20261225)
WORDS = ["甲", "乙", "RUNNING", "STOPPED", "", None, 0, 47, 12.5, True]
def rv(): return rng.choice(WORDS)
def orphan(): return {"display-name": rv(), "id": rv(), "size-in-gbs": rng.choice([10, 47, 50.5, None])}
def case(op):
    if op == "format_preflight_text":
        return {"result": {"can_do": rng.random() < .5, "blockers": [rv() for _ in range(rng.randrange(3))],
                "warnings": [rv() for _ in range(rng.randrange(3))],
                "facts": {"instance_state": rv(), "has_boot_volume": rng.random() < .5,
                          "remaining_gb": rng.choice([None, 0, 59, 1.5]),
                          "is_backup_source": rng.random() < .5, "backup_count": rng.randrange(4)}}}
    if op == "format_orphan_list_text":
        return {"orphans": [orphan() for _ in range(rng.randrange(4))], "total_gb": rng.choice([0, 107, 60.5, None])}
    if op == "format_diskless_plan_text":
        return {"plan": {"message": rv(), "cost_note": rv(), "can_rebuild": rng.random() < .5,
                         "backups": [orphan() for _ in range(rng.randrange(3))]}}
    if op == "format_netboot_text":
        return {"guide": {"applies_when": rv(), "prerequisites": [rv() for _ in range(rng.randrange(3))],
                "console_steps": [{"text": rv(), "manual": rng.random() < .5} for _ in range(rng.randrange(3))],
                "efi_commands": [rv() for _ in range(rng.randrange(3))], "efi_arch_note": rv(),
                "tftp_available": rng.random() < .5, "tftp_server": rng.choice(["192.0.2.10", "", None]),
                "tftp_note": rv(), "menu_steps": [{"text": rv()} for _ in range(rng.randrange(3))],
                "dd_steps": [rv() for _ in range(rng.randrange(3))]}}
    if op == "format_console_text":
        return {"name": rv(), "console": {"connection-string": rng.choice(["ssh fake@console.example.com", "", None]),
                "lifecycle-state": rv(), "fingerprint": rv()}}
    return {"result": {"sftp": {"address_text": rng.choice(["sftp://fake@192.0.2.20/", "", None])},
            "sftp_url": rng.choice(["sftp://fake@192.0.2.21/", None]),
            "files": [{"name": rv(), "arch": rv(), "size": rng.randrange(100000)} for _ in range(rng.randrange(3))],
            "transfer": {"skipped": [rv() for _ in range(rng.randrange(3))]},
            "firewall": {"warnings": [rv() for _ in range(rng.randrange(3))]}}}
OPS = ["format_preflight_text", "format_orphan_list_text", "format_diskless_plan_text",
       "format_netboot_text", "format_console_text", "format_sftp_rescue_text"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = case(op); total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], input=json.dumps({"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False),
                           capture_output=True, text=True, timeout=30)
        try: got = json.loads(p.stdout).get("result")
        except Exception: got = None
        if p.returncode != 0 or got != expected:
            fails += 1; print("FAIL", op, inp, "got", got, "want", expected)
print(f"fuzz {total - fails}/{total} matched")
sys.exit(1 if fails else 0)
