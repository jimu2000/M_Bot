#!/usr/bin/env python3
"""成本熔断（金额止损）：消费超阈值时报警并按顺序止损。

设计（用户确认，三条硬限制都做成可选项）：
  1. OCI 成本数据延迟（Usage API 滞后几小时）→ 检查频率可选项
     （每小时 / 每 2 小时 / 每 6 小时 / 每天，默认每小时），只能定时查；
  2. 停机只停计算费，启动盘 / 未绑保留 IP 照样收费 → 止损深度
     可选项（默认只停机；释放未绑保留 IP、删除多余启动盘各自
     单独勾选 + 二次确认，默认关）；
  3. A1 停了可能没容量起不来 → 停机范围可选项（默认只停付费 /
     超免费额度实例；含免费实例须二次确认容量风险）+ 保护名单
     （名单内永不自动停；环境变量 MBOT_PROTECTED_DD_IPS 里的
     主力机 IP 永远受保护，不受名单编辑影响）。

安全规则：
  - 总开关默认关，开启须确认；触发动作默认“报警 + 自动止损”，
    可改只报警。报警走 TG + Bark 双通道。
  - 止损顺序默认先降配、仍超额则删除最新合格机器，目标按创建
    时间从新到旧；也可改先降配后停机、直接停机或只降配。
    成本熔断总开关默认关、开启须确认并明确警告默认顺序会删机；
    删除只删到按规格回到免费额度内为止，绝不多删。保护机器是
    最后底线：非保护手段用尽且金额仍超，可选“保护机最后降配”
    （默认开）只降配保护 A1，永不删除/停机保护机器。
  - 跨区计费口径（账单实证）：A1 计算免费额度按租户总量算
    （含跨区），总量在额度内跨区机计算免费、只收非 home 区
    启动盘硬盘费，总量超额度时超额部分计算+硬盘都收费。
    跨区机仍有费用、记付费且是止损第一优先（不论新旧排在
    home 区前面，组内最新优先）；额度内跨区机降配不省计算
    费，跳过降配直接进删除/停机步止硬盘费。E2 跨区证据
    不足，保守记付费并注明不确定。拿不到 home 区时 A1/E2
    判定不明，只报警。
  - 判定不了是否付费的实例（规格配置缺失、创建时间缺失导致
    免费额度归属不明、公网 IP 查不到导致保护名单无法核对）只
    报警、不自动停，宁可漏停不可误停免费主力机。
  - 删盘只删孤儿启动盘（未挂载），且仅当该区域启动盘总量超过
    200GB 免费额度时删到额度内为止；挂在实例上的盘永不删。
  - 释放 IP 只删未绑定的保留 IP；已绑定的永不删。

配置与触发记录存在 DATA_DIR/cost_guard.json（0600，原子写）。
本模块同步逻辑，定时检查复用机器人每 10 分钟的
check_instances_job（频率门控在本模块），网页端可手动立即检查。
"""

import json
import logging
import math
import os
from datetime import datetime, timedelta, timezone

from tgbot import config as bot_config
from tgbot._secure_io import atomic_write_json, ensure_dir_mode
from tgbot.billing import (
    A1_MEM_LIMIT,
    A1_OCPU_LIMIT,
    BUDGET_SGD,
    E2_COUNT_LIMIT,
    FREE_SHAPES,
    NEVER_STOP_NAMES,
    NEVER_STOP_OCIDS,
    clean_region,
    cross_region_reason,
    fetch_mtd_cost,
    list_subscribed_regions,
    profile_home_region,
    unknown_home_reason,
)
from oci.a1_audit import execute_downscale_plan
from oci.instance import (
    list_instances,
    resize_instance,
    stop_instance,
    terminate_instance,
)
from oci.network import (
    attach_public_ips,
    delete_public_ip,
    list_unbound_reserved_ips,
)
from oci.volume import (
    FREE_BOOT_VOLUME_GB,
    delete_boot_volume,
    list_orphan_boot_volumes,
    total_boot_volume_gb,
)

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# Cost guard config file (under DATA_DIR). 成本熔断配置文件（DATA_DIR 下）。
COST_GUARD_FILE = "cost_guard.json"
# Default monthly threshold per account (SGD, same as the budget).
# 每账号月度金额阈值默认值（SGD，与现预算一致）。
COST_GUARD_DEFAULT_THRESHOLD = BUDGET_SGD
# Check interval options (hours): cost data lags by hours, so checks
# are periodic only. 检查频率可选项（小时）：成本数据滞后几小时，
# 只能定时查。
COST_GUARD_INTERVALS = (1, 2, 6, 24)
COST_GUARD_DEFAULT_INTERVAL_HOURS = 1
# Trigger actions: alert only / alert + graceful stop.
# 触发动作：只报警 / 报警 + 自动停机。
COST_GUARD_ACTIONS = ("alert_only", "alert_stop")
COST_GUARD_ACTION_LABELS = {
    "alert_only": {"zh": "只报警", "en": "Alert only"},
    "alert_stop": {"zh": "报警 + 自动止损",
                   "en": "Alert + auto-remediate"},
}
# Stop scopes: paid / over-free-quota only (default) / include free
# instances (capacity-risk acknowledgement required).
# 停机范围：只停付费/超免费额度（默认）/ 含免费实例（须确认容量风险）。
COST_GUARD_SCOPES = ("paid_only", "include_free")
COST_GUARD_SCOPE_LABELS = {
    "paid_only": {"zh": "只停付费/超免费额度实例",
                  "en": "Paid / over-free-quota instances only"},
    "include_free": {"zh": "含免费实例（含 A1）",
                     "en": "Include free instances (incl. A1)"},
}
# Remediation order: downscale first, then delete if still over
# quota (user-chosen default); downscale then stop; stop directly;
# or downscale only. Targets are always newest first.
# 止损顺序：先降配、仍超额则删除（用户定，默认）/ 先降配后停机
# （只停不删）/ 直接停机 / 只降配不停止；目标一律最新优先。
COST_GUARD_STOP_ORDERS = (
    "downscale_delete", "downscale_stop", "stop_direct",
    "downscale_only")
