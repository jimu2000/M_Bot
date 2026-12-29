#!/usr/bin/env python3
"""实例内 IPv6 系统开关（Web 面板与 Telegram 机器人共用）。

语义是系统内开关，不动云上地址分配：
  - 暂时关闭：运行时 sysctl 置 net.ipv6.conf.all/default.disable_ipv6=1，
    不写 /etc/sysctl.conf，重启后恢复；云上的 IPv6 分配原样保留。
  - 开启：sysctl 置 0，轮询等待 global 地址出现，超时如实报错。

跨发行版（Debian / Ubuntu 等通用，不假设发行版）：
  - 只用内核接口（sysctl / /proc）与通用工具（iproute2 的 ip）；
  - sysctl 不可用时回退到直接写 /proc/sys/net/ipv6/conf/*/disable_ipv6
    （echo 1/0 > ...，root 下通用）；
  - 禁止 systemctl restart networking / service / ifup/ifdown /
    netplan / NetworkManager 等发行版专属操作；开启后地址没回来只
    轮询等待，超时返回“地址未自动恢复，请检查实例网络配置”；
  - 不假设包管理器、配置文件路径或默认 shell 细节；命令用 sh 兼容
    写法，路径用绝对路径（/sbin/sysctl、/sbin/ip），不存在时回退
    PATH 查找。

run_command 是调用方注入的命令执行器：run_command(cmd) -> (exit_code,
stdout, stderr)。Web 端用密码 SSH（web/routes/instances.py 的
_ssh_exec_password，走 web/ssh.py 的 ConfirmingHostKeyPolicy）；
Bot 端用 tgbot/handlers_client.run_remote_command（守护密钥 SSH，
复用 _new_ssh_client 的连接入口）。本模块不直接碰 paramiko，
便于单元测试用假执行器覆盖。
"""

import re
import time

# Absolute paths first (Debian/Ubuntu both ship these), PATH lookup as
# fallback. 绝对路径优先（Debian/Ubuntu 都有），没有时回退 PATH 查找。
SYSCTL_ABS = "/sbin/sysctl"
IP_ABS = "/sbin/ip"

# Detect a usable sysctl: absolute path first, then PATH. Exit code 0
# with non-empty stdout means sysctl exists (stdout is the path found).
# 探测可用的 sysctl：先绝对路径，再 PATH；退出码 0 且输出非空表示有。
SYSCTL_DETECT_COMMAND = "command -v /sbin/sysctl || command -v sysctl"

# /proc fallback when sysctl is missing (root-only, kernel interface,
# distro-independent). sysctl 缺失时的 /proc 回退（root 可写，内核
# 接口，与发行版无关）。
PROC_DISABLE_COMMAND = (
    "echo 1 > /proc/sys/net/ipv6/conf/all/disable_ipv6; "
    "echo 1 > /proc/sys/net/ipv6/conf/default/disable_ipv6")
PROC_ENABLE_COMMAND = (
    "echo 0 > /proc/sys/net/ipv6/conf/all/disable_ipv6; "
    "echo 0 > /proc/sys/net/ipv6/conf/default/disable_ipv6; "
    "for f in /proc/sys/net/ipv6/conf/*/disable_ipv6; do "
    "echo 0 > \"$f\"; done")
# 开启时只写 all/default 不够：Linux 里 all.disable_ipv6=1 会把各网卡
# 自己的 disable_ipv6 也置 1，之后只把 all/default 写回 0，已置 1 的
# 网卡仍是禁用，地址永远等不来。开启必须把每个网卡的 disable_ipv6
# 也写回 0（上面 /proc 回退的 for 循环；sysctl 分支见
# ENABLE_IPV6_SYSCTL_TEMPLATE 的配套循环命令）。
PROC_ENABLE_IFACES_COMMAND = (
    "for f in /proc/sys/net/ipv6/conf/*/disable_ipv6; do "
    "echo 0 > \"$f\"; done")
PROC_READ_DISABLED_COMMAND = "cat /proc/sys/net/ipv6/conf/all/disable_ipv6"

# Check for a global IPv6 address (iproute2, present on Debian/Ubuntu).
# Absolute path first, PATH lookup as fallback. 查 global 地址
# （iproute2，Debian/Ubuntu 都有）；绝对路径优先，PATH 回退。
IP_GLOBAL_ADDR_COMMAND = (
    "/sbin/ip -6 addr show scope global 2>/dev/null "
    "|| ip -6 addr show scope global")

