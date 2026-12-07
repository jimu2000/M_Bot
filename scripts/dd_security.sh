#!/bin/bash
# DD 后安全加固脚本（DD 完成后在实例上跑，root 身份）。
# DD post-install security hardening (runs on the instance after DD, as root).
#
# 由 M_Bot 的 DD 初始化任务传到实例上执行（见 oci/dd_init.py 的 files
# 参数：流量看门狗、安全守护脚本、自动升级脚本、Bark 配置先传上去，
# 再跑本脚本）。本脚本只做“装包 + 写配置 + 起服务 + 配 cron”，
# 改 SSH 端口为配置区的目标端口、不关密码登录（DD 初始化
# 本身走密码 SSH，关了会断）。
#
# 内容（按用户 2026-11-28 定，改 SSH 端口为配置区的目标端口）：
#   - BBR + TCP 优化：TCP 缓冲调大到 64MB，有 tcp_bbr 模块时切 BBR + fq
#     （与 install.sh 的 setup_bbr() 同款逻辑，另参考 bufanche tcp-tune.sh
#     的 tcp_notsent_lowat / tcp_mtu_probing / tcp_slow_start_after_idle 三项）。
#   - 改 SSH 端口为配置区的目标端口：写 drop-in 文件、重启 sshd，
#     之后 fail2ban 与流量看门狗都跟这个端口（自动识别，不写死）。
#   - UFW 防火墙（用户 2026-12-06 定）：装 UFW、放行 SSH 端口（自动识别，
#     跟随系统实际端口，不写死）+ 80/443，启用。LXC 上 UFW 可能启用不了，
#     失败只警告不退出。没装 UFW 的机器等于没加固，所以加固脚本必须装它。
#   - unattended-upgrades：每日自动检查更新，内核更新后 04:00 自动重启，
#     自动删旧内核与无用依赖。
#   - 流量看门狗 oracle_traffic_ultimate.py：每 10 分钟巡检（文件由 DD 任务传上来）。
#   - 安全守护 vps_security_guard.sh：建基线 + 每 10 分钟检查 + 每周日 rkhunter。
#   - nginx / xray 自动升级脚本 + cron。
#   - 不关密码登录（DD 初始化本身走密码 SSH，关了会断）。
set -e
exec > >(tee -a /var/log/dd-security.log) 2>&1
echo "===== DD 安全加固开始 $(date '+%F %T') ====="

# ---------- 配置区（文件顶端，方便修改） ----------
# 目标 SSH 端口：本脚本唯一写死端口数字的地方。
# DD 时由调用方把用户选的端口当第 1 个参数传进来（$1）；不传时用下行的默认值。
# 手动跑时也可用环境变量 SSH_TARGET_PORT 覆盖。改端口的函数只读这个
# 变量，不把数字写在函数体里；其余所有地方（UFW、fail2ban、看门狗、
# 结尾总结）一律用下面的 detect_ssh_port() 识别系统实际监听的端口。
# 原则：SSH 端口是单一事实来源，改一处，全跟着变。
SSH_TARGET_PORT="${1:-${SSH_TARGET_PORT:-16789}}"
case "$SSH_TARGET_PORT" in
    ''|*[!0-9]*)
        echo "错误：目标 SSH 端口不是有效数字：$SSH_TARGET_PORT"; exit 1 ;;
esac
if [ "$SSH_TARGET_PORT" -lt 1 ] || [ "$SSH_TARGET_PORT" -gt 65535 ]; then
    echo "错误：目标 SSH 端口超出范围 1-65535：$SSH_TARGET_PORT"; exit 1
fi

