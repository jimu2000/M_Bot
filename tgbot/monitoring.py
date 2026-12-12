#!/usr/bin/env python3
"""监控增强的纯逻辑与配置持久化（阶段 5 工作包 C）。

三个功能：
  1. 流量守护：本月出站流量（vnstat 自然月统计，SSH 到实例上查）
     超阈值时按动作执行：仅通知 / 阻断断网（iptables 熔断，SSH
     逃生门保留）/ 限速 200K（tc 限流到 1600kbit），同一阈值触发后
     24 小时内不再重复执行。动作与阈值照用户自己的 auto_limit.sh。
  2. 停机保活：STOPPED 实例按每实例开关自动开机，
     连续 3 次开机失败后停止尝试该实例。
  3. SSL 监控：域名证书到期前 30/14/7/1 天各提醒一次。

本模块是纯同步逻辑（JSON 文件读写 + 阈值判断 + 远程命令生成 +
vnstat 解析），不调 OCI API、不发 Telegram 消息、不连 SSH，
单元测试直接跑，不需要 mock 网络。Telegram handler 与 JobQueue
job 在 tgbot/handlers_extra.py 里，调本模块的函数做判断与持久化，
远程命令经 tgbot.handlers_client.run_remote_command 执行。

配置文件（都在 tgbot.config.DATA_DIR 下，JSON）：
  - traffic_guard.json：{"enabled", "threshold_gb", "action",
    "last_triggered", "chat_id"}
  - keepalive.json：{"<实例 OCID>": true/false}（每实例独立开关）
  - keepalive_state.json：{"chat_id", "failures": {OCID: 次数},
    "gave_up": [OCID, ...]}（失败计数与停试名单，内部状态）
  - ssl_watch.json：{"domains": [...],
    "reminded": {域名: [已提醒过的阈值]}, "chat_id"}

安全说明：
  - 配置文件里只有开关、阈值与 OCID，不含任何密钥 / Token。
  - 阻断 / 限速默认关闭，用户明确开启才生效（见默认值）。
  - 阻断只切断外网出站：回环、已建立连接、SSH 端口、内网网段
    全部放行，SSH 逃生门保留；限速只降速不断网。
"""

import json
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone

from tgbot import config as bot_config

# ================= 配置区（改这里） =================
# Traffic guard default threshold (GB): matches the user's auto_limit.sh LIMIT_GB (200). 流量守护默认阈值（GB）：照用户 auto_limit.sh 的 LIMIT_GB（200）。
TRAFFIC_GUARD_DEFAULT_THRESHOLD_GB = 200
# Traffic guard preset levels shared by web panel and bot menu 37:
# (threshold GB, level name, recommended action, hint). Oracle Always Free
# outbound allowance is 10 TB/month, so the cap level leaves ~1 TB headroom.
# 流量看门狗等级预设（面板与机器人菜单 37 共用）：阈值 / 等级名 /
# 推荐动作 / 提示。Oracle 永久免费出站额度 10TB/月，封顶档留约 1TB 余量。
TRAFFIC_GUARD_PRESET_LEVELS = (
    (200, "日常提醒（推荐）", "notify",
     "默认推荐：用到 200GB 先提醒，不影响业务，适合先观察用量。"),
    (1024, "轻度使用", "notify",
     "1TB 提醒：适合少量代理/下载，仍只通知、不阻断。"),
    (5120, "半程预警", "limit",
     "5TB 已用免费额度一半：建议限速 200K，业务变慢但不断网。"),
    (9216, "封顶保护（推荐阻断）", "block",
     "9TB 封顶保护：距 10TB 免费出站额度留约 1TB 余量，建议阻断断网（保留 SSH），防超额扣费。"),
)
TRAFFIC_GUARD_THRESHOLD_PRESETS = [level[0] for level in TRAFFIC_GUARD_PRESET_LEVELS]
# Traffic guard action: notify (notify only) / block (cut the network, keep SSH) / limit (rate-limit to 200K). Mirrors auto_limit.sh's OVER_LIMIT_MODE (0=block, 1=limit), plus notify-only. 流量守护动作：notify 仅通知 / block 阻断断网（保留 SSH）/ limit 限速 200K。照 auto_limit.sh 的 OVER_LIMIT_MODE（0=阻断，1=限速），另加仅通知。
TRAFFIC_GUARD_ACTIONS = ("notify", "block", "limit")
TRAFFIC_GUARD_ACTION_LABELS = {
    "notify": "仅通知",
    "block": "阻断断网（保留SSH）",
    "limit": "限速200K",
}
# Rate-limit target (tc rate): 1600 kbit ≈ 200 KB/s, matching auto_limit.sh. 限速目标（tc 速率）：1600kbit ≈ 200 KB/s，照 auto_limit.sh。
TRAFFIC_GUARD_RATE_LIMIT = "1600kbit"
# Cooldown (hours) after a traffic guard trigger: no repeat action for the same threshold within this window (prevents repeated blocking/limiting; notify-only actions cool down too, so the user is not spammed every 10 minutes). 流量守护触发后冷却时间（小时）：同一阈值触发后这么久内不再重复执行（防反复阻断/限速；仅通知动作同样冷却，防每 10 分钟刷屏）。
TRAFFIC_GUARD_COOLDOWN_HOURS = 24
# Stop-keepalive: stop trying an instance and notify the user after this many consecutive boot failures. 停机保活：连续开机失败这么多次后停止尝试该实例并通知用户。
KEEPALIVE_MAX_FAILURES = 3
# SSL reminder thresholds (days): one reminder at each of these days before expiry. SSL 提醒阈值（天）：到期前这些天数时各提醒一次。
SSL_REMIND_DAYS = (30, 14, 7, 1)
# Config file names (under DATA_DIR). 配置文件名（存在 DATA_DIR 下）。
TRAFFIC_GUARD_FILE = "traffic_guard.json"
KEEPALIVE_FILE = "keepalive.json"
KEEPALIVE_STATE_FILE = "keepalive_state.json"
SSL_WATCH_FILE = "ssl_watch.json"
# Monitor rules file (under DATA_DIR): {"rules": [...]}. 监控规则文件
# （DATA_DIR 下）：{"rules": [...]}。Stored rules are only the two
# kinds the web panel manages (auto_stop / stop_notify); the
# traffic-guard and keepalive rules shown on the panel are projections
# of traffic_guard.json / keepalive.json above, not rows in this file.
# 持久化规则只有面板管理的两种（auto_stop / stop_notify）；面板上
# 的流量守护与停机保活是上面两个配置文件的投影，不是本文件的行。
MONITOR_RULES_FILE = "monitor_rules.json"
# Stored rule kinds (web CRUD). 持久化规则的种类（面板增删改）。
MONITOR_RULE_KINDS = ("auto_stop", "stop_notify")
# All rule kinds shown on the panel (stored kinds + projections).
# 面板上展示的全部规则种类（持久化种类 + 投影）。
MONITOR_RULE_KINDS_ALL = ("traffic_guard", "keepalive", "auto_stop",
                           "stop_notify")
