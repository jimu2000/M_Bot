#!/bin/bash
# DD 后安全加固脚本（DD 完成后在实例上跑，root 身份）。
# DD post-install security hardening (runs on the instance after DD, as root).
#
# 由 M_Bot 的 DD 初始化任务传到实例上执行（见 oci/dd_init.py 的 files
# 参数：流量看门狗、安全守护脚本、自动升级脚本、Bark 配置先传上去，
# 再跑本脚本）。本脚本只做“装包 + 写配置 + 起服务 + 配 cron”，
# 改 SSH 端口为配置区的目标端口；密码登录仅在调用方确认用户
# 自备公钥且勾选关闭（MBOT_DISABLE_PASSWORD_AUTH=1）时才关。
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
#   - 流量看门狗 oracle_traffic_guard.py：每 10 分钟巡检（文件由 DD 任务传上来）。
#   - 安全守护 vps_security_guard.sh：建基线 + 每 10 分钟检查 + 每周日 rkhunter。
#   - nginx / xray 自动升级脚本 + cron。
#   - 有用户公钥且明确授权时关密码登录；mbark 双推凭据缺失报警。
# 完成/失败标记（P0-15）：跑完写 /var/log/dd-security.done，apt 失败等
# 致命错误写 /var/log/dd-security.failed 并 exit 1；调用方（DD 初始化
# 任务）据此核查“加固是否完成”，缺标记即报“加固未完成”。
set -euo pipefail
exec > >(tee -a /var/log/dd-security.log) 2>&1
echo "===== DD 安全加固开始 $(date '+%F %T') ====="
# 清掉上次残留的标记，避免旧标记让调用方误判本次结果。
rm -f /var/log/dd-security.done /var/log/dd-security.failed
# 致命退出兜底：set -e 下任何未处理失败都必须写 failed 标记，
# 不能无标记静默死（2026-12-25 .35 实测 UFW 段管道失败无标记）。
_dd_security_exit_trap() {
    _rc=$?
    if [ "$_rc" -ne 0 ] && [ ! -f /var/log/dd-security.done ] \
            && [ ! -f /var/log/dd-security.failed ]; then
        echo "DD 安全加固失败：退出码 $_rc $(date '+%F %T')" \
            > /var/log/dd-security.failed
    fi
}
trap _dd_security_exit_trap EXIT
FAILURES=""
note_failure() { FAILURES="$FAILURES $1"; echo "失败记录：$1"; }

# ---------- 配置区（文件顶端，方便修改） ----------
# 目标 SSH 端口：本脚本唯一写死端口数字的地方。
# DD 时由调用方把用户选的端口当第 1 个参数传进来（$1）；不传时用下行的默认值。
# 手动跑时也可用环境变量 SSH_TARGET_PORT 覆盖。改端口的函数只读这个
# 变量，不把数字写在函数体里；其余所有地方（UFW、fail2ban、看门狗、
# 结尾总结）一律用下面的 detect_ssh_port() 识别系统实际监听的端口。
# 原则：SSH 端口是单一事实来源，改一处，全跟着变。
SSH_TARGET_PORT="${1:-${SSH_TARGET_PORT:-16789}}"
# CrowdSec 官方源安装脚本与包名（配置区顶端；缺失时自动安装，
# 失败记 note_failure 报警，不静默跳过）。
CROWDSEC_INSTALL_URL="${CROWDSEC_INSTALL_URL:-https://install.crowdsec.net}"
CROWDSEC_PACKAGES="${CROWDSEC_PACKAGES:-crowdsec crowdsec-firewall-bouncer-iptables}"
# mbark 双推凭据文件（面板 DD 下发，600；缺失记失败报警不静默）。
MBARK_ALERTS_FILE="${MBARK_ALERTS_FILE:-/root/.mbark_alerts}"
# 关密码登录开关：仅调用方确认用户自备公钥已在 authorized_keys 且
# 用户勾选关闭时才置 1（guard 公钥不算，防锁死，P0-16）。
MBOT_DISABLE_PASSWORD_AUTH="${MBOT_DISABLE_PASSWORD_AUTH:-0}"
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
    local conf="/etc/ssh/sshd_config.d/00-mbot-port.conf" f
    mkdir -p /etc/ssh/sshd_config.d
    # Port 是累加语义：注释掉主配置与其它 drop-in 的 Port 行，只留目标端口。
    for f in /etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf; do
        [ -f "$f" ] || continue
        [ "$f" = "$conf" ] && continue
        sed -i -E 's/^[[:space:]]*Port[[:space:]]+/# mbot-disabled Port /I' "$f" 2>/dev/null || true
    done
    printf 'Port %s\n' "$SSH_TARGET_PORT" > "$conf"
    chmod 644 "$conf"
    sshd -t || { echo "错误：sshd 配置校验失败，退出。"; return 1; }
    # Ubuntu ssh.socket 激活时监听端口由 socket unit 决定，drop-in Port 被忽略。
    if systemctl is-active --quiet ssh.socket 2>/dev/null; then
        mkdir -p /etc/systemd/system/ssh.socket.d
        printf '[Socket]\nListenStream=\nListenStream=%s\n' "$SSH_TARGET_PORT" > /etc/systemd/system/ssh.socket.d/00-mbot-port.conf
        systemctl daemon-reload 2>/dev/null || true
        systemctl restart ssh.socket 2>/dev/null || true
    fi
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
# set_ssh_port 延后到装包成功后调用（装包失败时 SSH 未动，无暴露窗口）。
# ---------- SSH 端口自动识别 ----------
# SSH port auto-detection: the actual sshd listening port wins, then
# sshd_config, then 22. fail2ban 与流量看门狗都用这个端口，不写死。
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
SSH_PORT=$(detect_ssh_port)
echo "当前 SSH 端口（改端口前）：$SSH_PORT"

