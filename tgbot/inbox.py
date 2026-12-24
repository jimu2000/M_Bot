#!/usr/bin/env python3
"""收信邮箱（Cloudflare 临时邮箱 Worker 管理员 API 客户端）。

对接 dreamhunter2333/cloudflare_temp_email 部署的 Worker，
用管理员密码走管理员端点建地址、收信、删信，供 Web 面板与
Telegram 机器人两端共用（本模块只做同步逻辑，不碰 UI）。

鉴权：每个请求同时带 x-custom-auth 与 x-admin-auth 两个头，
值都是同一个管理员密码；还必须带浏览器 User-Agent，否则
Worker 前面的防护会把裸 urllib 请求拦掉。

端点（错误体多为纯文本，不是 JSON）：
  POST   /admin/new_address          {name, domain?}
                                     -> {jwt, address, password,
                                         address_id}
  GET    /admin/address?limit&offset -> {results, count}
  DELETE /admin/delete_address/:id
  GET    /admin/mails?limit&offset&address&pagination=simple
                                     -> {results: [{id, source,
                                         address, raw, metadata,
                                         created_at}]}
  DELETE /admin/mails/:id
  GET    /open_api/settings          -> {domains: [...]}

邮件行没有 subject 字段，主题与正文都从 raw（RFC 822 原文）
里用标准库 email 解析；created_at 是 UTC 且无时区标记，原样
透传给调用方显示，不在这里做时区换算。metadata 是 JSON
字符串或 null，里面可能有 ai_extract 提取结果（验证码优先
取它，正则只作兜底）。

配置存在 DATA_DIR/inbox.json（0600，原子写，含管理员密码，
绝不回显给前端：对外只给 public_config 的脱敏视图）。
"""

import email
import email.header
import email.policy
import html
import html.parser
import io
import json
import logging
import os
import re
import secrets
import string
import threading
import urllib.error
import urllib.parse
import urllib.request

from tgbot import config as bot_config
from tgbot._secure_io import atomic_write_json, ensure_dir_mode

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# Inbox config file (under DATA_DIR, 0600: holds the Worker admin
# password). 收信邮箱配置文件（DATA_DIR 下，0600：含 Worker
# 管理员密码）。
INBOX_FILE = "inbox.json"
# Default Worker URL: empty = unconfigured. Fill the real address
# in the panel / bot settings, never hardcode it (or the admin
# password, or real domains) in code. Worker 地址默认值：空 =
# 未配置。真实地址在面板 / 机器人设置里填，绝不把真实地址、
# 管理员密码、真实域名写进代码。
DEFAULT_WORKER_URL = ""
DEFAULT_DOMAINS = []
# Browser-like User-Agent: the Worker front door rejects bare
# urllib requests, so every call carries this. 浏览器形态的
# User-Agent：Worker 前置防护会拦裸 urllib 请求，每个请求
# 都带它。
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36")
# HTTP timeout (seconds) for every Worker call. 每次调 Worker
# 的 HTTP 超时（秒）。
HTTP_TIMEOUT = 15
# How many recent mails poll_new_mails looks at per round.
# poll_new_mails 每轮回看的最近邮件封数。
POLL_LIMIT = 20
# Burst catch-up: when a full page is all newer than the watermark,
# keep paging (offset += POLL_LIMIT) up to this many pages so a
# burst of >POLL_LIMIT mails in one interval is not skipped when
# the watermark advances. 突发补拉：整页都比水位新时继续翻页
# （offset += POLL_LIMIT），最多翻这么多页，避免一轮内涌入
# 超过 POLL_LIMIT 封时旧的那部分被水位跳过永久漏推。
POLL_MAX_PAGES = 50
# Max mails returned (and pushed) per poll round: the oldest ones
# first; the rest stay above the watermark for the next round.
# 每轮最多返回（推送）的邮件数：先推最旧的，其余留在水位之上
# 下一轮再推，避免突发时一次刷屏上百条。
POLL_MAX_RETURN = 50
# Worker response size cap (bytes): a hostile / broken Worker must
# not OOM the bot with an unbounded body. 10 MiB is far above a
# 20-mail page of raw messages. Worker 响应大小上限（字节）：
# 恶意/故障 Worker 不能用无界响应体把机器人内存撑爆；10 MiB
# 远高于 20 封邮件原文一页的正常大小。
MAX_RESPONSE_BYTES = 10 * 1024 * 1024
# Error-body read cap (bytes): only a snippet is ever shown.
# 错误体读取上限（字节）：对外只展示一小段，没必要全读。
MAX_ERROR_BYTES = 64 * 1024
# Body preview truncation length (characters). 正文预览截断
# 长度（字符数）。
BODY_PREVIEW_LEN = 500
# History scan cap (rows): domain-filtered address/mail pages and
# single-mail detail scan Worker pages locally (the Worker has no
# exact-domain filter / detail endpoint on every deployment), so
# the scan is bounded. 历史扫描上限（行）：域名过滤与单封详情
# 在服务端本地扫描 Worker 分页（各部署未必有精确域名过滤/
# 详情端点），扫描必须有界，防无界请求。
HISTORY_SCAN_MAX = 2000
HISTORY_SCAN_PAGE = 200
# Full-body cap for mail detail (characters). 邮件详情全文上限。
BODY_MAX_LEN = 200000
# Max text length (characters) encoded into a QR code: addresses
# and verification codes are far shorter; anything longer is
# rejected instead of producing an unscannable dense code.
# 二维码内容长度上限（字符）：地址与验证码远短于此，更长的内容
# 直接拒绝，不生成扫不出的过密二维码。
QR_MAX_LEN = 512
# QR PNG scale (pixels per module) and quiet-zone border
# (modules). 二维码 PNG 缩放（每模块像素）与静区边框（模块数）。
QR_SCALE = 8
QR_BORDER = 2
# =====================================================

