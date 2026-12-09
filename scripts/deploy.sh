#!/bin/bash
# M_Bot部署脚本（模板，阶段 5 工作包 E）。
#
# 管理脚本设计要点：
#   1. systemd 单元 Restart=always + RestartSec=10（崩了自动拉起）；
#   2. 原子升级：新版下载到同文件系统临时目录 -> 校验 -> mv 覆盖
#      （避开 /tmp 空间不足与跨文件系统 mv 非原子的问题）；
#   3. 升级锁：flock 防并发升级（锁文件在安装目录内）；
#   4. 端口解析优先级：命令行参数 > 进程命令行 > 端口文件 > 默认 9527。
#
# 用法（占位符，部署前按实际修改“配置区”）：
#   ./deploy.sh install     # 首次部署：装依赖、写 systemd 单元、启动服务
#   ./deploy.sh upgrade     # 原子升级到钉死的已发布版本（先备份当前版本，可回滚）
#   ./deploy.sh rollback    # 回滚到上一次备份的版本
#   ./deploy.sh start|stop|restart|status
#   ./deploy.sh health      # 健康检查（调 /api/system/health，需已登录会话时
#                           # 改用免认证的进程级检查：见 health_check()）
#
# 注意：
#   - 本脚本是模板，不含真实 IP / 密码 / Token；真实值一律放
#     env 文件 $INSTALL_DIR/.rbot-clone.env（MBOT_*，600 权限，systemd
#     经 EnvironmentFile 读入）与统一配置文件
#     ~/M_bot_config.conf（纯文本，oci / cloudflare / bark 三节，
#     600 权限，启动时由代码读进环境变量，systemd 传 MBOT_CONFIG_FILE
#     指过去）。
#   - 面板默认只监听 127.0.0.1（见 web/config.py），不要直接把 9527
#     暴露到公网；外网访问请在前面加反向代理 + HTTPS。
#   - 升级前会自动备份当前版本到 $INSTALL_DIR/.backup/，回滚用 rollback。
#   - 升级不会动 web/data/（hosts.json、任务记录等运行时数据）。
#
# English summary: M_Bot deploy script (template). Design points:
# 1. systemd units use Restart=always + RestartSec=10 (auto-restart 10s
# after a crash); 2. atomic upgrade: download the new version into a temp
# dir on the same filesystem -> verify -> mv over (avoids /tmp running out
# of space and non-atomic cross-filesystem mv); 3. upgrade lock: flock
# prevents concurrent upgrades (lock file inside the install dir);
# 4. port resolution priority: CLI arg > running process command line >
# port file > default 9527. Usage (placeholders; edit the config section
# before deploying): ./deploy.sh install (first deploy), upgrade (atomic
# upgrade to the latest version, backs up first, rollback available),
# rollback, start|stop|restart|status, health (process-level check, since
# /api/system/health needs a login session). Notes: this script is a
# template with no real IPs / passwords / tokens; real values go in
# the env file $INSTALL_DIR/.rbot-clone.env (MBOT_*, mode 600, read by systemd
# via EnvironmentFile) and the unified txt config
# ~/M_bot_config.conf (plain text, oci / cloudflare / bark, mode 600,
# loaded into the environment by the code at startup; systemd passes
# MBOT_CONFIG_FILE pointing at it).
# The panel listens on 127.0.0.1 only (see web/config.py); do not expose
# 9527 directly to the internet, put a reverse proxy + HTTPS in front.

set -euo pipefail

