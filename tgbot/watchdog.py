#!/usr/bin/env python3
"""流量看门狗（用户自己的 oracle_traffic_guard.py）的安装/关闭/状态。

与 v1.7.2 的机器人内置守护是两回事：内置那套用户明确说不用
（2026-11-24 定：守护用他自己的脚本，不要机器人内置的），这里装的是
他自己的脚本（scripts/oracle_traffic_guard.py，vnstat 双统计 + 阶梯预警
+ 熔断/限速二选一），只负责装上去、配好 Bark、挂 cron、开关状态。

本模块只生成命令与解析输出，不直接连 SSH：执行方由调用方注入
（runner 协议见 _Runner；生产用 tgbot.handlers_client 的
run_remote_command / put_remote_file，测试用假 runner）。

安装流程（enable）：
  1. probe：脚本已是新版 + cron 在跑 → 已开启，直接返回。
  2. 旧版脚本在（无自动识别端口）：从旧文件里提取 Bark Key 写到
     配置文件（保留主机原有的 Key，不用机器人那套覆盖），再换新脚本。
  3. 全新安装：用机器人 Bark 配置（bark.json）写配置文件；机器人没配
     Bark 时报错，让用户先去菜单 43 配好。
  4. 确保 vnstat/python3/curl（复用 v1.16.0 的 guard_ensure_vnstat_command）。
  5. SFTP 上传模板脚本，chmod +x；加 cron（去重）；跑 test 发测试推送。

关闭流程（disable）：摘 cron + 跑 reset（解除熔断与限速），脚本文件保留。

公开版与本地的区别：模板脚本本身不写死 SSH 端口（运行时自动识别）
也不含任何 Key（Bark 配置走目标机上的 /root/.traffic_guard_bark，
600 权限）；安装时用的 Key 来自机器人 Bark 配置或主机旧脚本，不进仓库。
"""

import os
import re
from urllib.parse import urlparse

WATCHDOG_SCRIPT_PATH = "/usr/local/bin/oracle_traffic_guard.py"
WATCHDOG_CONFIG_PATH = "/root/.traffic_guard_bark"
WATCHDOG_CRON_LINE = (
    "*/10 * * * * /usr/bin/python3 /usr/local/bin/oracle_traffic_guard.py check"
)
SECURITY_SCRIPT_PATH = "/usr/local/bin/vps_security_guard.sh"
SELFHEAL_SCRIPT_PATH = "/usr/local/bin/mbot_guard_selfheal.sh"
BARK_ENC_KEY_PATH = "/root/.bark_enc_key"
WATCHDOG_DISABLED_MARKER = "/root/.mbot_watchdog_disabled"
GUARD_HASHES_PATH = "/usr/local/lib/mbot-guard-backup/hashes.sha256"
# Signature string of the new template: probe uses it to tell whether the installed script is the auto-detect-port version. 新版模板的特征串：probe 靠它判断已装脚本是不是自动识别端口版。
WATCHDOG_AUTO_MARKER = "detect_ssh_port"

_SCRIPTS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
TEMPLATE_PATH = os.path.join(_SCRIPTS_DIR, "oracle_traffic_guard.py")
SECURITY_TEMPLATE_PATH = os.path.join(_SCRIPTS_DIR, "vps_security_guard.sh")
SELFHEAL_TEMPLATE_PATH = os.path.join(
    _SCRIPTS_DIR, "mbot_guard_selfheal.sh")


class WatchdogError(Exception):
    """看门狗安装/操作失败（消息可直接展示给用户）。"""


def load_template(path=None):
    """读模板脚本内容；文件缺失时抛 WatchdogError。"""
    path = path or TEMPLATE_PATH
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError as exc:
        raise WatchdogError(f"看门狗模板脚本缺失：{path}") from exc


def parse_bark_url(url):
    """把 Bark 推送地址拆成 (server, device_key)。

    url 形如 https://api.day.app/<device-key>/（官方）或自建地址；
    解析不出时返回 (None, None)。
    """
    if not url:
        return None, None
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None, None
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None, None
    server = f"{parsed.scheme}://{parsed.netloc}"
    device_key = parsed.path.strip("/").split("/")[0] if parsed.path.strip("/") else ""
    if not device_key:
        return None, None
    return server, device_key


