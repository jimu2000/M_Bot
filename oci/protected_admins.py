#!/usr/bin/env python3
"""高级管理员（受保护账户）名单与统一校验——OCI IAM P0 保护共享模块。

本模块是 web 面板、Telegram 机器人、MCP 三端共用的唯一校验入口：
所有删/改/建凭据/改组操作在碰 OCI 之前，都要先过这里的
is_protected_admin() / require_not_protected_admin()。

为什么只按 OCID 判断，不按用户名：
  - OCI 用户名可以重命名（删了重建同名用户拿到的就是新 OCID），
    也可以新建同名用户；按名字判断会被“改名 / 同名”绕过。
  - OCID 是用户身份的唯一标识，删用户重建必然换 OCID；名单里
    只认 OCID，改名、同名、改组都绕不过去。

名单落盘：
  - 默认文件 <项目根目录>/web/data/protected_admins.json
    （web 与 bot 同机同目录，共用同一份名单；可用环境变量
    MBOT_PROTECTED_ADMINS_FILE 覆盖路径）。
  - JSON 格式：{"version": 1, "ocids": ["ocid1.user.oc1..xxxx", ...]}。
  - 原子写：同目录临时文件 + os.replace；文件权限 0600。
  - 文件不存在 = 名单为空 = 保护未启用（引导期）；一旦名单非空，
    保护立即生效。不要提交真实 OCID 进仓库——文件本身不进版本
    控制，示例只用 ocid1.user.oc1..xxxx 占位符。

  fail-closed（v2.27.2，第五份审计 H1）：
  - “名单为空就放行”只发生在显式 bootstrap 时：名单文件损坏 /
    不可读时一律 fail-closed（拒绝全部管理员操作并记 error 日志），
    绝不再按空名单处理；名单文件从未出现（缺失）且未开 bootstrap
    开关时同样拒绝管理员操作——“从未初始化”与“损坏”都不能默认
    当成“没有高级管理员”。
  - bootstrap 只允许显式一次性开关：环境变量
    MBOT_PROTECTED_ADMINS_BOOTSTRAP=1，且名单文件缺失、或存在
    但为空（ocids 为空列表）时才生效；名单文件一旦存在且非空就
    不再 bootstrap（首次登记后自动关闭）。每次 bootstrap 判定
    都记一条审计日志（允许 / 拒绝都记）。
  - load_protected_admin_ocids() 本身仍在损坏/缺失时返回空集
    （目标保护查名单时“查不到”按“不是受保护账号”处理是安全的），
    但它绝不能单独作为管理员授权的依据；管理员授权一律走
    load_protected_admins_with_status() / caller_may_manage_admins()
    / resolve_actor_role() 的状态感知路径。

调用方身份（caller_ocid）：
  - 指当前 OCI profile 正在用的 API 用户 OCID
    （get_profile_user_id(profile) 读配置文件得到）。
  - 列表可见性：只有 caller 自己在受保护名单里时，才能在 M_Bot
    的列表接口里看到受保护账号；其他调用方看到的是过滤后的列表。
  - 管理员组操作（新建管理员 / 把用户加进 Administrators 组）：
    名单非空时只有受保护调用方可以做；名单为空/缺失/损坏时一律
    fail-closed（拒绝），除非显式开了 bootstrap 开关
    MBOT_PROTECTED_ADMINS_BOOTSTRAP=1 且名单尚未初始化（文件
    缺失或为空）——见 caller_may_manage_admins()。

目标账户保护是绝对的：
  - require_not_protected_admin() 不看调用方是谁——即使调用方
    自己也是高级管理员，也不能通过 M_Bot 修改/删除另一个受保护
    账号；要改受保护账号请去 OCI 控制台，或先把该 OCID 移出名单。
    这样“删受保护账号”在 M_Bot 里没有例外分支可钻。
  - 日志与报错里绝不出现完整 OCID，只留末 4 位（short_ocid）。

OCI Policy 的边界（见本文件末尾的模板函数注释）：
  - OCI Policy 语言没有“按目标 OCID 排除”的写法，manage users
    一给就是整个租户；所以“低权用户不能碰高级管理员”这一层只能
    靠 M_Bot 后端强制执行，Policy 只能做到“给多大范围的粗权限”。
  - 账单读取与用户管理分开授权：读账单只给 read usage-report，
    不给 manage users；管用户只给 manage users，不给 manage
    groups / policies / all-resources（否则低权用户能把自己加进
    Administrators 组自我提权）。
"""

