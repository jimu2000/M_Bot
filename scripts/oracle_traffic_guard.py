#!/usr/bin/env python3
"""
甲骨文云流量终极守卫（M_Bot 配套安装版）：
vnstat / ip -s link 双保险统计 + 公网IP与地理位置解析 + 阶梯预警 + 超限处理（二选一）

超限处理两种模式自由选择（改 OVER_LIMIT_MODE 一个数字）：
  0 = 阻断断网（iptables 熔断：切断外网出站，保留 SSH 逃生门）
  1 = 限速不断网（tc 限流：降到约 200KB/s，SSH 与服务都不掉线）

依赖：vnstat、python3、curl、openssl、iptables（阻断模式）、iproute2（限速模式）
推送：Bark 加密推送（AES-256-CBC，每次随机 IV），需在 Bark App 里设置加密 Key

阻断模式只认 iptables：无 iptables 的机器上熔断拒绝生效（fail-closed，
记日志、不写熔断状态、不谎报已熔断），不静默假装——见 ensure_chain /
trip_circuit_breaker。nft 原生后端暂无（见回报缺口清单）。启动时
（check/test）先明确要求 iptables：缺失时写清告警并记日志
（warn_if_no_iptables，L5）。

SSH 端口自动识别（sshd 实际监听端口 > sshd -T > sshd_config/drop-in > 22），不用手填；
Bark 配置从环境变量或 /root/.traffic_guard_bark 读，不写进这个文件。

用法（M_Bot 菜单 19 一键安装/关闭；也可以手动跑）：
  python3 oracle_traffic_guard.py check    每 10 分钟跑一次（cron）
  python3 oracle_traffic_guard.py status   看当前状态
  python3 oracle_traffic_guard.py test     发一条测试推送
  python3 oracle_traffic_guard.py trip     手动触发超限处理（按配置的模式）
  python3 oracle_traffic_guard.py reset    解除熔断与限速
"""
import sys
import os
import glob
import ipaddress
import json
import base64
import secrets
import shutil
import socket
import string
import subprocess
from datetime import datetime

# ==================== ★★★ 流量阈值配置（都在这里，改数字就能用）★★★ ====================
#
# [Over-limit mode] Change this one number to decide what happens when traffic exceeds the limit: 【超限处理模式】改这一个数字，决定流量超了之后怎么办：
OVER_LIMIT_MODE = 0  # 0 = block the network (iptables breaker: cut off outbound traffic, keep the SSH escape hatch). 0 = 阻断断网（iptables 熔断，切断外网，SSH 逃生门保留）。
                           # 1 = rate-limit without disconnecting (tc throttling to RATE_LIMIT; SSH and services stay up). 1 = 限速不断网（tc 限流到 RATE_LIMIT，SSH 与服务都不掉线）。
                           # Which to pick: afraid of overage charges, pick 0 (safest); afraid of disconnects hurting services, pick 1 (stays connected). 选 0 还是选 1：怕超额扣费选 0（最保险）；怕断网影响服务选 1（不断连）。
#
# [Monthly traffic hard cap] When this month's outbound traffic reaches this value, the over-limit action runs (in the mode chosen above). 【月流量硬顶】当月出站流量达到这个值，触发超限处理（按上面选的模式执行）。
MONTHLY_LIMIT_GB = 200.0  # Unit GB; the Oracle free tier gives 10 TB outbound per month, so 200 is usually set to guard against runaway usage. 单位 GB，甲骨文免费 tier 每月 10TB 出站，一般设 200 防失控。
#
# [Rate limit] Only applies when OVER_LIMIT_MODE=1: after exceeding the limit, throttle to this speed. 【限速速率】仅 OVER_LIMIT_MODE=1 时生效，超限后把网速降到这个值。
RATE_LIMIT = "1600kbit"  # About 200 KB/s: enough for SSH, not enough to burn through traffic; slower: 800kbit, faster: 5mbit. 约 200KB/s，够 SSH 操作、不够跑满流量；想更慢改 800kbit，更快改 5mbit。
#
# [Tiered alerts] One Bark reminder per tier (at most once per tier per month; resets automatically across months). 【阶梯预警】到量就推一条 Bark 提醒（每档每月只推一次，跨月自动重置）。
# Format: (threshold GB, alert title, sound). 格式：(阈值 GB, 提醒标题, 提示音)。
STAGES = [
    (100.0, "100GB 阶段警报", "minuet"),
    (50.0,  "50GB 阶段提醒",  "telegraph"),
    (20.0,  "20GB 阶段提醒",  "chime"),
    (5.0,   "5GB 阶段提醒",   "glass"),
]
#
# [Bark push] Do NOT write the Key here! Three-level lookup (earlier wins): 【Bark 推送】不在这里写 Key！三级读取（前面的优先）：
#   1. Env vars BARK_KEY / BARK_ENC_KEY / BARK_SERVER. 1. 环境变量 BARK_KEY / BARK_ENC_KEY / BARK_SERVER。
#   2. Config file /root/.traffic_guard_bark (KEY=value, one per line, mode 600; auto-generated when M_Bot installs; for manual installs create this file yourself). 2. 配置文件 /root/.traffic_guard_bark（KEY=value 每行一个，600 权限，M_Bot 安装时自动生成；手动安装请自己建这个文件）。
# BARK_KEY is the device Key in the Bark app; BARK_ENC_KEY is the Key in the app's encryption settings (32 chars); change BARK_SERVER only for a self-hosted Bark server (default is the official api.day.app). BARK_KEY 是 Bark App 里设备 Key；BARK_ENC_KEY 是 App 加密设置里的 Key（32 位）；BARK_SERVER 自建 Bark 服务端才改，默认官方 api.day.app。
BARK_CONFIG_FILE = "/root/.traffic_guard_bark"
# ==================== 配置结束，下面是程序逻辑，一般不用改 ====================

