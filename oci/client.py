#!/usr/bin/env python3
"""OCI CLI 调用封装：用 subprocess 调官方 OCI CLI，多 profile / 多 region，错误分类。

安全说明（重要）：
  - 本模块不读取、不打印、不外传 API 私钥。认证全部由 OCI CLI 自己读
    配置文件（resolve_oci_config_path() 解析出的路径，见下方）与
    key_file 完成，私钥只在本地用于请求签名。
  - 配置区在文件顶端，真实 OCID / fingerprint 一律用占位符，绝不写进代码。

API 私钥（key_file）说明：
  - 私钥文件是 OCI 控制台生成的 .pem 文件，下载后放到服务器上，例如
    /root/1.pem（路径可自定），权限设 600（chmod 600 /root/1.pem）。
  - 获取方法：OCI 控制台 → 右上角用户头像 → My Profile → API Keys →
    Add API Key → Generate API Key Pair → 下载私钥（.pem）与配置文件片段，
    把片段里的 key_file 改成你存放私钥的实际路径。
  - 也可以用命令生成：openssl genrsa -out /root/1.pem 2048，再把公钥
    （openssl rsa -pubout -in /root/1.pem）贴到控制台 API Keys 里添加。

用法示例（占位符）：
    from oci.client import OCIClient
    cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
    instances = cli.run(["compute", "instance", "list",
                         "--compartment-id", "ocid1.tenancy.oc1..xxxxxxxx"])
"""

import json
import logging
import os
import re
import shutil
import subprocess
import time
from urllib.parse import urlparse

from oci import _rust

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# OCI CLI executable path, resolved in this order (no code change needed when deploying to a different machine): OCI CLI 可执行文件路径，按以下顺序解析（部署到不同机器时不用改代码）：
#   1. Env var MBOT_OCI_CLI (can be set explicitly at deploy time); 1. 环境变量 MBOT_OCI_CLI（部署时可显式指定）；
#   2. oci on PATH (pip install oci-cli puts it on PATH when installed into a venv); 2. PATH 里的 oci（pip install oci-cli 装进 venv 时就在 PATH 里）；
#   3. Fallback ~/oci-venv/bin/oci (old path of the local dev environment). 3. 回退 ~/oci-venv/bin/oci（本机开发环境的旧路径）。
OCI_CLI = (os.environ.get("MBOT_OCI_CLI")
           or shutil.which("oci")
           or os.path.expanduser("~/oci-venv/bin/oci"))
# Project root (this package lives one level under it). 项目根目录
# （本包在它下一层）。
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# OCI config file path: M_Bot-managed OCI config lives in the project
# root (oci_config next to the code); /root only keeps the user's own
# .pem private keys (key_file can point anywhere, e.g. /root/1.pem).
# OCI 配置文件路径：M_Bot 管理的 OCI 配置放项目根目录（代码旁边的
# oci_config）；/root 只留用户自己放的 .pem 私钥（key_file 可以指
# 任意路径，如 /root/1.pem）。
# Resolution priority (resolve_oci_config_path): 解析优先级（resolve_oci_config_path）：
#   1. Env var MBOT_OCI_CONFIG_FILE (explicit, for deploys/tests); 1. 环境变量 MBOT_OCI_CONFIG_FILE（显式指定，部署/测试用）；
#   2. The OCI CLI's official env var OCI_CLI_CONFIG_FILE (respect existing user settings); 2. OCI CLI 官方环境变量 OCI_CLI_CONFIG_FILE（尊重用户已有设置）；
#   3. <project root>/oci_config (when it exists); 3. 项目根目录下的 oci_config（存在时用它）；
#   4. ~/oci_config (old deploy path, when it exists); 4. ~/oci_config（旧部署位置，存在时用它）；
#   5. Fallback ~/.oci/config (OCI SDK default, for old deploys). 5. 回退 ~/.oci/config（OCI SDK 默认路径，旧部署兼容）。
# On first config upload via the bot, an old file is auto-migrated to
# <project root>/oci_config (see tgbot/handlers_client.py
# append_oci_profile). 首次通过机器人上传配置时，旧文件会自动迁移到
# 项目根目录的 oci_config（见 tgbot/handlers_client.py 的
# append_oci_profile）。
OCI_CONFIG_ENV_VAR = "MBOT_OCI_CONFIG_FILE"
OCI_CONFIG_ROOT_PATH = os.path.join(_PROJECT_ROOT, "oci_config")
OCI_CONFIG_LEGACY_PATH = os.path.expanduser("~/oci_config")
OCI_CONFIG_SDK_PATH = os.path.expanduser("~/.oci/config")
# Profile name in the OCI config file (build several profiles for multi-account, e.g. DEFAULT / ACCOUNT2). OCI 配置文件里的 profile 名（多账号时建多个 profile，如 DEFAULT / ACCOUNT2）。
DEFAULT_PROFILE = "DEFAULT"
# Default region (e.g. ap-singapore-1 / us-sanjose-1 / us-chicago-1). 默认区域（如 ap-singapore-1 / us-sanjose-1 / us-chicago-1）。
DEFAULT_REGION = "ap-singapore-1"
# Per-command timeout (seconds). launch wants 120+, list/get are usually fine with 60. 单次命令超时（秒）。launch 建议 120 以上，list/get 一般 60 就够。
DEFAULT_TIMEOUT = 120
# OCI proxy: the proxy only affects the OCI CLI subprocess's env vars, never the global environment. Resolution priority: OCI 代理：代理只影响 OCI CLI 子进程的环境变量，不改全局环境。解析优先级：
# 不改全局环境。解析优先级：
#   1. Env var MBOT_OCI_PROXY (e.g. "http://127.0.0.1:7890"); 1. 环境变量 MBOT_OCI_PROXY（如 "http://127.0.0.1:7890"）；
#   2. JSON file (see PROXY_FILE; written by the web settings page /api/settings/oci-proxy), format {"proxy": "http://127.0.0.1:7890"}; an empty proxy string means no proxy. 2. JSON 文件（见 PROXY_FILE，Web 设置页 /api/settings/oci-proxy 写它），格式 {"proxy": "http://127.0.0.1:7890"}，proxy 为空字符串表示不代理。
#   3. No proxy when neither is set. 3. 都没有时不设代理。
# The file path can be overridden with env var MBOT_OCI_PROXY_FILE (for tests). 文件路径可用环境变量 MBOT_OCI_PROXY_FILE 覆盖（测试用）。
PROXY_FILE = os.environ.get(
    "MBOT_OCI_PROXY_FILE",
    os.path.join(_PROJECT_ROOT, "web", "data", "oci_proxy.json"))
# Allowed protocol prefixes for the proxy address (same as the bot's PROXY_SCHEMES). 代理地址允许的协议前缀（与 tgbot 机器人代理 PROXY_SCHEMES 一致）。
PROXY_SCHEMES = ("http://", "https://", "socks5://")
# =====================================================


# ================= 安全校验（S6 审计修复） =================
# OCI CLI 参数白名单：run_raw 只接受这里列出的 flag（本仓库实际在用的
# OCI CLI 参数 + 通用参数）。用户可控的值（如实例名、OCID）不得以 "-"
# 开头，否则会被 CLI 当成新 flag 解析（选项注入）。值型 flag 后面跟的
# 值同样不得以 "-" 开头；布尔型 flag 不带值。
# Security validation (S6 audit fix): run_raw only accepts the flags
# listed here (OCI CLI flags actually used in this repo + generic ones).
# User-controlled values must not start with "-", or the CLI would parse
# them as new flags (option injection). Values following value-taking
# flags must not start with "-" either.
_CLI_VALUE_FLAGS = frozenset({
    "--action", "--assign-ipv6-ip", "--assign-public-ip", "--auth",
    "--availability-domain",
    "--boot-volume-attachment-id", "--boot-volume-backup-id",
    "--boot-volume-id", "--boot-volume-size-in-gbs", "--bucket-name",
    "--compartment-id", "--config-file", "--content-type",
    "--description", "--display-name", "--egress-security-rules",
    "--email", "--email-address", "--endpoint", "--file", "--fingerprint", "--generate-param-json-input",
    "--granularity", "--group-id", "--host", "--image-id",
    "--ingress-security-rules", "--instance-console-connection-id",
    "--instance-id", "--ip-address", "--ipv6-id", "--key-file",
    "--lifetime", "--limit", "--max-wait-seconds",
    "--mfa-totp-device-id", "--name", "--namespace-name",
    "--nsg-id", "--operating-system", "--operating-system-version",
    "--osp-home-region", "--output", "--policy-id", "--port",
    "--preserve-boot-volume",
    "--private-ip-id", "--profile", "--public-ip-id", "--query",
    "--region", "--scope", "--security-list-id",
    "--security-rule-ids", "--security-rules",
    "--sender-id",
    "--shape", "--shape-config", "--size-in-gbs", "--smtp-credential-id",
    "--sort-by", "--sort-order",
    "--source-boot-volume-id", "--source-details",
    "--source-details-boot-volume-id", "--ssh-authorized-keys-file",
    "--ssh-public-key-file", "--statements", "--subnet-id",
    "--tenant-id", "--tenancy-id", "--time-invoice-end",
    "--time-invoice-start", "--time-usage-ended",
    "--time-usage-started", "--type", "--user-data-file", "--user-id",
    "--version-date", "--vcn-id", "--vnic-id", "--volume-attachment-id",
    "--vpus-per-gb",
    "--wait-for-state", "--wait-interval-seconds",
})
_CLI_BOOL_FLAGS = frozenset({
    "--all", "--assign-ipv6", "--debug", "--empty", "--force", "--help",
    "--json", "--no-block", "--no-retry",
    "--raw-output", "--renew", "--version",
})
# --no-check-certificate 已从白名单删除（2026-11-30 审计 M16）：
# 它会关闭 OCI CLI 的 TLS 证书校验，中间人可直接顶替 API 端点。
# 确有调试需要时走下面的显式环境变量开关，默认关闭。


