#!/usr/bin/env python3
"""IAM 角色（RBAC）服务端存储——调用方 OCID -> 角色。

面板目前只有一个管理员登录身份，默认该身份为超级管理员；但
“谁是低权/只读”不能只靠前端隐藏，必须有服务端落地的身份来源，
就是这个文件：调用方身份以 OCI API 用户 OCID 为准（当前 profile
正在用的 API 用户），角色存在服务端 JSON 里（0600，原子写），
与受保护名单（oci/protected_admins.py）分开存放、分开管理。

角色（四种）：
  - super_admin（超级管理员）：可管一切；对受保护账号的写操作
    仍被目标保护拦住（见 oci/iam_authz.py），管高级管理员须走
    额外确认（新建管理员接口要求 confirm=true）。
  - iam_admin（IAM 低权限管理员）：读账单、看用户、建/改/删普通
    用户、重置普通用户密码；不能动受保护高级管理员，不能建管理员、
    不能管组/策略/受保护名单/角色。
  - readonly（只读用户）：只看账单/用户/资源，无任何 IAM 写操作。
  - bot_api（Bot API 用户）：只做实例/卷/网络，不许管 IAM（连
    IAM 列表也不许看）。

角色解析规则（oci/iam_authz.py 用）：
  - 调用方 OCID 在受保护名单里 -> super_admin。
  - 受保护名单损坏 / 缺失且未开 bootstrap 开关 -> readonly
    （fail-closed，v2.27.2 H1）；显式 bootstrap 开关
    MBOT_PROTECTED_ADMINS_BOOTSTRAP=1 且名单缺失/为空时才视为
    super_admin（首次登记后名单非空，bootstrap 自动关闭）。
  - 否则查本文件：命中则用文件里的角色；没命中 -> readonly
    （fail closed：没登记过的调用方默认只读）。
  - Bot API 用户与低权用户由 M_Bot 在创建时顺手登记
    （create_bot_permission_user 记 bot_api，
    create_low_privilege_user 按授权记 iam_admin 或 readonly）；
    登记失败只记日志，不影响用户创建本身。

文件：默认 <项目根>/web/data/iam_roles.json（与受保护名单同目录，
web 与 bot 同机共用）；环境变量 MBOT_IAM_ROLES_FILE 可覆盖路径。
格式：{"version": 1, "roles": {"ocid1.user.oc1..xxxx": "iam_admin"}}。
完整 OCID 只存在服务端文件里，绝不进响应/日志（日志只留末 4 位）。
"""

import json
import logging
import os
import tempfile

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
IAM_ROLES_FILENAME = "iam_roles.json"
IAM_ROLES_ENV_VAR = "MBOT_IAM_ROLES_FILE"
IAM_ROLES_VERSION = 1
IAM_ROLES_FILE_MODE = 0o600
# =====================================================

# 角色名（对外接口与文件里都用这四个英文值）。
ROLE_SUPER_ADMIN = "super_admin"
ROLE_IAM_ADMIN = "iam_admin"
ROLE_READONLY = "readonly"
ROLE_BOT_API = "bot_api"

ROLES = (ROLE_SUPER_ADMIN, ROLE_IAM_ADMIN, ROLE_READONLY, ROLE_BOT_API)

ROLE_LABELS = {
    ROLE_SUPER_ADMIN: "超级管理员",
    ROLE_IAM_ADMIN: "IAM 低权限管理员",
    ROLE_READONLY: "只读用户",
    ROLE_BOT_API: "Bot API 用户",
}