STATE_DIR = "/var/lib/oracle_traffic_guard"
STATE_FILE = os.path.join(STATE_DIR, "state.json")
LOG_FILE = "/var/log/oracle_traffic_guard.log"
# 熔断状态文件（trip 时写，reset 时删；is_circuit_broken 优先查它，
# 再查链尾特征规则）。Circuit-breaker state file (written on trip,
# removed on reset; checked before the chain rule).
CIRCUIT_STATE_FILE = os.path.join(STATE_DIR, "circuit_broken")
# Bark API 主机（熔断时显式放行它的 443，告警通道不断）。
BARK_API_HOST = "api.day.app"
# vnstat 数据源健康（get_monthly_* 维护；status 与 state.json 上报）。
VNSTAT_HEALTH = {"ok": True, "detail": "正常"}


def _read_bark_file(path=None):
    """读 Bark 配置文件（KEY=value 行），返回 dict；文件不存在返回 {}。"""
    values = {}
    try:
        with open(path or BARK_CONFIG_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                values[key.strip()] = val.strip().strip("\"'")
    except OSError:
        pass
    return values


def load_bark_settings(path=None, environ=None):
    """Bark 三级读取：环境变量 > 配置文件 > 默认值。

    返回 (server, device_key, enc_key)；未配齐时 key 为空字符串，
    调用方据此跳过推送。environ/path 两个参数只供测试注入。
    """
    env = os.environ if environ is None else environ
    file_values = _read_bark_file(path)
    server = (env.get("BARK_SERVER") or file_values.get("BARK_SERVER")
              or "https://api.day.app")
    device_key = env.get("BARK_KEY") or file_values.get("BARK_KEY") or ""
    enc_key = env.get("BARK_ENC_KEY") or file_values.get("BARK_ENC_KEY") or ""
    return server, device_key, enc_key


def log_msg(msg: str):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    formatted = f"[{ts}] {msg}"
    print(formatted)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(formatted + "\n")
    except Exception:
        pass


def run_cmd_argv(argv):
    """跑一条命令（参数数组，无 shell，不拼接字符串，防注入）。

    命令不存在时返回 (127, "", 错误信息)，不抛异常。
    本文件所有外部命令都走这里；旧的字符串命令 + shell 版 run_cmd(str)
    已删除（S6：字符串命令进 shell 会被 IFACE 等变量注入）。
    """
    try:
        p = subprocess.run(argv, capture_output=True, text=True)
    except OSError as exc:
        return 127, "", str(exc)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


# 旧 run_cmd(str) 的兼容名：测试与外部调用仍可 patch run_cmd，
# 但它同样只接受参数数组，绝不走 shell。
run_cmd = run_cmd_argv


def _safe_iface(name):
    """网卡名只允许字母数字与 _ . -（ip route 输出异常时回落 eth0，
    防止网卡名里的意外字符进命令参数）。"""
    import re
    if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.\-]+", name):
        return name
    return "eth0"


def get_active_iface() -> str:
    """网卡识别：默认路由优先 + 常见网卡兜底，覆盖各家云厂商"""
    rc, out, _ = run_cmd_argv(["ip", "route", "show", "default"])
    if rc == 0 and out:
        for line in out.splitlines():
            parts = line.split()
            if parts and parts[0] == "default" and "dev" in parts:
                idx = parts.index("dev")
                if idx + 1 < len(parts):
                    return _safe_iface(parts[idx + 1])
    for cand in ["eth0", "ens3", "ens5", "ens4", "enp0s3", "enp1s0", "eno1",
                 "ens6", "enp0s6", "venet0", "eth1", "enP1s1"]:
        if os.path.exists(f"/sys/class/net/{cand}"):
            return cand
    return "eth0"


