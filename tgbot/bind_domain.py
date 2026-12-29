#!/usr/bin/env python3
"""绑定域名（Bot 端，v2.01；顶层入口菜单 55「域名」）。

流程：实例详情点“🌐 绑定域名”或顶层菜单 55 选实例 → 选主域名
（Cloudflare Zone）→ 输二级域名（主机名，@ 表示根域名）→ 建 A
记录指向实例公网 IP。菜单 55 先列实例↔域名绑定一览（绑定关系
就是 Cloudflare A 记录 content == 实例公网 IP，没有本地登记表，
见 collect_domain_bindings，与 Web /domains 共用），点实例可绑
新域名（复用 bd:start 流程）或解绑已有域名（二次确认后删 A
记录）。

复用现有逻辑，不另起一套：
  - Cloudflare 凭据与客户端：tgbot.cf_config.get_cf_client
    （文件 > oci_config [cloudflare] 段 > 环境变量），与 /domain 一致；
  - DNS 调用：clouds.cloudflare.CloudflareClient 的
    list_zones / list_dns_records / create_dns_record /
    update_dns_record，与 /domain 与 Web DNS 路由一致。

状态存在 context.user_data["bind_domain_pending"]（不用
pending_input，避免与 handlers_extra.text_input_callback 的
分发冲突——它只认 pending_input，没有时直接忽略，本模块的
文字输入由 bot.py 里单独注册的 MessageHandler 处理）。
"""

import logging
import re
import threading
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from tgbot import i18n as bot_i18n
from tgbot import menu_tracker
from tgbot.i18n import lang_of
from tgbot.keyboards import back_to_oracle_keyboard, cf_config_keyboard
from oci.instance import list_instances
from oci.network import attach_public_ips
from tgbot.services import (get_cli, get_compartment, require_allowed,
                            resolve_instance, run_sync)

logger = logging.getLogger(__name__)

try:
    from tgbot.cf_config import get_cf_client as get_configured_cf_client
except ImportError:  # pragma: no cover - cf_config 未落地时回落
    get_configured_cf_client = None

try:
    from clouds.cloudflare import CloudflareError, get_client
except ImportError:  # pragma: no cover - clouds 模块缺失时降级
    get_client = None

    class CloudflareError(Exception):
        """clouds.cloudflare 未就绪时的替身（有 .kind 字段）。"""

        def __init__(self, message="", kind="api"):
            super().__init__(message)
            self.kind = kind


# A subdomain only allows letters, digits, -, _, ., or a lone @ (the root domain). 二级域名只允许字母数字、-、_、.，或单独一个 @（根域名）。
def _rust_b(module, op, payload, python_fn, extract):
    """batch B 纯判定双跑入口（桥不可用时纯 Python，见 rust_bridge
    _WIRING batch B：守卫/纯度/差分依据逐 op 记录在那里）。"""
    try:
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch(module, op, payload, python_fn, extract)


_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def validate_subdomain(text):
    """校验二级域名输入。

    返回 (ok, normalized)：ok 时 normalized 是小写去尾点后的主机名
    （"@" 表示根域名）；格式不对时返回 (False, None)。
    """
    def _py():
        sub = (text or "").strip().lower().rstrip(".")
        if sub == "@":
            return True, "@"
        if not sub or len(sub) > 253:
            return False, None
        labels = sub.split(".")
        if any(not _LABEL_RE.match(label) for label in labels):
            return False, None
        try:
            sub.encode("idna")
        except (UnicodeError, ValueError):
            return False, None
        return True, sub
    # batch109 validate_subdomain：非 ASCII 输入 IDNA 语义只走 Python。
    if isinstance(text, str) and text.isascii():
        ok, normalized = _rust_b(
            "batch109", "validate_subdomain", {"text": text},
            lambda: list(_py()),
            lambda r: [r["valid"],
                       r["normalized"] if r["valid"] else None])
        return ok, normalized
    return _py()


def build_fqdn(subdomain, zone_name):
    """拼完整域名：@ 用 Zone 名本身，其余拼到 Zone 名前面。"""
    def _py():
        if subdomain == "@":
            return zone_name
        return f"{subdomain}.{zone_name}"
    # batch109 build_fqdn：Rust 会归一化 zone（小写/去尾点），
    # Python 原样拼接；只在两者一致的形态进 Rust。
    if (isinstance(subdomain, str) and subdomain
            and isinstance(zone_name, str) and zone_name.isascii()
            and zone_name == zone_name.lower()
            and not zone_name.endswith(".")):
        return _rust_b("batch109", "build_fqdn",
                       {"sub": subdomain, "zone": zone_name},
                       _py, lambda r: r["fqdn"])
    return _py()


