"""账单预警：每天检查各账号本月费用与付费实例。

搬自 ~/workspace/oracle-billing/check_billing.py（逻辑一致，
调用方式改走 OCI CLI，与机器人其余部分一致）：
- 每账号本月至今（MTD）费用 vs SGD 1.00 预算（用量 API）。
- 检测本月费用较上次检查的变化（state 文件记上次费用）。
- 列各订阅区域的实例；RUNNING 且形状不是免费规格（A1.Flex /
  E2.1.Micro）的付费实例自动 STOP（只停机不删除）。跨区计费
  口径（账单实证）：A1 计算免费额度按租户总量算（含跨区），
  总量在额度内跨区机计算免费、只收非 home 区启动盘硬盘费；
  总量超额度时超额部分计算+硬盘都收费。跨区机仍有费用，
  按付费实例处理并优先；E2 跨区证据不足，保守按付费处理
  并注明不确定。拿不到 home 区时这类实例判定不明，只报警、
  绝不自动停。
- 检测免费额度超限（A1 按租户总量 > 4 OCPU / 24GB，
  E2 home 区 > 2 台）。

本模块是同步逻辑（OCI CLI 调用），定时任务在
tgbot/handlers_extra.billing_check_job 里，经 run_sync 调用。
NEVER_STOP_OCIDS 是工作服务器的保护名单（按实例 OCID）：
即使分类误判也不停。NEVER_STOP_NAMES 是旧的显示名名单，只作
兼容提示：名字命中时记 warning 提醒改配 OCID，仍按旧逻辑
跳过不停（显示名可改名、不可靠，不能当唯一保护依据）。
"""

import json
import logging
import math
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from tgbot import config as bot_config
from tgbot import i18n as bot_i18n
from tgbot._secure_io import atomic_write_json, ensure_dir_mode
from oci.instance import list_instances, stop_instance

try:
    import fcntl
except ImportError:  # pragma: no cover - 非 POSIX 平台无文件锁
    fcntl = None

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# Billing state file name (under DATA_DIR; resolved dynamically so
# web/bot and tests follow MBOT_TGBOT_DATA_DIR). 账单状态文件名
# （DATA_DIR 下；动态解析，web/bot 与测试都跟随数据目录）。
BILLING_STATE_FILENAME = "billing_state.json"
BILLING_STATE_FILE = os.path.join(bot_config.DATA_DIR,
                                  BILLING_STATE_FILENAME)
# Recent billing alerts kept for the web panel (newest last in file).
# 网页展示保留的最近账单告警条数（文件里最新在最后）。
BILLING_ALERT_HISTORY_LIMIT = 50
# Billing alert schedule shown in the panel. The actual JobQueue
# schedule lives in tgbot/bot.py (BILLING_CHECK_TIME, 08:00
# Asia/Shanghai). 面板展示的账单预警时间；实际调度在
# tgbot/bot.py 的 BILLING_CHECK_TIME（北京时间 08:00）。
BILLING_CHECK_TIME_TEXT = "08:00"
BILLING_CHECK_TIMEZONE = "Asia/Shanghai"
# Usage-summary window for the daily report (months). 每日报告
# 用量汇总窗口（月）。
USAGE_MONTHS = 3
# =====================================================
BUDGET_SGD = 1.00
FREE_SHAPES = {"VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro"}
A1_OCPU_LIMIT = 4
A1_MEM_LIMIT = 24
E2_COUNT_LIMIT = 2
# 工作服务器保护名单（按实例 OCID，部署时填真实 OCID）：
# 即使分类误判也绝不停。显示名会改名、不可靠，只作兼容。
NEVER_STOP_OCIDS = set()
# 旧的显示名保护名单（兼容）：名字命中时仍跳过不停，但记 warning
# 提醒改配 OCID（显示名不是稳定标识）。
NEVER_STOP_NAMES = {
    "2026-11-12 02:26",
    "2026-11-12 03:48",
    "instance-20261111-1825",
    "instance-20261111-1947",
    "instance-20261119-1109",
    "26-11-14 13:55",
}


def clean_region(value):
    """区域代码归一化：非空字符串才算拿到，否则 None。"""
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def profile_home_region(profile):
    """账号 home 区（profile 配置的 region）；拿不到返回 None。"""
    try:
        cfg = bot_config.get_profile_config(profile)
    except Exception:  # noqa: BLE001 - 拿不到 home 区按判定不明处理
        return None
    return clean_region((cfg or {}).get("region"))


def cross_region_reason(shape, region, home_region,
                        over_quota=False):
    """跨区免费规格的判定理由（中英双语）。

    A1 计算免费额度按租户总量算（含跨区）：总量在额度内跨区机
    计算免费、只收非 home 区启动盘硬盘费（账单实证）；总量超
    额度时超额部分计算+硬盘都收费。E2 跨区证据不足，保守按
    付费处理并注明不确定，不凭猜放行。
    """
    if shape == "VM.Standard.E2.1.Micro":
        return (
            f"{shape} 在非 home 区 {region}（home 区 "
            f"{home_region}），跨区计费证据不足，保守按付费"
            "处理（至少硬盘收费）",
            f"{shape} is in non-home region {region} (home "
            f"region {home_region}); cross-region billing "
            "evidence is insufficient, so it is conservatively "
            "treated as paid (at least the boot volume is billed)",
        )
    if over_quota:
        return (
            f"{shape} 跨区（{region}，home 区 {home_region}）"
            "且超免费总量，计算+硬盘收费",
            f"{shape} is cross-region ({region}, home region "
            f"{home_region}) and over the tenant free-quota "
            "total; compute and boot volume are billed",
        )
    return (
        f"{shape} 跨区（{region}，home 区 {home_region}）："
        "计算在免费额度内免费，只收硬盘费",
        f"{shape} is cross-region ({region}, home region "
        f"{home_region}): compute is free within the tenant "
        "free quota, the boot volume is billed",
    )


