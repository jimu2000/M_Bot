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
    只剩 0 个（保护一旦启用就不能悄悄关掉；删除服务端名单文件
    不是受支持的停用方式——文件损坏/缺失时管理员操作一律按
    fail-closed 拒绝，见 oci/protected_admins.py）。
  - L15（v2.29.0 新增）：GET /api/iam/groups、GET /api/iam/policies
    （删组/删 Policy 界面选目标，仅 super_admin）；GET
    /api/iam/users/{user_id}/groups（移出组界面选目标）；
    DELETE /api/iam/users/{user_id}/groups/{group_id}（移出组，
    普通组 IAM 低权管理员可做，Administrators 组仅 super_admin，
    另禁删最后管理员/当前 API 用户/受保护账号）；
    DELETE /api/iam/policies/{policy_id}、DELETE
    /api/iam/groups/{group_id}（仅 super_admin，需 reauth，记审计
    日志；Administrators 组与非空组拒绝删除）。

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

import fcntl
import json
import logging
import os
import threading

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
    delete_group,
    delete_mfa_device,
    delete_policy,
    delete_user,
    get_profile_api_fingerprint,
    get_profile_tenancy_id,
    get_profile_user_id,
    is_last_admin,
    list_api_keys,
    list_groups,
    list_policies,
    list_user_groups,
    remove_user_from_group,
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
    ACTION_DELETE_GROUP,
    ACTION_DELETE_MFA,
    ACTION_DELETE_POLICY,
    ACTION_DELETE_USER,
    ACTION_LIST_API_KEYS,
    ACTION_LIST_USERS,
    ACTION_MANAGE_POLICY,
    ACTION_MANAGE_PROTECTED_LIST,
    ACTION_MANAGE_ROLES,
    ACTION_REMOVE_FROM_GROUP,
    ACTION_RESET_PASSWORD,
    ACTION_UPDATE_USER,
    ACTION_UPLOAD_API_KEY,
    ACTION_VIEW_USER,
    authorize_iam_action,
)
from oci.iam_profile_binding import (
    resolve_data_profile,
    server_bound_profile,
)
from oci.iam_roles import (
    ROLES,
    ROLES_STATUS_CORRUPT,
    ROLE_LABELS,
    ROLE_SUPER_ADMIN,
    load_roles_with_status,
    resolve_actor_role,
    set_role,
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

# 删除临界区锁（v2.27.2 L13 TOCTOU，v2.29.1 F5 改为跨进程锁）：
# Web 删除的“受保护重查 / is_last_admin / 实际删除”三步收进同一把
# 锁，删除前在锁内最后一次原子重查并以该结果为准，重查与删除之间
# 不再有窗口可被本进程的并发请求利用。
#
# F5：旧的 threading.Lock 只在进程内有效，面板以多 worker 运行，
# 跨进程仍有残留窗口（另一 worker 的并发删除不受这把锁约束）。
# 现改为进程内线程锁 + 跨进程 fcntl.flock 组合锁（与
# tgbot/instance_credentials.py 的 _locked、web/security.py 的
# atomic_write_json 同款模式）：锁文件为 <DATA_DIR>/iam_delete.lock
# （0600，永久保留不删除——删锁文件会破坏其他进程正持有的 flock；
# 锁文件本身不含任何数据）。顺序：先拿进程内线程锁（避免同一进程
# 内 flock 重入的语义坑），再拿 flock；释放时反向。锁文件打不开 /
# 加锁失败时直接抛错（fail-closed：拿不到锁就不删，调用方按失败处理）。
# 最后一道防线仍是 oci/iam.delete_user() 核心函数内部的再检查。
class _CrossProcessDeleteLock:
    """删除临界区跨进程锁：threading.Lock + fcntl.flock。"""

    def __init__(self, filename="iam_delete.lock"):
        self._thread_lock = threading.Lock()
        self._filename = filename
        self._lock_file = None

    def _lock_path(self):
        """flock 锁文件路径（随 config.DATA_DIR 走，测试 patch 生效）。"""
        return os.path.join(config.DATA_DIR, self._filename)

    def __enter__(self):
        self._thread_lock.acquire()
        try:
            path = self._lock_path()
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            lock_file = open(path, "a+", encoding="utf-8")
            try:
                try:
                    os.chmod(path, 0o600)
                except OSError as exc:
                    logger.warning("删除锁文件权限收紧失败：%s", exc)
                fcntl.flock(lock_file, fcntl.LOCK_EX)
            except BaseException:
                lock_file.close()
                raise
            self._lock_file = lock_file
        except BaseException:
            self._thread_lock.release()
            raise
        return self

    def __exit__(self, *exc_info):
        try:
            if self._lock_file is not None:
                try:
                    fcntl.flock(self._lock_file, fcntl.LOCK_UN)
                finally:
                    self._lock_file.close()
                    self._lock_file = None
        finally:
            self._thread_lock.release()
        return False


_DELETE_USER_LOCK = _CrossProcessDeleteLock()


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


def _bound_profile():
    """服务端绑定的身份 profile（H2）：调用方身份一律用它解析，
    绝不取自请求参数。默认是 web.config 的 effective_default_profile
    结果；MBOT_IAM_PROFILE_ALLOWLIST 已设时取白名单限定的 profile。
    面板现在只有低权账号时，绑定默认 profile 后 IAM 写接口会正确
    表现为低权拒绝——不要因此把低权账号误判成管理员（角色解析
    本身 fail-closed，见 oci/iam_roles.py）。"""
    return server_bound_profile(config.DEFAULT_PROFILE)


def _data_profile(requested):
    """请求里的 profile 只用于选择要操作的账号数据：返回
    (profile, error_response_or_None)。不在白名单内时返回 403；
    未指定时回落到绑定 profile。"""
    profile, error = resolve_data_profile(
        requested or "", _bound_profile(), set(config.PROFILES))
    if error:
        return None, error_response(error, 403)
    return profile, None


def _iam_cli(profile):
    """指定 profile 的 IAM 客户端（主区）与 tenancy OCID。

    profile 先经 _data_profile 归一化（未指定时用绑定 profile；
    调用方应先走 _authorize_or_error，非法 profile 已在那里
    以 403 拦下，这里不再重复校验）。
    """
    profile = profile or _bound_profile()
    cli = get_oci_client(profile)
    tenancy_id = get_profile_tenancy_id(profile)
    if not tenancy_id:
        tenancy_id = config.get_profile_config(profile)["compartment_id"]
    return cli, tenancy_id


def _is_current_api_user(profile, user_id):
    """目标用户是不是绑定 profile 正在用的 API 用户（身份只看
    服务端绑定 profile，不看请求传的 profile）。"""
    if not user_id:
        return False
    current = get_profile_user_id(_bound_profile())
    return current is not None and current == user_id


def _is_current_api_key(profile, user_id, fingerprint):
    """目标 API Key 是否正是绑定 profile 正在签名使用的密钥。"""
    if not user_id or not fingerprint:
        return False
    if not _is_current_api_user(profile, user_id):
        return False
    current_fp = get_profile_api_fingerprint(_bound_profile())
    return bool(current_fp and current_fp == fingerprint.strip().lower())


def _caller_ocid(profile=None):
    """调用方身份：绑定 profile 正在用的 API 用户 OCID。

    H2：profile 参数只为兼容旧调用签名而保留，一律忽略——身份
    绝不取自请求 query/body 里的 profile 字符串。
    """
    return get_profile_user_id(_bound_profile())


def _is_super_admin(caller_ocid):
    """调用方是不是超级管理员（按状态感知角色解析）。"""
    return resolve_actor_role(caller_ocid) == ROLE_SUPER_ADMIN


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

    H2：身份一律用服务端绑定 profile 解析；请求里传的 profile
    在这里只做数据白名单校验（不在白名单内 -> 403），不参与
    身份解析。Web 全部 IAM 写入口都要先调它；oci/iam.py 核心
    函数内部还有第二道校验（直接调函数也绕不过去）。
    """
    _data, denied = _data_profile(profile)
    if denied is not None:
        return denied
    caller = _caller_ocid()
    try:
        authorize_iam_action(caller, action, target_user_id,
                             profile=_bound_profile(), **kwargs)
    except Exception as exc:  # noqa: BLE001 - 拒绝即 400，不再细分
        logger.warning("IAM 授权拒绝（动作 %s，调用方 …%s）：%s",
                       action, short_ocid(caller or "")[1:], exc)
        return error_response(str(exc), 400)
    return None


def _detect_capability(profile, cli, tenancy_id):
    """识别绑定 profile 的 OCI 侧能力（见 oci/iam_auth）。

    探测失败按低权处理（fail-closed），调用方据此拒绝管理员操作。
    """
    return detect_profile_capability(
        cli, tenancy_id, caller_ocid=_caller_ocid(),
        profile=_bound_profile())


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
    超级管理员可以做；名单缺失/为空时只有显式 bootstrap 开关
    MBOT_PROTECTED_ADMINS_BOOTSTRAP=1 才放行首个登记，开关没开
    时拒绝，见 oci/protected_admins.py）。保留本函数名供旧调用方使用。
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

    H3：先走统一授权 list_users（Bot API 角色连列表也不许看；
    只读与 IAM 低权管理员可以看），再调 OCI。过滤在服务端做：
    调用方（绑定 profile 的 API 用户）不在受保护名单里时，
    受保护账号直接不出列表；L12：非超级管理员看到的
    hidden_protected_count 一律为 0（不泄露受保护账号的存在
    与数量，只提示“部分账号已隐藏”不带数字——前端据此展示）。
    current_api_user_id 只返回末 4 位（完整 OCID 不出响应）。
    """
    denied = _authorize_or_error(profile, ACTION_LIST_USERS)
    if denied is not None:
        return denied
    data_profile, denied = _data_profile(profile)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(data_profile)
        users = cli.sdk_list_users(tenancy_id) or []
    except ValueError as exc:
        return error_response(str(exc) or "未知账号", 400)
    except Exception as exc:  # noqa: BLE001 - OCI 异常按类型映射状态码
        return error_response(f"列出用户失败：{exc}",
                              oci_status(exc))
    caller = _caller_ocid()
    visible, hidden = filter_protected_users(users, caller_ocid=caller)
    # L12：只有超级管理员能看到真实隐藏数；其他人一律 0。
    hidden_out = hidden if _is_super_admin(caller) else 0
    caller_suffix = (caller or "")[-4:] if caller else ""
    return {"ok": True, "profile": data_profile,
            "current_api_user_id": caller_suffix,
            "users": visible,
            "hidden_protected_count": hidden_out}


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
            "manage_users": result["manage_users"],
            # M6：角色登记失败时带回警告（用户已建、角色缺失，缺失期间按只读处理）。
            "role_warning": result.get("role_warning")}


