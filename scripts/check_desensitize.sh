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
#
# 命中规则（正则）：
#   - OCID：ocid1.<type>.<...20+ 字符>，且最后一段 >=32 位小写字母数字、
#     不含 demo/test/example/xxxx/custom/fake 等夹具标记词、不含 xxxxxxxx
#     占位符（演示数据里的 demoinstance0001、testxxxx 这类短夹具不算）
#   - 公网 IPv4：排除 RFC1918 内网、127/8 回环、169.254/16 链路本地、
#     文档网段 192.0.2/24、198.51.100/24、203.0.113/24（占位符）、
#     0.0.0.0、255.255.255.255，以及 8.8.8.8 / 1.1.1.1 这类公开 DNS 示例
#   - 邮箱：排除 example.com / noemail@example.com 这类占位符域名、
#     openssh.com（SSH 密钥注释）与 .test/.invalid/.localhost 等假 TLD
#   - 私钥头：-----BEGIN ... PRIVATE KEY-----，且其后 5 行内有 >=2 行
#     >=40 字符的 base64 体（测试夹具只有一行短 base64，不算）
#   - API 密钥指纹：aa:bb:cc:... 形式的 16 组十六进制冒号串（aa:bb 占位符不算）
# 另外直接拦截凭据文件名（*.pem、*.key、oci_config、M_bot_config.conf、
# .rbot-clone.env、.rbot-clone-admin-password），这些文件绝不能进仓库。
# 扫描跳过：.git、.venv、venv、__pycache__、*.pyc、*.db、图片与二进制文件。
set -uo pipefail

ROOT="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
if [ "$#" -gt 1 ]; then
    ROOTS=("$@")
else
    ROOTS=("$ROOT")
fi

python3 - "${ROOTS[@]}" <<'PYEOF'
import os
import re
import sys

OCID_RE = re.compile(r"ocid1\.[A-Za-z0-9]+\.[A-Za-z0-9._-]{10,}")
# OCID 后缀里的标记词：演示/测试夹具一律含这些词或全是占位符。
OCID_FAKE_WORDS = ("demo", "test", "example", "xxxx", "custom", "fake",
                   "sample", "placeholder", "going")
IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# 邮箱占位域名 / 非真实收件域名。
EMAIL_FAKE_DOMAINS = ("example.com", "example.org", "example.net",
                      "openssh.com")
EMAIL_FAKE_TLDS = ("example", "test", "invalid", "localhost", "suffix")
KEY_RE = re.compile(r"-----BEGIN (?:[A-Z ]*)?PRIVATE KEY-----")
B64_BODY_RE = re.compile(r"^[A-Za-z0-9+/=]{40,}$")
FP_RE = re.compile(r"\b(?:[0-9a-fA-F]{2}:){15}[0-9a-fA-F]{2}\b")
CRED_FILES = (".pem", ".key", "oci_config", "M_bot_config.conf",
              "M_bot_config.txt", ".rbot-clone.env",
              ".rbot-clone-admin-password")
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules",
             "screenshots"}
SKIP_EXTS = (".pyc", ".db", ".sqlite", ".sqlite3", ".png", ".jpg",
             ".jpeg", ".gif", ".ico", ".zip", ".gz", ".tar", ".whl")


# 明显是 synthetic 占位 IP（测试里当假 IP 用，非真实服务器）。
EXAMPLE_IPS = ("1.2.3.4", "1.2.3.5", "2.2.2.2", "3.3.3.3", "4.4.4.4",
               "5.6.7.8", "9.9.9.9")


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
    if (a, b) in ((192, 0), (198, 51), (203, 0)) and nums[2] in (2, 51, 113):
        return False  # 文档网段 192.0.2/24、198.51.100/24、203.0.113/24
    if ip in ("8.8.8.8", "8.8.4.4", "1.1.1.1", "1.0.0.1"):
        return False  # 公开 DNS 示例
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


total = 0
for root in sys.argv[1:]:
    if not (os.path.isdir(root) or os.path.isfile(root)):
        print(f"路径不存在: {root}", file=sys.stderr)
        sys.exit(2)
    total += scan(root)
if total:
    print(f"脱敏扫描未通过：{total} 处命中，先改写为占位符再推。", file=sys.stderr)
    sys.exit(1)
print("脱敏扫描通过：未发现真实 OCID / 公网 IP / 邮箱 / 私钥 / 指纹。")
PYEOF