# Serializes config read-modify-write and poll rounds inside this
# process (web and bot are separate processes; atomic writes keep
# the file itself from corrupting across processes). 串行化本
# 进程内的配置读-改-写与轮询轮次（Web 与机器人是两个进程，
# 跨进程靠原子写保证文件不损坏）。
_CONFIG_LOCK = threading.Lock()
_POLL_LOCK = threading.Lock()

_FIELDS = ("worker_url", "admin_password", "domains",
           "notify_enabled", "chat_id", "last_mail_id")


class InboxError(Exception):
    """收信邮箱调用失败（未配置 / 地址非法 / Worker 报错）。

    消息是给用户看的中文提示，绝不包含管理员密码原文。
    """


class MailNotFoundError(InboxError):
    """邮件不存在（或已超出历史扫描范围），路由层映射 404。"""


# ---------------- 配置存取 ----------------

def _config_path(path=None):
    return path or os.path.join(bot_config.DATA_DIR, INBOX_FILE)


def _clean_domains(value):
    """domains 归一化：list 或逗号/空白分隔字符串 -> 去重小写列表。"""
    if isinstance(value, str):
        items = re.split(r"[,\s]+", value)
    elif isinstance(value, (list, tuple)):
        items = value
    else:
        return []
    out = []
    for item in items:
        if isinstance(item, dict):
            item = item.get("domain") or item.get("name") or ""
        text = str(item or "").strip().lower().strip(".")
        if text and text not in out:
            out.append(text)
    return out


def _clean_chat_id(value):
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _clean_last_mail_id(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _normalize_config(raw):
    """把任意原始配置归一化为完整配置（缺失/非法字段回退默认）。"""
    cfg = {
        "worker_url": DEFAULT_WORKER_URL,
        "admin_password": "",
        "domains": list(DEFAULT_DOMAINS),
        "notify_enabled": False,
        "chat_id": None,
        "last_mail_id": 0,
    }
    if not isinstance(raw, dict):
        return cfg
    cfg["worker_url"] = str(raw.get("worker_url") or "").strip().rstrip("/")
    cfg["admin_password"] = str(raw.get("admin_password") or "").strip()
    cfg["domains"] = _clean_domains(raw.get("domains"))
    cfg["notify_enabled"] = bool(raw.get("notify_enabled"))
    cfg["chat_id"] = _clean_chat_id(raw.get("chat_id"))
    cfg["last_mail_id"] = _clean_last_mail_id(raw.get("last_mail_id"))
    return cfg


# Plain-http Worker hosts already warned about (once per host, so
# the 60s poll does not spam the log). 已警告过的 http Worker
# 主机（每主机只警告一次，避免 60 秒轮询刷日志）。
_PLAIN_HTTP_WARNED = set()
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _validate_worker_url(url):
    """worker_url 非空时必须是 http/https 且带主机名，否则抛错。

    非本机 http 仍允许（兼容存量自建部署），但管理员密码与
    邮件内容会明文过网：每主机警告一次日志，提示改 https。
    """
    if not url:
        return
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise InboxError(
            "Worker 地址格式不正确：请以 http:// 或 https:// 开头，"
            "例如 https://mail.example.com")
    if parsed.username or parsed.password or parsed.query \
            or parsed.fragment:
        # URL 里嵌凭据会进日志/配置回显；query/fragment 会拼坏
        # 后面的 API 路径。一律拒绝，只接受 scheme://host[/path]。
        raise InboxError(
            "Worker 地址格式不正确：不要在地址里带账号密码、"
            "?参数或 #片段，例如 https://mail.example.com")
    if parsed.scheme == "http" \
            and (parsed.hostname or "").lower() not in _LOCAL_HOSTS \
            and parsed.netloc not in _PLAIN_HTTP_WARNED:
        _PLAIN_HTTP_WARNED.add(parsed.netloc)
        logger.warning(
            "收信邮箱 Worker 地址是明文 http（%s）：管理员密码与"
            "邮件内容将明文传输，建议改用 https", parsed.netloc)


def load_inbox_config(path=None):
    """读收信邮箱配置（文件缺失/损坏时返回默认值合并结果）。"""
    try:
        with open(_config_path(path), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    return _normalize_config(raw)


def save_inbox_config(cfg, path=None):
    """保存收信邮箱配置（归一化后原子写盘，0600），返回写盘字典。

    worker_url 非空但格式非法时抛 InboxError，拒绝落盘。
    """
    data = _normalize_config(cfg)
    _validate_worker_url(data["worker_url"])
    target = _config_path(path)
    parent = os.path.dirname(target)
    if parent:
        ensure_dir_mode(parent)
    atomic_write_json(target, data, mode=0o600)
    return data


def update_inbox_config(_fields=None, path=None, **kw):
    """按字段更新配置并保存，返回更新后的完整配置。

    只认 worker_url / admin_password / domains / notify_enabled /
    chat_id / last_mail_id 六个字段，未知字段忽略。worker_url
    变更（且未同时显式给 last_mail_id）时水位自动重置为 0。
    显式传空
    字符串即清空该字段——Web 层「密码留空表示不改」须自行
    不传 admin_password，不要传空串。
    """
    fields = {}
    if isinstance(_fields, dict):
        fields.update(_fields)
    fields.update(kw)
    with _CONFIG_LOCK:
        merged = load_inbox_config(path)
        old_url = merged["worker_url"]
        for key in _FIELDS:
            if key in fields:
                merged[key] = fields[key]
        merged = _normalize_config(merged)
        if "worker_url" in fields \
                and merged["worker_url"] != old_url \
                and "last_mail_id" not in fields:
            # 换了 Worker = 换了一套邮件 id 空间：旧水位带过去
            # 要么把新 Worker 的新邮件全判成已推（漏推），要么
            # 反之刷屏。重置为 0，下一轮轮询只建基线不推送。
            merged["last_mail_id"] = 0
        return save_inbox_config(merged, path)


def inbox_configured(cfg=None):
    """收信邮箱是否配齐（worker_url 与管理员密码都有）。"""
    cfg = _normalize_config(cfg) if cfg is not None \
        else load_inbox_config()
    return bool(cfg["worker_url"]) and bool(cfg["admin_password"])


def public_config(cfg=None):
    """脱敏配置视图（给 Web/TG 显示）：绝不含管理员密码原文。"""
    cfg = _normalize_config(cfg) if cfg is not None \
        else load_inbox_config()
    return {
        "worker_url": cfg["worker_url"],
        "domains": list(cfg["domains"]),
        "notify_enabled": cfg["notify_enabled"],
        "password_set": bool(cfg["admin_password"]),
        "configured": inbox_configured(cfg),
    }


def _require_config(cfg=None):
    """取可用配置：未配置 / 地址非法时抛中文 InboxError。"""
    cfg = _normalize_config(cfg) if cfg is not None \
        else load_inbox_config()
    if not cfg["worker_url"] or not cfg["admin_password"]:
        raise InboxError(
            "收信邮箱未配置：请先填写 Worker 地址与管理员密码")
    _validate_worker_url(cfg["worker_url"])
    return cfg


# ---------------- 验证码提取 ----------------

# Code keywords: Chinese terms plus English phrases. 验证码
# 关键词：中文词 + 英文短语（长词在前，避免 verification code
# 被 code 先截走）。
_KEYWORD_RE = re.compile(
    r"验证码|校验码|验证代码|动态码|一次性密码|一次性代码|"
    r"安全码|认证码|授权码|"
    r"\b(?:verification\s+code|verify\s+code|security\s+code|"
    r"authentication\s+code|auth\s+code|one[-\s]time\s+code|"
    r"passcode|pin\s+code|otp|code)\b",
    re.IGNORECASE)
# Candidate token: 4-8 alphanumerics, or digits split 3-3 / 3-4
# by a dash or space. 候选码：4-8 位字母数字，或 3-3 / 3-4
# 位数字用连字符/空格分隔。
_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d{3}[- ]\d{3,4}|[A-Za-z0-9]{4,8})"
    r"(?![A-Za-z0-9])")
