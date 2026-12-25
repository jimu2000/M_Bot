#!/bin/bash
# vps_security_guard.sh — VPS 安全监控（防挖矿 / 持久化检测 / rootkit）
# 用法：
#   vps_security_guard.sh            常规检查（CPU/挖矿连接/持久化），供 cron 每 10 分钟调用
#   vps_security_guard.sh --test     发送一条测试报警
#   vps_security_guard.sh --rkhunter 跑 rkhunter 检查并报警（供 cron 每周调用）
#   vps_security_guard.sh --sync-ssh-port  只跑 SSH 端口同步（UFW + fail2ban 跟随当前端口）
# 报警走加密 Bark 推送（AES-256-CBC，每次随机 IV）。
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

# 路径可用环境变量覆盖（仅供测试隔离；生产默认值不变）。
STATE_DIR="${SECURITY_GUARD_STATE_DIR:-/root/.security_guard}"
BASELINE_DIR="${SECURITY_GUARD_BASELINE_DIR:-/root/.security_baseline}"
ENC_KEY_FILE="${SECURITY_GUARD_BARK_KEY_FILE:-/root/.bark_enc_key}"
JAIL_LOCAL="${SECURITY_GUARD_JAIL_LOCAL:-/etc/fail2ban/jail.local}"
HOST_ID="$(hostname 2>/dev/null || echo unknown)"
HOST_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
[ -z "$HOST_IP" ] && HOST_IP="?"
mkdir -p "$STATE_DIR" "$BASELINE_DIR" 2>/dev/null
ALERT_FAILED=0
# flock 防并发（cron 与手动/dd 安装时并发跑基线竞态）
if command -v flock >/dev/null 2>&1; then
    exec 9>"$STATE_DIR/.guard.lock"
    flock -w 120 9 2>/dev/null || { echo "另一 guard 实例运行中，跳过" >&2; exit 0; }
fi
atomic_write() { local f="$1"; cat > "$f.tmp.$$" && mv "$f.tmp.$$" "$f"; }

# ---------- 容器检测 ----------
# LXC/Docker 等容器里 /proc/loadavg 反映的是宿主机负载（内核不隔离 loadavg），
# 数值与本容器实际负载无关，负载检查在容器内无意义，必须跳过，否则持续误报。
# 单进程 CPU 检查用的是 ps（PID 命名空间隔离，容器内可见），不受影响。
IS_CONTAINER=0
if [ -f /.dockerenv ]; then
    IS_CONTAINER=1
elif command -v systemd-detect-virt >/dev/null 2>&1; then
    _virt=$(systemd-detect-virt 2>/dev/null || echo none)
    case "$_virt" in
        lxc|lxc-libvirt|docker|podman|openvz|systemd-nspawn) IS_CONTAINER=1 ;;
    esac
fi

# ---------- Bark 设备 Key：只读流量看门狗的同一份配置 ----------
# 与 scripts/oracle_traffic_guard.py 共用 /root/.traffic_guard_bark
#（KEY=value 行，600 权限；BARK_KEY 是设备 Key，BARK_SERVER 是自建
# Bark 服务端地址，默认官方 api.day.app）。找不到即明确告警，不再从别的
# 脚本文件里 grep 抠 Key（P2-21：旧回落从两个非契约文件的内容格式里抠
# Key，任一文件改写格式即静默失联）。
BARK_CONFIG_FILE="${SECURITY_GUARD_BARK_CONFIG_FILE:-/root/.traffic_guard_bark}"
BARK_KEY=""
BARK_SERVER="https://api.day.app"
if [ -f "$BARK_CONFIG_FILE" ]; then
    _bk=$(grep -m1 '^BARK_KEY=' "$BARK_CONFIG_FILE" 2>/dev/null | cut -d= -f2- | tr -d '"'"'"'')
    [ -n "$_bk" ] && BARK_KEY="$_bk"
    _bs=$(grep -m1 '^BARK_SERVER=' "$BARK_CONFIG_FILE" 2>/dev/null | cut -d= -f2- | tr -d '"'"'"'')
    [ -n "$_bs" ] && BARK_SERVER="$_bs"
    unset _bk _bs
fi
if [ -z "$BARK_KEY" ]; then
    echo "警告：Bark 设备 Key 未配置（未找到 $BARK_CONFIG_FILE 里的 BARK_KEY），推送将跳过；请检查流量看门狗的 Bark 配置。" >&2
fi
# 找不到 Key 时 BARK_KEY 保持为空，bark_enc 会跳过推送（绝不写死默认值）。

# ---------- 工具函数 ----------
json_safe() { printf '%s' "$1" | tr -d '"\\' | tr '\n\r\t' '   ' | head -c 900; }

bark_enc_core() {
    local title body sound key iv key_hex iv_hex json ct resp
    [ -n "$BARK_KEY" ] || { echo "bark_enc: 未找到 Bark 设备 Key，跳过推送" >&2; return 1; }
    title=$(json_safe "$1"); body=$(json_safe "$2"); sound="${3:-alarm}"
    [ -f "$ENC_KEY_FILE" ] || { echo "bark_enc: 找不到加密 Key 文件 $ENC_KEY_FILE" >&2; return 1; }
    key=$(cat "$ENC_KEY_FILE" 2>/dev/null) || return 1
    [ -n "$key" ] || return 1
    iv=$(tr -dc 'A-Za-z0-9' </dev/urandom | head -c 16)
    key_hex=$(printf '%s' "$key" | od -An -tx1 -v | tr -d ' \n')
    iv_hex=$(printf '%s' "$iv" | od -An -tx1 -v | tr -d ' \n')
    json="{\"title\":\"$title\",\"body\":\"$body\",\"sound\":\"$sound\"}"
    ct=$(printf '%s' "$json" | openssl enc -aes-256-cbc -K "$key_hex" -iv "$iv_hex" 2>/dev/null | base64 -w 0) || return 1
    json="{\"device_key\":\"$BARK_KEY\",\"group\":\"VPS 安全监控\",\"ciphertext\":\"$ct\",\"iv\":\"$iv\"}"
    # S6：Key 放 POST JSON body 经 stdin 传（--data @-），不在 URL/argv 里。
    # title/body 已过 json_safe（去引号/反斜杠），ciphertext/iv 是 base64，
    # BARK_KEY 是设备 Key（字母数字），printf 拼 JSON 安全。
    resp=$(printf '%s' "$json" | curl -s --max-time 15 -X POST "${BARK_SERVER%/}/push" -H "Content-Type: application/json" --data @- 2>&1)
    echo "$resp"
    case "$resp" in *'"code":200'*) return 0;; *) return 1;; esac
}

# 报警冷却：状态文件不存在或已超过冷却秒数 → 返回 0（可以报警）
should_alert() {
    local f="$STATE_DIR/$1" cooldown="${2:-43200}" now mtime age
    [ -f "$f" ] || return 0
    now=$(date +%s); mtime=$(stat -c %Y "$f" 2>/dev/null || echo 0)
    age=$((now - mtime))
    [ "$age" -ge "$cooldown" ]
}
mark_alerted() { touch "$STATE_DIR/$1"; }
# 推送成功才允许调用方 mark/sig：失败记 ALERT_FAILED 且返回非0。
bark_enc() { if bark_enc_core "$@"; then return 0; else ALERT_FAILED=1; log "Bark 推送失败，未进入冷却/去重，下次重试"; return 1; fi; }
clear_alerted() { rm -f "$STATE_DIR/$1"; }