# Runtime-only sysctl writes (never touch /etc/sysctl.conf: a disable here
# is temporary and reverts on reboot). 只改运行时，不写
# /etc/sysctl.conf（暂时关闭，重启恢复）。
DISABLE_IPV6_SYSCTL_TEMPLATE = (
    "{sysctl} -w net.ipv6.conf.all.disable_ipv6=1 "
    "net.ipv6.conf.default.disable_ipv6=1")
ENABLE_IPV6_SYSCTL_TEMPLATE = (
    "{sysctl} -w net.ipv6.conf.all.disable_ipv6=0 "
    "net.ipv6.conf.default.disable_ipv6=0")
CHECK_DISABLED_SYSCTL_TEMPLATE = (
    "{sysctl} -n net.ipv6.conf.all.disable_ipv6")

# How long to poll for a global address after re-enabling (seconds).
# 开启后轮询等 global 地址的最长等待（秒）。
ENABLE_WAIT_SECONDS = 10
ENABLE_POLL_INTERVAL_SECONDS = 1

# No distro-specific tools or paths may appear in any command this module
# builds (unit-tested): systemctl / service / ifup / ifdown / netplan /
# NetworkManager / /etc/network / /etc/netplan / package managers.
# 本模块生成的任何命令里都不准出现发行版专属工具或路径（单元测试覆盖）。
_FORBIDDEN_COMMAND_FRAGMENTS = (
    "systemctl", "service ", "ifup", "ifdown", "netplan",
    "NetworkManager", "nmcli", "/etc/network", "/etc/netplan",
    "apt", "yum", "dnf", "pacman", "zypper")

_GLOBAL_INET6_RE = re.compile(
    r"inet6\s+([0-9a-fA-F:]+)/\d+\s+scope\s+global")


class IPv6ToggleError(Exception):
    """IPv6 开关执行失败（SSH 连不上 / 命令失败 / 校验未通过）。"""


def _detect_sysctl(run_command):
    """探测可用的 sysctl 路径（/sbin/sysctl 优先，其次 PATH 中的 sysctl）。

    返回 sysctl 命令（"/sbin/sysctl" 或 "sysctl"），没有时返回 None
    （调用方走 /proc 回退）。
    小加固（v2.29.2）：远端 `command -v` 的输出只接受这两个精确值，
    其他任何格式（绝对路径变体、带参数/拼接符、相对路径）一律拒绝——
    输出是远端 shell 的原样返回，直接拼进后续命令执行，不能当命令
    路径无条件信任。
    """
    try:
        exit_code, out, _err = run_command(SYSCTL_DETECT_COMMAND)
    except Exception:
        return None
    if exit_code != 0:
        return None
    path = (out or "").strip()
    if path not in ("/sbin/sysctl", "sysctl"):
        return None
    return path


def _set_disable_ipv6_command(run_command, value):
    """拼“开关”命令：有 sysctl 用 sysctl -w，没有走 /proc echo。

    value 是 "1"（关闭）或 "0"（开启）。返回要执行的命令字符串。
    """
    sysctl = _detect_sysctl(run_command)
    if sysctl:
        template = (DISABLE_IPV6_SYSCTL_TEMPLATE if value == "1"
                    else ENABLE_IPV6_SYSCTL_TEMPLATE)
        return template.format(sysctl=sysctl)
    return PROC_DISABLE_COMMAND if value == "1" else PROC_ENABLE_COMMAND


def _read_disabled_command(run_command):
    """拼“读状态”命令：有 sysctl 用 sysctl -n，没有走 cat /proc。"""
    sysctl = _detect_sysctl(run_command)
    if sysctl:
        return CHECK_DISABLED_SYSCTL_TEMPLATE.format(sysctl=sysctl)
    return PROC_READ_DISABLED_COMMAND


def _rust_b(module, op, payload, python_fn, extract):
    """batch B 纯判定双跑入口（桥不可用时纯 Python，见 rust_bridge
    _WIRING batch B：守卫/纯度/差分依据逐 op 记录在那里）。"""
    try:
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch(module, op, payload, python_fn, extract)


def parse_sysctl_disabled(output):
    """sysctl -n / cat /proc 输出解析：'1' 为已禁用，其他为未禁用。"""
    # batch110 parse_ipv6_disabled：输出非 0/1 时 Rust 返回 null、
    # Python False，只在 0/1 形态进 Rust。
    if isinstance(output, str) and output.strip() in ("0", "1"):
        return _rust_b("batch110", "parse_ipv6_disabled",
                       {"output": output},
                       lambda: output.strip() == "1",
                       lambda r: r["disabled"])
    return (output or "").strip() == "1"


