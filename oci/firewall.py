#!/usr/bin/env python3
"""OCI 安全列表 / NSG 防火墙规则编辑（Web 防火墙编辑器，v2.43.13）。

只做 OCI，不做多云。底层写操作全部走 OCI CLI（cli.run），读操作
走 SDK（sdk_list_vnics / sdk_get_subnet）与 CLI get/list。

本模块只提供“显式调用才改规则”的函数：list / validate / describe
是只读的；add_rule / delete_rule / allow_port 只有在调用方（Web
路由）收到用户明确确认后才会被调到。本模块自身没有任何启动钩子、
后台任务或自动放行逻辑——启动时、导入时绝不碰任何安全组端口
（见 tests/test_v24313_firewall.py 的 no-auto-open 测试）。

规则形状（OCI 原生）：
  - 安全列表：整列表 update（ingress-security-rules 全量替换），
    规则本身没有 id；删除时按规则内容精确匹配后滤掉再 update。
  - NSG：nsg rules add / remove（按规则 id 删），规则带 direction
    与 id。
  - 协议：OCI 用数字字符串——TCP "6"、UDP "17"、ICMP "1"（IPv4
    来源）/ "58"（ICMPv6，IPv6 来源）、全部 "all"。
    对外（Web / 测试）用 tcp / udp / icmp / all。

安全说明（重要）：
  - 安全列表 / NSG 是共享的：改一条规则会影响共用该安全列表 /
    NSG 的所有资源（同一子网 / VNIC 下的所有实例），不只是当前这
    台实例。每次返回里都带 SHARED_GROUP_WARNING，调用方必须在
    UI 与确认弹框里展示。
  - 写操作会改动真实资源：放行端口即扩大暴露面。调用方必须先经
    用户确认（Web 路由的 confirmed 两步确认），绝不静默调用。
  - 配置区在文件顶端，真实 OCID / IP 一律用占位符，绝不写进代码。
  - 单元测试一律用 mock，不碰真实 API。
"""

import ipaddress
import json
import logging
import urllib.request

from oci.client import OCIError

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# 共享安全组警告：每次列表 / 预览 / 确认返回里都带，UI 必须展示。
# Shared-group warning: returned with every list / preview / confirm
# response; the UI must show it.
SHARED_GROUP_WARNING = (
    "注意：安全列表 / NSG 是共享的——规则改动会影响共用该安全列表 / "
    "NSG 的所有资源（同一子网 / VNIC 下的所有实例），不只是当前这台实例。"
)
# 规则描述的最大长度（OCI 对 description 的限制较宽松；这里收紧到
# 255 字符，避免超长描述把整列表 update 请求撑大）。
MAX_DESCRIPTION_LEN = 255
# 一键放行默认的规则描述模板（{port} 为端口号）。
ALLOW_RULE_DESCRIPTION = "M_Bot 一键放行：{port}/tcp"
# 一键放行来源种类：browser（当前浏览器 IP）、all（全部 0.0.0.0/0）、
# server（面板服务器本机出口 IP）、custom（用户输入的 CIDR）。
ALLOW_SOURCE_KINDS = ("browser", "all", "server", "custom")
# 全部放行对应的来源 CIDR。
ALLOW_SOURCE_ALL = "0.0.0.0/0"
# 取本机出口 IP 的外部回显服务（按顺序试，与
# scripts/oracle_traffic_guard.py 同款地址；只读 IP 字符串，不发任何
# 凭据；失败时调用方按“无法获取本机出口 IP”报错，不静默回退）。
SERVER_EGRESS_IP_URLS = ("https://api.ipify.org", "https://ip.sb")
# 取本机出口 IP 的超时（秒）。
SERVER_EGRESS_IP_TIMEOUT = 5
# =====================================================

# 对外协议名 -> OCI 协议值。Public protocol name -> OCI protocol value.
# icmp 的 "1" 只是 IPv4 默认值：来源是 IPv6 时 validate_rule_input
# 改用 "58"（ICMPv6），OCI 不接受 IPv6 来源配协议 "1"。
PROTOCOLS = {"tcp": "6", "udp": "17", "icmp": "1", "all": "all"}
# OCI 协议值 -> 对外协议名（"58" 是 ICMPv6，对外仍叫 icmp）。
# OCI protocol value -> public protocol name ("58" is ICMPv6).
PROTOCOL_NAMES = {"6": "tcp", "17": "udp", "1": "icmp", "58": "icmp",
                  "all": "all"}

# 目标类型：安全列表 / NSG。Target types: security list / NSG.
TARGET_SECURITY_LIST = "security_list"
TARGET_NSG = "nsg"
TARGET_TYPES = (TARGET_SECURITY_LIST, TARGET_NSG)


