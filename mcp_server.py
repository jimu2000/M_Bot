#!/usr/bin/env python3
"""MCP 服务器：把 M_Bot 的 OCI / Cloudflare 只读功能暴露给 MCP 客户端。

仅限可信本地使用：本进程只从 stdin 读 JSON-RPC、往 stdout 写
响应，不得经网络暴露（不要套 TCP / HTTP / WebSocket 服务，
不要放进反代后面）；MCP 客户端应在同一台机器上以子进程方式
启动它（Claude Desktop 等客户端配置里把本文件当 command 用）。
不要把本服务暴露给不可信的客户端或网络——调用方身份就是运行
本进程的操作系统用户，没有额外的 MCP 层登录。

安全说明：
  - 本模块是只读的：只暴露查询类工具，不做创建/删除/启停等写操作。
  - profile 由服务端固定（v2.27.2 H2/M4）：6 个工具一律用服务端
    绑定的 profile（MBOT_OCI_PROFILE 环境变量，或
    MBOT_IAM_PROFILE_ALLOWLIST 白名单首个），调用方传的 profile
    参数直接忽略，不参与身份解析。
  - 全部 6 个工具统一走角色校验（v2.27.2 M4）：账单与 CF 工具走
    authorize_billing_read（Bot API 角色拒绝）；实例查询工具走
    角色解析（调用方身份不明时拒绝）。受保护名单损坏/缺失且未开
    bootstrap 开关时，角色解析按只读处理（fail-closed，见
    oci/iam_roles.py），账单工具仍按角色矩阵拒绝 Bot API 用户。
  - 本模块不暴露任何 IAM 工具（没有列用户/改用户/删用户/管密钥
    的入口），所以高级管理员保护在 MCP 层没有可绕过的入口；
    将来如需新增 IAM 工具，必须先过
    oci.protected_admins.is_protected_admin() /
    filter_protected_users() 校验（目标按 OCID 判断，列表对非高级
    管理员隐藏受保护账号），不得直接调 oci.iam 的写函数。
    （v2.27.0 决定：保持 6 个工具、不新增 IAM 工具；IAM 检查在
    Web / Bot 入口执行，MCP 不开旁路。）
  - 账单类工具（oci_quota / oci_free_tier_summary）走同一授权：
    调 oci.iam_authz.authorize_billing_read()，Bot API 角色拒绝，
    超级管理员 / IAM 低权管理员 / 只读用户放行（账单读与 IAM 管
    权限分开授权，见 oci/iam_authz.py 的 ACTION_READ_BILLING）。
  - 不读私钥、不读 CF 凭据；OCI 认证由官方 OCI CLI 自己处理，
    CF 凭据由 clouds.cloudflare 模块自己从环境变量读。
  - 配置区在文件顶端，真实 OCID / IP 一律用占位符，绝不写进代码。
  - oci_instance_detail 只按字段白名单返回（id / 名称 / 形状 /
    状态 / 可用域 / 创建时间 / 规格 / 区域 / compartment），其余
    字段一律不返回；错误信息先脱敏（OCID / IP / Token 形态打码）
    再返回；单行请求长度上限 MAX_REQUEST_LINE_CHARS，超长直接
    按 Parse error 处理，不解析。
"""

import json
import os
import re
import sys