def find_existing_a_record(client, zone_id, fqdn):
    """查同名 A 记录（按完整域名过滤，返回第一条，命中不到返回 None）。"""
    records = client.list_dns_records(zone_id, type="A", name=fqdn) or []
    for record in records:
        if (record.get("name") or "").lower() == fqdn.lower():
            return record
    return None


def bind_a_record(client, zone_id, fqdn, ip, overwrite=False):
    """建 A 记录（fqdn → ip），返回 (action, record)。

    action：created（新建）/ updated（覆盖旧记录）/
    exists_same（已是同一指向，不用动）/ exists_conflict
    （已有不同指向的记录，overwrite=False 时不动，等用户确认）。
    """
    existing = find_existing_a_record(client, zone_id, fqdn)
    if existing is not None:
        if existing.get("content") == ip:
            return "exists_same", existing
        if not overwrite:
            return "exists_conflict", existing
        updated = client.update_dns_record(
            zone_id, existing.get("id"), "A", fqdn, ip,
            proxied=bool(existing.get("proxied")),
            ttl=existing.get("ttl") or 1)
        clear_domain_lookup_cache()
        return "updated", updated
    created = client.create_dns_record(zone_id, "A", fqdn, ip)
    clear_domain_lookup_cache()
    return "created", created


def safe_unbind(client, zone_id, record_id, expected_fqdn=None,
                expected_content=None):
    """解绑前服务端回查：zone 存在、记录在该 zone 内、type 严格
    为 A、name/content 与预期一致（CAS）才删。返回被删记录；
    任一不符抛 ValueError，不删。"""
    zone = client.get_zone(zone_id)
    if not zone or zone.get("id") != zone_id:
        raise ValueError("zone_not_found")
    records = client.list_dns_records(zone_id, type="A") or []
    target = None
    for record in records:
        if record.get("id") == record_id:
            target = record
            break
    if target is None or target.get("type") != "A":
        raise ValueError("record_not_found")
    if expected_fqdn and (target.get("name") or "").lower() != expected_fqdn.lower().rstrip("."):
        raise ValueError("record_name_mismatch")
    if expected_content and (target.get("content") or "").strip() != expected_content.strip():
        raise ValueError("record_content_mismatch")
    client.delete_dns_record(zone_id, record_id)
    clear_domain_lookup_cache()
    return target


def sync_a_records_to_new_ip(old_ip, new_ip, client=None, attempts=3):
    """换 IP 后把指向旧 IP 的 A 记录全部改到新 IP（保留橙云/TTL）。

    绑定域名时不存实例↔域名关系，A 记录本身就是绑定记录：扫所有
    Zone 里 content == old_ip 的 A 记录逐条更新。单条失败重试
    attempts 次仍失败则记入 failed 继续其余记录，绝不静默吞掉；
    调用方据 status 明确报错并提供重试入口（再调本函数即可，
    已更新的记录 content 已是新 IP，不会重复改）。
    返回 {status, old_ip, new_ip, updated:[fqdn], failed:[{name,error}]}
    status: ok（全部更新）/ no_records（没有指向旧 IP 的记录）/
    partial（部分失败）/ failed（全失败或查不到记录）/
    not_configured（未配 Cloudflare 凭据，无法核查）/ unchanged。
    """
    result = {"status": "ok", "old_ip": old_ip, "new_ip": new_ip,
              "updated": [], "failed": []}
    if not old_ip or not new_ip or old_ip == new_ip:
        result["status"] = "unchanged"
        return result
    if client is None:
        try:
            client = _get_cf_client()
        except CloudflareError as exc:
            if getattr(exc, "kind", "") == "config":
                # 未配 Cloudflare 就没有经 M_Bot 绑定的域名可同步，
                # 不误报失败；status 明示未配置供调用方区分。
                result["status"] = "not_configured"
                result["error"] = str(exc)
            else:
                result["status"] = "failed"
                result["failed"].append(
                    {"name": "*", "error": str(exc)})
            return result
    try:
        zones = client.list_zones() or []
    except Exception as exc:  # noqa: BLE001 - 明确回报，不静默
        result["status"] = "failed"
        result["failed"].append({"name": "*", "error": str(exc)})
        return result
    found = 0
    for zone in zones:
        zone_id = zone.get("id")
        if not zone_id:
            continue
        try:
            records = client.list_dns_records(zone_id, type="A") or []
        except Exception as exc:  # noqa: BLE001
            result["failed"].append(
                {"name": zone.get("name") or zone_id, "error": str(exc)})
            continue
        for record in records:
            if (record.get("type") or "A") != "A":
                continue
            if record.get("content") != old_ip:
                continue
            found += 1
            name = record.get("name") or "?"
            last_exc = None
            for _ in range(max(1, attempts)):
                try:
                    client.update_dns_record(
                        zone_id, record.get("id"), "A", name, new_ip,
                        proxied=bool(record.get("proxied")),
                        ttl=record.get("ttl") or 1)
                    last_exc = None
                    break
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
            if last_exc is None:
                result["updated"].append(name)
            else:
                result["failed"].append(
                    {"name": name, "error": str(last_exc)})
    if result["failed"] and result["updated"]:
        result["status"] = "partial"
    elif result["failed"]:
        result["status"] = "failed"
    elif not found:
        result["status"] = "no_records"
    return result


