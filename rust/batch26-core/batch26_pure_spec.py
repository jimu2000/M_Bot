#!/usr/bin/env python3
"""Reconstructed pure-logic spec: oci/a1_audit (VERSION 3.42).
Mirror of老大 spec text; ambiguities noted in SPEC.md. Fake instances only.
"""
import copy


def fmt_num(n):
    if isinstance(n, float) and n.is_integer():
        return str(int(n))
    return str(n)


def audit_account(usage):
    u = usage if isinstance(usage, dict) else {}
    cap_o = u.get("ocpu_limit") or 0
    cap_m = u.get("memory_limit_gb") or 0
    used_o = u.get("ocpu_used") or 0
    used_m = u.get("memory_used_gb") or 0
    over_o = max(0, used_o - cap_o)
    over_m = max(0, used_m - cap_m)
    insts = []
    for it in u.get("instances") or []:
        d = it if isinstance(it, dict) else {}
        insts.append({"id": d.get("id"), "name": d.get("display_name"),
                      "ocpus": d.get("ocpus"), "memoryInGBs": d.get("memory_gb"),
                      "state": "RUNNING"})
    return {"ok": True, "capOcpu": cap_o, "capMem": cap_m,
            "usedOcpu": used_o, "usedMem": used_m,
            "overOcpu": over_o, "overMem": over_m,
            "over": over_o > 0 or over_m > 0, "instances": insts}


def audit_summary(accounts):
    accts = [a for a in (accounts or []) if isinstance(a, dict)] \
        if isinstance(accounts, list) else []
    ok = [a for a in accts if a.get("ok")]
    over = [a for a in accts if a.get("over")]
    return {
        "total": len(accts), "audited": len(ok),
        "failed": len(accts) - len(ok), "over": len(over),
        "total_over_ocpu": sum(a.get("overOcpu") or 0 for a in over),
        "total_over_mem": sum(a.get("overMem") or 0 for a in over),
        "total_used_ocpu": sum(a.get("usedOcpu") or 0 for a in ok),
        "total_used_mem": sum(a.get("usedMem") or 0 for a in ok),
        "total_instances": sum(len(a.get("instances") or []) for a in ok),
    }


def normalize_instances(instances):
    out = []
    for it in instances if isinstance(instances, list) else []:
        if not isinstance(it, dict):
            continue
        d = copy.deepcopy(it)
        if d.get("ocpus") is None:
            sc = d.get("shape-config")
            if isinstance(sc, dict):
                d["ocpus"] = sc.get("ocpus")
                d["memory_gb"] = sc.get("memory-in-gbs")
        d["name"] = d.get("display_name") or d.get("name") or "?"
        d["ocpus"] = d.get("ocpus") or 0
        d["memory_gb"] = d.get("memory_gb") or 0
        out.append(d)
    return out


def even_split(values, target, floors, ceilings):
    vals = list(values or [])
    fl = list(floors or [])
    ce = list(ceilings or [])
    result = []
    for i, v in enumerate(vals):
        lo = fl[i] if i < len(fl) else 0
        hi = ce[i] if i < len(ce) else v
        result.append(max(lo, min(hi, v)))
    remaining = target
    active = list(range(len(vals)))
    while active:
        if remaining < sum(fl[i] if i < len(fl) else 0 for i in active):
            for i in active:
                result[i] = fl[i] if i < len(fl) else 0
            break
        share = remaining // len(active)
        fixed = [i for i in active
                 if result[i] <= share or (fl[i] if i < len(fl) else 0) > share]
        if not fixed:
            rem = remaining - share * len(active)
            for j, i in enumerate(sorted(active)):
                result[i] = share + (1 if j < rem else 0)
            break
        for i in fixed:
            if result[i] > share:
                result[i] = fl[i] if i < len(fl) else 0
            remaining -= result[i]
            active.remove(i)
    return result