def _unwrap(result):
    """OCI CLI get/list 返回的 {"data": ...} 取 data 字段（与
    oci/network.py、oci/ssh_firewall.py 同款）。"""
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


def _is_int(value):
    """是不是真正的 int（bool 是 int 的子类，必须排除）。"""
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_port(value, name):
    """端口号须为 1–65535 的整数，否则抛 ValueError。"""
    if not _is_int(value):
        raise ValueError(f"{name}须为 1–65535 的整数，收到 {value!r}")
    if not 1 <= value <= 65535:
        raise ValueError(f"{name}须在 1–65535 之间，收到 {value}")
    return value


def _validate_icmp_field(value, name):
    """ICMP 类型/代码须为 0–255 的整数（不传时为 None）。"""
    if value is None:
        return None
    if not _is_int(value):
        raise ValueError(f"{name}须为 0–255 的整数，收到 {value!r}")
    if not 0 <= value <= 255:
        raise ValueError(f"{name}须在 0–255 之间，收到 {value}")
    return value


def normalize_source(source):
    """校验并规范化来源 CIDR。

    接受 "203.0.113.0/24" 这类 CIDR；只给裸 IP（如 "203.0.113.10"）
    时补 /32（IPv4）或 /128（IPv6）。格式非法抛 ValueError。
    返回规范化后的 CIDR 字符串（如 "203.0.113.0/24"）。
    """
    if source is None:
        raise ValueError("来源 CIDR 不能为空")
    text = str(source).strip()
    if not text:
        raise ValueError("来源 CIDR 不能为空")
    if "/" not in text:
        try:
            addr = ipaddress.ip_address(text)
        except ValueError as exc:
            raise ValueError(f"来源格式非法：{text!r} 不是有效 IP 或 CIDR"
                             f"（{exc}）") from exc
        text = f"{text}/32" if addr.version == 4 else f"{text}/128"
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError as exc:
        raise ValueError(f"来源格式非法：{text!r} 不是有效 CIDR"
                         f"（{exc}）") from exc
    return str(network)


def get_server_egress_ip(urls=None, timeout=SERVER_EGRESS_IP_TIMEOUT):
    """取面板服务器本机出口 IP（IPv4 字符串）。

    依次请求外部 IP 回显服务（默认 api.ipify.org → ip.sb），取到
    合法 IPv4 即返回；全部失败抛 ValueError（调用方按“无法获取
    本机出口 IP”报错）。注意：这不是当前浏览器 IP——浏览器 IP 是
    访问面板的客户端地址，本机出口 IP 是面板服务器自己的出站地址。
    """
    for url in (urls or SERVER_EGRESS_IP_URLS):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "M_Bot"})
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                text = resp.read().decode("utf-8", "ignore").strip()
            addr = ipaddress.ip_address(text)
            if addr.version == 4:
                return str(addr)
        except Exception:  # noqa: BLE001 - 换下一个回显服务
            continue
    raise ValueError("无法获取面板服务器本机出口 IP（外部 IP 回显服务"
                     "均不可达），请改选其他来源或稍后重试")


def resolve_allow_source(source_kind, *, source=None, client_ip=None,
                         server_ip=None):
    """一键放行的来源解析：种类 + 可选参数 -> 最终来源 CIDR。

    - browser：当前访问本面板的浏览器 IP（client_ip，必填，补 /32）。
    - all：全部（0.0.0.0/0）。
    - server：面板服务器本机出口 IP（server_ip，不传时现取，补 /32）。
    - custom：用户输入的 CIDR（source，必填，normalize_source 校验）。

    source_kind 为空时兼容旧行为：source 给了按 custom，没给按
    browser。非法种类 / 缺参数抛 ValueError。返回规范化后的 CIDR。
    """
    kind = (source_kind or "").strip() or None
    if kind is None:
        kind = "custom" if (source or "").strip() else "browser"
    if kind not in ALLOW_SOURCE_KINDS:
        raise ValueError(
            f"来源种类非法：{source_kind!r}（只支持 "
            f"{' / '.join(ALLOW_SOURCE_KINDS)}）")
    if kind == "all":
        return ALLOW_SOURCE_ALL
    if kind == "browser":
        if not (client_ip or "").strip():
            raise ValueError(
                "无法识别当前访问 IP，请改选其他来源或手动填写来源 CIDR")
        return normalize_source(client_ip)
    if kind == "server":
        ip = (server_ip or "").strip() or get_server_egress_ip()
        return normalize_source(ip)
    if not (source or "").strip():
        raise ValueError("IP 段自定义时必须填写来源 CIDR")
    return normalize_source(source)