# 绑定一览扫描上限：Zone 太多时只扫前 N 个并带 warning（部分结果），
# 避免一次打开页面就把 Cloudflare API 打爆；记录查询并发上限同理。
MAX_BINDING_ZONES = 50
_BINDING_SCAN_WORKERS = 8


def normalize_instance(inst):
    """实例字典 -> {id, name, public_ip, state}（兼容 Web 面板形状
    {name, publicIp, state} 与 OCI 精简形状 {display-name,
    public-ip, lifecycle-state}）。"""
    inst = inst or {}
    return {
        "id": inst.get("id"),
        "name": inst.get("name") or inst.get("display-name") or inst.get("id"),
        "public_ip": (inst.get("public_ip") or inst.get("publicIp")
                      or inst.get("public-ip")),
        "state": inst.get("state") or inst.get("lifecycle-state") or "",
    }


def collect_domain_bindings(client, instances,
                            max_zones=MAX_BINDING_ZONES,
                            max_workers=_BINDING_SCAN_WORKERS):
    """实例↔域名绑定一览：扫 Cloudflare 各 Zone 的 A 记录，
    content == 实例公网 IP 的即该实例的绑定域名。

    instances 是 normalize_instance 形状的列表。返回
    {bindings: [{instance, domains: [{fqdn, zone_id, zone_name,
    record_id, content, proxied}]}], warnings: [str],
    zones_total, zones_scanned}。单个 Zone 查询失败只记 warning
    继续其余 Zone（部分结果）；Zone 数超上限只扫前 max_zones 个
    并记 warning。list_zones 本身失败时异常上抛，由调用方区分
    未配置 / 查询失败（绝不把查不到说成未绑定）。
    """
    from concurrent.futures import ThreadPoolExecutor

    bindings = [{"instance": inst, "domains": []} for inst in instances]
    by_ip = {}
    for entry in bindings:
        ip = (entry["instance"].get("public_ip") or "").strip()
        if ip:
            by_ip.setdefault(ip, []).append(entry)
    zones = client.list_zones() or []
    zones_total = len(zones)
    warnings = []
    if zones_total > max_zones:
        warnings.append(
            f"Cloudflare Zone 共 {zones_total} 个，超过扫描上限 "
            f"{max_zones} 个，只扫描了前 {max_zones} 个，"
            "绑定列表可能不完整")
        zones = zones[:max_zones]
    if not by_ip:
        # 没有带公网 IP 的实例就没有可匹配的绑定，不必逐 Zone 查记录
        # （list_zones 已调过，未配置/认证失败仍会在上面抛出来）。
        return {"bindings": bindings, "warnings": warnings,
                "zones_total": zones_total, "zones_scanned": 0}

    def _fetch(zone):
        zone_id = zone.get("id")
        if not zone_id:
            return zone, [], None
        try:
            records = client.list_dns_records(zone_id, type="A") or []
        except Exception as exc:  # noqa: BLE001 - 部分失败带 warning
            return zone, [], exc
        return zone, records, None

    if zones:
        workers = max(1, min(max_workers, len(zones)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_fetch, zones))
    else:
        results = []
    scanned = 0
    for zone, records, exc in results:
        if exc is not None:
            logger.warning("绑定一览查 Zone %s 记录失败：%s",
                           zone.get("name") or zone.get("id"), exc)
            warnings.append(
                f"Zone {zone.get('name') or zone.get('id')} 查询失败，"
                "该 Zone 下的绑定可能未显示")
            continue
        scanned += 1
        for record in records:
            if (record.get("type") or "A") != "A":
                continue
            content = (record.get("content") or "").strip()
            for entry in by_ip.get(content, []):
                entry["domains"].append({
                    "fqdn": record.get("name"),
                    "zone_id": zone.get("id"),
                    "zone_name": zone.get("name"),
                    "record_id": record.get("id"),
                    "content": content,
                    "proxied": bool(record.get("proxied")),
                })
    for entry in bindings:
        entry["domains"].sort(key=lambda d: (d.get("fqdn") or ""))
    return {"bindings": bindings, "warnings": warnings,
            "zones_total": zones_total, "zones_scanned": scanned}


