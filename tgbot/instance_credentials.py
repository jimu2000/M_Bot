#!/usr/bin/env python3
"""按实例存 root 密码（实例凭据库）：开机成功后把 root 密码按实例 OCID 存起来，供之后 SSH 用。

用户决定（2026-01-05，明确推翻旧规则）：机器人要自己记住每台实例的
IP 和 root 密码，否则开机后、DD 后没法 SSH 登录（包括之后 DD 完成后
SSH 进去追加上传的 SSH 公钥那一步）。旧规则“密码绝不落盘、面板不存
密码”即日起作废，改为：密码只存这个服务端文件，绝不发给浏览器、
绝不记日志、绝不进通知与任务导出。

  - save_credential：开机成功后调用（机器人端与网页端各一处），
    用已生成的那个密码，不另生成。
  - get_root_password / resolve_root_password：SSH 与 DD 步骤取密码
    用；resolve 先看环境变量固定密码（MBOT_FIXED_ROOT_PASSWORD，
    仍优先），再看本库。
  - delete_credential / prune_credentials：实例终止时删条目。
  - 凭据文件 tgbot/data/instance_credentials.json：
    {实例 OCID: {ip, root_password, updated_at, instance_name}}；
    文件 0600，只供 .160 上的 bot / web 服务端进程读。

安全红线：本模块的任何函数都不记密码、不记 IP 到日志（只记实例
ID 后 4 位）；没有任何接口把本库内容返回给前端（任务记录的公开
视图本来就不含密码；本库也不进任务记录）。

P0-10（v2.43.2）：root 密码 at-rest 加密——
  - 落盘的 root_password 一律用 Fernet（AES-128-CBC + HMAC-SHA256，
    cryptography 库）加密，格式 `enc:v1:<token>`；密钥来源按顺序：
    环境变量 MBOT_CREDENTIAL_KEY → env 文件同名项 → 数据目录下
    自动生成的 .credential_key 文件（0600，首次使用时生成）。
    密钥未配置时自动生成密钥文件，不锁死既有部署；加密不可用
    （cryptography 未安装 / 密钥损坏）时退回明文落盘并记 warning，
    既有凭据仍可读——宁可分步，不要硬切。
  - 读盘时发现旧明文条目就地迁移：加密后写回并记日志（只记条数）。
  - 抢机未出实例前的密码另存“待取回凭据”（键 `pending:<ref>`，
    同样加密）：grab_spec 里只存引用，不存明文（见
    tgbot/task_store.build_grab_spec）；抢机成功、密码按实例存好
    后删除待取回条目；过期（7 天）未取回的由新待取回凭据创建时
    顺带清理；prune_credentials 永不删待取回条目。
"""

import base64
import binascii
import fcntl
import json
import logging
import os
import re
import secrets
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from tgbot import config as bot_config
from tgbot._secure_io import (atomic_write_json, audit_file_mode,
                              ensure_dir_mode)

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# Instance credentials file (same directory as cpu_models.json / bark.json). 实例凭据文件（与 cpu_models.json / bark.json 同目录）。
CREDENTIALS_FILE = os.path.join(bot_config.DATA_DIR,
                                "instance_credentials.json")
