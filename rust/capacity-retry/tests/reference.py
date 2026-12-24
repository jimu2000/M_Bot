#!/usr/bin/env python3
"""Python reference: transcription of the decision logic in M_Bot
oci/grabber.py (retry/backoff/quota-transient/caps/_quota_checks/
shape-config rule) and oci/quota.py (can_launch/can_launch_batch/
check_a1_single_instance_cap). Used only by differential.py.
"""
CREATE_INTERVAL, CREATE_JITTER = 25, 5
BACKOFF_INITIAL, BACKOFF_MAX = 60, 600
QUOTA_TRANSIENT_MAX = 3
RUN_MAX_TOTAL_SECONDS, RUN_MAX_ATTEMPTS = 0, 0  # public grabber.py: unlimited
A1_MAX_OCPU, A1_MAX_MEMORY_GB = 4, 24
E2_MAX_INSTANCES, BOOT_VOLUME_MAX_GB, BOOT_VOLUME_DEFAULT_GB = 2, 200, 47
SHAPE_COMPUTE_QUOTA_LIMITS = {
    "VM.Standard.E2.1.Micro": [("compute", "standard-e2-micro-core-count", 1)],
    "VM.Standard.A1.Flex": [
        ("compute", "standard-a1-core-count", "ocpus"),
        ("compute", "standard-a1-memory-count", "memory_gb"),
    ],
}


def _fmt(n):
    if isinstance(n, float) and n.is_integer():
        return str(int(n))
    return str(n)


