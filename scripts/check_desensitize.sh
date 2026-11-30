#!/bin/bash
# 推送前脱敏扫描 / Pre-push desensitization scan (S6 安全修复)。
#
# 用法 / Usage:
#   bash scripts/check_desensitize.sh [path ...]
#   不带参数时扫仓库根目录（脚本所在目录的上一级）；也可以直接扫
#   推送 staging 树：bash scripts/check_desensitize.sh ~/workspace/rbot-clone-public
#   发现命中时打印 文件:行号:命中内容 并以非零退出码退出 —— 推送前必须
#   清掉命中项（改写为占位符，如 203.0.113.x / ocid1...xxxxxxxx / <已脱敏>），
#   再重新扫描通过后才能推 GitHub。
#   bash scripts/check_desensitize.sh --git-history [path ...]
#   另扫 git 历史（git log --all -p）：已删的凭据也算泄露。默认不扫
#   历史（历史里可能有已脱敏的旧提交，扫了会一直报）；打 tag / 大版本
#   推送前手动跑一次 --git-history 确认历史干净。
#
# 命中规则（正则）：
#   - OCID：ocid1.<type>.<...20+ 字符>，且最后一段 >=32 位小写字母数字、
#     不含 demo/test/example/xxxx/custom/fake 等夹具标记词、不含 xxxxxxxx
#     占位符（演示数据里的 demoinstance0001、testxxxx 这类短夹具不算）
#   - 公网 IPv4：排除 RFC1918 内网、127/8 回环、169.254/16 链路本地、
#     文档网段 192.0.2/24、198.51.100/24、203.0.113/24（占位符）、
#     Cloudflare 公开边缘网段（官方公布的基础设施 IP，非用户服务器）、
#     0.0.0.0、255.255.255.255，以及 8.8.8.8 / 1.1.1.1 这类公开 DNS 示例
#   - 邮箱：排除 example.com / noemail@example.com 这类占位符域名、
#     openssh.com（SSH 密钥注释）与 .test/.invalid/.localhost 等假 TLD
#   - 私钥头：-----BEGIN ... PRIVATE KEY-----，且其后 5 行内有 >=2 行
#     >=40 字符的 base64 体（测试夹具只有一行短 base64，不算）
#   - API 密钥指纹：aa:bb:cc:... 形式的 16 组十六进制冒号串（aa:bb 占位符不算）
#   - Telegram Bot Token：<8-10 位数字>:<35 位字符>（BotFather 格式），
#     Token 部分含 demo/test/fake/xxxx 等夹具标记词或全同字符的不算
#   - Cloudflare Global Key：37 位十六进制（全同字符的占位串不算）
#   - Bark Key：设备 Key（22 位字母数字）与加密 Key（32 位十六进制），
#     只在 bark 上下文里才判（同行含 bark + key/token）：裸 22 位串与
#     32 位 hex 在代码里太常见（随机 ID、MD5），不限上下文会误报
# 另外直接拦截凭据文件名（*.pem、*.key、oci_config、M_bot_config.conf、
# .rbot-clone.env、.rbot-clone-admin-password），这些文件绝不能进仓库。
# 扫描跳过：.git、.venv、venv、__pycache__、*.pyc、*.db、图片与二进制文件。
# 注意 screenshots 目录只跳过图片扩展名、不跳过整个目录（L4：以前整个
# 目录跳过，其下的文本文件也漏扫）。
set -uo pipefail

GIT_HISTORY=0
if [ "${1:-}" = "--git-history" ]; then
    GIT_HISTORY=1
    shift
fi

ROOT="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
if [ "$#" -gt 1 ]; then
    ROOTS=("$@")
else
    ROOTS=("$ROOT")
fi

MBOT_SCAN_GIT_HISTORY="$GIT_HISTORY" python3 - "${ROOTS[@]}" <<'PYEOF'
import ipaddress
import os
import re
import sys