def _insecure_oci_tls_allowed():
    """是否显式允许 OCI CLI 不校验 TLS 证书（仅调试用）。

    环境变量 MBOT_ALLOW_INSECURE_OCI_TLS=1 才放行，其余值一律不放行；
    开启时 _validate_cli_args 记一条告警日志（审计留痕）。
    """
    return os.environ.get("MBOT_ALLOW_INSECURE_OCI_TLS") == "1"


def _validate_cli_args(args):
    """校验 run_raw 的参数列表，防选项注入。

    规则：参数不得为空；任何以 "-" 开头的参数必须在白名单里；值型
    flag 后面跟的值不得以 "-" 开头；"--flag=value" 形式里等号后的值
    同样不得以 "-" 开头。不合规时抛 ValueError（调用方不应把用户输入
    未校验就拼进 CLI 参数）。
    --no-check-certificate 不在白名单里（M16）：只有环境变量
    MBOT_ALLOW_INSECURE_OCI_TLS=1 显式开启时才放行，且记告警日志。
    """
    items = list(args or [])
    if not items:
        raise ValueError("OCI CLI 参数不能为空")
    i = 0
    while i < len(items):
        arg = items[i]
        if not isinstance(arg, str) or arg == "":
            raise ValueError(f"OCI CLI 参数非法：{arg!r}")
        if arg.startswith("-"):
            name, eq, val = arg.partition("=")
            if name == "--no-check-certificate":
                if not _insecure_oci_tls_allowed():
                    raise ValueError(
                        "--no-check-certificate 已禁用（关闭 TLS 证书"
                        "校验，中间人可顶替 API 端点）；确需调试时设"
                        "环境变量 MBOT_ALLOW_INSECURE_OCI_TLS=1")
                logger.warning(
                    "MBOT_ALLOW_INSECURE_OCI_TLS=1：OCI CLI 将不校验"
                    " TLS 证书（仅调试用，生产环境请关闭）")
                i += 1
                continue
            if name not in _CLI_VALUE_FLAGS and name not in _CLI_BOOL_FLAGS:
                raise ValueError(f"不允许的 OCI CLI 参数：{arg!r}")
            if eq and val.startswith("-"):
                raise ValueError(f"参数 {name} 的值不得以 - 开头：{val!r}")
            if name in _CLI_VALUE_FLAGS and not eq:
                if i + 1 >= len(items):
                    raise ValueError(f"参数 {name} 缺少值")
                nxt = items[i + 1]
                if not isinstance(nxt, str) or nxt.startswith("-"):
                    raise ValueError(
                        f"参数 {name} 的值不得以 - 开头：{nxt!r}")
                i += 2
                continue
        i += 1
    return items


# 错误文本脱敏：OCID 与 IP 只进日志且脱敏后写，对外只返回分类文案。
# Error-text redaction: OCIDs and IPs are only logged after redaction;
# callers/users only get the classified message.
_REDACT_PATTERNS = [
    (re.compile(r"ocid1\.[a-z0-9._-]+", re.IGNORECASE),
     "ocid1.<redacted>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "xxx.xxx.xxx.xxx"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._-]+", re.IGNORECASE),
     r"\1<redacted>"),
]


def sanitize_error_text(text):
    """脱敏一段错误文本（OCID / IP / Bearer Token），供日志与异常使用。"""
    def _py():
        out = text or ""
        for pattern, repl in _REDACT_PATTERNS:
            out = pattern.sub(repl, out)
        return out

    # 脱敏判定双跑 batch38/sanitize_error：原文只经桥 stdin
    # 管道给本机 Rust 进程，不进 argv/日志/result（result 已
    # 脱敏）。非 ASCII 与字母数字相邻（\b 语义不同）、Unicode
    # 空白/数字、非字符串只走 Python。
    def _guard_ok():
        if text is None:
            return True
        if not isinstance(text, str):
            return False
        for i, ch in enumerate(text):
            if ord(ch) < 128:
                continue
            if ch.isspace() or ch.isdigit():
                return False
            neighbours = text[max(0, i - 1):i] + text[i + 1:i + 2]
            if any(c.isascii() and c.isalnum() for c in neighbours):
                return False
        return True

    if _guard_ok():
        return _rust.dispatch(
            "batch38", "sanitize_error", {"text": text}, _py)
    return _py()


# 异常类名 -> 对外返回的分类文案（不含原始错误细节；原始细节只进日志）。
# 按名查表：本块在异常类定义之前，定义时不能直接引用类对象。
_ERROR_MESSAGES_BY_NAME = {
    "OutOfCapacityError": "无容量（Out of host capacity），可稍后重试。",
    "RateLimitError": "请求过于频繁（429 限流），请稍后重试。",
    "QuotaExceededError": "配额不足，请检查免费额度。",
    "AuthError": "认证失败，请检查 OCI 配置与 API 密钥。",
    "NotFoundError": "资源不存在。",
    "OCIError": "OCI 调用失败。",
}


def _classified_message(exc_class):
    name = getattr(exc_class, "__name__", "")

    def _py():
        return _ERROR_MESSAGES_BY_NAME.get(
            name, _ERROR_MESSAGES_BY_NAME["OCIError"])

    # 纯判定双跑 batch38/classified_message（只传异常类名）。
    if _rust.ascii_str(name):
        return _rust.dispatch(
            "batch38", "classified_message", {"name": name}, _py)
    return _py()


def validate_proxy_url(proxy):
    """校验代理 URL 结构，返回 (ok, reason)。

    要求：协议 http/https/socks5；必须有 host；端口（若指定）在
    1-65535；URL 里不得带 userinfo（账号密码不得嵌进代理地址——
    否则会随环境变量进子进程、进日志；需要认证的代理请走系统级配置，
    不要把凭据写进这里）。
    """
    def _py():
        if not isinstance(proxy, str) or not proxy.strip():
            return [False, "代理地址为空"]
        stripped = proxy.strip()
        if not stripped.startswith(PROXY_SCHEMES):
            return [False, "代理协议只支持 http/https/socks5"]
        parsed = urlparse(stripped)
        if parsed.scheme not in ("http", "https", "socks5"):
            return [False, "代理协议只支持 http/https/socks5"]
        if parsed.username or parsed.password:
            return [False, "代理地址不得携带账号密码（userinfo）"]
        if not parsed.hostname:
            return [False, "代理地址缺少 host"]
        try:
            port = parsed.port
        except ValueError:
            return [False, "代理端口必须在 1-65535 之间"]
        if port is not None and not 1 <= port <= 65535:
            return [False, "代理端口必须在 1-65535 之间"]
        return [True, ""]

    # 纯判定双跑 batch38/validate_proxy；非 ASCII/控制字符/
    # 反斜杠（urlparse 语义不同）只走 Python。代理地址不得带
    # userinfo 的护栏判定后仍由 Python 执行后续连接。
    if proxy is None or (_rust.ascii_str(proxy)
                         and "\\" not in proxy
                         and all(c in " \t" or 0x21 <= ord(c) < 0x7F
                                 for c in proxy)):
        ok, reason = _rust.dispatch(
            "batch38", "validate_proxy", {"proxy": proxy}, _py)
    else:
        ok, reason = _py()
    return ok, reason


def validate_oci_cli_path(path):
    """校验 OCI CLI 可执行文件路径（MBOT_OCI_CLI 启动校验）。

    要求：解析符号链接后仍是普通文件、可执行；属主只能是 root 或
    当前进程用户；文件不能被组/其他用户写；所在目录不能全局可写。
    不合规时抛 ValueError。返回解析后的真实路径（校验通过）。
    """
    if not path:
        raise ValueError("未配置 OCI CLI 路径")
    real_path = os.path.realpath(path)
    if not os.path.isfile(real_path):
        raise ValueError(f"OCI CLI 不存在：{path}")
    if not os.access(real_path, os.X_OK):
        raise ValueError(f"OCI CLI 不可执行：{path}")
    try:
        file_stat = os.stat(real_path)
    except OSError as exc:
        raise ValueError(f"OCI CLI 无法检查权限：{path}：{exc}")
    current_uid = os.getuid() if hasattr(os, "getuid") else None
    if current_uid is not None and file_stat.st_uid not in (0, current_uid):
        raise ValueError(
            f"OCI CLI 属主不受信任（uid={file_stat.st_uid}）：{path}")
    if file_stat.st_mode & 0o022:
        raise ValueError(f"OCI CLI 权限过宽（组/其他可写）：{path}")
    parent = os.path.dirname(real_path)
    try:
        mode = os.stat(parent).st_mode
    except OSError as exc:
        raise ValueError(f"OCI CLI 所在目录无法检查：{parent}：{exc}")
    if mode & 0o002:
        raise ValueError(f"OCI CLI 所在目录全局可写，拒绝执行：{parent}")
    return real_path


# =====================================================


def _safe_oci_config_path(raw):
    """规范化显式指定的 OCI 配置路径，并做基础文件类型校验。

    相对路径会按进程当前工作目录解析；已存在的路径必须是普通文件，
    避免环境变量指向目录、设备文件或其他非配置目标。
    """
    path = os.path.abspath(os.path.expanduser(raw))
    if os.path.exists(path) and not os.path.isfile(path):
        raise ValueError(f"OCI 配置路径不是普通文件：{path}")
    return path


