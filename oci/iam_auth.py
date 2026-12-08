#!/usr/bin/env python3
"""IAM 调用方身份与 OCI profile 能力识别（共享底层，不依赖 oci.iam）。

本模块是 oci/iam_authz.py 与 oci/iam.py 的共同底层，专门收敛两处
重复逻辑，避免三个文件各写一份：

  1. resolve_actor_ocid(profile)：从 OCI 配置文件读某 profile 的
     API 用户 OCID（以前 oci/iam.py 的 get_profile_user_id 与
     oci/iam_authz.py 各写一份，行为稍有出入；现在只留这一份，
     两处都调它，oci/iam_authz.py 只做 re-export 兼容旧 import）。
  2. detect_profile_capability()：按 OCI 实际返回判断当前 profile
     到底有多大权限——M_Bot 不能再假设 web 的 profile 是管理员。
     以后 web 里的 Oracle 账号会换成低权限账号（不是管理员 API
     用户），IAM 管理、建高级管理员、改 Policy 等操作在权限不足
     时必须返回明确中文错误（说明需要管理员 profile），不要静默
     失败、不要把 OCI 原始错误全文透给前端。

能力识别方法（按 OCI 返回的权限 / 组成员判断）：
  - 调用方 OCID 在受保护名单里 -> 管理员 profile（M_Bot 侧事实）。
  - 受保护名单损坏 / 缺失且未开 bootstrap 开关
    （MBOT_PROTECTED_ADMINS_BOOTSTRAP=1）-> 按低权处理
    （fail-closed，v2.27.2 H1）；开关开了且名单缺失/为空时才
    按管理员 profile 处理（一次性引导，首次登记后自动关闭）。
    低权账号正式启用前必须先登记受保护名单，否则没有 bootstrap
    开关时连管理员操作都会被拒绝。
  - 否则做两次真实 OCI 探测（SDK 直调，失败本身就是信号）：
      * sdk_list_users(tenancy)：成功 -> 能管用户（manage users
        或 Administrators）；被 OCI 拒绝 -> 不能管用户。
      * sdk_list_groups(tenancy) + 各组 sdk_list_group_users：
        成功且调用方在 Administrators 组里 -> 管理员 profile；
        在 MBOT_User_Managers 组里 -> 能管普通用户；
        在 MBOT_Billing_Readers 组里 -> 能读账单。
  - 任何探测失败 / 查不到调用方身份 -> 按低权处理（fail-closed）：
    is_admin_profile / can_manage_users / can_read_billing 全为
    False，capability_known 为 False，调用方按“权限不足”拒绝，
    而不是放行后再让 OCI 报错。

能力与 M_Bot 角色是两层不同的东西，不要混用：
  - 角色（oci/iam_roles.py）：M_Bot 服务端登记的“这个人被允许做
    什么”，管的是 M_Bot 入口（Web / Bot / MCP）。
  - 能力（本模块）：OCI 侧真实给这个 API 用户的权限，管的是
    “OCI 会不会真的放行”。两者都要通过，操作才能做：角色允许
    但 profile 是低权账号 -> 拒绝并提示换管理员 profile；角色
    不允许但 profile 是管理员 -> 同样拒绝（防管理员 profile 被
    低权角色借用）。

日志与返回里绝不出现完整 OCID，只留末 4 位。
"""

import configparser
import logging

from oci.client import resolve_oci_config_path
from oci.iam_roles import (
    ROLE_READONLY,
    resolve_actor_role,
)
from oci.protected_admins import short_ocid

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# 低权组名（与 oci/iam.py 的 LOW_PRIV_* 常量一致；改名时两边同步改）。
LOW_PRIV_BILLING_GROUP_NAME = "MBOT_Billing_Readers"
LOW_PRIV_USER_MANAGER_GROUP_NAME = "MBOT_User_Managers"
# OCI 默认管理员组名。
ADMIN_GROUP_NAME = "Administrators"
# 权限不足时的统一中文提示（Web / Bot / MCP 三端共用同一句话，
# 前端据此隐藏或禁用需管理员权限的入口，后端同样拒绝）。
ADMIN_PROFILE_REQUIRED_TEXT = (
    "当前 Oracle 账号权限不足：该操作需要管理员 profile"
    "（Administrators 组成员，或受保护的高级管理员账号），"
    "当前账号为低权账号。请切换到管理员账号的 profile 后再试，"
    "或请高级管理员操作。")
MANAGE_USERS_PROFILE_REQUIRED_TEXT = (
    "当前 Oracle 账号权限不足：该操作需要有管理 IAM 用户权限的"
    "账号（Administrators 组，或 MBOT_User_Managers 组成员），"
    "当前账号没有管理用户的权限。请切换到有权限的账号的 profile"
    "后再试，或请高级管理员操作。")
