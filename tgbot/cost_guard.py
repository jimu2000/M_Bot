#!/usr/bin/env python3
"""成本熔断（金额止损）：消费超阈值时报警 / 优雅停机止损。

设计（用户确认，三条硬限制都做成可选项）：
  1. OCI 成本数据延迟（Usage API 滞后几小时）→ 检查频率可选项
     （每小时 / 每 6 小时 / 每天，默认每小时），只能定时查；
  2. 停机只停计算费，启动盘 / 未绑保留 IP 照样收费 → 止损深度
     可选项（默认只停机；释放未绑保留 IP、删除多余启动盘各自
     单独勾选 + 二次确认，默认关）；
  3. A1 停了可能没容量起不来 → 停机范围可选项（默认只停付费 /
     超免费额度实例；含免费实例须二次确认容量风险）+ 保护名单
     （名单内永不自动停；环境变量 MBOT_PROTECTED_DD_IPS 里的
     主力机 IP 永远受保护，不受名单编辑影响）。

安全规则：
  - 总开关默认关，开启须确认；触发动作默认“报警 + 停付费实例”，
    可改只报警。报警走 TG + Bark 双通道。
  - 停机一律优雅关机（STOP），绝不终止、绝不删机。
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
    fetch_mtd_cost,
    list_subscribed_regions,
)
from oci.instance import list_instances, stop_instance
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
COST_GUARD_INTERVALS = (1, 6, 24)
COST_GUARD_DEFAULT_INTERVAL_HOURS = 1
# Trigger actions: alert only / alert + graceful stop.
# 触发动作：只报警 / 报警 + 自动停机。
COST_GUARD_ACTIONS = ("alert_only", "alert_stop")
COST_GUARD_ACTION_LABELS = {
    "alert_only": {"zh": "只报警", "en": "Alert only"},
    "alert_stop": {"zh": "报警 + 自动停机",
                   "en": "Alert + auto-stop"},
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
# Threshold presets cycled in the bot menu (SGD); the web panel takes
# any positive number. 机器人菜单里循环切换的阈值预设（SGD）；
# 网页端可填任意正数。
COST_GUARD_THRESHOLD_PRESETS = (0.5, 1.0, 2.0, 5.0, 10.0)
# Cooldown (hours) per account after a trigger: the same over-threshold
# month must not alert / stop again and again. 每账号触发后冷却
# （小时）：同一超阈值月份不反复报警/停机。
COST_GUARD_COOLDOWN_HOURS = 24
# Trigger records kept in the config file (newest last).
# 配置文件里保留的触发记录条数（最新在最后）。
COST_GUARD_MAX_RECORDS = 50
# Env var listing always-protected main-host IPs (comma/space
# separated); shared with the one-click DD protection. 永远受保护的
# 主力机 IP 环境变量（逗号/空格分隔），与一键 DD 的保护名单共用。
COST_GUARD_PROTECTED_IPS_ENV = "MBOT_PROTECTED_DD_IPS"
# Capacity warning shown when enabling / widening the scope.
# 开启 / 放宽停机范围时展示的容量风险警告。
COST_GUARD_CAPACITY_WARNING = (
    "⚠️ 停机有丢容量风险：A1 免费实例关机后容量可能被 Oracle 回收，"
    "之后再开机可能要重新抢机。成本熔断的停机是优雅关机（STOP），"
    "绝不终止/删除实例，但停机期间业务会中断。保护名单内的机器"
    "永不自动停；请先把主力机加进保护名单再开启。")
# =====================================================


def _config_path(path=None):
    return path or os.path.join(bot_config.DATA_DIR, COST_GUARD_FILE)


def _profiles(profiles=None):
    return list(profiles) if profiles is not None else list(
        bot_config.PROFILES)


def default_cost_guard(profiles=None):
    """成本熔断默认配置：关、每小时、报警+停付费、只停机不删。"""
    return {
        "enabled": False,
        "check_interval_hours": COST_GUARD_DEFAULT_INTERVAL_HOURS,
        "action": "alert_stop",
        "scope": "paid_only",
        "release_unbound_ips": False,
        "delete_excess_volumes": False,
        "thresholds": {name: COST_GUARD_DEFAULT_THRESHOLD
                       for name in _profiles(profiles)},
        "protected": [],
        "chat_id": None,
        "last_checked_at": None,
        "last_triggered_by_profile": {},
        "records": [],
    }


def _clean_threshold(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0 or number > 100000:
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
        acknowledged_delete_volumes=true。
    阈值按账号合并（只改传了的账号），须为正数。
    """
    profiles = _profiles(profiles)
    current = load_cost_guard(path, profiles)
    merged = dict(current)
    merged["thresholds"] = dict(current["thresholds"])
    for key in ("enabled", "check_interval_hours", "action", "scope",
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
            raise ValueError("检查频率只能是每小时 / 每 6 小时 / 每天")
    if fields.get("action") is not None \
            and fields["action"] not in COST_GUARD_ACTIONS:
        raise ValueError("触发动作只能是只报警 / 报警 + 自动停机")
    if fields.get("scope") is not None \
            and fields["scope"] not in COST_GUARD_SCOPES:
        raise ValueError("停机范围只能是只停付费 / 含免费实例")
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
    # 保留运行状态（记录/上次检查/冷却），不被设置更新冲掉。
    for key in ("last_checked_at", "last_triggered_by_profile",
                "records"):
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


def classify_instances(instances):
    """给运行中实例判定 paid / free / uncertain（纯函数）。

    instances：跨区域合并的实例记录（dict，含 shape / lifecycle-state /
    shape-config / time-created / region）。返回新列表，每项多
    classification 与 reason 字段：
      - 非免费规格（非 A1.Flex / E2.1.Micro）：paid；
      - A1：按创建时间先后占用 4 OCPU / 24GB 免费额度，放不进
        剩余免费额度的记 paid（超免费额度）；规格配置或创建时间
        缺失导致归属不明时记 uncertain；
      - E2.1.Micro：按创建时间前 2 台 free，其余 paid；创建时间
        缺失且总数超 2 台时记 uncertain；
      - 非 RUNNING：not_running（不停也不报警）。
    uncertain 只报警、绝不自动停。
    """
    out = []
    for inst in instances or []:
        rec = dict(inst)
        rec["classification"] = "not_running"
        rec["reason"] = "非运行中"
        out.append(rec)
    running = [r for r in out
               if r.get("lifecycle-state") == "RUNNING"]
    # 非免费规格直接付费。
    for rec in running:
        if rec.get("shape") not in FREE_SHAPES:
            rec["classification"] = "paid"
            rec["reason"] = f"非免费规格 {rec.get('shape')}"
    # A1：创建时间先后占用免费额度。
    a1 = [r for r in running if r.get("shape") == "VM.Standard.A1.Flex"]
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
            allocation_unknown = True
            continue
        if allocation_unknown or (a1_missing_time
                                  and len(a1) > 1):
            # 有实例的额度占用不明，后面的归属都不可靠：只报警。
            # 单台 A1 且创建时间缺失时仍可按自身规格判定（下面）。
            if len(a1) > 1:
                rec["classification"] = "uncertain"
                rec["reason"] = "A1 免费额度归属不明（有实例缺创建时间/规格）"
                continue
        if used_ocpu + ocpus <= A1_OCPU_LIMIT \
                and used_mem + mem <= A1_MEM_LIMIT:
            rec["classification"] = "free"
            rec["reason"] = "A1 在 4 OCPU / 24GB 免费额度内"
            used_ocpu += ocpus
            used_mem += mem
        else:
            rec["classification"] = "paid"
            rec["reason"] = (
                f"A1 超免费额度（{ocpus} OCPU / {mem} GB，"
                f"免费额度已被占用 {used_ocpu} OCPU / {used_mem} GB）")
            used_ocpu += ocpus
            used_mem += mem
    # E2：前 2 台免费。
    e2 = [r for r in running
          if r.get("shape") == "VM.Standard.E2.1.Micro"]
    if len(e2) <= E2_COUNT_LIMIT:
        for rec in e2:
            rec["classification"] = "free"
            rec["reason"] = "E2.1.Micro 在免费 2 台内"
    elif any(not r.get("time-created") for r in e2):
        for rec in e2:
            rec["classification"] = "uncertain"
            rec["reason"] = "E2 超 2 台但有实例缺创建时间，判定不了哪台超额"
    else:
        for idx, rec in enumerate(sorted(
                e2, key=lambda r: r.get("time-created") or "")):
            if idx < E2_COUNT_LIMIT:
                rec["classification"] = "free"
                rec["reason"] = "E2.1.Micro 在免费 2 台内"
            else:
                rec["classification"] = "paid"
                rec["reason"] = "E2.1.Micro 超免费 2 台"
    return out


def select_stop_targets(classified, cfg):
    """从判定结果里选停机目标，返回 (targets, skipped_protected,
    uncertain)。保护名单永远优先；uncertain 永不停。"""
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
    return targets, skipped, uncertain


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


def _in_cooldown(cfg, profile, now):
    entry = (cfg.get("last_triggered_by_profile") or {}).get(profile)
    if not isinstance(entry, dict):
        return False
    if entry.get("month") != now.strftime("%Y-%m"):
        return False
    last = _parse_time(entry.get("at"))
    return last is not None and now - last < timedelta(
        hours=COST_GUARD_COOLDOWN_HOURS)


def _instance_summary(rec):
    return {
        "name": rec.get("display-name") or rec.get("name") or "?",
        "shape": rec.get("shape"),
        "region": rec.get("region"),
        "classification": rec.get("classification"),
        "reason": rec.get("reason"),
        "id_tail": (rec.get("id") or "")[-4:],
    }


def fmt_cost_guard_record(record, lang="zh"):
    """触发记录的通知正文（中英双语，标题由通知通道另加）。"""
    en = lang == "en"
    lines = []
    if en:
        lines.append(
            f"Account {record.get('label')}: month-to-date cost "
            f"{record.get('cost'):.2f} {record.get('currency')} "
            f"exceeds the threshold "
            f"{record.get('threshold'):.2f} {record.get('currency')}.")
        lines.append("Note: OCI cost data lags by hours; this stops "
                     "further charges, it cannot undo charges "
                     "already incurred.")
    else:
        lines.append(
            f"账号 {record.get('label')}：本月消费 "
            f"{record.get('cost'):.2f} {record.get('currency')}，"
            f"已超过阈值 {record.get('threshold'):.2f} "
            f"{record.get('currency')}。")
        lines.append("注：OCI 成本数据滞后几小时，本次止损只能止住"
                     "后面的费用，已产生的费用收不回来。")
    stopped = record.get("stopped") or []
    if record.get("action") == "alert_only":
        lines.append("Action: alert only, nothing was stopped."
                     if en else "动作：只报警，未停任何实例。")
    elif stopped:
        lines.append("Gracefully stopped (never terminated/deleted):"
                     if en else "已优雅停机（绝不终止/删机）：")
        for item in stopped:
            lines.append(f"• {item.get('name')} ({item.get('shape')}, "
                         f"{item.get('region')}) — {item.get('reason')}")
    else:
        lines.append("No paid / over-quota running instance to stop."
                     if en else "没有可停的付费/超额运行中实例。")
    for item in record.get("skipped_protected") or []:
        lines.append(
            (f"• Protected, not stopped: {item.get('name')}"
             if en else f"• 保护名单，未停：{item.get('name')}"))
    for item in record.get("uncertain") or []:
        lines.append(
            (f"• Unclear if paid, alert only: {item.get('name')} "
             f"({item.get('reason')})" if en else
             f"• 判定不了是否付费，只报警未停：{item.get('name')}"
             f"（{item.get('reason')}）"))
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
        "Stopped instances keep SSH reachable after a manual start; "
        "records are on the monthly-cost page." if en else
        "停机实例手动开机后 SSH 仍可连；触发记录在本月消费页可查。")
    return "\n".join(lines)