# ================= 配置区（部署前改这里） =================
# Install directory (M_Bot code lives here; not /tmp, it is wiped on reboot). 安装目录（M_Bot 代码放这里；不要用 /tmp，重启会丢）。
INSTALL_DIR="/opt/rbot-clone"
# Code source (git repo URL; confirmed: the public repo is jimu2000/M_Bot, same as install.sh). 代码来源（git 仓库地址，已确认：公开仓库就是 jimu2000/M_Bot，与 install.sh 一致）。
REPO_URL="https://github.com/jimu2000/M_Bot.git"
# Pinned release (same pin as install.sh): install / upgrade only ever
# check out this published tag (and, when set, this exact commit).
# An unpinned clone is refused, before any code is run or any dependency
# installed; a moved tag is refused once MBOT_PINNED_COMMIT is filled
# (TAG moved to v2.43.9 for this release; COMMIT still holds the
# v2.43.8 tag commit fa7adb19, to be filled with the v2.43.9 tag
# commit after the tag is pushed). 钉死版本
# （与 install.sh 同值）：安装 / 升级只签出这个已发布 tag
# （MBOT_PINNED_COMMIT 非空时还要是这个 commit）；未钉死的签出直接拒绝，
# 代码未运行、依赖未安装；COMMIT 已填好，tag 被移动时会拦住。
# P0-1（见 install.sh）：MBOT_PINNED_TAG 已升到 v2.43.9（本次发版）；
# MBOT_PINNED_COMMIT 已填 v2.43.8 tag 的真实 commit（v2.43.8 tag 推送后
# 用 `git ls-remote` 查得并填入三处）。
MBOT_PINNED_TAG="${MBOT_PINNED_TAG:-v2.43.9}"
MBOT_PINNED_COMMIT="${MBOT_PINNED_COMMIT:-fa7adb19fe78f26f290e5f625c28a26d6fbb58dc}"
# pip itself is pinned too (requirements.lock has no pip entry) and
# hash-anchored in requirements-pip.lock (M1): install pip from that
# file with --require-hashes before the dependency lockfile, never an
# unhashed `pip==...` install. pip 自身也钉死（requirements.lock 里
# 没有 pip），哈希钉在 requirements-pip.lock 里（M1）：先从该文件带
# 哈希装 pip，再装依赖 lockfile，绝不用无哈希的 pip==... 安装。
MBOT_PINNED_PIP="26.3"
# Run user (a dedicated user is recommended; root also works, but never nobody). 运行用户（建议用专用用户；root 运行也可以，但不要用 nobody）。
SERVICE_USER="root"
# systemd service names. systemd 服务名。
SERVICE_NAME="rbot-clone-web"
# Env file (admin password hash, session key, etc.; mode 600, read by systemd). 环境文件（管理员密码哈希、会话密钥等，600 权限，systemd 读入）。
ENV_FILE="$INSTALL_DIR/.rbot-clone.env"
# Unified txt config file (OCI profiles, Cloudflare, Bark; mode 600, loaded by the code at startup). Lives in the deploy user's home dir (/root for a root deploy), not in the install dir, so it is easy to find and edit. 统一配置文件（纯文本，OCI 账号、Cloudflare、Bark 三节，600 权限，启动时由代码读入）。放部署者的家目录（root 部署时是 /root/M_bot_config.conf），不放安装目录，方便找到、直接改。
CONFIG_FILE="$HOME/M_bot_config.conf"
# Python virtualenv directory (created during install). Python 虚拟环境目录（install 时创建）。
VENV_DIR="$INSTALL_DIR/venv"
# Port file (priority level 3 of port resolution; the default port is used when the file does not exist). 端口文件（端口解析优先级第 3 级；文件不存在时用默认端口）。
PORT_FILE="$INSTALL_DIR/.port"
# Default port (last level of port resolution, 9527). 默认端口（端口解析优先级最后一级，9527）。
DEFAULT_PORT=9527
# Upgrade lock file (for flock, prevents concurrent upgrades). 升级锁文件（flock 用，防并发升级）。
UPGRADE_LOCK="$INSTALL_DIR/.upgrade.lock"
# Backup directory (the current version is copied here before an upgrade, for rollback). 备份目录（升级前把当前版本拷一份到这里，回滚用）。
BACKUP_DIR="$INSTALL_DIR/.backup"
# =====================================================

# ---------- 端口解析（优先级：参数 > 进程命令行 > 文件 > 默认） ----------
# 端口必须是 1-65535 的纯数字；任一来源的端口非法时丢弃该来源、落到下一级
# （不让 --port=0 / --port=99999 / --port=abc 这类值进 systemd 单元）。
validate_port() {
    case "${1:-}" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "$1" -ge 1 ] && [ "$1" -le 65535 ]
}

resolve_port() {
    for arg in "$@"; do
        case "$arg" in
            --port=*)
                if validate_port "${arg#--port=}"; then
                    echo "${arg#--port=}"; return 0
                fi
                ;;
        esac
    done
    local pid
    pid="$(pgrep -f "uvicorn.*web.app" | head -n 1 || true)"
    if [ -n "$pid" ] && [ -r "/proc/$pid/cmdline" ]; then
        local port
        port="$(tr '\0' ' ' < "/proc/$pid/cmdline" \
            | sed -n 's/.*--port[= ]\([0-9]*\).*/\1/p' | head -n 1)"
        if validate_port "$port"; then echo "$port"; return 0; fi
    fi
    if [ -r "$PORT_FILE" ]; then
        local file_port
        file_port="$(tr -d ' \n' < "$PORT_FILE")"
        if validate_port "$file_port"; then echo "$file_port"; return 0; fi
    fi
    echo "$DEFAULT_PORT"
}

