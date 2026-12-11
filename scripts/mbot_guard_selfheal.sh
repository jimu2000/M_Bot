#!/bin/bash
# mbot_guard_selfheal.sh — 看门狗/安全守护定时任务防篡改自愈。
#
# 双触发：流量看门狗与安全守护各有 cron（每 10 分钟）+ systemd timer
# （错开分钟）两条独立触发；任一触发运行时先跑本脚本，检查并自动恢复
# 另一条（cron 条目缺失/被改就重写，timer 被禁用/单元被改就重写并
# enable）。脚本文件本身与基线哈希比对，被改立即从只读备份恢复官方
# 内容（备份在安装时由面板/DD 下发后建立，恢复前先验备份哈希，绝不
# 从被篡改文件自我复制）。恢复动作走加密 Bark 报警（疑似篡改），
# 同一签名 1 小时冷却防刷屏，日志每次都记。
#
# 用法：
#   mbot_guard_selfheal.sh --install  建立只读备份+基线、写单元、挂双触发
#   mbot_guard_selfheal.sh            常规自检自愈（守卫每次运行先调）
# systemd 不可用时降级为 cron + 面板巡检，状态文件明确记录 degraded，
# 绝不假装双触发成功。用户主动关闭看门狗时面板写禁用标记，本脚本
# 尊重标记、不把已关闭的看门狗恢复回来。
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

BIN_DIR="${MBOT_GUARD_BIN_DIR:-/usr/local/bin}"
BACKUP_DIR="${MBOT_GUARD_BACKUP_DIR:-/usr/local/lib/mbot-guard-backup}"
STATE_DIR="${MBOT_GUARD_STATE_DIR:-/var/lib/mbot-guard-selfheal}"
SYSTEMD_DIR="${MBOT_GUARD_SYSTEMD_DIR:-/etc/systemd/system}"
BARK_CONFIG_FILE="${MBOT_GUARD_BARK_CONFIG_FILE:-/root/.traffic_guard_bark}"
ENC_KEY_FILE="${MBOT_GUARD_BARK_KEY_FILE:-/root/.bark_enc_key}"
DISABLED_MARKER="${MBOT_WATCHDOG_DISABLED_MARKER:-/root/.mbot_watchdog_disabled}"
CRONTAB_CMD="${MBOT_GUARD_CRONTAB_CMD:-crontab}"
SYSTEMCTL_CMD="${MBOT_GUARD_SYSTEMCTL_CMD:-systemctl}"
SELFHEAL_PATH="${MBOT_GUARD_SELFHEAL_PATH:-$BIN_DIR/mbot_guard_selfheal.sh}"
TRAFFIC_SCRIPT="$BIN_DIR/oracle_traffic_guard.py"
SECURITY_SCRIPT="$BIN_DIR/vps_security_guard.sh"
HASHES_FILE="$BACKUP_DIR/hashes.sha256"
HOST_ID="$(hostname 2>/dev/null || echo unknown)"

TRAFFIC_CRON="*/10 * * * * /usr/bin/python3 $TRAFFIC_SCRIPT check"
SECURITY_CRON="*/10 * * * * $SECURITY_SCRIPT >> /var/log/vps_security_guard.log 2>&1"
SECURITY_RKHUNTER_CRON="0 3 * * 0 $SECURITY_SCRIPT --rkhunter >> /var/log/vps_security_guard_rkhunter.log 2>&1"

mkdir -p "$STATE_DIR" 2>/dev/null
chmod 700 "$STATE_DIR" 2>/dev/null

log() { echo "$(date '+%F %T') [guard-selfheal] $*"; }