# 单实例域名查询缓存（机器人详情卡片用）：ip -> (expires, status, [fqdn])。
# 扫全部 Zone 较慢，60 秒内重复看详情直接命中，不堵详情页。
_DOMAIN_LOOKUP_CACHE = {}
_DOMAIN_LOOKUP_GENERATION = 0
_DOMAIN_LOOKUP_LOCK = threading.Lock()
_DOMAIN_LOOKUP_TTL = 60


def domains_for_public_ip(public_ip, client=None, profile=None):
    """查单个公网 IP 绑定的域名（实例卡片/详情域名行用）。

    返回 (status, [fqdn, ...])：status 为 ok（查到了，列表可能为空
    = 未绑定）/ partial（部分 Zone 失败，列表可能不完整）/
    unknown（CF 未配置或查询失败，绝不假装未绑定）/ no_ip。
    复用 collect_domain_bindings 同一份匹配逻辑，不另造数据源。
    """
    ip = (public_ip or "").strip()
    if not ip:
        return "no_ip", []
    now = time.monotonic()
    cache_key = (profile or "", ip)
    with _DOMAIN_LOOKUP_LOCK:
        generation = _DOMAIN_LOOKUP_GENERATION
        hit = _DOMAIN_LOOKUP_CACHE.get(cache_key)
        if hit and now < hit[0]:
            return hit[1], list(hit[2])
    try:
        client = client or _get_cf_client()
        result = collect_domain_bindings(
            client, [{"id": None, "name": None, "public_ip": ip,
                      "state": ""}])
    except Exception as exc:  # noqa: BLE001 - 查不到显示未知，不假未绑定
        logger.warning("查实例绑定域名失败：%s", exc)
        status, fqdns = "unknown", []
    else:
        domains = (result.get("bindings") or [{}])[0].get("domains") or []
        fqdns = [d.get("fqdn") for d in domains if d.get("fqdn")]
        status = "partial" if result.get("warnings") else "ok"
    with _DOMAIN_LOOKUP_LOCK:
        # 写操作已清缓存（代号变了）时旧查询结果不回填。
        if generation == _DOMAIN_LOOKUP_GENERATION:
            _DOMAIN_LOOKUP_CACHE[cache_key] = (
                now + _DOMAIN_LOOKUP_TTL, status, list(fqdns))
    return status, fqdns


def clear_domain_lookup_cache():
    """清单实例域名查询缓存（绑/解绑后调用，免得卡片显示旧状态）。"""
    global _DOMAIN_LOOKUP_GENERATION
    with _DOMAIN_LOOKUP_LOCK:
        _DOMAIN_LOOKUP_GENERATION += 1
        _DOMAIN_LOOKUP_CACHE.clear()


def _get_cf_client():
    """取 Cloudflare 客户端（与 handlers_extra._get_cf_client 同源）。"""
    if get_configured_cf_client is not None:
        return get_configured_cf_client()
    if get_client is None:
        raise CloudflareError("Cloudflare 客户端未就绪", kind="config")
    return get_client()


def _cf_error_text(exc, lang="zh"):
    """CloudflareError 转提示文案（不泄露 API 原始错误细节）。"""
    kind = getattr(exc, "kind", "api")
    if kind in ("config", "auth"):
        return bot_i18n.t(lang, "bind_domain.cf_auth")
    if kind == "not_found":
        return bot_i18n.t(lang, "bind_domain.cf_not_found")
    if kind == "rate_limit":
        return bot_i18n.t(lang, "bind_domain.cf_rate_limit")
    return bot_i18n.t(lang, "bind_domain.cf_failed")


async def _reply(update, context, text, reply_markup=None):
    return await menu_tracker.reply(
        update, context, text, reply_markup=reply_markup)


def bind_domain_zones_keyboard(zones, idx, lang="zh"):
    """绑定域名：Zone 选择键盘（每 Zone 一个按钮 + 取消）。"""
    rows = []
    for zidx, zone in enumerate(zones):
        name = zone.get("name") or zone.get("id", "?")
        status = zone.get("status") or ""
        label = f"🌐 {name}" + (f"（{status}）" if status != "active" else "")
        rows.append([InlineKeyboardButton(
            label, callback_data=f"bd:zone:{idx}:{zidx}")])
    rows.append([InlineKeyboardButton(
        bot_i18n.t(lang, "common.cancel_button"),
        callback_data="bd:cancel")])
    return InlineKeyboardMarkup(rows)


