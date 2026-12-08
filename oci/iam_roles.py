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
  - 角色表损坏（F2，v2.29.1）：文件存在但损坏时 set_role /
    remove_role 拒绝写盘（不拿损坏文件读出的空表覆盖全表），
    GET /api/iam/roles 明确返回异常状态；状态感知读取见
    load_roles_with_status()（与受保护名单的
    load_protected_admins_with_status 同款模式）。

文件：默认 <项目根>/web/data/iam_roles.json（与受保护名单同目录，
web 与 bot 同机共用）；环境变量 MBOT_IAM_ROLES_FILE 可覆盖路径。
格式：{"version": 1, "roles": {"ocid1.user.oc1..xxxx": "iam_admin"}}。
完整 OCID 只存在服务端文件里，绝不进响应/日志（日志只留末 4 位）。
"""

import fcntl
import json
import logging
import os
import tempfile
import threading
from contextlib import contextmanager

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
IAM_ROLES_FILENAME = "iam_roles.json"
IAM_ROLES_ENV_VAR = "MBOT_IAM_ROLES_FILE"
IAM_ROLES_VERSION = 1
IAM_ROLES_FILE_MODE = 0o600
# =====================================================

# load_roles_with_status() 返回的角色表状态（F2，v2.29.1；与
# oci/protected_admins.py 的 load_*_with_status 同款模式）。
ROLES_STATUS_MISSING = "missing"    # 文件不存在（从未初始化）
ROLES_STATUS_CORRUPT = "corrupt"    # 文件损坏 / 不可读 / 格式非法
ROLES_STATUS_PRESENT = "present"    # 文件存在且可解析（roles 可能为空）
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
    """默认角色文件路径：环境变量优先，否则 web.config.DATA_DIR 下的文件。

    DATA_DIR 可由 MBOT_WEB_DATA_DIR 覆盖（部署/测试副本用）；读不到
    web.config 时回退 <项目根>/web/data/ 下的文件。
    """
    override = os.environ.get(IAM_ROLES_ENV_VAR, "").strip()
    if override:
        return os.path.expanduser(override)
    try:
        from web import config as web_config
        return os.path.join(web_config.DATA_DIR, IAM_ROLES_FILENAME)
    except Exception:  # noqa: BLE001 - web.config 不可用时回退项目根
        return os.path.join(_project_root(), "web", "data", IAM_ROLES_FILENAME)


def _resolve_path(path=None):
    return os.path.expanduser(path) if path else default_iam_roles_path()


# ---------------- 跨进程写锁（H2，v2.29.2） ----------------
# set_role / remove_role 原先是无锁“读整表 → 改一条 → 原子写回”，
# 两个并发写互相覆盖：管理员把 X 从 super_admin 降为 readonly 的
# 同时另一条登记写后落盘，降级被整表覆盖、X 的 super_admin 被悄悄
# 保留（撤销失效，审计模拟脚本第 0 次迭代即复现）。现与
# tgbot/instance_credentials.py 的 _locked 同款：进程内线程锁 +
# fcntl.flock 跨进程锁，锁文件放角色表同目录（<角色表>.lock，
# 0600，永不删除），“查损坏 → 读表 → 写盘”全程持锁，锁内只读一次
# 表定状态（L2 的两次独立读 TOCTOU 微窗口随之消除）。
# chmod 0600 失败直接抛 OSError（L3，与 web/security.py
# atomic_write_json 看齐，不静默吞掉）。
_ROLES_LOCK = threading.Lock()


def _lock_path(path=None):
    """flock 锁文件路径（随角色表路径走，测试 patch 生效）。"""
    return _resolve_path(path) + ".lock"


@contextmanager
def _locked(path=None):
    """跨进程写锁：进程内线程锁 + fcntl.flock，读-改-写全程持锁。

    调用方须用锁内的 load_roles_with_status / save_roles（不自己
    再拿锁），否则同线程重入线程锁会死锁。
    """
    _ROLES_LOCK.acquire()
    try:
        lock_path = _lock_path(path)
        parent = os.path.dirname(lock_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        lock_file = open(lock_path, "a+", encoding="utf-8")
        try:
            os.chmod(lock_path, IAM_ROLES_FILE_MODE)
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
        finally:
            lock_file.close()
    finally:
        _ROLES_LOCK.release()


def _short(ocid):
    return "…%s" % ocid[-4:] if isinstance(ocid, str) and len(ocid) > 4 \
        else "…????"


def load_roles_with_status(path=None):
    """状态感知地读角色表，返回 ({OCID: 角色}, status)。

    status 为 ROLES_STATUS_MISSING（文件不存在）、
    ROLES_STATUS_CORRUPT（损坏 / 不可读 / 格式非法）或
    ROLES_STATUS_PRESENT（文件存在且可解析，roles 可能为空）。
    损坏时记 error 日志（损坏的角色表是安全事件：set_role /
    remove_role 据此拒绝写盘，绝不拿损坏文件读出的空表覆盖
    掉原来的登记）；缺失只记 debug（全新安装的正常状态）。
    表里个别非法条目只忽略并记 warning，不影响整体状态
    （与旧 load_roles 一致）。
    """
    resolved = _resolve_path(path)
    try:
        with open(resolved, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        logger.debug("IAM 角色表不存在（%s）：从未初始化", resolved)
        return {}, ROLES_STATUS_MISSING
    except (OSError, ValueError) as exc:
        logger.error("IAM 角色表读取失败（%s：%s），按损坏处理："
                     "写操作一律拒绝", resolved, exc)
        return {}, ROLES_STATUS_CORRUPT
    if not isinstance(data, dict):
        logger.error("IAM 角色表格式非法（%s：顶层不是对象），"
                     "按损坏处理：写操作一律拒绝", resolved)
        return {}, ROLES_STATUS_CORRUPT
    raw = data.get("roles")
    if not isinstance(raw, dict):
        logger.error("IAM 角色表格式非法（%s：roles 不是对象），"
                     "按损坏处理：写操作一律拒绝", resolved)
        return {}, ROLES_STATUS_CORRUPT
    roles = {}
    for ocid, role in raw.items():
        if (isinstance(ocid, str) and ocid.startswith("ocid1.user.")
                and role in ROLES):
            roles[ocid.strip()] = role
        else:
            logger.warning("IAM 角色表里有非法条目，已忽略：…%s",
                           str(ocid)[-4:])
    return roles, ROLES_STATUS_PRESENT


def load_roles(path=None):
    """读角色表（{OCID: 角色}）；文件不存在/损坏时返回空 dict。

    注意（F2，v2.29.1）：这个返回值无法区分“从未初始化”与
    “文件损坏”，绝不能单独作为写盘的依据——set_role /
    remove_role 写盘前一律走 load_roles_with_status()，文件
    损坏时拒绝写盘（否则一次损坏文件读出的空表就会把全表登记
    覆盖清空）。读路径（resolve_actor_role）用它没有问题：
    损坏时按空表解析，调用方默认只读，是 fail-closed。
    """
    roles, _status = load_roles_with_status(path)
    return roles


def _refuse_if_corrupt(path=None):
    """角色表文件存在但损坏时抛 ValueError（拒绝写盘）。

    缺失时放行（首次登记会新建文件）；完好时放行。
    """
    _roles, status = load_roles_with_status(path)
    if status == ROLES_STATUS_CORRUPT:
        raise ValueError(
            "IAM 角色表文件已损坏，拒绝写入新角色（直接改写会把"
            "全表登记清空）；请检查服务端角色表文件、修复或恢复"
            "备份后再重试。")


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
    # L3：chmod 0600 失败直接抛 OSError（与 atomic_write_json 看齐），
    # 不静默吞掉——权限没收拢的角色表一旦被别的进程读到就是泄露，
    # 调用方必须知道。
    os.chmod(resolved, IAM_ROLES_FILE_MODE)
    return dict(cleaned)


def set_role(ocid, role, path=None):
    """给一个 OCID 登记/修改角色（幂等），返回新角色表。

    F2（v2.29.1）：角色表文件存在但损坏时拒绝写盘（ValueError），
    绝不拿损坏文件读出的空表覆盖掉原来的登记；文件缺失时正常
    新建（首次登记）。
    H2（v2.29.2）：全程持 _locked() 跨进程锁，锁内只读一次表定
    状态（L2：旧的“_refuse_if_corrupt 查损坏 → load_roles 再读”
    是两次独立读，存在微窗口；现一次读表定状态，写盘也在锁内，
    并发写不再互相覆盖丢更新）。
    """
    if not (isinstance(ocid, str) and ocid.startswith("ocid1.user.")):
        raise ValueError("只接受 OCI 用户 OCID（ocid1.user.… 形态）")
    if role not in ROLES:
        raise ValueError("未知角色：%s（只允许 %s）"
                         % (role, ", ".join(ROLES)))
    with _locked(path):
        roles, status = load_roles_with_status(path)
        if status == ROLES_STATUS_CORRUPT:
            raise ValueError(
                "IAM 角色表文件已损坏，拒绝写入新角色（直接改写会把"
                "全表登记清空）；请检查服务端角色表文件、修复或恢复"
                "备份后再重试。")
        roles[ocid.strip()] = role
        return save_roles(roles, path)


def remove_role(ocid, path=None):
    """删掉一个 OCID 的角色登记（不存在时幂等），返回新角色表。

    F2（v2.29.1）：与 set_role 同款——角色表文件存在但损坏时
    拒绝写盘（ValueError），不拿空表覆盖全表。
    H2（v2.29.2）：全程持 _locked() 跨进程锁，锁内一次读表定状态。
    """
    with _locked(path):
        roles, status = load_roles_with_status(path)
        if status == ROLES_STATUS_CORRUPT:
            raise ValueError(
                "IAM 角色表文件已损坏，拒绝写入新角色（直接改写会把"
                "全表登记清空）；请检查服务端角色表文件、修复或恢复"
                "备份后再重试。")
        roles.pop((ocid or "").strip(), None)
        return save_roles(roles, path)


def resolve_actor_role(actor_ocid, protected_ocids=None, roles=None,
                       path=None, protected_path=None,
                       allow_empty_bootstrap=False):
    """按调用方 OCID 解析角色（fail closed，默认只读）。

    protected_ocids / roles 传 None 时现读磁盘；测试可传显式值。
    显式传入空名单时默认按损坏名单同等 fail-closed（只读），不再
    视为引导期放行；只有显式传 allow_empty_bootstrap=True（测试
    注入专用哨兵，生产调用绝不传）时才沿用旧语义返回 super_admin。
    为 None 时走状态感知路径：名单损坏 -> readonly（fail-closed）；
    名单缺失/为空时只有显式 bootstrap 开关
    （MBOT_PROTECTED_ADMINS_BOOTSTRAP=1）才视为 super_admin，
    每次判定都记审计日志。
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
            if allow_empty_bootstrap:
                # 测试注入专用：调用方显式声明“引导期”，沿用旧语义。
                # 生产路径绝不传此哨兵。
                logger.warning(
                    "角色解析：测试注入的空名单按引导期放行"
                    "（allow_empty_bootstrap=True），调用方 …%s 暂按"
                    "超级管理员处理",
                    _short(actor_ocid) if actor_ocid else "…????")
                return ROLE_SUPER_ADMIN
            # 显式空集 = 损坏名单同等 fail-closed：拒绝放行。
            logger.error(
                "角色解析：显式传入的受保护名单为空，调用方 …%s 按只读"
                "处理（fail-closed；测试注入须显式传"
                " allow_empty_bootstrap=True）",
                _short(actor_ocid) if actor_ocid else "…????")
            return ROLE_READONLY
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