def parse_global_ipv6(output):
    """ip -6 addr 输出里取第一个 scope global 地址，没有返回 None。

    只认 scope global（排除 fe80::/10 link-local 与回环 ::1）。
    """
    def _py():
        match = _GLOBAL_INET6_RE.search(output or "")
        return match.group(1) if match else None
    # batch110 parse_global_ipv6：无 /prefix 的 scope global 行
    # Rust 认、Python 正则不认，该形态只走 Python。
    if isinstance(output, str) and all(
            "/" in line.split("scope")[0]
            for line in output.splitlines()
            if "scope global" in line):
        return _rust_b("batch110", "parse_global_ipv6",
                       {"output": output}, _py,
                       lambda r: r["address"])
    return _py()


def probe_ipv6_disabled(run_command):
    """探查系统内 IPv6 是否被禁用。

    返回 True（已禁用）/ False（未禁用）/ None（命令失败，无法判断）。
    详情接口的 ipv6_disabled 字段用它：失败时为 None，不拖垮详情。
    """
    try:
        command = _read_disabled_command(run_command)
        exit_code, out, _err = run_command(command)
    except Exception:
        return None
    if exit_code != 0:
        return None
    return parse_sysctl_disabled(out)


def disable_ipv6(run_command):
    """系统内暂时关闭 IPv6（运行时 sysctl 或 /proc，不写配置文件）。

    执行后校验 sysctl -n（或 /proc）读到的 disable_ipv6 == 1。
    成功返回 True；任一步失败抛 IPv6ToggleError（附原因，不带堆栈）。
    """
    command = _set_disable_ipv6_command(run_command, "1")
    exit_code, _out, err = run_command(command)
    if exit_code != 0:
        raise IPv6ToggleError(
            f"关闭 IPv6 失败（命令返回 {exit_code}）"
            + (f"：{err.strip()}" if (err or "").strip() else ""))
    disabled = probe_ipv6_disabled(run_command)
    if disabled is not True:
        raise IPv6ToggleError("关闭 IPv6 后校验未通过：系统仍未禁用 IPv6")
    return True


def enable_ipv6(run_command, wait_seconds=ENABLE_WAIT_SECONDS,
                poll_interval=ENABLE_POLL_INTERVAL_SECONDS):
    """系统内开启 IPv6（运行时 sysctl 或 /proc），轮询等 global 地址。

    成功返回检测到的 global IPv6 地址；超时未出现时抛 IPv6ToggleError
    （如实返回“地址未自动恢复，请检查实例网络配置”，不重启任何发行版
    的网络服务）。wait_seconds=0 时只查一次，不等待。

    只写 all/default 不够：之前 disable 时 all=1 会把各网卡自己的
    disable_ipv6 也置 1，之后只把 all/default 写回 0，已置 1 的网卡
    仍是禁用，地址永远等不来。所以开启时还要把每个网卡的
    disable_ipv6 也写回 0（PROC_ENABLE_IFACES_COMMAND 的 for 循环，
    /proc 内核接口，与发行版无关）。
    """
    command = _set_disable_ipv6_command(run_command, "0")
    exit_code, _out, err = run_command(command)
    if exit_code != 0:
        raise IPv6ToggleError(
            f"开启 IPv6 失败（命令返回 {exit_code}）"
            + (f"：{err.strip()}" if (err or "").strip() else ""))
    # all/default 写回 0 后，还要把各网卡自己的 disable_ipv6 写回 0，
    # 否则之前被 all=1 连带置 1 的网卡仍是禁用，地址等不来。
    # /proc 回退分支的命令里已经含了这个循环，sysctl 分支要单独补一次。
    if "sysctl" in command:
        _exit, _out, _err = run_command(PROC_ENABLE_IFACES_COMMAND)
    deadline = time.monotonic() + max(0, wait_seconds)
    while True:
        _exit, out, _err = run_command(IP_GLOBAL_ADDR_COMMAND)
        address = parse_global_ipv6(out)
        if address:
            return address
        if time.monotonic() >= deadline:
            raise IPv6ToggleError(
                "IPv6 地址未自动恢复，请检查实例网络配置")
        time.sleep(poll_interval)