import fcntl
import json
import logging
import os
import tempfile
import threading
from contextlib import contextmanager

from oci import _rust

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# 受保护名单文件名（放在 web/data/ 下，与面板服务端状态放一起）。
PROTECTED_ADMINS_FILENAME = "protected_admins.json"
# 覆盖名单路径的环境变量（测试与部署时用）。
PROTECTED_ADMINS_ENV_VAR = "MBOT_PROTECTED_ADMINS_FILE"
# 名单文件 JSON 的版本号（以后改格式时升级）。
PROTECTED_ADMINS_VERSION = 1
# 受保护名单文件权限（只允许属主读写）。
PROTECTED_ADMINS_FILE_MODE = 0o600
# bootstrap 一次性开关的环境变量（v2.27.2 H1）：只有显式设为 "1"
# 才允许在名单文件缺失/为空时把调用方暂按超级管理员放行；名单
# 文件一旦存在且非空、或损坏/不可读时，开关无效。
PROTECTED_ADMINS_BOOTSTRAP_ENV_VAR = "MBOT_PROTECTED_ADMINS_BOOTSTRAP"
# load_protected_admins_with_status() 返回的名单状态。
LIST_STATUS_MISSING = "missing"    # 文件不存在（从未初始化）
LIST_STATUS_CORRUPT = "corrupt"    # 文件损坏 / 不可读 / 格式非法
LIST_STATUS_PRESENT = "present"    # 文件存在且可解析（ocids 可能为空）
# =====================================================


class ProtectedAdminError(ValueError):
    """目标是受保护的高级管理员，或调用方无权做管理员级操作。

    继承 ValueError：web 路由与机器人现有的 except ValueError
    分支会把它映射成 400 / 友好提示，不用每处再加 except。
    """


