#!/bin/bash
# ============================================================================
# M_Bot 一键安装脚本（Debian / Ubuntu，root 运行）
#
# 功能：首次安装、更新重启、启动、停止、重启、状态、日志、卸载。
# 同一条命令首次运行是安装，之后运行是更新并重启（配置不丢）。
#
# 一键安装：
#   wget -O install.sh https://raw.githubusercontent.com/jimu2000/M_Bot/main/install.sh \
#     && chmod +x install.sh && bash install.sh
#
# 管理命令（安装后，在任意目录运行）：
#   bash install.sh start|stop|restart|status|log|upgrade|auto-upgrade|setup-auto-upgrade|uninstall
#
# 安装前准备（缺一不可，装完机器人才能工作）：
#   1. Telegram 机器人 Token：@BotFather 处获得——新建机器人发 /newbot，
#      已有机器人发 /token 找回（格式如 123456789:AAE...，装到一半会问你）。
#   2. 你的 Telegram 用户 ID：找 @userinfobot 发 /start 拿到
#      （纯数字，装到一半会问你；白名单只放这个 ID）。
#   3. OCI API 密钥：config 文本发给自己的机器人（/uploadapi），
#      私钥 .pem 用 scp 传到服务器 /root/ 下（不走 Telegram）。
#      详细步骤见 README「拿到 OCI API 密钥（详细步骤）」。
#
# 非交互安装（跳过提问，变量缺了就用默认值/自动生成）：
#   MBOT_INSTALL_TOKEN=xxx MBOT_INSTALL_USER_ID=123 \
#     MBOT_INSTALL_PASSWORD=xxx MBOT_INSTALL_DOMAIN=panel.example.com \
#     MBOT_INSTALL_CERT_METHOD=cfdns MBOT_INSTALL_CF_API_TOKEN=xxx \
#     bash install.sh
#   cfdns 的凭据也可以不传：安装时会先看 OCI 配置文件
#   $INSTALL_DIR/oci_config（安装目录下）里有没有 [cloudflare] 段，
#   有就直接用（cf_token，或 cf_key + cf_email），不用再问。
#
# 注意：
#   - 面板（uvicorn）只绑 127.0.0.1，不直接对外；外网访问走 nginx 反代 + HTTPS，优先 443 端口，被占时回落 9527。
#   - nginx 从 nginx.org 官方仓库装最新版（mainline 分支），不是发行版
#     自带的旧版；仓库加不上时回落发行版版本，安装不中断。
#   - 防火墙自动识别：ufw / firewalld / nftables / iptables，哪个在跑
#     就用哪个放行 SSH + 80 + 443 + 9527；都没在跑时优先启用 ufw。
#     UFW 默认策略显式收紧（入站拒绝/出站放行），不做 ufw reset（升级重跑会清空已有规则）。
#   - 网络优化：TCP 缓冲调大（rmem/wmem 最大 64MB，跨太平洋单流从 120 涨到约 830 Mbps）
#     + BBR（有 tcp_bbr 模块时切 BBR + fq，没有则保持 cubic）；全部持久化，装机与升级都跑。
#   - Fail2Ban 防 SSH 爆破：端口自动识别（sshd 实际监听端口 > sshd_config > 22），
#     封禁动作跟防火墙走（ufw 在就用 ufw，否则 iptables-multiport）。
#   - OCI 实例还会经 OCI API 自动放行云端安全列表（80/443/9527）；
#     没配 API 认证时只警告，安装不中断。
#   - Telegram Token 可留空：留空则只装面板，不装机器人。
#   - 域名自动绑定：有域名时发证前先校验解析，没解析到本机且有
#     Cloudflare 凭据（环境变量或 $INSTALL_DIR/oci_config 的 [cloudflare] 段）
#     就自动建/改 A 记录指到本机，等解析生效再发证。
#   - 装完自动自检：证书（颁发者/有效期/域名匹配）、登录页 200、
#     真实登录（admin 密码 + 会话 cookie）、http→https 跳转。
#   - 有域名：自动申请 Let's Encrypt 证书，访问 https://你的域名。
#     验证方式自动检测，不用选：已设置 Cloudflare 凭据
#     （CF_API_TOKEN，或 CF_API_KEY + CF_EMAIL，或 CF_Key + CF_Email）
#     就走 cfdns（Cloudflare DNS 验证，lego；验证不占端口），没凭据就走 http
#     （80 端口验证，certbot）。MBOT_INSTALL_CERT_METHOD 仍可
#     显式指定 http/cfdns。
#   - 没域名：自动用服务器公网 IP 申请 Let's Encrypt IP 证书
#     （lego，shortlived，有效期约 6 天，cron 每 2 天自动续期），
#     访问 https://服务器IP（443 空闲时）或 https://服务器IP:9527（443 被占时）；
#     申请失败时回落自签证书
#     （浏览器会提示证书不受信任，点“继续访问”即可）。
#   - The admin password is auto-generated when not given, shown only
#     once, and stored in $INSTALL_DIR/.mbot-admin-password (mode 600).
#   - UFW opens the current SSH port first, so it never locks you out.
#
# English summary: one-click installer for M_Bot (Debian / Ubuntu, run as
# root). First run installs, later runs update and restart (config kept).
# Commands after install: bash install.sh
# start|stop|restart|status|log|upgrade|auto-upgrade|setup-auto-upgrade|uninstall.
# Before installing you need: 1. a Telegram bot token from @BotFather
# (/newbot for a new bot, /token to recover one); 2. your Telegram user ID
# from @userinfobot (digits only; the allowlist holds just this ID);
# 3. OCI API keys: send the config text to your own bot (/uploadapi) and
# scp the .pem private key to /root/ (never via Telegram). Details in the
# README section on getting OCI API keys. Non-interactive install: pass
# MBOT_INSTALL_TOKEN / MBOT_INSTALL_USER_ID / MBOT_INSTALL_PASSWORD /
# MBOT_INSTALL_DOMAIN / MBOT_INSTALL_CERT_METHOD / MBOT_INSTALL_CF_API_TOKEN
# as env vars. Notes: the panel binds 127.0.0.1 only and is exposed via
# nginx + HTTPS; nginx comes from the official nginx.org repo (mainline),
# falling back to the distro build; the firewall (ufw / firewalld / nftables
# / iptables) opens SSH + 80 + 443 + 9527, and OCI security lists are opened
# via the OCI API too; the Telegram token may be left empty (panel only);
# with a domain, the A record is auto-created via Cloudflare when credentials
# are available; install ends with a self-check (cert, login page, real
# login, http-to-https redirect); a domain gets a Let's Encrypt cert
# (validation auto-detected: Cloudflare credentials present means
# Cloudflare DNS-01 via lego, otherwise http), no domain gets a Let's
# Encrypt IP cert (shortlived, ~6 days, auto-renewed every 2 days) or
# falls back to a self-signed cert.
# ============================================================================

set -euo pipefail

# ================= 配置区（改这里） =================
# Repo URL (used by git clone). 代码仓库（git clone 用）。
REPO_URL="https://github.com/jimu2000/M_Bot.git"
# Install directory (code lives here; not /tmp, it is wiped on reboot). 安装目录（代码放这里；不要用 /tmp，重启会丢）。
INSTALL_DIR="/opt/mbot"
# Env file (tokens, password hash, session key; mode 600, read by systemd). 环境文件（Token、密码哈希、会话密钥等，600 权限，systemd 读入）。
ENV_FILE="$INSTALL_DIR/.mbot.env"
# Unified txt config (OCI profiles, Cloudflare, Bark; mode 600, loaded by the code at startup). Lives in the installer's home dir (/root for a root install), not in the install dir, so it is easy to find and edit. 统一配置文件（纯文本，OCI 账号、Cloudflare、Bark 三节，600 权限，启动时由代码读入）。放安装者的家目录（root 安装时是 /root/M_bot_config.conf），不放安装目录，方便找到、直接改。
CONFIG_FILE="$HOME/M_bot_config.conf"
# Admin password in plain text (only written when auto-generated; mode 600, shown once, keep it safe). 管理员密码明文（自动生成时才写，600 权限，只显示一次后请妥善保存）。
ADMIN_PASSWORD_FILE="$INSTALL_DIR/.mbot-admin-password"
# Python virtualenv directory (created during install). Python 虚拟环境目录（install 时创建）。
VENV_DIR="$INSTALL_DIR/venv"
# Runtime preference: rust (default) builds Rust pure-logic binaries first; python is fallback/sync path. MBOT_RUNTIME=python skips Rust build. 默认 Rust：先构建 Rust 纯逻辑二进制；Python 为备用/同步路径，MBOT_RUNTIME=python 跳过 Rust 构建。
MBOT_RUNTIME="${MBOT_RUNTIME:-rust}"
RUST_BIN_DIR="$INSTALL_DIR/rust-bin"
# systemd service names. systemd 服务名。
WEB_SERVICE="mbot-web"
BOT_SERVICE="mbot-bot"
# Panel fallback port (nginx prefers 443 when free, and listens on this port when 443 is occupied). 面板备用端口（443 空闲时 nginx 走 443，443 被占时走这个端口）。
PANEL_PORT=9527
# Internal port (uvicorn binds 127.0.0.1:INTERNAL_PORT only; nginx proxies to it). 面板内部端口（uvicorn 只绑 127.0.0.1:INTERNAL_PORT，nginx 反代到它）。
# Must differ from PANEL_PORT: after nginx binds 0.0.0.0:9527, uvicorn binding 127.0.0.1:9527 fails with address already in use (a wildcard bind also occupies loopback). 必须和 PANEL_PORT 不同：nginx 绑 0.0.0.0:9527 后，uvicorn 再绑 127.0.0.1:9527 会报 address already in use（Linux 上通配绑定会占住该端口的所有地址，包括回环）。
INTERNAL_PORT=18001
# nginx reverse-proxy config path (a standalone file under conf.d; user configs untouched). nginx 反代配置路径（conf.d 里的独立文件，不动用户已有配置）。
NGINX_CONF="/etc/nginx/conf.d/mbot-panel.conf"
# Self-signed cert directory (fallback when no domain and the IP cert fails). 自签证书目录（没域名、IP 证书又申请失败时回落用）。
SELFSIGN_DIR="/etc/nginx/ssl/mbot-selfsigned"
# lego (ACME client for IP certs and Cloudflare DNS-01; single-file Go binary from GitHub releases, supports --profile shortlived and IP certs). lego（ACME 客户端，IP 证书与 Cloudflare DNS-01 用；单文件 Go 二进制，从 GitHub releases 下，支持 --profile shortlived 与 IP 证书）。
# Version pinned: verify a new version's CLI has not changed on a test machine before upgrading. 版本钉死：升级前先在测试机上验过新版的命令行没变。
LEGO_VERSION="v5.7.0"
# lego v5.7.0 official SHA256 (lego_*_linux_*.tar.gz, from the GitHub release checksums, verified 2026-11-29; verify the hash before extracting, abort to self-signed on mismatch). lego v5.7.0 官方 SHA256（GitHub release 的 checksums，2026-11-29 已核对；解压前先验 hash，不符中止并回落自签证书）。
LEGO_SHA256_AMD64="ffc7f0d75810a70affffb10fc20a8db4d6dd4917f8f88cda9b54fb08c82a1967"
LEGO_SHA256_ARM64="e160829c92883a198adefc055b317b2200f5e11cd2ab8ec3e44aa9d6e12c9186"
# nginx.org signing key fingerprints (all three keys in nginx_signing.key, verified with gpg 2026-11-29; abort the repo setup if none matches). nginx.org 签名密钥指纹（nginx_signing.key 里的三把，2026-11-29 已用 gpg 核对；无一匹配时中止加仓库）。
NGINX_KEY_FINGERPRINTS="573BFD6B3D8FBC641079A6ABABF5BD827BD9BF62 8540A6F18833A80E9C1653A42FD21310B49F6B46 9E9BE90EACBCDE69FE9B204CBCDCD8A38D88A2B3"
# Pinned release: install / upgrade / auto-upgrade only ever check out this published tag (and, when set, this exact commit); verification failure aborts. 钉死版本：安装 / 升级 / 自动升级只签出这个已发布 tag（MBOT_PINNED_COMMIT 非空时还要是这个 commit）；校验失败中止。
# P0-1：MBOT_PINNED_TAG 已升到 v3.8（本次发版）；MBOT_PINNED_COMMIT
# 已填 v3.6 tag 的真实 commit 714e630414656552634f4a181ea0105eabac7125
# （v3.6 tag 已推送，`git ls-remote` 查得并填入三处）；
# TAG 与 COMMIT 必须一起改，绝不能只改一个。
# P0-1: MBOT_PINNED_TAG moved to v3.8 (this release);
# MBOT_PINNED_COMMIT now holds the v3.6 tag's commit
# 714e630414656552634f4a181ea0105eabac7125 (filled from `git ls-remote`
# after the v3.6 tag was pushed).
# TAG and COMMIT must always move together, never one without the other.
# GPG signature verification of tags is follow-up (tags are not signed yet, no GPG key infrastructure in the repo); verify_pinned_head does a best-effort `git tag -v` and warns when the tag is unsigned, but does not yet fail on it. GPG 签名校验列为后续（tag 尚未签名，仓库暂无 GPG 密钥基础设施）；verify_pinned_head 会尽力跑 `git tag -v`，tag 未签名时只告警、暂不因此失败。
MBOT_PINNED_TAG="${MBOT_PINNED_TAG:-v3.8}"
MBOT_PINNED_COMMIT="${MBOT_PINNED_COMMIT:-fce0c2e382d8516d3aa1ff928c1ccc457257f7d8}"
# pip itself is pinned too, hash-anchored in requirements-pip.lock
# (requirements.lock has no pip entry: pip-compile --allow-unsafe
# only emits setuptools). pip 自身也钉死，哈希钉在
# requirements-pip.lock 里（requirements.lock 里没有 pip：
# pip-compile --allow-unsafe 只会列出 setuptools）。
MBOT_PINNED_PIP="26.3"
LEGO_BIN="/usr/local/bin/lego"
LEGO_DIR="/etc/lego"
# Recorded SHA256 of the installed lego binary, written at verified-install time (see install_lego): the upstream release only publishes the tarball hash, not the extracted binary's hash, so the binary hash recorded right after a tarball-verified install is the anchor re-checked on later runs. 已装 lego 二进制的 SHA256 记录（install_lego 在经 tarball 哈希校验的安装成功后写入；上游只公布 tarball 哈希、未单独公布解压后二进制哈希，故以校验后解出的二进制哈希为锚点，之后每次重验）。
LEGO_SHA_FILE="$LEGO_DIR/.lego.sha256"
# lego cert storage (lego default layout: certificates/<name>.crt/.key). lego 证书存放目录（lego 默认结构：certificates/<名字>.crt/.key）。
LEGO_CERT_DIR="$LEGO_DIR/certificates"
# ACME webroot (served by nginx on port 80 for IP-cert http-01). ACME webroot（IP 证书 http-01 验证用，nginx 80 端口 serve 它）。
ACME_WEBROOT="/var/www/mbot-acme"
# Renewal script + cron (IP certs last only 160 hours, run every 2 days; lego run also renews and skips when outside the renewal window). 证书续期脚本与 cron（IP 证书只有 160 小时有效期，每 2 天跑一次；lego run 兼续期：证书没到续期窗口时直接跳过）。
RENEW_SCRIPT="/usr/local/bin/mbot-renew-cert.sh"
RENEW_CRON="/etc/cron.d/mbot-cert-renew"
# Scheduled auto-upgrade (runs install.sh auto-upgrade daily at 04:00; checks mbot and nginx for new versions, skips when both are already latest; only logs when already latest, upgrades only on a new version; Bark notification on failure). 定时自动升级（每天凌晨 4 点跑 install.sh auto-upgrade；同时检查 mbot 与 nginx 有无新版，两者都已是最新版时跳过；已是最新版时只记日志不重启服务，有新版时才升级；失败时 Bark 通知）。
UPGRADE_CRON="/etc/cron.d/mbot-auto-upgrade"
UPGRADE_LOG="/var/log/mbot-upgrade.log"
AUTO_UPGRADE_SCHEDULE="0 4 * * *"
# =====================================================

# ---------- 输出 ----------
info()  { echo "[*] $*"; }
ok()    { echo "[+] $*"; }
warn()  { echo "[!] $*" >&2; }
die()   { echo "[x] $*" >&2; exit 1; }

# ---------- 严格校验（S6） ----------
# validate_domain: domain must be ^[A-Za-z0-9.-]+$ (no space/semicolon),
# no leading/trailing dot or hyphen, no ".." / "-." / ".-". Used before
# a domain is interpolated into nginx configs, CF JSON or lego args.
# validate_domain：域名必须是 ^[A-Za-z0-9.-]+$（不含空格/分号），首尾
# 不能是点或横杠，不能含 ".." / "-." / ".-"。拼进 nginx 配置、CF JSON、
# lego 参数之前先校验。
validate_domain() {
    local d="$1"
    [ -n "$d" ] && [ "${#d}" -le 253 ] || return 1
    case "$d" in
        *[!A-Za-z0-9.-]*|.*|*.|-*|*-|*-.*|*.-*|*..*) return 1 ;;
    esac
    return 0
}

# validate_ipv4: strict IPv4 (four 0-255 octets, no leading-zero octal
# ambiguity). Used before an IP is interpolated anywhere.
# validate_ipv4：严格 IPv4（四段 0-255，无前导零八进制歧义）。拼进
# 任何地方之前先校验。
validate_ipv4() {
    local ip="$1" o1 o2 o3 o4 extra o
    case "$ip" in *[!0-9.]*) return 1 ;; esac
    IFS='.' read -r o1 o2 o3 o4 extra <<< "$ip"
    [ -n "$o4" ] && [ -z "${extra:-}" ] || return 1
    for o in "$o1" "$o2" "$o3" "$o4"; do
        case "$o" in ''|*[!0-9]*) return 1 ;; esac
        # 前导零的段（如 01）是非规范写法，且在部分实现里按八进制解释，拒绝。
        case "$o" in 0*) [ "${#o}" -eq 1 ] || return 1 ;; esac
        [ "${#o}" -le 3 ] || return 1
        [ "$((10#$o))" -le 255 ] || return 1
    done
    return 0
}

# ---------- 语言 / Language ----------
# MBOT_LANG: zh (default) or en. L() picks the matching string for terminal
# output: L "中文" "English". The choice comes from MBOT_INSTALL_LANG, the
# saved file $INSTALL_DIR/.mbot-lang, or the first-run prompt in
# choose_language(). Non-interactive/update runs default to zh silently.
# MBOT_LANG：zh（默认）或 en。L() 按语言取对应的终端输出文案：L "中文" "English"。
# 选择来源：MBOT_INSTALL_LANG 环境变量、已保存的 $INSTALL_DIR/.mbot-lang 文件，
# 或首次安装时的提问（choose_language()）。非交互/更新模式静默默认中文。
MBOT_LANG="${MBOT_LANG:-zh}"
L() { if [ "${MBOT_LANG:-zh}" = "en" ]; then printf '%s' "$2"; else printf '%s' "$1"; fi; }

# Save the language choice for future runs (upgrade/uninstall reuse it).
# Only when the install dir already exists: on a fresh install it does not
# exist yet (creating it here would make install_code refuse to clone), so
# cmd_install saves again after install_code creates it. Never fatal.
# 保存语言选择供以后运行复用（升级/卸载都按它走）。只有安装目录已存在时才写：
# 全新安装时目录还没建（这里建目录会让 install_code 拒绝克隆），cmd_install
# 会在 install_code 建好目录后再存一次。写失败不报错。
save_language() {
    if [ -d "$INSTALL_DIR" ]; then
        printf '%s\n' "${MBOT_LANG:-zh}" > "$INSTALL_DIR/.mbot-lang" 2>/dev/null || true
    fi
}

# Language choice (first prompt of the installer; the prompt itself must stay
# bilingual because it runs before any language is chosen). Priority:
# MBOT_INSTALL_LANG env var > saved $INSTALL_DIR/.mbot-lang > interactive
# prompt on a fresh install (TTY only; Enter/EOF = Chinese) > silent
# default zh. Never fatal (read has || true, EOF cannot kill the script).
# 语言选择（安装程序的第一个选择；提问前还没选语言，所以提示本身必须是中英双语）。
# 优先级：MBOT_INSTALL_LANG 环境变量 > 已保存的 $INSTALL_DIR/.mbot-lang >
# 全新安装且 stdin 是 TTY 时提问（回车/EOF = 中文）> 其余情况静默默认中文。
# 不报错（read 后有 || true，EOF 不会杀脚本）。
choose_language() {
    local saved ans
    if [ -n "${MBOT_INSTALL_LANG:-}" ]; then
        case "$MBOT_INSTALL_LANG" in
            en) MBOT_LANG="en" ;;
            *) MBOT_LANG="zh" ;;
        esac
        save_language
        return 0
    fi
    if [ -f "$INSTALL_DIR/.mbot-lang" ]; then
        saved="$(cat "$INSTALL_DIR/.mbot-lang" 2>/dev/null || true)"
        case "$saved" in
            en) MBOT_LANG="en" ;;
            *) MBOT_LANG="zh" ;;
        esac
        return 0
    fi
    if [ ! -f "$ENV_FILE" ] && [ -t 0 ]; then
        echo "请选择语言 / Select language:"
        echo "  1) 中文"
        echo "  2) English"
        printf "默认 1 中文 / Default 1 Chinese: "
        read -r ans || true
        case "$ans" in
            2) MBOT_LANG="en" ;;
            *) MBOT_LANG="zh" ;;
        esac
        save_language
        return 0
    fi
    MBOT_LANG="zh"
}

command_exists() { command -v "$1" >/dev/null 2>&1; }

require_root() {
    [ "$(id -u)" = "0" ] || die "$(L "请用 root 运行（sudo -i 后再执行）。" "Please run as root (run sudo -i first).")"
}

detect_os() {
    if [ -r /etc/os-release ]; then
        # shellcheck disable=SC1091
        . /etc/os-release
        case "${ID:-}" in
            debian|ubuntu) return 0 ;;
        esac
    fi
    die "$(L "只支持 Debian / Ubuntu（当前系统：${ID:-未知}），请手动按 README 部署。" "Only Debian / Ubuntu are supported (current system: ${ID:-unknown}); please deploy manually following the README.")"
}

# ---------- 依赖 ----------
# A fresh system may still hold the apt lock (unattended-upgrades / apt-daily on first boot), so a direct apt-get fails with Could not get lock and set -e kills the script. 新装系统首次启动时 unattended-upgrades / apt-daily 会占着 apt 锁，直接 apt-get 会报 Could not get lock，set -e 下脚本当场退出。
apt_locked() {
    # Do not match the unattended-upgrade process itself: unattended-upgrade-shutdown --wait-for-signal is a resident daemon that holds no apt lock; waiting on it would hang forever. 注意：不要匹配 unattended-upgrade 进程本身——unattended-upgrade-shutdown --wait-for-signal 是常驻守护，不占 apt 锁，匹配它会永远等下去。
    if command_exists fuser; then
        fuser /var/lib/apt/lists/lock >/dev/null 2>&1 \
            || fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1
        return $?
    fi
    if command_exists pgrep; then
        pgrep -x apt >/dev/null 2>&1 \
            || pgrep -x apt-get >/dev/null 2>&1 \
            || pgrep -x dpkg >/dev/null 2>&1
        return $?
    fi
    return 1
}

wait_for_apt() {
    local waited=0
    while apt_locked; do
        if [ "$waited" -ge 600 ]; then
            die "$(L "等 apt 锁超过 10 分钟（可能系统更新卡住了），请稍后再试。" "Waited over 10 minutes for the apt lock (a system update may be stuck); please try again later.")"
        fi
        [ "$waited" = "0" ] && info "$(L "apt 正被系统更新占用，等锁释放…" "apt is busy with a system update; waiting for the lock to release...")"
        sleep 10
        waited=$((waited + 10))
    done
}

