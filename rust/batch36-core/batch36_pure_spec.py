#!/usr/bin/env python3
"""batch36 pure spec: oci/grabber pure logic (VERSION 3.42).

Mirror of the spec relayed 2026-12-25. Synthetic instances only.
No network/file/env/system time: now_epoch is an input.
"""
import json
from datetime import datetime, timezone


def _num(v):
    """Numeric approx: bool 1/0, numbers as-is, else 0 (SPEC ambiguity)."""
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        return v
    return 0


def normalize_targets(target):
    if isinstance(target, str):
        return [target] if target else []
    if isinstance(target, list):
        return [t for t in target if t]
    return []


def delay_range(min_delay, max_delay):
    if min_delay and max_delay:
        lo, hi = _num(min_delay), _num(max_delay)
        if lo > hi:
            return [False,
                    f"min_delay（{min_delay}）不能大于 max_delay（{max_delay}）"]
        return [True, (lo + hi) / 2, (hi - lo) / 2]
    return [True, 25, 5]


def assign_public_decision(reserved_id, reserved_create, assign):
    if reserved_id or reserved_create:
        return False
    return assign


def _parse_created(value):
    """ISO time-created -> epoch seconds, None on failure.

    Z becomes +00:00, naive is treated as UTC (spec).
    """
    if not isinstance(value, str) or not value:
        return None
    text = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def find_existing(items, now_epoch):
    candidates = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        state = str(item.get("lifecycle-state") or "").upper()
        if state not in ("", "RUNNING", "PROVISIONING", "STARTING"):
            continue
        candidates.append((item, _parse_created(item.get("time-created"))))
    if not candidates:
        return None
    # Original sort key: (created is None, created) ascending, take last,
    # so unparseable created sorts last and wins.
    candidates.sort(key=lambda pair: (pair[1] is None, pair[1] or 0))
    item, created = candidates[-1]
    if created is None:
        return item["id"]
    age = _num(now_epoch) - created
    if 0 <= age <= 900:
        return item["id"]
    return None


def grabber_launch_args(cfg):
    cfg = cfg if isinstance(cfg, dict) else {}
    args = ["compute", "instance", "launch",
            "--compartment-id", str(cfg.get("compartment_id")),
            "--availability-domain", str(cfg.get("availability_domain")),
            "--shape", str(cfg.get("shape")),
            "--image-id", str(cfg.get("image_id")),
            "--subnet-id", str(cfg.get("subnet_id")),
            "--assign-public-ip",
            "true" if cfg.get("assign_public_ip") else "false",
            "--display-name", str(cfg.get("display_name"))]
    if cfg.get("ssh_keys_file"):
        args += ["--ssh-authorized-keys-file", str(cfg["ssh_keys_file"])]
    shape = str(cfg.get("shape") or "")
    if (shape.endswith(".Flex") and cfg.get("ocpus") is not None
            and cfg.get("memory_gb") is not None):
        args += ["--shape-config", json.dumps(
            {"ocpus": cfg["ocpus"], "memoryInGBs": cfg["memory_gb"]})]
    if cfg.get("boot_volume_size_gb") is not None:
        args += ["--boot-volume-size-in-gbs",
                 str(cfg["boot_volume_size_gb"])]
    if cfg.get("assign_ipv6"):
        args += ["--assign-ipv6-ip", "true"]
    if cfg.get("user_data_file"):
        args += ["--user-data-file", str(cfg["user_data_file"])]
    args += ["--no-retry", "--query", "data.id", "--raw-output"]
    return args


def _listed(shape):
    text = str(shape or "")
    if "E2.1.Micro" in text:
        return "e2"
    if "A1" in text:
        return "a1"
    return None


def quota_checks(shape, ocpus, memory, boot_size):
    kind = _listed(shape)
    if kind is None:
        return []
    if kind == "e2":
        checks = [{"kind": "limits", "service": "compute",
                   "limit_name": "standard-e2-micro-core-count",
                   "need": 1, "unit": "核"}]
    else:
        checks = [{"kind": "limits", "service": "compute",
                   "limit_name": "standard-a1-core-count",
                   "need": ocpus or 1, "unit": "核"},
                  {"kind": "limits", "service": "compute",
                   "limit_name": "standard-a1-memory-count",
                   "need": memory or 1, "unit": "GB"}]
    checks.append({"kind": "storage", "service": "block-storage",
                   "limit_name": "boot-volume-gb",
                   "need": boot_size or 47, "unit": "GB"})
    return checks


def verify_quota(shape, checks_results):
    if _listed(shape) is None:
        return [False, f"形状 {shape} 未列入可核实清单，无法核实配额"]
    lines = []
    for result in checks_results if isinstance(checks_results, list) else []:
        r = result if isinstance(result, dict) else {}
        if r.get("kind") == "storage":
            if r.get("error"):
                return [False, f"硬盘额度核实失败：{r['error']}"]
            avail = _num(r.get("limit_gb")) - _num(r.get("used_gb"))
            lines.append(
                f"硬盘：已用 {r.get('used_gb')}GB / 上限 {r.get('limit_gb')}GB，"
                f"余 {avail}GB，需 {r.get('need')}GB")
            if avail < _num(r.get("need")):
                return [False, "；".join(lines) + "；硬盘余量不足"]
        else:
            if r.get("error"):
                return [False,
                        f"{r.get('limit_name')} 核实失败：{r['error']}"]
            avail = r.get("avail") or 0
            lines.append(
                f"{r.get('limit_name')}：余 {avail}{r.get('unit')}，"
                f"已用 {r.get('used')}{r.get('unit')}，"
                f"需 {r.get('need')}{r.get('unit')}")
            if _num(avail) < _num(r.get("need")):
                return [False,
                        "；".join(lines) + f"；{r.get('limit_name')} 已用完"]
    return [True, "；".join(lines)]


def _normalize_cap(value):
    if value is None:
        value = 0
    if not value or value == "inf":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool) \
            and value < 0:
        return None
    return value


def normalize_caps(max_attempts, max_seconds):
    return [_normalize_cap(max_attempts), _normalize_cap(max_seconds)]


def grabber_constants():
    return {"interval": 25, "jitter": 5, "backoff_initial": 60,
            "backoff_max": 600, "target": "7J13", "public_ip_polls": 30,
            "public_ip_interval": 20, "terminate_polls": 40,
            "terminate_interval": 15, "dedup_window": 900,
            "transient_retries": 3, "reserved_suffix": "-ip"}


def dispatch(op, inp):
    if op == "normalize_targets":
        return normalize_targets(inp.get("target"))
    if op == "delay_range":
        return delay_range(inp.get("min_delay"), inp.get("max_delay"))
    if op == "assign_public_decision":
        return assign_public_decision(inp.get("reserved_id"),
                                      inp.get("reserved_create"),
                                      inp.get("assign"))
    if op == "find_existing":
        return find_existing(inp.get("items"), inp.get("now_epoch"))
    if op == "grabber_launch_args":
        return grabber_launch_args(inp.get("cfg"))
    if op == "quota_checks":
        return quota_checks(inp.get("shape"), inp.get("ocpus"),
                            inp.get("memory"), inp.get("boot_size"))
    if op == "verify_quota":
        return verify_quota(inp.get("shape"), inp.get("checks_results"))
    if op == "normalize_caps":
        return normalize_caps(inp.get("max_attempts"),
                              inp.get("max_seconds"))
    if op == "grabber_constants":
        return grabber_constants()
    raise KeyError(op)