def bind_domain_cancel_keyboard(lang="zh"):
    """绑定域名：等用户输二级域名时的取消键盘。"""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(bot_i18n.t(lang, "common.cancel_button"),
                              callback_data="bd:cancel")],
    ])


def bind_domain_overwrite_keyboard(lang="zh"):
    """绑定域名：同名 A 记录已存在时的确认覆盖键盘。"""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(bot_i18n.t(lang, "bind_domain.overwrite"),
                              callback_data="bd:overwrite")],
        [InlineKeyboardButton(bot_i18n.t(lang, "common.cancel_button"),
                              callback_data="bd:cancel")],
    ])


def _clear_pending(context):
    context.user_data.pop("bind_domain_pending", None)
    context.user_data.pop("bind_domain_zones", None)


async def _start(update, context, idx, lang):
    """bd:start：入口。无公网 IP 或未配凭据时只提示，不进 Zone 选择。"""
    # 绑定域名开始即接管文字输入：清掉之前流程残留的 pending_input，
    # 否则 group=0 的 text_input_callback 会先消费用户输的二级域名。
    context.user_data.pop("pending_input", None)
    inst = resolve_instance(context, idx)
    if inst is None:
        await _reply(update, context,
                     bot_i18n.t(lang, "common.instance_gone"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    name = inst.get("display-name") or inst.get("id", "?")[-4:]
    ip = inst.get("public-ip")
    if not ip:
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.no_ip", name=name),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    try:
        client = _get_cf_client()
        zones = await run_sync(client.list_zones)
    except CloudflareError as exc:
        if getattr(exc, "kind", "api") == "config":
            await _reply(update, context,
                         bot_i18n.t(lang, "bind_domain.no_credentials"),
                         reply_markup=cf_config_keyboard())
        else:
            await _reply(update, context, _cf_error_text(exc, lang),
                         reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    except Exception as exc:  # noqa: BLE001 - 其他异常统一转提示
        logger.warning("绑定域名列 Zone 失败：%s", exc)
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.cf_failed"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    if not zones:
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.no_zones"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    context.user_data["bind_domain_zones"] = list(zones)
    context.user_data["bind_domain_pending"] = {
        "idx": str(idx), "ip": ip, "name": name}
    await _reply(update, context,
                 bot_i18n.t(lang, "bind_domain.pick_zone",
                            name=name, ip=ip),
                 reply_markup=bind_domain_zones_keyboard(zones, idx,
                                                         lang=lang))


async def _pick_zone(update, context, idx, zidx, lang):
    """bd:zone：选好主域名，等用户输二级域名。"""
    pending = context.user_data.get("bind_domain_pending") or {}
    zones = context.user_data.get("bind_domain_zones") or []
    if pending.get("idx") != str(idx) or not (0 <= zidx < len(zones)):
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.expired"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    zone = zones[zidx]
    pending["zone_id"] = zone.get("id")
    pending["zone_name"] = zone.get("name")
    context.user_data["bind_domain_pending"] = pending
    await _reply(update, context,
                 bot_i18n.t(lang, "bind_domain.input_subdomain",
                            zone=zone.get("name")),
                 reply_markup=bind_domain_cancel_keyboard(lang=lang))


async def _overwrite(update, context, lang):
    """bd:overwrite：确认覆盖已存在的同名 A 记录。"""
    pending = context.user_data.get("bind_domain_pending") or {}
    if not pending.get("existing_id") or not pending.get("fqdn"):
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.expired"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    try:
        client = _get_cf_client()
        await run_sync(client.update_dns_record,
                       pending["zone_id"], pending["existing_id"],
                       "A", pending["fqdn"], pending["ip"],
                       proxied=bool(pending.get("existing_proxied")),
                       ttl=pending.get("existing_ttl") or 1)
        clear_domain_lookup_cache()
    except CloudflareError as exc:
        await _reply(update, context, _cf_error_text(exc, lang),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    fqdn, ip = pending["fqdn"], pending["ip"]
    old_ip = pending.get("existing_ip") or "?"
    _clear_pending(context)
    await _reply(update, context,
                 bot_i18n.t(lang, "bind_domain.done_updated",
                            fqdn=fqdn, ip=ip, old_ip=old_ip),
                 reply_markup=back_to_oracle_keyboard(lang=lang))


def dns_retry_keyboard(lang="zh"):
    """换 IP 后域名同步失败时的重试键盘。"""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            bot_i18n.t(lang, "changeip.dns_retry_button"),
            callback_data="bd:resync")],
    ])


