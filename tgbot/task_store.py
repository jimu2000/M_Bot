#!/usr/bin/env python3
"""bot 与网页版共用的任务存储（tasks.json）。

机器人进程与网页进程各跑一份，之前任务注册表互不可见：机器人
建的任务网页看不见，网页建的任务机器人看不见（2026-11-24 用户
实问）。本模块把任务记录存在同一份 tasks.json（web/data/ 下，
网页版原有的文件），两边读写同一份记录。

并发：两进程同时写同一文件，用 flock 锁（tasks.json.lock）
保护读-改-写；写盘用临时文件 + os.replace 原子替换。
记录字段：id / kind / status / detail / label / logs / result /
created_at / origin（"bot"/"web"）/ cancel_requested / grab_spec。
grab_spec 是抢机任务的完整规格（抢机启动时写入，服务重启后
按它恢复抢机；含 root 密码，所以任务文件每次写盘都 chmod 0600，
与 bark.json 同一先例；API 返回前用 public_record() 剥掉它）。
grab_spec 写盘前用 HMAC-SHA256 签名（sign_grab_spec），密钥只存
服务端 0600 文件（MBOT_TASK_SIGNING_KEY_FILE 或 DATA_DIR 下的
.grab_spec_key，与 web/tasks.py 共用同一份），签名覆盖全部字段；恢复时 verify_grab_spec
验签，验签失败拒绝恢复并告警（见 handlers_extra /
web/tasks 的恢复路径）。update_record 只接受字段白名单里的键。
MBOT_TASKS_FILE 只允许指向受信目录（DATA_DIR 或
MBOT_TASKS_ALLOWED_DIRS 白名单）下的文件，其余路径直接拒绝。
任务 ID 带来源前缀（bot-g1 / web-g1），两边计数器互不冲突；
旧记录没有前缀的按 web 来源处理（文件本来就是网页版的）。
取消是跨进程的：一方把 cancel_requested 置 True，另一方的
取消监听线程（start_cancel_watcher）轮询到后置本地 stop_event。
"""

import fcntl
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from contextlib import contextmanager
from datetime import datetime

from tgbot._secure_io import (atomic_write_json, ensure_dir_mode,
                              redact_sensitive_text)
from web import config as web_config

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# Shared task file (MBOT_TASKS_FILE can override it; default web DATA_DIR/tasks.json). 共享任务文件（MBOT_TASKS_FILE 可覆盖，默认 web DATA_DIR/tasks.json）。
TASKS_FILENAME = "tasks.json"
# Cancel-watch poll interval (seconds). 取消监听轮询间隔（秒）。
WATCH_INTERVAL_SECONDS = 5
# Terminal states: the watch thread exits on its own when it sees one of these. 终态：监听线程看到这些状态自行退出。
TERMINAL_STATUSES = ("done", "failed", "cancelled")
# Grabber parameter allowlist to store in grab_spec (only these; other fields never enter the file). grab_spec 里要存的 Grabber 参数白名单（只留这几个，别的字段不进文件）。
GRAB_PARAM_KEYS = (
    "availability_domain", "shape", "image_id", "subnet_id",
    "display_name", "ssh_keys_file", "target_cpu", "ocpus",
    "memory_gb", "boot_volume_size_gbs", "assign_public_ip",
    "assign_ipv6", "user_data", "dd", "install_security", "init_script",
    "min_delay", "max_delay", "count",
)
# dd / init_script must persist too: on restart resume the relaunched grab reads params from the spec, and _notify_grab_success needs them to start DD init. dd 与 init_script 也要存：重启恢复时重跑的抢机从规格里读 params，_notify_grab_success 靠它们起 DD 初始化；不存则重启后 DD 丢了。
# Notification-field allowlist to store in grab_spec (tokens never hit disk; they are read from env at recovery time). grab_spec 里要存的通知字段白名单（token 绝不落盘，恢复时从 env 现读）。
GRAB_NOTIFY_KEYS = (
    "chat_id", "profile_label", "region_label", "region_code",
    "root_password", "lang",
)
# update_record(fields=...) 的字段白名单：白名单外的键直接丢弃
# （不写盘、不报错，只记 warning），防止调用方误写敏感/内部字段。
UPDATE_ALLOWED_FIELDS = ("grab_spec", "label", "cancel_requested",
                         "result")
