"""账单预警：每天检查各账号本月费用与付费实例。

搬自 ~/workspace/oracle-billing/check_billing.py（逻辑一致，
调用方式改走 OCI CLI，与机器人其余部分一致）：
- 每账号本月至今（MTD）费用 vs SGD 1.00 预算（用量 API）。
- 检测本月费用较上次检查的变化（state 文件记上次费用）。
- 列各订阅区域的实例；RUNNING 且形状不是免费规格（A1.Flex /
  E2.1.Micro）的付费实例自动 STOP（只停机不删除）。
- 检测免费额度超限（A1 > 4 OCPU / 24GB，E2 > 2 台）。

本模块是同步逻辑（OCI CLI 调用），定时任务在
tgbot/handlers_extra.billing_check_job 里，经 run_sync 调用。
NEVER_STOP_OCIDS 是工作服务器的保护名单（按实例 OCID）：
即使分类误判也不停。NEVER_STOP_NAMES 是旧的显示名名单，只作
兼容提示：名字命中时记 warning 提醒改配 OCID，仍按旧逻辑
跳过不停（显示名可改名、不可靠，不能当唯一保护依据）。
"""

import json
import logging
import os
from datetime import datetime, timedelta, timezone

from tgbot import config as bot_config
from tgbot._secure_io import atomic_write_json, ensure_dir_mode
from oci.instance import list_instances, stop_instance

logger = logging.getLogger(__name__)

BILLING_STATE_FILE = os.path.join(bot_config.DATA_DIR,
                                  "billing_state.json")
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
        total += float(item.get("computed-amount") or 0)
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
            float(item.get("computed-amount") or 0)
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


def _six_months_start(now):
    """近 6 个月窗口的起点：5 个月前那个月的 1 日（UTC 午夜）。"""
    year, mon = now.year, now.month - 5
    while mon <= 0:
        mon += 12
        year -= 1
    return datetime(year, mon, 1, tzinfo=timezone.utc)


def _to_float(value):
    """安全转 float：非数字记 0。"""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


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


def check_account_billing(profile, now=None):
    """检查一个账号的账单与实例，返回结果字典。

    付费 RUNNING 实例会被自动 STOP（结果里 stopped 列出已停的，
    stop_errors 列出停失败的）；工作服务器在 NEVER_STOP_NAMES 里
    的绝不停。免费额度超限记在 free_over 里。
    """
    cfg = bot_config.get_profile_config(profile)
    tenancy_id = cfg["compartment_id"]
    cli = bot_config.get_oci_client(profile=profile)
    mtd_cost, currency = fetch_mtd_cost(cli, tenancy_id, now)
    regions = list_subscribed_regions(cli, tenancy_id)

    instances = []
    stopped = []
    paid_found = []
    stop_errors = []
    a1_ocpus = 0.0
    a1_mem = 0.0
    e2_count = 0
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
            ocpus = shape_config.get("ocpus")
            mem = shape_config.get("memory-in-gbs")
            rec = {
                "name": inst.get("display-name"),
                "id": inst.get("id"),
                "shape": inst.get("shape"),
                "state": inst.get("lifecycle-state"),
                "region": region,
                "ocpus": ocpus,
                "memory": mem,
            }
            instances.append(rec)
            if inst.get("lifecycle-state") != "RUNNING":
                continue
            if inst.get("shape") == "VM.Standard.A1.Flex":
                a1_ocpus += ocpus or 0
                a1_mem += mem or 0
            elif inst.get("shape") == "VM.Standard.E2.1.Micro":
                e2_count += 1
            elif inst.get("shape") not in FREE_SHAPES:
                paid_found.append(rec)
                if is_protected_instance(inst):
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
            f"(上限 4 OCPU / 24 GB)")
    if e2_count > E2_COUNT_LIMIT:
        free_over.append(f"E2.1.Micro {e2_count} 台 (免费上限 2 台)")

    return {
        "profile": profile,
        "mtd_cost": round(mtd_cost, 4),
        "currency": currency,
        "budget": BUDGET_SGD,
        "over_budget": mtd_cost > BUDGET_SGD,
        "regions": regions,
        "instances": instances,
        "paid_running": paid_found,
        "stopped": stopped,
        "stop_errors": stop_errors,
        "a1_ocpus": a1_ocpus,
        "a1_mem": a1_mem,
        "e2_count": e2_count,
        "free_over": free_over,
    }


def load_billing_state(path=None):
    """读上次检查的费用状态：{profile: {"mtd_cost", "checked_at"}}。"""
    path = path or BILLING_STATE_FILE
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_billing_state(state, path=None):
    """写费用状态（只记各账号本月费用与检查时间；原子写盘，0600）。"""
    path = path or BILLING_STATE_FILE
    parent = os.path.dirname(path)
    if parent:
        ensure_dir_mode(parent)
    atomic_write_json(path, state, mode=0o600)
    return state


def collect_billing_alerts(results, prev_state):
    """从检查结果与上次状态收集需要通知的告警（空列表表示无变化）。

    告警条件（与 check_billing.py 一致）：
    - 自动停了付费实例 / 停付费实例失败；
    - 付费实例在跑但未停（在保护名单里）；
    - 本月费用较上次检查增加超过 0.01（新增收费）；
    - 免费额度超限；
    - 某账号检查失败。
    注意：不单独对“超预算”告警——本月费用已超预算但无新增时
    （如某账号本月已知的历史账单）不重复打扰；
    有新增收费时 delta 告警会带上当前费用与预算。
    """
    alerts = []
    for res in results:
        profile = res.get("profile", "?")
        label = bot_config.profile_display_name(profile)
        if res.get("error"):
            alerts.append(f"[{label}] 账单检查失败：{res['error']}")
            continue
        prev = (prev_state or {}).get(profile, {})
        prev_cost = prev.get("mtd_cost")
        cost = res.get("mtd_cost", 0)
        currency = res.get("currency", "SGD")
        stopped_names = {s.get("name") for s in res.get("stopped") or []}
        for stopped in res.get("stopped") or []:
            alerts.append(
                f"[{label}] 已自动停掉付费实例 {stopped.get('name')} "
                f"({stopped.get('shape')}, {stopped.get('region')})")
        for err in res.get("stop_errors") or []:
            alerts.append(
                f"[{label}] 停付费实例 {err.get('instance')} 失败："
                f"{err.get('error')}")
        for paid in res.get("paid_running") or []:
            if paid.get("name") not in stopped_names:
                alerts.append(
                    f"[{label}] 发现付费实例在跑但未停（在保护名单）："
                    f"{paid.get('name')} ({paid.get('shape')}, "
                    f"{paid.get('region')})")
        if prev_cost is not None and cost - prev_cost > 0.01:
            delta = round(cost - prev_cost, 4)
            alerts.append(
                f"[{label}] 本月费用新增 {delta} {currency}，"
                f"当前 {cost:.2f} {currency}"
                f"（预算 {res.get('budget', BUDGET_SGD):.2f} {currency}）")
        for over in res.get("free_over") or []:
            alerts.append(f"[{label}] {over}，超出部分会收费")
    return alerts


def fmt_billing_alerts(alerts):
    """告警通知全文。"""
    lines = ["⚠️ Oracle 账单预警：", ""]
    lines.extend(f"• {alert}" for alert in alerts)
    return "\n".join(lines)