def bark_settings_for_install(bark_cfg):
    """从机器人 Bark 配置取出安装用的 (server, device_key, enc_key)。

    bark_cfg 是 tgbot.bark.load_bark_config() 的返回；未配齐返回 None。
    """
    cfg = bark_cfg or {}
    server, device_key = parse_bark_url(cfg.get("url") or "")
    enc_key = cfg.get("key") or ""
    if not server or not device_key or len(enc_key) != 32:
        return None
    return server, device_key, enc_key


def render_bark_config(server, device_key, enc_key):
    """生成目标机上的 Bark 配置文件内容（KEY=value 行）。"""
    return (f"BARK_SERVER={server}\n"
            f"BARK_KEY={device_key}\n"
            f"BARK_ENC_KEY={enc_key}\n")


def probe_command():
    """一台机器上查门狗状态的 shell 命令（单条，输出 KEY=value 行）。

    除脚本/cron 外还查防篡改面：systemd timer 是否 enabled+active、
    安全守护脚本与 cron/timer、自愈脚本、三份脚本哈希与安装基线哈希、
    用户主动关闭标记。面板巡检靠这些字段发现 cron/timer 被删、脚本
    被改（哈希与基线不一致）。
    """
    def _sha(path, key):
        return (f"echo {key}=$(sha256sum {path} 2>/dev/null "
                f"| cut -d' ' -f1); ")
    def _base(name, key):
        return (f"echo {key}=$(awk '$2==\"{name}\"{{print $1; exit}}' "
                f"{GUARD_HASHES_PATH} 2>/dev/null); ")
    def _timer(unit, key):
        return (f"systemctl is-enabled --quiet {unit} 2>/dev/null "
                f"&& systemctl is-active --quiet {unit} 2>/dev/null "
                f"&& echo {key}=1 || echo {key}=0; ")
    return (
        f"[ -f {WATCHDOG_SCRIPT_PATH} ] && echo SCRIPT=1 || echo SCRIPT=0; "
        f"grep -q {WATCHDOG_AUTO_MARKER} {WATCHDOG_SCRIPT_PATH} 2>/dev/null "
        f"&& echo AUTO=1 || echo AUTO=0; "
        f"crontab -l 2>/dev/null | grep -q oracle_traffic_guard "
        f"&& echo CRON=1 || echo CRON=0; "
        f"[ -d /run/systemd/system ] && command -v systemctl >/dev/null "
        f"&& echo SYSTEMD=1 || echo SYSTEMD=0; "
        + _timer("mbot-traffic-guard.timer", "TIMER")
        + f"[ -f {WATCHDOG_DISABLED_MARKER} ] && echo DISABLED=1 "
          f"|| echo DISABLED=0; "
        f"[ -f {SECURITY_SCRIPT_PATH} ] && echo SECURITY=1 "
        f"|| echo SECURITY=0; "
        f"crontab -l 2>/dev/null | grep -q vps_security_guard "
        f"&& echo SECURITY_CRON=1 || echo SECURITY_CRON=0; "
        + _timer("mbot-security-guard.timer", "SECURITY_TIMER")
        + f"[ -f {SELFHEAL_SCRIPT_PATH} ] && echo SELFHEAL=1 "
          f"|| echo SELFHEAL=0; "
        + _sha(WATCHDOG_SCRIPT_PATH, "SHA")
        + _sha(SECURITY_SCRIPT_PATH, "SECURITY_SHA")
        + _sha(SELFHEAL_SCRIPT_PATH, "SELFHEAL_SHA")
        + _base("oracle_traffic_guard.py", "BASE_SHA")
        + _base("vps_security_guard.sh", "BASE_SECURITY_SHA")
        + _base("mbot_guard_selfheal.sh", "BASE_SELFHEAL_SHA")
        + f"grep -E '^OVER_LIMIT_MODE' {WATCHDOG_SCRIPT_PATH} 2>/dev/null "
          f"| head -n1 | sed 's/[^0-9]//g' | sed 's/^/MODE=/'; "
          f"iptables -L TRAFFIC_GUARD -n 2>/dev/null | grep -q DROP "
          f"&& echo TRIPPED=1 || echo TRIPPED=0; "
          f"tc qdisc show 2>/dev/null | grep -q tbf "
          f"&& echo LIMITED=1 || echo LIMITED=0; "
          # 存量网络审计：inet dhcp + inet6 static 组合会杀 dhcpcd、
          # 租约到期失联；双静态（无 dhcp 段）无租约不算冲突。
          f"grep -Eq '^[[:space:]]*iface[[:space:]]+[^[:space:]]+"
          f"[[:space:]]+inet[[:space:]]+dhcp' /etc/network/interfaces "
          f"2>/dev/null && echo NET_DHCP=1 || echo NET_DHCP=0; "
          f"grep -Eq '^[[:space:]]*iface[[:space:]]+[^[:space:]]+"
          f"[[:space:]]+inet6[[:space:]]+static' /etc/network/interfaces "
          f"2>/dev/null && echo NET_INET6_STATIC=1 "
          f"|| echo NET_INET6_STATIC=0; "
          f"systemctl is-failed --quiet networking 2>/dev/null "
          f"&& echo NET_NETWORKING_FAILED=1 "
          f"|| echo NET_NETWORKING_FAILED=0; "
          f"pgrep -x dhcpcd >/dev/null 2>&1 && echo NET_DHCPCD=1 "
          f"|| echo NET_DHCPCD=0; "
          f"crontab -l 2>/dev/null | grep -q oracle_traffic_ultimate "
          f"&& echo OLD_ULTIMATE_CRON=1 || echo OLD_ULTIMATE_CRON=0; "
          # 单机阈值与本月用量：设置页每台实例状态与详情同源显示。
          f"grep -E '^MONTHLY_LIMIT_GB' {WATCHDOG_SCRIPT_PATH} 2>/dev/null "
          f"| head -n1 | sed 's/[^0-9.]//g' | sed 's/^/LIMIT_GB=/'; "
          'IF=$(ip route show default 2>/dev/null | awk "{print $5; exit}"); '
          'vnstat -i "$IF" --json m 2>/dev/null | python3 -c '
          "\'import json,sys,datetime; "
          'd=json.load(sys.stdin); m=d["interfaces"][0]["traffic"]["month"]; '
          "n=datetime.datetime.now(datetime.timezone.utc); "
          'e=next((x for x in m if x.get("date",{}).get("year")==n.year '
          'and x.get("date",{}).get("month")==n.month), m[-1] if m else {}); '
          'print("USED_GB=%.2f" % (float(e.get("tx",0))/1073741824))\' '
          "2>/dev/null || echo USED_GB="
    )