def unknown_home_reason(shape, region):
    """拿不到 home 区时免费规格判定不明的理由（中英双语）。"""
    return (
        f"拿不到账号 home 区，判定不了 {shape}（{region}）是否免费，"
        "只报警不自动停",
        f"home region unknown, cannot tell whether {shape} "
        f"({region}) is free; alert only, never auto-stop",
    )


def is_protected_instance(inst):
    """实例是否在保护名单里：OCID 命中即保护；显示名命中也保护，
    但记 warning 提醒改配 OCID（显示名不可靠）。"""
    if not isinstance(inst, dict):
        return False
    if inst.get("id") in NEVER_STOP_OCIDS:
        return True
    name = inst.get("display-name")
    if name in NEVER_STOP_NAMES:
        logger.warning("付费实例「%s」靠显示名命中保护名单，显示名"
                       "不可靠，请改配实例 OCID 到 NEVER_STOP_OCIDS",
                       name)
        return True
    return False


def month_bounds(now=None, month=None):
    """起止（UTC 午夜）：(本月 1 日 00:00, 下月 1 日 00:00)。

    month 为 "YYYY-MM" 时返回该月起止；否则用 now 所在月。
    month 格式不对时抛 ValueError。
    """
    if month:
        try:
            year, mon = int(month[:4]), int(month[5:7])
            if len(month) != 7 or month[4] != "-" or not 1 <= mon <= 12:
                raise ValueError
        except (ValueError, IndexError):
            raise ValueError(f"month 格式不对：{month}，应为 YYYY-MM")
        start = datetime(year, mon, 1, tzinfo=timezone.utc)
    else:
        now = now or datetime.now(timezone.utc)
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end


def fetch_mtd_cost(cli, tenancy_id, now=None, month=None):
    """查某租户指定月至今费用，返回 (总费用, 币种)。

    month 为 "YYYY-MM" 时查该月（起止用 month_bounds）；不给时查当月。
    用量 API 要求日期精度到天（时/分/秒为 0），month_bounds 已保证。
    """
    start, end = month_bounds(now, month)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    result = cli.run(["usage-api", "usage-summary",
                      "request-summarized-usages",
                      "--tenant-id", tenancy_id,
                      "--time-usage-started", start.strftime(fmt),
                      "--time-usage-ended", end.strftime(fmt),
                      "--granularity", "MONTHLY"])
    data = result.get("data") or {} if isinstance(result, dict) else {}
    items = data.get("items") or []
    total = 0.0
    currency = "SGD"
    for item in items:
        # 熔断/预警的金额必须严格校验：异常项不能折算成 0 或
        # 部分合计，否则会误判低于阈值或拿不完整金额触发止损。
        # None/空按 0（真实 API 零费用项），其余无法解析、布尔、
        # 非有限数一律让整账号查询失败，调用方只报警不动作。
        raw_amount = item.get("computed-amount")
        if raw_amount is None or raw_amount == "":
            amount = 0.0
        elif isinstance(raw_amount, bool):
            raise ValueError(f"computed-amount 异常：{raw_amount!r}")
        else:
            try:
                amount = float(raw_amount)
            except (TypeError, ValueError):
                raise ValueError(
                    f"computed-amount 异常：{raw_amount!r}") from None
            if not math.isfinite(amount):
                raise ValueError(f"computed-amount 异常：{raw_amount!r}")
        total += amount
        # 零费用账号的币种可能是空白字符串（真实 API 实测：' '），
        # strip 后为空时保留默认值 SGD。
        cur = (item.get("currency") or "").strip()
        if cur:
            currency = cur
    return total, currency


def fetch_daily_costs(cli, tenancy_id, now=None, month=None):
    """查某租户指定月每日费用，返回按日期升序的 [{date, amount}]。

    同一用量 API，--granularity DAILY，起止用 month_bounds
    （该月 1 日到下月 1 日，UTC 午夜）；同一天多个 item（按服务分）
    按 time-usage-started 的日期（前 10 字符 YYYY-MM-DD）累加
    computed-amount；没有日期的 item 跳过（月度合计里仍算）；
    当月补到今天（UTC），历史月补到该月最后一天，缺记录的天补 0；
    amount 保留 4 位小数。
    """
    now = now or datetime.now(timezone.utc)
    start, end = month_bounds(now, month)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    result = cli.run(["usage-api", "usage-summary",
                      "request-summarized-usages",
                      "--tenant-id", tenancy_id,
                      "--time-usage-started", start.strftime(fmt),
                      "--time-usage-ended", end.strftime(fmt),
                      "--granularity", "DAILY"])
    data = result.get("data") or {} if isinstance(result, dict) else {}
    items = data.get("items") or []
    by_day = {}
    for item in items:
        started = item.get("time-usage-started") or ""
        day = started[:10]
        if len(day) != 10:
            continue
        by_day[day] = by_day.get(day, 0.0) + \
            _to_float(item.get("computed-amount"))
    # 补全范围：当月补到今天，历史月补到月末（end 的前一天）。
    current_start, _ = month_bounds(now)
    if start == current_start:
        last = now.date()
    else:
        last = (end - timedelta(days=1)).date()
    days = []
    day = start.date()
    while day <= last:
        key = day.isoformat()
        days.append({"date": key,
                     "amount": round(by_day.get(key, 0.0), 4)})
        day += timedelta(days=1)
    return days