MONITOR_RULE_KIND_LABELS = {
    "traffic_guard": "流量看门狗",
    "keepalive": "停机保活",
    "auto_stop": "流量超限自动关机",
    "stop_notify": "停机通知",
}
# Rule engine cadence (minutes): the existing check_instances_job
# runs every MONITOR_INTERVAL_MINUTES (10) in tgbot/bot.py; rules are
# evaluated inside that job, no new scheduler. 规则引擎节奏（分钟）：
# 复用 tgbot/bot.py 里每 10 分钟跑一次的 check_instances_job，在该
# job 内评估规则，不另起调度器。
MONITOR_RULE_CHECK_INTERVAL_MINUTES = 10
# Cooldown (hours) after an auto-stop trigger: same window as the
# traffic guard, so one over-threshold month cannot stop the same
# instance again and again. 自动关机触发后冷却时间（小时）：与流量
# 守护同一窗口，同一超限月份不会反复关同一台机。
AUTO_STOP_COOLDOWN_HOURS = TRAFFIC_GUARD_COOLDOWN_HOURS
# Auto-stop capacity warning (shown in the API response, the web page
# and the enable-confirm dialog; also repeated in the trigger notice).
# The rule is OPT-IN and DEFAULT OFF: enabling it requires the user to
# tick the acknowledgement that they read this warning.
# 自动关机容量风险警告（API 返回、网页与开启确认框里都展示；触发通
# 知里也会再提一次）。规则是自愿开启、默认关闭：开启时用户必须勾选
# “已阅读本警告”确认。
AUTO_STOP_WARNING = (
    "⚠️ 自动关机有丢容量风险：实例关机后，A1 免费实例的容量可能被 "
    "Oracle 回收（reclaim），之后再开机可能要重新抢机，未必能马上抢到。"
    "触发即关机，无二次确认；关机是优雅停机（STOP），不会删除实例，"
    "但停机期间业务会中断。如无必要，建议只用“仅通知 / 阻断断网 / "
    "限速”——不断实例、不丢容量。")
# =====================================================

# Domain format validation: lowercase letters / digits / hyphens, at least one dot; single labels are rejected. 域名格式校验：小写字母 / 数字 / 连字符，至少一个点，单标签不接受。
# (Format only, no DNS lookup; internationalized domains must use punycode, e.g. xn-- prefix.) （只校验格式，不查 DNS；国际化域名请用 punycode 形式，如 xn-- 开头。）
_DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")


# ---------------- JSON 文件读写 ----------------

def _config_path(filename):
    """配置文件的完整路径（每次都从 bot_config 读 DATA_DIR，方便测试替换）。"""
    return os.path.join(bot_config.DATA_DIR, filename)