IFACE = get_active_iface()


def _read_sshd_port_files():
    """从 sshd 配置文件读 Port：drop-in 优先，再读主文件。

    Debian/Ubuntu 的主配置顶部 Include sshd_config.d/*.conf，先出现
    的 Port 生效，所以 drop-in 优先；主文件常把 Port 注释掉（Ubuntu
    24.04 默认就是注释的），只读主文件会漏。返回端口 int 或 None。
    """
    paths = sorted(glob.glob("/etc/ssh/sshd_config.d/*.conf"))
    paths.append("/etc/ssh/sshd_config")
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.lower().startswith("port "):
                        port = line.split()[1]
                        if port.isdigit():
                            return int(port)
        except OSError:
            continue
    return None


def detect_ssh_port():
    """SSH 端口自动识别：sshd 实际监听端口 > sshd -T > 配置文件 > 22。

    阻断模式靠它放行 SSH 逃生门，填错了熔断后连不上，所以每次
    熔断时现查，不写死（用户要求 2026-01-01：不要写死 22/14422）。
    sshd -T 是权威来源（含 drop-in 与默认值）；只读主文件在
    Ubuntu/Debian 上会漏（Port 常在 drop-in 里或被注释掉）。
    """
    rc, out, _ = run_cmd_argv(["ss", "-tlnp"])
    if rc == 0 and out:
        for line in out.splitlines():
            if "sshd" not in line:
                continue
            # Sample ss output the parser expects: LISTEN 0 128 0.0.0.0:22 0.0.0.0:* users:(("sshd",...)). 解析器期望的 ss 输出示例：LISTEN 0 128 0.0.0.0:22 0.0.0.0:* users:(("sshd",...))。
            parts = line.split()
            if len(parts) >= 4 and ":" in parts[3]:
                port = parts[3].rsplit(":", 1)[1]
                if port.isdigit():
                    return int(port)
    rc, out, _ = run_cmd_argv(["sshd", "-T"])
    if rc == 0 and out:
        for line in out.splitlines():
            parts = line.split()
            if (len(parts) >= 2 and parts[0].lower() == "port"
                    and parts[1].isdigit()):
                return int(parts[1])
    port = _read_sshd_port_files()
    if port is not None:
        return port
    return 22


def get_ip_and_geo() -> tuple:
    """公网 IP 与地理位置（全程 HTTPS + 参数数组 + IP 校验）。

    注意：ip-api.com 免费端点不支持 HTTPS（会回 "SSL unavailable"），
    所以地理接口改用同样免费且支持 HTTPS 的 api.ip.sb/geoip（主）与
    ipwho.is（备），不再走 http://ip-api.com。IP 先过
    ipaddress.ip_address() 校验才拼进 URL。
    """
    ip_info = "获取失败"
    geo_result = "未知地区"
    # 每个 URL 先试 -4（IPv4 优先），失败再不带 -4 试一次：纯 IPv6 主机
    # （如 srv28164）上 -4 必失败，以前直接判“获取失败”，连地理位置
    # 也拿不到；不带 -4 时 curl 自动选协议族，v6-only 也能通。
    for url in ("https://api.ipify.org", "https://ip.sb"):
        for fam in (["-4"], []):
            rc, out, _ = run_cmd_argv(
                ["curl"] + fam + ["-fsS", "--max-time", "3", url])
            if rc == 0 and out:
                candidate = out.strip()
                try:
                    ipaddress.ip_address(candidate)
                except ValueError:
                    continue
                ip_info = candidate
                break
        if ip_info != "获取失败":
            break
    if ip_info != "获取失败":
        for url in (f"https://api.ip.sb/geoip/{ip_info}",
                    f"https://ipwho.is/{ip_info}"):
            # 同上：-4 失败时不带 -4 再试（纯 IPv6 主机）。
            got = False
            for fam in (["-4"], []):
                rc, out, _ = run_cmd_argv(
                    ["curl"] + fam + ["-fsS", "--max-time", "3", url])
                if rc != 0 or not out:
                    continue
                try:
                    data = json.loads(out)
                except Exception:
                    continue
                if data.get("success") is False:
                    continue
                city = data.get("city")
                country = data.get("country")
                if city or country:
                    geo_result = city or country or "未知地区"
                    if country and city and country != city:
                        geo_result = f"{country} {city}"
                    got = True
                    break
            if got:
                break
    return ip_info, geo_result


