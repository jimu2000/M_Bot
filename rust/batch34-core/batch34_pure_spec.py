#!/usr/bin/env python3
"""batch34 pure spec: oci/instance (VERSION 3.42). Synthetic instances only."""
import json


def _get(item, key):
    return item.get(key) if isinstance(item, dict) else None


def slim_instances(items, include_shape):
    if not isinstance(items, list):
        items = []
    out = []
    for it in items:
        row = {k: _get(it, k) for k in
               ("id", "display-name", "shape", "lifecycle-state",
                "time-created")}
        if include_shape:
            row["shape-config"] = _get(it, "shape-config")
        out.append(row)
    return out


def state_of(result):
    if isinstance(result, dict) and "data" in result:
        result = result["data"]
    return _get(result, "lifecycle-state")


def validate_rename(name):
    s = str(name or "").strip()
    if not s:
        return [False, "新实例名不能为空"]
    if len(s) > 255:
        return [False, "新实例名不能超过 255 字符"]
    return [True, s]


def _pos_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def validate_resize(ocpus, memory):
    if not _pos_int(ocpus):
        return [False, "OCPU 必须是大于 0 的整数"]
    if not _pos_int(memory):
        return [False, "内存必须是大于 0 的整数（GB）"]
    return [True, json.dumps({"ocpus": ocpus, "memoryInGBs": memory})]


def batch_summary(results):
    if not isinstance(results, list):
        results = []
    succeeded, failed = [], []
    for r in results:
        err = _get(r, "error")
        if err:
            failed.append({"id": _get(r, "id"), "error": err})
        else:
            succeeded.append(_get(r, "id"))
    return {"succeeded": succeeded, "failed": failed}


def find_by_name(items, name):
    if not isinstance(items, list):
        return None
    for it in items:
        if _get(it, "display-name") == name:
            return it
    return None


def _arg(v):
    return v if isinstance(v, str) else str(v)


def launch_args(ad, compartment, shape, image, subnet, name, keys_file,
                assign_public, no_retry):
    args = ["compute", "instance", "launch",
            "--availability-domain", _arg(ad),
            "--compartment-id", _arg(compartment),
            "--shape", _arg(shape),
            "--image-id", _arg(image),
            "--subnet-id", _arg(subnet),
            "--display-name", _arg(name),
            "--ssh-authorized-keys-file", _arg(keys_file),
            "--assign-public-ip", "true" if assign_public else "false"]
    if no_retry:
        args.append("--no-retry")
    return args


def action_args(instance_id, action, preserve):
    mapping = {"start": "START", "stop": "STOP", "restart": "RESET"}
    if action in mapping:
        return ["compute", "instance", "action",
                "--instance-id", _arg(instance_id),
                "--action", mapping[action]]
    if action == "terminate":
        return ["compute", "instance", "terminate",
                "--instance-id", _arg(instance_id),
                "--preserve-boot-volume",
                "true" if preserve else "false", "--force"]
    return None


def dispatch(op, inp):
    g = inp.get
    if op == "slim_instances":
        return slim_instances(g("items"), g("include_shape"))
    if op == "state_of":
        return state_of(g("result"))
    if op == "validate_rename":
        return validate_rename(g("name"))
    if op == "validate_resize":
        return validate_resize(g("ocpus"), g("memory"))
    if op == "batch_summary":
        return batch_summary(g("results"))
    if op == "find_by_name":
        return find_by_name(g("items"), g("name"))
    if op == "launch_args":
        return launch_args(g("ad"), g("compartment"), g("shape"),
                           g("image"), g("subnet"), g("name"),
                           g("keys_file"), g("assign_public"),
                           g("no_retry"))
    if op == "action_args":
        return action_args(g("instance_id"), g("action"), g("preserve"))
    raise ValueError(op)