log() { echo "$(date '+%F %T') $*"; }

# ---------- SSH 端口自动识别 + 持续同步（v2.39.0） ----------
# 原则：SSH 端口是单一事实来源，改一处，全跟着变；本函数每次运行
# 都重新识别，端口任何时候变了，下次运行（10 分钟内）自动跟上。
# detect_ssh_port() 照搬 dd_security.sh 的同名函数：ss 监听端口
# 优先，其次 sshd -T，再读配置文件，最后默认 22。
detect_ssh_port() {
    local port=""
    # 1. Actual listening port. 实际监听端口。
    # 不用 grep -P（PCRE 只在 GNU grep 上有，BusyBox/Alpine 等没有；且
    # Debian/Ubuntu 之外的 systemd 发行版未必装 GNU grep）：awk 切分
    # 第 4 列（Local Address:Port）的最后一段，IPv4/IPv6 通用。
    port=$(ss -tlnp 2>/dev/null | awk '/sshd/ {n=split($4, a, ":"); p=a[n]; if (p != "22" && p != "") {print p; found=1; exit} if (first=="") first=p} END {if (!found && first!="") print first}' || true)
    case "$port" in ''|*[!0-9]*) port="" ;; esac
    if [ -n "$port" ]; then echo "$port"; return; fi
    # 2. sshd -T (authoritative over the raw file). sshd -T（比直接读文件准）。
    port=$(sshd -T 2>/dev/null | grep -i '^port ' | head -n1 | awk '{print $2}' || true)
    if [ -n "$port" ]; then echo "$port"; return; fi
    # 3. Raw sshd_config + drop-ins. 直接读 sshd_config 与 drop-in。
    # Debian/Ubuntu 的主配置顶部 Include sshd_config.d/*.conf，先出现
    # 的 Port 生效，所以 drop-in 优先；主文件常把 Port 注释掉，只读它
    # 会漏。glob 无匹配时按字面传给 grep，报错已重定向，不影响。
    port=$(grep -hiE '^[[:space:]]*Port[[:space:]]' /etc/ssh/sshd_config.d/*.conf /etc/ssh/sshd_config 2>/dev/null | head -n1 | awk '{print $2}' || true)
    if [ -n "$port" ]; then echo "$port"; return; fi
    echo "22"
}

# 读 jail.local 里 [sshd] 节的 port；文件不存在或无该行时返回空。
_jail_sshd_port() {
    [ -f "$JAIL_LOCAL" ] || return 1
    awk '/^\[/ { in_sshd = ($0 == "[sshd]") } in_sshd && $1 == "port" { print $3; exit }' "$JAIL_LOCAL" 2>/dev/null
}

# SSH 端口持续同步：每次常规检查开头都跑一次（cron 每 10 分钟），
# 也可单独跑 vps_security_guard.sh --sync-ssh-port。
#   - UFW：当前端口没放行就 ufw allow；状态文件 $STATE_DIR/ssh_port
#     记上次同步的端口，上次端口与当前不同、且旧规则还在，就删掉旧
#     端口的 allow 规则（只删状态文件里记的上次端口，绝不删用户自己
#     加的其他规则；首次运行无状态文件时只加不删）。
#   - fail2ban：jail.local 里 [sshd] 的 port 与当前不同就改写并
#     fail2ban-client reload（只在变了时 reload）。
#   - 端口变化时用 bark_enc + should_alert/mark_alerted 发一次 Bark
#     通知（冷却复用现有机制，变了才报一次，不每 10 分钟刷屏）。
#   - 全部命令先判存在（ufw/fail2ban 未装、jail.local 不存在、LXC
#     等情况跳过不报错）；同步失败只记日志，绝不让整个 guard 退出
#     （函数恒返回 0，调用处再加 || log 兜底）。
sync_ssh_port() {
    local current_port="" last_port="" jail_port="" changed=0
    current_port=$(detect_ssh_port 2>/dev/null || echo "")
    case "$current_port" in ''|*[!0-9]*)
        log "SSH 端口同步：无法识别当前 SSH 端口，跳过"
        return 0
        ;;
    esac

    # ---- UFW ----
    if command -v ufw >/dev/null 2>&1; then
        if ufw status 2>/dev/null | grep -qE "^${current_port}/tcp[[:space:]]+ALLOW"; then
            : # 当前端口已放行
        elif ufw allow "$current_port"/tcp >/dev/null 2>&1; then
            log "SSH 端口同步：UFW 已放行 $current_port/tcp"
            changed=1
        else
            log "SSH 端口同步：UFW 放行 $current_port/tcp 失败（可能为 LXC 容器），跳过"
        fi
        last_port=$(cat "$STATE_DIR/ssh_port" 2>/dev/null || echo "")
        case "$last_port" in ''|*[!0-9]*) last_port="" ;; esac
        if [ -n "$last_port" ] && [ "$last_port" != "$current_port" ]; then
            if ufw status 2>/dev/null | grep -qE "^${last_port}/tcp[[:space:]]+ALLOW"; then
                if ufw --force delete allow "$last_port"/tcp >/dev/null 2>&1; then
                    log "SSH 端口同步：UFW 已删除旧端口 $last_port/tcp 放行规则"
                    changed=1
                else
                    log "SSH 端口同步：UFW 删除旧端口 $last_port/tcp 失败"
                fi
            fi
        fi
        # 状态文件只在 UFW 同步跑过时更新：记的是“已与 UFW 同步过的端口”。
        printf '%s\n' "$current_port" > "$STATE_DIR/ssh_port" 2>/dev/null || true
    else
        log "SSH 端口同步：ufw 未安装，跳过 UFW 同步"
    fi

    # ---- fail2ban ----
    if command -v fail2ban-client >/dev/null 2>&1 && [ -f "$JAIL_LOCAL" ]; then
        jail_port=$(_jail_sshd_port || true)
        if [ -n "$jail_port" ] && [ "$jail_port" != "$current_port" ]; then
            if awk -v port="$current_port" '
                    /^\[/ { in_sshd = ($0 == "[sshd]") }
                    in_sshd && $1 == "port" { $0 = "port = " port; in_sshd = 0 }
                    { print }
                ' "$JAIL_LOCAL" > "$JAIL_LOCAL.tmp" 2>/dev/null \
                && mv "$JAIL_LOCAL.tmp" "$JAIL_LOCAL" 2>/dev/null; then
                if fail2ban-client reload >/dev/null 2>&1; then
                    log "SSH 端口同步：fail2ban [sshd] port 已由 $jail_port 改为 $current_port 并 reload"
                    changed=1
                else
                    log "SSH 端口同步：fail2ban reload 失败（$JAIL_LOCAL 已改为 $current_port）"
                fi
            else
                rm -f "$JAIL_LOCAL.tmp" 2>/dev/null
                log "SSH 端口同步：改写 $JAIL_LOCAL 失败"
            fi
        fi
    else
        log "SSH 端口同步：fail2ban 未安装或 $JAIL_LOCAL 不存在，跳过 fail2ban 同步"
    fi

    # ---- 端口变化通知（只报一次，冷却复用 should_alert） ----
    if [ "$changed" = "1" ]; then
        if should_alert "ssh_port_alerted" 86400; then
            bark_enc "SSH 端口已变化，防护已自动跟上" "主机 $HOST_ID ($HOST_IP)：SSH 端口变为 $current_port，UFW 与 fail2ban 已自动同步。" "minuet" && mark_alerted "ssh_port_alerted"
        fi
        log "SSH 端口同步：端口变化已同步（当前端口 $current_port）"
    fi
    return 0
}

# ---------- 检查 1：CPU / 进程异常（防挖矿） ----------
# 白名单判定：守护进程名精确匹配；内核线程用锚定正则（必须带 /数字，
# 如 kworker/0:1H、ksoftirqd/0、migration/0、rcuop/0，或完整名 rcu_gp），
# kworker-evil、rcu-malware 这类带横杠的仿冒名一律不放行。
is_whitelisted_pid() { # comm 白名单 + exe 路径核验，防改名冒充
    local pid="$1" comm="$2" exe
    is_whitelisted_comm "$comm" || return 1
    exe=$(readlink "/proc/$pid/exe" 2>/dev/null || echo "")
    [ -z "$exe" ] && return 0  # 内核线程
    case "$exe" in /tmp/*|/dev/shm/*|/var/tmp/*|*"(deleted)") return 1;; esac
    case "$comm" in
        xray) case "$exe" in */xray) return 0;; *) return 1;; esac;;
        nginx) case "$exe" in */nginx) return 0;; *) return 1;; esac;;
    esac
    return 0
}
proc_cpu_ticks() { awk '{print $14+$15}' "/proc/$1/stat" 2>/dev/null || echo ""; }
is_whitelisted_comm() {
    local comm="$1"
    case "$comm" in
        xray|nginx|crowdsec|cscli|fail2ban-server|sshd|systemd|cron|vnstatd|r_client|wireguard-go|wg|unattended-upgr|apt|dpkg|ps|bash|sh|awk|grep|dockerd|containerd|docker-proxy|ss|sleep|curl|openssl|base64|od|tr|head|sort|find|sha256sum|systemctl|crontab|kthreadd|kdevtmpfs)
            return 0 ;;
    esac
    [[ "$comm" =~ ^(kworker|ksoftirqd|migration|watchdog|rcuop|rcuos|rcub)/[0-9]+(:[0-9A-Za-z]+)?$ ]] && return 0
    [[ "$comm" =~ ^rcu_(gp|preempt|sched|par_gp)$ ]] && return 0
    return 1
}