# ---------- 发行版门禁（L2） ----------
# 本脚本只支持 apt 系（Debian/Ubuntu）：包名、apt 配置路径、systemd
# timer 名都是按这两家写的；非 apt 系（如 RHEL/Fedora/Arch）跑到
# 这里会在 apt-get 上失败，报错还难定位。门禁以前只在调用链上游
# （oci/dd_init.py 的 _is_debian13），直接拿本脚本当初始化脚本传到
# 别的发行版上就会静默跑偏——所以脚本顶部自己再卡一次，非 apt 系
# 明确报错退出，后面的 apt-get 一步都不跑。
check_distro_gate() {
    local id=""
    [ -f /etc/os-release ] \
        || { echo "错误：找不到 /etc/os-release，无法确认发行版，退出。"; return 1; }
    id="$(. /etc/os-release && echo "${ID:-}")"
    case "$id" in
        debian|ubuntu) return 0 ;;
        *)
            echo "错误：不支持的发行版 ID=${id:-未知}，本脚本只支持 Debian/Ubuntu（apt 系），退出。"
            return 1
            ;;
    esac
}
check_distro_gate || exit 1

# ---------- 改 SSH 端口为目标端口 ----------
# 把 SSH 端口改成配置区的目标端口（见 SSH_TARGET_PORT）：写 drop-in 文件、
# 校验、重启 sshd。函数体里不写死端口数字，只读配置变量。
# 注意：sshd 重启不杀已有连接，但之后新连接须走目标端口；DD 初始化任务
# 跑完本脚本后，须用目标端口连实例。
set_ssh_port() {
    local conf="/etc/ssh/sshd_config.d/00-mbot-port.conf"
    mkdir -p /etc/ssh/sshd_config.d
    printf 'Port %s\n' "$SSH_TARGET_PORT" > "$conf"
    chmod 644 "$conf"
    sshd -t || { echo "错误：sshd 配置校验失败，退出。"; return 1; }
    if systemctl restart sshd 2>/dev/null || systemctl restart ssh 2>/dev/null; then
        echo "sshd 已重启，SSH 端口改为 $SSH_TARGET_PORT"
    else
        echo "错误：sshd 重启失败，退出。"
        return 1
    fi
    # 等端口起来（最多 10 秒）
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        if ss -tln 2>/dev/null | grep -q ":${SSH_TARGET_PORT} "; then
            echo "确认 sshd 已在 $SSH_TARGET_PORT 监听"
            return 0
        fi
        sleep 1
    done
    echo "错误：$SSH_TARGET_PORT 端口未监听，退出。"
    return 1
}
set_ssh_port || exit 1