def validate_rule_input(protocol, port_min=None, port_max=None,
                        source=None, description=None, icmp_type=None,
                        icmp_code=None, stateless=False, require_ports=True):
    """校验用户输入并建成 OCI 入方向规则 dict（不含 direction / id）。

    协议：tcp / udp / icmp / all（大小写不敏感）。
      - tcp / udp：port_min / port_max 必填，1–65535，min <= max。
        require_ports=False 时允许都不传（表示全部端口，仅供删除
        时按列表原样匹配已有的无端口范围规则用；添加规则一律要求
        填端口）。
      - icmp：不带端口；icmp_type / icmp_code 可选，0–255。协议值
        按来源地址族选：IPv4 来源 "1"、IPv6 来源 "58"（ICMPv6）。
      - all：不带端口、不带 ICMP 类型/代码（全部协议全部端口）。
    来源：必填，normalize_source 校验（裸 IP 自动补 /32 或 /128）。
    描述：可选，最长 MAX_DESCRIPTION_LEN 字符。
    stateless：是否无状态规则（默认 False 有状态）。

    校验失败抛 ValueError（中文原因）；成功返回 OCI 规则 dict。
    """
    if protocol is None:
        raise ValueError("协议不能为空（tcp / udp / icmp / all）")
    proto = str(protocol).strip().lower()
    if proto not in PROTOCOLS:
        raise ValueError(
            f"协议非法：{protocol!r}（只支持 tcp / udp / icmp / all）")
    if not isinstance(stateless, bool):
        raise ValueError(f"stateless 须为布尔值，收到 {stateless!r}")
    desc = ""
    if description is not None:
        if not isinstance(description, str):
            raise ValueError(
                f"描述须为字符串，收到 {type(description).__name__}")
        desc = description.strip()
        if len(desc) > MAX_DESCRIPTION_LEN:
            raise ValueError(
                f"描述过长（最多 {MAX_DESCRIPTION_LEN} 字符，"
                f"收到 {len(desc)} 字符）")
    normalized_source = normalize_source(source)
    protocol_value = PROTOCOLS[proto]
    if proto == "icmp" and ipaddress.ip_network(
            normalized_source).version == 6:
        protocol_value = "58"  # ICMPv6：IPv6 来源不能配协议 "1"
    rule = {
        "protocol": protocol_value,
        "source": normalized_source,
        "source-type": "CIDR_BLOCK",
        "is-stateless": bool(stateless),
    }
    if desc:
        rule["description"] = desc
    if proto in ("tcp", "udp"):
        if port_min is None and port_max is None and not require_ports:
            pass  # 无端口范围 = 全部端口（仅删除匹配用，不加 options）
        else:
            if port_min is None or port_max is None:
                raise ValueError(
                    f"{proto.upper()} 规则必须指定端口范围（port_min / "
                    "port_max）")
            lo = _validate_port(port_min, "port_min")
            hi = _validate_port(port_max, "port_max")
            if lo > hi:
                raise ValueError(
                    f"端口范围非法：port_min（{lo}）大于 port_max（{hi}）")
            key = "tcp-options" if proto == "tcp" else "udp-options"
            rule[key] = {"destination-port-range": {"min": lo, "max": hi}}
    elif proto == "icmp":
        if port_min is not None or port_max is not None:
            raise ValueError("ICMP 规则不能指定端口范围")
        icmp_type = _validate_icmp_field(icmp_type, "icmp_type")
        icmp_code = _validate_icmp_field(icmp_code, "icmp_code")
        opts = {}
        if icmp_type is not None:
            opts["type"] = icmp_type
        if icmp_code is not None:
            opts["code"] = icmp_code
        if opts:
            rule["icmp-options"] = opts
    else:  # all
        if port_min is not None or port_max is not None:
            raise ValueError("全部协议（all）规则不能指定端口范围")
        if icmp_type is not None or icmp_code is not None:
            raise ValueError("全部协议（all）规则不能指定 ICMP 类型/代码")
    return rule


def _port_range_of(rule):
    """取规则的端口范围 (min, max)，无端口限制时返回 (None, None)。"""
    for key in ("tcp-options", "udp-options"):
        opts = rule.get(key) or {}
        port_range = opts.get("destination-port-range") or {}
        if not port_range:
            continue
        try:
            lo = port_range.get("min")
            hi = port_range.get("max")
            if lo is None and hi is None:
                return (None, None)
            return (int(lo), int(hi))
        except (TypeError, ValueError):
            return (None, None)
    return (None, None)


def _protocol_name(rule):
    """规则的对外协议名（tcp / udp / icmp / all，未知时返回原值）。"""
    return PROTOCOL_NAMES.get(str(rule.get("protocol") or ""),
                              str(rule.get("protocol") or ""))