def resolve_oci_config_path():
    """返回当前生效的 OCI 配置文件路径（只读解析，绝不写盘）。

    优先级：MBOT_OCI_CONFIG_FILE > OCI_CLI_CONFIG_FILE >
    项目根目录 oci_config（存在时）> ~/oci_config（旧部署位置，存在时）
    > ~/.oci/config（OCI SDK 默认，存在时）> 项目根目录 oci_config
    （都不存在时返回新路径，写入方负责创建）。
    """
    explicit = (os.environ.get(OCI_CONFIG_ENV_VAR) or "").strip()
    if explicit:
        return _safe_oci_config_path(explicit)
    official = (os.environ.get("OCI_CLI_CONFIG_FILE") or "").strip()
    if official:
        return _safe_oci_config_path(official)
    if os.path.exists(OCI_CONFIG_ROOT_PATH):
        return OCI_CONFIG_ROOT_PATH
    if os.path.exists(OCI_CONFIG_LEGACY_PATH):
        return OCI_CONFIG_LEGACY_PATH
    if os.path.exists(OCI_CONFIG_SDK_PATH):
        return OCI_CONFIG_SDK_PATH
    return OCI_CONFIG_ROOT_PATH


def read_oci_config_profiles(path=None):
    """读 OCI 配置文件，返回 {profile 名: {键: 值}}。

    文件不存在 / 解析失败时返回 {}。只读配置文本，不读 key_file
    指向的私钥文件。注意 configparser 的坑：OCI 配置文件有 [DEFAULT]
    段，必须用 default_section 换名才能正常读。
    """
    import configparser
    target = path or resolve_oci_config_path()
    parser = configparser.ConfigParser(
        default_section="__oci_no_defaults__", interpolation=None)
    try:
        read = parser.read(target, encoding="utf-8")
    except (OSError, configparser.Error):
        return {}
    if not read:
        return {}
    profiles = {}
    for section in parser.sections():
        try:
            profiles[section] = {key: value.strip()
                                 for key, value in parser.items(section)}
        except configparser.Error:
            continue
    return profiles


# 使用时复核缓存（M-5，v2.29.2）：代理地址 -> (是否通过, 下次复核时间)。
# 复核要查 DNS，get_oci_proxy 每次 OCI 调用都走这里，不能每次都查；
# 同一地址 60 秒内只复核一次——配置文件被改（地址串变了）立即复核，
# 同一地址的 DNS 慢速翻转也在 60 秒窗口内被下一次复核抓到。
_PROXY_RECHECK_CACHE = {}
_PROXY_RECHECK_TTL = 15.0


def _proxy_use_time_ok(proxy):
    """使用时复核代理地址（M-5，v2.29.2）：与保存时同款规则
    （allow_loopback=True——本机代理是合法用法，fail_closed=True——
    解析失败即拒绝）。以前代理只在保存时和面板启动时校验一次：
    配置文件启动后被改、或域名之后解析到内网时，使用时无人复核
    （OCI 代理一旦生效会替面板访问 OCI，与 Bark 的发送前复核不
    对称）。同一地址 15 秒内只复核一次（见 _PROXY_RECHECK_CACHE），
    其余时间走缓存，不给每次 OCI 调用加 DNS 查询。web.security
    不可用时 fail-closed：拒绝启用代理，避免校验模块缺失时静默
    放行内网代理。
    """
    now = time.monotonic()
    cached = _PROXY_RECHECK_CACHE.get(proxy)
    if cached is not None and cached[1] > now:
        return cached[0]
    try:
        from web.security import is_blocked_private_url
    except Exception as exc:  # noqa: BLE001 - 校验缺失时拒绝代理
        logger.error("OCI 代理 SSRF 校验模块不可用，拒绝启用代理：%s", exc)
        _PROXY_RECHECK_CACHE[proxy] = (False, now + _PROXY_RECHECK_TTL)
        return False
    blocked, _reason = is_blocked_private_url(
        proxy, allow_loopback=True, fail_closed=True)
    ok = not blocked
    _PROXY_RECHECK_CACHE[proxy] = (ok, now + _PROXY_RECHECK_TTL)
    return ok


def get_oci_proxy(proxy_file=None):
    """解析当前生效的 OCI 代理地址；未配置返回 None。

    优先级：环境变量 MBOT_OCI_PROXY > JSON 配置文件。
    配置文件不存在 / 损坏 / proxy 为空时返回 None（不代理）。
    地址不带允许的协议前缀、host/port 结构非法、或携带 userinfo
    （账号密码）时返回 None（不把非法值传给子进程）。
    启动校验拒绝过的代理（validate_effective_oci_proxy 记进
    _REJECTED_PROXIES，L4，v2.29.2）也返回 None / 回落到文件代理，
    每次使用时还会经 _proxy_use_time_ok 复核（M-5，v2.29.2；同一
    地址 60 秒内只复核一次，其余时间走缓存）。
    绝不把已判定指向内网段的代理再传给子进程。
    """
    proxy = (os.environ.get("MBOT_OCI_PROXY") or "").strip()
    if proxy:
        ok, _reason = validate_proxy_url(proxy)
        if not ok:
            return None
        if proxy not in _REJECTED_PROXIES and _proxy_use_time_ok(proxy):
            return proxy
        # 环境变量里的代理已被启动校验拒绝：当作未设置，回落到文件代理。
    path = proxy_file or PROXY_FILE
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    proxy = (data.get("proxy") or "").strip()
    if not proxy:
        return None
    ok, _reason = validate_proxy_url(proxy)
    if not ok or proxy in _REJECTED_PROXIES \
            or not _proxy_use_time_ok(proxy):
        return None
    return proxy


# 启动校验拒绝过的代理地址（精确字符串，L4，v2.29.2）：get_oci_proxy
# 遇见即跳过，绝不再把该代理传给 OCI CLI 子进程。
_REJECTED_PROXIES = set()


def _raw_effective_proxy(proxy_file=None):
    """读当前生效的代理地址（原始值，不过滤）。

    与 get_oci_proxy 同样的优先级（环境变量 > 配置文件）与结构
    校验，但不经过 _REJECTED_PROXIES 与 _proxy_use_time_ok——供
    启动校验 validate_effective_oci_proxy 用：启动校验要看到“被
    拒绝的那个代理是谁”才能记 error 日志；直接调 get_oci_proxy
    的话，被 M-5 使用时复核挡掉的代理根本不会出现，启动校验就
    成了空操作。
    """
    proxy = (os.environ.get("MBOT_OCI_PROXY") or "").strip()
    if proxy:
        ok, _reason = validate_proxy_url(proxy)
        return proxy if ok else None
    path = proxy_file or PROXY_FILE
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    proxy = (data.get("proxy") or "").strip()
    if not proxy:
        return None
    ok, _reason = validate_proxy_url(proxy)
    return proxy if ok else None


def validate_effective_oci_proxy(proxy_file=None):
    """启动时对当前生效的代理跑一次 SSRF 校验（L4，v2.29.2）。

    面板保存的代理会校验（web/routes/settings.set_proxy，
    fail_closed=True），但环境变量里的代理优先级更高且从不校验、
    可指向内网段。本函数在面板启动时（web/app._lifespan）调一次，
    对生效代理（无论环境变量还是配置文件来源）跑同样的校验：
    规则与保存时一致（is_blocked_private_url，allow_loopback=True
    ——本机回环代理是合法用法，fail_closed=True——域名解析失败
    即拒绝）。

    返回 (ok, proxy, reason)：未配置代理时 ok=True、proxy=None。
    校验不通过时记 error 日志，并把该代理地址记进 _REJECTED_PROXIES，
    之后 get_oci_proxy / proxy_env 一律不再返回它（拒绝使用代理，
    面板继续以无代理/文件代理运行，不拒绝启动）。
    注意：本函数只在启动时跑一次——每次解析都做 DNS 查询太贵，
    且启动后改配置文件的保存路径本来就有校验；每次使用时的复核
    由 M-5 的 _proxy_use_time_ok 做（60 秒缓存）。启动校验的意义
    是早报错（error 日志）+ 永久记录拒绝（_REJECTED_PROXIES，
    之后 get_oci_proxy 连复核都不用再跑就直接跳过该代理）。
    """
    from web.security import is_blocked_private_url

    proxy = _raw_effective_proxy(proxy_file=proxy_file)
    if not proxy:
        return True, None, ""
    blocked, reason = is_blocked_private_url(
        proxy, allow_loopback=True, fail_closed=True)
    if blocked:
        logger.error("启动代理校验：生效的 OCI 代理 %s 被拒绝（%s），"
                     "已拒绝使用该代理", proxy, reason)
        _REJECTED_PROXIES.add(proxy)
        return False, proxy, reason
    return True, proxy, ""


def proxy_env(proxy=None, proxy_file=None):
    """返回 OCI CLI 子进程要追加的代理环境变量 dict（未配置时为空）。

    proxy 显式传入时用它；否则调用 get_oci_proxy() 解析。
    大小写两套变量都设（OCI CLI 底层 requests 两套都认）。
    只返回一个 dict，调用方把它合并进子进程 env，不改 os.environ。
    显式传入的代理地址同样先过结构校验（host/port、拒绝 userinfo），
    非法时返回 {}（不代理、不把坏值传给子进程）。
    """
    if proxy is None:
        proxy = get_oci_proxy(proxy_file=proxy_file)
    elif proxy:
        ok, _reason = validate_proxy_url(proxy)
        if not ok or not _proxy_use_time_ok(proxy):
            return {}
    if not proxy:
        return {}
    return {"HTTPS_PROXY": proxy, "HTTP_PROXY": proxy,
            "https_proxy": proxy, "http_proxy": proxy}


class OCIError(Exception):
    """OCI 调用失败（基类）。"""

    def __init__(self, message, raw_output=""):
        super().__init__(message)
        self.raw_output = raw_output


class OutOfCapacityError(OCIError):
    """无容量：Out of host capacity。抢机时遇到这个就继续重试。"""


class RateLimitError(OCIError):
    """429 限流：TooManyRequests。遇到这个要指数退避，不要硬刷。"""


class QuotaExceededError(OCIError):
    """配额不足：LimitExceeded / QuotaExceeded。重试没用，要停下通知用户。"""


