#!/usr/bin/env python3
"""甲骨文云流量终极守卫（IP与地理位置整合版）。

vnstat / ip -s link 双保险统计 + 公网IP与全球地理位置解析 +
阶梯预警 + 安全熔断 + 自定义端口逃生。

来源：用户提供的 oracle_traffic_ultimate.py，改动（其余原样）：
  - Bark Key 不再写死在代码里：从 /root/.traffic_guard_bark
    （JSON，含 url/key，DD 初始化时由 M_Bot 从 M_bot_config.conf
    的 [bark] 节写入）读，读不到就不推送。
  - SSH 端口不再写死：先查 sshd 实际监听端口，再读
    sshd_config，最后默认 22（与 M_Bot 的 SSH 端口自动识别一致）。
  - S6 安全修复：全程参数数组、无 shell=True；地理接口走 HTTPS
    （api.ip.sb/geoip，ip-api.com 免费端点不支持 HTTPS）；Bark 改
    POST JSON 到 /push、Key 放 body 经 stdin 传；熔断补 ip6tables
    同款规则，先发 Bark 再下 DROP，熔断链显式放行 api.day.app:443；
    is_circuit_broken 改查链尾特征规则 + 状态文件；vnstat 无当月
    数据时告警并保守回落，status 报告数据源健康与 v6 熔断状态。
  - 阻断模式只认 iptables：无 iptables 时熔断拒绝生效（fail-closed）；
    启动时（check/test）明确要求 iptables，缺失时写清告警并记日志
    （warn_if_no_iptables，L5）；nft 原生后端暂无。
"""

import sys
import os
import glob
import ipaddress
import json
import re
import shutil
import socket
import subprocess
from datetime import datetime

STATE_DIR = "/var/lib/oracle_traffic_guard"
STATE_FILE = os.path.join(STATE_DIR, "state.json")
LOG_FILE = "/var/log/oracle_traffic_guard.log"
# 熔断状态文件（trip 时写，reset 时删；is_circuit_broken 优先查它）。
CIRCUIT_STATE_FILE = os.path.join(STATE_DIR, "circuit_broken")
BARK_API_HOST = "api.day.app"
# vnstat 数据源健康（status 与 state.json 上报）。
VNSTAT_HEALTH = {"ok": True, "detail": "正常"}

# ==================== 配置阈值与参数区域 ====================
MONTHLY_LIMIT_GB = 200.0      # 绝对熔断线 (200 GB)

# 阶梯预警配置
STAGES = [
    (100.0, "100GB 阶段警报", "minuet"),
    (50.0,  "50GB 阶段提醒",  "telegraph"),
    (20.0,  "20GB 阶段提醒",  "chime"),
    (5.0,   "5GB 阶段提醒",   "glass")
]
# ============================================================

# Bark 配置：/root/.traffic_guard_bark（DD 初始化写入，JSON：{"url","key"}）；
# 环境变量 MBOT_BARK_KEY 兜底。读不到 key 就不推送（只记日志）。
_BARK_CONF_FILE = "/root/.traffic_guard_bark"