def parse_probe_output(text):
    """解析 probe_command 的输出，返回状态 dict。

    enabled：脚本在且 cron/timer 任一触发在、且无用户关闭标记。
    degraded：只剩一条触发（另一条被删/禁用）或 systemd 不可用降级。
    integrity_ok：三份脚本哈希都与安装基线一致（基线缺失为 False）。
    tampered：任一脚本哈希与基线不一致（疑似被改）。
    healthy：双触发齐全（或 systemd 不可用时 cron 齐全）+ 完整性正常，
    面板巡检与安装幂等判断用它。
    """
    status = {
        "installed": False, "auto": False, "enabled": False,
        "mode": None, "tripped": False, "limited": False,
        "cron": False, "timer": False, "systemd_available": False,
        "disabled": False, "security_installed": False,
        "security_cron": False, "security_timer": False,
        "selfheal_installed": False, "integrity_ok": False,
        "tampered": False, "degraded": False, "healthy": False,
        "sha256": "", "security_sha256": "", "selfheal_sha256": "",
        "network_conflict": False, "old_ultimate_cron": False,
        "threshold_gb": None, "used_gb": None,
    }
    if not text:
        return status
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if "=" in line:
            key, _, val = line.partition("=")
            values[key.strip()] = val.strip()
    def _flag(key):
        return values.get(key) == "1"
    status["installed"] = _flag("SCRIPT")
    status["auto"] = _flag("AUTO")
    status["cron"] = _flag("CRON")
    status["timer"] = _flag("TIMER")
    status["systemd_available"] = _flag("SYSTEMD")
    status["disabled"] = _flag("DISABLED")
    status["security_installed"] = _flag("SECURITY")
    status["security_cron"] = _flag("SECURITY_CRON")
    status["security_timer"] = _flag("SECURITY_TIMER")
    status["selfheal_installed"] = _flag("SELFHEAL")
    status["enabled"] = (status["installed"] and not status["disabled"]
                         and (status["cron"] or status["timer"]))
    pairs = [("SHA", "BASE_SHA", "sha256"),
             ("SECURITY_SHA", "BASE_SECURITY_SHA", "security_sha256"),
             ("SELFHEAL_SHA", "BASE_SELFHEAL_SHA", "selfheal_sha256")]
    integrity = True
    for sha_key, base_key, field in pairs:
        sha = values.get(sha_key) or ""
        base = values.get(base_key) or ""
        status[field] = sha
        if not base or sha != base:
            integrity = False
        if base and sha != base:
            status["tampered"] = True
    status["integrity_ok"] = integrity
    dual_ok = status["cron"] and status["security_cron"] and (
        not status["systemd_available"]
        or (status["timer"] and status["security_timer"]))
    status["degraded"] = bool(
        status["enabled"] and (not dual_ok
                               or not status["systemd_available"]))
    status["healthy"] = bool(
        status["installed"] and status["auto"] and status["enabled"]
        and status["security_installed"] and status["selfheal_installed"]
        and dual_ok and integrity)
    status["old_ultimate_cron"] = _flag("OLD_ULTIMATE_CRON")
    # 冲突判定：dhcp+inet6 static 组合，或 networking failed 且
    # dhcpcd 不在（且有 dhcp 段）；双静态无 dhcp 段不误报。
    status["network_conflict"] = bool(
        _flag("NET_DHCP") and _flag("NET_INET6_STATIC")) or bool(
        _flag("NET_DHCP") and _flag("NET_NETWORKING_FAILED")
        and not _flag("NET_DHCPCD"))
    mode = values.get("MODE")
    status["mode"] = int(mode) if mode and mode.isdigit() else None
    for src, dst in (("LIMIT_GB", "threshold_gb"), ("USED_GB", "used_gb")):
        try:
            status[dst] = float(values[src]) if values.get(src) else None
        except ValueError:
            status[dst] = None
    status["tripped"] = _flag("TRIPPED")
    status["limited"] = _flag("LIMITED")
    return status