# ---------- 等 apt 锁（与 install.sh 的 wait_for_apt 同款逻辑） ----------
# 新装系统首次启动时 unattended-upgrades / apt-daily 会占着 apt 锁，
# 直接 apt-get 会报 Could not get lock，set -e 下脚本当场退出。
# 判据必须是“真有进程占着锁”，不能只看锁文件存在：
# /var/lib/apt/lists/lock 是常驻文件（apt 装好就有、从不删除），
# 只看它存在会在无人占锁时也等满 10 分钟（第 17 轮实测：自动更新
# 02:14:18 已结束、dd_security 02:14:53 才启动，仍等满 600 秒）。
# fuser 在 InstallNET 最小镜像上没装（psmisc 不是必装包，
# InstallNET.sh 全文无 psmisc/fuser；Debian minimal 也不带它），
# 所以按 fuser → pgrep → /proc 扫 fd 三层递进，全部只认进程、不认
# 锁文件存在与否。真有进程占锁时等它跑完（上限 600 秒，超时明确
# 报错、不静默跳过）；不强杀占锁进程，免得正在写 dpkg 数据库的
# 关键进程被杀坏数据库。
_apt_locked() {
    local _pid _fd _target
    # 1. fuser（最准）：直接问谁占着锁文件。
    if command -v fuser >/dev/null 2>&1; then
        fuser /var/lib/apt/lists/lock >/dev/null 2>&1 \
            || fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1
        return $?
    fi
    # 2. pgrep（install.sh 同款）：apt/apt-get/dpkg 任一在跑即占用。
    # 注意不匹配 unattended-upgrade 本身——unattended-upgrade-shutdown
    # --wait-for-signal 是常驻守护，不占 apt 锁，匹配它会永远等下去；
    # 真在装包的 unattended-upgrades 工作进程会 fork dpkg 子进程，
    # 会被上一行 pgrep -x dpkg 抓到。
    if command -v pgrep >/dev/null 2>&1; then
        pgrep -x apt >/dev/null 2>&1 \
            || pgrep -x apt-get >/dev/null 2>&1 \
            || pgrep -x dpkg >/dev/null 2>&1
        return $?
    fi
    # 3. /proc 兜底（无 fuser、无 pgrep 时）：扫 /proc/*/fd，看有无
    # 进程打开了锁文件。只用 shell 内建 + readlink，不依赖任何外部
    # 工具；锁文件常驻存在不算占用，只有真被进程打开才算。
    for _pid in /proc/[0-9]*; do
        [ -d "$_pid/fd" ] || continue
        for _fd in "$_pid"/fd/*; do
            [ -e "$_fd" ] || continue
            _target=$(readlink "$_fd" 2>/dev/null || true)
            case "$_target" in
                /var/lib/apt/lists/lock|/var/lib/dpkg/lock-frontend|/var/lib/dpkg/lock)
                    return 0 ;;
            esac
        done
    done
    return 1
}

wait_for_apt() {
    local waited=0
    while _apt_locked; do
        if [ "$waited" -ge 600 ]; then
            echo "错误：等 apt 锁超过 10 分钟（仍有进程占着 apt/dpkg 锁），放弃等待，继续尝试装包；若装包失败将写 /var/log/dd-security.failed 并退出。"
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
# 最小化镜像不一定预装）。不装 iptables-persistent：Debian trixie
# 里 ufw 的 Breaks 是未加版本限定的 `Breaks: iptables-persistent,
# netfilter-persistent`，ufw 与它不能共存（硬冲突，第 17 轮同批装
# 3 次同一错；拆开装也救不了——后装的一方会把先装的删掉）。二选一
# 留 ufw（用户 2026-12-06 定）；流量看门狗的熔断持久化因此不可用，
# 但看门狗已处理（缺 netfilter-persistent 时只记警告、不谎报已持久
# 化，重启后下次巡检若仍超限会重新熔断）。非 apt 系发行版跑不到
# 这里（见回报缺口）。
echo "--- 装包：vnstat / python3 / curl / fail2ban / unattended-upgrades / rkhunter / cron / iptables / iproute2 / ufw ---"
export DEBIAN_FRONTEND=noninteractive
# DD 提速（v2.43.2）：新装机首次启动时 unattended-upgrades / apt-daily
# 正占着 apt 锁，wait_for_apt 最多空等 10 分钟（每 10 秒轮询）；本脚本
# 自己也要装 unattended-upgrades，锁的持有者可以先停掉，让等待跳过或
# 大幅缩短（实测 DD 本身 330–376 秒，但加固等锁可拖到 10 分钟，是
# “Debian 起来 → 面板 ipv6_enabled 事件约 14 分钟”的主要慢点）。
# 只停服务/定时器，不禁掉（后面本脚本自己会重新启用定时器、重启服务）；
# 停失败时忽略错误，继续走下面的 wait_for_apt 兜底（锁还在就等，别删
# 安全网）。不改变“初始化脚本跑完 → 再延时开启 → 发 ipv6_enabled”的顺序。
echo "--- 停掉占 apt 锁的自动更新（DD 提速，后面自己会装 unattended-upgrades）---"
systemctl stop unattended-upgrades 2>/dev/null || true
systemctl stop apt-daily.service apt-daily-upgrade.service 2>/dev/null || true
systemctl stop apt-daily.timer apt-daily-upgrade.timer 2>/dev/null || true
# P0-15：apt 一步失败即中途退出，且 SSH 端口已先改——可能留下“新端口 +
# 无防火墙/无 fail2ban”的半加固状态。所以 apt 段加重试（3 次，间隔 10 秒），
# 3 次都失败即写明确失败标记并 exit 1（调用方据 /var/log/dd-security.failed
# 告警），不再静默半加固。
apt_install_with_retry() {
    local attempt=0
    while [ "$attempt" -lt 3 ]; do
        attempt=$((attempt + 1))
        echo "apt 第 $attempt 次：刷新列表…"
        # 每次重试前都先刷新列表，不对同一份陈旧列表重试 3 次同一错；
        # update 不加 -qq，输出进日志（本脚本 stdout 已 tee 到
        # dd-security.log），下次失败能看出列表到底刷没刷新。
        if ! apt-get update; then
            echo "apt 第 $attempt 次：apt-get update 失败，10 秒后重试…"
            sleep 10
            continue
        fi
        if apt-get install -y vnstat python3 curl fail2ban unattended-upgrades apt-listchanges powermgmt-base rkhunter cron iptables iproute2 ufw; then
            return 0
        fi
        echo "apt 第 $attempt 次失败，10 秒后重试…"
        sleep 10
    done
    return 1
}
# 等锁超时也继续往下走：装包尝试本身才是判据（锁可能在超时后刚好
# 释放）；装包若真拿不到锁会走上面的重试、最后写 .failed 并退出，
# 不会静默半加固。
wait_for_apt || true
# 装包前先刷新列表并留档：apt-cache policy（列表新鲜度与关键包候选
# 版本），下次失败能一次钉死是列表问题还是解析问题。输出进
# dd-security.log。iptables-persistent / netfilter-persistent 也列
# 出来留档（虽不装，但能证明镜像里有它们、失败不是缺包）。
echo "--- 刷新列表并留档 ---"
apt-get update || echo "警告：apt-get update 失败，继续尝试装包（重试里会再刷新）。"
echo "--- 装包前留档：apt-cache policy（关键包）---"
apt-cache policy ufw iptables iptables-persistent netfilter-persistent unattended-upgrades fail2ban vnstat 2>&1 || true
if ! apt_install_with_retry; then
    echo "错误：apt update/install 3 次重试均失败，加固未完成（SSH 端口已改、无防火墙/无 fail2ban 的半加固状态），退出。" | tee /var/log/dd-security.failed
    exit 1
fi
set_ssh_port || { echo "SSH 端口设置失败" >> /var/log/dd-security.failed; exit 1; }
SSH_PORT=$(detect_ssh_port)
echo "检测到 SSH 端口：$SSH_PORT"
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
    local key="$1" val="$2" esc_key="${1//./\\.}"
    mkdir -p /etc/sysctl.d
    # 写 sysctl.d/99-（后加载优先），并清掉 sysctl.conf 里同键（含带空格写法）防重复/覆盖。
    [ -f /etc/sysctl.conf ] && sed -i -E "/^[[:space:]]*${esc_key}[[:space:]]*=/d" /etc/sysctl.conf 2>/dev/null || true
    if grep -qE "^[[:space:]]*${esc_key}[[:space:]]*=" /etc/sysctl.d/99-mbot.conf 2>/dev/null; then
        sed -i -E "s|^[[:space:]]*${esc_key}[[:space:]]*=.*|${key}=${val}|" /etc/sysctl.d/99-mbot.conf
    else
        echo "${key}=${val}" >> /etc/sysctl.d/99-mbot.conf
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

# ---------- UFW 防火墙（用户 2026-12-06 定；P0 修复 2026-12-26） ----------
# 顺序：先加并核验新 SSH/80/443（带 comment 标记 mbot-dd-security），
# 再清理带标记的过期规则，最后 default deny+enable。
# P0-1 防锁机：allow 失败或 ufw show added 核验不到 SSH 规则，或
# SSH_PORT!=SSH_TARGET_PORT，跳过清理与 enable，note_failure。
# P0-2 防误删：清理只删带 mbot-dd-security 标记且端口不在
# {SSH_PORT,80,443} 的 ALLOW IN；无标记自定义规则一律保留。
echo "--- UFW 防火墙：SSH 端口 $SSH_PORT + 80/443 ---"
UFW_OK=0
ufw_allow_verified() {
    local _added
    _added="$(ufw show added 2>/dev/null)" || return 1
    printf '%s\n' "$_added" | grep -E "^ufw allow $1/tcp([[:space:]]|$).*mbot-dd-security" >/dev/null
}
if command -v ufw >/dev/null 2>&1; then
    _ufw_ok=1
    if [ "$SSH_PORT" != "$SSH_TARGET_PORT" ]; then
        note_failure "ufw-ssh-port-mismatch"; echo "警告：SSH 端口 $SSH_PORT 与目标 $SSH_TARGET_PORT 不一致，跳过 UFW 启用防锁机。"; _ufw_ok=0
    fi
    if [ "$_ufw_ok" = 1 ]; then
        ufw allow "$SSH_PORT"/tcp comment 'mbot-dd-security' >/dev/null 2>&1 || { note_failure "ufw-allow-ssh"; _ufw_ok=0; }
        ufw allow 80/tcp comment 'mbot-dd-security' >/dev/null 2>&1 || { note_failure "ufw-allow-80"; _ufw_ok=0; }
        ufw allow 443/tcp comment 'mbot-dd-security' >/dev/null 2>&1 || { note_failure "ufw-allow-443"; _ufw_ok=0; }
    fi
    if [ "$_ufw_ok" = 1 ]; then
        for _p in "$SSH_PORT" 80 443; do
            ufw_allow_verified "$_p" || { note_failure "ufw-allow-verify-$_p"; echo "警告：未核验到 $_p/tcp 标记规则，跳过 UFW 启用防锁机。"; _ufw_ok=0; }
        done
    fi
    if [ "$_ufw_ok" = 1 ]; then
        # 清理带标记过期规则（ufw 未启用时 status 不列规则，无可清理，属正常）
        _ufw_numbered="$(ufw status numbered 2>/dev/null || true)"
        _ufw_delete_nums="$(printf '%s\n' "$_ufw_numbered" | grep -E 'ALLOW IN.*mbot-dd-security' | grep -vE "^\[[[:space:]]*[0-9]+\][[:space:]]+(${SSH_PORT}|80|443)/tcp[[:space:]]" | sed -E 's/^\[[[:space:]]*([0-9]+)\].*/\1/' | sort -rn || true)"
        for _n in $_ufw_delete_nums; do
            ufw --force delete "$_n" >/dev/null 2>&1 || note_failure "ufw-stale-cleanup"
        done
        ufw default deny incoming >/dev/null 2>&1 || note_failure "ufw-default-deny"
        ufw default allow outgoing >/dev/null 2>&1 || note_failure "ufw-default-outgoing"
        _ufw_status=""
        if ufw --force enable >/dev/null 2>&1; then _ufw_status="$(ufw status 2>/dev/null || true)"; fi
        case "$_ufw_status" in
            *"Status: active"*) UFW_OK=1; echo "UFW 已启用（SSH $SSH_PORT、80、443 已放行并核验）。" ;;
            *) note_failure "ufw-enable"; echo "警告：UFW 启用失败（可能是 LXC 容器），防火墙未生效。" ;;
        esac
    fi
    ufw status 2>&1 | head -10 || true