# Fixed root password policy (MBOT_FIXED_ROOT_PASSWORD): minimum
# length and allowed charset; weaker values are rejected at creation
# time (boot_form.generate_root_password) and warned about at
# resolve time. 固定 root 密码策略：最短长度与字符集；过弱的值在
# 创建时拒绝（generate_root_password），解析时告警。
FIXED_ROOT_PASSWORD_MIN_LENGTH = 12
# Allowed charset: printable ASCII except whitespace, backtick and
# backslash (those break cloud-init chpasswd / shell quoting).
# 可打印 ASCII（33-126），但排除反引号（0x60）与反斜杠（0x5C）。
FIXED_ROOT_PASSWORD_RE = re.compile(r"^[!-~]+$")
FIXED_ROOT_PASSWORD_FORBIDDEN = ("`", "\\")
# ================= at-rest 加密（P0-10，v2.43.2） =================
# Credential encryption key: env var first, then the same name in the
# env file, then an auto-generated key file next to the credentials
# file (0600, created on first use). 凭据加密密钥：环境变量优先，
# 其次 env 文件同名项，最后是凭据文件同目录自动生成的密钥文件
# （0600，首次使用时生成）。
CREDENTIAL_KEY_ENV_VAR = "MBOT_CREDENTIAL_KEY"
CREDENTIAL_KEY_FILENAME = ".credential_key"
# Encrypted password format: "enc:v1:<Fernet token>". Anything else
# in root_password is treated as legacy plaintext and migrated on
# load. 加密后格式：`enc:v1:<Fernet token>`；其余值视为旧明文，读盘
# 时迁移。
ENCRYPTED_PASSWORD_PREFIX = "enc:v1:"
# Pending (not-yet-created-instance) credential key prefix and TTL:
# grab_spec only stores the reference, never the password itself.
# 待取回凭据的键前缀与有效期：grab_spec 只存引用，不存密码本身。
PENDING_KEY_PREFIX = "pending:"
PENDING_REF_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
PENDING_CREDENTIAL_TTL_SECONDS = 7 * 24 * 3600
# Whether the "encryption unavailable, storing plaintext" warning has
# been logged in this process (log once, don't spam). “加密不可用，
# 退回明文”警告是否已在本进程记过一次（只记一次）。
_CRYPTO_UNAVAILABLE_WARNED = False
# =====================================================


# Cache file read/write lock: the bot and the web panel both write this file (each creation saves one entry), so load-modify-write must be serialized, or two instances created at once would overwrite each other's entries. 读写锁：机器人与网页端都会写这个文件（每次开机存一条），load-modify-write 必须串行，否则同时开两台会互相覆盖。
# 线程锁只在进程内有效（2026-01-07 审计 M11）：bot 与 web 是两个
# 进程，都会调 save_credential，两个进程同时读-改-写会互相丢条目。
# 所以读-改-写全程改持跨进程文件锁（fcntl.flock，与
# tgbot/task_store.py 的 _locked 同款模式）：锁文件是
# instance_credentials.json.lock（放 DATA_DIR，与数据文件同目录，
# 0600，永久保留不删除——删锁文件会破坏其他进程正持有的 flock；
# 锁文件本身不含任何凭据数据）。进程内仍先拿线程锁（同进程两线程
# 串行，避免同一进程内 flock 重入的语义坑），再拿 flock。
_CREDENTIALS_LOCK = threading.Lock()
# Whether the startup permission self-check has run in this process.
# 启动权限自检是否已在本进程跑过（只跑一次）。
_AUDITED = False


def _lock_path():
    """flock 锁文件路径（随 CREDENTIALS_FILE 走，测试 patch 生效）。"""
    return CREDENTIALS_FILE + ".lock"


@contextmanager
def _locked():
    """跨进程写锁：进程内线程锁 + fcntl.flock，读-改-写全程持锁。

    锁文件以 0600 建（与数据文件同权限）；chmod 失败直接抛 OSError
    （L3，v2.29.2：与 web/security.py atomic_write_json 看齐，
    不再只记 warning——锁文件权限收紧失败调用方必须知道）。
    调用方须用 _load_unlocked / _save_unlocked（不自己再拿锁），
    否则同线程重入线程锁会死锁。
    """
    _CREDENTIALS_LOCK.acquire()
    try:
        parent = os.path.dirname(_lock_path())
        if parent:
            ensure_dir_mode(parent)
        lock_file = open(_lock_path(), "a+", encoding="utf-8")
        try:
            os.chmod(_lock_path(), 0o600)
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
        finally:
            lock_file.close()
    finally:
        _CREDENTIALS_LOCK.release()


def _credential_key_file():
    """自动生成的密钥文件路径（随 CREDENTIALS_FILE 走，测试 patch 生效）。"""
    return os.path.join(os.path.dirname(CREDENTIALS_FILE),
                        CREDENTIAL_KEY_FILENAME)


