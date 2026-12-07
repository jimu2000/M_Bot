#!/usr/bin/env python3
"""DD 重装后的初始化执行器（新建实例两阶段流程的第二阶段）。

流程（见 tgbot/boot_form.py 的 DD 开关）：
  阶段一（创建时）：user-data 是纯密码 cloud-config（v2.41.0 起不再是
    DD 命令脚本——cloud-init 首启跑 DD 脚本不可靠，2026-12-07 实测
    实例 30 多分钟无响应、SOFTRESET 也救不回来；手动进已启动的
    Ubuntu 再跑 InstallNET 一直是好的），实例先正常启动到 Ubuntu
    （SSH 22 可用，root 密码为开机时生成的 UUID）。
  阶段一后半（本模块 trigger_dd_via_ssh）：等 SSH 22 能用 root 密码
    登录，把 DD 命令脚本经 SFTP 传上去后台跑，脚本自己 reboot 进
    安装器、重装为 Debian 13（SSH 端口为调用方选的端口，默认见
    DD_SSH_PORT）。
  阶段二（本模块 run_dd_init）：等 DD 完成（目标端口能用 DD 密码 SSH
    登录且 /etc/os-release 是 Debian 13；目标端口不通时回落试 22），
    再把初始化脚本传到实例上后台执行，轮询完成标记，回调通知调用方。
    脚本跑完后强制把密码登录开回来（公开版人人都要用 root 密码登录），
    再用密码 SSH 进去验证状态（密码登录可用、sshd 运行中），验证结果
    随 init_done 回调交给调用方发双通道通知。

本模块不依赖 tgbot / web：进度与结果经 on_event 回调交给调用方
（Telegram / Bark 通知由调用方发），模块本身只做 SSH 与等待。
SSH 用 Paramiko 密码认证（DD 阶段只有密码可用）。
"""

import base64
import hashlib
import logging
import os
import re
import shlex
import threading
import time

logger = logging.getLogger(__name__)

# ==================== 配置区（放文件顶端，方便修改）====================
# DD 目标系统与参数（与用户给的 DD 命令一致；密码由调用方传生成好的 UUID，
# 绝不在这里写死）。DD target system and parameters.
# DD_SSH_PORT 是公开版默认 SSH 端口（Python 侧唯一写死该数字的地方）：
# 开机/DD 表单默认用它；dd_security.sh 的目标端口默认值与它一致。
# 其余所有地方一律自动识别/探测，不写死端口（原则：SSH 端口是单一事实
# 来源，改一处，全跟着变）。
DD_OS = "debian"
DD_VERSION = "13"
DD_SSH_PORT = 16789
DD_SWAP_MB = 1024
DD_INSTALLNET_URL = ("https://raw.githubusercontent.com/leitbogioro/"
                     "Tools/master/Linux_reinstall/InstallNET.sh")
# InstallNET.sh 的 SHA256（2026-11-29 从官方 raw 地址现取现算）。
# DD 脚本下载后先验 hash 再执行，hash 对不上拒绝执行（上游被投毒或
# 中间人替换时 DD 不会跑恶意脚本）。上游更新文件后此值会失效，DD 会
# 拒绝并提示更新常量。
# 环境变量覆盖已删除（2026-11-30 审计 M15）：MBOT_INSTALLNET_SHA256
# 曾优先于常量，任何能改进程环境变量的人都能悄悄把预期哈希换成
# 恶意脚本的哈希、绕过整道校验；现在只认下面钉死的常量，更新哈希
# 必须改代码（走版本发布），不再留静默替换的口子。
# SHA256 of InstallNET.sh (fetched from the official raw URL and hashed
# on 2026-11-29). The DD script verifies the hash after download and
# refuses to run on mismatch. Update this constant when upstream ships
# a new file; there is deliberately no environment-variable override.
DD_INSTALLNET_SHA256 = (
    "423779ae6bbc3410fe5c3b32ae1aeaf079531e9bd00572b391095d442899c1ce")

# ==================== DD 全局开关（v2.42.2 安全修复）====================
# DD_ENABLED = False：DD 全局禁用（默认关闭）。
# 原因：2026-12-07 实测 DD 触发后实例黑屏——ARM_2026-12-07-ddtest3
# DD 后 SSH 22/16789 全不通，SOFTRESET 后仍不通，串口控制台输出
# 为空；v2.42.1 的校验加固没能阻止黑屏。为防止误用，DD 全系统暂停：
# 面板创建页不显示 DD 勾选框、机器人端不显示 DD 选项、后端任何
# DD 触发入口（build_dd_script / trigger_dd_via_ssh /
# start_dd_trigger_and_init / run_dd_init）一律拒绝并返回
# DD_DISABLED_MESSAGE，绝不生成或上传 DD 脚本。
# 恢复：确认 DD 黑屏根因已修复后，把下面改回 True，再发布新版本。
# DD_ENABLED = False: DD globally disabled (default off). DD kept
# black-screening instances on 2026-12-07, so the whole DD flow is
# paused to prevent accidental use. Set back to True only after the
# black-screen root cause is fixed, then ship a new release.
DD_ENABLED = False
DD_DISABLED_MESSAGE = "DD 已暂停维护，请勿使用"


def ensure_dd_enabled():
    """DD 全局开关检查：关闭时抛 RuntimeError，调用方按失败处理。

    DD 脚本生成类入口（build_dd_script / run_dd_init /
    start_dd_trigger_and_init）在开头调本函数；trigger_dd_via_ssh
    另有 (ok, message) 返回约定，见其开头的直接返回。
    """
    if not DD_ENABLED:
        raise RuntimeError(DD_DISABLED_MESSAGE)


def _installnet_sha256():
    """InstallNET.sh 的预期 SHA256：只认钉死的常量，无环境变量覆盖。"""
    return DD_INSTALLNET_SHA256


def validate_ssh_port(port):
    """校验 SSH 端口：必须是 1-65535 的整数，否则抛 ValueError。

    表单/调用方传进来的端口（字符串或整数）都先过这里；DD 与连机
    只用校验过的端口拼命令/连 SSH，不直接用原始输入。
    """
    if isinstance(port, bool):
        raise ValueError(f"SSH 端口无效：{port!r}")
    try:
        value = int(str(port).strip())
    except (TypeError, ValueError):
        raise ValueError(f"SSH 端口无效：{port!r}") from None
    if value < 1 or value > 65535:
        raise ValueError(f"SSH 端口超出范围 1-65535：{port!r}")
    return value


def normalize_ssh_port(port):
    """归一化 SSH 端口：空值（None/空串）返回默认端口 DD_SSH_PORT，
    否则走 validate_ssh_port() 校验后返回。表单留空即默认端口。"""
    if port is None or (isinstance(port, str) and not port.strip()):
        return DD_SSH_PORT
    return validate_ssh_port(port)


def _ssh_ports_to_try(port):
    """连机/等待时要试的端口顺序：首选给定端口，再回落 22。

    给定端口本身就是 22 时只试 22，不重复。调用方不知道端口时
    传 DD_SSH_PORT，得到默认顺序（默认端口 → 22）。
    """
    port = validate_ssh_port(port)
    if port == 22:
        return (22,)
    return (port, 22)


class HostKeyChangedError(ValueError):
    """SSH host key 指纹与钉住的值不一致（可能中间人），必须停下。"""


def _normalize_fingerprint(fp):
    """指纹归一化：去冒号/空格、转小写，便于比对。"""
    if fp is None:
        return ""
    if isinstance(fp, bytes):
        return fp.hex().lower()
    return str(fp).replace(":", "").replace(" ", "").lower()


def _host_key_label(hostname):
    """store 键的显示形式：(host, port) 元组显示为 host:port。"""
    if isinstance(hostname, tuple) and len(hostname) == 2:
        return f"{hostname[0]}:{hostname[1]}"
    return str(hostname)


def _pin_host_key(store, hostname, key, expected=None):
    """钉住/比对 host key 指纹。

    hostname 是 store 的键：调用方传 (host, port) 元组（见
    _ssh_connect），同一 IP 的不同端口是不同的端点、分开钉住——
    DD 会重装系统，22 端口（旧系统）与 DD 端口（新系统）的指纹本就
    不同，按端口分开钉才不会把重装误报成中间人（v2.41.1：web-g34
    实测，watcher 先连上 22 钉住旧系统指纹，Debian 上来后指纹一变
    就误停 DD 等待，DD 完成通知与初始化全丢）。
    key 是 paramiko 的 PKey（get_fingerprint() 返回指纹 bytes）。
    expected 传了就以它为准；否则 store 里已有就比对、没有就首次钉住。
    指纹不一致时抛 HostKeyChangedError（调用方必须停轮询并告警）。
    """
    label = _host_key_label(hostname)
    fp = _normalize_fingerprint(key.get_fingerprint())
    if not fp:
        raise HostKeyChangedError(f"主机 {label} 未返回 host key 指纹")
    if expected is not None:
        if fp != _normalize_fingerprint(expected):
            raise HostKeyChangedError(
                f"主机 {label} 的 host key 指纹与预期不一致 "
                f"（可能中间人攻击），已拒绝连接")
        return fp
    if store is None:
        return fp
    pinned = store.get(hostname)
    if pinned is None:
        store[hostname] = fp
        logger.info("已钉住主机 %s 的 SSH host key 指纹：%s",
                    label, fp[:16] + "…")
        return fp
    if _normalize_fingerprint(pinned) != fp:
        raise HostKeyChangedError(
            f"主机 {label} 的 host key 指纹变了（已钉住 "
            f"{str(pinned)[:16]}…，现为 {fp[:16]}…），"
            "可能中间人攻击，已停止轮询")
    return fp