async def _resync(update, context, lang):
    """bd:resync：重试把指向旧 IP 的 A 记录同步到新 IP。"""
    pending = context.user_data.get("dns_sync_pending") or {}
    old_ip, new_ip = pending.get("old_ip"), pending.get("new_ip")
    if not old_ip or not new_ip:
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.expired"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    result = await run_sync(sync_a_records_to_new_ip, old_ip, new_ip)
    if result.get("failed"):
        names = "、".join(f.get("name") or "?"
                          for f in result["failed"])
        error = result["failed"][0].get("error") or ""
        await _reply(update, context,
                     bot_i18n.t(lang,
                                "changeip.dns_retry_still_failed",
                                names=names, error=error),
                     reply_markup=dns_retry_keyboard(lang))
        return
    context.user_data.pop("dns_sync_pending", None)
    names = "、".join(result.get("updated") or []) or "-"
    await _reply(update, context,
                 bot_i18n.t(lang, "changeip.dns_retry_done",
                            names=names),
                 reply_markup=back_to_oracle_keyboard(lang=lang))


@require_allowed
async def bind_domain_callback(update: Update,
                               context: ContextTypes.DEFAULT_TYPE):
    """处理 bd:* 回调：开始 / 选 Zone / 确认覆盖 / 取消。"""
    query = update.callback_query
    await query.answer()
    parts = (query.data or "").split(":")
    action = parts[1] if len(parts) >= 2 else ""
    lang = lang_of(update, context)
    if action == "start":
        await _start(update, context, parts[2] if len(parts) >= 3 else "",
                     lang)
    elif action == "zone":
        try:
            zidx = int(parts[3]) if len(parts) >= 4 else -1
        except ValueError:
            zidx = -1
        await _pick_zone(update, context,
                         parts[2] if len(parts) >= 3 else "", zidx, lang)
    elif action == "resync":
        await _resync(update, context, lang)
    elif action == "overwrite":
        await _overwrite(update, context, lang)
    elif action == "cancel":
        _clear_pending(context)
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.cancelled"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
    else:
        await _reply(update, context,
                     bot_i18n.t(lang, "common.param_error"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))


@require_allowed
async def bind_domain_text_input(update, context):
    """处理绑定域名流程里的二级域名文字输入。

    只在 user_data 有 bind_domain_pending 且已选 Zone 时处理，
    其余情况返回 False（交给其他文字输入 handler）。
    格式不对时保留流程、让用户重输；其余分支走完即清流程状态。
    """
    pending = context.user_data.get("bind_domain_pending")
    if not pending or not pending.get("zone_id"):
        return False
    lang = lang_of(update, context)
    text = (update.effective_message.text or "").strip()
    ok, sub = validate_subdomain(text)
    if not ok:
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.invalid_subdomain"),
                     reply_markup=bind_domain_cancel_keyboard(lang=lang))
        return True
    fqdn = build_fqdn(sub, pending["zone_name"])
    ip = pending["ip"]
    try:
        client = _get_cf_client()
        action, record = await run_sync(
            bind_a_record, client, pending["zone_id"], fqdn, ip)
    except CloudflareError as exc:
        await _reply(update, context, _cf_error_text(exc, lang),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return True
    except Exception as exc:  # noqa: BLE001 - 其他异常统一转提示
        logger.warning("绑定域名建记录失败：%s", exc)
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.cf_failed"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return True
    if action == "exists_same":
        _clear_pending(context)
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.exists_same",
                                fqdn=fqdn, ip=ip),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return True
    if action == "created":
        _clear_pending(context)
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.done_created",
                                fqdn=fqdn, ip=ip),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return True
    pending["fqdn"] = fqdn
    pending["existing_id"] = record.get("id")
    pending["existing_ip"] = record.get("content")
    pending["existing_proxied"] = record.get("proxied")
    pending["existing_ttl"] = record.get("ttl")
    context.user_data["bind_domain_pending"] = pending
    await _reply(update, context,
                 bot_i18n.t(lang, "bind_domain.exists_conflict",
                            fqdn=fqdn, old_ip=record.get("content"),
                            ip=ip),
                 reply_markup=bind_domain_overwrite_keyboard(lang=lang))
    return True


# ================= 顶层菜单 55「域名」 =================
# 一览 + 选实例绑/解绑。绑定复用 bd:start 现有流程（instances 下标
# 与 resolve_instance 一致，handle_domains 先把实例列表存进
# user_data["instances"]）；解绑走 dom:unbind 二次确认后删 A 记录。
# 回调：dom:list（回一览）/ dom:inst:<idx>（实例域名详情）/
# dom:unbind:<idx>:<didx>（解绑确认页）/ dom:unbind_yes（确认解绑，
# 目标以 user_data["domains_unbind_pending"] 登记为准防下标串台）。