def _read_env_file_value(name):
    """从 env 文件读一项（与 tgbot/confirm.py 的哈希读取同款做法）。

    env 变量优先由调用方处理；这里只读文件。文件不存在/读不到
    返回 ""。
    """
    try:
        from web import config as web_config
        env_file = web_config.ENV_FILE
    except Exception:  # noqa: BLE001 - web.config 不可用时回退默认路径
        env_file = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            ".rbot-clone.env")
    try:
        with open(env_file, encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        return ""
    return ""


def _load_or_create_key_file(path):
    """读密钥文件（Fernet key，base64 文本）；不存在时生成并以 0600 写盘。

    生成全程持 <path>.lock 的 flock（与 task_store 的签名密钥同款），
    两进程同时首次生成时不再各写一把不同的密钥。既存文件内容不是
    合法 Fernet key 时返回 None（不擅自覆盖——覆盖会让已加密的条目
    永远解不开；调用方退回明文并告警）。
    """
    parent = os.path.dirname(path)
    if parent:
        ensure_dir_mode(parent)
    lock_path = path + ".lock"
    with open(lock_path, "a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            try:
                with open(path, "rb") as f:
                    key = f.read().strip()
            except OSError:
                key = b""
            if key:
                try:
                    _validate_fernet_key(key)
                except ValueError:
                    # 既存文件内容非法：绝不擅自覆盖重写——覆盖会让已
                    # 加密的条目永远解不开；返回 None，调用方退回明文
                    # 并告警，等管理员处理密钥文件。
                    logger.error("凭据密钥文件内容非法（不是合法 Fernet "
                                 "key），不覆盖；请检查 %s", path)
                    return None
                try:
                    os.chmod(path, 0o600)
                except OSError as exc:
                    logger.warning("凭据密钥文件权限收紧失败：%s：%s",
                                   path, exc)
                return key
            from cryptography.fernet import Fernet
            key = Fernet.generate_key()
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                         0o600)
            try:
                os.fchmod(fd, 0o600)
                os.write(fd, key)
            finally:
                os.close(fd)
            os.chmod(path, 0o600)
            return key
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _validate_fernet_key(key):
    """校验一段 key 是不是合法 Fernet key（不合法抛 ValueError）。"""
    from cryptography.fernet import Fernet
    Fernet(key)


def _load_credential_key():
    """取凭据加密密钥（bytes），来源：环境变量 → env 文件 → 自动密钥文件。

    环境变量 / env 文件的值非法时记 error 并回退到自动密钥文件
    （同时告警：用该密钥加密过的旧条目将解不开）；三处都拿不到时
    返回 None（调用方退回明文落盘，不锁死既有凭据）。
    """
    candidate = os.environ.get(CREDENTIAL_KEY_ENV_VAR, "").strip()
    if candidate:
        try:
            _validate_fernet_key(candidate.encode("utf-8"))
            return candidate.encode("utf-8")
        except (ValueError, binascii.Error) as exc:
            logger.error("MBOT_CREDENTIAL_KEY 非法（%s），回退到自动密钥"
                         "文件；用该密钥加密过的旧条目将无法解密",
                         exc)
    candidate = _read_env_file_value(CREDENTIAL_KEY_ENV_VAR).strip()
    if candidate:
        try:
            _validate_fernet_key(candidate.encode("utf-8"))
            return candidate.encode("utf-8")
        except (ValueError, binascii.Error) as exc:
            logger.error("env 文件里的 MBOT_CREDENTIAL_KEY 非法（%s），"
                         "回退到自动密钥文件；用该密钥加密过的旧条目"
                         "将无法解密", exc)
    try:
        return _load_or_create_key_file(_credential_key_file())
    except (OSError, ValueError) as exc:
        logger.warning("凭据密钥文件不可用（%s），本次退回明文落盘", exc)
        return None


def _get_fernet():
    """取 Fernet 实例；cryptography 未安装或密钥拿不到时返回 None。"""
    try:
        from cryptography.fernet import Fernet
    except ImportError:
        return None
    key = _load_credential_key()
    if not key:
        return None
    try:
        return Fernet(key)
    except (ValueError, binascii.Error) as exc:
        logger.warning("凭据加密密钥非法（%s），本次退回明文落盘", exc)
        return None


def _is_encrypted(value):
    """值是不是已加密格式（enc:v1: 开头）。"""
    return isinstance(value, str) and value.startswith(
        ENCRYPTED_PASSWORD_PREFIX)


def _encrypt_password(password):
    """加密一段明文密码；加密不可用时原样返回明文（调用方不得因此丢凭据）。

    已加密的值原样返回（幂等）。加密不可用时每个进程只记一次 warning。
    """
    global _CRYPTO_UNAVAILABLE_WARNED
    if not isinstance(password, str) or not password:
        return password
    if _is_encrypted(password):
        return password
    fernet = _get_fernet()
    if fernet is None:
        if not _CRYPTO_UNAVAILABLE_WARNED:
            _CRYPTO_UNAVAILABLE_WARNED = True
            logger.warning("凭据 at-rest 加密不可用（cryptography 未安装"
                           "或密钥拿不到），root 密码本次明文落盘；请检查"
                           " MBOT_CREDENTIAL_KEY 或密钥文件")
        return password
    token = fernet.encrypt(password.encode("utf-8")).decode("ascii")
    return ENCRYPTED_PASSWORD_PREFIX + token


def _decrypt_password(value):
    """解密一段凭据库里的密码值。

    明文旧值原样返回（迁移逻辑负责加密）；已加密的值解密失败时
    记 warning（只记实例尾码，不记密码）并返回 None——解不开的凭据
    按“无密码”处理，绝不把密文当密码拿去登录。
    """
    if not isinstance(value, str) or not value:
        return None
    if not _is_encrypted(value):
        return value
    fernet = _get_fernet()
    if fernet is None:
        logger.warning("凭据库里有已加密条目，但本进程拿不到解密密钥，"
                       "该条目本次按无密码处理")
        return None
    try:
        return fernet.decrypt(
            value[len(ENCRYPTED_PASSWORD_PREFIX):].encode("ascii")
        ).decode("utf-8")
    except Exception:  # noqa: BLE001 - token 损坏/密钥不对都按解不开处理
        logger.warning("凭据条目解密失败（密钥不对或数据损坏），"
                       "该条目本次按无密码处理")
        return None


def _encrypt_entry_passwords_unlocked(data):
    """把 dict 里全部明文 root_password 就地加密，返回加密的条数。

    已加密 / 非字符串 / 为空的值不动。加密不可用时返回 0（不改数据）。
    """
    if not isinstance(data, dict):
        return 0
    count = 0
    for entry in data.values():
        if not isinstance(entry, dict):
            continue
        password = entry.get("root_password")
        if isinstance(password, str) and password \
                and not _is_encrypted(password):
            encrypted = _encrypt_password(password)
            if encrypted != password:
                entry["root_password"] = encrypted
                count += 1
    return count


def validate_root_password_strength(password):
    """校验固定 root 密码强度，返回 (ok, reason)。

    要求：长度 >= 12，只含可打印 ASCII（不含空白、反引号、反斜杠，
    否则 cloud-init chpasswd / shell 引用会出问题），且至少含字母
    与数字各一类。UUID 生成的密码（32 位十六进制）天然满足。
    """
    password = password or ""
    if len(password) < FIXED_ROOT_PASSWORD_MIN_LENGTH:
        return False, (f"root 密码太短（{len(password)} 位，"
                       f"至少 {FIXED_ROOT_PASSWORD_MIN_LENGTH} 位）")
    if not FIXED_ROOT_PASSWORD_RE.match(password) or any(
            ch in password for ch in FIXED_ROOT_PASSWORD_FORBIDDEN):
        return False, "root 密码只能用可打印 ASCII 字符（不含空白、反引号、反斜杠）"
    if not (re.search(r"[A-Za-z]", password)
            and re.search(r"[0-9]", password)):
        return False, "root 密码至少要同时含字母与数字"
    return True, ""


def audit_credentials_file():
    """启动自检：凭据文件存在但权限不是 0600 时告警并收紧。

    进程内只跑一次（_AUDITED）；收紧失败记 warning，不抛异常。
    返回 True 表示权限已是 0600 或文件不存在。
    """
    global _AUDITED
    if _AUDITED:
        return True
    _AUDITED = True
    return audit_file_mode(CREDENTIALS_FILE, 0o600)


def _load_unlocked():
    """锁内读凭据文件（文件不存在/损坏返回 {}）。

    P0-10 迁移：读到旧明文 root_password 时就地加密并写回（只记
    迁移条数，不记密码）；加密不可用时本次不迁移，下次读盘再试。
    """
    audit_credentials_file()
    try:
        with open(CREDENTIALS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    migrated = _encrypt_entry_passwords_unlocked(data)
    if migrated:
        try:
            _save_unlocked(data)
        except OSError as exc:
            logger.warning("凭据库明文迁移写盘失败（%s），下次读盘再试",
                           exc)
        else:
            logger.info("凭据库迁移：%d 条旧明文密码已加密落盘", migrated)
    return data


def _save_unlocked(data):
    """锁内原子写盘（mkstemp + os.replace，0600；chmod 失败抛错）。

    写盘前把全部明文 root_password 加密（幂等：已加密的值不动），
    磁盘上永远不留明文密码。目录不存在时先以 0700 建好；写盘失败
    （包括 chmod 失败）直接抛 OSError，调用方不得静默吞掉。
    """
    parent = os.path.dirname(CREDENTIALS_FILE)
    if parent:
        ensure_dir_mode(parent)
    _encrypt_entry_passwords_unlocked(data)
    atomic_write_json(CREDENTIALS_FILE, data, mode=0o600)


def _tail(instance_id):
    """实例 OCID 后 4 位（日志用，不暴露完整 OCID）。"""
    return (instance_id or "?")[-4:]


def _decrypted_entry(entry):
    """返回一条凭据的解密副本（不改动原 dict）。

    root_password 是已加密格式时解密；解不开返回 None（不把密文
    当密码用）。明文旧值原样返回（读盘迁移负责加密）。
    """
    if not isinstance(entry, dict):
        return None
    copy = dict(entry)
    password = copy.get("root_password")
    if isinstance(password, str) and password:
        copy["root_password"] = _decrypt_password(password)
    return copy


def load_credentials():
    """读凭据文件，返回 {实例 OCID: {ip, root_password, updated_at, instance_name, ssh_port}}。

    返回的 root_password 已解密（内存里是明文，磁盘上是密文）；
    解不开的条目密码为 None。ssh_port 是开机/DD 表单选的 SSH 端口
    （旧条目没有该字段时为 None）。

    文件不存在或损坏时返回空 dict（不抛异常，调用方按无凭据处理）。
    首次调用时跑一次权限自检（audit_credentials_file）。
    """
    with _locked():
        data = _load_unlocked()
    decrypted = {}
    for key, entry in data.items():
        copy = _decrypted_entry(entry)
        if copy is not None:
            decrypted[key] = copy
    return decrypted


def credential_names_by_ip():
    """{公网 IP: 实例显示名}，只读 ip/instance_name，不解密密码。

    成本熔断保护名单只读展示用；文件不存在/损坏返回空 dict。
    """
    with _locked():
        data = _load_unlocked()
    names = {}
    for entry in (data or {}).values():
        if isinstance(entry, dict) and entry.get("ip"):
            names[str(entry["ip"])] = str(entry.get("instance_name") or "")
    return names


def get_credential(instance_id):
    """取一台实例的凭据条目；无条目返回 None。"""
    if not instance_id:
        return None
    entry = load_credentials().get(instance_id)
    return dict(entry) if isinstance(entry, dict) else None


def get_root_password(instance_id):
    """取一台实例保存的 root 密码；无条目或无密码返回 None。"""
    entry = get_credential(instance_id)
    if not entry:
        return None
    password = entry.get("root_password")
    return password if isinstance(password, str) and password else None


def resolve_root_password(instance_id):
    """SSH / DD 步骤取 root 密码：固定密码优先，再看本库，都没有返回 None。

    固定密码（MBOT_FIXED_ROOT_PASSWORD）是所有新机共用的那份，仍优先；
    没设固定密码时回落到开机时按实例存的那份。固定密码过弱时记
    warning（创建时 generate_root_password 已拒绝弱密码，这里是
    运行时兜底告警，不阻塞既有登录）。
    """
    fixed = os.environ.get("MBOT_FIXED_ROOT_PASSWORD", "").strip()
    if fixed:
        ok, reason = validate_root_password_strength(fixed)
        if not ok:
            logger.warning("MBOT_FIXED_ROOT_PASSWORD 过弱：%s，请轮换为"
                           "更强的密码", reason)
        return fixed
    return get_root_password(instance_id)


def save_credential(instance_id, root_password, ip=None,
                    instance_name=None, ssh_port=None):
    """把一台实例的 root 密码写入凭据库（文件 0600）。

    instance_id 与 root_password 为空时不写；已存在条目时覆盖
    （密码与 IP 都以最新一次开机为准）。绝不记密码、不记 IP。
    ssh_port：该实例的 SSH 端口（开机/DD 表单选的端口；不传时保留
    旧条目已记的端口，绝不覆盖成空——存量机器自定义端口靠记录试探，
    补密码等路径不传端口曾把记录冲掉导致巡检误报）。ip/instance_name
    同理不传保留旧值。旧条目没有该字段时读出来为 None。
    """
    if not instance_id or not root_password:
        return
    with _locked():
        data = _load_unlocked()
        port_value = None
        if ssh_port is not None:
            try:
                port_value = int(ssh_port)
            except (TypeError, ValueError):
                port_value = None
            if port_value is not None and not 1 <= port_value <= 65535:
                port_value = None
        old_entry = data.get(instance_id)
        old_entry = old_entry if isinstance(old_entry, dict) else {}
        if port_value is None:
            try:
                old_port = int(old_entry.get("ssh_port"))
            except (TypeError, ValueError):
                old_port = None
            if old_port is not None and 1 <= old_port <= 65535:
                port_value = old_port
        data[instance_id] = {
            "ip": ip or old_entry.get("ip") or None,
            "root_password": root_password,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "instance_name": instance_name
            or old_entry.get("instance_name") or None,
            "ssh_port": port_value,
        }
        _save_unlocked(data)
    logger.debug("已保存实例 …%s 的 root 密码", _tail(instance_id))


def _rust_op(op, payload, python_fn, extract):
    """state-file 纯判定双跑入口（桥不可用时纯 Python，见 _WIRING）。"""
    try:
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch("state-file", op, payload, python_fn,
                                extract)


def get_ssh_port(instance_id):
    """取一台实例保存的 SSH 端口；无条目或未记端口返回 None。

    调用方拿不到端口时走默认探测顺序（默认端口 → 22），不要假定
    某一个端口。"""
    entry = get_credential(instance_id)
    if not entry:
        return None
    port = entry.get("ssh_port")
    if port is None:
        return None

    def _py():
        try:
            value = int(port)
        except (TypeError, ValueError):
            return None
        return value if 1 <= value <= 65535 else None

    # 纯判定双跑（credential_record_validate 只消费 normalized
    # 端口；密码/IP/名称不跨界）。bool/float/Unicode 数字串的
    # Python int() 语义与 Rust 不同，只走 Python。
    if type(port) is int or (isinstance(port, str) and port.isascii()
                             and "_" not in port):
        return _rust_op("credential_record_validate",
                        {"ssh_port": port}, _py,
                        lambda r: r["normalized_ssh_port"])
    return _py()


def update_credential_ssh_port(instance_id, ssh_port, ip=None,
                               instance_name=None):
    """只更新一条凭据的 SSH 端口（连接成功自动回填/详情手动设置）。

    无条目时新建只含端口的条目（存量机器可能从没存过凭据，端口
    记录不能因此缺失）；已有条目只改端口，不动密码。返回是否写入。
    """
    if not instance_id or ssh_port is None:
        return False
    try:
        value = int(ssh_port)
    except (TypeError, ValueError):
        return False
    if not 1 <= value <= 65535:
        return False
    with _locked():
        data = _load_unlocked()
        if not isinstance(data, dict):
            data = {}
        entry = data.get(instance_id)
        if not isinstance(entry, dict):
            entry = {"ip": ip or None, "root_password": None,
                     "instance_name": instance_name or None}
            data[instance_id] = entry
        if entry.get("ssh_port") == value and not ip:
            return True
        entry["ssh_port"] = value
        if ip:
            entry["ip"] = ip
        if instance_name:
            entry["instance_name"] = instance_name
        entry["updated_at"] = datetime.now(timezone.utc).isoformat()
        _save_unlocked(data)
    return True


def update_credential_ip(instance_id, ip):
    """只更新一条凭据的 IP（公网 IP 后到时补记），无条目时不做任何事。"""
    if not instance_id or not ip:
        return
    with _locked():
        data = _load_unlocked()
        if not isinstance(data, dict) or instance_id not in data:
            return
        entry = data[instance_id]
        if not isinstance(entry, dict):
            return
        entry["ip"] = ip
        entry["updated_at"] = datetime.now(timezone.utc).isoformat()
        _save_unlocked(data)


def delete_credential(instance_id):
    """删掉一台实例的凭据条目（实例终止后调用，避免残留密码）。"""
    if not instance_id:
        return
    with _locked():
        data = _load_unlocked()
        if not isinstance(data, dict) or instance_id not in data:
            return
        del data[instance_id]
        _save_unlocked(data)
    logger.debug("已删除实例 …%s 的 root 密码", _tail(instance_id))


def prune_credentials(keep_ids):
    """删掉不在 keep_ids 里的凭据条目（实例已终止后的清理）。

    只有实际删掉条目时才写文件；返回删掉的条数。待取回凭据
    （pending_grab 标记，见 new_pending_credential）永不删——它
    不对应任何已终止实例，删了恢复抢机就取不回密码了；过期清理
    走 prune_expired_pending_credentials。
    """
    keep = set(keep_ids or [])
    with _locked():
        data = _load_unlocked()
        if not isinstance(data, dict):
            return 0
        stale = [key for key, entry in data.items()
                 if key not in keep
                 and not (isinstance(entry, dict)
                          and entry.get("pending_grab"))]
        if not stale:
            return 0
        for key in stale:
            del data[key]
        _save_unlocked(data)
    return len(stale)


# ================= 待取回凭据（P0-10，v2.43.2） =================
# 抢机还没抢到实例时，root 密码还没有实例 OCID 可挂：先以
# "pending:<ref>" 为键存在本库（同样加密），grab_spec 里只存 ref。
# 抢机成功、密码按实例存好后由通知路径删掉本条目；过期未取回的
# 由新条目创建时顺带清理（7 天）。


def _pending_key(ref):
    return PENDING_KEY_PREFIX + ref


def _pending_entry_is_expired(entry, max_age_seconds=None, now=None):
    """待取回条目是否过期（按 updated_at 算；时间解析不出按未过期处理）。"""
    if not isinstance(entry, dict):
        return False
    max_age = (PENDING_CREDENTIAL_TTL_SECONDS if max_age_seconds is None
               else max_age_seconds)
    updated_at = entry.get("updated_at")
    if not isinstance(updated_at, str) or not updated_at:
        return False
    try:
        created = datetime.fromisoformat(updated_at)
    except ValueError:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    moment = now or datetime.now(timezone.utc)
    return (moment - created).total_seconds() > max_age


# Rust ISO 解析只认源码实际写出的形态；fromisoformat 的更宽形态
# （紧凑/周日期等）不经桥，只走 Python。
_RUST_ISO_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?"
    r"(Z|[+-]\d{2}(:?\d{2})?)?)?$")


def _prune_expired_pending_unlocked(data, max_age_seconds=None):
    """锁内删掉过期待取回条目，返回删掉的条数（调用方需已持锁）。"""
    if not isinstance(data, dict):
        return 0
    stale = [key for key, entry in data.items()
             if key.startswith(PENDING_KEY_PREFIX)
             and _pending_entry_is_expired(entry, max_age_seconds)]
    for key in stale:
        del data[key]
    return len(stale)


def prune_expired_pending_credentials(max_age_seconds=None):
    """删掉过期的待取回凭据条目，返回删掉的条数。"""
    with _locked():
        data = _load_unlocked()
        if not isinstance(data, dict):
            return 0
        removed = _prune_expired_pending_unlocked(data, max_age_seconds)
        if removed:
            _save_unlocked(data)
    if removed:
        logger.info("凭据库清理：已删 %d 条过期待取回凭据", removed)
    return removed


def new_pending_credential(root_password, task_id=None):
    """存一条待取回凭据，返回引用 ref（grab_spec 里只存这个 ref）。

    root_password 为空返回 None。存盘失败抛 OSError（调用方
    build_grab_spec 按“规格写盘失败”处理，抢机本身不受影响，
    但该任务重启后无法恢复密码）。创建时顺带清理过期的待取回条目。
    """
    if not root_password:
        return None
    ref = secrets.token_hex(8)
    with _locked():
        data = _load_unlocked()
        _prune_expired_pending_unlocked(data)
        data[_pending_key(ref)] = {
            "ip": None,
            "root_password": root_password,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "instance_name": None,
            "ssh_port": None,
            "pending_grab": True,
            "task_id": task_id or None,
        }
        _save_unlocked(data)
    logger.debug("已保存待取回凭据（ref …%s）", ref[-4:])
    return ref


def get_pending_credential(ref):
    """按 ref 取待取回凭据的 root 密码；不存在/过期/非法 ref 返回 None。

    过期条目取回时一并删除（不再留着）。
    """
    if not ref or not isinstance(ref, str) \
            or not PENDING_REF_RE.match(ref):
        return None
    entry = get_credential(_pending_key(ref))
    if not entry or not entry.get("pending_grab"):
        return None
    # 纯判定双跑（pending_credential_validate 只消费 expired；
    # 密码不跨界）。now 由 Python 读时钟后传入，两边同一时刻。
    now = datetime.now(timezone.utc)
    updated_at = entry.get("updated_at")
    if updated_at is None or (isinstance(updated_at, str)
                              and (not updated_at
                                   or _RUST_ISO_RE.match(updated_at))):
        expired = _rust_op(
            "pending_credential_validate",
            {"ref": ref, "updated_at": updated_at,
             "now_epoch": now.timestamp()},
            lambda: _pending_entry_is_expired(entry, now=now),
            lambda r: r["expired"])
    else:
        expired = _pending_entry_is_expired(entry, now=now)
    if expired:
        delete_pending_credential(ref)
        logger.warning("待取回凭据 ref …%s 已过期，取回失败", ref[-4:])
        return None
    password = entry.get("root_password")
    return password if isinstance(password, str) and password else None


def delete_pending_credential(ref):
    """删掉一条待取回凭据；删掉了返回 True，不存在返回 False。"""
    if not ref or not isinstance(ref, str):
        return False
    key = _pending_key(ref)
    with _locked():
        data = _load_unlocked()
        if not isinstance(data, dict) or key not in data:
            return False
        del data[key]
        _save_unlocked(data)
    logger.debug("已删除待取回凭据（ref …%s）", ref[-4:])
    return True