def send_bark_notification(title: str, body: str, sound: str = "alarm"):
    """Bark 加密推送：AES-256-CBC + 每次随机 IV，App 端自动解密显示"""
    server, device_key, enc_key = load_bark_settings()
    if not device_key or device_key in ("xxxxxxxxx", "xxxxxxxx"):
        log_msg("Bark Key 未配置，跳过推送")
        return
    if not enc_key or enc_key == "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx":
        log_msg("Bark 加密 Key 未配置，跳过推送")
        return
    try:
        # The IV must be a 16-char ASCII string, sent as-is (not base64), or the app fails to decrypt and receives nothing. IV 必须是 16 位 ASCII 字符串，发送时用原文（不要 base64），否则 App 解密失败收不到。
        alphabet = string.ascii_letters + string.digits
        iv = "".join(secrets.choice(alphabet) for _ in range(16))
        payload = json.dumps({
            "title": title, "body": body, "sound": sound,
            "group": "VPS 流量卫士",
        }, ensure_ascii=False)
        p = subprocess.run(
            ["openssl", "enc", "-aes-256-cbc", "-K", enc_key.encode().hex(),
             "-iv", iv.encode().hex()],
            input=payload.encode(), capture_output=True)
        if p.returncode != 0:
            log_msg(f"Bark 加密失败: {p.stderr.decode(errors='replace')}")
            return
        ciphertext = base64.b64encode(p.stdout).decode()
        # Bark Key 不放 URL/argv：POST 到 /push，device_key 放 JSON body，
        # body 经 stdin 传（--data @-），ps 里看不到 Key。
        url = f"{server.rstrip('/')}/push"
        payload = json.dumps(
            {"device_key": device_key, "ciphertext": ciphertext,
             "iv": iv, "sound": sound, "group": "VPS 流量卫士"},
            ensure_ascii=False)
        r = subprocess.run(
            ["curl", "-s", "--max-time", "10", "-X", "POST", url,
             "-H", "Content-Type: application/json", "--data", "@-"],
            input=payload.encode(), capture_output=True, text=True)
        if r.returncode == 0:
            try:
                resp = json.loads(r.stdout)
                if resp.get("code") == 200:
                    log_msg(f"Bark 推送成功: {title}")
                else:
                    log_msg(f"Bark 推送返回异常: {r.stdout[:200]}")
            except Exception:
                log_msg(f"Bark 推送响应解析失败: {r.stdout[:200]}")
        else:
            log_msg(f"Bark 推送请求失败: {r.stderr[:200]}")
    except Exception as e:
        log_msg(f"发送 Bark 通知失败: {e}")


def get_ip_tx_bytes() -> int:
    rc, out, _ = run_cmd_argv(["ip", "-s", "link", "show", IFACE])
    if rc == 0 and out:
        try:
            lines = out.splitlines()
            for i, line in enumerate(lines):
                if "TX:" in line and i + 1 < len(lines):
                    parts = lines[i + 1].strip().split()
                    if parts:
                        return int(parts[0])
        except Exception as e:
            log_msg(f"解析 ip -s link 出错: {e}")
    return 0


def _vnstat_month_row():
    """读 vnstat 当月行，返回 (rx_bytes, tx_bytes, found)。

    found=False 表示 vnstat 里没有当月数据（数据库未初始化 / 网卡名
    对不上 / 命令失败），调用方据此告警并保守回落。
    """
    rc, out, _ = run_cmd_argv(["vnstat", "-i", IFACE, "--json", "m"])
    if rc != 0 or not out:
        return None, None, False
    try:
        data = json.loads(out)
        for iface in data.get("interfaces", []):
            if iface.get("name") == IFACE:
                now = datetime.now()
                for m in iface.get("traffic", {}).get("month", []):
                    d = m.get("date", {})
                    if d.get("year") == now.year and d.get("month") == now.month:
                        return m.get("rx", 0), m.get("tx", 0), True
    except Exception as e:
        log_msg(f"解析 vnstat 出错: {e}")
    return None, None, False


def get_monthly_tx_bytes() -> int:
    rx, tx, found = _vnstat_month_row()
    if found and tx and tx > 0:
        VNSTAT_HEALTH.update(ok=True, detail="正常")
        return tx
    # 无当月数据：告警 + 保守处理（记日志、状态标不健康，回落 ip 计数；
    # ip 计数是网卡累计值、不是当月值，check 里仍按它判断，避免无数据
    # 就放任跑满；status 会报告数据源健康）。
    VNSTAT_HEALTH.update(ok=False, detail="vnstat 无当月数据，已回落 ip 计数")
    log_msg("告警：vnstat 无当月数据（可能数据库未初始化），已回落 ip 计数统计")
    return get_ip_tx_bytes()


