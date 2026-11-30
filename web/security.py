#!/usr/bin/env python3
"""Web 面板共享安全工具（2026-01-06 安全审计 Web 组）。

本模块只放无状态纯函数 + 轻量文件操作，供 web/ 各路由复用：
  - atomic_write_json：flock + 临时文件 + os.replace + 0600 写 JSON。
  - is_blocked_private_url：SSRF 校验（禁审计清单列出的内网段）。
  - sanitize_error_text：对外错误脱敏（遮 OCID / 绝对路径）。
  - get_client_ip：XFF 只信可信反代，否则用直连 IP。
  - CSRF token（与会话绑定，HMAC）。
  - content_disposition：RFC5987 文件名。
  - audit_log：操作审计日志（只记动作与标识，不记密钥/密码）。

注意：不从本模块 import web.auth / web.routes，避免循环导入。
"""

import fcntl
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import socket
import tempfile
import urllib.parse

logger = logging.getLogger(__name__)

# ---------------- 原子写 JSON（0600） ----------------

def atomic_write_json(path, data):
    """原子写 JSON 文件：flock 排他锁 + 同目录临时文件 + os.replace。

    写完 chmod 0600；chmod 失败抛 OSError（与 Bot 侧
    tgbot/_secure_io.atomic_write_json 一致，不静默吞掉——权限
    没收拢的文件一旦被别的进程读到就是泄露，调用方必须知道）。
    调用方需保证 data 可 JSON 序列化。
    锁文件为 path + ".lock"，与任务文件 tasks.json 的锁模式一致。
    """
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    lock_path = path + ".lock"
    with open(lock_path, "a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            fd, tmp_path = tempfile.mkstemp(
                dir=parent or ".", prefix=".mbot-json-")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(data, handle, ensure_ascii=False, indent=2)
                os.replace(tmp_path, path)
            except BaseException:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
                raise
            os.chmod(path, 0o600)
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


# ---------------- SSRF：禁内网段 ----------------

# 审计清单明确禁用的网段（另加回环 127.0.0.0/8 与 fe80::/10）。
# 注意：故意不用 ipaddress.is_private()——它还含 198.18/15（CGNAT）
# 与 192.0.2/24、203.0.113/24 等文档段；本沙箱的 DNS 会把公网域名
# 解析到 198.18.x.x 的出口地址，用 is_private 会误杀正常公网 URL。
# 2026-01-07 第五份审计 M13 补：fc00::/7（IPv6 ULA）、0.0.0.0/8、
# 100.64.0.0/10（CGNAT 共享地址段）此前漏禁，一并补进。
_BLOCKED_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fc00::/7"),
)


_LOOPBACK_V4 = ipaddress.ip_network("127.0.0.0/8")


def _ip_is_blocked(ip, allow_loopback=False):
    """IP 是否落在禁用的内网/回环/链路本地段。

    allow_loopback=True 时 127.0.0.0/8 不算禁用：本机回环是面板
    自己的地址，代理（Clash/sing-box 常跑在 127.0.0.1:7890）与
    直连本机 SSH 的合法用途都在这里；::1 仍禁（除非调用方另行放行）。
    """
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    # IPv4-mapped IPv6（::ffff:127.0.0.1）本质上就是 IPv4：先解回
    # IPv4 再走 IPv4 黑名单，否则映射地址能绕过全部 IPv4 段检查
    # （第 5 批审计 P2：[::ffff:127.0.0.1]、[::ffff:10.0.0.1]、
    # [::ffff:169.254.169.254] 原先全部放行）。
    if addr.version == 6 and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if allow_loopback and addr in _LOOPBACK_V4:
        return False
    return any(addr in net for net in _BLOCKED_NETWORKS)