# DD 密码字符集：只允许无 shell 含义的字符。DD 密码由调用方传生成好的
# UUID（十六进制 + 连字符），该集合覆盖它；含 ' " : ; & | $ ` \ < > ( )
# 空白或控制字符的密码直接拒绝（这些字符能逃出 build_dd_script 里
# 的单引号、或在 shell 里注入新命令）。单引号嵌入 + 严格字符集双保险。
# DD password charset: only shell-safe characters (covers UUIDs).
_DD_PASSWORD_FORBIDDEN = set("'\"`:;| &$`\\<>(){}[]!#*?~\n\r\t ")


def validate_dd_password(root_password):
    """严格校验 DD root 密码（build_dd_script 用）。

    要求：非空字符串；不得含单/双引号、冒号、分号、& | $ ` 反斜杠、
    尖括号、圆括号、花括号、方括号、! # * ? ~、空白与控制字符。
    不合规时抛 ValueError（调用方应重新生成 UUID 密码）。
    返回原密码（校验通过）。
    """
    if not isinstance(root_password, str) or not root_password:
        raise ValueError("DD root 密码不能为空")
    bad = sorted(set(root_password) & _DD_PASSWORD_FORBIDDEN)
    if bad:
        raise ValueError(
            "DD root 密码含不允许的字符（%s），请用 UUID 形式密码"
            % "".join(bad))
    if any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in root_password):
        raise ValueError("DD root 密码不得含控制字符")
    return root_password


# SSH 公钥类型白名单（C-16）：与 tgbot/handlers_client.py 的
# SSH_KEY_TYPES 同款，另加 sk- 两类（与 web/tasks.py 的
# _PLAN_SSH_KEY_LINE_PREFIXES 一致）。本模块不依赖 tgbot / web，
# 所以这里自备一份校验，不从那边 import。
_SSH_KEY_TYPES = (
    "ssh-rsa", "ssh-ed25519",
    "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
)
_SSH_KEY_RE = re.compile(
    r"^(ssh-rsa|ssh-ed25519|ecdsa-sha2-nistp256|ecdsa-sha2-nistp384"
    r"|ecdsa-sha2-nistp521|sk-ssh-ed25519@openssh\.com"
    r"|sk-ecdsa-sha2-nistp256@openssh\.com)"
    r"[ \t]+([A-Za-z0-9+/]{16,}={0,2})"
    r"(?:[ \t]+([^\x00-\x1f\x7f]+))?$")


def validate_ssh_public_key(key):
    """严格校验单行 SSH 公钥（C-16，v2.31.2）。

    要求：类型在白名单里 + base64 体（标准字母表，可严格解码，
    补齐 padding 后至少解出 4 字节）+ 可选注释；拒绝换行与任何
    控制字符。含 ' + $(...) 或换行的伪造 key 在这里就被拦下，
    绝不拼进远程 shell 命令（见 add_ssh_keys）。
    合规返回 strip 后的 key，不合规抛 ValueError。
    """
    if not isinstance(key, str):
        raise ValueError("SSH 公钥不是字符串")
    key = key.strip()
    if not key:
        raise ValueError("SSH 公钥为空")
    match = _SSH_KEY_RE.match(key)
    if match is None:
        raise ValueError(
            "SSH 公钥格式无效（应为：类型 base64 体 [注释]，"
            "类型须为 ssh-rsa / ssh-ed25519 / ecdsa-sha2-... 等，"
            "不得含换行或控制字符）")
    blob = match.group(2)
    try:
        decoded = base64.b64decode(
            blob + "=" * (-len(blob) % 4), validate=True)
    except Exception as exc:  # noqa: BLE001 - 解码失败即格式无效
        raise ValueError("SSH 公钥 base64 体无效，不是合法的公钥") from exc
    if len(decoded) < 4:
        raise ValueError("SSH 公钥太短，看起来不完整")
    return key


def _format_fingerprint(fp):
    """指纹显示格式（C-15）：归一化 hex 每两字符一组、冒号分隔。"""
    fp = _normalize_fingerprint(fp)
    return ":".join(fp[i:i + 2] for i in range(0, len(fp), 2))

# 实例上的初始化脚本落盘路径与日志/完成标记。Paths on the instance.
INIT_SCRIPT_PATH = "/root/mbot-init.sh"
INIT_LOG_PATH = "/root/mbot-init.log"
INIT_DONE_PATH = "/root/mbot-init.done"
# SSH 触发 DD 时 DD 脚本的落盘路径与日志。DD script path/log for the
# SSH trigger (trigger_dd_via_ssh).
DD_SCRIPT_PATH = "/root/mbot-dd.sh"
DD_SCRIPT_LOG_PATH = "/root/mbot-dd.log"
# DD 失败标记（v2.42.0 P1）：DD 脚本在安装器文件校验失败（或
# InstallNET.sh 下载/校验失败、GRUB 菜单项未写进 grub.cfg）时写下
# 该文件（首行以 "DD_FAILED:" 开头）再重启回原系统；watcher 在 22
# 端口连上旧系统时读到它即按失败处理，不必等 30 分钟超时。
# DD failure marker (written by the DD script before rebooting back
# to the original system; the watcher fast-fails on it).
DD_FAILED_MARKER_PATH = "/root/mbot-dd-failed"
DD_FAILED_MARKER_PREFIX = "DD_FAILED:"
# P1 安装器文件校验的大小下限（v2.42.1）：实测 Debian trixie arm64
# 安装器内核约 30–37MB、initrd 约 42–43MB；10MiB 下限只拦错误页 /
# 截断下载，远低于真实文件，不会误拦正常下载。生成脚本里嵌的是同一
# 数值（见 build_dd_script 的 _dd_installer_files_ok）。
DD_INSTALLER_MIN_KERNEL_BYTES = 10 * 1024 * 1024
DD_INSTALLER_MIN_INITRD_BYTES = 10 * 1024 * 1024
# SSH 触发 DD 时连的是 DD 前的原系统（Ubuntu，22 端口），不是 DD 后的
# 目标端口。Port the SSH trigger connects to (pre-DD Ubuntu, port 22).
DD_TRIGGER_SSH_PORT = 22
# root 登录的 sshd drop-in（与 build_user_data 用的同一路径）：
# 初始化脚本跑完后强制写回这里，把密码登录开回来。
ROOT_LOGIN_CONF = "/etc/ssh/sshd_config.d/60-mbot-root-login.conf"

# 等待参数。DD 约 6-10 分钟，初始化脚本装一堆包常要 15-30 分钟，
# 超时放得宽；轮询间隔 30 秒。Timeouts and poll intervals.
DD_WAIT_TIMEOUT_SECONDS = 30 * 60
DD_WAIT_POLL_SECONDS = 30
INIT_RUN_TIMEOUT_SECONDS = 60 * 60
INIT_RUN_POLL_SECONDS = 30
SSH_CONNECT_TIMEOUT = 15
# SSH 触发 DD 的等待参数：等原系统 SSH 22 通最长 10 分钟（正常启动
# 1-2 分钟即通），每 15 秒试一次。DD trigger wait: at most 10 minutes
# for the pre-DD Ubuntu SSH (port 22) to accept root password login.
DD_TRIGGER_WAIT_SECONDS = 10 * 60
DD_TRIGGER_POLL_SECONDS = 15
# =====================================================================