# nginx.org official repo (mainline): the distro nginx is too old, so add the official repo for the latest version. Failure returns 1 and the caller falls back to the distro version; install continues. The repo URL swaps the distro name automatically (debian/ubuntu, never hardcode debian or Ubuntu gets 404). nginx.org 官方仓库（mainline 分支）：发行版自带的 nginx 太旧，这里加官方仓库装最新版。失败返回 1，调用方回落发行版版本，安装不中断。仓库 URL 里发行版名按系统自动换（debian/ubuntu，不能写死 debian，否则 Ubuntu 上 404）。
# Key goes to a dedicated keyring with signed-by (only nginx.org packages trusted), not the global trusted.gpg.d. 密钥放专用 keyring + signed-by（只信任 nginx.org 的包），不放全局 trusted.gpg.d。
setup_nginx_repo() {
    local id codename
    id="$(. /etc/os-release; echo "${ID:-}")"
    case "$id" in
        debian|ubuntu) : ;;
        *) warn "$(L "未知发行版 $id，nginx 用发行版自带版本。" "Unknown distribution $id; using the distro-provided nginx.")"; return 1 ;;
    esac
    # Fetching the repo key needs curl + gpg + lsb-release, which minimal images may not preinstall. 取仓库密钥要 curl + gpg + lsb-release，精简镜像上未必预装。
    if ! command_exists curl || ! command_exists gpg \
            || ! command_exists lsb_release; then
        wait_for_apt
        apt-get install -y -qq apt-transport-https ca-certificates curl \
            gnupg lsb-release >/dev/null 2>&1 \
            || { warn "$(L "仓库工具安装失败，nginx 用发行版自带版本。" "Failed to install repo tools; using the distro-provided nginx.")"; return 1; }
    fi
    codename="$(lsb_release -cs 2>/dev/null || true)"
    [ -n "$codename" ] \
        || codename="$(. /etc/os-release; echo "${VERSION_CODENAME:-}")"
    [ -n "$codename" ] \
        || { warn "$(L "读不到系统代号，nginx 用发行版自带版本。" "Cannot read the system codename; using the distro-provided nginx.")"; return 1; }
    # Download the key to a temp file first and verify its fingerprint
    # against the known nginx.org keys before trusting it (a tampered
    # key would let an attacker sign nginx packages). 先下载到临时文件
    # 并核对指纹（无一匹配就中止），再写进 keyring；被篡改的密钥能签出
    # 假 nginx 包，绝不能直接信任。
    local key_tmp
    key_tmp="$(mktemp)"
    chmod 600 "$key_tmp"
    if ! curl -fsSL --proto '=https' --tlsv1.2 https://nginx.org/keys/nginx_signing.key \
            -o "$key_tmp" 2>/dev/null; then
        warn "$(L "nginx 签名密钥下载失败，nginx 用发行版自带版本。" "Failed to download the nginx signing key; using the distro-provided nginx.")"
        rm -f "$key_tmp"
        return 1
    fi
    local fp allowed ok_fp=0
    for fp in $(gpg --batch --show-keys --with-colons "$key_tmp" 2>/dev/null \
            | awk -F: '$1 == "fpr" {print $10}'); do
        for allowed in $NGINX_KEY_FINGERPRINTS; do
            [ "$fp" = "$allowed" ] && ok_fp=1
        done
    done
    if [ "$ok_fp" != "1" ]; then
        warn "$(L "nginx 签名密钥指纹不符（可能被篡改），中止加仓库，nginx 用发行版自带版本。" "nginx signing key fingerprint does not match (possibly tampered); aborting repo setup, using the distro-provided nginx.")"
        rm -f "$key_tmp"
        return 1
    fi
    if ! gpg --batch --yes --dearmor -o /usr/share/keyrings/nginx-archive-keyring.gpg "$key_tmp" \
            2>/dev/null; then
        warn "$(L "nginx 签名密钥写入失败，nginx 用发行版自带版本。" "Failed to write the nginx signing key; using the distro-provided nginx.")"
        rm -f "$key_tmp"
        return 1
    fi
    rm -f "$key_tmp"
    printf 'deb [signed-by=/usr/share/keyrings/nginx-archive-keyring.gpg] https://nginx.org/packages/mainline/%s %s nginx\n' \
        "$id" "$codename" > /etc/apt/sources.list.d/nginx.list
    printf 'Package: *\nPin: origin nginx.org\nPin-Priority: 900\n' \
        > /etc/apt/preferences.d/99nginx
    wait_for_apt
    apt-get update -qq >/dev/null 2>&1 \
        || { warn "$(L "nginx 仓库更新失败，nginx 用发行版自带版本。" "Failed to update the nginx repo; using the distro-provided nginx.")"; return 1; }
    ok "$(L "nginx.org 官方仓库已添加（${id} ${codename}，mainline 分支）。" "nginx.org official repo added (${id} ${codename}, mainline branch).")"
    return 0
}

install_deps() {
    info "$(L "安装系统依赖（python3 / git / nginx / ufw / certbot）…" "Installing system dependencies (python3 / git / nginx / ufw / certbot)...")"
    export DEBIAN_FRONTEND=noninteractive
    wait_for_apt
    # A race can still occur between the lock check and apt-get (another process may grab the lock), so update / install each retry 3 times before giving up. 等锁与 apt-get 之间仍可能有竞态（锁刚被别的进程抢走），update / install 各重试 3 次，失败才退出。
    local attempt=0
    until apt-get update -qq; do
        attempt=$((attempt + 1))
        [ "$attempt" -ge 3 ] && die "$(L "apt-get update 多次失败，请检查网络与 apt 源。" "apt-get update failed repeatedly; please check the network and apt sources.")"
        warn "$(L "apt-get update 失败（可能锁被占），15 秒后重试…" "apt-get update failed (lock may be held); retrying in 15 seconds...")"
        sleep 15
        wait_for_apt
    done
    setup_nginx_repo || true
    attempt=0
    # --force-confold: keep an existing nginx config on the machine (do not overwrite user edits; no effect on a fresh install). --force-confold：机器上已有 nginx 配置时保留它（不覆盖用户改过的配置；新装时没影响）。
    until apt-get install -y -qq -o Dpkg::Options::="--force-confdef" \
        -o Dpkg::Options::="--force-confold" \
        python3 python3-venv python3-pip git nginx \
        ufw fail2ban curl wget openssl iproute2 procps psmisc >/dev/null; do
        attempt=$((attempt + 1))
        [ "$attempt" -ge 3 ] && die "$(L "apt 安装依赖失败，请检查网络与 apt 源。" "apt failed to install dependencies; please check the network and apt sources.")"
        warn "$(L "apt 安装失败（可能锁被占），15 秒后重试…" "apt install failed (lock may be held); retrying in 15 seconds...")"
        sleep 15
        wait_for_apt
    done
    ok "$(L "系统依赖已就绪（nginx $(nginx -v 2>&1 | head -n 1)）。" "System dependencies ready (nginx $(nginx -v 2>&1 | head -n 1)).")"
}

# ---------- 交互提问 ----------
prompt_config() {
    if [ -f "$ENV_FILE" ]; then
        info "$(L "检测到已有配置 $ENV_FILE，跳过提问（更新模式）。" "Existing config $ENV_FILE found, skipping prompts (update mode).")"
        FRESH_INSTALL=0
        # Update mode also honors MBOT_INSTALL_CERT_METHOD (otherwise it defaults to http and an env-passed cfdns is ignored). Invalid values fall back to http without interrupting the update. 更新模式也认 MBOT_INSTALL_CERT_METHOD（否则默认走 http，环境变量传了 cfdns 也不生效）。非法值回落 http，不中断更新。
        CERT_METHOD="${MBOT_INSTALL_CERT_METHOD:-http}"
        case "$CERT_METHOD" in
            http|cfdns) : ;;
            *) warn "$(L "MBOT_INSTALL_CERT_METHOD='$CERT_METHOD' 无效（只能是 http/cfdns），用 http。" "MBOT_INSTALL_CERT_METHOD='$CERT_METHOD' is invalid (must be http/cfdns); using http.")"; CERT_METHOD="http" ;;
        esac
        return 0
    fi
    FRESH_INSTALL=1
    echo
    echo "$(L "=== M_Bot 安装配置（Token 留空则只装面板；密码/域名可留空） ===" "=== M_Bot install config (leave Token empty for panel only; password/domain optional) ===")"
    # Token: env var > interactive input > empty (panel only, no bot). Token：环境变量 > 交互输入 > 留空（只装面板，不装机器人）。
    # Every read needs || true: under nohup / non-interactive runs stdin may be EOF, read returns non-zero and set -e kills the script. On EOF the variable stays empty and is handled as not provided below. 注意：read 后面都要加 || true——nohup / 非交互运行时 stdin 可能是 EOF，read 返回非零，set -e 会直接杀掉脚本。EOF 时变量保持为空，后面按“未提供”处理（Token 缺了只装面板，密码/域名缺了走默认值）。
    TOKEN="${MBOT_INSTALL_TOKEN:-}"
    if [ -z "$TOKEN" ]; then
        printf '%s' "$(L "Telegram 机器人 Token（@BotFather 处获得，留空则只装面板）：" "Telegram bot Token (get it from @BotFather, leave empty for panel only):")"
        read -r TOKEN || true
    fi
    if [ -n "$TOKEN" ]; then
        case "$TOKEN" in
            *:*[A-Za-z0-9_-]*) : ;;
            *) die "$(L "Token 格式不对，应为 数字:字母数字 的形式。" "Invalid Token format; expected digits:alphanumerics.")" ;;
        esac
        BOT_ENABLED=1
    else
        BOT_ENABLED=0
        info "$(L "未提供 Token：只装面板，不装机器人。" "No Token provided: panel only, no bot.")"
        info "$(L "以后想加机器人：在 $ENV_FILE 里填 MBOT_TELEGRAM_TOKEN 与 MBOT_ALLOWED_USERS 后重跑安装即可。" "To add a bot later: fill in MBOT_TELEGRAM_TOKEN and MBOT_ALLOWED_USERS in $ENV_FILE, then re-run the installer.")"
    fi
    USER_ID="${MBOT_INSTALL_USER_ID:-}"
    if [ "$BOT_ENABLED" = "1" ]; then
        if [ -z "$USER_ID" ]; then
            printf '%s' "$(L "你的 Telegram 用户 ID（纯数字，@userinfobot 发 /start 查看）：" "Your Telegram user ID (digits only; send /start to @userinfobot to see it):")"
            read -r USER_ID || true
        fi
        case "$USER_ID" in
            *[!0-9]*|"") die "$(L "用户 ID 必须是纯数字。" "User ID must be digits only.")" ;;
        esac
    fi
    ADMIN_PASSWORD="${MBOT_INSTALL_PASSWORD:-}"
    if [ -z "$ADMIN_PASSWORD" ]; then
        printf '%s' "$(L "面板管理员密码（留空自动生成 16 位随机密码）：" "Panel admin password (leave empty to auto-generate a 16-char random password):")"
        read -r -s ADMIN_PASSWORD || true
        echo
    fi
    if [ -z "$ADMIN_PASSWORD" ]; then
        ADMIN_PASSWORD="$(openssl rand -base64 12 | tr -d '+/=' | head -c 16)"
        GENERATED_PASSWORD=1
    else
        GENERATED_PASSWORD=0
    fi
    DOMAIN="${MBOT_INSTALL_DOMAIN:-}"
    if [ -z "${MBOT_INSTALL_DOMAIN+x}" ]; then
        printf '%s' "$(L "面板域名（留空则用自签证书 + IP 访问，如 panel.example.com）：" "Panel domain (leave empty to use a self-signed cert + IP access, e.g. panel.example.com):")"
        read -r DOMAIN || true
    fi
    if [ -n "$DOMAIN" ]; then
        case "$DOMAIN" in
            *.*) : ;;
            *) die "$(L "域名格式不对，应含至少一个点（如 panel.example.com）。" "Invalid domain format; it must contain at least one dot (e.g. panel.example.com).")" ;;
        esac
    fi
    CERT_METHOD="${MBOT_INSTALL_CERT_METHOD:-http}"
    # Cloudflare credentials: read up front when a domain is set (needed for DNS auto-binding, and mandatory for cfdns). Priority: env vars (incl. CF_Key/CF_Email) > [cloudflare] section of $INSTALL_DIR/oci_config > interactive input (only asked for cfdns). Cloudflare 凭据：有域名时都先读一份（DNS 自动绑定要用；cfdns 验证更是必须）。优先级：环境变量（含 CF_Key/CF_Email）> OCI 配置文件 $INSTALL_DIR/oci_config 的 [cloudflare] 段 > 交互输入（只在 cfdns 时问）。
    if [ -n "$DOMAIN" ]; then
        load_cf_credentials || true
    fi
    # Certificate method: auto-detect, no prompt.
    # - CF credentials set (CF_API_TOKEN, or CF_API_KEY + CF_EMAIL, or CF_Key + CF_Email) and a domain is given -> cfdns (Cloudflare DNS-01), the domain cert is issued automatically.
    # - No CF credentials but a domain is given -> http (port-80 validation), domain cert.
    # - No domain given (empty input = skip) -> IP cert (setup_nginx handles it; CERT_METHOD is unused).
    # MBOT_INSTALL_CERT_METHOD still overrides explicitly (http/cfdns).
    # 证书验证方式：自动检测，不再提问。
    # - 已设置 CF 凭据（CF_API_TOKEN，或 CF_API_KEY + CF_EMAIL，或 CF_Key + CF_Email）且填了域名 -> cfdns（Cloudflare DNS-01），自动申请域名证书。
    # - 没 CF 凭据但填了域名 -> http（80 端口验证），申请域名证书。
    # - 没填域名（留空即跳过）-> IP 证书（setup_nginx 里处理，CERT_METHOD 不用）。
    # MBOT_INSTALL_CERT_METHOD 仍可显式指定（http/cfdns）。
    if [ -z "${MBOT_INSTALL_CERT_METHOD+x}" ]; then
        if [ -n "$DOMAIN" ] && { [ -n "$CF_API_TOKEN" ] || { [ -n "$CF_API_KEY" ] && [ -n "$CF_EMAIL" ]; }; }; then
            CERT_METHOD="cfdns"
            info "$(L "检测到 Cloudflare 凭据，域名证书走 Cloudflare DNS 验证（cfdns），自动申请。" "Cloudflare credentials found; the domain cert will use Cloudflare DNS validation (cfdns) and be requested automatically.")"
        else
            CERT_METHOD="http"
        fi
    fi
    case "$CERT_METHOD" in
        http|cfdns) : ;;
        *) die "$(L "验证方式只能是 http 或 cfdns。" "Validation method must be http or cfdns.")" ;;
    esac
    if [ "$CERT_METHOD" = "cfdns" ]; then
        if [ -z "$CF_API_TOKEN" ] && [ -z "$CF_API_KEY" ]; then
            printf '%s' "$(L "Cloudflare API Token（Zone:DNS:Edit + Zone:Zone:Read 权限）：" "Cloudflare API Token (needs Zone:DNS:Edit + Zone:Zone:Read):")"
            read -r -s CF_API_TOKEN || true
            echo
        fi
        if [ -z "$CF_API_TOKEN" ] \
                && { [ -z "$CF_API_KEY" ] || [ -z "$CF_EMAIL" ]; }; then
            die "$(L "cfdns 需要 Cloudflare 凭据（Token，或 Key + 邮箱），都没有就选 http。" "cfdns needs Cloudflare credentials (a Token, or Key + email); with neither, choose http.")"
        fi
    fi
}

# ---------- 代码 ----------
# Verify the checkout is exactly the pinned release (in $INSTALL_DIR):
# HEAD must equal the pinned tag's commit, and the pinned commit when
# set; when MBOT_PINNED_COMMIT is set the tag itself must also point at
# it, so a tag moved by an attacker onto a malicious commit fails even
# though the tag name matches. GPG signature verification of tags is
# follow-up (tags are not signed yet): `git tag -v` is attempted
# best-effort and an unsigned tag only warns for now, it does not fail
# the install. 校验签出的代码就是钉死的版本（在 $INSTALL_DIR 内调用）：
# HEAD 必须等于钉死 tag 的 commit，MBOT_PINNED_COMMIT 非空时 tag 本身
# 也必须指向它（攻击者把 tag 移到恶意 commit 上时即使 tag 名对也通不
# 过）。GPG 签名校验列为后续（tag 尚未签名）：尽力跑 `git tag -v`，
# 未签名的 tag 目前只告警、不因此失败。
verify_pinned_head() {
    local head tag_head
    head="$(git rev-parse HEAD 2>/dev/null)" || return 1
    tag_head="$(git rev-parse --verify -q "refs/tags/$MBOT_PINNED_TAG^{commit}" 2>/dev/null)" || return 1
    [ -n "$head" ] && [ -n "$tag_head" ] && [ "$head" = "$tag_head" ] || return 1
    if [ -n "${MBOT_PINNED_COMMIT:-}" ]; then
        [ "$tag_head" = "$MBOT_PINNED_COMMIT" ] || return 1
        [ "$head" = "$MBOT_PINNED_COMMIT" ] || return 1
    fi
    if ! git tag -v "$MBOT_PINNED_TAG" >/dev/null 2>&1; then
        warn "$(L "钉死的 tag $MBOT_PINNED_TAG 未签名或签名无法校验（GPG 校验列为后续，当前只凭 tag + commit 锚点校验）。" "Pinned tag $MBOT_PINNED_TAG is unsigned or its signature could not be verified (GPG verification is follow-up; currently verified by tag + commit anchor only).")"
    fi
    return 0
}

# Update installed code to the pinned release: fetch tags and check out
# the pinned tag, then verify HEAD matches the tag (and the pinned
# commit when set). Never blindly track origin/main, never silently
# continue with stale or unverified code. 把已安装的代码更新到钉死的已
# 发布版本：拉 tags 后签出钉死的 tag，再校验 HEAD 与 tag（及钉死的
# commit）一致。绝不无条件跟 origin/main，校验失败直接退出，绝不静默
# 用旧代码或未校验代码继续装。
update_code() {
    info "$(L "更新代码到已发布版本 $MBOT_PINNED_TAG…" "Updating code to the pinned release $MBOT_PINNED_TAG...")"
    (cd "$INSTALL_DIR" \
        && git fetch origin --tags --quiet \
        && git rev-parse --verify -q "refs/tags/$MBOT_PINNED_TAG^{commit}" >/dev/null \
        && git checkout -q "$MBOT_PINNED_TAG" \
        && verify_pinned_head) \
        || die "$(L "代码更新失败：拿不到或校验不过已发布版本 $MBOT_PINNED_TAG，停止安装（请检查网络，或手动处理 $INSTALL_DIR 的本地改动）。" "Code update failed: cannot fetch or verify the pinned release $MBOT_PINNED_TAG; stopping install (please check the network, or manually resolve local changes in $INSTALL_DIR).")"
    ok "$(L "代码已更新到 $MBOT_PINNED_TAG。" "Code updated to $MBOT_PINNED_TAG.")"
}

installed_version() {
    if [ -f "$INSTALL_DIR/VERSION" ]; then
        cat "$INSTALL_DIR/VERSION"
    else
        echo "unknown"
    fi
}

install_code() {
    if [ -d "$INSTALL_DIR/.git" ]; then
        update_code
    else
        info "$(L "克隆代码到 $INSTALL_DIR …" "Cloning code to $INSTALL_DIR...")"
        [ -e "$INSTALL_DIR" ] && die "$(L "$INSTALL_DIR 已存在但不是 git 仓库，请先移走它。" "$INSTALL_DIR already exists but is not a git repo; please move it away first.")"
        git clone --branch "$MBOT_PINNED_TAG" --depth 1 "$REPO_URL" "$INSTALL_DIR" \
            || die "$(L "git clone 失败，请检查网络与仓库地址。" "git clone failed; please check the network and repo URL.")"
        (cd "$INSTALL_DIR" && verify_pinned_head) \
            || die "$(L "克隆后校验失败：签出的代码不是已发布版本 $MBOT_PINNED_TAG，停止安装。" "Post-clone verification failed: the checked-out code is not the pinned release $MBOT_PINNED_TAG; stopping install.")"
    fi
    [ -f "$INSTALL_DIR/requirements.txt" ] \
        || die "$(L "代码缺 requirements.txt，克隆不完整，请删除 $INSTALL_DIR 重试。" "Code is missing requirements.txt (incomplete clone); please delete $INSTALL_DIR and retry.")"
    [ -f "$INSTALL_DIR/requirements.lock" ] \
        || die "$(L "代码缺 requirements.lock（带哈希的依赖锁定文件），克隆不完整，请删除 $INSTALL_DIR 重试。" "Code is missing requirements.lock (the hashed dependency lockfile); please delete $INSTALL_DIR and retry.")"
    [ -f "$INSTALL_DIR/requirements-pip.lock" ] \
        || die "$(L "代码缺 requirements-pip.lock（带哈希的 pip 钉死文件），克隆不完整，请删除 $INSTALL_DIR 重试。" "Code is missing requirements-pip.lock (the hashed pip pin file); please delete $INSTALL_DIR and retry.")"
    [ -f "$INSTALL_DIR/web/app.py" ] \
        || die "$(L "代码缺 web/app.py，克隆不完整，请删除 $INSTALL_DIR 重试。" "Code is missing web/app.py (incomplete clone); please delete $INSTALL_DIR and retry.")"
    ok "$(L "代码已就绪（版本 v$(installed_version)）。" "Code ready (version v$(installed_version)).")"
}