# Make the script import project modules (oci.* / clouds.*) from any working directory. 让脚本在任何工作目录下都能 import 项目内模块（oci.* / clouds.*）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ================= 配置区（改这里） =================
# MCP server name and version (returned to the client in initialize). MCP 服务器名与版本（initialize 返回给客户端）。
SERVER_NAME = "mbot"
SERVER_VERSION = "0.1.0"
# MCP protocol version (used for client negotiation; 2024-11-05 is a stable public version). MCP 协议版本（客户端协商用；2024-11-05 是稳定的公开版本）。
PROTOCOL_VERSION = "2024-11-05"
# Max length (chars) of a single stdio request line; longer lines are
# rejected as a parse error without being parsed. 单行请求长度上限
# （字符）；超长直接按 Parse error 处理，不解析。
MAX_REQUEST_LINE_CHARS = 262144
# Max length (chars) of a single string tool argument. 单个字符串
# 工具参数的长度上限。
MAX_ARGUMENT_CHARS = 4096
# oci_instance_detail 的返回字段白名单（其余字段一律不返回）。
INSTANCE_DETAIL_ALLOWED_FIELDS = (
    "id", "display-name", "shape", "lifecycle-state",
    "availability-domain", "time-created", "shape-config",
    "region", "compartment-id",
)
# Default OCI profile / region: environment variables win; the defaults are only examples and can be changed. 默认 OCI profile / region：优先读环境变量，默认值只是示例，可改。
# MBOT_OCI_PROFILE: a profile name in ~/.oci/config, e.g. DEFAULT / ACCOUNT2. MBOT_OCI_PROFILE：~/.oci/config 里的 profile 名，如 DEFAULT / ACCOUNT2。
DEFAULT_PROFILE = os.environ.get("MBOT_OCI_PROFILE", "DEFAULT")
# MBOT_OCI_REGION: e.g. ap-singapore-1 / us-sanjose-1 / us-chicago-1. MBOT_OCI_REGION：如 ap-singapore-1 / us-sanjose-1 / us-chicago-1。
DEFAULT_REGION = os.environ.get("MBOT_OCI_REGION", "ap-singapore-1")
# Default compartment OCID (the root compartment is the tenancy OCID; placeholder). 默认 compartment OCID（根 compartment 即 tenancy OCID，占位符）。
# Pass the real value via the MBOT_OCI_COMPARTMENT_ID environment variable or the compartment_id tool argument. 真实值用 MBOT_OCI_COMPARTMENT_ID 环境变量或工具参数 compartment_id 传入。
DEFAULT_COMPARTMENT_ID = os.environ.get(
    "MBOT_OCI_COMPARTMENT_ID", "ocid1.tenancy.oc1..xxxxxxxx")
# =====================================================

from oci import instance as oci_instance
from oci import quota as oci_quota_mod
from oci.client import OCIClient, OCIError
from oci.iam import get_profile_user_id
from oci.iam_authz import authorize_billing_read
from oci.iam_profile_binding import server_bound_profile
from oci.iam_roles import ROLES, resolve_actor_role

# A Cloudflare module import failure must not bring the whole server down; the two CF tools return a "module not ready" error in that case. Cloudflare 模块导入失败时不要让整个服务器起不来，CF 两个工具届时返回“模块未就绪”错误。
try:
    from clouds import cloudflare as cf_module
    from clouds.cloudflare import CloudflareError
except ImportError:  # pragma: no cover - 取决于 clouds.cloudflare 是否存在
    cf_module = None

    class CloudflareError(Exception):
        """clouds.cloudflare 未就绪时的占位异常（与真实类同名，便于统一捕获）。"""


# ---------------- 内部辅助 ----------------

def _server_profile():
    """服务端固定的 profile（v2.27.2 H2/M4）：调用方传的 profile
    参数一律忽略，身份只用这个值解析。默认是 MBOT_OCI_PROFILE；
    MBOT_IAM_PROFILE_ALLOWLIST 已设时取白名单限定的 profile。"""
    return server_bound_profile(DEFAULT_PROFILE)


def _server_actor_ocid():
    """服务端绑定 profile 正在用的 API 用户 OCID；解析不到返回 None。"""
    return get_profile_user_id(_server_profile())


def _allowlist(env_name, default_value):
    """读取逗号分隔白名单；未配置时只允许服务端默认值。"""
    raw = os.environ.get(env_name)
    if not raw:
        return {default_value}
    return {item.strip() for item in raw.split(",") if item.strip()}


def _validate_allowed(value, allowed, label):
    value = (value or "").strip()
    if not value:
        return None
    if value not in allowed:
        raise ValueError(f"{label} 不在 MCP 服务端白名单内：{value}")
    return value


def _authorize_mcp_resource_read():
    """实例查询类工具的角色校验（v2.27.2 M4）：调用方身份必须
    能确认（绑定 profile 解析得出 API 用户 OCID），且角色解析
    得出已知角色；身份不明时拒绝。实例列表/详情是只读查询，
    四种角色（super_admin / iam_admin / readonly / bot_api）
    都可以看——Bot API 用户的本职就是实例/卷/网络；未登记的
    调用方按只读处理（fail-closed，见 oci/iam_roles.py），
    仍可读，不可写（本模块本来就没有写工具）。
    拒绝时抛 ValueError（工具函数会把它转成 ok:false）。"""
    actor = _server_actor_ocid()
    if not actor:
        raise ValueError("无法确认调用方身份：服务端绑定 profile 未"
                         "配置 API 用户，MCP 工具已拒绝")
    role = resolve_actor_role(actor)
    if role not in ROLES:
        raise ValueError("调用方角色未知，MCP 工具已拒绝")
    return role