def is_blocked_private_url(url, allow_loopback=False, fail_closed=False):
    """URL 是否指向内网段（SSRF 校验）。

    返回 (blocked: bool, reason: str)。规则：
      - 主机是 IP 字面量：落在禁用段直接禁。
      - 主机是域名：DNS 解析，任一解析结果落禁用段即禁；
        解析失败时默认放行并记 warning（DNS 临时故障不应把正常
        配置锁死；字面量 IP 与已解析的内网结果仍严格拦截），
        fail_closed=True 时则拒绝（2026-01-07 第五份审计 M13：
        Bark 这类服务端主动外联场景，配置时解析失败即拒绝保存——
        解析失败的域名之后解析到内网也不再有校验机会）。
      - 无主机 / 协议不是 http(s)/socks5 时也视为禁用（调用方按
        400 处理；代理地址允许 socks5，Bark 只允许 http(s)，
        协议校验由调用方另做）。
      - allow_loopback=True 时放行 127.0.0.0/8：代理设置的典型
        用法正是本机代理（127.0.0.1:7890），禁掉等于禁掉该功能；
        Bark 等服务端主动外联的场景保持默认 False（Bark 地址
        指向本机没有意义）。
    """
    if not url or not isinstance(url, str):
        return True, "地址为空"
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return True, "地址无法解析"
    host = (parsed.hostname or "").strip()
    if not host:
        return True, "地址缺少主机名"
    if _ip_is_blocked(host, allow_loopback):
        return True, f"主机 {host} 属于内网段，禁止访问"
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError) as exc:
        if fail_closed:
            logger.warning("SSRF 校验：域名 %s 解析失败，拒绝（fail-closed）：%s",
                           host, exc)
            return True, f"域名 {host} 解析失败，无法确认目标不是内网地址"
        logger.warning("SSRF 校验：域名 %s 解析失败，放行并记录：%s",
                       host, exc)
        return False, ""
    for info in infos:
        ip = info[4][0]
        if _ip_is_blocked(ip, allow_loopback):
            return True, f"主机 {host} 解析到内网地址 {ip}，禁止访问"
    return False, ""


def is_blocked_private_host(host, allow_loopback=True, fail_closed=False):
    """裸主机名/IP 是否指向内网段（供 SSH 手动输入等没有 URL 的场景）。

    与 is_blocked_private_url 同规则，但入参是裸主机名（不用先拼
    URL）。allow_loopback 默认 True：127.0.0.0/8 是面板本机，管理
    员直连本机 SSH 是合法用途；10/8、172.16/12、192.168/16、
    169.254/16、::1、fe80::/10 仍禁。DNS 解析失败时默认放行并记
    warning；fail_closed=True 时拒绝（M13，服务端外联场景用）。
    """
    if not host or not isinstance(host, str):
        return True, "主机为空"
    host = host.strip()
    if not host:
        return True, "主机为空"
    if _ip_is_blocked(host, allow_loopback):
        return True, f"主机 {host} 属于内网段，禁止访问"
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError) as exc:
        if fail_closed:
            logger.warning("内网校验：主机 %s 解析失败，拒绝（fail-closed）：%s",
                           host, exc)
            return True, f"主机 {host} 解析失败，无法确认目标不是内网地址"
        logger.warning("内网校验：主机 %s 解析失败，放行并记录：%s",
                       host, exc)
        return False, ""
    for info in infos:
        ip = info[4][0]
        if _ip_is_blocked(ip, allow_loopback):
            return True, f"主机 {host} 解析到内网地址 {ip}，禁止访问"
    return False, ""


def resolve_validated_ips(host, allow_loopback=False):
    """解析一次并校验全部结果，返回去重后的 IP 列表（M-5，v2.29.2）。

    DNS 钉死的解析端：调用方必须用这次返回的 IP 字面量建连，不
    得再解析一次——复核与取数各解析一次时，攻击者控制目标域名的
    DNS 可在复核时返回公网 IP、取数时返回内网 IP（TTL 0 交替应
    答）。任一解析结果落禁用段、或解析失败时抛 ValueError（调用
    方按拒绝处理，不发请求）。
    """
    if not host or not isinstance(host, str):
        raise ValueError("主机为空")
    host = host.strip()
    if not host:
        raise ValueError("主机为空")
    if _ip_is_blocked(host, allow_loopback):
        raise ValueError(f"主机 {host} 属于内网段，禁止访问")
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError) as exc:
        raise ValueError(
            f"域名 {host} 解析失败，无法确认目标不是内网地址") from exc
    ips = []
    for info in infos:
        ip = info[4][0]
        if _ip_is_blocked(ip, allow_loopback):
            raise ValueError(f"主机 {host} 解析到内网地址 {ip}，禁止访问")
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise ValueError(f"域名 {host} 未解析到任何地址")
    return ips