_STANDALONE_RE = re.compile(r"(?<![0-9A-Za-z])(\d{6})(?![0-9A-Za-z])")
_YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")


def _is_date_part(text, start, end):
    """token 是否是日期的一部分（如 2026-12-12 里的年份段）。"""
    before = text[max(0, start - 3):start]
    after = text[end:end + 3]
    if re.search(r"\d[-/.]$", before):
        return True
    if re.match(r"[-/.]\d", after):
        return True
    if after.startswith(("年", "月")):
        return True
    return False


def _valid_token(token):
    """候选码是否可用：须含数字（纯字母单词不算码）。"""
    compact = token.replace("-", "").replace(" ", "")
    return any(c.isdigit() for c in compact), compact


def _code_from_metadata(metadata):
    """从 metadata.ai_extract 取验证码（dict / JSON 字符串 / 列表）。"""
    if metadata is None:
        return None
    if isinstance(metadata, str):
        text = metadata.strip()
        if not text:
            return None
        try:
            metadata = json.loads(text)
        except ValueError:
            return None
    if isinstance(metadata, list):
        for item in metadata:
            found = _code_from_metadata(item)
            if found:
                return found
        return None
    if not isinstance(metadata, dict):
        return None
    if "ai_extract" in metadata:
        return _code_from_metadata(metadata.get("ai_extract"))
    kind = metadata.get("type")
    if kind is not None and kind != "auth_code":
        return None
    result = metadata.get("result")
    if isinstance(result, list):
        result = result[0] if result else None
    if result is None:
        return None
    text = str(result).strip()
    if text and len(text) <= 32 and any(c.isdigit() for c in text):
        return text
    return None