def guard_status_label(status, lang="zh", auto_state=None, auto_error=None):
    """看门狗状态一行文案（菜单 19、网页详情/卡片共用，中英双语）。

    auto_state/auto_error 是新建自动安装记录（installing/failed）：
    实时探针还没装上时优先显示自动安装中/失败真实原因，不只显示未知。
    """
    en = lang == "en"
    if auto_state == "installing" and not (status or {}).get("enabled"):
        return ("Watchdog: auto-installing…" if en
                else "看门狗：自动安装中…")
    if auto_state == "failed" and not (status or {}).get("enabled"):
        reason = (auto_error or "").strip()
        if en:
            return f"Watchdog: auto-install failed ({reason})" if reason \
                else "Watchdog: auto-install failed"
        return f"看门狗：自动安装失败（{reason}）" if reason \
            else "看门狗：自动安装失败"
    if not status:
        return ("Watchdog: unknown (SSH unreachable)" if en
                else "看门狗：未知（SSH 连不上）")
    if status.get("tampered"):
        return ("Watchdog: script tampered (hash mismatch), reinstall "
                "advised" if en else "看门狗：脚本被篡改（哈希不一致），请一键重装")
    if not status.get("installed"):
        return "Watchdog: not installed" if en else "看门狗：未安装"
    if status.get("tripped"):
        return ("Watchdog: circuit breaker tripped!" if en
                else "看门狗：已熔断断网！")
    if status.get("limited"):
        return "Watchdog: rate-limiting" if en else "看门狗：限速中"
    if status.get("disabled"):
        return ("Watchdog: disabled by user" if en
                else "看门狗：已关闭（用户主动关闭）")
    if not status.get("enabled"):
        return ("Watchdog: installed, not enabled" if en
                else "看门狗：已安装，未开启")
    mode = status.get("mode")
    if en:
        mode_text = ("block mode" if mode == 0 else
                     "rate-limit mode" if mode == 1 else "enabled")
        label = f"Watchdog: enabled ({mode_text})"
        if status.get("degraded"):
            label += ", degraded trigger (cron/timer incomplete)"
        return label
    mode_text = "阻断模式" if mode == 0 else (
        "限速模式" if mode == 1 else "已开启")
    label = f"看门狗：已开启（{mode_text}）"
    if status.get("degraded"):
        label += "，触发降级（cron/timer 不全）"
    return label