def usage_time_window(months=USAGE_MONTHS, now=None):
    """用量查询时间窗口：(开始, 结束)，RFC3339（UTC，精度到天）。"""
    end = (now or datetime.now(timezone.utc)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=30 * months)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return start.strftime(fmt), end.strftime(fmt)


def fetch_usage_summary(cli, compartment_id, granularity,
                        months=USAGE_MONTHS):
    """调用量 API，返回 items 列表（每日报告/费用汇总共用）。

    granularity：DAILY / HOURLY / MONTHLY。tenant-id 传 tenancy
    OCID（根 compartment 即 tenancy）。
    """
    start, end = usage_time_window(months)
    result = cli.run(["usage-api", "usage-summary",
                      "request-summarized-usages",
                      "--tenant-id", compartment_id,
                      "--time-usage-started", start,
                      "--time-usage-ended", end,
                      "--granularity", granularity])
    data = result.get("data") or {} if isinstance(result, dict) else {}
    if isinstance(data, dict):
        return data.get("items") or []
    return []


def usage_currency(items, fallback=""):
    """从用量 items 取第一个非空币种（0 元项币种可能是空格）。"""
    for item in items or []:
        currency = str(item.get("currency") or "").strip()
        if currency:
            return currency
    return fallback


def fmt_usage_total(items, months=USAGE_MONTHS, lang="zh"):
    """汇总近 N 个月总费用与币种（每日报告费用段）。"""
    if not items:
        return bot_i18n.t(lang, "cost.no_usage", months=months)
    total = sum(_to_float(i.get("computed-amount")) for i in items)
    currency = usage_currency(items)
    return bot_i18n.t(lang, "cost.total", months=months, total=total,
                      currency=currency)


def _six_months_start(now):
    """近 6 个月窗口的起点：5 个月前那个月的 1 日（UTC 午夜）。"""
    year, mon = now.year, now.month - 5
    while mon <= 0:
        mon += 12
        year -= 1
    return datetime(year, mon, 1, tzinfo=timezone.utc)


def _to_float(value):
    """安全转 float：非数字/布尔/非有限数记 0。

    NaN/Infinity 一旦进入费用汇总会污染总额且比较恒假，
    账单预警与熔断都会静默失效，必须在这里挡掉。
    """
    if isinstance(value, bool):
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _invoice_field(item, *names):
    """按多个可能字段名取值（CLI 输出 kebab-case，REST 为 camelCase）。"""
    for name in names:
        if item.get(name) is not None:
            return item.get(name)
    return None


def _invoice_currency(value):
    """发票币种归一化：真实 API 返回对象，旧/测试数据可能是字符串。"""
    if isinstance(value, dict):
        value = (value.get("currency-code") or value.get("currencyCode")
                 or value.get("code") or "")
    value = str(value or "").strip()
    return value or "SGD"


def _is_invoice_unpaid(inv):
    """未缴：未付清且状态为 OPEN/PAST_DUE，或未关闭且仍有应付余额。

    OSP Gateway 的真实状态为 OPEN / PAST_DUE / PAYMENT_SUBMITTED /
    CLOSED，并另有 is-paid；CLOSED 且余额为 0 的发票即使 is-paid
    为 false 也不算未缴（真实账号已验证）。
    """
    if inv.get("is_paid") is True:
        return False
    status = (inv.get("status") or "").upper()
    balance = _to_float(inv.get("balance"))
    if status in ("OPEN", "PAST_DUE"):
        return True
    return status not in ("CLOSED", "PAID") and balance > 0


