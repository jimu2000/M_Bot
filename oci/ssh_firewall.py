#!/usr/bin/env python3
"""OCI 安全列表 / NSG 的 SSH 端口同步（公开版端口切换配套，v2.39.0）。

DD 完成后实例 SSH 端口变了，子网级防火墙（安全列表与 NSG）要跟着放行
新端口、清理旧端口规则，否则 DD 完 SSH 连不上。

流程（sync_ssh_port_firewall）：
  1. 由 instance_id 找主 VNIC 拿 subnet_id（或直接传 subnet_id），
     读子网的安全列表与 NSG；
  2. 每层先判全放通：已有放行全部端口的规则就跳过，不加规则也不清理
     旧规则（全放通下旧规则无害，动它没意义）；
  3. 非全放通时新端口未放行就追加一条只开新端口的入方向规则
     （安全列表整列表 update 并 --force；NSG 用 nsg rules add）；
  4. 旧端口规则只删“本模块加规则的形状”（来源 0.0.0.0/0 + TCP +
     目的端口范围恰好等于旧端口的单端口规则），范围规则与其他来源的
     规则一律不动（安全列表从列表里滤掉后 update；NSG 按规则 id
     用 nsg rules remove --security-rule-ids 删）；
  5. api_user 权限不足（策略缺 manage security-lists /
     manage network-security-groups，v2.37.0 起创建 api_user 时才有
     这两条；三个租户现有的 Api_User_Policy 仍是旧 3 条语句，补齐前
     都会报权限错）时返回明确警告与待加规则，绝不抛异常阻断 DD 流程。

端口全是参数，模块里不写死任何端口号；单元测试用假 cli 对象，
不碰真实网络与真实 API。
"""

import json
import logging

from oci.client import AuthError, OCIError

logger = logging.getLogger(__name__)

# 全放通 / 放行判定只认任意来源（与 oci/sftp_rescue.py 同款）。
_ALL_SOURCES = ("0.0.0.0/0", "0.0.0.0")


def _port_range_covers(rule, port):
    """规则的 tcp-options 目的端口范围是否覆盖 port；无端口限制视为全覆盖。"""
    tcp_opts = rule.get("tcp-options") or {}
    port_range = tcp_opts.get("destination-port-range")
    if not port_range:
        return True
    try:
        return int(port_range.get("min", 0)) <= port <= int(
            port_range.get("max", 65535))
    except (TypeError, ValueError):
        return False


def _rule_allows_port(rule, port):
    """一条入方向规则是否放行 port（TCP 协议 + 来源 0.0.0.0/0 + 端口覆盖；
    protocol 为 "all" 时视为放行全部端口）。"""
    if str(rule.get("protocol")) not in ("6", "all"):
        return False
    if (rule.get("source") or "") not in _ALL_SOURCES:
        return False
    if str(rule.get("protocol")) == "all":
        return True
    return _port_range_covers(rule, port)


def _rule_allows_all_ports(rule):
    """一条入方向规则是否放行全部端口（来源须为 0.0.0.0/0）：
    protocol 为 "all"，或 TCP 规则无 tcp-options（OCI 里等于全部 TCP 端口），
    或 TCP 目的端口范围覆盖 1–65535（min 为 0 也算）。"""
    if (rule.get("source") or "") not in _ALL_SOURCES:
        return False
    protocol = str(rule.get("protocol") or "")
    if protocol == "all":
        return True
    if protocol != "6":
        return False
    tcp_opts = rule.get("tcp-options") or {}
    port_range = tcp_opts.get("destination-port-range")
    if not port_range:
        return True
    try:
        lo = int(port_range.get("min", 0))
        hi = int(port_range.get("max", 65535))
    except (TypeError, ValueError):
        return False
    return lo <= 1 and hi >= 65535


def _is_single_port_rule(rule, port):
    """规则是否恰好是本模块加规则的形状：来源 0.0.0.0/0 + TCP +
    目的端口范围恰好等于 port 单端口。范围规则、其他来源的规则返回 False，
    清理旧端口时只删这种规则。"""
    if port is None:
        return False
    if str(rule.get("protocol")) != "6":
        return False
    if (rule.get("source") or "") not in _ALL_SOURCES:
        return False
    tcp_opts = rule.get("tcp-options") or {}
    port_range = tcp_opts.get("destination-port-range") or {}
    try:
        return (int(port_range.get("min")) == int(port)
                and int(port_range.get("max")) == int(port))
    except (TypeError, ValueError):
        return False


