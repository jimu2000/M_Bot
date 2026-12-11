#!/usr/bin/env python3
"""本月消费路由：各账号指定月至今（MTD）费用汇总。

  - GET /api/monthly-cost：一次查全部已配置账号，每账号返回
    该月费用、币种、预算（SGD 1.00）、是否超预算、订阅区域、
    每日明细与近 6 个月发票；单账号失败时该账号记 error，不影响
    其他账号；费用为 0 也正常返回，不是失败。合计按币种分别算
    （币种不同不硬加）。
  - month 参数：?month=YYYY-MM，默认当月；格式不对返回 400。
    服务端缓存按月份分 key（别让上月数据串到本月）。
  - 数据来源与机器人端菜单 47 同源：tgbot/billing.py 的
    fetch_mtd_cost（用量 API，MONTHLY 粒度）、fetch_daily_costs
    （DAILY 粒度）与 list_subscribed_regions；只读调用，不停机、
    不写状态。走面板已有的 OCI 连接（web/deps.get_oci_client），
    不新建账号、不改权限。
"""

import re
import threading
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from tgbot import config as bot_config
from tgbot.bark import load_bark_config
from tgbot.billing import (
    BUDGET_SGD,
    collect_monthly_costs,
    fetch_usage_summary,
    fmt_usage_total,
    public_billing_report,
    run_billing_check,
)
from tgbot.daily_report import (
    build_daily_report_text,
    load_daily_report_state,
    public_daily_report,
    record_daily_report_error,
    record_daily_report_preview,
    update_daily_report,
)
from tgbot.services import fmt_quota_summary
from oci.quota import get_free_tier_summary
from tgbot.cost_guard import (
    public_cost_guard,
    run_cost_guard_check,
    update_cost_guard,
)
from web import config
from web.deps import (
    error_response,
    get_current_user,
    get_oci_client,
    get_region_counts,
    oci_error_response,
)
from oci.client import OCIError

router = APIRouter()

# Monthly-cost server cache TTL (seconds): each call runs one Usage API
# call per account, several seconds serially; repeat visits within 30s
# return the cache, and a manual refresh (refresh=1) bypasses it
# (same rule as the quota cache in web/routes/quota.py).
# 本月消费服务端缓存 TTL（秒）：每次查询每个账号跑一次用量 API，
# 串行几秒；30 秒内重复访问直接返回缓存，手动刷新（refresh=1）绕过
# 缓存（与 web/routes/quota.py 的配额缓存同规则）。
MONTHLY_COST_CACHE_TTL = 30

_MONTHLY_COST_CACHE = {}
_MONTHLY_COST_CACHE_LOCK = threading.Lock()

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def clear_monthly_cost_cache():
    """清本月消费缓存（费用只读查询，一般不用清；留给测试与手动刷新）。"""
    with _MONTHLY_COST_CACHE_LOCK:
        _MONTHLY_COST_CACHE.clear()


def _web_client_factory(profile):
    """collect_monthly_costs 的 client 工厂：走面板已有的 OCI 连接。"""
    cli = get_oci_client(profile)
    tenancy_id = config.get_profile_config(profile)["compartment_id"]
    return cli, tenancy_id


@router.get("/api/monthly-cost")
def monthly_cost(month: str = Query(default=None),
                 refresh: bool = Query(default=False),
                 username: str = Depends(get_current_user)):
    """全部账号指定月至今费用汇总。

    month=YYYY-MM：查该月，默认当月；格式不对返回 400。
    refresh=true：绕过服务端缓存，强制重新查询（前端刷新按钮用）。
    缓存按月份分 key。
    """
    if month is None:
        month = datetime.now(timezone.utc).strftime("%Y-%m")
    if not _MONTH_RE.match(month):
        return error_response(f"month 格式不对：{month}，应为 YYYY-MM",
                              status_code=400)
    cache_key = f"month:{month}"
    if not refresh:
        with _MONTHLY_COST_CACHE_LOCK:
            entry = _MONTHLY_COST_CACHE.get(cache_key)
        if entry and time.monotonic() < entry["expires"]:
            return entry["payload"]
    try:
        counts = get_region_counts()
        labels = {name: config.profile_display_name(name, counts.get(name))
                  for name in config.PROFILES}
        accounts = collect_monthly_costs(
            profiles=list(config.PROFILES), labels=labels,
            client_factory=_web_client_factory, month=month)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    totals = {}
    for entry in accounts:
        if entry.get("error"):
            continue
        currency = entry.get("currency") or "SGD"
        totals[currency] = totals.get(currency, 0.0) + \
            float(entry.get("mtd_cost") or 0)
    payload = {"ok": True,
               "month": month,
               "budget": BUDGET_SGD,
               "accounts": accounts,
               "totals": {cur: round(total, 4)
                          for cur, total in totals.items()}}
    with _MONTHLY_COST_CACHE_LOCK:
        _MONTHLY_COST_CACHE[cache_key] = {
            "expires": time.monotonic() + MONTHLY_COST_CACHE_TTL,
            "payload": payload,
        }
    return payload


# ---------------- 账单预警 / 每日报告 ----------------
# 账单预警状态与告警历史在 tgbot/billing.py 的 billing_state.json；
# 每日报告开关与最近报告在 tgbot/daily_report.py 的
# daily_report.json。网页与机器人读同一份文件，不另造状态。

def _account_labels():
    return {name: config.profile_display_name(name)
            for name in config.PROFILES}


@router.get("/api/billing-report")
def billing_report(username: str = Depends(get_current_user)):
    """账单预警状态：上次检查、三账号费用/变化/预算/状态、最近告警。"""
    return {"ok": True,
            **public_billing_report(
                profiles=list(config.PROFILES),
                labels=_account_labels())}