# ---------------- 对外错误脱敏 ----------------

_OCID_RE = re.compile(r"ocid1\.[a-z0-9_]+\.oc1\.[a-z0-9.\-_]+")
_ABS_PATH_RE = re.compile(r"(?<![\w.])/(?:[\w.\-]+/)+[\w.\-]*")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w\-]+(?:\.[\w\-]+)+")


def sanitize_error_text(text):
    """把异常文本里敏感信息遮掉再对外返回：OCID、绝对路径、邮箱。

    只做字符串替换，不改错误分类；完整原文调用方应记进服务端日志。
    """
    if not text:
        return ""
    out = str(text)
    out = _OCID_RE.sub("[OCID]", out)
    out = _ABS_PATH_RE.sub("[路径]", out)
    out = _EMAIL_RE.sub("[邮箱]", out)
    return out


# ---------------- 客户端 IP（XFF 只信可信反代） ----------------

def get_client_ip(request, trusted_proxies=None):
    """取客户端真实 IP。

    只有直连 IP 在可信反代列表里时才信 X-Forwarded-For，否则一律
    用 request.client.host（默认只信本机反代 127.0.0.1/::1，见
    web/config.py TRUSTED_PROXIES）。取 XFF 的最后一条，而不是首条：
    首条是客户端自己填的，任意客户端都能伪造；最后一条是由最近的
    可信反代追加的、即它看到的上一跳地址，伪造的首条目不再被采信
    （C-13）。nginx 层已把 XFF 改写为仅 $remote_addr（见 install.sh
    的 real_ip 配置），正常情况下 XFF 只有一条，本处是纵深防御。
    """
    if trusted_proxies is None:
        try:
            from web import config as _config

            trusted_proxies = _config.TRUSTED_PROXIES
        except Exception:  # noqa: BLE001 - 配置读不到时只信回环
            trusted_proxies = ("127.0.0.1", "::1")
    direct = ""
    if request is not None and getattr(request, "client", None):
        direct = request.client.host or ""
    if direct and direct in set(trusted_proxies):
        forwarded = ""
        if request is not None:
            forwarded = (request.headers.get("x-forwarded-for") or "")
        parts = [part.strip() for part in forwarded.split(",")]
        parts = [part for part in parts if part]
        if parts:
            return parts[-1]
    return direct


# ---------------- CSRF token（与会话绑定） ----------------

def csrf_token_for_session(session_token, secret=None):
    """按会话 token 生成 CSRF token（HMAC-SHA256，服务端不存）。

    token = HMAC(SESSION_SECRET, "csrf:" + session_token)。
    会话吊销/改密失效后，旧 CSRF token 随之失效。
    """
    if secret is None:
        from web import config as _config

        secret = _config.SESSION_SECRET
    if not session_token:
        return ""
    return hmac.new(
        str(secret).encode("utf-8"),
        ("csrf:" + session_token).encode("utf-8"),
        hashlib.sha256).hexdigest()


def verify_csrf_token(session_token, token):
    """校验 CSRF token（恒定时间比较）。"""
    if not session_token or not token:
        return False
    expected = csrf_token_for_session(session_token)
    return hmac.compare_digest(expected, str(token))


# ---------------- RFC5987 Content-Disposition ----------------

def content_disposition(filename):
    """下载响应头：ASCII 文件名 + RFC5987 filename*=UTF-8'' 编码。

    中文/空格文件名只用 filename="..." 会被浏览器截断或乱码；
    filename* 按 UTF-8 百分号编码，现代浏览器都认。
    """
    name = filename or "download"
    ascii_name = "".join(
        ch if 0x20 <= ord(ch) < 0x7F and ch not in '"\\' else "_"
        for ch in name) or "download"
    quoted = urllib.parse.quote(name, safe="")
    return (f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quoted}")


# ---------------- 操作审计日志 ----------------

def audit_log(action, username=None, detail=""):
    """记一条操作审计日志（INFO 级）。

    只记动作、操作者与非敏感标识；调用方绝不能把密码、密钥、
    token 或完整命令参数以外的敏感值传进来。
    """
    logger.info("AUDIT user=%s action=%s %s",
                username or "-", action, detail or "")