def extract_keys_command():
    """从旧脚本文件里提取 Bark Key 的 shell 命令（升级迁移用）。

    输出 BARK_KEY=... / BARK_ENC_KEY=... 两行（没有就是空值）。
    旧脚本把 Key 硬编码在文件里，换新脚本前必须先取出来写到
    配置文件，否则换完脚本推送就断了。
    """
    return (
        f"grep -E '^BARK_KEY' {WATCHDOG_SCRIPT_PATH} 2>/dev/null | head -n1; "
        f"grep -E '^BARK_ENC_KEY' {WATCHDOG_SCRIPT_PATH} 2>/dev/null | head -n1"
    )


_KEY_LINE_RE = re.compile(r"^BARK_(?:ENC_)?KEY\s*=\s*[\"']([^\"']+)[\"']")


def parse_extracted_keys(text):
    """解析 extract_keys_command 的输出，返回 (device_key, enc_key)。"""
    device_key, enc_key = "", ""
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("BARK_ENC_KEY"):
            match = _KEY_LINE_RE.match(line)
            if match:
                enc_key = match.group(1)
        elif line.startswith("BARK_KEY"):
            match = _KEY_LINE_RE.match(line)
            if match:
                device_key = match.group(1)
    # Placeholders do not count as a Key. 占位符不算 Key。
    if device_key in ("xxxxxxxxx", "xxxxxxxx"):
        device_key = ""
    if enc_key == "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx":
        enc_key = ""
    return device_key, enc_key


def add_cron_command():
    """加 cron（先删旧的 guard 行再加，不重复）。"""
    return (
        "(crontab -l 2>/dev/null | grep -v oracle_traffic_guard "
        "| grep -v oracle_traffic_ultimate; "
        f"echo '{WATCHDOG_CRON_LINE}') | crontab -"
    )


def remove_cron_command():
    """摘 cron（只删 guard 的行，其他任务不动）。"""
    return "(crontab -l 2>/dev/null | grep -v oracle_traffic_guard) | crontab -"


def _load_script_template(path, label):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError as exc:
        raise WatchdogError(f"{label}模板脚本缺失：{path}") from exc


