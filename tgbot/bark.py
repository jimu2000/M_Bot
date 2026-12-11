"""Bark 加密推送（AES-256-CBC）与配置存取。

与 send_bark.py 同规格：payload 是 JSON
{"title", "body", "level": "active", "group"}，AES-256-CBC 加密
（key 是 32 字节原文，IV 每次随机 16 位 ASCII 字符），
POST ciphertext（base64）+ iv（原文）到 Bark 推送地址。
payload 可选带 "url" 字段（点通知直接打开该链接），可选带
"copy" 字段（长按通知复制该内容，如验证码）。
加密只用 cryptography 库；未安装时直接报错提示安装，绝不把
Key 传给 openssl 命令行（argv 会进进程表，可被同机其他用户看到）。

凭据单一真实来源：tgbot/data/bark.json（0600）是 Bark 地址与
加密 Key 的唯一真实来源；M_bot_config.conf 里的 bark 节只是
旧部署的迁移来源（bootstrap 时搬过来，之后不再以它为准），
环境变量 MBOT_BARK_URL / MBOT_BARK_KEY 只作文件缺失时的兜底
默认值。轮换步骤：1）新 Key 写进 bark.json（面板/机器人设置里
换，或直接改文件后 chmod 0600）；2）M_bot_config.conf 里的
bark 节如还在用，同步改掉，免得下次 bootstrap 用旧值覆盖；
3）发一条测试推送验证（send_bark_test），通了才算轮完；
4）旧 Key 作废，不要再发到任何聊天里。
"""

import base64
import http.client
import ipaddress
import json
import os
import secrets
import socket
import ssl
import string
import urllib.error
import urllib.parse
import urllib.request

from . import config as bot_config
from ._secure_io import atomic_write_json, ensure_dir_mode

BARK_CONFIG_FILE = os.path.join(bot_config.DATA_DIR, "bark.json")
BARK_GROUP = "m-bot"
_IV_ALPHABET = string.ascii_letters + string.digits


def generate_bark_key():
    """生成一个 32 位随机加密 Key（16 字节随机数 hex 编码）。

    AES-256 需要 32 字节 Key；16 字节随机数 hex 编码后正好是
    32 位可打印字符，等价于 openssl rand -hex 16。注意 openssl
    rand -hex 32 会得到 64 位，太长了不能直接当 Key 用。
    """
    return secrets.token_hex(16)


def make_key_qr_png(key):
    """把 Bark 加密 Key 编成二维码 PNG（bytes），供 Bark App 扫码添加。

    用 segno 纯 Python 生成（自带 PNG 编码，不依赖 Pillow）。
    segno 未安装时返回 None，调用方退回只显示文字 Key。
    二维码内容就是 Key 原文。
    """
    try:
        import segno
    except ImportError:
        return None
    import io
    buf = io.BytesIO()
    segno.make(key, error="m").save(buf, kind="png", scale=6, border=2)
    return buf.getvalue()


def _encrypt_cryptography(payload_bytes, key_bytes, iv_bytes):
    """用 cryptography 库做 AES-256-CBC + PKCS7 加密。"""
    from cryptography.hazmat.primitives import padding as sym_padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    padder = sym_padding.PKCS7(128).padder()
    padded = padder.update(payload_bytes) + padder.finalize()
    cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes))
    encryptor = cipher.encryptor()
    return encryptor.update(padded) + encryptor.finalize()