def _default_deps():
    return {
        "profiles": _profiles(),
        "label": lambda name: bot_config.profile_display_name(name),
        "client": lambda profile, region=None:
            bot_config.get_oci_client(profile=profile, region=region),
        "tenancy": lambda profile:
            bot_config.get_profile_config(profile)["compartment_id"],
        "fetch_cost": fetch_mtd_cost,
        "list_regions": list_subscribed_regions,
        "list_instances": list_instances,
        "attach_ips": attach_public_ips,
        "stop": stop_instance,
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


def run_cost_guard_check(cfg=None, now=None, force=False, deps=None,
                         notify=None, path=None, save=True):
    """跑一轮成本熔断检查，返回结果字典。

    未开启或未到频率（且非 force）时直接返回 skipped。force=True
    为手动立即检查（绕过频率与冷却，但总开关关时仍不跑）。
    每账号：查本月消费，超该账号阈值才触发——判定实例、按动作/
    范围/深度执行、记记录、双通道报警。单账号失败记 errors，
    不影响其他账号。deps/notify 可注入（测试用）。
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
            continue
        if cost <= threshold:
            continue
        if not force and _in_cooldown(cfg, profile, now):
            continue
        record = {
            "at": now.isoformat(),
            "profile": profile,
            "label": deps["label"](profile),
            "month": now.strftime("%Y-%m"),
            "cost": round(float(cost), 4),
            "currency": currency or "SGD",
            "threshold": threshold,
            "action": cfg["action"],
            "scope": cfg["scope"],
            "stopped": [],
            "skipped_protected": [],
            "uncertain": [],
            "released_ips": [],
            "deleted_volumes": [],
            "errors": [],
        }
        gather_errors = []
        try:
            _regions, region_clients, instances = _gather_instances(
                deps, profile, tenancy_id, gather_errors)
        except Exception as exc:  # noqa: BLE001
            region_clients, instances = {}, []
            gather_errors.append(f"查实例失败：{exc}")
        record["errors"].extend(gather_errors)
        classified = classify_instances(instances)
        # 公网 IP 不明的区域：保护名单核对不了，目标降级为只报警。
        for rec in classified:
            if rec.get("ip_unknown") \
                    and rec.get("classification") in ("paid", "free"):
                rec["classification"] = "uncertain"
                rec["reason"] = "公网 IP 查不到，保护名单核对不了"
        targets, skipped, uncertain = select_stop_targets(
            classified, cfg)
        record["skipped_protected"] = [
            _instance_summary(r) for r in skipped]
        record["uncertain"] = [_instance_summary(r) for r in uncertain]
        if cfg["action"] == "alert_stop":
            for rec in targets:
                cli = region_clients.get(rec.get("region"))
                try:
                    deps["stop"](cli, rec.get("id"))
                except Exception as exc:  # noqa: BLE001
                    record["errors"].append(
                        f"停机 {rec.get('display-name')} 失败：{exc}")
                else:
                    record["stopped"].append(_instance_summary(rec))
            _apply_depth(deps, cfg, region_clients, tenancy_id, record)
        cfg.setdefault("last_triggered_by_profile", {})[profile] = {
            "month": record["month"], "at": record["at"],
            "cost": record["cost"]}
        cfg.setdefault("records", []).append(record)
        cfg["records"] = cfg["records"][-COST_GUARD_MAX_RECORDS:]
        triggered.append(record)
        title = "🛑 成本熔断触发"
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


def public_cost_guard(cfg=None, profiles=None, path=None):
    """面板/机器人展示形状：配置 + 每账号阈值 + 记录 + 警告文案。

    环境变量保护 IP 只报个数不报值；用户维护的保护名单原样返回
    （面板编辑要用，面板本身已鉴权）。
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
        "release_unbound_ips": cfg["release_unbound_ips"],
        "delete_excess_volumes": cfg["delete_excess_volumes"],
        "thresholds": cfg["thresholds"],
        "profiles": [{"name": name,
                      "label": bot_config.profile_display_name(name),
                      "threshold": cfg["thresholds"].get(name)}
                     for name in profiles],
        "protected": cfg["protected"],
        "env_protected_count": len(env_protected_ips()),
        "last_checked_at": cfg["last_checked_at"],
        "records": list(reversed(cfg["records"])),
        "capacity_warning": COST_GUARD_CAPACITY_WARNING,
    }