class AuthError(OCIError):
    """认证失败：NotAuthenticated / NotAuthorized。检查 OCI 配置与密钥。"""


class NotFoundError(OCIError):
    """资源不存在：404 / NotFound。"""


# Error text -> exception class mapping (checked in order; first match wins). 错误文本 -> 异常类的匹配表（按顺序检查，先匹配的优先）。
# Note: for a missing resource OCI returns "NotAuthorizedOrNotFound" (404), an anti-enumeration design (it does not reveal whether the resource exists). It must sort before "NotAuthorized", or it is misread as an auth failure. 注意：OCI 对不存在的资源返回 "NotAuthorizedOrNotFound"（404），这是防枚举的设计（不透露资源是否存在）。它必须排在 "NotAuthorized" 之前，否则会被误判为认证失败。
# Bare numeric patterns ("429" / "404") must come LAST: the raw CLI
# error text contains the random opc-request-id, whose hex can contain
# the substring "429" (v3.66: an Osaka launch failing with
# NotAuthorizedOrNotFound was misread as rate-limit backoff because the
# request id happened to contain 429). Specific error codes always win
# over a coincidental digit substring. 裸数字模式（"429"/"404"）必须
# 垫底：原始报错里有随机 opc-request-id，其十六进制串可能恰含
# "429" 子串（v3.66 大阪开机 NotAuthorizedOrNotFound 被误判限流退避
# 即此因）；具体错误码永远优先于偶然的数字子串。
_ERROR_PATTERNS = [
    ("Out of host capacity", OutOfCapacityError),
    ("OutOfCapacity", OutOfCapacityError),
    ("TooManyRequests", RateLimitError),
    ("LimitExceeded", QuotaExceededError),
    ("QuotaExceeded", QuotaExceededError),
    ("service limits", QuotaExceededError),
    ("NotAuthorizedOrNotFound", NotFoundError),
    ("NotAuthenticated", AuthError),
    ("NotAuthorized", AuthError),
    ("NotFound", NotFoundError),
    ("429", RateLimitError),
    ("404", NotFoundError),
]


_CATEGORY_TO_ERROR = {
    "capacity": OutOfCapacityError,
    "rate_limit": RateLimitError,
    "quota": QuotaExceededError,
    "not_found": NotFoundError,
    "auth": AuthError,
    "error": OCIError,
    "ok": OCIError,
}
_ERROR_TO_CATEGORY = {v: k for k, v in _CATEGORY_TO_ERROR.items()
                      if k != "ok"}


def classify_error(text):
    """按错误文本返回对应的异常类；没匹配到返回 OCIError。"""
    def _py_category():
        for pattern, exc_class in _ERROR_PATTERNS:
            if pattern in text:
                return _ERROR_TO_CATEGORY[exc_class]
        return "error"

    # 纯判定双跑（oci-readonly/parse_response 只消费 category）。
    # status=0 + 非 JSON 文本时 Rust 的匹配文本与 Python 完全
    # 一致（code/message 抽取不介入）；JSON 形文本只走 Python。
    # 私钥/签名/发送都不在此路径，Rust 不碰凭据。
    if isinstance(text, str) and not text.lstrip().startswith(
            ("{", "[")):
        try:
            import rust_bridge
        except Exception:
            rust_bridge = None
        if rust_bridge is not None:
            category = rust_bridge.dispatch(
                "oci-readonly", "parse_response",
                {"status": 0, "headers": {}, "body": text},
                _py_category, lambda r: r["category"])
            return _CATEGORY_TO_ERROR[category]
    return _CATEGORY_TO_ERROR[_py_category()]


# ================= OCI Python SDK 直调层 =================
# The hot read paths (instance list, quota, boot volumes, object storage,
# backups, cloud report) call the OCI Python SDK directly instead of
# spawning an OCI CLI subprocess per call. A subprocess costs a fresh
# Python interpreter + CLI startup (~3-5 s per call); parallel menu clicks
# used to push the panel's CPU to 80-100%. SDK calls are in-process HTTP
# requests and stay near idle.
#
# Shadowing problem: this repo has a local top-level package named `oci`
# (this directory), which shadows the real OCI SDK's `oci` package on
# sys.path. _load_sdk() works around it by temporarily swapping
# sys.modules['oci'] out, importing the real SDK from site-packages, then
# restoring the local package. The returned SDK module object is cached
# and used directly (attribute access, no further imports), so the swap
# only happens once per process. Do NOT rename the local oci/ directory.
# =====================================================

import threading

_SDK = None
_SDK_LOCK = threading.Lock()
_SDK_LOAD_ERROR = None


def _import_real_sdk():
    """Import the real OCI Python SDK from site-packages.

    Temporarily removes the local `oci` package (and its submodules)
    from sys.modules and the repo root from sys.path, imports the real
    SDK, then restores everything. Returns the real SDK's top-level
    module. Raises ImportError when the SDK is not installed.
    """
    import sys

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    saved_path = list(sys.path)
    saved_modules = {k: v for k, v in list(sys.modules.items())
                     if k == "oci" or k.startswith("oci.")}
    for key in saved_modules:
        sys.modules.pop(key, None)
    sys.path = [p for p in sys.path
                if os.path.abspath(p or ".") != os.path.abspath(repo_root)]
    try:
        import oci as real_sdk  # noqa: F811 - intentional re-import
        # Import every SDK submodule we use while sys.modules['oci'] is
        # still the real SDK, so their internal `from oci import ...`
        # resolves against the SDK, not the local package.
        import oci.config  # noqa: F401
        import oci.core  # noqa: F401
        import oci.email  # noqa: F401
        import oci.exceptions  # noqa: F401
        import oci.identity  # noqa: F401
        import oci.object_storage  # noqa: F401
        import oci.pagination  # noqa: F401
        import oci.util  # noqa: F401
        return real_sdk
    finally:
        sys.path = saved_path
        sys.modules.update(saved_modules)


def _load_sdk():
    """Return the real OCI Python SDK module (cached, thread-safe).

    The import swap runs inside _SDK_LOCK so concurrent callers do not
    observe a half-restored sys.modules/sys.path state. A failed import
    is not cached for the process lifetime: the next call retries, which
    covers SDK installation or a transient import failure after startup.
    Raises ImportError with a clear message when the SDK is not
    installed (pip install oci, or see requirements.txt).
    """
    global _SDK, _SDK_LOAD_ERROR
    with _SDK_LOCK:
        if _SDK is not None:
            return _SDK
        try:
            _SDK = _import_real_sdk()
        except ImportError as exc:
            _SDK_LOAD_ERROR = None
            raise ImportError(
                "OCI Python SDK 未安装，读接口需要它（pip install oci）。"
                f"原始错误：{exc}") from exc
        return _SDK


def _snake_to_kebab(obj):
    """Recursively convert dict keys from snake_case to kebab-case.

    The SDK's to_dict() returns snake_case keys; the OCI CLI JSON the
    rest of the code expects uses kebab-case (display-name,
    lifecycle-state, shape-config, memory-in-gbs, ...). Values
    (datetimes are already ISO strings from to_dict) pass through
    unchanged.

    Allocation reduction (round 7): a container whose subtree contains
    no snake_case key at all is returned as-is instead of rebuilt
    (e.g. freeform-tags with plain keys, or a dict that is already
    kebab-case). The result is identical to rebuilding; callers only
    ever pass fresh to_dict() output here, so sharing the unchanged
    subtree is safe. Tuples still become lists, as before.
    """
    if isinstance(obj, dict):
        new = {}
        changed = False
        for k, v in obj.items():
            nk = k.replace("_", "-") if "_" in k else k
            nv = _snake_to_kebab(v)
            if nk != k or nv is not v:
                changed = True
            new[nk] = nv
        return new if changed else obj
    if isinstance(obj, list):
        new = [_snake_to_kebab(v) for v in obj]
        if all(nv is v for nv, v in zip(new, obj)):
            return obj
        return new
    if isinstance(obj, tuple):
        return [_snake_to_kebab(v) for v in obj]
    return obj


def _model_to_dict(model):
    """Convert one SDK model object to a CLI-compatible kebab-case dict."""
    sdk = _load_sdk()
    return _snake_to_kebab(sdk.util.to_dict(model))