check_crowdsec() {
    # CrowdSec 缺失/未运行必须报警（2026-12-25 两台机器漏装无人报）。
    if ! command -v crowdsec >/dev/null 2>&1; then
        if should_alert "crowdsec_missing_alerted" 86400; then
            bark_enc "CrowdSec 未安装" "主机 $HOST_ID ($HOST_IP)：CrowdSec 未安装，社区黑名单防护缺失，请重跑加固脚本安装。" "alarm" && mark_alerted "crowdsec_missing_alerted"
        fi
        log "CrowdSec 未安装"
        return
    fi
    clear_alerted "crowdsec_missing_alerted"
    if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ] \
            && ! systemctl is-active --quiet crowdsec 2>/dev/null; then
        systemctl restart crowdsec 2>/dev/null || true
        if ! systemctl is-active --quiet crowdsec 2>/dev/null \
                && should_alert "crowdsec_inactive_alerted" 86400; then
            bark_enc "CrowdSec 未运行" "主机 $HOST_ID ($HOST_IP)：CrowdSec 已安装但未运行且自动重启失败，请检查。" "alarm" && mark_alerted "crowdsec_inactive_alerted"
        fi
    else
        clear_alerted "crowdsec_inactive_alerted"
    fi
}


check_cpu() {
    local ncpu load1 top_pid top_name top_cpu suspect_file
    ncpu=$(nproc 2>/dev/null || echo 1)
    load1=$(awk '{print $1}' /proc/loadavg 2>/dev/null || echo 0)

    top_pid=""; top_name=""; top_cpu=""
    while read -r pid comm cpu; do
        is_whitelisted_pid "$pid" "$comm" && continue
        # ps %cpu 是生命周期平均：对候选做 2 秒间隔采样算当前占用。
        _t1=$(proc_cpu_ticks "$pid"); sleep 2; _t2=$(proc_cpu_ticks "$pid")
        if [ -n "$_t1" ] && [ -n "$_t2" ]; then
            cpu=$(awk -v d="$((_t2-_t1))" 'BEGIN{printf "%.1f", d/2}')
        fi
        top_pid="$pid"; top_name="$comm"; top_cpu="$cpu"; break
    done < <(ps -eo pid,comm,%cpu --sort=-%cpu 2>/dev/null | tail -n +2 | head -50)

    suspect_file="$STATE_DIR/cpu_suspect"
    # 规则 A：单个非白名单进程 CPU > 50%，连续两次检查都存在 → 报警
    if [ -n "$top_cpu" ] && awk -v c="$top_cpu" 'BEGIN{exit !(c > 50)}'; then
        if [ -f "$suspect_file" ]; then
            local old_pid old_name
            read -r old_pid old_name < "$suspect_file" 2>/dev/null
            if [ "$old_pid" != "$top_pid" ] || [ "$old_name" != "$top_name" ]; then
                echo "$top_pid $top_name" > "$suspect_file"
            elif [ "$old_pid" = "$top_pid" ] && [ "$old_name" = "$top_name" ]; then
                if should_alert "cpu_alerted" 43200; then
                    bark_enc "CPU 异常告警" "主机 $HOST_ID ($HOST_IP)：进程 $top_name (PID $top_pid) CPU 占用 $top_cpu%，已持续超过 10 分钟，疑似挖矿，请检查。" "alarm" && mark_alerted "cpu_alerted"
                    log "CPU 报警: $top_name PID $top_pid CPU $top_cpu%"
                fi
            fi
        else
            echo "$top_pid $top_name" > "$suspect_file"
        fi
    else
        rm -f "$suspect_file"
        if [ -f "$STATE_DIR/cpu_alerted" ]; then
            bark_enc "CPU 已恢复正常" "主机 $HOST_ID ($HOST_IP)：CPU 占用已恢复正常。" "minuet" && clear_alerted "cpu_alerted"
            log "CPU 恢复通知已发送"
        fi
    fi

    # 规则 B：1 分钟负载 > 2×核数，连续两次 → 报警（多线程挖矿）
    # 容器内跳过：/proc/loadavg 是宿主机负载，无参考价值
    if [ "$IS_CONTAINER" -eq 1 ]; then
        rm -f "$STATE_DIR/load_suspect"
        clear_alerted "load_alerted"
    elif awk -v l="$load1" -v n="$ncpu" 'BEGIN{exit !(l > 2*n)}'; then
        if [ -f "$STATE_DIR/load_suspect" ]; then
            if should_alert "load_alerted" 43200; then
                bark_enc "系统负载异常" "主机 $HOST_ID ($HOST_IP)：1 分钟负载 $load1，CPU 核数 $ncpu，负载持续过高，疑似挖矿或异常进程，请检查。" "alarm" && mark_alerted "load_alerted"
                log "负载报警: load $load1 / ncpu $ncpu"
            fi
        else
            touch "$STATE_DIR/load_suspect"
        fi
    else
        rm -f "$STATE_DIR/load_suspect"
        clear_alerted "load_alerted"
    fi
}