def _make_client(profile="", region=""):
    """构造 OCIClient：profile 一律用服务端固定值（调用方传的
    profile 参数直接忽略，见 _server_profile）；region 为空时
    用配置区默认值，非默认 region 必须命中服务端白名单。"""
    allowed_regions = _allowlist("MBOT_OCI_REGION_ALLOWLIST", DEFAULT_REGION)
    selected_region = _validate_allowed(
        region or DEFAULT_REGION, allowed_regions, "OCI 区域") or DEFAULT_REGION
    return OCIClient(profile=_server_profile(), region=selected_region)


def _resolve_compartment(compartment_id=""):
    """空 compartment_id 用配置区默认值；非默认 compartment 必须命中白名单。"""
    allowed_compartments = _allowlist(
        "MBOT_OCI_COMPARTMENT_ALLOWLIST", DEFAULT_COMPARTMENT_ID)
    selected = _validate_allowed(
        compartment_id or DEFAULT_COMPARTMENT_ID,
        allowed_compartments, "compartment")
    return selected or DEFAULT_COMPARTMENT_ID


def _unwrap(data):
    """OCI CLI 的 get/list 响应通常包一层 {"data": ...}，这里解包。"""
    if isinstance(data, dict) and "data" in data:
        return data["data"]
    return data


def _redact(text):
    """错误信息脱敏：OCID 只留后 4 位，IPv4 / IPv6 与 Token/密码键值打码。

    IPv6 覆盖完整 8 组形式与含 :: 的压缩形式（C-06，2026-01-07 审计
    跟进）。压缩形式要求含 ::，不匹配 "12:34:56" 这类时间写法。
    """
    if not text:
        return text
    text = re.sub(r"ocid1\.[A-Za-z0-9._\-]+",
                  lambda m: "ocid1.…%s" % m.group(0)[-4:], text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "203.0.113.x", text)
    # IPv6：完整 8 组形式与含 :: 的压缩形式写进同一条 alternation
    # 正则、一次替换——占位符 2001:db8::x 自身也含 ::，分开写多条
    # re.sub 会把刚换上的占位符再匹配一次。压缩形式要求含 ::，
    # 不匹配 "12:34:56" 这类时间写法；:: 前后至少要有一组十六进制，
    # 单独的 "::" 不匹配。
    text = re.sub(
        r"(?<![0-9A-Fa-f:])(?:"
        r"(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}"
        r"|(?:[0-9A-Fa-f]{1,4}:)*[0-9A-Fa-f]{0,4}"
        r"::(?:[0-9A-Fa-f]{1,4}:)*[0-9A-Fa-f]{1,4}"
        r"|(?:[0-9A-Fa-f]{1,4}:)+:"
        r")(?![0-9A-Fa-f:])",
        "2001:db8::x", text)
    text = re.sub(
        r"((?:token|api[_-]?key|password|passwd|secret|bearer)"
        r"\s*[:=]\s*[\"']?)([^\s\"',}\]]+)",
        r"\1[已脱敏]", text, flags=re.IGNORECASE)
    return text


def _check_arg_length(value, name):
    """字符串工具参数超长时抛 ValueError（不在错误里回显原值）。"""
    if isinstance(value, str) and len(value) > MAX_ARGUMENT_CHARS:
        raise ValueError(f"参数 {name} 过长（上限 {MAX_ARGUMENT_CHARS} 字符）")


def _error_result(error):
    """把异常转成工具错误返回；CloudflareError 带 .kind 时拼进消息。

    错误文本先脱敏（OCID / IP / Token 形态不外泄）。
    """
    kind = getattr(error, "kind", None)
    message = _redact(str(error))
    if kind:
        message = f"[{kind}] {message}"
    return {"ok": False, "error": message}


# ---------------- 工具函数（6 个，各自独立定义） ----------------