# grab_spec 签名密钥文件名（0600，只存服务端；MBOT_TASK_SIGNING_KEY_FILE
# 可显式指定路径）。
# 与 web/tasks.py 的本地实现共用同一份密钥文件
# （DATA_DIR/.grab_spec_key，原始 32 字节）：两边的 sign/verify
# 必须用同一把密钥，否则机器人签的规格面板验不过、反之亦然；
# web/tasks.py 注释约定 Bot 组提供后它直接 import 本模块的函数。
TASK_SIGNING_KEY_FILENAME = ".grab_spec_key"
# HMAC 签名字段名（存在 grab_spec 顶层，不参与签名计算本身）。
GRAB_SPEC_SIGNATURE_FIELD = "signature"
# =====================================================


def _trusted_tasks_dirs():
    """任务文件允许的目录：web DATA_DIR、bot DATA_DIR、白名单目录。

    白名单用环境变量 MBOT_TASKS_ALLOWED_DIRS（os.pathsep 分隔，
    如冒号），部署时按需加；测试里把临时目录加进来。
    """
    dirs = [os.path.realpath(web_config.DATA_DIR)]
    bot_data = os.path.expanduser(os.environ.get(
        "MBOT_TGBOT_DATA_DIR", "~/workspace/rbot-clone/tgbot/data"))
    dirs.append(os.path.realpath(bot_data))
    for entry in os.environ.get("MBOT_TASKS_ALLOWED_DIRS", "").split(
            os.pathsep):
        if entry.strip():
            dirs.append(os.path.realpath(os.path.expanduser(entry)))
    return dirs


def _is_trusted_tasks_path(path):
    """路径是否在受信目录下（文件本身或其父目录）。"""
    real = os.path.realpath(os.path.expanduser(path))
    parent = os.path.dirname(real)
    return any(real == d or real.startswith(d + os.sep)
               or parent == d or parent.startswith(d + os.sep)
               for d in _trusted_tasks_dirs())


def tasks_path():
    """共享任务文件的完整路径。

    MBOT_TASKS_FILE 覆盖时只允许受信目录下的路径（DATA_DIR 或
    MBOT_TASKS_ALLOWED_DIRS 白名单），其余路径直接抛 ValueError，
    防止环境变量被指到任意位置读/写任务文件。
    """
    override = os.environ.get("MBOT_TASKS_FILE")
    if override:
        path = os.path.expanduser(override)
        if not _is_trusted_tasks_path(path):
            raise ValueError(
                "MBOT_TASKS_FILE 指向不受信目录（只允许 DATA_DIR 或 "
                "MBOT_TASKS_ALLOWED_DIRS 白名单下的路径）："
                f"{override}")
        return path
    return os.path.join(web_config.DATA_DIR, TASKS_FILENAME)


# ---------------- grab_spec HMAC 签名 ----------------

def _signing_key_path():
    """签名密钥文件路径（0600，只存服务端）。"""
    override = os.environ.get("MBOT_TASK_SIGNING_KEY_FILE")
    if override:
        return os.path.expanduser(override)
    return os.path.join(web_config.DATA_DIR, TASK_SIGNING_KEY_FILENAME)