# Default Rust path / 默认 Rust 路径: build every rust/*/src/main.rs module
# in release mode into $RUST_BIN_DIR. Any failure (no cargo, build error)
# falls back to the Python path and never aborts install; Python sources
# stay in sync in the same repo as the fallback. 构建失败回退 Python，不中断安装。
setup_rust_default() {
    if [ "$MBOT_RUNTIME" = "python" ]; then
        info "$(L "MBOT_RUNTIME=python：跳过 Rust 构建，走 Python 备用路径。" "MBOT_RUNTIME=python: skipping Rust build, using Python fallback path.")"
        return 0
    fi
    if [ ! -d "$INSTALL_DIR/rust" ]; then
        warn "$(L "未找到 rust/ 目录，回退 Python 路径。" "rust/ directory not found; falling back to Python.")"
        return 0
    fi
    if ! command_exists cargo; then
        info "$(L "未检测到 cargo，尝试安装 Rust 工具链（apt cargo）…" "cargo not found; trying to install Rust toolchain (apt cargo)...")"
        apt-get install -y -qq cargo rustc >/dev/null 2>&1 || true
    fi
    if ! command_exists cargo; then
        warn "$(L "cargo 不可用，回退 Python 路径（Rust 源码仍保留同步）。" "cargo unavailable; falling back to Python (Rust sources kept in sync).")"
        return 0
    fi
    mkdir -p "$RUST_BIN_DIR"
    local built=0 failed=0 d name bin built_names=""
    for d in "$INSTALL_DIR"/rust/*/; do
        [ -f "$d/src/main.rs" ] || continue
        name="$(basename "$d")"
        if (cd "$d" && cargo build --release --quiet) 2>/dev/null; then
            bin="$(find "$d/target/release" -maxdepth 1 -type f -executable ! -name '*.d' | head -1)"
            if [ -n "$bin" ]; then cp -f "$bin" "$RUST_BIN_DIR/$name"; built=$((built+1)); built_names="$built_names $name"; else failed=$((failed+1)); fi
        else
            failed=$((failed+1))
        fi
    done
    # P2-4 binary trust: rust_bridge verifies rust-bin/SHA256SUMS before
    # exec and refuses group/world-writable dir/binaries; without a
    # manifest both shadow and on fail closed to Python (unverified
    # binaries never run). Generate the manifest here, at install time,
    # and pin permissions to 755.
    chmod 755 "$RUST_BIN_DIR"
    if [ "$built" -gt 0 ]; then
        # Only binaries built in THIS run enter the manifest: a stale
        # binary from a module that failed this time must not be
        # re-trusted via a fresh SHA256SUMS entry.
        # shellcheck disable=SC2086  # built_names: space-separated module names
        (cd "$RUST_BIN_DIR" && for f in $built_names; do
            [ -f "$f" ] || continue
            chmod 755 "$f"
            sha256sum "$f"
        done > SHA256SUMS.tmp && mv SHA256SUMS.tmp SHA256SUMS && chmod 644 SHA256SUMS) \
            || { rm -f "$RUST_BIN_DIR/SHA256SUMS" "$RUST_BIN_DIR/SHA256SUMS.tmp"; warn "$(L "SHA256SUMS 生成失败，已删旧清单，Rust 桥将回退 Python。" "SHA256SUMS generation failed; stale manifest removed, Rust bridge will fall back to Python.")"; }
    else
        # built=0: drop any stale manifest so old binaries on disk
        # stay unverified and the bridge fails closed to Python.
        rm -f "$RUST_BIN_DIR/SHA256SUMS" "$RUST_BIN_DIR/SHA256SUMS.tmp"
    fi
    printf 'runtime=rust\nbuilt=%s\nfailed=%s\n' "$built" "$failed" > "$RUST_BIN_DIR/.runtime"
    if [ "$built" -gt 0 ]; then
        ok "$(L "Rust 默认路径就绪：$built 个模块二进制在 $RUST_BIN_DIR（失败 $failed 个回退 Python）。" "Rust default path ready: $built module binaries in $RUST_BIN_DIR ($failed failed, Python fallback).")"
    else
        warn "$(L "Rust 模块构建全部失败，回退 Python 路径。" "All Rust module builds failed; falling back to Python.")"
    fi
    return 0
}

setup_venv() {
    info "$(L "创建虚拟环境并安装 Python 依赖（含 oci-cli）…" "Creating the virtualenv and installing Python dependencies (incl. oci-cli)...")"
    [ -d "$VENV_DIR" ] || python3 -m venv "$VENV_DIR"
    # pip itself is pinned (MBOT_PINNED_PIP) and hash-anchored in
    # requirements-pip.lock; never `--upgrade pip` unpinned, never an
    # unhashed `pip==...` install (a tampered pip download would
    # replace the package installer itself). The lockfile's version
    # must match MBOT_PINNED_PIP, otherwise stop here.
    # pip 自身钉死（MBOT_PINNED_PIP）且哈希钉在 requirements-pip.lock
    # 里，不用无版本的 --upgrade，也不用无哈希的 pip==... 安装
    # （被篡改的 pip 下载会直接换掉包安装器本身）；lockfile 里的版本
    # 必须与 MBOT_PINNED_PIP 一致，否则停在这里。
    grep -q "^pip==$MBOT_PINNED_PIP[[:space:]]" \
        "$INSTALL_DIR/requirements-pip.lock" \
        || die "$(L "pip 钉死版本不一致：requirements-pip.lock 里的 pip 版本不是 $MBOT_PINNED_PIP，请检查。" "pip pin mismatch: requirements-pip.lock does not pin pip $MBOT_PINNED_PIP.")"
    "$VENV_DIR/bin/pip" install --quiet --require-hashes -r "$INSTALL_DIR/requirements-pip.lock" \
        || die "$(L "pip 安装/钉死失败，请检查网络。" "pip install/pin failed; please check the network.")"
    # Dependencies come from the hashed lockfile, never the unhashed
    # requirements.txt (requirements.txt is only the pip-compile source
    # for regenerating the lockfile). 依赖走带哈希的 lockfile，绝不用
    # 无哈希的 requirements.txt（它只是生成 lockfile 的 pip-compile 源）。
    # oci-cli is in the lockfile too (oci-cli==3.97.1, hashed), so no
    # separate unhashed install is needed. oci-cli 也在 lockfile 里
    # （oci-cli==3.97.1，带哈希），无需再单独无哈希安装。
    "$VENV_DIR/bin/pip" install --quiet --require-hashes -r "$INSTALL_DIR/requirements.lock" \
        || die "$(L "pip 安装依赖失败，请检查网络。" "pip failed to install dependencies; please check the network.")"
    ok "$(L "Python 依赖已就绪。" "Python dependencies ready.")"
}

# ---------- 会话密钥 ----------
# Ensure MBOT_WEB_SECRET exists in the env file (v2.43.3): generate it
# once when missing and persist it, reuse it afterwards; never overwrite
# an existing value. Without it the panel generates a random session key
# on every start and all logins are lost on restart. Fresh installs get
# it from write_env_file below; this covers re-installs and the nightly
# auto-upgrade path, whose env file may predate the secret. The panel
# itself also backfills it at startup (web/config.py).
# 补齐 MBOT_WEB_SECRET（v2.43.3）：env 文件里没有（或为空）时生成一
# 个随机强密钥写进去，只生成一次、以后复用；已有值时不动。没有它面
# 板每次启动都用随机密钥、重启后所有已登录会话失效。新装由下面的
# write_env_file 写；这里覆盖重装与 nightly 自动升级（env 文件可能
# 是旧版建的、当时还没这个值）。面板启动时也会自己补（web/config.py）。
ensure_web_secret() {
    if grep -q '^MBOT_WEB_SECRET=[^[:space:]]' "$ENV_FILE" 2>/dev/null; then
        return 0
    fi
    local secret
    secret="$(openssl rand -hex 32)" || {
        warn "$(L "生成 MBOT_WEB_SECRET 失败，面板重启后已登录会话仍会失效。" "Failed to generate MBOT_WEB_SECRET; logins will still be lost on panel restart.")"
        return 0
    }
    if ! sed -i '/^MBOT_WEB_SECRET=/d' "$ENV_FILE" 2>/dev/null; then
        warn "$(L "写 MBOT_WEB_SECRET 到 $ENV_FILE 失败，面板重启后已登录会话仍会失效。" "Failed to write MBOT_WEB_SECRET to $ENV_FILE; logins will still be lost on panel restart.")"
        return 0
    fi
    if ! printf '%s\n' "MBOT_WEB_SECRET=$secret" >> "$ENV_FILE" 2>/dev/null; then
        warn "$(L "写 MBOT_WEB_SECRET 到 $ENV_FILE 失败，面板重启后已登录会话仍会失效。" "Failed to write MBOT_WEB_SECRET to $ENV_FILE; logins will still be lost on panel restart.")"
        return 0
    fi
    chmod 600 "$ENV_FILE" 2>/dev/null || true
    info "$(L "已生成 MBOT_WEB_SECRET 并写入 $ENV_FILE（600 权限）；重启面板后已登录会话不再失效（首次切换会失效一次）。" "Generated MBOT_WEB_SECRET and wrote it to $ENV_FILE (mode 600); logins will survive panel restarts from now on (the first switch logs everyone out once).")"
}

# ---------- 守护 SSH 密钥（每套安装本机独立生成） ----------
# 仓库不含任何私钥：首次安装/升级时若 MBOT_GUARD_SSH_KEY 未配置，
# 在本机生成一把独有的 ed25519 密钥对（私钥 600、目录 700、公钥
# 644）并写入 env；已配置/已存在绝不覆盖。看门狗靠它 SSH 进实例，
# 公钥由建机流程自动加进新实例 authorized_keys。
ensure_guard_ssh_key() {
    local key_path=""
    if [ -f "$ENV_FILE" ]; then
        key_path="$(grep -m1 '^MBOT_GUARD_SSH_KEY=' "$ENV_FILE" 2>/dev/null | cut -d= -f2- || true)"
    fi
    if [ -z "$key_path" ]; then
        key_path="$INSTALL_DIR/.ssh/mbot_guard"
        if [ -f "$ENV_FILE" ]; then
            printf '%s\n' "MBOT_GUARD_SSH_KEY=$key_path" >> "$ENV_FILE" \
                && chmod 600 "$ENV_FILE" 2>/dev/null || true
        fi
    fi
    if [ -f "$key_path" ]; then
        chmod 700 "$(dirname "$key_path")" 2>/dev/null || true
        chmod 600 "$key_path" 2>/dev/null || true
        [ -f "$key_path.pub" ] && chmod 644 "$key_path.pub" 2>/dev/null || true
        info "$(L "守护密钥已配置（本机独立生成，复用现有，不覆盖）。" "Guard key already configured (generated locally for this install; reusing, never overwritten).")"
        return 0
    fi
    if ! command -v ssh-keygen >/dev/null 2>&1; then
        warn "$(L "系统里没有 ssh-keygen，守护密钥未生成；看门狗将显示未配置。" "ssh-keygen not found; guard key not generated, watchdog will show unconfigured.")"
        return 0
    fi
    mkdir -p "$(dirname "$key_path")" && chmod 700 "$(dirname "$key_path")"
    if ssh-keygen -t ed25519 -N "" -C "mbot-guard" -f "$key_path" >/dev/null 2>&1; then
        chmod 600 "$key_path"
        chmod 644 "$key_path.pub" 2>/dev/null || true
        ok "$(L "守护密钥已在本机独立生成（私钥 600，目录 700；仓库不含私钥）。" "Guard key generated locally for this install (private key 600, directory 700; the repo contains no private key).")"
    else
        warn "$(L "守护密钥生成失败；看门狗将显示未配置。" "Guard key generation failed; watchdog will show unconfigured.")"
    fi
}

# ---------- 环境文件 ----------
write_env_file() {
    [ -f "$ENV_FILE" ] && { info "$(L "环境文件已存在，不覆盖。" "Env file already exists; not overwriting.")"; return 0; }
    info "$(L "写入环境文件 $ENV_FILE（600 权限）…" "Writing env file $ENV_FILE (mode 600)...")"
    local secret hash hash_err
    secret="$(openssl rand -hex 32)"
    # Pass the password to Python via an env var to avoid shell quoting/escaping issues. 密码经环境变量传给 Python，避免 shell 引用转义问题。
    # PYTHONPATH must point at the install dir: the script's cwd is not necessarily /opt/mbot, and without it python -c cannot import web.auth. PYTHONPATH 必须指到安装目录：安装脚本的当前目录不一定是 /opt/mbot，python -c 不加 PYTHONPATH 就 import 不到 web.auth。
    # Error output goes to a mktemp file (0600), not a fixed /tmp path another user could pre-create. 错误输出走 mktemp 文件（0600），不用固定 /tmp 路径（别人能预先建同名文件）。
    hash_err="$(mktemp)"
    chmod 600 "$hash_err"
    if ! hash="$(MBOT_PW="$ADMIN_PASSWORD" PYTHONPATH="$INSTALL_DIR" \
        "$VENV_DIR/bin/python" -c \
        "import os; from web.auth import hash_password; print(hash_password(os.environ['MBOT_PW']))" \
        2>"$hash_err")"; then
        cat "$hash_err" >&2
        rm -f "$hash_err"
        die "$(L "生成密码哈希失败。" "Failed to generate the password hash.")"
    fi
    rm -f "$hash_err"
    [ -n "$hash" ] || die "$(L "生成密码哈希失败（空哈希）。" "Failed to generate the password hash (empty hash).")"
    # Compartment is derived from the OCI config's tenancy (the root compartment is the tenancy); when unreadable, omit the line (never write a placeholder again) and let the panel derive it from the tenancy at startup. compartment：从 OCI 配置的 tenancy 推导（根 compartment 即 tenancy）；读不到时不写这行（绝不再写占位符），面板启动时再从 tenancy 推导。
    local compartment_line=""
    local tenancy
    tenancy="$(read_tenancy_from_oci_config 2>/dev/null || true)"
    if [ -n "$tenancy" ]; then
        compartment_line="MBOT_COMPARTMENT_DEFAULT=$tenancy"
        info "$(L "从 OCI 配置读到 tenancy，已写入 MBOT_COMPARTMENT_DEFAULT。" "Read tenancy from the OCI config; wrote MBOT_COMPARTMENT_DEFAULT.")"
    else
        warn "$(L "未在 OCI 配置里找到 tenancy，未写 MBOT_COMPARTMENT_DEFAULT（面板会在你放好 OCI 配置后自动推导）。" "No tenancy found in the OCI config; MBOT_COMPARTMENT_DEFAULT not written (the panel will derive it automatically once you place the OCI config).")"
    fi
    install -m 600 /dev/null "$ENV_FILE"
    cat > "$ENV_FILE" <<EOF
# M_Bot runtime config (generated by install.sh, mode 600, do not share this file). M_Bot 运行配置（install.sh 生成，600 权限，不要分享此文件）。
MBOT_TELEGRAM_TOKEN=$TOKEN
MBOT_ALLOWED_USERS=$USER_ID
MBOT_WEB_PASSWORD_HASH=$hash
MBOT_WEB_SECRET=$secret
$compartment_line
MBOT_OCI_CLI=$VENV_DIR/bin/oci
MBOT_TGBOT_DATA_DIR=$INSTALL_DIR/tgbot/data
MBOT_WEB_DATA_DIR=$INSTALL_DIR/web/data
MBOT_GUARD_SSH_KEY=$INSTALL_DIR/.ssh/mbot_guard
EOF
    chmod 600 "$ENV_FILE"
    if [ "${GENERATED_PASSWORD:-0}" = "1" ]; then
        install -m 600 /dev/null "$ADMIN_PASSWORD_FILE"
        printf '%s\n' "$ADMIN_PASSWORD" > "$ADMIN_PASSWORD_FILE"
        chmod 600 "$ADMIN_PASSWORD_FILE"
    fi
    mkdir -p "$INSTALL_DIR/tgbot/data" "$INSTALL_DIR/web/data"
    chmod 700 "$INSTALL_DIR/tgbot/data" "$INSTALL_DIR/web/data" 2>/dev/null || true
    ok "$(L "环境文件已写入。" "Env file written.")"
}

# ---------- 统一配置文件 ----------
# Write the unified txt config (M_bot_config.conf: oci / cloudflare /
# bark, plus the reserved sections) when it does not exist yet. OCI
# profiles come from the OCI config file ($INSTALL_DIR/oci_config, if present;
# old ~/oci_config and ~/.oci/config are still read as fallbacks);
# Cloudflare credentials come from the CF_* shell vars gathered by
# prompt_config (env vars take priority over the [cloudflare] section
# of the OCI config); bark is left empty for the user to fill later.
# The file layout (with bilingual comments) comes from
# mbot_config.save_config, so the format lives in one place. Values
# pass to Python via env vars to avoid shell quoting issues.
# 写入统一配置文件（M_bot_config.conf：oci / cloudflare / bark 三节，
# 另加预留节），不存在时才写。OCI profile 从 OCI 配置文件
# （$INSTALL_DIR/oci_config，有的话；旧的 ~/oci_config 与 ~/.oci/config
# 仍作回退）读；Cloudflare 凭据从 prompt_config 收集
# 的 CF_* 变量来（环境变量优先于 OCI 配置里的 [cloudflare] 段）；
# bark 留空、用户以后填。文件排版（双语注释）由 mbot_config.save_config
# 生成，格式只在一处维护。值经环境变量传给 Python，避免 shell 引用
# 转义问题。注意：CF_API_TOKEN 在 txt 里没有位置，不写进去（它继续
# 留在 env 文件里经 systemd 生效）。
write_config_txt() {
    [ -f "$CONFIG_FILE" ] && { info "$(L "统一配置文件已存在，不覆盖。" "Unified config file already exists; not overwriting.")"; return 0; }
    info "$(L "写入统一配置文件 $CONFIG_FILE（600 权限）…" "Writing unified config file $CONFIG_FILE (mode 600)...")"
    CF_JSON_KEY="${CF_API_KEY:-}" \
    CF_JSON_EMAIL="${CF_EMAIL:-}" MBOT_CONFIG_PATH="$CONFIG_FILE" \
    MBOT_INSTALL_DIR="$INSTALL_DIR" \
    "$VENV_DIR/bin/python" - <<'PYEOF_INNER' || die "$(L "写入统一配置文件失败。" "Failed to write the unified config file.")"
import configparser
import os
import sys

sys.path.insert(0, os.environ["MBOT_INSTALL_DIR"])
import mbot_config

path = os.environ["MBOT_CONFIG_PATH"]
cfg = mbot_config.empty_config()
# OCI profiles from the OCI config file (first existing file wins).
oci_cfg = ""
for candidate in (os.path.join(os.environ["MBOT_INSTALL_DIR"],
                               "oci_config"),
                  os.path.expanduser("~/oci_config"),
                  os.path.expanduser("~/.oci/config")):
    if os.path.isfile(candidate):
        oci_cfg = candidate
        break
if oci_cfg:
    parser = configparser.ConfigParser(
        default_section="__oci_no_defaults__", interpolation=None)
    try:
        parser.read(oci_cfg, encoding="utf-8")
        for section in parser.sections():
            items = {k: v.strip() for k, v in parser.items(section)}
            if section.lower() == "cloudflare":
                if items.get("cf_key") and "key" not in cfg["cloudflare"]:
                    cfg["cloudflare"]["key"] = items["cf_key"]
                if items.get("cf_email") and "email" not in cfg["cloudflare"]:
                    cfg["cloudflare"]["email"] = items["cf_email"]
                continue
            cfg["oci"]["profiles"][section] = items
    except configparser.Error:
        pass
# Cloudflare credentials from the installer (env vars win).
if os.environ.get("CF_JSON_KEY"):
    cfg["cloudflare"]["key"] = os.environ["CF_JSON_KEY"]
if os.environ.get("CF_JSON_EMAIL"):
    cfg["cloudflare"]["email"] = os.environ["CF_JSON_EMAIL"]
mbot_config.save_config(cfg, path)
PYEOF_INNER
    ok "$(L "统一配置文件已写入 $CONFIG_FILE。" "Unified config file written to $CONFIG_FILE.")"
}

# ---------- systemd 单元 ----------
# Services that actually exist on this machine (panel always, bot only when installed). start/stop/restart/status/log/upgrade use this list to avoid calling systemctl on a missing bot service (which would error out). 本机上实际存在的 M_Bot 服务（面板一定有，机器人只在装了时有）。start/stop/restart/status/log/upgrade 都走它，避免对不存在的机器人服务调 systemctl（会报错退出）。
mbot_services() {
    printf '%s' "$WEB_SERVICE"
    if [ -f "/etc/systemd/system/${BOT_SERVICE}.service" ]; then
        printf ' %s' "$BOT_SERVICE"
    fi
}

running_services() {
    # On upgrade only restart services that are running or enabled: a service deliberately stopped and disabled (e.g. bot kept but unused) must not be pulled up on its own. 升级时只重启“在跑或已设自启”的服务：被特意停掉并禁用的服务（如机器人留着不用）不要擅自拉起来。
    local svc
    for svc in $(mbot_services); do
        if systemctl is-active -q "$svc" 2>/dev/null \
                || systemctl is-enabled -q "$svc" 2>/dev/null; then
            printf '%s ' "$svc"
        fi
    done
}

write_systemd_units() {
    # In update mode prompt_config did not run, so BOT_ENABLED is unset: decide from whether the env file has a Token. 更新模式下 prompt_config 没跑，BOT_ENABLED 未设：从 env 文件看有没有 Token 决定要不要机器人服务。
    # Note: grep defaults to BRE, where + in .+ is a literal plus that never matches; test non-empty with . only (an old regex used to delete the bot by mistake). 注意：grep 默认是 BRE，.+ 里的 + 是字面加号、永远匹配不到，所以只用 . 测“值非空”（旧正则曾把机器人误删）。
    if [ -z "${BOT_ENABLED:-}" ]; then
        if grep -q "^MBOT_TELEGRAM_TOKEN=." "$ENV_FILE" 2>/dev/null; then
            BOT_ENABLED=1
        elif [ -f "/etc/systemd/system/${BOT_SERVICE}.service" ] \
                && ! [ -f "$ENV_FILE" ]; then
            # Env file lost but the bot unit still exists: keep the bot, do not tear it down on our own. env 文件丢了但机器人单元还在：保留机器人，不擅自拆掉。
            BOT_ENABLED=1
        else
            BOT_ENABLED=0
        fi
    fi
    info "$(L "写入 systemd 单元（$WEB_SERVICE$([ "$BOT_ENABLED" = "1" ] && echo " / $BOT_SERVICE")）…" "Writing systemd units ($WEB_SERVICE$([ "$BOT_ENABLED" = "1" ] && echo " / $BOT_SERVICE")...)...")"
    cat > "/etc/systemd/system/${WEB_SERVICE}.service" <<EOF
[Unit]
Description=M_Bot web panel (FastAPI + uvicorn)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=${INSTALL_DIR}
Environment="PATH=${VENV_DIR}/bin:/usr/local/bin:/usr/bin:/bin"
Environment="SUPPRESS_LABEL_WARNING=True"
EnvironmentFile=${ENV_FILE}
# The panel and bot both read/write the env file through web/config.py's ENV_FILE (which defaults to the install dir); the installer env lives at $INSTALL_DIR/.mbot.env and must be pointed at explicitly, or account add/remove writes land in a stray file. 面板与机器人读写 env 文件都走 web/config.py 的 ENV_FILE（它默认指向安装目录）；安装版 env 在 $INSTALL_DIR/.mbot.env，必须显式指过去，否则删账号 env_removed:false、加账号写进 stray 文件。
Environment="MBOT_WEB_ENV_FILE=${ENV_FILE}"
Environment="MBOT_CONFIG_FILE=${CONFIG_FILE}"
ExecStart=${INSTALL_DIR}/scripts/mbot-web-start.sh ${INTERNAL_PORT}
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
    if [ "$BOT_ENABLED" = "1" ]; then
        cat > "/etc/systemd/system/${BOT_SERVICE}.service" <<EOF
[Unit]
Description=M_Bot Telegram Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=${INSTALL_DIR}
Environment="PATH=${VENV_DIR}/bin:/usr/local/bin:/usr/bin:/bin"
Environment="SUPPRESS_LABEL_WARNING=True"
EnvironmentFile=${ENV_FILE}
Environment="MBOT_WEB_ENV_FILE=${ENV_FILE}"
Environment="MBOT_CONFIG_FILE=${CONFIG_FILE}"
ExecStart=${VENV_DIR}/bin/python -m tgbot.bot
Restart=on-failure
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
        systemctl daemon-reload
        # Must use restart, not --now: in update mode the service is already running, --now does not restart it and the old process keeps running old code. 必须用 restart 不用 --now：更新模式下服务已在跑，--now 不重启，旧进程会一直跑旧代码。
        systemctl enable "$WEB_SERVICE" "$BOT_SERVICE" \
            || die "$(L "设置服务自启失败。" "Failed to enable services at boot.")"
        systemctl restart "$WEB_SERVICE" "$BOT_SERVICE" \
            || die "$(L "启动服务失败，请看 journalctl -u $WEB_SERVICE / -u $BOT_SERVICE。" "Failed to start services; see journalctl -u $WEB_SERVICE / -u $BOT_SERVICE.")"
        ok "$(L "服务已启动（开机自启）。" "Services started (enabled at boot).")"
        return 0
    fi
    if [ -f "/etc/systemd/system/${BOT_SERVICE}.service" ]; then
        systemctl stop "$BOT_SERVICE" 2>/dev/null || true
        systemctl disable "$BOT_SERVICE" 2>/dev/null || true
        rm -f "/etc/systemd/system/${BOT_SERVICE}.service"
        info "$(L "已停掉旧的机器人服务（本次只装面板）。" "Stopped the old bot service (panel only this time).")"
    fi
    systemctl daemon-reload
    systemctl enable "$WEB_SERVICE" \
        || die "$(L "设置面板服务自启失败。" "Failed to enable the panel service at boot.")"
    systemctl restart "$WEB_SERVICE" \
        || die "$(L "启动面板服务失败，请看 journalctl -u $WEB_SERVICE." "Failed to start the panel service; see journalctl -u $WEB_SERVICE.")"
    ok "$(L "面板服务已启动（开机自启）；未装机器人。" "Panel service started (enabled at boot); no bot installed.")"
}

# ---------- nginx 反代 ----------
# Panel nginx hardening (generic parts of the user's everyday Cloudreve reverse-proxy config for example.com). 面板 nginx 安全加固（用户常用 nginx.conf 的通用部分）。
# Source: the user's everyday Cloudreve reverse-proxy config (example.com). 来源：用户平时用的 Cloudreve 反代配置（example.com）。
# Only generic hardening is taken, not business-specific bits: the Cloudreve proxy address, the xray 8443 fallback, client_max_body_size 0 (panel uploads cap at 100m; 0 means unlimited). 只取通用加固项，不取业务专属项：Cloudreve 反代地址、xray 8443 回落、client_max_body_size 0（面板上传走 100m 上限，0 是无限上传）。
# Adds the missing security response headers (vuln test L-1) and blocks scanner crawlers. 修 ARM 漏洞测试 L-1（安全响应头全缺）并挡扫描器爬虫。
# NGINX_CONF is a vhost file under conf.d, included by nginx.conf's http block, so the map directives at the top of the file are in http context and legal. NGINX_CONF 是 conf.d 下的 vhost 文件，由 nginx.conf 的 http 块 include，所以文件顶部的 map 指令在 http 上下文，合法。
# Single-quoted definition: $ inside stays literal nginx variables when written to the config file. 单引号定义：内容里的 $ 是 nginx 变量，保持原样写进配置文件。
# NB: X-Frame-Options / X-Content-Type-Options / Referrer-Policy are
# deliberately NOT duplicated here: the app itself sets them
# (web/app.py _security_headers, DENY + nosniff + no-referrer). Adding
# them in nginx too made one response carry both DENY and SAMEORIGIN
# (conflicting) and nosniff twice (Sentinel recon 2026-11-30). nginx
# only adds the two headers the app does not set (HSTS, Permissions-Policy).
# 注意：X-Frame-Options / X-Content-Type-Options / Referrer-Policy
# 故意不在这里重复加——应用层自己会设（web/app.py _security_headers，
# DENY + nosniff + no-referrer）。nginx 再加一次会让同一响应同时带
# DENY 与 SAMEORIGIN（冲突）以及重复的 nosniff（2026-11-30 哨兵侦察）。
# nginx 只补应用层不设的两项（HSTS、Permissions-Policy）。

# Strip legacy duplicate security headers from an existing panel vhost:
# the app sets X-Frame-Options/X-Content-Type-Options/Referrer-Policy
# itself, old nginx configs added SAMEORIGIN etc. on top (conflicting
# double headers). Idempotent; reloads nginx only when something changed.
# 清理旧 vhost 里与应用层重复的安全头（双头冲突），幂等，有改动才 reload。
strip_duplicate_security_headers() {
    [ -f "$NGINX_CONF" ] || return 0
    if grep -Eq 'add_header[[:space:]]+(X-Frame-Options|X-Content-Type-Options|Referrer-Policy)' "$NGINX_CONF"; then
        sed -i -E '/add_header[[:space:]]+(X-Frame-Options|X-Content-Type-Options|Referrer-Policy)/d' "$NGINX_CONF"
        if nginx -t >/dev/null 2>&1; then
            nginx -s reload >/dev/null 2>&1 || systemctl reload nginx >/dev/null 2>&1 || true
            info "$(L "已清理 nginx 里与应用层重复的安全头（X-Frame-Options 等只留应用层 DENY）。" "Removed duplicate security headers from nginx (app layer owns them).")"
        else
            warn "$(L "清理重复安全头后 nginx 配置校验失败，请检查 $NGINX_CONF。" "nginx config check failed after header cleanup; check $NGINX_CONF.")"
        fi
    fi
}

NGINX_SECURITY_HEADERS='    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains; preload" always;
    add_header Permissions-Policy "geolocation=(), microphone=(), camera=()" always;'
NGINX_HTTP_MAPS='    # map 哈希桶：正则较长，默认 64 字节桶会溢出报错。
    map_hash_bucket_size 128;
    map_hash_max_size 512;

    # Real client IP (C-13): only a Cloudflare edge IP may vouch for the
    # client address, and only through the real_ip module. CF-Connecting-IP
    # is sent by Cloudflare, but a client talking to us directly can send
    # any CF-Connecting-IP value it likes, so the raw header must NEVER be
    # copied into X-Forwarded-For / X-Real-IP (the old map here did exactly
    # that, and the app then trusted the forged first XFF entry). The
    # ranges below are the published Cloudflare edge ranges
    # (https://www.cloudflare.com/ips-v4 and /ips-v6, verified 2026-11-30;
    # they change very rarely): behind CF, $remote_addr becomes the real
    # client IP; on a direct connection $remote_addr stays the direct peer
    # (production is DNS-only, no CF proxy in front). The proxy locations
    # then forward exactly $remote_addr, so a forged XFF entry never
    # reaches the app. 真实客户端 IP（C-13）：只有 Cloudflare 边缘节点
    # 才能证明客户端地址，且只能走 real_ip 模块。直连客户端也能伪造
    # CF-Connecting-IP 头，所以绝不能把该头原样抄进 XFF / X-Real-IP
    #（旧 map 就是这么做的）。下面是 Cloudflare 官方公布的边缘网段。
    set_real_ip_from 173.245.48.0/20;
    set_real_ip_from 103.21.244.0/22;
    set_real_ip_from 103.22.200.0/22;
    set_real_ip_from 103.31.4.0/22;
    set_real_ip_from 141.101.64.0/18;
    set_real_ip_from 108.162.192.0/18;
    set_real_ip_from 190.93.240.0/20;
    set_real_ip_from 188.114.96.0/20;
    set_real_ip_from 197.234.240.0/22;
    set_real_ip_from 198.41.128.0/17;
    set_real_ip_from 162.158.0.0/15;
    set_real_ip_from 104.16.0.0/13;
    set_real_ip_from 104.24.0.0/14;
    set_real_ip_from 172.64.0.0/13;
    set_real_ip_from 131.0.72.0/22;
    set_real_ip_from 2400:cb00::/32;
    set_real_ip_from 2606:4700::/32;
    set_real_ip_from 2803:f800::/32;
    set_real_ip_from 2405:b500::/32;
    set_real_ip_from 2405:8100::/32;
    set_real_ip_from 2a06:98c0::/29;
    set_real_ip_from 2c0f:f248::/32;
    real_ip_header CF-Connecting-IP;

    # Malicious-crawler filter (scanners only; generic library UAs like python/libwww/java are NOT blocked, so user scripts calling the panel API keep working). 恶意爬虫甄别（只拦扫描器；python/libwww/java 等通用库 UA 不拦，以免挡住用户用脚本调面板 API）。
    map $http_user_agent $is_bad_bot {
        default 0;
        "~*nmap|sqlmap|nikto|zgrab|masscan|shodan|fofa|censys|nuclei|scanner" 1;
    }'
NGINX_BAD_BOT_GUARD='        if ($is_bad_bot) { return 403; }'
# Is port 443 free for the panel (no non-nginx listener)? 443 空不空闲（有没有非 nginx 进程在监听）？
# Returns 0 (true) when 443 is free or only nginx holds it; 1 when another service (e.g. xray) holds it, or ss is missing.
# 443 空闲（或只有 nginx 在听）时返回 0；被别的服务（如 xray）占了、或没有 ss 命令时返回 1。
port_443_free() {
    if ! command_exists ss; then
        return 1
    fi
    ! ss -ltnp 2>/dev/null | grep ':443 ' | grep -qv nginx
}

# Preferred panel port: 443 (standard HTTPS) when free, else PANEL_PORT (9527).
# 面板优先端口：443 空闲时用 443（标准 HTTPS 端口），被占时回落 PANEL_PORT（9527）。
# Echoes the port number. 输出端口号。
pick_panel_port() {
    if port_443_free; then
        echo 443
    else
        echo "$PANEL_PORT"
    fi
}

# Default server: drop requests whose Host matches no panel vhost (C-20b).
# Without an explicit default, nginx routes any unknown Host to the panel
# server and the app builds Telegram login links from the attacker-supplied
# Host (C-20). Callers must emit this block FIRST in $NGINX_CONF (before
# the panel server) so nginx picks it as the default for the port.
# $1 = panel HTTPS port, $2 = cert fullchain, $3 = cert key. An ssl
# listener needs a cert even just to return 444. With no arguments only
# the port-80 block is emitted (ACME-only config, no HTTPS server).
# NOTE: the self-signed vhost deliberately gets NO default block here:
# its server_name _ accepts any Host by design (IP access has no known
# hostname), so an ssl default would drop every request including legit
# IP access; and it must not add a port-80 listener either, because the
# self-signed path is also the fallback when port 80 is held by another
# service (binding 80 would fail nginx startup).
# NOTE for the live config: if another conf file already defines a
# default_server on the same port, nginx fails to start with "duplicate
# default server" — remove the other one first.
nginx_default_server_block() {
    local https_port="${1:-}" crt="${2:-}" key="${3:-}"
    if [ -n "$https_port" ]; then
        cat <<EOF
# Default server (C-20b): unknown Host -> drop the connection (444).
server {
    listen ${https_port} ssl default_server;
    listen [::]:${https_port} ssl default_server;
    server_name _;
    ssl_certificate ${crt};
    ssl_certificate_key ${key};
    ssl_protocols TLSv1.2 TLSv1.3;
    return 444;
}
EOF
    fi
    cat <<EOF
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;
    return 444;
}
EOF
}

write_nginx_selfsigned() {
    local cert_dir="$SELFSIGN_DIR"
    local port="${PANEL_LISTEN_PORT:-$(pick_panel_port)}"
    mkdir -p "$cert_dir"
    if [ ! -f "$cert_dir/fullchain.pem" ] || [ ! -f "$cert_dir/privkey.pem" ]; then
        info "$(L "生成自签证书（有效期 10 年，仅用于加密传输）…" "Generating a self-signed cert (valid 10 years, for encryption only)...")"
        openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
            -keyout "$cert_dir/privkey.pem" \
            -out "$cert_dir/fullchain.pem" \
            -subj "/CN=$(hostname)" >/dev/null 2>&1 \
            || die "$(L "自签证书生成失败。" "Failed to generate the self-signed cert.")"
    fi
    cat > "$NGINX_CONF" <<EOF
# M_Bot panel reverse proxy (generated by install.sh, self-signed cert, listens on ${port}). M_Bot 面板反代（install.sh 生成，自签证书，监听 ${port}）。
${NGINX_HTTP_MAPS}
server {
    listen ${port} ssl;
    listen [::]:${port} ssl;
    server_name _;

    ssl_certificate ${cert_dir}/fullchain.pem;
    ssl_certificate_key ${cert_dir}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    server_tokens off;
${NGINX_SECURITY_HEADERS}

    client_max_body_size 100m;

    location / {
${NGINX_BAD_BOT_GUARD}
        proxy_pass http://127.0.0.1:${INTERNAL_PORT};
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_connect_timeout 60s;
    }
}
EOF
    nginx -t >/dev/null 2>&1 || die "$(L "nginx 配置校验失败，请检查 $NGINX_CONF。" "nginx config check failed; please check $NGINX_CONF.")"
    systemctl reload nginx 2>/dev/null || systemctl restart nginx \
        || die "$(L "nginx 重载失败，请看 journalctl -u nginx。" "nginx reload failed; see journalctl -u nginx.")"
    ok "$(L "nginx 反代已生效（自签证书，端口 ${port}）。" "nginx reverse proxy active (self-signed cert, port ${port}).")"
}

write_nginx_domain() {
    local domain="$1"
    # certbot only issues certs (certonly --webroot) and never edits the nginx config: we write the 443 vhost ourselves, because certbot --nginx fails its reload when 443 is held by xray and the issued cert would be wasted. certbot 只发证、不改 nginx 配置（certonly --webroot），443 的 vhost 我们自己写：certbot --nginx 会在 443 被 xray 占了时重载失败，证发了也白发。
    if command_exists ss; then
        local holder
        holder="$(ss -ltnp 2>/dev/null | grep ':80 ' | grep -v nginx | head -n 1 || true)"
        if [ -n "$holder" ]; then
            warn "$(L "80 端口已被占用：${holder}，域名证书验证不了，回落自签证书。" "Port 80 is taken by ${holder}; domain cert validation is impossible, falling back to a self-signed cert.")"
            CERT_OK=0
            write_nginx_selfsigned
            return 0
        fi
    fi
    if ! command_exists certbot; then
        info "$(L "安装 certbot（域名证书用）…" "Installing certbot (for domain certs)...")"
        wait_for_apt
        apt-get install -y -qq certbot >/dev/null 2>&1 \
            || warn "$(L "certbot 安装失败，只能用自签证书。" "certbot install failed; only a self-signed cert can be used.")"
    fi
    if command_exists certbot; then
        info "$(L "申请 Let's Encrypt 证书（域名 $domain，需该域名已解析到本机）…" "Requesting a Let's Encrypt cert (domain $domain; it must already resolve to this machine)...")"
        write_nginx_acme_vhost "$domain" || die "$(L "nginx 验证配置写入失败。" "Failed to write the nginx validation config.")"
        if certbot certonly --webroot -w "$ACME_WEBROOT" -d "$domain" \
                --non-interactive --agree-tos \
                --register-unsafely-without-email >/dev/null 2>&1; then
            # Reload nginx after renewal: certbot's own timer renews certs, but without a deploy hook nginx keeps serving the old cert. 续期后重载 nginx：certbot 自带定时续期（certbot.timer），不挂 deploy hook 的话续了新证 nginx 还在用旧证。
            mkdir -p /etc/letsencrypt/renewal-hooks/deploy
            printf '#!/bin/sh\nsystemctl reload nginx\n' \
                > /etc/letsencrypt/renewal-hooks/deploy/mbot-reload-nginx.sh
            chmod +x /etc/letsencrypt/renewal-hooks/deploy/mbot-reload-nginx.sh
            if write_nginx_domain_https "$domain" \
                    "/etc/letsencrypt/live/${domain}/fullchain.pem" \
                    "/etc/letsencrypt/live/${domain}/privkey.pem" 1; then
                ok "$(L "Let's Encrypt 证书已申请并生效。" "Let's Encrypt cert requested and active.")"
                CERT_OK=1
                CERT_KIND=domain
                return 0
            fi
        fi
        warn "$(L "certbot 申请证书失败（域名可能未解析到本机），回落自签证书。" "certbot failed to request the cert (the domain may not resolve to this machine); falling back to a self-signed cert.")"
    else
        warn "$(L "未装 certbot，回落自签证书。" "certbot is not installed; falling back to a self-signed cert.")"
    fi
    CERT_OK=0
    write_nginx_selfsigned
}

# ---------- lego（IP 证书 / Cloudflare DNS-01） ----------
# Read CF credentials from the [cloudflare] section of $INSTALL_DIR/oci_config (old fallbacks ~/oci_config, ~/.oci/config): cf_token / cf_key (cf_account_key) / cf_email. When usable, set CF_API_TOKEN / CF_API_KEY / CF_EMAIL and return 0, else return 1 (caller asks the user instead). 从 OCI 配置文件（$INSTALL_DIR/oci_config，旧版回退 ~/oci_config 与 ~/.oci/config）的 [cloudflare] 段读 CF 凭据：cf_token / cf_key（cf_account_key）/ cf_email。读到可用的就设 CF_API_TOKEN / CF_API_KEY / CF_EMAIL 三个变量并返回 0，否则返回 1（调用方改问用户）。
# Parsed with python3 (configparser, section names case-insensitive; install_deps already installed python3 and prompt_config runs after it). 用 python3 解析（configparser，段名大小写不敏感；install_deps 已装好 python3，prompt_config 在它之后跑）。
read_cf_from_oci_config() {
    local cfg=""
    for f in "$INSTALL_DIR/oci_config" "$HOME/oci_config" "$HOME/.oci/config"; do
        [ -f "$f" ] && cfg="$f" && break
    done
    [ -n "$cfg" ] || return 1
    local out
    out="$(python3 -c '
import configparser, sys
p = configparser.ConfigParser(interpolation=None)
try:
    p.read(sys.argv[1], encoding="utf-8")
except configparser.Error:
    sys.exit(1)
sec = next((s for s in p.sections() if s.lower() == "cloudflare"), None)
if not sec:
    sys.exit(1)
items = {k: v.strip() for k, v in p.items(sec)}
token = items.get("cf_token", "")
key = items.get("cf_key") or items.get("cf_account_key", "")
email = items.get("cf_email", "")
if not (token or (key and email)):
    sys.exit(1)
print(token)
print(key)
print(email)
' "$cfg" 2>/dev/null)" || return 1
    CF_API_TOKEN="$(printf '%s' "$out" | sed -n '1p')"
    CF_API_KEY="$(printf '%s' "$out" | sed -n '2p')"
    CF_EMAIL="$(printf '%s' "$out" | sed -n '3p')"
    return 0
}

# Read the tenancy OCID from the [DEFAULT] section of $INSTALL_DIR/oci_config (old fallbacks ~/oci_config, ~/.oci/config); the root compartment is the tenancy. Used at install time to fill MBOT_COMPARTMENT_DEFAULT instead of a placeholder (a placeholder makes the panel instance list 502 Invalid compartmentId and backup creation 404). 从 OCI 配置文件（$INSTALL_DIR/oci_config，旧版回退 ~/oci_config 与 ~/.oci/config）的 [DEFAULT] 段读 tenancy OCID（根 compartment 即 tenancy）。安装时用它填 MBOT_COMPARTMENT_DEFAULT，不再写占位符（占位符会让面板实例列表报 502 “Invalid compartmentId”、创建备份报 404）。
# Return 1 when unreadable (caller omits the line; the panel derives it from the tenancy at startup). 读不到时返回 1（调用方不写这行，面板启动时再从 tenancy 推导）。
# Note: configparser treats [DEFAULT] as the default section, so it must be renamed to be readable. 注意 configparser 默认把 [DEFAULT] 当默认段，必须换名才能读到。
read_tenancy_from_oci_config() {
    local cfg=""
    for f in "$INSTALL_DIR/oci_config" "$HOME/oci_config" "$HOME/.oci/config"; do
        [ -f "$f" ] && cfg="$f" && break
    done
    [ -n "$cfg" ] || return 1
    python3 -c '
import configparser, sys
p = configparser.ConfigParser(
    default_section="__oci_no_defaults__", interpolation=None)
try:
    p.read(sys.argv[1], encoding="utf-8")
except configparser.Error:
    sys.exit(1)
sec = next((s for s in p.sections() if s.lower() == "default"), None)
if not sec:
    sys.exit(1)
tenancy = dict(p.items(sec)).get("tenancy", "").strip()
if not tenancy:
    sys.exit(1)
print(tenancy)
' "$cfg" 2>/dev/null
}

load_cf_credentials() {
    CF_API_TOKEN="${MBOT_INSTALL_CF_API_TOKEN:-${CF_API_TOKEN:-}}"
    CF_API_KEY="${MBOT_INSTALL_CF_API_KEY:-${CF_API_KEY:-${CF_Key:-}}}"
    CF_EMAIL="${MBOT_INSTALL_CF_EMAIL:-${CF_EMAIL:-${CF_Email:-}}}"
    if [ -z "$CF_API_TOKEN" ] && [ -z "$CF_API_KEY" ]; then
        if read_cf_from_oci_config; then
            info "$(L "从 OCI 配置文件 [cloudflare] 段读到 Cloudflare 凭据，直接用它。" "Cloudflare credentials found in the [cloudflare] section of the OCI config file; using them directly.")"
        fi
    fi
    [ -n "$CF_API_TOKEN" ] && return 0
    [ -n "$CF_API_KEY" ] && [ -n "$CF_EMAIL" ] && return 0
    return 1
}

# ---------- Cloudflare DNS 自动绑定 ----------
# A domain must resolve to this machine before issuing a cert: when it does not (or points elsewhere), use Cloudflare credentials to create/update the A record to this machine, then wait for DNS to take effect. 域名解析到本机是发证的前提：域名还没解析（或指到别处）时，有 Cloudflare 凭据就自动建/改 A 记录指到本机，再等解析生效。
# Credentials via CF_API_TOKEN (Bearer) or CF_API_KEY + CF_EMAIL (X-Auth-Key). 凭据走 CF_API_TOKEN（Bearer）或 CF_API_KEY + CF_EMAIL（X-Auth-Key）。
# Failure only returns 1; the caller warns and continues (cert issuance then fails and falls back to self-signed; install is not interrupted). 失败只返回 1，调用方警告后继续（发证会失败并回落自签，不中断安装）。
cf_api() {
    # $1 method, $2 path, $3 JSON body (optional). Prints the response body on success. $1 方法，$2 路径，$3 JSON body（可空）。成功打印 response body。
    # Credentials NEVER go on the curl command line (C-11): argv is visible
    # to every local user via /proc/<pid>/cmdline while curl runs. They go
    # into an unpredictable 0600 temp --config file instead, which is
    # removed on every exit path (success, curl failure, mktemp failure).
    # 凭据绝不上 curl 命令行（C-11）：curl 运行期间，任何本地用户都
    # 能从 /proc/<pid>/cmdline 读到命令行参数。改走不可预测路径的
    # 0600 临时 --config 文件，成功、curl 失败、建文件失败都会删掉。
    local method="$1" path="$2" body="${3:-}"
    local cfg
    cfg="$(mktemp)" || return 1
    chmod 600 "$cfg" || { rm -f "$cfg"; return 1; }
    # A quote or newline in a credential would break out of the config
    # line and inject another curl directive: refuse instead of writing
    # it. Real CF tokens/keys/emails never contain those characters.
    # 凭据里带引号或换行会跳出 config 行、注入别的 curl 指令：直接
    # 拒绝写入。真实的 CF Token/Key/邮箱不会含这些字符。
    case "${CF_API_TOKEN:-}${CF_EMAIL:-}${CF_API_KEY:-}" in
        *\"* | *$'\n'*) rm -f "$cfg"; return 1 ;;
    esac
    if [ -n "${CF_API_TOKEN:-}" ]; then
        printf 'header = "Authorization: Bearer %s"\n' "$CF_API_TOKEN" > "$cfg"
    else
        printf 'header = "X-Auth-Email: %s"\nheader = "X-Auth-Key: %s"\n' \
            "$CF_EMAIL" "$CF_API_KEY" > "$cfg"
    fi
    local resp
    if [ -n "$body" ]; then
        resp="$(curl -s -m 20 -X "$method" --config "$cfg" \
            "https://api.cloudflare.com/client/v4$path" \
            -H "Content-Type: application/json" -d "$body" 2>/dev/null)"
    else
        resp="$(curl -s -m 20 -X "$method" --config "$cfg" \
            "https://api.cloudflare.com/client/v4$path" 2>/dev/null)"
    fi
    rm -f "$cfg"
    printf '%s' "$resp"
}

public_ip() {
    local ip
    ip="$(curl -s -m 5 https://api.ipify.org 2>/dev/null || true)"
    [ -n "$ip" ] || ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
    echo "$ip"
}

dns_points_here() {
    local domain="$1" ip="$2"
    [ -n "$ip" ] || return 1
    python3 - "$domain" "$ip" <<'PYEOF' 2>/dev/null
import socket, sys
try:
    sys.exit(0 if sys.argv[2] in socket.gethostbyname_ex(sys.argv[1])[2] else 1)
except Exception:
    sys.exit(1)
PYEOF
}

# Bind the domain to this machine: return 0 if already resolving here; otherwise create/update the A record with CF credentials (DNS-only, proxy OFF — proxying blocks http-01 validation), then wait up to 60 seconds for DNS to take effect. Return 0 means the domain now points at this machine. 域名自动绑定到本机：已解析到本机直接返回 0；否则有 CF 凭据就建/改 A 记录（DNS-only，不开代理——代理会挡 http-01 验证），然后最多等 60 秒看解析生效。返回 0 表示域名已指到本机。
ensure_dns_points_here() {
    local domain="$1"
    local ip
    ip="$(public_ip)"
    validate_domain "$domain" \
        || { warn "$(L "域名格式不合法：$domain" "Invalid domain format: $domain")"; return 1; }
    validate_ipv4 "$ip" \
        || { warn "$(L "公网 IP 格式不合法：$ip" "Invalid public IP format: $ip")"; return 1; }
    if dns_points_here "$domain" "$ip"; then
        ok "$(L "域名 $domain 已解析到本机 $ip。" "Domain $domain already resolves to this machine ($ip).")"
        return 0
    fi
    load_cf_credentials || {
        warn "$(L "域名 $domain 未解析到本机 $ip，且没有 Cloudflare 凭据自动绑定。" "Domain $domain does not resolve to this machine ($ip), and there are no Cloudflare credentials for auto-binding.")"
        warn "$(L "请手动添加 DNS A 记录：$domain → $ip（不开启 CF 代理），再重跑安装；本次先继续，证书可能申请失败并回落自签。" "Please manually add a DNS A record: $domain -> $ip (without CF proxy), then re-run the installer; continuing for now, but the cert request may fail and fall back to self-signed.")"
        return 1
    }
    info "$(L "域名 $domain 未解析到本机，正在用 Cloudflare API 自动绑定…" "Domain $domain does not resolve to this machine; auto-binding via the Cloudflare API...")"
    local zone="" zone_id="" rest="$domain"
    local resp
    while [ -n "$rest" ]; do
        resp="$(cf_api GET "/zones?name=$rest")"
        zone_id="$(printf '%s' "$resp" | python3 -c "import json,sys; r=json.load(sys.stdin).get('result') or []; print(r[0]['id'] if r else '')" 2>/dev/null || true)"
        if [ -n "$zone_id" ]; then
            zone="$rest"
            break
        fi
        rest="${rest#*.}"
        case "$rest" in
            *.*) : ;;
            *) rest="" ;;
        esac
    done
    [ -n "$zone_id" ] || { warn "$(L "Cloudflare 里找不到域名 $domain 所属的 zone（凭据权限不足或域名不在此账号下）。" "No zone for domain $domain found in Cloudflare (insufficient credential permissions, or the domain is not under this account).")"; return 1; }
    resp="$(cf_api GET "/zones/$zone_id/dns_records?type=A&name=$domain")"
    local rec_id
    rec_id="$(printf '%s' "$resp" | python3 -c "import json,sys; r=json.load(sys.stdin).get('result') or []; print(r[0]['id'] if r else '')" 2>/dev/null || true)"
    # Build the CF JSON with python json.dumps from argv, never by shell
    # string interpolation (a domain/IP with a quote would break out).
    # CF JSON 用 python json.dumps 从 argv 生成，绝不用 shell 字符串拼接
    #（域名/IP 里带引号会跳出 JSON）。
    local body
    body="$(python3 -c "import json,sys; print(json.dumps({'type':'A','name':sys.argv[1],'content':sys.argv[2],'ttl':120,'proxied':False}))" "$domain" "$ip")"
    if [ -n "$rec_id" ]; then
        resp="$(cf_api PUT "/zones/$zone_id/dns_records/$rec_id" "$body")"
    else
        resp="$(cf_api POST "/zones/$zone_id/dns_records" "$body")"
    fi
    local ok_flag
    ok_flag="$(printf '%s' "$resp" | python3 -c "import json,sys; print(json.load(sys.stdin).get('success', False))" 2>/dev/null || true)"
    [ "$ok_flag" = "True" ] || { warn "$(L "Cloudflare API 建/改 A 记录失败（见上面返回）。" "Cloudflare API failed to create/update the A record (see the response above).")"; return 1; }
    ok "$(L "DNS 记录已更新：$domain → $ip（DNS-only），等解析生效…" "DNS record updated: $domain -> $ip (DNS-only); waiting for it to take effect...")"
    local i
    for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
        dns_points_here "$domain" "$ip" && { ok "$(L "域名 $domain 解析已生效。" "Domain $domain now resolves.")"; return 0; }
        sleep 5
    done
    warn "$(L "DNS 记录已建，但 60 秒后解析仍未生效（可能是 DNS 缓存），证书申请可能失败。" "DNS record created, but it still has not taken effect after 60 seconds (possibly DNS caching); the cert request may fail.")"
    return 1
}

# Let's Encrypt issues certs for public IPs since 2026-01-15, but only shortlived (160 hours, ~6 days), and validation is http-01 (port 80) or tls-alpn-01 (port 443) only — no dns-01. certbot needs 5.4+ for IP certs, which Debian/Ubuntu apt cannot provide, so IP certs and Cloudflare DNS-01 both use lego (single-file Go binary, v4.22+ supports --profile; tested working with v5.7.0; --email may be empty, lego registers with noemail@example.com). Let's Encrypt 从 2026-01-15 起正式给公网 IP 发证，但只发 shortlived（有效期 160 小时，约 6 天），验证只能用 http-01（80 端口）或 tls-alpn-01（443 端口），不能用 dns-01。certbot 要 5.4+ 才支持 IP 证书，Debian/Ubuntu 的 apt 装不到这么新的版本，所以 IP 证书与 Cloudflare DNS-01 统一用 lego（单文件 Go 二进制，v4.22+ 支持 --profile，v5.7.0 实测可用；--email 可留空，lego 会用 noemail@example.com 注册账号）。
install_lego() {
    # A matching `--version` string alone does not prove the binary is
    # intact: a replaced binary only has to print the version number.
    # Re-verify the installed binary against the hash recorded at
    # verified-install time; a missing or mismatched record falls
    # through to a fresh verified download instead of trusting it.
    # 只凭 --version 打印版本号不能证明二进制没被换过：被替换的二进制
    # 只要会打印版本号就能蒙混过关。这里还要重验已装二进制的 SHA256
    # （与校验安装时记录的哈希比对），记录缺失或不符时重新下载校验安装。
    if [ -x "$LEGO_BIN" ] && "$LEGO_BIN" --version 2>/dev/null | grep -q "$LEGO_VERSION"; then
        if [ -f "$LEGO_SHA_FILE" ] \
            && [ -n "$(sha256sum "$LEGO_BIN" 2>/dev/null | awk '{print $1}')" ] \
            && [ "$(sha256sum "$LEGO_BIN" 2>/dev/null | awk '{print $1}')" = "$(cat "$LEGO_SHA_FILE" 2>/dev/null)" ]; then
            return 0
        fi
        warn "$(L "lego 已装且版本号相符，但二进制哈希记录缺失或不符（可能被替换），重新下载校验安装。" "lego is installed with a matching version, but its recorded binary hash is missing or mismatched (it may have been replaced); re-downloading with verification.")"
    fi
    local arch
    case "$(uname -m)" in
        x86_64|amd64) arch="amd64" ;;
        aarch64|arm64) arch="arm64" ;;
        *) warn "$(L "lego 不支持当前架构 $(uname -m)，只能用自签证书。" "lego does not support the current architecture $(uname -m); only a self-signed cert can be used.")"; return 1 ;;
    esac
    local url="https://github.com/go-acme/lego/releases/download/${LEGO_VERSION}/lego_${LEGO_VERSION}_linux_${arch}.tar.gz"
    local tmp
    tmp="$(mktemp -d)"
    info "$(L "下载 lego ${LEGO_VERSION}（${arch}）…" "Downloading lego ${LEGO_VERSION} (${arch})...")"
    if ! curl --proto '=https' --tlsv1.2 -f -sL -m 120 -o "$tmp/lego.tar.gz" "$url"; then
        warn "$(L "lego 下载失败，只能用自签证书。" "lego download failed; only a self-signed cert can be used.")"
        rm -rf "$tmp"
        return 1
    fi
    # Verify the official SHA256 before extracting (a tampered tarball
    # would install a malicious binary). 先验官方 SHA256 再解压（被篡改
    # 的包会装上恶意二进制）。
    local want=""
    case "$arch" in
        amd64) want="$LEGO_SHA256_AMD64" ;;
        arm64) want="$LEGO_SHA256_ARM64" ;;
    esac
    local got
    got="$(sha256sum "$tmp/lego.tar.gz" 2>/dev/null | awk '{print $1}')"
    if [ "$got" != "$want" ]; then
        warn "$(L "lego 校验失败（SHA256 不符，可能是下载损坏或被篡改），只能用自签证书。" "lego checksum mismatch (SHA256); only a self-signed cert can be used.")"
        rm -rf "$tmp"
        return 1
    fi
    if tar -xzf "$tmp/lego.tar.gz" -C "$tmp" lego 2>/dev/null \
            && install -m 755 "$tmp/lego" "$LEGO_BIN"; then
        rm -rf "$tmp"
        # Record the hash of the just-installed binary (extracted from
        # a tarball whose SHA256 was verified above) so later runs can
        # re-verify the installed binary instead of trusting --version.
        # 记录刚装好的二进制哈希（来自上面已验 tarball 哈希的包），供
        # 以后每次重验已装二进制，不再只信 --version。
        # 4a 审计建议（v2.29.2）：记录写入失败要明确报错，不能再
        # || true 静默吞掉。失败时不会留下不完整/不可信的安装状态：
        # 二进制本身已验过 tarball 哈希、装好的 lego 可用；记录缺失
        # 或为空时下次运行会重新下载校验安装（fail-safe，见函数开头
        # 的重验分支）。所以失败时明确 warn、仍返回 0，不因记录写
        # 失败就降级到自签证书；只要求记录文件最终非空才算写成功。
        local _lego_record_ok=1
        mkdir -p "$LEGO_DIR" 2>/dev/null || _lego_record_ok=0
        chmod 700 "$LEGO_DIR" 2>/dev/null || _lego_record_ok=0
        sha256sum "$LEGO_BIN" 2>/dev/null | awk '{print $1}' > "$LEGO_SHA_FILE" 2>/dev/null || _lego_record_ok=0
        [ -s "$LEGO_SHA_FILE" ] 2>/dev/null || _lego_record_ok=0
        chmod 600 "$LEGO_SHA_FILE" 2>/dev/null || _lego_record_ok=0
        if [ "$_lego_record_ok" != "1" ]; then
            warn "$(L "lego 二进制哈希记录写入失败（$LEGO_SHA_FILE）：下次运行将重新下载校验安装；本次安装的 lego 仍可用（tarball 哈希已验过）。" "Failed to write the lego binary hash record ($LEGO_SHA_FILE): the next run will re-download and re-verify lego; the lego installed this time is still usable (its tarball hash was verified).")"
        fi
        ok "$(L "lego 已安装：$("$LEGO_BIN" --version 2>/dev/null | head -n 1)" "lego installed: $("$LEGO_BIN" --version 2>/dev/null | head -n 1)")"
        return 0
    fi
    warn "$(L "lego 解压/安装失败，只能用自签证书。" "Failed to extract/install lego; only a self-signed cert can be used.")"
    rm -rf "$tmp"
    return 1
}

# lego credential file (mode 600, only the given variables; the CF token never enters shell history and is never printed; the renewal script sources it before each run). lego 凭据文件（600 权限，只放给定的变量；CF Token 不进 shell 历史、不打印；续期脚本每次跑之前 source 它）。
# lego's Cloudflare credential names: CF_DNS_API_TOKEN (token) or CF_API_KEY + CF_API_EMAIL (global key + email). lego 的 Cloudflare 凭据名：CF_DNS_API_TOKEN（Token）或 CF_API_KEY + CF_API_EMAIL（Global Key + 邮箱）。
write_lego_env() {
    mkdir -p "$LEGO_DIR"
    chmod 700 "$LEGO_DIR"
    {
        [ -n "${CF_API_TOKEN:-}" ] && printf 'CF_DNS_API_TOKEN=%s\n' "$CF_API_TOKEN"
        [ -n "${CF_API_KEY:-}" ] && printf 'CF_API_KEY=%s\n' "$CF_API_KEY"
        [ -n "${CF_EMAIL:-}" ] && printf 'CF_API_EMAIL=%s\n' "$CF_EMAIL"
    } > "$LEGO_DIR/env" || true
    chmod 600 "$LEGO_DIR/env"
}

# lego deploy hook: reload nginx after a cert is created/renewed so the new cert takes effect. lego deploy hook：证书创建/续期成功后重载 nginx，让新证书生效。
# Kept as a standalone script file to avoid a space-containing command string after --deploy-hook (easy to misquote when the renewal script builds the command). 单独存成脚本文件，避免 --deploy-hook 后面跟带空格的命令串（续期脚本里拼命令时引用容易错）。
write_lego_deploy_hook() {
    cat > "$LEGO_DIR/deploy-hook.sh" <<'EOF'
#!/bin/sh
# lego deploy hook (generated by install.sh): reload nginx after a cert update. lego deploy hook（install.sh 生成）：证书更新后重载 nginx。
systemctl reload nginx 2>/dev/null || systemctl restart nginx
EOF
    chmod 700 "$LEGO_DIR/deploy-hook.sh"
}

# Renewal script + cron: in lego v5, run doubles as renewal and skips when outside the renewal window; shortlived certs renew at half life (~3 days), so every 2 days is right. "$@" = the lego args used at issuance, as separate words (no word-splitting, no eval): they are %q-quoted into a bash array in the generated script and replayed verbatim on renewal; credentials are read from /etc/lego/env each time, never written into the script. 证书续期脚本 + cron：lego v5 里 run 兼续期，证书没到续期窗口时直接跳过；shortlived 证书默认剩一半寿命（约 3 天）时续，每 2 天跑一次正好。"$@" = 发证时的 lego 参数（分开传，不做分词、不 eval）：生成脚本里用 %q 转义后放进 bash 数组，续期原样重跑；凭据每次从 /etc/lego/env 读，不写进脚本。
write_renew_script() {
    local quoted_args=() a
    for a in "$@"; do
        quoted_args+=("$(printf '%q' "$a")")
    done
    cat > "$RENEW_SCRIPT" <<EOF
#!/bin/bash
# M_Bot cert renewal (generated by install.sh): IP certs last only 160 hours, run every 2 days; domain certs auto-renew before expiry; lego skips when outside the renewal window. M_Bot 证书续期（install.sh 生成）：IP 证书只有 160 小时有效期，每 2 天跑一次；域名证书到期前自动续；未到续期窗口时 lego 直接跳过。
set -euo pipefail
# Re-verify the lego binary before running it (M2): the binary is only
# trusted if its SHA256 still matches the hash recorded at verified-install
# time ($LEGO_SHA_FILE). On a missing record or a mismatch, skip the
# renewal and warn (fail-closed: never run a suspect binary).
# 续期前重验 lego 二进制（M2）：SHA256 必须与校验安装时记录的哈希一致才
# 跑；记录缺失或不符时跳过续期并告警（fail-closed：绝不执行可疑二进制）。
if [ ! -f $LEGO_SHA_FILE ] || [ "\$(sha256sum $LEGO_BIN 2>/dev/null | awk '{print \$1}')" != "\$(cat $LEGO_SHA_FILE 2>/dev/null)" ]; then
    echo "[\$(date '+%F %T')] WARNING: lego binary hash missing or mismatch (binary may have been replaced), skipping this renewal; check $LEGO_BIN and $LEGO_SHA_FILE, then reinstall lego manually." >&2
    exit 1
fi
[ -f $LEGO_DIR/env ] && set -a && . $LEGO_DIR/env && set +a || true
LEGO_ARGS=(${quoted_args[*]})
exec $LEGO_BIN run --path $LEGO_DIR --accept-tos "\${LEGO_ARGS[@]}"
EOF
    chmod 700 "$RENEW_SCRIPT"
    printf '0 3 */2 * * root %s >> /var/log/mbot-cert-renew.log 2>&1\n' \
        "$RENEW_SCRIPT" > "$RENEW_CRON"
    chmod 644 "$RENEW_CRON"
    ok "$(L "证书自动续期已设置（每 2 天凌晨 3 点）。" "Auto cert renewal scheduled (every 2 days at 03:00).")"
}