# ---------- 检查 2：挖矿连接 ----------
check_mining() {
    local ports="3333|3334|4444|5555|7777|9999|14433|14444|45700"
    local found sig sig_file
    found=$(ss -tnp state established 2>/dev/null | awk -v ports="$ports" '
        NR>1 {
            peer=$5; n=split(peer, parts, ":"); port=parts[n]
            local_addr=$4; m=split(local_addr, lp, ":"); lport=lp[m]
            if (port ~ "^(" ports ")$" && lport+0 > 32768) {
                proc="(unknown)"
                if (index($0, "users:((\"") > 0) {
                    proc=substr($0, index($0, "users:((\"") + 9)
                    sub(/".*$/, "", proc)
                }
                if (proc ~ /^(xray|nginx|sshd|crowdsec)$/) next
                print port, peer, proc
            }
        }')
    sig_file="$STATE_DIR/mining_sig"
    if [ -n "$found" ]; then
        sig=$(printf '%s' "$found" | sha256sum | cut -d' ' -f1)
        if [ ! -f "$sig_file" ] || [ "$(cat "$sig_file" 2>/dev/null)" != "$sig" ]; then
            local detail
            detail=$(printf '%s' "$found" | head -3 | tr '\n' ';' | head -c 400)
            if bark_enc "疑似挖矿连接" "主机 $HOST_ID ($HOST_IP)：发现到矿池端口的出站连接：$detail，请检查。" "alarm"; then echo "$sig" > "$sig_file"; mark_alerted "mining_alerted"; fi
            log "挖矿连接报警: $detail"
        elif should_alert "mining_alerted" 86400; then
            local detail
            detail=$(printf '%s' "$found" | head -3 | tr '\n' ';' | head -c 400)
            bark_enc "疑似挖矿连接（持续）" "主机 $HOST_ID ($HOST_IP)：矿池连接仍在持续：$detail，请检查。" "alarm" && mark_alerted "mining_alerted"
            log "挖矿连接提醒: $detail"
        fi
    else
        rm -f "$sig_file"
        clear_alerted "mining_alerted"
    fi
}

# ---------- 检查 3：持久化基线对比 ----------
# 返回：0=无变化，1=有变化，2=首次创建基线
baseline_check() {
    local name="$1" content="$2" f="$BASELINE_DIR/$1"
    if [ ! -f "$f" ]; then
        printf '%s\n' "$content" | atomic_write "$f"
        log "基线已创建: $name"
        return 2
    fi
    if printf '%s\n' "$content" | diff -q "$f" - >/dev/null 2>&1; then
        return 0
    fi
    return 1
}

# 已知良性的持久化内容（我们自己的工具）：返回 0=良性
is_known_good_text() {
    local text="$1"
    printf '%s' "$text" | grep -qiE \
        -e 'acme\.sh' \
        -e 'oracle_traffic_guard\.py' \
        -e 'auto_limit\.sh' \
        -e 'vps_security_guard\.sh' \
        -e 'mail_forwarder\.py' \
        -e 'xray-auto-update\.sh' \
        -e 'nginx-auto-update\.sh' \
        -e 'rbot-clone' \
        -e 'r_client' \
        -e 'rkhunter' \
        -e 'unattended-upgrade' \
        -e 'vnstat' \
        -e 'certbot' \
        -e 'letsencrypt' \
        && return 0
    return 1
}

# 新增行是否完全匹配已知模板（我们自己的脚本/工具）：返回 0=匹配。
# 只有全部新增行都匹配，check_persistence 才自动采纳进基线；否则只
# 记日志并通知，不采纳。模板用整行锚定，不做子串匹配；路径限定在
# /usr/local/bin、/usr/local/sbin、/root、/opt、/etc（/tmp、/dev/shm
# 下同名脚本不认）。另：模板尾部原先 `([[:space:]].*)?` 会放过
# `--参数; 恶意命令` 这种追加注入（Gemini 批 5 低危），所以模板匹
# 配后还要过一道尾部元字符检查：先去掉我方合法的 `>>` 与 `2>&1`
# （自家 cron 行确实用它们重定向日志），再拒 `; & | 反引号 $( < >`
# 任一残留；单 `>` 覆盖重定向也不认，只认 `>>` 追加。
is_known_good_line() {
    local line="$1"
    line=$(printf '%s' "$line" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
    [ -z "$line" ] && return 0
    case "$line" in \#*) return 0 ;; esac
    printf '%s' "$line" | grep -qE '^(PATH|SHELL|MAILTO|HOME|LANG|LC_ALL)=[^;|&`$<>]*$' && return 0
    # P2（ChatGPT 批 5，v2.29.2）：白名单改精确绝对路径锚定——以前
    # 目录与脚本名之间有 [^[:space:]]* 前缀，/usr/local/bin/evil-
    # vps_security_guard.sh 这类带任意前缀的伪装名也能匹配白名单
    # 后缀（v2.29.1 只修了同一处的行尾注入，没修这处前缀）。现在
    # 脚本名必须紧跟目录斜杠，子目录/前缀一律不认；自家真实部署
    # 的 cron 行全是 /usr/local/bin/<工具名> 这类精确路径（见
    # dd_security.sh），不受影响。
    # 自有工具/系统服务精确路径（2026-12-22 误报修复）：cron.d 内容行、
    # systemd ExecStart 的 path= 提取结果、acme.sh 引号 cron 行。
    printf '%s' "$line" | grep -qE '^([0-9*/,-]+[[:space:]]+){5}(root[[:space:]]+)?(/opt/m_bot_vps/traffic-report\.sh|/opt/rbot-clone/scripts/mbot-web-start\.sh)([[:space:]][0-9]+)?([[:space:]]*(>>|2>>)[[:space:]]*/var/log/[A-Za-z0-9_.-]+\.log)?([[:space:]]+2>&1)?$' && return 0
    printf '%s' "$line" | grep -qE '^(/usr/sbin/(nginx|cron|sshd|vnstatd|exim4|ifup)|/usr/bin/(crowdsec|crowdsec-firewall-bouncer|fail2ban-server)|/(usr/)?lib/ufw/ufw-init|/usr/share/unattended-upgrades/unattended-upgrade-shutdown|/usr/local/bin/xray|/lib/apparmor/apparmor\.systemd|/sbin/e2scrub_all|/opt/m_bot_vps/traffic-report\.sh|/opt/rbot-clone/scripts/mbot-web-start\.sh)$' && return 0
    printf '%s' "$line" | grep -qE '^([0-9*/,-]+[[:space:]]+){5}"/root/\.acme\.sh"/acme\.sh --cron --home "/root/\.acme\.sh" > /dev/null$' && return 0
    printf '%s' "$line" | grep -qE '^0 4 \* \* 0 root apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y --only-upgrade modsecurity-crs libcoraza1 >> /var/log/coraza-update\.log 2>&1 && nginx -t >> /var/log/coraza-update\.log 2>&1 && systemctl reload nginx >> /var/log/coraza-update\.log 2>&1$' && return 0
    printf '%s' "$line" | grep -qE '^([0-9,]+[[:space:]]+){5}root[[:space:]]+\[ -x /usr/lib/php/sessionclean \] && if \[ ! -d /run/systemd/system \]; then /usr/lib/php/sessionclean; fi$' && return 0
    printf '%s' "$line" | grep -qE '^([0-9]+[[:space:]]+){5}root test -e /run/systemd/system \|\| SERVICE_MODE=1 (/usr/libexec/e2fsprogs/e2scrub_all_cron|/sbin/e2scrub_all -A -r)$' && return 0
    printf '%s' "$line" | grep -qE '^(PATH=/usr/libexec/sysstat:/usr/sbin:/usr/sbin:/usr/bin:/sbin:/bin|([0-9*/,-]+[[:space:]]+){5}root command -v debian-sa1 > /dev/null && debian-sa1 (1 1|60 2))$' && return 0
    # cron 行：5 段时间 + 可选用户 + 我们的脚本/工具
    # L-1（v2.29.2）：python3 前允许 /usr/bin/ 前缀（dd_security.sh
    # 写的是 /usr/bin/python3 /usr/local/bin/oracle_traffic_guard.py
    # check；以前模板只认裸 python3，该行判 NOT-GOOD，基线后重加会
    # 永久“待确认”且永不自动采纳）。
    printf '%s' "$line" | grep -qE '^[0-9*/,-]+[[:space:]]+[0-9*/,-]+[[:space:]]+[0-9*/,-]+[[:space:]]+[0-9*/,-]+[[:space:]]+[0-9*/,-]+[[:space:]]+(root[[:space:]]+)?((/usr/bin/)?python3[[:space:]]+)?/(usr/local/bin|usr/local/sbin|root|opt|etc)/(oracle_traffic_(guard|ultimate)\.py|vps_security_guard\.sh|mbot_guard_selfheal\.sh|crowdsec-batch-enroll\.sh|xray-auto-update\.sh|nginx-auto-update\.sh|mail_forwarder\.py|auto_limit\.sh|rkhunter|unattended-upgrade|vnstat|certbot|acme\.sh|rbot-clone|r_client)([[:space:]].*)?$' || {
        # 裸命令（systemd ExecStart 去掉前缀后）：我们的脚本/工具
        printf '%s' "$line" | grep -qE '^((/usr/bin/)?python3[[:space:]]+)?/(usr/local/bin|usr/local/sbin|root|opt|etc)/(oracle_traffic_(guard|ultimate)\.py|vps_security_guard\.sh|mbot_guard_selfheal\.sh|crowdsec-batch-enroll\.sh|xray-auto-update\.sh|nginx-auto-update\.sh|mail_forwarder\.py|auto_limit\.sh|rkhunter|unattended-upgrade|vnstat|certbot|acme\.sh|rbot-clone|r_client)([[:space:]].*)?$' || return 1
    }
    local _clean
    # L-6（v2.29.2）：先把 2>> 折成 2> 再剥离——以前直接剥 ">>"
    # 时 "2>>/var/log/e.log" 里的 ">>" 被剥掉、只剩 "2/..."，元字
    # 符检查看不到 ">"，整行放行。2>> 不在我方白名单里（只认 ">>"
    # 与 "2>&1"），折成 2> 后残留 ">" 即被拒。
    # GPT 审查（v3.2）：只剥 /var/log/*.log 的 >>/2>>，其余重定向
    # 残留 > 即拒（以前无条件剥 >>，>>/etc/cron.d/x 能绕过）。
    case "$line" in *'2>>'*) return 1;; esac
    _clean=$(printf '%s' "$line" | sed 's#2>>[[:space:]]*/var/log/[A-Za-z0-9_.-]*\.log##g; s#>>[[:space:]]*/var/log/[A-Za-z0-9_.-]*\.log##g; s/2>&1//g')
    case "$_clean" in
        *';'*|*'&'*|*'|'*|*'`'*|*'$('*|*'<'*|*'>'*|*'/tmp/'*|*'/dev/shm/'*) return 1 ;;
    esac
    return 0
}

# 新增行是否完全匹配已知模板 *且* 目标文件可信（P2，ChatGPT 批 5，
# v2.29.2）：is_known_good_line 只认模板文本，自动采纳前还要核验
# 目标文件存在且是常规文件（非符号链接）——模板再精确也只能证明
# “路径名像自家的”，不能证明磁盘上的文件真是自家的。取行里第一个
# 绝对路径 token（跳过 cron 时间字段、root、python3 解释器本身；
# /usr/bin/python3 常是符号链接，不能拿它当目标验）；注释/空行无
# 可执行目标，直接算通过（它们进不了基线的可执行内容判定，是否
# 采纳仍由其余行决定）。核验不过时返回 1，调用方只报警、不更新基线。
is_known_good_line_verified() {
    local line="$1" _trimmed="" _tok="" _path=""
    is_known_good_line "$line" || return 1
    _trimmed=$(printf '%s' "$line" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
    [ -z "$_trimmed" ] && return 0
    case "$_trimmed" in \#*) return 0 ;; esac
    for _tok in $_trimmed; do
        case "$_tok" in
            python3|/usr/bin/python3) continue ;;
            /*) _path="$_tok"; break ;;
        esac
    done
    [ -n "$_path" ] || return 1
    [ -f "$_path" ] && [ ! -L "$_path" ]
}

# 可疑特征：返回 0=可疑，1=无可疑特征
# 覆盖：临时目录/隐藏路径执行、下载即执行、编码执行、挖矿特征、编码命令。
is_suspicious_text() {
    local text="$1"
    printf '%s' "$text" | grep -qiE \
        -e '/tmp/' -e '/dev/shm' -e '/var/tmp' \
        -e 'curl[^|]*\|[[:space:]]*(sh|bash|dash)' \
        -e 'wget[^|]*\|[[:space:]]*(sh|bash|dash)' \
        -e 'base64[[:space:]]+(-d|--decode)[^|]*\|[[:space:]]*(sh|bash)' \
        -e 'xmrig|minerd|cryptonight|monero|stratum\+tcp|nicehash' \
        -e ':(3333|4444|5555|7777|9000|14444|20580)\b' \
        -e 'eval[[:space:]]+\$\(' \
        -e 'python[0-9.]*[[:space:]]+-c[[:space:]]+["'"'"']' \
        -e 'perl[[:space:]]+-e[[:space:]]+["'"'"']' \
        -e 'nc[[:space:]]+-[el]+' \
        && return 0
    return 1
}

# 新增 systemd 服务：查它的 ExecStart 再判（只看服务名看不出跑什么）。
# 返回 0=可疑，1=良性。
check_new_service() {
    local unit="$1" exec_line unit_file
    exec_line=$(systemctl show "$unit" -p ExecStart -p ExecStartPre 2>/dev/null \
        | grep -v '^ExecStart=$' | grep -v '^ExecStartPre=$' | head -5)
    [ -z "$exec_line" ] && exec_line=$(systemctl cat "$unit" 2>/dev/null \
        | grep -E '^ExecStart' | head -5)
    # 单元文件不在常规目录（/etc 或 /lib 下的 systemd）→ 可疑
    unit_file=$(systemctl show "$unit" -p FragmentPath 2>/dev/null | cut -d= -f2)
    case "$unit_file" in
        /etc/systemd/system/*|/lib/systemd/system/*|/usr/lib/systemd/system/*) ;;
        *) [ -n "$unit_file" ] && return 0 ;;
    esac
    [ -z "$exec_line" ] && return 1
    # dpkg 包拥有的 unit + ExecStart 二进制（装包新增系统服务）判良性。
    if command -v dpkg >/dev/null 2>&1 && [ -n "$unit_file" ] && dpkg -S "$unit_file" >/dev/null 2>&1; then
        _dpkg_ok=1
        while IFS= read -r _l; do
            [ -z "$_l" ] && continue
            _p=$(printf '%s' "$_l" | sed -n 's/.*path=\([^ ;]*\).*/\1/p')
            [ -z "$_p" ] && _p=$(printf '%s' "$_l" | sed 's/^ExecStart[^=]*=//' | awk '{print $1}')
            case "$_p" in /tmp/*|/dev/shm/*) _dpkg_ok=0;; *) dpkg -S "$_p" >/dev/null 2>&1 || is_known_good_line "$_p" || _dpkg_ok=0;; esac
        done <<EOF3
$exec_line
EOF3
        [ "$_dpkg_ok" = "1" ] && return 1
    fi
    # 任意未知二进制（非已知模板）一律可疑，不只认关键词。
    _known=1
    while IFS= read -r _l; do
        [ -z "$_l" ] && continue
        _p=$(printf '%s' "$_l" | sed -n 's/.*path=\([^ ;]*\).*/\1/p')
        [ -z "$_p" ] && _p=$(printf '%s' "$_l" | sed 's/^ExecStart[^=]*=//' | awk '{print $1}')
        if declare -F is_known_good_line_verified >/dev/null; then is_known_good_line_verified "$_p" || _known=0; else is_known_good_line "$_p" || _known=0; fi
    done <<EOF2
$exec_line
EOF2
    [ "$_known" = "1" ] || return 0
    # M-7（v2.29.2）：可疑特征优先于良性豁免。以前 is_known_good_text
    # 先跑：ExecStart 文本里任一处提到我方工具名（如行尾注释），整
    # 段就跳过可疑检查，恶意行 + 工具名行拼在一起也被抑制（报警级
    # 从 alarm 被压到 minuet）。现在先查可疑：可疑时只有每一行（去
    # 掉 ExecStart=/ExecStartPre= 前缀后）都匹配已知良性模板才算良
    # 性，否则判可疑；无可疑特征时仍算良性。
    if is_suspicious_text "$exec_line"; then
        local _all_good=1 _line _stripped
        while IFS= read -r _line; do
            [ -z "$_line" ] && continue
            _stripped="${_line#ExecStart=}"
            _stripped="${_stripped#ExecStartPre=}"
            is_known_good_line "$_stripped" || _all_good=0
        done <<EOF
$exec_line
EOF
        [ "$_all_good" = "1" ] && return 1
        return 0
    fi
    return 1
}

# systemd 基线内容（C-24，v2.31.2）：v1 只记 list-unit-files 的服务名 +
# enabled 状态，已有服务的 ExecStart 被改成恶意命令时输出不变、完全
# 检测不到。v2 在 v1 内容后追加每个 enabled 服务的：
#   "<unit> FragmentPath=<路径> sha256=<哈希>"
#   "<unit> DropIn:<路径> sha256=<哈希>"（每个 drop-in 一行）
#   "<unit> ExecStart=<systemctl show 原文>"
#   "<unit> ExecStartPre=<systemctl show 原文>"
# 行首仍是 unit 名，所以 check_persistence 里按行首取 unit 名的判定
# （新增/删除、check_new_service、自动采纳）不用改就能覆盖“已有服务
# 启动命令被改”的情况：变化的行 diff 出来，unit 名进 new_units，
# check_new_service 再看当前 ExecStart 是否可疑。
systemd_baseline_content() {
    local units unit show frag drops drop _hash _line
    units=$(systemctl list-unit-files --type=service --state=enabled --no-legend --no-pager 2>/dev/null | sort)
    printf '# systemd-baseline-v2\n'
    printf '%s\n' "$units"
    while IFS= read -r _line; do
        unit="${_line%% *}"
        [ -z "$unit" ] && continue
        show=$(systemctl show "$unit" -p FragmentPath,DropInPaths,ExecStart,ExecStartPre 2>/dev/null)
        frag=$(printf '%s\n' "$show" | sed -n 's/^FragmentPath=//p' | head -1)
        if [ -n "$frag" ]; then
            if [ -f "$frag" ]; then
                _hash=$(sha256sum "$frag" 2>/dev/null | cut -d' ' -f1)
                printf '%s FragmentPath=%s sha256=%s\n' "$unit" "$frag" "${_hash:-missing}"
            else
                printf '%s FragmentPath=%s sha256=missing\n' "$unit" "$frag"
            fi
        fi
        drops=$(printf '%s\n' "$show" | sed -n 's/^DropInPaths=//p' | head -1)
        for drop in $drops; do
            if [ -f "$drop" ]; then
                _hash=$(sha256sum "$drop" 2>/dev/null | cut -d' ' -f1)
                printf '%s DropIn:%s sha256=%s\n' "$unit" "$drop" "${_hash:-missing}"
            else
                printf '%s DropIn:%s sha256=missing\n' "$unit" "$drop"
            fi
        done
        printf '%s\n' "$show" | grep '^ExecStart' | sed -E 's/start_time=\[[^]]*\]//g; s/pid=[0-9]+//g; s/code=[^ ;]+//g; s/status=[0-9/]+//g' | while IFS= read -r _line; do
            printf '%s %s\n' "$unit" "$_line"
        done
    done <<EOF
$units
EOF
}

# systemd 基线 v1 → v2 一次性迁移（C-24，v2.31.2）：旧基线无版本标记
# （首行不是 "# systemd-baseline-v2"），只记服务名、无法证明旧
# ExecStart 未被改过，所以直接用当前内容重建——与首次创建基线同等
# 信任级别，只记一行日志，不报警，避免升级后全量误报。调用方须在
# 调用前把新内容放进 $systemd_content。
_migrate_systemd_baseline() {
    local f="$BASELINE_DIR/systemd.txt"
    [ -f "$f" ] || return 0
    head -n 1 "$f" 2>/dev/null | grep -q '^# systemd-baseline-v2$' && return 0
    printf '%s\n' "$systemd_content" > "$f"
    log "systemd 基线已迁移到 v2（新增 unit 文件 + drop-in 哈希与 ExecStart/ExecStartPre 记录）"
}

check_persistence() {
    local changed="" rc sig sig_file
    local cron_content crond_content systemd_content auth_content
    local added="" removed="" detail="" suspicious=0
    local f new_units unit adoptable detail_short _line _exec _all_good
    local changed_units

    cron_content=$(crontab -l 2>/dev/null || echo "(no crontab)")
    baseline_check "crontab.txt" "$cron_content"; rc=$?
    [ "$rc" -eq 1 ] && changed="$changed crontab"
    crond_content=$(find /etc/cron.d \( -type f -o -type l \) -print0 2>/dev/null | sort -z | xargs -0 -r sha256sum 2>/dev/null | sort -k2)
    baseline_check "cron_d.txt" "$crond_content"; rc=$?
    [ "$rc" -eq 1 ] && changed="$changed cron.d"
    systemd_content=$(systemd_baseline_content)
    _migrate_systemd_baseline
    baseline_check "systemd.txt" "$systemd_content"; rc=$?
    [ "$rc" -eq 1 ] && changed="$changed systemd"
    auth_content=$(cat /root/.ssh/authorized_keys 2>/dev/null || echo "(no authorized_keys)")
    baseline_check "authorized_keys.txt" "$auth_content"; rc=$?
    [ "$rc" -eq 1 ] && changed="$changed authorized_keys"

    [ -z "$changed" ] && return 0

    # ---- 提取新增/删除行，逐项判定是否异常 ----
    case "$changed" in
        *crontab*)
            added=$(printf '%s\n' "$cron_content" \
                | diff "$BASELINE_DIR/crontab.txt" - 2>/dev/null | grep '^> ' | sed 's/^> //')
            removed=$(printf '%s\n' "$cron_content" \
                | diff "$BASELINE_DIR/crontab.txt" - 2>/dev/null | grep '^< ' | sed 's/^< //')
            detail="$detail[crontab 新增] $added "
            ;;
    esac
    case "$changed" in
        *cron.d*)
            # cron.d 基线是哈希列表：找出新增/变化的文件，读内容再判
            f=$(printf '%s\n' "$crond_content" \
                | diff "$BASELINE_DIR/cron_d.txt" - 2>/dev/null | grep '^> ' | sed 's/^> [0-9a-f]*[[:space:]][* ]//')
            added="$added $(for x in $f; do [ -f "$x" ] && cat "$x"; done 2>/dev/null)"
            removed="$removed $(printf '%s\n' "$crond_content" | diff "$BASELINE_DIR/cron_d.txt" - 2>/dev/null | grep '^< ' | sed 's/^< [0-9a-f]*[[:space:]][* ]//')"
            detail="$detail[cron.d 变化文件] $f $added "
            ;;
    esac
    case "$changed" in
        *systemd*)
            # C-24 附带修：diff 行是 "> <内容>"，unit 名在 $2 不在 $1——
            # 以前 awk 取 $1 永远得到 ">"，check_new_service 实际查的是
            # ">" 这个不存在的服务（恒良性），新增/变化的服务直接被
            # 自动采纳，等于没检查。改 $2 后才真正按 unit 名判定。
            new_units=$(printf '%s\n' "$systemd_content" \
                | diff "$BASELINE_DIR/systemd.txt" - 2>/dev/null | grep '^> ' | awk '{print $2}')
            removed="$removed $(printf '%s\n' "$systemd_content" \
                | diff "$BASELINE_DIR/systemd.txt" - 2>/dev/null | grep '^< ' | awk '{print $2}')"
            detail="$detail[systemd 新增] $new_units "
            # C-24（v2.31.2）：v2 基线里已有服务的 ExecStart / unit 文件
            # 变化也会落在 diff 的 '>' 行（行首仍是 unit 名），须与全新
            # 服务区分开：名字已在旧基线里的不是新增、是已有服务被改动，
            # 单独标出来，否则“启动命令被改”会被误写成“新增服务”。
            changed_units=""
            for unit in $new_units; do
                if awk -v u="$unit" '$1 == u { found = 1 } END { exit !found }' \
                        "$BASELINE_DIR/systemd.txt" 2>/dev/null; then
                    changed_units="$changed_units $unit"
                fi
            done
            [ -n "$changed_units" ] && detail="$detail[systemd 已有服务变化] $changed_units "
            for unit in $new_units; do
                if check_new_service "$unit"; then
                    suspicious=1
                    detail="$detail[可疑服务 $unit] $(systemctl show "$unit" -p ExecStart 2>/dev/null | head -1) "
                fi
            done
            # 安全服务被移除 = 有人在关防御，直接判可疑。只算真正消失的
            # unit：已有服务内容变化时旧行也进 removed，不能误判（2026-12-22）。
            for unit in $removed; do
                case " $new_units " in *" $unit "*) continue ;; esac
                printf '%s' "$unit" | grep -qiE 'crowdsec|fail2ban|ufw|security_guard|rkhunter' && suspicious=1
            done
            ;;
    esac
    case "$changed" in
        *authorized_keys*)
            # 新 SSH 公钥一律判可疑（可能是后门），必须人工确认
            suspicious=1
            detail="$detail[authorized_keys 变化 sha256=$(printf '%s' "$auth_content" | sha256sum | cut -d' ' -f1) 指纹=$(printf '%s' "$auth_content" | ssh-keygen -lf - 2>/dev/null | awk '{print $2}' | tr '\n' ',')] 请核对新增公钥 "
            ;;
    esac
    # 新增的 cron 内容：可疑特征优先于良性豁免（M-7，v2.29.2）——
    # 先查可疑，可疑时只有新增的每一行都匹配已知良性模板才不算可
    # 疑。以前整段文本任一子串提到我方工具名（如行尾注释
    # # oracle_traffic_guard.py）就整段跳过可疑检查，恶意行 +
    # 工具名行拼在一起时 suspicious 被抑制、报警级从 alarm 压到 minuet。
    if [ -n "$added" ]; then
        if is_suspicious_text "$added"; then
            _all_good=1
            while IFS= read -r _line; do
                [ -z "$_line" ] && continue
                is_known_good_line "$_line" || _all_good=0
            done <<EOF