def decide(inp):
    min_delay, max_delay = inp.get("min_delay"), inp.get("max_delay")
    if min_delay and max_delay:
        if min_delay > max_delay:
            raise ValueError(
                f"min_delay（{min_delay}）不能大于 max_delay（{max_delay}）")
        interval = (min_delay + max_delay) / 2
        jitter = (max_delay - min_delay) / 2
    else:
        interval, jitter = CREATE_INTERVAL, CREATE_JITTER
    capacity_wait = interval + inp.get("jitter_fraction", 0) * jitter
    attempts = inp.get("attempts", 0)
    backoff = inp.get("backoff_seconds", BACKOFF_INITIAL)
    transient = inp.get("quota_transient", 0)
    outcome = inp["outcome"]
    wait, next_attempts = 0, attempts
    next_backoff, next_transient = backoff, transient
    if outcome == "precheck":
        max_total = inp.get("max_total_seconds") or None
        max_attempts = inp.get("max_attempts") or None
        if max_total is not None and max_total < 0:
            max_total = None
        if max_attempts is not None and max_attempts < 0:
            max_attempts = None
        if inp.get("cancelled"):
            action = "stop_cancelled"
        elif max_total is not None and inp.get("elapsed_seconds", 0) >= max_total:
            action = "stop_timeout"
        elif max_attempts is not None and attempts >= max_attempts:
            action = "stop_max_attempts"
        else:
            action, next_attempts = "attempt", attempts + 1
    elif outcome == "capacity":
        action, wait = "retry_capacity", capacity_wait
        next_backoff, next_transient = BACKOFF_INITIAL, 0
    elif outcome == "rate_limited":
        action, wait = "retry_rate_limited", backoff
        next_backoff, next_transient = min(backoff * 2, BACKOFF_MAX), 0
    elif outcome == "quota_exceeded":
        if inp.get("quota_verify_ok") and transient < QUOTA_TRANSIENT_MAX:
            action, wait = "retry_quota_transient", capacity_wait
            next_transient = transient + 1
        else:
            action = "stop_quota"
    elif outcome == "launched":
        action = "launched"
        next_backoff, next_transient = BACKOFF_INITIAL, 0
    else:
        action = "stop_error"

    # --- spec selection (quota.py) ---
    shape = inp.get("shape") or "VM.Standard.E2.1.Micro"
    short = shape.replace("VM.Standard.", "")
    batch = inp.get("spec_mode", "batch") == "batch"
    ocpus, memory_gb = inp.get("ocpus") or 0, inp.get("memory_gb") or 0
    boot_remaining = BOOT_VOLUME_MAX_GB - inp.get("boot_used_gb", 0)
    count = max(1, int(inp.get("count") or 1)) if batch else 1
    boot_each = inp.get("boot_volume_size_gbs") or BOOT_VOLUME_DEFAULT_GB
    boot_need = boot_each * count if batch else BOOT_VOLUME_DEFAULT_GB
    if short == "E2.1.Micro":
        remaining = E2_MAX_INSTANCES - inp.get("e2_count", 0)
        if remaining < count:
            can, code = False, "e2_insufficient" if batch else "e2_full"
            reason = (f"E2 余量不足（剩 {_fmt(remaining)} 台，需要 {count} 台）"
                      if batch else
                      f"E2 已满（{_fmt(inp.get('e2_count', 0))}/{E2_MAX_INSTANCES}）")
        elif boot_remaining < boot_need:
            can, code = False, "boot_insufficient"
            reason = (f"启动盘余量不足（剩 {_fmt(boot_remaining)}GB，"
                      f"{count} 台需要 {_fmt(boot_need)}GB）" if batch else
                      f"启动盘余量不足（剩 {_fmt(boot_remaining)}GB，"
                      f"需要 {BOOT_VOLUME_DEFAULT_GB}GB）")
        else:
            can, code, reason = True, "ok", "可以创建"
    elif short == "A1.Flex":
        ocpu_rem = A1_MAX_OCPU - inp.get("a1_ocpu_used", 0)
        mem_rem = A1_MAX_MEMORY_GB - inp.get("a1_memory_used_gb", 0)
        if ocpu_rem < ocpus * count:
            can, code = False, "a1_ocpu_insufficient"
            reason = (f"A1 OCPU 不足（已用 {_fmt(inp.get('a1_ocpu_used', 0))}/"
                      f"{A1_MAX_OCPU} 核，{count} 台需要 {_fmt(ocpus * count)} 核）"
                      if batch else
                      f"A1 OCPU 不足（已用 {_fmt(inp.get('a1_ocpu_used', 0))}/"
                      f"{A1_MAX_OCPU} 核，需要 {_fmt(ocpus)} 核）")
        elif mem_rem < memory_gb * count:
            can, code = False, "a1_memory_insufficient"
            reason = (f"A1 内存不足（已用 {_fmt(inp.get('a1_memory_used_gb', 0))}/"
                      f"{A1_MAX_MEMORY_GB}GB，{count} 台需要 {_fmt(memory_gb * count)}GB）"
                      if batch else
                      f"A1 内存不足（已用 {_fmt(inp.get('a1_memory_used_gb', 0))}/"
                      f"{A1_MAX_MEMORY_GB}GB，需要 {_fmt(memory_gb)}GB）")
        elif boot_remaining < boot_need:
            can, code = False, "boot_insufficient"
            reason = (f"启动盘余量不足（剩 {_fmt(boot_remaining)}GB，"
                      f"{count} 台需要 {_fmt(boot_need)}GB）" if batch else
                      f"启动盘余量不足（剩 {_fmt(boot_remaining)}GB，"
                      f"需要 {BOOT_VOLUME_DEFAULT_GB}GB）")
        else:
            can, code, reason = True, "ok", "可以创建"
    else:
        can, code = False, "unsupported_shape"
        reason = f"不支持的规格：{shape}（仅支持 E2.1.Micro 与 A1.Flex）"

    include_shape_config = bool(
        shape.endswith(".Flex") and inp.get("ocpus") is not None
        and inp.get("memory_gb") is not None)
    cap_exceeded = bool(
        (inp.get("ocpus") is not None and inp["ocpus"] > A1_MAX_OCPU)
        or (inp.get("memory_gb") is not None
            and inp["memory_gb"] > A1_MAX_MEMORY_GB))

    checks = []
    compute = SHAPE_COMPUTE_QUOTA_LIMITS.get(shape)
    if compute is not None:
        for service, limit_name, need in compute:
            if isinstance(need, str):
                need = inp.get(need) or 1
            checks.append({
                "kind": "limits", "service": service,
                "limit_name": limit_name, "need": need,
                "unit": "核" if "core-count" in limit_name else "GB"})
        checks.append({
            "kind": "storage", "service": "block-storage",
            "limit_name": "boot-volume-gb", "need": boot_each, "unit": "GB"})

    return {
        "action": action, "wait_seconds": wait,
        "interval_seconds": interval, "jitter_seconds": jitter,
        "state": {"attempts": next_attempts,
                  "backoff_seconds": next_backoff,
                  "quota_transient": next_transient},
        "spec": {"can_launch": can, "reason_code": code, "reason": reason,
                 "normalized_shape": short, "count": count,
                 "boot_need_gb": boot_need,
                 "include_shape_config": include_shape_config,
                 "a1_single_cap_exceeded": cap_exceeded,
                 "quota_checks": checks},
    }