# ---------- systemd 单元 ----------
write_systemd_unit() {
    local port="$1"
    cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=M_Bot Web Panel
After=network.target

[Service]
Type=simple
User=${SERVICE_USER}
WorkingDirectory=${INSTALL_DIR}
EnvironmentFile=${ENV_FILE}
Environment="MBOT_CONFIG_FILE=${CONFIG_FILE}"
ExecStart=${VENV_DIR}/bin/uvicorn web.app:app --host 127.0.0.1 --port ${port}
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
}

# ---------- 健康检查 ----------
# The panel's /api/system/health needs a login session, so do a process-level check here: the service is running + the port is listening means healthy (for a post-login API-level check, call the API manually). 面板 /api/system/health 需要登录会话，这里做进程级检查：服务在跑 + 端口在监听即算健康（登录后的接口级检查请手动调 API）。
health_check() {
    local port
    port="$(resolve_port "$@")"
    if ! systemctl is-active --quiet "$SERVICE_NAME"; then
        echo "不健康：服务 $SERVICE_NAME 未运行"
        return 1
    fi
    if command -v ss >/dev/null 2>&1; then
        ss -ltn "sport = :$port" | grep -q ":$port" || {
            echo "不健康：端口 $port 未监听"; return 1; }
    fi
    echo "健康：服务运行中，端口 $port 监听中"
    return 0
}

# ---------- 首次部署 ----------
# Verify a checkout is exactly the pinned release: HEAD must equal the
# pinned tag's commit, and the pinned commit when set; any mismatch
# returns non-zero and the caller must refuse to proceed. 校验签出的
# 代码就是钉死的版本：HEAD 必须等于钉死 tag 的 commit，
# MBOT_PINNED_COMMIT 非空时还须等于它；任一不符返回非零，调用方必须拒绝继续。
verify_pinned_head() {
    local dir head tag_head
    dir="${1:-$INSTALL_DIR}"
    head="$(git -C "$dir" rev-parse HEAD 2>/dev/null)" || return 1
    tag_head="$(git -C "$dir" rev-parse --verify -q "refs/tags/$MBOT_PINNED_TAG^{commit}" 2>/dev/null)" || return 1
    [ -n "$head" ] && [ -n "$tag_head" ] && [ "$head" = "$tag_head" ] || return 1
    if [ -n "${MBOT_PINNED_COMMIT:-}" ]; then
        [ "$tag_head" = "$MBOT_PINNED_COMMIT" ] || return 1
        [ "$head" = "$MBOT_PINNED_COMMIT" ] || return 1
    fi
    # GPG tag 签名尽力校验（v2.29.0 A2，与 install.sh / client_ops.py
    # 同款）：tag 未签名、或本地无签名者公钥时只告警、不失败；
    # 仓库尚未建立 GPG 签名基础设施，等用户打了签名 tag 并提供
    # 公钥后，再把这一项收紧为失败项。注意 set -e 下必须吞掉
    # 非零退出码，否则未签名 tag 会直接中止部署。
    if ! git -C "$dir" tag -v "$MBOT_PINNED_TAG" >/dev/null 2>&1; then
        echo "警告：钉死的 tag $MBOT_PINNED_TAG 未通过 GPG 签名校验（未签名或本地无签名者公钥），继续部署（校验失败暂不阻止）。"
    fi
    return 0
}

# ---------- 会话密钥 ----------
# Ensure MBOT_WEB_SECRET exists in the env file (v2.43.3): generate it
# once when missing and persist it, reuse it afterwards; never overwrite
# an existing value. Without it the panel generates a random session key
# on every start and all logins are lost on restart. The panel itself
# also backfills it at startup (web/config.py); this covers the
# scripted install/upgrade flows.
# 补齐 MBOT_WEB_SECRET（v2.43.3）：env 文件里没有（或为空）时生成一
# 个随机强密钥写进去，只生成一次、以后复用；已有值时不动。没有它面
# 板每次启动都用随机密钥、重启后所有已登录会话失效。面板启动时也会
# 自己补（web/config.py），这里覆盖脚本化安装/升级流程。
ensure_web_secret() {
    if grep -q '^MBOT_WEB_SECRET=[^[:space:]]' "$ENV_FILE" 2>/dev/null; then
        return 0
    fi
    local secret
    secret="$(openssl rand -hex 32)" || {
        echo "警告：生成 MBOT_WEB_SECRET 失败，面板重启后已登录会话仍会失效。"
        return 0
    }
    if ! sed -i '/^MBOT_WEB_SECRET=/d' "$ENV_FILE" 2>/dev/null; then
        echo "警告：写 MBOT_WEB_SECRET 到 $ENV_FILE 失败，面板重启后已登录会话仍会失效。"
        return 0
    fi
    if ! printf '%s\n' "MBOT_WEB_SECRET=$secret" >> "$ENV_FILE" 2>/dev/null; then
        echo "警告：写 MBOT_WEB_SECRET 到 $ENV_FILE 失败，面板重启后已登录会话仍会失效。"
        return 0
    fi
    chmod 600 "$ENV_FILE" 2>/dev/null || true
    echo "已生成 MBOT_WEB_SECRET 并写入 $ENV_FILE（600 权限）；重启面板后已登录会话不再失效（首次切换会失效一次）。"
}

