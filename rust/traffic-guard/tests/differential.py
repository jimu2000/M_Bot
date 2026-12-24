#!/usr/bin/env python3
"""Differential test: Rust binary vs Python reference (reference.py,
transcribed from oracle_traffic_guard.py v3.9). Same input in,
same decision out. Usage: differential.py [path-to-traffic-guard]
"""
import json
import subprocess
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from reference import decide  # noqa: E402

GIB = 1024 ** 3
STAGES = [
    {"limit_gb": 100.0, "title": "100GB stage", "sound": "minuet"},
    {"limit_gb": 50.0, "title": "50GB stage", "sound": "telegraph"},
    {"limit_gb": 20.0, "title": "20GB stage", "sound": "chime"},
    {"limit_gb": 5.0, "title": "5GB stage", "sound": "glass"},
]


def base(**kw):
    inp = {
        "schema_version": 1,
        "monthly_tx_bytes": 0,
        "monthly_limit_gb": 200.0,
        "over_limit_mode": 0,
        "rate_limit": "1600kbit",
        "vnstat_ok": True,
        "vnstat_no_data_streak": 0,
        "vnstat_no_data_escalate_after": 6,
        "chain_ok": True,
        "circuit_broken": False,
        "circuit_broken_v6": False,
        "rate_limited": False,
        "current_month": "2026-12",
        "last_month": "2026-12",
        "notified_stages": [],
        "stages": STAGES,
    }
    inp.update(kw)
    return inp


CASES = [
    ("zero traffic", base()),
    ("below first stage 4.9GiB", base(monthly_tx_bytes=int(4.9 * GIB))),
    ("exactly 5GiB stage", base(monthly_tx_bytes=5 * GIB)),
    ("7GiB first stage only", base(monthly_tx_bytes=7 * GIB)),
    ("25GiB picks 20 stage (list order)", base(monthly_tx_bytes=25 * GIB)),
    ("60GiB picks 50 stage", base(monthly_tx_bytes=60 * GIB)),
    ("150GiB picks 100 stage", base(monthly_tx_bytes=150 * GIB)),
    ("stage already notified, next fires",
     base(monthly_tx_bytes=150 * GIB, notified_stages=[100.0])),
    ("all stages notified",
     base(monthly_tx_bytes=150 * GIB,
          notified_stages=[100.0, 50.0, 20.0, 5.0])),
    ("just below limit 199.99GiB", base(monthly_tx_bytes=int(199.99 * GIB))),
    ("exactly at limit trips", base(monthly_tx_bytes=200 * GIB)),
    ("over limit trips mode0", base(monthly_tx_bytes=250 * GIB)),
    ("over limit chain unavailable",
     base(monthly_tx_bytes=250 * GIB, chain_ok=False)),
    ("over limit already broken v4",
     base(monthly_tx_bytes=250 * GIB, circuit_broken=True)),
    ("over limit already broken v6 only",
     base(monthly_tx_bytes=250 * GIB, circuit_broken_v6=True)),
    ("over limit mode1 rate-limit",
     base(monthly_tx_bytes=250 * GIB, over_limit_mode=1)),
    ("over limit mode1 already limited",
     base(monthly_tx_bytes=250 * GIB, over_limit_mode=1, rate_limited=True)),
    ("over limit mode2 notify only",
     base(monthly_tx_bytes=250 * GIB, over_limit_mode=2)),
    ("over limit unknown mode 7 notify only",
     base(monthly_tx_bytes=250 * GIB, over_limit_mode=7)),
    ("vnstat down first alert, no trip despite bytes",
     base(monthly_tx_bytes=250 * GIB, vnstat_ok=False)),
    ("vnstat down streak 2 quiet",
     base(vnstat_ok=False, vnstat_no_data_streak=1)),
    ("vnstat down streak 6 escalate",
     base(vnstat_ok=False, vnstat_no_data_streak=5)),
    ("vnstat down streak 12 escalate",
     base(vnstat_ok=False, vnstat_no_data_streak=11)),
    ("vnstat recovered streak resets",
     base(monthly_tx_bytes=10 * GIB, vnstat_no_data_streak=5)),
    ("month rollover resets stages+streak",
     base(monthly_tx_bytes=60 * GIB, last_month="2026-11",
          notified_stages=[100.0, 50.0, 20.0, 5.0],
          vnstat_ok=False, vnstat_no_data_streak=5)),
    ("month rollover healthy re-alerts stage",
     base(monthly_tx_bytes=60 * GIB, last_month="2026-11",
          notified_stages=[50.0])),
    ("last_month null treated as rollover",
     base(monthly_tx_bytes=60 * GIB, last_month=None,
          notified_stages=[50.0])),
    ("custom limit 10GiB trips at 10",
     base(monthly_tx_bytes=10 * GIB, monthly_limit_gb=10.0)),
    ("rate 800kbit valid",
     base(monthly_tx_bytes=250 * GIB, over_limit_mode=1,
          rate_limit="800kbit")),
    ("rate 5mbit valid",
     base(monthly_tx_bytes=250 * GIB, over_limit_mode=1, rate_limit="5mbit")),
    ("rate 1gbit valid",
     base(monthly_tx_bytes=250 * GIB, over_limit_mode=1, rate_limit="1gbit")),
    ("rate garbage falls back",
     base(monthly_tx_bytes=250 * GIB, over_limit_mode=1,
          rate_limit="1600kbit; rm -rf /")),
    ("rate empty falls back",
     base(monthly_tx_bytes=250 * GIB, over_limit_mode=1, rate_limit="")),
    ("rate float falls back",
     base(monthly_tx_bytes=250 * GIB, over_limit_mode=1,
          rate_limit="1.6mbit")),
    ("huge traffic 10TiB", base(monthly_tx_bytes=10 * 1024 * GIB)),
    ("no stages configured", base(monthly_tx_bytes=60 * GIB, stages=[])),
    ("custom escalate_after=3",
     base(vnstat_ok=False, vnstat_no_data_streak=2,
          vnstat_no_data_escalate_after=3)),
]

