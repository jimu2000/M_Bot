import json, subprocess, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "spec"))
from dd_reference import decide
BIN = pathlib.Path(__file__).parent.parent / "target/release/dd-decision-core"
base = {"schema_version": 1, "target_ip": "203.0.113.10"}
cases = [dict(base),
 {**base, "target_ip": "203.0.113.160"}, {**base, "target_ip": "203.0.113.121"},
 {**base, "action": "delete"}, {**base, "action": "delete", "target_ip": "203.0.113.121"},
 {**base, "action": "delete", "target_ip": "203.0.113.160"},
 {**base, "protected_ips": ["203.0.113.10"]}, {**base, "protected_ips": [" 203.0.113.10 "]},
 {**base, "dd_enabled": False}, {**base, "os": "ubuntu"}, {**base, "version": "12"},
 {**base, "version": 13}, {**base, "arch": "aarch64"}, {**base, "arch": "arm64"},
 {**base, "arch": "amd64"}, {**base, "arch": "riscv64"},
 {**base, "region": "us-sanjose-1"}, {**base, "region": "US-SANJOSE-1"},
 {**base, "region": "ap-singapore-1"}, {**base, "enable_ipv6": True},
 {**base, "ssh_port": 22}, {**base, "ssh_port": "2222"}, {**base, "ssh_port": ""},
 {**base, "ssh_port": 0}, {**base, "ssh_port": 65536}, {**base, "ssh_port": 65535},
 {**base, "swap_mb": 0}, {**base, "swap_mb": 4096}, {**base, "swap_mb": 4097},
 {**base, "swap_mb": -1}, {**base, "disk_gb": 8}, {**base, "disk_gb": 7},
 {**base, "disk_gb": 8, "swap_mb": 4096}, {**base, "disk_gb": 47.5},
 {**base, "kernel_bytes": 10485760}, {**base, "kernel_bytes": 10485759},
 {**base, "initrd_bytes": 1}, {**base, "phase": "trigger", "elapsed_sec": 599},
 {**base, "phase": "trigger", "elapsed_sec": 600}, {**base, "phase": "dd_wait", "elapsed_sec": 1799},
 {**base, "phase": "dd_wait", "elapsed_sec": 1800}, {**base, "phase": "init", "elapsed_sec": 3600},
 {**base, "phase": "ipv6", "elapsed_sec": 10}, {**base, "phase": "bogus"},
 {**base, "elapsed_sec": -5}, {**base, "action": "reboot"},
 {"schema_version": 1}, {**base, "target_ip": " 203.0.113.160 "},
]
fails = []
for idx, c in enumerate(cases):
    exp = decide(c)
    p = subprocess.run([str(BIN)], input=json.dumps(c), capture_output=True, text=True)
    got = json.loads(p.stdout) if p.stdout else None
    if p.returncode != 0 or got != exp:
        fails.append({"case": idx, "input": c, "expected": exp, "got": got, "rc": p.returncode, "stderr": p.stderr})
report = {"cases": len(cases), "passed": len(cases) - len(fails), "failed": len(fails), "failures": fails}
(pathlib.Path(__file__).parent.parent / "differential-report.json").write_text(json.dumps(report, indent=2))
print(json.dumps({k: report[k] for k in ("cases", "passed", "failed")}))
sys.exit(1 if fails else 0)