# Port-80 vhost for IP-cert validation: serves only ACME validation files, everything else 404 (the panel is not on port 80). server_name is the IP itself, because http-01 validation requests use the IP as Host and match exactly (other port-80 sites on the machine cannot steal the validation request). IP 证书验证用的 80 端口 vhost：只 serve ACME 验证文件，其余请求一律 404（面板不在 80 上）。server_name 写 IP 本身，http-01 的验证请求 Host 就是 IP，能精确匹配上（机器上若还有别的 80 端口站点也不会抢走验证请求）。
# Port-80 ACME validation vhost: serves only validation files, else 404. 80 端口的 ACME 验证 vhost：只 serve 验证文件，其余 404。
# server_name may be an IP (IP cert) or a domain (certbot http-01). server_name 可以是 IP（IP 证书）或域名（certbot http-01）。
write_nginx_acme_vhost() {
    local name="$1"
    validate_ipv4 "$name" || validate_domain "$name" \
        || { warn "$(L "server_name 格式不合法：$name" "Invalid server_name format: $name")"; return 1; }
    mkdir -p "$ACME_WEBROOT/.well-known/acme-challenge"
    cat > "$NGINX_CONF" <<EOF
# M_Bot panel reverse proxy (generated by install.sh, ACME validation in progress). M_Bot 面板反代（install.sh 生成，ACME 验证中）。
$(nginx_default_server_block)
server {
    listen 80;
    listen [::]:80;
    server_name ${name};

    location /.well-known/acme-challenge/ {
        root ${ACME_WEBROOT};
    }

    location / {
        return 404;
    }
}
EOF
    nginx -t >/dev/null 2>&1 || die "$(L "nginx 配置校验失败，请检查 $NGINX_CONF。" "nginx config check failed; please check $NGINX_CONF.")"
    systemctl reload nginx 2>/dev/null || systemctl restart nginx \
        || die "$(L "nginx 重载失败，请看 journalctl -u nginx。" "nginx reload failed; see journalctl -u nginx.")"
}