def _ssh_ingress_rule(port):
    """待加的入方向规则：只开 port 一个 TCP 端口（安全列表 / NSG 通用形状）。"""
    port = int(port)
    return {
        "protocol": "6",
        "source": "0.0.0.0/0",
        "source-type": "CIDR_BLOCK",
        "tcp-options": {"destination-port-range": {"min": port,
                                                   "max": port}},
        "description": f"M_Bot SSH: allow {port}/tcp",
    }


def _unwrap(result):
    """OCI CLI get/list 返回的 {"data": ...} 取 data 字段（与 oci/network.py 同款）。"""
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


def _is_permission_error(exc):
    """是否是权限不足（低权 api_user 无权改网络规则）。"""
    if isinstance(exc, AuthError):
        return True
    text = getattr(exc, "raw_output", "") or str(exc)
    return ("NotAuthorized" in text or "NotAuthenticated" in text
            or "403" in text)


def _result(status, *, checked, allowed, security_lists, nsgs, fixed,
            removed_old, skipped_all_open, missing_rule, warning):
    """统一返回结构（与 oci/sftp_rescue.py 的 check_firewall_oci 同款字段，
    外加 removed_old / skipped_all_open）。"""
    return {
        "checked": checked,
        "status": status,
        "allowed": allowed,
        "security_lists": security_lists,
        "nsgs": nsgs,
        "fixed": fixed,
        "removed_old": removed_old,
        "skipped_all_open": skipped_all_open,
        "missing_rule": missing_rule,
        "warning": warning,
    }


def _recompute_allowed(sl_results, nsg_results):
    """流量要同时过安全列表与 NSG（挂了 NSG 才算 NSG 这层）；
    同一层有多个列表 / NSG 时任一放行即算该层放行（OCI 规则取并集）。"""
    sl_allowed = None
    for sl in sl_results:
        sl_allowed = True if sl_allowed or sl["allowed"] else False
    nsg_allowed = None
    for nsg in nsg_results:
        nsg_allowed = True if nsg_allowed or nsg["allowed"] else False
    if sl_allowed is None and nsg_allowed is None:
        return None
    if nsg_allowed is None:
        return sl_allowed
    if sl_allowed is None:
        return nsg_allowed
    return bool(sl_allowed and nsg_allowed)