def build_dd_script(root_password, ssh_port=DD_SSH_PORT):
    """生成 DD 命令脚本（经 SSH 传到已启动的原系统上执行，见
    trigger_dd_via_ssh；v2.41.0 起不再放进 user-data 里首启触发）。

    与用户给的命令一致：下载 InstallNET.sh，重装 Debian 13，
    SSH 端口为调用方选的端口（默认 DD_SSH_PORT），swap 1024MB，root 密码用调用方生成的 UUID。
    另外在最后无条件 sleep 5 再 reboot：InstallNET.sh 上游结尾
    只打印 "Input 'reboot' ..." 就 exit 1，不会自动重启（上游把
    sleep 5 && reboot 注释掉了），不加这句 DD 会一直等不到新系统
    而 30 分钟超时。DD 命令和最后的 reboot 连成一条命令，用分号
    链起来（InstallNET.sh 正常走完也 exit 1，用 && 链永远跑不到
    reboot，所以必须用 ;，不能用 &&）；
    装失败时 reboot 只是原地重启回原系统，不会丢机器。
    返回带 #!/bin/bash 头的脚本字符串。

    安全（S6）：
      - 不再用 wget --no-check-certificate：改 curl 走 HTTPS
        （--proto '=https' + TLS 1.2），下载后先验 SHA256 再执行，
        hash 对不上拒绝执行并原地重启回原系统（不跑不可信脚本）。
      - root 密码先过 validate_dd_password() 严格字符集校验（含 '
        换行 : 等注入字符直接抛 ValueError），再用 shlex.quote() 包一层
        （校验过的密码不可能逃出引号；quote 是第二道防线）。

    接口说明（Bot 组 tgbot/boot_form.py 调用方注意）：
      - 调用 build_dd_script / run_dd_init 前，密码必须是调用方生成的
        UUID 形式（十六进制 + 连字符）；含 ' " : ; & | $ ` \\ < > ( )
        空白或控制字符的密码，validate_dd_password() 直接抛 ValueError，
        调用方应重新生成，不要尝试转义后传入。
      - 本函数只负责 oci/dd_init.py 侧的校验与引用；Bot 端表单校验
        （长度、字符集提示）由 tgbot/boot_form.py 侧实现，两边字符集
        以这里的 _DD_PASSWORD_FORBIDDEN 为准。
    """
    ensure_dd_enabled()
    validate_dd_password(root_password)
    ssh_port = normalize_ssh_port(ssh_port)
    expected_hash = _installnet_sha256()
    quoted_password = shlex.quote(root_password)
    # v2.42.0：DD 脚本在 InstallNET 跑完后、reboot 之前多做三件事
    # （2026-12-07 web-g35 实测：触发成功、但实例重启后卡在安装器
    # 起不来的阶段，SOFTRESET 也救不回来）：
    #   P0：把 GRUB 持久默认启动项恢复回原来的 Ubuntu 入口。恢复分
    #     三层（任一步失败都不阻断 reboot）：saved_entry、
    #     /etc/default/grub 的 GRUB_DEFAULT、grub.cfg 里已烘焙的数字
    #     默认项（只碰数字行，${next_entry} 行不动）。
    #   P1：每步写带时间戳的进度行（stdout → /root/mbot-dd.log，
    #     触发侧在 reboot 前读回最后一行）。
    #   P1：校验安装器文件（/boot/vmlinuz 与 /boot/initrd.img 存在
    #     且非空，且与 /tmp 下载件一致）与 grub.cfg 里的安装器菜单项；
    #     不合格不进安装器，写 /root/mbot-dd-failed 标记、清掉一次性
    #     启动项，直接 reboot 回原系统，watcher 读到标记即按失败处理。
    # v2.42.1 修正 P0 的设计前提（2026-12-07 审计 + 真机复现结论，
    #   见 ~/workspace/dd-p0p1-audit.md）：旧注释称 InstallNET“改
    #   GRUB_DEFAULT + grub2-set-default + 一次性 grub2-reboot”是错的——
    #   Ubuntu 实际走 InstallNET 的 Debian isGrub1 分支：它只把安装器
    #   菜单项插到 grub.cfg 第 0 项，不改 /etc/default/grub、不调
    #   grub-set-default、不调 grub-reboot；安装器能启动只因菜单项是
    #   第 0 项且烘焙默认本来就是 0。实测状态下 P0 恢复是无操作
    #   （GRUB_DEFAULT 0→0，grub.cfg 只多一个前导空格）；P0 只在
    #   RedHat 式路径（InstallNET 真改了数字默认项）下才有事可做，
    #   在此保留作无害的安全网，运行时行为一律不动。
    # DD 命令本身（-debian 13、端口、密码、swap）与“InstallNET 正常
    # 走完也 exit 1，所以用 ; 链 sleep 5; reboot、不能用 &&”一律不动。
    lines = [
        "#!/bin/bash",
        "# mbot-dd.sh：经 SSH 触发的 DD 脚本（见 oci/dd_init.py "
        "build_dd_script）。",
        "# 进度行写进 stdout（触发侧 nohup 重定向到 "
        "/root/mbot-dd.log）。",
        "_dd_log() { echo \"[$(date -u '+%Y-%m-%dT%H:%M:%SZ')] $1\"; }",
        "# 上次失败残留的标记先清掉（watcher 只认本次运行写的标记）。",
        f"rm -f {DD_FAILED_MARKER_PATH}",
        "_dd_log \"DD start: downloading InstallNET.sh\"",
        "# v2.42.1 P0 前提修正：Ubuntu 上 InstallNET 走 Debian isGrub1",
        "# 分支，只把安装器菜单项插到 grub.cfg 第 0 项，不改 GRUB_DEFAULT、",
        "# 不调 grub-set-default、不调 grub-reboot；安装器能启动只因菜单项",
        "# 是第 0 项且烘焙默认本来就是 0。先记下原默认启动项，InstallNET",
        "# 跑完后恢复；在该状态下恢复是无操作（GRUB_DEFAULT 0→0），只在",
        "# RedHat 式路径（InstallNET 真改了默认项）下才起作用，保留作",
        "# 无害的安全网，运行时行为不动。",
        "DD_ORIG_DEFAULT=\"$(grep -E '^GRUB_DEFAULT=' /etc/default/grub "
        "2>/dev/null | head -n 1 | cut -d= -f2- | tr -d '\"' | tr -d \"'\")\"",
        "[ -z \"$DD_ORIG_DEFAULT\" ] && DD_ORIG_DEFAULT=\"0\"",
        "DD_ORIG_SAVED=\"\"",
        "for _dd_env in grub2-editenv grub-editenv; do",
        "  if command -v \"$_dd_env\" >/dev/null 2>&1; then",
        "    DD_ORIG_SAVED=\"$(\"$_dd_env\" list 2>/dev/null "
        "| sed -n 's/^saved_entry=//p')\"",
        "    [ -n \"$DD_ORIG_SAVED\" ] && break",
        "  fi",
        "done",
        "_dd_log \"saved original GRUB default: $DD_ORIG_DEFAULT\"",
        "if curl -fsSL --proto '=https' --tlsv1.2 -o InstallNET.sh "
        f"'{DD_INSTALLNET_URL}'; then",
        "  _dd_log \"curl InstallNET.sh ok\"",
        "else",
        "  _dd_log \"curl InstallNET.sh FAILED\"",
        "fi",
        "if ! echo '" + expected_hash + "  InstallNET.sh'"
        " | sha256sum -c -; then "
        "echo 'InstallNET.sh SHA256 校验失败，拒绝执行'; "
        f"echo '{DD_FAILED_MARKER_PREFIX} InstallNET.sh SHA256 mismatch' "
        f"> {DD_FAILED_MARKER_PATH}; "
        "_dd_log \"InstallNET.sh SHA256 FAILED, rebooting back to "
        "original system\"; "
        "sleep 5; reboot; exit 1; fi",
        "_dd_log \"InstallNET.sh SHA256 ok\"",
        "chmod a+x InstallNET.sh",
        f"bash InstallNET.sh -{DD_OS} {DD_VERSION}"
        f' -port "{ssh_port}" -pwd {quoted_password}'
        f' -swap "{DD_SWAP_MB}"',
        "DD_INSTALLNET_RC=$?",
        "_dd_log \"InstallNET exit code: $DD_INSTALLNET_RC\"",
        "# ---- P0：恢复 GRUB 持久默认启动项（任一步失败都不阻断 reboot）----",
        "_dd_restore_grub_default() {",
        "  if [ -n \"$DD_ORIG_SAVED\" ]; then",
        "    for _dd_cmd in grub2-set-default grub-set-default; do",
        "      if command -v \"$_dd_cmd\" >/dev/null 2>&1; then",
        "        \"$_dd_cmd\" \"$DD_ORIG_SAVED\" >/dev/null 2>&1 && break",
        "      fi",
        "    done",
        "  fi",
        "  if [ -f /etc/default/grub ]; then",
        "    case \"$DD_ORIG_DEFAULT\" in",
        "      saved) _dd_line=\"GRUB_DEFAULT=saved\" ;;",
        "      *[!0-9]*) _dd_line=\"GRUB_DEFAULT=\\\"$DD_ORIG_DEFAULT\\\"\" ;;",
        "      *) _dd_line=\"GRUB_DEFAULT=$DD_ORIG_DEFAULT\" ;;",
        "    esac",
        "    _dd_tmp=\"$(mktemp)\"",
        "    if grep -v '^GRUB_DEFAULT=' /etc/default/grub "
        "> \"$_dd_tmp\" 2>/dev/null; then",
        "      printf '%s\\n' \"$_dd_line\" >> \"$_dd_tmp\"",
        "      cat \"$_dd_tmp\" > /etc/default/grub 2>/dev/null || true",
        "    fi",
        "    rm -f \"$_dd_tmp\"",
        "  fi",
        "  for _dd_cfg in /boot/grub/grub.cfg /boot/grub2/grub.cfg; do",
        "    [ -f \"$_dd_cfg\" ] || continue",
        "    if [ \"$DD_ORIG_DEFAULT\" = \"saved\" ]; then",
        "      sed -i 's|^[[:space:]]*set default=\"[0-9][0-9]*\"|   "
        "set default=\"${saved_entry}\"|' \"$_dd_cfg\" 2>/dev/null || true",
        "    else",
        "      case \"$DD_ORIG_DEFAULT\" in",
        "        *[!0-9]*|\"\") : ;;",
        "        *) sed -i \"s|^[[:space:]]*set default=\\\"[0-9][0-9]*\\\"|"
        "   set default=\\\"$DD_ORIG_DEFAULT\\\"|\" \"$_dd_cfg\" "
        "2>/dev/null || true ;;",
        "      esac",
        "    fi",
        "  done",
        "}",
        "_dd_restore_grub_default",
        "_dd_log \"GRUB default restored to: $DD_ORIG_DEFAULT\"",
        "# ---- P1：安装器文件与菜单项校验（不合格不进安装器）----",
        "# v2.42.1 真实校验：只看存在/非空不够——下载本身坏了（错误页、",
        "# 截断、错内容）时 /boot 与 /tmp 两边一起坏，同源 cmp 照样通过",
        "# （2026-12-07 web-g36 黑屏最可信的解释）。所以另加文件头",
        "# magic 与大小下限校验：vmlinuz 须是 Linux kernel ARM64",
        "# （Image 头偏移 56 处 magic \"ARMd\"，原始或 gzip 包裹均认）、",
        "# initrd.img 须是 gzip（头两字节 1f 8b）且 gzip -t 完整；两者",
        "# 均须大于下限（实测内核 30–37MB、initrd 42–43MB）。原有的",
        "# 存在/非空/cmp 仍保留作附加检查。跨发行版：只用 od/gzip/stat/",
        "# cmp 等通用工具，不硬编码只适用于 Debian 的路径。不合格时",
        "# _dd_files_reason 记下具体原因，供失败分支写进标记与日志。",
        "_dd_installer_files_ok() {",
        "  _dd_files_reason=\"\"",
        "  [ -s /boot/vmlinuz ] || "
        "{ _dd_files_reason=\"vmlinuz missing or empty\"; return 1; }",
        "  [ -s /boot/initrd.img ] || "
        "{ _dd_files_reason=\"initrd.img missing or empty\"; return 1; }",
        "  _dd_size=\"$(stat -c%s /boot/vmlinuz 2>/dev/null || echo 0)\"",
        "  [ \"$_dd_size\" -ge " + str(DD_INSTALLER_MIN_KERNEL_BYTES) +
        " ] || { _dd_files_reason=\"vmlinuz too small\"; return 1; }",
        "  _dd_size=\"$(stat -c%s /boot/initrd.img 2>/dev/null || echo 0)\"",
        "  [ \"$_dd_size\" -ge " + str(DD_INSTALLER_MIN_INITRD_BYTES) +
        " ] || { _dd_files_reason=\"initrd.img too small\"; return 1; }",
        "  _dd_magic=\"$(od -An -tx1 -j 56 -N 4 /boot/vmlinuz 2>/dev/null "
        "| tr -d ' \\n')\"",
        "  if [ \"$_dd_magic\" != \"41524d64\" ]; then",
        "    if [ \"$(od -An -tx1 -N 2 /boot/vmlinuz 2>/dev/null "
        "| tr -d ' \\n')\" = \"1f8b\" ]; then",
        "      _dd_magic=\"$(gzip -dc /boot/vmlinuz 2>/dev/null "
        "| od -An -tx1 -j 56 -N 4 | tr -d ' \\n')\"",
        "    fi",
        "    [ \"$_dd_magic\" = \"41524d64\" ] || "
        "{ _dd_files_reason=\"vmlinuz is not a Linux kernel ARM64 Image "
        "(bad magic)\"; return 1; }",
        "  fi",
        "  [ \"$(od -An -tx1 -N 2 /boot/initrd.img 2>/dev/null "
        "| tr -d ' \\n')\" = \"1f8b\" ] || "
        "{ _dd_files_reason=\"initrd.img is not gzip (bad magic)\"; "
        "return 1; }",
        "  gzip -t /boot/initrd.img 2>/dev/null || "
        "{ _dd_files_reason=\"initrd.img gzip integrity check failed\"; "
        "return 1; }",
        "  if [ -s /tmp/vmlinuz ] && [ -s /tmp/initrd.img ]; then",
        "    cmp -s /boot/vmlinuz /tmp/vmlinuz || "
        "{ _dd_files_reason=\"vmlinuz differs from downloaded copy\"; "
        "return 1; }",
        "    cmp -s /boot/initrd.img /tmp/initrd.img || "
        "{ _dd_files_reason=\"initrd.img differs from downloaded copy\"; "
        "return 1; }",
        "  fi",
        "  return 0",
        "}",
        "_dd_menuentry_missing=0",
        "_dd_cfg_found=0",
        "for _dd_cfg in /boot/grub/grub.cfg /boot/grub2/grub.cfg; do",
        "  [ -f \"$_dd_cfg\" ] || continue",
        "  _dd_cfg_found=1",
        "  grep -q \"menuentry 'Install \" \"$_dd_cfg\" 2>/dev/null "
        "|| _dd_menuentry_missing=1",
        "done",
        "# v2.42.1：grub.cfg 语法校验——菜单项存在不等于 grub.cfg 可引导，",
        "# 只 grep 字符串会放行写坏的 grub.cfg（括号失配、插入错位）。",
        "# 系统有 grub-script-check 就跑它做语法校验，不通过即判失败；",
        "# 没有该命令的系统跳过（不阻断），只靠菜单项 grep。",
        "_dd_grub_check_ok=1",
        "for _dd_cfg in /boot/grub/grub.cfg /boot/grub2/grub.cfg; do",
        "  [ -f \"$_dd_cfg\" ] || continue",
        "  if command -v grub-script-check >/dev/null 2>&1; then",
        "    grub-script-check \"$_dd_cfg\" 2>/dev/null "
        "|| _dd_grub_check_ok=0",
        "  fi",
        "done",
        "if _dd_installer_files_ok && "
        "[ \"$_dd_cfg_found\" = \"0\" -o \"$_dd_menuentry_missing\" = \"0\" ] "
        "&& [ \"$_dd_grub_check_ok\" = \"1\" ]; then",
        "  _dd_log \"installer files ok, rebooting into installer\"",
        "  sleep 5; reboot",
        "else",
        "  if [ -n \"$_dd_files_reason\" ]; then",
        "    DD_FAIL_REASON=\"installer files invalid: $_dd_files_reason\"",
        "  elif [ \"$_dd_menuentry_missing\" = \"1\" ]; then",
        "    DD_FAIL_REASON=\"installer menuentry missing from grub.cfg\"",
        "  elif [ \"$_dd_grub_check_ok\" = \"0\" ]; then",
        "    DD_FAIL_REASON=\"grub.cfg failed grub-script-check\"",
        "  else",
        "    DD_FAIL_REASON=\"installer files missing, empty or mismatched "
        "(/boot/vmlinuz /boot/initrd.img)\"",
        "  fi",
        "  _dd_log \"installer check FAILED ($DD_FAIL_REASON), aborting DD\"",
        f"  echo '{DD_FAILED_MARKER_PREFIX} '\"$DD_FAIL_REASON\" "
        f"> {DD_FAILED_MARKER_PATH}",
        "  for _dd_cmd in grub2-editenv grub-editenv; do",
        "    if command -v \"$_dd_cmd\" >/dev/null 2>&1; then",
        "      \"$_dd_cmd\" unset next_entry >/dev/null 2>&1 && break",
        "    fi",
        "  done",
        "  _dd_log \"rebooting back to original system\"",
        "  sleep 5; reboot",
        "fi",
    ]
    return "\n".join(lines) + "\n"