def _project_root():
    """项目根目录（本文件在 oci/ 子目录下，往上取一级）。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_protected_admins_path():
    """默认名单路径：环境变量优先，否则 web.config.DATA_DIR 下的文件。

    DATA_DIR 可由 MBOT_WEB_DATA_DIR 覆盖（部署/测试副本用）；读不到
    web.config 时回退 <项目根>/web/data/ 下的文件。
    """
    override = os.environ.get(PROTECTED_ADMINS_ENV_VAR, "").strip()
    if override:
        return os.path.expanduser(override)
    try:
        from web import config as web_config
        return os.path.join(web_config.DATA_DIR, PROTECTED_ADMINS_FILENAME)
    except Exception:  # noqa: BLE001 - web.config 不可用时回退项目根
        return os.path.join(_project_root(), "web", "data",
                            PROTECTED_ADMINS_FILENAME)


def _resolve_path(path=None):
    return os.path.expanduser(path) if path else default_protected_admins_path()


# ---------------- 跨进程写锁（H2，v2.29.2） ----------------
# add/remove_protected_admin_ocid 原先是与 iam_roles.set_role 同款
# 无锁读-改-写，并发写互相覆盖丢更新。现与 iam_roles._locked、
# tgbot/instance_credentials.py 的 _locked 同款：进程内线程锁 +
# fcntl.flock 跨进程锁，锁文件放名单同目录（<名单>.lock，0600，
# 永不删除），读-改-写全程持锁。chmod 0600 失败直接抛 OSError
# （L3，与 web/security.py atomic_write_json 看齐）。
_PROTECTED_ADMINS_LOCK = threading.Lock()


def _lock_path(path=None):
    """flock 锁文件路径（随名单路径走，测试 patch 生效）。"""
    return _resolve_path(path) + ".lock"


@contextmanager
def _locked(path=None):
    """跨进程写锁：进程内线程锁 + fcntl.flock，读-改-写全程持锁。

    调用方须用锁内的 load_protected_admins_with_status /
    save_protected_admin_ocids（不自己再拿锁），否则同线程重入
    线程锁会死锁。
    """
    _PROTECTED_ADMINS_LOCK.acquire()
    try:
        lock_path = _lock_path(path)
        parent = os.path.dirname(lock_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        lock_file = open(lock_path, "a+", encoding="utf-8")
        try:
            os.chmod(lock_path, PROTECTED_ADMINS_FILE_MODE)
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
        finally:
            lock_file.close()
    finally:
        _PROTECTED_ADMINS_LOCK.release()


def _is_valid_user_ocid_py(ocid):
    if not isinstance(ocid, str):
        return False
    ocid = ocid.strip()
    return ocid.startswith("ocid1.user.") and len(ocid) > len("ocid1.user.") \
        and not any(ch.isspace() for ch in ocid)


def is_valid_user_ocid(ocid):
    """粗格式校验：是不是像 OCI 用户 OCID（ocid1.user.…）。

    只做形态检查，不调 OCI；写名单时用它挡掉手误填错的值。
    纯判定双跑 batch21/is_valid_user_ocid；非 ASCII（Unicode
    空白 isspace 语义不同）只走 Python。
    """
    if _rust.ascii_or_none(ocid):
        return _rust.dispatch(
            "batch21", "is_valid_user_ocid", {"ocid": ocid},
            lambda: _is_valid_user_ocid_py(ocid))
    return _is_valid_user_ocid_py(ocid)


def _short_ocid_py(ocid):
    if not isinstance(ocid, str) or not ocid:
        return "…????"
    ocid = ocid.strip()
    return "…%s" % ocid[-4:] if len(ocid) > 4 else "…????"


def short_ocid(ocid):
    """日志/报错里用的 OCID 缩写：只留末 4 位，完整 OCID 绝不外泄。

    纯判定双跑 batch21/short_ocid；非 ASCII 只走 Python。
    """
    if _rust.ascii_or_none(ocid):
        return _rust.dispatch(
            "batch21", "short_ocid", {"ocid": ocid},
            lambda: _short_ocid_py(ocid))
    return _short_ocid_py(ocid)


def load_protected_admin_ocids(path=None):
    """读受保护 OCID 名单（frozenset）。

    文件不存在 / 内容损坏 / 不是合法 JSON 时返回空集并记警告。
    注意（v2.27.2 H1）：这个返回值绝不能单独作为管理员授权的
    依据——损坏时返回空集不代表“没有高级管理员”；管理员授权
    请用 load_protected_admins_with_status() 区分缺失与损坏。
    目标保护（is_protected_admin）用它没有问题：查不到名单时
    目标按“不受保护”处理，而授权层已先 fail-closed 拦住写操作。
    """
    ocids, _status = load_protected_admins_with_status(path)
    return ocids


def load_protected_admins_with_status(path=None):
    """状态感知地读受保护 OCID 名单，返回 (frozenset, status)。

    status 为 LIST_STATUS_MISSING（文件不存在）、
    LIST_STATUS_CORRUPT（损坏/不可读/格式非法）或
    LIST_STATUS_PRESENT（文件存在且可解析，ocids 可能为空）。
    损坏时记 error 日志（不再是 warning：损坏的名单是安全事件，
    管理员授权层据此 fail-closed）；缺失只记 debug（全新安装
    的正常状态，是否放行由 bootstrap 开关决定）。
    P2（v2.29.2）：ocids 字段必须存在且为 list，列表里任一条目
    必须是通过 is_valid_user_ocid 的 OCID——字段缺失 / 类型错误
    （如字符串，逐字符遍历会静默丢成空集）/ 含非法条目时一律判
    CORRUPT，不再静默忽略后留一张 PRESENT 的空名单（空名单 +
    bootstrap 开关会把调用方解析成 super_admin，是 fail-closed
    设计的洞）。bootstrap 只允许“文件缺失”或“格式完全合法且
    ocids: []”两种状态。
    """
    resolved = _resolve_path(path)
    try:
        with open(resolved, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        logger.debug("受保护管理员名单不存在（%s）：从未初始化",
                     resolved)
        return frozenset(), LIST_STATUS_MISSING
    except (OSError, ValueError) as exc:
        logger.error("受保护管理员名单读取失败（%s：%s），按损坏处理："
                     "管理员操作一律拒绝", resolved, exc)
        return frozenset(), LIST_STATUS_CORRUPT
    if isinstance(data, dict):
        # P2：ocids 必须存在且为 list。旧代码 `data.get("ocids") or []`
        # 会把字符串当成可遍历序列逐字符处理、非法字符静默忽略后
        # 返回 PRESENT 的空集，bootstrap 开关一开就等于放行。
        if "ocids" not in data or not isinstance(data.get("ocids"), list):
            logger.error("受保护管理员名单格式非法（%s：ocids 字段缺失"
                         "或不是列表），按损坏处理：管理员操作一律拒绝",
                         resolved)
            return frozenset(), LIST_STATUS_CORRUPT
        raw = data["ocids"]
    elif isinstance(data, list):  # 兼容旧格式：顶层直接是 OCID 列表
        raw = data
    else:
        logger.error("受保护管理员名单格式非法（%s：顶层不是对象/列表），"
                     "按损坏处理：管理员操作一律拒绝", resolved)
        return frozenset(), LIST_STATUS_CORRUPT
    ocids = set()
    for item in raw:
        # P2：任一非法条目即判整表损坏，不再静默忽略——静默忽略会
        # 把“名单里有一条坏数据”洗成“名单为空”，再经 bootstrap
        # 开关放行成 super_admin。
        if not is_valid_user_ocid(item):
            logger.error(
                "受保护管理员名单格式非法（%s：含非法 OCID 条目 …%s），"
                "按损坏处理：管理员操作一律拒绝", resolved,
                item.strip()[-4:] if isinstance(item, str) and item.strip()
                else "????")
            return frozenset(), LIST_STATUS_CORRUPT
        ocids.add(item.strip())
    return frozenset(ocids), LIST_STATUS_PRESENT


def is_protected_list_bootstrap_allowed(path=None):
    """当前是否允许 bootstrap（显式一次性开关 + 名单尚未初始化）。

    允许的条件（缺一不可）：
      1. 环境变量 MBOT_PROTECTED_ADMINS_BOOTSTRAP=1；
      2. 名单文件缺失（从未初始化），或存在但 ocids 为空；
      3. 名单文件不损坏（损坏时开关无效，fail-closed）。
    P2（v2.29.2）：第 2 条的“存在但为空”只认格式完全合法且
    ocids: [] 的文件——ocids 字段缺失/类型错误/含非法条目时
    load_protected_admins_with_status 已判 CORRUPT，第 3 条拦住，
    不会走到这里放行。
    名单文件一旦存在且非空，bootstrap 自动关闭（首次登记后即关）。
    本函数本身不记日志；调用它的授权函数在每次 bootstrap 判定
    时记一条审计日志（允许/拒绝都记）。
    """
    if os.environ.get(PROTECTED_ADMINS_BOOTSTRAP_ENV_VAR, "") != "1":
        return False
    _ocids, status = load_protected_admins_with_status(path)
    if status == LIST_STATUS_CORRUPT:
        return False
    if status == LIST_STATUS_MISSING:
        return True
    return not _ocids


def save_protected_admin_ocids(ocids, path=None):
    """原子写受保护 OCID 名单（0600），返回写盘后的 frozenset。

    非法 OCID（不是 ocid1.user.… 形态）直接抛 ValueError，不写盘。
    写盘方式：同目录 mkstemp 临时文件 -> 写 JSON -> fsync -> chmod
    0600 -> os.replace 原子替换；失败时删临时文件，不留半截文件。
    """
    resolved = _resolve_path(path)
    cleaned = set()
    for item in (ocids or []):
        if not is_valid_user_ocid(item):
            raise ValueError("受保护名单只接受 OCI 用户 OCID"
                             "（ocid1.user.… 形态），非法值已拒绝写盘")
        cleaned.add(item.strip())
    parent = os.path.dirname(resolved) or "."
    os.makedirs(parent, exist_ok=True)
    payload = json.dumps({"version": PROTECTED_ADMINS_VERSION,
                          "ocids": sorted(cleaned)},
                         ensure_ascii=False, indent=2) + "\n"
    fd, tmp_path = tempfile.mkstemp(prefix=".protected_admins.",
                                    dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, PROTECTED_ADMINS_FILE_MODE)
        os.replace(tmp_path, resolved)
        try:
            dir_fd = os.open(parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass  # 目录 fsync 在部分文件系统上不支持，写盘本身已完成
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    # L3：chmod 0600 失败直接抛 OSError（与 atomic_write_json 看齐），
    # 不静默吞掉——权限没收拢的名单一旦被别的进程读到就是泄露，
    # 调用方必须知道。
    os.chmod(resolved, PROTECTED_ADMINS_FILE_MODE)
    return frozenset(cleaned)


def add_protected_admin_ocid(ocid, path=None):
    """把一个 OCID 加进受保护名单（已存在时幂等），返回新名单。

    H2（v2.29.2）：全程持 _locked() 跨进程锁，锁内一次读表定状态
    （名单损坏时拒绝写盘，不拿损坏文件读出的空集覆盖全表——与
    iam_roles.set_role 的 F2 同款 fail-closed）。
    """
    if not is_valid_user_ocid(ocid):
        raise ValueError("只接受 OCI 用户 OCID（ocid1.user.… 形态）")
    with _locked(path):
        current, status = load_protected_admins_with_status(path)
        if status == LIST_STATUS_CORRUPT:
            raise ValueError(
                "受保护管理员名单文件已损坏，拒绝写入（直接改写会把"
                "全表登记清空）；请检查服务端名单文件、修复或恢复"
                "备份后再重试。")
        current = set(current)
        current.add(ocid.strip())
        return save_protected_admin_ocids(current, path)


def remove_protected_admin_ocid(ocid, path=None):
    """把一个 OCID 移出受保护名单（不存在时幂等），返回新名单。

    H2（v2.29.2）：全程持 _locked() 跨进程锁，锁内一次读表定状态；
    名单损坏时拒绝写盘（同 add_protected_admin_ocid）。
    """
    with _locked(path):
        current, status = load_protected_admins_with_status(path)
        if status == LIST_STATUS_CORRUPT:
            raise ValueError(
                "受保护管理员名单文件已损坏，拒绝写入（直接改写会把"
                "全表登记清空）；请检查服务端名单文件、修复或恢复"
                "备份后再重试。")
        current = set(current)
        current.discard((ocid or "").strip())
        return save_protected_admin_ocids(current, path)


def is_protected_admin(ocid, protected_ocids=None, path=None):
    """目标 OCID 是不是受保护的高级管理员（只按 OCID 判断，不看名字）。

    protected_ocids 传 None 时现读磁盘名单；传集合时用传入的集合
    （测试与“一次请求只读一次盘”的调用方用）。空字符串 / 非字符串
    一律返回 False（不存在的身份不可能受保护）。
    """
    if not isinstance(ocid, str) or not ocid.strip():
        return False
    # 名单读取（IO）在 dispatch 前由 Python 完成；判定双跑
    # batch21/is_protected_admin。非 ASCII 名单/目标只走 Python。
    ocids = (protected_ocids if protected_ocids is not None
             else load_protected_admin_ocids(path))
    if _rust.ascii_str(ocid) and isinstance(
            ocids, (set, frozenset, list, tuple)) and all(
            _rust.ascii_str(x) for x in ocids):
        return _rust.dispatch(
            "batch21", "is_protected_admin",
            {"ocid": ocid, "protected": sorted(ocids)},
            lambda: ocid.strip() in ocids)
    return ocid.strip() in ocids


def require_not_protected_admin(ocid, protected_ocids=None, path=None):
    """目标是受保护账号时抛 ProtectedAdminError，否则静默通过。

    所有删/改/建凭据/改组入口在调 OCI 之前都要先调这个函数。
    不看调用方：受保护账号在 M_Bot 里就是不能改（见模块 docstring）。
    """
    # 写护栏扳机：判定双跑 batch21/require_not_protected，名单
    # 读取在 dispatch 前、抛错在 dispatch 后，均由 Python 执行。
    ocids = (protected_ocids if protected_ocids is not None
             else load_protected_admin_ocids(path))

    def _py():
        if isinstance(ocid, str) and ocid.strip() \
                and ocid.strip() in ocids:
            return [False,
                    "受保护的高级管理员账号（%s）不能在 M_Bot 里修改、"
                    "删除或增删凭据；请在 OCI 控制台操作，或先由高级"
                    "管理员把它移出受保护名单。" % _short_ocid_py(ocid)]
        return [True, ""]

    if _rust.ascii_or_none(ocid) and isinstance(
            ocids, (set, frozenset, list, tuple)) and all(
            _rust.ascii_str(x) for x in ocids):
        ok, message = _rust.dispatch(
            "batch21", "require_not_protected",
            {"ocid": ocid, "protected": sorted(ocids)}, _py)
    else:
        ok, message = _py()
    if not ok:
        raise ProtectedAdminError(message)


def caller_may_manage_admins(caller_ocid, protected_ocids=None, path=None,
                             allow_empty_bootstrap=False):
    """调用方能不能做管理员级操作（新建管理员 / 加进 Administrators 组）。

    v2.27.2 H1（fail-closed）：
      - protected_ocids 显式传入且为空时默认按损坏名单同等
        fail-closed（返回 False）；只有显式传
        allow_empty_bootstrap=True（测试注入专用哨兵，生产调用
        绝不传）时才沿用旧语义放行。
      - protected_ocids 为 None（现读磁盘，生产路径）：
        名单损坏 -> False（error 日志已在读盘时记）；
        名单非空 -> 只有调用方自己也在名单里才 True；
        名单缺失/为空 -> 只有显式 bootstrap 开关开了才 True，
        每次判定都记一条审计日志；开关没开时 False。
    """
    if protected_ocids is not None:
        ocids = protected_ocids
        if not ocids:
            if allow_empty_bootstrap:
                logger.warning(
                    "管理员操作判定：测试注入的空名单按引导期放行"
                    "（allow_empty_bootstrap=True）")
                return True
            logger.error(
                "拒绝管理员操作：显式传入的受保护名单为空"
                "（fail-closed；测试注入须显式传"
                " allow_empty_bootstrap=True）")
            return False
        if not isinstance(caller_ocid, str) or not caller_ocid.strip():
            return False
        return caller_ocid.strip() in ocids
    ocids, status = load_protected_admins_with_status(path)
    if status == LIST_STATUS_CORRUPT:
        logger.error("拒绝管理员操作：受保护名单损坏，无法确认调用方"
                     "身份（fail-closed）")
        return False
    if ocids:
        if not isinstance(caller_ocid, str) or not caller_ocid.strip():
            return False
        return caller_ocid.strip() in ocids
    if is_protected_list_bootstrap_allowed(path):
        logger.warning("bootstrap 判定：受保护名单%s，调用方 …%s 按"
                       "超级管理员放行（一次性开关 %s=1）",
                       "缺失" if status == LIST_STATUS_MISSING else "为空",
                       short_ocid(caller_ocid or "")[1:],
                       PROTECTED_ADMINS_BOOTSTRAP_ENV_VAR)
        return True
    logger.warning("拒绝管理员操作：受保护名单%s且未开 bootstrap 开关"
                   "（%s=1），调用方 …%s 按非管理员处理（fail-closed）",
                   "缺失" if status == LIST_STATUS_MISSING else "为空",
                   PROTECTED_ADMINS_BOOTSTRAP_ENV_VAR,
                   short_ocid(caller_ocid or "")[1:])
    return False


def require_caller_may_manage_admins(caller_ocid, protected_ocids=None,
                                     path=None, allow_empty_bootstrap=False):
    """调用方无权做管理员级操作时抛 ProtectedAdminError。"""
    if caller_may_manage_admins(caller_ocid, protected_ocids, path,
                                allow_empty_bootstrap):
        return
    raise ProtectedAdminError(
        "只有受保护的高级管理员可以新建管理员账号或把用户加进 "
        "Administrators 组；低权账号请用低权用户入口，"
        "或请高级管理员操作。")


def filter_protected_users(users, caller_ocid=None, protected_ocids=None,
                          path=None):
    """列表接口过滤：非高级管理员看不到受保护账号。

    返回 (visible_users, hidden_count)：
      - caller_ocid 在受保护名单里 -> 全部可见，hidden_count=0；
      - 否则 -> 滤掉名单里的账号，hidden_count 是滤掉的数量；
      - caller 未知（None）-> 按非高级管理员处理（fail closed）。
    不修改传入的 users 列表；每项只要 id 在名单里就滤掉（不看名字，
    所以重命名/同名都不会让受保护账号漏出来或让普通账号被误滤）。
    """
    ocids = (protected_ocids if protected_ocids is not None
             else load_protected_admin_ocids(path))
    if not ocids:
        return list(users or []), 0
    privileged = (isinstance(caller_ocid, str) and caller_ocid.strip()
                  and caller_ocid.strip() in ocids)
    if privileged:
        return list(users or []), 0
    visible = []
    hidden = 0
    for user in (users or []):
        uid = user.get("id") if isinstance(user, dict) else None
        if isinstance(uid, str) and uid.strip() in ocids:
            hidden += 1
            logger.debug("列表已隐藏受保护账号 …%s", short_ocid(uid)[1:])
            continue
        visible.append(user)
    return visible, hidden