# =====================================================


class InsufficientAdminProfileError(ValueError):
    """当前 OCI profile 不是管理员 profile（低权账号），拒绝管理员操作。

    继承 ValueError：web 路由现有的 except ValueError 分支会把它
    映射成 400 / 友好提示。消息里只写“需要管理员 profile”，不贴
    OCI 原始错误全文、不贴完整 OCID。
    """


def resolve_actor_ocid(profile=None):
    """从 OCI 配置文件读某 profile 的 API 用户 OCID（只读 user 字段）。

    读不到时返回 None（调用方身份不明，授权层按 fail closed 处理）。
    与 oci/iam.get_profile_user_id 同款逻辑；本模块是唯一实现，
    oci/iam_authz.py 与 oci/iam.py 都应调它（防循环依赖：本模块
    不 import oci.iam / oci.iam_authz）。

    注意 configparser 的坑：OCI 配置文件有 [DEFAULT] 段，
    configparser 默认把 DEFAULT 当特殊段处理，必须用
    default_section="__oci_no_defaults__" 才能正常读。
    """
    if not profile:
        return None
    path = resolve_oci_config_path()
    parser = configparser.ConfigParser(
        default_section="__oci_no_defaults__", interpolation=None)
    try:
        if not parser.read(path):
            return None
        value = parser.get(profile, "user")
    except (OSError, configparser.Error):
        return None
    return value.strip() or None


class ProfileCapability:
    """某 OCI profile 的能力快照（一次探测的结果，可直接进 API 响应）。

    字段：
      caller_ocid：当前 profile 的 API 用户 OCID（可能为 None）。
      role：M_Bot 角色（super_admin / iam_admin / readonly / bot_api）。
      is_admin_profile：是不是管理员 profile（受保护名单成员，或
        Administrators 组成员，或引导期）。
      can_manage_users：能不能管普通用户（在 Administrators /
        MBOT_User_Managers 组里；v2.27.2 L14 收紧：list_users
        探测成功只证明可读，不再直接给 can_manage_users，见
        can_list_users）。
      can_list_users：list_users 探测是否成功（只证明可读，
        不能据此推断能管用户；L14 新增字段）。
      can_read_billing：能不能读账单（管理员，或在
        MBOT_Billing_Readers 组里，或角色为 iam_admin / readonly
        且具备读权限的 profile——见 detect 说明）。
      can_manage_admins：能不能新建高级管理员 / 改 Policy /
        管受保护名单（等同 is_admin_profile）。
      capability_known：探测是否得出可信结论；False 表示查不到
        调用方身份或探测本身不可用，此时全部能力按 False 处理。
      source：结论来源（protected_list / bootstrap / admin_group /
        probes / unknown / protected_list_unavailable），供日志与排障用。
      groups：探测到的调用方所在组名（去重排序；探测失败时为空）。
    """

    def __init__(self, caller_ocid=None, role=ROLE_READONLY,
                 is_admin_profile=False, can_manage_users=False,
                 can_list_users=False,
                 can_read_billing=False, capability_known=False,
                 source="unknown", groups=()):
        self.caller_ocid = caller_ocid
        self.role = role
        self.is_admin_profile = bool(is_admin_profile)
        self.can_manage_users = bool(can_manage_users)
        self.can_list_users = bool(can_list_users)
        self.can_read_billing = bool(can_read_billing)
        self.can_manage_admins = bool(is_admin_profile)
        self.capability_known = bool(capability_known)
        self.source = source
        self.groups = sorted(set(groups or []))

    def to_dict(self):
        """进 API 响应的字典：完整 OCID 不出，只留末 4 位。"""
        return {
            "caller_ocid_suffix":
                short_ocid(self.caller_ocid)[1:]
                if self.caller_ocid else "",
            "role": self.role,
            "is_admin_profile": self.is_admin_profile,
            "can_manage_users": self.can_manage_users,
            "can_list_users": self.can_list_users,
            "can_read_billing": self.can_read_billing,
            "can_manage_admins": self.can_manage_admins,
            "capability_known": self.capability_known,
            "source": self.source,
            "groups": list(self.groups),
        }

    def __repr__(self):  # pragma: no cover - 排障用
        return ("ProfileCapability(role=%r, admin=%s, manage_users=%s, "
                "list_users=%s, billing=%s, known=%s, source=%r)"
                % (self.role, self.is_admin_profile,
                   self.can_manage_users, self.can_list_users,
                   self.can_read_billing,
                   self.capability_known, self.source))