def _load_json(path, default):
    """读 JSON 文件；不存在 / 损坏 / 不是 dict 时返回 default。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return default
    return data if isinstance(data, dict) else default


def _save_json(path, data):
    """写 JSON 文件（不存在目录时自动创建；原子写盘，0600）。

    监控配置里可能含实例 OCID 与看门狗密钥路径，写盘用
    mkstemp + os.replace，chmod 失败抛错，不静默吞。
    """
    from tgbot._secure_io import atomic_write_json, ensure_dir_mode

    parent = os.path.dirname(path)
    if parent:
        ensure_dir_mode(parent)
    atomic_write_json(path, data, mode=0o600)


def _parse_time(value):
    """解析 ISO 时间字符串；解析失败返回 None（无时区时按 UTC 计）。"""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


# ---------------- 流量守护 ----------------

def fmt_threshold_gb(gb):
    """阈值显示：整 TB 时显示 TB（如 9216 → "9TB"），否则显示 GB。"""
    try:
        value = int(gb)
    except (TypeError, ValueError):
        return f"{gb}GB"
    if value >= 1024 and value % 1024 == 0:
        return f"{value // 1024}TB"
    return f"{value}GB"


def parse_custom_threshold_gb(text):
    """解析用户自填阈值：350 / 350GB / 1.5TB / 500g 均可，返回 GB 数。

    预设只是快捷填充，阈值可任意正数（小数亦可）；非法/非正数返回 None。
    """
    raw = str(text or "").strip().lower().replace(",", "").replace(" ", "")
    mult = 1.0
    for suffix, factor in (("tb", 1024.0), ("t", 1024.0),
                           ("gb", 1.0), ("g", 1.0)):
        if raw.endswith(suffix):
            mult = factor
            raw = raw[: -len(suffix)]
            break
    try:
        value = float(raw) * mult
    except (TypeError, ValueError):
        return None
    if value <= 0 or value != value or value in (float("inf"),):
        return None
    return int(value) if float(value).is_integer() else value


def traffic_guard_action_label(action):
    """动作的中文名（未知动作回退到“仅通知”）。"""
    return TRAFFIC_GUARD_ACTION_LABELS.get(action,
                                           TRAFFIC_GUARD_ACTION_LABELS["notify"])


def next_traffic_guard_action(action):
    """动作切换顺序：仅通知 → 阻断断网 → 限速200K → 仅通知。"""
    try:
        idx = TRAFFIC_GUARD_ACTIONS.index(action)
    except ValueError:
        return "notify"
    return TRAFFIC_GUARD_ACTIONS[(idx + 1) % len(TRAFFIC_GUARD_ACTIONS)]


def normalize_traffic_guard_instance_ids(value):
    """归一化实例范围：空列表 = 全部实例；只保留 ocid1. 形状并去重。"""
    if isinstance(value, str):
        value = value.replace(",", "\n").splitlines()
    out = []
    for item in value or []:
        item = str(item).strip()
        if item.startswith("ocid1.") and item not in out:
            out.append(item)
    return out


def traffic_guard_in_scope(cfg, instance_id):
    """实例是否在流量看门狗范围内（未设置范围 = 全部实例）。"""
    scope = normalize_traffic_guard_instance_ids(
        (cfg or {}).get("instance_ids"))
    return not scope or instance_id in scope


def default_traffic_guard():
    """流量看门狗默认配置：关闭、200GB、仅通知、通知开、全部实例。"""
    return {
        "enabled": False,
        "threshold_gb": TRAFFIC_GUARD_DEFAULT_THRESHOLD_GB,
        "action": "notify",
        "notify_enabled": True,
        "instance_ids": [],
        "last_triggered": None,
        "chat_id": None,
    }


def _normalize_guard(data):
    cfg = default_traffic_guard()
    data = data if isinstance(data, dict) else {}
    cfg["enabled"] = bool(data.get("enabled", False))
    try:
        threshold = float(data.get("threshold_gb",
                                   TRAFFIC_GUARD_DEFAULT_THRESHOLD_GB))
    except (TypeError, ValueError):
        threshold = TRAFFIC_GUARD_DEFAULT_THRESHOLD_GB
    if threshold <= 0:
        threshold = TRAFFIC_GUARD_DEFAULT_THRESHOLD_GB
    cfg["threshold_gb"] = (int(threshold) if float(threshold).is_integer()
                           else threshold)
    cfg["action"] = (data.get("action") if data.get("action")
                     in TRAFFIC_GUARD_ACTIONS else "notify")
    cfg["notify_enabled"] = bool(data.get("notify_enabled", True))
    cfg["instance_ids"] = normalize_traffic_guard_instance_ids(
        data.get("instance_ids"))
    cfg["last_triggered"] = data.get("last_triggered")
    cfg["chat_id"] = data.get("chat_id")
    return cfg


def traffic_guard_profiles(path=None):
    """已配置看门狗的租户 profile 名列表（至少含 DEFAULT）。"""
    data = _load_json(path or _config_path(TRAFFIC_GUARD_FILE), {})
    profiles = data.get("profiles") if isinstance(data, dict) else None
    names = list(profiles) if isinstance(profiles, dict) else []
    return names or ["DEFAULT"]


def load_traffic_guard(path=None, profile=None):
    """读某租户流量守护配置（profile 缺省 DEFAULT）。

    存储：顶层字段 = DEFAULT 租户（旧格式兼容），profiles[名] = 其他
    租户各自独立配置；未配置的租户返回默认值。
    """
    data = _load_json(path or _config_path(TRAFFIC_GUARD_FILE), {})
    if not isinstance(data, dict):
        data = {}
    name = str(profile or "DEFAULT")
    if name != "DEFAULT":
        profiles = data.get("profiles")
        sub = profiles.get(name) if isinstance(profiles, dict) else None
        cfg = _normalize_guard(sub)
    else:
        cfg = _normalize_guard(data)
    cfg["profile"] = name
    return cfg


def save_traffic_guard(cfg, path=None, profile=None):
    """保存某租户配置（其他租户不动），返回写盘的该租户字典。"""
    target = path or _config_path(TRAFFIC_GUARD_FILE)
    data = _load_json(target, {})
    if not isinstance(data, dict):
        data = {}
    name = str(profile or cfg.get("profile") or "DEFAULT")
    normalized = _normalize_guard(cfg)
    if name == "DEFAULT":
        profiles = data.get("profiles")
        data = dict(normalized)
        if isinstance(profiles, dict) and profiles:
            data["profiles"] = profiles
    else:
        profiles = data.get("profiles")
        if not isinstance(profiles, dict):
            profiles = {}
        profiles[name] = normalized
        data["profiles"] = profiles
        if "enabled" not in data:  # 旧文件无顶层时补默认顶层
            data.update(_normalize_guard({}))
            data["profiles"] = profiles
    _save_json(target, data)
    return {**normalized, "profile": name}


def should_trigger_traffic_guard(cfg, used_gb, now=None):
    """是否触发流量守护：已开启 且 用量 >= 阈值 且 距上次触发已过 24 小时。"""
    if not cfg.get("enabled"):
        return False
    threshold = cfg.get("threshold_gb") or 0
    if used_gb < threshold:
        return False
    now = now or datetime.now(timezone.utc)
    last = _parse_time(cfg.get("last_triggered"))
    if last is not None and (now - last) < timedelta(
            hours=TRAFFIC_GUARD_COOLDOWN_HOURS):
        return False
    return True


def record_traffic_guard_trigger(cfg, now=None, path=None):
    """记录本次触发时间并保存配置（触发动作执行后调用）。"""
    now = now or datetime.now(timezone.utc)
    cfg["last_triggered"] = now.isoformat()
    save_traffic_guard(cfg, path=path, profile=cfg.get("profile"))
    return cfg


def current_month_transfer_gb(items, now=None):
    """汇总用量 API 返回的 items 里本月的出站流量（GB）。

    items 是 handlers_extra.fetch_usage_summary 的返回值；只统计
    service 含 "Data Transfer" 且 time-usage-started 属于本月
    （YYYY-MM）的项，computed-quantity 按 API 返回值以 GB 计。
    注意：OCI 用量接口不给真实出站数（一直 0.00GB），流量守护已改
    用 vnstat（见 parse_vnstat_monthly_gb），本函数只剩菜单 19 在用，
    v1.8.0 随菜单 19 一并换掉。
    """
    now = now or datetime.now(timezone.utc)
    month = now.strftime("%Y-%m")
    total = 0.0
    for item in items or []:
        if "Data Transfer" not in (item.get("service") or ""):
            continue
        if not (item.get("time-usage-started") or "").startswith(month):
            continue
        try:
            total += float(item.get("computed-quantity") or 0)
        except (TypeError, ValueError):
            continue
    return total


# ---------------- 流量守护：远程命令（经 SSH 执行） ----------------
# Commands mirror the user's auto_limit.sh logic (block / limit / vnstat traffic query), sent to the instance by handlers_extra via tgbot.handlers_client.run_remote_command. This module only builds the command strings and never connects via SSH. 命令照用户 auto_limit.sh 的逻辑（阻断 / 限速 / vnstat 查流量），由 handlers_extra 经 tgbot.handlers_client.run_remote_command 发到实例上执行。本模块只生成命令字符串，不连 SSH。

_GUARD_IFACE_DETECT = (
    "IF=$(ip route show default 2>/dev/null "
    "| awk '/default/ {print $5}' | head -n1); "
    "if [ -z \"$IF\" ]; then "
    "for _nic in eth0 ens3 enp0s6 enp0s3 ens5 ens4 enp1s0 eno1 ens6 venet0 eth1; do "
    "if [ -f \"/sys/class/net/$_nic/statistics/tx_bytes\" ]; then "
    "IF=\"$_nic\"; break; fi; done; fi; "
    "[ -z \"$IF\" ] && { echo GUARD-ERROR no-interface; exit 1; }"
)

_GUARD_SSH_PORT_DETECT = (
    "SSH_PORT=$(ss -tlnp 2>/dev/null | awk '/sshd/ {print $4}' "
    "| head -n1 | sed 's/.*://'); "
    "if [ -z \"$SSH_PORT\" ]; then "
    "SSH_PORT=$(sshd -T 2>/dev/null "
    "| awk 'tolower($1)==\"port\" {print $2; exit}'); fi; "
    "if [ -z \"$SSH_PORT\" ]; then "
    "SSH_PORT=$(grep -hE '^[[:space:]]*Port[[:space:]]' "
    "/etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf 2>/dev/null "
    "| awk '{print $2}' | head -n1); fi; "
    "[ -z \"$SSH_PORT\" ] && SSH_PORT=22"
)


def guard_vnstat_command():
    """查本月流量：识别默认网卡后跑 vnstat --json m，输出 JSON。"""
    return _GUARD_IFACE_DETECT + "; vnstat -i \"$IF\" --json m"


# Max wait (seconds) for the auto-install of traffic deps: apt update + installing the vnstat / python3 / curl trio takes ~1-3 minutes on a fresh machine in practice, so 300s leaves headroom. 自动安装流量依赖的最长等待（秒）：apt update + 装 vnstat / python3 / curl 三件套，新机实测约 1-3 分钟，300 秒留足余量。
GUARD_ENSURE_INSTALL_TIMEOUT_SECONDS = 300


def guard_ensure_vnstat_command():
    """确保 vnstat / python3 / curl 已安装，并启用 vnstat 服务。

    三件套齐了直接返回 0，不动包管理器；缺任一时按 /etc/os-release
    的 ID/ID_LIKE 选包管理器再装（DEBIAN_FRONTEND=noninteractive，
    避免交互提问挂住；apt-get 而不是 apt——apt 不是给脚本用的）：
      - Debian/Ubuntu 及 ID_LIKE 含 debian 的衍生版：apt-get；
      - RHEL/Fedora 系（ID_LIKE 含 rhel/fedora，如 Oracle Linux、
        CentOS、Rocky）：dnf；
      - Arch 系：pacman（包名是 python 不是 python3）；
      - openSUSE 系：zypper。
    其他发行版直接报 GUARD-ERROR、非零退出，不静默失败，调用方按
    失败处理。用户要求：每个 VPS 缺了就默认安装。
    注意：Oracle Linux 上 vnstat 在 EPEL 里，没配 EPEL 时 dnf 会
    找不到包（见回报缺口）；vnstat 服务名各发行版都是 vnstat。
    """
    check = ("for _c in vnstat python3 curl; do "
             "command -v \"$_c\" >/dev/null 2>&1 || _missing=1; done; "
             "[ -z \"$_missing\" ] && exit 0")
    install = (
        "if [ -f /etc/os-release ]; then . /etc/os-release; fi; "
        "case \"${ID:-} ${ID_LIKE:-}\" in "
        "*debian*) "
        "DEBIAN_FRONTEND=noninteractive apt-get update "
        "&& DEBIAN_FRONTEND=noninteractive apt-get install -y "
        "vnstat python3 curl "
        "&& systemctl enable --now vnstat ;; "
        "*rhel*|*fedora*) "
        "dnf install -y vnstat python3 curl "
        "&& systemctl enable --now vnstat ;; "
        "*arch*) "
        "pacman -Sy --noconfirm vnstat python curl "
        "&& systemctl enable --now vnstat ;; "
        "*suse*) "
        "zypper --non-interactive install -y vnstat python3 curl "
        "&& systemctl enable --now vnstat ;; "
        "*) echo GUARD-ERROR unsupported-distro; exit 1 ;; "
        "esac")
    return check + "; " + install


def parse_vnstat_monthly_gb(json_text, now=None):
    """解析 vnstat --json m 的输出，返回 (入站 GiB, 出站 GiB)。

    取 interfaces[0].traffic.month 里与当前年月匹配的一条；
    没有当月条目时取最后一条；解析失败 / 无数据时返回 None。
    vnstat 的 rx/tx 单位是字节，除以 1024^3 得 GiB。
    """
    now = now or datetime.now(timezone.utc)
    try:
        data = json.loads(json_text)
        months = data["interfaces"][0]["traffic"]["month"]
    except (TypeError, ValueError, KeyError, IndexError):
        return None
    if not months:
        return None
    entry = None
    for item in months:
        date = item.get("date") or {}
        if (date.get("year") == now.year
                and date.get("month") == now.month):
            entry = item
            break
    if entry is None:
        entry = months[-1]
    try:
        rx_gb = float(entry["rx"]) / 1024 / 1024 / 1024
        tx_gb = float(entry["tx"]) / 1024 / 1024 / 1024
    except (TypeError, ValueError, KeyError):
        return None
    return (rx_gb, tx_gb)


def fetch_city_for_ip(ip, timeout=3):
    """查 IP 的中文城市名（ip-api.com，lang=zh-CN）。

    与用户 oracle_traffic_guard.py 的 get_ip_and_geo 同源。
    查不到/超时/返回异常时返回“未知地区”，不抛异常。
    """
    if not ip:
        return "未知地区"
    try:
        url = f"http://ip-api.com/json/{ip}?lang=zh-CN"
        req = urllib.request.Request(url, headers={"User-Agent": "M-Bot"})
        # L7（v2.29.2）：禁跟随重定向——URL 固定为 ip-api.com + OCI
        # 实例 IP，只解析返回的城市名、无服务端副作用；重定向到的
        # 任意地址都不应被跟随解析。urllib 默认跟随重定向，这里用
        # 拒绝重定向的 opener，重定向即抛错、由外层 except 接住
        # 返回“未知地区”。
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers,
                                 newurl):
                raise urllib.error.HTTPError(
                    newurl, code, "重定向已被拒绝（监控外联不跟随重定向）",
                    headers, fp)

        opener = urllib.request.build_opener(_NoRedirect())
        with opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - 查城市失败不影响流量显示
        return "未知地区"
    if isinstance(data, dict) and data.get("status") == "success":
        return data.get("city") or "未知地区"
    return "未知地区"


def guard_block_command():
    """阻断断网命令（照 auto_limit.sh 的 trip_circuit_breaker）。

    TRAFFIC_GUARD 链：放行回环、已建立连接、SSH 端口出站、内网
    网段，其余外网出站 DROP。已熔断时不再重复执行。执行结果打在
    stdout 最后一行：GUARD-BLOCKED / GUARD-ALREADY-BLOCKED。
    注意：当前 SSH 会话属于 ESTABLISHED，不会被切断。
    无 iptables 的机器上直接报 GUARD-NO-IPTABLES、非零退出，不静默
    假装熔断成功（以前 iptables 报错都被 2>/dev/null 吞掉，调用方
    只看到没有 GUARD-BLOCKED，分不清是已熔断还是根本没工具）。
    """
    return (
        _GUARD_IFACE_DETECT + "; " + _GUARD_SSH_PORT_DETECT + "; "
        "if ! command -v iptables >/dev/null 2>&1; then "
        "echo GUARD-NO-IPTABLES; exit 1; fi; "
        "iptables -N TRAFFIC_GUARD 2>/dev/null || true; "
        "if ! iptables -C OUTPUT -j TRAFFIC_GUARD 2>/dev/null; then "
        "iptables -I OUTPUT 1 -j TRAFFIC_GUARD; fi; "
        "if iptables -L TRAFFIC_GUARD -n 2>/dev/null | grep -q DROP; then "
        "echo GUARD-ALREADY-BLOCKED; exit 0; fi; "
        "iptables -F TRAFFIC_GUARD; "
        "iptables -A TRAFFIC_GUARD -o lo -j ACCEPT; "
        "iptables -A TRAFFIC_GUARD -m conntrack "
        "--ctstate ESTABLISHED,RELATED -j ACCEPT; "
        "iptables -A TRAFFIC_GUARD -p tcp --sport \"$SSH_PORT\" -j ACCEPT; "
        "iptables -A TRAFFIC_GUARD -d 10.0.0.0/8 -j ACCEPT; "
        "iptables -A TRAFFIC_GUARD -d 172.16.0.0/12 -j ACCEPT; "
        "iptables -A TRAFFIC_GUARD -d 192.168.0.0/16 -j ACCEPT; "
        "iptables -A TRAFFIC_GUARD -o \"$IF\" -j DROP; "
        "echo GUARD-BLOCKED"
    )


def guard_limit_command(rate=None):
    """限速命令（照 auto_limit.sh 的限速分支）：tc htb 限流。

    rate 默认 TRAFFIC_GUARD_RATE_LIMIT（1600kbit ≈ 200KB/s）。
    已有限速规则时不再重复执行。结果打在 stdout 最后一行：
    GUARD-LIMITED / GUARD-ALREADY-LIMITED。
    """
    rate = rate or TRAFFIC_GUARD_RATE_LIMIT
    return (
        _GUARD_IFACE_DETECT + "; "
        "if tc qdisc show dev \"$IF\" 2>/dev/null | grep -q htb; then "
        "echo GUARD-ALREADY-LIMITED; exit 0; fi; "
        "tc qdisc del dev \"$IF\" root 2>/dev/null; "
        "tc qdisc add dev \"$IF\" root handle 1: htb default 10; "
        "tc class add dev \"$IF\" parent 1: classid 1:1 htb "
        f"rate {rate} ceil {rate}; "
        "tc class add dev \"$IF\" parent 1:1 classid 1:10 htb "
        f"rate {rate} ceil {rate}; "
        "tc filter add dev \"$IF\" protocol ip prio 1 u32 "
        "match u32 0 0 flowid 1:10; "
        "echo GUARD-LIMITED"
    )


def guard_unblock_command():
    """解除限制：删 TRAFFIC_GUARD 链的 OUTPUT 跳转并删链，删 tc 限速。

    两步都 best-effort（没设过限制时也正常返回）。结果打在
    stdout 最后一行：GUARD-UNBLOCKED。
    """
    return (
        _GUARD_IFACE_DETECT + "; "
        "iptables -D OUTPUT -j TRAFFIC_GUARD 2>/dev/null || true; "
        "iptables -F TRAFFIC_GUARD 2>/dev/null || true; "
        "iptables -X TRAFFIC_GUARD 2>/dev/null || true; "
        "tc qdisc del dev \"$IF\" root 2>/dev/null || true; "
        "echo GUARD-UNBLOCKED"
    )


# ---------------- 停机保活 ----------------

def load_keepalive(path=None):
    """读停机保活配置：{实例 OCID: true/false}，文件缺失时返回 {}。"""
    data = _load_json(path or _config_path(KEEPALIVE_FILE), {})
    return {str(k): bool(v) for k, v in data.items()}


def save_keepalive(cfg, path=None):
    """保存停机保活配置，返回写盘的字典。"""
    data = {str(k): bool(v) for k, v in (cfg or {}).items()}
    _save_json(path or _config_path(KEEPALIVE_FILE), data)
    return data


def load_keepalive_state(path=None):
    """读停机保活内部状态：{"chat_id", "failures", "gave_up"}。"""
    data = _load_json(path or _config_path(KEEPALIVE_STATE_FILE), {})
    failures = {}
    for key, value in (data.get("failures") or {}).items():
        try:
            failures[str(key)] = int(value)
        except (TypeError, ValueError):
            continue
    return {
        "chat_id": data.get("chat_id"),
        "failures": failures,
        "gave_up": [str(x) for x in (data.get("gave_up") or [])],
    }


def save_keepalive_state(state, path=None):
    """保存停机保活内部状态，返回写盘的字典。"""
    data = {
        "chat_id": state.get("chat_id"),
        "failures": {str(k): int(v)
                     for k, v in (state.get("failures") or {}).items()},
        "gave_up": [str(x) for x in (state.get("gave_up") or [])],
    }
    _save_json(path or _config_path(KEEPALIVE_STATE_FILE), data)
    return data


def keepalive_enabled_instances(cfg):
    """返回开启了保活的实例 OCID 集合。"""
    return {ocid for ocid, on in (cfg or {}).items() if on}


def keepalive_record_failure(state, instance_id):
    """记录一次开机失败，返回 (失败次数, 是否达到停试上限)。

    达到上限时把实例加入 gave_up（调用方负责保存状态 + 通知用户）。
    """
    failures = state.setdefault("failures", {})
    try:
        count = int(failures.get(instance_id, 0)) + 1
    except (TypeError, ValueError):
        count = 1
    failures[instance_id] = count
    gave_up = count >= KEEPALIVE_MAX_FAILURES
    if gave_up and instance_id not in state.setdefault("gave_up", []):
        state["gave_up"].append(instance_id)
    return count, gave_up


def keepalive_record_success(state, instance_id):
    """开机成功（或实例已不在 STOPPED 状态）：清掉该实例的失败计数。

    注意 gave_up 不动——停试后需用户到菜单里手动重新开启才恢复尝试。
    """
    state.get("failures", {}).pop(instance_id, None)


def keepalive_reset_instance(state, instance_id):
    """用户手动开关某实例的保活时调用：清失败计数与停试标记，重新尝试。"""
    state.get("failures", {}).pop(instance_id, None)
    gave_up = state.get("gave_up") or []
    if instance_id in gave_up:
        state["gave_up"] = [x for x in gave_up if x != instance_id]


# ---------------- SSL 监控 ----------------

def load_ssl_watch(path=None):
    """读 SSL 监控配置：{"domains", "reminded", "chat_id"}。"""
    data = _load_json(path or _config_path(SSL_WATCH_FILE), {})
    domains = [str(d) for d in (data.get("domains") or []) if d]
    reminded = {}
    for domain, thresholds in (data.get("reminded") or {}).items():
        try:
            reminded[str(domain)] = sorted({int(t) for t in thresholds})
        except (TypeError, ValueError):
            continue
    return {
        "domains": domains,
        "reminded": reminded,
        "chat_id": data.get("chat_id"),
    }


def save_ssl_watch(cfg, path=None):
    """保存 SSL 监控配置，返回写盘的字典。"""
    data = {
        "domains": [str(d) for d in (cfg.get("domains") or [])],
        "reminded": {str(k): sorted(set(v))
                     for k, v in (cfg.get("reminded") or {}).items()},
        "chat_id": cfg.get("chat_id"),
    }
    _save_json(path or _config_path(SSL_WATCH_FILE), data)
    return data


def ssl_reminder_due(days_left, reminded):
    """判断本次检查应提醒哪些阈值，并返回更新后的已提醒列表。

    返回 (due, new_reminded)：
      - due：已跨过（days_left <= 阈值）且未提醒过的阈值；
      - new_reminded：先剪掉已不再跨过的阈值（证书续期后对应阈值
        可重新提醒），再把本次 due 的阈值记进去。
    """
    reminded = [t for t in (reminded or []) if days_left <= t]
    due = [t for t in SSL_REMIND_DAYS if days_left <= t and t not in reminded]
    new_reminded = sorted(set(reminded) | set(due))
    return due, new_reminded


def normalize_domain(text):
    """把用户输入整理成域名：去空白 / 小写 / 去掉 scheme、路径与端口。"""
    domain = (text or "").strip().lower()
    if "://" in domain:
        domain = domain.split("://", 1)[1]
    domain = domain.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if ":" in domain:
        domain = domain.split(":", 1)[0]
    return domain.strip().rstrip(".")


def is_valid_domain(domain):
    """域名格式校验（只校验格式，不查 DNS）。"""
    if not domain or len(domain) > 253:
        return False
    return bool(_DOMAIN_RE.match(domain))


# ---------------- 云监控规则 ----------------
# Rule model (one row in monitor_rules.json):
#   {"id": "r1", "kind": "auto_stop" | "stop_notify",
#    "enabled": bool, "name": str,
#    "instance_id": str | None (None = 全部实例),
#    "threshold_gb": number | None (仅 auto_stop：本月出站流量阈值),
#    "acknowledged_capacity_risk": bool (仅 auto_stop：开启时必须为真),
#    "last_triggered": str | None (ISO 时间，上次触发),
#    "created_at": str (ISO 时间)}
# 规则模型（monitor_rules.json 里的一行）：见上。流量守护与停机保活
# 不存在这里——它们是 traffic_guard.json / keepalive.json 的投影，
# 面板上展示、开关时写回各自的配置文件。
# Safety: auto_stop is OPT-IN, DEFAULT OFF. Enabling it (create with
# enabled=true, update to enabled=true, or toggle on) requires
# acknowledged_capacity_risk=true, otherwise ValueError; the web page
# asks the user to tick the warning checkbox. The action itself is a
# graceful STOP via oci/instance.py stop_instance — never terminate,
# never delete the instance. 安全：自动关机自愿开启、默认关闭。开启
# （新建时 enabled=true、改成开启、开关打开）必须传
# acknowledged_capacity_risk=true，否则抛 ValueError；网页上要用户
# 勾选警告确认框。动作本身是优雅停机（STOP），绝不终止/删除实例。

def monitor_rule_kind_label(kind):
    """规则种类的中文名（未知种类回退到种类本身）。"""
    return MONITOR_RULE_KIND_LABELS.get(kind, str(kind))


def _next_monitor_rule_id(rules):
    """新规则 id：已有最大数字后缀 +1（r1, r2, …；删过的不重用）。"""
    max_num = 0
    for rule in rules:
        digits = "".join(ch for ch in str(rule.get("id", ""))
                         if ch.isdigit())
        if digits:
            max_num = max(max_num, int(digits))
    return f"r{max_num + 1}"


def _normalize_monitor_rule(raw, rule_id=None):
    """校验并归一化一条规则；非法时抛 ValueError。

    kind 只能是 auto_stop / stop_notify；auto_stop 必须有正数
    threshold_gb；instance_id 给了就必须是 ocid1. 开头的 OCID 形状；
    enabled 缺省 False（自动关机默认关闭）；auto_stop 开启时必须
    acknowledged_capacity_risk 为真。
    """
    if not isinstance(raw, dict):
        raise ValueError("规则必须是对象")
    kind = raw.get("kind")
    if kind == "auto_stop" and not raw.get("id"):
        raise ValueError("自动关机规则已下线，请改用流量看门狗设置"
                         "（通知 / 阻断断网 / 限速）")
    if kind not in MONITOR_RULE_KINDS:
        raise ValueError(
            f"kind 只能是 {', '.join(MONITOR_RULE_KINDS)}，收到 {kind!r}")
    threshold = raw.get("threshold_gb")
    if kind == "auto_stop":
        try:
            threshold = float(threshold)
        except (TypeError, ValueError):
            raise ValueError("自动关机规则必须设置流量阈值 threshold_gb") \
                from None
        if threshold <= 0:
            raise ValueError("threshold_gb 必须是正数")
        if float(threshold).is_integer():
            threshold = int(threshold)
    else:
        threshold = None
    instance_id = raw.get("instance_id")
    if instance_id is not None:
        instance_id = str(instance_id).strip() or None
    if instance_id is not None and not instance_id.startswith("ocid1."):
        raise ValueError("instance_id 必须是 OCID（ocid1. 开头）")
    enabled = bool(raw.get("enabled", False))
    acknowledged = bool(raw.get("acknowledged_capacity_risk", False))
    if kind == "auto_stop" and enabled and not acknowledged:
        raise ValueError(
            "开启自动关机前必须确认容量风险警告"
            "（acknowledged_capacity_risk=true）")
    name = str(raw.get("name") or "").strip()
    if not name:
        scope = "全部实例" if instance_id is None else f"…{instance_id[-4:]}"
        if kind == "auto_stop":
            name = (f"流量超 {fmt_threshold_gb(threshold)} 自动关机"
                    f"（{scope}）")
        else:
            name = f"停机通知（{scope}）"
    rule = {
        "id": rule_id or str(raw.get("id") or ""),
        "kind": kind,
        "enabled": enabled,
        "name": name,
        "instance_id": instance_id,
        "threshold_gb": threshold,
        "acknowledged_capacity_risk": acknowledged if kind == "auto_stop"
        else False,
        "last_triggered": raw.get("last_triggered"),
        "created_at": raw.get("created_at"),
    }
    return rule


def load_monitor_rules(path=None):
    """读监控规则：{"rules": [...]}，文件缺失 / 损坏时返回空列表。

    损坏的行直接丢弃（不让一行坏数据拖垮整张规则表）。
    """
    data = _load_json(path or _config_path(MONITOR_RULES_FILE), {})
    rules = []
    for raw in (data.get("rules") or []):
        if not isinstance(raw, dict):
            continue
        try:
            rules.append(_normalize_monitor_rule(raw))
        except ValueError:
            continue
    return {"rules": rules}


def save_monitor_rules(data, path=None):
    """保存监控规则（归一化后写盘），返回写盘的字典。"""
    rules = []
    for raw in ((data or {}).get("rules") or []):
        if not isinstance(raw, dict):
            continue
        try:
            rules.append(_normalize_monitor_rule(raw))
        except ValueError:
            continue
    out = {"rules": rules}
    _save_json(path or _config_path(MONITOR_RULES_FILE), out)
    return out


def add_monitor_rule(fields, path=None):
    """新增一条规则，返回完整规则字典；非法字段抛 ValueError。"""
    data = load_monitor_rules(path=path)
    rule = _normalize_monitor_rule(dict(fields or {}))
    rule["id"] = _next_monitor_rule_id(data["rules"])
    if not rule.get("created_at"):
        rule["created_at"] = datetime.now(timezone.utc).isoformat()
    data["rules"].append(rule)
    save_monitor_rules(data, path=path)
    return rule


def update_monitor_rule(rule_id, fields, path=None):
    """更新一条规则；不存在返回 None，非法字段抛 ValueError。

    只改传了的字段；enabled 改成 True 时同样要
    acknowledged_capacity_risk（新值或旧值任一为真即可）。
    """
    data = load_monitor_rules(path=path)
    for rule in data["rules"]:
        if rule.get("id") != rule_id:
            continue
        merged = dict(rule)
        for key, value in (fields or {}).items():
            if key in ("id", "created_at", "last_triggered"):
                continue
            merged[key] = value
        updated = _normalize_monitor_rule(merged, rule_id=rule_id)
        updated["created_at"] = rule.get("created_at")
        updated["last_triggered"] = rule.get("last_triggered")
        rule.clear()
        rule.update(updated)
        save_monitor_rules(data, path=path)
        return rule
    return None


def delete_monitor_rule(rule_id, path=None):
    """删除一条规则；不存在返回 False。"""
    data = load_monitor_rules(path=path)
    kept = [r for r in data["rules"] if r.get("id") != rule_id]
    if len(kept) == len(data["rules"]):
        return False
    save_monitor_rules({"rules": kept}, path=path)
    return True


def set_monitor_rule_enabled(rule_id, enabled, path=None,
                             acknowledged_capacity_risk=False):
    """开关一条规则；不存在返回 None。

    开启 auto_stop 规则必须 acknowledged_capacity_risk=True
    （或规则上已有该确认），否则抛 ValueError。
    """
    data = load_monitor_rules(path=path)
    for rule in data["rules"]:
        if rule.get("id") != rule_id:
            continue
        merged = dict(rule)
        merged["enabled"] = bool(enabled)
        if bool(enabled) and rule.get("kind") == "auto_stop":
            merged["acknowledged_capacity_risk"] = bool(
                acknowledged_capacity_risk
                or rule.get("acknowledged_capacity_risk"))
        updated = _normalize_monitor_rule(merged, rule_id=rule_id)
        updated["created_at"] = rule.get("created_at")
        updated["last_triggered"] = rule.get("last_triggered")
        rule.clear()
        rule.update(updated)
        save_monitor_rules(data, path=path)
        return rule
    return None


def record_monitor_rule_trigger(rules, rule_id, now=None, path=None):
    """记录某规则本次触发时间并保存（动作执行成功后调用）。"""
    now = now or datetime.now(timezone.utc)
    for rule in rules:
        if rule.get("id") == rule_id:
            rule["last_triggered"] = now.isoformat()
    save_monitor_rules({"rules": rules}, path=path)
    return rules


def _monitor_rule_in_cooldown(rule, now):
    """规则距上次触发未满冷却窗口（自动关机 24 小时）时返回 True。"""
    last = _parse_time(rule.get("last_triggered"))
    if last is None:
        return False
    return (now - last) < timedelta(hours=AUTO_STOP_COOLDOWN_HOURS)


def evaluate_monitor_rules(rules, instances, prev_states, used_gb=None,
                           now=None):
    """评估已开启的规则，返回待执行动作列表（纯函数，不调 OCI、不写盘）。

    instances：实例列表（每项含 id / display-name / lifecycle-state）；
    prev_states：{实例 OCID: 上一轮 lifecycle-state}（停机通知只在
    “上一轮非 STOPPED → 本轮 STOPPED”的跃迁时触发，首轮只记基线
    不通知）；used_gb：本月出站流量（GB），None 时不评估自动关机。
    动作：{"action": "notify_stop" | "auto_stop", "rule_id",
    "instance_id", "name", "previous_state" | "used_gb" | "threshold_gb"}。
    自动关机只对 RUNNING 实例、且在冷却窗口外才触发；动作本身是
    优雅停机（STOP），调用方用 oci/instance.py stop_instance 执行，
    绝不终止实例。
    """
    now = now or datetime.now(timezone.utc)
    actions = []
    by_id = {}
    for inst in instances or []:
        if isinstance(inst, dict) and inst.get("id"):
            by_id[inst["id"]] = inst
    for rule in rules or []:
        if not isinstance(rule, dict) or not rule.get("enabled"):
            continue
        kind = rule.get("kind")
        target = rule.get("instance_id")
        if kind == "stop_notify":
            for instance_id, inst in by_id.items():
                if target is not None and instance_id != target:
                    continue
                if inst.get("lifecycle-state") != "STOPPED":
                    continue
                previous = (prev_states or {}).get(instance_id)
                if previous is None or previous == "STOPPED":
                    continue
                actions.append({
                    "action": "notify_stop",
                    "rule_id": rule.get("id"),
                    "instance_id": instance_id,
                    "name": inst.get("display-name")
                    or f"…{instance_id[-4:]}",
                    "previous_state": previous,
                })
        elif kind == "auto_stop":
            # 已下线：流量超限只由流量看门狗处理（通知/阻断/限速），
            # 不再自动关机，避免与看门狗双重动作。存量规则保留但不评估。
            continue
    return actions
