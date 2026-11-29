#!/usr/bin/env python3
"""IAM 用户管理路由（网页版，Bot 菜单 8 的对应功能）。

  - GET /api/iam/users?profile=X：列出该账号租户下的 IAM 用户。
  - POST /api/iam/users：新增普通用户 {profile, name, email, description?}：
    只建用户，不加任何组（无任何权限；2026-01-06 审计跟进：普通入口
    绝不再调 create_user_in_admin_group，误建管理员是提权口子）。
  - POST /api/iam/users/admin：新建高级管理员
    {profile, name, email, description?, confirm=true}：建用户并加进
    Administrators 组；仅受保护的高级管理员调用方可用，且须显式确认
    confirm=true（二次确认，防误点）。
  - POST /api/iam/users/bot：创建专用 Bot API 用户 {profile, email?}：
    api_user + Group_for_Api_used + Api_User_Policy，幂等复用已存在资源；
    策略只有实例/卷/虚拟网络三项（2026-01-04 用户决定：不给 manage users，
    Bot 用户不能改别人密码；IAM 用户管理只走管理员 profile）；
    成功后自动生成 RSA API Key，私钥只在本次响应里返回一次（前端提供下载，
    刷新后不再可查）。
  - DELETE /api/iam/users/{user_id}?profile=X：删除用户。两重保护与机器人
    端一致：禁删当前 profile 正在用的 API 用户；禁删 Administrators 组里
    最后一个管理员（OCI 本身不拦，删了租户就没人能管）。
  - GET /api/iam/users/{user_id}/keys?profile=X：列出某用户的 API Key。
  - POST /api/iam/users/{user_id}/keys：给用户新增 API Key {profile}：
    生成 RSA 密钥并上传公钥，私钥只在本次响应里返回一次。
  - DELETE /api/iam/users/{user_id}/keys/{fingerprint}?profile=X：删除
    API Key；禁删当前 profile 正在签名使用的密钥。
  - POST /api/iam/users/{user_id}/reset-password：重置控制台临时密码
    {profile}；临时密码只在本次响应里返回一次。
  - POST /api/iam/users/low-privilege：创建低权 OCI 用户
    {profile, name, email, description?, billing_read?, manage_users?}：
    读账单与管普通用户分开授权，绝不进 Administrators 组。
  - GET /api/iam/protected-admins：列出受保护的高级管理员（只返回
    OCID 末 4 位，完整 OCID 永不进响应/日志）。
  - POST /api/iam/protected-admins：登记一个受保护 OCID
    {profile?, ocid? | seed_current?}；名单非空时只有受保护调用方
    能改，名单为空时放行首个登记（引导期）。
  - DELETE /api/iam/protected-admins/{ocid}：移出名单；不允许删到
    只剩 0 个（保护一旦启用就不能悄悄关掉，想停用请直接删服务端文件）。

高级管理员保护（P0，见 oci/protected_admins.py）：
  - 只按目标用户 OCID 判断，不看用户名（防重命名/同名绕过）。
  - 列表接口对非高级管理员隐藏受保护账号（返回时过滤，另附
    hidden_protected_count）；删/改/建 Key/重置密码等写入口在调
    OCI 之前先查名单，受保护目标一律拒绝。
  - 新建管理员 / 加进 Administrators 组：名单非空时只有受保护
    调用方（当前 profile 的 API 用户 OCID 在名单里）可以做。
  - 本路由只做入口层校验；oci/iam.py 里的同名函数内部还有第二道
    校验（直接调函数也绕不过去）。

全部接口需登录（Depends(get_current_user)）。IAM 是租户级服务，固定用
该 profile 的主区（get_oci_client(profile) 默认主区）。tenancy OCID 从
OCI 配置文件读（get_profile_tenancy_id），读不到时回落 compartment_id，
与机器人端 _get_iam_tenancy_id 一致。

私钥与临时密码绝不写日志、不进响应以外的任何存储；前端拿到后立即提供
下载/复制，页面刷新即失效。
"""