def fetch_invoices(cli, tenancy_id, now=None, home_region=None):
    """查某租户近 6 个月的发票，返回 (invoices, available)。

    发票不在 Usage API 下，而在 OSP Gateway：
    oci osp-gateway invoice-service invoice list
      --osp-home-region <home region> --compartment-id <tenancy OCID>
      --time-invoice-start ... --time-invoice-end ... --limit 50
    Python SDK 对应 oci.osp_gateway.InvoiceServiceClient.list_invoices。
    home_region 不传时取 cli.region（面板/机器人工厂都按账号 home
    region 建 client）；拿不到字符串 region 时返回 ([], False)。
    命令失败或账号无权限时同样返回 ([], False)，不抛异常、不影响
    费用页；前端据此显示“发票接口不可用”。
    每条发票归一化为 {invoice_number, date, total_amount, currency,
    status, balance, is_paid, unpaid}，按日期倒序。字段按真实 API：
    invoice-amount / invoice-amount-due / invoice-status / is-paid，
    currency 是含 currency-code 的对象；同时兼容旧测试的简化字段。
    """
    now = now or datetime.now(timezone.utc)
    start = _six_months_start(now)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    region = home_region or getattr(cli, "region", None)
    if not isinstance(region, str) or not region.strip():
        return [], False
    try:
        result = cli.run(["osp-gateway", "invoice-service", "invoice",
                          "list",
                          "--osp-home-region", region.strip(),
                          "--compartment-id", tenancy_id,
                          "--time-invoice-start", start.strftime(fmt),
                          "--time-invoice-end", now.strftime(fmt),
                          "--limit", "50",
                          "--sort-by", "INVOICE_DATE",
                          "--sort-order", "DESC"])
    except Exception:  # noqa: BLE001 - 发票接口不可用不影响费用
        return [], False
    data = result.get("data") or {} if isinstance(result, dict) else {}
    items = data.get("items") or [] if isinstance(data, dict) else []
    invoices = []
    for item in items:
        if not isinstance(item, dict):
            continue
        date_raw = _invoice_field(item, "time-invoice", "timeInvoice") or ""
        is_paid = _invoice_field(item, "is-paid", "isPaid")
        inv = {
            "invoice_number": _invoice_field(
                item, "invoice-number", "invoiceNumber") or "",
            "date": str(date_raw)[:10],
            "total_amount": round(
                _to_float(_invoice_field(
                    item, "invoice-amount", "invoiceAmount",
                    "total-amount", "totalAmount")), 4),
            "currency": _invoice_currency(
                _invoice_field(item, "currency")),
            "status": _invoice_field(
                item, "invoice-status", "invoiceStatus",
                "status") or "",
            "balance": round(
                _to_float(_invoice_field(
                    item, "invoice-amount-due", "invoiceAmountDue",
                    "balance", "outstanding-balance",
                    "balance-amount", "balanceAmount")), 4),
            "is_paid": is_paid if isinstance(is_paid, bool) else None,
        }
        inv["unpaid"] = _is_invoice_unpaid(inv)
        invoices.append(inv)
    invoices.sort(key=lambda i: i["date"], reverse=True)
    return invoices, True


def monthly_cost_entry(profile, label, cli, tenancy_id, now=None, month=None):
    """只读查某账号本月至今费用（菜单“本月消费”用）。

    只调用量 API 与区域订阅列表，不列实例、不停机、不写任何状态，
    与会停付费实例的 check_account_billing 不同。区域列表失败时
    regions 记空列表，不影响费用本身。费用为 0 也正常返回，不是失败。
    每日明细（daily）调 fetch_daily_costs，失败时记 daily=[]，
    不影响月度合计与 regions。发票（invoices）调 fetch_invoices，
    接口不可用时记 [] 且 invoices_available=False，不影响费用。
    month 为 "YYYY-MM" 时查该月，否则查当月；预算与超预算判断按
    所选月份算。
    """
    mtd_cost, currency = fetch_mtd_cost(cli, tenancy_id, now, month)
    try:
        daily = fetch_daily_costs(cli, tenancy_id, now, month)
    except Exception:  # noqa: BLE001 - 每日明细失败不影响月度合计
        daily = []
    try:
        invoices, invoices_available = fetch_invoices(cli, tenancy_id, now)
    except Exception:  # noqa: BLE001 - 发票失败不影响费用
        invoices, invoices_available = [], False
    try:
        regions = list_subscribed_regions(cli, tenancy_id)
    except Exception:  # noqa: BLE001 - 区域列表失败不影响费用
        regions = []
    start, _end = month_bounds(now, month)
    return {
        "profile": profile,
        "label": label,
        "month": start.strftime("%Y-%m"),
        "mtd_cost": round(mtd_cost, 4),
        "currency": currency,
        "budget": BUDGET_SGD,
        "over_budget": mtd_cost > BUDGET_SGD,
        "regions": regions,
        "daily": daily,
        "invoices": invoices,
        "has_unpaid": any(i.get("unpaid") for i in invoices),
        "invoices_available": invoices_available,
    }


def collect_monthly_costs(profiles=None, labels=None, now=None,
                          client_factory=None, month=None):
    """遍历账号查指定月至今费用；单账号失败只记 error，不影响其他账号。

    profiles 默认全部已配置账号；labels 可按账号给显示名（不给时用
    profile_display_name）；client_factory(profile) -> (cli, tenancy_id)
    默认走 bot_config（网页端传自己的工厂，用面板已有的 OCI 连接）。
    month 为 "YYYY-MM" 时查该月，否则查当月。
    """
    results = []
    for profile in (profiles if profiles is not None
                    else list(bot_config.PROFILES)):
        label = (labels or {}).get(profile) or \
            bot_config.profile_display_name(profile)
        try:
            if client_factory is None:
                cfg = bot_config.get_profile_config(profile)
                cli = bot_config.get_oci_client(profile=profile)
                tenancy_id = cfg["compartment_id"]
            else:
                cli, tenancy_id = client_factory(profile)
            results.append(monthly_cost_entry(profile, label, cli,
                                              tenancy_id, now, month))
        except Exception as exc:  # noqa: BLE001 - 单账号失败不影响其他
            results.append({"profile": profile, "label": label,
                            "error": str(exc)})
    return results


