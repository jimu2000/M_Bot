#!/usr/bin/env python3
"""IAM 统一授权——所有 IAM 写操作（及受保护目标的读操作）的唯一入口。

Web API、Telegram 回调、确认处理在调 oci.iam / oci.email 之前，
都要先调 authorize_iam_action()；oci/iam.py 里的核心函数内部也
用它做第二道校验（直接调函数绕不过入口层）。

函数签名（任务指定）：
    authorize_iam_action(actor, action, target_user_id, profile)
      - actor：调用方 OCID（当前 profile 正在用的 API 用户）；
        传 None 时按 profile 从 OCI 配置文件里解析，解析不到
        则按“未知调用方”处理。
      - action：动作名，见 ACTIONS。
      - target_user_id：目标用户 OCID（新建用户类动作传 None）。
      - profile：OCI profile 名（只用于解析 actor，可不传）。
    返回解析出的调用方角色（字符串）；拒绝时抛异常。

拒绝分两种（都是 ValueError 子类，现有 except ValueError 分支
会把它映射成 400 / 友好提示）：
  - ProtectedAdminError：目标是受保护的高级管理员（绝对保护，
    与角色无关——即使超级管理员也不能通过 M_Bot 改另一个受保护
    账号；读操作除外，见下）。
  - IamAuthorizationError：角色无权做该动作，或调用方身份不明。

授权矩阵（角色定义见 oci/iam_roles.py）：
  - super_admin：除“改受保护账号”外全部允许。
  - iam_admin：建/改/删普通用户、重置普通用户密码、增删普通用户
    的 API Key / SMTP 凭据 / MFA、把普通用户加进非管理员组、
    看用户/看 Key；不能建管理员、建低权用户、建 Bot 用户、改组
    成管理员组、管 Policy、管受保护名单、管角色。
  - readonly：只能看用户列表、看单个用户、看非受保护账号的 Key；
    无任何 IAM 写操作。
  - bot_api：任何 IAM 动作都不许（包括看列表）。
  - 未知动作：一律拒绝（fail closed）。
  - 读操作（view_user / list_api_keys）对受保护目标：只有
    super_admin 可见；其他角色拒绝。
  - 名单为空（引导期）时调用方视为 super_admin（与
    caller_may_manage_admins 一致），否则第一个管理员建不出来。
    v2.27.2 H1：这个“引导期”只在显式 bootstrap 开关
    MBOT_PROTECTED_ADMINS_BOOTSTRAP=1 且名单缺失/为空时成立；
    名单损坏、或缺失/为空但开关没开时，调用方按只读处理
    （fail-closed）。

注意：本模块不 import oci.iam（oci/iam.py 要 import 本模块做
第二道校验，import 会成环）；解析 profile 的 API 用户时调
oci/iam_auth.resolve_actor_ocid（唯一实现，本模块 re-export）。
"""

import logging

from oci import _rust

from oci.client import resolve_oci_config_path  # noqa: F401  (兼容旧 import)
from oci.iam_auth import resolve_actor_ocid  # noqa: F401  (唯一实现，见 oci/iam_auth.py；此处 re-export 供旧调用方 import)
from oci.iam_roles import (
    ROLE_BOT_API,
    ROLE_IAM_ADMIN,
    ROLE_READONLY,
    ROLE_SUPER_ADMIN,
    resolve_actor_role,
)
from oci.protected_admins import (
    ProtectedAdminError,
    is_protected_admin,
    load_protected_admin_ocids,
    short_ocid,
)

logger = logging.getLogger(__name__)