else
    note_failure "ufw-missing"; echo "警告：ufw 未装上，防火墙未配置。"
fi

# ---------- fail2ban（SSH 端口跟随系统） ----------
echo "--- fail2ban：端口 $SSH_PORT ---"
# banaction 按有无 ufw 动态选（与 install.sh 的 setup_fail2ban 一致）：
# 有 ufw 用 ufw，没有用 iptables-multiport（写死 ufw 的机器上没装 ufw
# 时封禁动作会失效）。
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -qi 'Status: active'; then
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
FAIL2BAN_OK=1; systemctl restart fail2ban || { FAIL2BAN_OK=0; note_failure "fail2ban-start"; echo "警告：fail2ban 启动失败，请检查 /etc/fail2ban/jail.local 与 banaction（$BANACTION）。"; }
systemctl status fail2ban --no-pager | head -5 || true

# ---------- CrowdSec（缺失自动安装，失败报警） ----------
# 2026-12-25 实测：安全守护白名单里有 crowdsec，但加固从不安装，
# 两台机器根本没装也没人报。此处确保安装+启用，失败记失败清单。
echo "--- CrowdSec ---"
ensure_crowdsec() {
    if ! command -v crowdsec >/dev/null 2>&1; then
        echo "CrowdSec 未安装，添加官方源并安装：$CROWDSEC_PACKAGES"
        if ! curl -fsSL "$CROWDSEC_INSTALL_URL" | sh; then
            note_failure "crowdsec-repo"; echo "警告：CrowdSec 官方源添加失败。"; return 1
        fi
        # shellcheck disable=SC2086
        if ! apt-get install -y $CROWDSEC_PACKAGES; then
            note_failure "crowdsec-install"; echo "警告：CrowdSec 安装失败。"; return 1
        fi
    fi
    systemctl enable crowdsec >/dev/null 2>&1 || note_failure "crowdsec-enable"
    systemctl enable crowdsec-firewall-bouncer >/dev/null 2>&1 || true
    systemctl restart crowdsec || { note_failure "crowdsec-start"; echo "警告：CrowdSec 启动失败。"; return 1; }
    systemctl restart crowdsec-firewall-bouncer 2>/dev/null || note_failure "crowdsec-bouncer-start"
    if systemctl is-active --quiet crowdsec; then
        echo "CrowdSec 已启用（$(crowdsec --version 2>/dev/null | head -1)）。"
    else
        note_failure "crowdsec-inactive"; echo "警告：CrowdSec 未处于 active 状态。"; return 1
    fi
}
ensure_crowdsec || true