def list_subscribed_regions(cli, tenancy_id):
    """查某租户已订阅且 READY 的区域代码列表。"""
    result = cli.run(["iam", "region-subscription", "list",
                      "--tenancy-id", tenancy_id])
    data = result.get("data") or [] if isinstance(result, dict) else []
    return [r.get("region-name") for r in data
            if r.get("status") == "READY" and r.get("region-name")]


def check_account_billing(profile, now=None, stop_paid=True):
    """检查一个账号的账单与实例，返回结果字典。

    stop_paid=True（定时账单预警）时，付费 RUNNING 实例会被自动
    STOP（结果里 stopped 列出已停的，stop_errors 列出停失败的）；
    stop_paid=False（网页手动检查）时只查不动作，付费实例只记录
    在 paid_running 里，绝不停机。工作服务器在保护名单里的绝不停。
    跨区 A1 计算在租户免费总量内免费、只收硬盘费，超总量
    计算+硬盘收费；跨区机仍记 paid_running、定时检查同样
    自动 STOP；free_over 的 A1 按租户总量统计。拿不到 home
    区时 A1/E2 记 uncertain
    只报警、绝不自动停（非免费规格仍是付费，不受影响）。
    """
    cfg = bot_config.get_profile_config(profile)
    tenancy_id = cfg["compartment_id"]
    home_region = clean_region((cfg or {}).get("region"))
    cli = bot_config.get_oci_client(profile=profile)
    mtd_cost, currency = fetch_mtd_cost(cli, tenancy_id, now)
    regions = list_subscribed_regions(cli, tenancy_id)

    instances = []
    stopped = []
    paid_found = []
    uncertain_found = []
    stop_errors = []
    a1_ocpus = 0.0
    a1_mem = 0.0
    e2_count = 0
    pending = []
    for region in regions:
        region_cli = bot_config.get_oci_client(profile=profile,
                                               region=region)
        try:
            region_instances = list_instances(region_cli, tenancy_id)
        except Exception as exc:  # noqa: BLE001 - 单区失败不影响其他区
            instances.append({"region": region, "error": str(exc)})
            continue
        for inst in region_instances or []:
            shape_config = inst.get("shape-config") or {}
            rec = {
                "name": inst.get("display-name"),
                "id": inst.get("id"),
                "shape": inst.get("shape"),
                "state": inst.get("lifecycle-state"),
                "region": region,
                "home_region": home_region,
                "ocpus": shape_config.get("ocpus"),
                "memory": shape_config.get("memory-in-gbs"),
                "time_created": inst.get("time-created"),
            }
            instances.append(rec)
            pending.append((inst, rec, region_cli))
    # A1 计算免费额度按租户总量分配（含跨区），创建时间先后占用；
    # 放不进额度的记超额（跨区超额计算+硬盘收费，额度内跨区
    # 只收硬盘费）。总量在额度内时全部跨区机都是只收硬盘费。
    a1_over_ids = set()
    used_ocpu = used_mem = 0.0
    a1_running = [rec for _i, rec, _c in pending
                  if rec["state"] == "RUNNING"
                  and rec["shape"] == "VM.Standard.A1.Flex"]
    for rec in sorted(a1_running,
                      key=lambda r: (r.get("time_created")
                                     or "9999")):
        ocpus = rec.get("ocpus") or 0
        mem = rec.get("memory") or 0
        a1_ocpus += ocpus
        a1_mem += mem
        if used_ocpu + ocpus <= A1_OCPU_LIMIT \
                and used_mem + mem <= A1_MEM_LIMIT:
            rec["compute_free"] = True
        else:
            rec["compute_free"] = False
            a1_over_ids.add(rec.get("id"))
        used_ocpu += ocpus
        used_mem += mem
    for inst, rec, region_cli in pending:
        region = rec["region"]
        if rec["state"] != "RUNNING":
            rec["classification"] = "not_running"
            continue
        shape = rec["shape"]
        if shape in FREE_SHAPES and not home_region:
            rec["classification"] = "uncertain"
            rec["reason"], rec["reason_en"] = unknown_home_reason(
                shape, region)
            uncertain_found.append(rec)
            continue
        if shape in FREE_SHAPES and region != home_region:
            rec["classification"] = "paid"
            rec["cross_region"] = True
            over = rec.get("id") in a1_over_ids
            rec["billing_kind"] = (
                "cross_e2_uncertain"
                if shape == "VM.Standard.E2.1.Micro"
                else "compute_and_disk" if over else "disk_only")
            rec["reason"], rec["reason_en"] = cross_region_reason(
                shape, region, home_region, over_quota=over)
        elif shape == "VM.Standard.A1.Flex":
            rec["classification"] = "free"
            rec["reason"] = "A1 在 home 区，按租户免费额度总量判定"
            rec["reason_en"] = (
                "A1 in the home region; counted against the "
                "tenant free-quota total")
            continue
        elif shape == "VM.Standard.E2.1.Micro":
            rec["classification"] = "free"
            rec["reason"] = "E2.1.Micro 在 home 区，按免费 2 台合计判定"
            rec["reason_en"] = (
                "E2.1.Micro in the home region; counted against "
                "the free 2-instance quota in aggregate")
            e2_count += 1
            continue
        else:
            rec["classification"] = "paid"
            rec["reason"] = f"非免费规格 {shape}"
            rec["reason_en"] = f"non-free shape {shape}"
        paid_found.append(rec)
        if not stop_paid or is_protected_instance(inst):
            continue
        try:
            stop_instance(region_cli, inst["id"])
            stopped.append(rec)
        except Exception as exc:  # noqa: BLE001
            stop_errors.append({"instance": inst.get("display-name"),
                                "error": str(exc)})

    free_over = []
    if a1_ocpus > A1_OCPU_LIMIT or a1_mem > A1_MEM_LIMIT:
        free_over.append(
            f"A1 超免费额度: {a1_ocpus} OCPU / {a1_mem} GB "
            f"(上限 4 OCPU / 24 GB，租户总量含跨区统计)")
    if e2_count > E2_COUNT_LIMIT:
        free_over.append(
            f"E2.1.Micro {e2_count} 台 (免费上限 2 台，"
            f"仅 home 区 {home_region} 统计)")

    return {
        "profile": profile,
        "home_region": home_region,
        "mtd_cost": round(mtd_cost, 4),
        "currency": currency,
        "budget": BUDGET_SGD,
        "over_budget": mtd_cost > BUDGET_SGD,
        "regions": regions,
        "instances": instances,
        "paid_running": paid_found,
        "uncertain": uncertain_found,
        "stopped": stopped,
        "stop_errors": stop_errors,
        "a1_ocpus": a1_ocpus,
        "a1_mem": a1_mem,
        "e2_count": e2_count,
        "free_over": free_over,
        "stop_paid": bool(stop_paid),
    }