ERROR_CASES = [
    ("not json", "{oops"),
    ("empty stdin", ""),
    ("wrong schema version", json.dumps(base(schema_version=2))),
    ("missing schema version",
     json.dumps({k: v for k, v in base().items() if k != "schema_version"})),
    ("negative bytes", json.dumps(base(monthly_tx_bytes=-1))),
    ("missing current_month",
     json.dumps({k: v for k, v in base().items() if k != "current_month"})),
    ("bytes as string", json.dumps(base(monthly_tx_bytes="250"))),
    ("top-level array", "[1,2,3]"),
]


def run_binary(binary, payload_text):
    proc = subprocess.run([binary], input=payload_text, capture_output=True,
                          text=True, timeout=10)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else "target/release/traffic-guard"
    failures = []
    for name, inp in CASES:
        expected = decide(inp)
        rc, out, err = run_binary(binary, json.dumps(inp))
        if rc != 0:
            failures.append(f"{name}: exit {rc} err={err} out={out}")
            continue
        got = json.loads(out)
        checks = {
            "ok": got.get("ok") is True,
            "schema_version": got.get("schema_version") == 1,
            "monthly_tx_gb": abs(got["monthly_tx_gb"]
                                 - expected["monthly_tx_gb"]) < 1e-9,
            "over_limit": got["over_limit"] == expected["over_limit"],
            "action": got["action"] == expected["action"],
            "safe_rate_limit": (got["safe_rate_limit"]
                                == expected["safe_rate_limit"]),
            "vnstat.alert": got["vnstat"]["alert"] == expected["vnstat_alert"],
            "vnstat.streak": (got["vnstat"]["no_data_streak"]
                              == expected["vnstat_streak"]),
            "vnstat.skip": (got["vnstat"]["skip_over_limit"]
                            == expected["skip_over_limit"]),
            "stage_alert": ((got["stage_alert"] or {}).get("limit_gb")
                            == expected["stage_alert_limit"]),
            "state.notified": (got["state"]["notified_stages"]
                               == expected["notified_stages"]),
            "state.last_month": got["state"]["last_month"] == inp["current_month"],
        }
        bad = [k for k, v in checks.items() if not v]
        if bad:
            failures.append(f"{name}: mismatch {bad}\n  expected={expected}\n  got={got}")
    for name, payload in ERROR_CASES:
        rc, out, err = run_binary(binary, payload)
        try:
            got = json.loads(out)
        except Exception:
            got = {}
        if rc == 0 or got.get("ok") is not False or not got.get("error"):
            failures.append(
                f"error-case {name}: rc={rc} out={out} err={err}")
    total = len(CASES) + len(ERROR_CASES)
    print(f"differential: {total - len(failures)}/{total} passed "
          f"({len(CASES)} decision + {len(ERROR_CASES)} error cases)")
    for f in failures:
        print("FAIL:", f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
