#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch28_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch28-core"
random.seed(28)
GIB = 1024 ** 3
M = 1048576


def entry(name):
    return {"name": name,
            "size_bytes": random.choice([20, 47, 50, 1]) * GIB,
            "type": random.choice(["disk", "part"]),
            "fstype": random.choice(["ext4", "xfs", "vfat", "", "swap"]),
            "mountpoint": random.choice(["", "/", "/boot"])}


def gen(op):
    if op == "matches_size":
        return {"actual": random.choice(
                    [47 * GIB, 47 * 1000 ** 3, 1000, None, "x"]),
                "size_gb": random.choice([47, 20, None, "47"])}
    if op == "parse_lsblk":
        lines = [f"{random.choice(['sda', '├─sda1', '└─sdb2', 'bad'])} "
                 f"{random.choice(['1000', 'xx', str(47 * GIB)])} "
                 f"{random.choice(['disk', 'part'])} "
                 f"{random.choice(['ext4', ''])} "
                 f"{random.choice(['/', ''])}".rstrip()
                 for _ in range(random.randint(0, 4))]
        return {"text": "\n".join(lines)}
    if op == "resolve_devices":
        return {"entries": [entry(n) for n in
                            ["sda", "sda1", "sdb", "sdc"][:random.randint(0, 4)]],
                "old_gb": random.choice([47, 20]),
                "new_gb": random.choice([20, 47])}
    if op == "pick_root_partition":
        return {"parts": [entry(f"p{i}") for i in range(random.randint(0, 4))]}
    if op == "dd_commands":
        return {"src": "/dev/sda", "dst": "/dev/sdb",
                "nbytes": random.choice([0, 512, M, M + 512, 3 * M + 1024,
                                         100, -1]),
                "max_bytes": random.choice([None, M, 2 * M, 4 * M])}
    if op == "sh_quote":
        return {"text": random.choice(["abc", "a'b", "", "x y'z", 5])}
    if op == "parse_fs_size":
        return {"text": random.choice([
            "Block count: 100\nBlock size: 4096", "Block count: 5", "",
            "Block size: bad\nBlock size: 512\nBlock count: 10"])}
    return {"exit_code": random.choice([0, 1, 255]),
            "stdout": random.choice(["out", "", None]),
            "stderr": random.choice(["err", "", None, "y" * 250]),
            "step": random.choice(["dd", "mount"])}


OPS = ["matches_size", "parse_lsblk", "resolve_devices",
       "pick_root_partition", "dd_commands", "sh_quote", "parse_fs_size",
       "ssh_result"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True,
                           timeout=30, input=json.dumps(
                               {"schema_version": 1, "op": op, "input": inp},
                               ensure_ascii=False))
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"{total-fails}/{total} matched")
sys.exit(1 if fails else 0)