def _billing_state_path(path=None):
    return path or os.path.join(bot_config.DATA_DIR,
                                 BILLING_STATE_FILENAME)


def load_billing_state(path=None):
    """读账单状态。

    兼容旧格式 {profile: {"mtd_cost", "checked_at"}}；新格式在各
    profile 快照外另有 "_meta"（上次检查时间、来源、最近告警历史）。
    文件缺失/损坏返回 {}。
    """
    path = _billing_state_path(path)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_billing_state(state, path=None):
    """写账单状态（账号快照 + 告警历史；原子写盘，0600）。"""
    path = _billing_state_path(path)
    parent = os.path.dirname(path)
    if parent:
        ensure_dir_mode(parent)
    atomic_write_json(path, state, mode=0o600)
    return state


@contextmanager
def _billing_state_lock(path=None):
    """账单检查跨进程锁：定时任务与网页手动检查串行，避免状态互覆盖。"""
    target = _billing_state_path(path)
    parent = os.path.dirname(target)
    if parent:
        ensure_dir_mode(parent)
    lock_path = target + ".lock"
    handle = open(lock_path, "a+", encoding="utf-8")
    try:
        try:
            os.chmod(lock_path, 0o600)
        except OSError:
            pass
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        if fcntl is not None:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


def _billing_meta(state):
    meta = (state or {}).get("_meta")
    return meta if isinstance(meta, dict) else {}


def _billing_alert_history(state):
    alerts = _billing_meta(state).get("alerts")
    if not isinstance(alerts, list):
        return []
    return [item for item in alerts if isinstance(item, dict)]


def collect_billing_alert_records(results, prev_state, checked_at=None,
                                  labels=None, manual=False):
    """收集结构化账单告警记录（网页历史与 TG/Bark 文案同源）。

    每条记录含 at/profile/label/kind/message。告警条件与旧
    collect_billing_alerts 一致；manual=True（网页手动只查）时，
    付费实例在跑的文案明确写“只查不动作、未停机”，不误报保护名单。
    不单独对“超预算”告警，避免历史账单重复打扰；费用新增告警
    会带当前费用与预算。
    """
    at = checked_at or datetime.now(timezone.utc).isoformat()
    records = []

    def add(profile, label, kind, message):
        records.append({
            "at": at,
            "profile": profile,
            "label": label,
            "kind": kind,
            "message": message,
        })

    for res in results or []:
        profile = res.get("profile", "?")
        label = (labels or {}).get(profile) or \
            bot_config.profile_display_name(profile)
        if res.get("error"):
            add(profile, label, "check_failed",
                f"[{label}] 账单检查失败：{res['error']}")
            continue
        prev = (prev_state or {}).get(profile, {})
        if not isinstance(prev, dict):
            prev = {}
        prev_cost = prev.get("mtd_cost")
        cost = _to_float(res.get("mtd_cost"))
        currency = res.get("currency", "SGD")
        stopped_ids = {s.get("id") for s in res.get("stopped") or []}
        stopped_names = {s.get("name") for s in res.get("stopped") or []}

        def reason_suffix(rec):
            reason = rec.get("reason")
            return f"；{reason}" if reason else ""

        for stopped in res.get("stopped") or []:
            add(profile, label, "paid_stopped",
                f"[{label}] 已自动停掉付费实例 {stopped.get('name')} "
                f"({stopped.get('shape')}, {stopped.get('region')})"
                f"{reason_suffix(stopped)}")
        for err in res.get("stop_errors") or []:
            add(profile, label, "paid_stop_failed",
                f"[{label}] 停付费实例 {err.get('instance')} 失败："
                f"{err.get('error')}")
        for paid in res.get("paid_running") or []:
            if paid.get("id") in stopped_ids or (
                    not paid.get("id")
                    and paid.get("name") in stopped_names):
                continue
            if manual or res.get("stop_paid") is False:
                add(profile, label, "paid_running_manual",
                    f"[{label}] 发现付费实例在跑（手动检查只查不动作，"
                    f"未停机）：{paid.get('name')} "
                    f"({paid.get('shape')}, {paid.get('region')})"
                    f"{reason_suffix(paid)}")
            else:
                add(profile, label, "paid_running_protected",
                    f"[{label}] 发现付费实例在跑但未停（在保护名单）："
                    f"{paid.get('name')} ({paid.get('shape')}, "
                    f"{paid.get('region')}){reason_suffix(paid)}")
        for uncertain in res.get("uncertain") or []:
            add(profile, label, "uncertain_running",
                f"[{label}] 实例是否付费判定不明，只报警未停机："
                f"{uncertain.get('name')} "
                f"({uncertain.get('shape')}, "
                f"{uncertain.get('region')})"
                f"{reason_suffix(uncertain)}")
        if isinstance(prev_cost, (int, float)) and cost - prev_cost > 0.01:
            delta = round(cost - prev_cost, 4)
            add(profile, label, "cost_increase",
                f"[{label}] 本月费用新增 {delta} {currency}，"
                f"当前 {cost:.2f} {currency}"
                f"（预算 {res.get('budget', BUDGET_SGD):.2f} {currency}）")
        for over in res.get("free_over") or []:
            add(profile, label, "free_over",
                f"[{label}] {over}，超出部分会收费")
    return records


