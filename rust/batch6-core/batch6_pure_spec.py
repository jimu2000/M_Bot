#!/usr/bin/env python3
"""Reconstructed pure-logic spec: services (VERSION 3.42, zh).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
"""


def fmt_shape_spec(shape, ocpus, memory):
    short = str(shape or "?").replace("VM.Standard.", "")
    text = f"{short}（{ocpus} 核 / {memory}GB）"
    if short == "E2.1.Micro":
        text += "永久免费"
    return text


def instance_group_title(state):
    state = str(state or "").upper()
    return {
        "RUNNING": "🟢 运行中",
        "STOPPED": "🟡 已停止",
        "TERMINATED": "⚫ 已终止",
    }.get(state, "❓ 其他")


def _state_of(item):
    if not isinstance(item, dict):
        return ""
    return str(item.get("lifecycle-state") or "").upper()


def sort_instances_by_group(instances):
    order = {"RUNNING": 0, "STOPPED": 1}
    pairs = [
        [i, inst] for i, inst in enumerate(instances or [])
        if _state_of(inst) != "TERMINATED"
    ]
    pairs.sort(key=lambda p: order.get(_state_of(p[1]), 2))
    return pairs


def volume_group_title(state):
    state = str(state or "").upper()
    return {
        "AVAILABLE": "🟢 可用",
        "TERMINATING": "🟡 删除中",
        "TERMINATED": "⚫ 已删除",
    }.get(state, "❓ 其他")


def sort_volumes_by_group(volumes):
    order = {"AVAILABLE": 0, "TERMINATING": 1, "TERMINATED": 2}
    pairs = [[i, vol] for i, vol in enumerate(volumes or [])]
    pairs.sort(key=lambda p: order.get(_state_of(p[1]), 3))
    return pairs


def fmt_duration(seconds):
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours} 小时 {minutes} 分钟"
    if minutes:
        return f"{minutes} 分钟 {secs} 秒"
    return f"{secs} 秒"


def normalize_task_filter(value):
    return value if value in ("running", "failed", "success", "all") else "running"


def filter_tasks(tasks, filter_value):
    normalized = normalize_task_filter(filter_value)
    tasks = tasks or []
    if normalized == "all":
        return list(tasks)
    if normalized == "failed":
        wanted = {"failed"}
    elif normalized == "success":
        wanted = {"done"}
    else:
        wanted = {"pending", "running"}
    return [
        t for t in tasks
        if isinstance(t, dict) and t.get("status") in wanted
    ]


def dispatch(op, inp):
    inp = inp or {}
    if op == "fmt_shape_spec":
        return fmt_shape_spec(inp.get("shape"), inp.get("ocpus"), inp.get("memory"))
    if op == "instance_group_title":
        return instance_group_title(inp.get("state"))
    if op == "sort_instances_by_group":
        return sort_instances_by_group(inp.get("instances"))
    if op == "volume_group_title":
        return volume_group_title(inp.get("state"))
    if op == "sort_volumes_by_group":
        return sort_volumes_by_group(inp.get("volumes"))
    if op == "fmt_duration":
        return fmt_duration(inp.get("seconds"))
    if op == "normalize_task_filter":
        return normalize_task_filter(inp.get("value"))
    if op == "filter_tasks":
        return filter_tasks(inp.get("tasks"), inp.get("filter"))
    raise ValueError(f"unknown op {op}")