def encrypt_payload(payload_bytes, key, iv=None):
    """加密一条 Bark payload，返回 (ciphertext_base64, iv_str)。

    key：32 字节原文（str 或 bytes）；iv 不传时随机生成 16 位 ASCII。
    只用 cryptography 库；未安装时抛 RuntimeError 提示安装，
    绝不走 openssl 命令行（Key 进 argv 会被同机进程表看到）。
    """
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    if len(key_bytes) != 32:
        raise ValueError("Bark 加密 Key 必须是 32 位")
    if iv is None:
        iv = "".join(secrets.choice(_IV_ALPHABET) for _ in range(16))
    iv_bytes = iv.encode("utf-8") if isinstance(iv, str) else iv
    if len(iv_bytes) != 16:
        raise ValueError("IV 必须是 16 位")
    try:
        ciphertext = _encrypt_cryptography(payload_bytes, key_bytes, iv_bytes)
    except ImportError as exc:
        raise RuntimeError(
            "Bark 加密需要 cryptography 库（未安装）：请在机器人 "
            "venv 里执行 pip install cryptography 后重试；"
            "绝不走 openssl 命令行传 Key") from exc
    return base64.b64encode(ciphertext).decode("ascii"), iv


def load_bark_config(path=None):
    """读 Bark 配置。文件缺失/损坏时返回默认值（url/key 取环境变量）。

    返回 {"url": str, "key": str, "enabled": bool}。
    """
    cfg = {
        "url": os.environ.get("MBOT_BARK_URL", ""),
        "key": os.environ.get("MBOT_BARK_KEY", ""),
        "enabled": False,
        "chat_id": None,
    }
    path = path or BARK_CONFIG_FILE
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return cfg
    if isinstance(data, dict):
        if data.get("url"):
            cfg["url"] = data["url"]
        if data.get("key"):
            cfg["key"] = data["key"]
        cfg["enabled"] = bool(data.get("enabled"))
        if data.get("chat_id") is not None:
            cfg["chat_id"] = data["chat_id"]
    return cfg


def _validate_bark_url(url):
    """保存前校验 Bark 地址（第 5 批审计 P2：校验下沉到保存层）。

    空地址不校验（未配置）；非空地址必须 http(s) 开头且不在内网段，
    域名解析失败即拒绝（fail_closed，与 Web 配置路由同款规则）。
    校验失败抛 ValueError，调用方按 400 / 用户提示处理。
    这样 Web 的只提交 Key / toggle / generate-key、Bot 的提交 Key /
    toggle / 生成 Key / 提交地址，全部共用同一道校验——以前只有
    Web 新 URL 路由校验，Bot 提交地址时只查了协议头。
    """
    url = (url or "").strip()
    if not url:
        return
    if not (url.startswith("http://") or url.startswith("https://")):
        raise ValueError("地址格式不正确：请以 http:// 或 https:// 开头。")
    try:
        from web.security import is_blocked_private_url

        blocked, reason = is_blocked_private_url(url, fail_closed=True)
    except Exception:  # noqa: BLE001 - web 包不可用时用内联校验兜底
        blocked, reason = _check_bark_url(url, fail_closed=True)
    if blocked:
        raise ValueError(f"Bark 地址被拒绝：{reason}")


def save_bark_config(cfg, path=None):
    """写 Bark 配置（0600 权限，只存 url/key/enabled/chat_id 四个字段）。

    原子写盘（mkstemp + os.replace）；chmod 失败抛错，不静默吞。
    保存前校验最终 URL（见 _validate_bark_url）：地址非法时抛
    ValueError，拒绝落盘——所有保存入口（Web 三路 + Bot 四路）
    共用这一道校验，不再只靠新 URL 路由那一处。
    """
    path = path or BARK_CONFIG_FILE
    parent = os.path.dirname(path)
    if parent:
        ensure_dir_mode(parent)
    data = {
        "url": (cfg or {}).get("url", ""),
        "key": (cfg or {}).get("key", ""),
        "enabled": bool((cfg or {}).get("enabled")),
        "chat_id": (cfg or {}).get("chat_id"),
    }
    _validate_bark_url(data["url"])
    atomic_write_json(path, data, mode=0o600)
    return data


def bark_configured(cfg=None):
    """Bark 是否配齐（地址 + 32 位 Key）。"""
    cfg = cfg if cfg is not None else load_bark_config()
    return bool(cfg.get("url")) and len(cfg.get("key") or "") == 32