# ================= 动作表 =================
# 写目标用户的动作（target_user_id 必填）；新建类动作 target 传 None。
ACTION_CREATE_USER = "create_user"
ACTION_CREATE_ADMIN = "create_admin"
ACTION_CREATE_LOW_PRIV_USER = "create_low_priv_user"
ACTION_CREATE_BOT_USER = "create_bot_user"
ACTION_UPDATE_USER = "update_user"
ACTION_DELETE_USER = "delete_user"
ACTION_RESET_PASSWORD = "reset_password"
ACTION_CREATE_API_KEY = "create_api_key"
ACTION_UPLOAD_API_KEY = "upload_api_key"
ACTION_DELETE_API_KEY = "delete_api_key"
ACTION_CREATE_SMTP_CREDENTIAL = "create_smtp_credential"
ACTION_DELETE_MFA = "delete_mfa"
ACTION_ADD_TO_GROUP = "add_to_group"
ACTION_REMOVE_FROM_GROUP = "remove_from_group"
ACTION_DELETE_POLICY = "delete_policy"
ACTION_DELETE_GROUP = "delete_group"
ACTION_MANAGE_POLICY = "manage_policy"
# 读动作。
ACTION_LIST_USERS = "list_users"
ACTION_VIEW_USER = "view_user"
ACTION_LIST_API_KEYS = "list_api_keys"
# 账单读（与 IAM 管权限分开授权，见任务 7）：
#   - 读账单只认 read usage-report 这一档，不含任何用户管理；
#   - super_admin / iam_admin / readonly 都可以读（低权账单只读
#     用户就是为这个建的），bot_api 不可以（Bot API 用户只做
#     实例/卷/网络，连账单也不许看）；
#   - 管用户（create/update/delete/reset/key/group）一律不含
#     读账单的授权反向推断：能管用户不等于能读账单（两组 Policy
#     分开配，见 oci/iam.py 的 billing_read_policy_statements /
#     user_manager_policy_statements 与 docs/low-priv-policy.md）。
ACTION_READ_BILLING = "read_billing"
# 名单 / 角色管理（target 传 None）。
ACTION_MANAGE_PROTECTED_LIST = "manage_protected_list"
ACTION_MANAGE_ROLES = "manage_roles"

ACTIONS = frozenset({
    ACTION_CREATE_USER, ACTION_CREATE_ADMIN, ACTION_CREATE_LOW_PRIV_USER,
    ACTION_CREATE_BOT_USER, ACTION_UPDATE_USER, ACTION_DELETE_USER,
    ACTION_RESET_PASSWORD, ACTION_CREATE_API_KEY, ACTION_UPLOAD_API_KEY,
    ACTION_DELETE_API_KEY, ACTION_CREATE_SMTP_CREDENTIAL, ACTION_DELETE_MFA,
    ACTION_ADD_TO_GROUP, ACTION_REMOVE_FROM_GROUP, ACTION_DELETE_POLICY,
    ACTION_DELETE_GROUP, ACTION_MANAGE_POLICY, ACTION_LIST_USERS,
    ACTION_VIEW_USER, ACTION_LIST_API_KEYS, ACTION_READ_BILLING,
    ACTION_MANAGE_PROTECTED_LIST,
    ACTION_MANAGE_ROLES,
})

# 读动作（对受保护目标：只有 super_admin 可见；read_billing 没有
# 目标用户，不进目标保护分支，只走角色矩阵）。
_READ_ACTIONS = frozenset({
    ACTION_LIST_USERS, ACTION_VIEW_USER, ACTION_LIST_API_KEYS,
})

# 各角色允许的动作（super_admin 不在此表里：除改受保护账号外全允许）。
_ROLE_ALLOWED_ACTIONS = {
    ROLE_IAM_ADMIN: frozenset({
        ACTION_CREATE_USER, ACTION_UPDATE_USER, ACTION_DELETE_USER,
        ACTION_RESET_PASSWORD, ACTION_CREATE_API_KEY, ACTION_UPLOAD_API_KEY,
        ACTION_DELETE_API_KEY, ACTION_CREATE_SMTP_CREDENTIAL,
        ACTION_DELETE_MFA, ACTION_ADD_TO_GROUP, ACTION_REMOVE_FROM_GROUP,
        ACTION_LIST_USERS, ACTION_VIEW_USER, ACTION_LIST_API_KEYS,
        ACTION_READ_BILLING,
    }),
    ROLE_READONLY: frozenset({
        ACTION_LIST_USERS, ACTION_VIEW_USER, ACTION_LIST_API_KEYS,
        ACTION_READ_BILLING,
    }),
    ROLE_BOT_API: frozenset(),
}