def _fetch_domain_instances(context):
    """当前账号实例列表（补公网 IP），供菜单 55 一览用。"""
    cli = get_cli(context)
    instances = list_instances(cli, get_compartment(context)) or []
    attach_public_ips(cli, instances)
    return [inst for inst in instances
            if (inst.get("lifecycle-state") or "").upper()
            not in ("TERMINATED", "TERMINATING")]


def _domains_overview_text(result, cf_status, lang):
    """绑定一览文本：每台实例一行，域名逗号分隔；CF 查不到时
    明说未知，绝不假装未绑定。"""
    lines = [bot_i18n.t(lang, "domains.title")]
    if cf_status == "not_configured":
        lines.append(bot_i18n.t(lang, "domains.cf_not_configured"))
    elif cf_status == "error":
        lines.append(bot_i18n.t(lang, "domains.cf_error"))
    for warning in result.get("warnings") or []:
        lines.append(f"⚠️ {warning}")
    bindings = result.get("bindings") or []
    if not bindings:
        lines.append(bot_i18n.t(lang, "domains.no_instances"))
    for entry in bindings:
        inst = entry["instance"]
        head = f"• {inst.get('name')}"
        if inst.get("public_ip"):
            head += f"（{inst['public_ip']}）"
        if inst.get("state"):
            head += f" [{inst['state']}]"
        domains = [d.get("fqdn") for d in entry.get("domains") or []]
        if domains:
            tail = "、".join(domains)
        elif not inst.get("public_ip"):
            tail = bot_i18n.t(lang, "domains.no_ip")
        elif cf_status != "ok":
            tail = bot_i18n.t(lang, "domains.unknown")
        else:
            tail = bot_i18n.t(lang, "domains.unbound")
        lines.append(f"{head} → {tail}")
    lines.append(bot_i18n.t(lang, "domains.hint"))
    return "\n".join(lines)[:4000]


