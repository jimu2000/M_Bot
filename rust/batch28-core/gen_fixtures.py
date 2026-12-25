#!/usr/bin/env python3
"""Generate fixtures.json from Python spec (fake devices only)."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch28_pure_spec import dispatch

GIB = 1024 ** 3
cases = []


def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})


# matches_size
for i, (a, s) in enumerate([
        (47 * GIB, 47), (47 * 1000 ** 3, 47), (46 * GIB, 47),
        (50 * GIB, 47), (20 * GIB, 20), (1000, 47), (None, 47),
        (47 * GIB, None), ("x", 47), (47 * GIB, "47"),
        (int(47.5 * GIB), 47), (int(47 * 1000 ** 3 * 1.0005), 47),
        (int(47 * 1000 ** 3 * 1.01), 47), (0, 0), (2 * GIB, 1)]):
    add(f"match-{i}", "matches_size", {"actual": a, "size_gb": s})

# parse_lsblk
add("lsblk-1", "parse_lsblk", {"text":
    "sda 50465865728 disk\n"
    "├─sda1 1073741824 part vfat /boot/efi\n"
    "└─sda2 49392123904 part ext4 /\n"
    "sdb 21474836480 disk\n"})
add("lsblk-2", "parse_lsblk", {"text": ""})
add("lsblk-3", "parse_lsblk", {"text": "bad line\nsda xx disk\nsdc 100 disk"})
add("lsblk-4", "parse_lsblk", {"text": None})
add("lsblk-5", "parse_lsblk", {"text": "|─vda 1000 disk\n- vdb 2000 disk"})

def disk(name, gb, mount=""):
    return {"name": name, "size_bytes": gb * GIB, "type": "disk",
            "fstype": "", "mountpoint": mount}

def part(name, gb, fstype="ext4", mount=""):
    return {"name": name, "size_bytes": gb * GIB, "type": "part",
            "fstype": fstype, "mountpoint": mount}

# resolve_devices
add("resolve-ok", "resolve_devices",
    {"entries": [disk("sda", 47), disk("sdb", 20)],
     "old_gb": 47, "new_gb": 20})
add("resolve-same", "resolve_devices",
    {"entries": [disk("sda", 47)], "old_gb": 47, "new_gb": 47})
add("resolve-none-old", "resolve_devices",
    {"entries": [disk("sdb", 20)], "old_gb": 47, "new_gb": 20})
add("resolve-two-old", "resolve_devices",
    {"entries": [disk("sda", 47), disk("sdc", 47), disk("sdb", 20)],
     "old_gb": 47, "new_gb": 20})
add("resolve-mounted", "resolve_devices",
    {"entries": [disk("sda", 47), part("sda1", 46, mount="/"),
                 disk("sdb", 20)], "old_gb": 47, "new_gb": 20})
add("resolve-none-new", "resolve_devices",
    {"entries": [disk("sda", 47)], "old_gb": 47, "new_gb": 20})
add("resolve-empty", "resolve_devices",
    {"entries": [], "old_gb": 47, "new_gb": 20})

# pick_root_partition
add("root-ext4", "pick_root_partition",
    {"parts": [part("sda1", 1, "vfat"), part("sda2", 40),
               part("sda3", 5, "swap")]})
add("root-tie", "pick_root_partition",
    {"parts": [part("a", 10, "xfs"), part("b", 10, "btrfs")]})
add("root-fallback", "pick_root_partition",
    {"parts": [part("a", 1, "vfat"), part("b", 5, "swap")]})
add("root-none", "pick_root_partition", {"parts": [part("a", 1, "")]})
add("root-empty", "pick_root_partition", {"parts": []})

# dd_commands
M = 1048576
for i, (n, mx) in enumerate([
        (M, None), (3 * M, None), (M + 512, None), (512, None),
        (M + 512, M), (M + 512, 2 * M), (100, None), (0, None),
        (-5, None), (M + 100, M), (2 * M + 1024, 2 * M),
        (2 * M + 1024, None)]):
    add(f"dd-{i}", "dd_commands",
        {"src": "/dev/sda", "dst": "/dev/sdb", "nbytes": n,
         "max_bytes": mx})

# sh_quote
for i, t in enumerate(["abc", "a'b", "", "a b", "''", 123]):
    add(f"quote-{i}", "sh_quote", {"text": t})

# parse_fs_size
add("fs-1", "parse_fs_size",
    {"text": "Block count: 12288000\nBlock size: 4096\n"})
add("fs-2", "parse_fs_size", {"text": "Block count: 100"})
add("fs-3", "parse_fs_size", {"text": ""})
add("fs-4", "parse_fs_size",
    {"text": "Block size: 1024\nBlock count: bad\nBlock count: 50"})
add("fs-5", "parse_fs_size",
    {"text": "Block count: 10\nBlock count: 20\nBlock size: 512"})

# ssh_result
add("ssh-ok", "ssh_result",
    {"exit_code": 0, "stdout": "out", "stderr": "", "step": "dd"})
add("ssh-ok-empty", "ssh_result",
    {"exit_code": 0, "stdout": None, "stderr": None, "step": "dd"})
add("ssh-fail", "ssh_result",
    {"exit_code": 1, "stdout": "", "stderr": "boom\n", "step": "dd"})
add("ssh-fail-stdout", "ssh_result",
    {"exit_code": 2, "stdout": "oops", "stderr": "", "step": "mount"})
add("ssh-fail-long", "ssh_result",
    {"exit_code": 1, "stdout": "", "stderr": "x" * 300, "step": "dd"})
add("ssh-fail-nodetail", "ssh_result",
    {"exit_code": 255, "stdout": "", "stderr": "  ", "step": "ssh"})

path = pathlib.Path(__file__).parent / "fixtures.json"
path.write_text(json.dumps(cases, ensure_ascii=False, indent=1),
                encoding="utf-8")
print(f"{len(cases)} fixtures")
