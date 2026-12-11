#!/usr/bin/env python3
"""A1 跨账号体检与批量降配（v2.43.13，OCI only）。

  - audit_account：单个账号的 A1 用量（复用 oci/quota.py 的
    get_a1_usage），返回面板形状（cap / used / over / 实例列表）。
  - audit_all_accounts：遍历全部 OCI profile（账号），汇总超配情况；
    单个账号查失败时只记该账号的 error，不影响其他账号。
  - compute_downscale_plan：按“目标总量在实例间平分”算降配方案；
    只降配（新规格 <= 当前规格），绝不删除/终止任何实例；运行中
    实例降配时会重启（OCI 改 shape-config 即自动重启，见
    oci/instance.py 的 resize_instance）。
  - execute_downscale_plan：按方案逐台执行降配；遇到无容量
    （OutOfCapacityError）时后台重试（可配次数与间隔），其他错误
    只记失败并继续下一台；结束时通过 notify 回调汇报结果。

安全规则（硬性）：
  - 只降配，不删除：本模块没有任何终止/删除实例的调用；方案里
    只有 resize（改 OCPU/内存），to 值恒 <= from 值。
  - 单台下限：每台至少 1 OCPU / 1GB，且内存（GB）>= OCPU 数
    （A1.Flex 的 OCI 约束）；目标总量低于实例数时方案不可行。
  - 单台上限：每台不超过免费上限 4 OCPU / 24GB（与
    oci/quota.py 的 check_a1_single_instance_cap 一致），目标总量
    超过“单台上限 × 台数”时方案不可行。

用法示例（占位符）：
    from oci.a1_audit import audit_all_accounts, compute_downscale_plan
    result = audit_all_accounts(["DEFAULT"], resolve_profile)
    plan = compute_downscale_plan(
        [{"id": "ocid1.instance.oc1..xxxxxxxx", "display_name": "a1-main",
          "ocpus": 4, "memory_gb": 24}], 4, 24)
"""

import time

from oci.client import OCIError, OutOfCapacityError, sanitize_error_text
from oci.quota import (A1_MAX_MEMORY_GB, A1_MAX_OCPU, SHAPE_A1_FLEX,
                       get_a1_usage)

# ================= 配置区（改这里） =================
# A1.Flex 单台下限：至少 1 OCPU / 1GB，且内存（GB）>= OCPU 数。
A1_MIN_OCPU = 1
A1_MIN_MEMORY_GB = 1
# 批量降配默认目标：免费上限 4 核/24GB（与单账号 A1 配额的 cap 一致）。
DOWNSCALE_DEFAULT_TARGET_OCPU = A1_MAX_OCPU
DOWNSCALE_DEFAULT_TARGET_MEMORY_GB = A1_MAX_MEMORY_GB
# 降配重试：无容量时最多重试次数（首轮 + 重试），与间隔（秒）。
DOWNSCALE_MAX_ATTEMPTS = 5
DOWNSCALE_RETRY_DELAY_SECONDS = 30
# =====================================================


def _fmt(n):
    """数字转字符串：4.0 显示为 4，方便拼中文提示。"""
    if isinstance(n, float) and n.is_integer():
        return str(int(n))
    return str(n)


def audit_account(cli, compartment_id, instances=None):
    """单个账号的 A1 体检（面板形状）。

    instances：已取好的实例原始列表（传了就直接用，不再调 SDK；
    见 oci/quota.py 的 get_a1_usage）。

    返回 {capOcpu, capMem, usedOcpu, usedMem, over, overOcpu,
    overMem, instances: [{id, name, ocpus, memoryInGBs, state}]}。
    cap 用免费上限（4 核/24GB）；over 为 True 当且仅当 OCPU 或
    内存任一项超限；instances 只含 RUNNING 的 A1 实例。
    """
    usage = get_a1_usage(cli, compartment_id, instances=instances)
    cap_ocpu = usage.get("ocpu_limit") or 0
    cap_mem = usage.get("memory_limit_gb") or 0
    used_ocpu = usage.get("ocpu_used") or 0
    used_mem = usage.get("memory_used_gb") or 0
    over_ocpu = max(0, used_ocpu - cap_ocpu)
    over_mem = max(0, used_mem - cap_mem)
    return {
        "capOcpu": cap_ocpu,
        "capMem": cap_mem,
        "usedOcpu": used_ocpu,
        "usedMem": used_mem,
        "over": over_ocpu > 0 or over_mem > 0,
        "overOcpu": over_ocpu,
        "overMem": over_mem,
        "instances": [{
            "id": inst.get("id"),
            "name": inst.get("display_name"),
            "ocpus": inst.get("ocpus"),
            "memoryInGBs": inst.get("memory_gb"),
            "state": "RUNNING",
        } for inst in usage.get("instances") or []],
    }


