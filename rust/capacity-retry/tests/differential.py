#!/usr/bin/env python3
"""Differential test: Rust binary vs Python reference (reference.py,
transcribed from oci/grabber.py + oci/quota.py). Same input in, same
decision out. Usage: differential.py [path-to-capacity-retry]"""
import json
import subprocess
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from reference import decide  # noqa: E402

E2, A1 = "VM.Standard.E2.1.Micro", "VM.Standard.A1.Flex"


def base(**kw):
    inp = {"schema_version": 1, "outcome": "capacity", "attempts": 1,
           "shape": E2}
    inp.update(kw)
    return inp


CASES = [
    # retry / backoff
    ("capacity default wait 25", base()),
    ("capacity jitter +1 -> 30", base(jitter_fraction=1)),
    ("capacity jitter -1 -> 20", base(jitter_fraction=-1)),
    ("capacity jitter 0.5 -> 27.5", base(jitter_fraction=0.5)),
    ("capacity custom range 20-50 mid", base(min_delay=20, max_delay=50)),
    ("capacity custom range jitter -1 -> 20",
     base(min_delay=20, max_delay=50, jitter_fraction=-1)),
    ("capacity custom range jitter +1 -> 50",
     base(min_delay=20, max_delay=50, jitter_fraction=1)),
    ("capacity equal range 30-30", base(min_delay=30, max_delay=30)),
    ("capacity only min_delay ignored (defaults)", base(min_delay=100)),
    ("capacity zero min_delay ignored", base(min_delay=0, max_delay=50)),
    ("capacity resets backoff+transient",
     base(backoff_seconds=480, quota_transient=2)),
    ("rate limited 60->120", base(outcome="rate_limited")),
    ("rate limited 120->240",
     base(outcome="rate_limited", backoff_seconds=120)),
    ("rate limited 480->600 cap",
     base(outcome="rate_limited", backoff_seconds=480)),
    ("rate limited 600 stays 600",
     base(outcome="rate_limited", backoff_seconds=600)),
    ("rate limited resets transient",
     base(outcome="rate_limited", quota_transient=2)),
    ("quota transient 0->1 verify ok",
     base(outcome="quota_exceeded", quota_verify_ok=True)),
    ("quota transient 2->3 verify ok, backoff kept",
     base(outcome="quota_exceeded", quota_verify_ok=True,
          quota_transient=2, backoff_seconds=240)),
    ("quota transient at max 3 stops",
     base(outcome="quota_exceeded", quota_verify_ok=True, quota_transient=3)),
    ("quota verify fail stops", base(outcome="quota_exceeded")),
    ("launched resets state",
     base(outcome="launched", backoff_seconds=600, quota_transient=3)),
    ("other error stops", base(outcome="other_error")),
    # loop caps / precheck
    ("precheck first attempt", base(outcome="precheck", attempts=0)),
    ("precheck cancelled", base(outcome="precheck", cancelled=True)),
    ("precheck cancelled beats timeout+attempts",
     base(outcome="precheck", cancelled=True, attempts=9999,
          elapsed_seconds=999999, max_attempts=1440,
          max_total_seconds=12 * 3600)),
    ("precheck timeout at exactly 12h",
     base(outcome="precheck", elapsed_seconds=12 * 3600,
          max_total_seconds=12 * 3600)),
    ("precheck just under timeout",
     base(outcome="precheck", elapsed_seconds=12 * 3600 - 1,
          max_total_seconds=12 * 3600)),
    ("precheck timeout beats max attempts",
     base(outcome="precheck", attempts=1440, elapsed_seconds=12 * 3600,
          max_attempts=1440, max_total_seconds=12 * 3600)),
    ("precheck max attempts reached",
     base(outcome="precheck", attempts=1440, max_attempts=1440)),
    ("precheck attempt 1440 allowed",
     base(outcome="precheck", attempts=1439, max_attempts=1440)),
    ("precheck no caps (null) huge",
     base(outcome="precheck", attempts=99999, elapsed_seconds=9999999,
          max_attempts=None, max_total_seconds=None)),
    ("precheck default unlimited huge",
     base(outcome="precheck", attempts=99999, elapsed_seconds=9999999)),
    ("precheck zero caps unlimited",
     base(outcome="precheck", attempts=99999, elapsed_seconds=9999999,
          max_attempts=0, max_total_seconds=0)),
    ("precheck custom caps",
     base(outcome="precheck", attempts=5, max_attempts=5)),
    # spec selection
    ("spec E2 empty ok", base()),
    ("spec E2 one used ok", base(e2_count=1)),
    ("spec E2 full batch", base(e2_count=2)),
    ("spec E2 full single", base(e2_count=2, spec_mode="single")),
    ("spec E2 batch count2 ok", base(count=2)),
    ("spec E2 batch count3 insufficient", base(count=3)),
    ("spec E2 batch count0 -> 1", base(count=0)),
    ("spec E2 batch count negative -> 1", base(count=-2)),
    ("spec E2 boot insufficient batch", base(boot_used_gb=160)),
    ("spec E2 boot exactly enough", base(boot_used_gb=153)),
    ("spec E2 boot custom size batch",
     base(boot_volume_size_gbs=100, boot_used_gb=120)),
    ("spec E2 boot custom size single ignores size (47)",
     base(boot_volume_size_gbs=100, boot_used_gb=120, spec_mode="single")),
    ("spec A1 4/24 empty ok", base(shape=A1, ocpus=4, memory_gb=24)),
    ("spec A1 ocpu insufficient", base(shape=A1, ocpus=4, memory_gb=24,
                                       a1_ocpu_used=1)),
    ("spec A1 memory insufficient", base(shape=A1, ocpus=2, memory_gb=24,
                                         a1_memory_used_gb=1)),
    ("spec A1 batch 2x(2/12) ok",
     base(shape=A1, ocpus=2, memory_gb=12, count=2)),
    ("spec A1 batch 2x(2/12) boot insufficient",
     base(shape=A1, ocpus=2, memory_gb=12, count=2, boot_used_gb=120)),
    ("spec A1 single cap exceeded ocpus",
     base(shape=A1, ocpus=8, memory_gb=24)),
    ("spec A1 single cap exceeded memory",
     base(shape=A1, ocpus=4, memory_gb=48)),
    ("spec A1 no ocpus/memory: no shape-config, quota need 1",
     base(shape=A1)),
    ("spec A1 only ocpus: no shape-config",
     base(shape=A1, ocpus=2)),
    ("spec E2 with ocpus/memory: never shape-config",
     base(ocpus=4, memory_gb=24)),
    ("spec short shape name A1.Flex (quota checks empty)",
     base(shape="A1.Flex", ocpus=2, memory_gb=12)),
    ("spec short shape name E2.1.Micro", base(shape="E2.1.Micro")),
    ("spec unsupported shape", base(shape="VM.Standard.E4.Flex",
                                    ocpus=2, memory_gb=12)),
    ("spec fractional usage A1",
     base(shape=A1, ocpus=1, memory_gb=6, a1_ocpu_used=2.5,
          a1_memory_used_gb=18.5)),
]