def _read_dd_failed_marker(client):
    """读 DD 失败标记（v2.42.0 P1）：DD 脚本在安装器文件校验失败
    （或 InstallNET.sh 下载/校验失败、GRUB 菜单项未写进 grub.cfg）
    时写 /root/mbot-dd-failed 并重启回原系统；watcher 在 22 端口
    连上旧系统时读到它即知 DD 已失败，不必等 30 分钟超时。
    标记首行必须以 "DD_FAILED:" 开头才认（其它内容一律按无标记处理，
    避免把别的命令输出误认成标记）。返回标记内容，无标记/读失败
    返回 None。"""
    try:
        out, _ = _run_ssh_command(
            client,
            f"test -f {DD_FAILED_MARKER_PATH} && cat {DD_FAILED_MARKER_PATH}")
    except Exception:  # noqa: BLE001 - 读不到按无标记处理
        return None
    text = out.strip()
    if text.startswith(DD_FAILED_MARKER_PREFIX):
        return text
    return None


def _read_dd_progress(client, sleep=time.sleep, attempts=6, interval=5):
    """触发后、实例重启前读回 DD 脚本已产生的进度行（v2.42.0 P1）。

    DD 脚本把带时间戳的进度行写进 /root/mbot-dd.log；触发返回后实例
    很快就 reboot，趁这个窗口读最后一行回来（至少知道死在哪一步）。
    最多等 attempts*interval 秒（默认 30 秒）：看到 "SHA256 ok"
    （下载 + 校验完成）就提前收；读不到/读失败返回 ""，绝不阻断触发。
    """
    last = ""
    for _ in range(attempts):
        try:
            out, _ = _run_ssh_command(
                client, f"tail -n 5 {DD_SCRIPT_LOG_PATH}", timeout=15)
        except Exception:  # noqa: BLE001 - 读进度失败不阻断触发
            return last
        lines = [line.strip() for line in out.splitlines() if line.strip()]
        if lines:
            last = lines[-1]
            if "SHA256 ok" in last:
                return last
        sleep(interval)
    return last


def _load_paramiko():
    """延迟导入 Paramiko（模块被无 Paramiko 环境 import 时不炸）。"""
    import paramiko  # noqa: PLC0415 - 延迟导入，见上
    return paramiko