cmd_install() {
    local port
    port="$(resolve_port "$@")"
    echo "安装到 $INSTALL_DIR（端口 $port）…"
    if [ ! -d "$INSTALL_DIR/.git" ]; then
        git clone --branch "$MBOT_PINNED_TAG" --depth 1 "$REPO_URL" "$INSTALL_DIR"
        # The new code takes effect only after the pinned tag/commit
        # check passes; a moved tag or a wrong checkout stops the
        # install here, before any dependency is installed. 新代码只
        # 在钉死的 tag/commit 校验通过后才生效；tag 被移动或签出不对
        # 时在这里停下，不装任何依赖。
        (cd "$INSTALL_DIR" && git fetch origin --tags --quiet \
            && verify_pinned_head "$INSTALL_DIR") \
            || { echo "安装失败：签出的代码不是钉死的已发布版本 $MBOT_PINNED_TAG，已停止。"; exit 1; }
    else
        # H-2（v2.29.2）：安装目录已有 .git 时同样要校验——先拉 tags、
        # 签出钉死的 tag 再校验，不符直接退出。以前这里整个分支被跳
        # 过：预置一个 .git 目录（或重跑 install）就能让任意 commit
        # 的代码上线，钉死完全失效。与 install.sh 的 install_code /
        # update_code 同款做法。
        (cd "$INSTALL_DIR" && git fetch origin --tags --quiet \
            && git checkout -q "$MBOT_PINNED_TAG" \
            && verify_pinned_head "$INSTALL_DIR") \
            || { echo "安装失败：现有签出不是钉死的已发布版本 $MBOT_PINNED_TAG（tag/commit 校验不过），已停止。"; exit 1; }
    fi
    cd "$INSTALL_DIR"
    [ -f requirements.lock ] \
        || { echo "安装失败：代码缺 requirements.lock（带哈希的依赖锁定文件）。"; exit 1; }
    [ -f requirements-pip.lock ] \
        || { echo "安装失败：代码缺 requirements-pip.lock（带哈希的 pip 钉死文件）。"; exit 1; }
    python3 -m venv "$VENV_DIR"
    # pip itself first, hash-anchored (M1): the lockfile's version must
    # match MBOT_PINNED_PIP, otherwise stop before installing anything.
    # pip 自身先钉死（带哈希，M1）：lockfile 里的版本必须与
    # MBOT_PINNED_PIP 一致，否则在装任何东西之前停下。
    grep -q "^pip==$MBOT_PINNED_PIP[[:space:]]" requirements-pip.lock \
        || { echo "安装失败：requirements-pip.lock 里的 pip 版本不是 $MBOT_PINNED_PIP。"; exit 1; }
    "$VENV_DIR/bin/pip" install --require-hashes -r requirements-pip.lock
    "$VENV_DIR/bin/pip" install --require-hashes -r requirements.lock
    if [ ! -f "$ENV_FILE" ]; then
        echo "错误：环境文件 $ENV_FILE 不存在。"
        echo "请先运行 python3 -m web.auth 生成管理员密码哈希，"
        echo "再把 MBOT_WEB_PASSWORD_HASH 写进该文件（600 权限）；MBOT_WEB_SECRET 缺失时安装会自动生成。"
        exit 1
    fi
    chmod 600 "$ENV_FILE"
    ensure_web_secret
    if [ ! -f "$CONFIG_FILE" ]; then
        echo "统一配置文件 $CONFIG_FILE 不存在，新建空骨架（600 权限，带双语注释）…"
        # The skeleton (full layout with bilingual comments) comes from
        # mbot_config.save_config so the format lives in one place.
        # 空骨架（完整排版 + 双语注释）由 mbot_config.save_config 生成，
        # 格式只在一处维护。
        PYTHONPATH="$INSTALL_DIR" python3 -c \
            "import mbot_config; mbot_config.save_config(mbot_config.empty_config(), '$CONFIG_FILE')" \
            || { echo "错误：统一配置文件骨架生成失败。"; exit 1; }
    fi
    echo "$port" > "$PORT_FILE"
    write_systemd_unit "$port"
    systemctl enable --now "$SERVICE_NAME"
    echo "安装完成。访问方式（SSH 隧道）："
    echo "  ssh -L 9527:127.0.0.1:$port <用户>@<面板服务器 IP>"
    echo "  然后打开 http://127.0.0.1:9527/login"
}