def oci_list_instances(profile="", region="", compartment_id=""):
    """列出 compartment 下的 OCI 实例（精简字段）。

    Args:
        profile: ~/.oci/config 里的 profile 名，空则用默认。
        region: 区域名，空则用默认。
        compartment_id: compartment OCID，空则用配置区默认值。

    返回 {"ok": true, "data": [{id, name, shape, state, created}, ...]}。
    注意：oci.instance.list_instances 只返回 id / display-name / shape /
    lifecycle-state / time-created 五个字段，没有 public_ip（拿公网 IP
    要再按实例查 VNIC，本工具不做额外调用）。
    """
    try:
        _check_arg_length(profile, "profile")
        _check_arg_length(region, "region")
        _check_arg_length(compartment_id, "compartment_id")
        _authorize_mcp_resource_read()
        cli = _make_client(profile, region)
        items = oci_instance.list_instances(
            cli, _resolve_compartment(compartment_id))
        return {"ok": True, "data": [
            {"id": item.get("id"),
             "name": item.get("display-name"),
             "shape": item.get("shape"),
             "state": item.get("lifecycle-state"),
             "created": item.get("time-created")}
            for item in (items or [])]}
    except (OCIError, ValueError) as e:
        return _error_result(e)


def oci_instance_detail(instance_id, profile=""):
    """查单个 OCI 实例的详情（只按字段白名单返回）。

    Args:
        instance_id: 实例 OCID（必填）。
        profile: ~/.oci/config 里的 profile 名，空则用默认。

    底层调 oci.instance.get_instance（instance.py 里真实的函数名，
    没有 get_instance_detail 这个名字）。返回只含白名单字段
    （INSTANCE_DETAIL_ALLOWED_FIELDS），其余字段一律不返回。
    """
    try:
        if not instance_id:
            raise ValueError("instance_id 不能为空")
        _check_arg_length(instance_id, "instance_id")
        _check_arg_length(profile, "profile")
        _authorize_mcp_resource_read()
        cli = _make_client(profile)
        detail = oci_instance.get_instance(cli, instance_id)
        data = _unwrap(detail)
        if not isinstance(data, dict):
            # C-04（2026-01-07 审计跟进）：非字典时不再原样返回（会绕过
            # 字段白名单），直接拒绝并返回固定错误。
            return _error_result(
                ValueError("实例详情返回格式异常：上游返回非字典"))
        return {"ok": True, "data": {
            key: data[key] for key in INSTANCE_DETAIL_ALLOWED_FIELDS
            if key in data}}
    except (OCIError, ValueError) as e:
        return _error_result(e)


def _authorize_billing(profile=""):
    """账单读授权（与 IAM 管权限分开，见模块 docstring 安全说明）。

    调用方是服务端绑定 profile 的 API 用户 OCID（调用方传的
    profile 参数直接忽略，v2.27.2 H2）；拒绝时抛 ValueError
    （工具函数会把它转成 ok:false）。受保护名单损坏/缺失且未开
    bootstrap 开关时按只读处理（fail-closed），账单读仍按角色
    矩阵放行只读用户、拒绝 Bot API 用户。
    """
    actor = _server_actor_ocid()
    authorize_billing_read(actor, profile=_server_profile())


def oci_quota(profile="", compartment_id=""):
    """查 Always Free 三项额度的用量明细（A1 / E2 / 启动盘）。

    Args:
        profile: ~/.oci/config 里的 profile 名，空则用默认。
        compartment_id: compartment OCID，空则用配置区默认值。

    返回三项原始用量（get_a1_usage / get_e2_usage /
    get_boot_volume_usage）；要 used/limit/remaining 汇总与 overall_ok
    请用 oci_free_tier_summary。
    授权：先过 authorize_billing_read（Bot API 角色拒绝；账单读
    与 IAM 管权限分开授权）。
    """
    try:
        _check_arg_length(profile, "profile")
        _check_arg_length(compartment_id, "compartment_id")
        _authorize_billing(profile)
        cli = _make_client(profile)
        compartment = _resolve_compartment(compartment_id)
        return {"ok": True, "data": {
            "a1": oci_quota_mod.get_a1_usage(cli, compartment),
            "e2": oci_quota_mod.get_e2_usage(cli, compartment),
            "boot_volume": oci_quota_mod.get_boot_volume_usage(cli, compartment),
        }}
    except (OCIError, ValueError) as e:
        return _error_result(e)


def oci_free_tier_summary(profile="", compartment_id=""):
    """查 Always Free 额度汇总（used/limit/remaining 与 overall_ok）。

    Args:
        profile: ~/.oci/config 里的 profile 名，空则用默认。
        compartment_id: compartment OCID，空则用配置区默认值。

    底层调 oci.quota.get_free_tier_summary。
    授权：先过 authorize_billing_read（Bot API 角色拒绝；账单读
    与 IAM 管权限分开授权）。
    """
    try:
        _check_arg_length(profile, "profile")
        _check_arg_length(compartment_id, "compartment_id")
        _authorize_billing(profile)
        cli = _make_client(profile)
        summary = oci_quota_mod.get_free_tier_summary(
            cli, _resolve_compartment(compartment_id))
        return {"ok": True, "data": summary}
    except (OCIError, ValueError) as e:
        return _error_result(e)