def extract_code(text, metadata=None):
    """从邮件文本提取验证码，取不到返回 None。

    优先级：metadata.ai_extract（type=auth_code）的 result；
    其次关键词（验证码 / OTP / verification code / code 等）
    附近的 4-8 位数字或含数字的字母数字码（排除年份/日期）；
    最后独立 6 位数字兜底。
    """
    found = _code_from_metadata(metadata)
    if found:
        return found
    text = str(text or "")
    if not text:
        return None
    for match in _KEYWORD_RE.finditer(text):
        # 关键词之后 60 字内找码（如「验证码是 123456」）。
        window_start = match.end()
        window = text[window_start:window_start + 60]
        for tok in _TOKEN_RE.finditer(window):
            ok, compact = _valid_token(tok.group(1))
            if not ok:
                continue
            start = window_start + tok.start(1)
            end = window_start + tok.end(1)
            if _is_date_part(text, start, end):
                continue
            if _YEAR_RE.match(compact):
                # 年份形态：紧贴关键词（「验证码是 2026」）才
                # 当码，隔着别的词的按年份排除继续找。
                gap = text[match.end():start]
                if not re.fullmatch(r"[\s:：是为]*|[\s:：]*is[\s:：]*",
                                    gap, re.IGNORECASE):
                    continue
            return compact
        # 关键词之前 30 字内找码（如「123456 是您的验证码」），
        # 取离关键词最近的一个，隔着句号的不算。
        before_start = max(0, match.start() - 30)
        before = text[before_start:match.start()]
        for tok in reversed(list(_TOKEN_RE.finditer(before))):
            ok, compact = _valid_token(tok.group(1))
            if not ok:
                continue
            start = before_start + tok.start(1)
            end = before_start + tok.end(1)
            gap = text[end:match.start()]
            if any(mark in gap for mark in "。；;.!！?？\n"):
                continue
            if _is_date_part(text, start, end):
                continue
            if _YEAR_RE.match(compact):
                continue
            return compact
    for tok in _STANDALONE_RE.finditer(text):
        if _is_date_part(text, tok.start(1), tok.end(1)):
            continue
        return tok.group(1)
    return None


def random_name(length=10):
    """随机邮箱名前缀：小写字母打头 + 小写字母数字。"""
    length = max(1, int(length))
    alphabet = string.ascii_lowercase + string.digits
    first = secrets.choice(string.ascii_lowercase)
    return first + "".join(
        secrets.choice(alphabet) for _ in range(length - 1))


def qr_png_bytes(text):
    """把文本（邮箱地址 / 验证码）编成二维码 PNG，返回 bytes。

    复制内容给二维码（既有规则）：Web 面板、Telegram 与 Bark
    copy 之外再给一张可扫码复制的图。用 segno 纯 Python 生成
    （自带 PNG 编码，不依赖 Pillow，scale=QR_SCALE、
    border=QR_BORDER）。text 为空 / 非字符串 / 超过 QR_MAX_LEN
    或 segno 未安装、编码失败时抛 InboxError，调用方据此降级
    为只显示文字，不阻断主流程。
    """
    if not isinstance(text, str) or not text.strip():
        raise InboxError("二维码内容为空，无法生成二维码")
    if len(text) > QR_MAX_LEN:
        raise InboxError(
            f"二维码内容过长（上限 {QR_MAX_LEN} 个字符），无法生成二维码")
    try:
        import segno
    except ImportError as exc:
        raise InboxError(
            "二维码组件未安装（segno），无法生成二维码") from exc
    buf = io.BytesIO()
    try:
        segno.make(text, error="m").save(
            buf, kind="png", scale=QR_SCALE, border=QR_BORDER)
    except Exception as exc:  # noqa: BLE001 - 编码失败统一转 InboxError
        raise InboxError(f"生成二维码失败：{exc}") from exc
    return buf.getvalue()


# ---------------- 邮件原文解析 ----------------

def _decode_header(value):
    """解码邮件头（encoded-word），失败时原样返回字符串。"""
    if not value:
        return ""
    try:
        parts = email.header.decode_header(str(value))
    except Exception:  # noqa: BLE001 - 头损坏时退回原文
        return str(value).strip()
    out = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            try:
                out.append(chunk.decode(charset or "utf-8",
                                        errors="replace"))
            except (LookupError, UnicodeError):
                out.append(chunk.decode("utf-8", errors="replace"))
        else:
            out.append(str(chunk))
    return "".join(out).strip()


def _part_text(part):
    """取一个 MIME part 的文本（解码失败退回字节硬解）。"""
    try:
        content = part.get_content()
        if isinstance(content, str):
            return content
    except Exception:  # noqa: BLE001 - 未知 charset 等走兜底
        pass
    try:
        payload = part.get_payload(decode=True)
    except Exception:  # noqa: BLE001
        payload = None
    if isinstance(payload, bytes):
        charset = part.get_content_charset() or "utf-8"
        try:
            return payload.decode(charset, errors="replace")
        except LookupError:
            return payload.decode("utf-8", errors="replace")
    payload = part.get_payload()
    return payload if isinstance(payload, str) else ""


def _strip_html(text):
    """去 HTML 标签（script/style 整段删），实体解码。"""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return html.unescape(text)


_ALLOWED_TAGS = {"p", "br", "div", "span", "b", "i", "strong", "em",
                 "ul", "ol", "li", "table", "tr", "td", "th",
                 "h1", "h2", "h3", "h4", "pre", "blockquote"}