# ---------- 原子升级 ----------
# Restore the pre-upgrade backup over the install dir (M-1, v2.29.2):
# used by cmd_upgrade when pip install or the health check fails, and
# by cmd_rollback. Only entries that exist in the backup are restored.
# 从升级前备份恢复安装目录（M-1）：cmd_upgrade 里 pip 安装或健康检查
# 失败时调用，cmd_rollback 也复用它；只恢复备份里有的条目。
restore_backup() {
    for entry in web oci tgbot clouds mcp_server.py requirements.txt requirements.lock requirements-pip.lock; do
        if [ -e "$BACKUP_DIR/$entry" ]; then
            rm -rf "$INSTALL_DIR/$entry"
            cp -a "$BACKUP_DIR/$entry" "$INSTALL_DIR/$entry"
        fi
    done
}

# Roll back to the backup and restart the old version after a failed
# upgrade step (M-1): restore files, start the service, report whether
# the old version is back up. 升级某步失败后的回滚：恢复备份文件、启
# 动旧版服务，并报告旧版是否已恢复。
rollback_after_failure() {
    local stage="$1"
    echo "升级失败（$stage），正在从备份 $BACKUP_DIR 恢复旧版…"
    restore_backup
    systemctl start "$SERVICE_NAME" || true
    sleep 3
    if health_check; then
        echo "已回滚到旧版并重启成功（备份：$BACKUP_DIR）。"
    else
        echo "ERROR：回滚后旧版健康检查仍失败，请人工检查（journalctl -u $SERVICE_NAME），备份在 $BACKUP_DIR。"
    fi
}
# Atomic upgrade: download into a temp dir inside the install dir (same filesystem as the target, so mv is atomic and /tmp size limits are avoided) -> verify -> mv over; the upgrade lock prevents concurrency. 原子升级：下载到安装目录内的临时目录（与目标同文件系统，mv 才原子，避开 /tmp 空间不足）-> 校验 -> mv 覆盖；升级锁防并发。
cmd_upgrade() {
    # Upgrade lock: failing to get the lock means another upgrade is running, so exit directly (flock is non-blocking). 升级锁：拿不到锁说明已有升级在进行，直接退出（flock 非阻塞）。
    exec 9>"$UPGRADE_LOCK"
    if ! flock -n 9; then
        echo "已有升级在进行（锁：$UPGRADE_LOCK），本次退出。"
        exit 1
    fi
    local port tmp_dir
    port="$(resolve_port "$@")"
    tmp_dir="$(mktemp -d "$INSTALL_DIR/.upgrade.XXXXXX")"
    echo "升级：临时目录 $tmp_dir"
    cleanup_tmp() { rm -rf "$tmp_dir"; }
    trap cleanup_tmp EXIT
    git clone --branch "$MBOT_PINNED_TAG" --depth 1 "$REPO_URL" "$tmp_dir/new"
    # Verify BEFORE touching the live version: the new code must be
    # exactly the pinned release (tag + pinned commit when set), and
    # the hashed lockfile must be present. A moved tag, a wrong
    # checkout or a missing lockfile stops the upgrade here; the live
    # version is untouched. 先校验再动线上版本：新代码必须是钉死的已
    # 发布版本（tag + 钉死的 commit），且带哈希的 lockfile 必须在；
    # tag 被移动、签出不对或缺 lockfile 时在这里停下，不动线上版本。
    if ! (cd "$tmp_dir/new" && git fetch origin --tags --quiet \
            && verify_pinned_head "$tmp_dir/new"); then
        echo "升级失败：新版本不是钉死的已发布版本 $MBOT_PINNED_TAG（tag/commit 校验不过），已停止，未动线上版本。"
        exit 1
    fi
    # Verify: continue only when the key files are all present (stop when any is missing; the live version is untouched). 校验：关键文件齐全才继续（缺了就停，不动线上版本）。
    for required in web/app.py requirements.txt requirements.lock requirements-pip.lock web/config.py; do
        if [ ! -f "$tmp_dir/new/$required" ]; then
            echo "升级失败：新版本缺关键文件 $required，已停止，未动线上版本。"
            exit 1
        fi
    done
    rm -rf "$BACKUP_DIR"
    mkdir -p "$BACKUP_DIR"
    for entry in web oci tgbot clouds mcp_server.py requirements.txt requirements.lock requirements-pip.lock; do
        [ -e "$INSTALL_DIR/$entry" ] && cp -a "$INSTALL_DIR/$entry" "$BACKUP_DIR/"
    done
    echo "当前版本已备份到 $BACKUP_DIR"
    systemctl stop "$SERVICE_NAME" || true
    for entry in web oci tgbot clouds mcp_server.py requirements.txt requirements.lock requirements-pip.lock; do
        rm -rf "$INSTALL_DIR/$entry"
        mv "$tmp_dir/new/$entry" "$INSTALL_DIR/$entry"
    done
    # L-2（v2.29.2）：升级路径也要先核对 pip 钉死版本（与 cmd_install
    # 同款检查；新版 lockfile 里的 pip 不是 MBOT_PINNED_PIP 时停下、
    # 回滚，不装任何依赖）。
    if ! grep -q "^pip==$MBOT_PINNED_PIP[[:space:]]" "$INSTALL_DIR/requirements-pip.lock"; then
        echo "升级失败：新版 requirements-pip.lock 里的 pip 版本不是 $MBOT_PINNED_PIP。"
        rollback_after_failure "pip 钉死版本不一致"
        exit 1
    fi
    # pip itself first, hash-anchored (M1), then the dependency lockfile.
    # pip 自身先钉死（带哈希，M1），再装依赖 lockfile。
    # M-1（v2.29.2）：pip 安装失败时自动从备份恢复旧版并重启，不再
    # 把服务停在原地等人手动 rollback（以前 set -e 下 pip 一失败脚
    # 本直接退出：新代码已上盘、旧依赖未更新、服务停着）。
    if ! "$VENV_DIR/bin/pip" install --require-hashes -r "$INSTALL_DIR/requirements-pip.lock"; then
        rollback_after_failure "pip 钉死安装失败"
        exit 1
    fi
    if ! "$VENV_DIR/bin/pip" install --require-hashes -r "$INSTALL_DIR/requirements.lock"; then
        rollback_after_failure "pip 依赖安装失败"
        exit 1
    fi
    # v2.43.3: env 文件里缺 MBOT_WEB_SECRET 时补上（只生成一次、以后
    # 复用），否则面板每次重启都换随机密钥、已登录会话全失效。
    ensure_web_secret
    systemctl start "$SERVICE_NAME"
    sleep 3
    if health_check; then
        echo "升级成功。"
    else
        echo "升级后健康检查失败，正在自动回滚到旧版…"
        systemctl stop "$SERVICE_NAME" || true
        rollback_after_failure "升级后健康检查失败"
        exit 1
    fi
}

# ---------- 回滚 ----------
cmd_rollback() {
    if [ ! -d "$BACKUP_DIR/web" ]; then
        echo "没有可用的备份（$BACKUP_DIR 不完整），无法回滚。"
        exit 1
    fi
    echo "回滚到备份版本（$BACKUP_DIR）…"
    systemctl stop "$SERVICE_NAME" || true
    restore_backup
    systemctl start "$SERVICE_NAME"
    sleep 3
    health_check
}

# ---------- 主入口 ----------
case "${1:-}" in
    install)  shift; cmd_install "$@" ;;
    upgrade)  shift; cmd_upgrade "$@" ;;
    rollback) cmd_rollback ;;
    start)    systemctl start "$SERVICE_NAME" ;;
    stop)     systemctl stop "$SERVICE_NAME" ;;
    restart)  systemctl restart "$SERVICE_NAME" ;;
    status)   systemctl status "$SERVICE_NAME" ;;
    health)   shift; health_check "$@" ;;
    *)
        echo "用法：$0 install|upgrade|rollback|start|stop|restart|status|health [--port=xxxx]"
        echo "首次部署前请先修改脚本顶部的“配置区”（安装目录、仓库地址、运行用户）。"
        exit 1
        ;;
esac