@require_allowed
async def handle_domains(update, context):
    """菜单 55：实例↔域名绑定一览，点实例进绑/解绑。"""
    lang = lang_of(update, context)
    try:
        instances = await run_sync(_fetch_domain_instances, context)
    except Exception as exc:  # noqa: BLE001 - 统一转提示，不透原文
        logger.warning("域名一览列实例失败：%s", exc)
        await _reply(update, context,
                     bot_i18n.t(lang, "domains.load_failed"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    context.user_data["instances"] = instances
    normalized = [normalize_instance(inst) for inst in instances]
    cf_status = "ok"
    try:
        client = _get_cf_client()
        result = await run_sync(collect_domain_bindings, client,
                                normalized)
        if result.get("warnings"):
            cf_status = "partial"
    except CloudflareError as exc:
        cf_status = ("not_configured"
                     if getattr(exc, "kind", "") == "config" else "error")
        result = {"bindings": [{"instance": inst, "domains": []}
                               for inst in normalized],
                  "warnings": [], "zones_total": 0, "zones_scanned": 0}
    except Exception as exc:  # noqa: BLE001
        logger.warning("域名一览查 Cloudflare 失败：%s", exc)
        cf_status = "error"
        result = {"bindings": [{"instance": inst, "domains": []}
                               for inst in normalized],
                  "warnings": [], "zones_total": 0, "zones_scanned": 0}
    context.user_data["domains_result"] = result
    context.user_data["domains_cf_status"] = cf_status
    rows = [[InlineKeyboardButton(
        f"🌐 {entry['instance'].get('name')}",
        callback_data=f"dom:inst:{idx}")]
        for idx, entry in enumerate(result["bindings"])]
    rows.append([InlineKeyboardButton(
        bot_i18n.t(lang, "common.back_oracle"), callback_data="o:menu")])
    await _reply(update, context,
                 _domains_overview_text(result, cf_status, lang),
                 reply_markup=InlineKeyboardMarkup(rows))


async def _domains_instance_detail(update, context, idx, lang):
    """dom:inst：某实例的域名详情（绑新 / 解绑入口）。"""
    result = context.user_data.get("domains_result") or {}
    bindings = result.get("bindings") or []
    if not (0 <= idx < len(bindings)):
        await _reply(update, context,
                     bot_i18n.t(lang, "domains.expired"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    entry = bindings[idx]
    inst = entry["instance"]
    cf_status = context.user_data.get("domains_cf_status") or "ok"
    lines = [bot_i18n.t(lang, "domains.detail_title",
                        name=inst.get("name"),
                        ip=inst.get("public_ip") or "-")]
    domains = entry.get("domains") or []
    if domains:
        lines.extend(f"• {d.get('fqdn')}" for d in domains)
    elif cf_status not in ("ok", "partial"):
        lines.append(bot_i18n.t(lang, "domains.unknown"))
    else:
        lines.append(bot_i18n.t(lang, "domains.unbound"))
    lines.append(bot_i18n.t(lang, "domains.detail_hint"))
    rows = [[InlineKeyboardButton(
        bot_i18n.t(lang, "instances.action_bind_domain"),
        callback_data=f"bd:start:{idx}")]]
    for didx, domain in enumerate(domains):
        rows.append([InlineKeyboardButton(
            bot_i18n.t(lang, "domains.unbind_btn",
                       fqdn=domain.get("fqdn")),
            callback_data=f"dom:unbind:{idx}:{didx}")])
    rows.append([InlineKeyboardButton(
        bot_i18n.t(lang, "domains.back_list"), callback_data="dom:list")])
    await _reply(update, context, "\n".join(lines)[:4000],
                 reply_markup=InlineKeyboardMarkup(rows))


async def _domains_unbind_confirm(update, context, idx, didx, lang):
    """dom:unbind：解绑二次确认页（只登记 pending，不删记录）。"""
    result = context.user_data.get("domains_result") or {}
    bindings = result.get("bindings") or []
    domain = None
    if 0 <= idx < len(bindings):
        domains = bindings[idx].get("domains") or []
        if 0 <= didx < len(domains):
            domain = domains[didx]
    if not domain or not domain.get("zone_id") \
            or not domain.get("record_id"):
        await _reply(update, context,
                     bot_i18n.t(lang, "domains.expired"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    context.user_data["domains_unbind_pending"] = {
        "zone_id": domain["zone_id"], "record_id": domain["record_id"],
        "fqdn": domain.get("fqdn"), "content": domain.get("content")}
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            bot_i18n.t(lang, "domains.unbind_confirm_btn"),
            callback_data="dom:unbind_yes")],
        [InlineKeyboardButton(
            bot_i18n.t(lang, "common.cancel_button"),
            callback_data=f"dom:inst:{idx}")],
    ])
    await _reply(update, context,
                 bot_i18n.t(lang, "domains.unbind_confirm",
                            fqdn=domain.get("fqdn")),
                 reply_markup=keyboard)


async def _domains_unbind_yes(update, context, lang):
    """dom:unbind_yes：确认后删对应 A 记录（目标以 pending 为准）。"""
    pending = context.user_data.pop("domains_unbind_pending", None) or {}
    if not pending.get("zone_id") or not pending.get("record_id"):
        await _reply(update, context,
                     bot_i18n.t(lang, "domains.expired"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    try:
        client = _get_cf_client()
        await run_sync(safe_unbind, client, pending["zone_id"],
                       pending["record_id"], pending.get("fqdn"),
                       pending.get("content"))
    except CloudflareError as exc:
        await _reply(update, context, _cf_error_text(exc, lang),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    except Exception as exc:  # noqa: BLE001
        logger.warning("解绑域名删记录失败：%s", exc)
        await _reply(update, context,
                     bot_i18n.t(lang, "bind_domain.cf_failed"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
        return
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            bot_i18n.t(lang, "domains.back_list"),
            callback_data="dom:list")],
        [InlineKeyboardButton(
            bot_i18n.t(lang, "common.back_oracle"),
            callback_data="o:menu")],
    ])
    await _reply(update, context,
                 bot_i18n.t(lang, "domains.unbind_done",
                            fqdn=pending.get("fqdn")),
                 reply_markup=keyboard)


@require_allowed
async def domains_callback(update: Update,
                           context: ContextTypes.DEFAULT_TYPE):
    """处理 dom:* 回调：一览 / 实例详情 / 解绑确认 / 确认解绑。"""
    query = update.callback_query
    await query.answer()
    parts = (query.data or "").split(":")
    action = parts[1] if len(parts) >= 2 else ""
    lang = lang_of(update, context)

    def _int(pos):
        try:
            return int(parts[pos])
        except (IndexError, ValueError):
            return -1

    if action == "list":
        await handle_domains(update, context)
    elif action == "inst":
        await _domains_instance_detail(update, context, _int(2), lang)
    elif action == "unbind":
        await _domains_unbind_confirm(update, context, _int(2), _int(3),
                                      lang)
    elif action == "unbind_yes":
        await _domains_unbind_yes(update, context, lang)
    else:
        await _reply(update, context,
                     bot_i18n.t(lang, "common.param_error"),
                     reply_markup=back_to_oracle_keyboard(lang=lang))
