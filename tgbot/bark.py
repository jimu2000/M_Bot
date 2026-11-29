"""Bark 加密推送（AES-256-CBC）与配置存取。

与 send_bark.py 同规格：payload 是 JSON
{"title", "body", "level": "active", "group"}，AES-256-CBC 加密
（key 是 32 字节原文，IV 每次随机 16 位 ASCII 字符），
POST ciphertext（base64）+ iv（原文）到 Bark 推送地址。
payload 可选带 "url" 字段（点通知直接打开该链接）。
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
import json
import os
import secrets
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


def save_bark_config(cfg, path=None):
    """写 Bark 配置（0600 权限，只存 url/key/enabled/chat_id 四个字段）。

    原子写盘（mkstemp + os.replace）；chmod 失败抛错，不静默吞。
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


def _check_bark_url(url):
    """发送前复核 Bark 地址（M13，2026-11-30 第五份审计）。

    配置时只校验一次不够：DNS 可能之后解析到内网（重绑定），
    配置文件也可能被手动改成内网地址。发送前重新解析并校验，
    指向内网段直接拒绝发送。DNS 解析失败时不拦（本次发送本就
    会因解析失败而失败，不产生请求；配置时的 fail-closed 已在
    web/routes/bark.py 把解析失败的域名挡在保存之外）。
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
        if any(addr in net for net in blocked_nets):
            return True, f"主机 {host} 属于内网段，禁止访问"
        return False, ""
    except ValueError:
        pass
    import socket

    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False, ""
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if any(addr in net for net in blocked_nets):
            return True, f"主机 {host} 解析到内网地址 {info[4][0]}，禁止访问"
    return False, ""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """禁跟随重定向的处理器（M13）：Bark 服务端正常不重定向，
    公网 URL 302 到 169.254.169.254（OCI 元数据）是典型 SSRF
    利用，重定向一律当错误拒绝，不再请求重定向目标。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            newurl, code, "Bark 推送不跟随重定向", headers, fp)


def _open_no_redirect(req, timeout=15):
    """用禁重定向 opener 发一次请求（供测试 patch 的落点）。"""
    opener = urllib.request.build_opener(_NoRedirectHandler())
    return opener.open(req, timeout=timeout)


def send_bark(title, body, group=BARK_GROUP, url=None, config=None):
    """发一条加密 Bark 推送，返回 (ok, error)。

    config 不传时读存储的配置；未配置或开关关闭时直接返回失败，
    不发请求（调用方决定是否静默）。Key/URL 绝不出现在返回值里。
    url 传入时放进加密前的 payload（Bark 的 url 字段，点通知
    直接打开该链接）；不传时 payload 里不含 url 键。
    M13（2026-11-30 第五份审计）：发送前复核目标地址（防 DNS
    重绑定与配置文件被改），且不跟随重定向到内网。
    """
    cfg = config if config is not None else load_bark_config()
    if not cfg.get("enabled"):
        return False, "Bark 推送未开启"
    if not bark_configured(cfg):
        return False, "Bark 地址或加密 Key 未配置"
    blocked, reason = _check_bark_url(cfg["url"])
    if blocked:
        return False, f"Bark 地址被拒绝：{reason}"
    data = {"title": title, "body": body, "level": "active", "group": group}
    if url:
        data["url"] = url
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