OCID_RE = re.compile(r"ocid1\.[A-Za-z0-9]+\.[A-Za-z0-9._-]{10,}")
# OCID 后缀里的标记词：演示/测试夹具一律含这些词或全是占位符。
OCID_FAKE_WORDS = ("demo", "test", "example", "xxxx", "custom", "fake",
                   "sample", "placeholder", "going")
IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
EMAIL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# 邮箱本地部分必须以字母数字开头（M-6，v2.29.2）：以前本地部分
# 允许以 + 开头，--git-history 的 diff 行 "+@router.post(...)"
# 里 "+" 被当成本地部分、"router.post" 被当成域名，装饰器行全被
# 报成邮箱（数百行噪声，埋掉了真实命中）。
# 邮箱占位域名 / 非真实收件域名。
EMAIL_FAKE_DOMAINS = ("example.com", "example.org", "example.net",
                      "openssh.com")
EMAIL_FAKE_TLDS = ("example", "test", "invalid", "localhost", "suffix")
KEY_RE = re.compile(r"-----BEGIN (?:[A-Z ]*)?PRIVATE KEY-----")
B64_BODY_RE = re.compile(r"^[A-Za-z0-9+/=]{40,}$")
FP_RE = re.compile(r"\b(?:[0-9a-fA-F]{2}:){15}[0-9a-fA-F]{2}\b")
# Telegram Bot Token：<8-10 位数字>:<35 位字符>（BotFather 发的格式）。
TG_TOKEN_RE = re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b")
# Cloudflare Global API Key：37 位十六进制。
CF_KEY_RE = re.compile(r"\b[0-9a-f]{37}\b")
# Bark：设备 Key（22 位字母数字，不含 _/-，Bark App 发的 Key 是纯
# 字母数字）与加密 Key（32 位十六进制），只在 bark 上下文里才判
# （见 check_line）。
BARK_TOKEN_RE = re.compile(r"\b[A-Za-z0-9]{22}\b")
BARK_HEX32_RE = re.compile(r"\b[0-9a-f]{32}\b")
# 凭据里的标记词：测试夹具一律含这些词或全是同一字符。
FAKE_WORDS = ("demo", "test", "example", "xxxx", "custom", "fake",
              "sample", "placeholder")
CRED_FILES = (".pem", ".key", "oci_config", "M_bot_config.conf",
              "M_bot_config.txt", ".rbot-clone.env",
              ".rbot-clone-admin-password")
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules"}
SKIP_EXTS = (".pyc", ".db", ".sqlite", ".sqlite3", ".png", ".jpg",
             ".jpeg", ".gif", ".ico", ".zip", ".gz", ".tar", ".whl")


# 明显是 synthetic 占位 IP（测试里当假 IP 用，非真实服务器）。
EXAMPLE_IPS = ("1.2.3.4", "1.2.3.5", "2.2.2.2", "3.3.3.3", "4.4.4.4",
               "5.6.7.8", "9.9.9.9")

# Cloudflare 公开边缘网段（https://www.cloudflare.com/ips-v4，
# 2026-11-30 核实）：官方公布的基础设施 IP，不是用户服务器，与
# 8.8.8.8 这类公开示例同类，扫描时排除。install.sh 的 real_ip
# 配置与测试里引用同一份网段。
CLOUDFLARE_IPV4 = tuple(ipaddress.ip_network(c) for c in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22",
    "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
    "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22",
    "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
))


def is_public_ip(ip):
    if ip in EXAMPLE_IPS:
        return False
    parts = ip.split(".")
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return False
    if any(n > 255 for n in nums):
        return False
    a, b = nums[0], nums[1]
    if a == 10 or a == 127 or ip == "0.0.0.0" or ip == "255.255.255.255":
        return False
    if a == 192 and b == 168:
        return False
    if a == 172 and 16 <= b <= 31:
        return False
    if a == 169 and b == 254:
        return False
    if a == 100 and 64 <= b <= 127:
        return False  # CGNAT 100.64.0.0/10（RFC 6598，共享地址空间，非公网）
    if (a, b, nums[2]) in ((192, 0, 2), (198, 51, 100), (203, 0, 113)):
        return False  # 文档网段 192.0.2/24、198.51.100/24、203.0.113/24
    if ip in ("8.8.8.8", "8.8.4.4", "1.1.1.1", "1.0.0.1"):
        return False  # 公开 DNS 示例
    if any(ipaddress.ip_address(ip) in net for net in CLOUDFLARE_IPV4):
        return False  # Cloudflare 公开边缘网段
    return True