class OCIClient:
    """OCI CLI 的薄封装。每次调用都带 --profile 与 --region。"""

    def __init__(self, profile=DEFAULT_PROFILE, region=DEFAULT_REGION,
                 oci_cli=None, timeout=DEFAULT_TIMEOUT, proxy=None):
        self.profile = profile
        self.region = region
        # oci_cli 不传时在构造时现解析（环境变量 MBOT_OCI_CLI > PATH >
        # ~/oci-venv/bin/oci），不要用模块导入时的默认值——否则进程启动
        # 后改环境变量不生效，启动校验也看不到显式配置的值。
        if oci_cli is None:
            oci_cli = (os.environ.get("MBOT_OCI_CLI")
                       or shutil.which("oci")
                       or os.path.expanduser("~/oci-venv/bin/oci"))
        # 启动校验（S6）：显式配置的 MBOT_OCI_CLI 路径不存在 / 不可执行 /
        # 所在目录全局可写时直接拒绝启动（配置错了早报错，别等到调用才炸）；
        # 默认解析出的路径存在时同样校验可执行性与目录权限，不存在时
        # 暂不报错（CLI 可能后装；真正调用时 subprocess 会报清楚）。
        # Startup validation (S6): an explicitly configured MBOT_OCI_CLI
        # path that is missing / not executable / in a world-writable
        # directory fails fast here; a resolved default path is checked
        # the same way when it exists, and tolerated when absent (the
        # CLI may be installed later; the call itself then fails loudly).
        if os.environ.get("MBOT_OCI_CLI"):
            oci_cli = validate_oci_cli_path(oci_cli)
        elif oci_cli and os.path.exists(oci_cli):
            oci_cli = validate_oci_cli_path(oci_cli)
        self.oci_cli = oci_cli
        self.timeout = timeout
        # proxy: an explicitly passed proxy address; None means resolve on every call (env var MBOT_OCI_PROXY or oci_proxy.json) and take effect immediately after being set. proxy：显式传入的代理地址；None 表示每次调用时自动解析（环境变量 MBOT_OCI_PROXY 或 oci_proxy.json），设置后立即生效。
        self.proxy = proxy
        # SDK service clients cache, keyed by (service, region). SDK 服务
        # 客户端缓存，按（服务，区域）键保存。
        self._sdk_clients = {}
        # Cached Object Storage namespace (per client instance). 对象存储
        # 命名空间缓存（每个客户端实例一份）。
        self._sdk_namespace = None

    def run_raw(self, args, profile=None, region=None, timeout=None):
        """直接跑一条 OCI CLI 命令，返回 subprocess.CompletedProcess。

        args 里不要带 --profile / --region（本方法自动追加）。
        调用前设 SUPPRESS_LABEL_WARNING=True（压掉 OCI CLI 3.x 的警告）。
        配置文件路径经 OCI_CLI_CONFIG_FILE 环境变量传给子进程
        （resolve_oci_config_path() 解析，~/oci_config 优先，
        旧部署回退 ~/.oci/config）。
        代理（环境变量 / oci_proxy.json）只进子进程 env，不改全局环境。
        不解析输出、不抛异常，由调用方自己判断。
        参数先过 _validate_cli_args()（白名单 flag + 值不得以 "-" 开头），
        防用户可控值被当成新 flag 解析（选项注入）。
        """
        checked = _validate_cli_args(args)
        cmd = [self.oci_cli] + list(checked) + [
            "--profile", profile or self.profile,
            "--region", region or self.region,
        ]
        env = dict(os.environ, SUPPRESS_LABEL_WARNING="True")
        env["OCI_CLI_CONFIG_FILE"] = resolve_oci_config_path()
        env.update(proxy_env(self.proxy))
        return subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout or self.timeout, env=env)

    def run(self, args, profile=None, region=None, timeout=None):
        """跑一条 OCI CLI 命令，返回解析后的 JSON（dict 或 list）。

        失败时按错误文本抛分类异常（OutOfCapacityError / RateLimitError /
        QuotaExceededError / AuthError / NotFoundError / OCIError）。
        对外只返回分类文案（不含原始错误细节）；原始错误经脱敏后写日志，
        脱敏后的副本放异常的 raw_output（调用方据此做 LimitExceeded
        之类的关键字判断，不会拿到真实 OCID / IP）。
        空输出返回 None；非 JSON 输出返回原始字符串。
        """
        r = self.run_raw(args, profile=profile, region=region, timeout=timeout)
        if r.returncode != 0:
            err_text = (r.stdout + r.stderr).strip()
            exc_class = classify_error(err_text)
            safe_text = sanitize_error_text(err_text)
            logger.warning("oci %s... 失败：%s",
                           " ".join(str(a) for a in args[:3]), safe_text[:500])
            raise exc_class(
                f"oci {' '.join(str(a) for a in args[:3])}... 失败："
                f"{_classified_message(exc_class)}",
                raw_output=safe_text)
        out = r.stdout.strip()
        if not out:
            return None
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return out

    def run_text(self, args, profile=None, region=None, timeout=None):
        """跑一条命令，返回原始 stdout 文本（配合 --raw-output 使用）。

        失败时同样抛分类异常（对外只给分类文案，原始错误脱敏后进日志）。
        """
        r = self.run_raw(args, profile=profile, region=region, timeout=timeout)
        if r.returncode != 0:
            err_text = (r.stdout + r.stderr).strip()
            exc_class = classify_error(err_text)
            safe_text = sanitize_error_text(err_text)
            logger.warning("oci %s... 失败：%s",
                           " ".join(str(a) for a in args[:3]), safe_text[:500])
            raise exc_class(
                f"oci {' '.join(str(a) for a in args[:3])}... 失败："
                f"{_classified_message(exc_class)}",
                raw_output=safe_text)
        return r.stdout.strip()

    # ---- OCI Python SDK 直调（热路径读接口） ----
    # These read methods call the OCI Python SDK directly (in-process
    # HTTP) instead of spawning an OCI CLI subprocess. Return values are
    # CLI-compatible kebab-case dicts/lists (same shape as cli.run()
    # returns after JSON parsing, minus the {"data": ...} wrapper), so
    # callers only swap cli.run([...]) for cli.sdk_*() and keep the rest
    # of their logic. Write operations still go through run() (CLI).
    # 这些读方法直接调 OCI Python SDK（进程内 HTTP），不再为每次调用
    # 起 OCI CLI 子进程。返回值是与 CLI 兼容的 kebab-case dict/list
    # （与 cli.run() 解析 JSON 后的形状一致，只是不包 {"data": ...}
    # 那层），调用方只需把 cli.run([...]) 换成 cli.sdk_*()，其余逻辑
    # 不动。写操作仍走 run()（CLI）。

    def _sdk_config_dict(self, region=None):
        """Build an SDK config dict from the same config file + profile.

        Uses resolve_oci_config_path() (the same file the CLI subprocess
        reads) and overrides region with the caller's region, matching
        the --region the CLI path passes.
        """
        sdk = _load_sdk()
        cfg = sdk.config.from_file(
            file_location=resolve_oci_config_path(),
            profile_name=self.profile)
        cfg["region"] = region or self.region
        return cfg

    def _sdk_service_client(self, service, region=None):
        """Return a cached SDK service client.

        service: 'compute' / 'blockstorage' / 'object_storage' /
        'virtual_network' / 'identity' / 'email' / 'limits'.
        The client is built once per (service, region); the private key
        is read by the SDK signer at construction, so caching avoids
        re-reading it on every call. The proxy (explicit self.proxy, else
        MBOT_OCI_PROXY / oci_proxy.json) is re-applied on every use so a
        changed proxy takes effect without a restart; with no proxy
        configured the session's proxies are cleared, letting requests
        fall back to environment proxies (same as the CLI subprocess
        inheriting os.environ).
        """
        sdk = _load_sdk()
        key = (service, region or self.region)
        client = self._sdk_clients.get(key)
        if client is None:
            cfg = self._sdk_config_dict(region)
            if service == "compute":
                client = sdk.core.ComputeClient(cfg)
            elif service == "blockstorage":
                client = sdk.core.BlockstorageClient(cfg)
            elif service == "object_storage":
                client = sdk.object_storage.ObjectStorageClient(cfg)
            elif service == "virtual_network":
                client = sdk.core.VirtualNetworkClient(cfg)
            elif service == "identity":
                client = sdk.identity.IdentityClient(cfg)
            elif service == "email":
                client = sdk.email.EmailClient(cfg)
            elif service == "limits":
                client = sdk.limits.LimitsClient(cfg)
            else:
                raise ValueError(f"未知的 SDK 服务：{service}")
            self._sdk_clients[key] = client
        proxy = self.proxy if self.proxy is not None else get_oci_proxy()
        if proxy:
            client.base_client.session.proxies = {"http": proxy,
                                                  "https": proxy}
        else:
            client.base_client.session.proxies = {}
        return client

    def _sdk_wrap(self, operation, thunk):
        """Run an SDK call, mapping SDK exceptions to our classes.

        ServiceError -> classify_error on "code message status" text
        (same mapping as the CLI path, so callers see the same
        OutOfCapacityError / RateLimitError / QuotaExceededError /
        AuthError / NotFoundError); config errors -> AuthError;
        network errors -> OCIError.
        """
        sdk = _load_sdk()
        try:
            return thunk()
        except sdk.exceptions.ServiceError as exc:
            code = exc.code or ""
            msg = exc.message or ""
            status = str(exc.status) if exc.status is not None else ""
            text = " ".join(p for p in (code, msg, status) if p)
            exc_class = classify_error(text)
            safe_text = sanitize_error_text(text)
            logger.warning("oci %s 失败：%s", operation, safe_text[:500])
            raise exc_class(f"oci {operation} 失败："
                            f"{_classified_message(exc_class)}",
                            raw_output=safe_text)
        except (sdk.exceptions.InvalidConfig,
                sdk.exceptions.ProfileNotFound,
                sdk.exceptions.ConfigFileNotFound,
                sdk.exceptions.InvalidPrivateKey,
                sdk.exceptions.InvalidKeyFilePath) as exc:
            raise AuthError(f"oci {operation} 失败："
                            f"{_classified_message(AuthError)}",
                            raw_output=sanitize_error_text(str(exc)))
        except (sdk.exceptions.RequestException,
                sdk.exceptions.ConnectTimeout) as exc:
            raise OCIError(f"oci {operation} 失败："
                           f"{_classified_message(OCIError)}",
                           raw_output=sanitize_error_text(str(exc)))

    def _sdk_paginate(self, operation, list_fn, *args, **kwargs):
        """List-all-pages helper (matches CLI list-all behavior).

        Returns the aggregated list of SDK model objects.
        """
        sdk = _load_sdk()
        return self._sdk_wrap(
            operation,
            lambda: sdk.pagination.list_call_get_all_results(
                list_fn, *args, **kwargs).data)

    def sdk_list_instances(self, compartment_id, region=None,
                           display_name=None):
        """列出 compartment 下的实例（SDK 直调）。

        返回 CLI 兼容的 dict 列表（kebab-case，不包 {"data": ...}）。
        display_name 传了则按显示名服务端过滤（抢机防重复建用）。
        """
        client = self._sdk_service_client("compute", region)
        kwargs = {}
        if display_name:
            kwargs["display_name"] = display_name
        items = self._sdk_paginate("compute instance list",
                                   client.list_instances, compartment_id,
                                   **kwargs)
        return [_model_to_dict(item) for item in items]

    def sdk_get_instance(self, instance_id, region=None):
        """查单个实例详情（SDK 直调），返回 CLI 兼容的 dict。"""
        client = self._sdk_service_client("compute", region)
        resp = self._sdk_wrap("compute instance get",
                              lambda: client.get_instance(instance_id))
        return _model_to_dict(resp.data)

    def sdk_get_resource_availability(self, service_name, limit_name,
                                      compartment_id, availability_domain,
                                      region=None):
        """查某项服务配额的可用/已用量（Limits API 直调）。

        返回 {"available": X, "used": Y}（小数配额时为 float）。
        用途：抢机遇到 LimitExceeded 时核实配额是否真用完——OCI 侧
        配额计数偶有同步延迟（2026-11-28 新加坡 E2 实测：launch 报
        standard-e2-micro-core-count 超限，但 Limits API 当时显示
        available=2、used=0），一次误报不应直接停掉整轮抢机。
        """
        client = self._sdk_service_client("limits", region)
        resp = self._sdk_wrap(
            "limits resource-availability get",
            lambda: client.get_resource_availability(
                service_name, limit_name, compartment_id,
                availability_domain=availability_domain))
        return {"available": resp.data.available, "used": resp.data.used}

    def sdk_get_image(self, image_id, region=None):
        """查单个镜像详情（SDK 直调），返回 CLI 兼容的 dict。"""
        client = self._sdk_service_client("compute", region)
        resp = self._sdk_wrap("compute image get",
                              lambda: client.get_image(image_id))
        return _model_to_dict(resp.data)

    def sdk_list_images(self, compartment_id, operating_system=None,
                        operating_system_version=None, region=None):
        """列出 compartment 下的系统镜像（SDK 直调），按创建时间倒序。

        返回 CLI 兼容的 dict 列表（kebab-case）。operating_system /
        operating_system_version 传了才进过滤（如 "Canonical Ubuntu" /
        "24.04"）；不传列全部。调用方按 display-name 推断架构
        （见 oci/instance.image_arch_from_name），取每架构最新的一条。
        """
        client = self._sdk_service_client("compute", region)
        kwargs = {"sort_by": "TIMECREATED", "sort_order": "DESC"}
        if operating_system:
            kwargs["operating_system"] = operating_system
        if operating_system_version:
            kwargs["operating_system_version"] = operating_system_version
        items = self._sdk_paginate("compute image list",
                                   client.list_images,
                                   compartment_id, **kwargs)
        return [_model_to_dict(item) for item in items]

    def sdk_list_boot_volumes(self, compartment_id, region=None):
        """列出 compartment 下的启动盘（SDK 直调）。"""
        client = self._sdk_service_client("blockstorage", region)
        # 注意：BlockstorageClient.list_boot_volumes 只有 **kwargs 签名，
        # compartment_id 必须用关键字传，位置传会报 takes 1 positional argument。
        items = self._sdk_paginate("bv boot-volume list",
                                   client.list_boot_volumes,
                                   compartment_id=compartment_id)
        return [_model_to_dict(item) for item in items]

    def sdk_get_boot_volume(self, boot_volume_id, region=None):
        """查单个启动盘详情（SDK 直调），返回 CLI 兼容的 dict。"""
        client = self._sdk_service_client("blockstorage", region)
        resp = self._sdk_wrap("bv boot-volume get",
                              lambda: client.get_boot_volume(
                                  boot_volume_id))
        return _model_to_dict(resp.data)

    def sdk_list_volumes(self, compartment_id, region=None):
        """列出 compartment 下的块存储卷（SDK 直调）。"""
        client = self._sdk_service_client("blockstorage", region)
        # 同 list_boot_volumes：BlockstorageClient.list_volumes 只有 **kwargs 签名。
        items = self._sdk_paginate("bv volume list",
                                   client.list_volumes,
                                   compartment_id=compartment_id)
        return [_model_to_dict(item) for item in items]

    def sdk_list_boot_volume_attachments(self, compartment_id,
                                         availability_domain, region=None):
        """列出启动盘挂载关系（SDK 直调）。

        注意：SDK 方法的真实签名是
        list_boot_volume_attachments(availability_domain,
        compartment_id)，可用域在前、compartment 在后，与本方法的
        参数顺序相反——这里用关键字传参，绝不能按本方法顺序位置传
        （第 2 轮曾按 (compartment_id, availability_domain) 位置传，
        导致可用域拿到租户 OCID、线上孤儿盘查询报 400，mock 测试拦不住）。
        """
        client = self._sdk_service_client("compute", region)
        items = self._sdk_paginate(
            "compute boot-volume-attachment list",
            client.list_boot_volume_attachments,
            availability_domain=availability_domain,
            compartment_id=compartment_id)
        return [_model_to_dict(item) for item in items]

    def sdk_list_boot_volume_backups(self, compartment_id,
                                     boot_volume_id=None, region=None):
        """列出启动卷备份（SDK 直调），按创建时间升序。"""
        client = self._sdk_service_client("blockstorage", region)
        kwargs = {"sort_by": "TIMECREATED", "sort_order": "ASC"}
        if boot_volume_id:
            kwargs["boot_volume_id"] = boot_volume_id
        items = self._sdk_paginate("bv boot-volume-backup list",
                                   client.list_boot_volume_backups,
                                   compartment_id, **kwargs)
        return [_model_to_dict(item) for item in items]

    def sdk_get_boot_volume_backup(self, backup_id, region=None):
        """查单个启动卷备份详情（SDK 直调），返回 CLI 兼容的 dict。"""
        client = self._sdk_service_client("blockstorage", region)
        resp = self._sdk_wrap(
            "bv boot-volume-backup get",
            lambda: client.get_boot_volume_backup(backup_id))
        return _model_to_dict(resp.data)

    def sdk_get_namespace(self, region=None):
        """查当前租户的对象存储命名空间（SDK 直调），返回字符串。"""
        if self._sdk_namespace is not None:
            return self._sdk_namespace
        client = self._sdk_service_client("object_storage", region)
        resp = self._sdk_wrap("os ns get",
                              lambda: client.get_namespace())
        self._sdk_namespace = resp.data
        return self._sdk_namespace

    def sdk_list_buckets(self, compartment_id, namespace, region=None):
        """列出 compartment 下的 Bucket（SDK 直调）。"""
        client = self._sdk_service_client("object_storage", region)
        items = self._sdk_paginate("os bucket list",
                                   client.list_buckets, namespace,
                                   compartment_id)
        return [_model_to_dict(item) for item in items]

    def sdk_list_objects(self, namespace, bucket_name, region=None):
        """列出某 Bucket 下的对象（SDK 直调）。

        注意：分页助手的 list_objects 返回是 ListObjects 模型，
        对象列表在 .data.objects 里。
        """
        client = self._sdk_service_client("object_storage", region)
        sdk = _load_sdk()
        resp = self._sdk_wrap(
            "os object list",
            lambda: sdk.pagination.list_call_get_all_results(
                client.list_objects, namespace, bucket_name))
        return [_model_to_dict(item) for item in resp.data.objects]

    # ---- 第 3 轮：网络 / 控制台 / IAM / 邮件读接口（SDK 直调） ----
    # The SDK has no list_vnics method (the CLI's `compute instance
    # list-vnics` is a composite: list vnic attachments, then get each
    # vnic). sdk_list_vnics reproduces that composite in-process.
    # SDK 里没有 list_vnics 方法（CLI 的 compute instance list-vnics
    # 是组合操作：先列 VNIC 挂载关系，再逐个查 VNIC 详情）。
    # sdk_list_vnics 在进程内复现这个组合。

    def sdk_list_vnic_attachments(self, compartment_id, instance_id=None,
                                  region=None):
        """列出 VNIC 挂载关系（SDK 直调），可按实例过滤。"""
        client = self._sdk_service_client("compute", region)
        kwargs = {}
        if instance_id:
            kwargs["instance_id"] = instance_id
        items = self._sdk_paginate("compute vnic-attachment list",
                                   client.list_vnic_attachments,
                                   compartment_id, **kwargs)
        return [_model_to_dict(item) for item in items]

    def sdk_get_vnic(self, vnic_id, region=None):
        """查单个 VNIC 详情（SDK 直调），返回 CLI 兼容的 dict。"""
        client = self._sdk_service_client("virtual_network", region)
        resp = self._sdk_wrap("network vnic get",
                              lambda: client.get_vnic(vnic_id))
        return _model_to_dict(resp.data)

    def sdk_list_vnics(self, instance_id, compartment_id=None,
                       region=None):
        """列出实例的 VNIC（SDK 直调，复现 CLI list-vnics 的组合）。

        返回 CLI 兼容的 VNIC dict 列表（kebab-case，不包 {"data": ...}）。
        compartment_id 不传时先查实例详情取它的 compartment-id
        （挂载关系列表必须带 compartment）。
        """
        if compartment_id is None:
            instance = self.sdk_get_instance(instance_id, region=region)
            compartment_id = instance.get("compartment-id")
        attachments = self.sdk_list_vnic_attachments(
            compartment_id, instance_id=instance_id, region=region)
        vnics = []
        for att in attachments:
            vnic_id = att.get("vnic-id")
            if vnic_id:
                vnics.append(self.sdk_get_vnic(vnic_id, region=region))
        return vnics

    def sdk_list_public_ips(self, compartment_id, availability_domain=None,
                            region=None):
        """列公网 IP（SDK 直调）。

        注意：SDK 方法的真实签名是
        list_public_ips(scope, compartment_id, ...)，scope 在前且是
        必填位置参数；可用域是关键字参数。可用域不传时用 REGION 作用域
        （只返回区域级保留 IP）；传了用 AVAILABILITY_DOMAIN 作用域
        （含该可用域的临时 IP），与 CLI --scope 的行为一致。
        """
        client = self._sdk_service_client("virtual_network", region)
        if availability_domain:
            scope = "AVAILABILITY_DOMAIN"
            kwargs = {"availability_domain": availability_domain}
        else:
            scope = "REGION"
            kwargs = {}
        items = self._sdk_paginate("network public-ip list",
                                   client.list_public_ips,
                                   scope, compartment_id, **kwargs)
        return [_model_to_dict(item) for item in items]

    def sdk_list_ipv6s(self, vnic_id, region=None):
        """列出某 VNIC 上的 IPv6（SDK 直调）。

        注意：VirtualNetworkClient.list_ipv6s 只有 **kwargs 签名，
        vnic_id 必须用关键字传。
        """
        client = self._sdk_service_client("virtual_network", region)
        items = self._sdk_paginate("network ipv6 list",
                                   client.list_ipv6s, vnic_id=vnic_id)
        return [_model_to_dict(item) for item in items]

    def sdk_list_private_ips(self, vnic_id, region=None):
        """列出某 VNIC 的内网 IP（SDK 直调）。

        注意：同 list_ipv6s，list_private_ips 只有 **kwargs 签名，
        vnic_id 必须用关键字传。
        """
        client = self._sdk_service_client("virtual_network", region)
        items = self._sdk_paginate("network private-ip list",
                                   client.list_private_ips, vnic_id=vnic_id)
        return [_model_to_dict(item) for item in items]

    def sdk_get_vcn(self, vcn_id, region=None):
        """查单个 VCN 详情（SDK 直调），返回 CLI 兼容的 dict。"""
        client = self._sdk_service_client("virtual_network", region)
        resp = self._sdk_wrap("network vcn get",
                              lambda: client.get_vcn(vcn_id))
        return _model_to_dict(resp.data)

    def sdk_get_subnet(self, subnet_id, region=None):
        """查单个子网详情（SDK 直调），返回 CLI 兼容的 dict。"""
        client = self._sdk_service_client("virtual_network", region)
        resp = self._sdk_wrap("network subnet get",
                              lambda: client.get_subnet(subnet_id))
        return _model_to_dict(resp.data)

    def sdk_get_route_table(self, rt_id, region=None):
        """查单个路由表详情（SDK 直调），返回 CLI 兼容的 dict。"""
        client = self._sdk_service_client("virtual_network", region)
        resp = self._sdk_wrap("network route-table get",
                              lambda: client.get_route_table(rt_id))
        return _model_to_dict(resp.data)

    def sdk_list_subnets(self, compartment_id, vcn_id=None, region=None):
        """列出 compartment 下的子网（SDK 直调），可按 VCN 过滤。

        返回 CLI 兼容的 dict 列表。vcn_id 传了只返回该 VCN 的子网
        （取子网已占用的 IPv6 /64 时用）。
        """
        client = self._sdk_service_client("virtual_network", region)
        kwargs = {}
        if vcn_id:
            kwargs["vcn_id"] = vcn_id
        items = self._sdk_paginate("network subnet list",
                                   client.list_subnets,
                                   compartment_id, **kwargs)
        return [_model_to_dict(item) for item in items]

    def sdk_list_availability_domains(self, compartment_id, region=None):
        """列出租户在该区域的可用域（SDK 直调，identity 服务）。

        返回 CLI 兼容的 dict 列表（kebab-case），每项含 "name"
        （如 "xxxx:US-SANJOSE-1-AD-1"）。新账号自动识别部署值时用：
        无子网可选时取第一个可用域。
        """
        client = self._sdk_service_client("identity", region)
        items = self._sdk_paginate(
            "iam availability-domain list",
            client.list_availability_domains, compartment_id)
        return [_model_to_dict(item) for item in items]

    def sdk_list_internet_gateways(self, compartment_id, vcn_id=None,
                                   region=None):
        """列出 compartment 下的 Internet Gateway（SDK 直调），可按 VCN 过滤。

        返回 CLI 兼容的 dict 列表。
        """
        client = self._sdk_service_client("virtual_network", region)
        kwargs = {}
        if vcn_id:
            kwargs["vcn_id"] = vcn_id
        items = self._sdk_paginate("network internet-gateway list",
                                   client.list_internet_gateways,
                                   compartment_id, **kwargs)
        return [_model_to_dict(item) for item in items]

    def sdk_add_ipv6_vcn_cidr(self, vcn_id, region=None):
        """给 VCN 加一个 Oracle 分配的 GUA IPv6 /56（SDK 直调）。

        写操作：VCN 的 IPv6 前缀一经添加不可删除、不可修改，调用方
        应在用户开启 IPv6 后才调用。add 操作本身无返回体，成功后
        重新查 VCN，返回含新 /56 的 VCN 详情 dict。
        """
        sdk = _load_sdk()
        client = self._sdk_service_client("virtual_network", region)
        details = sdk.core.models.AddVcnIpv6CidrDetails(
            is_oracle_gua_allocation_enabled=True)
        self._sdk_wrap(
            "network vcn add-ipv6-cidr",
            lambda: client.add_ipv6_vcn_cidr(
                vcn_id, add_vcn_ipv6_cidr_details=details))
        return self.sdk_get_vcn(vcn_id, region=region)

    def sdk_add_ipv6_subnet_cidr(self, subnet_id, ipv6_cidr_block,
                                 region=None):
        """给子网加一个 IPv6 /64（SDK 直调）。

        写操作：ipv6_cidr_block 必须是所属 VCN 的 /56 里未被占用的
        /64。add 操作本身无返回体，成功后重新查子网，返回子网详情 dict。
        """
        sdk = _load_sdk()
        client = self._sdk_service_client("virtual_network", region)
        details = sdk.core.models.AddSubnetIpv6CidrDetails(
            ipv6_cidr_block=ipv6_cidr_block)
        self._sdk_wrap(
            "network subnet add-ipv6-cidr",
            lambda: client.add_ipv6_subnet_cidr(
                subnet_id,
                add_subnet_ipv6_cidr_details=details))
        return self.sdk_get_subnet(subnet_id, region=region)

    def sdk_update_route_table(self, rt_id, route_rules, region=None):
        """全量替换路由表的路由规则（SDK 直调），返回更新后的路由表 dict。

        写操作：route_rules 是 CLI 兼容的规则 dict 列表（kebab-case，
        与 sdk_get_route_table 返回的 "route-rules" 项同形），本方法
        在内部转成 SDK RouteRule 模型；调用方应先读出现有规则再追加，
        不要丢掉原有规则。
        """
        sdk = _load_sdk()
        client = self._sdk_service_client("virtual_network", region)
        models = sdk.core.models
        rules = []
        for rule in route_rules or []:
            kwargs = {}
            for key, value in (rule or {}).items():
                field = key.replace("-", "_")
                if value is not None and field in (
                        "destination", "destination_type",
                        "network_entity_id", "route_type", "description",
                        "cidr_block"):
                    kwargs[field] = value
            rules.append(models.RouteRule(**kwargs))
        details = models.UpdateRouteTableDetails(route_rules=rules)
        resp = self._sdk_wrap(
            "network route-table update",
            lambda: client.update_route_table(rt_id, details))
        return _model_to_dict(resp.data)

    def sdk_create_internet_gateway(self, compartment_id, vcn_id,
                                    display_name=None, region=None):
        """在 VCN 里创建一个 Internet Gateway（SDK 直调）。

        写操作：默认启用。返回新 IGW 的详情 dict。
        """
        sdk = _load_sdk()
        client = self._sdk_service_client("virtual_network", region)
        details = sdk.core.models.CreateInternetGatewayDetails(
            compartment_id=compartment_id, vcn_id=vcn_id,
            is_enabled=True,
            display_name=display_name or "igw-ipv6")
        resp = self._sdk_wrap(
            "network internet-gateway create",
            lambda: client.create_internet_gateway(details))
        return _model_to_dict(resp.data)

    def sdk_list_vcns(self, compartment_id, region=None):
        """列出 compartment 下的 VCN（SDK 直调），返回 CLI 兼容 dict 列表。"""
        client = self._sdk_service_client("virtual_network", region)
        items = self._sdk_paginate("network vcn list",
                                   client.list_vcns, compartment_id)
        return [_model_to_dict(item) for item in items]

    def sdk_create_vcn(self, compartment_id, cidr_block="10.0.0.0/16",
                       display_name="mbot-vcn", dns_label="mbotvcn",
                       region=None):
        """创建一个 VCN（SDK 直调），返回详情 dict。

        写操作：OCI 会同时生成默认路由表 / 默认安全列表 / 默认 DHCP
        选项，详情里的 default-route-table-id /
        default-security-list-id 即三者（前两者）OCID。
        """
        sdk = _load_sdk()
        client = self._sdk_service_client("virtual_network", region)
        details = sdk.core.models.CreateVcnDetails(
            compartment_id=compartment_id, cidr_block=cidr_block,
            display_name=display_name, dns_label=dns_label)
        resp = self._sdk_wrap(
            "network vcn create",
            lambda: client.create_vcn(details))
        return _model_to_dict(resp.data)

    def sdk_create_subnet(self, compartment_id, vcn_id,
                          cidr_block="10.0.0.0/24",
                          display_name="mbot-public-subnet",
                          dns_label="mbotpub", route_table_id=None,
                          security_list_ids=None, region=None):
        """在 VCN 里创建一个区域级公有子网（SDK 直调），返回详情 dict。

        写操作：不绑可用域（区域级子网，任一 AD 都能开机）、
        prohibit_public_ip_on_vnic=False（允许公网 IP）。
        """
        sdk = _load_sdk()
        client = self._sdk_service_client("virtual_network", region)
        details = sdk.core.models.CreateSubnetDetails(
            compartment_id=compartment_id, vcn_id=vcn_id,
            cidr_block=cidr_block, display_name=display_name,
            dns_label=dns_label, route_table_id=route_table_id,
            security_list_ids=list(security_list_ids or []),
            prohibit_public_ip_on_vnic=False)
        resp = self._sdk_wrap(
            "network subnet create",
            lambda: client.create_subnet(details))
        return _model_to_dict(resp.data)

    def sdk_get_security_list(self, security_list_id, region=None):
        """查单个安全列表详情（SDK 直调），返回 CLI 兼容 dict。"""
        client = self._sdk_service_client("virtual_network", region)
        resp = self._sdk_wrap(
            "network security-list get",
            lambda: client.get_security_list(security_list_id))
        return _model_to_dict(resp.data)

    def sdk_update_security_list(self, security_list_id, ingress_rules,
                                 egress_rules, region=None):
        """全量替换安全列表的入站/出站规则（SDK 直调），返回更新后 dict。

        写操作：规则是 CLI 兼容 dict 列表（kebab-case，与
        sdk_get_security_list 返回的 ingress-security-rules /
        egress-security-rules 项同形）；调用方应先读出现有规则再追加，
        不要丢掉原有规则。
        """
        sdk = _load_sdk()
        client = self._sdk_service_client("virtual_network", region)
        models = sdk.core.models

        def _port_range(opts):
            rng = (opts or {}).get("destination-port-range") or {}
            if rng.get("min") is None and rng.get("max") is None:
                return None
            return models.PortRange(min=rng.get("min"),
                                    max=rng.get("max"))

        def _ingress(rule):
            kwargs = {}
            for key in ("source", "protocol", "description"):
                if rule.get(key) is not None:
                    kwargs[key] = rule[key]
            if rule.get("is-stateless") is not None:
                kwargs["is_stateless"] = rule["is-stateless"]
            if rule.get("source-type") is not None:
                kwargs["source_type"] = rule["source-type"]
            tcp = _port_range(rule.get("tcp-options"))
            if tcp is not None:
                kwargs["tcp_options"] = models.TcpOptions(
                    destination_port_range=tcp)
            udp = _port_range(rule.get("udp-options"))
            if udp is not None:
                kwargs["udp_options"] = models.UdpOptions(
                    destination_port_range=udp)
            icmp = rule.get("icmp-options") or {}
            if icmp:
                kwargs["icmp_options"] = models.IcmpOptions(
                    type=icmp.get("type"), code=icmp.get("code"))
            return models.IngressSecurityRule(**kwargs)

        def _egress(rule):
            kwargs = {}
            for key in ("destination", "protocol", "description"):
                if rule.get(key) is not None:
                    kwargs[key] = rule[key]
            if rule.get("is-stateless") is not None:
                kwargs["is_stateless"] = rule["is-stateless"]
            if rule.get("destination-type") is not None:
                kwargs["destination_type"] = rule["destination-type"]
            tcp = _port_range(rule.get("tcp-options"))
            if tcp is not None:
                kwargs["tcp_options"] = models.TcpOptions(
                    destination_port_range=tcp)
            udp = _port_range(rule.get("udp-options"))
            if udp is not None:
                kwargs["udp_options"] = models.UdpOptions(
                    destination_port_range=udp)
            icmp = rule.get("icmp-options") or {}
            if icmp:
                kwargs["icmp_options"] = models.IcmpOptions(
                    type=icmp.get("type"), code=icmp.get("code"))
            return models.EgressSecurityRule(**kwargs)

        details = models.UpdateSecurityListDetails(
            ingress_security_rules=[_ingress(r)
                                    for r in (ingress_rules or [])],
            egress_security_rules=[_egress(r)
                                   for r in (egress_rules or [])])
        resp = self._sdk_wrap(
            "network security-list update",
            lambda: client.update_security_list(
                security_list_id, details))
        return _model_to_dict(resp.data)

    def sdk_list_instance_console_connections(
            self, compartment_id, instance_id=None, region=None):
        """列出串行控制台连接（SDK 直调），可按实例过滤。"""
        client = self._sdk_service_client("compute", region)
        kwargs = {}
        if instance_id:
            kwargs["instance_id"] = instance_id
        items = self._sdk_paginate(
            "compute instance-console-connection list",
            client.list_instance_console_connections,
            compartment_id, **kwargs)
        return [_model_to_dict(item) for item in items]

    def sdk_get_instance_console_connection(self, connection_id,
                                            region=None):
        """查单个串行控制台连接详情（SDK 直调），返回 CLI 兼容的 dict。"""
        client = self._sdk_service_client("compute", region)
        resp = self._sdk_wrap(
            "compute instance-console-connection get",
            lambda: client.get_instance_console_connection(connection_id))
        return _model_to_dict(resp.data)

    def sdk_list_group_users(self, compartment_id, group_id, region=None):
        """列出某 IAM 组里的用户（SDK 直调）。

        返回组员关系列表（每项是 kebab-case 字典，user-id 才是用户
        OCID，id 是成员关系本身的 OCID）。

        注意：OCI SDK 的 IdentityClient 没有 list_users_in_group
        这个方法（v2.14.2 前的代码调的就是它，删用户时直接报
        AttributeError）；正确接口是 list_user_group_memberships，
        按 group_id 过滤。
        """
        client = self._sdk_service_client("identity", region)
        items = self._sdk_paginate("iam group user list",
                                   client.list_user_group_memberships,
                                   compartment_id, group_id=group_id)
        return [_model_to_dict(item) for item in items]

    def sdk_list_groups(self, compartment_id, region=None):
        """列出 compartment 下的 IAM 组（SDK 直调）。"""
        client = self._sdk_service_client("identity", region)
        items = self._sdk_paginate("iam group list",
                                   client.list_groups, compartment_id)
        return [_model_to_dict(item) for item in items]

    def sdk_list_api_keys(self, user_id, region=None):
        """列出某用户的 API 密钥（SDK 直调）。"""
        client = self._sdk_service_client("identity", region)
        items = self._sdk_paginate("iam user api-key list",
                                   client.list_api_keys, user_id)
        return [_model_to_dict(item) for item in items]

    def sdk_list_users(self, compartment_id, region=None):
        """列出租户下的 IAM 用户（SDK 直调）。"""
        client = self._sdk_service_client("identity", region)
        items = self._sdk_paginate("iam user list",
                                   client.list_users, compartment_id)
        return [_model_to_dict(item) for item in items]

    def sdk_list_senders(self, compartment_id, region=None):
        """列出 Email Delivery 已批准发件人（SDK 直调）。"""
        client = self._sdk_service_client("email", region)
        items = self._sdk_paginate("email sender list",
                                   client.list_senders, compartment_id)
        return [_model_to_dict(item) for item in items]

    def sdk_list_email_domains(self, compartment_id, region=None):
        """列出 Email Delivery 已批准发件人域名（SDK 直调）。"""
        client = self._sdk_service_client("email", region)
        items = self._sdk_paginate("email domain list",
                                   client.list_email_domains,
                                   compartment_id)
        return [_model_to_dict(item) for item in items]

    def sdk_get_email_domain(self, email_domain_id, region=None):
        """查单个 Email Delivery 发件人域名详情（SDK 直调）。"""
        client = self._sdk_service_client("email", region)
        resp = self._sdk_wrap(
            "email domain get",
            lambda: client.get_email_domain(email_domain_id))
        return _model_to_dict(resp.data)

    def sdk_create_email_domain(self, compartment_id, name,
                                description=None, region=None):
        """创建一个 Email Delivery 发件人域名（SDK 直调）。

        写操作：调用方只在用户明确要求时调用。返回新域名详情 dict。
        """
        sdk = _load_sdk()
        client = self._sdk_service_client("email", region)
        details = sdk.email.models.CreateEmailDomainDetails(
            compartment_id=compartment_id, name=name,
            description=description)
        resp = self._sdk_wrap(
            "email domain create",
            lambda: client.create_email_domain(details))
        return _model_to_dict(resp.data)

    def sdk_delete_email_domain(self, email_domain_id, region=None):
        """删除一个 Email Delivery 发件人域名（SDK 直调）。"""
        client = self._sdk_service_client("email", region)
        self._sdk_wrap(
            "email domain delete",
            lambda: client.delete_email_domain(email_domain_id))

    def sdk_list_dkims(self, email_domain_id, region=None):
        """列出某发件人域名下的 DKIM（SDK 直调）。"""
        client = self._sdk_service_client("email", region)
        items = self._sdk_paginate("email dkim list",
                                   client.list_dkims, email_domain_id)
        return [_model_to_dict(item) for item in items]

    def sdk_get_dkim(self, dkim_id, region=None):
        """查单个 DKIM 详情（SDK 直调）。"""
        client = self._sdk_service_client("email", region)
        resp = self._sdk_wrap(
            "email dkim get",
            lambda: client.get_dkim(dkim_id))
        return _model_to_dict(resp.data)

    def sdk_create_dkim(self, email_domain_id, name, region=None):
        """给某发件人域名创建一个 DKIM（SDK 直调）。

        写操作：调用方只在用户明确要求时调用。name 是 DKIM 选择器
        （selector）；不传时由 OCI 生成。返回新 DKIM 详情 dict。
        """
        sdk = _load_sdk()
        client = self._sdk_service_client("email", region)
        details = sdk.email.models.CreateDkimDetails(
            email_domain_id=email_domain_id, name=name)
        resp = self._sdk_wrap(
            "email dkim create",
            lambda: client.create_dkim(details))
        return _model_to_dict(resp.data)

    def sdk_delete_dkim(self, dkim_id, region=None):
        """删除一个 DKIM（SDK 直调）。"""
        client = self._sdk_service_client("email", region)
        self._sdk_wrap(
            "email dkim delete",
            lambda: client.delete_dkim(dkim_id))