# ---------- 加密 Bark（与 vps_security_guard.sh 同款） ----------
_bark_value() {
    [ -f "$BARK_CONFIG_FILE" ] || return 0
    grep -m1 "^$1=" "$BARK_CONFIG_FILE" 2>/dev/null | cut -d= -f2- \
        | tr -d "\"'"
}
bark_enc() {
    local title body key enc_key server iv key_hex iv_hex json ct resp
    key=$(_bark_value BARK_KEY)
    server=$(_bark_value BARK_SERVER); [ -n "$server" ] || server="https://api.day.app"
    enc_key=$(_bark_value BARK_ENC_KEY)
    if [ -z "$enc_key" ] && [ -f "$ENC_KEY_FILE" ]; then
        enc_key=$(cat "$ENC_KEY_FILE" 2>/dev/null)
    fi
    if [ -z "$key" ] || [ -z "$enc_key" ]; then
        log "Bark 未配齐（设备 Key/加密 Key 缺失），报警只记日志，面板巡检会发现"
        return 1
    fi
    title=$(printf '%s' "$1" | tr -d '"\\' | head -c 200)
    body=$(printf '%s' "$2" | tr -d '"\\' | tr '\n\r\t' '   ' | head -c 900)
    iv=$(tr -dc 'A-Za-z0-9' </dev/urandom | head -c 16)
    key_hex=$(printf '%s' "$enc_key" | od -An -tx1 -v | tr -d ' \n')
    iv_hex=$(printf '%s' "$iv" | od -An -tx1 -v | tr -d ' \n')
    json="{\"title\":\"$title\",\"body\":\"$body\",\"sound\":\"alarm\"}"
    ct=$(printf '%s' "$json" | openssl enc -aes-256-cbc -K "$key_hex" \
        -iv "$iv_hex" 2>/dev/null | base64 -w 0) || return 1
    json="{\"device_key\":\"$key\",\"title\":\"$title\",\"body\":\"$body\",\"sound\":\"alarm\",\"group\":\"VPS 安全监控\",\"ciphertext\":\"$ct\",\"iv\":\"$iv\"}"
    resp=$(printf '%s' "$json" | curl -s --max-time 15 -X POST \
        "${server%/}/push" -H "Content-Type: application/json" \
        --data @- 2>&1)
    case "$resp" in *'"code":200'*) return 0 ;; *) return 1 ;; esac
}

# 篡改报警：立即报，同一签名 1 小时冷却（防攻击者反复删条目刷屏）。
alert_tamper() {
    local detail="$1" sig f now mtime
    log "疑似篡改：$detail"
    sig=$(printf '%s' "$detail" | sha256sum | cut -d' ' -f1)
    f="$STATE_DIR/alert_$sig"
    now=$(date +%s)
    if [ -f "$f" ]; then
        mtime=$(stat -c %Y "$f" 2>/dev/null || echo 0)
        if [ $((now - mtime)) -lt 3600 ]; then
            log "同类篡改报警冷却中（1 小时），本次只记日志"
            return 0
        fi
    fi
    touch "$f" 2>/dev/null
    bark_enc "定时任务疑似被篡改，已自动恢复" \
        "主机 $HOST_ID：$detail。已按基线自动恢复，请检查是否有挖矿/病毒在清除监控。" \
        || log "篡改报警 Bark 发送失败（日志与面板巡检仍可查）"
}

systemd_available() {
    if [ -n "${MBOT_GUARD_SYSTEMD_AVAILABLE:-}" ]; then
        [ "$MBOT_GUARD_SYSTEMD_AVAILABLE" = "1" ]
        return $?
    fi
    [ -d /run/systemd/system ] && command -v "$SYSTEMCTL_CMD" >/dev/null 2>&1
}

file_sha() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }
baseline_sha() {
    [ -f "$HASHES_FILE" ] || return 0
    awk -v name="$1" '$2 == name {print $1; exit}' "$HASHES_FILE" 2>/dev/null
}

# ---------- systemd 单元内容（官方模板，恢复时按此重写） ----------
traffic_service_content() {
    cat <<EOF
[Unit]
Description=M_Bot traffic watchdog
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 $TRAFFIC_SCRIPT check
EOF
}
traffic_timer_content() {
    cat <<EOF
[Unit]
Description=M_Bot traffic watchdog timer

[Timer]
OnCalendar=*:2/10
Persistent=true
Unit=mbot-traffic-guard.service

[Install]
WantedBy=timers.target
EOF
}
security_service_content() {
    cat <<EOF
[Unit]
Description=M_Bot security guard
After=network-online.target

[Service]
Type=oneshot
ExecStart=$SECURITY_SCRIPT
EOF
}
security_timer_content() {
    cat <<EOF
[Unit]
Description=M_Bot security guard timer

[Timer]
OnCalendar=*:5/10
Persistent=true
Unit=mbot-security-guard.service

[Install]
WantedBy=timers.target
EOF
}

# 写一个单元文件：内容一致不动；不一致/缺失则重写并标记变化。
# 返回 0=无变化 1=已重写 2=失败。$3=install 时不算篡改。
ensure_unit() {
    local path="$1" content="$2" mode="${3:-check}" tmp
    tmp=$(mktemp) || return 2
    printf '%s\n' "$content" > "$tmp"
    if [ -f "$path" ] && cmp -s "$tmp" "$path"; then
        rm -f "$tmp"; return 0
    fi
    mkdir -p "$(dirname "$path")" 2>/dev/null
    if cp "$tmp" "$path.tmp.$$" 2>/dev/null && chmod 644 "$path.tmp.$$" \
            && mv "$path.tmp.$$" "$path" 2>/dev/null; then
        rm -f "$tmp"
        [ "$mode" = "install" ] || alert_tamper "systemd 单元 $path 缺失或被修改，已重写官方内容"
        return 1
    fi
    rm -f "$tmp" "$path.tmp.$$"
    log "systemd 单元 $path 写入失败"
    return 2
}