$added
EOF
            [ "$_all_good" = "1" ] || suspicious=1
        fi
    fi
    # 被删除的 cron 里有安全监控脚本 = 有人在关监控
    printf '%s' "$removed" | grep -qiE 'security_guard|rkhunter|fail2ban|crowdsec' && suspicious=1

    # S6：新增 cron/systemd 一律先记日志（每次都记），再通知；
    # 自动采纳仅限新增行完全匹配已知模板（我们自己的脚本/工具的 cron 行
    # 与 systemd ExecStart 行），其余一律只通知、不采纳（基线保持原样，
    # 下次仍会比对到同一变化，靠 sig 去重不重复推送）。
    echo "$(date '+%F %T') 持久化变化:$changed $detail" >> "$STATE_DIR/persist_changes.log"
    log "持久化变化:$changed $detail"
    sig_file="$STATE_DIR/persist_sig"
    sig=$(printf '%s' "$changed $detail $(printf '%s' "$cron_content$crond_content$systemd_content$auth_content" | sha256sum | cut -d' ' -f1)" | sha256sum | cut -d' ' -f1)
    if [ "$suspicious" -eq 1 ]; then
        # 异常：推送报警，附上实际变化内容；同一变化只推一次，不每天重复
        if [ ! -f "$sig_file" ] || [ "$(cat "$sig_file" 2>/dev/null)" != "$sig" ]; then
            detail=$(printf '%s' "$detail" | tr '\n' ' ' | head -c 400)
            bark_enc "可疑持久化变化" "主机 $HOST_ID ($HOST_IP)：发现可疑持久化变化（$changed），请检查是否被入侵。变化：$detail" "alarm" && echo "$sig" > "$sig_file"
            log "持久化可疑变化报警:$changed $detail"
        else
            log "持久化可疑变化与上次相同，不重复报警:$changed"
        fi
    else
        # 是否可自动采纳：新增的每一行都必须完全匹配已知模板 *且*
        # 目标文件可信（P2，ChatGPT 批 5：is_known_good_line_verified
        # 额外核验文件存在且是常规文件、非符号链接；不能证明可信时
        # 只报警、不更新基线）。
        adoptable=1
        case "$changed" in *authorized_keys*) adoptable=0 ;; esac
        # 删除型变化一律不自动采纳（删监控/删文件洗白）。
        [ -n "$(printf '%s' "$removed" | tr -d ' \n')" ] && adoptable=0
        for unit in $removed; do
            case " $new_units " in *" $unit "*) continue ;; esac
            printf '%s' "$unit" | grep -qiE 'crowdsec|fail2ban|ufw|security_guard|rkhunter' && adoptable=0
        done
        while IFS= read -r _line; do
            [ -z "$_line" ] && continue
            is_known_good_line_verified "$_line" || adoptable=0
        done <<EOF