class _MailHtmlSanitizer(html.parser.HTMLParser):
    """邮件 HTML 消毒：白名单标签、零属性（禁脚本/事件/外链加载）。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []

    def handle_starttag(self, tag, attrs):
        if tag in _ALLOWED_TAGS:
            self.out.append(f"<{tag}>")

    def handle_endtag(self, tag):
        if tag in _ALLOWED_TAGS and tag != "br":
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        self.out.append(html.escape(data))


def sanitize_mail_html(raw_html):
    """消毒邮件 HTML 正文，供前端空 sandbox iframe 展示。"""
    parser = _MailHtmlSanitizer()
    parser.feed(raw_html or "")
    parser.close()
    return "".join(parser.out)


def _parse_raw_full(raw):
    """解析 raw 原文，返回 (subject, 纯文本正文, HTML 正文)。"""
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    if not raw or not str(raw).strip():
        return "", "", ""
    try:
        # raw 是 JSON 里来的字符串，正文可能是未编码的 8bit
        # UTF-8：先编回 bytes 再解析，否则 email 库会把非
        # ASCII 字符转成 \uXXXX 字面量，正文与验证码全毁。
        msg = email.message_from_bytes(
            str(raw).encode("utf-8"), policy=email.policy.default)
    except Exception:  # noqa: BLE001 - 原文损坏时不拖垮列表
        return "", "", ""
    subject = _decode_header(msg.get("Subject", ""))
    plain, html_parts = [], []
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.is_multipart():
            continue
        if part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain":
            plain.append(_part_text(part))
        elif ctype == "text/html":
            html_parts.append(_part_text(part))
    return (subject, "\n".join(p for p in plain if p.strip()),
            "\n".join(html_parts))


def _parse_raw(raw):
    """解析 raw 原文，返回 (subject, body 纯文本)。"""
    subject, plain, html_body = _parse_raw_full(raw)
    body = plain if plain.strip() else _strip_html(html_body)
    return subject, body


def normalize_mail(row, full=False):
    """把 Worker 邮件行归一化为 {id, address, source, subject,
    code, created_at, body_preview}。

    主题/正文从 raw 解析（解码、去 HTML 标签）；body_preview
    折叠空白后截断 500 字；code 从主题+全文提取（不受预览
    截断影响），metadata.ai_extract 优先。
    """
    row = row if isinstance(row, dict) else {}
    subject, plain, html_body = _parse_raw_full(row.get("raw"))
    body = plain if plain.strip() else _strip_html(html_body)
    if not subject:
        subject = _decode_header(row.get("subject", ""))
    if not body.strip():
        body = str(row.get("body") or row.get("text") or "")
        if "<" in body and ">" in body:
            body = _strip_html(body)
    preview = re.sub(r"\s+", " ", body).strip()[:BODY_PREVIEW_LEN]
    try:
        mail_id = int(row.get("id"))
    except (TypeError, ValueError):
        mail_id = row.get("id")
    result = {
        "id": mail_id,
        "address": row.get("address") or "",
        "source": row.get("source") or "",
        "subject": subject,
        "code": extract_code(
            f"{subject}\n{body}", row.get("metadata")),
        "created_at": row.get("created_at") or "",
        "body_preview": preview,
    }
    if full:
        # 全文：纯文本优先；无纯文本时给消毒后 HTML（前端空
        # sandbox iframe 展示，禁脚本与外链自动加载）。全文
        # 有上限，raw 缺失时回退 body/text 字段解析结果。
        full_text = plain if plain.strip() else body
        result["body_full"] = full_text[:BODY_MAX_LEN]
        result["body_truncated"] = len(full_text) > BODY_MAX_LEN
        result["html_sanitized"] = (
            "" if plain.strip()
            else sanitize_mail_html(html_body)[:BODY_MAX_LEN])
    return result


# ---------------- Worker API ----------------

def _scrub(text, cfg):
    """错误文本脱敏：管理员密码原文绝不进异常消息。"""
    text = str(text or "")
    password = (cfg or {}).get("admin_password") or ""
    if password:
        text = text.replace(password, "***")
    return text.strip()[:300]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """拒绝一切重定向：urllib 默认跟随时会把自定义鉴权头
    （x-custom-auth / x-admin-auth = 管理员密码）原样带到
    重定向目标，Worker 被攻陷/配错时一个 302 就能把管理员
    密码送到任意主机。返回 None 使 urlopen 抛 HTTPError，
    由 _request 转成中文提示。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _urlopen(req, timeout=None):
    """不跟随重定向地打开 Worker 请求（测试 patch 本函数）。"""
    opener = urllib.request.build_opener(_NoRedirectHandler())
    return opener.open(req, timeout=timeout)


def _read_capped(stream, cap, cfg):
    """最多读 cap+1 字节，超限抛 InboxError（防无界响应撑爆内存）。"""
    raw = stream.read(cap + 1)
    if raw is not None and len(raw) > cap:
        raise InboxError(
            f"收信服务响应过大（超过 {cap // 1024} KiB 上限），已拒绝")
    return raw