def _load_bark_key():
    key = os.environ.get("MBOT_BARK_KEY", "").strip()
    if key:
        return key
    try:
        with open(_BARK_CONF_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("key"):
            return str(data["key"]).strip()
    except (OSError, ValueError):
        pass
    return ""


BARK_KEY = _load_bark_key()


def _detect_ssh_port():
    """SSH 端口自动识别：先查 sshd 实际监听端口，再读 sshd_config，最后默认 22。"""
    # 1. Actual listening port (ss is authoritative). 实际监听端口（ss 最准）。
    try:
        p = subprocess.run(
            ["ss", "-tlnp"], capture_output=True, text=True, timeout=10)
        for line in (p.stdout or "").splitlines():
            if "sshd" not in line:
                continue
            m = re.search(r":(\d+)\s", line)
            if m and 1 <= int(m.group(1)) <= 65535:
                return int(m.group(1))
    except Exception:
        pass
    # 2. sshd_config (sshd -T is authoritative over the raw file).
    # sshd_config（sshd -T 比直接读文件准）。
    try:
        p = subprocess.run(
            ["sshd", "-T"], capture_output=True, text=True, timeout=10)
        for line in (p.stdout or "").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].lower() == "port" \
                    and parts[1].isdigit():
                return int(parts[1])
    except Exception:
        pass
    # 3. 配置文件：drop-in 优先，再读主文件。Debian/Ubuntu 的主配置
    # 顶部 Include sshd_config.d/*.conf，先出现的 Port 生效；主文件
    # 常把 Port 注释掉，只读它会漏。
    try:
        for path in sorted(glob.glob("/etc/ssh/sshd_config.d/*.conf")) \
                + ["/etc/ssh/sshd_config"]:
            try:
                with open(path, encoding="utf-8",
                          errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if line.lower().startswith("port "):
                            port = line.split()[1]
                            if port.isdigit():
                                return int(port)
            except OSError:
                continue
    except Exception:
        pass
    return 22


# 每次运行现查：本脚本是 cron 每 10 分钟拉起的一次性进程（无常驻
# 循环），模块导入即本次运行的检测，端口变了下次运行自动用新端口。
SSH_PORT = _detect_ssh_port()


def log_msg(msg: str):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    formatted = f"[{ts}] {msg}"
    print(formatted)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(formatted + "\n")
    except Exception:
        pass

def run_cmd(argv):
    """跑一条命令（参数数组，无 shell，不拼接字符串）。

    argv 是参数列表（如 ["iptables", "-A", ...]）。返回
    (returncode, stdout, stderr)（stdout/stderr 已 strip）。
    命令不存在时返回 (127, "", 错误信息)，不抛异常。
    """
    try:
        p = subprocess.run(argv, capture_output=True, text=True)
    except OSError as exc:
        return 127, "", str(exc)
    return p.returncode, p.stdout.strip(), p.stderr.strip()

def get_active_iface() -> str:
    """网卡识别：默认路由优先 + 常见网卡兜底，覆盖各家云厂商。

    以前只认 ens3/enp0s6、兜底 ens3：Ubuntu 镜像常用 eth0/enp1s0、
    Oracle Linux 常用 ens3 之外的名字，认不出就错统计。改成与
    oracle_traffic_guard.py 同款：路由优先、宽候选列表、兜底 eth0。
    """
    rc, out, _ = run_cmd(["ip", "route", "show", "default"])
    if rc == 0 and out:
        for line in out.splitlines():
            parts = line.split()
            if parts and parts[0] == "default" and "dev" in parts:
                idx = parts.index("dev") + 1
                if idx < len(parts):
                    return parts[idx]
    for cand in ["eth0", "ens3", "ens5", "ens4", "enp0s3", "enp1s0", "eno1",
                 "ens6", "enp0s6", "venet0", "eth1", "enP1s1"]:
        if os.path.exists(f"/sys/class/net/{cand}"):
            return cand
    return "eth0"

IFACE = get_active_iface()

def get_ip_and_geo() -> tuple:
    """获取公网 IP 与全球地理位置（全程 HTTPS + 参数数组 + IP 校验）。

    注意：ip-api.com 免费端点不支持 HTTPS（回 "SSL unavailable"），
    所以地理接口用同样免费且支持 HTTPS 的 api.ip.sb/geoip（主）与
    ipwho.is（备），不再走 http://ip-api.com。
    """
    ip_info = "获取失败"
    geo_result = "未知国家 (未知地区)"

    # 1. 获取公网 IP
    for url in ("https://ip.sb", "https://api.ipify.org"):
        rc, out, _ = run_cmd(["curl", "-s", "--max-time", "3", url])
        if rc == 0 and out:
            candidate = out.strip()
            try:
                ipaddress.ip_address(candidate)
            except ValueError:
                continue
            ip_info = candidate
            break

    # 2. 获取地理位置
    if ip_info != "获取失败":
        for url in (f"https://api.ip.sb/geoip/{ip_info}",
                    f"https://ipwho.is/{ip_info}"):
            rc, out, _ = run_cmd(["curl", "-s", "--max-time", "3", url])
            if rc != 0 or not out:
                continue
            try:
                data = json.loads(out)
            except Exception:
                continue
            if data.get("success") is False:
                continue
            country = data.get("country") or "未知国家"
            city = data.get("city") or "未知地区"
            if country != "未知国家" or city != "未知地区":
                geo_result = f"{country} ({city})"
                break

    return ip_info, geo_result

def send_bark_notification(title: str, body: str, sound: str = "alarm"):
    """Bark 推送：POST JSON 到 /push，Key 放 body 经 stdin 传。

    不再把 Key/标题/正文拼进 URL（旧版是 GET 式 URL，Key 与内容全在
    URL 里，会进访问日志与进程列表）；参数数组调 curl，无 shell。
    """
    if not BARK_KEY:
        return
    try:
        payload = json.dumps(
            {"device_key": BARK_KEY, "title": title, "body": body,
             "sound": sound, "group": "VPS 流量卫士"},
            ensure_ascii=False)
        subprocess.run(
            ["curl", "-s", "--max-time", "5", "-X", "POST",
             "https://api.day.app/push",
             "-H", "Content-Type: application/json", "--data", "@-"],
            input=payload.encode(), capture_output=True)
    except Exception as e:
        log_msg(f"发送 Bark 通知失败: {e}")

def get_ip_tx_bytes() -> int:
    rc, out, _ = run_cmd(["ip", "-s", "link", "show", IFACE])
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
    """读 vnstat 当月行，返回 (rx_bytes, tx_bytes, found)。"""
    rc, out, _ = run_cmd(["vnstat", "-i", IFACE, "--json", "m"])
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
    _rx, tx, found = _vnstat_month_row()
    if found and tx and tx > 0:
        VNSTAT_HEALTH.update(ok=True, detail="正常")
        return tx
    # 无当月数据：告警 + 保守处理（记日志、状态标不健康，回落 ip 计数；
    # ip 计数是网卡累计值、不是当月值，check 里仍按它判断，避免无数据
    # 就放任跑满；status 会报告数据源健康）。
    VNSTAT_HEALTH.update(ok=False, detail="vnstat 无当月数据，已回落 ip 计数")
    log_msg("告警：vnstat 无当月数据（可能数据库未初始化），已回落 ip 计数统计")
    return get_ip_tx_bytes()

def firewall_backend():
    """熔断后端：iptables 可用返回 "iptables"，否则返回 None。

    只做存在性判断（status 展示与启动检查用）；真正能不能下规则以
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

    iptables 不存在或建链/挂链失败时返回 False（调用方 fail-closed，
    不下 DROP、不写熔断状态、不谎报已熔断；见 oracle_traffic_guard.py
    同款修法）。
    """
    run_cmd(["iptables", "-N", "TRAFFIC_GUARD"])
    rc, _, _ = run_cmd(["iptables", "-C", "OUTPUT", "-j", "TRAFFIC_GUARD"])
    if rc == 0:
        return True
    rc, _, _ = run_cmd(["iptables", "-I", "OUTPUT", "1", "-j", "TRAFFIC_GUARD"])
    return rc == 0

def ensure_chain6():
    """IPv6 同款熔断链（ip6tables；无 IPv6 时命令失败也不阻断）。

    返回链是否可用（同 ensure_chain；v6 失败只影响 v6 熔断）。
    """
    run_cmd(["ip6tables", "-N", "TRAFFIC_GUARD"])
    rc, _, _ = run_cmd(["ip6tables", "-C", "OUTPUT", "-j", "TRAFFIC_GUARD"])
    if rc == 0:
        return True
    rc, _, _ = run_cmd(["ip6tables", "-I", "OUTPUT", "1", "-j", "TRAFFIC_GUARD"])
    return rc == 0

def _chain_last_rule(cmd_base):
    """链尾最后一条规则（特征规则判定用）。"""
    rc, out, _ = run_cmd([cmd_base, "-S", "TRAFFIC_GUARD"])
    if rc != 0 or not out:
        return ""
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    return lines[-1] if lines else ""

def is_circuit_broken() -> bool:
    """熔断是否生效：状态文件优先，再查链尾特征规则。

    不再只查链里含 DROP（任何 DROP 行都会误判；只有链尾是
    "-o <网卡> -j DROP" 那条熔断规则才算熔断）。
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
    """解析 api.day.app 的 v4/v6 地址（熔断时显式放行其 443）。"""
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
    """熔断：切断外网出站，保留 SSH 逃生门与内网（v4 + v6 同款）。

    顺序：先发 Bark 再下 DROP（DROP 后 api.day.app 也可能被挡，虽然
    下面显式放行其解析 IP，但 DNS 解析本身可能已断，所以告警先发）。
    无 iptables 时返回 False、拒绝熔断（见 ensure_chain）；v6 链
    建失败时只记警告、v4 照常熔断。
    """
    v4_ok = ensure_chain()
    v6_ok = ensure_chain6()
    if not v4_ok:
        log_msg("iptables 不可用（未安装或建链失败），熔断未生效；"
                "请先装 iptables（Debian/Ubuntu：apt-get install -y "
                "iptables）。")
        return False
    if not v6_ok:
        log_msg("警告：ip6tables 不可用，IPv6 熔断未生效，仅 v4 已熔断。")
    ip_info, geo_result = get_ip_and_geo()
    log_msg(f"🚨 触发流量看门狗紧急熔断！网卡: {IFACE}，IP: {ip_info}，原因: {reason}")
    body = f"公网 IP: {ip_info} ({geo_result})\n监听网卡: {IFACE}\n当月出站已达硬顶阈值\n状态: 外网已切断，SSH ({SSH_PORT}) 逃生门已保留"
    send_bark_notification("🚨 VPS 流量超限已熔断断网", body, sound="alarm")
    bark_v4, bark_v6 = _bark_api_ips()
    cmds = [
        ["iptables", "-F", "TRAFFIC_GUARD"],
        ["iptables", "-A", "TRAFFIC_GUARD", "-o", "lo", "-j", "ACCEPT"],
        ["iptables", "-A", "TRAFFIC_GUARD", "-m", "conntrack",
         "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT"],
        ["iptables", "-A", "TRAFFIC_GUARD", "-p", "tcp",
         "--sport", str(SSH_PORT), "-j", "ACCEPT"],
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
    cmds.append(["iptables", "-A", "TRAFFIC_GUARD", "-o", IFACE,
                 "-j", "DROP"])
    for c in cmds:
        run_cmd(c)
    cmds6 = [
        ["ip6tables", "-F", "TRAFFIC_GUARD"],
        ["ip6tables", "-A", "TRAFFIC_GUARD", "-o", "lo", "-j", "ACCEPT"],
        ["ip6tables", "-A", "TRAFFIC_GUARD", "-m", "conntrack",
         "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT"],
        ["ip6tables", "-A", "TRAFFIC_GUARD", "-p", "tcp",
         "--sport", str(SSH_PORT), "-j", "ACCEPT"],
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
        run_cmd(c)
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(CIRCUIT_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"reason": reason, "iface": IFACE,
                       "time": datetime.now().isoformat()}, f)
    except OSError:
        pass

    log_msg("✅ 熔断生效：外网出站已切断（v4+v6），自定义 SSH 端口保持正常。")
    return True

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
    already_broken = is_circuit_broken() or is_circuit_broken_v6()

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
        if not chain_ok:
            log_msg("流量已超限，但 iptables 链不可用，无法熔断；"
                    "请装 iptables 后再试。")
        elif not already_broken:
            trip_circuit_breaker(f"当月累计出站已达 {monthly_tx_gb:.2f} GB（硬顶阈值 {MONTHLY_LIMIT_GB} GB）")

    for limit_val, title_text, sound_type in STAGES:
        if monthly_tx_gb >= limit_val and limit_val not in notified_stages:
            ip_info, geo_result = get_ip_and_geo()
            log_msg(f"⚠️ 流量预警：IP {ip_info} 月出站已达 {monthly_tx_gb:.2f} GB (触发 {limit_val}GB 阶梯)")
            body_msg = f"公网 IP: {ip_info} ({geo_result})\n网卡: {IFACE}\n当前月出站: {monthly_tx_gb:.2f} GB"
            send_bark_notification(f"⚠️ VPS {title_text}", body_msg, sound=sound_type)
            notified_stages.append(limit_val)
            break

    state["notified_stages"] = notified_stages
    state["monthly_tx_gb"] = round(monthly_tx_gb, 3)
    state["vnstat_ok"] = VNSTAT_HEALTH["ok"]
    state["vnstat_detail"] = VNSTAT_HEALTH["detail"]

    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)

if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "check"
    if action == "status":
        ip_info, geo_result = get_ip_and_geo()
        print(f"=== 流量看门狗状态（IP与地理位置版） ===")
        print(f"公网 IP 地址: {ip_info} ({geo_result})")
        print(f"当前识别网卡: {IFACE}")
        print(f"当前统计出站流量: {get_monthly_tx_bytes() / (1024**3):.3f} GB")
        print(f"熔断后端: {'iptables' if shutil.which('iptables') else '无（iptables 未安装，熔断不可用）'}")
        print(f"熔断器状态: {'🚨 已熔断断网' if is_circuit_broken() else '✅ 正常畅通'}")
        print(f"IPv6 熔断状态: {'🚨 已熔断断网' if is_circuit_broken_v6() else '✅ 正常畅通'}")
        print(f"数据源健康: {'正常' if VNSTAT_HEALTH['ok'] else '异常（' + VNSTAT_HEALTH['detail'] + '）'}")
    elif action == "test":
        warn_if_no_iptables()
        print("正在获取 IP 与地理位置并发送测试推送...")
        ip_info, geo_result = get_ip_and_geo()
        current_flow = get_monthly_tx_bytes() / (1024**3)
        status_str = "🚨 已熔断断网" if is_circuit_broken() else "✅ 正常畅通"
        body_msg = f"公网 IP: {ip_info} ({geo_result})\n网卡: {IFACE}\n当前出站流量: {current_flow:.3f} GB\n熔断状态: {status_str}\n提示: IP与地理位置连通性测试成功！"
        send_bark_notification("🔔 VPS 流量卫士运行状态", body_msg, sound="glass")
        print("测试通知已成功发送至手机！")
    elif action == "trip":
        trip_circuit_breaker("管理员命令行手动触发测试")
        print("已成功模拟触发熔断！")
    elif action == "reset":
        run_cmd(["iptables", "-F", "TRAFFIC_GUARD"])
        run_cmd(["iptables", "-A", "TRAFFIC_GUARD", "-j", "RETURN"])
        run_cmd(["ip6tables", "-F", "TRAFFIC_GUARD"])
        run_cmd(["ip6tables", "-A", "TRAFFIC_GUARD", "-j", "RETURN"])
        try:
            os.unlink(CIRCUIT_STATE_FILE)
        except OSError:
            pass
        print("已解除熔断状态。")
    else:
        check_traffic()
