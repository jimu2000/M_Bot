#!/usr/bin/env python3
"""Differential: Rust binary vs reference.py, >=30 cases."""
import json, subprocess, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reference import decide
BIN = os.environ.get("BIN", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         "..", "target", "release", "backup-retention"))

def B(i, t=None, state="AVAILABLE", bt="FULL", epoch=None):
    b = {"id": f"b{i}", "display-name": f"bk{i}", "lifecycle-state": state,
         "time-created": t or f"2026-01-{i+1:02d}T00:00:00Z", "type": bt}
    if epoch is not None:
        b["created_epoch"] = epoch
    return b

def C(backups, **kw):
    d = {"schema_version": 1, "paid": False, "backup_type": "FULL", "backups": backups}
    d.update(kw); return d

CASES = [
    C([]), C([B(0)]), C([B(i) for i in range(4)]), C([B(i) for i in range(5)]),
    C([B(i) for i in range(6)]), C([B(i) for i in range(9)]),
    C([B(i) for i in range(5)], paid=True), C([B(i) for i in range(9)], paid=True),
    C([], paid=True), C([B(i) for i in range(5)], backup_type="INCREMENTAL"),
    C([B(i) for i in range(4)], backup_type="INCREMENTAL"),
    C([B(i) for i in range(5)], backup_type="incremental"),
    C([B(i) for i in range(5)], backup_type="full"),
    C([B(4), B(2), B(0), B(3), B(1)]),  # unsorted -> oldest b0
    C([B(i, state="TERMINATED") for i in range(5)]),
    C([B(i) for i in range(4)] + [B(9, state="TERMINATING")]),
    C([B(i) for i in range(4)] + [B(9, state="FAULTY")]),
    C([B(i) for i in range(4)] + [B(9, state="CREATING")]),
    C([B(i) for i in range(4)] + [B(9, state=None)]),
    C([B(i) for i in range(4)] + [B(9, state="terminated")]),  # lowercase counts
    C([], limit=0), C([B(0)], limit=0), C([B(i) for i in range(3)], limit=3),
    C([B(i) for i in range(2)], limit=3), C([B(i) for i in range(5)], limit=10),
    C([dict(B(0), **{"time-created": None})] + [B(i) for i in range(1, 5)]),
    C([B(0, t="2026-01-01T00:00:00Z"), B(1, t="2026-01-01T00:00:00Z")]
      + [B(i) for i in range(2, 5)]),  # tie keeps input order
    # retention
    C([B(i) for i in range(5)], retention={"keep_latest": 2}),
    C([B(i) for i in range(5)], retention={"keep_latest": 5}),
    C([B(i) for i in range(5)], retention={"keep_latest": 0}),
    C([B(i) for i in range(5)], retention={"keep_latest": 2, "protect_ids": ["b0"]}),
    C([B(i, epoch=i * 100) for i in range(5)], now_epoch=1000,
      retention={"max_age_seconds": 600}),
    C([B(i, epoch=i * 100) for i in range(5)], now_epoch=1000,
      retention={"max_age_seconds": 1000}),  # exactly equal not deleted
    C([B(i, epoch=i * 100) for i in range(5)], now_epoch=1000,
      retention={"keep_latest": 4, "max_age_seconds": 550}),
    C([B(0), B(1, bt="INCREMENTAL"), B(2), B(3), B(4)],
      retention={"keep_latest": 2}),  # chain risk blocks b0,b1
    C([B(i) for i in range(5)] + [B(9, state="TERMINATED")],
      retention={"keep_latest": 1}),
    C([B(0)], retention={"keep_latest": 0}),  # newest protected
    C([B(i) for i in range(5)], paid=True, retention={"keep_latest": 1}),
]
ERR_CASES = [
    {"schema_version": 2, "backup_type": "FULL", "backups": []},
    C([], backup_type="PARTIAL"), C([], backup_type=""),
    {"schema_version": 1, "backups": []},
    C([], limit=-1), C([], retention={"keep_latest": -1}),
    C([], retention={"max_age_seconds": 10}),  # no now_epoch
]

def run_rust(inp):
    p = subprocess.run([BIN], input=json.dumps(inp), capture_output=True, text=True)
    return p.returncode, json.loads(p.stdout)

def main():
    ok = 0
    for i, c in enumerate(CASES):
        rc, got = run_rust(c)
        want = decide(c)
        assert rc == 0 and got == want, f"case {i}: rc={rc}\n got={got}\nwant={want}"
        ok += 1
    for i, c in enumerate(ERR_CASES):
        rc, got = run_rust(c)
        assert rc == 2 and got["ok"] is False and got["error"], f"err {i}: {rc} {got}"
        ok += 1
    print(f"differential {ok}/{ok} passed ({len(CASES)} decision + {len(ERR_CASES)} error)")

if __name__ == "__main__":
    main()