def _load_signing_key():
    """读签名密钥（原始字节）；不存在时生成 32 字节随机密钥并以 0600 写盘。

    与 web/tasks.py 的 _grab_spec_key 完全相同的存储格式（同一文件、
    原始字节），两边签出的规格可以互相验签。文件内容短于 16 字节
    时按损坏处理，重新生成并覆盖。
    权限（2026-11-30 审计 L2）：既存文件读后统一收紧到 0600（旧文件
    可能是 0644 建的，读完不收紧就一直宽着）；再生时先 fchmod 0600
    再写——旧的先 open（已存在 0644 文件时 open 不改权限）后写、最后
    才 chmod，中间有新密钥躺在 0644 文件里的窗口。
    并发（L1 修补）：读-改-写全程持文件锁（<密钥文件>.lock），两进程
    同时首次生成时不再各写一把不同的密钥；写盘失败直接抛错，
    不退回进程内临时密钥（调用方 fail-closed）。
    """
    path = _signing_key_path()
    parent = os.path.dirname(path)
    if parent:
        ensure_dir_mode(parent)
    lock_path = path + ".lock"
    with open(lock_path, "a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            return _load_signing_key_locked(path)
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _load_signing_key_locked(path):
    """_load_signing_key 的锁内实现（调用方需已持 <path>.lock 的 flock）。"""
    try:
        with open(path, "rb") as f:
            key = f.read()
        if len(key) >= 16:
            try:
                os.chmod(path, 0o600)
            except OSError as exc:
                logger.warning("签名密钥文件权限收紧失败：%s：%s",
                               path, exc)
            return key
    except OSError:
        pass
    key = secrets.token_bytes(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        # 先收紧权限再写密钥：文件已存在且是 0644 时，open 不会改权限，
        # 不先 fchmod 的话新密钥会先躺在 0644 文件里。
        os.fchmod(fd, 0o600)
        os.write(fd, key)
    finally:
        os.close(fd)
    os.chmod(path, 0o600)
    return key


def _canonical_spec_bytes(spec):
    """签名用的规范字节：去掉签名字段后按 key 排序的紧凑 JSON。"""
    unsigned = {k: v for k, v in spec.items()
                if k != GRAB_SPEC_SIGNATURE_FIELD}
    return json.dumps(unsigned, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def sign_grab_spec(spec):
    """给 grab_spec 做 HMAC-SHA256 签名，原地写 spec["signature"] 并返回同一 dict。

    签名覆盖除签名字段外的全部字段；规范 JSON 与 web/tasks.py 的
    本地实现完全一致（sort_keys、紧凑分隔符、ensure_ascii=False），
    供 web/tasks.py 导入复用（直接 `from tgbot.task_store import
    sign_grab_spec, verify_grab_spec` 替换本地版即可）。
    原地写签名是为了与 web 侧调用方式兼容（它调完直接用原 dict）；
    调用方也可以用返回值，两者是同一对象。
    spec 不是 dict 时抛 TypeError。
    """
    if not isinstance(spec, dict):
        raise TypeError("grab_spec 必须是 dict")
    signature = hmac.new(_load_signing_key(), _canonical_spec_bytes(spec),
                         hashlib.sha256).hexdigest()
    spec[GRAB_SPEC_SIGNATURE_FIELD] = signature
    return spec


def verify_grab_spec(spec):
    """验签 grab_spec：签名存在且与全部字段匹配返回 True，否则 False。

    无签名（旧记录）或签名不匹配都返回 False；调用方按“验签失败”
    处理（拒绝恢复并告警），不要静默放行。
    """
    if not isinstance(spec, dict):
        return False
    signature = spec.get(GRAB_SPEC_SIGNATURE_FIELD)
    if not isinstance(signature, str) or not signature:
        return False
    expected = hmac.new(_load_signing_key(),
                        _canonical_spec_bytes(spec),
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


@contextmanager
def _locked(path):
    """对任务文件加排他锁（阻塞；临界区只做一次读/写，很短）。"""
    lock_path = path + ".lock"
    parent = os.path.dirname(path)
    if parent:
        ensure_dir_mode(parent)
    with open(lock_path, "a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _read_records_unlocked(path):
    """读文件里的记录列表（调用方需已持锁；文件不存在/损坏返回 []）。"""
    try:
        with open(path, encoding="utf-8") as f:
            records = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(records, list):
        return []
    return [r for r in records if isinstance(r, dict) and r.get("id")]


def _write_records_unlocked(path, records):
    """原子写盘（mkstemp + os.replace；调用方需已持锁）。

    写完 chmod 0600：抢机规格里有 root 密码，文件只能本用户读，
    与 bark.json / cpu_policy.json 同一先例；chmod 失败抛错，
    不静默吞（见 tgbot/_secure_io.atomic_write_json）。
    """
    parent = os.path.dirname(path)
    if parent:
        ensure_dir_mode(parent)
    atomic_write_json(path, records, mode=0o600)


def _stamp(message):
    """给日志消息加时间前缀。"""
    return f"[{datetime.now().strftime('%H:%M:%S')}] {message}"


def _normalize(record):
    """补齐缺失字段；旧记录（无 origin）按 web 来源处理。"""
    record.setdefault("kind", "?")
    record.setdefault("status", "cancelled")
    record.setdefault("detail", "")
    record.setdefault("label", None)
    record.setdefault("logs", [])
    record.setdefault("result", None)
    record.setdefault("created_at", time.time())
    record.setdefault("origin", "web")
    record.setdefault("cancel_requested", False)
    return record


def load_records(path=None):
    """读全部任务记录（公开视图，不含 stop_event）。

    读不加锁：写盘是原子替换（临时文件 + os.replace），读永远
    看不到写一半的文件；不加锁也避免只读轮询（取消监听）创建
    锁文件，干扰测试的临时目录清理。
    """
    path = path or tasks_path()
    return [_normalize(dict(r)) for r in _read_records_unlocked(path)]


def get_record(path, task_id):
    """取一条任务记录；不存在返回 None（读不加锁，见 load_records）。"""
    for record in _read_records_unlocked(path):
        if record.get("id") == task_id:
            return _normalize(dict(record))
    return None


def create_record(path, origin, kind, detail="", label=None,
                  status="pending"):
    """新建一条任务记录，返回记录；ID 在锁内分配，唯一。

    ID 格式 <origin>-<kind 首字母><序号>（如 bot-g1、web-b1）。
    web 的计数器也计入旧的无前缀记录（如 g1），避免新 ID 冲突。
    """
    with _locked(path):
        records = _read_records_unlocked(path)
        prefix = f"{origin}-{kind[0]}"
        max_n = 0
        for record in records:
            rid = record.get("id", "")
            if rid.startswith(prefix):
                digits = rid[len(prefix):]
                if digits.isdigit():
                    max_n = max(max_n, int(digits))
        if origin == "web":
            for record in records:
                rid = record.get("id", "")
                rest = rid[len(kind[0]):] if rid.startswith(kind[0]) else ""
                if rest.isdigit():
                    max_n = max(max_n, int(rest))
        task_id = f"{prefix}{max_n + 1}"
        record = _normalize({
            "id": task_id, "kind": kind, "status": status,
            "detail": detail, "label": label, "logs": [],
            "result": None, "created_at": time.time(),
            "origin": origin, "cancel_requested": False,
        })
        records.append(record)
        _write_records_unlocked(path, records)
        return dict(record)


def update_record(path, task_id, status=None, detail=None, result=None,
                  log=None, fields=None):
    """更新一条记录；返回更新后的记录，不存在返回 None。

    detail 只设详情字段；log 追加一条带时间前缀的日志行。
    两边同时传时详情与日志各写一次（调用方传同一条消息即可）。
    detail 与 log 写盘前先脱敏（redact_sensitive_text：OCID / IP /
    Token 形态），文件里不存原文。
    fields 是要直接设置的任意字段字典（如 {"grab_spec": spec}），
    与 status/detail/result/log 同时传时一起生效；fields 只接受
    UPDATE_ALLOWED_FIELDS 白名单里的键，白名单外的键丢弃并记
    warning。fields 里的 grab_spec 写盘前一律重签（sign 会去掉
    旧签名、按当前全部字段重算，抢机线程每抢到一台改 successes
    后写回也不会因旧签名失效）；验签只在恢复读盘时做
    （verify_grab_spec，验签失败拒绝恢复并告警）。
    """
    with _locked(path):
        records = _read_records_unlocked(path)
        for record in records:
            if record.get("id") != task_id:
                continue
            if status is not None:
                record["status"] = status
            if detail is not None:
                # Redact at write time (OCID / IP / Token forms): the
                # file itself must never hold raw values, not just the
                # public view (public_record redacts again on read).
                # 写盘时脱敏（OCID / IP / Token 形态）：文件本身不能
                # 存原文，不能只靠公开视图脱敏（public_record 读时
                # 还会再脱敏一次）。
                record["detail"] = redact_sensitive_text(detail)
            if result is not None:
                record["result"] = result
            if log is not None:
                record.setdefault("logs", []).append(
                    _stamp(redact_sensitive_text(log)))
            if fields:
                for key, value in fields.items():
                    if key not in UPDATE_ALLOWED_FIELDS:
                        logger.warning(
                            "任务 %s 的 update_record 丢弃白名单外字段：%s",
                            task_id, key)
                        continue
                    if key == "grab_spec" and isinstance(value, dict):
                        # 写盘前重签：覆盖当前全部字段，旧签名不参与计算。
                        value = sign_grab_spec(value)
                    record[key] = value
            _write_records_unlocked(path, records)
            return _normalize(dict(record))
    return None


def request_cancel(path, task_id):
    """请求取消（跨进程）：置 cancel_requested，返回任务是否在跑。

    任务不存在或已结束返回 False；对方进程的监听线程轮询到后
    置本地 stop_event，任务线程自己把状态标为 cancelled。
    """
    with _locked(path):
        records = _read_records_unlocked(path)
        for record in records:
            if record.get("id") != task_id:
                continue
            if record.get("status") not in ("pending", "running"):
                return False
            record["cancel_requested"] = True
            _write_records_unlocked(path, records)
            return True
    return False


def recover_interrupted(path, origin, keep_ids=None):
    """进程启动时调用：把本来源还在跑的任务标为已中断。

    只动本来源的记录；另一进程的任务还活着，绝不碰。
    keep_ids 里的任务跳过（调用方要恢复重跑的抢机任务）。
    """
    keep = set(keep_ids or ())
    with _locked(path):
        records = _read_records_unlocked(path)
        changed = False
        for record in records:
            if record.get("origin", "web") != origin:
                continue
            if record.get("id") in keep:
                continue
            if record.get("status") in ("pending", "running"):
                record["status"] = "cancelled"
                record.setdefault("logs", []).append(
                    _stamp("服务重启，任务已中断。"))
                changed = True
        if changed:
            _write_records_unlocked(path, records)


def clear_records(path):
    """清空全部任务记录（测试用）。"""
    with _locked(path):
        _write_records_unlocked(path, [])


def delete_record(path, task_id):
    """删除一条任务记录；不存在返回 False。"""
    with _locked(path):
        records = _read_records_unlocked(path)
        kept = [r for r in records if r.get("id") != task_id]
        if len(kept) == len(records):
            return False
        _write_records_unlocked(path, kept)
        return True


def build_grab_spec(profile, region, compartment_id, params, notify=None):
    """拼一条抢机规格（写进任务记录的 grab_spec，重启恢复用）。

    params 只按 GRAB_PARAM_KEYS 白名单取（root_password 不在这里，
    在 notify 里）；notify 只按 GRAB_NOTIFY_KEYS 白名单取，token
    绝不落盘（恢复时从环境变量现读）。successes 是已抢到的台数，
    抢机线程每抢到一台就更新一次，恢复时剩余台数 = count - 已抢到。
    返回的 spec 已用 sign_grab_spec 签名（供恢复时 verify_grab_spec
    校验）；调用方直接把返回值写进 update_record(fields=...) 即可。
    """
    spec_params = {}
    for key in GRAB_PARAM_KEYS:
        value = params.get(key) if params else None
        if value is not None:
            spec_params[key] = value
    spec_params["count"] = (params.get("count", 1) or 1) if params else 1
    spec_notify = {}
    for key in GRAB_NOTIFY_KEYS:
        value = notify.get(key) if notify else None
        if value is not None:
            spec_notify[key] = value
    return sign_grab_spec({
        "profile": profile,
        "region": region,
        "compartment_id": compartment_id,
        "params": spec_params,
        "notify": spec_notify,
        "successes": [],
    })


def grab_success_to_dict(result):
    """GrabResult -> 可 JSON 化的字典（恢复时按它重建结果对象）。"""
    return {
        "instance_id": result.instance_id,
        "attempts": result.attempts,
        "releases": result.releases,
        "elapsed_seconds": result.elapsed_seconds,
        "cpu_model": getattr(result, "cpu_model", None),
    }


def grab_success_from_dict(data):
    """字典 -> GrabResult（恢复时用；缺字段时用 0 兜底）。"""
    from oci.grabber import GrabResult

    return GrabResult(
        instance_id=data.get("instance_id", ""),
        attempts=data.get("attempts", 0) or 0,
        releases=data.get("releases", 0) or 0,
        elapsed_seconds=data.get("elapsed_seconds", 0.0) or 0.0,
        cpu_model=data.get("cpu_model"),
    )


def public_record(record):
    """任务记录的公开视图：去掉 grab_spec（里有 root 密码），供 API 返回。

    返回浅拷贝，原记录不动；没有 grab_spec 的记录原样返回拷贝。
    detail 与 logs 里 OCID / IP / Token 形态的值先脱敏
    （redact_sensitive_text），再返回。
    """
    if not record:
        return record
    view = dict(record)
    view.pop("grab_spec", None)
    if isinstance(view.get("detail"), str):
        view["detail"] = redact_sensitive_text(view["detail"])
    if isinstance(view.get("logs"), list):
        view["logs"] = [redact_sensitive_text(str(line))
                        for line in view["logs"]]
    return view


def start_cancel_watcher(path, task_id, stop_event,
                         interval=WATCH_INTERVAL_SECONDS):
    """启动取消监听线程（daemon）：轮询到 cancel_requested 就置 stop_event。

    任务结束（记录消失或到终态）时线程自行退出。path 为 None
    （纯内存模式）或 stop_event 为 None 时不启动，返回 None。
    """
    if not path or stop_event is None:
        return None

    def _watch():
        while not stop_event.is_set():
            record = get_record(path, task_id)
            if record is None or record.get("status") in TERMINAL_STATUSES:
                return
            if record.get("cancel_requested"):
                stop_event.set()
                return
            time.sleep(interval)

    thread = threading.Thread(target=_watch, daemon=True)
    thread.start()
    return thread