def collect_billing_alerts(results, prev_state, labels=None, manual=False):
    """从检查结果与上次状态收集告警文案（空列表表示无变化）。"""
    return [record["message"] for record in
            collect_billing_alert_records(
                results, prev_state, labels=labels, manual=manual)]

def fmt_billing_alerts(alerts):
    """告警通知全文。"""
    lines = ["⚠️ Oracle 账单预警：", ""]
    lines.extend(f"• {alert}" for alert in alerts)
    return "\n".join(lines)


def _billing_number(value):
    return value if isinstance(value, (int, float)) else None


def public_billing_report(state=None, profiles=None, labels=None, path=None):
    """网页账单预警展示形状：上次检查、三账号快照、最近告警。

    兼容旧 billing_state.json（只有 mtd_cost/checked_at）：变化量
    显示为 None（未知），告警历史为空，不编造记录。
    """
    if state is None:
        state = load_billing_state(path)
    if not isinstance(state, dict):
        state = {}
    profile_names = list(profiles) if profiles is not None else list(
        bot_config.PROFILES)
    accounts = []
    checked_times = []
    for profile in profile_names:
        raw = state.get(profile)
        raw = raw if isinstance(raw, dict) else {}
        label = (labels or {}).get(profile) or \
            bot_config.profile_display_name(profile)
        cost = _billing_number(raw.get("mtd_cost"))
        previous = _billing_number(raw.get("previous_cost"))
        delta = _billing_number(raw.get("delta"))
        if delta is None and cost is not None and previous is not None:
            delta = round(cost - previous, 4)
        budget = _billing_number(raw.get("budget"))
        budget = BUDGET_SGD if budget is None else budget
        over_budget = bool(raw.get("over_budget")) if "over_budget" in raw \
            else bool(cost is not None and cost > budget)
        alerts = raw.get("alerts") if isinstance(raw.get("alerts"), list) \
            else []
        alerts = [str(item) for item in alerts if item]
        free_over = raw.get("free_over") \
            if isinstance(raw.get("free_over"), list) else []
        free_over = [str(item) for item in free_over if item]
        error = raw.get("error") if isinstance(raw.get("error"), str) \
            and raw.get("error") else None
        checked_at = raw.get("checked_at") \
            if isinstance(raw.get("checked_at"), str) else None
        if checked_at:
            checked_times.append(checked_at)
        if error:
            status = "error"
        elif alerts or free_over or over_budget:
            status = "alert"
        elif checked_at:
            status = "ok"
        else:
            status = "unknown"
        accounts.append({
            "profile": profile,
            "label": label,
            "mtd_cost": round(cost, 4) if cost is not None else None,
            "previous_cost": round(previous, 4)
            if previous is not None else None,
            "delta": round(delta, 4) if delta is not None else None,
            "currency": raw.get("currency") or "SGD",
            "budget": budget,
            "over_budget": over_budget,
            "status": status,
            "checked_at": checked_at,
            "error": error,
            "alerts": alerts,
            "free_over": free_over,
            "paid_running_count": raw.get("paid_running_count"),
            "uncertain_count": raw.get("uncertain_count"),
            "home_region": raw.get("home_region"),
            "stopped_count": raw.get("stopped_count"),
            "stop_error_count": raw.get("stop_error_count"),
            "source": raw.get("source"),
        })
    meta = _billing_meta(state)
    last_checked_at = meta.get("last_checked_at") \
        if isinstance(meta.get("last_checked_at"), str) else None
    if not last_checked_at and checked_times:
        last_checked_at = max(checked_times)
    history = []
    for item in reversed(_billing_alert_history(state)):
        history.append({
            "at": item.get("at"),
            "profile": item.get("profile"),
            "label": item.get("label"),
            "kind": item.get("kind"),
            "message": item.get("message"),
        })
    return {
        "schedule_time": BILLING_CHECK_TIME_TEXT,
        "timezone": BILLING_CHECK_TIMEZONE,
        "budget": BUDGET_SGD,
        "last_checked_at": last_checked_at,
        "last_source": meta.get("last_source"),
        "accounts": accounts,
        "alerts": history,
    }