def get_monthly_rx_tx_gb() -> tuple:
    """返回 (当月入站 GiB, 当月出站 GiB)，失败返回 (0.0, 0.0)"""
    rx, tx, found = _vnstat_month_row()
    if not found:
        VNSTAT_HEALTH.update(ok=False, detail="vnstat 无当月数据")
        log_msg("告警：vnstat 无当月数据，入站/出站按 0 计")
        return (0.0, 0.0)
    VNSTAT_HEALTH.update(ok=True, detail="正常")
    return (rx / (1024 ** 3), tx / (1024 ** 3))


# ==================== 模式 0：阻断断网（iptables 熔断） ====================

def firewall_backend():
    """熔断后端：iptables 可用返回 "iptables"，否则返回 None。

    只做存在性判断（status 展示用）；真正能不能下规则以
    ensure_chain/ensure_chain6 的返回码为准。
    """
    return "iptables" if shutil.which("iptables") else None


def warn_if_no_iptables():
    """启动时明确要求 iptables（L5）：熔断后端只有 iptables，没有
    nft 原生后端（补 nft 后端工作量大，本次不做）；缺失时写清告警并
    记日志（fail-closed：超限时不会断网，只记日志）。返回 iptables
    是否可用。check_traffic（每 10 分钟 cron）与 test（DD 安装后
    的自检）入口都先调它。
    """
    if firewall_backend() is not None:
        return True
    log_msg("警告：未找到 iptables，熔断后端不可用（fail-closed：超限"
            "时不会断网，只记日志）；请安装 iptables（Debian/Ubuntu："
            "apt-get install -y iptables），nft 原生后端暂无。")
    return False


def ensure_chain():
    """建 TRAFFIC_GUARD 链并挂到 OUTPUT，返回链是否可用。

    iptables 不存在（命令返回 127）或建链/挂链失败时返回 False：
    调用方 fail-closed，不下 DROP、不写熔断状态、不谎报已熔断。
    以前这里忽略返回值，无 iptables 的机器上 check 每 10 分钟
    触发一次 trip、每次都先发 Bark 再静默失败，等于持续误报。
    """
    run_cmd_argv(["iptables", "-N", "TRAFFIC_GUARD"])
    rc, _, _ = run_cmd_argv(["iptables", "-C", "OUTPUT", "-j", "TRAFFIC_GUARD"])
    if rc == 0:
        return True
    rc, _, _ = run_cmd_argv(["iptables", "-I", "OUTPUT", "1", "-j", "TRAFFIC_GUARD"])
    return rc == 0


def ensure_chain6():
    """IPv6 同款熔断链（ip6tables；无 IPv6 时命令失败也不阻断）。

    返回链是否可用（同 ensure_chain；v6 失败只影响 v6 熔断，
    调用方记警告、v4 照常熔断）。
    """
    run_cmd_argv(["ip6tables", "-N", "TRAFFIC_GUARD"])
    rc, _, _ = run_cmd_argv(["ip6tables", "-C", "OUTPUT", "-j", "TRAFFIC_GUARD"])
    if rc == 0:
        return True
    rc, _, _ = run_cmd_argv(["ip6tables", "-I", "OUTPUT", "1", "-j", "TRAFFIC_GUARD"])
    return rc == 0


def _chain_last_rule(cmd_base):
    """链尾最后一条规则（特征规则判定用）。"""
    rc, out, _ = run_cmd_argv([cmd_base, "-S", "TRAFFIC_GUARD"])
    if rc != 0 or not out:
        return ""
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def is_circuit_broken() -> bool:
    """熔断是否生效：状态文件优先，再查链尾特征规则。

    不再只查链里含 DROP（RETURN 之外的任何 DROP 行都会误判；只有
    链尾是 "-o <网卡> -j DROP" 那条熔断规则才算熔断）。
    """
    if os.path.exists(CIRCUIT_STATE_FILE):
        return True
    return _chain_last_rule("iptables") == f"-A TRAFFIC_GUARD -o {IFACE} -j DROP"


def is_circuit_broken_v6() -> bool:
    """IPv6 熔断是否生效（同款特征规则 + 同一状态文件）。"""
    if os.path.exists(CIRCUIT_STATE_FILE):
        return True
    return _chain_last_rule("ip6tables") == f"-A TRAFFIC_GUARD -o {IFACE} -j DROP"