# ---------- SSH 密码登录（有用户公钥+明确授权才关） ----------
echo "--- SSH 密码登录 ---"
harden_ssh_auth() {
    local _keys="/root/.ssh/authorized_keys" _conf="/etc/ssh/sshd_config.d/01-mbot-auth.conf"
    if [ "$MBOT_DISABLE_PASSWORD_AUTH" != "1" ]; then
        echo "未授权关密码登录（MBOT_DISABLE_PASSWORD_AUTH!=1），保持现状防锁死。"
        return 0
    fi
    if [ ! -s "$_keys" ] || ! grep -Eq '^(ssh-|ecdsa-|sk-)' "$_keys"; then
        note_failure "ssh-auth-no-pubkey"
        echo "警告：要求关密码登录但 authorized_keys 无有效公钥，保持密码登录防锁死。"
        return 1
    fi
    mkdir -p /etc/ssh/sshd_config.d
    printf 'PubkeyAuthentication yes\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n' > "$_conf"
    chmod 644 "$_conf"
    if ! sshd -t; then
        rm -f "$_conf"; note_failure "ssh-auth-config"
        echo "警告：sshd 配置校验失败，已回滚密码登录设置。"; return 1
    fi
    systemctl restart sshd 2>/dev/null || systemctl restart ssh 2>/dev/null || {
        note_failure "ssh-auth-restart"; echo "警告：sshd 重启失败。"; return 1; }
    if sshd -T 2>/dev/null | grep -qi '^passwordauthentication no'; then
        echo "已关密码登录（公钥登录保留）。"
    else
        note_failure "ssh-auth-verify"; echo "警告：密码登录未确认关闭。"; return 1
    fi
}
harden_ssh_auth || true