def describe_rule(rule):
    """把一条规则写成一行中文摘要（确认弹框 / 预览里展示）。

    例：TCP 入方向：放行 203.0.113.0/24 访问端口 22（描述：SSH；无状态）
    例：ICMP 入方向：放行 0.0.0.0/0（类型 8 代码 0）
    例：全部协议 入方向：放行 0.0.0.0/0 全部端口
    """
    proto = _protocol_name(rule)
    proto_label = {"tcp": "TCP", "udp": "UDP", "icmp": "ICMP",
                   "all": "全部协议"}.get(proto, proto.upper())
    if str(rule.get("protocol") or "") == "58":
        proto_label = "ICMPv6"
    source = rule.get("source") or ""
    lo, hi = _port_range_of(rule)
    if proto in ("tcp", "udp"):
        if lo is None:
            port_text = "全部端口"
        elif lo == hi:
            port_text = f"端口 {lo}"
        else:
            port_text = f"端口 {lo}-{hi}"
        text = f"{proto_label} 入方向：放行 {source} 访问{port_text}"
    elif proto == "icmp":
        opts = rule.get("icmp-options") or {}
        detail = ""
        if opts.get("type") is not None:
            detail = f"（类型 {opts.get('type')}"
            if opts.get("code") is not None:
                detail += f" 代码 {opts.get('code')}"
            detail += "）"
        text = f"{proto_label} 入方向：放行 {source}{detail}"
    else:
        text = f"{proto_label} 入方向：放行 {source} 全部端口"
    desc = (rule.get("description") or "").strip()
    if desc:
        text += f"（描述：{desc}）"
    if rule.get("is-stateless"):
        text += "（无状态）"
    return text


def normalize_rule(rule):
    """把一条 OCI 原生规则转成前端展示用的精简 dict。

    含：id（NSG 才有）、direction、protocol（对外名）、port_min /
    port_max、source、description、is_stateless、summary（中文摘要）。
    """
    lo, hi = _port_range_of(rule)
    opts = rule.get("icmp-options") or {}
    return {
        "id": rule.get("id"),
        "direction": rule.get("direction") or "INGRESS",
        "protocol": _protocol_name(rule),
        "protocol_value": str(rule.get("protocol") or ""),
        "port_min": lo,
        "port_max": hi,
        "icmp_type": opts.get("type"),
        "icmp_code": opts.get("code"),
        "source": rule.get("source") or "",
        "source_type": rule.get("source-type") or "",
        "description": rule.get("description") or "",
        "is_stateless": bool(rule.get("is-stateless")),
        "summary": describe_rule(rule),
    }


def _options_equal(a, b):
    """两条规则的协议选项（端口范围 / ICMP 类型代码）是否相等。

    比较前把 min/max/type/code 统一转 int；缺失与空 dict 等价。
    """
    for key in ("tcp-options", "udp-options", "icmp-options"):
        a_opts = a.get(key) or {}
        b_opts = b.get(key) or {}
        if key == "icmp-options":
            for field in ("type", "code"):
                av = a_opts.get(field)
                bv = b_opts.get(field)
                if (av is None) != (bv is None):
                    return False
                if av is not None and int(av) != int(bv):
                    return False
        else:
            a_range = a_opts.get("destination-port-range") or {}
            b_range = b_opts.get("destination-port-range") or {}
            for field in ("min", "max"):
                av = a_range.get(field)
                bv = b_range.get(field)
                if (av is None) != (bv is None):
                    return False
                if av is not None and int(av) != int(bv):
                    return False
    return True


def rules_equal(a, b):
    """两条入方向规则是否内容相同（忽略 id / direction）。

    比：协议、来源、来源类型、描述（缺省按 ""）、无状态标志、
    端口范围 / ICMP 选项。安全列表删除、添加后复核都用它。
    """
    if str(a.get("protocol") or "") != str(b.get("protocol") or ""):
        return False
    if (a.get("source") or "") != (b.get("source") or ""):
        return False
    if (a.get("source-type") or "CIDR_BLOCK") != (
            b.get("source-type") or "CIDR_BLOCK"):
        return False
    if (a.get("description") or "") != (b.get("description") or ""):
        return False
    if bool(a.get("is-stateless")) != bool(b.get("is-stateless")):
        return False
    return _options_equal(a, b)


def _rule_allows_port(rule, port, source):
    """一条入方向规则是否放行 port（来源须是 source 或 0.0.0.0/0；
    protocol 为 "all" 时视为放行全部端口）。与
    oci/ssh_firewall.py 的 _rule_allows_port 同款语义，本模块
    多一个来源参数（一键放行要按指定来源判定是否已放行）。"""
    if str(rule.get("protocol")) not in ("6", "all"):
        return False
    rule_source = rule.get("source") or ""
    if rule_source not in (source, "0.0.0.0/0", "0.0.0.0"):
        return False
    if str(rule.get("protocol")) == "all":
        return True
    lo, hi = _port_range_of(rule)
    if lo is None:
        return True
    return lo <= port <= hi


