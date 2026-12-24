#!/usr/bin/env python3
"""M.Bot 成本熔断决策核 —— 脱敏 Python 规格（P0-1，公开版 v3.8 抽取）。

来源：cost_guard.py（1747 行，sha256
945ff14e867b82a27cfffc66b60e03f47ae983985f81df85c8ca1a3b730e717d）。
本文件十个目标函数及本地纯辅助函数为原文逐字抽取（AST 源片段），
是 Rust 改写的唯一规格；排除配置读写 / 通知 / 采集 / 执行层。

十个目标函数：
  normalize_cost_guard, is_protected_instance, classify_instances,
  _prioritize_targets, select_stop_targets, plan_cost_guard_downscale,
  _select_final_targets, cost_guard_due, _protected_downscale_candidates,
  _trigger_decision

本地纯辅助依赖（随附原文）：
  _profiles*, default_cost_guard, _clean_threshold, _clean_protected,
  env_protected_ips*, _resolve_home_region, _is_cross_region,
  _newest_first, _target_group, _shape_spec, _a1_totals, _parse_time
  （* 见下方注入说明）

外部依赖（原在 tgbot/billing.py 与 tgbot/config.py，材料未含原文）：
  常量 BUDGET_SGD / A1_OCPU_LIMIT / A1_MEM_LIMIT / E2_COUNT_LIMIT /
  FREE_SHAPES 的值由 cost_guard.py 注释与 test_cost_guard.py 断言确定
  （阈值默认 1.0 SGD、A1 免费 4 OCPU/24GB、E2 免费 2 台、
  免费规格仅 A1.Flex 与 E2.1.Micro）。
  NEVER_STOP_OCIDS / NEVER_STOP_NAMES 为旧保护名单：公开规格默认空集，
  生产值由 Python 薄封装经 JSON 输入注入（schema 字段
  never_stop_ocids / never_stop_names），Rust 不得写死任何真实名单。
  clean_region / cross_region_reason / unknown_home_reason 已按
  billing.py 原文模板逐字修正（老大 2026-12-25 确认），reason /
  reason_en 全文锁定，差分夹具逐值比对。
  _profiles 原读 bot_config.PROFILES、env_protected_ips 原读环境变量：
  决策核纯逻辑不碰文件/网络/环境，Rust 版一律由 JSON 输入显式传入
  profiles / env_protected_ips；本规格保留原文函数仅供对照，
  夹具通过 monkeypatch 注入。
"""

import math
import os
from datetime import datetime, timedelta, timezone

# ---- 外部常量（billing.py，值据注释与测试断言） ----
BUDGET_SGD = 1.0
A1_OCPU_LIMIT = 4
A1_MEM_LIMIT = 24
E2_COUNT_LIMIT = 2
FREE_SHAPES = ("VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro")
# 旧保护名单：默认空，生产由输入注入，禁止写死真实 OCID/名称。
NEVER_STOP_OCIDS = frozenset()
NEVER_STOP_NAMES = frozenset()