$added
EOF
        for unit in $new_units; do
            _exec=$(systemctl show "$unit" -p ExecStart 2>/dev/null | head -1 | sed -n 's/^ExecStart={[[:space:]]*path=\([^ ;]*\).*/\1/p')
            [ -z "$_exec" ] && _exec=$(systemctl show "$unit" -p ExecStart 2>/dev/null | sed 's/^ExecStart=//' | head -1)
            if [ -n "$_exec" ]; then
                is_known_good_line_verified "$_exec" || adoptable=0
                # GPT 审查（v3.2）：path= 可信不代表 argv 安全，argv 首
                # token 须与 path 一致且不引用 /tmp、/dev/shm 与元字符。
                _argv=$(systemctl show "$unit" -p ExecStart 2>/dev/null | head -1 | sed -n 's/.*argv\[\]=\(.*\); ignore_errors=.*/\1/p')
                if [ -n "$_argv" ]; then
                    case "$_argv" in "$_exec"|"$_exec "*) ;; *) adoptable=0 ;; esac
                    case "$_argv" in *'/tmp/'*|*'/dev/shm/'*|*'`'*|*'$('*|*'|'*|*'&'*|*'<'*|*'>'*) adoptable=0 ;; esac
                fi
            fi
        done
        if [ "$adoptable" -eq 1 ]; then
            case "$changed" in *crontab*) printf '%s\n' "$cron_content" | atomic_write "$BASELINE_DIR/crontab.txt";; esac
            case "$changed" in *cron.d*) printf '%s\n' "$crond_content" | atomic_write "$BASELINE_DIR/cron_d.txt";; esac
            case "$changed" in *systemd*) printf '%s\n' "$systemd_content" | atomic_write "$BASELINE_DIR/systemd.txt";; esac
            rm -f "$sig_file"
            detail_short=$(printf '%s' "$detail" | tr '\n' ' ' | head -c 400)
            if [ -f /var/lib/dpkg/status ] && [ $(( $(date +%s) - $(stat -c %Y /var/lib/dpkg/status 2>/dev/null || echo 0) )) -lt 3600 ]; then
                log "装包后基线自动刷新（dpkg 近1小时变更），不推送"
            else
            bark_enc "持久化变化已自动采纳" "主机 $HOST_ID ($HOST_IP)：新增内容完全匹配已知模板，已自动采纳进基线（$changed）。变化：$detail_short" "minuet"
            fi
            echo "$(date '+%F %T') 自动采纳良性持久化变化:$changed $detail" >> "$STATE_DIR/persist_adopted.log"
            log "持久化良性变化已自动采纳:$changed"
        else
            # 未完全匹配模板：通知一次（sig 去重），不采纳进基线。
            if [ ! -f "$sig_file" ] || [ "$(cat "$sig_file" 2>/dev/null)" != "$sig" ]; then
                detail_short=$(printf '%s' "$detail" | tr '\n' ' ' | head -c 400)
                bark_enc "持久化变化待确认" "主机 $HOST_ID ($HOST_IP)：发现新增持久化内容（$changed），未完全匹配已知模板，未自动采纳，请人工确认。变化：$detail_short" "minuet" && echo "$sig" > "$sig_file"
                log "持久化变化待确认（未采纳）:$changed $detail"
            else
                log "持久化变化与上次相同，不重复通知:$changed"
            fi
        fi
    fi
}