def _get_security_list(cli, sl_id, region=None):
    """取安全列表详情（CLI get）。"""
    result = _unwrap(cli.run([
        "network", "security-list", "get",
        "--security-list-id", sl_id]))
    return result or {}


def _get_nsg(cli, nsg_id, region=None):
    """取 NSG 详情（CLI get，display-name 用）。"""
    result = _unwrap(cli.run([
        "network", "nsg", "get", "--nsg-id", nsg_id]))
    return result or {}


def _list_nsg_rules(cli, nsg_id, region=None):
    """取 NSG 的全部规则（CLI rules list --all 分页取全）。

    不带 --all 时 OCI CLI 只回第一页：规则多时列表、查重、删除
    复核都会漏看后面的规则（误判不存在 / 重复添加）。
    """
    result = _unwrap(cli.run([
        "network", "nsg", "rules", "list", "--nsg-id", nsg_id,
        "--all"]))
    return result or []


def list_firewall_for_instance(cli, instance_id, compartment_id=None,
                               region=None):
    """列某实例所在子网的安全列表 / NSG 及其入方向规则（只读）。

    由主 VNIC 找 subnet_id（读 VNIC 的 nsg-ids；没有时读子网的
    nsg-ids），再逐个取安全列表与 NSG 的详情与入方向规则。
    返回 dict：
    {instance_id, subnet_id, vcn_id,
     security_lists: [{id, display_name, ingress_rules: [精简规则]}],
     nsgs: [{id, display_name, ingress_rules: [精简规则]}],
     shared_warning}。
    实例没有主 VNIC / 子网不存在时抛 ValueError。
    """
    vnics = cli.sdk_list_vnics(instance_id,
                               compartment_id=compartment_id) or []
    primary = next((v for v in vnics if v.get("is-primary")),
                   vnics[0] if vnics else None)
    if not primary:
        raise ValueError(f"实例 {instance_id} 没有 VNIC，无法确定所在子网")
    subnet_id = primary.get("subnet-id")
    if not subnet_id:
        raise ValueError(f"实例 {instance_id} 的主 VNIC 未关联子网")
    nsg_ids = list(primary.get("nsg-ids") or [])
    subnet = cli.sdk_get_subnet(subnet_id, region=region) or {}
    if not subnet.get("id"):
        raise ValueError(f"子网不存在：{subnet_id}")
    sl_ids = list(subnet.get("security-list-ids") or [])
    if not nsg_ids:
        nsg_ids = list(subnet.get("nsg-ids") or [])

    security_lists = []
    for sl_id in sl_ids:
        sl = _get_security_list(cli, sl_id, region=region)
        rules = sl.get("ingress-security-rules") or []
        security_lists.append({
            "id": sl_id,
            "display_name": sl.get("display-name") or sl_id,
            "ingress_rules": [normalize_rule(r) for r in rules],
        })
    nsgs = []
    for nsg_id in nsg_ids:
        nsg = _get_nsg(cli, nsg_id, region=region)
        rules = _list_nsg_rules(cli, nsg_id, region=region)
        ingress = [r for r in rules
                   if (r.get("direction") or "INGRESS") == "INGRESS"]
        nsgs.append({
            "id": nsg_id,
            "display_name": nsg.get("display-name") or nsg_id,
            "ingress_rules": [normalize_rule(r) for r in ingress],
        })
    return {
        "instance_id": instance_id,
        "subnet_id": subnet_id,
        "vcn_id": subnet.get("vcn-id"),
        "security_lists": security_lists,
        "nsgs": nsgs,
        "shared_warning": SHARED_GROUP_WARNING,
    }


