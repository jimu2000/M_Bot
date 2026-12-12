#!/usr/bin/env python3
"""Web SSH 终端后端（FastAPI + WebSocket + Paramiko + xterm.js 前端）。

设计参考 py-web-ssh：每个 SSH 连接对应一个 UUID 会话，前端用 WebSocket
收发终端数据；服务端保留每个会话最近的输出（output_buffer），前端断线
重连时先调 snapshot 接口回放输出，再重新接上 WebSocket。

协议（WebSocket JSON 文本消息）：
  前端 -> 后端：{"type": "input", "data": "..."}   键盘输入，写进 channel
               {"type": "resize", "cols": 80, "rows": 24}
               {"type": "ping"}                    心跳，后端回 {"type": "pong"}
  后端 -> 前端：{"type": "output", "data": "..."}  channel 输出，base64 编码
               {"type": "closed", "reason": "..."} SSH 通道已断开

安全注意：
  - 密码只在内存里用，绝不落盘、不记日志。
  - 主机密钥首次连接不自动信任（2026-01-06 审计）：旧的
    AutoAddPolicy 会在首次连接时无条件入库，中间人换了密钥也
    直接接受；现用 ConfirmingHostKeyPolicy：未知密钥记待确认并
    抛 UnknownHostKeyError（409 + 指纹），前端核对指纹后调
    POST /api/ssh/known-hosts/confirm 确认入库；已存密钥变了
    则抛 HostKeyChangedError（409 + 新指纹），须 force=true 才
    替换。known_hosts 写盘 0600。

认证对接：复用 web.auth 的全局单例 SESSIONS（登录流程与本模块共用
同一个会话字典）；web.config 提供 DATA_DIR（hosts.json 所在目录）与
SESSION_COOKIE 名。web.auth / web.config 不可用时（比如单独跑本模块
的测试）回退到本地默认值与极简内存会话存储。

WebSocket 认证（2026-01-06 审计）：REST 只认 HttpOnly Cookie，
不再接受 ?token=；WebSocket 同样不再接受 ?token=（token 进 URL
会进浏览器历史、反代与服务端访问日志）：只认 HttpOnly Cookie、
Sec-WebSocket-Protocol 子协议里的会话 token、一次性票据
（POST /api/ssh/ticket 发，60 秒有效、一次有效）。
票据也不走 URL（2026-01-07 审计 L4）：票据同样会进浏览器历史、
反代与服务端访问日志，改走 Sec-WebSocket-Protocol 子协议
（形如 mbot-ticket-<票据>，服务端回选该子协议）；?ticket= 已删除。
前端（terminal.js）不走票据、只走 Cookie，不受影响。
"""

import asyncio
import base64
import fcntl
import hashlib
import json
import logging
import os
import re
import secrets
import socket
import tempfile
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import paramiko
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi import WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from oci.dd_init import DD_SSH_PORT, ssh_ports_to_try
from web.security import is_blocked_private_host
from web.security import sanitize_error_text

logger = logging.getLogger(__name__)

# ================= 配置区（放文件顶端，方便修改）=================
SSH_CONNECT_TIMEOUT = 10  # SSH connection timeout (seconds). SSH 连接超时（秒）。
SSH_BANNER_TIMEOUT = 10  # Welcome-banner command execution timeout (seconds). 欢迎横幅命令执行超时（秒）。
OUTPUT_BUFFER_LINES = 1000  # Recent output lines kept per session (for reconnect replay snapshots). 每个会话保留的最近输出行数（供重连回放快照）。
MAX_SESSIONS = 20  # Max concurrent SSH sessions (20 max). 最大并发 SSH 会话数（最大并发 20）。
IDLE_TIMEOUT_MINUTES = 30  # Session idle timeout (minutes); idle sessions are closed automatically. 会话空闲超时（分钟），超时自动关闭。
SESSION_GRACE_MINUTES = 5  # How long a session is kept after its WebSocket disconnects (minutes), for reconnects. WebSocket 断开后会话保留时长（分钟），供重连。
CLEANUP_INTERVAL_SECONDS = 60  # Idle-cleanup background thread check interval (seconds). 空闲清理后台线程的检查间隔（秒）。
WS_OUTPUT_POLL_SECONDS = 0.02  # Output pump polling interval for the channel (seconds). 输出泵轮询 channel 的间隔（秒）。
INSTANCE_SSH_PORTS = ssh_ports_to_try()  # Instance one-click login tries these ports in order: DD_SSH_PORT (DD / hardening script) first, then 22 (OCI default). 实例一键登录按顺序试这些端口：先默认端口（DD / 加固脚本改的端口），再 22（OCI 默认）；实例记录里存了端口时先试记的端口（见 api_ssh_connect_instance）。

# 兜底默认值与 web/config.py 的 DATA_DIR 默认一致（L-5，v2.29.2）：
# MBOT_WEB_DATA_DIR 环境变量优先，否则
# ~/workspace/rbot-clone/web/data。旧值是“仓库根 data/”，与上面
# “hosts.json 在 web.config.DATA_DIR 下”的注释不一致；仅 web.config
# 导入失败时生效，生产两进程都走 MBOT_WEB_DATA_DIR。
DATA_DIR = Path(os.path.expanduser(os.environ.get(
    "MBOT_WEB_DATA_DIR", "~/workspace/rbot-clone/web/data")))
KNOWN_HOSTS_PATH = DATA_DIR / "known_hosts"  # Host keys confirmed by the user (ConfirmingHostKeyPolicy). 用户确认入库的 host key。
HOSTS_FILE = DATA_DIR / "hosts.json"  # Saved host list (for host_id lookups). 已保存主机列表（host_id 查询用）。
SESSION_COOKIE = "mbot_session"  # Login session cookie name. 登录会话 cookie 名。

try:
    # Config shared with other panel modules: hosts.json lives under web.config.DATA_DIR, and the login cookie name is also defined in web.config. 与面板其他模块共用配置：hosts.json 在 web.config.DATA_DIR 下，登录 cookie 名也在 web.config 里定义。
    from web import config as _web_config

    DATA_DIR = Path(_web_config.DATA_DIR)
    KNOWN_HOSTS_PATH = DATA_DIR / "known_hosts"
    HOSTS_FILE = DATA_DIR / "hosts.json"
    SESSION_COOKIE = _web_config.SESSION_COOKIE
except Exception:
    pass  # Fall back to the defaults above when web.config is unavailable. web.config 不可用时用上面的默认值。
# ================================================================

# ASCII art in the welcome banner. 欢迎横幅里的 ASCII 艺术字。
M_BOT_ART = r"""
 __  __           ____     ___    _____
|  \/  |         | __ )   / _ \  |_   _|
| |\/| |         |  _ \  | | | |   | |
| |  | |         | |_) | | |_| |   | |
|_|  |_|  _____  |____/   \___/    |_|
"""

# System-info commands run in the welcome banner. 欢迎横幅里跑的系统信息命令。
BANNER_COMMAND = "uname -a; uptime; df -h /; free -h"


def build_banner(sysinfo: str) -> str:
    """拼欢迎横幅：ASCII 艺术字 + 系统信息（uname 黄、uptime 绿）。"""
    lines = [""]
    lines.append("\x1b[1;36m" + M_BOT_ART.strip("\n") + "\x1b[0m")
    lines.append("\x1b[1;35mM_Bot · Web SSH\x1b[0m")
    lines.append("")
    info_lines = [line for line in sysinfo.splitlines() if line.strip()]
    if info_lines:
        lines.append("\x1b[1;33m" + info_lines[0] + "\x1b[0m")
        if len(info_lines) > 1:
            lines.append("\x1b[1;32m" + info_lines[1] + "\x1b[0m")
        lines.extend(info_lines[2:])
    else:
        lines.append("(系统信息获取失败)")
    lines.append("")
    return "\n".join(lines) + "\n"


# ================= 认证（兼容 web.auth，见模块 docstring）=================