# ---- 外部纯辅助（billing.py 原文模板） ----
def clean_region(value):
    """区域名清洗：非空字符串 strip 后返回，否则 None。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def unknown_home_reason(shape, region):
    """home 区未知时 A1/E2 判定不明的双语理由（billing 原文）。"""
    return (
        f"拿不到账号 home 区，判定不了 {shape}（{region}）是否免费，"
        "只报警不自动停",
        f"home region unknown, cannot tell whether {shape} "
        f"({region}) is free; alert only, never auto-stop",
    )


def cross_region_reason(shape, region, home_region, over_quota=False):
    """跨区免费规格的判定理由（中英双语，billing 原文模板）。"""
    if shape == "VM.Standard.A1.Flex" and not over_quota:
        return (
            f"{shape} 跨区（{region}，home 区 {home_region}）："
            "计算在免费额度内免费，只收硬盘费",
            f"{shape} is cross-region ({region}, home region "
            f"{home_region}): compute is free within the tenant "
            "free quota, the boot volume is billed",
        )
    if shape == "VM.Standard.A1.Flex":
        return (
            f"{shape} 跨区（{region}，home 区 {home_region}）"
            "且超免费总量，计算+硬盘收费",
            f"{shape} is cross-region ({region}, home region "
            f"{home_region}) and over the tenant free-quota total; "
            "compute and boot volume are billed",
        )
    return (
        f"{shape} 在非 home 区 {region}（home 区 {home_region}），"
        "跨区计费证据不足，保守按付费处理（至少硬盘收费）",
        f"{shape} is in non-home region {region} (home region "
        f"{home_region}); cross-region billing evidence is "
        "insufficient, so it is conservatively treated as paid "
        "(at least the boot volume is billed)",
    )


class _BotConfig:
    """对照占位：原 _profiles 读 bot_config.PROFILES；规格调用方
    必须显式传 profiles，Rust 版由 JSON 输入传入。"""
    PROFILES = []


bot_config = _BotConfig()

# ---- 以下常量与函数为 cost_guard.py v3.8 原文抽取 ----

COST_GUARD_DEFAULT_THRESHOLD = BUDGET_SGD

COST_GUARD_INTERVALS = (1, 2, 6, 24)

COST_GUARD_DEFAULT_INTERVAL_HOURS = 1

COST_GUARD_ACTIONS = ("alert_only", "alert_stop")

COST_GUARD_SCOPES = ("paid_only", "include_free")

COST_GUARD_STOP_ORDERS = (
    "downscale_delete", "downscale_stop", "stop_direct",
    "downscale_only")

COST_GUARD_A1_MIN_OCPU = 1

COST_GUARD_A1_MIN_MEMORY_GB = 6

COST_GUARD_RETRIGGER_GUARD_MINUTES = 10

COST_GUARD_COST_INCREASE_EPSILON = 0.0001

COST_GUARD_MAX_RECORDS = 50

COST_GUARD_MAX_CHECK_LOG = 200

COST_GUARD_PROTECTED_IPS_ENV = "MBOT_PROTECTED_DD_IPS"


# [纯辅助依赖] 原文行 196-198
def _profiles(profiles=None):
    return list(profiles) if profiles is not None else list(
        bot_config.PROFILES)

# [纯辅助依赖] 原文行 201-220
def default_cost_guard(profiles=None):
    """成本熔断默认配置：关、每小时、先降配仍超额则删最新。"""
    return {
        "enabled": False,
        "check_interval_hours": COST_GUARD_DEFAULT_INTERVAL_HOURS,
        "action": "alert_stop",
        "scope": "paid_only",
        "stop_order": "downscale_delete",
        "protected_last_downscale": True,
        "release_unbound_ips": False,
        "delete_excess_volumes": False,
        "thresholds": {name: COST_GUARD_DEFAULT_THRESHOLD
                       for name in _profiles(profiles)},
        "protected": [],
        "chat_id": None,
        "last_checked_at": None,
        "last_triggered_by_profile": {},
        "records": [],
        "check_log": [],
    }

# [纯辅助依赖] 原文行 223-235
def _clean_threshold(value):
    # bool 是 int 子类，True 会被 float() 变成 1.0；NaN 的大小比较
    # 恒为 False，能穿过下面的范围检查，让熔断比较永远不成立
    # （静默失效）。两者都必须拒绝，只接受有限正数。
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0 or number > 100000:
        return None
    return round(number, 4)

# [纯辅助依赖] 原文行 238-248
def _clean_protected(value):
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for entry in value:
        text = str(entry or "").strip()
        if text and len(text) <= 255 and text not in out:
            out.append(text)
        if len(out) >= 100:
            break
    return out

# [目标函数] 原文行 251-303
def normalize_cost_guard(raw, profiles=None):
    """把任意原始配置归一化为完整配置（非法字段回退默认值）。"""
    cfg = default_cost_guard(profiles)
    if not isinstance(raw, dict):
        return cfg
    cfg["enabled"] = bool(raw.get("enabled"))
    try:
        interval = int(raw.get("check_interval_hours"))
    except (TypeError, ValueError):
        interval = COST_GUARD_DEFAULT_INTERVAL_HOURS
    cfg["check_interval_hours"] = (
        interval if interval in COST_GUARD_INTERVALS
        else COST_GUARD_DEFAULT_INTERVAL_HOURS)
    cfg["action"] = (raw.get("action")
                     if raw.get("action") in COST_GUARD_ACTIONS
                     else "alert_stop")
    cfg["scope"] = (raw.get("scope")
                    if raw.get("scope") in COST_GUARD_SCOPES
                    else "paid_only")
    # 旧版已开启的配置没有新字段：不能升级后静默变成删机/降主力机，
    # 保持旧行为（先降配后停机、保护机不降），用户确认后再切换。
    # 新配置/已关闭配置才用用户定的新默认值，开启时须确认警告。
    legacy_enabled = bool(raw.get("enabled")) \
        and "stop_order" not in raw
    cfg["stop_order"] = (
        raw.get("stop_order")
        if raw.get("stop_order") in COST_GUARD_STOP_ORDERS
        else "downscale_stop" if legacy_enabled
        else "downscale_delete")
    cfg["protected_last_downscale"] = bool(
        raw.get("protected_last_downscale", not legacy_enabled))
    cfg["release_unbound_ips"] = bool(raw.get("release_unbound_ips"))
    cfg["delete_excess_volumes"] = bool(
        raw.get("delete_excess_volumes"))
    thresholds = raw.get("thresholds")
    if isinstance(thresholds, dict):
        for name in cfg["thresholds"]:
            cleaned = _clean_threshold(thresholds.get(name))
            if cleaned is not None:
                cfg["thresholds"][name] = cleaned
    cfg["protected"] = _clean_protected(raw.get("protected"))
    cfg["chat_id"] = raw.get("chat_id")
    cfg["last_checked_at"] = raw.get("last_checked_at")
    triggered = raw.get("last_triggered_by_profile")
    cfg["last_triggered_by_profile"] = (
        triggered if isinstance(triggered, dict) else {})
    records = raw.get("records")
    cfg["records"] = (records[-COST_GUARD_MAX_RECORDS:]
                      if isinstance(records, list) else [])
    check_log = raw.get("check_log")
    cfg["check_log"] = (check_log[-COST_GUARD_MAX_CHECK_LOG:]
                        if isinstance(check_log, list) else [])
    return cfg

# [纯辅助依赖] 原文行 425-429
def env_protected_ips():
    """环境变量里的主力机 IP 名单（永远受保护，面板不可编辑）。"""
    raw = os.environ.get(COST_GUARD_PROTECTED_IPS_ENV) or ""
    return {part.strip() for part in raw.replace(",", " ").split()
            if part.strip()}

# [目标函数] 原文行 432-451
def is_protected_instance(inst, cfg):
    """实例是否受保护：OCID / 显示名 / 公网 IP 命中任一名单。

    名单来源：配置 protected（用户维护，可填 OCID、显示名或 IP）、
    环境变量主力机 IP、账单模块旧保护名单（OCID + 显示名兼容）。
    """
    if not isinstance(inst, dict):
        return False
    entries = set((cfg or {}).get("protected") or [])
    if inst.get("id") and inst["id"] in entries:
        return True
    if inst.get("id") in NEVER_STOP_OCIDS:
        return True
    name = inst.get("display-name") or inst.get("name")
    if name and (name in entries or name in NEVER_STOP_NAMES):
        return True
    ip = inst.get("public-ip") or inst.get("public_ip")
    if ip and (ip in entries or ip in env_protected_ips()):
        return True
    return False

# [纯辅助依赖] 原文行 454-464
def _resolve_home_region(instances, home_region=None):
    """home 区：显式参数优先，其次实例记录上已盖的 home_region。"""
    cleaned = clean_region(home_region)
    if cleaned:
        return cleaned
    for rec in instances or []:
        if isinstance(rec, dict):
            cleaned = clean_region(rec.get("home_region"))
            if cleaned:
                return cleaned
    return None

# [纯辅助依赖] 原文行 467-470
def _is_cross_region(rec, home_region):
    """实例是否在非 home 区（home 区未知时不算跨区，按判定不明）。"""
    region = clean_region((rec or {}).get("region"))
    return bool(home_region and region and region != home_region)

# [目标函数] 原文行 473-627
def classify_instances(instances, home_region=None):
    """给运行中实例判定 paid / free / uncertain（纯函数）。

    instances：跨区域合并的实例记录（dict，含 shape / lifecycle-state /
    shape-config / time-created / region）。home_region 为该账号
    home 区（profile 配置的 region）；不传时取记录上已盖的
    home_region，仍拿不到则 A1/E2 记 uncertain 只报警、绝不
    自动停/删。返回新列表，每项多 classification / reason /
    reason_en / home_region / cross_region 字段：
      - 非免费规格（非 A1.Flex / E2.1.Micro）：paid；
      - A1 计算免费额度按租户总量分配（含跨区），创建时间
        先后占用 4 OCPU / 24GB：home 区额度内 free、超额
        paid；跨区额度内 paid 但只收硬盘费（billing_kind=
        disk_only、compute_free=True），跨区超额 paid 且
        计算+硬盘收费；规格/创建时间缺失归属不明记 uncertain；
      - 非 home 区 E2.1.Micro：paid（证据不足保守判定，
        billing_kind=cross_e2_uncertain）；
      - home 区 E2.1.Micro：按创建时间前 2 台 free，其余 paid；
        创建时间缺失且总数超 2 台时记 uncertain；
      - 非 RUNNING：not_running（不停也不报警）。
    uncertain 只报警、绝不自动停。
    """
    home_region = _resolve_home_region(instances, home_region)
    out = []
    for inst in instances or []:
        rec = dict(inst)
        rec["classification"] = "not_running"
        rec["reason"] = "非运行中"
        rec["reason_en"] = "not running"
        rec["home_region"] = home_region
        rec["cross_region"] = _is_cross_region(rec, home_region)
        out.append(rec)
    running = [r for r in out
               if r.get("lifecycle-state") == "RUNNING"]
    # 非免费规格直接付费（任何区域都收费）。
    for rec in running:
        if rec.get("shape") not in FREE_SHAPES:
            rec["classification"] = "paid"
            rec["reason"] = f"非免费规格 {rec.get('shape')}"
            rec["reason_en"] = f"non-free shape {rec.get('shape')}"
    # 免费规格先分跨区 / home 区 / home 区未知三组。
    def split_free(shape):
        cross, home, unknown = [], [], []
        for rec in running:
            if rec.get("shape") != shape:
                continue
            if not home_region or not clean_region(rec.get("region")):
                rec["classification"] = "uncertain"
                rec["reason"], rec["reason_en"] = unknown_home_reason(
                    shape, rec.get("region"))
                unknown.append(rec)
            elif rec.get("region") != home_region:
                rec["cross_region"] = True
                if shape == "VM.Standard.E2.1.Micro":
                    rec["classification"] = "paid"
                    rec["billing_kind"] = "cross_e2_uncertain"
                    rec["reason"], rec["reason_en"] = \
                        cross_region_reason(
                            shape, rec.get("region"), home_region)
                cross.append(rec)
            else:
                home.append(rec)
        return cross, home, unknown

    # A1：计算免费额度按租户总量分配（含跨区），创建时间先后占用。
    cross_a1, home_a1, _unknown_a1 = split_free(
        "VM.Standard.A1.Flex")
    a1 = cross_a1 + home_a1
    a1_missing_time = any(not r.get("time-created") for r in a1)
    used_ocpu = 0.0
    used_mem = 0.0
    allocation_unknown = False
    for rec in sorted(a1, key=lambda r: r.get("time-created") or "9999"):
        shape_config = rec.get("shape-config") or {}
        ocpus = shape_config.get("ocpus")
        mem = shape_config.get("memory-in-gbs")
        if ocpus is None or mem is None:
            rec["classification"] = "uncertain"
            rec["reason"] = "A1 规格配置缺失，判定不了是否超免费额度"
            rec["reason_en"] = (
                "A1 shape config missing; cannot tell whether it "
                "exceeds the free quota")
            allocation_unknown = True
            continue
        if allocation_unknown or (a1_missing_time
                                  and len(a1) > 1):
            # 有实例的额度占用不明，后面的归属都不可靠：只报警。
            # 单台 A1 且创建时间缺失时仍可按自身规格判定（下面）。
            if len(a1) > 1:
                rec["classification"] = "uncertain"
                rec["reason"] = "A1 免费额度归属不明（有实例缺创建时间/规格）"
                rec["reason_en"] = (
                    "A1 free-quota allocation unclear (an instance "
                    "lacks creation time or shape config)")
                continue
        within = (used_ocpu + ocpus <= A1_OCPU_LIMIT
                  and used_mem + mem <= A1_MEM_LIMIT)
        rec["compute_free"] = within
        if rec.get("cross_region"):
            # 跨区仍有硬盘费：额度内只收硬盘、超额计算+硬盘，
            # 都记 paid 并优先处理，绝不判免费逃过熔断。
            rec["classification"] = "paid"
            rec["billing_kind"] = (
                "disk_only" if within else "compute_and_disk")
            rec["reason"], rec["reason_en"] = cross_region_reason(
                "VM.Standard.A1.Flex", rec.get("region"),
                home_region, over_quota=not within)
        elif within:
            rec["classification"] = "free"
            rec["reason"] = "A1 在租户 4 OCPU / 24GB 免费额度内"
            rec["reason_en"] = (
                "A1 within the tenant 4 OCPU / 24 GB free quota")
        else:
            rec["classification"] = "paid"
            rec["billing_kind"] = "compute_and_disk"
            rec["reason"] = (
                f"A1 超租户免费额度总量（{ocpus} OCPU / {mem} GB，"
                f"免费额度已被占用 {used_ocpu} OCPU / {used_mem} GB）")
            rec["reason_en"] = (
                f"A1 over the tenant free-quota total ({ocpus} "
                f"OCPU / {mem} GB; quota already used {used_ocpu} "
                f"OCPU / {used_mem} GB)")
        used_ocpu += ocpus
        used_mem += mem
    # E2：只统计 home 区前 2 台免费，跨区不占台数。
    _cross_e2, e2, _unknown_e2 = split_free("VM.Standard.E2.1.Micro")
    if len(e2) <= E2_COUNT_LIMIT:
        for rec in e2:
            rec["classification"] = "free"
            rec["reason"] = "E2.1.Micro 在 home 区免费 2 台内"
            rec["reason_en"] = (
                "E2.1.Micro within the home-region free 2 instances")
    elif any(not r.get("time-created") for r in e2):
        for rec in e2:
            rec["classification"] = "uncertain"
            rec["reason"] = "E2 超 2 台但有实例缺创建时间，判定不了哪台超额"
            rec["reason_en"] = (
                "more than 2 home-region E2 instances but one lacks "
                "creation time; cannot tell which is over quota")
    else:
        for idx, rec in enumerate(sorted(
                e2, key=lambda r: r.get("time-created") or "")):
            if idx < E2_COUNT_LIMIT:
                rec["classification"] = "free"
                rec["reason"] = "E2.1.Micro 在 home 区免费 2 台内"
                rec["reason_en"] = (
                    "E2.1.Micro within the home-region free "
                    "2 instances")
            else:
                rec["classification"] = "paid"
                rec["reason"] = "E2.1.Micro 超 home 区免费 2 台"
                rec["reason_en"] = (
                    "E2.1.Micro over the home-region free "
                    "2 instances")
    return out

# [纯辅助依赖] 原文行 629-635
def _newest_first(records):
    """按创建时间倒序；缺创建时间排最后（不冒充最新）。"""
    return sorted(
        records or [],
        key=lambda r: (bool(r.get("time-created")),
                       r.get("time-created") or ""),
        reverse=True)

# [纯辅助依赖] 原文行 638-646
def _target_group(rec, home_region):
    """止损优先级分组：跨区付费 0、home 区付费 1、免费 2。"""
    if rec.get("classification") == "paid" and (
            rec.get("cross_region")
            or _is_cross_region(rec, home_region)):
        return 0
    if rec.get("classification") == "paid":
        return 1
    return 2

# [目标函数] 原文行 649-654
def _prioritize_targets(records, home_region=None):
    """止损目标排序：跨区付费机器最前（不论新旧，组内最新优先），
    其次 home 区付费/超额（最新优先），含免费范围的免费机器最后。"""
    home_region = _resolve_home_region(records, home_region)
    return sorted(_newest_first(records),
                  key=lambda r: _target_group(r, home_region))

# [目标函数] 原文行 657-679
def select_stop_targets(classified, cfg, home_region=None):
    """从判定结果里选止损目标，返回 (targets, skipped_protected,
    uncertain)。保护名单永远豁免（跨区机器也一样）；uncertain
    永不降/停/删；targets 跨区付费优先、组内最新优先，之后
    home 区付费/超额（最新优先），免费机器最后。"""
    home_region = _resolve_home_region(classified, home_region)
    targets, skipped, uncertain = [], [], []
    for rec in classified or []:
        if rec.get("classification") == "uncertain":
            uncertain.append(rec)
            continue
        wanted = rec.get("classification") == "paid" or (
            cfg.get("scope") == "include_free"
            and rec.get("classification") == "free")
        if not wanted:
            continue
        if is_protected_instance(rec, cfg):
            skipped.append(rec)
        else:
            targets.append(rec)
    return (_prioritize_targets(targets, home_region),
            _newest_first(skipped),
            _newest_first(uncertain))

# [纯辅助依赖] 原文行 681-683
def _shape_spec(rec):
    cfg = rec.get("shape-config") or {}
    return cfg.get("ocpus"), cfg.get("memory-in-gbs")

# [纯辅助依赖] 原文行 686-703
def _a1_totals(classified, home_region=None):
    """运行中 A1 的已知规格总量（保护/免费/付费都算）。

    A1 计算免费额度按租户总量算（含跨区），故统计全部区域；
    home_region 参数保留兼容旧调用，不再过滤区域。
    """
    total_ocpu = 0
    total_mem = 0
    for rec in classified or []:
        if rec.get("shape") != "VM.Standard.A1.Flex" \
                or rec.get("lifecycle-state") != "RUNNING":
            continue
        ocpus, mem = _shape_spec(rec)
        if isinstance(ocpus, (int, float)) \
                and isinstance(mem, (int, float)):
            total_ocpu += ocpus
            total_mem += mem
    return total_ocpu, total_mem

# [目标函数] 原文行 706-810
def plan_cost_guard_downscale(classified, targets, protected=False,
                              home_region=None):
    """算降配动作：跨区付费 A1 优先、组内最新优先。

    默认只动 targets 里未受保护的付费 A1；protected=True 时只动
    保护 A1（最后底线，判定不明除外）。E2 与非 Flex 跳过。
    按租户 A1 总量算超额，逐台吸收超额；跨区超额 A1 直接
    降到最低 1c6g 减少计算费；跨区额度内只收硬盘费，降配
    不省计算费，跳过降配直接进删除/停机步止硬盘费。任一维度绝不升配。保护机在规格已回额度内但金额
    仍超的最后底线场景，只把最新一台高于下限的保护 A1 降到
    1c6g，下一轮再处理下一台。返回 actions（供
    execute_downscale_plan 执行，含 region、判定理由与内部
    _record 引用）。
    """
    home_region = _resolve_home_region(
        list(classified or []) + list(targets or []), home_region)
    total_ocpu, total_mem = _a1_totals(classified, home_region)

    def make_action(rec, to_ocpu, to_mem):
        cross = _target_group(rec, home_region) == 0
        action = {
            "instance_id": rec.get("id"),
            "name": rec.get("display-name") or rec.get("name") or "?",
            "region": rec.get("region"),
            "home_region": home_region,
            "cross_region": cross,
            "from_ocpu": _shape_spec(rec)[0],
            "from_memory_gb": _shape_spec(rec)[1],
            "to_ocpu": int(to_ocpu),
            "to_memory_gb": int(to_mem),
            "reason": rec.get("reason"),
            "reason_en": rec.get("reason_en"),
            "_record": rec,
        }
        if cross:
            action["reason"] = (
                (rec.get("reason") or "")
                + "；跨区 A1 降配后仍有硬盘费，优先进入"
                  "删除/停机步")
            action["reason_en"] = (
                (rec.get("reason_en") or "")
                + "; a cross-region A1 still bills its boot "
                  "volume after downscaling and is "
                  "deleted/stopped first")
        return action

    if protected and total_ocpu <= A1_OCPU_LIMIT \
            and total_mem <= A1_MEM_LIMIT:
        for rec in _prioritize_targets(targets, home_region):
            if rec.get("shape") != "VM.Standard.A1.Flex" \
                    or rec.get("classification") == "uncertain":
                continue
            from_ocpu, from_mem = _shape_spec(rec)
            if not isinstance(from_ocpu, (int, float)) \
                    or not isinstance(from_mem, (int, float)):
                continue
            to_ocpu = min(int(from_ocpu), COST_GUARD_A1_MIN_OCPU)
            to_mem = min(int(from_mem), COST_GUARD_A1_MIN_MEMORY_GB)
            if to_ocpu == from_ocpu and to_mem == from_mem:
                continue
            return [make_action(rec, to_ocpu, to_mem)]
        return []
    actions = []
    for rec in _prioritize_targets(targets, home_region):
        if rec.get("shape") != "VM.Standard.A1.Flex" \
                or (rec.get("classification") == "uncertain"
                    if protected
                    else rec.get("classification") != "paid"):
            continue
        from_ocpu, from_mem = _shape_spec(rec)
        if not isinstance(from_ocpu, (int, float)) \
                or not isinstance(from_mem, (int, float)):
            continue
        if rec.get("billing_kind") == "disk_only":
            # 跨区额度内只收硬盘费：降配不省计算费，跳过降配，
            # 直接进删除/停机步止硬盘费。
            continue
        if _target_group(rec, home_region) == 0:
            # 跨区超额 A1：降到下限减少计算费，后续优先删/停。
            to_ocpu = min(int(from_ocpu), COST_GUARD_A1_MIN_OCPU)
            to_mem = min(int(from_mem), COST_GUARD_A1_MIN_MEMORY_GB)
            if to_ocpu == from_ocpu and to_mem == from_mem:
                continue
            actions.append(make_action(rec, to_ocpu, to_mem))
            continue
        excess_ocpu = max(0, total_ocpu - A1_OCPU_LIMIT)
        excess_mem = max(0, total_mem - A1_MEM_LIMIT)
        if excess_ocpu <= 0 and excess_mem <= 0:
            continue
        to_ocpu = from_ocpu
        to_mem = from_mem
        if excess_ocpu > 0:
            to_ocpu = max(COST_GUARD_A1_MIN_OCPU,
                          int(from_ocpu - excess_ocpu))
            to_ocpu = min(int(from_ocpu), to_ocpu)
        if excess_mem > 0:
            to_mem = max(COST_GUARD_A1_MIN_MEMORY_GB,
                         int(from_mem - excess_mem))
            to_mem = min(int(from_mem), to_mem)
        if to_ocpu == from_ocpu and to_mem == from_mem:
            continue
        actions.append(make_action(rec, to_ocpu, to_mem))
        total_ocpu -= from_ocpu - to_ocpu
        total_mem -= from_mem - to_mem
    return actions

# [目标函数] 原文行 812-902
def _select_final_targets(classified, cfg, initial_targets,
                          home_region=None):
    """降配后选最终停机/删除目标：跨区付费最前，组内最新优先。

    - downscale_only：无最终目标；
    - stop_direct：合格目标全部，跨区付费优先、组内最新优先；
    - 先降配两档：按降配后规格重算。跨区机仍有硬盘费，
      永远进入最终步且排最前；home 区只处理足够回到免费额度
      内的最新机器（A1 按租户总量、E2 按 home 区台数；
      非免费规格每台都付费，全部处理）；home 区降配已回额度
      内则不再停/删 home 区机器。原本无付费、仅因含免费范围
      入选时，沿用旧行为处理免费目标（排最后）。
    """
    home_region = _resolve_home_region(
        list(classified or []) + list(initial_targets or []),
        home_region)
    order = cfg.get("stop_order") or "downscale_delete"
    if order == "downscale_only":
        return []
    if order == "stop_direct":
        return _prioritize_targets(initial_targets, home_region)
    initially_paid = any(
        r.get("classification") == "paid"
        for r in initial_targets or [])
    reclassified = classify_instances(classified, home_region)
    # 降配成功后规格已写回 _record；用同一批记录重判，但保留
    # ip_unknown 的保守降级（保护名单核对不了只报警）。
    by_id = {r.get("id"): r for r in classified or []}
    for rec in reclassified:
        original = by_id.get(rec.get("id")) or {}
        if original.get("ip_unknown") \
                and rec.get("classification") in ("paid", "free"):
            rec["classification"] = "uncertain"
            rec["reason"] = "公网 IP 查不到，保护名单核对不了"
            rec["reason_en"] = (
                "public IP unknown; cannot verify the protected list")
        # 把重判结果同步回原记录，通知/记录用最新 reason。
        if original:
            original["classification"] = rec["classification"]
            original["reason"] = rec["reason"]
            original["reason_en"] = rec.get("reason_en")
            original["cross_region"] = rec.get("cross_region")
            original["billing_kind"] = rec.get("billing_kind")
            original["compute_free"] = rec.get("compute_free")
            original["home_region"] = rec.get("home_region")
    remaining, _skipped, _uncertain = select_stop_targets(
        reclassified, dict(cfg, scope="paid_only"), home_region)
    # select 返回的是重判副本；映射回原记录（规格/区域一致）。
    remaining = [by_id.get(r.get("id"), r) for r in remaining]
    if not remaining:
        if not initially_paid and cfg.get("scope") == "include_free":
            return _prioritize_targets(initial_targets, home_region)
        return []
    total_ocpu, total_mem = _a1_totals(classified, home_region)
    e2_running = sum(
        1 for r in classified or []
        if r.get("shape") == "VM.Standard.E2.1.Micro"
        and r.get("lifecycle-state") == "RUNNING"
        and (not home_region or r.get("region") == home_region))
    final = []
    for rec in _prioritize_targets(remaining, home_region):
        shape = rec.get("shape")
        cross = _target_group(rec, home_region) == 0
        if shape == "VM.Standard.A1.Flex" and not cross:
            if total_ocpu <= A1_OCPU_LIMIT \
                    and total_mem <= A1_MEM_LIMIT:
                continue
            ocpus, mem = _shape_spec(rec)
            final.append(rec)
            if isinstance(ocpus, (int, float)):
                total_ocpu -= ocpus
            if isinstance(mem, (int, float)):
                total_mem -= mem
        elif shape == "VM.Standard.E2.1.Micro" and not cross:
            if e2_running <= E2_COUNT_LIMIT:
                continue
            final.append(rec)
            e2_running -= 1
        else:
            # 跨区付费（含只收硬盘费的跨区 A1）与 home 区
            # 非免费规格：每台都有费用，全部处理，跨区排最前。
            # 跨区 A1 删除后释放租户免费总量，后面的 home 机
            # 按释放后的总量判定，避免多删。
            final.append(rec)
            if shape == "VM.Standard.A1.Flex":
                ocpus, mem = _shape_spec(rec)
                if isinstance(ocpus, (int, float)):
                    total_ocpu -= ocpus
                if isinstance(mem, (int, float)):
                    total_mem -= mem
    return final

# [纯辅助依赖] 原文行 904-913
def _parse_time(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

# [目标函数] 原文行 916-925
def cost_guard_due(cfg, now=None):
    """是否到检查时间：已开启且距上次检查达到设定频率。"""
    if not cfg.get("enabled"):
        return False
    now = now or datetime.now(timezone.utc)
    last = _parse_time(cfg.get("last_checked_at"))
    if last is None:
        return True
    return now - last >= timedelta(
        hours=cfg.get("check_interval_hours") or 1)

# [目标函数] 原文行 928-941
def _protected_downscale_candidates(classified, cfg,
                                    home_region=None):
    """保护 A1 候选（跨区优先、组内最新优先）；判定不明时返回
    空，绝不降保护机。"""
    if any(r.get("classification") == "uncertain"
           and r.get("lifecycle-state") == "RUNNING"
           for r in classified or []):
        return []
    return _prioritize_targets([
        r for r in classified or []
        if r.get("lifecycle-state") == "RUNNING"
        and r.get("shape") == "VM.Standard.A1.Flex"
        and r.get("classification") != "uncertain"
        and is_protected_instance(r, cfg)], home_region)

# [目标函数] 原文行 944-1002
def _trigger_decision(cfg, profile, now, cost, classified, targets,
                      force=False, home_region=None):
    """持续熔断的本轮触发判定，返回 (should_trigger, info)。

    每轮都已重新列实例并按最新优先选目标。规则：
      - 手动 force 或本月首次超阈值：触发；
      - 金额比上轮又增加，或出现上一轮没有的新合格机器：触发
        （第二天继续删新机器，绝不被旧 24 小时冷却挡住）；
      - 金额仍超且还有可推进的止损动作（可降配，或最终步可
        停/删）：触发，继续处理剩余最新机器；
      - 只剩保护/免费/判定不明，或只报警/只降配已无可推进动作，
        且金额未增加、无新机器：不重复触发；
      - 同一检查周期 10 分钟内的重复调用，若金额未增加且无新
        机器，防抖跳过；金额增加或新机器出现仍可触发。
    """
    entry = (cfg.get("last_triggered_by_profile") or {}).get(profile)
    if force or not isinstance(entry, dict) \
            or entry.get("month") != now.strftime("%Y-%m"):
        return True, {"cost_increased": True, "new_targets": True,
                      "reason": "first_or_forced"}
    try:
        last_cost = float(entry.get("cost"))
    except (TypeError, ValueError):
        last_cost = None
    cost_increased = last_cost is None or float(cost) > (
        last_cost + COST_GUARD_COST_INCREASE_EPSILON)
    last_target_ids = set(entry.get("target_ids") or [])
    target_ids = {r.get("id") for r in targets or [] if r.get("id")}
    last_at = _parse_time(entry.get("at"))
    new_targets = bool(target_ids - last_target_ids) or any(
        (_parse_time(r.get("time-created")) or now) > last_at
        for r in targets or [] if last_at is not None)
    order = cfg.get("stop_order") or "downscale_delete"
    can_progress = False
    if cfg.get("action") == "alert_stop" and targets:
        if order in ("downscale_delete", "downscale_stop",
                     "stop_direct"):
            can_progress = True
        elif order == "downscale_only":
            can_progress = bool(plan_cost_guard_downscale(
                classified, targets, home_region=home_region))
    if cfg.get("action") == "alert_stop" \
            and cfg.get("protected_last_downscale", True):
        candidates = _protected_downscale_candidates(
            classified, cfg, home_region)
        if plan_cost_guard_downscale(
                classified, candidates, protected=True,
                home_region=home_region):
            can_progress = True
    info = {"cost_increased": cost_increased,
            "new_targets": new_targets,
            "can_progress": can_progress}
    if last_at is not None and now - last_at < timedelta(
            minutes=COST_GUARD_RETRIGGER_GUARD_MINUTES) \
            and not cost_increased and not new_targets:
        return False, dict(info, reason="same_cycle_guard")
    if cost_increased or new_targets or can_progress:
        return True, dict(info, reason="continuous")
    return False, dict(info, reason="no_new_cost_or_target")