def install_watchdog(host, bark_cfg, run_command, put_file,
                     ensure_command, template_text=None):
    """给一台主机安装并开启看门狗（含安全守护与防篡改双触发）。

    host：run_remote_command 用的主机记录 dict（守护路径带主机密钥
    自动确认标记，未知密钥自动记录、变更仍阻断）。
    返回 {"action": "installed"|"upgraded"|"enabled"|"already"|"repaired",
          "test_ok": bool, "mode": int|None, "degraded": bool}。
    已健康（双触发齐全+完整性正常）直接 already；cron/timer 被删、
    脚本被改等不健康状态走完整重装修复（repaired）。
    """
    _code, out, _err = run_command(host, probe_command())
    status = parse_probe_output(out)
    if status["healthy"]:
        return {"action": "already", "test_ok": True,
                "mode": status.get("mode"),
                "degraded": status.get("degraded", False)}

    # Bark config: keep the host's old Key when present; fresh installs
    # use the bot's. Bark 配置：旧脚本有 Key 沿用主机的，全新安装用机器人的。
    bark_settings = None
    if status["installed"] and not status["auto"]:
        _c, keys_out, _e = run_command(host, extract_keys_command())
        device_key, enc_key = parse_extracted_keys(keys_out)
        if device_key and len(enc_key) == 32:
            bark_settings = ("https://api.day.app", device_key, enc_key)
    if bark_settings is None:
        bark_settings = bark_settings_for_install(bark_cfg)
    if bark_settings is None:
        raise WatchdogError(
            "机器人还没配 Bark（菜单 43 配好地址和 Key 再来），"
            "看门狗装上也推不了通知。")

    code, _o, err = run_command(host, ensure_command, timeout=300)
    if code != 0:
        raise WatchdogError(
            f"安装依赖失败（vnstat/python3/curl）：{(err or '').strip()[-200:]}")

    server, device_key, enc_key = bark_settings
    put_file(host, render_bark_config(server, device_key, enc_key),
             WATCHDOG_CONFIG_PATH, mode=0o600)
    # 安全守护加密 Bark 读 /root/.bark_enc_key（与流量看门狗同一把）。
    put_file(host, enc_key + "\n", BARK_ENC_KEY_PATH, mode=0o600)
    text = template_text if template_text is not None else load_template()
    put_file(host, text, WATCHDOG_SCRIPT_PATH, mode=0o755)
    put_file(host, _load_script_template(SECURITY_TEMPLATE_PATH, "安全守护"),
             SECURITY_SCRIPT_PATH, mode=0o755)
    put_file(host, _load_script_template(SELFHEAL_TEMPLATE_PATH, "防篡改自愈"),
             SELFHEAL_SCRIPT_PATH, mode=0o755)

    # 清旧版 oracle_traffic_ultimate cron（与新看门狗重复跑）。
    try:
        run_command(
            host,
            "(crontab -l 2>/dev/null | grep -v oracle_traffic_ultimate) "
            "| crontab - 2>/dev/null || true")
    except Exception:  # noqa: BLE001 - 清旧 cron 失败不阻断安装
        pass
    # 清用户关闭标记（本次是明确开启），再由自愈脚本建只读备份+基线、
    # 挂 cron + systemd timer 双触发（systemd 不可用时降级记录）。
    code, _o, err = run_command(
        host,
        f"rm -f {WATCHDOG_DISABLED_MARKER} && "
        f"/bin/bash {SELFHEAL_SCRIPT_PATH} --install",
        timeout=120)
    if code != 0:
        raise WatchdogError(
            f"挂定时任务失败（cron/systemd timer）：{(err or '').strip()[-200:]}")
    # 安全守护先跑一次建持久化基线（失败不算安装失败，巡检会再查）。
    try:
        run_command(host, f"{SECURITY_SCRIPT_PATH} >/dev/null 2>&1 || true",
                    timeout=120)
    except Exception:  # noqa: BLE001 - 基线首跑失败不阻断安装
        pass
    # 装后复查：没真正开启就明确报错，不假装成功。
    _code, out, _err = run_command(host, probe_command())
    after = parse_probe_output(out)
    if not after["enabled"]:
        raise WatchdogError(
            "看门狗安装后复查未开启（cron/timer 均不在），请查实例日志")
    test_ok = True
    try:
        code, _o, _e = run_command(
            host, f"/usr/bin/python3 {WATCHDOG_SCRIPT_PATH} test", timeout=60)
        test_ok = code == 0
    except Exception:  # noqa: BLE001 - 测试推送失败不算安装失败
        test_ok = False
    if status["installed"] and status["auto"] and status["enabled"]:
        action = "repaired"
    elif status["installed"] and status["auto"]:
        action = "enabled"
    elif status["installed"]:
        action = "upgraded"
    else:
        action = "installed"
    return {"action": action, "test_ok": test_ok,
            "mode": after.get("mode"),
            "degraded": after.get("degraded", False)}


def fix_network_conflict_command():
    """一键修 inet dhcp + inet6 static 冲突的 shell 命令。

    改前备份 interfaces（带时间戳）；把 inet6 static 五段
    （iface/address/netmask/gateway/dns-nameservers）改成一段
    inet6 auto，通畅优先不保静态，IPv6 走 DHCP 自动获取；
    改后重启 networking 并拉起 dhcpcd（失败不回滚备份，人工可恢复）。
    双静态机器无 dhcp 段，调用方不应调用（探针不报冲突）。
    """
    return (
        "cp -a /etc/network/interfaces "
        "/etc/network/interfaces.bak-$(date +%Y%m%d-%H%M%S) && "
        "python3 - <<'PYEOF'\n"
        "import re\n"
        "path = '/etc/network/interfaces'\n"
        "text = open(path).read()\n"
        "pattern = re.compile("
        "r'^[ \t]*iface[ \t]+(\\S+)[ \t]+inet6[ \t]+static[^\n]*\n'"
        "(?:[ \t]+(?:address|netmask|gateway|dns-nameservers|"
        "dns-search)[^\n]*\n)*', re.M)\n"
        "new, count = pattern.subn("
        "lambda m: 'iface %s inet6 auto\n' % m.group(1), text)\n"
        "assert count >= 1, 'no inet6 static stanza found'\n"
        "open(path, 'w').write(new)\n"
        "print('fixed', count)\n"
        "PYEOF\n"
        "systemctl restart networking 2>/dev/null || true; "
        "systemctl start dhcpcd 2>/dev/null || true; "
        "grep -E 'iface .* inet' /etc/network/interfaces"
    )