def audit_all_accounts(profile_names, resolve, label_fn=None,
                       list_instances_fn=None):
    """遍历全部账号做 A1 体检，返回汇总 + 逐账号明细。

    Args:
        profile_names: 账号（profile）名列表。
        resolve: callable(profile) -> (cli, compartment_id)，查失败
            时抛 ValueError / OCIError。
        label_fn: 可选，callable(profile) -> 显示名；不传时用 profile 名。
        list_instances_fn: 可选，callable(cli, compartment_id) -> 实例
            原始列表；不传时由 get_a1_usage 自己调 SDK。

    单个账号查失败时该账号记 ok=False + error，不影响其他账号；
    汇总只统计查成功的账号。

    返回 {"accounts": [...], "summary": {...}}，summary：
        {total_accounts, audited_accounts, failed_accounts,
         over_accounts, total_over_ocpu, total_over_mem_gb,
         total_used_ocpu, total_used_mem_gb, total_instances}。
    """
    accounts = []
    for name in profile_names:
        label = label_fn(name) if label_fn else name
        try:
            cli, compartment_id = resolve(name)
            instances = None
            if list_instances_fn is not None:
                instances = list_instances_fn(cli, compartment_id)
            entry = audit_account(cli, compartment_id,
                                  instances=instances)
            entry["profile"] = name
            entry["profileLabel"] = label
            entry["region"] = getattr(cli, "region", "") or ""
            entry["ok"] = True
        except ValueError as exc:
            entry = {"profile": name, "profileLabel": label, "region": "",
                     "ok": False, "error": str(exc)}
        except OCIError as exc:
            entry = {"profile": name, "profileLabel": label, "region": "",
                     "ok": False,
                     "error": sanitize_error_text(str(exc))}
        accounts.append(entry)

    ok_accounts = [a for a in accounts if a.get("ok")]
    over_accounts = [a for a in ok_accounts if a.get("over")]
    summary = {
        "total_accounts": len(accounts),
        "audited_accounts": len(ok_accounts),
        "failed_accounts": len(accounts) - len(ok_accounts),
        "over_accounts": len(over_accounts),
        "total_over_ocpu": sum(a.get("overOcpu") or 0
                               for a in over_accounts),
        "total_over_mem_gb": sum(a.get("overMem") or 0
                                 for a in over_accounts),
        "total_used_ocpu": sum(a.get("usedOcpu") or 0
                               for a in ok_accounts),
        "total_used_mem_gb": sum(a.get("usedMem") or 0
                                 for a in ok_accounts),
        "total_instances": sum(len(a.get("instances") or [])
                               for a in ok_accounts),
    }
    return {"accounts": accounts, "summary": summary}


def _normalize_instances(instances):
    """降配输入归一化：只留 id / 名字 / OCPU / 内存四项。

    接受 display_name 或 name 做名字；ocpus / memory_gb 缺失时按
    0 计（后续校验会把它当成无效规格丢掉——没有有效规格的实例
    不进方案，绝不凭猜测降配）。
    """
    normalized = []
    for inst in instances or []:
        if not isinstance(inst, dict):
            continue
        ocpus = inst.get("ocpus")
        memory_gb = inst.get("memory_gb")
        if ocpus is None:
            cfg = inst.get("shape-config") or {}
            ocpus = cfg.get("ocpus")
            memory_gb = cfg.get("memory-in-gbs")
        normalized.append({
            "id": inst.get("id"),
            "name": inst.get("display_name") or inst.get("name") or "?",
            "ocpus": ocpus or 0,
            "memory_gb": memory_gb or 0,
        })
    return normalized