_ACTION_LABELS = {
    ACTION_CREATE_USER: "新建普通用户",
    ACTION_CREATE_ADMIN: "新建高级管理员",
    ACTION_CREATE_LOW_PRIV_USER: "新建低权用户",
    ACTION_CREATE_BOT_USER: "新建 Bot API 用户",
    ACTION_UPDATE_USER: "修改用户（描述/邮箱）",
    ACTION_DELETE_USER: "删除用户",
    ACTION_RESET_PASSWORD: "重置控制台密码",
    ACTION_CREATE_API_KEY: "新增 API Key",
    ACTION_UPLOAD_API_KEY: "上传 API Key",
    ACTION_DELETE_API_KEY: "删除 API Key",
    ACTION_CREATE_SMTP_CREDENTIAL: "新建 SMTP 凭据",
    ACTION_DELETE_MFA: "删除 MFA 设备",
    ACTION_ADD_TO_GROUP: "把用户加进组",
    ACTION_REMOVE_FROM_GROUP: "把用户移出组",
    ACTION_DELETE_POLICY: "删除 IAM Policy",
    ACTION_DELETE_GROUP: "删除 IAM 组",
    ACTION_MANAGE_POLICY: "管理 IAM Policy",
    ACTION_LIST_USERS: "列出 IAM 用户",
    ACTION_VIEW_USER: "查看用户详情",
    ACTION_LIST_API_KEYS: "列出 API Key",
    ACTION_READ_BILLING: "读取账单/用量",
    ACTION_MANAGE_PROTECTED_LIST: "管理受保护名单",
    ACTION_MANAGE_ROLES: "管理 IAM 角色",
}
# =====================================================


class IamAuthorizationError(ValueError):
    """调用方角色无权执行该 IAM 动作（或调用方身份不明）。"""


def authorize_billing_read(actor, profile=None, protected_ocids=None,
                         roles=None, allow_empty_bootstrap=False):
    """账单读授权（与 IAM 管权限分开授权，任务 7）。

    允许：super_admin / iam_admin / readonly；拒绝：bot_api 与
    未知调用方。返回调用方角色；拒绝时抛 IamAuthorizationError。
    注意：这里只管 M_Bot 角色层；OCI 侧还要 profile 真的有
    read usage-report 权限（见 oci/iam_auth.detect_profile_capability
    的 can_read_billing），两层都要过。
    """
    return authorize_iam_action(actor, ACTION_READ_BILLING, None,
                                profile=profile,
                                protected_ocids=protected_ocids,
                                roles=roles,
                                allow_empty_bootstrap=allow_empty_bootstrap)