def cf_list_zones(name=""):
    """列出 Cloudflare 账号下的 Zone（可按域名过滤）。

    Args:
        name: 域名过滤（如 example.com），空则列出全部。

    底层调 clouds.cloudflare.get_client().list_zones(name=...)；
    clouds.cloudflare 模块未就绪时返回 ok:false。
    授权（v2.27.2 M4）：先过账单读授权（Bot API 角色拒绝；
    调用方身份用服务端绑定 profile 解析）。
    """
    if cf_module is None:
        return {"ok": False, "error": "Cloudflare 模块未就绪"}
    try:
        _check_arg_length(name, "name")
        _authorize_billing()
        zones = cf_module.get_client().list_zones(name=name or None)
        return {"ok": True, "data": zones}
    except (CloudflareError, ValueError) as e:
        return _error_result(e)


def cf_list_dns_records(zone_id, type=""):
    """列出指定 Zone 下的 DNS 记录（可按类型过滤）。

    Args:
        zone_id: Zone ID（必填）。
        type: 记录类型过滤，如 A / AAAA / CNAME，空则列出全部。

    底层调 clouds.cloudflare.get_client().list_dns_records(zone_id, type=...)；
    clouds.cloudflare 模块未就绪时返回 ok:false。
    授权（v2.27.2 M4）：先过账单读授权（Bot API 角色拒绝；
    调用方身份用服务端绑定 profile 解析）。
    """
    if cf_module is None:
        return {"ok": False, "error": "Cloudflare 模块未就绪"}
    try:
        if not zone_id:
            raise ValueError("zone_id 不能为空")
        _check_arg_length(zone_id, "zone_id")
        _check_arg_length(type, "type")
        _authorize_billing()
        records = cf_module.get_client().list_dns_records(
            zone_id, type=type or None)
        return {"ok": True, "data": records}
    except (CloudflareError, ValueError) as e:
        return _error_result(e)


# ---------------- 工具清单 ----------------

_TOOL_DEFS = [
    {
        "name": "oci_list_instances",
        "description": "列出 OCI compartment 下的实例（id/name/shape/state/created）。profile 由服务端固定，调用方传的 profile 参数会被忽略。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile": {"type": "string",
                            "description": "OCI profile 名（已废弃：由服务端固定，传了也会被忽略）"},
                "region": {"type": "string",
                           "description": "区域名，空则用默认"},
                "compartment_id": {"type": "string",
                                   "description": "compartment OCID，空则用配置区默认值"},
            },
        },
        "handler": oci_list_instances,
    },
    {
        "name": "oci_instance_detail",
        "description": "查单个 OCI 实例的完整详情。profile 由服务端固定，调用方传的 profile 参数会被忽略。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "instance_id": {"type": "string",
                                "description": "实例 OCID"},
                "profile": {"type": "string",
                            "description": "OCI profile 名（已废弃：由服务端固定，传了也会被忽略）"},
            },
            "required": ["instance_id"],
        },
        "handler": oci_instance_detail,
    },
    {
        "name": "oci_quota",
        "description": "查 Always Free 三项额度的用量明细（A1 / E2 / 启动盘）。profile 由服务端固定，调用方传的 profile 参数会被忽略。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile": {"type": "string",
                            "description": "OCI profile 名（已废弃：由服务端固定，传了也会被忽略）"},
                "compartment_id": {"type": "string",
                                   "description": "compartment OCID，空则用配置区默认值"},
            },
        },
        "handler": oci_quota,
    },
    {
        "name": "oci_free_tier_summary",
        "description": "查 Always Free 额度汇总（used/limit/remaining 与 overall_ok）。profile 由服务端固定，调用方传的 profile 参数会被忽略。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile": {"type": "string",
                            "description": "OCI profile 名（已废弃：由服务端固定，传了也会被忽略）"},
                "compartment_id": {"type": "string",
                                   "description": "compartment OCID，空则用配置区默认值"},
            },
        },
        "handler": oci_free_tier_summary,
    },
    {
        "name": "cf_list_zones",
        "description": "列出 Cloudflare 账号下的 Zone（可按域名过滤）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string",
                         "description": "域名过滤，空则列出全部"},
            },
        },
        "handler": cf_list_zones,
    },
    {
        "name": "cf_list_dns_records",
        "description": "列出指定 Zone 下的 DNS 记录（可按类型过滤）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string",
                            "description": "Zone ID"},
                "type": {"type": "string",
                         "description": "记录类型过滤，如 A / AAAA / CNAME，空则列出全部"},
            },
            "required": ["zone_id"],
        },
        "handler": cf_list_dns_records,
    },
]