def _bark_api_ips():
    """解析 api.day.app 的 v4/v6 地址（熔断时显式放行其 443）。

    解析失败返回 (None, None)（Bark 已先发，熔断照常下）。
    """
    v4, v6 = None, None
    try:
        for _family, _type, _proto, _canon, sockaddr in socket.getaddrinfo(
                BARK_API_HOST, 443, proto=socket.IPPROTO_TCP):
            ip = sockaddr[0]
            try:
                parsed = ipaddress.ip_address(ip)
            except ValueError:
                continue
            if parsed.version == 4 and v4 is None:
                v4 = ip
            elif parsed.version == 6 and v6 is None:
                v6 = ip
    except Exception as exc:
        log_msg(f"解析 {BARK_API_HOST} 失败：{exc}（熔断后 Bark 推送可能不通）")
    return v4, v6


def trip_circuit_breaker(reason: str):
    """阻断模式：切断外网出站，保留 SSH 逃生门与内网（v4 + v6 同款）。

    顺序：先发 Bark 再下 DROP（DROP 后 api.day.app 也可能被挡，虽然
    下面显式放行其解析 IP，但 DNS 解析本身可能已断，所以告警先发）。
    熔断链显式放行 api.day.app:443（Bark 推送通道不断）。
    无 iptables 时返回 False、拒绝熔断（见 ensure_chain）；v6 链
    建失败时只记警告、v4 照常熔断（无 IPv6 的机器常见）。
    """
    v4_ok = ensure_chain()
    v6_ok = ensure_chain6()
    if not v4_ok:
        log_msg("iptables 不可用（未安装或建链失败），熔断未生效；"
                "请先装 iptables（Debian/Ubuntu：apt-get install -y "
                "iptables），或把超限模式改成限速（OVER_LIMIT_MODE=1）。")
        return False
    if not v6_ok:
        log_msg("警告：ip6tables 不可用，IPv6 熔断未生效，仅 v4 已熔断。")
    ssh_port = detect_ssh_port()
    ip_info, geo_result = get_ip_and_geo()
    log_msg(f"触发流量看门狗紧急熔断！网卡: {IFACE}，IP: {ip_info}，原因: {reason}")
    rx_gb, tx_gb = get_monthly_rx_tx_gb()
    body = (f"IP: {ip_info} ({geo_result})\n"
            f"当月入站: {rx_gb:.2f} GiB / 当月出站: {tx_gb:.2f} GiB\n"
            f"状态: 外网已切断，SSH ({ssh_port}) 逃生门已保留")
    send_bark_notification("VPS 流量超限已熔断断网", body, sound="alarm")
    bark_v4, bark_v6 = _bark_api_ips()
    # 全部用参数数组（IFACE 经 _safe_iface 校验、ssh_port 是 int、
    # bark IP 经 ipaddress 校验才进参数；不再拼 shell 字符串）。
    cmds = [
        ["iptables", "-F", "TRAFFIC_GUARD"],
        ["iptables", "-A", "TRAFFIC_GUARD", "-o", "lo", "-j", "ACCEPT"],
        ["iptables", "-A", "TRAFFIC_GUARD", "-m", "conntrack",
         "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT"],
        ["iptables", "-A", "TRAFFIC_GUARD", "-p", "tcp",
         "--sport", str(ssh_port), "-j", "ACCEPT"],
        ["iptables", "-A", "TRAFFIC_GUARD", "-d", "10.0.0.0/8",
         "-j", "ACCEPT"],
        ["iptables", "-A", "TRAFFIC_GUARD", "-d", "172.16.0.0/12",
         "-j", "ACCEPT"],
        ["iptables", "-A", "TRAFFIC_GUARD", "-d", "192.168.0.0/16",
         "-j", "ACCEPT"],
    ]
    if bark_v4:
        cmds.append(["iptables", "-A", "TRAFFIC_GUARD", "-d", bark_v4,
                     "-p", "tcp", "--dport", "443", "-j", "ACCEPT"])
    cmds.append(["iptables", "-A", "TRAFFIC_GUARD", "-o", IFACE, "-j", "DROP"])
    for c in cmds:
        run_cmd_argv(c)
    cmds6 = [
        ["ip6tables", "-F", "TRAFFIC_GUARD"],
        ["ip6tables", "-A", "TRAFFIC_GUARD", "-o", "lo", "-j", "ACCEPT"],
        ["ip6tables", "-A", "TRAFFIC_GUARD", "-m", "conntrack",
         "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT"],
        ["ip6tables", "-A", "TRAFFIC_GUARD", "-p", "tcp",
         "--sport", str(ssh_port), "-j", "ACCEPT"],
        ["ip6tables", "-A", "TRAFFIC_GUARD", "-d", "fc00::/7",
         "-j", "ACCEPT"],
        ["ip6tables", "-A", "TRAFFIC_GUARD", "-d", "fe80::/10",
         "-j", "ACCEPT"],
    ]
    if bark_v6:
        cmds6.append(["ip6tables", "-A", "TRAFFIC_GUARD", "-d", bark_v6,
                      "-p", "tcp", "--dport", "443", "-j", "ACCEPT"])
    cmds6.append(["ip6tables", "-A", "TRAFFIC_GUARD", "-o", IFACE,
                  "-j", "DROP"])
    for c in cmds6:
        run_cmd_argv(c)
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(CIRCUIT_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"reason": reason, "iface": IFACE,
                       "time": datetime.now().isoformat()}, f)
    except OSError:
        pass
    log_msg("熔断生效：外网出站已切断（v4+v6），自定义 SSH 端口保持正常。")
    return True