def _ssh_connect(public_ip, port, password, timeout=SSH_CONNECT_TIMEOUT,
                 host_key_store=None, expected_fingerprint=None):
    """用 root + 密码连 SSH，返回已连接的 client（调用方负责 close）。

    连不上抛异常（调用方按“还没好”处理并重试）。

    Host key 钉住（S6）：不再用 AutoAddPolicy（任何 host key 都接受，
    中间人可顶替）。
      - host_key_store 传了（{(ip, port): 指纹}）：按 (主机, 端口) 首次
        连接钉住指纹，之后每次比对，指纹变了抛 HostKeyChangedError；
        同一 IP 的不同端口是不同端点（DD 时 22 是旧系统、DD 端口是
        新系统，指纹本就不同，分开钉才不会误报中间人）；
      - expected_fingerprint 传了：只接受该指纹；
      - 都不传：RejectPolicy + 系统 known_hosts（只接受已知主机）。
    连接成功后还会再读一次 transport 的远端 key 指纹比对（key 已在
    known_hosts 里时 policy 不触发，比对不能只靠 policy 回调）。
    """
    paramiko = _load_paramiko()
    # store 键是 (主机, 端口)：policy 回调里 paramiko 只给 hostname，
    # 用闭包的 port 拼出同一把键，两处钉住/比对才一致。
    store_key = (public_ip, port)

    class _PinningPolicy(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            _pin_host_key(host_key_store, store_key, key,
                          expected=expected_fingerprint)

    client = paramiko.SSHClient()
    client.load_system_host_keys()
    if host_key_store is not None or expected_fingerprint is not None:
        client.set_missing_host_key_policy(_PinningPolicy())
    else:
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
    client.connect(hostname=public_ip, port=port, username="root",
                   password=password, timeout=timeout,
                   banner_timeout=timeout, auth_timeout=timeout,
                   look_for_keys=False, allow_agent=False)
    try:
        transport = client.get_transport()
        key = transport.get_remote_server_key() if transport else None
        if key is not None:
            _pin_host_key(host_key_store, store_key, key,
                          expected=expected_fingerprint)
    except HostKeyChangedError:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass
        raise
    except Exception as exc:
        # C-18（v2.31.2）：读不到指纹记一条 warning 再关连接重抛，
        # 不能静默吞掉——否则调用方拿着未核验的连接继续跑，排障也
        # 无据可查。HostKeyChangedError 已在上面单独捕获重抛，不走这里。
        logger.warning("SSH 连接 %s:%s 后读取远端 host key 指纹失败：%s",
                       public_ip, port, exc)
        try:
            client.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass
        raise
    return client


def _run_ssh_command(client, command, timeout=30):
    """在已连接的 client 上跑一条命令，返回 (stdout, stderr)。"""
    _, stdout, stderr = client.exec_command(command, timeout=timeout)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    return out, err


def _parse_os_release_fields(text):
    """解析 /etc/os-release 文本，返回 {键: 值}（值去引号）。

    /etc/os-release 里 VERSION_ID 可能是 13（不带引号）也可能是
    "13"（带引号），两种写法都要认；不要用子串匹配（如
    '"VERSION_ID=\\"13\\"" in out'），否则不带引号的写法会被误判
    为不是 Debian 13。_is_debian13 与 verify_password_login 共用
    这一份解析逻辑（L3）。
    """
    fields = {}
    for line in text.splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            fields[key.strip()] = value.strip().strip('"').strip("'")
    return fields


def _is_debian13(client):
    """检查实例系统是否为 Debian 13（读 /etc/os-release）。"""
    try:
        out, _ = _run_ssh_command(client, "cat /etc/os-release")
    except Exception:  # noqa: BLE001 - 读不到按没装好处理
        return False
    fields = _parse_os_release_fields(out)
    return fields.get("ID") == "debian" and fields.get("VERSION_ID") == "13"


def upload_files(public_ip, password, files, port=DD_SSH_PORT,
                 timeout=SSH_CONNECT_TIMEOUT, host_key_store=None,
                 expected_fingerprint=None):
    """DD 完成后用 root 密码 SSH（SFTP）把文件传到实例上。

    files 是列表，每项是 dict：{"local": 本地路径, "remote": 目标路径,
    "mode": 权限（可选，默认 0644）} 或 {"content": 文本内容,
    "remote": 目标路径, "mode": 权限（可选）}。DD 初始化脚本要用的
    文件（流量看门狗、安全守护脚本、自动升级脚本、Bark 配置）靠这个
    传上去，而不是把大段代码塞进初始化脚本字符串里。
    expected_fingerprint：预期 host key 指纹（见 run_dd_init），传了
    只接受该指纹。返回 (uploaded_count, error_or_None)。
    """
    if not files:
        return 0, None
    try:
        client = _ssh_connect(public_ip, port, password, timeout=timeout,
                             host_key_store=host_key_store,
                             expected_fingerprint=expected_fingerprint)
    except Exception as exc:  # noqa: BLE001 - 连不上就报给调用方
        return 0, f"SSH 连接失败：{exc}"
    try:
        sftp = client.open_sftp()
    except Exception as exc:  # noqa: BLE001 - SFTP 打不开就报给调用方
        try:
            client.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass
        return 0, f"SFTP 打开失败：{exc}"
    uploaded = 0
    try:
        for entry in files:
            remote = entry.get("remote")
            mode = entry.get("mode", 0o644)
            if not remote:
                continue
            try:
                if "content" in entry:
                    # Write content via a temp file (SFTP has no direct
                    # write-string). 内容经临时文件写（SFTP 没有直接写字符串）。
                    import tempfile
                    fd, tmp = tempfile.mkstemp()
                    try:
                        with os.fdopen(fd, "w", encoding="utf-8") as f:
                            f.write(entry["content"])
                        sftp.put(tmp, remote)
                    finally:
                        try:
                            os.unlink(tmp)
                        except OSError:
                            pass
                else:
                    sftp.put(entry["local"], remote)
                try:
                    sftp.chmod(remote, mode)
                except Exception:  # noqa: BLE001 - chmod 失败不阻断
                    pass
                uploaded += 1
            except Exception as exc:  # noqa: BLE001 - 单个文件失败就停
                return uploaded, f"传文件 {remote} 失败：{exc}"
        return uploaded, None
    finally:
        try:
            sftp.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass
        try:
            client.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass


def add_ssh_keys(public_ip, password, keys, port=DD_SSH_PORT,
                 timeout=SSH_CONNECT_TIMEOUT, host_key_store=None,
                 expected_fingerprint=None):
    """DD 完成后用 root 密码 SSH 进去，把公钥追加到 authorized_keys.

    DD 会抹掉开机时 cloud-init 塞的 SSH 公钥（只剩 root 密码能登），
    不补回去看门狗 / CPU 检测 / 一键 SSH 全都连不上。幂等地追加
    （已在文件里的跳过）；返回 (added_count, error_or_None)。
    keys 是公钥字符串列表（用户 keys + guard 公钥）。
    expected_fingerprint：预期 host key 指纹（见 run_dd_init），传了
    只接受该指纹。

    安全（C-16 + G-02，v2.31.2）：
      - 先逐条严格校验公钥格式（validate_ssh_public_key：类型 +
        base64 体 + 可选注释，拒绝换行/控制字符），含 ' + $(...) 或
        换行的伪造 key 在连 SSH 之前就被拒绝，绝不拼进远程命令；
      - 校验过的 key 用 shlex.quote() 引用，不用 repr()——repr() 在
        含 ' 时改用双引号包裹，$(...) 会被远程 shell 执行；
      - 去重用 grep -Fq 字面匹配——marker 是 base64 体前 40 字符，
        含 + 时旧 grep -q 会把它当正则量词误判已存在、导致公钥漏加。
    """
    keys = [k.strip() for k in (keys or []) if k and k.strip()]
    if not keys:
        return 0, None
    for index, key in enumerate(keys, start=1):
        try:
            validate_ssh_public_key(key)
        except ValueError as exc:
            return 0, f"第 {index} 条 SSH 公钥格式无效，已拒绝：{exc}"
    try:
        client = _ssh_connect(public_ip, port, password, timeout=timeout,
                             host_key_store=host_key_store,
                             expected_fingerprint=expected_fingerprint)
    except Exception as exc:  # noqa: BLE001 - 连不上就报给调用方
        return 0, f"SSH 连接失败：{exc}"
    try:
        added = 0
        for key in keys:
            parts = key.split()
            marker = parts[1][:40]
            # Single-quoted marker is safe (base64 has no quote); the key
            # itself goes through shlex.quote() so any quote in it is escaped.
            # marker 是 base64 无引号；key 本身用 shlex.quote() 转义后写进命令。
            # The shell prints ADDED only when it actually appends.
            # 只有真正追加时才打印 ADDED，已存在时打印 EXISTS。
            cmd = (
                "mkdir -p /root/.ssh && chmod 700 /root/.ssh && "
                "touch /root/.ssh/authorized_keys && "
                "chmod 600 /root/.ssh/authorized_keys && "
                f"if grep -Fq '{marker}' /root/.ssh/authorized_keys; then "
                f"echo EXISTS; else echo {shlex.quote(key)} >> /root/.ssh/authorized_keys && echo ADDED; fi"
            )
            try:
                out, _err = _run_ssh_command(client, cmd, timeout=30)
            except Exception as exc:  # noqa: BLE001 - 单条失败不拖垮其余
                return added, f"写公钥失败：{exc}"
            if "ADDED" in out:
                added += 1
        return added, None
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass


def wait_for_dd(public_ip, password, port=DD_SSH_PORT,
                timeout=DD_WAIT_TIMEOUT_SECONDS,
                poll_interval=DD_WAIT_POLL_SECONDS,
                sleep=time.sleep, stop_event=None,
                host_key_store=None, on_host_key_mismatch=None,
                expected_fingerprint=None, on_dd_failed=None):
    """等 DD 完成：目标端口能用 DD 密码 SSH 登录且系统是 Debian 13。

    每轮按（目标端口 → 22）顺序试：目标端口是 DD 时 InstallNET 与
    加固脚本设的端口；回落 22 是兜底（DD 还没改端口、或端口被改回
    默认时仍能等到）。返回 True（DD 完成）或 False（超时/被取消）。
    期间不抛异常，连接失败都按“还没好”处理继续轮询。
    host_key_store 传了则每次连接都按 (主机, 端口) 钉住/比对 host key
    指纹：同一端点指纹变了立即停轮询（可能中间人），调
    on_host_key_mismatch(public_ip) 告警后返回 False（不等超时）。
    目标端口与 22 回落端口分开钉——DD 时 22 是旧系统、目标端口是
    新系统，指纹不同是重装的正常结果，不会误报。
    expected_fingerprint 传了则只接受该指纹（优先于 host_key_store
    的首次钉住，见 run_dd_init）。
    on_dd_failed(public_ip, reason)（v2.42.0 P1）：22 端口连上旧系统
    且读到 DD 失败标记（/root/mbot-dd-failed，DD 脚本在安装器文件
    校验失败时写下并重启回原系统）时调一次，随即返回 False——
    DD 已明确失败，不必等 30 分钟超时。
    """
    store = host_key_store if host_key_store is not None else {}
    ports = _ssh_ports_to_try(port)
    deadline = time.monotonic() + timeout
    while True:
        if stop_event is not None and stop_event.is_set():
            return False
        for try_port in ports:
            try:
                client = _ssh_connect(public_ip, try_port, password,
                                      host_key_store=store,
                                      expected_fingerprint=expected_fingerprint)
                try:
                    if _is_debian13(client):
                        return True
                    # 22 端口是原系统：连上了却不是 Debian 13 时，看
                    # DD 脚本是否留下了失败标记（安装器文件校验失败、
                    # 已重启回原系统）。标记只认 "DD_FAILED:" 开头。
                    if try_port == DD_TRIGGER_SSH_PORT:
                        reason = _read_dd_failed_marker(client)
                        if reason is not None:
                            if on_dd_failed is not None:
                                try:
                                    on_dd_failed(public_ip, reason)
                                except Exception:  # noqa: BLE001 - 回调失败不拖垮流程
                                    pass
                            return False
                finally:
                    client.close()
            except HostKeyChangedError as exc:
                logger.warning("DD 等待中止：主机 %s host key 指纹变化：%s",
                               public_ip, exc)
                if on_host_key_mismatch is not None:
                    try:
                        on_host_key_mismatch(public_ip)
                    except Exception:  # noqa: BLE001 - 告警回调失败不拖垮流程
                        pass
                return False
            except Exception as exc:  # noqa: BLE001 - 连不上就是还没好
                logger.debug("DD 等待中 SSH 未通 %s:%s：%s",
                             public_ip, try_port, exc)
        if time.monotonic() >= deadline:
            return False
        sleep(poll_interval)


def run_init_script(public_ip, password, script_content,
                    port=DD_SSH_PORT,
                    timeout=INIT_RUN_TIMEOUT_SECONDS,
                    poll_interval=INIT_RUN_POLL_SECONDS,
                    sleep=time.sleep, stop_event=None,
                    host_key_store=None, expected_fingerprint=None):
    """把初始化脚本传到实例上后台执行，等完成标记。

    返回 (ok, exit_code, log_tail)：ok 为 True 表示脚本跑完且退出码
    为 0；exit_code 为 None 表示超时/被取消。脚本以 nohup 后台跑，
    日志写 INIT_LOG_PATH，跑完写 INIT_DONE_PATH（内容为退出码）。
    初始化脚本收到端口当第 1 个参数（$1）：dd_security.sh 用它当
    目标端口（不传时脚本自己默认）；用户自己的脚本忽略 $1 即可。
    expected_fingerprint：预期 host key 指纹（见 run_dd_init），传了
    只接受该指纹。
    """
    port = validate_ssh_port(port)
    paramiko = _load_paramiko()
    client = _ssh_connect(public_ip, port, password,
                        host_key_store=host_key_store,
                        expected_fingerprint=expected_fingerprint)
    try:
        sftp = client.open_sftp()
        try:
            with sftp.file(INIT_SCRIPT_PATH, "w") as f:
                f.write(script_content)
            sftp.chmod(INIT_SCRIPT_PATH, 0o755)
        finally:
            sftp.close()
        # 后台跑：日志与退出码落盘，调用方轮询完成标记。
        # 用户的初始化脚本通常会在最后关掉密码登录（只留密钥），那样
        # 开机时给的 root 密码就没用了，而且轮询完成标记的 SSH 也会断
        # （误报超时）。所以脚本跑完后强制把密码登录开回来
        # （PermitRootLogin yes + PasswordAuthentication yes，reload
        # sshd），退出码仍取用户脚本的，失败上报不受影响。
        inner = (
            f"bash {INIT_SCRIPT_PATH} {port} > {INIT_LOG_PATH} 2>&1; "
            "CODE=$?; "
            "printf \"PermitRootLogin yes\\nPasswordAuthentication yes\\n\" "
            f"> {ROOT_LOGIN_CONF}; "
            "systemctl reload ssh || systemctl reload sshd || true; "
            f"echo $CODE > {INIT_DONE_PATH}"
        )
        _run_ssh_command(
            client,
            f"nohup bash -c '{inner}' >/dev/null 2>&1 &")
    finally:
        client.close()
    deadline = time.monotonic() + timeout
    while True:
        if stop_event is not None and stop_event.is_set():
            return False, None, ""
        try:
            client = _ssh_connect(public_ip, port, password,
                        host_key_store=host_key_store,
                        expected_fingerprint=expected_fingerprint)
            try:
                out, _ = _run_ssh_command(
                    client, f"test -f {INIT_DONE_PATH} && cat {INIT_DONE_PATH}")
                if out.strip() != "":
                    code = int(out.strip().split()[0])
                    log_out, _ = _run_ssh_command(
                        client, f"tail -n 50 {INIT_LOG_PATH}")
                    return code == 0, code, log_out
            finally:
                client.close()
        except HostKeyChangedError as exc:
            # 指纹变了：停轮询（可能中间人），不继续等。
            logger.warning("初始化轮询中止：主机 %s host key 指纹变化：%s",
                           public_ip, exc)
            return False, None, ""
        except Exception as exc:  # noqa: BLE001 - 轮询失败继续等
            logger.debug("初始化轮询失败 %s：%s", public_ip, exc)
        if time.monotonic() >= deadline:
            return False, None, ""
        sleep(poll_interval)


def verify_password_login(public_ip, password, port=DD_SSH_PORT,
                          require_dropin=True, host_key_store=None,
                          expected_fingerprint=None):
    """初始化完成后验证：用 root 密码 SSH 登录，确认密码登录可用且系统就绪。

    登录本身即证明密码可用；再读状态（Debian 13、sshd 运行中、
    drop-in 含 PasswordAuthentication yes）。返回 (ok, detail)，
    detail 是给通知用的状态说明。登录失败或状态不符都返回 False
    （脚本本身已跑完，验证失败只影响通知里的提醒，不改 init 结果）。

    require_dropin=False 时不要求 drop-in 存在：没跑初始化脚本时
    DD 后的系统里没有这份 drop-in，但 InstallNET 装好的系统本身已
    开密码登录，SSH 登录成功即证明可用。
    expected_fingerprint：预期 host key 指纹（见 run_dd_init），传了
    只接受该指纹。
    """
    try:
        client = _ssh_connect(public_ip, port, password,
                        host_key_store=host_key_store,
                        expected_fingerprint=expected_fingerprint)
    except Exception as exc:  # noqa: BLE001 - 登录失败即验证不通过
        return False, f"密码 SSH 登录失败：{exc}"
    try:
        cmd = ("grep -E '^(ID|VERSION_ID)=' /etc/os-release; "
               "systemctl is-active ssh || systemctl is-active sshd")
        if require_dropin:
            cmd += f"; grep -h PasswordAuthentication {ROOT_LOGIN_CONF}"
        out, _ = _run_ssh_command(client, cmd)
    except Exception as exc:  # noqa: BLE001 - 读状态失败即验证不通过
        return False, f"读实例状态失败：{exc}"
    finally:
        client.close()
    fields = _parse_os_release_fields(out)
    ok = (fields.get("ID") == "debian"
          and fields.get("VERSION_ID") == "13"
          and "active" in out)
    if require_dropin:
        ok = ok and "PasswordAuthentication yes" in out
    if ok:
        return True, "root 密码登录已验证可用，sshd 运行中。"
    return False, f"状态不符：{out.strip()}"


def run_dd_init(public_ip, password, init_script, instance_name="",
                port=DD_SSH_PORT, on_event=None, stop_event=None,
                ssh_keys=None, files=None, expected_fingerprint=None):
    """DD 等待 + 初始化执行的完整流程（同步，会阻塞到结束）。

    ssh_keys：DD 完成后要补回 authorized_keys 的公钥字符串列表
    （用户 keys + guard 公钥）。DD 会抹掉开机时 cloud-init 塞的
    公钥，不补看门狗 / CPU 检测全连不上；补钥匙失败不阻断初始化，
    只写进通知提醒用户手动补。
    files：DD 完成后要传到实例上的文件列表（见 upload_files：每项
    {"local"/"content", "remote", "mode"}，如流量看门狗、安全守护
    脚本、Bark 配置）。传文件失败不阻断初始化，只写进通知提醒。
    init_script 为空时只等 DD 完成并验证系统就绪（不跑脚本），同样
    发 DD 完成与初始化完成通知。on_event(event_type, message)：进度
    回调，event_type 为 "dd_done" / "init_started" / "init_done" /
    "init_failed" / "dd_timeout" / "init_timeout"。返回 True（初始化
    成功）或 False。
    expected_fingerprint：DD 后新系统的预期 SSH host key 指纹
    （2026-11-30 审计 M15）：传了则全程只接受该指纹，指纹不符立即
    停轮询；不传时仍用首次连接钉住（TOFU），但先记一条告警日志并
    发 "dd_host_key_unpinned" 事件，明确告诉用户这次 DD 没有 pin、
    请核对任务日志里的首次连接——而不是静默 TOFU。注意：OCI 没有
    提供“DD 后新系统 host key 指纹”的接口（DD 会重装系统、重新生成
    host key，DD 前旧系统的指纹作废），所以当前两个调用方
    （web/tasks.py、tgbot/handlers_extra.py）都拿不到预期指纹、只能
    传 None；等以后有可信的指纹来源（例如从 DD 镜像元数据或首次连接
    后人工核对入库）时再由调用方传入。
    """
    ensure_dd_enabled()
    def _emit(event_type, message):
        if on_event is not None:
            try:
                on_event(event_type, message)
            except Exception as exc:  # noqa: BLE001 - 回调失败不拖垮流程
                logger.warning("DD 回调失败：%s", exc)

    _emit("dd_waiting", f"实例 {instance_name}（{public_ip}）DD 进行中，"
                        "等待 Debian 13 就绪……")
    if expected_fingerprint is None:
        # 无预期指纹：明确告警（日志 + 事件进任务日志），不静默 TOFU。
        logger.warning(
            "DD 未提供预期 host key 指纹：实例 %s（%s）将用首次连接钉住"
            "（TOFU），请核对首次连接的指纹", instance_name, public_ip)
        _emit("dd_host_key_unpinned",
              f"实例 {instance_name}（{public_ip}）未提供预期 SSH host "
              "key 指纹，DD 等待用首次连接钉住（TOFU）；请核对该实例"
              "首次连接的 host key 指纹，确认无中间人。")
    # 整条 DD 流程共用一个 host key 钉住表：wait_for_dd 首次连上即钉住
    # 指纹，后续补公钥/传文件/跑脚本/验证全程比对，指纹变了立即停。
    # 表按 (IP, 端口) 钉住：等 DD 时会先连上 22（旧系统）再连上目标
    # 端口（新系统），两端指纹不同是重装的正常结果，分开钉才不会误报。
    host_key_store = {}
    host_key_changed = []
    # v2.42.0 P1：DD 脚本安装器文件校验失败时写失败标记、重启回原系统，
    # watcher 读到标记即发 dd_trigger_failed（调用方已按失败双通道通知，
    # 复用该事件，不新增事件类型），不再等 30 分钟超时。
    dd_failed = []

    def _on_dd_failed(_ip, reason):
        dd_failed.append(reason)
        _emit("dd_trigger_failed",
              f"实例 {instance_name}（{public_ip}）DD 失败：{reason}，"
              "已重启回原系统，未进安装器。")

    def _on_host_key_mismatch(_ip):
        host_key_changed.append(True)
        _emit("dd_host_key_changed",
              f"实例 {instance_name}（{public_ip}）SSH host key 指纹变化"
              "（可能中间人攻击），已停止 DD 等待，请人工核查后再试。")

    if not wait_for_dd(public_ip, password, port=port,
                       stop_event=stop_event,
                       host_key_store=host_key_store,
                       on_host_key_mismatch=_on_host_key_mismatch,
                       expected_fingerprint=expected_fingerprint,
                       on_dd_failed=_on_dd_failed):
        if dd_failed:
            return False
        if host_key_changed:
            return False
        _emit("dd_timeout", f"实例 {instance_name}（{public_ip}）DD 等待"
                            "超时（30 分钟），未检测到 Debian 13。")
        return False
    # C-15（v2.31.2）：把钉住的首次连接指纹写进 DD 完成通知，供用户事后
    # 比对（DD 流程不暂停；OCI 不提供 DD 后主机密钥指纹查询接口，
    # expected_fingerprint=None 是文档写明的取舍，见本函数 docstring）。
    # 指纹本身是公开可比对的值，不是凭据，可进通知。传了预期指纹时
    # 写“与预期一致”，否则写首次连接钉住的值。两路调用方
    # （web/tasks.py、tgbot/handlers_extra.py）都原样转发这里的
    # message，所以指纹只在这里拼一次，两边通知都有。
    # 钉住的指纹按 (IP, 端口) 取：优先取 DD 目标端口那把（wait_for_dd
    # 在该端口连上 Debian 时钉住），回落 22 的那把只在目标端口没钉住
    # 时用（DD 没改端口、仍走 22 的兜底情形）。
    _pinned_fp = (host_key_store.get((public_ip, port))
                  or host_key_store.get((public_ip, 22))
                  or expected_fingerprint or "")
    if expected_fingerprint is not None and _pinned_fp:
        fp_note = (f"SSH host key 指纹（与预期一致）："
                   f"{_format_fingerprint(_pinned_fp)}，"
                   "请与实例实际指纹比对，确认无中间人。")
    elif _pinned_fp:
        fp_note = (f"SSH host key 指纹（首次连接钉住，未提供预期指纹）："
                   f"{_format_fingerprint(_pinned_fp)}，"
                   "请与实例实际指纹比对，确认无中间人。")
    else:
        fp_note = ""
    # DD done: re-add SSH public keys (DD wiped the boot-time authorized_keys, leaving only password login). DD 完成：把公钥补回 authorized_keys（DD 抹掉了开机时塞的公钥，只剩密码能登）；补失败不阻断初始化，只提醒。
    keys_note = ""
    if ssh_keys:
        added, key_err = add_ssh_keys(public_ip, password, ssh_keys,
                                      port=port,
                                      host_key_store=host_key_store,
                                      expected_fingerprint=expected_fingerprint)
        if key_err:
            keys_note = f"公钥补回失败（{key_err}），看门狗与一键 SSH 可能连不上，请手动把公钥加进 /root/.ssh/authorized_keys。"
        elif added:
            keys_note = f"已把 {added} 条 SSH 公钥补回 authorized_keys。"
        else:
            keys_note = "SSH 公钥已在 authorized_keys 里，无需补回。"
    # Upload files (traffic watchdog, guard script, Bark config, ...).
    # 传文件（流量看门狗、安全守护脚本、Bark 配置等）；失败不阻断，只提醒。
    if files:
        uploaded, file_err = upload_files(public_ip, password, files,
                                          port=port,
                                          host_key_store=host_key_store,
                                          expected_fingerprint=expected_fingerprint)
        if file_err:
            keys_note += f"文件上传失败（{file_err}），部分安全功能可能没装上。"
        elif uploaded:
            keys_note += f"已传 {uploaded} 个安全文件到实例。"
    if not init_script:
        # 无初始化脚本：DD 已完成，只验证系统就绪（密码登录可用、sshd
        # 运行中），同样发完成通知。No init script: DD is done; verify
        # the system is ready and notify.
        _emit("dd_done", f"实例 {instance_name}（{public_ip}）DD 完成，"
                         f"Debian 13 已就绪，无初始化脚本。{fp_note}")
        verified, detail = verify_password_login(
            public_ip, password, port=port, require_dropin=False,
            host_key_store=host_key_store,
            expected_fingerprint=expected_fingerprint)
        if verified:
            _emit("init_done", f"实例 {instance_name}（{public_ip}）DD 完成，"
                               f"无初始化脚本。{detail}{keys_note}{fp_note}")
        else:
            _emit("init_done", f"实例 {instance_name}（{public_ip}）DD 完成，"
                               f"无初始化脚本，但密码登录验证失败：{detail}{keys_note}{fp_note}")
        return True
    _emit("dd_done", f"实例 {instance_name}（{public_ip}）DD 完成，"
                     f"Debian 13 已就绪，开始执行初始化脚本。{fp_note}")
    ok, code, log_tail = run_init_script(
        public_ip, password, init_script, port=port, stop_event=stop_event,
        host_key_store=host_key_store,
        expected_fingerprint=expected_fingerprint)
    if ok:
        # 脚本跑完了：M_Bot 再用 root 密码 SSH 进去验一下状态（密码
        # 登录可用、sshd 运行中），验证结果写进 init_done 通知里。
        # 脚本本身已成功，验证失败不改 init 结果，只提醒用户检查。
        verified, detail = verify_password_login(
            public_ip, password, port=port,
            host_key_store=host_key_store,
            expected_fingerprint=expected_fingerprint)
        if verified:
            _emit("init_done", f"实例 {instance_name}（{public_ip}）初始化"
                               f"脚本执行完成。{detail}{keys_note}{fp_note}")
        else:
            _emit("init_done", f"实例 {instance_name}（{public_ip}）初始化"
                               f"脚本执行完成，但密码登录验证失败：{detail}{keys_note}{fp_note}")
        return True
    if code is None:
        _emit("init_timeout", f"实例 {instance_name}（{public_ip}）初始化"
                              "脚本执行超时（60 分钟）。")
    else:
        _emit("init_failed", f"实例 {instance_name}（{public_ip}）初始化"
                             f"脚本退出码 {code}。\n{log_tail}")
    return False


def start_dd_init(public_ip, password, init_script, instance_name="",
                  port=DD_SSH_PORT, on_event=None, stop_event=None,
                  ssh_keys=None, files=None, expected_fingerprint=None):
    """开 daemon 线程跑 run_dd_init，立即返回线程对象。

    expected_fingerprint 见 run_dd_init（DD 后新系统的预期 SSH host
    key 指纹；不传则 TOFU + 告警事件）。
    """
    thread = threading.Thread(
        target=run_dd_init,
        args=(public_ip, password, init_script, instance_name),
        kwargs={"port": port, "on_event": on_event,
                "stop_event": stop_event, "ssh_keys": ssh_keys,
                "files": files, "expected_fingerprint": expected_fingerprint},
        daemon=True,
        name=f"dd-init-{instance_name or public_ip}")
    thread.start()
    return thread


def trigger_dd_via_ssh(public_ip, password, ssh_port=DD_SSH_PORT,
                       timeout=DD_TRIGGER_WAIT_SECONDS,
                       poll_interval=DD_TRIGGER_POLL_SECONDS,
                       sleep=time.sleep, stop_event=None):
    """等原系统 SSH 22 通，再把 DD 脚本传上去后台跑，触发 DD 重装。

    v2.41.0：DD 不再靠 cloud-init user-data 首启触发（2026-12-07 实测：
    cloud-init 跑 DD 脚本不可靠，实例 30 多分钟无响应、SOFTRESET 也
    救不回来；手动进已启动的 Ubuntu 再跑 InstallNET 一直是好的）。
    新流程：user-data 只放密码 cloud-config（见 build_user_data 的
    dd 分支），实例先正常启动到 Ubuntu；这里等 SSH 22 能用 root 密码
    登录，把 build_dd_script 生成的 DD 脚本经 SFTP 传到
    /root/mbot-dd.sh（0700），setsid nohup 后台跑，脚本自己 sleep 5
    再 reboot 进安装器。启动后在同一 SSH 会话里确认一次日志文件已
    出现（test -f /root/mbot-dd.log，失败时再 pgrep 锚定匹配后台进程），
    确认失败返回 False。
    返回 (ok, message)：ok 为 True 表示 DD 脚本已在实例上跑起来；
    这里不等 DD 完成（watcher 即 run_dd_init / wait_for_dd 负责）。
    host key 用独立的 TOFU store 钉住：DD 会重装系统、指纹会变，
    watcher（run_dd_init）另有自己的 store，不共用。
    ssh_port：DD 脚本里 InstallNET 设的目标 SSH 端口（默认
    DD_SSH_PORT）；触发本身始终连原系统的 22 端口。
    v2.42.0 P1：启动脚本前先清掉上次失败残留的 DD 失败标记
    （/root/mbot-dd-failed，DD 脚本开头也会再清一次，双保险；
    watcher 只认本次运行写的标记）；启动确认成功后、实例重启前，
    读回 DD 脚本已产生的进度行（最多等 30 秒，见 _read_dd_progress），
    拼进返回的 message（调用方记进任务日志，下次再黑立刻知道死在
    哪一步）。读进度失败不阻断触发。
    v2.42.1：上传后校验（SFTP stat 比大小 + 远端 sha256sum 比内容，
    不一致即触发失败，不启动可能截断/损坏的脚本）；启动前先删旧日志
    （/root/mbot-dd.log，上一轮残留会让 test -f 确认误报已启动）。
    """
    if not DD_ENABLED:
        return False, DD_DISABLED_MESSAGE
    script = build_dd_script(password, ssh_port=ssh_port)
    host_key_store = {}
    deadline = time.monotonic() + timeout
    while True:
        if stop_event is not None and stop_event.is_set():
            return False, "DD 触发已取消"
        try:
            client = _ssh_connect(public_ip, DD_TRIGGER_SSH_PORT, password,
                                  host_key_store=host_key_store)
        except HostKeyChangedError as exc:
            logger.warning("DD 触发中止：主机 %s host key 指纹变化：%s",
                           public_ip, exc)
            return False, f"DD 触发中止：SSH host key 指纹变化（{exc}）"
        except Exception as exc:  # noqa: BLE001 - 连不上就是还没好
            logger.debug("DD 触发等待 SSH 22 未通 %s：%s", public_ip, exc)
            if time.monotonic() >= deadline:
                return False, (f"等 SSH 22 超时（{int(timeout // 60)} 分钟），"
                               f"DD 未触发：{exc}")
            sleep(poll_interval)
            continue
        try:
            try:
                sftp = client.open_sftp()
            except Exception as exc:  # noqa: BLE001 - SFTP 打不开即失败
                return False, f"DD 触发失败：SFTP 打不开：{exc}"
            try:
                with sftp.file(DD_SCRIPT_PATH, "w") as f:
                    f.write(script)
                sftp.chmod(DD_SCRIPT_PATH, 0o700)
                # v2.42.1：上传后校验大小——静默截断/损坏的脚本绝不启动
                # （审计 §4.1：旧版只靠 Paramiko close() 抛错，静默损坏
                # 发现不了）。远端大小与生成脚本不一致即触发失败。
                try:
                    remote_size = sftp.stat(DD_SCRIPT_PATH).st_size
                except Exception as exc:  # noqa: BLE001 - 读不到即失败
                    return False, (
                        "DD 触发失败：传 DD 脚本后校验失败"
                        f"（读不到远端文件大小）：{exc}")
                local_size = len(script.encode("utf-8"))
                if remote_size != local_size:
                    return False, (
                        "DD 触发失败：传 DD 脚本后校验失败"
                        f"（远端大小 {remote_size} 与本地 {local_size} "
                        "不一致，上传可能截断）")
            except Exception as exc:  # noqa: BLE001 - 传脚本失败即失败
                return False, f"DD 触发失败：传 DD 脚本失败：{exc}"
            finally:
                try:
                    sftp.close()
                except Exception:  # noqa: BLE001 - 关闭失败忽略
                    pass
            # v2.42.1：再用 SHA256 核对上传内容（大小一致仍可能内容损坏；
            # DD 脚本本身也用 sha256sum 验 InstallNET，目标机必有该命令）。
            local_sha256 = hashlib.sha256(
                script.encode("utf-8")).hexdigest()
            try:
                out, _ = _run_ssh_command(
                    client, f"sha256sum {DD_SCRIPT_PATH}", timeout=15)
            except Exception as exc:  # noqa: BLE001 - 校验失败即失败
                return False, f"DD 触发失败：传 DD 脚本后 SHA256 校验失败：{exc}"
            if not out.split() or out.split()[0] != local_sha256:
                return False, ("DD 触发失败：传 DD 脚本后 SHA256 校验不一致"
                               "（上传内容损坏）")
            # v2.42.0：启动前先清掉上次失败残留的 DD 失败标记（watcher
            # 只认本次运行写的标记；DD 脚本开头也会再清一次，双保险）。
            # 清理失败不阻断触发（后续启动/确认失败时自然返回 False）。
            try:
                _run_ssh_command(
                    client, f"rm -f {DD_FAILED_MARKER_PATH}", timeout=15)
            except Exception:  # noqa: BLE001 - 清理失败忽略
                pass
            # v2.42.1：启动前先删旧日志（审计 §4.2 弱点 2）：上一轮残留的
            # /root/mbot-dd.log 会让启动确认的 test -f 直接通过、误报已
            # 启动。删掉后，确认只认本次运行新建的日志。清理失败不阻断
            # 触发（后续启动/确认失败时自然返回 False）。
            try:
                _run_ssh_command(
                    client, f"rm -f {DD_SCRIPT_LOG_PATH}", timeout=15)
            except Exception:  # noqa: BLE001 - 清理失败忽略
                pass
            # 后台跑：setsid 脱离 SSH 会话，SSH 断开不打断；脚本自己
            # reboot 是预期的。nohup + setsid 双保险。
            try:
                _run_ssh_command(
                    client,
                    f"setsid nohup bash {DD_SCRIPT_PATH} "
                    f">{DD_SCRIPT_LOG_PATH} 2>&1 </dev/null &")
            except Exception as exc:  # noqa: BLE001 - 启动失败即失败
                return False, f"DD 触发失败：启动 DD 脚本失败：{exc}"
            # 确认：nohup 重定向建日志文件在后台进程 fork 时即发生，
            # 启动命令返回后日志文件应已存在；没有时再用 pgrep 锚定
            # 匹配后台进程（^bash /root/mbot-dd.sh$，避免匹配到当前
            # 这条验证命令自己的 shell）。
            try:
                out, _ = _run_ssh_command(
                    client,
                    f"test -f {DD_SCRIPT_LOG_PATH} && echo DD_STARTED "
                    f"|| pgrep -f '^bash {DD_SCRIPT_PATH}$'")
            except Exception as exc:  # noqa: BLE001 - 确认失败即失败
                return False, f"DD 触发失败：确认 DD 是否启动失败：{exc}"
            if "DD_STARTED" in out or out.strip():
                # v2.42.0：趁实例重启前读回 DD 脚本已产生的进度行
                # （最多等 30 秒，读不到也不阻断触发）。
                progress = _read_dd_progress(client, sleep=sleep)
                message = (f"DD 脚本已在 {public_ip} 上后台启动，"
                           "等待 Debian 13 就绪……")
                if progress:
                    message += f"DD 进度：{progress}"
                return True, message
            return False, "DD 触发失败：DD 脚本未启动（无日志文件、无进程）"
        finally:
            try:
                client.close()
            except Exception:  # noqa: BLE001 - 关闭失败忽略
                pass


def start_dd_trigger_and_init(public_ip, password, init_script,
                              instance_name="", port=DD_SSH_PORT,
                              on_event=None, stop_event=None, ssh_keys=None,
                              files=None, expected_fingerprint=None):
    """开 daemon 线程：先 SSH 触发 DD，再起 DD 等待 + 初始化（run_dd_init）。

    v2.41.0 新流程：DD 不再靠 user-data 首启触发，抢机成功后先等
    Ubuntu 的 SSH 22 通、把 DD 脚本传上去后台跑（trigger_dd_via_ssh），
    成功后再进原有的 run_dd_init（等 Debian 13 + 跑初始化脚本）。
    触发失败时发 "dd_trigger_failed" 事件（调用方按失败通知），不进
    watcher。触发成功时先发 "dd_triggered" 事件（只进任务日志，不通知）。
    立即返回线程对象。run_dd_init / start_dd_init / wait_for_dd 的
    等待与初始化逻辑一律不动。
    """
    ensure_dd_enabled()
    def _emit(event_type, message):
        if on_event is not None:
            try:
                on_event(event_type, message)
            except Exception as exc:  # noqa: BLE001 - 回调失败不拖垮流程
                logger.warning("DD 回调失败：%s", exc)

    def _run():
        ok, message = trigger_dd_via_ssh(
            public_ip, password, ssh_port=port, stop_event=stop_event)
        if not ok:
            _emit("dd_trigger_failed",
                  f"实例 {instance_name}（{public_ip}）DD 触发失败：{message}")
            return
        _emit("dd_triggered",
              f"实例 {instance_name}（{public_ip}）DD 已触发：{message}")
        run_dd_init(public_ip, password, init_script, instance_name,
                    port=port, on_event=on_event, stop_event=stop_event,
                    ssh_keys=ssh_keys, files=files,
                    expected_fingerprint=expected_fingerprint)

    thread = threading.Thread(
        target=_run, daemon=True,
        name=f"dd-trigger-{instance_name or public_ip}")
    thread.start()
    return thread