# ---------- mbark 双推凭据核查（缺失报警，不静默） ----------
echo "--- mbark 双推 ---"
if [ -f "$MBARK_ALERTS_FILE" ] \
        && grep -q '^MBARK_SERVER=.' "$MBARK_ALERTS_FILE" \
        && grep -q '^MBARK_PUB_TOKEN=.' "$MBARK_ALERTS_FILE"; then
    chmod 600 "$MBARK_ALERTS_FILE" 2>/dev/null || true
    echo "mbark 双推凭据就绪（$MBARK_ALERTS_FILE，600）。"
else
    note_failure "mbark-alerts-missing"
    echo "警告：mbark 双推凭据缺失或不完整（$MBARK_ALERTS_FILE），告警只推 Bark。"
fi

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
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > /etc/apt/apt.conf.d/20auto-upgrades
systemctl enable --now apt-daily.timer apt-daily-upgrade.timer 2>/dev/null || echo "警告：apt-daily 定时器启用失败，自动更新可能不跑。"
systemctl restart unattended-upgrades 2>/dev/null || echo "警告：unattended-upgrades 服务重启失败（可能无此 unit），自动更新仍由定时器触发。"

# ---------- cron 写后校验（P2-20） ----------
# crontab 写入曾静默丢失过（crontab 命令缺失、锁冲突时管道退出码被忽略，
# 流量看门狗/安全守护/rkhunter 周检会静默缺失）。每次写 cron 后立即核对
# 标记在 crontab 里，缺失即写失败标记并报错退出（与 install.sh 的写后
# 检查做法一致）。
# 注意（第 18 轮）：新装机 root 从无 crontab，`crontab -l` 退 1、
# `grep -v` 对空输入也退 1；set -euo pipefail 下子 shell 在 echo 前
# 就退出，脚本无声退 1（连 verify 都跑不到）。所以下面三处写入的
# “列出/过滤”段后都加 `|| true`——空表时 echo 一定能跑到，真正写
# 失败（crontab - 失败、表里没标记）仍由 verify_cron_contains 兜底。
verify_cron_contains() {
    local marker="$1"
    if crontab -l 2>/dev/null | grep -qF "$marker"; then
        return 0
    fi
    echo "错误：cron 写入后校验失败，crontab 里找不到标记：$marker" >&2
    echo "cron 写入后校验失败：$marker" >> /var/log/dd-security.failed
    return 1
}

