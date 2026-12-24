#!/usr/bin/env python3
"""重跑五类脱敏差分夹具：用 cost_guard_pure_spec.py 原函数复算并比对。

用法：python3 run_fixtures.py [fixtures.json]
reason / reason_en 已按 billing.py 原文模板逐字锁定，逐值精确比对；
夹具声明的子串另行校验。
plan 动作里的内部 _record 引用不进 JSON（schema 只保留 instance_id）。
"""
import copy
import json
import os
import pathlib
import sys
from datetime import datetime

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import cost_guard_pure_spec as spec


def _strip(value):
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items()
                if k not in ("_record",)}
    if isinstance(value, (list, tuple)):
        return [_strip(v) for v in value]
    return value


def _reasons(value, out):
    if isinstance(value, dict):
        for k, v in value.items():
            if k in ("reason", "reason_en") and isinstance(v, str):
                out.append(v)
            else:
                _reasons(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _reasons(v, out)
    return out


def dispatch(op, inp):
    """schema v1 的 op 分发（与 SCHEMA.md 一致）。"""
    inp = copy.deepcopy(inp)
    # 注入式外部名单：纯决策核不读环境/全局名单。
    env_ips = inp.pop("env_protected_ips", None)
    old_env = os.environ.get(spec.COST_GUARD_PROTECTED_IPS_ENV)
    if env_ips is not None:
        os.environ[spec.COST_GUARD_PROTECTED_IPS_ENV] = ",".join(env_ips)
    old_ocids, old_names = spec.NEVER_STOP_OCIDS, spec.NEVER_STOP_NAMES
    spec.NEVER_STOP_OCIDS = frozenset(inp.pop("never_stop_ocids", []) or [])
    spec.NEVER_STOP_NAMES = frozenset(inp.pop("never_stop_names", []) or [])
    try:
        if op == "normalize_cost_guard":
            return spec.normalize_cost_guard(inp.get("raw"),
                                             inp.get("profiles"))
        if op == "is_protected_instance":
            return spec.is_protected_instance(inp.get("instance"),
                                              inp.get("cfg"))
        if op == "classify_instances":
            return spec.classify_instances(inp.get("instances"),
                                           inp.get("home_region"))
        if op == "prioritize_targets":
            return spec._prioritize_targets(inp.get("records"),
                                            inp.get("home_region"))
        if op == "select_stop_targets":
            targets, skipped, uncertain = spec.select_stop_targets(
                inp.get("classified"), inp.get("cfg"),
                inp.get("home_region"))
            return {"targets": targets, "skipped_protected": skipped,
                    "uncertain": uncertain}
        if op == "plan_cost_guard_downscale":
            return spec.plan_cost_guard_downscale(
                inp.get("classified"), inp.get("targets"),
                protected=bool(inp.get("protected")),
                home_region=inp.get("home_region"))
        if op == "select_final_targets":
            return spec._select_final_targets(
                inp.get("classified"), inp.get("cfg"),
                inp.get("initial_targets"), inp.get("home_region"))
        if op == "cost_guard_due":
            now = inp.get("now")
            return spec.cost_guard_due(
                inp.get("cfg"),
                datetime.fromisoformat(now) if now else None)
        if op == "protected_downscale_candidates":
            return spec._protected_downscale_candidates(
                inp.get("classified"), inp.get("cfg"),
                inp.get("home_region"))
        if op == "trigger_decision":
            should, info = spec._trigger_decision(
                inp.get("cfg"), inp.get("profile"),
                datetime.fromisoformat(inp["now"]), inp.get("cost"),
                inp.get("classified"), inp.get("targets"),
                force=bool(inp.get("force")),
                home_region=inp.get("home_region"))
            return {"should_trigger": should, "info": info}
        raise ValueError(f"unknown op: {op}")
    finally:
        spec.NEVER_STOP_OCIDS, spec.NEVER_STOP_NAMES = old_ocids, old_names
        if env_ips is not None:
            if old_env is None:
                os.environ.pop(spec.COST_GUARD_PROTECTED_IPS_ENV, None)
            else:
                os.environ[spec.COST_GUARD_PROTECTED_IPS_ENV] = old_env


def main():
    path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else \
        pathlib.Path(__file__).parent / "fixtures.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1, data.get("schema_version")
    failed = 0
    for case in data["cases"]:
        actual = dispatch(case["op"], case["input"])
        ok = _strip(actual) == _strip(case["expected"])
        joined = "\n".join(_reasons(actual, []))
        for sub in case.get("reason_substrings", []):
            if sub not in joined:
                ok = False
                print(f"FAIL {case['id']}: missing reason substring {sub!r}")
        if not ok:
            failed += 1
            print(f"FAIL {case['id']} ({case['category']}/{case['op']})")
            print("  expected:", json.dumps(_strip(case["expected"]),
                                             ensure_ascii=False)[:600])
            print("  actual:  ", json.dumps(_strip(actual),
                                             ensure_ascii=False)[:600])
        else:
            print(f"ok   {case['id']} ({case['category']}/{case['op']})")
    total = len(data["cases"])
    print(f"{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