def list_firewall_for_tenant(cli, compartment_id=None, region=None):
    """列整个租户（compartment）全部安全列表 / NSG 及入方向规则（只读）。

    不用先选实例：逐个 VCN 列安全列表，再列 compartment 下全部
    NSG。返回形状与 list_firewall_for_instance 一致，另带
    scope="tenant" 与 vcns 计数；安全列表带 vcn_id / vcn_name
    标注归属。无 VCN 时返回空列表（不报错）。
    """
    if not compartment_id:
        raise ValueError("缺少 compartment_id，无法列整个租户的防火墙")
    vcns = _unwrap(cli.run([
        "network", "vcn", "list",
        "--compartment-id", compartment_id, "--all"])) or []
    security_lists = []
    vcn_count = 0
    for vcn in vcns:
        if (vcn.get("lifecycle-state") or "AVAILABLE") != "AVAILABLE":
            continue
        vcn_count += 1
        vcn_id = vcn.get("id")
        lists = _unwrap(cli.run([
            "network", "security-list", "list",
            "--compartment-id", compartment_id,
            "--vcn-id", vcn_id, "--all"])) or []
        for sl in lists:
            if (sl.get("lifecycle-state") or "AVAILABLE") != "AVAILABLE":
                continue
            rules = sl.get("ingress-security-rules") or []
            security_lists.append({
                "id": sl.get("id"),
                "display_name": sl.get("display-name") or sl.get("id"),
                "vcn_id": vcn_id,
                "vcn_name": vcn.get("display-name") or vcn_id,
                "ingress_rules": [normalize_rule(r) for r in rules],
            })
    nsgs = []
    nsg_list = _unwrap(cli.run([
        "network", "nsg", "list",
        "--compartment-id", compartment_id, "--all"])) or []
    for nsg in nsg_list:
        if (nsg.get("lifecycle-state") or "AVAILABLE") != "AVAILABLE":
            continue
        nsg_id = nsg.get("id")
        rules = _list_nsg_rules(cli, nsg_id, region=region)
        ingress = [r for r in rules
                   if (r.get("direction") or "INGRESS") == "INGRESS"]
        nsgs.append({
            "id": nsg_id,
            "display_name": nsg.get("display-name") or nsg_id,
            "vcn_id": nsg.get("vcn-id"),
            "ingress_rules": [normalize_rule(r) for r in ingress],
        })
    return {
        "scope": "tenant",
        "vcns": vcn_count,
        "security_lists": security_lists,
        "nsgs": nsgs,
        "shared_warning": SHARED_GROUP_WARNING,
    }


def _ingress_only(rules):
    """只留入方向规则（NSG 规则带 direction；缺省按 INGRESS）。"""
    return [r for r in rules
            if (r.get("direction") or "INGRESS") == "INGRESS"]


def add_rule(cli, *, target_type, target_id, rule, region=None):
    """给安全列表或 NSG 加一条入方向规则（显式调用才改规则）。

    rule 是 validate_rule_input() 建好的 OCI 规则 dict。
    先查重：已有内容完全相同的入方向规则时不写 OCI，直接返回
    already_exists=True（rule 为已有的那条）；没有才添加。
    安全列表：整列表 update 后重读复核；NSG：rules add 后重读
    复核。复核按条数：总数与同内容条数都须恰好 +1，否则抛
    OCIError（只看“在不在”会漏掉重复添加 / 未生效）。
    返回 {"target_type", "target_id", "already_exists",
          "rule": 精简规则, "shared_warning"}。
    """
    if target_type not in TARGET_TYPES:
        raise ValueError(
            f"target_type 非法：{target_type!r}（只支持 "
            f"{TARGET_SECURITY_LIST} / {TARGET_NSG}）")
    if not target_id:
        raise ValueError("target_id 不能为空")
    if target_type == TARGET_SECURITY_LIST:
        sl = _get_security_list(cli, target_id, region=region)
        rules = list(sl.get("ingress-security-rules") or [])
        existing = next((r for r in rules if rules_equal(r, rule)),
                        None)
        if existing is not None:
            return {"target_type": target_type, "target_id": target_id,
                    "already_exists": True,
                    "rule": normalize_rule(existing),
                    "shared_warning": SHARED_GROUP_WARNING}
        desired = rules + [dict(rule)]
        cli.run([
            "network", "security-list", "update",
            "--security-list-id", target_id,
            "--ingress-security-rules", json.dumps(desired),
            "--force"])
        verify = _get_security_list(cli, target_id, region=region)
        verify_rules = verify.get("ingress-security-rules") or []
        matching = [r for r in verify_rules if rules_equal(r, rule)]
        if len(verify_rules) != len(rules) + 1 or len(matching) != 1:
            raise OCIError(
                "安全列表更新后复核失败：规则条数不对"
                f"（更新前 {len(rules)} 条、更新后 "
                f"{len(verify_rules)} 条，同内容 {len(matching)} 条，"
                "应各 +1 / 为 1 条）")
        return {"target_type": target_type, "target_id": target_id,
                "already_exists": False,
                "rule": normalize_rule(matching[0]),
                "shared_warning": SHARED_GROUP_WARNING}
    # NSG：先查重（入方向），没有才 rules add（direction 写 INGRESS）。
    before = _list_nsg_rules(cli, target_id, region=region)
    existing = next((r for r in _ingress_only(before)
                     if rules_equal(r, rule)), None)
    if existing is not None:
        return {"target_type": target_type, "target_id": target_id,
                "already_exists": True,
                "rule": normalize_rule(existing),
                "shared_warning": SHARED_GROUP_WARNING}
    cli.run([
        "network", "nsg", "rules", "add",
        "--nsg-id", target_id,
        "--security-rules",
        json.dumps([dict(rule, direction="INGRESS")])])
    verify_rules = _list_nsg_rules(cli, target_id, region=region)
    matching = [r for r in _ingress_only(verify_rules)
                if rules_equal(r, rule)]
    if len(verify_rules) != len(before) + 1 or len(matching) != 1:
        raise OCIError(
            "NSG 更新后复核失败：规则条数不对"
            f"（更新前 {len(before)} 条、更新后 {len(verify_rules)} "
            f"条，同内容 {len(matching)} 条，应各 +1 / 为 1 条）")
    return {"target_type": target_type, "target_id": target_id,
            "already_exists": False,
            "rule": normalize_rule(matching[0]),
            "shared_warning": SHARED_GROUP_WARNING}