def check_line(line):
    hits = []
    for m in OCID_RE.finditer(line):
        value = m.group(0)
        suffix = value.rsplit(".", 1)[-1]
        # 真 OCID 的最后一段是 60 位左右的小写字母数字；演示/测试夹具
        # 要么短（demoinstance0001），要么含 demo/test/xxxx 等标记词。
        if "xxxxxxxx" in value:
            continue
        if len(suffix) < 32:
            continue
        if any(w in suffix for w in OCID_FAKE_WORDS):
            continue
        if len(set(suffix)) < 4:
            continue  # 全 0 / 全同字符的占位串
        hits.append(("OCID", value))
    for m in IP_RE.finditer(line):
        if is_public_ip(m.group(0)):
            hits.append(("IPv4", m.group(0)))
    for m in EMAIL_RE.finditer(line):
        addr = m.group(0)
        local, domain = addr.rsplit("@", 1)
        domain = domain.lower()
        tld = domain.rsplit(".", 1)[-1]
        if domain in EMAIL_FAKE_DOMAINS or tld in EMAIL_FAKE_TLDS:
            continue
        if domain.endswith((".example.com", ".example.org", ".example.net")):
            continue
        if len(local) == 1 and len(domain.rsplit(".", 1)[0]) == 1:
            continue  # a@b.co、b@c.com 这类单字符测试夹具
        hits.append(("邮箱", addr))
    for m in KEY_RE.finditer(line):
        hits.append(("私钥头", m.group(0)))
    for m in FP_RE.finditer(line):
        if "aa:bb" not in m.group(0).lower():
            hits.append(("密钥指纹", m.group(0)))
    for m in TG_TOKEN_RE.finditer(line):
        value = m.group(0)
        token = value.split(":", 1)[1]
        if any(w in token.lower() for w in FAKE_WORDS):
            continue
        if len(set(token)) < 4:
            continue  # 全同字符的占位串
        hits.append(("Telegram Token", value))
    for m in CF_KEY_RE.finditer(line):
        value = m.group(0)
        if len(set(value)) < 4:
            continue  # 全同字符的占位串
        hits.append(("Cloudflare Key", value))
    # Bark Key 只在 bark 上下文里判：同行含 bark + key/token 时，
    # 其中的 22 位串（设备 Key）与 32 位 hex（加密 Key）才算命中。
    # 22 位串还要同时含字母与数字：纯字母的英文词（如
    # PasswordAuthentication）与纯数字串都不算，否则误报。
    low_line = line.lower()
    if "bark" in low_line and ("key" in low_line or "token" in low_line):
        for m in BARK_TOKEN_RE.finditer(line):
            value = m.group(0)
            if any(w in value.lower() for w in FAKE_WORDS):
                continue
            if len(set(value)) < 4:
                continue  # 全同字符的占位串
            if not (any(c.isdigit() for c in value)
                    and any(c.isalpha() for c in value)):
                continue  # 纯字母词 / 纯数字串不是 Bark Key
            hits.append(("Bark Key", value))
        for m in BARK_HEX32_RE.finditer(line):
            value = m.group(0)
            if len(set(value)) < 4:
                continue  # 全同字符的占位串
            hits.append(("Bark 加密 Key", value))
    return hits