_HANDLERS = {tool["name"]: tool["handler"] for tool in _TOOL_DEFS}


def get_tools():
    """返回工具清单（name/description/inputSchema），不启动服务。"""
    return [{"name": tool["name"],
             "description": tool["description"],
             "inputSchema": tool["inputSchema"]}
            for tool in _TOOL_DEFS]


# ---------------- JSON-RPC over stdio ----------------

class _JsonRpcError(Exception):
    """JSON-RPC 错误（带标准错误码）。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _result_response(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error_response(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


def _call_tool(params):
    """执行 tools/call，返回 MCP 规定的 content 结构。

    工具返回 ok:false 时置 isError=true（MCP 约定：工具级错误走
    isError，而不是 JSON-RPC 层错误）。
    """
    if not isinstance(params, dict):
        raise _JsonRpcError(-32602, "tools/call 的 params 必须是对象")
    name = params.get("name", "")
    handler = _HANDLERS.get(name)
    if handler is None:
        raise _JsonRpcError(-32602, f"Unknown tool: {name}")
    arguments = params.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise _JsonRpcError(-32602, "arguments 必须是对象")
    try:
        result = handler(**arguments)
    except TypeError as e:
        raise _JsonRpcError(-32602, f"Invalid params for {name}: {e}")
    return {
        "content": [{"type": "text",
                     "text": json.dumps(result, ensure_ascii=False)}],
        "isError": not result.get("ok", True),
    }


def handle_request(request):
    """处理一条 JSON-RPC 请求 dict，返回响应 dict；通知类请求返回 None。"""
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return _error_response(None, -32600, "Invalid Request")
    method = request.get("method", "")
    request_id = request.get("id")
    # C-05（2026-01-07 审计跟进）：method 不是字符串时 startswith 会抛
    # AttributeError，一路冒出 serve_stdio 杀死整个 MCP 进程；先校验
    # 类型，非法时按 -32600 Invalid Request 返回，不退出服务。
    if not isinstance(method, str):
        return _error_response(request_id, -32600, "Invalid Request")
    # Notifications (notifications/*) get no response. 通知（notifications/*）不回响应。
    if method.startswith("notifications/"):
        return None
    params = request.get("params") or {}
    try:
        if method == "initialize":
            return _result_response(request_id, {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME,
                               "version": SERVER_VERSION},
            })
        if method == "tools/list":
            return _result_response(request_id, {"tools": get_tools()})
        if method == "tools/call":
            return _result_response(request_id, _call_tool(params))
        raise _JsonRpcError(-32601, f"Method not found: {method}")
    except _JsonRpcError as e:
        return _error_response(request_id, e.code, e.message)
    except Exception as e:  # An unexpected error inside a tool: do not let the server crash. 工具内部未预料的异常：不让服务器崩掉。
        return _error_response(request_id, -32603,
                               f"Internal error: {_redact(str(e))}")


def serve_stdio(in_stream=None, out_stream=None):
    """stdio 循环：每行一条 JSON 请求，逐条处理并回写响应。

    in_stream/out_stream 可注入（测试用 StringIO 模拟）；默认用
    sys.stdin/sys.stdout。收到 EOF 时退出。
    """
    in_stream = in_stream if in_stream is not None else sys.stdin
    out_stream = out_stream if out_stream is not None else sys.stdout
    for line in in_stream:
        line = line.strip()
        if not line:
            continue
        if len(line) > MAX_REQUEST_LINE_CHARS:
            # Overlong single line: reject as a parse error without
            # parsing it (do not let one huge line exhaust memory).
            response = _error_response(
                None, -32700,
                f"Parse error: 请求单行超长（上限 "
                f"{MAX_REQUEST_LINE_CHARS} 字符）")
            out_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
            out_stream.flush()
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            response = _error_response(None, -32700, "Parse error")
        else:
            response = handle_request(request)
        if response is None:
            continue
        out_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
        out_stream.flush()


def main():
    """入口：stdio 模式运行。"""
    serve_stdio()


if __name__ == "__main__":
    main()