def delete_rule(cli, *, target_type, target_id, rule=None, rule_id=None,
                region=None):
    """删一条入方向规则（显式调用才改规则，只删一条）。

    安全列表：rule（validate_rule_input 建好的规则 dict）必填；
    只删第一条内容精确匹配的（有重复规则时其余重复条保留），
    再整列表 update；匹配不到抛 ValueError 且不写 OCI。
    NSG：rule_id 必填；先确认该 id 存在（不存在抛 ValueError
    且不写 OCI），再 rules remove。
    更新后按条数复核：总数须恰好 -1（安全列表另查同内容条数
    恰好 -1；NSG 另查该 id 已消失），不对抛 OCIError。
    返回 {"target_type", "target_id", "removed": 1,
          "shared_warning"}。
    """
    if target_type not in TARGET_TYPES:
        raise ValueError(
            f"target_type 非法：{target_type!r}（只支持 "
            f"{TARGET_SECURITY_LIST} / {TARGET_NSG}）")
    if not target_id:
        raise ValueError("target_id 不能为空")
    if target_type == TARGET_SECURITY_LIST:
        if rule is None:
            raise ValueError("删除安全列表规则时必须提供完整规则内容")
        sl = _get_security_list(cli, target_id, region=region)
        rules = list(sl.get("ingress-security-rules") or [])
        match_index = next(
            (i for i, r in enumerate(rules) if rules_equal(r, rule)),
            None)
        if match_index is None:
            raise ValueError(
                "未找到与所给规则完全匹配的入方向规则（规则可能已被"
                "别人删掉或改过），未做任何改动")
        matching_before = sum(1 for r in rules
                              if rules_equal(r, rule))
        kept = rules[:match_index] + rules[match_index + 1:]
        cli.run([
            "network", "security-list", "update",
            "--security-list-id", target_id,
            "--ingress-security-rules", json.dumps(kept),
            "--force"])
        verify = _get_security_list(cli, target_id, region=region)
        verify_rules = verify.get("ingress-security-rules") or []
        matching_after = sum(1 for r in verify_rules
                             if rules_equal(r, rule))
        if (len(verify_rules) != len(rules) - 1
                or matching_after != matching_before - 1):
            raise OCIError(
                "安全列表更新后复核失败：规则条数不对"
                f"（更新前 {len(rules)} 条、更新后 "
                f"{len(verify_rules)} 条，同内容 "
                f"{matching_before} -> {matching_after} 条，"
                "应各 -1）")
        return {"target_type": target_type, "target_id": target_id,
                "removed": 1,
                "shared_warning": SHARED_GROUP_WARNING}
    # NSG：按规则 id 删一条，先确认存在再删。
    if not rule_id:
        raise ValueError("删除 NSG 规则时必须提供 rule_id")
    before = _list_nsg_rules(cli, target_id, region=region)
    if not any(r.get("id") == rule_id for r in before):
        raise ValueError(
            "未找到该 NSG 规则（规则可能已被别人删掉），未做任何改动")
    cli.run([
        "network", "nsg", "rules", "remove",
        "--nsg-id", target_id,
        "--security-rule-ids", json.dumps([rule_id])])
    verify_rules = _list_nsg_rules(cli, target_id, region=region)
    if (any(r.get("id") == rule_id for r in verify_rules)
            or len(verify_rules) != len(before) - 1):
        raise OCIError(
            "NSG 更新后复核失败：规则条数不对"
            f"（更新前 {len(before)} 条、更新后 {len(verify_rules)} "
            "条，应 -1 且该 id 消失）")
    return {"target_type": target_type, "target_id": target_id,
            "removed": 1,
            "shared_warning": SHARED_GROUP_WARNING}