ERROR_CASES = [
    ("not json", "{oops"),
    ("empty stdin", ""),
    ("wrong schema version", json.dumps(base(schema_version=2))),
    ("missing outcome", json.dumps({"schema_version": 1})),
    ("bad outcome", json.dumps(base(outcome="explode"))),
    ("jitter out of range", json.dumps(base(jitter_fraction=2))),
    ("negative attempts", json.dumps(base(attempts=-1))),
    ("min_delay > max_delay",
     json.dumps(base(min_delay=50, max_delay=20))),
    ("top-level array", "[1,2,3]"),
    ("attempts as string", json.dumps(base(attempts="3"))),
]


def run_binary(binary, payload_text):
    proc = subprocess.run([binary], input=payload_text, capture_output=True,
                          text=True, timeout=10)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def num_eq(a, b):
    return isinstance(a, (int, float)) and abs(a - b) < 1e-9


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else "target/release/capacity-retry"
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
            "action": got["action"] == expected["action"],
            "wait": num_eq(got["wait_seconds"], expected["wait_seconds"]),
            "interval": num_eq(got["interval_seconds"],
                               expected["interval_seconds"]),
            "jitter": num_eq(got["jitter_seconds"],
                             expected["jitter_seconds"]),
            "state.attempts": num_eq(got["state"]["attempts"],
                                     expected["state"]["attempts"]),
            "state.backoff": num_eq(got["state"]["backoff_seconds"],
                                    expected["state"]["backoff_seconds"]),
            "state.transient": (got["state"]["quota_transient"]
                                == expected["state"]["quota_transient"]),
            "spec.can_launch": (got["spec"]["can_launch"]
                                == expected["spec"]["can_launch"]),
            "spec.reason_code": (got["spec"]["reason_code"]
                                 == expected["spec"]["reason_code"]),
            "spec.reason": got["spec"]["reason"] == expected["spec"]["reason"],
            "spec.normalized": (got["spec"]["normalized_shape"]
                                == expected["spec"]["normalized_shape"]),
            "spec.count": num_eq(got["spec"]["count"],
                                 expected["spec"]["count"]),
            "spec.boot_need": num_eq(got["spec"]["boot_need_gb"],
                                     expected["spec"]["boot_need_gb"]),
            "spec.shape_config": (got["spec"]["include_shape_config"]
                                  == expected["spec"]["include_shape_config"]),
            "spec.cap": (got["spec"]["a1_single_cap_exceeded"]
                         == expected["spec"]["a1_single_cap_exceeded"]),
            "spec.quota_checks": (
                len(got["spec"]["quota_checks"])
                == len(expected["spec"]["quota_checks"]) and all(
                    g["kind"] == e["kind"] and g["service"] == e["service"]
                    and g["limit_name"] == e["limit_name"]
                    and num_eq(g["need"], e["need"]) and g["unit"] == e["unit"]
                    for g, e in zip(got["spec"]["quota_checks"],
                                    expected["spec"]["quota_checks"]))),
        }
        bad = [k for k, v in checks.items() if not v]
        if bad:
            failures.append(
                f"{name}: mismatch {bad}\n  expected={expected}\n  got={got}")
    for name, payload in ERROR_CASES:
        rc, out, err = run_binary(binary, payload)
        try:
            got = json.loads(out)
        except Exception:
            got = {}
        if rc == 0 or got.get("ok") is not False or not got.get("error"):
            failures.append(f"error-case {name}: rc={rc} out={out} err={err}")
    total = len(CASES) + len(ERROR_CASES)
    print(f"differential: {total - len(failures)}/{total} passed "
          f"({len(CASES)} decision + {len(ERROR_CASES)} error cases)")
    for f in failures:
        print("FAIL:", f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
