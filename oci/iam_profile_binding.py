#!/usr/bin/env python3
"""服务端绑定的 OCI profile（H2 修复，v2.27.2）。

问题：调用方身份（API 用户 OCID）绝不能取自请求 query/body 里的
profile 字符串——客户端自选 profile 就等于自选身份，低权账号
传一个管理员 profile 就能冒充管理员。

规则（本模块是 Web / Bot / MCP 三端共用的唯一实现）：
  - 身份绑定 profile：服务端算出的单一默认 profile
    （web/tgbot 的 effective_default_profile 结果），或环境变量
    MBOT_IAM_PROFILE_ALLOWLIST 白名单限定的第一个 profile。
    _caller_ocid 一律用这个绑定值解析，请求里传的 profile 对
    身份解析没有任何影响。
  - 数据 profile：请求里传的 profile 只用于选择要操作的账号
    数据，且必须在白名单内，否则拒绝（Web 返回 403）：
      * MBOT_IAM_PROFILE_ALLOWLIST 已设 -> 只允许白名单里的；
      * 未设 -> 只允许服务端已配置的 profile（config.PROFILES
        的键），配置文件里没有的 profile 一律拒绝。
  - Bot 端：set_current_profile 同样只允许白名单内的 profile
    （见 tgbot/services.py）。
  - MCP：6 个工具的 profile 由服务端固定（见 mcp_server.py），
    调用方传的 profile 参数直接忽略。
"""

import os

# profile 白名单环境变量：逗号分隔，如
# MBOT_IAM_PROFILE_ALLOWLIST=API_USER_SG,API_USER_SJ。
# 未设时白名单为空（不限制数据 profile 的选择范围，只认已配置
# 的 profile；身份绑定仍走服务端默认 profile）。
PROFILE_ALLOWLIST_ENV_VAR = "MBOT_IAM_PROFILE_ALLOWLIST"


def parse_profile_allowlist(value=None):
    """解析白名单：返回 tuple（未设/为空时返回 None）。

    value 传 None 时读环境变量；显式传 "" 也表示未设。
    """
    raw = os.environ.get(PROFILE_ALLOWLIST_ENV_VAR, "") \
        if value is None else value
    if not isinstance(raw, str):
        return None
    items = tuple(item.strip() for item in raw.split(",") if item.strip())
    return items or None


def server_bound_profile(default_profile=None, allowlist=None):
    """身份绑定用的 profile：白名单已设时取白名单首个（默认在
    白名单里时优先用默认），否则用服务端默认 profile。

    default_profile 由调用方传入各自的 effective_default_profile
    结果（web 用 web.config.DEFAULT_PROFILE，Bot 用
    tgbot.config.DEFAULT_PROFILE，MCP 用 MBOT_OCI_PROFILE）。
    """
    allowed = (parse_profile_allowlist() if allowlist is None
               else allowlist)
    if allowed:
        if default_profile and default_profile in allowed:
            return default_profile
        return allowed[0]
    return default_profile or ""


def is_profile_allowed(profile, configured_profiles=None, allowlist=None):
    """数据 profile 是否在白名单内（空字符串视为“未指定”，由
    调用方回落到绑定 profile，不由这里拒绝）。"""
    if not profile:
        return True
    allowed = (parse_profile_allowlist() if allowlist is None
               else allowlist)
    if allowed is not None:
        return profile in allowed
    if configured_profiles is not None:
        return profile in configured_profiles
    return True


def resolve_data_profile(requested, default_profile=None,
                         configured_profiles=None, allowlist=None):
    """把请求里的 profile 解析成数据操作用的 profile。

    返回 (profile, error)：error 为 None 时可用；否则为中文拒绝
    理由（调用方据此返回 403）。未指定时回落到绑定 profile。
    """
    bound = server_bound_profile(default_profile, allowlist)
    if not requested:
        return bound, None
    requested = requested.strip()
    if not is_profile_allowed(requested, configured_profiles, allowlist):
        return None, ("账号 %s 不在服务端允许的账号白名单内，"
                      "请使用面板配置的账号。" % requested)
    return requested, None