def sync_ssh_port_firewall(cli, *, instance_id=None, subnet_id=None,
                           new_port, old_port=None, region=None,
                           compartment_id=None, allow_fix=True):
    """同步子网级防火墙的 SSH 端口：放行新端口，清理旧端口规则。

    instance_id 或 subnet_id 二选一；都不给返回 skipped（明确说明未检查，
    不静默成功）。new_port：DD 后的新 SSH 端口；old_port：DD 前的旧 SSH
    端口（不给或与 new_port 相等时不清理）。allow_fix 为 False 时只检查，
    缺规则返回 missing，不改任何规则。
    返回 {"checked", "status", "allowed", "security_lists", "nsgs",
          "fixed", "removed_old", "skipped_all_open", "missing_rule",
          "warning"}；status 为 allowed / fixed / skipped / missing /
    missing_permission_denied / missing_fix_failed / error。
    权限不足或任何一步失败都返回 dict，不抛异常（不阻断 DD 流程）。
    """
    new_port = int(new_port)
    old_port = int(old_port) if old_port is not None else None
    cleanup_old = old_port is not None and old_port != new_port
    missing_rule = _ssh_ingress_rule(new_port)
    if not subnet_id and not instance_id:
        return _result(
            "skipped", checked=False, allowed=None, security_lists=[],
            nsgs=[], fixed=False, removed_old=0, skipped_all_open=[],
            missing_rule=None,
            warning=(f"未指定实例或子网，SSH 端口防火墙未检查（目标端口"
                     f"{new_port}）；请传入待处理实例的 instance_id 或其"
                     " subnet_id。"))
    try:
        nsg_ids = []
        if not subnet_id:
            vnics = cli.sdk_list_vnics(instance_id, compartment_id) or []
            primary = next((v for v in vnics if v.get("is-primary")),
                           vnics[0] if vnics else None)
            if not primary:
                return _result(
                    "error", checked=False, allowed=None,
                    security_lists=[], nsgs=[], fixed=False, removed_old=0,
                    skipped_all_open=[], missing_rule=missing_rule,
                    warning="实例没有 VNIC，无法确定所在子网，SSH 端口防火墙未检查。")
            subnet_id = primary.get("subnet-id")
            nsg_ids = list(primary.get("nsg-ids") or [])
        subnet = cli.sdk_get_subnet(subnet_id, region=region) or {}
        sl_ids = list(subnet.get("security-list-ids") or [])
        if not nsg_ids:
            nsg_ids = list(subnet.get("nsg-ids") or [])

        sl_results, nsg_results = [], []
        for sl_id in sl_ids:
            sl = _unwrap(cli.run([
                "network", "security-list", "get",
                "--security-list-id", sl_id])) or {}
            rules = sl.get("ingress-security-rules") or []
            sl_results.append({
                "id": sl_id,
                "allowed": any(_rule_allows_port(r, new_port)
                               for r in rules),
                "all_open": any(_rule_allows_all_ports(r) for r in rules),
                "rule_count": len(rules),
                "rules": rules,
                "fixed": False,
                "removed_old": 0,
            })
        for nsg_id in nsg_ids:
            rules = _unwrap(cli.run([
                "network", "nsg", "rules", "list",
                "--nsg-id", nsg_id, "--all"])) or []
            ingress = [r for r in rules
                       if (r.get("direction") or "INGRESS") == "INGRESS"]
            nsg_results.append({
                "id": nsg_id,
                "allowed": any(_rule_allows_port(r, new_port)
                               for r in ingress),
                "all_open": any(_rule_allows_all_ports(r)
                                for r in ingress),
                "rule_count": len(rules),
                "rules": rules,
                "fixed": False,
                "removed_old": 0,
            })
        if not sl_results and not nsg_results:
            return _result(
                "error", checked=True, allowed=None,
                security_lists=sl_results, nsgs=nsg_results, fixed=False,
                removed_old=0, skipped_all_open=[],
                missing_rule=missing_rule,
                warning="子网未关联安全列表或 NSG，无法确认 SSH 端口是否放行，请人工检查。")

        allowed = _recompute_allowed(sl_results, nsg_results)
        # 新端口已放行时一般直接返回；但旧端口规则还在且允许改时，
        # 要继续往下走清理流程，不能直接返回。
        has_old_rules = cleanup_old and (
            any(_is_single_port_rule(r, old_port)
                for sl in sl_results if not sl["all_open"]
                for r in sl["rules"])
            or any(_is_single_port_rule(r, old_port)
                   for nsg in nsg_results if not nsg["all_open"]
                   for r in nsg["rules"]
                   if (r.get("direction") or "INGRESS") == "INGRESS"))
        if allowed and (not allow_fix or not has_old_rules):
            return _result(
                "allowed", checked=True, allowed=True,
                security_lists=sl_results, nsgs=nsg_results, fixed=False,
                removed_old=0,
                skipped_all_open=[
                    {"type": "security_list", "id": sl["id"]}
                    for sl in sl_results if sl["all_open"]] + [
                    {"type": "nsg", "id": nsg["id"]}
                    for nsg in nsg_results if nsg["all_open"]],
                missing_rule=None, warning=None)
        if not allow_fix:
            return _result(
                "missing", checked=True, allowed=False,
                security_lists=sl_results, nsgs=nsg_results, fixed=False,
                removed_old=0, skipped_all_open=[],
                missing_rule=missing_rule,
                warning=(f"OCI 层未放行新 SSH 端口 {new_port}（安全列表 / "
                         "NSG 缺入方向规则），未尝试自动补规则；请手动添加："
                         f"{json.dumps(missing_rule)}"))

        # 尝试补：全放通的层跳过；其余层先补新端口规则，再清理旧端口规则。
        skipped_all_open = []
        fix_error = None
        permission_error = None
        fixed_any = False
        removed_total = 0

        def _record_error(exc):
            nonlocal fix_error, permission_error
            if fix_error is None:
                fix_error = exc
            if permission_error is None and _is_permission_error(exc):
                permission_error = exc

        for sl in sl_results:
            if sl["all_open"]:
                skipped_all_open.append({"type": "security_list",
                                         "id": sl["id"]})
                continue
            kept = [r for r in sl["rules"]
                    if not (cleanup_old
                            and _is_single_port_rule(r, old_port))]
            removed = len(sl["rules"]) - len(kept)
            need_add = not sl["allowed"]
            if not need_add and removed == 0:
                continue
            desired = kept + ([missing_rule] if need_add else [])
            try:
                cli.run([
                    "network", "security-list", "update",
                    "--security-list-id", sl["id"],
                    "--ingress-security-rules", json.dumps(desired),
                    "--force"])
                verify = _unwrap(cli.run([
                    "network", "security-list", "get",
                    "--security-list-id", sl["id"]])) or {}
                verify_rules = verify.get("ingress-security-rules") or []
                if need_add and not any(_rule_allows_port(r, new_port)
                                        for r in verify_rules):
                    raise OCIError("安全列表更新后复核失败：新端口规则未生效")
                sl["rules"] = verify_rules
                sl["rule_count"] = len(verify_rules)
                if need_add:
                    sl["allowed"] = True
                    sl["fixed"] = True
                    fixed_any = True
                if removed:
                    # 以复核为准：只计复核后确实消失的旧端口规则。
                    still_there = sum(
                        1 for r in verify_rules
                        if _is_single_port_rule(r, old_port))
                    sl["removed_old"] = max(0, removed - still_there)
                    removed_total += sl["removed_old"]
                    if sl["removed_old"]:
                        fixed_any = True
            except Exception as exc:  # noqa: BLE001 - 补规则失败转警告，不抛
                _record_error(exc)

        for nsg in nsg_results:
            if nsg["all_open"]:
                skipped_all_open.append({"type": "nsg", "id": nsg["id"]})
                continue
            ingress = [r for r in nsg["rules"]
                       if (r.get("direction") or "INGRESS") == "INGRESS"]
            need_add = not nsg["allowed"]
            old_ids = [r.get("id") for r in ingress
                       if cleanup_old and _is_single_port_rule(r, old_port)
                       and r.get("id")]
            add_ok = True
            if need_add:
                try:
                    cli.run([
                        "network", "nsg", "rules", "add",
                        "--nsg-id", nsg["id"],
                        "--security-rules",
                        json.dumps([dict(missing_rule,
                                         direction="INGRESS")])])
                    nsg["allowed"] = True
                    nsg["fixed"] = True
                    fixed_any = True
                except Exception as exc:  # noqa: BLE001 - 同上
                    _record_error(exc)
                    add_ok = False
            if old_ids and add_ok:
                try:
                    cli.run([
                        "network", "nsg", "rules", "remove",
                        "--nsg-id", nsg["id"],
                        "--security-rule-ids", json.dumps(old_ids)])
                    nsg["removed_old"] = len(old_ids)
                    removed_total += len(old_ids)
                    fixed_any = True
                except Exception as exc:  # noqa: BLE001 - 同上
                    _record_error(exc)

        allowed = _recompute_allowed(sl_results, nsg_results)
        if allowed:
            warning = None
            if fix_error is not None:
                # 新端口已放行，只是清理旧规则那步失败，不阻断 DD。
                warning = (f"新 SSH 端口 {new_port} 已放行，但清理旧端口"
                           f"{old_port}规则时出错（{fix_error}），旧端口"
                           "规则可能仍残留，请人工检查。")
            return _result(
                "fixed" if (fixed_any or removed_total) else "allowed",
                checked=True, allowed=True, security_lists=sl_results,
                nsgs=nsg_results, fixed=fixed_any,
                removed_old=removed_total, skipped_all_open=skipped_all_open,
                missing_rule=None, warning=warning)
        if permission_error is not None:
            return _result(
                "missing_permission_denied", checked=True, allowed=False,
                security_lists=sl_results, nsgs=nsg_results,
                fixed=fixed_any, removed_old=removed_total,
                skipped_all_open=skipped_all_open,
                missing_rule=missing_rule,
                warning=("OCI 层未放行新 SSH 端口"
                         f"{new_port}，且当前 OCI 账号权限不足以补规则："
                         "api_user 的策略缺少 manage security-lists / "
                         "manage network-security-groups（v2.37.0 起创建"
                         " api_user 时才会加上这两条；三个租户现有的"
                         " Api_User_Policy 仍是旧 3 条语句，补齐策略前都"
                         "会报这个错）。请补齐策略后重试，或用有网络管理"
                         "权限的账号手动添加下面的入方向规则（只开新端口"
                         f"）：{json.dumps(missing_rule)}"))
        return _result(
            "missing_fix_failed", checked=True, allowed=False,
            security_lists=sl_results, nsgs=nsg_results, fixed=fixed_any,
            removed_old=removed_total, skipped_all_open=skipped_all_open,
            missing_rule=missing_rule,
            warning=(f"OCI 层未放行新 SSH 端口 {new_port}，尝试自动补规则"
                     f"失败（{fix_error or '未知错误'}）；请手动添加："
                     f"{json.dumps(missing_rule)}"))
    except OCIError as exc:
        return _result(
            "error", checked=False, allowed=None, security_lists=[],
            nsgs=[], fixed=False, removed_old=0, skipped_all_open=[],
            missing_rule=missing_rule,
            warning=f"OCI 层 SSH 端口防火墙检查失败：{exc}，请人工确认新 SSH 端口 {new_port} 是否放行。")