def downscale_plan(instances, target_ocpu, target_mem):
    def base(feasible, reason, count=0, used_o=0, used_m=0,
             after_o=None, after_m=None, actions=None):
        return {"feasible": feasible, "reason": reason,
                "target_ocpu": target_ocpu, "target_memory_gb": target_mem,
                "instances": count, "used_ocpu": used_o,
                "used_memory_gb": used_m,
                "after_ocpu": used_o if after_o is None else after_o,
                "after_memory_gb": used_m if after_m is None else after_m,
                "actions": actions or []}
    if (isinstance(target_ocpu, bool) or isinstance(target_mem, bool)
            or not isinstance(target_ocpu, int)
            or not isinstance(target_mem, int)):
        return base(False, "目标 OCPU 与目标内存必须是整数")
    if target_ocpu < 1 or target_mem < 1:
        return base(False, "目标 OCPU 与目标内存都必须大于 0")
    usable = [d for d in normalize_instances(instances)
              if d.get("id") and d["ocpus"] >= 1 and d["memory_gb"] >= 1]
    count = len(usable)
    used_o = sum(d["ocpus"] for d in usable)
    used_m = sum(d["memory_gb"] for d in usable)
    if count == 0:
        return base(True, "该账号没有运行中的 A1 实例，无需降配。")
    if used_o <= target_ocpu and used_m <= target_mem:
        return base(True, "已在目标配额内，无需降配。", count, used_o, used_m)
    if target_ocpu < count:
        return base(False, f"目标 OCPU 总量（{target_ocpu} 核）小于实例数"
                    f"（{count} 台）：每台至少保留 1 核，无法降到该目标。",
                    count, used_o, used_m)
    if target_mem < count:
        return base(False, f"目标内存总量（{target_mem}GB）小于实例数"
                    f"（{count} 台）：每台至少保留 1GB，无法降到该目标。",
                    count, used_o, used_m)
    if target_ocpu > 4 * count:
        return base(False, f"目标 OCPU 总量（{target_ocpu} 核）超过单台免费上限"
                    f"（4 核）× {count} 台：单台降配后仍不能超过免费上限。",
                    count, used_o, used_m)
    if target_mem > 24 * count:
        return base(False, f"目标内存总量（{target_mem}GB）超过单台免费上限"
                    f"（24GB）× {count} 台：单台降配后仍不能超过免费上限。",
                    count, used_o, used_m)
    ocpus = [d["ocpus"] for d in usable]
    mems = [d["memory_gb"] for d in usable]
    new_o = even_split(ocpus, target_ocpu, [1] * count, [4] * count) \
        if used_o > target_ocpu else list(ocpus)
    mem_floors = [max(1, x) for x in new_o]
    if target_mem < sum(mem_floors):
        return base(False, f"目标内存总量（{target_mem}GB）不足：降配后 {count} "
                    f"台实例至少需要 {sum(mem_floors)}GB 内存"
                    "（每台内存 GB 数不能小于其 OCPU 数）。",
                    count, used_o, used_m)
    new_m = even_split(mems, target_mem, mem_floors, [24] * count) \
        if used_m > target_mem else [max(m, f) for m, f in zip(mems, mem_floors)]
    actions = []
    for d, to_o, to_m in zip(usable, new_o, new_m):
        to_o = min(to_o, d["ocpus"])
        to_m = min(to_m, d["memory_gb"])
        if to_o == d["ocpus"] and to_m == d["memory_gb"]:
            continue
        actions.append({"instance_id": d["id"], "name": d["name"],
                        "from_ocpu": d["ocpus"], "from_memory_gb": d["memory_gb"],
                        "to_ocpu": to_o, "to_memory_gb": to_m})
    return base(True, "方案已算出：只降配、不删除任何实例；"
                "运行中实例降配时会重启。", count, used_o, used_m,
                sum(new_o), sum(new_m), actions)


def format_downscale_report(result):
    r = result if isinstance(result, dict) else {}
    status = r.get("status")
    title = {"done": "📉 A1 批量降配完成",
             "cancelled": "⏹️ A1 批量降配已取消"}.get(
                 status, "⚠️ A1 批量降配未完成")
    done = r.get("done") or []
    failed = r.get("failed") or []
    skipped = r.get("skipped") or []
    total = r.get("total")
    if total is None:
        total = len(done) + len(failed) + len(skipped)
    ok = r.get("ok")
    if ok is None:
        ok = len(done)
    lines = [title,
             f"共 {total} 台，成功 {ok} 台，失败 {len(failed)} 台，"
             f"跳过 {len(skipped)} 台。",
             "只降配，未删除任何实例；降配的运行中实例已重启。"]
    for it in done:
        lines.append(f"✅ {(it or {}).get('name') if isinstance(it, dict) else it}")
    for it in failed:
        d = it if isinstance(it, dict) else {}
        lines.append(f"❌ {d.get('name')}：{d.get('error')}")
    for it in skipped:
        lines.append(f"⏭️ {(it or {}).get('name') if isinstance(it, dict) else it}：已跳过")
    return "\n".join(lines)


def dispatch(op, inp):
    inp = inp or {}
    if op == "fmt_num":
        return fmt_num(inp.get("n"))
    if op == "audit_account":
        return audit_account(inp.get("usage"))
    if op == "audit_summary":
        return audit_summary(inp.get("accounts"))
    if op == "normalize_instances":
        return normalize_instances(inp.get("instances"))
    if op == "even_split":
        return even_split(inp.get("values"), inp.get("target"),
                          inp.get("floors"), inp.get("ceilings"))
    if op == "downscale_plan":
        return downscale_plan(inp.get("instances"), inp.get("target_ocpu"),
                              inp.get("target_mem"))
    if op == "format_downscale_report":
        return format_downscale_report(inp.get("result"))
    raise ValueError(f"unknown op {op}")