class _FallbackSessionStore:
    """极简内存会话存储（web.auth 未就绪时的临时实现）。

    接口与预期的 web.auth.SessionStore 一致：get / create / delete。
    """

    def __init__(self):
        self._sessions = {}
        self._lock = threading.Lock()

    def create(self, username: str) -> str:
        import secrets

        token = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[token] = {
                "username": username,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        return token

    def get(self, token: Optional[str]):
        if not token:
            return None
        with self._lock:
            return self._sessions.get(token)

    def delete(self, token: str) -> None:
        with self._lock:
            self._sessions.pop(token, None)


_session_store = None


def get_session_store():
    """取会话存储：优先用 web.auth 的全局单例 SESSIONS。

    必须用单例而非新建 SessionStore()——登录流程把会话写进 SESSIONS，
    新建实例的字典是空的，会导致已登录用户也被 401。
    web.auth 不可用时用本地极简实现（内存字典）。
    """
    global _session_store
    if _session_store is None:
        try:
            from web.auth import SESSIONS

            _session_store = SESSIONS
            logger.info("Web SSH 使用 web.auth.SESSIONS 单例")
        except Exception:
            try:
                from web.auth import SessionStore

                _session_store = SessionStore()
            except Exception as exc:
                logger.warning("web.auth 不可用，使用本地内存会话存储：%s", exc)
                _session_store = _FallbackSessionStore()
    return _session_store


# Module-level singleton (tests can patch web.ssh.session_store directly). 模块级单例（测试可直接 patch web.ssh.session_store）。
session_store = get_session_store()


def _token_from_request(request: Request) -> Optional[str]:
    """只认 HttpOnly Cookie：?token= 不再接受。

    token 进 URL 会进浏览器历史、反代与服务端访问日志（2026-01-06
    审计）；REST 调用方一律走 Cookie（浏览器 fetch 默认 same-origin
    带 cookie，见 static/js/app.js 的 MBot.api）。
    """
    return request.cookies.get(SESSION_COOKIE)


def _session_username(session):
    """会话对象取用户名：web.auth 的 SessionStore 返回 str，
    极简内存存储返回 dict。"""
    if session is None:
        return None
    if isinstance(session, str):
        return session
    if isinstance(session, dict):
        return session.get("username")
    return None


def _session_owned_by(entry, username):
    """创建者绑定：该会话记录属不属于调用方。

    2026-01-06 审计跟进（第四份审计）：SSH 会话绑定创建者身份，
    防止 A 用 B 建的会话（读输出、发输入、关会话、走 SFTP）。
    entry 没记 creator（老记录/测试桩）时视为未绑定，任何登录用户
    可用；记了 creator 时只有创建者能用。面板目前只有 admin 一个
    SSH 用户，这是给多用户演进留的纵深防御。
    """
    if not isinstance(entry, dict):
        return False
    creator = entry.get("creator")
    if not creator:
        return True
    return creator == username


def _ws_origin_allowed(websocket):
    """WebSocket Origin 校验：带 Origin 时必须是同站。

    浏览器连 WebSocket 会自动带 Origin；跨站网页（恶意站点）即使用
    户已登录面板也连不上终端（2026-01-06 审计跟进，第四份审计）。
    不带 Origin 的客户端放行并记一条告警日志（L7，2026-01-07
    第五份审计的纵深改进）：一次性票据（POST /api/ssh/ticket 发）
    本来就是给不能带 Cookie 的非浏览器终端客户端用的，那些客户端
    不带 Origin、直接拒绝会误伤它们；且它们不自动带浏览器 cookie，
    CSRF 攻击面不存在。带 Origin 的跨站请求仍直接拒绝。
    """
    origin = (websocket.headers.get("origin") or "").strip()
    if not origin:
        logging.getLogger(__name__).warning(
            "WebSocket：%s 无 Origin，放行（票据/非浏览器终端客户端；"
            "跨站浏览器请求带 Origin 时仍会被拒绝）",
            websocket.url.path)
        return True
    from urllib.parse import urlparse

    return urlparse(origin).netloc == websocket.url.netloc


def require_auth(request: Request):
    """REST 端点的登录校验（FastAPI Depends）。

    只认 HttpOnly Cookie。
    """
    session = session_store.get(_token_from_request(request))
    if session is None:
        raise HTTPException(status_code=401, detail="未登录")
    return session


# ---------------- WebSocket 一次性票据 ----------------
# POST /api/ssh/ticket 发的短效票据（60 秒、一次有效）：给不能带
# Cookie 的 WebSocket 客户端（如非浏览器终端）用；用完即焚。
# 票据走 Sec-WebSocket-Protocol 子协议（2026-01-07 审计 L4），不走
# URL：票据值进 URL 会进浏览器历史、反代与服务端访问日志。
# 客户端连法：new WebSocket(url, "mbot-ticket-<票据>")，服务端接受时
# 回选该子协议；?ticket= 已删除（带票据的 URL 一律 4401）。
WS_TICKET_TTL_SECONDS = 60
WS_TICKET_PROTOCOL_PREFIX = "mbot-ticket-"
_WS_TICKETS = {}
_WS_TICKETS_LOCK = threading.Lock()


def create_ws_ticket(username):
    """发一张 WebSocket 一次性票据，返回票据字符串。

    C-10（2026-01-07 审计跟进）：发新票据时顺手惰性清理已过期条目，
    否则过期未消费的票据会在 _WS_TICKETS 里无限堆积。
    """
    ticket = secrets.token_urlsafe(24)
    now = time.time()
    with _WS_TICKETS_LOCK:
        expired = [t for t, rec in _WS_TICKETS.items()
                   if rec.get("expires", 0) <= now]
        for t in expired:
            del _WS_TICKETS[t]
        _WS_TICKETS[ticket] = {
            "username": username,
            "expires": now + WS_TICKET_TTL_SECONDS,
        }
    return ticket


def consume_ws_ticket(ticket):
    """消费一张票据：存在且未过期返回用户名，否则返回 None（一次性）。"""
    if not ticket:
        return None
    with _WS_TICKETS_LOCK:
        record = _WS_TICKETS.pop(ticket, None)
    if record is None:
        return None
    if record["expires"] <= time.time():
        return None
    return record["username"]


def _ws_auth(websocket: WebSocket):
    """WebSocket 的登录校验，返回 (会话, 回选的子协议 | None)。

    优先级：HttpOnly Cookie > Sec-WebSocket-Protocol 子协议里的
    会话 token > 子协议里的一次性票据（mbot-ticket-<票据>）。
    ?token= 与 ?ticket= 已彻底删除（2026-01-06 / 2026-01-07 审计：
    token/票据不走 URL，URL 会进浏览器历史、反代与服务端访问日志；
    旧客户端请改用 Cookie、子协议或票据子协议）。
    回选的子协议须在 accept 时原样 echo 回去，否则提了子协议的
    浏览器客户端会建连失败。
    """
    token = websocket.cookies.get(SESSION_COOKIE)
    session = session_store.get(token) if token else None
    if session is not None:
        return session, None
    protocols = websocket.headers.get("sec-websocket-protocol") or ""
    offered = [p.strip() for p in protocols.split(",") if p.strip()]
    for proto in offered:
        session = session_store.get(proto)
        if session is not None:
            return session, proto
    for proto in offered:
        if proto.startswith(WS_TICKET_PROTOCOL_PREFIX):
            ticket = proto[len(WS_TICKET_PROTOCOL_PREFIX):]
            username = consume_ws_ticket(ticket)
            if username is not None:
                return username, proto
    return None, None


# ---------------- 主机密钥首次确认（2026-01-06 审计） ----------------
# 旧 AutoAddPolicy 首次连接无条件信任主机密钥，中间人可直接通过；
# 现改为：未知密钥先记待确认（内存，10 分钟过期），抛异常让前端
# 把指纹展示给用户核对，确认后才写进 known_hosts；已存密钥变了
# 须显式 force 确认才替换。

PENDING_HOST_KEY_TTL_SECONDS = 600


class UnknownHostKeyError(Exception):
    """首次连接：主机密钥未知，须用户核对指纹后确认。"""

    def __init__(self, host, port, fingerprint, key_type):
        super().__init__(
            f"未知主机密钥：{host}:{port}（{key_type} {fingerprint}），"
            "请核对指纹后确认")
        self.host = host
        self.port = port
        self.fingerprint = fingerprint
        self.key_type = key_type


class HostKeyChangedError(Exception):
    """主机密钥与 known_hosts 里存的不符（可能中间人 / 主机重装）。"""

    def __init__(self, host, port, fingerprint, key_type,
                 expected_fingerprint=None, mismatch_reasons=None):
        super().__init__(
            f"主机密钥已变更：{host}:{port}（{key_type} {fingerprint}），"
            "请核对后确认是否替换")
        self.host = host
        self.port = port
        self.fingerprint = fingerprint
        self.key_type = key_type
        self.expected_fingerprint = expected_fingerprint
        # mismatch_reasons: classify_host_key_mismatch() 的结果，
        # [{"code", "zh", "en"}]，前端/TG 弹框原样展示，不只写“不匹配”。
        self.mismatch_reasons = mismatch_reasons or []


def host_key_fingerprint(key):
    """主机密钥指纹：(SHA256 指纹, MD5 指纹)，OpenSSH 展示风格。"""
    raw = key.asbytes()
    sha = base64.b64encode(
        hashlib.sha256(raw).digest()).decode("ascii").rstrip("=")
    md5 = ":".join(f"{b:02x}" for b in key.get_fingerprint())
    return f"SHA256:{sha}", md5


_PENDING_HOST_KEYS = {}
_PENDING_HOST_KEYS_LOCK = threading.Lock()

# 待确认主机密钥的共享文件（M3，2026-01-07 审计修补）：之前只存在
# 各进程内存 dict 里，bot 进程记的面板看不到、面板记的 bot 看不到，
# 兜底策略连记录都不调。现落盘到 DATA_DIR/pending_host_keys.json
# （0600，带 TTL），bot 与 web 共用读写；文件是权威状态，内存
# dict 只保留作兼容镜像（本模块内不再以它为准）。
# 记录格式：{"<host>:<port>": {"host", "port", "key_b64", "key_type",
# "fingerprint", "md5_fingerprint", "expires"}}，key_b64 是密钥
# 的 SSH wire 格式（key.asbytes() 的 base64），取回时按 key_type
# 重建 paramiko PKey。
PENDING_HOST_KEYS_FILENAME = "pending_host_keys.json"


def _pending_host_keys_path():
    """共享待确认文件路径（DATA_DIR 下；测试可 patch web.ssh.DATA_DIR）。"""
    return DATA_DIR / PENDING_HOST_KEYS_FILENAME


def _pending_host_keys_lock_path():
    return DATA_DIR / (PENDING_HOST_KEYS_FILENAME + ".lock")


@contextmanager
def _pending_host_keys_locked():
    """跨进程文件锁（flock）：保护待确认文件的读-改-写。"""
    lock_path = _pending_host_keys_lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _load_pending_host_keys_locked():
    """读共享文件里的待确认记录（调用方需已持文件锁；过期条目丢弃）。"""
    try:
        data = json.loads(_pending_host_keys_path().read_text(
            encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    now = time.time()
    return {key: rec for key, rec in data.items()
            if isinstance(rec, dict)
            and isinstance(rec.get("expires"), (int, float))
            and rec["expires"] > now}


def _save_pending_host_keys_locked(records):
    """原子写共享文件（mkstemp + os.replace，0600；调用方需已持文件锁）。"""
    path = _pending_host_keys_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=str(path.parent),
                                    prefix=".pending-host-keys-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(records, handle, ensure_ascii=False, indent=2)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, str(path))
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    os.chmod(path, 0o600)


def _key_from_pending_record(record):
    """按 key_type 把 key_b64 重建成 paramiko PKey；解析失败抛错。"""
    raw = base64.b64decode(record["key_b64"])
    key_type = record.get("key_type") or ""
    if key_type == "ssh-rsa":
        return paramiko.RSAKey(data=raw)
    if key_type == "ssh-dss":
        return paramiko.DSSKey(data=raw)
    if key_type == "ssh-ed25519":
        return paramiko.Ed25519Key(data=raw)
    if key_type.startswith("ecdsa-sha2-"):
        return paramiko.ECDSAKey(data=raw)
    raise ValueError(f"不支持的主机密钥类型：{key_type}")


def _record_pending_host_key(host, port, key, superseded_expected=None,
                             only_if_absent=False):
    """记一条待确认主机密钥，返回 SHA256 指纹（落盘共享，bot/web 共见）。"""
    fingerprint, md5 = host_key_fingerprint(key)
    record = {
        "host": host,
        "port": port,
        "key_b64": base64.b64encode(key.asbytes()).decode("ascii"),
        "key_type": key.get_name(),
        "fingerprint": fingerprint,
        "md5_fingerprint": md5,
        "expires": time.time() + PENDING_HOST_KEY_TTL_SECONDS,
        # 本次确认取代的预期指纹（预期不一致时记）：confirm 只清
        # 这一条，确认期间新登记的预期指纹不误删（审查修复）。
        "superseded_expected": superseded_expected,
    }
    with _PENDING_HOST_KEYS_LOCK:
        with _pending_host_keys_locked():
            records = _load_pending_host_keys_locked()
            if only_if_absent and f"{host}:{port}" in records:
                # 恢复旧记录时已有新登记：保留新记录，不覆盖。
                return records[f"{host}:{port}"].get("fingerprint")
            records[f"{host}:{port}"] = record
            _save_pending_host_keys_locked(records)
        # 兼容镜像：本模块内不再以它为准，但旧调用方可能直接读它。
        _PENDING_HOST_KEYS[(host, port)] = {
            "key": key,
            "key_type": record["key_type"],
            "fingerprint": fingerprint,
            "md5_fingerprint": md5,
            "expires": record["expires"],
            "superseded_expected": record.get("superseded_expected"),
        }
    return fingerprint


def _take_pending_host_key(host, port, fingerprint):
    """取一条待确认密钥（指纹须匹配、未过期）；取走后删除（一次性）。

    记录以共享文件为准；密钥重建失败时同样删除记录并返回 None
    （fail-closed：坏记录不能确认入库）。
    """
    with _PENDING_HOST_KEYS_LOCK:
        with _pending_host_keys_locked():
            records = _load_pending_host_keys_locked()
            record = records.get(f"{host}:{port}")
            if record is None:
                return None
            if record.get("fingerprint") != fingerprint:
                return None
            del records[f"{host}:{port}"]
            _save_pending_host_keys_locked(records)
        _PENDING_HOST_KEYS.pop((host, port), None)
        try:
            key = _key_from_pending_record(record)
        except Exception as exc:  # noqa: BLE001 - 坏记录不确认入库
            logger.warning("待确认主机密钥重建失败（%s:%s）：%s",
                           host, port, exc)
            return None
        return {
            "key": key,
            "key_type": record["key_type"],
            "fingerprint": record["fingerprint"],
            "md5_fingerprint": record["md5_fingerprint"],
            "expires": record["expires"],
            "superseded_expected": record.get("superseded_expected"),
        }


def list_pending_host_keys():
    """列出待确认的主机密钥（不含密钥本身，只含指纹与过期时间）。

    以共享文件为准（bot 记的面板也能看到）；过期条目读时清理。
    """
    now = time.time()
    with _PENDING_HOST_KEYS_LOCK:
        with _pending_host_keys_locked():
            try:
                raw = json.loads(_pending_host_keys_path().read_text(
                    encoding="utf-8"))
            except (OSError, ValueError):
                raw = {}
            records = _load_pending_host_keys_locked()
            # 只有确实清掉了过期条目时才回写（避免每次列举都写盘）。
            if isinstance(raw, dict) and len(records) != len(raw):
                _save_pending_host_keys_locked(records)
        return [{
            "host": record["host"],
            "port": record["port"],
            "key_type": record["key_type"],
            "fingerprint": record["fingerprint"],
            "md5_fingerprint": record["md5_fingerprint"],
            "expires_in_seconds": int(record["expires"] - now),
        } for _key, record in sorted(records.items())]


# ---------------- 预期主机密钥（首次连接自动比对，v2.43.11） ----------------
# 来源：M_Bot 自己新建实例 / 开机时登记的可信指纹，或用户手动加主机时
# 填的可信指纹。首次 SSH 连接时自动比对：
#   指纹一致 -> 直接连，不弹框（写进 known_hosts）；
#   指纹不一致 -> 阻断，弹框讲具体原因（classify_host_key_mismatch）。
# 没有预期指纹时走原来的首次确认流程（ConfirmingHostKeyPolicy）。
# 文件与 pending_host_keys.json 同目录、同款 flock + 原子写盘 + 0600。
EXPECTED_HOST_KEYS_FILENAME = "expected_host_keys.json"


def _expected_host_keys_path():
    return DATA_DIR / EXPECTED_HOST_KEYS_FILENAME


def _expected_host_keys_lock_path():
    return DATA_DIR / (EXPECTED_HOST_KEYS_FILENAME + ".lock")


@contextmanager
def _expected_host_keys_locked():
    lock_path = _expected_host_keys_lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _normalize_fingerprint(fp):
    """指纹归一化：去 SHA256: 前缀、冒号、空格，转小写，便于比对。"""
    if fp is None:
        return ""
    text = str(fp).strip()
    if text.lower().startswith("sha256:"):
        text = text[len("SHA256:"):]
    return text.replace(":", "").replace(" ", "").lower()


def _fingerprints_match(a, b):
    return bool(a and b and _normalize_fingerprint(a) == _normalize_fingerprint(b))


def record_expected_host_key(host, port, fingerprint, source="manual",
                             instance_id=None):
    """登记一条预期主机密钥（建机/开机时调用；覆盖同 host:port 的旧值）。"""
    if not host or not fingerprint:
        raise ValueError("host 与 fingerprint 必填")
    record = {
        "host": host,
        "port": int(port),
        "fingerprint": fingerprint,
        "source": source,
        "instance_id": instance_id,
        "created_at": time.time(),
    }
    with _expected_host_keys_locked():
        path = _expected_host_keys_path()
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(records, dict):
                records = {}
        except (OSError, ValueError):
            records = {}
        records[f"{host}:{port}"] = record
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=str(path.parent),
                                        prefix=".expected-host-keys-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(records, handle, ensure_ascii=False, indent=2)
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, str(path))
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        os.chmod(path, 0o600)
    return record


def get_expected_host_key(host, port):
    """取一条预期主机密钥，没有返回 None。"""
    try:
        records = json.loads(
            _expected_host_keys_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(records, dict):
        return None
    return records.get(f"{host}:{port}")


def clear_expected_host_key(host, port):
    """清掉一条预期主机密钥（主机删除 / IP 回收时调用）。"""
    with _expected_host_keys_locked():
        path = _expected_host_keys_path()
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(records, dict):
            return False
        if f"{host}:{port}" not in records:
            return False
        del records[f"{host}:{port}"]
        fd, tmp_path = tempfile.mkstemp(dir=str(path.parent),
                                        prefix=".expected-host-keys-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(records, handle, ensure_ascii=False, indent=2)
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, str(path))
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        os.chmod(path, 0o600)
    return True


def clear_expected_host_key_if_matches(host, port, fingerprint):
    """仅当当前预期指纹仍等于 fingerprint 时才清掉（持锁内比对）。

    confirm 清理被取代的旧预期时用：确认期间新登记的预期指纹
    与旧的不同，不误删。返回是否删掉。
    """
    with _expected_host_keys_locked():
        path = _expected_host_keys_path()
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(records, dict):
            return False
        current = records.get(f"{host}:{port}")
        if not current or not _fingerprints_match(
                current.get("fingerprint"), fingerprint):
            return False
        del records[f"{host}:{port}"]
        fd, tmp_path = tempfile.mkstemp(dir=str(path.parent),
                                        prefix=".expected-host-keys-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(records, handle, ensure_ascii=False, indent=2)
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, str(path))
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        os.chmod(path, 0o600)
    return True


def classify_host_key_mismatch(expected_fingerprint, actual_fingerprint,
                               reinstalled=False):
    """指纹不一致的具体原因（弹框原样展示，不只写“不匹配”）。

    返回 [{"code", "zh", "en"}]，按最常见的可能性排序：
      reinstall - 主机刚重装 / DD / 换系统，主机密钥重新生成；
      ip_reused - 公网 IP 被回收重分，连到了另一台主机；
      mitm      - 中间人拦截，正在冒充这台主机。
    reinstalled=True（调用方确定刚重装过）时 reinstall 排第一且
    标为最可能；否则三条都列出，并警告“没改过就别确认”。
    """
    reasons = [
        {"code": "reinstall",
         "zh": "主机刚重装 / DD / 换系统，主机密钥重新生成了",
         "en": "Host was reinstalled / DD / OS replaced, host key was regenerated"},
        {"code": "ip_reused",
         "zh": "公网 IP 被回收重分，连到了另一台主机",
         "en": "Public IP was recycled and reassigned to another host"},
        {"code": "mitm",
         "zh": "中间人拦截，正在冒充这台主机",
         "en": "Man-in-the-middle intercepting and impersonating this host"},
    ]
    if reinstalled:
        reasons = [reasons[0], reasons[1], reasons[2]]
    return reasons


def _known_host_key_name(host, port):
    """known_hosts 里的主机名：22 端口用裸主机名，其余用 [host]:port
    （与 paramiko 的 server_hostkey_name 规则一致）。"""
    return host if port == 22 else f"[{host}]:{port}"


def _known_hosts_lock_path():
    """known_hosts 的跨进程锁文件（与 known_hosts 同目录）。"""
    return KNOWN_HOSTS_PATH.parent / "known_hosts.lock"


@contextmanager
def _known_hosts_locked():
    """跨进程文件锁（flock）：保护 known_hosts 的读-改-写。

    C-09（2026-01-07 审计跟进）：与 _pending_host_keys_locked 同一
    模式；两 worker 同时确认两个不同主机时，后写者不再覆盖前写者
    的追加（此前无锁会丢信任记录）。
    """
    lock_path = _known_hosts_lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _write_known_host(host, port, key, replace=False):
    """把一条主机密钥写进 known_hosts（原子写盘，0600）。

    replace=false 时已存在同主机条目则不写；replace=true 时先删掉
    该主机的全部旧条目再追加（密钥变更确认用）。
    写盘（2026-01-07 审计 L1）：不用固定 .tmp 名（同目录可预测、
    旧 open() 默认权限 0644），改 tempfile.mkstemp（随机名、建出来
    就是 0600）；chmod 在 os.replace 之前做，chmod 失败抛错、不静默
    吞掉——失败时临时文件删掉、原 known_hosts 原样不动。
    C-09：读—改—写全程包进 flock（_known_hosts_locked），跨进程
    并发确认不再丢记录。
    """
    name = _known_host_key_name(host, port)
    line = (f"{name} {key.get_name()} "
            f"{base64.b64encode(key.asbytes()).decode('ascii')}\n")
    KNOWN_HOSTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _known_hosts_locked():
        existing = []
        if KNOWN_HOSTS_PATH.exists():
            # P3（v2.29.2）：读取失败直接抛错、禁止覆盖——旧代码 except
            # OSError 后按空列表继续写盘，确认一台新主机密钥会把其他
            # 主机的信任记录整个覆盖（只丢信任记录、不自动信任新主机，
            # 之后连旧主机要重新走首次确认）。只有文件不存在才从空列表
            # 开始；解码失败（ValueError）同样抛错。
            try:
                existing = KNOWN_HOSTS_PATH.read_text(
                    encoding="utf-8").splitlines(keepends=True)
            except (OSError, ValueError) as exc:
                raise OSError(
                    "known_hosts 读取失败，已拒绝写盘（避免覆盖原有信任"
                    f"记录）：{exc}") from exc
        if any(l.strip() == line.strip() for l in existing):
            return True  # 同一密钥已受信任，确认视为成功
        if any(l.split(" ", 1)[0] == name for l in existing if l.strip()):
            if not replace:
                return False
            existing = [l for l in existing
                        if not (l.strip() and l.split(" ", 1)[0] == name)]
        existing.append(line)
        fd, tmp_path = tempfile.mkstemp(dir=str(KNOWN_HOSTS_PATH.parent),
                                        prefix=".known-hosts-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.writelines(existing)
            # chmod 在 replace 之前：临时文件即使已是 0600 也显式再收一次，
            # 失败直接抛错（调用方不得静默吞掉）；成功后才原子替换。
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, str(KNOWN_HOSTS_PATH))
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        os.chmod(KNOWN_HOSTS_PATH, 0o600)
    return True


def confirm_host_key(host, port, fingerprint, force=False):
    """确认一条待确认主机密钥并写进 known_hosts。

    返回 True 表示已写入；待确认记录不存在/指纹不符/已过期返回 False。
    force=true 时替换已变更的旧密钥（HostKeyChangedError 场景）。
    """
    record = _take_pending_host_key(host, port, fingerprint)
    if record is None:
        return False
    # 透传写盘结果（P1）：known_hosts 里已有同主机条目且没 force
    # 时 _write_known_host 返回 False（没写），confirm 绝不能报
    # 成功——否则用户以为新密钥已入库，重连还是被旧密钥挡住。
    # 写盘抛错时把待确认记录记回去，用户修好后可直接再确认，
    # 不必重新连接一次刷 pending。
    try:
        written = _write_known_host(host, port, record["key"],
                                    replace=force)
    except Exception:
        _record_pending_host_key(
            host, port, record["key"],
            superseded_expected=record.get("superseded_expected"),
            only_if_absent=True)
        raise
    if not written:
        logger.warning("主机密钥确认未写入（%s:%s 已有条目且未 "
                       "force 替换）：%s", host, port,
                       record["fingerprint"])
        return False
    logger.info("主机密钥已确认入库：%s:%s（%s）", host, port,
                record["fingerprint"])
    # 用户已确认新密钥：登记的预期指纹若与它不一致就是过期的
    # （重装后新密钥），清掉它，之后以 known_hosts 为准；不清
    # 的话 known_hosts 条目一旦被清，下次连接又会不一致卡死。
    try:
        superseded = record.get("superseded_expected")
        if superseded and not _fingerprints_match(
                superseded, record["fingerprint"]):
            # 持锁内重读再比对删除：确认期间新登记的预期指纹
            # 与 superseded 不同，不误删（审查修复）。
            clear_expected_host_key_if_matches(host, port, superseded)
    except Exception as exc:  # noqa: BLE001 - 清理失败不推翻已入库
        logger.warning("清理过期预期主机密钥失败（%s:%s）：%s",
                       host, port, exc)
    return True


def _verify_console_gateway_key(host, port, key):
    """校验串行控制台网关（内层 Transport）的主机密钥（P3，v2.29.2）。

    外层实例 SSH 走 ConfirmingHostKeyPolicy，但内层 Transport 连
    OCI 控制台端点（instance-console.<region>.oci.oraclecloud.com:443）
    时此前是裸连、不验网关身份。本函数在 proxy.start_client() 之后、
    proxy.auth_publickey() 之前调：取 get_remote_server_key() 的密钥，
    与 known_hosts 里该网关主机名+端口的条目比对——
      - 有条目且密钥一致 -> 通过（返回 None）；
      - 有条目但密钥不同 -> 记待确认并抛 HostKeyChangedError；
      - 无条目 -> 记待确认并抛 UnknownHostKeyError（用户在前端核对
        指纹、confirm_host_key 入库后重试，与外层同一套确认流程）。
    known_hosts 读不到时按“无条目”处理（未知密钥拒绝，不自动信任）。
    校验失败一律在认证之前拒绝，绝不把连接 OCID 的认证发给未验明
    身份的网关。
    """
    fingerprint, _md5 = host_key_fingerprint(key)
    name = _known_host_key_name(host, port)
    stored = {}
    if KNOWN_HOSTS_PATH.exists():
        try:
            stored = paramiko.HostKeys(str(KNOWN_HOSTS_PATH)).lookup(name) \
                or {}
        except Exception as exc:  # noqa: BLE001 - 读不到按无条目处理
            logger.warning("控制台网关密钥校验：known_hosts 读取失败：%s",
                           exc)
            stored = {}
    for stored_key in (stored or {}).values():
        if (stored_key.get_name() == key.get_name()
                and stored_key.asbytes() == key.asbytes()):
            return None
    if stored:
        _record_pending_host_key(host, port, key)
        expected_fp = None
        try:
            first = next(iter(stored.values()))
            expected_fp, _ = host_key_fingerprint(first)
        except Exception:  # noqa: BLE001 - 指纹取不到就不展示
            expected_fp = None
        raise HostKeyChangedError(host, port, fingerprint, key.get_name(),
                                  expected_fingerprint=expected_fp)
    _record_pending_host_key(host, port, key)
    raise UnknownHostKeyError(host, port, fingerprint, key.get_name())


class ConfirmingHostKeyPolicy(paramiko.MissingHostKeyPolicy):
    """未知主机密钥：默认记待确认并抛 UnknownHostKeyError（不自动入库）。

    auto_trust_unknown=True 只给守护路径（看门狗/安全守护/CPU 检测，
    用户明确要求密钥自动确认）：未知密钥自动记录指纹进 known_hosts
    并放行（TOFU），之后连接自动比对；已记录密钥发生变化仍由
    paramiko BadHostKeyException / 预期指纹不一致路径阻断报警，
    绝不自动放行变更。手动网页 SSH 不传此参数，确认框保留。
    paramiko 调 missing_host_key 时传的 hostname 是 [host]:port 形式
    （非 22 端口），这里用建策略时绑定的 host/port，不用它传的值。
    """

    def __init__(self, host, port, auto_trust_unknown=False):
        self._host = host
        self._port = port
        self._auto_trust_unknown = auto_trust_unknown

    def missing_host_key(self, client, hostname, key):
        fingerprint, _md5 = host_key_fingerprint(key)
        # 首次连接自动比对（v2.43.11）：有预期指纹且一致，直接写进
        # known_hosts、不弹框；预期指纹存在但不一致，直接阻断并按
        # 变更处理（带具体原因），不自动信任，但必须记待确认
        # （P1）：不记 pending，用户点确认时 confirm_host_key 查
        # 不到记录、永远确认不了，只能卡死。
        expected = get_expected_host_key(self._host, self._port)
        if expected is not None:
            expected_fp = expected.get("fingerprint")
            if _fingerprints_match(expected_fp, fingerprint):
                _write_known_host(self._host, self._port, key)
                logger.info("主机密钥与预期指纹一致，已自动信任：%s:%s（%s）",
                            self._host, self._port, fingerprint)
                return
            _record_pending_host_key(
                self._host, self._port, key,
                superseded_expected=expected_fp)
            raise HostKeyChangedError(
                self._host, self._port, fingerprint, key.get_name(),
                expected_fingerprint=expected_fp,
                mismatch_reasons=classify_host_key_mismatch(
                    expected_fp, fingerprint))
        if self._auto_trust_unknown:
            _write_known_host(self._host, self._port, key)
            logger.info("守护路径主机密钥自动确认并记录：%s:%s（%s）",
                        self._host, self._port, fingerprint)
            return
        _record_pending_host_key(self._host, self._port, key)
        raise UnknownHostKeyError(self._host, self._port, fingerprint,
                                 key.get_name())


# ================= 主机列表（hosts.json）=================

def load_hosts() -> list:
    """读 DATA_DIR/hosts.json，返回主机记录列表；文件不存在返回空列表。

    支持两种格式：直接是 list，或 {"hosts": [...]}。
    每条记录：{id, name, host, port, username, key_path?}
    """
    if not HOSTS_FILE.exists():
        return []
    try:
        data = json.loads(HOSTS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("hosts.json 读取失败：%s", exc)
        return []
    if isinstance(data, dict):
        data = data.get("hosts", [])
    return data if isinstance(data, list) else []


def get_host(host_id: str):
    """按 id 查一台主机，找不到返回 None。"""
    for record in load_hosts():
        if str(record.get("id")) == str(host_id):
            return record
    return None


# ================= SSH 会话 =================

class SSHSession:
    """一个 SSH 连接：持有一个 paramiko.SSHClient + 一个交互 shell channel。"""

    def __init__(self):
        self.client: Optional[paramiko.SSHClient] = None
        self.channel = None
        # Console sessions hold a proxy Transport (the direct-tcpip forwarding channel lives on it; closing it kills the session). 控制台会话的代理 Transport（转发通道挂在它上面，关了会话就断）。
        self.proxy_transport = None
        self.banner = ""
        self._active = False

    def connect(self, host: str, port: int = 22, username: str = "root",
                password: Optional[str] = None,
                key_path: Optional[str] = None,
                cols: int = 80, rows: int = 24) -> str:
        """建连并打开交互 shell，返回欢迎横幅文本。

        密码或密钥二选一（都不给时走 agent / 默认密钥查找）。
        密码只在内存里传给 paramiko，绝不落盘、不记日志。
        """
        if key_path and not os.path.exists(key_path):
            raise FileNotFoundError(f"密钥文件不存在：{key_path}")
        client = paramiko.SSHClient()
        try:
            if KNOWN_HOSTS_PATH.exists():
                try:
                    client.load_host_keys(str(KNOWN_HOSTS_PATH))
                except Exception as exc:
                    logger.warning("known_hosts 读取失败：%s", exc)
            # 首次连接不自动信任主机密钥：未知密钥记待确认并抛
            # UnknownHostKeyError（409 + 指纹），前端核对后确认入库；
            # 已存密钥变了时 paramiko 抛 BadHostKeyException，转
            # HostKeyChangedError（409 + 新指纹），须 force 确认才替换。
            client.set_missing_host_key_policy(
                ConfirmingHostKeyPolicy(host, port))
            kwargs = {
                "hostname": host,
                "port": port,
                "username": username,
                "timeout": SSH_CONNECT_TIMEOUT,
                "banner_timeout": SSH_BANNER_TIMEOUT,
            }
            if key_path:
                kwargs["key_filename"] = key_path
                kwargs["look_for_keys"] = False
            elif password is not None:
                kwargs["password"] = password
                kwargs["look_for_keys"] = False
                kwargs["allow_agent"] = False
            try:
                client.connect(**kwargs)
            except paramiko.BadHostKeyException as exc:
                # args: (hostname, got_key, expected_key)
                got_key = exc.args[1] if len(exc.args) > 1 else None
                expected_key = exc.args[2] if len(exc.args) > 2 else None
                if got_key is not None:
                    fingerprint, _md5 = host_key_fingerprint(got_key)
                    # 已存密钥变了，但与登记的预期指纹一致（例如重装后
                    # 新密钥已登记）：自动替换 known_hosts 并重连一次。
                    pinned = get_expected_host_key(host, port)
                    pinned_fp = pinned.get("fingerprint") if pinned else None
                    # known_hosts 已有不同密钥（用户已确认 B）时，
                    # 残留旧预期 A 不得自动替换 B（审查修复）。
                    existing_differs = False
                    try:
                        name = _known_host_key_name(host, port)
                        got_blob = base64.b64encode(
                            got_key.asbytes()).decode("ascii")
                        for line in KNOWN_HOSTS_PATH.read_text(
                                encoding="utf-8").splitlines():
                            parts = line.split()
                            if len(parts) >= 3 and parts[0] == name \
                                    and parts[2] != got_blob:
                                existing_differs = True
                    except Exception:
                        existing_differs = True
                    if not existing_differs and _fingerprints_match(
                            pinned_fp, fingerprint):
                        _write_known_host(host, port, got_key, replace=True)
                        logger.info("主机密钥已变更但与预期指纹一致，"
                                    "已自动替换：%s:%s（%s）",
                                    host, port, fingerprint)
                        client.connect(**kwargs)
                    else:
                        _record_pending_host_key(host, port, got_key)
                        expected_fp = None
                        if expected_key is not None:
                            expected_fp, _ = host_key_fingerprint(expected_key)
                        raise HostKeyChangedError(
                            host, port, fingerprint, got_key.get_name(),
                            expected_fingerprint=expected_fp,
                            mismatch_reasons=classify_host_key_mismatch(
                                expected_fp, fingerprint))
                else:
                    raise
            # known_hosts 只读不写（确认入库走 confirm_host_key）；文件
            # 权限收成 0600。
            try:
                if KNOWN_HOSTS_PATH.exists():
                    os.chmod(KNOWN_HOSTS_PATH, 0o600)
            except OSError:
                pass
            # First run the system-info commands via exec_command to get the banner content, then open the interactive shell. 先用 exec_command 跑系统信息命令拿横幅内容，再开交互 shell。
            # The same SSHClient can open multiple channels; the two do not conflict. 同一个 SSHClient 可以开多个 channel，两者不冲突。
            sysinfo = self._fetch_system_info(client)
            channel = client.invoke_shell(width=cols, height=rows)
            self.client = client
            self.channel = channel
            self._active = True
            self.banner = build_banner(sysinfo)
            return self.banner
        except Exception:
            try:
                client.close()
            except Exception:
                pass
            raise

    def connect_console(self, host: str, port: int, connection_ocid: str,
                        instance_id: str, key_path: Optional[str] = None,
                        cols: int = 80, rows: int = 24) -> str:
        """串行控制台两阶段直连，返回欢迎横幅文本。

        OCI 控制台端点（instance-console.<region>.oci.oraclecloud.com:443）
        不接受直接的 "session" channel（会报 ChannelException(3,
        'Unknown channel type')）；正确的接法与 ssh 连接命令的
        ProxyCommand 等价，分两阶段：
          1. 内层 Transport 连控制台端点（用户名是连接 OCID，注册的
             密钥认证），在其上开一个 "direct-tcpip" 转发通道，目的地
             是 (instance_id, 22)；
          2. 外层 SSHClient 以该通道作 socket（sock=channel），再正常
             认证并开交互 shell——shell 通道开在外层 Transport 上，控制
             台服务接受。
        内层 Transport 必须随会话一直活着（关了转发通道就断），存在
        self.proxy_transport 里，close() 时一并关闭。系统信息横幅不取
        （串口控制台不是 shell，exec 通道不适用），用固定横幅。
        """
        pkey = _load_console_private_key(key_path)
        if pkey is None:
            raise paramiko.AuthenticationException(
                "串行控制台密钥未找到：服务端没有注册连接时那把密钥对应"
                "的私钥（MBOT_CONSOLE_SSH_KEY_FILE 或 ~/.ssh/id_ed25519），"
                "请检查后重试")
        proxy = paramiko.Transport((host, port))
        client = None
        try:
            proxy.start_client(timeout=SSH_CONNECT_TIMEOUT)
            # P3（v2.29.2）：先验网关主机密钥，再认证——内层 Transport
            # 此前裸连控制台端点、不验身份；未知/变更的网关密钥记待确认
            # 并拒绝连接（与外层同一套确认流程），绝不把连接 OCID 的
            # 认证发给未验明身份的网关。
            _verify_console_gateway_key(
                host, port, proxy.get_remote_server_key())
            proxy.auth_publickey(connection_ocid, pkey)
            # direct-tcpip forwarding channel to the instance's serial console. 转发通道：目的地是实例 OCID:22（控制台服务据此把流量接到该实例的串口）。
            forward = proxy.open_channel(
                "direct-tcpip", (instance_id, 22), ("127.0.0.1", 0))
            client = paramiko.SSHClient()
            if KNOWN_HOSTS_PATH.exists():
                try:
                    client.load_host_keys(str(KNOWN_HOSTS_PATH))
                except Exception as exc:
                    logger.warning("known_hosts 读取失败：%s", exc)
            # 与常规连接同一套指纹确认：未知密钥先确认入库，变了须 force。
            client.set_missing_host_key_policy(
                ConfirmingHostKeyPolicy(instance_id, 22))
            try:
                client.connect(instance_id, port=22, username="root", pkey=pkey,
                               sock=forward, timeout=SSH_CONNECT_TIMEOUT,
                               banner_timeout=SSH_BANNER_TIMEOUT,
                               look_for_keys=False, allow_agent=False)
            except paramiko.BadHostKeyException as exc:
                got_key = exc.args[1] if len(exc.args) > 1 else None
                expected_key = exc.args[2] if len(exc.args) > 2 else None
                if got_key is not None:
                    fingerprint, _md5 = host_key_fingerprint(got_key)
                    _record_pending_host_key(instance_id, 22, got_key)
                    expected_fp = None
                    if expected_key is not None:
                        expected_fp, _ = host_key_fingerprint(expected_key)
                    raise HostKeyChangedError(
                        instance_id, 22, fingerprint, got_key.get_name(),
                        expected_fingerprint=expected_fp)
                raise
            channel = client.invoke_shell(width=cols, height=rows)
            self.client = client
            self.channel = channel
            self.proxy_transport = proxy
            self._active = True
            self.banner = ("已连接到实例串行控制台\n"
                           "（实例的串口输出将显示在这里，登录提示出现后"
                           "输入 root 及密码登录）")
            return self.banner
        except Exception:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
            try:
                proxy.close()
            except Exception:
                pass
            raise

    @staticmethod
    def _fetch_system_info(client: paramiko.SSHClient) -> str:
        """exec_command 跑 uname/uptime/df/free，失败返回空串（不阻断连接）。"""
        try:
            stdin, stdout, stderr = client.exec_command(
                BANNER_COMMAND, timeout=SSH_BANNER_TIMEOUT)
            try:
                stdout.channel.recv_exit_status()
            except Exception:
                pass
            raw = stdout.read()
            return raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
        except Exception as exc:
            logger.warning("获取系统信息失败：%s", exc)
            return ""
        finally:
            try:
                stdin.close()
                stdout.close()
                stderr.close()
            except Exception:
                pass

    def send(self, data) -> None:
        """写数据进 channel（str 自动按 utf-8 编码）。"""
        if self.channel is None:
            raise RuntimeError("SSH 会话未连接")
        if isinstance(data, str):
            data = data.encode("utf-8", errors="replace")
        self.channel.send(data)

    def recv(self) -> bytes:
        """非阻塞读 channel，有数据返回 bytes，没数据返回 b""。"""
        if self.channel is None:
            return b""
        try:
            if self.channel.recv_ready():
                return self.channel.recv(65536)
        except (EOFError, OSError):
            return b""
        return b""

    def resize(self, cols: int, rows: int) -> None:
        """调终端大小。"""
        if self.channel is not None:
            self.channel.resize_pty(width=cols, height=rows)

    def is_active(self) -> bool:
        """channel 还活着且 transport 还连着。"""
        if not self._active or self.channel is None:
            return False
        if getattr(self.channel, "closed", True):
            return False
        transport = self.client.get_transport() if self.client else None
        if transport is not None and not transport.is_active():
            return False
        # Console sessions also hold a proxy transport (the forwarding channel dies with it). 控制台会话还持有一个代理 Transport（它断了转发通道就断）。
        if self.proxy_transport is not None \
                and not self.proxy_transport.is_active():
            return False
        return True

    def close(self) -> None:
        """关 channel 与 client（控制台会话还关代理 Transport）。"""
        self._active = False
        if self.channel is not None:
            try:
                self.channel.close()
            except Exception:
                pass
            self.channel = None
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
            self.client = None
        if self.proxy_transport is not None:
            try:
                self.proxy_transport.close()
            except Exception:
                pass
            self.proxy_transport = None


# ================= 会话管理器 =================

class SSHSessionManager:
    """线程安全的 SSH 会话字典 + 空闲清理后台线程。

    每条记录：{session, host, port, username, host_id, kind, created_at,
    last_active, output_buffer(deque), ws_connected, disconnected_at}
    （kind 是 "ssh" 或 "console"，见 create_session /
    create_console_session）。
    """

    def __init__(self, start_cleanup_thread: bool = True):
        self._sessions = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._cleanup_thread = None
        if start_cleanup_thread:
            thread = threading.Thread(target=self._cleanup_loop, daemon=True,
                                      name="ssh-cleanup")
            thread.start()
            self._cleanup_thread = thread

    def _cleanup_loop(self) -> None:
        """后台线程：每分钟跑一次 cleanup_idle。"""
        while not self._stop.wait(CLEANUP_INTERVAL_SECONDS):
            try:
                self.cleanup_idle()
            except Exception as exc:
                logger.warning("空闲清理异常：%s", exc)

    def stop(self) -> None:
        """停后台线程（测试/关机用）。"""
        self._stop.set()

    def create_session(self, host: str, port: int = 22, username: str = "root",
                       password: Optional[str] = None,
                       key_path: Optional[str] = None,
                       host_id: Optional[str] = None,
                       cols: int = 80, rows: int = 24,
                       creator: Optional[str] = None) -> str:
        """新建 SSH 会话，返回 session_id（uuid4）。

        超过 MAX_SESSIONS 抛 RuntimeError；连接失败抛 paramiko 异常。
        creator 是建会话的面板登录用户（创建者绑定，见
        _session_owned_by；不传时会话不绑定，任何登录用户可用）。
        """
        with self._lock:
            if len(self._sessions) >= MAX_SESSIONS:
                raise RuntimeError(f"SSH 会话已满（{MAX_SESSIONS} 个），请先关闭一些")
        session = SSHSession()
        banner = session.connect(host, port, username, password=password,
                                 key_path=key_path, cols=cols, rows=rows)
        session_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        output_buffer = deque(maxlen=OUTPUT_BUFFER_LINES)
        output_buffer.extend(banner.splitlines(keepends=True))
        with self._lock:
            self._sessions[session_id] = {
                "session": session,
                "host": host,
                "port": port,
                "username": username,
                "host_id": host_id,
                # Creator binding: the panel user who created this
                # session (None = unbound, legacy/test records).
                # 创建者（面板登录用户；None = 未绑定）。
                "creator": creator,
                # Session kind: "ssh" (regular host login) or "console"
                # (OCI serial console). The console dedupe in
                # create_console_session only ever reuses kind == "console".
                # 会话类型：ssh（常规主机登录）或 console（OCI 串行控制台）；
                # create_console_session 的复用只认 console 类型。
                "kind": "ssh",
                "created_at": now,
                "last_active": now,
                "output_buffer": output_buffer,
                "ws_connected": False,
                "disconnected_at": None,
                # SFTP cache (used by web/sftp.py): created only on first use, and closed together with the session in close_session. SFTP 缓存（web/sftp.py 用）：首次使用时才创建，close_session 里一并关闭。
                "sftp": None,
                "sftp_home": None,
            }
        logger.info("SSH 会话建立：%s -> %s@%s:%s", session_id, username, host, port)
        return session_id

    def create_console_session(self, host: str, port: int,
                               connection_ocid: str, instance_id: str,
                               key_path: Optional[str] = None,
                               cols: int = 80, rows: int = 24,
                               creator: Optional[str] = None) -> str:
        """新建串行控制台会话（两阶段直连，见 SSHSession.connect_console），
        返回 session_id（uuid4）。

        同一实例幂等：OCI 串行控制台每个连接只允许一个 SSH 客户端，
        第二个客户端连上来会把第一个踢掉（控制台端点报 "Closing
        connection. Another ssh client has connected."），所以先查
        有没有该实例还活着的控制台会话，有就直接复用它的 session_id，
        不再新开 SSH 连接。检查 + 拨号 + 入库全程持锁，两个并发的
        POST 也不可能同时拨号。已死（SSH 断了）的同实例控制台会话
        先摘掉再重建。超过 MAX_SESSIONS 抛 RuntimeError；连接失败抛
        paramiko 异常。会话记录里的 host 是控制台端点，username 是
        连接 OCID，host_id 是实例 OCID，kind 是 "console"。
        """
        with self._lock:
            # Reuse a live console session for this instance (OCI allows
            # only one SSH client per console connection; a second dial
            # would kick the first). Dead same-instance console sessions
            # are dropped so the dial below replaces them. The lock is
            # held across check + dial + insert so two concurrent POSTs
            # cannot both dial. 复用该实例还活着的控制台会话（OCI 每个控
            # 制台连接只允许一个 SSH 客户端，第二个拨号会把第一个踢掉）；
            # 已死的同实例会话先摘掉；全程持锁，两个并发 POST 也不会同时拨号。
            for sid, entry in list(self._sessions.items()):
                if entry.get("kind") != "console":
                    continue
                if entry.get("host_id") != instance_id:
                    continue
                if entry["session"].is_active():
                    # 创建者绑定：活着的控制台会话属于别人时不复用
                    # （复用等于把别人的终端交给调用方）；调用方只能
                    # 等对方释放或走自己的连接（OCI 每个控制台连接只
                    # 允许一个 SSH 客户端，第二个拨号会踢掉第一个）。
                    if not _session_owned_by(entry, creator):
                        raise RuntimeError(
                            "该实例的串行控制台正被另一用户使用")
                    entry["last_active"] = datetime.now(timezone.utc)
                    logger.info("串行控制台会话已存在，复用：%s（实例 %s）",
                                sid, instance_id)
                    return sid
                # Dead console session for this instance: drop it (close
                # the SSH objects here; close() only touches paramiko
                # objects and never takes the manager lock). 已死的同实例
                # 控制台会话：摘掉（close 只碰 paramiko 对象，不拿管理器锁）。
                self._sessions.pop(sid, None)
                try:
                    entry["session"].close()
                except Exception:
                    pass
            if len(self._sessions) >= MAX_SESSIONS:
                raise RuntimeError(f"SSH 会话已满（{MAX_SESSIONS} 个），请先关闭一些")
            session = SSHSession()
            banner = session.connect_console(host, port, connection_ocid,
                                             instance_id, key_path=key_path,
                                             cols=cols, rows=rows)
            session_id = str(uuid.uuid4())
            now = datetime.now(timezone.utc)
            output_buffer = deque(maxlen=OUTPUT_BUFFER_LINES)
            output_buffer.extend(banner.splitlines(keepends=True))
            self._sessions[session_id] = {
                "session": session,
                "host": host,
                "port": port,
                "username": connection_ocid,
                "host_id": instance_id,
                # Creator binding (see _session_owned_by).
                # 创建者（面板登录用户；None = 未绑定）。
                "creator": creator,
                "kind": "console",
                "created_at": now,
                "last_active": now,
                "output_buffer": output_buffer,
                "ws_connected": False,
                "disconnected_at": None,
                "sftp": None,
                "sftp_home": None,
            }
            logger.info("串行控制台会话建立：%s -> %s@%s:%s（实例 %s）",
                        session_id, connection_ocid, host, port, instance_id)
            return session_id

    def get(self, session_id: str):
        """取一条会话记录（含 session 对象），不存在返回 None。"""
        with self._lock:
            return self._sessions.get(session_id)

    def close_session(self, session_id: str) -> bool:
        """关闭并删除会话，成功返回 True，不存在返回 False。"""
        with self._lock:
            entry = self._sessions.pop(session_id, None)
        if entry is None:
            return False
        # Close the cached SFTPClient first (stored by web/sftp.py in entry["sftp"]), then the SSH session itself; old records may lack the "sftp" key, so use .get as a fallback. 先关缓存的 SFTPClient（web/sftp.py 在 entry["sftp"] 里存的），再关 SSH 会话本身；老记录可能没有 "sftp" 键，用 .get 兜底。
        sftp_client = entry.get("sftp")
        if sftp_client is not None:
            try:
                sftp_client.close()
            except Exception:
                pass
        try:
            entry["session"].close()
        except Exception:
            pass
        logger.info("SSH 会话关闭：%s", session_id)
        return True

    def list_sessions(self, username=None) -> list:
        """返回会话摘要列表（不含 client/channel 对象）。

        username 传了时只返回该用户自己的会话（未绑定 creator 的老
        记录也返回）；不传时返回全部（管理/测试用）。
        """
        with self._lock:
            entries = sorted(self._sessions.items(),
                             key=lambda item: item[1]["created_at"])
            out = []
            for sid, entry in entries:
                if username is not None and not _session_owned_by(
                        entry, username):
                    continue
                out.append({
                    "session_id": sid,
                    "host": entry["host"],
                    "port": entry["port"],
                    "username": entry["username"],
                    "host_id": entry["host_id"],
                    # "ssh" or "console"; old records (and test stubs) may lack
                    # it, default to "ssh". 新老记录都可能没有 kind，缺省按 ssh。
                    "kind": entry.get("kind", "ssh"),
                    "created_at": entry["created_at"].isoformat(),
                    "last_active": entry["last_active"].isoformat(),
                    "active": entry["session"].is_active(),
                    "ws_connected": entry["ws_connected"],
                })
            return out

    def touch(self, session_id: str) -> None:
        """刷新会话的最后活跃时间。"""
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is not None:
                entry["last_active"] = datetime.now(timezone.utc)

    def append_output(self, session_id: str, text: str) -> None:
        """把一段输出按行追加到 output_buffer（deque 自动丢最旧的行）。"""
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is not None:
                entry["output_buffer"].extend(text.splitlines(keepends=True))

    def snapshot(self, session_id: str) -> Optional[str]:
        """返回 output_buffer 里的最近输出（供重连回放），会话不存在返回 None。"""
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                return None
            return "".join(entry["output_buffer"])

    def cleanup_idle(self) -> int:
        """关掉空闲超时 / WS 断开超宽限期 / SSH 已死无人接管的会话，返回关闭数。"""
        now = datetime.now(timezone.utc)
        victims = []
        with self._lock:
            for sid, entry in self._sessions.items():
                idle_minutes = (now - entry["last_active"]).total_seconds() / 60
                if idle_minutes > IDLE_TIMEOUT_MINUTES:
                    victims.append(sid)
                    continue
                if not entry["ws_connected"] and entry["disconnected_at"] is not None:
                    grace = (now - entry["disconnected_at"]).total_seconds() / 60
                    if grace > SESSION_GRACE_MINUTES:
                        victims.append(sid)
                    elif not entry["session"].is_active():
                        victims.append(sid)  # The SSH connection is dead; waiting for a reconnect is pointless. SSH 已死，等重连也没意义。
        for sid in victims:
            self.close_session(sid)
        if victims:
            logger.info("空闲清理关闭 %d 个 SSH 会话", len(victims))
        return len(victims)


# Module-level singleton (tests can patch web.ssh.manager directly). 模块级单例（测试可直接 patch web.ssh.manager）。
manager = SSHSessionManager()


# ================= FastAPI 路由 =================

router = APIRouter()


class ConnectRequest(BaseModel):
    """POST /api/ssh/connect 的请求体。

    host_id 与手动填 host 二选一：给 host_id 时从 hosts.json 查主机信息，
    body 里的 host/port/username/key_path 可覆盖查到的值。
    """

    host: Optional[str] = None
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    username: Optional[str] = None
    password: Optional[str] = None  # In-memory only; never written to disk or logs. 只在内存里用，绝不落盘、不记日志。
    key_path: Optional[str] = None
    host_id: Optional[str] = None


class HostKeyConfirmBody(BaseModel):
    """POST /api/ssh/known-hosts/confirm 的请求体。

    host/port/fingerprint 须与待确认记录一致（指纹不符拒绝）；
    force=true 时替换已变更的旧密钥（HostKeyChangedError 场景）。
    """

    host: str
    port: int = 22
    fingerprint: str
    force: bool = False


@router.post("/api/ssh/ticket")
def api_ssh_ticket(_session=Depends(require_auth)):
    """发一张 WebSocket 一次性票据（60 秒有效、一次有效）。

    给不能带 HttpOnly Cookie 的 WebSocket 客户端用：拿到票据后连
    /ws/ssh/{session_id}，并在 Sec-WebSocket-Protocol 里带
    "mbot-ticket-<票据>" 子协议（票据绝不放 URL 里，也不写日志）。
    """
    username = _session_username(_session)
    ticket = create_ws_ticket(username or "")
    return {"ok": True, "ticket": ticket,
            "expires_in_seconds": WS_TICKET_TTL_SECONDS}


@router.get("/api/ssh/known-hosts/pending")
def api_ssh_pending_host_keys(_session=Depends(require_auth)):
    """列出待确认的主机密钥（只含指纹，不含密钥本身）。"""
    return {"ok": True, "pending": list_pending_host_keys()}


@router.post("/api/ssh/known-hosts/confirm")
def api_ssh_confirm_host_key(body: HostKeyConfirmBody,
                             _session=Depends(require_auth)):
    """确认一条待确认主机密钥并写进 known_hosts（0600）。

    指纹须与首次连接时返回的一致；记录不存在/过期/指纹不符返回 404。
    """
    if not body.host or not body.fingerprint:
        raise HTTPException(status_code=400, detail="host 与 fingerprint 必填")
    if not confirm_host_key(body.host, body.port or 22,
                            body.fingerprint, force=body.force):
        raise HTTPException(
            status_code=404,
            detail="待确认的主机密钥不存在、已过期或指纹不符，"
                   "请重新连接一次再确认")
    return {"ok": True, "host": body.host, "port": body.port or 22,
            "fingerprint": body.fingerprint}


class ExpectedHostKeyBody(BaseModel):
    """POST /api/ssh/known-hosts/expected 的请求体：登记预期指纹。

    source: "oci-create"（M_Bot 建机/开机时登记）或 "manual"
    （用户手动加主机时填的可信指纹）。登记后首次连接自动比对：
    一致直接连，不一致阻断弹框讲具体原因。
    """

    host: str
    port: int = 22
    fingerprint: str
    source: str = "manual"
    instance_id: Optional[str] = None


@router.post("/api/ssh/known-hosts/expected")
def api_ssh_expected_host_key(body: ExpectedHostKeyBody,
                              _session=Depends(require_auth)):
    """登记一条预期主机密钥（首次连接自动比对用）。"""
    if not body.host or not body.fingerprint:
        raise HTTPException(status_code=400, detail="host 与 fingerprint 必填")
    record = record_expected_host_key(
        body.host, body.port or 22, body.fingerprint,
        source=body.source or "manual", instance_id=body.instance_id)
    return {"ok": True, **record}


@router.get("/api/ssh/known-hosts/expected")
def api_ssh_list_expected_host_keys(_session=Depends(require_auth)):
    """列出已登记的预期主机密钥（只含指纹，不含密钥本身）。"""
    try:
        records = json.loads(
            _expected_host_keys_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        records = {}
    if not isinstance(records, dict):
        records = {}
    return {"ok": True, "expected": sorted(records.values(),
                                           key=lambda r: (r.get("host", ""),
                                                          r.get("port", 0)))}


def _host_key_error_response(exc):
    """UnknownHostKeyError / HostKeyChangedError -> 409 响应。"""
    code = ("host_key_changed" if isinstance(exc, HostKeyChangedError)
            else "unknown_host_key")
    detail = {
        "error": sanitize_error_text(str(exc)),
        "code": code,
        "host": exc.host,
        "port": exc.port,
        "fingerprint": exc.fingerprint,
        "key_type": exc.key_type,
    }
    if isinstance(exc, HostKeyChangedError):
        detail["expected_fingerprint"] = exc.expected_fingerprint
        # 不一致的具体原因，前端弹框原样展示。
        detail["mismatch_reasons"] = exc.mismatch_reasons or \
            classify_host_key_mismatch(exc.expected_fingerprint,
                                       exc.fingerprint)
    return JSONResponse(status_code=409, content={"ok": False, **detail})


@router.post("/api/ssh/connect")
def api_ssh_connect(body: ConnectRequest, _session=Depends(require_auth)):
    """新建 SSH 会话，成功返回 {session_id, host, username}。

    首次连接未知主机密钥时返回 409（code=unknown_host_key，含指纹）：
    前端展示指纹让用户核对，确认后调 POST /api/ssh/known-hosts/confirm
    再重连。已存密钥变了时返回 409（code=host_key_changed）。
    """
    host, port, username, key_path = body.host, body.port, body.username, body.key_path
    if body.host_id:
        record = get_host(body.host_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"主机不存在：{body.host_id}")
        host = host or record.get("host")
        username = username or record.get("username", "root")
        port = port or record.get("port", 22)
        key_path = key_path or record.get("key_path")
    port = port or 22
    if not host or not username:
        raise HTTPException(status_code=400, detail="host 与 username 必填（或提供 host_id）")
    if body.host:
        # 手动输入的主机/端口加内网访问限制（2026-01-06 审计跟进，
        # 第四份审计）：面板服务端替用户 SSH，手动填 10/172.16/
        # 192.168/169.254/::1 等于把面板当内网跳板。127.0.0.0/8
        # 放行（面板本机，管理员直连本机是合法用途，与代理设置的
        # 回环放行同理）。host_id 查出来的已保存主机是管理员事先
        # 登记过的，不在这里拦。
        blocked, reason = is_blocked_private_host(host)
        if blocked:
            raise HTTPException(
                status_code=400, detail=f"主机被拒绝：{reason}")
    try:
        session_id = manager.create_session(
            host, port, username, password=body.password,
            key_path=key_path, host_id=body.host_id,
            creator=_session_username(_session))
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"密钥文件不存在：{sanitize_error_text(str(exc))}")
    except (UnknownHostKeyError, HostKeyChangedError) as exc:
        return _host_key_error_response(exc)
    except paramiko.AuthenticationException:
        raise HTTPException(status_code=401, detail="SSH 认证失败：用户名或密码/密钥不正确")
    except (paramiko.SSHException, OSError, socket.timeout) as exc:
        raise HTTPException(status_code=502, detail=f"SSH 连接失败：{sanitize_error_text(str(exc))}")
    # Logs record only host/username, never passwords. 日志只记 host/username，绝不记密码。
    logger.info("SSH 连接成功：%s@%s:%s -> %s", username, host, port, session_id)
    return {"session_id": session_id, "host": host, "username": username}


class ConnectInstanceRequest(BaseModel):
    """POST /api/ssh/connect-instance 的请求体：实例卡片 SSH 一键直连。"""

    instance_id: str
    profile: Optional[str] = None
    region: Optional[str] = None


@router.post("/api/ssh/connect-instance")
def api_ssh_connect_instance(body: ConnectInstanceRequest,
                             _session=Depends(require_auth)):
    """实例卡片 SSH 一键直连：查实例公网 IP，用 root 密码自动登录 root。

    密码优先级：环境变量固定密码（MBOT_FIXED_ROOT_PASSWORD）优先，
    没设时回落到开机时按实例存进凭据库的那份。密码只在服务端内存里
    用，绝不返回给前端、不记日志。两种密码都没有、实例无公网 IP、
    或自动登录失败时返回明确错误，前端回落到手动连接表单（预填主机）。
    端口先试实例记录里存的端口（记了才试），再试默认端口（DD / 加固脚本改的端口），最后试 22（OCI 默认）。
    """
    password = os.environ.get("MBOT_FIXED_ROOT_PASSWORD", "").strip()
    if not password:
        # Fall back to the per-instance password saved at creation time. 没设固定密码时，回落到开机时按实例存的那份。
        try:
            from tgbot.instance_credentials import get_root_password
            password = get_root_password(body.instance_id) or ""
        except Exception:
            password = ""
    if not password:
        raise HTTPException(
            status_code=400,
            detail="未设置固定 root 密码（MBOT_FIXED_ROOT_PASSWORD），"
                   "且该实例没有保存的 root 密码，无法自动登录；"
                   "请在连接表单里手动输入密码")
    try:
        # Lazy imports: web.deps pulls in oci + tgbot config; importing at
        # module top would risk a cycle with the app wiring. 延迟导入：
        # web.deps 会拉 oci 与 tgbot 配置，模块顶层导入可能与应用装配循环。
        from web.deps import resolve_profile
        from oci.network import get_public_ip
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"服务端依赖不可用：{sanitize_error_text(str(exc))}")
    try:
        cli, _compartment_id = resolve_profile(body.profile, body.region)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=sanitize_error_text(str(exc)))
    try:
        host = get_public_ip(cli, body.instance_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"查实例公网 IP 失败：{sanitize_error_text(str(exc))}")
    if not host:
        raise HTTPException(status_code=502, detail="实例暂无公网 IP，无法直连")
    auth_failed = False
    last_error = None
    # 试端口顺序：实例记录里存的端口 → 默认端口 → 22。记了端口的实例
    #（例如记了非默认端口的老实例）先试记的端口，否则一键直连
    # 永远连不上；没记端口时就是默认顺序（默认端口 → 22）。
    try:
        from tgbot.instance_credentials import get_ssh_port
        recorded_port = get_ssh_port(body.instance_id)
    except Exception:
        recorded_port = None
    ports = list(ssh_ports_to_try(recorded_port))
    for port in ports:
        try:
            session_id = manager.create_session(
                host, port, "root", password=password,
                creator=_session_username(_session))
        except (UnknownHostKeyError, HostKeyChangedError) as exc:
            return _host_key_error_response(exc)
        except paramiko.AuthenticationException:
            auth_failed = True
            last_error = "SSH 认证失败：root 密码不正确"
            continue
        except (paramiko.SSHException, OSError, socket.timeout) as exc:
            last_error = f"SSH 连接失败：{exc}"
            continue
        logger.info("实例 SSH 直连成功：root@%s:%s -> %s", host, port, session_id)
        if recorded_port != port:
            try:
                from tgbot.instance_credentials import (
                    update_credential_ssh_port)
                update_credential_ssh_port(body.instance_id, port, ip=host)
            except Exception:  # noqa: BLE001 - 回填失败不阻断登录
                pass
        return {"session_id": session_id, "host": host,
                "username": "root", "port": port}
    if auth_failed:
        raise HTTPException(
            status_code=401,
            detail=sanitize_error_text(last_error) if last_error else "SSH 认证失败")
    detail = sanitize_error_text(last_error) if last_error else "SSH 连接失败"
    if recorded_port is None:
        detail += ("；未记录 SSH 端口（已试公开默认端口与 22），"
                   "若该机改过自定义端口，请在实例详情设置 SSH 端口后重试")
    raise HTTPException(status_code=502, detail=detail)


# OCI 串行控制台的连接串（oci/instance.py 的 get_serial_console 返回的
# connection-string），实测格式（见 docs/rescue-feature-v2.md）：
#   ssh -o ProxyCommand='ssh -W %h:%p -p 443 <connection-ocid>@instance-console.<region>.oci.oraclecloud.com' <instance-ocid>
# 外层 ssh 的目标是实例 OCID（只作 %h 传给 ProxyCommand），真正要连的
# 是 ProxyCommand 里的控制台主机：用户名是连接 OCID，端口 443，密钥用
# 注册连接时那把 RSA 公钥对应的私钥。
# OCI serial console connection strings (the connection-string returned by
# oci/instance.py get_serial_console), verified format (see
# docs/rescue-feature-v2.md): the outer ssh target is the instance OCID
# (only passed as %h to the ProxyCommand); the real endpoint is the
# console host inside the ProxyCommand, username = connection OCID,
# port 443, keyed by the private key matching the registered RSA key.
_CONSOLE_HOST_RE = re.compile(
    r"^instance-console\.[a-z0-9-]+\.oci\.oraclecloud\.com$")
_CONSOLE_USER_HOST_RE = re.compile(r"(\S+)@(\S+)")
# Instance OCID in the outer ssh target of a console connection string
# (the direct-tcpip destination of the forwarding channel). 控制台连接
# 命令中外层 ssh 目标里的实例 OCID（转发通道的 direct-tcpip 目的地）。
# Real OCIDs carry a region (ocid1.instance.oc1.ap-singapore-1.<id>);
# test fixtures use the region-less form (ocid1.instance.oc1..<id>).
# Both must match: the old regex only matched the region-less form, so
# direct-connect rejected every real connection string with a 400.
_INSTANCE_OCID_RE = re.compile(
    r"ocid1\.instance\.oc1\.\.?(?:[a-z0-9-]+\.)?[a-z0-9]+")


def parse_console_connection_string(connection_string):
    """解析串行控制台连接串，返回 (host, port, username, instance_id)。

    先认 ProxyCommand 形式（OCI 实测格式），再认简单形式
    ssh [-i key] [-p port] user@host；host 必须是 OCI 控制台主机
    （instance-console.<region>.oci.oraclecloud.com），否则报
    ValueError（本接口只连 OCI 控制台，任意主机走手动连接表单）。
    instance_id 是外层 ssh 的目标（实例 OCID），直连时作
    direct-tcpip 通道的目的地；命令里没有实例 OCID（如只有内层
    ssh 的简单形式）时报 ValueError——没有它无法转发到串口。
    """
    text = (connection_string or "").strip()
    if not text:
        raise ValueError("串行控制台连接命令为空")
    # ProxyCommand 形式：取引号里的内层 ssh 命令。
    proxy = re.search(r"ProxyCommand='([^']+)'", text)
    inner = proxy.group(1) if proxy else text
    port_match = re.search(r"-p\s+(\d+)", inner)
    port = int(port_match.group(1)) if port_match else 443
    user_host = _CONSOLE_USER_HOST_RE.search(inner)
    if not user_host:
        raise ValueError(f"无法解析串行控制台连接命令：{text[:80]}")
    username, host = user_host.group(1), user_host.group(2)
    if not _CONSOLE_HOST_RE.match(host):
        raise ValueError(f"不是 OCI 串行控制台主机：{host}")
    instance_match = _INSTANCE_OCID_RE.search(text)
    if not instance_match:
        raise ValueError(
            "串行控制台连接命令里没有实例 OCID，无法直连；请用控制台"
            "弹窗里新获取的连接命令重试")
    return host, port, username, instance_match.group(0)


def _console_private_key_path():
    """串行控制台登录用的私钥路径（服务端文件）。

    注册连接时用的公钥由环境变量 MBOT_CONSOLE_SSH_KEY_FILE 指定，
    没设时走 ~/.ssh/id_rsa.pub（与 oci/instance.py 的
    get_serial_console、oci/console.py 同一套解析；串行控制台只接受
    RSA，默认走 id_rsa.pub。以前这里默认 id_ed25519.pub，与 console.py
    不一致，注册用的密钥和连接时用的密钥会对不上而报 401）；私钥是
    公钥路径去掉 .pub 后缀。
    文件不存在时返回 None——此时 paramiko 走默认查找（ssh-agent 与
    ~/.ssh/id_rsa、id_ed25519 等），与直接跑连接命令的行为一致。
    """
    pub = os.environ.get("MBOT_CONSOLE_SSH_KEY_FILE") or \
        os.path.expanduser("~/.ssh/id_rsa.pub")
    private = pub[:-4] if pub.endswith(".pub") else pub
    return private if os.path.isfile(private) else None


def _load_console_private_key(key_path=None):
    """加载串行控制台登录用的私钥，返回 paramiko PKey 对象，找不到返回 None。

    依次试：显式 key_path（或 _console_private_key_path 解析出的那把）、
    ~/.ssh/id_ed25519、~/.ssh/id_rsa，最后试 ssh-agent 里的密钥。
    加密私钥（无口令解不开）跳过。供两阶段直连用：内层 Transport 与
    外层 SSHClient 都要拿这个 PKey 做认证（注册连接时用的就是这把）。
    """
    candidates = []
    resolved = key_path or _console_private_key_path()
    if resolved:
        candidates.append(resolved)
    for default in ("~/.ssh/id_ed25519", "~/.ssh/id_rsa"):
        expanded = os.path.expanduser(default)
        if expanded not in candidates:
            candidates.append(expanded)
    for candidate in candidates:
        if not os.path.isfile(candidate):
            continue
        for key_cls in (paramiko.RSAKey, paramiko.Ed25519Key,
                        paramiko.ECDSAKey):
            try:
                return key_cls.from_private_key_file(candidate)
            except paramiko.SSHException:
                continue  # 不是这种密钥类型，换下一种试。
            except (OSError, ValueError):
                break  # 文件读不了，换下一个文件。
    try:
        agent_keys = paramiko.Agent().get_keys()
    except Exception:
        agent_keys = []
    return agent_keys[0] if agent_keys else None


class ConnectConsoleRequest(BaseModel):
    """POST /api/ssh/connect-console 的请求体。

    connection_string 是串行控制台弹窗里显示的那条连接命令（服务端
    据此解析出控制台主机/端口/连接 OCID 与实例 OCID 并两阶段直连）；
    label 是终端标签。
    """

    connection_string: str
    label: Optional[str] = None


@router.post("/api/ssh/connect-console")
def api_ssh_connect_console(body: ConnectConsoleRequest,
                            _session=Depends(require_auth)):
    """串行控制台直连：两阶段连接（见 SSHSession.connect_console）。

    救机入口（实例自身 SSH 不通时用）：先以内层 Transport 连 OCI 串行
    控制台主机（443 端口，用户名是连接 OCID，密钥认证），在其上开
    direct-tcpip 转发通道到实例 OCID:22，再以外层 SSHClient 经该通道
    开交互 shell，返回 session_id，前端据此在终端页开标签。密钥只在
    服务端用，绝不返回给前端、不记日志。解析失败报 400；密钥认证失败
    报 401；连不上报 502。
    """
    try:
        host, port, username, instance_id = \
            parse_console_connection_string(body.connection_string)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"连接串无效：{sanitize_error_text(str(exc))}")
    try:
        session_id = manager.create_console_session(
            host, port, username, instance_id,
            key_path=_console_private_key_path(),
            creator=_session_username(_session))
    except (UnknownHostKeyError, HostKeyChangedError) as exc:
        return _host_key_error_response(exc)
    except paramiko.AuthenticationException:
        raise HTTPException(
            status_code=401,
            detail="串行控制台认证失败：服务端没有注册连接时那把 RSA 密钥"
                   "对应的私钥（MBOT_CONSOLE_SSH_KEY_FILE 或 ~/.ssh/"
                   "id_ed25519），请检查后重试")
    except (paramiko.SSHException, OSError, socket.timeout) as exc:
        raise HTTPException(status_code=502, detail=f"串行控制台连接失败：{sanitize_error_text(str(exc))}")
    logger.info("串行控制台直连成功：%s@%s:%s（实例 %s）-> %s",
                username, host, port, instance_id, session_id)
    return {"session_id": session_id, "host": host,
            "username": username, "port": port,
            "instance_id": instance_id}


@router.get("/api/ssh/sessions")
def api_ssh_list_sessions(_session=Depends(require_auth)):
    """列出当前 SSH 会话摘要（只列自己的；创建者绑定）。"""
    sessions = manager.list_sessions(
        username=_session_username(_session))
    return {"sessions": sessions, "total": len(sessions),
            "max_sessions": MAX_SESSIONS}


@router.delete("/api/ssh/sessions/{session_id}")
def api_ssh_close_session(session_id: str, _session=Depends(require_auth)):
    """关闭一个 SSH 会话（只能关自己的；创建者绑定）。"""
    entry = manager.get(session_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if not _session_owned_by(entry, _session_username(_session)):
        raise HTTPException(status_code=403, detail="该会话属于其他用户")
    if not manager.close_session(session_id):
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"ok": True, "session_id": session_id}


@router.get("/api/ssh/sessions/{session_id}/snapshot")
def api_ssh_snapshot(session_id: str, _session=Depends(require_auth)):
    """返回会话最近输出（供前端重连时回放；只能看自己的）。"""
    entry = manager.get(session_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if not _session_owned_by(entry, _session_username(_session)):
        raise HTTPException(status_code=403, detail="该会话属于其他用户")
    output = manager.snapshot(session_id)
    if output is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"session_id": session_id, "output": output}


@router.websocket("/ws/ssh/{session_id}")
async def ssh_websocket(websocket: WebSocket, session_id: str):
    """WebSocket 终端通道（协议见模块 docstring）。"""
    session, subprotocol = _ws_auth(websocket)
    if session is None:
        await websocket.close(code=4401)
        return
    # Origin 校验：带 Origin 的跨站页面连不上终端（见 _ws_origin_allowed）。
    if not _ws_origin_allowed(websocket):
        await websocket.close(code=4403)
        return
    entry = manager.get(session_id)
    if entry is None:
        await websocket.close(code=4404)
        return
    # 创建者绑定：不是自己的会话不许接（见 _session_owned_by）。
    if not _session_owned_by(entry, _session_username(session)):
        await websocket.close(code=4403)
        return
    session = entry["session"]
    # 回选客户端提的子协议（会话 token / 票据子协议）：不 echo 的话
    # 提了子协议的浏览器客户端建连失败；Cookie 认证时 subprotocol
    # 为 None，原样 accept。
    if subprotocol is not None:
        await websocket.accept(subprotocol=subprotocol)
    else:
        await websocket.accept()
    entry["ws_connected"] = True
    entry["disconnected_at"] = None
    manager.touch(session_id)

    loop = asyncio.get_running_loop()
    stop_event = threading.Event()

    def _schedule(coro):
        """从输出泵线程往事件循环里投递一个协程（吞掉已关闭时的异常）。"""
        try:
            fut = asyncio.run_coroutine_threadsafe(coro, loop)
            fut.add_done_callback(
                lambda f: f.exception() if not f.cancelled() else None)
        except RuntimeError:
            pass

    def _pump():
        """后台线程：循环读 channel 输出，写 output_buffer 并推给前端。"""
        try:
            while not stop_event.is_set():
                try:
                    data = session.recv()
                except Exception:
                    break
                if data:
                    text = data.decode("utf-8", errors="replace")
                    manager.append_output(session_id, text)
                    manager.touch(session_id)
                    payload = base64.b64encode(data).decode("ascii")
                    _schedule(websocket.send_json({"type": "output", "data": payload}))
                else:
                    if not session.is_active():
                        break
                    time.sleep(WS_OUTPUT_POLL_SECONDS)
        finally:
            if not stop_event.is_set():
                # The channel died (not a client-initiated disconnect); notify the frontend. channel 死了（不是前端主动断开），通知前端。
                _schedule(websocket.send_json(
                    {"type": "closed", "reason": "SSH 会话已断开"}))

    pump_thread = threading.Thread(target=_pump, daemon=True,
                                   name=f"ssh-pump-{session_id[:8]}")
    pump_thread.start()
    try:
        while True:
            try:
                msg = await websocket.receive_json()
            except WebSocketDisconnect:
                break
            except Exception:
                break
            mtype = msg.get("type")
            if mtype == "input":
                data = msg.get("data", "")
                if data:
                    try:
                        session.send(data)
                    except Exception as exc:
                        logger.warning("SSH 写入失败：%s", exc)
                        break
                    manager.touch(session_id)
            elif mtype == "resize":
                try:
                    session.resize(int(msg.get("cols", 80)), int(msg.get("rows", 24)))
                except (TypeError, ValueError):
                    pass
            elif mtype == "ping":
                await websocket.send_json({"type": "pong"})
    finally:
        stop_event.set()
        entry["ws_connected"] = False
        entry["disconnected_at"] = datetime.now(timezone.utc)
        # Note: do not close the SSH session; keep it for SESSION_GRACE_MINUTES so the frontend can reconnect, and let the idle-cleanup thread close it for real when it expires. 注意：不断开 SSH 会话，保留 SESSION_GRACE_MINUTES 供前端重连；空闲清理线程到期后才真正关闭。