def _project_root():
    """项目根目录（本文件在 oci/ 子目录下，往上取一级）。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_iam_roles_path():
    """默认角色文件路径：环境变量优先，否则 <项目根>/web/data/ 下的文件。"""
    override = os.environ.get(IAM_ROLES_ENV_VAR, "").strip()
    if override:
        return os.path.expanduser(override)
    return os.path.join(_project_root(), "web", "data", IAM_ROLES_FILENAME)


def _resolve_path(path=None):
    return os.path.expanduser(path) if path else default_iam_roles_path()


def _short(ocid):
    return "…%s" % ocid[-4:] if isinstance(ocid, str) and len(ocid) > 4 \
        else "…????"


def load_roles(path=None):
    """读角色表（{OCID: 角色}）；文件不存在/损坏时返回空 dict。"""
    resolved = _resolve_path(path)
    try:
        with open(resolved, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("IAM 角色表读取失败（%s：%s），按空表处理",
                       resolved, exc)
        return {}
    roles = {}
    raw = data.get("roles") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return {}
    for ocid, role in raw.items():
        if (isinstance(ocid, str) and ocid.startswith("ocid1.user.")
                and role in ROLES):
            roles[ocid.strip()] = role
        else:
            logger.warning("IAM 角色表里有非法条目，已忽略：…%s",
                           str(ocid)[-4:])
    return roles


def save_roles(roles, path=None):
    """原子写角色表（0600），返回写盘后的 dict。

    role 不在四种角色里时抛 ValueError，不写盘。
    """
    resolved = _resolve_path(path)
    cleaned = {}
    for ocid, role in (roles or {}).items():
        if not (isinstance(ocid, str)
                and ocid.startswith("ocid1.user.")):
            raise ValueError("角色表只接受 OCI 用户 OCID（ocid1.user.… 形态）")
        if role not in ROLES:
            raise ValueError("未知角色：%s（只允许 %s）"
                             % (role, ", ".join(ROLES)))
        cleaned[ocid.strip()] = role
    parent = os.path.dirname(resolved) or "."
    os.makedirs(parent, exist_ok=True)
    payload = json.dumps({"version": IAM_ROLES_VERSION,
                          "roles": dict(sorted(cleaned.items()))},
                         ensure_ascii=False, indent=2) + "\n"
    fd, tmp_path = tempfile.mkstemp(prefix=".iam_roles.", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, IAM_ROLES_FILE_MODE)
        os.replace(tmp_path, resolved)
        try:
            dir_fd = os.open(parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    try:
        os.chmod(resolved, IAM_ROLES_FILE_MODE)
    except OSError:
        pass
    return dict(cleaned)


def set_role(ocid, role, path=None):
    """给一个 OCID 登记/修改角色（幂等），返回新角色表。"""
    if not (isinstance(ocid, str) and ocid.startswith("ocid1.user.")):
        raise ValueError("只接受 OCI 用户 OCID（ocid1.user.… 形态）")
    if role not in ROLES:
        raise ValueError("未知角色：%s（只允许 %s）"
                         % (role, ", ".join(ROLES)))
    roles = load_roles(path)
    roles[ocid.strip()] = role
    return save_roles(roles, path)


def remove_role(ocid, path=None):
    """删掉一个 OCID 的角色登记（不存在时幂等），返回新角色表。"""
    roles = load_roles(path)
    roles.pop((ocid or "").strip(), None)
    return save_roles(roles, path)


def resolve_actor_role(actor_ocid, protected_ocids=None, roles=None,
                       path=None, protected_path=None):
    """按调用方 OCID 解析角色（fail closed，默认只读）。

    protected_ocids / roles 传 None 时现读磁盘；测试可传显式值。
    protected_ocids 显式传入时沿用旧语义（空名单 = 引导期放行，
    调用方自己对这个状态负责）；为 None 时走状态感知路径：
    名单损坏 -> readonly（fail-closed）；名单缺失/为空时只有
    显式 bootstrap 开关（MBOT_PROTECTED_ADMINS_BOOTSTRAP=1）
    才视为 super_admin，每次判定都记审计日志。
    path 是角色表路径；protected_path 是受保护名单路径（默认
    按环境变量解析，与 protected_admins 共用同一默认值）。
    """
    from oci.protected_admins import (
        LIST_STATUS_CORRUPT,
        is_protected_list_bootstrap_allowed,
        load_protected_admins_with_status,
    )

    if protected_ocids is not None:
        ocids = protected_ocids
        if not ocids:
            # 显式注入的空名单：调用方已声明“引导期”，沿用旧语义。
            return ROLE_SUPER_ADMIN
    else:
        ocids, status = load_protected_admins_with_status(protected_path)
        if status == LIST_STATUS_CORRUPT:
            logger.error("角色解析：受保护名单损坏，调用方 …%s 按只读"
                         "处理（fail-closed）",
                         _short(actor_ocid) if actor_ocid else "…????")
            return ROLE_READONLY
        if not ocids:
            if is_protected_list_bootstrap_allowed(protected_path):
                logger.warning(
                    "bootstrap 判定：受保护名单%s，调用方 …%s 暂按"
                    "超级管理员处理（一次性开关）",
                    "缺失" if status == "missing" else "为空",
                    _short(actor_ocid) if actor_ocid else "…????")
                return ROLE_SUPER_ADMIN
            logger.warning("角色解析：受保护名单%s且未开 bootstrap 开关，"
                           "调用方 …%s 按只读处理（fail-closed）",
                           "缺失" if status == "missing" else "为空",
                           _short(actor_ocid) if actor_ocid else "…????")
            return ROLE_READONLY
    if (isinstance(actor_ocid, str) and actor_ocid.strip()
            and actor_ocid.strip() in ocids):
        return ROLE_SUPER_ADMIN
    table = roles if roles is not None else load_roles(path)
    if isinstance(actor_ocid, str):
        role = table.get(actor_ocid.strip())
        if role in ROLES:
            return role
    return ROLE_READONLY