# ---------- 流量看门狗（文件由 DD 任务传上来） ----------
if [ -f /usr/local/bin/oracle_traffic_guard.py ]; then
    echo "--- 流量看门狗 ---"
    chmod +x /usr/local/bin/oracle_traffic_guard.py
    (crontab -l 2>/dev/null | grep -vF "/usr/local/bin/oracle_traffic_guard.py" || true; echo "*/10 * * * * /usr/bin/python3 /usr/local/bin/oracle_traffic_guard.py check") | crontab -
    verify_cron_contains "oracle_traffic_guard.py" || exit 1
    python3 /usr/local/bin/oracle_traffic_guard.py test || true
else
    note_failure "traffic-guard-missing"; echo "流量看门狗文件未传上来，跳过"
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
    (crontab -l 2>/dev/null | grep -vF "/usr/local/bin/vps_security_guard.sh" || true; echo '*/10 * * * * /usr/local/bin/vps_security_guard.sh >> /var/log/vps_security_guard.log 2>&1'; echo '0 3 * * 0 /usr/local/bin/vps_security_guard.sh --rkhunter >> /var/log/vps_security_guard_rkhunter.log 2>&1') | crontab -
    verify_cron_contains "vps_security_guard" || exit 1
    verify_cron_contains "vps_security_guard.sh --rkhunter" || exit 1
    # 定时任务防篡改：只读备份+基线+cron/systemd timer 双触发。
    if [ -f /usr/local/bin/mbot_guard_selfheal.sh ]; then
        chmod +x /usr/local/bin/mbot_guard_selfheal.sh
        bash -n /usr/local/bin/mbot_guard_selfheal.sh
        /usr/local/bin/mbot_guard_selfheal.sh --install || exit 1
        verify_cron_contains "oracle_traffic_guard.py" || exit 1
        verify_cron_contains "vps_security_guard" || exit 1
    else
        echo "防篡改自愈脚本未传上来，跳过双触发（面板巡检会报缺失）"
    fi