def reset_circuit_breaker():
    run_cmd_argv(["iptables", "-F", "TRAFFIC_GUARD"])
    run_cmd_argv(["iptables", "-A", "TRAFFIC_GUARD", "-j", "RETURN"])
    run_cmd_argv(["ip6tables", "-F", "TRAFFIC_GUARD"])
    run_cmd_argv(["ip6tables", "-A", "TRAFFIC_GUARD", "-j", "RETURN"])
    try:
        os.unlink(CIRCUIT_STATE_FILE)
    except OSError:
        pass
    log_msg("已解除 iptables/ip6tables 熔断。")


# ==================== 模式 1：限速不断网（tc 限流） ====================

def is_rate_limited() -> bool:
    rc, out, _ = run_cmd_argv(["tc", "qdisc", "show", "dev", IFACE])
    return rc == 0 and "tbf" in out


def _safe_rate_limit():
    """RATE_LIMIT 只允许数字 + kbit/mbit/gbit（被改坏时回落 1600kbit，
    防止速率值里的意外字符进 tc 参数）。"""
    import re
    if isinstance(RATE_LIMIT, str) and re.fullmatch(
            r"[0-9]+(kbit|mbit|gbit)", RATE_LIMIT):
        return RATE_LIMIT
    return "1600kbit"


def apply_rate_limit(reason: str):
    """限速模式：把出站网速降到 RATE_LIMIT，SSH 与服务都不掉线"""
    ip_info, geo_result = get_ip_and_geo()
    log_msg(f"触发流量限速！网卡: {IFACE}，IP: {ip_info}，原因: {reason}")
    run_cmd_argv(["tc", "qdisc", "del", "dev", IFACE, "root"])
    rc, _, err = run_cmd_argv(
        ["tc", "qdisc", "add", "dev", IFACE, "root", "tbf",
         "rate", _safe_rate_limit(), "burst", "32kbit", "latency", "400ms"])
    if rc != 0:
        log_msg(f"tc 限速失败: {err}")
        return
    rx_gb, tx_gb = get_monthly_rx_tx_gb()
    body = (f"IP: {ip_info} ({geo_result})\n"
            f"当月入站: {rx_gb:.2f} GiB / 当月出站: {tx_gb:.2f} GiB\n"
            f"状态: 已限速至 {RATE_LIMIT}，不断网，SSH 正常\n"
            f"恢复命令: tc qdisc del dev {IFACE} root")
    send_bark_notification("VPS 流量超限已限速", body, sound="alarm")
    log_msg(f"限速生效：出站已降到 {RATE_LIMIT}，不断网。")


def reset_rate_limit():
    run_cmd_argv(["tc", "qdisc", "del", "dev", IFACE, "root"])
    log_msg("已解除 tc 限速。")


# ==================== 主检查逻辑 ====================