ensure_timers() {
    local mode="${1:-check}" changed=0 rc
    if ! systemd_available; then
        printf 'degraded: systemd unavailable, cron+panel patrol only\n' \
            > "$STATE_DIR/systemd_state" 2>/dev/null
        log "systemd 不可用：降级为 cron + 面板巡检（不假装双触发成功）"
        return 0
    fi
    printf 'ok: systemd timer + cron dual trigger\n' \
        > "$STATE_DIR/systemd_state" 2>/dev/null
    ensure_unit "$SYSTEMD_DIR/mbot-traffic-guard.service" \
        "$(traffic_service_content)" "$mode"; rc=$?
    [ "$rc" = "1" ] && changed=1
    ensure_unit "$SYSTEMD_DIR/mbot-traffic-guard.timer" \
        "$(traffic_timer_content)" "$mode"; rc=$?
    [ "$rc" = "1" ] && changed=1
    ensure_unit "$SYSTEMD_DIR/mbot-security-guard.service" \
        "$(security_service_content)" "$mode"; rc=$?
    [ "$rc" = "1" ] && changed=1
    ensure_unit "$SYSTEMD_DIR/mbot-security-guard.timer" \
        "$(security_timer_content)" "$mode"; rc=$?
    [ "$rc" = "1" ] && changed=1
    [ "$changed" = "1" ] && "$SYSTEMCTL_CMD" daemon-reload >/dev/null 2>&1
    local timer
    for timer in mbot-traffic-guard.timer mbot-security-guard.timer; do
        if [ "$timer" = "mbot-traffic-guard.timer" ] \
                && [ -f "$DISABLED_MARKER" ]; then
            continue
        fi
        if ! "$SYSTEMCTL_CMD" is-enabled --quiet "$timer" 2>/dev/null \
                || ! "$SYSTEMCTL_CMD" is-active --quiet "$timer" 2>/dev/null; then
            if "$SYSTEMCTL_CMD" enable --now "$timer" >/dev/null 2>&1; then
                [ "$mode" = "install" ] || alert_tamper \
                    "systemd timer $timer 被禁用或未运行，已重新 enable"
            else
                log "systemd timer $timer 重新 enable 失败"
                [ "$mode" = "install" ] || alert_tamper \
                    "systemd timer $timer 被禁用且重新 enable 失败"
            fi
        fi
    done
    return 0
}

# ---------- cron 双触发 ----------
ensure_cron() {
    local mode="${1:-check}" current filtered desired line missing=0
    if ! command -v "$CRONTAB_CMD" >/dev/null 2>&1; then
        printf 'degraded: crontab unavailable\n' \
            > "$STATE_DIR/cron_state" 2>/dev/null
        log "crontab 不可用：降级为 systemd timer + 面板巡检"
        return 0
    fi
    printf 'ok\n' > "$STATE_DIR/cron_state" 2>/dev/null
    current=$("$CRONTAB_CMD" -l 2>/dev/null || true)
    desired="$SECURITY_CRON
$SECURITY_RKHUNTER_CRON"
    if [ ! -f "$DISABLED_MARKER" ]; then
        desired="$TRAFFIC_CRON
$desired"
    fi
    # 任一官方行缺失，或存在含守卫脚本名但内容不符的行（被改），都要重写。
    while IFS= read -r line; do
        [ -n "$line" ] || continue
        printf '%s\n' "$current" | grep -qxF "$line" || missing=1
    done <<EOF
$desired
EOF
    local stray
    stray=$(printf '%s\n' "$current" \
        | grep -E 'oracle_traffic_guard|vps_security_guard' \
        | grep -vxF -f <(printf '%s\n' "$desired") || true)
    if [ "$missing" = "0" ] && [ -z "$stray" ]; then
        return 0
    fi
    filtered=$(printf '%s\n' "$current" \
        | grep -vE 'oracle_traffic_guard|vps_security_guard' || true)
    {
        [ -n "$filtered" ] && printf '%s\n' "$filtered"
        printf '%s\n' "$desired"
    } | "$CRONTAB_CMD" - 2>/dev/null || {
        log "cron 重写失败"
        [ "$mode" = "install" ] || alert_tamper "看门狗/安全守护 cron 条目缺失或被改且重写失败"
        return 1
    }
    # 写后校验（防 crontab 静默丢失）。
    local after
    after=$("$CRONTAB_CMD" -l 2>/dev/null || true)
    while IFS= read -r line; do
        [ -n "$line" ] || continue
        if ! printf '%s\n' "$after" | grep -qxF "$line"; then
            log "cron 写后校验失败：$line"
            [ "$mode" = "install" ] || alert_tamper "cron 条目写后校验失败，疑似被持续清除"
            return 1
        fi
    done <<EOF
$desired
EOF
    [ "$mode" = "install" ] || alert_tamper \
        "看门狗/安全守护 cron 条目缺失或被修改，已重写官方条目"
    return 0
}