def _even_split(values, target, floors, ceilings):
    """把总量 target 平分到各台：每台新值 <= 当前值、>= 下限、<= 上限。

    水位法：反复取“剩余总量 / 剩余台数”的均值，已低于均值的台
    固定不动（不升配），其余台继续平分；最后余数按顺序每台 +1。
    调用方须保证 sum(floors) <= target <= sum(ceilings)，否则
    结果会贴着下限/上限走（不满足总量）。
    """
    result = [min(max(v, f), c)
              for v, f, c in zip(values, floors, ceilings)]
    remaining = target
    active = set(range(len(values)))
    while active:
        if remaining < sum(floors[i] for i in active):
            for i in active:
                result[i] = floors[i]
            break
        share = remaining // len(active)
        fixed = [i for i in active
                 if result[i] <= share or floors[i] > share]
        if not fixed:
            extra = remaining - share * len(active)
            for i in sorted(active):
                result[i] = share + (1 if extra > 0 else 0)
                extra -= 1
            break
        for i in fixed:
            if result[i] > share:
                result[i] = floors[i]
            remaining -= result[i]
            active.discard(i)
    return result


def compute_downscale_plan(instances, target_ocpu, target_memory_gb):
    """按目标总量算降配方案（只降配，绝不删除）。

    Args:
        instances: audit_account 返回的 instances 列表
            （{id, name, ocpus, memoryInGBs}），或 get_a1_usage 的
            原始实例列表（{id, display_name, ocpus, memory_gb}）。
        target_ocpu / target_memory_gb: 该账号 A1 降配后的目标总量。

    返回 {"feasible": bool, "reason": str, "target_ocpu": int,
    "target_memory_gb": int, "instances": 台数,
    "used_ocpu": int, "used_mem_gb": int,
    "after_ocpu": int, "after_memory_gb": int,
    "actions": [{instance_id, name, from_ocpu, from_memory_gb,
                 to_ocpu, to_memory_gb}, ...]}。
    feasible=False 时 actions 为空，reason 说明为什么不可行
    （目标总量低于实例数、低于 OCPU 对应的内存下限，或超过
    单台免费上限 × 台数）；已在目标内时 feasible=True 且
    actions 为空（无需降配）。
    """
    if (not isinstance(target_ocpu, int) or isinstance(target_ocpu, bool)
            or not isinstance(target_memory_gb, int)
            or isinstance(target_memory_gb, bool)):
        raise ValueError("目标 OCPU 与目标内存必须是整数")
    if target_ocpu < 1 or target_memory_gb < 1:
        raise ValueError("目标 OCPU 与目标内存都必须大于 0")

    raw = _normalize_instances(instances)
    usable = [inst for inst in raw
              if inst.get("id") and inst["ocpus"] >= 1
              and inst["memory_gb"] >= 1]
    count = len(usable)
    used_ocpu = sum(inst["ocpus"] for inst in usable)
    used_mem = sum(inst["memory_gb"] for inst in usable)
    base = {
        "target_ocpu": target_ocpu,
        "target_memory_gb": target_memory_gb,
        "instances": count,
        "used_ocpu": used_ocpu,
        "used_mem_gb": used_mem,
        "after_ocpu": used_ocpu,
        "after_memory_gb": used_mem,
        "actions": [],
    }
    if count == 0:
        return dict(base, feasible=True, reason="该账号没有运行中的 A1 实例，无需降配。")
    if used_ocpu <= target_ocpu and used_mem <= target_memory_gb:
        return dict(base, feasible=True, reason="已在目标配额内，无需降配。")
    if target_ocpu < count:
        return dict(base, feasible=False,
                    reason=f"目标 OCPU 总量（{_fmt(target_ocpu)} 核）小于"
                           f"实例数（{count} 台）：每台至少保留 1 核，"
                           "无法降到该目标。")
    if target_memory_gb < count:
        return dict(base, feasible=False,
                    reason=f"目标内存总量（{_fmt(target_memory_gb)}GB）小于"
                           f"实例数（{count} 台）：每台至少保留 1GB，"
                           "无法降到该目标。")
    if target_ocpu > A1_MAX_OCPU * count:
        return dict(base, feasible=False,
                    reason=f"目标 OCPU 总量（{_fmt(target_ocpu)} 核）超过"
                           f"单台免费上限（{_fmt(A1_MAX_OCPU)} 核）× "
                           f"{count} 台：单台降配后仍不能超过免费上限。")
    if target_memory_gb > A1_MAX_MEMORY_GB * count:
        return dict(base, feasible=False,
                    reason=f"目标内存总量（{_fmt(target_memory_gb)}GB）超过"
                           f"单台免费上限（{_fmt(A1_MAX_MEMORY_GB)}GB）× "
                           f"{count} 台：单台降配后仍不能超过免费上限。")

    # OCPU 先分：需要降时平分到目标总量，否则保持现状（不升配）。
    if used_ocpu > target_ocpu:
        new_ocpus = _even_split(
            [inst["ocpus"] for inst in usable], target_ocpu,
            [A1_MIN_OCPU] * count, [A1_MAX_OCPU] * count)
    else:
        new_ocpus = [inst["ocpus"] for inst in usable]

    # 内存再分：下限是降配后的 OCPU 数（A1.Flex 要求内存 GB >= OCPU 数）。
    mem_floors = [max(A1_MIN_MEMORY_GB, ocpu) for ocpu in new_ocpus]
    if target_memory_gb < sum(mem_floors):
        return dict(base, feasible=False,
                    reason=f"目标内存总量（{_fmt(target_memory_gb)}GB）不足："
                           f"降配后 {count} 台实例至少需要 "
                           f"{_fmt(sum(mem_floors))}GB 内存"
                           "（每台内存 GB 数不能小于其 OCPU 数）。")
    if used_mem > target_memory_gb:
        new_mems = _even_split(
            [inst["memory_gb"] for inst in usable], target_memory_gb,
            mem_floors, [A1_MAX_MEMORY_GB] * count)
    else:
        new_mems = [max(inst["memory_gb"], floor)
                    for inst, floor in zip(usable, mem_floors)]

    actions = []
    for inst, to_ocpu, to_mem in zip(usable, new_ocpus, new_mems):
        # 安全网：方案只允许降（to <= from），绝不升配；万一算出
        # 升配，宁可跳过这台也不执行。
        to_ocpu = min(to_ocpu, inst["ocpus"])
        to_mem = min(to_mem, inst["memory_gb"])
        if to_ocpu == inst["ocpus"] and to_mem == inst["memory_gb"]:
            continue
        actions.append({
            "instance_id": inst["id"],
            "name": inst["name"],
            "from_ocpu": inst["ocpus"],
            "from_memory_gb": inst["memory_gb"],
            "to_ocpu": to_ocpu,
            "to_memory_gb": to_mem,
        })
    after_ocpu = sum(new_ocpus)
    after_mem = sum(new_mems)
    return dict(base, feasible=True,
                reason="方案已算出：只降配、不删除任何实例；"
                       "运行中实例降配时会重启。",
                after_ocpu=after_ocpu, after_memory_gb=after_mem,
                actions=actions)