def mask_bark_url(url):
    """脱敏显示 Bark 地址：只留域名 + 路径末 4 位。"""
    if not url:
        return "未设置"
    try:
        parsed = urllib.parse.urlparse(url)
        host = parsed.netloc or parsed.path.split("/")[0]
        tail = parsed.path.rstrip("/").split("/")[-1][-4:]
        return f"{parsed.scheme}://{host}/…{tail}" if tail else (
            f"{parsed.scheme}://{host}/…")
    except Exception:  # noqa: BLE001
        return "…"


def _check_bark_url(url, fail_closed=False):
    """发送前复核 Bark 地址（M13，2026-11-30 第五份审计）。

    配置时只校验一次不够：DNS 可能之后解析到内网（重绑定），
    配置文件也可能被手动改成内网地址。发送前重新解析并校验，
    指向内网段直接拒绝发送。DNS 解析失败时不拦（本次发送本就
    会因解析失败而失败，不产生请求；配置时的 fail-closed 已在
    web/routes/bark.py 把解析失败的域名挡在保存之外）。
    fail_closed=True 时 DNS 解析失败也拒绝：供保存层（_validate_bark_url）
    的内联兜底用，与 web.security 的 fail_closed 同款。
    返回 (blocked, reason)，与 web.security.is_blocked_private_url
    同款。web.security 只在需要时才惰性 import（tgbot 侧独立跑
    时 web 包不一定可用，import 失败则退回本模块的内联校验）。
    """
    try:
        from web.security import is_blocked_private_url

        return is_blocked_private_url(url)
    except Exception:  # noqa: BLE001 - web 包不可用时用内联校验兜底
        pass
    import ipaddress

    try:
        host = urllib.parse.urlparse(url).hostname or ""
    except ValueError:
        return True, "地址无法解析"
    blocked_nets = (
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
    try:
        addr = ipaddress.ip_address(host)
        # IPv4-mapped IPv6 解回 IPv4 再判（与 web.security._ip_is_blocked
        # 同款：第 5 批审计 P2，[::ffff:127.0.0.1] 之类不能放行）。
        if addr.version == 6 and addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        if any(addr in net for net in blocked_nets):
            return True, f"主机 {host} 属于内网段，禁止访问"
        return False, ""
    except ValueError:
        pass
    import socket

    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        if fail_closed:
            return True, f"域名 {host} 解析失败，无法确认目标不是内网地址"
        return False, ""
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        # IPv4-mapped IPv6 解回 IPv4 再判（第 5 批审计 P2）。
        if addr.version == 6 and addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        if any(addr in net for net in blocked_nets):
            return True, f"主机 {host} 解析到内网地址 {info[4][0]}，禁止访问"
    return False, ""


class _PinnedResponse:
    """钉死连接的响应包装：read() + 上下文管理器（与 urllib 响应
    同款用法），关闭时同时关底层连接。"""

    def __init__(self, resp, conn):
        self._resp = resp
        self._conn = conn

    def read(self, *args, **kwargs):
        return self._resp.read(*args, **kwargs)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        try:
            self._resp.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001
            pass


def _resolve_validated_ips_fallback(host):
    """web.security 不可用时的内联解析兜底（与 _check_bark_url 的
    内联校验同款网段表）：解析一次，任一结果落内网段或解析失败时
    抛 ValueError。"""
    blocked_nets = (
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
    try:
        addr = ipaddress.ip_address(host)
        # IPv4-mapped IPv6 解回 IPv4 再判（第 5 批审计 P2）。
        if addr.version == 6 and addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        if any(addr in net for net in blocked_nets):
            raise ValueError(f"主机 {host} 属于内网段，禁止访问")
        return [host]
    except ValueError as exc:
        # ip_address 抛 ValueError 既可能是“不是 IP 字面量”，也
        # 可能是上面主动抛的内网拒绝：内网拒绝原样抛出，其余继续走 DNS。
        if "属于内网段" in str(exc):
            raise
    try:
        infos = socket.getaddrinfo(host, None)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"域名 {host} 解析失败，无法确认目标不是内网地址") from exc
    ips = []
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        # IPv4-mapped IPv6 解回 IPv4 再判（第 5 批审计 P2）。
        if addr.version == 6 and addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        if any(addr in net for net in blocked_nets):
            raise ValueError(
                f"主机 {host} 解析到内网地址 {info[4][0]}，禁止访问")
        if info[4][0] not in ips:
            ips.append(info[4][0])
    if not ips:
        raise ValueError(f"域名 {host} 未解析到任何地址")
    return ips


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS 连接：TCP 打到钉死的 IP，TLS SNI/证书校验用原域名。

    http.client.HTTPSConnection 的构造器不接受 server_hostname
    （v2.29.2 误传导致每次 Bark 发送都抛 TypeError，v2.32.4 修复）；
    正确做法是构造时只传 IP，重写 connect()：先按基类方式打到
    钉死的 IP，再用 context.wrap_socket(sock, server_hostname=原域名)
    做 TLS（SNI 与证书校验仍用原域名，与 clouds/cloudflare 的
    check_ssl_expiry 同款做法）。
    """

    def __init__(self, host, port=None, timeout=socket._GLOBAL_DEFAULT_TIMEOUT,
                 source_address=None, *, context=None, server_hostname=None,
                 **kwargs):
        super().__init__(host, port, timeout=timeout,
                         source_address=source_address, context=context,
                         **kwargs)
        self._pinned_server_hostname = server_hostname or host

    def connect(self):
        http.client.HTTPConnection.connect(self)
        if self._context:
            self.sock = self._context.wrap_socket(
                self.sock, server_hostname=self._pinned_server_hostname)


def _open_no_redirect(req, timeout=15):
    """用钉死 IP 的连接发一次请求（M-5，v2.29.2），不跟随重定向。

    域名只解析一次（web.security.resolve_validated_ips：全部结果
    都须通过内网校验），连接直接打到解析出的第一个 IP；HTTPS 时
    SNI 与证书校验仍用原域名（server_hostname），Host 头也保留原
    域名。重定向（3xx）一律当错误拒绝，不再请求重定向目标。
    发送前的 _check_bark_url 仍保留（早期拒绝字面量内网地址）；
    真正的安全边界是这里的一次解析 + 钉死建连：复核与取数之间再
    无第二次解析，DNS 重绑定翻转不到连接目标。
    v2.32.4：server_hostname 不再传给 HTTPSConnection 构造器
    （构造器不接受该参数，v2.29.2 起每次发送都 TypeError），改由
    _PinnedHTTPSConnection.connect() 传给 wrap_socket。
    供测试 patch 的落点：send_bark 的 HTTP 层经此函数发出。
    """
    url = req.full_url
    parsed = urllib.parse.urlparse(url)
    scheme = (parsed.scheme or "").lower()
    host = parsed.hostname or ""
    if scheme not in ("http", "https") or not host:
        raise urllib.error.URLError("Bark 地址协议或主机非法")
    try:
        from web.security import resolve_validated_ips

        ips = resolve_validated_ips(host)
    except ImportError:
        ips = _resolve_validated_ips_fallback(host)
    except ValueError as exc:
        raise urllib.error.URLError(str(exc)) from exc
    ip = ips[0]
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    host_header = host if port in (80, 443) else f"{host}:{port}"
    headers = {"Host": host_header,
               "Content-Type": "application/x-www-form-urlencoded"}
    if scheme == "https":
        context = ssl.create_default_context()
        conn = _PinnedHTTPSConnection(
            ip, port, timeout=timeout, context=context,
            server_hostname=host)
    else:
        conn = http.client.HTTPConnection(ip, port, timeout=timeout)
    try:
        conn.request(req.get_method(), path, body=req.data,
                     headers=headers)
        resp = conn.getresponse()
        if resp.status in (301, 302, 303, 307, 308):
            resp.read()
            conn.close()
            raise urllib.error.HTTPError(
                url, resp.status, "Bark 推送不跟随重定向", resp.msg, None)
        return _PinnedResponse(resp, conn)
    except urllib.error.HTTPError:
        raise
    except Exception:
        conn.close()
        raise


def _strip_duplicate_title(title, body):
    """Bark 的 title 与 body 是分开的两个字段：body 首行恰等于 title
    时，Bark 历史会把标题显示两次（2026-12-08 用户在 Bark 历史里
    看到开机成功、DD 完成两条都重复：notify_boot_success /
    notify_dd_done 传给 Bark 的正文首行就是同一个标题）。去掉 body
    首行那个标题，只留 title 字段里的一次；Telegram 不走这里，
    正文全文不受影响。
    只去掉“首行恰等于 title 且后面还有内容”的情况：body 与 title
    完全相等时不动（不留空正文）；首行不是 title 时原样不动
    （登录码、测试推送、notify_dual 各调用处的 body 都不受影响）。"""
    if not title or not isinstance(body, str):
        return body
    prefix = title + "\n"
    if body.startswith(prefix):
        return body[len(prefix):]
    return body


def send_bark(title, body, group=BARK_GROUP, url=None, config=None,
              copy=None):
    """发一条加密 Bark 推送，返回 (ok, error)。

    config 不传时读存储的配置；未配置或开关关闭时直接返回失败，
    不发请求（调用方决定是否静默）。Key/URL 绝不出现在返回值里。
    url 传入时放进加密前的 payload（Bark 的 url 字段，点通知
    直接打开该链接）；不传时 payload 里不含 url 键。
    copy 传入时同样放进 payload（Bark 的 copy 字段，长按通知
    复制该内容，如收信邮箱验证码）；不传时不含 copy 键。
    M13（2026-11-30 第五份审计）：发送前复核目标地址（防 DNS
    重绑定与配置文件被改），且不跟随重定向到内网。
    M-5（v2.29.2）：取数连接用 _open_no_redirect 的钉死 IP 建连
    （一次解析 + 字面量 IP + 原域名 SNI/Host），复核与取数之间不
    再有第二次解析可供重绑定翻转。
    """
    cfg = config if config is not None else load_bark_config()
    if not cfg.get("enabled"):
        return False, "Bark 推送未开启"
    if not bark_configured(cfg):
        return False, "Bark 地址或加密 Key 未配置"
    blocked, reason = _check_bark_url(cfg["url"])
    if blocked:
        return False, f"Bark 地址被拒绝：{reason}"
    body = _strip_duplicate_title(title, body)
    data = {"title": title, "body": body, "level": "active", "group": group}
    if url:
        data["url"] = url
    if copy:
        data["copy"] = copy
    payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
    try:
        ciphertext, iv = encrypt_payload(payload, cfg["key"])
        data = urllib.parse.urlencode(
            {"ciphertext": ciphertext, "iv": iv}).encode("ascii")
        req = urllib.request.Request(cfg["url"], data=data, method="POST")
        with _open_no_redirect(req, timeout=15) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    if result.get("code") == 200:
        return True, ""
    return False, f"bark code={result.get('code')} message={result.get('message')}"


def send_bark_test(config=None):
    """测试推送（忽略开关，但要求地址 + Key 配齐）。"""
    cfg = config if config is not None else load_bark_config()
    if not bark_configured(cfg):
        return False, "Bark 地址或加密 Key 未配置"
    cfg = dict(cfg)
    cfg["enabled"] = True
    return send_bark("M-探长测试", "Bark 推送测试成功", config=cfg)