write_nginx_lego_ip() {
    local ip="$1"
    validate_ipv4 "$ip" \
        || { warn "$(L "IP 格式不合法：$ip" "Invalid IP format: $ip")"; return 1; }
    local port="${PANEL_LISTEN_PORT:-$(pick_panel_port)}"
    local crt="$LEGO_CERT_DIR/${ip}.crt" key="$LEGO_CERT_DIR/${ip}.key"
    [ -f "$crt" ] && [ -f "$key" ] \
        || { warn "$(L "lego 证书文件不存在：$crt" "lego cert file missing: $crt")"; return 1; }
    cat > "$NGINX_CONF" <<EOF
# M_Bot panel reverse proxy (generated by install.sh, Let's Encrypt IP cert, ${ip}). M_Bot 面板反代（install.sh 生成，Let's Encrypt IP 证书，${ip}）。
${NGINX_HTTP_MAPS}
$(nginx_default_server_block "$port" "$crt" "$key")
server {
    listen 80;
    listen [::]:80;
    server_name ${ip};

    location /.well-known/acme-challenge/ {
        root ${ACME_WEBROOT};
    }

    location / {
        return 404;
    }
}

server {
    listen ${port} ssl;
    listen [::]:${port} ssl;
    server_name ${ip};

    ssl_certificate ${crt};
    ssl_certificate_key ${key};
    ssl_protocols TLSv1.2 TLSv1.3;
    server_tokens off;
${NGINX_SECURITY_HEADERS}

    client_max_body_size 100m;

    location / {
${NGINX_BAD_BOT_GUARD}
        proxy_pass http://127.0.0.1:${INTERNAL_PORT};
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_connect_timeout 60s;
    }
}
EOF
    nginx -t >/dev/null 2>&1 || die "$(L "nginx 配置校验失败，请检查 $NGINX_CONF。" "nginx config check failed; please check $NGINX_CONF.")"
    systemctl reload nginx 2>/dev/null || systemctl restart nginx \
        || die "$(L "nginx 重载失败，请看 journalctl -u nginx。" "nginx reload failed; see journalctl -u nginx.")"
    ok "$(L "nginx 反代已生效（Let's Encrypt IP 证书，端口 ${port}）。" "nginx reverse proxy active (Let's Encrypt IP cert, port ${port}).")"
}

# Full config after a domain cert is issued (shared by lego cfdns and certbot http): panel on 443 ssl, or ${PANEL_PORT} when 443 is held by xray or similar (the cert stays valid; just include the port in the address); port 80 redirects. 域名拿到证书后的完整配置（lego cfdns 与 certbot http 共用）：面板走 443 ssl，443 已被 xray 之类服务占了时改走 ${PANEL_PORT}（证书照样有效，地址带端口就行）；80 端口做跳转。
# $1 domain, $2 cert fullchain, $3 private key, $4 whether to keep a validation entry on port 80 (certbot renewal uses webroot http-01, so port 80 must serve validation files; lego cfdns renews via DNS and needs none). $1 域名，$2 证书 fullchain，$3 私钥，$4 是否在 80 上留验证入口（certbot 续期用 webroot http-01，80 必须能 serve 验证文件；lego cfdns 续期走 DNS，不用留）。
# Sets CERT_PORT on success, returns 0; returns 1 on failure. 成功时设 CERT_PORT，返回 0；失败返回 1。
write_nginx_domain_https() {
    local domain="$1" crt="$2" key="$3" acme_on_80="${4:-0}"
    validate_domain "$domain" \
        || { warn "$(L "域名格式不合法：$domain" "Invalid domain format: $domain")"; return 1; }
    [ -f "$crt" ] && [ -f "$key" ] \
        || { warn "$(L "证书文件不存在：$crt" "Cert file missing: $crt")"; return 1; }
    local port="${PANEL_LISTEN_PORT:-$(pick_panel_port)}"
    local redirect="https://\$host\$request_uri"
    if [ "$port" != "443" ]; then
        warn "$(L "443 端口已被占用，面板改走 ${port} 端口。" "Port 443 is taken; the panel will use port ${port} instead.")"
        redirect="https://\$host:${port}\$request_uri"
    fi
    CERT_PORT="$port"
    local acme_location=""
    if [ "$acme_on_80" = "1" ]; then
        acme_location="    location /.well-known/acme-challenge/ {
        root ${ACME_WEBROOT};
    }
"
    fi
    cat > "$NGINX_CONF" <<EOF
# M_Bot panel reverse proxy (generated by install.sh, Let's Encrypt, domain ${domain}). M_Bot 面板反代（install.sh 生成，Let's Encrypt，域名 ${domain}）。
${NGINX_HTTP_MAPS}
$(nginx_default_server_block "$port" "$crt" "$key")
server {
    listen ${port} ssl;
    listen [::]:${port} ssl;
    server_name ${domain};

    ssl_certificate ${crt};
    ssl_certificate_key ${key};
    ssl_protocols TLSv1.2 TLSv1.3;
    server_tokens off;
${NGINX_SECURITY_HEADERS}

    client_max_body_size 100m;

    location / {
${NGINX_BAD_BOT_GUARD}
        proxy_pass http://127.0.0.1:${INTERNAL_PORT};
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_connect_timeout 60s;
    }
}

server {
    listen 80;
    listen [::]:80;
    server_name ${domain};
${acme_location}    location / {
        return 301 ${redirect};
    }
}
EOF
    nginx -t >/dev/null 2>&1 || die "$(L "nginx 配置校验失败，请检查 $NGINX_CONF。" "nginx config check failed; please check $NGINX_CONF.")"
    systemctl reload nginx 2>/dev/null || systemctl restart nginx \
        || die "$(L "nginx 重载失败，请看 journalctl -u nginx。" "nginx reload failed; see journalctl -u nginx.")"
    ok "$(L "nginx 反代已生效（Let's Encrypt 证书，域名 ${domain}，端口 ${port}）。" "nginx reverse proxy active (Let's Encrypt cert, domain ${domain}, port ${port}).")"
}

write_nginx_lego_domain() {
    local domain="$1"
    write_nginx_domain_https "$domain" \
        "$LEGO_CERT_DIR/${domain}.crt" "$LEGO_CERT_DIR/${domain}.key" 0
}

request_ip_cert() {
    local ip
    ip="$(curl -s -m 5 https://api.ipify.org 2>/dev/null || true)"
    [ -n "$ip" ] || { warn "$(L "拿不到公网 IP，只能用自签证书。" "Cannot get the public IP; only a self-signed cert can be used.")"; return 1; }
    validate_ipv4 "$ip" \
        || { warn "$(L "公网 IP 格式不合法：$ip，只能用自签证书。" "Public IP format is invalid: $ip; only a self-signed cert can be used.")"; return 1; }
    # Let's Encrypt does not issue certs for private/reserved addresses. Let's Encrypt 不给内网/保留地址发证。
    case "$ip" in
        10.*|172.1[6-9].*|172.2[0-9].*|172.3[0-1].*|192.168.*|127.*|0.*)
            warn "$(L "公网 IP 是内网地址 $ip，Let's Encrypt 不给内网 IP 发证，只能用自签证书。" "Public IP $ip is a private address; Let's Encrypt does not issue certs for private IPs, so only a self-signed cert can be used.")"
            return 1 ;;
    esac
    if command_exists ss; then
        local holder
        holder="$(ss -ltnp 2>/dev/null | grep ':80 ' | grep -v nginx | head -n 1 || true)"
        if [ -n "$holder" ]; then
            warn "$(L "80 端口已被占用：${holder}，IP 证书验证不了，只能用自签证书。" "Port 80 is taken by ${holder}; IP cert validation is impossible, so only a self-signed cert can be used.")"
            return 1
        fi
    fi
    install_lego || return 1
    write_lego_env
    write_lego_deploy_hook
    write_nginx_acme_vhost "$ip" || return 1
    info "$(L "申请 Let's Encrypt IP 证书（$ip，shortlived，有效期约 6 天，自动续期）…" "Requesting a Let's Encrypt IP cert ($ip, shortlived, valid ~6 days, auto-renewed)...")"
    local args=(--profile shortlived --http --http.webroot "$ACME_WEBROOT" -d "$ip" --deploy-hook "$LEGO_DIR/deploy-hook.sh")
    if ( [ -f "$LEGO_DIR/env" ] && set -a && . "$LEGO_DIR/env" && set +a || true; \
         "$LEGO_BIN" run --path "$LEGO_DIR" --accept-tos "${args[@]}" >/dev/null 2>&1 ); then
        write_renew_script "${args[@]}"
        if write_nginx_lego_ip "$ip"; then
            CERT_OK=1
            CERT_KIND=ip
            ok "$(L "Let's Encrypt IP 证书已生效（每 2 天自动续期）。" "Let's Encrypt IP cert active (auto-renewed every 2 days).")"
            return 0
        fi
    fi
    warn "$(L "IP 证书申请失败（可能 80 端口未对外放行），回落自签证书。" "IP cert request failed (port 80 may not be open to the outside); falling back to a self-signed cert.")"
    return 1
}

# Scrub + lock down lego's raw output log (4b, v2.29.2): the log is
# created by shell redirection, so it inherits the umask (typically
# 644); the parent /etc/lego is 700, but the file itself is now also
# forced to 600. lego does not echo credentials (the Cloudflare token
# / key only travel via env), but its error output can contain API
# error bodies, so the exact credential values are scrubbed out of
# the log before it is left on disk. Values are read from
# $LEGO_DIR/env inside python (never passed via argv, so they never
# appear in a process listing); python3 missing → only chmod, no scrub.
scrub_lego_log() {
    local log="$1"
    [ -f "$log" ] || return 0
    if command -v python3 >/dev/null 2>&1; then
        python3 - "$log" "$LEGO_DIR/env" <<'PYEOF' || true
import sys
log_path, env_path = sys.argv[1], sys.argv[2]
vals = []
try:
    with open(env_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            for key in ("CF_DNS_API_TOKEN=", "CF_API_KEY="):
                if line.startswith(key):
                    vals.append(line.split("=", 1)[1].strip().strip("'\""))
except OSError:
    pass
vals = [v for v in vals if len(v) >= 8]
if vals:
    with open(log_path, encoding="utf-8", errors="ignore") as f:
        text = f.read()
    for v in vals:
        text = text.replace(v, "[REDACTED]")
    with open(log_path, "w", encoding="utf-8") as f:
        f.write(text)
PYEOF
    fi
    chmod 600 "$log" 2>/dev/null || true
}

request_domain_cert_cfdns() {
    local domain="$1"
    validate_domain "$domain" \
        || { warn "$(L "域名格式不合法：$domain" "Invalid domain format: $domain")"; return 1; }
    install_lego || return 1
    write_lego_env
    write_lego_deploy_hook
    info "$(L "申请 Let's Encrypt 证书（域名 $domain，Cloudflare DNS 验证）…" "Requesting a Let's Encrypt cert (domain $domain, Cloudflare DNS validation)...")"
    # lego's DNS-01 propagation check uses the local system resolver by default; OCI's resolver (169.254.169.254) negative-caches new records for 1800 seconds, so cfdns always fails. Use public resolvers 1.1.1.1 / 8.8.8.8 instead. lego 的 DNS-01 传播检查默认走本机系统解析器；OCI 的解析器（169.254.169.254）对新建记录有 1800 秒负缓存，cfdns 必失败。改走公共解析器 1.1.1.1 / 8.8.8.8。
    local args=(--dns cloudflare --dns.resolvers 1.1.1.1:53,8.8.8.8:53 -d "$domain" --deploy-hook "$LEGO_DIR/deploy-hook.sh")
    # Keep a copy of lego's output as a log (for failure diagnosis; it used to go entirely to /dev/null, and the error misleadingly blamed token permissions when it was often a propagation-check timeout). lego 输出留一份日志（失败时定位用；以前全丢 /dev/null，报错还误导说 Token 权限不对，实际常是传播检查超时）。
    local lego_log="$LEGO_DIR/lego-last.log"
    if ( [ -f "$LEGO_DIR/env" ] && set -a && . "$LEGO_DIR/env" && set +a || true; \
         "$LEGO_BIN" run --path "$LEGO_DIR" --accept-tos "${args[@]}" >"$lego_log" 2>&1 ); then
        scrub_lego_log "$lego_log"
        write_renew_script "${args[@]}"
        if write_nginx_lego_domain "$domain"; then
            CERT_OK=1
            CERT_KIND=domain
            ok "$(L "Let's Encrypt 证书已生效（Cloudflare DNS 验证）。" "Let's Encrypt cert active (Cloudflare DNS validation).")"
            return 0
        fi
    fi
    scrub_lego_log "$lego_log"
    warn "$(L "Cloudflare DNS 验证失败（可能是 DNS 传播未完成、Token 权限不对或域名不在该账号下），详见 $lego_log，回落自签证书。" "Cloudflare DNS validation failed (DNS may not have propagated, the Token may lack permission, or the domain may not be under this account); see $lego_log. Falling back to a self-signed cert.")"
    return 1
}

setup_nginx() {
    # When 9527 is held by a non-nginx process: fine if the panel runs on 443 (443 free), just warn; otherwise the panel needs 9527 and cannot bind, so stop the holder first. 9527 已被非 nginx 进程占用时：443 空闲、面板走 443 就没关系，只警告；否则面板要走 9527，绑不上只能先停掉它。
    if command_exists ss; then
        local holder
        holder="$(ss -ltnp 2>/dev/null | grep ":${PANEL_PORT} " | head -n 1 || true)"
        if [ -n "$holder" ]; then
            case "$holder" in
                *nginx*) : ;;  # 已是我们自己的 nginx，重装时正常
                *)
                    if port_443_free; then
                        warn "$(L "端口 ${PANEL_PORT} 已被占用：${holder}。443 空闲，面板走 443，不影响。" "Port ${PANEL_PORT} is taken by ${holder}. Port 443 is free, so the panel will use 443; no impact.")"
                    else
                        die "$(L "端口 ${PANEL_PORT} 已被占用：${holder}。请先停掉它再安装。" "Port ${PANEL_PORT} is taken by ${holder}. Please stop it before installing.")"
                    fi
                    ;;
            esac
        fi
    fi
    # 面板优先走 443（标准 HTTPS 端口），被占时回落 PANEL_PORT（9527）；下面所有写配置的函数都用这个端口。
    PANEL_LISTEN_PORT="$(pick_panel_port)"
    if [ -n "${DOMAIN:-}" ]; then
        ensure_dns_points_here "$DOMAIN" || true
        if [ "${CERT_METHOD:-http}" = "cfdns" ]; then
            request_domain_cert_cfdns "$DOMAIN" || write_nginx_selfsigned
        else
            write_nginx_domain "$DOMAIN"
        fi
    else
        request_ip_cert || write_nginx_selfsigned
    fi
}