def execute_downscale_plan(plan, resize_fn, progress=None, notify=None,
                           stop_event=None,
                           max_attempts=DOWNSCALE_MAX_ATTEMPTS,
                           retry_delay_seconds=DOWNSCALE_RETRY_DELAY_SECONDS,
                           sleep_fn=None):
    """按方案逐台执行降配（后台线程里跑）。

    Args:
        plan: compute_downscale_plan 的返回值（含 actions）。
        resize_fn: callable(instance_id, ocpus, memory_gb)，执行
            单台降配（通常是 oci.instance.resize_instance 的包装）；
            抛 OutOfCapacityError 表示无容量（可重试），其他
            OCIError / ValueError 表示该台失败（不重试，继续下一台）。
        progress: 可选，callable(message)，进度日志回调。
        notify: 可选，callable(title, body)，结束时汇报一次
            （调用方接 Telegram 与 Bark 双通道通知）。
        stop_event: 可选，threading.Event，置位时取消剩余实例。
        max_attempts: 无容量时每台最多尝试次数（含首轮）。
        retry_delay_seconds: 无容量重试的等待间隔（秒）。
        sleep_fn: 可选，callable(seconds)，默认 time.sleep；
            测试里注入假函数可跳过真实等待。

    返回 {"status": "done" / "failed" / "cancelled", "total": 台数,
    "success_count": int, "fail_count": int, "skipped_count": int,
    "done": [实例名...], "failed": [{name, error}...],
    "skipped": [实例名...]}。status 为 done 当且仅当全部成功；
    有一台失败即 failed；中途取消即 cancelled。
    """
    if sleep_fn is None:
        sleep_fn = time.sleep

    def _log(message):
        if progress is not None:
            try:
                progress(message)
            except Exception:  # noqa: BLE001 - 进度回调失败不影响降配
                pass

    def _stopped():
        return stop_event is not None and stop_event.is_set()

    actions = list((plan or {}).get("actions") or [])
    done = []
    failed = []
    skipped = []
    for action in actions:
        name = action.get("name") or action.get("instance_id") or "?"
        if _stopped():
            skipped.append(name)
            continue
        instance_id = action.get("instance_id")
        to_ocpu = action.get("to_ocpu")
        to_mem = action.get("to_memory_gb")
        _log(f"降配「{name}」：{action.get('from_ocpu')} 核/"
             f"{action.get('from_memory_gb')}GB → {to_ocpu} 核/"
             f"{to_mem}GB（实例会重启，只降配、不删除）")
        attempts = 0
        last_error = None
        succeeded = False
        while attempts < max(1, max_attempts):
            attempts += 1
            if _stopped():
                break
            try:
                resize_fn(instance_id, to_ocpu, to_mem)
                last_error = None
                succeeded = True
                break
            except OutOfCapacityError:
                last_error = ("无容量（Out of host capacity），"
                              f"第 {attempts}/{max_attempts} 次尝试失败")
                if attempts >= max_attempts:
                    break
                _log(f"「{name}」无容量，{retry_delay_seconds} 秒后"
                     f"第 {attempts + 1} 次重试")
                if stop_event is not None:
                    if stop_event.wait(timeout=retry_delay_seconds):
                        break
                else:
                    sleep_fn(retry_delay_seconds)
            except (OCIError, ValueError) as exc:
                last_error = sanitize_error_text(str(exc))
                break
        if succeeded:
            done.append(name)
            _log(f"「{name}」降配完成（{to_ocpu} 核/{to_mem}GB）")
        elif _stopped():
            skipped.append(name)
            _log(f"「{name}」已取消，未降配")
        else:
            failed.append({"name": name, "error": last_error or "降配失败"})
            _log(f"「{name}」降配失败：{last_error or '降配失败'}")

    if _stopped() and not done and not failed:
        status = "cancelled"
    elif failed or skipped:
        status = "cancelled" if _stopped() else "failed"
    else:
        status = "done"
    result = {
        "status": status,
        "total": len(actions),
        "success_count": len(done),
        "fail_count": len(failed),
        "skipped_count": len(skipped),
        "done": done,
        "failed": failed,
        "skipped": skipped,
    }
    if notify is not None:
        try:
            title, body = _downscale_report(plan, result)
            notify(title, body)
        except Exception:  # noqa: BLE001 - 通知失败不影响任务状态
            pass
    return result


def _downscale_report(plan, result):
    """降配结束汇报文案（标题 + 正文，供 Telegram 与 Bark 双通道通知用）。

    正文只含实例名与规格变化，不含 OCID / IP 等敏感信息。
    """
    total = result.get("total") or 0
    ok = result.get("success_count") or 0
    failed = result.get("failed") or []
    skipped = result.get("skipped") or []
    status = result.get("status")
    if status == "done":
        title = "📉 A1 批量降配完成"
    elif status == "cancelled":
        title = "⏹️ A1 批量降配已取消"
    else:
        title = "⚠️ A1 批量降配未完成"
    lines = [
        f"共 {total} 台，成功 {ok} 台，失败 {len(failed)} 台，"
        f"跳过 {len(skipped)} 台。",
        "只降配，未删除任何实例；降配的运行中实例已重启。",
    ]
    for name in result.get("done") or []:
        lines.append(f"✅ {name}")
    for item in failed:
        lines.append(f"❌ {item.get('name')}：{item.get('error')}")
    for name in skipped:
        lines.append(f"⏭️ {name}：已跳过")
    return title, "\n".join(lines)