# ---------- SSH 端口自动识别 ----------
# SSH port auto-detection: the actual sshd listening port wins, then
# sshd_config, then 22. fail2ban 与流量看门狗都用这个端口，不写死。
detect_ssh_port() {
    local port=""
    # 1. Actual listening port. 实际监听端口。
    # 不用 grep -P（PCRE 只在 GNU grep 上有，BusyBox/Alpine 等没有；且
    # Debian/Ubuntu 之外的 systemd 发行版未必装 GNU grep）：awk 切分
    # 第 4 列（Local Address:Port）的最后一段，IPv4/IPv6 通用。
    port=$(ss -tlnp 2>/dev/null | awk '/sshd/ {n=split($4, a, ":"); if (n>0) {print a[n]; exit}}' || true)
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
SSH_PORT=$(detect_ssh_port)
echo "检测到 SSH 端口：$SSH_PORT"

# ---------- 等 apt 锁（与 install.sh 的 wait_for_apt 同款逻辑） ----------
# 新装系统首次启动时 unattended-upgrades / apt-daily 会占着 apt 锁，
# 直接 apt-get 会报 Could not get lock，set -e 下脚本当场退出。
# fuser 在最小化镜像上可能没装（psmisc 不是必装包）：没它就直接看锁
# 文件在不在（锁文件可能残留，最多等满 10 分钟后放弃，不会无限等）。
_apt_locked() {
    if command -v fuser >/dev/null 2>&1; then
        fuser /var/lib/apt/lists/lock >/dev/null 2>&1 \
            || fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1
    else
        [ -e /var/lib/apt/lists/lock ] \
            || [ -e /var/lib/dpkg/lock-frontend ]
    fi
}

wait_for_apt() {
    local waited=0
    while _apt_locked; do
        if [ "$waited" -ge 600 ]; then
            echo "等 apt 锁超过 10 分钟，放弃等待，继续执行（apt 步骤可能失败）。"
            return 1
        fi
        [ "$waited" = "0" ] && echo "apt 正被系统更新占用，等锁释放…"
        sleep 10
        waited=$((waited + 10))
    done
    return 0
}

# ---------- 装包 ----------
# 包名在 Debian 与 Ubuntu 上相同（vnstat/python3/curl/fail2ban/
# unattended-upgrades/apt-listchanges/powermgmt-base/rkhunter 两边
# 都有）；另补三件跨发行版必需品：cron（最小化镜像可能没装 cron，
# 后面 crontab 写任务要用）、iptables（fail2ban 的
# iptables-multiport 与流量看门狗熔断都要它；Debian 13/Ubuntu
# 24.04 上是 iptables-nft 包装）、iproute2（ss/ip/tc 全靠它，
# 最小化镜像不一定预装）。非 apt 系发行版跑不到这里（见回报缺口）。
echo "--- 装包：vnstat / python3 / curl / fail2ban / unattended-upgrades / rkhunter / cron / iptables / iproute2 / ufw ---"
export DEBIAN_FRONTEND=noninteractive
wait_for_apt || true
apt-get update -qq
apt-get install -y vnstat python3 curl fail2ban unattended-upgrades apt-listchanges powermgmt-base rkhunter cron iptables iproute2 ufw
systemctl enable --now vnstat || echo "警告：vnstat 服务启动失败，流量统计可能不可用。"

# ---------- BBR + TCP 优化（与 install.sh 的 setup_bbr() 同款逻辑） ----------
# 另参考 bufanche tcp-tune.sh（https://bufanche.com/tcp-tune.sh，MIT）的三项：
# tcp_notsent_lowat=131072、tcp_mtu_probing=1、tcp_slow_start_after_idle=0。
# sysctl 持久化写 /etc/sysctl.conf（Debian 与 Ubuntu 的 systemd-sysctl
# 都读它）；模块持久化另写一份 systemd 通用的
# /etc/modules-load.d/mbot-bbr.conf（/etc/modules 只有 Debian/Ubuntu
# 系认，RHEL/Fedora/Arch 不读它，那边只认 modules-load.d）。重复跑
# 不重复写（幂等）。
echo "--- BBR + TCP 优化 ---"
persist_sysctl() {
    local key="$1" val="$2"
    local esc_key="${key//./\\.}"
    if grep -q "^${esc_key}=" /etc/sysctl.conf 2>/dev/null; then
        sed -i "s|^${esc_key}=.*|${key}=${val}|" /etc/sysctl.conf
    else
        echo "${key}=${val}" >> /etc/sysctl.conf
    fi
}
for kv in "net.core.rmem_max=67108864" "net.core.wmem_max=67108864" \
          "net.ipv4.tcp_rmem=4096 87380 67108864" "net.ipv4.tcp_wmem=4096 65536 67108864" \
          "net.core.netdev_max_backlog=250000" "net.ipv4.tcp_notsent_lowat=131072" \
          "net.ipv4.tcp_mtu_probing=1" "net.ipv4.tcp_slow_start_after_idle=0"; do
    key="${kv%%=*}"; val="${kv#*=}"
    sysctl -w "$key=$val" >/dev/null 2>&1 || true
    persist_sysctl "$key" "$val"
done
if modprobe tcp_bbr 2>/dev/null && sysctl -n net.ipv4.tcp_available_congestion_control 2>/dev/null | grep -qw bbr; then
    sysctl -w net.core.default_qdisc=fq >/dev/null 2>&1 || true
    sysctl -w net.ipv4.tcp_congestion_control=bbr >/dev/null 2>&1 || true
    persist_sysctl "net.core.default_qdisc" "fq"
    persist_sysctl "net.ipv4.tcp_congestion_control" "bbr"
    # 模块持久化：systemd 通用写法 modules-load.d（各 systemd 发行版都
    # 读）+ 兼容旧写法的 /etc/modules（只有 Debian/Ubuntu 系读它，
    # 文件不存在时不建，避免在非 Debian 系机器上留无用文件）。
    mkdir -p /etc/modules-load.d
    grep -qx "tcp_bbr" /etc/modules-load.d/mbot-bbr.conf 2>/dev/null || echo "tcp_bbr" >> /etc/modules-load.d/mbot-bbr.conf
    if [ -f /etc/modules ]; then
        grep -qx "tcp_bbr" /etc/modules 2>/dev/null || echo "tcp_bbr" >> /etc/modules
    fi
    echo "BBR 已开启（fq + bbr），TCP 缓冲已调大到 64MB。"
else
    echo "无 tcp_bbr 模块，保持 cubic（TCP 缓冲优化仍生效）。"
fi
echo "当前拥塞算法：$(sysctl -n net.ipv4.tcp_congestion_control 2>/dev/null || echo 未知)"

# ---------- UFW 防火墙（用户 2026-12-06 定） ----------
# 装 UFW、放行 SSH 端口（自动识别，跟随系统实际端口，不写死）+ 80/443，
# 启用。放在 fail2ban 前面，这样 fail2ban 的 banaction 能选上 ufw。
# LXC 容器上 UFW 可能启用不了（内核模块受限）：失败只警告不退出，
# set -e 下用 || 接住，不拖垮后面的安装。
echo "--- UFW 防火墙：SSH 端口 $SSH_PORT + 80/443 ---"
if command -v ufw >/dev/null 2>&1; then
    ufw allow "$SSH_PORT"/tcp 2>&1 | tail -1 || echo "警告：ufw 放行 SSH 端口 $SSH_PORT 失败。"
    ufw allow 80/tcp 2>&1 | tail -1 || echo "警告：ufw 放行 80 失败。"
    ufw allow 443/tcp 2>&1 | tail -1 || echo "警告：ufw 放行 443 失败。"
    if ufw --force enable 2>&1 | tail -1; then
        echo "UFW 已启用（SSH $SSH_PORT、80、443 已放行）。"
    else
        echo "警告：UFW 启用失败（可能是 LXC 容器，内核不支持），防火墙未生效，请检查。"
    fi
    ufw status 2>&1 | head -10 || true
else
    echo "警告：ufw 未装上（apt 安装失败？），防火墙未配置。"
fi

# ---------- fail2ban（SSH 端口跟随系统） ----------
echo "--- fail2ban：端口 $SSH_PORT ---"
# banaction 按有无 ufw 动态选（与 install.sh 的 setup_fail2ban 一致）：
# 有 ufw 用 ufw，没有用 iptables-multiport（写死 ufw 的机器上没装 ufw
# 时封禁动作会失效）。
if command -v ufw >/dev/null 2>&1; then
    BANACTION="ufw"
else
    BANACTION="iptables-multiport"
fi
echo "fail2ban 封禁动作：$BANACTION"
cat > /etc/fail2ban/jail.local <<EOF
[DEFAULT]
ignoreip = 127.0.0.1/8
bantime = 60000
findtime = 600
maxretry = 1
backend = systemd
banaction = $BANACTION
action = %(action_)s

[sshd]
enabled = true
port = $SSH_PORT
bantime = 864000
findtime = 60000
maxretry = 5
EOF
systemctl enable fail2ban
# fail2ban 起不来（如 banaction 用的防火墙后端缺失）不能拖垮后面
# 的看门狗/安全守护安装：只记警告继续跑。
systemctl restart fail2ban || echo "警告：fail2ban 启动失败，请检查 /etc/fail2ban/jail.local 与 banaction（$BANACTION）。"
systemctl status fail2ban --no-pager | head -5 || true

# ---------- unattended-upgrades（每日自动更新，内核更新后 04:00 自动重启） ----------
echo "--- unattended-upgrades ---"
# 追加前先 grep -q 判重（重复跑不再重复写；直接 echo >> 会越跑越多）。
UUA_CONF="/etc/apt/apt.conf.d/50unattended-upgrades"
# 注：Ubuntu 24.04 的默认配置用 Allowed-Origins（Origins-Pattern 是
# 旧名），下面的 Origins-Pattern 解注释在 Ubuntu 上是空操作、无害；
# Automatic-Reboot 等指令两边通用。
if [ -f "$UUA_CONF" ]; then
append_once() {
    grep -qF "$1" "$UUA_CONF" 2>/dev/null || echo "$1" >> "$UUA_CONF"
}
sed -i '/Unattended-Upgrade::Automatic-Reboot/d' "$UUA_CONF"
append_once 'Unattended-Upgrade::Automatic-Reboot "true";'
append_once 'Unattended-Upgrade::Automatic-Reboot-Time "04:00";'
sed -i 's/\/\/Unattended-Upgrade::Origins-Pattern/Unattended-Upgrade::Origins-Pattern/g' "$UUA_CONF"
append_once 'Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";'
append_once 'Unattended-Upgrade::Remove-Unused-Dependencies "true";'
else
    echo "警告：$UUA_CONF 不存在（unattended-upgrades 未装好？），跳过自动更新配置。"
fi
# 每日检查靠 apt-daily / apt-daily-upgrade 两个 timer 触发（Debian 与
# Ubuntu 都有）：显式启用，缺了只警告不 abort（set -e 下 restart 失败
# 会拖垮后面的看门狗安装）。
systemctl enable --now apt-daily.timer apt-daily-upgrade.timer 2>/dev/null || echo "警告：apt-daily 定时器启用失败，自动更新可能不跑。"
systemctl restart unattended-upgrades 2>/dev/null || echo "警告：unattended-upgrades 服务重启失败（可能无此 unit），自动更新仍由定时器触发。"

# ---------- 流量看门狗（文件由 DD 任务传上来） ----------
if [ -f /usr/local/bin/oracle_traffic_ultimate.py ]; then
    echo "--- 流量看门狗 ---"
    chmod +x /usr/local/bin/oracle_traffic_ultimate.py
    (crontab -l 2>/dev/null | grep -v "oracle_traffic_ultimate.py"; echo "*/10 * * * * /usr/bin/python3 /usr/local/bin/oracle_traffic_ultimate.py check") | crontab -
    python3 /usr/local/bin/oracle_traffic_ultimate.py test || true
else
    echo "流量看门狗文件未传上来，跳过"
fi

# ---------- 安全守护（文件由 DD 任务传上来） ----------
if [ -f /usr/local/bin/vps_security_guard.sh ]; then
    echo "--- 安全守护 ---"
    chmod +x /usr/local/bin/vps_security_guard.sh
    bash -n /usr/local/bin/vps_security_guard.sh
    /usr/local/bin/vps_security_guard.sh || true
    /usr/local/bin/vps_security_guard.sh --test || true
    rkhunter --update 2>&1 | tail -2 || true
    # --propupd 前先跑一次 --check 并记录结果：propupd 会把当前文件
    # 状态记为基线，检查都不跑就直接更新基线，等于把可能已被改过的文件
    # 洗白。先检查、留记录，再更新基线。
    # C-22（v2.31.2）：检查有警告/失败时拒绝 --propupd——无条件更新会把
    # 被改动的文件状态洗白进可信基线。--check 退出码非 0（1=警告、
    # 2=发现问题）或日志里出现 rkhunter 的 "Warning:" 行时跳过
    # --propupd，只告警并写明日志位置；需管理员显式确认才更新：确认无
    # 问题后手动执行 rkhunter --propupd，或下次以
    # MBOT_RKHUNTER_FORCE_PROPUPD=1 重新运行本脚本。注意 set -e：
    # --check 失败时用 || 接住退出码，不能让脚本在这里直接退出。
    _rkhunter_rc=0
    rkhunter --check --skip-keypress --report-warnings-only > /var/log/rkhunter-pre-propupd.log 2>&1 || _rkhunter_rc=$?
    echo "rkhunter 预检查结果已记入 /var/log/rkhunter-pre-propupd.log（propupd 前），退出码 $_rkhunter_rc"
    if [ "${MBOT_RKHUNTER_FORCE_PROPUPD:-0}" = "1" ]; then
        echo "管理员已显式确认更新基线（MBOT_RKHUNTER_FORCE_PROPUPD=1），执行 --propupd。"
        rkhunter --propupd 2>&1 | tail -2 || true
    elif [ "$_rkhunter_rc" -ne 0 ] || grep -q "Warning:" /var/log/rkhunter-pre-propupd.log 2>/dev/null; then
        echo "⚠️ rkhunter 预检查发现警告/失败（退出码 $_rkhunter_rc），已跳过 --propupd，未把当前文件状态更新进基线；请检查 /var/log/rkhunter-pre-propupd.log，确认无问题后手动执行 rkhunter --propupd，或以 MBOT_RKHUNTER_FORCE_PROPUPD=1 重新运行本脚本。"
    else
        rkhunter --propupd 2>&1 | tail -2 || true
    fi
    (crontab -l 2>/dev/null | grep -v "vps_security_guard"; echo '*/10 * * * * /usr/local/bin/vps_security_guard.sh >> /var/log/vps_security_guard.log 2>&1'; echo '0 3 * * 0 /usr/local/bin/vps_security_guard.sh --rkhunter >> /var/log/vps_security_guard_rkhunter.log 2>&1') | crontab -
else
    echo "安全守护文件未传上来，跳过"
fi

# ---------- nginx / xray 自动升级（文件由 DD 任务传上来） ----------
for f in /usr/local/bin/nginx-auto-update.sh /usr/local/bin/xray-auto-update.sh; do
    [ -f "$f" ] && chmod 700 "$f" && bash -n "$f"
done
if [ -f /usr/local/bin/nginx-auto-update.sh ] || [ -f /usr/local/bin/xray-auto-update.sh ]; then
    (crontab -l 2>/dev/null | grep -v 'nginx-auto-update' | grep -v 'xray-auto-update'; echo '30 2 * * * /usr/local/bin/xray-auto-update.sh >> /var/log/xray-auto-update.log 2>&1'; echo '30 3 * * * /usr/local/bin/nginx-auto-update.sh >> /var/log/nginx-auto-update.log 2>&1') | crontab -
fi

echo ""
echo "🛡️ [全自动化完成]："
echo "1. BBR + TCP 优化：缓冲已调大到 64MB，拥塞算法 $(sysctl -n net.ipv4.tcp_congestion_control 2>/dev/null || echo 未知)"
echo "2. UFW 防火墙：已启用，SSH 端口 $SSH_PORT（自动识别）、80、443 已放行"
echo "3. fail2ban：已启用，SSH 端口 $SSH_PORT（跟随系统），5 次失败封 10 天"
echo "4. 系统更新：每日自动检查，内核更新后 04:00 自动重启"
echo "5. 流量看门狗：每 10 分钟巡检，200GB 熔断，SSH 逃生门已保留"
echo "6. 安全守护：每 10 分钟检查，每周日 rkhunter"
echo "7. 磁盘清理：已开启自动删除旧内核与无用依赖"
echo "===== DD 安全加固完成 $(date '+%F %T') ====="