import json
import logging

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from oci.iam import (
    add_user_to_group,
    build_oci_config,
    create_api_key,
    create_bot_permission_user,
    create_low_privilege_user,
    create_or_reset_ui_password,
    create_user,
    create_user_in_admin_group,
    delete_api_key,
    delete_mfa_device,
    delete_user,
    get_profile_api_fingerprint,
    get_profile_tenancy_id,
    get_profile_user_id,
    is_last_admin,
    list_api_keys,
    update_policy_statements,
    update_user,
    upload_api_key,
    verify_user_exists_for_delete,
)
from oci.iam_auth import (
    ADMIN_PROFILE_REQUIRED_TEXT,
    MANAGE_USERS_PROFILE_REQUIRED_TEXT,
    detect_profile_capability,
    is_oci_authz_failure_text,
)
from oci.iam_authz import (
    ACTION_ADD_TO_GROUP,
    ACTION_CREATE_ADMIN,
    ACTION_CREATE_API_KEY,
    ACTION_CREATE_BOT_USER,
    ACTION_CREATE_LOW_PRIV_USER,
    ACTION_CREATE_USER,
    ACTION_DELETE_API_KEY,
    ACTION_DELETE_MFA,
    ACTION_DELETE_USER,
    ACTION_LIST_API_KEYS,
    ACTION_MANAGE_POLICY,
    ACTION_MANAGE_PROTECTED_LIST,
    ACTION_RESET_PASSWORD,
    ACTION_UPDATE_USER,
    ACTION_UPLOAD_API_KEY,
    authorize_iam_action,
)
from oci.protected_admins import (
    add_protected_admin_ocid,
    filter_protected_users,
    is_protected_admin,
    is_valid_user_ocid,
    load_protected_admin_ocids,
    remove_protected_admin_ocid,
    short_ocid,
)
from web import config
from web.deps import (
    error_response,
    get_current_user,
    get_oci_client,
    oci_status,
    require_recent_auth,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _translate_oci_message(code, msg):
    """把常见的 OCI 错误信息翻成中文（其余原文返回）。"""
    if code == "NotAuthorizedOrNotFound":
        return ADMIN_PROFILE_REQUIRED_TEXT
    if "description size must be between 1 and 400" in msg:
        return "用户描述不能为空，长度需在 1–400 字符之间"
    return msg


def _oci_short_message(exc):
    """从 OCI 异常文本里抽出最短的可用信息。

    CLI 失败时异常文本里常带整段 ServiceError JSON（含 client_version、
    opc-request-id、request_endpoint 等），直接展示给用户太长。
    只取 JSON 里的 message 字段并翻成中文；解析不到就返回原文本
    （截断到 200 字）。对外展示前一律脱敏（OCID/路径/邮箱遮掉，
    2026-01-06 审计）。
    """
    from web.security import sanitize_error_text

    text = str(exc)
    # OCI 权限不足（NotAuthorizedOrNotFound / 403 类）一律翻成明确中文：
    # 需要管理员 profile。绝不把 OCI 原始错误全文透给前端。
    if is_oci_authz_failure_text(text):
        return sanitize_error_text(ADMIN_PROFILE_REQUIRED_TEXT)
    start = text.find("{")
    if start >= 0:
        try:
            data, _ = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(data, dict):
                code = (data.get("code") or "").strip()
                msg = (data.get("message") or "").strip()
                if msg:
                    return sanitize_error_text(
                        _translate_oci_message(code, msg))
        except ValueError:
            pass
    return sanitize_error_text(text[:200])

# Bot 专用 API 用户的默认身份（与机器人端菜单 8 一致）。
BOT_USER_NAME = "api_user"
BOT_USER_EMAIL = "api@example.com"
BOT_GROUP_NAME = "Group_for_Api_used"
BOT_POLICY_NAME = "Api_User_Policy"


def _iam_cli(profile):
    """指定 profile 的 IAM 客户端（主区）与 tenancy OCID。"""
    cli = get_oci_client(profile)
    tenancy_id = get_profile_tenancy_id(profile)
    if not tenancy_id:
        tenancy_id = config.get_profile_config(profile)["compartment_id"]
    return cli, tenancy_id


def _is_current_api_user(profile, user_id):
    """目标用户是不是该 profile 正在用的 API 用户。"""
    if not user_id:
        return False
    current = get_profile_user_id(profile)
    return current is not None and current == user_id


def _is_current_api_key(profile, user_id, fingerprint):
    """目标 API Key 是否正是该 profile 正在签名使用的密钥。"""
    if not user_id or not fingerprint:
        return False
    if not _is_current_api_user(profile, user_id):
        return False
    current_fp = get_profile_api_fingerprint(profile)
    return bool(current_fp and current_fp == fingerprint.strip().lower())


def _caller_ocid(profile):
    """当前 profile 正在用的 API 用户 OCID（列表过滤与管理员操作的调用方身份）。"""
    return get_profile_user_id(profile or "DEFAULT")


def _protected_target_error(user_id):
    """目标是受保护账号时的统一 400 响应；不是则返回 None。

    只在日志里留 OCID 末 4 位。写入口（删/改/建 Key/重置密码）
    在调 OCI 之前都要先调这个函数。
    """
    if is_protected_admin(user_id):
        logger.warning("拒绝操作受保护账号 …%s",
                       short_ocid(user_id)[1:])
        return error_response(
            "受保护的高级管理员账号不能在 M_Bot 里修改、删除或增删凭据；"
            "请在 OCI 控制台操作，或先由高级管理员把它移出受保护名单。",
            400)
    return None


def _hidden_from_caller(profile, user_id):
    """读入口用：目标受保护且调用方不是高级管理员时为 True（应隐藏/拒绝）。

    调用方自己是高级管理员时返回 False（可以看）。
    """
    if not is_protected_admin(user_id):
        return False
    caller = _caller_ocid(profile)
    return not (caller and caller.strip()
                and caller.strip() in load_protected_admin_ocids())


def _authorize_or_error(profile, action, target_user_id=None, **kwargs):
    """统一授权（oci/iam_authz.authorize_iam_action）：通过返回 None，
    拒绝时返回 400 响应（中文理由，不含完整 OCID）。

    Web 全部 IAM 写入口都要先调它；oci/iam.py 核心函数内部还有
    第二道校验（直接调函数也绕不过去）。
    """
    caller = _caller_ocid(profile)
    try:
        authorize_iam_action(caller, action, target_user_id,
                             profile=profile or "DEFAULT", **kwargs)
    except Exception as exc:  # noqa: BLE001 - 拒绝即 400，不再细分
        logger.warning("IAM 授权拒绝（动作 %s，调用方 …%s）：%s",
                       action, short_ocid(caller or "")[1:], exc)
        return error_response(str(exc), 400)
    return None


def _detect_capability(profile, cli, tenancy_id):
    """识别当前 profile 的 OCI 侧能力（见 oci/iam_auth）。

    探测失败按低权处理（fail-closed），调用方据此拒绝管理员操作。
    """
    return detect_profile_capability(
        cli, tenancy_id, caller_ocid=_caller_ocid(profile),
        profile=profile or "DEFAULT")


def _admin_capability_or_error(profile, cli, tenancy_id):
    """需管理员 profile 的操作：能力不足时返回 400 响应，否则 None。"""
    capability = _detect_capability(profile, cli, tenancy_id)
    if capability.is_admin_profile:
        return None
    logger.warning("低权 profile …%s 尝试做管理员级操作，已拒绝",
                   short_ocid(capability.caller_ocid or "")[1:])
    return error_response(ADMIN_PROFILE_REQUIRED_TEXT, 400)


def _manage_users_capability_or_error(profile, cli, tenancy_id):
    """需管用户权限的操作：能力不足时返回 400 响应，否则 None。"""
    capability = _detect_capability(profile, cli, tenancy_id)
    if capability.can_manage_users:
        return None
    logger.warning("低权 profile …%s 尝试做用户管理操作，已拒绝",
                   short_ocid(capability.caller_ocid or "")[1:])
    return error_response(MANAGE_USERS_PROFILE_REQUIRED_TEXT, 400)


def _require_manage_admins(profile):
    """新建管理员/管理受保护名单前校验调用方；无权时返回 400 响应，否则 None。

    统一走 authorize_iam_action（动作 manage_protected_list，只有
    超级管理员可以做；名单为空的引导期放行，与旧 caller_may_manage_admins
    一致）。保留本函数名供旧调用方使用。
    """
    return _authorize_or_error(profile, ACTION_MANAGE_PROTECTED_LIST)


class CreateUserBody(BaseModel):
    profile: str = ""
    name: str = ""
    email: str = ""
    description: str = ""


class CreateBotUserBody(BaseModel):
    profile: str = ""
    email: str = ""


class ProfileBody(BaseModel):
    profile: str = ""


@router.get("/api/iam/users")
def list_iam_users(profile: str = Query(""),
                   _user: str = Depends(get_current_user)):
    """列出 IAM 用户（非高级管理员看不到受保护账号）。

    过滤在服务端做：调用方（当前 profile 的 API 用户）不在受保护
    名单里时，受保护账号直接不出列表，并附 hidden_protected_count；
    调用方自己是高级管理员时全量返回。
    """
    try:
        cli, tenancy_id = _iam_cli(profile)
        users = cli.sdk_list_users(tenancy_id) or []
    except ValueError as exc:
        return error_response(str(exc) or "未知账号", 400)
    except Exception as exc:  # noqa: BLE001 - OCI 异常按类型映射状态码
        return error_response(f"列出用户失败：{exc}",
                              oci_status(exc))
    caller = _caller_ocid(profile)
    visible, hidden = filter_protected_users(users, caller_ocid=caller)
    return {"ok": True, "profile": profile or "DEFAULT",
            "current_api_user_id": get_profile_user_id(profile or "DEFAULT"),
            "users": visible,
            "hidden_protected_count": hidden}


@router.post("/api/iam/users")
def create_iam_user(body: CreateUserBody,
                    _user: str = Depends(get_current_user),
                    _reauth: str = Depends(require_recent_auth)):
    """新增普通用户：只建用户，不加任何组（无任何权限）。

    2026-01-06 审计跟进（第四份审计）：普通入口绝不再调
    create_user_in_admin_group——旧行为建完用户立即加进
    Administrators 组，等于每个新建用户都是最高管理员，误操作即
    提权。需要权限的用户请走 POST /api/iam/users/low-privilege
    （分开授权）或由高级管理员手动加组；新建高级管理员请走独立接口
    POST /api/iam/users/admin（仅受保护调用方 + 显式确认）。

    本入口先走统一授权 create_user（超级管理员与 IAM 低权管理员
    可以做，只读与 Bot API 用户不行），再查 profile 能力：当前
    profile 必须真有管用户的 OCI 权限（Administrators 组或
    MBOT_User_Managers 组，或 list_users 探测成功），低权账单只读
    账号会被明确拒绝（中文提示换管理员 profile），而不是等 OCI
    报错再翻译。
    """
    name = (body.name or "").strip()
    email = (body.email or "").strip()
    if not name or not email:
        return error_response("用户名与邮箱不能为空", 400)
    denied = _authorize_or_error(body.profile, ACTION_CREATE_USER)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(body.profile)
        denied = _manage_users_capability_or_error(
            body.profile, cli, tenancy_id)
        if denied is not None:
            return denied
        user = create_user(cli, tenancy_id, name, email,
                           body.description or None,
                           caller_ocid=_caller_ocid(body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "创建用户失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"创建用户失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True, "user": user, "admin_group": False,
            "note": "新用户未加入任何组，无任何权限；需要权限请走低权"
                    "用户入口，或由高级管理员加组。"}


class CreateAdminBody(BaseModel):
    profile: str = ""
    name: str = ""
    email: str = ""
    description: str = ""
    # 显式二次确认：建高级管理员是不可逆的高危操作（租户最高权限），
    # 前端须放确认框，用户勾选后才传 confirm=true。
    confirm: bool = False


@router.post("/api/iam/users/admin")
def create_admin_user(body: CreateAdminBody,
                      _user: str = Depends(get_current_user),
                      _reauth: str = Depends(require_recent_auth)):
    """新建高级管理员：建用户并加进 Administrators 组（最高管理权限）。

    独立接口（2026-01-06 审计跟进）：普通入口不再建管理员，建管理
    员只能走这里。三重门：
      1. 统一授权 create_admin（仅超级管理员，见 oci/iam_authz）；
      2. 显式确认 confirm=true（防误点；不传/传 false 直接 400）；
      3. 当前 profile 必须是管理员 profile（能力识别，低权账号
         明确拒绝并提示换管理员 profile）。
    加组失败时用户已创建，响应里带 group_error 如实说明（用户在
    列表可见，可手动加组或删除）。
    """
    name = (body.name or "").strip()
    email = (body.email or "").strip()
    if not name or not email:
        return error_response("用户名与邮箱不能为空", 400)
    denied = _authorize_or_error(body.profile, ACTION_CREATE_ADMIN)
    if denied is not None:
        return denied
    if not body.confirm:
        return error_response(
            "创建高级管理员需显式确认（confirm=true）：该操作会赋予"
            "新用户租户最高管理权限，请确认后再提交。", 400)
    try:
        cli, tenancy_id = _iam_cli(body.profile)
        denied = _admin_capability_or_error(
            body.profile, cli, tenancy_id)
        if denied is not None:
            return denied
        result = create_user_in_admin_group(cli, tenancy_id, name, email,
                                            body.description or None,
                                            caller_ocid=_caller_ocid(
                                                body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "创建用户失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"创建用户失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    logger.warning("新建高级管理员：%s（调用方 %s）", name,
                   short_ocid(_caller_ocid(body.profile) or "")[1:])
    response = {"ok": True, "user": result["user"],
                "admin_group": bool(result["group_id"])}
    if result["group_error"]:
        response["group_error"] = result["group_error"]
    return response


class CreateLowPrivUserBody(BaseModel):
    profile: str = ""
    name: str = ""
    email: str = ""
    description: str = ""
    billing_read: bool = True
    manage_users: bool = False


@router.post("/api/iam/users/low-privilege")
def create_low_privilege_user_route(body: CreateLowPrivUserBody,
                                   _user: str = Depends(get_current_user),
                                   _reauth: str = Depends(require_recent_auth)):
    """创建低权 OCI 用户（读账单 / 管普通用户分开授权）。

    新用户绝不进 Administrators 组；账单只读组只有 read usage-report，
    管用户组只有 manage users（不含 manage groups/policies），
    对高级管理员的保护由 M_Bot 后端按 OCID 名强制执行（OCI Policy
    写不出按目标 OCID 排除的语句）。
    入口只允许超级管理员（统一授权 create_low_priv_user），且当前
    profile 必须是管理员 profile（建组/建策略要管理员权限）。
    """
    name = (body.name or "").strip()
    email = (body.email or "").strip()
    if not name or not email:
        return error_response("用户名与邮箱不能为空", 400)
    denied = _authorize_or_error(body.profile, ACTION_CREATE_LOW_PRIV_USER)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(body.profile)
        denied = _admin_capability_or_error(
            body.profile, cli, tenancy_id)
        if denied is not None:
            return denied
        result = create_low_privilege_user(
            cli, tenancy_id, name, email, body.description or None,
            allow_billing_read=body.billing_read,
            allow_manage_users=body.manage_users,
            caller_ocid=_caller_ocid(body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "创建低权用户失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"创建低权用户失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True, "user": result["user"],
            "user_id": result["user_id"],
            "groups": result["groups"],
            "policies": result["policies"],
            "billing_read": result["billing_read"],
            "manage_users": result["manage_users"]}


@router.get("/api/iam/protected-admins")
def list_protected_admins(_user: str = Depends(get_current_user)):
    """列出受保护的高级管理员（只返回 OCID 末 4 位，完整 OCID 永不进响应）。

    管理方式：面板接口（本组接口）或直接编辑服务端文件
    web/data/protected_admins.json（0600，原子写；改完即生效，
    不用重启）。文件里只写 OCID，不要写名字/邮箱。
    """
    ocids = load_protected_admin_ocids()
    return {"ok": True,
            "protected_admins": [
                {"ocid_suffix": ocid[-4:]} for ocid in sorted(ocids)],
            "count": len(ocids)}


class ProtectedAdminBody(BaseModel):
    profile: str = ""
    ocid: str = ""
    seed_current: bool = False


@router.post("/api/iam/protected-admins")
def add_protected_admin(body: ProtectedAdminBody,
                        _user: str = Depends(get_current_user),
                        _reauth: str = Depends(require_recent_auth)):
    """登记一个受保护的高级管理员 OCID（或 seed 当前 profile 的 API 用户）。

    名单非空时只有受保护调用方能改；名单为空时放行首个登记（引导期）。
    登记后该账号在 M_Bot 里立即受保护：低权调用方在列表里看不到它，
    任何人都不能通过 M_Bot 改/删它或增删它的凭据。
    """
    denied = _require_manage_admins(body.profile)
    if denied is not None:
        return denied
    ocid = (body.ocid or "").strip()
    if body.seed_current:
        ocid = _caller_ocid(body.profile) or ""
    if not ocid or not is_valid_user_ocid(ocid):
        return error_response(
            "请提供合法的 OCI 用户 OCID（ocid1.user.… 形态），"
            "或用 seed_current 登记当前账号的 API 用户。", 400)
    try:
        updated = add_protected_admin_ocid(ocid)
    except ValueError as exc:
        return error_response(str(exc), 400)
    logger.warning("受保护名单新增 …%s（当前共 %d 个）",
                   short_ocid(ocid)[1:], len(updated))
    return {"ok": True, "ocid_suffix": ocid[-4:],
            "count": len(updated)}


@router.delete("/api/iam/protected-admins/{ocid}")
def remove_protected_admin(ocid: str, profile: str = Query(""),
                           _user: str = Depends(get_current_user),
                           _reauth: str = Depends(require_recent_auth)):
    """把一个 OCID 移出受保护名单。

    名单非空时只有受保护调用方能改；不允许删到只剩 0 个（保护一旦
    启用就不能悄悄关掉；想停用请直接删服务端名单文件）。
    """
    denied = _require_manage_admins(profile)
    if denied is not None:
        return denied
    ocid = (ocid or "").strip()
    current = load_protected_admin_ocids()
    if ocid in current and len(current) <= 1:
        return error_response(
            "不能移除最后一个受保护账号：请先登记另一个高级管理员，"
            "再移除这一个；想停用保护请直接删服务端名单文件。", 400)
    try:
        updated = remove_protected_admin_ocid(ocid)
    except ValueError as exc:
        return error_response(str(exc), 400)
    logger.warning("受保护名单移除 …%s（当前共 %d 个）",
                   short_ocid(ocid)[1:], len(updated))
    return {"ok": True, "ocid_suffix": ocid[-4:] if ocid else "",
            "count": len(updated)}


@router.post("/api/iam/users/bot")
def create_bot_user(body: CreateBotUserBody,
                    _user: str = Depends(get_current_user),
                    _reauth: str = Depends(require_recent_auth)):
    """创建专用 Bot API 用户并生成 RSA API Key（私钥只返回一次）。

    入口只允许超级管理员（统一授权 create_bot_user），且当前
    profile 必须是管理员 profile（建组/建策略要管理员权限）。
    """
    email = (body.email or "").strip() or BOT_USER_EMAIL
    denied = _authorize_or_error(body.profile, ACTION_CREATE_BOT_USER)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(body.profile)
        denied = _admin_capability_or_error(
            body.profile, cli, tenancy_id)
        if denied is not None:
            return denied
        result = create_bot_permission_user(
            cli, tenancy_id, BOT_GROUP_NAME, BOT_USER_NAME,
            email, BOT_POLICY_NAME,
            caller_ocid=_caller_ocid(body.profile))
        key_data = create_api_key(cli, result["user_id"],
                                  caller_ocid=_caller_ocid(body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "创建 Bot 用户失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"创建 Bot 用户失败：{exc}",
                              oci_status(exc))
    # 私钥只在本次响应里返回一次，不写日志。配置文件随私钥一起返回，
    # 用户可直接粘贴到云账户页“添加租户”（机器人端创建时也会发这段）。
    pem = key_data.get("private_key_pem")
    if isinstance(pem, bytes):
        pem = pem.decode("utf-8")
    oci_config = build_oci_config(
        BOT_USER_NAME, result.get("user_id"),
        key_data.get("fingerprint"), tenancy_id,
        getattr(cli, "region", None))
    return {"ok": True, "user_id": result.get("user_id"),
            "user_name": BOT_USER_NAME,
            "group_created": result.get("group_created"),
            "policy_created": result.get("policy_created"),
            "key": {"fingerprint": key_data.get("fingerprint"),
                    "lifecycle_state": key_data.get("lifecycle_state")},
            "private_key_pem": pem, "oci_config": oci_config,
            "one_time": True,
            "notice": "私钥只显示一次，请立即保存并轮换："
                      "本次响应之后面板不再返回该私钥，"
                      "旧 Key 请及时在 OCI 控制台删除。"}


@router.delete("/api/iam/users/{user_id}")
def delete_iam_user(user_id: str, profile: str = Query(""),
                    _user: str = Depends(get_current_user),
                    _reauth: str = Depends(require_recent_auth)):
    """删除用户（禁删当前 API 用户、最后一个管理员与受保护账号）。

    fail-closed 删除流程（P0）：
      1. 目标是受保护账号 -> 拒绝；
      2. 统一授权 delete_user（只读与 Bot API 角色不能删）；
      3. 目标是当前 profile 的 API 用户 -> 拒绝；
      4. 删前重新从 OCI 查目标用户（verify_user_exists_for_delete）：
         查不到 / 目标不存在 -> 拒绝；
      5. is_last_admin()：查询失败/超时/组信息不全时抛错 -> 拒绝，
         绝不按“不是最后管理员”放行；
      6. 删前再查一次目标是否受保护（防两次查询之间被加进名单）。
    """
    denied = _protected_target_error(user_id)
    if denied is not None:
        return denied
    denied = _authorize_or_error(profile, ACTION_DELETE_USER, user_id)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(profile)
        if _is_current_api_user(profile, user_id):
            return error_response(
                "不能删除该用户：它是当前账号正在使用的 API 用户，"
                "删了机器人会立刻失联。请先换账号或换 API 密钥。", 400)
        try:
            verify_user_exists_for_delete(cli, tenancy_id, user_id)
        except RuntimeError as exc:
            return error_response(str(exc), 400)
        if is_protected_admin(user_id):
            return _protected_target_error(user_id)
        try:
            last_admin = is_last_admin(cli, tenancy_id, user_id)
        except RuntimeError as exc:
            return error_response(str(exc), 400)
        if last_admin:
            return error_response(
                "不能删除该用户：它是租户里最后一个管理员 "
                "（Administrators 组只剩它一人），删了整个租户就没人能管了。"
                "请先把另一个用户加进 Administrators 组，再删除它。", 400)
        delete_user(cli, user_id, caller_ocid=_caller_ocid(profile))
    except ValueError as exc:
        return error_response(str(exc) or "删除用户失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"删除用户失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True}


@router.get("/api/iam/users/{user_id}/keys")
def list_user_keys(user_id: str, profile: str = Query(""),
                   _user: str = Depends(get_current_user)):
    """列出某用户的 API Key（受保护账号只对高级管理员可见）。"""
    if _hidden_from_caller(profile, user_id):
        logger.warning("拒绝列出受保护账号 …%s 的 API Key",
                       short_ocid(user_id)[1:])
        return error_response("受保护的高级管理员账号的 API Key "
                              "只有高级管理员可见。", 400)
    denied = _authorize_or_error(profile, ACTION_LIST_API_KEYS, user_id)
    if denied is not None:
        return denied
    try:
        cli, _tenancy_id = _iam_cli(profile)
        keys = list_api_keys(cli, user_id,
                             caller_ocid=_caller_ocid(profile)) or []
    except ValueError as exc:
        return error_response(str(exc) or "未知账号", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"列出 API Key 失败：{exc}",
                              oci_status(exc))
    return {"ok": True, "keys": keys}


class UploadKeyBody(BaseModel):
    profile: str = ""
    public_key: str = ""


@router.post("/api/iam/users/{user_id}/keys/upload")
def upload_user_key(user_id: str, body: UploadKeyBody,
                    _user: str = Depends(get_current_user),
                    _reauth: str = Depends(require_recent_auth)):
    """给用户添加已有公钥的 API Key（粘贴公钥 / 选择公钥文件）。

    不生成新密钥对：直接把传入的 RSA 公钥上传为该用户的 API Key。
    返回新 Key 的指纹与状态。
    保护（P0）：目标是受保护账号时拒绝。
    """
    public_key = (body.public_key or "").strip()
    if not public_key:
        return error_response("请粘贴或选择一个 RSA 公钥（PEM 格式）", 400)
    denied = _protected_target_error(user_id)
    if denied is not None:
        return denied
    denied = _authorize_or_error(body.profile, ACTION_UPLOAD_API_KEY,
                                 user_id)
    if denied is not None:
        return denied
    try:
        cli, _tenancy_id = _iam_cli(body.profile)
        key = upload_api_key(cli, user_id, public_key,
                             caller_ocid=_caller_ocid(body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "添加 API Key 失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"添加 API Key 失败：{exc}",
                              oci_status(exc))
    return {"ok": True, "key": key}


@router.post("/api/iam/users/{user_id}/keys")
def create_user_key(user_id: str, body: ProfileBody,
                    _user: str = Depends(get_current_user),
                    _reauth: str = Depends(require_recent_auth)):
    """给用户新增 API Key（私钥与配置文件只返回一次）。

    保护（P0）：目标是受保护账号时拒绝。
    """
    denied = _protected_target_error(user_id)
    if denied is not None:
        return denied
    denied = _authorize_or_error(body.profile, ACTION_CREATE_API_KEY,
                                 user_id)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(body.profile)
        key_data = create_api_key(cli, user_id,
                                  caller_ocid=_caller_ocid(body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "新增 API Key 失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"新增 API Key 失败：{exc}",
                              oci_status(exc))
    if isinstance(key_data, tuple):
        key, pem = key_data[0], key_data[1]
    else:
        key = {"fingerprint": key_data.get("fingerprint"),
               "lifecycle_state": key_data.get("lifecycle_state")}
        pem = key_data.get("private_key_pem")
    if isinstance(pem, bytes):
        pem = pem.decode("utf-8")
    # 配置文件随私钥一起返回：段名用 IAM 用户名，找不到时用 user OCID。
    profile_name = user_id
    try:
        users = cli.sdk_list_users(tenancy_id) or []
        target = next((u for u in users if u.get("id") == user_id), None)
        if target and target.get("name"):
            profile_name = target["name"]
    except Exception:  # noqa: BLE001 - 查不到名字不影响出配置
        pass
    oci_config = build_oci_config(
        profile_name, user_id, key.get("fingerprint"), tenancy_id,
        getattr(cli, "region", None))
    return {"ok": True, "key": key, "private_key_pem": pem,
            "oci_config": oci_config,
            "one_time": True,
            "notice": "私钥只显示一次，请立即保存并轮换："
                      "本次响应之后面板不再返回该私钥，"
                      "旧 Key 请及时在 OCI 控制台删除。"}


@router.delete("/api/iam/users/{user_id}/keys/{fingerprint}")
def delete_user_key(user_id: str, fingerprint: str,
                    profile: str = Query(""),
                    _user: str = Depends(get_current_user),
                    _reauth: str = Depends(require_recent_auth)):
    """删除 API Key（禁删当前 profile 正在用的密钥与受保护账号的密钥）。"""
    denied = _protected_target_error(user_id)
    if denied is not None:
        return denied
    denied = _authorize_or_error(profile, ACTION_DELETE_API_KEY, user_id)
    if denied is not None:
        return denied
    try:
        cli, _tenancy_id = _iam_cli(profile)
        if _is_current_api_key(profile, user_id, fingerprint):
            return error_response(
                "不能删除该 API Key：它是当前账号正在签名使用的密钥，"
                "删了机器人会立刻失联。请先换 API 密钥。", 400)
        delete_api_key(cli, user_id, fingerprint,
                       caller_ocid=_caller_ocid(profile))
    except ValueError as exc:
        return error_response(str(exc) or "删除 API Key 失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"删除 API Key 失败：{exc}",
                              oci_status(exc))
    return {"ok": True}


@router.post("/api/iam/users/{user_id}/reset-password")
def reset_user_password(user_id: str, body: ProfileBody,
                        _user: str = Depends(get_current_user),
                        _reauth: str = Depends(require_recent_auth)):
    """重置控制台临时密码（只返回一次）。

    管理员对列表中任意用户发起重置；是否允许由 OCI IAM 实际策略、
    身份域与用户能力决定，失败时把 OCI 错误映射为友好提示。
    保护（P0）：目标是受保护账号时拒绝——不能通过重置高级管理员
    的控制台密码接管账号。
    """
    denied = _protected_target_error(user_id)
    if denied is not None:
        return denied
    denied = _authorize_or_error(body.profile, ACTION_RESET_PASSWORD,
                                 user_id)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(body.profile)
        # 不在面板层按 API 用户身份或 capabilities 隐藏/拦截重置。
        # 管理员可以对列表中的任意用户发起重置；最终权限与限制由 OCI 返回。
        password = create_or_reset_ui_password(
            cli, user_id, caller_ocid=_caller_ocid(body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "重置密码失败", 400)
    except Exception as exc:  # noqa: BLE001
        # OCI 官方支持用户通过 API 重置自己的控制台密码；若目标就是
        # 当前 profile 的签名用户，不应误导成“不能重置自己”。
        if (_is_current_api_user(body.profile, user_id)
                and ("NotAuthorizedOrNotFound" in str(exc)
                     or "PATCH request failed" in str(exc))):
            message = (
                "当前 API 用户重置自己的控制台密码也被 OCI 拒绝。OCI 文档"
                "支持用户通过 API 重置自身密码，因此这不是面板主动拦截。"
                "请检查该用户是否启用了控制台登录、是否属于 Identity Domains，"
                "以及当前 profile 是否指向正确租户和主区域。若为 Identity "
                "Domains 用户，请在身份域用户管理中发起密码重置邮件；若为经典 "
                "IAM 用户，请在 OCI 控制台的用户资料中检查登录能力后重试。"
                "面板不会尝试绕过 OCI 的身份验证或授权。"
            )
            return error_response(message, oci_status(exc))
        return error_response(f"重置密码失败：{exc}",
                              oci_status(exc))
    return {"ok": True, "password": password,
            "one_time": True,
            "notice": "临时密码只显示一次，请立即保存并尽快登录修改："
                      "本次响应之后面板不再返回该密码。"}


# ================= 新增端点（v2.27.0 IAM 安全修复） =================
# 以下端点此前缺失，导致“改邮箱/描述、改组、改 Policy、删 MFA”
# 只能走 Bot 或根本没有 Web 入口；现在全部走同一授权
# authorize_iam_action + profile 能力识别。

class UpdateUserBody(BaseModel):
    profile: str = ""
    description: str | None = None
    email: str | None = None


@router.patch("/api/iam/users/{user_id}")
def update_iam_user(user_id: str, body: UpdateUserBody,
                    _user: str = Depends(get_current_user),
                    _reauth: str = Depends(require_recent_auth)):
    """改用户描述 / 邮箱（OCI 不允许改用户名，改名只能删了重建）。

    统一授权 update_user + 受保护目标拒绝 + profile 须有管用户权限。
    """
    denied = _protected_target_error(user_id)
    if denied is not None:
        return denied
    denied = _authorize_or_error(body.profile, ACTION_UPDATE_USER, user_id)
    if denied is not None:
        return denied
    if body.description is None and body.email is None:
        return error_response("description 与 email 至少要传一个", 400)
    try:
        cli, tenancy_id = _iam_cli(body.profile)
        denied = _manage_users_capability_or_error(
            body.profile, cli, tenancy_id)
        if denied is not None:
            return denied
        user = update_user(cli, user_id, description=body.description,
                           email=body.email,
                           caller_ocid=_caller_ocid(body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "修改用户失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"修改用户失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True, "user": user}


class AddToGroupBody(BaseModel):
    profile: str = ""
    group_id: str = ""
    group_name: str = ""


@router.post("/api/iam/users/{user_id}/groups")
def add_iam_user_to_group(user_id: str, body: AddToGroupBody,
                          _user: str = Depends(get_current_user),
                          _reauth: str = Depends(require_recent_auth)):
    """把用户加进组（改组入口）。

    统一授权 add_to_group：只读与 Bot API 角色不能加组；目标组是
    Administrators 时只有超级管理员可以加人（防自我提权），且当前
    profile 必须是管理员 profile。目标是受保护账号时任何组都不行。
    """
    group_id = (body.group_id or "").strip()
    group_name = (body.group_name or "").strip()
    if not group_id:
        return error_response("group_id 不能为空", 400)
    denied = _protected_target_error(user_id)
    if denied is not None:
        return denied
    denied = _authorize_or_error(body.profile, ACTION_ADD_TO_GROUP,
                                 user_id, group_name=group_name or None,
                                 is_admin_group=(
                                     group_name == "Administrators"))
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(body.profile)
        if group_name == "Administrators":
            denied = _admin_capability_or_error(
                body.profile, cli, tenancy_id)
        else:
            denied = _manage_users_capability_or_error(
                body.profile, cli, tenancy_id)
        if denied is not None:
            return denied
        add_user_to_group(cli, user_id, group_id,
                          group_name=group_name or None,
                          tenancy_id=tenancy_id,
                          caller_ocid=_caller_ocid(body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "加组失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"加组失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True, "user_id": user_id, "group_id": group_id,
            "group_name": group_name or None}


@router.delete("/api/iam/users/{user_id}/mfa/{device_id}")
def delete_iam_user_mfa(user_id: str, device_id: str,
                        profile: str = Query(""),
                        _user: str = Depends(get_current_user),
                        _reauth: str = Depends(require_recent_auth)):
    """删除某用户的 MFA TOTP 设备（删 MFA 等于拆第二道锁）。

    统一授权 delete_mfa + 受保护目标拒绝。
    """
    denied = _protected_target_error(user_id)
    if denied is not None:
        return denied
    denied = _authorize_or_error(profile, ACTION_DELETE_MFA, user_id)
    if denied is not None:
        return denied
    try:
        cli, _tenancy_id = _iam_cli(profile)
        delete_mfa_device(cli, user_id, device_id,
                          caller_ocid=_caller_ocid(profile))
    except ValueError as exc:
        return error_response(str(exc) or "删除 MFA 设备失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"删除 MFA 设备失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True}


class UpdatePolicyBody(BaseModel):
    profile: str = ""
    statements: list = []


@router.put("/api/iam/policies/{policy_id}")
def update_iam_policy(policy_id: str, body: UpdatePolicyBody,
                      _user: str = Depends(get_current_user),
                      _reauth: str = Depends(require_recent_auth)):
    """改 IAM Policy 的语句（整组替换）。

    统一授权 manage_policy（只有超级管理员），且当前 profile 必须
    是管理员 profile。改 Policy 能直接提权（一条 manage
    all-resources 就能让低权组拿到整个租户），所以双重校验缺一不可。
    """
    denied = _authorize_or_error(body.profile, ACTION_MANAGE_POLICY)
    if denied is not None:
        return denied
    statements = body.statements or []
    if (not isinstance(statements, list) or not statements
            or not all(isinstance(s, str) and s.strip()
                       for s in statements)):
        return error_response("statements 必须是非空字符串列表", 400)
    try:
        cli, tenancy_id = _iam_cli(body.profile)
        denied = _admin_capability_or_error(
            body.profile, cli, tenancy_id)
        if denied is not None:
            return denied
        result = update_policy_statements(
            cli, tenancy_id, policy_id, statements,
            caller_ocid=_caller_ocid(body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "修改 Policy 失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"修改 Policy 失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True, "policy": result}


@router.get("/api/iam/capability")
def get_iam_capability(profile: str = Query(""),
                       _user: str = Depends(get_current_user)):
    """查当前 profile 的能力矩阵（供前端隐藏/禁用需管理员权限的入口）。

    返回：角色、是不是管理员 profile、能不能管用户、能不能读账单、
    能不能管高级管理员/改 Policy、结论来源、调用方所在组。
    完整 OCID 不出，只留末 4 位。后端每个写入口仍会重新识别并拒绝，
    前端隐藏只是体验优化，不能替代后端校验。
    """
    try:
        cli, tenancy_id = _iam_cli(profile)
        capability = _detect_capability(profile, cli, tenancy_id)
    except ValueError as exc:
        return error_response(str(exc) or "未知账号", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(
            f"识别账号能力失败：{_oci_short_message(exc)}",
            oci_status(exc))
    data = capability.to_dict()
    data["ok"] = True
    data["profile"] = profile or "DEFAULT"
    data["admin_profile_required_text"] = (
        "该操作需要管理员 profile（Administrators 组成员，或受保护的"
        "高级管理员账号）。")
    return data