def _build_billing_state(results, prev_state, alert_records, checked_at,
                         manual=False, profiles=None):
    """由一轮检查结果生成新状态（保留失败账号旧快照与告警历史）。"""
    prev_state = prev_state if isinstance(prev_state, dict) else {}
    profile_names = list(profiles) if profiles is not None else [
        res.get("profile") for res in results or []]
    alerts_by_profile = {}
    for record in alert_records or []:
        alerts_by_profile.setdefault(record.get("profile"), []).append(
            record.get("message"))
    new_state = {}
    for profile in profile_names:
        old = prev_state.get(profile)
        if isinstance(old, dict):
            new_state[profile] = dict(old)
    for res in results or []:
        profile = res.get("profile")
        if not profile:
            continue
        old = prev_state.get(profile)
        old = old if isinstance(old, dict) else {}
        if res.get("error"):
            snapshot = dict(old)
            snapshot.update({
                "checked_at": checked_at,
                "error": str(res.get("error")),
                "status": "error",
                "alerts": alerts_by_profile.get(profile, []),
                "source": "manual" if manual else "scheduled",
            })
            new_state[profile] = snapshot
            continue
        previous = _billing_number(old.get("mtd_cost"))
        cost = round(_to_float(res.get("mtd_cost")), 4)
        budget = _billing_number(res.get("budget"))
        budget = BUDGET_SGD if budget is None else budget
        account_alerts = alerts_by_profile.get(profile, [])
        free_over = [str(item) for item in res.get("free_over") or []]
        over_budget = bool(res.get("over_budget", cost > budget))
        new_state[profile] = {
            "mtd_cost": cost,
            "previous_cost": previous,
            "delta": round(cost - previous, 4)
            if previous is not None else None,
            "currency": res.get("currency") or "SGD",
            "budget": budget,
            "over_budget": over_budget,
            "checked_at": checked_at,
            "error": None,
            "status": "alert" if account_alerts or free_over or over_budget
            else "ok",
            "alerts": account_alerts,
            "free_over": free_over,
            "paid_running_count": len(res.get("paid_running") or []),
            "uncertain_count": len(res.get("uncertain") or []),
            "home_region": res.get("home_region"),
            "stopped_count": len(res.get("stopped") or []),
            "stop_error_count": len(res.get("stop_errors") or []),
            "a1_ocpus": res.get("a1_ocpus"),
            "a1_mem": res.get("a1_mem"),
            "e2_count": res.get("e2_count"),
            "source": "manual" if manual else "scheduled",
        }
    history = _billing_alert_history(prev_state) + list(alert_records or [])
    new_state["_meta"] = {
        "last_checked_at": checked_at,
        "last_source": "manual" if manual else "scheduled",
        "last_alert_count": len(alert_records or []),
        "alerts": history[-BILLING_ALERT_HISTORY_LIMIT:],
    }
    return new_state


def run_billing_check(profiles=None, labels=None, now=None,
                      stop_paid=True, manual=False, check_fn=None,
                      path=None):
    """跑一轮账单检查并落盘状态/告警历史。

    定时任务 stop_paid=True（付费实例自动 STOP）；网页手动检查
    stop_paid=False、manual=True（只查不动作）。整轮持跨进程锁，
    避免定时与手动同时写 billing_state.json 互覆盖。
    返回 results/alerts/alert_records/state/report。
    """
    profile_names = list(profiles) if profiles is not None else list(
        bot_config.PROFILES)
    checked_dt = now or datetime.now(timezone.utc)
    if checked_dt.tzinfo is None:
        checked_dt = checked_dt.replace(tzinfo=timezone.utc)
    checked_at = checked_dt.astimezone(timezone.utc).isoformat()
    checker = check_fn or check_account_billing
    with _billing_state_lock(path):
        prev_state = load_billing_state(path)
        results = []
        for profile in profile_names:
            try:
                results.append(checker(
                    profile, now=checked_dt, stop_paid=stop_paid))
            except Exception as exc:  # noqa: BLE001 - 单账号失败不影响其他
                results.append({"profile": profile, "error": str(exc)})
        alert_records = collect_billing_alert_records(
            results, prev_state, checked_at=checked_at, labels=labels,
            manual=manual)
        state = _build_billing_state(
            results, prev_state, alert_records, checked_at,
            manual=manual, profiles=profile_names)
        save_billing_state(state, path)
    return {
        "results": results,
        "alerts": [record["message"] for record in alert_records],
        "alert_records": alert_records,
        "prev_state": prev_state,
        "state": state,
        "checked_at": checked_at,
        "manual": bool(manual),
        "stop_paid": bool(stop_paid),
        "report": public_billing_report(
            state, profiles=profile_names, labels=labels),
    }