COST_GUARD_STOP_ORDER_LABELS = {
    "downscale_delete": {
        "zh": "先降配，仍超额则删除机器（跨区优先、组内最新优先，会删机）",
        "en": "Downscale first; if still over quota, delete "
              "(cross-region first, newest first in group; "
              "deletes instances)"},
    "downscale_stop": {"zh": "先降配，后停机（跨区优先，只停不删）",
                       "en": "Downscale first, then stop "
                             "(cross-region first, no delete)"},
    "stop_direct": {"zh": "直接停机（跨区优先、组内最新优先）",
                    "en": "Stop directly (cross-region first, "
                          "newest first in group)"},
    "downscale_only": {"zh": "只降配，不停机/不删除",
                       "en": "Downscale only (no stop/delete)"},
}
# A1 downscale floor for the cost guard: never below 1 OCPU / 6 GB
# (and never raise either dimension). 成本熔断降配下限：最低
# 1 核 / 6GB，且任一维度绝不升配。
COST_GUARD_A1_MIN_OCPU = 1
COST_GUARD_A1_MIN_MEMORY_GB = 6
# Deletion is step two of the default order, but the cost guard
# itself defaults off and enabling it requires an explicit warning.
# 删除是默认顺序的第二步，但成本熔断总开关默认关，开启须明确
# 警告会删机；也可改成只停不删的顺序。
COST_GUARD_DELETE_WARNING = (
    "⚠️ 默认止损顺序会删机：先降配，仍超免费额度/仍会扣费时，"
    "终止合格范围内最新建立的机器，从新到旧删到回免费额度内为止。"
    "终止实例不可逆，实例及其引导卷会被永久删除，数据找不回来。"
    "保护机器永不删除/停机；非保护手段用尽后，默认还会最后降配"
    "保护机器（可关）。不想删机请改止损顺序为“先降配，后停机"
    "（只停不删）”。")
# Threshold presets cycled in the bot menu (SGD); the web panel takes
# any positive number. 机器人菜单里循环切换的阈值预设（SGD）；
# 网页端可填任意正数。
COST_GUARD_THRESHOLD_PRESETS = (0.5, 1.0, 2.0, 5.0, 10.0)
# Continuous guard: later checks re-list instances and keep
# remediating while cost remains over threshold / increases. This
# short guard only suppresses duplicate jitter in the same check
# cycle; it must never block next-day continuation.
# 持续熔断：后续检查重新列实例，金额仍超/又增加就继续止损；
# 这个短防抖只防同一检查周期重复动作，绝不挡第二天继续删。
COST_GUARD_RETRIGGER_GUARD_MINUTES = 10
# Cost increase epsilon (SGD) for retrigger decisions.
# 金额“又增加”的判定容差（SGD）。
COST_GUARD_COST_INCREASE_EPSILON = 0.0001
# Trigger records kept in the config file (newest last).
# 配置文件里保留的触发记录条数（最新在最后）。
COST_GUARD_MAX_RECORDS = 50
# Per-check log entries kept (every check round, triggered or not,
# so MTD/threshold/result can be replayed after the fact).
# 每轮检查日志保留条数（触发与否都记，事后可复盘金额走势）。
COST_GUARD_MAX_CHECK_LOG = 200
# Env var listing always-protected main-host IPs (comma/space
# separated); shared with the one-click DD protection. 永远受保护的
# 主力机 IP 环境变量（逗号/空格分隔），与一键 DD 的保护名单共用。
COST_GUARD_PROTECTED_IPS_ENV = "MBOT_PROTECTED_DD_IPS"
# Capacity warning shown when enabling / widening the scope.
# 开启 / 放宽停机范围时展示的容量风险警告。
COST_GUARD_CAPACITY_WARNING = (
    "⚠️ 降配、停机与删除都有风险：运行中 A1 降配会重启；A1 关机后"
    "容量可能被 Oracle 回收，之后再开机可能要重新抢机。默认顺序"
    "先降配、仍超额则删除最新合格机器（终止不可逆）；不想删机"
    "请改只停不删顺序。保护机器永不删除/停机，但非保护手段用尽"
    "后默认会最后降配保护机器（可关）；请先确认保护名单再开启。")
# =====================================================


def _config_path(path=None):
    return path or os.path.join(bot_config.DATA_DIR, COST_GUARD_FILE)


def _profiles(profiles=None):
    return list(profiles) if profiles is not None else list(
        bot_config.PROFILES)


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