def check_traffic():
    # 启动时先明确要求 iptables（L5）：缺失时写清告警并记日志，见
    # warn_if_no_iptables；v4 链不可用时不触发 trip（trip 里也会拒绝，
    # 但这里先拦，避免每 10 分钟重复记“已超限”却无动作；v6 链失败不拦，
    # v4 照常熔断）。
    warn_if_no_iptables()
    chain_ok = ensure_chain()
    ensure_chain6()
    monthly_tx_bytes = get_monthly_tx_bytes()
    monthly_tx_gb = monthly_tx_bytes / (1024 ** 3)
    state = {}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                state = json.load(f)
        except Exception:
            pass
    current_month_str = datetime.now().strftime("%Y-%m")
    if state.get("last_month") != current_month_str:
        state = {"last_month": current_month_str, "notified_stages": []}
    notified_stages = state.get("notified_stages", [])

    if monthly_tx_gb >= MONTHLY_LIMIT_GB:
        if OVER_LIMIT_MODE == 0:
            if not chain_ok:
                log_msg("流量已超限，但 iptables 链不可用，无法熔断；"
                        "请装 iptables 后再试（或改限速模式）。")
            elif not is_circuit_broken() and not is_circuit_broken_v6():
                trip_circuit_breaker(
                    f"当月累计出站已达 {monthly_tx_gb:.2f} GB（硬顶阈值 {MONTHLY_LIMIT_GB} GB）")
        else:
            if not is_rate_limited():
                apply_rate_limit(
                    f"当月累计出站已达 {monthly_tx_gb:.2f} GB（硬顶阈值 {MONTHLY_LIMIT_GB} GB）")

    for limit_val, title_text, sound_type in STAGES:
        if monthly_tx_gb >= limit_val and limit_val not in notified_stages:
            ip_info, geo_result = get_ip_and_geo()
            log_msg(f"流量预警：IP {ip_info} 月出站已达 {monthly_tx_gb:.2f} GB (触发 {limit_val}GB 阶梯)")
            rx_gb, _ = get_monthly_rx_tx_gb()
            body_msg = (f"IP: {ip_info} ({geo_result})\n"
                        f"当月入站: {rx_gb:.2f} GiB / 当月出站: {monthly_tx_gb:.2f} GiB")
            send_bark_notification(f"VPS {title_text}", body_msg, sound=sound_type)
            notified_stages.append(limit_val)
            break

    state["notified_stages"] = notified_stages
    state["monthly_tx_gb"] = round(monthly_tx_gb, 3)
    state["vnstat_ok"] = VNSTAT_HEALTH["ok"]
    state["vnstat_detail"] = VNSTAT_HEALTH["detail"]
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def show_status():
    ip_info, geo_result = get_ip_and_geo()
    mode_name = "阻断断网 (iptables 熔断)" if OVER_LIMIT_MODE == 0 else f"限速不断网 (tc {RATE_LIMIT})"
    print("=== 流量看门狗状态 ===")
    print(f"公网 IP 地址: {ip_info} ({geo_result})")
    print(f"当前识别网卡: {IFACE}")
    print(f"当前统计出站流量: {get_monthly_tx_bytes() / (1024**3):.3f} GB")
    print(f"月流量硬顶: {MONTHLY_LIMIT_GB} GB")
    print(f"超限处理模式: {mode_name}")
    print(f"熔断后端: {firewall_backend() or '无（iptables 未安装，熔断不可用）'}")
    print(f"熔断器状态: {'已熔断断网' if is_circuit_broken() else '未熔断'}")
    print(f"IPv6 熔断状态: {'已熔断断网' if is_circuit_broken_v6() else '未熔断'}")
    print(f"数据源健康: {'正常' if VNSTAT_HEALTH['ok'] else '异常（' + VNSTAT_HEALTH['detail'] + '）'}")
    print(f"限速状态: {'已限速 ' + RATE_LIMIT if is_rate_limited() else '未限速'}")


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "check"
    if action == "status":
        show_status()
    elif action == "test":
        warn_if_no_iptables()
        print("正在获取 IP 与地理位置并发送测试推送...")
        ip_info, geo_result = get_ip_and_geo()
        current_flow = get_monthly_tx_bytes() / (1024**3)
        mode_name = "阻断断网" if OVER_LIMIT_MODE == 0 else "限速不断网"
        status_str = "已熔断断网" if is_circuit_broken() else (
            "已限速" if is_rate_limited() else "正常畅通")
        rx_gb, _ = get_monthly_rx_tx_gb()
        body_msg = (f"IP: {ip_info} ({geo_result})\n"
                    f"当月入站: {rx_gb:.2f} GiB / 当月出站: {current_flow:.2f} GiB\n"
                    f"超限模式: {mode_name}\n状态: {status_str}")
        send_bark_notification("VPS 流量卫士运行状态", body_msg, sound="glass")
        print("测试通知已成功发送至手机！")
    elif action == "trip":
        if OVER_LIMIT_MODE == 0:
            trip_circuit_breaker("管理员命令行手动触发测试")
            print("已成功模拟触发熔断！")
        else:
            apply_rate_limit("管理员命令行手动触发测试")
            print("已成功模拟触发限速！")
    elif action == "reset":
        reset_circuit_breaker()
        reset_rate_limit()
        print("已解除熔断与限速状态。")
    else:
        check_traffic()