def preview_allow(cli, *, instance_id, port, source, target_type=None,
                  target_id=None, compartment_id=None, region=None):
    """一键放行的只读预览：定目标、建确切规则、判是否已放行，不写规则。

    返回 {"already_allowed", "target_type", "target_id", "rule"
    （OCI 规则 dict，含一键放行默认描述，与实际执行的那条完全一致）,
    "existing_rule"（已放行时才有：命中的现有规则精简版）,
    "shared_warning"}。Web 路由的预览与 allow_port 的执行共用它，
    预览里展示的规则就是确认后要加的那条。
    """
    port = _validate_port(port, "port")
    source = normalize_source(source)
    fw = list_firewall_for_instance(
        cli, instance_id, compartment_id=compartment_id, region=region)
    targets = ([(TARGET_SECURITY_LIST, t)
                for t in fw["security_lists"]]
               + [(TARGET_NSG, t) for t in fw["nsgs"]])
    if not targets:
        raise ValueError(
            "该实例所在子网未关联安全列表或 NSG，无法确认端口是否放行，"
            "请人工检查")
    if target_type is not None or target_id is not None:
        if target_type not in TARGET_TYPES or not target_id:
            raise ValueError(
                "target_type / target_id 须同时提供且 target_type 为 "
                f"{TARGET_SECURITY_LIST} 或 {TARGET_NSG}")
        picked = next(
            ((kind, t) for kind, t in targets
             if kind == target_type and t["id"] == target_id),
            None)
        if picked is None:
            raise ValueError(
                f"目标 {target_type} {target_id} 不在该实例的防火墙"
                "列表里（可能属于其他子网），请重新选择")
        kind, target = picked
    else:
        kind, target = targets[0]
    return _preview_allow_on_target(
        cli, kind, target["id"], port, source, region=region)


def _preview_allow_on_target(cli, kind, target_id, port, source,
                             region=None):
    """对指定安全列表 / NSG 做一键放行只读预览（不用实例）。"""
    rule = validate_rule_input(
        "tcp", port_min=port, port_max=port, source=source,
        description=ALLOW_RULE_DESCRIPTION.format(port=port))
    if kind == TARGET_SECURITY_LIST:
        sl = _get_security_list(cli, target_id, region=region)
        raw_rules = sl.get("ingress-security-rules") or []
    else:
        raw_rules = [r for r in _list_nsg_rules(cli, target_id,
                                                 region=region)
                     if (r.get("direction") or "INGRESS") == "INGRESS"]
    existing = next(
        (r for r in raw_rules if _rule_allows_port(r, port, source)),
        None)
    result = {"already_allowed": existing is not None,
              "target_type": kind, "target_id": target_id,
              "rule": rule, "shared_warning": SHARED_GROUP_WARNING}
    if existing is not None:
        result["existing_rule"] = normalize_rule(existing)
    return result


def preview_allow_target(cli, *, target_type, target_id, port, source,
                         region=None):
    """租户模式一键放行预览：直接对选定的安全列表 / NSG，不用实例。"""
    if target_type not in TARGET_TYPES or not target_id:
        raise ValueError(
            "target_type / target_id 须同时提供且 target_type 为 "
            f"{TARGET_SECURITY_LIST} 或 {TARGET_NSG}")
    port = _validate_port(port, "port")
    source = normalize_source(source)
    return _preview_allow_on_target(cli, target_type, target_id, port,
                                    source, region=region)


def allow_port(cli, *, instance_id=None, port, source, target_type=None,
               target_id=None, compartment_id=None, region=None,
               description=None):
    """一键放行：给实例所在子网的防火墙加一条“只开 port 一个 TCP
    端口、只放 source 这个来源”的入方向规则（显式调用才改规则）。

    port：1–65535 的整数；source：CIDR（裸 IP 自动补 /32 或 /128）。
    target_type / target_id 不传时默认用第一个安全列表，没有安全
    列表时用第一个 NSG；传了时必须在该实例的防火墙列表里。
    description 不传时用默认描述（一键放行：{port}/tcp）。
    该端口从该来源已放行时直接返回 already_allowed=True，不写规则。
    返回 {"already_allowed", "target_type", "target_id", "rule",
          "shared_warning"}。
    """
    if instance_id:
        preview = preview_allow(
            cli, instance_id=instance_id, port=port, source=source,
            target_type=target_type, target_id=target_id,
            compartment_id=compartment_id, region=region)
    else:
        preview = preview_allow_target(
            cli, target_type=target_type, target_id=target_id,
            port=port, source=source, region=region)
    if preview["already_allowed"]:
        return {"already_allowed": True,
                "target_type": preview["target_type"],
                "target_id": preview["target_id"],
                "rule": preview["existing_rule"],
                "shared_warning": SHARED_GROUP_WARNING}
    rule = preview["rule"]
    if description is not None:
        rule = dict(rule, description=description)
    added = add_rule(cli, target_type=preview["target_type"],
                     target_id=preview["target_id"], rule=rule,
                     region=region)
    return {"already_allowed": bool(added.get("already_exists")),
            "target_type": preview["target_type"],
            "target_id": preview["target_id"], "rule": added["rule"],
            "shared_warning": SHARED_GROUP_WARNING}