def _probe_list_users(cli, tenancy_id):
    """探测能不能列用户：返回 True / False（任何异常都算 False）。

    list_users 成功说明调用方至少有读用户 / 管用户的权限；
    OCI 拒绝（NotAuthorized 等）说明没有。异常只记 debug，不抛。
    """
    try:
        result = cli.sdk_list_users(tenancy_id)
    except Exception as exc:  # noqa: BLE001 - 探测失败本身就是信号
        logger.debug("能力探测 list_users 被拒/失败：%s",
                     type(exc).__name__)
        return False
    return isinstance(result, list)


def _probe_caller_groups(cli, tenancy_id, caller_ocid):
    """探测调用方所在组：返回组名列表（探测失败返回空列表）。

    先 list_groups，再逐组 list_group_users 找调用方。低权账号
    通常连 list_groups 都调不动（需要管组的权限），此时返回 []，
    调用方按“不在任何组”处理（fail-closed：不是管理员）。
    """
    try:
        groups = cli.sdk_list_groups(tenancy_id)
    except Exception as exc:  # noqa: BLE001 - 探测失败本身就是信号
        logger.debug("能力探测 list_groups 被拒/失败：%s",
                     type(exc).__name__)
        return []
    if not isinstance(groups, list):
        return []
    member_of = []
    for group in groups:
        if not isinstance(group, dict):
            continue
        group_id = group.get("id")
        group_name = group.get("name")
        if not group_id or not group_name:
            continue
        try:
            members = cli.sdk_list_group_users(tenancy_id, group_id)
        except Exception:  # noqa: BLE001 - 单组查不到按不在该组处理
            continue
        if not isinstance(members, list):
            continue
        for member in members:
            if (isinstance(member, dict)
                    and member.get("user-id") == caller_ocid):
                member_of.append(group_name)
                break
    return sorted(set(member_of))