def _request(cfg, method, path, params=None, body=None):
    """发一次 Worker 请求，返回解析后的 JSON（或纯文本）。

    双鉴权头 + 浏览器 UA；超时 15 秒；不跟随重定向（防鉴权头
    被带到其他主机）；响应体有大小上限；HTTP 错误 / 网络错误 /
    纯文本错误体一律转 InboxError（不带密码）。
    """
    cfg = _require_config(cfg)
    url = cfg["worker_url"] + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {
        "x-custom-auth": cfg["admin_password"],
        "x-admin-auth": cfg["admin_password"],
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url, data=data, headers=headers, method=method)
    try:
        with _urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            raw = _read_capped(resp, MAX_RESPONSE_BYTES, cfg)
    except InboxError:
        raise
    except urllib.error.HTTPError as exc:
        if 300 <= exc.code < 400:
            raise InboxError(
                f"收信服务返回重定向（HTTP {exc.code}），已拒绝跟随"
                "（防管理员密码被带到其他主机）；请检查 Worker "
                "地址是否为最终地址") from exc
        detail = ""
        try:
            detail = exc.read(MAX_ERROR_BYTES).decode(
                "utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - 读不到错误体就只报状态码
            detail = ""
        detail = _scrub(detail, cfg)
        raise InboxError(
            f"收信服务请求失败（HTTP {exc.code}）"
            + (f"：{detail}" if detail else "")) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise InboxError(
            f"连接收信服务失败：{_scrub(exc, cfg)}") from exc
    text = raw.decode("utf-8", errors="replace") \
        if isinstance(raw, bytes) else str(raw or "")
    if status and 300 <= int(status) < 400:
        raise InboxError(
            f"收信服务返回重定向（HTTP {status}），已拒绝跟随"
            "（防管理员密码被带到其他主机）；请检查 Worker "
            "地址是否为最终地址")
    if status and int(status) >= 400:
        raise InboxError(
            f"收信服务请求失败（HTTP {status}）"
            + (f"：{_scrub(text, cfg)}" if text.strip() else ""))
    if not text.strip():
        return {}
    try:
        return json.loads(text)
    except ValueError:
        return text.strip()


def _results(data, cfg, what):
    """从列表响应里取 results（形态不对抛 InboxError）。"""
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        results = data.get("results")
        if isinstance(results, list):
            return [row for row in results if isinstance(row, dict)]
        detail = data.get("error") or data.get("message")
        if detail:
            raise InboxError(f"{what}失败：{_scrub(detail, cfg)}")
    if isinstance(data, str) and data:
        raise InboxError(f"{what}失败：{_scrub(data, cfg)}")
    raise InboxError(f"{what}失败：收信服务返回格式异常")


def _clamp_limit(limit, default=20):
    try:
        return max(1, min(200, int(limit)))
    except (TypeError, ValueError):
        return default


def _clamp_offset(offset):
    try:
        return max(0, int(offset))
    except (TypeError, ValueError):
        return 0


def create_address(name=None, domain=None, cfg=None):
    """新建收信地址，返回 {address, address_id}。

    name 空时随机生成；domain 空时用配置 domains 第一个，
    配置也没有域名时省略该字段让 Worker 自己选。Worker 返回
    的 jwt / password 不透传（本模块用管理员端点收信，不需要
    单地址凭据，少一份凭据少一份泄露面）。
    """
    cfg = _require_config(cfg)
    payload = {"name": str(name).strip() if name else random_name()}
    chosen = str(domain).strip().lower() if domain else (
        cfg["domains"][0] if cfg["domains"] else "")
    if chosen:
        payload["domain"] = chosen
    data = _request(cfg, "POST", "/admin/new_address", body=payload)
    if not isinstance(data, dict) or not data.get("address"):
        detail = ""
        if isinstance(data, dict):
            detail = data.get("error") or data.get("message") or ""
        elif isinstance(data, str):
            detail = data
        raise InboxError(
            "创建收信地址失败"
            + (f"：{_scrub(detail, cfg)}" if detail
               else "：收信服务返回格式异常"))
    return {
        "address": data["address"],
        "address_id": data.get("address_id"),
    }


def _clean_domain_filter(domain):
    return str(domain or "").strip().lower().strip(".")


def _matches_domain(address, domain):
    """地址域名精确匹配（后缀 @domain，防 evil-example.com 冒充）。"""
    return str(address or "").strip().lower().endswith("@" + domain)


def _sanitize_address_row(row):
    """地址行白名单：Worker 行可能带 password/jwt，绝不透传前端。"""
    name = str(row.get("name") or row.get("address") or "")
    return {
        "id": row.get("id"),
        "name": name,
        "address": name,
        "mail_count": row.get("mail_count"),
        "created_at": row.get("created_at") or "",
    }


def _page_total(data):
    if isinstance(data, dict):
        try:
            return max(0, int(data.get("count")))
        except (TypeError, ValueError):
            return None
    return None


def _scan_page(fetch, predicate, limit, offset):
    """本地扫描过滤分页：fetch(scan_offset)->(rows,total)。

    Worker 各部署未必支持精确域名过滤，服务端逐页扫描
    （上限 HISTORY_SCAN_MAX 行）再过滤，保证一页满额、
    has_more 真实；扫完才给 total，未扫完 total=None。
    """
    matched, seen, scanned, exhausted = [], set(), 0, False
    while len(matched) <= offset + limit and scanned < HISTORY_SCAN_MAX:
        rows, _total = fetch(scanned)
        if not rows:
            exhausted = True
            break
        for row in rows:
            key = row.get("id", row.get("name", row.get("address")))
            if key in seen:
                continue
            seen.add(key)
            if predicate(row):
                matched.append(row)
        scanned += len(rows)
        if len(rows) < HISTORY_SCAN_PAGE:
            exhausted = True
            break
    return {
        "results": matched[offset:offset + limit],
        "total": len(matched) if exhausted else None,
        "has_more": len(matched) > offset + limit,
        "limit": limit,
        "offset": offset,
    }


def list_addresses_page(limit=50, offset=0, domain=None, query=None,
                        cfg=None):
    """地址分页：{results,total,has_more,limit,offset}。

    domain 精确后缀过滤、query 子串过滤（同时下传 Worker
    query 参数加速，本地再过滤兜底）；行经白名单脱敏。
    """
    cfg = _require_config(cfg)
    limit, offset = _clamp_limit(limit, 50), _clamp_offset(offset)
    domain = _clean_domain_filter(domain)
    query = str(query or "").strip().lower()

    def fetch(scan_offset, page_limit):
        params = {"limit": page_limit, "offset": scan_offset}
        if query or domain:
            params["query"] = query or ("@" + domain)
        data = _request(cfg, "GET", "/admin/address", params=params)
        rows = [_sanitize_address_row(r)
                for r in _results(data, cfg, "获取地址列表")]
        return rows, _page_total(data)

    if not domain and not query:
        rows, total = fetch(offset, limit)
        return {"results": rows, "total": total,
                "has_more": (offset + len(rows) < total
                             if total is not None
                             else len(rows) == limit),
                "limit": limit, "offset": offset}
    return _scan_page(
        lambda off: fetch(off, HISTORY_SCAN_PAGE),
        lambda r: (not domain or _matches_domain(r["name"], domain))
        and (not query or query in r["name"].lower()),
        limit, offset)


def list_addresses(limit=50, offset=0, cfg=None, domain=None,
                   query=None):
    """地址列表：[{id, name, address, mail_count, created_at}]。"""
    return list_addresses_page(limit, offset, domain=domain,
                               query=query, cfg=cfg)["results"]


def _delete(cfg, path, what):
    data = _request(cfg, "DELETE", path)
    if isinstance(data, dict) and data.get("success") is False:
        detail = data.get("error") or data.get("message") or ""
        raise InboxError(
            f"{what}失败"
            + (f"：{_scrub(detail, cfg)}" if detail else ""))
    return True


def delete_address(address_id, cfg=None):
    """删除一个收信地址，成功返回 True。"""
    cfg = _require_config(cfg)
    quoted = urllib.parse.quote(str(address_id), safe="")
    return _delete(cfg, f"/admin/delete_address/{quoted}", "删除地址")


def list_mails_page(limit=20, offset=0, address=None, domain=None,
                    cfg=None, full=False):
    """邮件分页：{results,total,has_more,limit,offset}。

    address 精确过滤走 Worker；domain 精确后缀过滤在服务端
    扫描分页（Worker 未必支持），保证一页满额、has_more 真实。
    """
    cfg = _require_config(cfg)
    limit, offset = _clamp_limit(limit, 20), _clamp_offset(offset)
    domain = _clean_domain_filter(domain)
    address = str(address or "").strip() or None
    if address and domain and not _matches_domain(address, domain):
        return {"results": [], "total": 0, "has_more": False,
                "limit": limit, "offset": offset}

    def fetch(scan_offset, page_limit):
        params = {"limit": page_limit, "offset": scan_offset,
                  "pagination": "simple"}
        if address:
            params["address"] = address
        elif domain:
            params["domain"] = domain
        data = _request(cfg, "GET", "/admin/mails", params=params)
        rows = [normalize_mail(r, full=full)
                for r in _results(data, cfg, "获取邮件列表")]
        return rows, _page_total(data)

    if address or not domain:
        rows, total = fetch(offset, limit)
        if domain:
            rows = [r for r in rows
                    if _matches_domain(r["address"], domain)]
        return {"results": rows, "total": total,
                "has_more": (offset + len(rows) < total
                             if total is not None
                             else len(rows) == limit),
                "limit": limit, "offset": offset}
    return _scan_page(
        lambda off: fetch(off, HISTORY_SCAN_PAGE),
        lambda r: _matches_domain(r["address"], domain),
        limit, offset)


def list_mails(limit=20, offset=0, address=None, cfg=None, full=False,
               domain=None):
    """邮件列表（normalize_mail 归一化后）；address/domain 过滤。"""
    return list_mails_page(limit, offset, address=address,
                           domain=domain, cfg=cfg,
                           full=full)["results"]


def get_mail(mail_id, address=None, cfg=None):
    """单封邮件全文（normalize full=True）。

    Worker 无详情端点：按 address（给定时）逐页扫描找同 id，
    上限 HISTORY_SCAN_MAX 行；找不到抛 MailNotFoundError。
    """
    cfg = _require_config(cfg)
    wanted = str(mail_id).strip()
    address = str(address or "").strip() or None
    scanned = 0
    while scanned < HISTORY_SCAN_MAX:
        params = {"limit": HISTORY_SCAN_PAGE, "offset": scanned,
                  "pagination": "simple"}
        if address:
            params["address"] = address
        data = _request(cfg, "GET", "/admin/mails", params=params)
        rows = _results(data, cfg, "获取邮件详情")
        if not rows:
            break
        for row in rows:
            if str(row.get("id")) == wanted:
                return normalize_mail(row, full=True)
        scanned += len(rows)
        if len(rows) < HISTORY_SCAN_PAGE:
            break
    raise MailNotFoundError(
        "邮件不存在，或已超出历史可查范围（最近 "
        f"{HISTORY_SCAN_MAX} 封）。")


def delete_mail(mail_id, cfg=None):
    """删除一封邮件，成功返回 True。"""
    cfg = _require_config(cfg)
    quoted = urllib.parse.quote(str(mail_id), safe="")
    return _delete(cfg, f"/admin/mails/{quoted}", "删除邮件")


def fetch_domains(cfg=None):
    """从 /open_api/settings 拉 Worker 可用域名列表。"""
    cfg = _require_config(cfg)
    data = _request(cfg, "GET", "/open_api/settings")
    if isinstance(data, dict):
        domains = _clean_domains(data.get("domains"))
        if domains or isinstance(data.get("domains"), list):
            return domains
        detail = data.get("error") or data.get("message")
        if detail:
            raise InboxError(f"获取域名列表失败：{_scrub(detail, cfg)}")
    raise InboxError("获取域名列表失败：收信服务返回格式异常")


def test_connection(cfg=None):
    """测试连接：拉域名 + 用管理员端点验密码，返回 {ok, domains}。

    /open_api/settings 不验管理员密码，只拉它会让错误密码也
    显示「连接成功」，所以再调一次地址列表（limit=1）验
    双鉴权头；任一步失败抛 InboxError。本函数不落盘，域名
    由调用方决定是否写回配置。
    """
    cfg = _require_config(cfg)
    domains = fetch_domains(cfg)
    list_addresses(limit=1, offset=0, cfg=cfg)
    return {"ok": True, "domains": domains}


def advance_last_mail_id(mail_id, path=None, worker_url=None):
    """推送成功后推进水位（只进不退），返回推进后的水位。

    worker_url 给定时与当前配置比对：轮询后 Worker 已被换掉
    则不推进（新 Worker 的 id 空间与旧邮件无关，水位已在
    update_inbox_config 换址时重置）。mail_id 非法时不动作。
    """
    try:
        target = int(mail_id)
    except (TypeError, ValueError):
        return load_inbox_config(path)["last_mail_id"]
    with _CONFIG_LOCK:
        cfg = load_inbox_config(path)
        if worker_url is not None \
                and cfg["worker_url"] != str(worker_url).strip().rstrip("/"):
            logger.warning(
                "收信邮箱 Worker 地址已变更，跳过旧邮件水位推进")
            return cfg["last_mail_id"]
        if target <= cfg["last_mail_id"]:
            return cfg["last_mail_id"]
        cfg["last_mail_id"] = target
        return save_inbox_config(cfg, path)["last_mail_id"]


def poll_new_mails(cfg=None, path=None):
    """轮询新邮件（新邮件通知用），返回新邮件列表（id 升序）。

    仅 notify_enabled 且已配置时才拉取。id 大于水位
    last_mail_id 的算新邮件。首次运行水位为 0 时只把水位设
    到最新一封、不返回任何邮件，避免把历史邮件刷屏推送。

    水位不在这里推进（首次建基线除外）：调用方推送成功一封
    就用 advance_last_mail_id 推进一封，推送失败/进程崩溃时
    下一轮还会再拿到同一封（至少一次投递），不会先推进水位
    再推送失败把邮件永久吞掉。

    突发补拉：整页（POLL_LIMIT 封）都比水位新时继续翻页，
    直到翻到水位以下的邮件或不足一页，最多 POLL_MAX_PAGES
    页；每轮最多返回最旧的 POLL_MAX_RETURN 封，其余留在
    水位之上下一轮继续。翻满上限仍没翻到水位（单轮涌入
    超过 POLL_LIMIT*POLL_MAX_PAGES 封）时不返回、不推进，
    只记日志——宁可卡住报警，也不跳过没见过的邮件漏推。

    未开启/未配置时静默返回 []，不发请求。传入的 cfg 字典
    同步更新 last_mail_id（仅建基线时变化）。
    """
    with _POLL_LOCK:
        passed_cfg = cfg if isinstance(cfg, dict) else None
        cfg = _normalize_config(cfg) if cfg is not None \
            else load_inbox_config(path)
        if not cfg["notify_enabled"] or not inbox_configured(cfg):
            return []
        last = cfg["last_mail_id"]
        collected = {}
        offset = 0
        for _page in range(POLL_MAX_PAGES):
            mails = list_mails(limit=POLL_LIMIT, offset=offset, cfg=cfg)
            ids = [m["id"] for m in mails
                   if isinstance(m.get("id"), int)]
            for mail in mails:
                if isinstance(mail.get("id"), int):
                    collected[mail["id"]] = mail
            if last == 0 or len(mails) < POLL_LIMIT or not ids \
                    or min(ids) <= last:
                break
            offset += POLL_LIMIT
        else:
            logger.warning(
                "收信邮箱单轮新邮件超过 %d 封补拉上限，水位 %d "
                "未推进、暂不推送，请检查是否被刷信",
                POLL_LIMIT * POLL_MAX_PAGES, last)
            return []
        if not collected:
            return []
        if last == 0:
            latest = max(collected)
            cfg["last_mail_id"] = latest
            if passed_cfg is not None:
                passed_cfg["last_mail_id"] = latest
            update_inbox_config(last_mail_id=latest, path=path)
            return []
        new = [collected[i] for i in sorted(collected) if i > last]
        return new[:POLL_MAX_RETURN]