# SSH port: actual sshd listening port > sshd_config > 22. SSH 端口：sshd 实际监听端口 > sshd_config > 22。
detect_ssh_port() {
    local port=""
    if command_exists ss; then
        port="$(ss -tlnp 2>/dev/null | grep sshd | grep -oE ':[0-9]+' \
            | head -n 1 | tr -d ':' || true)"
    fi
    if [ -z "$port" ] && [ -r /etc/ssh/sshd_config ]; then
        port="$(grep -E '^Port ' /etc/ssh/sshd_config | awk '{print $2}' | head -n 1)"
    fi
    echo "${port:-22}"
}

# ---------- 本机防火墙 ----------
# Auto-detect the running firewall and open the ports this project needs: SSH port (current actual port) + 80 + 443 (with a domain) + 9527 (panel port). 自动识别在运行的防火墙类型并放行本项目需要的端口：SSH 端口（当前实际端口）+ 80 + 443（有域名时）+ 9527（面板端口）。
# Supports ufw / firewalld / nftables / iptables; when none is running, prefer enabling ufw (if installed), otherwise ports are open by default and this is skipped. 支持 ufw / firewalld / nftables / iptables；都没在跑时优先用 ufw（装了就启用），否则端口默认就是通的，跳过。
# Check order matters: on Debian 12+ UFW runs on an nft backend, so its chains appear in the nft ruleset — detect UFW first or UFW is misread as bare nft. 注意检测顺序：UFW 在 Debian 12+ 上走 nft 后端，nft ruleset 里有 ufw 的链——必须先认 UFW，否则会把 UFW 误判成裸 nft。
detect_firewall() {
    if command_exists ufw && ufw status 2>/dev/null | grep -q "Status: active"; then
        echo "ufw"; return 0
    fi
    if command_exists firewall-cmd && firewall-cmd --state 2>/dev/null | grep -q "^running$"; then
        echo "firewalld"; return 0
    fi
    if command_exists nft && nft list ruleset 2>/dev/null | grep -qE "table (inet|ip) filter"; then
        echo "nft"; return 0
    fi
    if command_exists iptables; then
        local policy
        policy="$(iptables -S INPUT 2>/dev/null | head -n 1 || true)"
        if [ "$policy" != "-P INPUT ACCEPT" ]; then
            echo "iptables"; return 0
        fi
        if iptables -S INPUT 2>/dev/null | grep -qE "^-A INPUT .*(-j DROP|-j REJECT)"; then
            echo "iptables"; return 0
        fi
    fi
    echo "none"
}

# Ports the panel needs (excluding SSH): 80 always + the panel's listen port (443 when free, else 9527). 面板需要的端口（不含 SSH）：80 始终 + 面板实际监听的端口（443 空闲时走 443，被占时走 9527）。
# Do not open 9527 when the panel uses 443: nothing listens on 9527 then, and opening it could expose someone else's service later. 面板走 443 时不放行 9527：那时 9527 上没东西，放行只会以后暴露别人的服务。
panel_ports() {
    local ports="80"
    local panel_port
    panel_port="$(pick_panel_port)"
    if [ "$panel_port" = "443" ]; then
        ports="$ports 443"
    else
        # 443 被占，面板回落 PANEL_PORT；只有它没被别的服务占时才放行。
        if ! command_exists ss || ! ss -ltnp 2>/dev/null | grep ":${PANEL_PORT} " | grep -qv nginx; then
            ports="$ports ${PANEL_PORT}"
        fi
    fi
    echo "$ports"
}

# Ports to open (space-separated): SSH always + panel ports. Port 80 is unconditional: IP-cert issuance and renewal need port 80. 需要放行的端口（空格分隔）：SSH 始终 + 面板端口。80 必须无条件：IP 证书验证（申请与续期）要用 80。
firewall_ports() {
    echo "$(detect_ssh_port) $(panel_ports)"
}

setup_firewall() {
    local fw
    fw="$(detect_firewall)"
    info "$(L "本机防火墙：$fw（放行 $(firewall_ports)）…" "Local firewall: $fw (opening $(firewall_ports))...")"
    case "$fw" in
        ufw) _firewall_ufw ;;
        firewalld) _firewall_firewalld ;;
        nft) _firewall_nft ;;
        iptables) _firewall_iptables ;;
        none)
            if command_exists ufw; then
                info "$(L "没有在运行的防火墙，用 ufw（启用它）。" "No firewall is running; using ufw (enabling it).")"
                _firewall_ufw
            else
                info "$(L "本机没有在运行的防火墙，端口默认都是通的，跳过。" "No firewall is running on this machine; ports are open by default, skipping.")"
            fi
            ;;
    esac
}

# UFW: open the SSH port first (actual sshd listening port > sshd_config > 22), or ufw enable locks us out. UFW：开启前先放行 SSH 端口（sshd 实际监听端口 > sshd_config > 22），否则 ufw enable 会把自己锁在外面。
# Explicit default policies (matches the user's VPS init script): deny incoming, allow outgoing. 显式收紧默认策略（与用户 VPS 初始化脚本一致）：入站默认拒绝、出站默认放行。
# No ufw reset here: it would wipe existing rules on a re-run/upgrade; only ensure the defaults and the allow rules exist (idempotent). 这里不做 ufw reset（会清空已有规则，升级重跑时危险）；只确保默认策略与放行规则存在（幂等）。
_firewall_ufw() {
    ufw default deny incoming >/dev/null 2>&1 || true
    ufw default allow outgoing >/dev/null 2>&1 || true
    local port
    for port in $(firewall_ports); do
        ufw allow "$port/tcp" >/dev/null 2>&1 || true
    done
    if ufw status 2>/dev/null | grep -q "Status: inactive"; then
        ufw --force enable >/dev/null 2>&1 || warn "$(L "ufw 开启失败，请手动检查。" "Failed to enable ufw; please check manually.")"
        ok "$(L "UFW 已开启（已放行 SSH + 面板端口）。" "UFW enabled (SSH + panel ports opened).")"
    else
        ok "$(L "UFW 规则已添加（防火墙本来就是开着的）。" "UFW rules added (the firewall was already on).")"
    fi
    # Oracle cloud images (Ubuntu) ship /etc/iptables/rules.v4 with an INPUT -j REJECT (only port 22 allowed) sitting ahead of UFW's chains: it blocks every UFW allow rule, so panel ports look like No route to host from outside while local curl works. The REJECT is redundant once UFW is on (UFW denies inbound by default), so remove it. Oracle 云镜像（Ubuntu）自带 /etc/iptables/rules.v4，INPUT 链里有一条 -j REJECT（只放行 22），位置在 UFW 的链前面，会把 UFW 的放行规则全部挡住——面板端口从外网看就是 No route to host，本机 curl 却正常。UFW 开启后这条 REJECT 是多余的（UFW 默认入站就是拒绝），删掉它。
    if ufw status 2>/dev/null | grep -q "Status: active"; then
        remove_shadow_reject 4
        remove_shadow_reject 6
    fi
}

_firewall_firewalld() {
    local port
    for port in $(firewall_ports); do
        firewall-cmd --permanent --add-port="$port/tcp" >/dev/null 2>&1 || true
    done
    firewall-cmd --reload >/dev/null 2>&1 || warn "$(L "firewalld 重载失败，请手动检查。" "firewalld reload failed; please check manually.")"
    ok "$(L "firewalld 规则已添加（--permanent，重启仍在）。" "firewalld rules added (--permanent, survives reboot).")"
}

# nftables: find the filter table's input chain and insert allow rules at its head (insert goes first, so a trailing drop cannot block them; existing rules are not duplicated). nftables：找到 filter 表的 input 链，在链首插入放行规则（insert 放最前面，避免被链尾的 drop 挡住；已有的不重复加）。
# When the filter table exists but has no input chain: an entirely empty table (no chains/rules, e.g. Ubuntu 24.04's table ip/ip6 filter {}) falls back to UFW (for persistent rules); a table with rules is left alone with a warning (it may hold user rules). filter 表存在但没有 input 链时：表全是空表（无任何链/规则，如 Ubuntu 24.04 的 table ip/ip6 filter {}）就回落到 UFW（规则持久化）；已有规则的表不动，只警告（可能有用户自定义规则）。
_firewall_nft() {
    local chain=""
    local table
    for table in "inet filter" "ip filter" "ip6 filter"; do
        if nft list chain $table input >/dev/null 2>&1; then
            chain="$table input"
            break
        fi
    done
    if [ -z "$chain" ]; then
        local has_rules=0
        for table in "inet filter" "ip filter" "ip6 filter"; do
            if nft list table $table 2>/dev/null | grep -qE "^[[:space:]]*(chain|set|map|flowtable|meter|quota|limit|counter)"; then
                has_rules=1
                break
            fi
        done
        if [ "$has_rules" = "0" ] && command_exists ufw; then
            info "$(L "nft filter 表是空的、没有 input 链，回落到 UFW 放行端口。" "The nft filter table is empty with no input chain; falling back to UFW to open ports.")"
            _firewall_ufw
            return 0
        fi
        warn "$(L "nft 有 filter 表但找不到 input 链，请手动放行端口。" "nft has a filter table but no input chain; please open the ports manually.")"
        return 0
    fi
    local port
    for port in $(firewall_ports); do
        if ! nft list chain $chain 2>/dev/null | grep -q "tcp dport $port accept"; then
            nft insert rule $chain tcp dport "$port" accept 2>/dev/null \
                || warn "$(L "nft 放行 $port 失败，请手动检查。" "Failed to open $port in nft; please check manually.")"
        fi
    done
    ok "$(L "nft 规则已添加。" "nft rules added.")"
    warn "$(L "nft 规则只在当前生效，重启后会丢（除非写进 /etc/nftables.conf）；建议改用 ufw 或 firewalld 管理。" "nft rules only apply until reboot (unless written to /etc/nftables.conf); consider using ufw or firewalld instead.")"
}

_firewall_iptables() {
    local port ipt
    for ipt in iptables ip6tables; do
        command_exists "$ipt" || continue
        for port in $(firewall_ports); do
            "$ipt" -C INPUT -p tcp --dport "$port" -j ACCEPT >/dev/null 2>&1 \
                || "$ipt" -I INPUT -p tcp --dport "$port" -j ACCEPT >/dev/null 2>&1 \
                || warn "$(L "$ipt 放行 $port 失败，请手动检查。" "Failed to open $port with $ipt; please check manually.")"
        done
    done
    ok "$(L "iptables 规则已添加。" "iptables rules added.")"
    warn "$(L "iptables 规则只在当前生效，重启后会丢（除非装了 iptables-persistent 或写进 /etc/iptables/rules.v4）；建议改用 ufw 或 firewalld 管理。" "iptables rules only apply until reboot (unless iptables-persistent is installed or they are written to /etc/iptables/rules.v4); consider using ufw or firewalld instead.")"
}

# ---------- 网络优化（TCP 缓冲 + BBR） ----------
# 2026-11-27 实测：跨太平洋 166ms 延迟下单流只有 120–140 Mbps，根因是 TCP 窗口太小
# （跑满 1Gbps 需约 20MB 窗口，系统默认最大仅约 6MB）。调大缓冲后单流 iperf3 从 141 → 832 Mbps。
# BBR：有 tcp_bbr 模块时切到 BBR + fq；模块不存在时保持 cubic（缓冲优化仍生效，
# 实测 BBR 与 cubic + 大缓冲在裸链路上基本相同，约 825 Mbps）。
# 全部写 /etc/sysctl.conf 与 /etc/modules 持久化；重复跑不重复写（幂等），装机与升级都跑。
persist_sysctl() {
    local key="$1" val="$2"
    local esc_key="${key//./\\.}"
    if grep -q "^${esc_key}=" /etc/sysctl.conf 2>/dev/null; then
        sed -i "s|^${esc_key}=.*|${key}=${val}|" /etc/sysctl.conf
    else
        echo "${key}=${val}" >> /etc/sysctl.conf
    fi
}

setup_bbr() {
    info "$(L "网络优化（TCP 缓冲 + BBR）…" "Network tuning (TCP buffers + BBR)...")"
    local kv key val
    for kv in "net.core.rmem_max=67108864" "net.core.wmem_max=67108864" \
              "net.ipv4.tcp_rmem=4096 87380 67108864" "net.ipv4.tcp_wmem=4096 65536 67108864" \
              "net.core.netdev_max_backlog=250000"; do
        key="${kv%%=*}"; val="${kv#*=}"
        sysctl -w "$key=$val" >/dev/null 2>&1 || true
        persist_sysctl "$key" "$val"
    done
    if modprobe tcp_bbr 2>/dev/null && sysctl -n net.ipv4.tcp_available_congestion_control 2>/dev/null | grep -qw bbr; then
        sysctl -w net.core.default_qdisc=fq >/dev/null 2>&1 || true
        sysctl -w net.ipv4.tcp_congestion_control=bbr >/dev/null 2>&1 || true
        persist_sysctl "net.core.default_qdisc" "fq"
        persist_sysctl "net.ipv4.tcp_congestion_control" "bbr"
        grep -qx "tcp_bbr" /etc/modules 2>/dev/null || echo "tcp_bbr" >> /etc/modules
        ok "$(L "网络优化完成：TCP 缓冲已调大，已切 BBR + fq。" "Network tuning done: TCP buffers enlarged, switched to BBR + fq.")"
    else
        info "$(L "无 tcp_bbr 模块，保持 cubic（TCP 缓冲优化仍生效）。" "No tcp_bbr module; keeping cubic (TCP buffer tuning still applies).")"
    fi
}

# ---------- Fail2Ban（SSH 防爆破，端口自动识别） ----------
# SSH 端口自动识别：sshd 实际监听端口 > sshd_config > 22（与防火墙共用 detect_ssh_port）。
# 配置照用户 VPS 初始化脚本：默认 bantime 60000 / findtime 600 / maxretry 1，
# sshd 段 bantime 864000 / findtime 60000 / maxretry 2，backend systemd，
# 封禁动作跟防火墙走（ufw 在就用 ufw，否则 iptables-multiport）。
# fail2ban 由 install_deps 装好；这里只写配置并启用。失败只警告，不中断安装。
setup_fail2ban() {
    command_exists fail2ban-server || { info "$(L "未装 fail2ban，跳过 Fail2Ban 配置。" "fail2ban is not installed; skipping Fail2Ban setup.")"; return 0; }
    local ssh_port banaction
    ssh_port="$(detect_ssh_port)"
    banaction="iptables-multiport"
    command_exists ufw && banaction="ufw"
    mkdir -p /etc/fail2ban
    printf '%s\n' \
        "[DEFAULT]" \
        "ignoreip = 127.0.0.1/8" \
        "bantime = 60000" \
        "findtime = 600" \
        "maxretry = 1" \
        "backend = systemd" \
        "banaction = $banaction" \
        "action = %(action_)s" \
        "" \
        "[sshd]" \
        "enabled = true" \
        "port = $ssh_port" \
        "bantime = 864000" \
        "findtime = 60000" \
        "maxretry = 2" \
        > /etc/fail2ban/jail.local
    systemctl enable fail2ban >/dev/null 2>&1 || true
    if systemctl restart fail2ban >/dev/null 2>&1; then
        ok "$(L "Fail2Ban 已配置并启动（sshd 端口 $ssh_port，封禁动作 $banaction）。" "Fail2Ban configured and started (sshd port $ssh_port, ban action $banaction).")"
    else
        warn "$(L "Fail2Ban 启动失败，请手动检查（systemctl status fail2ban）。" "Fail2Ban failed to start; please check manually (systemctl status fail2ban).")"
    fi
}

# ---------- 云端安全列表（OCI） ----------
# The local firewall is not enough: the OCI instance's security list (security group) must also allow 80/443/9527, or traffic still cannot reach the panel from outside. Added automatically here via the OCI API. 本机防火墙开了还不够：OCI 实例的安全列表（安全组）那层也要放行 80/443/9527，否则外网照样进不来。这里经 OCI API 自动加规则。
# Only on OCI (confirmed by reading instance metadata); auth prefers the existing OCI config file ($INSTALL_DIR/oci_config), falling back to instance principal (needs a dynamic group + policy). 只在 OCI 上跑（读实例元数据确认）；认证优先用已有的 OCI 配置文件（$INSTALL_DIR/oci_config），没有时试实例主体（需动态组 + 策略）。
# Any step failing only warns and prints manual steps; install is not interrupted. 任何一步失败都只警告 + 打印手动操作步骤，安装不中断。
open_cloud_ports() {
    local meta
    meta="$(curl -s -m 3 http://169.254.169.254/opc/v1/instance/ 2>/dev/null || true)"
    [ -n "$meta" ] || { info "$(L "不是 OCI 实例（无元数据服务），跳过云端放行。" "Not an OCI instance (no metadata service); skipping cloud-side opening.")"; return 0; }
    echo "$meta" | grep -q "ocid1.instance" || { info "$(L "元数据不是 OCI 格式，跳过云端放行。" "Metadata is not OCI format; skipping cloud-side opening.")"; return 0; }
    local oci_bin="$VENV_DIR/bin/oci"
    [ -x "$oci_bin" ] || { warn "$(L "OCI CLI 不在 $oci_bin，跳过云端放行。" "OCI CLI not found at $oci_bin; skipping cloud-side opening.")"; return 0; }
    local ports
    ports="$(panel_ports)"
    info "$(L "OCI 实例：检查云端安全列表是否放行 $ports …" "OCI instance: checking whether the cloud security list opens $ports...")"
    if _oci_open_ports "$oci_bin" "$ports"; then
        CLOUD_OPENED=1
        return 0
    fi
    CLOUD_OPENED=0
    warn "$(L "云端放行没完成（见上面原因），请手动在 OCI 控制台放行：" "Cloud-side opening did not complete (see the reason above); please open it manually in the OCI console:")"
    warn "$(L "  Networking → VCN → 子网 → 安全列表 → 添加入站规则：来源 0.0.0.0/0，TCP 目标端口 $ports。" "  Networking -> VCN -> Subnet -> Security List -> add an ingress rule: source 0.0.0.0/0, TCP destination ports $ports.")"
    return 0
}

_oci_open_ports() {
    local oci_bin="$1" ports="$2"
    local auth_args=""
    if [ ! -f "$INSTALL_DIR/oci_config" ] && [ ! -f "$HOME/oci_config" ] && [ ! -f "$HOME/.oci/config" ]; then
        auth_args="--auth instance_principal"
    fi
    export SUPPRESS_LABEL_WARNING=True
    local vnic_id
    vnic_id="$(curl -s -m 3 http://169.254.169.254/opc/v1/vnics/ 2>/dev/null \
        | python3 -c "import json,sys; print(json.load(sys.stdin)[0]['vnicId'])" 2>/dev/null || true)"
    [ -n "$vnic_id" ] || { warn "$(L "读不到主网卡 ID（元数据异常）。" "Cannot read the primary VNIC ID (metadata error).")"; return 1; }
    local vnic
    vnic="$("$oci_bin" $auth_args network vnic get --vnic-id "$vnic_id" --output json 2>/dev/null)" \
        || { warn "$(L "OCI API 调用失败（无可用认证：既没有 OCI 配置文件，实例主体也没配动态组/策略）。" "OCI API call failed (no usable auth: neither an OCI config file nor an instance principal with a dynamic group/policy).")"; return 1; }
    local subnet_id nsg_ids
    subnet_id="$(printf '%s' "$vnic" | python3 -c "import json,sys; print(json.load(sys.stdin)['data']['subnet-id'])" 2>/dev/null || true)"
    nsg_ids="$(printf '%s' "$vnic" | python3 -c "import json,sys; print(' '.join(json.load(sys.stdin)['data'].get('nsg-ids') or []))" 2>/dev/null || true)"
    [ -n "$subnet_id" ] || { warn "$(L "读不到子网 ID。" "Cannot read the subnet ID.")"; return 1; }
    if [ -n "$nsg_ids" ]; then
        # When the VNIC has an NSG attached, security-list rules do not apply; add NSG rules instead (additive). 网卡挂了 NSG 时安全列表规则不生效，只加 NSG 规则（additive）。
        local nsg
        for nsg in $nsg_ids; do
            _oci_add_nsg_rules "$oci_bin" "$auth_args" "$nsg" "$ports" || return 1
        done
        return 0
    fi
    local sl_ids
    sl_ids="$("$oci_bin" $auth_args network subnet get --subnet-id "$subnet_id" --output json 2>/dev/null \
        | python3 -c "import json,sys; print(' '.join(json.load(sys.stdin)['data'].get('security-list-ids') or []))" 2>/dev/null || true)"
    [ -n "$sl_ids" ] || { warn "$(L "读不到安全列表 ID。" "Cannot read the security list ID.")"; return 1; }
    local sl
    for sl in $sl_ids; do
        _oci_add_sl_rules "$oci_bin" "$auth_args" "$sl" "$ports" || return 1
    done
    return 0
}

# Given the existing ingress rules JSON and a port list, output the completed rules JSON. 给定现有 ingress 规则 JSON 与端口列表，输出补齐后的规则 JSON。
# With $3 = "nsg", output only the new rules (NSG rules add is incremental) and include the direction field; otherwise output the full set (security-list update replaces the whole list). $3 = "nsg" 时只输出新增的规则（NSG rules add 是增量的），并带 direction 字段；默认输出全量（安全列表 update 是全量替换）。
# When everything is already allowed, output nothing and exit 2 (caller skips the API call). 全部已放行时不输出、退出 2（调用方据此跳过 API 调用）。
# Already-allowed means: source 0.0.0.0/0 with protocol=all, or a TCP rule whose port range covers the port (no tcp-options means all TCP ports); NSG rules only consider direction=INGRESS. 已放行的判定：来源 0.0.0.0/0 且 protocol=all（全协议），或 TCP 规则的端口范围覆盖该端口（无 tcp-options 视为全部 TCP 端口）；NSG 规则只看 direction=INGRESS 的。
_oci_rules_with_ports() {
    python3 - "$1" "$2" "${3:-}" <<'PYEOF'
import json, sys
rules = json.loads(sys.argv[1] or "[]")
ports = [int(p) for p in sys.argv[2].split()]
nsg_mode = len(sys.argv) > 3 and sys.argv[3] == "nsg"

def covered(port):
    for r in rules:
        if r.get("direction") not in (None, "INGRESS"):
            continue
        if r.get("source") != "0.0.0.0/0":
            continue
        if r.get("protocol") == "all":
            return True
        if r.get("protocol") != "6":
            continue
        opts = r.get("tcp-options") or {}
        rng = opts.get("destination-port-range") or {}
        if not rng:
            return True
        if rng.get("min", 0) <= port <= rng.get("max", 65535):
            return True
    return False

missing = [p for p in ports if not covered(p)]
if not missing:
    sys.exit(2)
added = []
for p in missing:
    rule = {"source": "0.0.0.0/0", "source-type": "CIDR_BLOCK",
            "protocol": "6", "description": "M_Bot panel",
            "is-stateless": False,
            "tcp-options": {"destination-port-range": {"min": p, "max": p}}}
    if nsg_mode:
        rule["direction"] = "INGRESS"
    added.append(rule)
out = added if nsg_mode else rules + added
# update only accepts clean fields: strip null option keys from the GET response. update 只接受干净的字段：去掉 GET 返回的 null 选项键。
clean = [{k: v for k, v in r.items() if v is not None} for r in out]
print(json.dumps(clean))
PYEOF
}