else
    note_failure "security-guard-missing"; echo "安全守护文件未传上来，跳过"
fi

# ---------- nginx / xray 自动升级（文件由 DD 任务传上来） ----------
for f in /usr/local/bin/nginx-auto-update.sh /usr/local/bin/xray-auto-update.sh; do
    [ -f "$f" ] && chmod 700 "$f" && bash -n "$f"
done
(crontab -l 2>/dev/null | grep -vF '/usr/local/bin/nginx-auto-update.sh' | grep -vF '/usr/local/bin/xray-auto-update.sh' || true; echo '30 2 * * * [ -f /usr/local/bin/xray-auto-update.sh ] && /usr/local/bin/xray-auto-update.sh >> /var/log/xray-auto-update.log 2>&1'; echo '30 3 * * * [ -f /usr/local/bin/nginx-auto-update.sh ] && /usr/local/bin/nginx-auto-update.sh >> /var/log/nginx-auto-update.log 2>&1') | crontab -
verify_cron_contains "xray-auto-update" || exit 1
verify_cron_contains "nginx-auto-update" || exit 1

# P0-15：完成标记（调用方核查“加固是否完成”的依据；缺标记即报“加固未完成”）。
if [ -n "$FAILURES" ]; then
    echo "DD 安全加固部分失败:$FAILURES $(date '+%F %T')" > /var/log/dd-security.failed
else
    echo "DD 安全加固完成 $(date '+%F %T')" > /var/log/dd-security.done
fi

echo ""
echo "🛡️ [全自动化完成]："
echo "1. BBR + TCP 优化：缓冲已调大到 64MB，拥塞算法 $(sysctl -n net.ipv4.tcp_congestion_control 2>/dev/null || echo 未知)"
echo "2. UFW 防火墙：$([ "$UFW_OK" = 1 ] && echo 已启用 || echo 未生效)，SSH 端口 $SSH_PORT、80、443"
echo "3. fail2ban：$([ "$FAIL2BAN_OK" = 1 ] && echo 已启用 || echo 启动失败)，SSH 端口 $SSH_PORT，5 次失败封 10 天"
echo "4. 系统更新：每日自动检查，内核更新后 04:00 自动重启"
echo "5. 流量看门狗：每 10 分钟巡检（cron+systemd timer 双触发防篡改），200GB 熔断，SSH 逃生门已保留"
echo "6. 安全守护：每 10 分钟检查，每周日 rkhunter"
echo "7. 磁盘清理：已开启自动删除旧内核与无用依赖"
echo "===== DD 安全加固结束 $(date '+%F %T') 失败项:${FAILURES:-无} ====="
[ -z "$FAILURES" ] || exit 1