def authorize_iam_action(actor, action, target_user_id=None, profile=None,
                         group_name=None, is_admin_group=False,
                         protected_ocids=None, roles=None,
                         allow_empty_bootstrap=False):
    """IAM 统一授权：允许时返回调用方角色，拒绝时抛异常。

    参数：
      actor：调用方 OCID；None 时按 profile 解析，仍解析不到
        则视为未知调用方（名单非空时拒绝，名单为空时按引导期放行）。
      action：ACTIONS 里的动作名；未知动作一律拒绝。
      target_user_id：目标用户 OCID；新建类动作传 None。
      group_name / is_admin_group：add_to_group 时的目标组信息；
        目标组是 Administrators 时只有 super_admin 可以加人。
      protected_ocids / roles：测试或“一次请求只读一次盘”的调用方
        可传显式值；None 时现读磁盘。显式传空名单时默认
        fail-closed（见 resolve_actor_role）；测试注入须显式传
        allow_empty_bootstrap=True，生产调用绝不传。
    """
    if action not in ACTIONS:
        raise IamAuthorizationError("未知 IAM 动作：%s，已拒绝" % (action,))
    if protected_ocids is not None:
        # 调用方显式传入名单状态：目标保护用这份名单，角色解析
        # 也用它；显式空集默认 fail-closed（见 resolve_actor_role），
        # 只有 allow_empty_bootstrap=True（测试注入专用）才放行。
        ocids = protected_ocids
        role_ocids = protected_ocids
    else:
        # 生产路径：目标保护用读盘的名单，但角色解析必须走状态
        # 感知路径（传 None），绝不能把读盘得到的空集直接传给
        # resolve_actor_role——空集在显式注入语义里等于“引导期
        # 放行”，会把“名单损坏/缺失且无 bootstrap 开关”的
        # fail-closed 绕过去（v2.27.2 H1）。
        ocids = load_protected_admin_ocids()
        role_ocids = None
    actor_ocid = actor
    if (not isinstance(actor_ocid, str)) or not actor_ocid.strip():
        actor_ocid = resolve_actor_ocid(profile)
    actor_ocid = actor_ocid.strip() if isinstance(actor_ocid, str) else None
    role = resolve_actor_role(actor_ocid, role_ocids, roles,
                              allow_empty_bootstrap=allow_empty_bootstrap)
    label = _ACTION_LABELS.get(action, action)

    # IAM 写护栏扳机 batch24/authorize：名单读盘与角色解析（IO）
    # 已在上面由 Python 完成，判定双跑，日志与抛错（异常类型由
    # Python 按受保护命中与否决定）在 dispatch 后恰执行一次。
    # 未知动作已在函数开头拒绝（不读盘的顺序不变），故此处
    # action 必为已知动作。非 ASCII 输入只走 Python。
    protected_hit = bool(
        target_user_id and isinstance(target_user_id, str)
        and target_user_id.strip() in ocids)
    admin_group_hit = bool(
        action in (ACTION_ADD_TO_GROUP, ACTION_REMOVE_FROM_GROUP)
        and (is_admin_group or (
            isinstance(group_name, str)
            and group_name.strip() == "Administrators")))

    def _py():
        # 目标保护（绝对）：写操作不许碰受保护账号；读操作只有
        # super_admin 能看受保护账号。
        if protected_hit:
            if action in _READ_ACTIONS and role == ROLE_SUPER_ADMIN:
                return [True, role]
            tail = target_user_id.strip()[-4:] \
                if len(target_user_id.strip()) > 4 else "????"
            return [False,
                    "受保护的高级管理员账号（…%s）不能在 M_Bot 里%s；"
                    "请在 OCI 控制台操作，或先由高级管理员把它移出"
                    "受保护名单。" % (tail, label)]
        # 管理员组目标：只有 super_admin 可以把人加进 / 移出
        # Administrators 组（防自我提权；group_name 与
        # is_admin_group 任一指明即可）。移出同样要卡：低权账号
        # 把别人移出管理员组是破坏管理面，把自己移出则是自毁
        # 后门——两种都只允许 super_admin。
        if admin_group_hit and role != ROLE_SUPER_ADMIN:
            return [False,
                    "只有超级管理员可以把用户加进 / 移出 "
                    "Administrators 组；低权账号不能通过改组自我"
                    "提权或破坏管理面。"]
        # 角色矩阵。
        if role == ROLE_SUPER_ADMIN:
            return [True, role]
        if action in _ROLE_ALLOWED_ACTIONS.get(role, frozenset()):
            return [True, role]
        return [False,
                "角色“%s”无权%s；请用超级管理员账号操作，或请超级"
                "管理员在角色表里调整你的权限。" % (role, label)]

    if _rust.ascii_str(role) and _rust.ascii_str(action) \
            and _rust.ascii_or_none(target_user_id) \
            and _rust.ascii_or_none(group_name) \
            and isinstance(ocids, (set, frozenset, list, tuple)) \
            and all(_rust.ascii_str(x) for x in ocids):
        ok, value = _rust.dispatch(
            "batch24", "authorize",
            {"role": role, "action": action,
             "target": target_user_id, "protected": sorted(ocids),
             "group_name": group_name,
             "is_admin_group": bool(is_admin_group)}, _py)
    else:
        ok, value = _py()
    if ok:
        return value
    if protected_hit and not (
            action in _READ_ACTIONS and role == ROLE_SUPER_ADMIN):
        logger.warning("授权拒绝：%s 目标为受保护账号 …%s（调用方角色 %s）",
                       label, short_ocid(target_user_id)[1:], role)
        raise ProtectedAdminError(value)
    if admin_group_hit and role != ROLE_SUPER_ADMIN:
        logger.warning(
            "授权拒绝：%s（Administrators 组，调用方角色 %s）",
            label, role)
        raise IamAuthorizationError(value)
    logger.warning("授权拒绝：角色 %s 无权%s（目标 …%s）",
                   role, label,
                   short_ocid(target_user_id)[1:]
                   if target_user_id else "无")
    raise IamAuthorizationError(value)