# ---------- 脚本完整性 ----------
# $1=脚本路径 $2=备份文件名。被改/缺失时从只读备份恢复（先验备份哈希）。
ensure_script() {
    local path="$1" name="$2" base current backup backup_sha tmp
    base=$(baseline_sha "$name")
    if [ -z "$base" ]; then
        log "无基线哈希（$name）：跳过完整性校验，面板巡检重装后建立基线"
        return 0
    fi
    current=$(file_sha "$path")
    [ "$current" = "$base" ] && return 0
    backup="$BACKUP_DIR/$name"
    backup_sha=$(file_sha "$backup")
    if [ "$backup_sha" != "$base" ]; then
        alert_tamper "脚本 $path 与基线不一致且只读备份也异常，无法自动恢复，请面板一键重装"
        return 1
    fi
    tmp="$path.restore.$$"
    if cp "$backup" "$tmp" 2>/dev/null && chmod 755 "$tmp" \
            && mv "$tmp" "$path" 2>/dev/null; then
        alert_tamper "脚本 $path 被修改或删除，已从只读备份恢复官方内容"
        return 1
    fi
    rm -f "$tmp"
    alert_tamper "脚本 $path 被修改且恢复失败，请面板一键重装"
    return 1
}

check_integrity() {
    local rc=0
    ensure_script "$TRAFFIC_SCRIPT" "oracle_traffic_guard.py" || rc=1
    ensure_script "$SECURITY_SCRIPT" "vps_security_guard.sh" || rc=1
    # 自愈脚本自身被改：恢复后重新执行一次（防循环标记）。
    if ! ensure_script "$SELFHEAL_PATH" "mbot_guard_selfheal.sh"; then
        rc=1
        if [ "${MBOT_SELFHEAL_REEXEC:-0}" != "1" ] \
                && [ -f "$SELFHEAL_PATH" ]; then
            log "自愈脚本已恢复，重新执行自检"
            MBOT_SELFHEAL_REEXEC=1 exec /bin/bash "$SELFHEAL_PATH" "$@"
        fi
    fi
    return $rc
}

# ---------- 安装：只读备份 + 基线 + 双触发 ----------
do_install() {
    local name path
    mkdir -p "$BACKUP_DIR" "$STATE_DIR" "$BIN_DIR" 2>/dev/null
    chmod 700 "$BACKUP_DIR" "$STATE_DIR" 2>/dev/null
    # 旧备份是只读的，先放开写权限才能更新（root 操作，更新完再锁回）。
    chmod u+w "$BACKUP_DIR"/* 2>/dev/null
    : > "$HASHES_FILE.tmp.$$"
    for name in oracle_traffic_guard.py vps_security_guard.sh \
            mbot_guard_selfheal.sh; do
        case "$name" in
            oracle_traffic_guard.py) path="$TRAFFIC_SCRIPT" ;;
            vps_security_guard.sh) path="$SECURITY_SCRIPT" ;;
            *) path="$SELFHEAL_PATH" ;;
        esac
        if [ ! -f "$path" ]; then
            log "安装自愈：$path 不存在，跳过其备份（面板巡检会报缺失）"
            continue
        fi
        cp "$path" "$BACKUP_DIR/$name" || {
            log "安装自愈：备份 $name 失败"; return 1; }
        chmod 755 "$path" 2>/dev/null
        printf '%s  %s\n' "$(file_sha "$path")" "$name" \
            >> "$HASHES_FILE.tmp.$$"
    done
    mv "$HASHES_FILE.tmp.$$" "$HASHES_FILE" || return 1
    chmod 444 "$BACKUP_DIR"/* 2>/dev/null
    chmod 555 "$BACKUP_DIR" 2>/dev/null
    ensure_cron install
    ensure_timers install
    log "定时任务防篡改已安装：cron + systemd timer 双触发（systemd 不可用时降级记录），只读备份与基线在 $BACKUP_DIR"
    return 0
}

case "${1:-}" in
    --install)
        do_install
        ;;
    *)
        check_integrity
        ensure_cron check
        ensure_timers check
        ;;
esac