@router.post("/api/billing-report/check")
def billing_report_check_now(username: str = Depends(get_current_user)):
    """立即检查一次账单（手动只查不动作，绝不停付费实例）。

    复用定时账单预警的检查与记录逻辑，但 stop_paid=False：发现
    付费实例只记录告警，不停机。结果落 billing_state.json 并刷新
    网页展示；不发 TG/Bark（定时任务有变化时仍会通知）。
    """
    outcome = run_billing_check(
        profiles=list(config.PROFILES),
        labels=_account_labels(),
        stop_paid=False,
        manual=True)
    return {"ok": True,
            "manual": True,
            "stop_paid": False,
            "alerts": outcome["alerts"],
            **outcome["report"]}


class DailyReportBody(BaseModel):
    """每日报告开关（与机器人菜单 29 同一份共享状态）。"""

    on: bool


@router.get("/api/daily-report")
def daily_report_status(username: str = Depends(get_current_user)):
    """每日报告开关、发送时间、最近报告/预览。"""
    return {"ok": True, **public_daily_report()}


@router.put("/api/daily-report")
def daily_report_update(body: DailyReportBody,
                        username: str = Depends(get_current_user)):
    """开关每日报告；网页与机器人菜单 29 立即同步。

    网页首次开启且尚无 Telegram chat_id 时，依次用 Bark 配置里
    记录的 chat_id、白名单第一个用户 ID 作为通知目标；都没有时
    仍保存开关，但 has_chat_id=false，界面提示去菜单 29 开一次。
    """
    fields = {"on": body.on}
    current = load_daily_report_state()
    if body.on and not current.get("chat_id"):
        chat_id = load_bark_config().get("chat_id")
        if not chat_id and bot_config.ALLOWED_USER_IDS:
            chat_id = next(iter(bot_config.ALLOWED_USER_IDS))
        if chat_id:
            fields["chat_id"] = chat_id
    state = update_daily_report(fields)
    return {"ok": True, **public_daily_report(state)}


@router.post("/api/daily-report/preview")
def daily_report_preview(username: str = Depends(get_current_user)):
    """生成一份每日报告预览（只预览，不发送、不改开关）。"""
    profile = config.DEFAULT_PROFILE
    if profile not in config.PROFILES:
        profile = next(iter(config.PROFILES), profile)
    try:
        cli = get_oci_client(profile)
        compartment = config.get_profile_config(profile)["compartment_id"]
        summary = get_free_tier_summary(cli, compartment)
        items = fetch_usage_summary(cli, compartment, "MONTHLY")
        text = build_daily_report_text(
            summary, items, config.profile_display_name(profile),
            fmt_quota_summary, fmt_usage_total)
    except OCIError as exc:
        record_daily_report_error(str(exc))
        return oci_error_response(exc)
    except Exception as exc:  # noqa: BLE001 - 预览失败明确回错
        record_daily_report_error(str(exc))
        return error_response(f"每日报告预览生成失败：{exc}",
                              status_code=502)
    state = record_daily_report_preview(text, profile=profile)
    return {"ok": True, **public_daily_report(state)}


# ---------------- 成本熔断（金额止损） ----------------
# 配置/判定/执行在 tgbot/cost_guard.py；这里只做鉴权后的读写入口。
# 开启、默认删机顺序、含免费范围、释放 IP、删盘确认门控在 update_cost_guard
# 里统一校验，网页与机器人共用同一套规则。

class CostGuardBody(BaseModel):
    """成本熔断设置（只改传了的字段）。

    acknowledged_* 是二次确认标记：开启、默认先降配后删除顺序、
    停机范围含免费实例、释放未绑保留 IP、删除多余启动盘分别须带
    对应确认才生效，否则 400 且零写入。
    """

    enabled: bool = None
    check_interval_hours: int = None
    action: str = None
    scope: str = None
    stop_order: str = None
    protected_last_downscale: bool = None
    release_unbound_ips: bool = None
    delete_excess_volumes: bool = None
    thresholds: dict = None
    protected: list = None
    acknowledged_enable: bool = False
    acknowledged_delete_instances: bool = False
    acknowledged_protected_downscale: bool = False
    acknowledged_capacity_risk: bool = False
    acknowledged_release_ips: bool = False
    acknowledged_delete_volumes: bool = False


@router.get("/api/cost-guard")
def cost_guard_status(username: str = Depends(get_current_user)):
    """成本熔断配置、每账号阈值与触发记录。"""
    return {"ok": True,
            **public_cost_guard(profiles=list(config.PROFILES))}


@router.put("/api/cost-guard")
def cost_guard_update(body: CostGuardBody,
                      username: str = Depends(get_current_user)):
    """更新成本熔断设置（确认门控不满足时 400、零写入）。"""
    fields = {key: value for key, value in body.model_dump().items()
              if value is not None}
    try:
        cfg = update_cost_guard(fields,
                                profiles=list(config.PROFILES))
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    return {"ok": True,
            **public_cost_guard(cfg, profiles=list(config.PROFILES))}


@router.post("/api/cost-guard/check")
def cost_guard_check_now(username: str = Depends(get_current_user)):
    """立即检查一次（绕过频率与冷却；总开关关时不跑）。

    触发时按当前动作/范围/深度执行并双通道报警，记录落盘后
    随响应返回。同步执行，耗时与账号数成正比。
    """
    result = run_cost_guard_check(force=True)
    return {"ok": True, "checked": result["checked"],
            "skipped": result["skipped"],
            "triggered": result["triggered"],
            "errors": result["errors"],
            **public_cost_guard(profiles=list(config.PROFILES))}