def detect_profile_capability(cli, tenancy_id, caller_ocid=None,
                              profile=None, protected_ocids=None,
                              roles=None, allow_empty_bootstrap=False):
    """识别某 OCI profile 的能力（按 OCI 返回的权限/组成员判断）。

    参数：
      cli：OCIClient（或具 sdk_list_users / sdk_list_groups /
        sdk_list_group_users 的兼容对象）；传 None 时无法探测，
        直接按“未知调用方”返回低权快照。
      tenancy_id：租户 OCID（探测 list 的 compartment 参数）。
      caller_ocid：调用方 API 用户 OCID；不传时按 profile 从 OCI
        配置文件解析；仍解析不到 -> 低权快照（fail-closed）。
      protected_ocids / roles：测试或“一次请求只读一次盘”的调用方
        可传显式值；None 时现读磁盘。显式传空名单时默认
        fail-closed（不再视为引导期）；测试注入须显式传
        allow_empty_bootstrap=True，生产调用绝不传。
    返回 ProfileCapability。绝不抛异常：探测里任何一步失败都
    落到低权快照（fail-closed），调用方据此拒绝管理员操作。
    """
    actor = caller_ocid
    if (not isinstance(actor, str)) or not actor.strip():
        actor = resolve_actor_ocid(profile)
    actor = actor.strip() if isinstance(actor, str) else None
    if protected_ocids is not None:
        # 调用方显式传入名单状态：显式空集默认 fail-closed（与
        # 损坏名单同等），只有测试注入哨兵才沿用旧语义（空名单 =
        # 引导期）。
        ocids = protected_ocids
        role = resolve_actor_role(
            actor, ocids, roles,
            allow_empty_bootstrap=allow_empty_bootstrap)
        bootstrap_allowed = not ocids and allow_empty_bootstrap
        list_corrupt = False
    else:
        from oci.protected_admins import (
            LIST_STATUS_CORRUPT,
            is_protected_list_bootstrap_allowed,
            load_protected_admins_with_status,
        )
        ocids, list_status = load_protected_admins_with_status()
        list_corrupt = list_status == LIST_STATUS_CORRUPT
        role = resolve_actor_role(actor, None, roles)
        bootstrap_allowed = (
            not list_corrupt and not ocids
            and is_protected_list_bootstrap_allowed())
    if actor is None:
        logger.warning("能力识别：无法确认当前 profile 的 API 用户身份，"
                       "按低权账号处理")
        return ProfileCapability(caller_ocid=None, role=role,
                                 capability_known=False,
                                 source="unknown")
    if list_corrupt:
        logger.error("能力识别：受保护名单损坏，调用方 …%s 按低权账号"
                     "处理（fail-closed）", short_ocid(actor)[1:])
        return ProfileCapability(caller_ocid=actor, role=role,
                                 capability_known=False,
                                 source="protected_list_unavailable")
    if not ocids:
        if not bootstrap_allowed:
            # 名单缺失/为空且未开 bootstrap 开关：fail-closed，绝不
            # 再默认按管理员 profile 处理（v2.27.2 H1）。
            logger.warning("能力识别：受保护名单为空/缺失且未开 "
                           "bootstrap 开关，调用方 …%s 按低权账号处理"
                           "（fail-closed）", short_ocid(actor)[1:])
            return ProfileCapability(caller_ocid=actor, role=role,
                                     capability_known=False,
                                     source="protected_list_unavailable")
        # 显式一次性 bootstrap：名单缺失/为空且开关开了，才暂按
        # 管理员 profile 处理；首次登记后名单非空即自动关闭。
        logger.warning("能力识别：bootstrap 判定通过，调用方 …%s "
                       "暂按管理员 profile 处理；请尽快登记受保护名单",
                       short_ocid(actor)[1:])
        return ProfileCapability(caller_ocid=actor, role=role,
                                 is_admin_profile=True,
                                 can_manage_users=True,
                                 can_list_users=True,
                                 can_read_billing=True,
                                 capability_known=True,
                                 source="bootstrap")
    if actor in ocids:
        return ProfileCapability(caller_ocid=actor, role=role,
                                 is_admin_profile=True,
                                 can_manage_users=True,
                                 can_list_users=True,
                                 can_read_billing=True,
                                 capability_known=True,
                                 source="protected_list")
    if cli is None or not tenancy_id:
        logger.warning("能力识别：无可用 OCI 客户端/租户，调用方 …%s "
                       "按低权账号处理", short_ocid(actor)[1:])
        return ProfileCapability(caller_ocid=actor, role=role,
                                 capability_known=False,
                                 source="unknown")
    can_list_users = _probe_list_users(cli, tenancy_id)
    groups = _probe_caller_groups(cli, tenancy_id, actor)
    is_admin = ADMIN_GROUP_NAME in groups
    # L14 收紧：list_users 成功只证明“能读用户列表”，不能据此
    # 推断“能管用户”（读权限与 manage users 是两档 OCI 权限，
    # 只读账单账号也可能列得出用户）。can_manage_users 只认两
    # 个确定信号：Administrators 组成员，或 MBOT_User_Managers
    # 组成员；list 成功只记 can_list_users。
    can_manage = bool(is_admin
                      or LOW_PRIV_USER_MANAGER_GROUP_NAME in groups)
    # 读账单：管理员一定能读；在账单只读组里能读；M_Bot 角色为
    # iam_admin / readonly 的调用方，其 profile 按“账单只读或
    # 管用户”的低权账号建（见 create_low_privilege_user），
    # 且 list_users 探测成功说明 profile 至少有读权限——但读账单
    # 需要 read usage-report，不能从 list_users 成功推断，所以
    # 这里只认管理员与账单只读组两种确定信号；其他情况按不能读
    # 处理，账单接口会再由 OCI 实际校验并翻译错误。
    can_billing = bool(is_admin
                       or LOW_PRIV_BILLING_GROUP_NAME in groups)
    return ProfileCapability(
        caller_ocid=actor, role=role,
        is_admin_profile=is_admin, can_manage_users=can_manage,
        can_list_users=can_list_users,
        can_read_billing=can_billing, capability_known=True,
        source="admin_group" if is_admin else "probes",
        groups=groups)


def require_admin_profile_capability(capability):
    """能力不足做管理员操作时抛 InsufficientAdminProfileError。"""
    if capability is not None and capability.is_admin_profile:
        return
    raise InsufficientAdminProfileError(ADMIN_PROFILE_REQUIRED_TEXT)


def require_manage_users_capability(capability):
    """能力不足做用户管理操作时抛 InsufficientAdminProfileError。"""
    if capability is not None and capability.can_manage_users:
        return
    raise InsufficientAdminProfileError(
        MANAGE_USERS_PROFILE_REQUIRED_TEXT)


def is_oci_authz_failure_text(text):
    """判断一段 OCI 错误文本是不是权限不足（供入口层翻译错误用）。

    命中时入口层应返回 ADMIN_PROFILE_REQUIRED_TEXT（明确中文），
    而不是把 OCI 原始错误全文透给前端。
    """
    if not text:
        return False
    lowered = str(text).lower()
    return ("notauthorizedornotfound" in lowered
            or "not authorized" in lowered
            or "authorization failed" in lowered
            or "not authorised" in lowered)