# ---------- rkhunter 检查 ----------
run_rkhunter() {
    if ! command -v rkhunter >/dev/null 2>&1; then
        log "rkhunter 未安装，跳过"
        return 1
    fi
    local out warn_count sig sig_file
    out=$(rkhunter --check --skip-keypress --report-warnings-only 2>&1); _rk_rc=$?
    warn_count=$(printf '%s' "$out" | grep -cE "Warning:" || true)
    warn_count=$(printf '%s' "$warn_count" | tr -d ' ')
    [ -z "$warn_count" ] && warn_count=0
    sig_file="$STATE_DIR/rkhunter_sig"
    if [ "$warn_count" -gt 0 ]; then
        sig=$(printf '%s' "$out" | sha256sum | cut -d' ' -f1)
        if [ ! -f "$sig_file" ] || [ "$(cat "$sig_file" 2>/dev/null)" != "$sig" ]; then
            local sample
            sample=$(printf '%s' "$out" | grep -i "Warning:" | head -5 | tr '\n' ';' | head -c 500)
            bark_enc "rkhunter 发现警告" "主机 $HOST_ID ($HOST_IP)：rkhunter 检查发现 $warn_count 条警告：$sample 详情见 /var/log/rkhunter.log" "alarm" && echo "$sig" > "$sig_file"
            log "rkhunter 报警: $warn_count 条警告"
        else
            log "rkhunter: 警告与上次相同，不重复报警 ($warn_count 条)"
        fi
    elif [ "${_rk_rc:-0}" -ne 0 ]; then
        bark_enc "rkhunter 检查失败" "主机 $HOST_ID ($HOST_IP)：rkhunter 退出码 $_rk_rc 且无 Warning 行，检查未完成：$(printf '%s' "$out" | tail -3 | tr '\n' ';' | head -c 300)" "alarm" || true
        log "rkhunter 检查失败 rc=$_rk_rc"
    else
        rm -f "$sig_file"
        log "rkhunter: 无警告"
    fi
}

# ---------- 主入口 ----------
case "${1:-}" in
    --test)
        log "发送测试报警..."
        resp=$(bark_enc "安全监控测试" "主机 $HOST_ID ($HOST_IP)：VPS 安全监控已部署，加密 Bark 测试报警。" "alarm")
        echo "Bark 返回: $resp"
        case "$resp" in *'"code":200'*) log "测试成功"; exit 0;; *) log "测试失败"; exit 1;; esac
        ;;
    --rkhunter)
        run_rkhunter
        ;;
    --sync-ssh-port)
        sync_ssh_port
        ;;
    *)
        # 防篡改自检：恢复被删的 cron/timer 与被改脚本（疑似篡改报警）。
        if [ -f /usr/local/bin/mbot_guard_selfheal.sh ]; then
            /bin/bash /usr/local/bin/mbot_guard_selfheal.sh \
                >> /var/log/vps_security_guard.log 2>&1 \
                || log "防篡改自检失败（已跳过，继续常规检查）"
        fi
        sync_ssh_port || log "SSH 端口同步失败（已跳过，继续常规检查）"
        check_crowdsec
        check_cpu
        check_mining
        check_persistence
        if [ "$ALERT_FAILED" = "1" ]; then exit 1; fi
        ;;
esac