_oci_add_sl_rules() {
    local oci_bin="$1" auth_args="$2" sl_id="$3" ports="$4"
    local current new_rules rc
    current="$("$oci_bin" $auth_args network security-list get --security-list-id "$sl_id" --output json 2>/dev/null \
        | python3 -c "import json,sys; print(json.dumps(json.load(sys.stdin)['data'].get('ingress-security-rules') or []))" 2>/dev/null || true)"
    [ -n "$current" ] || { warn "$(L "读安全列表失败。" "Failed to read the security list.")"; return 1; }
    new_rules="$(_oci_rules_with_ports "$current" "$ports")"
    rc=$?
    if [ "$rc" = "2" ]; then
        ok "$(L "云端安全列表已放行 $ports，无需改动。" "Cloud security list already opens $ports; no change needed.")"
        return 0
    fi
    [ "$rc" = "0" ] || { warn "$(L "生成安全列表规则失败。" "Failed to build the security list rules.")"; return 1; }
    "$oci_bin" $auth_args network security-list update --security-list-id "$sl_id" \
        --ingress-security-rules "$new_rules" --force >/dev/null 2>&1 \
        || { warn "$(L "更新安全列表失败（权限不足或 API 错误）。" "Failed to update the security list (insufficient permissions or an API error).")"; return 1; }
    ok "$(L "云端安全列表已放行 $ports。" "Cloud security list now opens $ports.")"
    return 0
}

_oci_add_nsg_rules() {
    local oci_bin="$1" auth_args="$2" nsg_id="$3" ports="$4"
    local current new_rules rc
    current="$("$oci_bin" $auth_args network nsg rules list --nsg-id "$nsg_id" --output json 2>/dev/null \
        | python3 -c "import json,sys; print(json.dumps(json.load(sys.stdin).get('data') or []))" 2>/dev/null || true)"
    [ -n "$current" ] || { warn "$(L "读 NSG 规则失败。" "Failed to read the NSG rules.")"; return 1; }
    new_rules="$(_oci_rules_with_ports "$current" "$ports" "nsg")"
    rc=$?
    if [ "$rc" = "2" ]; then
        ok "$(L "云端 NSG 已放行 $ports，无需改动。" "Cloud NSG already opens $ports; no change needed.")"
        return 0
    fi
    [ "$rc" = "0" ] || { warn "$(L "生成 NSG 规则失败。" "Failed to build the NSG rules.")"; return 1; }
    "$oci_bin" $auth_args network nsg rules add --nsg-id "$nsg_id" \
        --security-rules "$new_rules" >/dev/null 2>&1 \
        || { warn "$(L "更新 NSG 失败（权限不足或 API 错误）。" "Failed to update the NSG (insufficient permissions or an API error).")"; return 1; }
    ok "$(L "云端 NSG 已放行 $ports。" "Cloud NSG now opens $ports.")"
    return 0
}

# Remove the image-shipped INPUT REJECT rule that sits ahead of UFW's chains. 删掉镜像自带的、挡在 UFW 链前面的 INPUT REJECT 规则。
# Only the INPUT rule; FORWARD and InstanceServices (OCI metadata service) are untouched. 只删 INPUT 那条；FORWARD 与 InstanceServices（OCI 元数据服务）不动。
# $1: 4 or 6. $1: 4 或 6。
remove_shadow_reject() {
    local ver="$1" ipt rules
    if [ "$ver" = "6" ]; then
        ipt="ip6tables"; rules="/etc/iptables/rules.v6"
    else
        ipt="iptables"; rules="/etc/iptables/rules.v4"
    fi
    command_exists "$ipt" || return 0
    # 找第一条 REJECT 的行号；先遇到 ufw-* 跳转说明 REJECT 在 UFW 后面，
    # 挡不住 UFW 的规则，不用管。
    local n
    n="$("$ipt" -L INPUT --line-numbers -n 2>/dev/null \
        | awk '$1 ~ /^[0-9]+$/ { if ($2 == "REJECT") { print $1; exit } if ($2 ~ /^ufw-/) exit }')"
    [ -n "$n" ] || return 0
    info "$(L "发现镜像自带的 iptables REJECT 规则（第 $n 行）挡住了 UFW，正在清理…" "Found the image's built-in iptables REJECT rule (line $n) blocking UFW; cleaning it up...")"
    # Before deleting anything, back up the live ruleset with iptables-save
    # to a timestamped file (so a bad delete can be rolled back).
    # 删规则之前先用 iptables-save 把当前规则备份到带时间戳的文件（删错
    # 了能恢复）。
    local stamp backup_file
    stamp="$(date +%Y%m%d-%H%M%S)"
    backup_file="/etc/iptables/${ipt}-save.bak.$stamp"
    mkdir -p /etc/iptables 2>/dev/null || true
    if "${ipt}-save" > "$backup_file" 2>/dev/null; then
        chmod 600 "$backup_file"
        info "$(L "已备份当前 $ipt 规则到 $backup_file。" "Current $ipt rules backed up to $backup_file.")"
    else
        warn "$(L "$ipt 规则备份失败（继续清理，删错后需手动恢复）。" "Failed to back up $ipt rules (continuing cleanup; a bad delete would need manual recovery).")"
    fi
    "$ipt" -D INPUT "$n" 2>/dev/null || warn "$(L "删除实时 REJECT 规则失败，请手动检查 iptables。" "Failed to delete the live REJECT rule; please check iptables manually.")"
    if [ -f "$rules" ] && grep -q "^-A INPUT -j REJECT" "$rules"; then
        cp -a "$rules" "$rules.bak.mbot" 2>/dev/null || true
        sed -i '/^-A INPUT -j REJECT/d' "$rules"
        ok "$(L "已清理 $rules 里的 INPUT REJECT（原文件备为 $rules.bak.mbot）。" "Cleaned the INPUT REJECT from $rules (original backed up as $rules.bak.mbot).")"
    fi
}

# ---------- 健康检查 ----------
health_check() {
    local fail=0
    sleep 3
    if systemctl is-active --quiet "$WEB_SERVICE"; then
        ok "$(L "面板服务运行中。" "Panel service is running.")"
    else
        warn "$(L "面板服务未运行！看日志：journalctl -u $WEB_SERVICE -n 50" "Panel service is NOT running! See the logs: journalctl -u $WEB_SERVICE -n 50")"
        fail=1
    fi
    if [ -f "/etc/systemd/system/${BOT_SERVICE}.service" ]; then
        if systemctl is-active --quiet "$BOT_SERVICE"; then
            ok "$(L "机器人服务运行中。" "Bot service is running.")"
        elif systemctl is-enabled --quiet "$BOT_SERVICE" 2>/dev/null; then
            warn "$(L "机器人服务未运行（常见原因是 Token 不对）！看日志：journalctl -u $BOT_SERVICE -n 50" "Bot service is NOT running (usually a wrong Token)! See the logs: journalctl -u $BOT_SERVICE -n 50")"
            fail=1
        else
            info "$(L "机器人服务已停用，跳过检查。" "Bot service is disabled; skipping the check.")"
        fi
    else
        info "$(L "未装机器人服务，跳过检查。" "Bot service is not installed; skipping the check.")"
    fi
    # The internal port is uvicorn (the panel itself) and the external port is nginx (the proxy). Both must be up: checking only the external port reports healthy when uvicorn is dead (nginx still listens). 内部端口是 uvicorn（面板本身），外部端口是 nginx（反代）。两个都要在：只查外部端口会在 uvicorn 挂了时误报正常（nginx 自己还在监听）。
    if command_exists ss && ss -ltn 2>/dev/null | grep -q ":${INTERNAL_PORT} "; then
        ok "$(L "面板内部端口 ${INTERNAL_PORT} 监听中。" "Panel internal port ${INTERNAL_PORT} is listening.")"
    else
        warn "$(L "面板内部端口 ${INTERNAL_PORT} 未监听，uvicorn 可能未起来。" "Panel internal port ${INTERNAL_PORT} is not listening; uvicorn may not be up.")"
        fail=1
    fi
    # External port: 443 for a domain deploy (9527 when 443 is taken), 9527 without a domain. 外部端口：域名部署走 443（443 被占时走 9527），无域名走 9527。
    # Check that an nginx process holds 9527 or 443, not just that the port listens: 443 may be held by xray or similar, and a bare port check would falsely report healthy. 查“nginx 进程占着 9527 或 443”而不是只查端口在听：443 可能被 xray 之类服务占着，只查端口会误报正常。
    if command_exists ss && ss -ltnp 2>/dev/null | grep nginx | grep -qE ":(${PANEL_PORT}|443) "; then
        ok "$(L "nginx 反代监听中。" "nginx reverse proxy is listening.")"
    else
        warn "$(L "nginx 反代未监听（${PANEL_PORT} 或 443），面板可能无法访问。" "nginx reverse proxy is not listening (${PANEL_PORT} or 443); the panel may be unreachable.")"
        fail=1
    fi
    return "$fail"
}

# ---------- 安装后自检 ----------
# Script the manual verification checklist: cert, login page, real login, redirect. 把人工验证的那几项做到脚本里：证书、登录页、真实登录、跳转。
# Only on first install (in update mode the password/domain are not in memory, so login cannot be verified). 只在首次安装时跑（更新模式下密码/域名不在内存里，没法验登录）。
# $1: panel admin password (empty skips the real-login check). $1：面板管理员密码（可空，空时跳过真实登录那项）。
self_test() {
    local password="${1:-}"
    local base_url ip host port
    ip="$(public_ip)"
    if [ -n "${DOMAIN:-}" ] && [ "${CERT_OK:-0}" = "1" ]; then
        if [ "${CERT_PORT:-443}" = "443" ]; then
            base_url="https://${DOMAIN}"
        else
            base_url="https://${DOMAIN}:${CERT_PORT}"
        fi
    else
        panel_port="${PANEL_LISTEN_PORT:-$PANEL_PORT}"
        if [ "$panel_port" = "443" ]; then
            base_url="https://${ip}"
        else
            base_url="https://${ip}:${panel_port}"
        fi
    fi
    host="$(printf '%s' "$base_url" | sed -E 's|https?://([^:/]+).*|\1|')"
    port="$(printf '%s' "$base_url" | sed -E 's|.*:([0-9]+)$|\1|')"
    [ "$port" = "$base_url" ] && port=443
    # Self-signed certs need curl -k; LE certs are strictly validated (a bad chain fails). 自签证书时 curl 要 -k；LE 证书严格校验（链不对就报失败）。
    local k=""
    [ "${CERT_KIND:-selfsigned}" = "selfsigned" ] && k="-k"

    echo
    echo "$(L "--- 安装自检 ---" "--- Install self-check ---")"

    local cert_line="$(L "跳过" "Skipped")"
    if [ "${CERT_KIND:-selfsigned}" = "domain" ] || [ "${CERT_KIND:-selfsigned}" = "ip" ]; then
        local cert_text not_after
        cert_text="$(echo | openssl s_client -connect "$host:$port" -servername "$host" 2>/dev/null | openssl x509 -noout -issuer -subject -dates -checkend 0 2>/dev/null || true)"
        not_after="$(printf '%s' "$cert_text" | grep "notAfter" | cut -d= -f2)"
        if printf '%s' "$cert_text" | grep -q "Let's Encrypt" \
            && printf '%s' "$cert_text" | grep -q "Certificate will not expire" \
            && printf '%s' "$cert_text" | grep -q "$host"; then
            cert_line="$(L "通过（Let's Encrypt，有效至 $not_after）" "Passed (Let's Encrypt, valid until $not_after)")"
        else
            cert_line="$(L "失败（证书内容不对）" "Failed (cert contents are wrong)")"
        fi
    else
        if echo | openssl s_client -connect "$host:$port" -servername "$host" 2>/dev/null | openssl x509 -noout -subject 2>/dev/null | grep -q "subject="; then
            cert_line="$(L "通过（自签证书，握手正常）" "Passed (self-signed cert, handshake OK)")"
        else
            cert_line="$(L "失败（握手失败）" "Failed (handshake failed)")"
        fi
    fi
    echo "$(L "证书：$cert_line" "Certificate: $cert_line")"

    local code page_line
    code="$(curl -s $k -o /dev/null -w "%{http_code}" --max-time 15 "$base_url/login" 2>/dev/null || echo 000)"
    if [ "$code" = "200" ]; then
        page_line="$(L "通过（$base_url/login 返回 200）" "Passed ($base_url/login returned 200)")"
    else
        page_line="$(L "失败（返回 $code）" "Failed (returned $code)")"
    fi
    echo "$(L "登录页：$page_line" "Login page: $page_line")"

    local login_line="$(L "跳过（无密码）" "Skipped (no password)")"
    if [ -n "$password" ]; then
        local body cookie_file
        body="$(python3 -c "import json,sys; print(json.dumps({'username': 'admin', 'password': sys.argv[1]}))" "$password")"
        cookie_file="$(mktemp)"
        chmod 600 "$cookie_file"
        code="$(curl -s $k -o /dev/null -w "%{http_code}" --max-time 15 \
            -c "$cookie_file" -H "Content-Type: application/json" \
            -d "$body" "$base_url/api/auth/login" 2>/dev/null || echo 000)"
        if [ "$code" = "200" ] && grep -q "mbot_session" "$cookie_file" 2>/dev/null; then
            login_line="$(L "通过（admin 登录成功，会话 cookie 已设置）" "Passed (admin login OK, session cookie set)")"
        else
            login_line="$(L "失败（登录接口返回 $code）" "Failed (login API returned $code)")"
        fi
        rm -f "$cookie_file"
    fi
    echo "$(L "真实登录：$login_line" "Real login: $login_line")"

    local redirect_line="$(L "跳过（无域名或证书未成功）" "Skipped (no domain or cert not ready)")"
    if [ -n "${DOMAIN:-}" ] && [ "${CERT_OK:-0}" = "1" ]; then
        local loc
        loc="$(curl -s -o /dev/null -w "%{http_code} %{redirect_url}" --max-time 10 "http://${DOMAIN}/login" 2>/dev/null || echo "000")"
        case "$loc" in
            301\ https://*) redirect_line="$(L "通过（http 自动跳 https）" "Passed (http auto-redirects to https)")" ;;
            *) redirect_line="$(L "失败（返回 $loc）" "Failed (returned $loc)")" ;;
        esac
    fi
    echo "$(L "http 跳转：$redirect_line" "HTTP redirect: $redirect_line")"

    # Port 80 reachability from outside needs no separate test: a successful http-01 issuance already proves it. 80 端口外网可达不用再测：http-01 发证成功本身就是证明。
    if { [ "${CERT_KIND:-selfsigned}" = "domain" ] || [ "${CERT_KIND:-selfsigned}" = "ip" ]; } \
        && [ "${CERT_METHOD:-http}" = "http" ]; then
        echo "$(L "外网 80 端口：可达（http-01 发证成功已证明）" "Port 80 from the outside: reachable (proven by the successful http-01 issuance)")"
    fi
}

print_access_info() {
    local ip
    ip="$(curl -s -m 5 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')"
    echo
    echo "$(L "==================== 安装完成 ====================" "==================== Install complete ====================")"
    # Only give the domain URL when the cert was really issued: after a certbot failure falls back to self-signed, the panel serves on IP:9527 and a domain URL would mislead (the domain does not resolve). 域名地址只在证书真的申请成功时才给：certbot 失败回落自签后，面板走的是 IP:9527，给域名地址会误导用户（域名根本不解析）。
    if [ -n "${DOMAIN:-}" ] && [ "${CERT_OK:-0}" = "1" ]; then
        if [ "${CERT_PORT:-443}" = "443" ]; then
            echo "$(L "面板地址：https://${DOMAIN}/login" "Panel URL: https://${DOMAIN}/login")"
        else
            echo "$(L "面板地址：https://${DOMAIN}:${CERT_PORT}/login（443 端口被占用，面板改走 ${CERT_PORT} 端口）" "Panel URL: https://${DOMAIN}:${CERT_PORT}/login (port 443 is taken, so the panel uses port ${CERT_PORT})")"
        fi
    else
        if [ -n "${DOMAIN:-}" ]; then
            echo "$(L "域名证书申请失败，已回落自签证书（域名解析到本机后可重跑安装）。" "Domain cert request failed; fell back to a self-signed cert (re-run the installer once the domain resolves to this machine).")"
        fi
        panel_port="${PANEL_LISTEN_PORT:-$PANEL_PORT}"
        if [ "$panel_port" = "443" ]; then
            echo "$(L "面板地址：https://${ip}/login" "Panel URL: https://${ip}/login")"
        else
            echo "$(L "面板地址：https://${ip}:${panel_port}/login" "Panel URL: https://${ip}:${panel_port}/login")"
        fi
        if [ "${CERT_KIND:-selfsigned}" = "ip" ]; then
            echo "$(L "（Let's Encrypt IP 证书，有效期约 6 天，cron 每 2 天自动续期）" "(Let's Encrypt IP cert, valid ~6 days, auto-renewed by cron every 2 days)")"
        else
            echo "$(L "（自签证书，浏览器提示不受信任时点“继续访问”即可）" "(Self-signed cert; if the browser warns it is untrusted, click \"Continue\" to proceed)")"
        fi
    fi
    echo "$(L "用户名：admin" "Username: admin")"
    if [ "${GENERATED_PASSWORD:-0}" = "1" ]; then
        echo "$(L "密码：${ADMIN_PASSWORD}（只显示这一次，也存在 $ADMIN_PASSWORD_FILE）" "Password: ${ADMIN_PASSWORD} (shown only once; also stored in $ADMIN_PASSWORD_FILE)")"
    else
        echo "$(L "密码：你刚才输入的密码" "Password: the one you just entered")"
    fi
    echo
    echo "$(L "下一步：" "Next steps:")"
    if [ "${BOT_ENABLED:-1}" = "1" ]; then
        echo "$(L "  1. 在 Telegram 里找你的机器人，发 /uploadapi 上传 OCI 配置" "  1. Find your bot in Telegram and send /uploadapi to upload the OCI config")"
        echo "$(L "     （安装目录的 oci_config + API 私钥），或手动放到服务器的安装目录（oci_config）与 /root/（API 私钥）下。" "     (the install dir's oci_config + API private key), or place them manually in the install dir (oci_config) and /root/ (API private key).")"
        echo "$(L "  2. 发 /oracle 打开菜单，点“切换账号/区域”确认账号已接通。" "  2. Send /oracle to open the menu, then tap \"Switch account/region\" to confirm the account is connected.")"
    else
        echo "$(L "  1. 把 OCI 配置手动放到服务器的安装目录下（oci_config + API 私钥，私钥放 /root/），" "  1. Place the OCI config manually in the install dir (oci_config + API private key, key in /root/),")"
        echo "$(L "     面板里切换账号即可用；或在 $ENV_FILE 里填 Token 后重跑安装补装机器人。" "     then switch accounts in the panel to use it; or fill in a Token in $ENV_FILE and re-run the installer to add the bot.")"
    fi
    if [ "${CLOUD_OPENED:-0}" = "1" ]; then
        echo "$(L "云端安全列表已自动放行（80/443/9527），本机防火墙也已放行。" "The cloud security list already opens 80/443/9527, and the local firewall does too.")"
    else
        echo "$(L "如果浏览器打不开面板：检查云厂商的安全组/安全列表是否放行了" "If the browser cannot open the panel: check whether the cloud security group/list opens")"
        if [ -n "${DOMAIN:-}" ] && [ "${CERT_OK:-0}" = "1" ]; then
            echo "$(L "  ${CERT_PORT:-443} 端口（本机防火墙已放行，云上那层也要放行）。" "  port ${CERT_PORT:-443} (the local firewall already opens it; the cloud layer must too).")"
        else
            echo "$(L "  ${PANEL_LISTEN_PORT:-$PANEL_PORT} 端口（本机防火墙已放行，云上那层也要放行）。" "  port ${PANEL_LISTEN_PORT:-$PANEL_PORT} (the local firewall already opens it; the cloud layer must too).")"
            if [ "${CERT_KIND:-selfsigned}" = "ip" ]; then
                echo "$(L "IP 证书续期要走 80 端口验证，云上安全组也要放行 80。" "IP cert renewal needs port-80 validation, so the cloud security group must open 80 too.")"
            fi
        fi
    fi
    echo "$(L "管理命令：bash install.sh start|stop|restart|status|log|upgrade|auto-upgrade|setup-auto-upgrade|uninstall" "Management: bash install.sh start|stop|restart|status|log|upgrade|auto-upgrade|setup-auto-upgrade|uninstall")"
    echo "=================================================="
}

# ---------- 主流程 ----------
cmd_install() {
    require_root
    detect_os
    choose_language
    # Install deps before prompting: random password generation needs openssl, which minimal images may not preinstall. 先装依赖再提问：提问里的随机密码生成要用到 openssl，精简镜像上 openssl 未必预装。
    install_deps
    # 系统加固（装机与升级都跑，幂等）：TCP 缓冲 + BBR 网络优化、Fail2Ban 防 SSH 爆破（端口自动识别）。
    setup_bbr
    setup_fail2ban
    prompt_config
    install_code
    save_language  # Fresh install: the install dir now exists, persist the language choice made in choose_language().
    setup_rust_default
    setup_venv
    write_env_file
    # v2.43.3: env 文件已存在时 write_env_file 不覆盖，缺 MBOT_WEB_SECRET
    # 时在这里补上（只生成一次、以后复用）。
    ensure_web_secret
    ensure_guard_ssh_key
    write_config_txt
    write_systemd_units
    if [ "$FRESH_INSTALL" = "1" ]; then
        # Order: open both firewall layers (local + cloud) before requesting certs — http-01 needs port 80 reachable from outside, and a blocked cloud layer fails issuance. 顺序：先放行两层防火墙（本机 + 云端），再申请证书——http-01 验证要 80 端口从外网能通，云上没放行会发证失败。
        setup_firewall
        open_cloud_ports
        setup_nginx
    elif [ ! -f "$NGINX_CONF" ]; then
        # Update mode with a lost nginx config: rebuild it from the env var domain (self-signed when none given). 更新模式但 nginx 配置丢了：按环境变量的域名重建（没给就自签）。
        DOMAIN="${MBOT_INSTALL_DOMAIN:-}"
        setup_nginx
    else
        strip_duplicate_security_headers
        info "$(L "nginx 配置已存在，跳过（想换域名请删 $NGINX_CONF 后重跑）。" "nginx config already exists; skipping (to change the domain, delete $NGINX_CONF and re-run).")"
    fi
    health_check || warn "$(L "健康检查有告警，见上面日志。" "Health check reported warnings; see the logs above.")"
    setup_auto_upgrade
    if [ "$FRESH_INSTALL" = "1" ]; then
        self_test "$ADMIN_PASSWORD"
        print_access_info
    else
        echo
        echo "$(L "更新完成：代码已更新到 v$(installed_version)，服务已重启。" "Update complete: code updated to v$(installed_version), services restarted.")"
        echo "$(L "查看状态：bash install.sh status" "Check status: bash install.sh status")"
    fi
}

# Auto-upgrade cron: daily at 04:00 run install.sh auto-upgrade; when already latest it only logs and does not restart services, and only upgrades on a new version. Use a temp copy to run it, so a git pull updating install.sh itself does not rewrite the running script. MBOT_INSTALL_NO_AUTO_UPGRADE non-empty removes the cron file and skips. 定时自动升级的 cron 设置：每天凌晨 4 点跑一次 install.sh auto-upgrade；已是最新版时只记日志不重启服务，有新版时才升级。用临时副本执行，避免 git pull 更新 install.sh 本身时正在运行的脚本被改写。MBOT_INSTALL_NO_AUTO_UPGRADE 非空时删掉 cron 文件并跳过。
setup_auto_upgrade() {
    if [ -n "${MBOT_INSTALL_NO_AUTO_UPGRADE:-}" ]; then
        rm -f "$UPGRADE_CRON"
        info "$(L "已跳过自动升级设置（MBOT_INSTALL_NO_AUTO_UPGRADE）。" "Auto-upgrade setup skipped (MBOT_INSTALL_NO_AUTO_UPGRADE).")"
        return 0
    fi
    # Run from a fresh mktemp copy each time (not a fixed /tmp path another
    # user could pre-create), so a git pull updating install.sh itself does
    # not rewrite the running script. 每次跑都用 mktemp 的新副本（不用固定
    # /tmp 路径，别人能预先建同名文件），避免 git pull 更新 install.sh 本身
    # 时正在运行的脚本被改写。
    printf '%s root (tmp=$(mktemp -d); cp %s/install.sh "$tmp/install.sh" && bash "$tmp/install.sh" auto-upgrade; rm -rf "$tmp") >> %s 2>&1\n' \
        "$AUTO_UPGRADE_SCHEDULE" "$INSTALL_DIR" "$UPGRADE_LOG" > "$UPGRADE_CRON"
    chmod 644 "$UPGRADE_CRON"
    # 去重：root 本地 crontab 里旧的 mbot 自动升级任务会和新 cron.d 双份执行。
    # 只删同时含 auto-upgrade 与 mbot/install.sh 的行，其余内容不动；
    # crontab 为空或无 crontab 命令时不报错。
    # Only delete lines containing both auto-upgrade and mbot/install.sh; leave everything else alone. No error when crontab is empty or the crontab command is missing. 只删同时含 auto-upgrade 与 mbot/install.sh 的行，其余内容不动；crontab 为空或无 crontab 命令时不报错。
    if command -v crontab >/dev/null 2>&1; then
        local _cron_tmp
        _cron_tmp="$(mktemp)"
        chmod 600 "$_cron_tmp"
        if crontab -l > "$_cron_tmp" 2>/dev/null; then
            if grep -qE "auto-upgrade.*(mbot|install\.sh)|(mbot|install\.sh).*auto-upgrade" "$_cron_tmp"; then
                grep -vE "auto-upgrade.*(mbot|install\.sh)|(mbot|install\.sh).*auto-upgrade" "$_cron_tmp" > "${_cron_tmp}.new" || true
                crontab "${_cron_tmp}.new" 2>/dev/null || true
                rm -f "${_cron_tmp}.new"
            fi
        fi
        rm -f "$_cron_tmp"
    fi
    ok "$(L "定时自动升级已设置（每天凌晨 4 点，有新版时才升级）。" "Scheduled auto-upgrade set (daily at 04:00; upgrades only when a new version exists).")"
}

