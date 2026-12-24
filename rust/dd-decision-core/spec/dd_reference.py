"""Extracted DD decision spec (pure logic, no execution).

Source: M_Bot oci/dd_init.py constants/behaviour (debian13/trixie,
swap 1024, ssh 16789, mirror us-sanjose-1, timeouts trigger 600/15,
dd_wait 1800/10, init 3600/10, ipv6 300/15, installer min 10MiB,
arch map, protected IPs) + standing protection: targets ending
.160/.121 refuse DD; .121 never delete (delete also refused .160).
Partition rule added for decision layer: boot 512MiB, swap as given
(default 1024), root = remainder; disk >=8GiB, swap 0..4096 and
swap < disk/2. This module never executes anything.
"""
MIRROR = {"us-sanjose-1": "http://mirrors.ocf.berkeley.edu/debian"}
ARCH = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "amd64", "amd64": "amd64"}
TIMEOUTS = {"plan": (0, 0), "trigger": (600, 15), "dd_wait": (1800, 10),
            "init": (3600, 10), "ipv6": (300, 15)}
MIN_BYTES = 10 * 1024 * 1024

def decide(inp):
    if inp.get("schema_version") != 1:
        raise ValueError("schema_version must be 1")
    action = inp.get("action", "dd")
    target = str(inp.get("target_ip") or "").strip()
    protected = [str(x).strip() for x in inp.get("protected_ips", [])]
    reasons = []
    if action not in ("dd", "delete"):
        reasons.append("unsupported_action")
    if not target:
        reasons.append("missing_target")
    last = target.rsplit(".", 1)[-1] if target else ""
    if target and (target in protected or last in ("160", "121")):
        reasons.append("protected_target")
    if action == "delete" and last == "121":
        reasons.append("never_delete_121")
    if action == "dd" and not inp.get("dd_enabled", True):
        reasons.append("dd_disabled")
    os_ = str(inp.get("os", "debian")).strip().lower()
    version = str(inp.get("version", "13")).strip()
    if action == "dd" and not (os_ == "debian" and version == "13"):
        reasons.append("unsupported_image")
    arch_raw = str(inp.get("arch", "x86_64")).strip().lower()
    arch = ARCH.get(arch_raw)
    if action == "dd" and arch is None:
        reasons.append("unsupported_arch")
    port = inp.get("ssh_port", None)
    if port is None or (isinstance(port, str) and not port.strip()):
        port = 16789
    else:
        try:
            if isinstance(port, bool):
                raise ValueError
            port = int(str(port).strip())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            reasons.append("invalid_ssh_port"); port = 0
    swap = inp.get("swap_mb", 1024)
    disk_gb = inp.get("disk_gb", 50)
    if not isinstance(swap, int) or isinstance(swap, bool) or not 0 <= swap <= 4096:
        reasons.append("invalid_swap"); swap = 0
    if not isinstance(disk_gb, (int, float)) or isinstance(disk_gb, bool) or disk_gb < 8:
        reasons.append("disk_too_small"); disk_gb = 0
    if disk_gb and swap * 2 >= disk_gb * 1024:
        reasons.append("swap_too_large")
    for f in ("kernel_bytes", "initrd_bytes"):
        v = inp.get(f)
        if v is not None and (not isinstance(v, int) or v < MIN_BYTES):
            reasons.append("installer_too_small"); break
    region = str(inp.get("region") or "").strip().lower()
    mirror = MIRROR.get(region)
    sums = ("https://" + mirror[len("http://"):]) if mirror else "https://deb.debian.org/debian"
    phase = inp.get("phase", "plan")
    if phase not in TIMEOUTS:
        reasons.append("unsupported_phase"); phase = "plan"
    elapsed = inp.get("elapsed_sec", 0)
    if not isinstance(elapsed, int) or isinstance(elapsed, bool) or elapsed < 0:
        reasons.append("invalid_elapsed"); elapsed = 0
    limit, poll = TIMEOUTS[phase]
    state = "planned" if phase == "plan" else ("timed_out" if elapsed >= limit else "waiting")
    if state == "timed_out":
        reasons.append("phase_timed_out")
    root_mb = int(disk_gb * 1024) - 512 - swap if disk_gb else 0
    return {
        "schema_version": 1, "ok": True,
        "decision": "refuse" if reasons else "allow",
        "action": action, "reasons": reasons,
        "plan": {"image": "debian-13", "codename": "trixie", "arch": arch,
                 "mirror": mirror, "sums_base": sums, "ssh_port": port,
                 "boot_mb": 512, "swap_mb": swap, "root_mb": root_mb,
                 "ipv6_mode": "delayed_auto" if inp.get("enable_ipv6", False) else "disabled",
                 "installer_min_kernel_bytes": MIN_BYTES,
                 "installer_min_initrd_bytes": MIN_BYTES},
        "timeout": {"phase": phase, "limit_sec": limit, "poll_sec": poll,
                    "elapsed_sec": elapsed,
                    "remaining_sec": max(0, limit - elapsed) if limit else 0,
                    "state": state},
    }