def load_cost_guard(path=None, profiles=None):
    """读成本熔断配置（文件缺失/损坏时返回默认全关配置）。"""
    try:
        with open(_config_path(path), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    return normalize_cost_guard(raw, profiles)


def save_cost_guard(cfg, path=None, profiles=None):
    """保存成本熔断配置（归一化后原子写盘，0600），返回写盘字典。"""
    data = normalize_cost_guard(cfg, profiles)
    target = _config_path(path)
    parent = os.path.dirname(target)
    if parent:
        ensure_dir_mode(parent)
    atomic_write_json(target, data, mode=0o600)
    return data


def update_cost_guard(fields, path=None, profiles=None):
    """按字段更新配置并保存；确认门控不满足时抛 ValueError。

    fields 可只传要改的字段。确认规则：
      - 由关到开：须 acknowledged_enable=true；
      - 停机范围变为含免费实例（或开启时已是含免费）：须
        acknowledged_capacity_risk=true；
      - 释放未绑保留 IP 变为开（或开启时已开）：须
        acknowledged_release_ips=true；
      - 删除多余启动盘变为开（或开启时已开）：须
        acknowledged_delete_volumes=true；
      - 止损顺序为先降配后删除且熔断开启/正在开启：须
        acknowledged_delete_instances=true（明确警告会删机）；
      - 保护机最后降配为开且熔断开启/正在开启：须
        acknowledged_protected_downscale=true（警告会降主力机）。
    阈值按账号合并（只改传了的账号），须为正数。
    """
    profiles = _profiles(profiles)
    current = load_cost_guard(path, profiles)
    merged = dict(current)
    merged["thresholds"] = dict(current["thresholds"])
    for key in ("enabled", "check_interval_hours", "action", "scope",
                "stop_order", "protected_last_downscale",
                "release_unbound_ips", "delete_excess_volumes",
                "protected", "chat_id"):
        if key in fields and fields[key] is not None:
            merged[key] = fields[key]
    if isinstance(fields.get("thresholds"), dict):
        for name, value in fields["thresholds"].items():
            if name not in merged["thresholds"]:
                raise ValueError(f"未知账号：{name}")
            cleaned = _clean_threshold(value)
            if cleaned is None:
                raise ValueError(
                    f"账号 {name} 的阈值必须是大于 0 的金额")
            merged["thresholds"][name] = cleaned
    if ("check_interval_hours" in fields
            and fields["check_interval_hours"] is not None):
        try:
            interval = int(fields["check_interval_hours"])
        except (TypeError, ValueError):
            interval = None
        if interval not in COST_GUARD_INTERVALS:
            raise ValueError("检查频率只能是每小时 / 每 2 小时 / 每 6 小时 / 每天")
    if fields.get("action") is not None \
            and fields["action"] not in COST_GUARD_ACTIONS:
        raise ValueError("触发动作只能是只报警 / 报警 + 自动停机")
    if fields.get("scope") is not None \
            and fields["scope"] not in COST_GUARD_SCOPES:
        raise ValueError("停机范围只能是只停付费 / 含免费实例")
    if fields.get("stop_order") is not None \
            and fields["stop_order"] not in COST_GUARD_STOP_ORDERS:
        raise ValueError(
            "止损顺序只能是先降配后删除 / 先降配后停机 / "
            "直接停机 / 只降配不停止")
    new = normalize_cost_guard(merged, profiles)
    turning_on = new["enabled"] and not current["enabled"]
    if turning_on and not fields.get("acknowledged_enable"):
        raise ValueError("开启成本熔断须先确认（acknowledged_enable）")
    if new["scope"] == "include_free" and (
            current["scope"] != "include_free" or turning_on) \
            and not fields.get("acknowledged_capacity_risk"):
        raise ValueError(
            "停机范围含免费实例须二次确认容量风险"
            "（acknowledged_capacity_risk）")
    if new["release_unbound_ips"] and (
            not current["release_unbound_ips"] or turning_on) \
            and not fields.get("acknowledged_release_ips"):
        raise ValueError(
            "释放未绑定的保留 IP 是删除操作，须单独确认"
            "（acknowledged_release_ips）")
    if new["delete_excess_volumes"] and (
            not current["delete_excess_volumes"] or turning_on) \
            and not fields.get("acknowledged_delete_volumes"):
        raise ValueError(
            "删除多余启动盘是不可逆删除，须单独确认"
            "（acknowledged_delete_volumes）")
    if new["enabled"] and new["protected_last_downscale"] \
            and (turning_on
                 or not current["protected_last_downscale"]) \
            and not fields.get("acknowledged_protected_downscale"):
        raise ValueError(
            "保护机最后降配会降配主力机，开启/切换须单独确认"
            "（acknowledged_protected_downscale）")
    if new["enabled"] and new["stop_order"] == "downscale_delete" \
            and (turning_on
                 or current["stop_order"] != "downscale_delete") \
            and not fields.get("acknowledged_delete_instances"):
        raise ValueError(
            "默认止损顺序会删除最新合格机器，开启/切换须单独确认"
            "（acknowledged_delete_instances）")
    # 保留运行状态（记录/上次检查/冷却），不被设置更新冲掉。
    for key in ("last_checked_at", "last_triggered_by_profile",
                "records", "check_log"):
        new[key] = current[key]
    return save_cost_guard(new, path, profiles)


def env_protected_ips():
    """环境变量里的主力机 IP 名单（永远受保护，面板不可编辑）。"""
    raw = os.environ.get(COST_GUARD_PROTECTED_IPS_ENV) or ""
    return {part.strip() for part in raw.replace(",", " ").split()
            if part.strip()}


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


def _is_cross_region(rec, home_region):
    """实例是否在非 home 区（home 区未知时不算跨区，按判定不明）。"""
    region = clean_region((rec or {}).get("region"))
    return bool(home_region and region and region != home_region)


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

def _newest_first(records):
    """按创建时间倒序；缺创建时间排最后（不冒充最新）。"""
    return sorted(
        records or [],
        key=lambda r: (bool(r.get("time-created")),
                       r.get("time-created") or ""),
        reverse=True)


def _target_group(rec, home_region):
    """止损优先级分组：跨区付费 0、home 区付费 1、免费 2。"""
    if rec.get("classification") == "paid" and (
            rec.get("cross_region")
            or _is_cross_region(rec, home_region)):
        return 0
    if rec.get("classification") == "paid":
        return 1
    return 2


def _prioritize_targets(records, home_region=None):
    """止损目标排序：跨区付费机器最前（不论新旧，组内最新优先），
    其次 home 区付费/超额（最新优先），含免费范围的免费机器最后。"""
    home_region = _resolve_home_region(records, home_region)
    return sorted(_newest_first(records),
                  key=lambda r: _target_group(r, home_region))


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

def _shape_spec(rec):
    cfg = rec.get("shape-config") or {}
    return cfg.get("ocpus"), cfg.get("memory-in-gbs")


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


def _instance_summary(rec):
    ocpus, mem = _shape_spec(rec)
    return {
        "name": rec.get("display-name") or rec.get("name") or "?",
        "shape": rec.get("shape"),
        "region": rec.get("region"),
        "classification": rec.get("classification"),
        "reason": rec.get("reason"),
        "reason_en": rec.get("reason_en"),
        "home_region": rec.get("home_region"),
        "cross_region": bool(rec.get("cross_region")),
        "billing_kind": rec.get("billing_kind"),
        "compute_free": rec.get("compute_free"),
        "time_created": rec.get("time-created"),
        "ocpus": ocpus,
        "memory_gb": mem,
        "id_tail": (rec.get("id") or "")[-4:],
    }


def fmt_cost_guard_record(record, lang="zh"):
    """触发记录的通知正文（中英双语，标题由通知通道另加）。"""
    en = lang == "en"
    lines = []
    if en:
        lines.append(
            f"Round {record.get('round') or 1}, account {record.get('label')}: month-to-date cost "
            f"{record.get('cost'):.2f} {record.get('currency')} "
            f"exceeds the threshold "
            f"{record.get('threshold'):.2f} {record.get('currency')}.")
        lines.append("Note: OCI cost data lags by hours; this stops "
                     "further charges, it cannot undo charges "
                     "already incurred.")
    else:
        lines.append(
            f"第 {record.get('round') or 1} 轮，账号 {record.get('label')}：本月消费 "
            f"{record.get('cost'):.2f} {record.get('currency')}，"
            f"已超过阈值 {record.get('threshold'):.2f} "
            f"{record.get('currency')}。")
        lines.append("注：OCI 成本数据滞后几小时，本次止损只能止住"
                     "后面的费用，已产生的费用收不回来。")
    order = record.get("stop_order") or "downscale_delete"
    order_label = COST_GUARD_STOP_ORDER_LABELS.get(
        order, {}).get("en" if en else "zh", order)
    lines.append(
        f"Remediation order: {order_label}; cross-region paid "
        "instances first (newest first within the group), then "
        "home-region instances (newest first)."
        if en else
        f"止损顺序：{order_label}；跨区付费机器优先删除/停机"
        "（组内最新优先），之后 home 区机器（最新优先）。")

    def item_reason(item):
        if en:
            return item.get("reason_en") or item.get("reason") or ""
        return item.get("reason") or ""
    for item in record.get("targets") or []:
        lines.append(
            (f"• Eligible target (cross-region paid first): "
             f"{item.get('name')} ({item.get('shape')}, "
             f"{item.get('region')}) — {item_reason(item)}"
             if en else
             f"• 合格目标（跨区付费优先）：{item.get('name')}"
             f"（{item.get('shape')}，{item.get('region')}）"
             f"— {item_reason(item)}"))
    downscaled = record.get("downscaled") or []
    stopped = record.get("stopped") or []
    terminated = record.get("terminated") or []
    if record.get("action") == "alert_only":
        lines.append("Action: alert only; nothing was downscaled, "
                     "stopped, or deleted." if en else
                     "动作：只报警，未降配/停机/删除任何实例。")
    else:
        if downscaled:
            lines.append("Downscaled (instances restart):" if en
                         else "已降配（实例会重启）：")
            for item in downscaled:
                lines.append(
                    f"• {item.get('name')} ({item.get('region')}): "
                    f"{item.get('from_ocpu')} OCPU/"
                    f"{item.get('from_memory_gb')}GB → "
                    f"{item.get('to_ocpu')} OCPU/"
                    f"{item.get('to_memory_gb')}GB"
                    + (f" — {item_reason(item)}"
                       if item_reason(item) else ""))
        if stopped:
            lines.append("Gracefully stopped:" if en
                         else "已优雅停机：")
            for item in stopped:
                lines.append(
                    f"• {item.get('name')} ({item.get('shape')}, "
                    f"{item.get('region')}) — {item_reason(item)}")
        protected_downscaled = record.get("protected_downscaled") or []
        if protected_downscaled:
            lines.append(
                "🚨 Last line: protected instance downscaled "
                "(never stopped/deleted; instance restarts):" if en else
                "🚨 最后底线：已降配保护机器（永不停机/删除；实例会重启）：")
            for item in protected_downscaled:
                lines.append(
                    f"• {item.get('name')} ({item.get('region')}): "
                    f"{item.get('from_ocpu')} OCPU/"
                    f"{item.get('from_memory_gb')}GB → "
                    f"{item.get('to_ocpu')} OCPU/"
                    f"{item.get('to_memory_gb')}GB")
        if record.get("bottom_line_reached"):
            lines.append(
                "Bottom line reached: protected instances are at the "
                "minimum or cannot be downscaled; alert only from "
                "here, protected instances will never be deleted."
                if en else
                "已到底线：保护机器已降到最低或无法降配；后续只报警，"
                "绝不删除保护机器。")
        if terminated:
            lines.append("Deleted (terminated, irreversible):" if en
                         else "已删除（终止实例，不可逆）：")
            for item in terminated:
                lines.append(
                    f"• {item.get('name')} ({item.get('shape')}, "
                    f"{item.get('region')}) — {item_reason(item)}")
        if not downscaled and not stopped and not terminated \
                and not (record.get("protected_downscaled") or []):
            lines.append(
                "No eligible paid / over-quota instance needed action, "
                "or downscaling already returned to the free quota."
                if en else
                "没有需要处理的合格付费/超额实例，或降配后已回免费额度内。")
    for item in record.get("skipped_protected") or []:
        lines.append(
            (f"• Protected, untouched: {item.get('name')} "
             f"({item.get('region')}) — {item_reason(item)}"
             if en else
             f"• 保护名单，未降配/停机/删除：{item.get('name')}"
             f"（{item.get('region')}）— {item_reason(item)}"))
    for item in record.get("uncertain") or []:
        lines.append(
            (f"• Unclear if paid, alert only: {item.get('name')} "
             f"({item_reason(item)})" if en else
             f"• 判定不明，只报警未降/停/删：{item.get('name')}"
             f"（{item_reason(item)}）"))
    for item in record.get("released_ips") or []:
        lines.append(
            (f"• Released unbound reserved IP {item.get('ip')} "
             f"({item.get('region')})" if en else
             f"• 已释放未绑定保留 IP {item.get('ip')}"
             f"（{item.get('region')}）"))
    for item in record.get("deleted_volumes") or []:
        lines.append(
            (f"• Deleted orphan boot volume {item.get('name')} "
             f"({item.get('size_gb')} GB, {item.get('region')})"
             if en else
             f"• 已删除孤儿启动盘 {item.get('name')}"
             f"（{item.get('size_gb')} GB，{item.get('region')}）"))
    for err in record.get("errors") or []:
        lines.append(f"• ⚠️ {err}")
    lines.append(
        "Records are on the monthly-cost page." if en else
        "触发记录在本月消费页可查。")
    return "\n".join(lines)


def _default_deps():
    return {
        "profiles": _profiles(),
        "label": lambda name: bot_config.profile_display_name(name),
        "client": lambda profile, region=None:
            bot_config.get_oci_client(profile=profile, region=region),
        "tenancy": lambda profile:
            bot_config.get_profile_config(profile)["compartment_id"],
        "home_region": profile_home_region,
        "fetch_cost": fetch_mtd_cost,
        "list_regions": list_subscribed_regions,
        "list_instances": list_instances,
        "attach_ips": attach_public_ips,
        "resize": resize_instance,
        "stop": stop_instance,
        "terminate": terminate_instance,
        "downscale_max_attempts": None,
        "downscale_retry_delay_seconds": None,
        "list_unbound_ips": list_unbound_reserved_ips,
        "delete_ip": delete_public_ip,
        "list_orphan_volumes": list_orphan_boot_volumes,
        "total_boot_gb": total_boot_volume_gb,
        "delete_volume": delete_boot_volume,
    }


def _default_notify(cfg, title, body):
    """TG + Bark 双通道通知（chat_id 依次取配置/Bark 配置/白名单）。"""
    from tgbot.bark import load_bark_config
    from tgbot.notify import notify_dual

    chat_id = cfg.get("chat_id") or load_bark_config().get("chat_id")
    if not chat_id and bot_config.ALLOWED_USER_IDS:
        chat_id = next(iter(bot_config.ALLOWED_USER_IDS))
    if not chat_id:
        logger.warning("成本熔断触发但未找到通知 chat_id，跳过 TG 通知")
        # Bark 不依赖 chat_id，仍推 Bark。
        from tgbot.bark import send_bark
        return send_bark(title, body, group="oracle-cost-guard")
    return notify_dual(bot_config.TELEGRAM_BOT_TOKEN, chat_id, title,
                       body, group="oracle-cost-guard", pin=True)


def _gather_instances(deps, profile, tenancy_id, errors):
    """跨订阅区域收集实例（带规格配置与公网 IP）。

    公网 IP 查不到的区域打上 ip_unknown：保护名单按 IP 核对不了时
    该区域实例不自动停（只报警），防误停主力机。
    """
    home_cli = deps["client"](profile)
    regions = deps["list_regions"](home_cli, tenancy_id)
    gathered = []
    region_clients = {}
    for region in regions:
        cli = deps["client"](profile, region)
        region_clients[region] = cli
        try:
            items = deps["list_instances"](
                cli, tenancy_id, include_shape_config=True) or []
        except TypeError:
            items = deps["list_instances"](cli, tenancy_id) or []
        except Exception as exc:  # noqa: BLE001 - 单区失败记错误继续
            errors.append(f"{region} 查实例失败：{exc}")
            continue
        items = [dict(item, region=region) for item in items]
        try:
            deps["attach_ips"](cli, items)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{region} 查公网 IP 失败（该区不自动停）：{exc}")
            for item in items:
                item["ip_unknown"] = True
        gathered.extend(items)
    return regions, region_clients, gathered


def _notify_step(notify_step, title, body, record):
    if notify_step is None:
        return
    try:
        notify_step(title, body)
    except Exception as exc:  # noqa: BLE001 - 通知失败不回滚止损
        logger.warning("成本熔断步骤通知失败：%s", exc)
        record["errors"].append(f"步骤通知失败：{exc}")


def _execute_downscale(deps, region_clients, classified, targets,
                       record, notify_step, protected=False,
                       home_region=None):
    """执行降配步：跨区付费 A1 优先，复用批量降配重试执行器。"""
    actions = plan_cost_guard_downscale(
        classified, targets, protected=protected,
        home_region=home_region)
    for action in actions:
        rec = action.pop("_record")
        cli = region_clients.get(action.get("region"))

        def _resize(instance_id, ocpus, memory_gb, _cli=cli):
            return deps["resize"](_cli, instance_id, ocpus, memory_gb)

        kwargs = {}
        if deps.get("downscale_max_attempts") is not None:
            kwargs["max_attempts"] = deps["downscale_max_attempts"]
        if deps.get("downscale_retry_delay_seconds") is not None:
            kwargs["retry_delay_seconds"] = deps[
                "downscale_retry_delay_seconds"]
            kwargs["sleep_fn"] = lambda _seconds: None
        try:
            result = execute_downscale_plan(
                {"actions": [action]}, _resize, **kwargs)
        except Exception as exc:  # noqa: BLE001 - 单台失败继续止损
            record["errors"].append(
                f"降配 {action.get('name')} 失败：{exc}")
            continue
        if result.get("success_count"):
            rec["shape-config"] = {
                "ocpus": action["to_ocpu"],
                "memory-in-gbs": action["to_memory_gb"],
            }
            item = {
                **_instance_summary(rec),
                "reason": action.get("reason") or rec.get("reason"),
                "reason_en": action.get("reason_en")
                or rec.get("reason_en"),
                "cross_region": bool(action.get("cross_region")),
                "from_ocpu": action["from_ocpu"],
                "from_memory_gb": action["from_memory_gb"],
                "to_ocpu": action["to_ocpu"],
                "to_memory_gb": action["to_memory_gb"],
                "restart": True,
            }
            record["protected_downscaled" if protected
                   else "downscaled"].append(item)
            _notify_step(
                notify_step,
                "🚨 成本熔断最后底线：已降配保护机器" if protected
                else "🛑 成本熔断：已降配",
                f"第 {record.get('round') or 1} 轮，账号 {record.get('label')} 本月消费 "
                f"{record.get('cost'):.2f} {record.get('currency')} "
                f"超阈值 {record.get('threshold'):.2f}。\n"
                + (f"非保护手段已用尽，最后降配保护机器 {item['name']}："
                   if protected else
                   f"已降配合格机器 {item['name']}：")
                + f"{item['from_ocpu']} 核/{item['from_memory_gb']}GB → "
                f"{item['to_ocpu']} 核/{item['to_memory_gb']}GB，"
                "实例会重启。保护机器永不停机/删除。"
                + (f"判定：{item['reason']}。" if item.get("reason")
                   else ""), record)
        else:
            failed = (result.get("failed") or [{}])[0]
            record["errors"].append(
                f"降配 {action.get('name')} 失败："
                f"{failed.get('error') or result.get('status')}")


def _execute_final(deps, cfg, region_clients, classified,
                   initial_targets, record, notify_step,
                   home_region=None):
    """执行最终步：跨区付费机器第一个删/停，之后 home 区最新。"""
    order = cfg.get("stop_order") or "downscale_delete"
    final_targets = _select_final_targets(
        classified, cfg, initial_targets, home_region)
    for rec in final_targets:
        cli = region_clients.get(rec.get("region"))
        name = rec.get("display-name") or rec.get("name") or "?"
        if order == "downscale_delete":
            try:
                deps["terminate"](cli, rec.get("id"))
            except Exception as exc:  # noqa: BLE001
                record["errors"].append(f"删除 {name} 失败：{exc}")
                continue
            item = _instance_summary(rec)
            rec["lifecycle-state"] = "TERMINATED"
            record["terminated"].append(item)
            _notify_step(
                notify_step, "🛑 成本熔断：已删除机器",
                f"第 {record.get('round') or 1} 轮，账号 {record.get('label')} 本月消费 "
                f"{record.get('cost'):.2f} {record.get('currency')} "
                f"超阈值 {record.get('threshold'):.2f}；降配后仍收费/超额，"
                f"已终止合格机器 {name}"
                f"（{rec.get('shape')}，{rec.get('region')}）。"
                + (f"判定：{rec.get('reason')}；跨区付费机器优先删除。"
                   if rec.get("cross_region") else
                   f"判定：{rec.get('reason')}。" if rec.get("reason")
                   else "")
                + "终止不可逆。", record)
        else:
            try:
                deps["stop"](cli, rec.get("id"))
            except Exception as exc:  # noqa: BLE001
                record["errors"].append(f"停机 {name} 失败：{exc}")
                continue
            item = _instance_summary(rec)
            rec["lifecycle-state"] = "STOPPED"
            record["stopped"].append(item)
            _notify_step(
                notify_step, "🛑 成本熔断：已停机",
                f"第 {record.get('round') or 1} 轮，账号 {record.get('label')} 本月消费 "
                f"{record.get('cost'):.2f} {record.get('currency')} "
                f"超阈值 {record.get('threshold'):.2f}；"
                f"已优雅停机合格机器 {name}"
                f"（{rec.get('shape')}，{rec.get('region')}）。"
                + (f"判定：{rec.get('reason')}；跨区付费机器优先停机。"
                   if rec.get("cross_region") else
                   f"判定：{rec.get('reason')}。" if rec.get("reason")
                   else ""),
                record)


def _execute_protected_last(deps, cfg, region_clients, classified,
                            record, notify_step, home_region=None):
    """最后底线：非保护手段用尽后只降配保护 A1，永不删/停。"""
    record.setdefault("protected_downscaled", [])
    record.setdefault("bottom_line_reached", False)
    if cfg.get("action") != "alert_stop" \
            or not cfg.get("protected_last_downscale", True):
        return
    if any(r.get("classification") == "uncertain"
           and r.get("lifecycle-state") == "RUNNING"
           for r in classified or []):
        record["bottom_line_blocked_uncertain"] = True
        return
    reclassified = classify_instances(classified, home_region)
    remaining, _skipped, _uncertain = select_stop_targets(
        reclassified, dict(cfg, scope="paid_only"), home_region)
    order = cfg.get("stop_order") or "downscale_delete"
    if remaining:
        # 只降配顺序下，非保护机器已无可降动作才算手段用尽；
        # 其他顺序只要还剩非保护付费机器，就先处理它们，绝不
        # 提前降主力机。删除/停机失败留下的机器也属于未用尽。
        if order != "downscale_only" or plan_cost_guard_downscale(
                classified, remaining, home_region=home_region):
            return
    total_ocpu, total_mem = _a1_totals(classified, home_region)
    nonprotected_acted = bool(
        record.get("downscaled") or record.get("stopped")
        or record.get("terminated"))
    if nonprotected_acted and total_ocpu <= A1_OCPU_LIMIT \
            and total_mem <= A1_MEM_LIMIT:
        # 非保护降配/删除已把规格带回免费额度内：本轮停在这里，
        # 不因历史金额仍超阈值立刻降主力机。后续检查金额仍超/
        # 又增加且无新非保护机器时，再走最后底线。
        return
    candidates = _protected_downscale_candidates(
        classified, cfg, home_region)
    actions = plan_cost_guard_downscale(
        classified, candidates, protected=True,
        home_region=home_region)
    if not actions:
        record["bottom_line_reached"] = True
        return
    _execute_downscale(
        deps, region_clients, classified, candidates, record,
        notify_step, protected=True, home_region=home_region)
    total_ocpu, total_mem = _a1_totals(classified, home_region)
    remaining_candidates = _protected_downscale_candidates(
        classified, cfg, home_region)
    if (total_ocpu > A1_OCPU_LIMIT or total_mem > A1_MEM_LIMIT) \
            and not plan_cost_guard_downscale(
                classified, remaining_candidates, protected=True,
                home_region=home_region):
        record["bottom_line_reached"] = True


def _apply_depth(deps, cfg, region_clients, tenancy_id, record):
    """止损深度：释放未绑保留 IP / 删孤儿启动盘（各自勾选才做）。"""
    if cfg.get("release_unbound_ips"):
        for region, cli in region_clients.items():
            try:
                ips = deps["list_unbound_ips"](cli, tenancy_id) or []
            except Exception as exc:  # noqa: BLE001
                record["errors"].append(
                    f"{region} 查未绑定保留 IP 失败：{exc}")
                continue
            for ip in ips:
                try:
                    deps["delete_ip"](cli, ip.get("id"))
                except Exception as exc:  # noqa: BLE001
                    record["errors"].append(
                        f"释放保留 IP {ip.get('ip-address')} 失败：{exc}")
                else:
                    record["released_ips"].append({
                        "ip": ip.get("ip-address"), "region": region})
    if cfg.get("delete_excess_volumes"):
        for region, cli in region_clients.items():
            try:
                total = deps["total_boot_gb"](cli, tenancy_id)
                if total <= FREE_BOOT_VOLUME_GB:
                    continue
                orphans = deps["list_orphan_volumes"](
                    cli, tenancy_id) or []
            except Exception as exc:  # noqa: BLE001
                record["errors"].append(
                    f"{region} 查启动盘失败：{exc}")
                continue
            # 大盘先删，删到总量回到免费额度内为止；只删孤儿盘。
            for vol in sorted(
                    orphans,
                    key=lambda v: v.get("size-in-gbs") or 0,
                    reverse=True):
                if total <= FREE_BOOT_VOLUME_GB:
                    break
                try:
                    deps["delete_volume"](cli, vol.get("id"))
                except Exception as exc:  # noqa: BLE001
                    record["errors"].append(
                        f"删除启动盘 {vol.get('display-name')} 失败：{exc}")
                else:
                    size = vol.get("size-in-gbs") or 0
                    total -= size
                    record["deleted_volumes"].append({
                        "name": vol.get("display-name"),
                        "size_gb": size, "region": region})


def _append_check_log(cfg, now, profile, cost, threshold, result,
                      action=None, currency="SGD", error=None):
    """记一轮检查日志：MTD/阈值/结果/动作，触发与否都记。"""
    entry = {
        "at": now.isoformat(),
        "profile": profile,
        "month": now.strftime("%Y-%m"),
        "cost": (round(float(cost), 4)
                 if isinstance(cost, (int, float)) else None),
        "currency": currency or "SGD",
        "threshold": threshold,
        "result": result,
        "action": action,
    }
    if error:
        entry["error"] = str(error)
    cfg.setdefault("check_log", []).append(entry)
    cfg["check_log"] = cfg["check_log"][-COST_GUARD_MAX_CHECK_LOG:]
    logger.info(
        "成本熔断检查 %s MTD=%s %s 阈值=%s 结果=%s 动作=%s",
        profile, entry["cost"], entry["currency"], threshold,
        result, action)
    return entry


def run_cost_guard_check(cfg=None, now=None, force=False, deps=None,
                         notify=None, path=None, save=True):
    """跑一轮成本熔断检查，返回结果字典。

    未开启或未到频率（且非 force）时直接返回 skipped。force=True
    为手动立即检查（绕过频率与同周期防抖，但总开关关时仍不跑）。
    持续熔断：每账号每轮重新查消费并重新列全部订阅区域实例，
    跨区付费机器优先、组内最新优先识别合格机器；金额仍超/又
    增加或出现新机器时再跑一轮
    止损，第二天继续处理新机器。单账号失败记 errors，不影响其他
    账号。deps/notify 可注入（测试用）。
    """
    now = now or datetime.now(timezone.utc)
    profiles = (deps or {}).get("profiles") or _profiles()
    if cfg is None:
        cfg = load_cost_guard(path, profiles)
    else:
        cfg = normalize_cost_guard(cfg, profiles)
    if not cfg.get("enabled"):
        return {"checked": False, "skipped": "disabled",
                "triggered": [], "errors": []}
    if not force and not cost_guard_due(cfg, now):
        return {"checked": False, "skipped": "not_due",
                "triggered": [], "errors": []}
    merged_deps = _default_deps()
    if deps:
        merged_deps.update(deps)
    deps = merged_deps
    cfg["last_checked_at"] = now.isoformat()
    triggered = []
    errors = []
    def notify_error(profile, message):
        # 判定不明只报警不动作：查消费失败必须主动通知，
        # 通知本身失败不阻断其他账号检查。异常原文可能含
        # OCID 等敏感标识（如 CLI 超时异常带完整命令），
        # 通知只带异常类型，详情留本地日志/检查记录。
        safe = (type(message).__name__
                if isinstance(message, BaseException) else str(message))
        title = "⚠️ 成本熔断检查失败 / Cost guard check failed"
        body = (f"{profile} 查消费失败：{safe}\n"
                "本轮未执行任何止损动作。\n"
                f"{profile} cost lookup failed: {safe}\n"
                "No remediation action was taken this round.")
        try:
            result = (notify(title, body) if notify is not None
                      else _default_notify(cfg, title, body))
            if isinstance(result, dict) and result.get("errors"):
                logger.warning("成本熔断失败告警投递失败：%s",
                               result["errors"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("成本熔断失败告警通知失败：%s",
                           type(exc).__name__)

    for profile in deps["profiles"]:
        threshold = cfg["thresholds"].get(
            profile, COST_GUARD_DEFAULT_THRESHOLD)
        try:
            tenancy_id = deps["tenancy"](profile)
            home_cli = deps["client"](profile)
            cost, currency = deps["fetch_cost"](
                home_cli, tenancy_id, now)
        except Exception as exc:  # noqa: BLE001 - 单账号失败继续
            errors.append(f"{profile} 查消费失败：{exc}")
            _append_check_log(cfg, now, profile, None, threshold,
                              "error", error=exc)
            notify_error(profile, exc)
            continue
        # 消费金额非有限数（NaN/Infinity/布尔）时比较结果不可信：
        # NaN 与阈值比较恒假会误入触发流程并把 NaN 写进记录。
        # 按查消费失败处理，只报警不动作。
        if isinstance(cost, bool) or not isinstance(
                cost, (int, float)) or not math.isfinite(cost):
            errors.append(f"{profile} 查消费失败：金额异常 {cost!r}")
            _append_check_log(cfg, now, profile, None, threshold,
                              "error", error=f"金额异常 {cost!r}")
            notify_error(profile, f"金额异常 {cost!r}")
            continue
        if cost <= threshold:
            _append_check_log(cfg, now, profile, cost, threshold,
                              "below_threshold", currency=currency)
            continue
        gather_errors = []
        try:
            _regions, region_clients, instances = _gather_instances(
                deps, profile, tenancy_id, gather_errors)
        except Exception as exc:  # noqa: BLE001
            region_clients, instances = {}, []
            gather_errors.append(f"查实例失败：{exc}")
        try:
            home_region = clean_region(deps["home_region"](profile))
        except Exception:  # noqa: BLE001 - 拿不到 home 区判定不明
            home_region = None
        classified = classify_instances(instances, home_region)
        # 公网 IP 不明的区域：保护名单核对不了，目标降级为只报警。
        for rec in classified:
            if rec.get("ip_unknown") \
                    and rec.get("classification") in ("paid", "free"):
                rec["classification"] = "uncertain"
                rec["reason"] = "公网 IP 查不到，保护名单核对不了"
                rec["reason_en"] = (
                    "public IP unknown; cannot verify the "
                    "protected list")
        targets, skipped, uncertain = select_stop_targets(
            classified, cfg, home_region)
        should_trigger, decision = _trigger_decision(
            cfg, profile, now, cost, classified, targets,
            force=force, home_region=home_region)
        if not should_trigger:
            _append_check_log(
                cfg, now, profile, cost, threshold,
                "over_threshold_not_triggered",
                action=decision.get("reason"), currency=currency)
            continue
        round_no = 1 + sum(
            1 for r in cfg.get("records") or []
            if r.get("profile") == profile
            and r.get("month") == now.strftime("%Y-%m"))
        record = {
            "at": now.isoformat(),
            "round": round_no,
            "profile": profile,
            "label": deps["label"](profile),
            "month": now.strftime("%Y-%m"),
            "cost": round(float(cost), 4),
            "currency": currency or "SGD",
            "threshold": threshold,
            "action": cfg["action"],
            "scope": cfg["scope"],
            "stop_order": cfg["stop_order"],
            "home_region": home_region,
            "trigger_decision": decision,
            "targets": [_instance_summary(r) for r in targets],
            "downscaled": [],
            "protected_downscaled": [],
            "bottom_line_reached": False,
            "stopped": [],
            "terminated": [],
            "skipped_protected": [
                _instance_summary(r) for r in skipped],
            "uncertain": [_instance_summary(r) for r in uncertain],
            "released_ips": [],
            "deleted_volumes": [],
            "errors": list(gather_errors),
        }
        def notify_step(title, body):
            if notify is not None:
                notify(title, body)
            else:
                _default_notify(cfg, title, body)

        if cfg["action"] == "alert_stop":
            if cfg["stop_order"] != "stop_direct":
                _execute_downscale(
                    deps, region_clients, classified, targets,
                    record, notify_step, home_region=home_region)
            if cfg["stop_order"] != "downscale_only":
                _execute_final(
                    deps, cfg, region_clients, classified, targets,
                    record, notify_step, home_region=home_region)
            _execute_protected_last(
                deps, cfg, region_clients, classified, record,
                notify_step, home_region=home_region)
            _apply_depth(deps, cfg, region_clients, tenancy_id, record)
        cfg.setdefault("last_triggered_by_profile", {})[profile] = {
            "month": record["month"], "at": record["at"],
            "cost": record["cost"], "round": record["round"],
            "target_ids": [r.get("id") for r in targets
                           if r.get("id")]}
        cfg.setdefault("records", []).append(record)
        cfg["records"] = cfg["records"][-COST_GUARD_MAX_RECORDS:]
        _append_check_log(
            cfg, now, profile, cost, threshold, "triggered",
            action=(f"downscaled={len(record['downscaled'])} "
                    f"stopped={len(record['stopped'])} "
                    f"terminated={len(record['terminated'])}"),
            currency=currency)
        triggered.append(record)
        title = f"🛑 成本熔断触发（第 {record['round']} 轮）"
        body = fmt_cost_guard_record(record)
        try:
            if notify is not None:
                notify(title, body)
            else:
                _default_notify(cfg, title, body)
        except Exception as exc:  # noqa: BLE001 - 通知失败不回滚止损
            logger.warning("成本熔断通知失败：%s", exc)
            record["errors"].append(f"通知失败：{exc}")
    if save:
        save_cost_guard(cfg, path, profiles)
    return {"checked": True, "skipped": None,
            "triggered": triggered, "errors": errors,
            "config": cfg}


def _env_protected_display():
    """环境变量保护名单只读展示：[{ip, name}]，名称尽力匹配凭据库。"""
    try:
        from tgbot.instance_credentials import credential_names_by_ip
        names = credential_names_by_ip()
    except Exception:
        names = {}
    return [{"ip": ip, "name": names.get(ip, "")}
            for ip in sorted(env_protected_ips())]


def public_cost_guard(cfg=None, profiles=None, path=None):
    """面板/机器人展示形状：配置 + 每账号阈值 + 记录 + 警告文案。

    环境变量保护 IP 在已鉴权面板只读展示（名称/IP，与可编辑名单
    区分，不可在此修改）；用户维护的保护名单原样返回。
    """
    profiles = _profiles(profiles)
    if cfg is None:
        cfg = load_cost_guard(path, profiles)
    else:
        cfg = normalize_cost_guard(cfg, profiles)
    return {
        "enabled": cfg["enabled"],
        "check_interval_hours": cfg["check_interval_hours"],
        "interval_options": list(COST_GUARD_INTERVALS),
        "action": cfg["action"],
        "action_labels": COST_GUARD_ACTION_LABELS,
        "scope": cfg["scope"],
        "scope_labels": COST_GUARD_SCOPE_LABELS,
        "stop_order": cfg["stop_order"],
        "stop_order_labels": COST_GUARD_STOP_ORDER_LABELS,
        "delete_warning": COST_GUARD_DELETE_WARNING,
        "protected_last_downscale": cfg["protected_last_downscale"],
        "release_unbound_ips": cfg["release_unbound_ips"],
        "delete_excess_volumes": cfg["delete_excess_volumes"],
        "thresholds": cfg["thresholds"],
        "profiles": [{"name": name,
                      "label": bot_config.profile_display_name(name),
                      "threshold": cfg["thresholds"].get(name)}
                     for name in profiles],
        "protected": cfg["protected"],
        "env_protected_count": len(env_protected_ips()),
        "env_protected": _env_protected_display(),
        "last_checked_at": cfg["last_checked_at"],
        "records": list(reversed(cfg["records"])),
        "check_log": list(reversed(cfg.get("check_log") or [])),
        "capacity_warning": COST_GUARD_CAPACITY_WARNING,
    }