def check_key_body(lines, idx):
    """私钥头之后 5 行内有 >=2 行 >=40 字符的 base64 体才算真私钥。

    测试夹具 FAKE_PEM 只有一行 24 字符的 base64（解出来就是
    "fake-key-content"），不算；真实 PEM 的体是多行 64 字符 base64。
    """
    body = 0
    for raw in lines[idx + 1: idx + 6]:
        text = raw.strip().strip("\"'b,()")
        if B64_BODY_RE.match(text):
            body += 1
    return body >= 2


def scan(root):
    problems = 0
    if os.path.isfile(root):
        return scan_file(root, os.path.dirname(root) or ".")
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            problems += scan_file(path, root)
    return problems


def scan_file(path, root):
    problems = 0
    rel = os.path.relpath(path, root)
    name = os.path.basename(path)
    if name.endswith(CRED_FILES) or name in CRED_FILES:
        print(f"{rel}: 凭据文件，绝不能进仓库")
        return 1
    if name.endswith(SKIP_EXTS):
        return 0
    try:
        with open(path, encoding="utf-8", errors="strict") as f:
            lines = f.readlines()
    except (UnicodeDecodeError, OSError):
        return 0  # 二进制 / 读不到的文件跳过
    for i, line in enumerate(lines, 1):
        for kind, value in check_line(line):
            if kind == "私钥头" and not check_key_body(lines, i - 1):
                continue  # 只有头、没有真密钥体的测试夹具/代码字符串
            print(f"{rel}:{i}: [{kind}] {value}")
            problems += 1
    return problems


def scan_git_history(root):
    """扫 git 历史（git log --all -p）：已删的凭据也算泄露。

    只在 --git-history 模式下跑；不是 git 仓库或 git 不可用时跳过
    （只告警、不算失败——默认的工作树扫描才是推送门禁）。
    """
    import subprocess
    try:
        proc = subprocess.run(
            ["git", "-C", root, "log", "--all", "-p", "--no-color",
             "--format=COMMIT:%H"],
            capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        print("git log 执行失败，跳过历史扫描", file=sys.stderr)
        return 0
    if proc.returncode != 0:
        print(f"不是 git 仓库或 git log 失败：{root}，跳过历史扫描",
              file=sys.stderr)
        return 0
    problems = 0
    lines = proc.stdout.splitlines()
    commit = "?"
    for i, line in enumerate(lines, 1):
        if line.startswith("COMMIT:"):
            commit = line.split(":", 1)[1][:12]
            continue
        # M-6（v2.29.2）：历史扫描先去掉 diff 行首标记再匹配——
        # diff 元数据行（diff/index/---/+++/@@）直接跳过，内容行的
        # 行首 + / - 剥掉一个再扫（否则 "+" 会被邮箱正则的本地部分
        # 吃掉，@router.post、@contextlib.contextmanager 这类装饰器
        # 行全被报成邮箱）。剥掉标记不影响真实命中：真邮箱/真凭据
        # 本身不含行首标记。
        if line.startswith(("diff --git ", "index ", "--- ", "+++ ",
                            "@@ ")):
            continue
        scan_line = line[1:] if line[:1] in ("+", "-") else line
        for kind, value in check_line(scan_line):
            if kind == "私钥头" and not check_key_body(lines, i - 1):
                continue  # 只有头、没有真密钥体的测试夹具/代码字符串
            print(f"git-history:{commit}:{i}: [{kind}] {value}")
            problems += 1
    return problems


GIT_HISTORY = os.environ.get("MBOT_SCAN_GIT_HISTORY") == "1"

total = 0
for root in sys.argv[1:]:
    if not (os.path.isdir(root) or os.path.isfile(root)):
        print(f"路径不存在: {root}", file=sys.stderr)
        sys.exit(2)
    if GIT_HISTORY:
        total += scan_git_history(root)
    else:
        total += scan(root)
if total:
    print(f"脱敏扫描未通过：{total} 处命中，先改写为占位符再推。", file=sys.stderr)
    sys.exit(1)
print("脱敏扫描通过：未发现真实 OCID / 公网 IP / 邮箱 / 私钥 / 指纹 / Telegram Token / Cloudflare Key / Bark Key。")
PYEOF