def apply_watchdog_settings_command(threshold_gb, action, notify_enabled=True):
    """一键应用设置到单机脚本：改阈值/模式/通知并重建自愈基线。

    action: block=0 / limit=1 / notify=2。通知关 = Bark 配置改名 .off
    （脚本读不到即不推），开 = 改回。改完跑 selfheal --install 重建
    只读备份与哈希基线，防自愈把新设置当篡改还原。脚本未装时失败。
    """
    mode = {"block": 0, "limit": 1, "notify": 2}.get(action, 2)
    threshold = float(threshold_gb)
    bark = (f"[ -f {WATCHDOG_CONFIG_PATH}.off ] && "
            f"mv {WATCHDOG_CONFIG_PATH}.off {WATCHDOG_CONFIG_PATH} || true"
            if notify_enabled else
            f"[ -f {WATCHDOG_CONFIG_PATH} ] && "
            f"mv {WATCHDOG_CONFIG_PATH} {WATCHDOG_CONFIG_PATH}.off || true")
    return (
        f"test -f {WATCHDOG_SCRIPT_PATH} || {{ echo NOT_INSTALLED; exit 3; }}; "
        f"sed -i -E 's/^MONTHLY_LIMIT_GB[[:space:]]*=.*/MONTHLY_LIMIT_GB = {threshold}/' {WATCHDOG_SCRIPT_PATH} && "
        f"sed -i -E 's/^OVER_LIMIT_MODE[[:space:]]*=.*/OVER_LIMIT_MODE = {mode}/' {WATCHDOG_SCRIPT_PATH} && "
        f"grep -Eq '^MONTHLY_LIMIT_GB[[:space:]]*=[[:space:]]*{threshold}' {WATCHDOG_SCRIPT_PATH} && "
        f"grep -Eq '^OVER_LIMIT_MODE[[:space:]]*=[[:space:]]*{mode}([^0-9]|$)' {WATCHDOG_SCRIPT_PATH} && "
        f"({bark}) && "
        f"rm -f {WATCHDOG_DISABLED_MARKER} && "
        f"/bin/bash {SELFHEAL_SCRIPT_PATH} --install >/dev/null 2>&1; "
        f"echo APPLIED threshold={threshold} mode={mode}")


def disable_watchdog(host, run_command):
    """关闭一台主机的看门狗：写禁用标记 + 摘 cron/timer + 解除熔断。

    禁用标记先写：防篡改自愈看到标记不会把用户主动关闭的看门狗
    恢复回来。安全守护不受影响，继续双触发运行。
    """
    _code, out, _err = run_command(host, probe_command())
    status = parse_probe_output(out)
    if not status["installed"] and not status["enabled"]:
        return {"action": "already_off"}
    code, _o, err = run_command(
        host,
        f"printf 'disabled by user\n' > {WATCHDOG_DISABLED_MARKER} && "
        f"chmod 600 {WATCHDOG_DISABLED_MARKER}")
    if code != 0:
        raise WatchdogError(f"写关闭标记失败：{(err or '').strip()[-200:]}")
    code, _o, err = run_command(host, remove_cron_command())
    if code != 0:
        raise WatchdogError(f"摘 cron 失败：{(err or '').strip()[-200:]}")
    # timer 一并禁用（systemd 不可用时忽略，cron 已摘且标记已写）。
    run_command(
        host,
        "systemctl disable --now mbot-traffic-guard.timer "
        ">/dev/null 2>&1 || true")
    code, _o, err = run_command(
        host, f"/usr/bin/python3 {WATCHDOG_SCRIPT_PATH} reset", timeout=60)
    if code != 0:
        raise WatchdogError(f"解除熔断/限速失败：{(err or '').strip()[-200:]}")
    return {"action": "disabled"}