# Bark notification on auto-upgrade failure (silently skipped when Bark is unconfigured or disabled). $1 = short failure reason. Any error in the notification itself is swallowed; it must never affect the upgrade flow. 自动升级失败时 Bark 通知（Bark 未配置或未开启时静默跳过）。$1 = 失败原因简述。通知本身的任何异常都吞掉，绝不能影响升级流程。
_notify_upgrade_failure() {
    local reason="$1"
    MBOT_TGBOT_DATA_DIR="$INSTALL_DIR/tgbot/data" \
        "$VENV_DIR/bin/python" - "$INSTALL_DIR" "$UPGRADE_LOG" "$reason" \
        2>/dev/null <<'PYEOF' || true
import socket
import sys
sys.path.insert(0, sys.argv[1])
try:
    from tgbot.bark import send_bark
    ok, err = send_bark(
        "M_Bot 自动升级失败",
        "主机 %s：%s，详见 %s。"
        % (socket.gethostname(), sys.argv[3], sys.argv[2]),
        group="upgrade")
    if not ok:
        print("Bark 通知未发出：%s" % err)
except Exception as exc:  # noqa: BLE001 - 通知失败不影响升级流程
    print("Bark 通知异常：%s" % exc)
PYEOF
}

# Check whether a newer nginx is available in apt (installed vs candidate version). Returns 0 when an update is available, 1 when already latest or unavailable. 检查 apt 里有无更新的 nginx（已装版 vs 候选版）：有新版返回 0，已是最新或查不到返回 1。
nginx_update_available() {
    local installed candidate
    installed=$(apt-cache policy nginx 2>/dev/null | awk '/^[[:space:]]*Installed:/ {print $2}')
    candidate=$(apt-cache policy nginx 2>/dev/null | awk '/^[[:space:]]*Candidate:/ {print $2}')
    [ -n "$candidate" ] && [ "$candidate" != "(none)" ] || return 1
    [ -z "$installed" ] || [ "$installed" = "(none)" ] && return 0
    [ "$installed" = "$candidate" ] && return 1
    dpkg --compare-versions "$candidate" gt "$installed" 2>/dev/null
}

# Coraza 模块是否已装（M-3 门禁）：dpkg 已装，或 nginx 配置里已
# load_module coraza。任一成立即算已装。
coraza_module_installed() {
    dpkg-query -W libnginx-mod-http-coraza >/dev/null 2>&1 && return 0
    nginx -T 2>/dev/null | grep -q 'load_module.*coraza'
}

# Upgrade nginx to the apt candidate version (config kept: --force-confold, same as install_deps), then validate and reload. Returns 0 on success, 1 on failure. 把 nginx 升到 apt 候选版（--force-confold 保留现有配置，与 install_deps 一致），校验通过后重载；成功返回 0，失败返回 1。
upgrade_nginx() {
    # M-3（v2.29.2）：优先走 scripts/nginx-auto-update.sh——它带备份/
    # 回滚/Coraza 同步升级/健康检查，与独立的 nginx 自动升级同款；
    # 以前这里是第二条安全等级不同的升级路径（只升 nginx、无备份无
    # 回滚，装了 Coraza 的机器上可能把模块弄断）。脚本不在安装目录
    # 里时才走下面的旧路径（仍带 Coraza 门禁）。
    if [ -x "$INSTALL_DIR/scripts/nginx-auto-update.sh" ]; then
        "$INSTALL_DIR/scripts/nginx-auto-update.sh"
        return $?
    fi
    # 旧路径门禁（M-3）：Coraza 已装而源里无候选包时，单升 nginx 会
    # 让新二进制 + 旧模块 .so ABI 不兼容，nginx -t 失败、之后重启
    # 也失败——直接拒绝升级，不动 nginx。
    if coraza_module_installed; then
        local coraza_cand
        coraza_cand=$(apt-cache policy libnginx-mod-http-coraza 2>/dev/null | awk '/Candidate:/ {print $2; exit}')
        if [ -z "$coraza_cand" ] || [ "$coraza_cand" = "(none)" ]; then
            warn "$(L "Coraza 模块已装但源里无候选包，拒绝单独升级 nginx（会弄断模块），请先恢复 myguard 源再升级。" "Coraza module is installed but no candidate package is available; refusing to upgrade nginx alone (it would break the module). Restore the myguard source first.")"
            return 1
        fi
        export DEBIAN_FRONTEND=noninteractive
        apt-get install -y -qq -o Dpkg::Options::="--force-confdef" \
            -o Dpkg::Options::="--force-confold" \
            --only-upgrade nginx libnginx-mod-http-coraza libcoraza1 >/dev/null 2>&1 || return 1
        nginx -t >/dev/null 2>&1 || return 1
        systemctl reload nginx 2>/dev/null || systemctl restart nginx 2>/dev/null || return 1
        return 0
    fi
    export DEBIAN_FRONTEND=noninteractive
    apt-get install -y -qq -o Dpkg::Options::="--force-confdef" \
        -o Dpkg::Options::="--force-confold" \
        --only-upgrade nginx >/dev/null 2>&1 || return 1
    nginx -t >/dev/null 2>&1 || return 1
    systemctl reload nginx 2>/dev/null || systemctl restart nginx 2>/dev/null || return 1
    return 0
}

cmd_auto_upgrade() {
    # Scheduled auto-upgrade (invoked by cron): check mbot and nginx for new versions independently; when both are already latest, only log and touch nothing; upgrade only the ones with a new version; on failure log and send a Bark notification (when Bark is configured and enabled). 定时自动升级（cron 调用）：分别检查 mbot 与 nginx 有无新版；两者都已是最新时只记日志、不碰服务；只升有新版的那一个；失败时记日志并 Bark 通知（Bark 配好且已开启时）。
    require_root
    [ -d "$INSTALL_DIR/.git" ] || die "$(L "未安装（$INSTALL_DIR 不存在），先运行不带参数的安装。" "Not installed ($INSTALL_DIR does not exist); run the installer without arguments first.")"
    cd "$INSTALL_DIR" || die "$(L "无法进入 $INSTALL_DIR。" "Cannot enter $INSTALL_DIR.")"
    info "$(L "自动升级检查开始（当前版本 v$(installed_version)，nginx $(nginx -v 2>&1 | head -n 1)）。" "Auto-upgrade check starting (current version v$(installed_version), nginx $(nginx -v 2>&1 | head -n 1)).")"
    local mbot_update=0 nginx_update=0 failed=""
    # Compare HEAD against the pinned release tag, not origin/main (the
    # installer only ever runs published releases). 与钉死的已发布 tag
    # 的 commit 比，不跟 origin/main（安装器只跑已发布版本）。
    if ! git fetch origin --tags --quiet 2>/dev/null; then
        warn "$(L "拉取远端失败，跳过本次 mbot 检查。" "Failed to fetch the remote; skipping this mbot check.")"
        _notify_upgrade_failure "拉取远端失败"
    else
        local local_head remote_head
        local_head=$(git rev-parse HEAD)
        remote_head=$(git rev-parse --verify -q "refs/tags/$MBOT_PINNED_TAG^{commit}" 2>/dev/null || true)
        if [ -z "$remote_head" ]; then
            warn "$(L "远端找不到已发布版本 $MBOT_PINNED_TAG，跳过本次 mbot 检查。" "Pinned release $MBOT_PINNED_TAG not found on the remote; skipping this mbot check.")"
            _notify_upgrade_failure "远端找不到已发布版本 $MBOT_PINNED_TAG"
        else
            [ "$local_head" != "$remote_head" ] && mbot_update=1
        fi
    fi
    # Refresh apt lists (best effort: failure only skips the nginx check, never the mbot upgrade). 刷新 apt 列表（尽力而为：失败只跳过 nginx 检查，不影响 mbot 升级）。
    wait_for_apt
    local attempt=0
    until apt-get update -qq 2>/dev/null; do
        attempt=$((attempt + 1))
        [ "$attempt" -ge 3 ] && break
        warn "$(L "apt-get update 失败（可能锁被占），15 秒后重试…" "apt-get update failed (lock may be held); retrying in 15 seconds...")"
        sleep 15
        wait_for_apt
    done
    if [ "$attempt" -ge 3 ]; then
        warn "$(L "apt-get update 多次失败，跳过本次 nginx 检查。" "apt-get update failed repeatedly; skipping this nginx check.")"
    elif nginx_update_available; then
        nginx_update=1
    fi
    if [ "$mbot_update" = "0" ] && [ "$nginx_update" = "0" ]; then
        info "$(L "mbot 与 nginx 都已是最新版，无需升级。" "mbot and nginx are both already latest; no upgrade needed.")"
        return 0
    fi
    if [ "$mbot_update" = "1" ]; then
        info "$(L "发现 mbot 新版，开始升级…" "New mbot version found; upgrading...")"
        # M-2（v2.29.2）：升级前先备份（手动 cmd_upgrade 同款；以前
        # 自动升级全程没备份，update_code 成功后 pip 一失败，磁盘上
        # 已是新代码、依赖还是旧的，下次重启可能起不来且无备份可恢
        # 复）。backup_install_dir 失败时 die 只退出子 shell，备份路
        # 径经临时文件传回父 shell；备份失败则跳过本次 mbot 升级。
        # （用 && 链：backup_install_dir 里用了 die，失败时整个子
        # shell 直接退出，链式写法下 _mbot_backup_ok 保持 0 即表示
        # 备份失败。）
        _mbot_backup_path_file="$(mktemp)"
        _mbot_backup_ok=0
        ( backup_install_dir; printf '%s' "$MBOT_LAST_BACKUP" >"$_mbot_backup_path_file" ) 2>/dev/null \
            && MBOT_LAST_BACKUP="$(cat "$_mbot_backup_path_file")" \
            && _mbot_backup_ok=1
        rm -f "$_mbot_backup_path_file"
        if [ "$_mbot_backup_ok" != "1" ]; then
            warn "$(L "mbot 自动升级前备份失败，跳过本次 mbot 升级，旧版未动，见日志 $UPGRADE_LOG。" "Pre-upgrade backup failed; skipping this mbot auto-upgrade, old version untouched, see $UPGRADE_LOG.")"
            failed="mbot"
        # Run the upgrade steps in a subshell: if update_code fails, die exits only the subshell and the outer layer can catch the failure and send a Bark notification; do not use local inside the subshell. 升级步骤放子 shell 里跑：update_code 失败时 die 只退出子 shell，外层能捕获失败并 Bark 通知；子 shell 里不要用 local。
        elif (
            set -e
            update_code
            # L-2（v2.29.2）：自动升级路径也要先核对 pip 钉死版本（与
            # setup_venv 同款检查；不符时子 shell 退出、走失败分支回滚）。
            grep -q "^pip==$MBOT_PINNED_PIP[[:space:]]" \
                "$INSTALL_DIR/requirements-pip.lock" \
                || die "$(L "pip 钉死版本不一致：requirements-pip.lock 里的 pip 版本不是 $MBOT_PINNED_PIP，请检查。" "pip pin mismatch: requirements-pip.lock does not pin pip $MBOT_PINNED_PIP.")"
            # pip 自身先钉死（带哈希的 requirements-pip.lock），再装依赖
            # lockfile：升级路径也不能留无哈希的 pip。pip itself is
            # pinned first (hashed requirements-pip.lock), then the
            # dependency lockfile; upgrade paths must not leave pip
            # unhashed either.
            "$VENV_DIR/bin/pip" install --quiet --require-hashes -r "$INSTALL_DIR/requirements-pip.lock"
            "$VENV_DIR/bin/pip" install --quiet --require-hashes -r "$INSTALL_DIR/requirements.lock"
            # v2.43.3: env 文件缺 MBOT_WEB_SECRET 时补上（只生成一次、
            # 以后复用），再重启服务，否则面板每次重启都换随机密钥。
            ensure_web_secret
            to_restart=$(running_services)
            if [ -n "$to_restart" ]; then
                # shellcheck disable=SC2086
                systemctl restart $to_restart
            fi
            health_check
        ); then
            ok "$(L "mbot 自动升级完成（版本 v$(installed_version)）。" "mbot auto-upgrade complete (version v$(installed_version)).")"
        else
            # M-2：失败时从备份恢复磁盘上的旧版代码（服务内存里还跑
            # 着旧代码，恢复后下次重启加载的仍是旧版 + 旧依赖，不会
            # 起不来）；恢复失败也明说备份路径与手动恢复命令。
            if restore_install_dir; then
                warn "$(L "mbot 自动升级失败，已从备份 $MBOT_LAST_BACKUP 恢复旧版代码，服务保持原状，见日志 $UPGRADE_LOG。" "mbot auto-upgrade failed; restored old code from backup $MBOT_LAST_BACKUP, services left as-is, see $UPGRADE_LOG.")"
            else
                warn "$(L "mbot 自动升级失败，且自动恢复备份失败！备份在 $MBOT_LAST_BACKUP，手动恢复：tar -xzf $MBOT_LAST_BACKUP -C $(dirname "$INSTALL_DIR")，见日志 $UPGRADE_LOG。" "mbot auto-upgrade failed and automatic restore from backup failed! Backup: $MBOT_LAST_BACKUP; restore manually with: tar -xzf $MBOT_LAST_BACKUP -C $(dirname "$INSTALL_DIR"), see $UPGRADE_LOG.")"
            fi
            failed="mbot（备份：$MBOT_LAST_BACKUP）"
        fi
    fi
    if [ "$nginx_update" = "1" ]; then
        info "$(L "发现 nginx 新版，开始升级…" "New nginx version found; upgrading...")"
        if upgrade_nginx; then
            ok "$(L "nginx 自动升级完成（版本 $(nginx -v 2>&1 | head -n 1)）。" "nginx auto-upgrade complete (version $(nginx -v 2>&1 | head -n 1)).")"
        else
            warn "$(L "nginx 自动升级失败，见日志 $UPGRADE_LOG。" "nginx auto-upgrade failed; see $UPGRADE_LOG.")"
            failed="${failed:+$failed + }nginx"
        fi
    fi
    if [ -n "$failed" ]; then
        _notify_upgrade_failure "升级步骤失败（$failed）"
    else
        ok "$(L "自动升级完成。" "Auto-upgrade complete.")"
    fi
}

# ---------- 升级前备份（S6） ----------
# 升级前备份：把当前安装目录（除 venv 与 __pycache__ 外）打 tar.gz 到
# /var/backups/mbot/，文件名带时间戳与旧版本号；备份失败直接中止升级
# （没备份就升级，坏了没法回滚）。备份路径记进全局变量 MBOT_LAST_BACKUP，
# 供 cmd_upgrade 升级后打印。回滚：tar -xzf <备份> -C / 即可恢复旧版。
# Backup before upgrade: tar the install dir (excluding venv and
# __pycache__) to /var/backups/mbot/ with timestamp + old version;
# abort the upgrade if the backup fails. Path is kept in MBOT_LAST_BACKUP.
MBOT_LAST_BACKUP=""
backup_install_dir() {
    local stamp old_version backup_dir backup_file
    stamp="$(date +%Y%m%d-%H%M%S)"
    old_version="$(installed_version)"
    backup_dir="/var/backups/mbot"
    mkdir -p "$backup_dir" \
        || die "$(L "建备份目录失败：$backup_dir" "Failed to create backup dir: $backup_dir")"
    backup_file="$backup_dir/mbot-${old_version}-${stamp}.tar.gz"
    tar --exclude="*/venv" --exclude="*/.venv" --exclude="*/__pycache__" \
        -czf "$backup_file" -C "$(dirname "$INSTALL_DIR")" \
        "$(basename "$INSTALL_DIR")" \
        || die "$(L "升级前备份失败（$backup_file），已中止升级，旧版未动。" "Pre-upgrade backup failed ($backup_file); upgrade aborted, old version untouched.")"
    chmod 600 "$backup_file"
    MBOT_LAST_BACKUP="$backup_file"
    info "$(L "已备份当前版本 v$old_version 到 $backup_file。" "Backed up current version v$old_version to $backup_file.")"
}

# 从 MBOT_LAST_BACKUP 的 tar.gz 恢复安装目录（M-2，v2.29.2，供自动
# 升级失败时调用）：先删已知的代码条目（新版可能新增了旧版没有的文
# 件，tar 解包不会删它们），再解包；venv 不在备份里，不动它（服务
# 内存里还跑着旧代码，恢复后下次重启加载的仍是旧版 + 旧依赖）。
# 备份缺失/损坏时返回 1，调用方必须明说备份路径与手动恢复命令。
restore_install_dir() {
    [ -n "$MBOT_LAST_BACKUP" ] && [ -f "$MBOT_LAST_BACKUP" ] || return 1
    local entry
    for entry in web oci tgbot clouds mcp_server.py requirements.txt requirements.lock requirements-pip.lock VERSION; do
        rm -rf "$INSTALL_DIR/$entry"
    done
    tar -xzf "$MBOT_LAST_BACKUP" -C "$(dirname "$INSTALL_DIR")" || return 1
    return 0
}

cmd_upgrade() {
    require_root
    choose_language
    [ -d "$INSTALL_DIR/.git" ] || die "$(L "未安装（$INSTALL_DIR 不存在），先运行不带参数的安装。" "Not installed ($INSTALL_DIR does not exist); run the installer without arguments first.")"
    info "$(L "升级：拉最新代码 → 装依赖 → 重启服务…" "Upgrading: pull latest code -> install deps -> restart services...")"
    local old_version
    old_version="$(installed_version)"
    backup_install_dir
    update_code
    # 差异验证：HEAD 与钉死 tag 一致已由 update_code 内的 verify_pinned_head
    # 校验过；这里再核对版本号确已变化（tag 没变时提示，避免“升了个寂寞”
    # 还以为已升级），并打印备份路径。
    local new_version
    new_version="$(installed_version)"
    if [ "$old_version" = "$new_version" ]; then
        warn "$(L "版本号未变（仍是 v$new_version）：钉死的 $MBOT_PINNED_TAG 与当前版相同，本次只重装了依赖并重启服务。备份在 $MBOT_LAST_BACKUP。" "Version unchanged (still v$new_version): pinned $MBOT_PINNED_TAG equals the current version; only dependencies were reinstalled and services restarted. Backup: $MBOT_LAST_BACKUP.")"
    else
        ok "$(L "版本已更新：v$old_version → v$new_version（备份在 $MBOT_LAST_BACKUP）。" "Version updated: v$old_version -> v$new_version (backup: $MBOT_LAST_BACKUP).")"
    fi
    # pip 自身先钉死（带哈希的 requirements-pip.lock），再装依赖
    # lockfile（与自动升级路径同款；见 setup_venv 的注释）。
    # L-2（v2.29.2）：手动升级路径也要先核对 pip 钉死版本（与
    # setup_venv 同款检查；不符时直接中止，不装任何依赖）。
    grep -q "^pip==$MBOT_PINNED_PIP[[:space:]]" \
        "$INSTALL_DIR/requirements-pip.lock" \
        || die "$(L "pip 钉死版本不一致：requirements-pip.lock 里的 pip 版本不是 $MBOT_PINNED_PIP，请检查。" "pip pin mismatch: requirements-pip.lock does not pin pip $MBOT_PINNED_PIP.")"
    "$VENV_DIR/bin/pip" install --quiet --require-hashes -r "$INSTALL_DIR/requirements-pip.lock"
    "$VENV_DIR/bin/pip" install --quiet --require-hashes -r "$INSTALL_DIR/requirements.lock"
    local to_restart
    to_restart=$(running_services)
    if [ -n "$to_restart" ]; then
        # shellcheck disable=SC2086
        systemctl restart $to_restart
    fi
    # L-4（v2.29.2）：健康检查失败时不再打印“升级完成”——以前 warn
    # 行之后无条件 ok，容易让人以为升级成功；现在失败返回非零并明
    # 说备份路径与手动恢复命令。
    if health_check; then
        ok "$(L "升级完成（版本 v$(installed_version)）。" "Upgrade complete (version v$(installed_version)).")"
    else
        warn "$(L "健康检查失败，升级未完成（服务可能未起或端口未监听），见上面日志；备份在 $MBOT_LAST_BACKUP，手动恢复：tar -xzf $MBOT_LAST_BACKUP -C $(dirname "$INSTALL_DIR")。" "Health check failed; upgrade did not complete (a service may be down or the port not listening), see the logs above; backup: $MBOT_LAST_BACKUP, restore manually with: tar -xzf $MBOT_LAST_BACKUP -C $(dirname "$INSTALL_DIR").")"
        return 1
    fi
}

cmd_uninstall() {
    require_root
    choose_language
    echo "$(L "即将卸载 M_Bot：停服务、删 systemd 单元、删 nginx 反代、删 $INSTALL_DIR。" "About to uninstall M_Bot: stop services, delete systemd units, delete the nginx proxy, delete $INSTALL_DIR.")"
    echo "$(L "证书续期 cron 与脚本、定时自动升级 cron 与日志会删掉。" "The cert-renewal cron + script and the auto-upgrade cron + log will be deleted.")"
    printf '%s' "$(L "确认卸载？输入 yes 继续：" "Confirm uninstall? Type yes to continue:")"
    read -r ans || true
    [ "$ans" = "yes" ] || { echo "$(L "已取消。" "Cancelled.")"; exit 0; }
    # Ask separately whether to delete credential files (env file, unified
    # config, admin password, /etc/lego certs + CF Token). Kept by
    # default; only deleted when the user says yes. 另外问一次是否删凭
    # 据文件（环境文件、统一配置、管理员密码、/etc/lego 证书与 CF Token）：
    # 默认保留，用户说 yes 才删；最后列出残留路径。
    echo "$(L "凭据文件默认保留：$ENV_FILE、$CONFIG_FILE、$ADMIN_PASSWORD_FILE、/etc/lego（证书与 CF Token，重装还能用）。" "Credential files are kept by default: $ENV_FILE, $CONFIG_FILE, $ADMIN_PASSWORD_FILE, /etc/lego (certs and CF Token, reusable on reinstall).")"
    printf '%s' "$(L "是否同时删除凭据文件？输入 yes 删除，否则只删程序：" "Delete the credential files too? Type yes to delete them, otherwise only the program is removed:")"
    local delete_creds="no" ans2 residual p
    read -r ans2 || true
    [ "$ans2" = "yes" ] && delete_creds="yes"
    systemctl stop "$WEB_SERVICE" "$BOT_SERVICE" 2>/dev/null || true
    systemctl disable "$WEB_SERVICE" "$BOT_SERVICE" 2>/dev/null || true
    rm -f "/etc/systemd/system/${WEB_SERVICE}.service" \
        "/etc/systemd/system/${BOT_SERVICE}.service"
    rm -f "$RENEW_CRON" "$RENEW_SCRIPT"
    rm -f "$UPGRADE_CRON" "$UPGRADE_LOG"
    systemctl daemon-reload
    rm -f "$NGINX_CONF"
    nginx -t >/dev/null 2>&1 && systemctl reload nginx 2>/dev/null || true
    rm -rf "$INSTALL_DIR"
    if [ "$delete_creds" = "yes" ]; then
        rm -f "$ENV_FILE" "$CONFIG_FILE" "$ADMIN_PASSWORD_FILE"
        rm -rf /etc/lego
    fi
    residual=""
    for p in "$ENV_FILE" "$CONFIG_FILE" "$ADMIN_PASSWORD_FILE" "/etc/lego" "$SELFSIGN_DIR"; do
        [ -e "$p" ] && residual="$residual $p"
    done
    if [ -n "$residual" ]; then
        ok "$(L "已卸载。残留路径（凭据/证书）：$residual" "Uninstalled. Remaining paths (credentials/certs):$residual")"
    else
        ok "$(L "已卸载，无残留。" "Uninstalled; nothing remains.")"
    fi
}

# ---------- 入口 ----------
case "${1:-}" in
    "")         cmd_install ;;
    start)      systemctl start $(mbot_services) && echo "$(L "已启动。" "Started.")" ;;
    stop)       systemctl stop $(mbot_services) && echo "$(L "已停止。" "Stopped.")" ;;
    restart)    systemctl restart $(mbot_services) && echo "$(L "已重启。" "Restarted.")" ;;
    status)     systemctl status $(mbot_services) --no-pager ;;
    log)        journalctl $(mbot_services | sed 's/^/-u /;s/ / -u /g') -n 100 --no-pager ;;
    upgrade)    cmd_upgrade ;;
    auto-upgrade) cmd_auto_upgrade ;;
    setup-auto-upgrade) setup_auto_upgrade ;;
    uninstall)  cmd_uninstall ;;
    *)
        echo "$(L "用法：$0 [start|stop|restart|status|log|upgrade|auto-upgrade|setup-auto-upgrade|uninstall]" "Usage: $0 [start|stop|restart|status|log|upgrade|auto-upgrade|setup-auto-upgrade|uninstall]")"
        echo "$(L "不带参数：首次运行安装，再次运行更新并重启。" "No arguments: first run installs; later runs update and restart.")"
        exit 1
        ;;
esac