@router.get("/api/iam/protected-admins")
def list_protected_admins(_user: str = Depends(get_current_user)):
    """列出受保护的高级管理员（只返回 OCID 末 4 位，完整 OCID 永不进响应）。

    H3：仅超级管理员可见；其他角色返回 403（不泄露名单是否存在、
    有几人）。管理方式：面板接口（本组接口）或直接编辑服务端文件
    web/data/protected_admins.json（0600，原子写；改完即生效，
    不用重启）。文件里只写 OCID，不要写名字/邮箱。
    """
    denied = _authorize_or_error("", ACTION_MANAGE_PROTECTED_LIST)
    if denied is not None:
        return error_response("只有超级管理员可以查看受保护名单。", 403)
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

    名单非空时只有受保护调用方能改；名单缺失/为空时只有显式
    bootstrap 开关（MBOT_PROTECTED_ADMINS_BOOTSTRAP=1）才放行
    首个登记（开关没开时拒绝，见 oci/protected_admins.py）。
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
    启用就不能悄悄关掉；删除服务端名单文件不是受支持的停用方式，
    文件损坏/缺失时管理员操作一律按 fail-closed 拒绝）。
    """
    denied = _require_manage_admins(profile)
    if denied is not None:
        return denied
    ocid = (ocid or "").strip()
    current = load_protected_admin_ocids()
    if ocid in current and len(current) <= 1:
        return error_response(
            "不能移除最后一个受保护账号：请先登记另一个高级管理员，"
            "再移除这一个。", 400)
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
            # M6：角色登记失败时带回警告（用户已建、角色缺失，缺失期间按只读处理）。
            "role_warning": result.get("role_warning"),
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
    L13：上面 4、5、6 与实际删除收进同一把跨进程锁
    （_DELETE_USER_LOCK，v2.29.1 F5：进程内线程锁 + fcntl.flock，
    多 worker 下也串行），删除前在锁内最后一次原子重查并以
    该结果为准；重查与删除之间无窗口。
    M1：上面 4、5 两项 delete_user() 核心函数内部也会再做一次
    （最后一道不可绕过的检查）；入口层保留作为纵深防御。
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
        with _DELETE_USER_LOCK:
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
            # 锁内最后一次原子重查：以这次结果为准，之后立即删除，
            # 重查与删除之间无窗口。
            if is_protected_admin(user_id):
                return _protected_target_error(user_id)
            delete_user(cli, user_id, caller_ocid=_caller_ocid(profile),
                        tenancy_id=tenancy_id)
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
    # F1（v2.29.1）：group_name 只保留字段兼容旧前端，路由层不再
    # 信任它——真实组名一律按 group_id 向 OCI 查。
    group_name: str = ""


@router.post("/api/iam/users/{user_id}/groups")
def add_iam_user_to_group(user_id: str, body: AddToGroupBody,
                          _user: str = Depends(get_current_user),
                          _reauth: str = Depends(require_recent_auth)):
    """把用户加进组（改组入口）。

    统一授权 add_to_group：只读与 Bot API 角色不能加组；目标组是
    Administrators 时只有超级管理员可以加人（防自我提权），且当前
    profile 必须是管理员 profile。目标是受保护账号时任何组都不行。
    F1（v2.29.1）：请求体里的 group_name 不再被信任（只保留字段
    兼容旧前端）——授权、能力分支与核心调用一律用服务端按 group_id
    向 OCI 查出的真实组名；核心函数里还会按组 OCID 再核对一次。
    """
    group_id = (body.group_id or "").strip()
    if not group_id:
        return error_response("group_id 不能为空", 400)
    denied = _protected_target_error(user_id)
    if denied is not None:
        return denied
    data_profile, denied = _data_profile(body.profile)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(data_profile)
        groups = list_groups(cli, tenancy_id)
        match = next((g for g in groups if g.get("id") == group_id),
                     None)
        if match is None:
            return error_response("租户下找不到该组", 400)
        resolved_name = (match.get("name") or "").strip()
    except ValueError as exc:
        return error_response(str(exc) or "加组失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"加组失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    denied = _authorize_or_error(body.profile, ACTION_ADD_TO_GROUP,
                                 user_id, group_name=resolved_name or None,
                                 is_admin_group=(
                                     resolved_name == "Administrators"))
    if denied is not None:
        return denied
    try:
        if resolved_name == "Administrators":
            denied = _admin_capability_or_error(
                body.profile, cli, tenancy_id)
        else:
            denied = _manage_users_capability_or_error(
                body.profile, cli, tenancy_id)
        if denied is not None:
            return denied
        # 只传 group_id：group_name 传 None，核心函数按组 OCID 向
        # OCI 再解析一次真实组名（请求传的 group_name 已丢弃）。
        add_user_to_group(cli, user_id, group_id,
                          group_name=None,
                          tenancy_id=tenancy_id,
                          caller_ocid=_caller_ocid(body.profile))
    except ValueError as exc:
        return error_response(str(exc) or "加组失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"加组失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True, "user_id": user_id, "group_id": group_id,
            "group_name": resolved_name or None}


@router.get("/api/iam/groups")
def list_iam_groups(profile: str = Query(""),
                    _user: str = Depends(get_current_user)):
    """列出 IAM 组（删组界面选目标；仅超级管理员）。

    L15（v2.29.0）：删组入口只对 super_admin 开放，列表也只给
    super_admin 看（组名本身会暴露租户的权限结构）。
    """
    denied = _authorize_or_error(profile, ACTION_DELETE_GROUP)
    if denied is not None:
        return denied
    data_profile, denied = _data_profile(profile)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(data_profile)
        groups = list_groups(cli, tenancy_id)
    except ValueError as exc:
        return error_response(str(exc) or "未知账号", 400)
    except Exception as exc:  # noqa: BLE001 - OCI 异常按类型映射状态码
        return error_response(f"列出组失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True, "profile": data_profile, "groups": groups}


@router.get("/api/iam/policies")
def list_iam_policies(profile: str = Query(""),
                      _user: str = Depends(get_current_user)):
    """列出 IAM Policy（删 Policy 界面选目标；仅超级管理员）。"""
    denied = _authorize_or_error(profile, ACTION_DELETE_POLICY)
    if denied is not None:
        return denied
    data_profile, denied = _data_profile(profile)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(data_profile)
        policies = list_policies(cli, tenancy_id)
    except ValueError as exc:
        return error_response(str(exc) or "未知账号", 400)
    except Exception as exc:  # noqa: BLE001 - OCI 异常按类型映射状态码
        return error_response(f"列出 Policy 失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True, "profile": data_profile, "policies": policies}


@router.get("/api/iam/users/{user_id}/groups")
def list_iam_user_groups(user_id: str, profile: str = Query(""),
                         _user: str = Depends(get_current_user)):
    """列出某用户所在的组（移出组界面选目标）。

    读入口：受保护目标只有 super_admin 能看（ACTION_VIEW_USER
    的读保护分支）；其他人看受保护账号的组成员关系一律拒绝。
    """
    denied = _authorize_or_error(profile, ACTION_VIEW_USER, user_id)
    if denied is not None:
        return denied
    data_profile, denied = _data_profile(profile)
    if denied is not None:
        return denied
    try:
        cli, _tenancy_id = _iam_cli(data_profile)
        groups = list_user_groups(cli, user_id,
                                  caller_ocid=_caller_ocid())
    except ValueError as exc:
        return error_response(str(exc) or "列出用户组失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"列出用户组失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    return {"ok": True, "profile": data_profile, "user_id": user_id,
            "groups": groups}


@router.delete("/api/iam/users/{user_id}/groups/{group_id}")
def remove_iam_user_from_group(user_id: str, group_id: str,
                               profile: str = Query(""),
                               group_name: str = Query(""),
                               _user: str = Depends(get_current_user),
                               _reauth: str = Depends(require_recent_auth)):
    """把用户移出组（L15，v2.29.0 新增）。

    授权与加组对称：IAM 低权管理员可移出普通组；目标组是
    Administrators 时只有超级管理员（防自我提权/破坏管理面）。
    目标是受保护账号、最后一个管理员、或当前 API 用户自己
    （从 Administrators 组移出）时一律拒绝。删前在跨进程锁里
    最后一次重查受保护状态与最后管理员状态（L13 同款）。
    F1（v2.29.1）：group_name 查询参数只保留兼容旧前端，路由层
    一律忽略、不再信任——真实组名一律按 group_id 向 OCI 查；
    核心函数里还会按组 OCID 再核对一次。
    """
    denied = _protected_target_error(user_id)
    if denied is not None:
        return denied
    data_profile, denied = _data_profile(profile)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(data_profile)
        # 真实组名一律按 group_id 向 OCI 查（请求传的 group_name
        # 已丢弃）；查不到直接拒绝，不按普通组放行。
        groups = list_groups(cli, tenancy_id)
        match = next((g for g in groups
                      if g.get("id") == group_id), None)
        if match is None:
            return error_response("租户下找不到该组", 400)
        resolved_name = (match.get("name") or "").strip()
    except ValueError as exc:
        return error_response(str(exc) or "移出组失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"移出组失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    denied = _authorize_or_error(
        profile, ACTION_REMOVE_FROM_GROUP, user_id,
        group_name=resolved_name or None,
        is_admin_group=(resolved_name == "Administrators"))
    if denied is not None:
        return denied
    try:
        # 能力校验按解析出的真实组名选分支（目标若是
        # Administrators，必须是管理员 profile 才行；核心函数里
        # 还会再做一次角色校验）。
        if resolved_name == "Administrators":
            denied = _admin_capability_or_error(
                profile, cli, tenancy_id)
        else:
            denied = _manage_users_capability_or_error(
                profile, cli, tenancy_id)
        if denied is not None:
            return denied
        with _DELETE_USER_LOCK:
            if is_protected_admin(user_id):
                return _protected_target_error(user_id)
            if (resolved_name == "Administrators"
                    and _is_current_api_user(profile, user_id)):
                return error_response(
                    "不能把当前账号正在使用的 API 用户移出 Administrators "
                    "组，移出后机器人会立刻失联。请先换账号或换 API 密钥。",
                    400)
            # 只传 group_id：group_name 传 None，核心函数按组 OCID
            # 向 OCI 再解析一次真实组名（请求传的 group_name 已丢弃）。
            remove_user_from_group(
                cli, user_id, group_id, group_name=None,
                tenancy_id=tenancy_id, caller_ocid=_caller_ocid(profile))
    except ValueError as exc:
        return error_response(str(exc) or "移出组失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"移出组失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    logger.warning("用户移出组：操作者 …%s 目标 …%s 组 …%s",
                   short_ocid(_caller_ocid() or "")[1:],
                   short_ocid(user_id)[1:],
                   short_ocid(group_id)[1:])
    return {"ok": True, "user_id": user_id, "group_id": group_id,
            "group_name": resolved_name}


@router.delete("/api/iam/policies/{policy_id}")
def delete_iam_policy(policy_id: str, profile: str = Query(""),
                      _user: str = Depends(get_current_user),
                      _reauth: str = Depends(require_recent_auth)):
    """删除 IAM Policy（L15，v2.29.0 新增；仅超级管理员，需 reauth，记审计日志）。

    F4（v2.29.1）：删 Policy 与删用户 / 移出组 / 删组共用同一把
    跨进程锁（_DELETE_USER_LOCK），避免并发删除互相干扰。
    """
    denied = _authorize_or_error(profile, ACTION_DELETE_POLICY)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(profile)
        denied = _admin_capability_or_error(profile, cli, tenancy_id)
        if denied is not None:
            return denied
        with _DELETE_USER_LOCK:
            delete_policy(cli, tenancy_id, policy_id,
                          caller_ocid=_caller_ocid(profile))
    except ValueError as exc:
        return error_response(str(exc) or "删除 Policy 失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"删除 Policy 失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    logger.warning("删除 IAM Policy：操作者 …%s Policy …%s",
                   short_ocid(_caller_ocid() or "")[1:],
                   short_ocid(policy_id)[1:])
    return {"ok": True, "policy_id": policy_id}


@router.delete("/api/iam/groups/{group_id}")
def delete_iam_group(group_id: str, profile: str = Query(""),
                     _user: str = Depends(get_current_user),
                     _reauth: str = Depends(require_recent_auth)):
    """删除 IAM 组（L15，v2.29.0 新增；仅超级管理员，需 reauth，记审计日志）。

    Administrators 组与非空组由 oci/iam.delete_group() 拒绝
    （fail-closed：成员查不到时也不删；另见 delete_group 注释：
    OCI 服务端本身也拒绝删除非空组，本函数的成员检查是纵深防御）。
    F4（v2.29.1）：删组与删用户 / 移出组 / 删 Policy 共用同一把
    跨进程锁（_DELETE_USER_LOCK），避免并发删除互相干扰。
    """
    denied = _authorize_or_error(profile, ACTION_DELETE_GROUP)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(profile)
        denied = _admin_capability_or_error(profile, cli, tenancy_id)
        if denied is not None:
            return denied
        with _DELETE_USER_LOCK:
            delete_group(cli, tenancy_id, group_id,
                         caller_ocid=_caller_ocid(profile))
    except ValueError as exc:
        return error_response(str(exc) or "删除组失败", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"删除组失败：{_oci_short_message(exc)}",
                              oci_status(exc))
    logger.warning("删除 IAM 组：操作者 …%s 组 …%s",
                   short_ocid(_caller_ocid() or "")[1:],
                   short_ocid(group_id)[1:])
    return {"ok": True, "group_id": group_id}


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
    """查绑定 profile 的能力矩阵（供前端隐藏/禁用需管理员权限的入口）。

    H3：先走统一授权 list_users（Bot API 角色拒绝；未知调用方
    拒绝），再探测。按角色返回最小必要信息：非超级管理员看不到
    调用方所在组（groups 置空），只看自己的角色与能力；完整
    OCID 不出，只留末 4 位。后端每个写入口仍会重新识别并拒绝，
    前端隐藏只是体验优化，不能替代后端校验。
    """
    denied = _authorize_or_error(profile, ACTION_LIST_USERS)
    if denied is not None:
        return denied
    data_profile, denied = _data_profile(profile)
    if denied is not None:
        return denied
    try:
        cli, tenancy_id = _iam_cli(data_profile)
        capability = _detect_capability(data_profile, cli, tenancy_id)
    except ValueError as exc:
        return error_response(str(exc) or "未知账号", 400)
    except Exception as exc:  # noqa: BLE001
        return error_response(
            f"识别账号能力失败：{_oci_short_message(exc)}",
            oci_status(exc))
    data = capability.to_dict()
    if not _is_super_admin(capability.caller_ocid):
        # 最小必要信息：组归属只对超级管理员可见。
        data["groups"] = []
    data["ok"] = True
    data["profile"] = data_profile
    data["admin_profile_required_text"] = (
        "该操作需要管理员 profile（Administrators 组成员，或受保护的"
        "高级管理员账号）。")
    return data


# ================= 角色管理 API（v2.27.2 M5） =================
# ACTION_MANAGE_ROLES 此前零调用方、无路由；现在补齐 super_admin
# 专用的读/写接口（均需 reauth；写操作记审计日志：操作者/目标/
# 旧角色/新角色，只留 OCID 末 4 位）。

class SetRoleBody(BaseModel):
    ocid: str = ""
    role: str = ""


@router.get("/api/iam/roles")
def list_iam_roles(_user: str = Depends(get_current_user),
                   _reauth: str = Depends(require_recent_auth)):
    """列出服务端角色表（仅超级管理员；完整 OCID 不出，只留末 4 位）。

    F2（v2.29.1）：角色表文件损坏时明确返回异常状态（500），绝不
    把损坏文件读出的空表当成“没有登记任何角色”返回。
    """
    denied = _authorize_or_error("", ACTION_MANAGE_ROLES)
    if denied is not None:
        return denied
    roles, status = load_roles_with_status()
    if status == ROLES_STATUS_CORRUPT:
        logger.error("列出角色表失败：IAM 角色表文件已损坏")
        return error_response(
            "IAM 角色表文件已损坏，无法列出角色；请检查服务端角色表"
            "文件、修复或恢复备份后再重试。", 500)
    return {"ok": True,
            "roles": [{"ocid_suffix": ocid[-4:], "role": role,
                       "role_label": ROLE_LABELS.get(role, role)}
                      for ocid, role in sorted(roles.items())],
            "count": len(roles)}


@router.post("/api/iam/roles/set")
def set_iam_role(body: SetRoleBody,
                 _user: str = Depends(get_current_user),
                 _reauth: str = Depends(require_recent_auth)):
    """给一个 OCID 登记/修改角色（仅超级管理员，需 reauth，记审计日志）。

    角色变更不改 OCI 侧权限，只改 M_Bot 入口允许该调用方做什么；
    受保护的高级管理员只能是 super_admin（改成别的角色会误导，
    直接拒绝）。目标 OCID 须是合法用户 OCID 形态。
    """
    denied = _authorize_or_error("", ACTION_MANAGE_ROLES)
    if denied is not None:
        return denied
    ocid = (body.ocid or "").strip()
    role = (body.role or "").strip()
    if not is_valid_user_ocid(ocid):
        return error_response(
            "请提供合法的 OCI 用户 OCID（ocid1.user.… 形态）。", 400)
    if role not in ROLES:
        return error_response(
            "未知角色：%s（只允许 %s）" % (role, ", ".join(ROLES)), 400)
    if is_protected_admin(ocid) and role != ROLE_SUPER_ADMIN:
        return error_response(
            "受保护的高级管理员只能是超级管理员角色，不能改成 %s。"
            % ROLE_LABELS.get(role, role), 400)
    # F3（v2.29.1）：old_role 用状态感知加载的结果——角色表损坏时
    # 不记成“未登记”（损坏时 set_role 会拒绝写盘，见下）。
    old_roles, roles_status = load_roles_with_status()
    old_role = (old_roles.get(ocid)
                if roles_status != ROLES_STATUS_CORRUPT
                else "角色表已损坏")
    try:
        set_role(ocid, role)
    except ValueError as exc:
        return error_response(str(exc), 400)
    except OSError as exc:
        # F3：save_roles 写盘失败（磁盘满 / 权限 / 目录丢失等）是
        # 服务端错误，不再漏到通用异常分支当 400/未知错误返回。
        logger.error("保存角色失败（写盘错误）：%s", exc)
        return error_response(
            "保存角色失败：服务端写盘错误，请检查磁盘空间与角色表"
            "文件权限后重试。", 500)
    logger.warning("角色变更：操作者 …%s 目标 …%s 角色 %s -> %s",
                   short_ocid(_caller_ocid() or "")[1:],
                   short_ocid(ocid)[1:],
                   old_role or "未登记", role)
    return {"ok": True, "ocid_suffix": ocid[-4:],
            "old_role": old_role, "role": role,
            "role_label": ROLE_LABELS.get(role, role)}
