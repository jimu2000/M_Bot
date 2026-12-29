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

# ==================== DD 全局开关（v2.43.0 重新启用）====================
# DD_ENABLED = True：DD 已重新启用。
# v2.42.2 全局禁用是因为 2026-12-07 实测 DD 后实例黑屏（根因当时未明）。
# 2026-12-08 30 轮测试确诊根因：DD 每次都成功，坏在启动后 dhcpcd 与 ifup
# 双配同一 IPv6 地址致 networking 失败断网；新 IPv6 策略（preseed 里
# inet6 static 改 auto、只让 dhcpcd 管 IPv6）已在 v2.43.0 落地，故 DD 恢复。
# DD_ENABLED = True: DD re-enabled in v2.43.0 after the black-screen root
# cause was confirmed (dhcpcd/ifup double-configuring the same IPv6) and
# fixed by the new IPv6 policy (preseed inet6 static -> auto).
DD_ENABLED = True
DD_DISABLED_MESSAGE = "DD 已暂停维护，请勿使用"


# 一键 DD 受保护实例（按公网 IP 识别）：面板本机与哨兵绝不能 DD——
# DD 会清空系统盘，面板与哨兵丢了无法自愈。命中时调用方明确拒绝、
# 不执行。真实 IP 绝不能写进公开仓库（脱敏规则）：列表从服务端专属
# 环境变量 MBOT_PROTECTED_DD_IPS 读（逗号分隔，写在
# /opt/rbot-clone/.rbot-clone.env 里，该文件只在服务器上有、rsync
# 不覆盖）；部署时必须配好，否则保护为空、DD 不拒绝任何实例。
# 公网 IP 是面板能直接读到的稳定标识；OCID 未进仓库（已脱敏），
# 如需再加 OCID 钉死可后续补。
# 显式声明“没有受保护实例”的哨兵值：MBOT_PROTECTED_DD_IPS=none。
# 未配置（空）与显式 none 必须区分——前者是部署漏配，一键 DD 应
# fail-closed 拒绝（见 web/tasks.start_instance_dd），绝不能把漏配
# 当成“无保护对象”放行，把面板本机 DD 掉。
PROTECTED_DD_NONE_SENTINEL = "none"


def _rust_op(op, payload, python_fn, extract):
    """machine-ops 纯判定双跑入口（桥不可用时纯 Python，见 _WIRING）。

    env/store/时钟读取与全部副作用（SSH/DD/写 store/抛错）都在
    Python；Rust 只回 plain-data 判定。
    """
    try:
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch("machine-ops", op, payload, python_fn,
                                extract)


def _parse_protected_dd_env(raw):
    """解析 MBOT_PROTECTED_DD_IPS，返回 (ips frozenset, configured bool)。"""
    parts = [part.strip() for part in (raw or "").split(",")
             if part.strip()]
    if not parts:
        return frozenset(), False
    if [part.lower() for part in parts] == [PROTECTED_DD_NONE_SENTINEL]:
        return frozenset(), True
    return frozenset(parts), True


def _load_protected_dd_public_ips():
    return _parse_protected_dd_env(
        os.environ.get("MBOT_PROTECTED_DD_IPS", ""))[0]


PROTECTED_DD_PUBLIC_IPS = _load_protected_dd_public_ips()
if not _parse_protected_dd_env(
        os.environ.get("MBOT_PROTECTED_DD_IPS", ""))[1]:
    logger.warning("MBOT_PROTECTED_DD_IPS 未配置：一键 DD 将 fail-closed "
                   "拒绝执行；请在 .rbot-clone.env 里填受保护实例 IP，"
                   "确无受保护实例时填 none")


def _protected_dd_ips():
    """当前受保护 IP 集合：导入时集合 ∪ 环境变量现读（改 env 重启外
    也能被测试/热更新看到；只增不减，漏配不会悄悄解除保护）。"""
    env_ips, _configured = _parse_protected_dd_env(
        os.environ.get("MBOT_PROTECTED_DD_IPS", ""))
    return PROTECTED_DD_PUBLIC_IPS | env_ips


def protected_dd_configured():
    """受保护名单是否已显式配置（填了 IP 或显式 none）。

    导入时集合非空（测试 patch / 旧部署）也算已配置。未配置时
    一键 DD 必须拒绝（fail-closed），新建实例的 DD 不走此检查。
    """
    if PROTECTED_DD_PUBLIC_IPS:
        return True
    return _parse_protected_dd_env(
        os.environ.get("MBOT_PROTECTED_DD_IPS", ""))[1]


def is_protected_dd_target(public_ip):
    """该公网 IP 是否属于一键 DD 的受保护实例（面板本机 / 哨兵）。"""
    def _py():
        return (public_ip or "").strip() in _protected_dd_ips()

    # 纯判定双跑（protected_dd_target 只消费 protected；名单
    # 未配置的 fail-closed 拒绝在 protected_dd_configured +
    # 调用方，仍是 Python）。env 原始值与导入时集合由 Python
    # 读入后传入，Rust 不读环境、结果不回显名单。
    raw_env = os.environ.get("MBOT_PROTECTED_DD_IPS", "")
    if (public_ip is None
            or (isinstance(public_ip, str) and public_ip.isascii())) \
            and raw_env.isascii() \
            and all(ip.isascii() for ip in PROTECTED_DD_PUBLIC_IPS):
        return _rust_op(
            "protected_dd_target",
            {"public_ip": public_ip,
             "protected_env": raw_env,
             "import_time_ips": sorted(PROTECTED_DD_PUBLIC_IPS)},
            _py, lambda r: r["protected"])
    return _py()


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


def ssh_ports_to_try(recorded_port=None):
    """连机端口试探顺序（全项目唯一口径，P1）：记录端口 →
    DD_SSH_PORT（公开默认）→ 22，去重保序。

    recorded_port 是实例记录里存的端口（凭据库 ssh_port / 主机
    记录 port）；没记录（None/空）或记录值非法时跳过它，得到
    默认顺序（DD_SSH_PORT → 22）。记录端口就是 22 时 22 排
    第一（记录优先），不再被默认顺序挤到最后。
    """
    def _py():
        ports = []
        if recorded_port is not None \
                and str(recorded_port).strip() != "":
            try:
                ports.append(validate_ssh_port(recorded_port))
            except ValueError:
                pass  # 记录损坏不阻断连机，走默认顺序
        for candidate in (DD_SSH_PORT, 22):
            if candidate not in ports:
                ports.append(candidate)
        return ports

    # 纯判定双跑（ssh_ports_to_try 消费 ports）。Unicode 数字串
    # Python int() 认、Rust 只认 ASCII，只走 Python。
    if recorded_port is None or type(recorded_port) in (int, bool) \
            or (type(recorded_port) is float
                and recorded_port == recorded_port
                and abs(recorded_port) != float("inf")) \
            or (isinstance(recorded_port, str)
                and recorded_port.isascii()):
        return tuple(_rust_op(
            "ssh_ports_to_try",
            {"recorded_port": recorded_port,
             "default_port": DD_SSH_PORT},
            _py, lambda r: r["ports"]))
    return tuple(_py())


def _ssh_ports_to_try(port):
    """DD 等待时要试的端口顺序：目标端口 → DD_SSH_PORT → 22。

    与 ssh_ports_to_try 同一口径：目标端口是 DD 时选定的端口
    （相当于记录端口），之后仍回落公开默认端口与 22。
    """
    return ssh_ports_to_try(validate_ssh_port(port))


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
    pinned = store.get(hostname) if store is not None else None

    def _py():
        # [accepted, reason_code, pin_action, fingerprint]
        if not fp:
            return [False, "missing_fingerprint", "keep", fp]
        if expected is not None:
            if fp != _normalize_fingerprint(expected):
                return [False, "expected_mismatch", "keep", fp]
            return [True, "expected_match", "keep", fp]
        if store is None:
            return [True, "no_store", "none", fp]
        if pinned is None:
            return [True, "first_pin", "pin", fp]
        if _normalize_fingerprint(pinned) != fp:
            return [False, "pinned_changed", "keep", fp]
        return [True, "pinned_match", "keep", fp]

    # 纯判定双跑（pin_check）；store 写入/日志/抛错留 Python。
    # require_pinned 强制门在调用方（_require_pinned_fingerprint），
    # 本函数不消费 blocked，故 payload require_pinned=False。
    host = hostname[0] if isinstance(hostname, tuple) \
        and len(hostname) == 2 else str(hostname)
    port = hostname[1] if isinstance(hostname, tuple) \
        and len(hostname) == 2 and type(hostname[1]) is int else 22
    if (isinstance(host, str) and host.isascii()
            and 1 <= port <= 65535 and fp.isascii()
            and (expected is None or (isinstance(expected, str)
                                      and expected.isascii()))
            and (pinned is None or (isinstance(pinned, str)
                                    and pinned.isascii()))):
        accepted, reason, pin_action, _fp = _rust_op(
            "pin_check",
            {"host": host, "port": port,
             "presented_fingerprint": fp,
             "expected_fingerprint": expected,
             "pinned_fingerprint": pinned,
             "store_present": store is not None,
             "require_pinned": False},
            _py,
            lambda r: [r["accepted"], r["reason_code"],
                       r["pin_action"], r["fingerprint"]])
    else:
        accepted, reason, pin_action, _fp = _py()
    if not accepted:
        if reason == "missing_fingerprint":
            raise HostKeyChangedError(
                f"主机 {label} 未返回 host key 指纹")
        if reason == "expected_mismatch":
            raise HostKeyChangedError(
                f"主机 {label} 的 host key 指纹与预期不一致 "
                f"（可能中间人攻击），已拒绝连接")
        raise HostKeyChangedError(
            f"主机 {label} 的 host key 指纹变了（已钉住 "
            f"{str(pinned)[:16]}…，现为 {fp[:16]}…），"
            "可能中间人攻击，已停止轮询")
    if pin_action == "pin":
        store[hostname] = fp
        logger.info("已钉住主机 %s 的 SSH host key 指纹：%s",
                    label, fp[:16] + "…")
    return fp


def _drop_host_key(store, public_ip, port):
    """清掉钉住表里某 (IP, 端口) 的旧指纹（P0-2 (a)）。

    DD 会重装系统、重新生成 host key：DD 成功后旧系统在 22 端口钉住
    的指纹必须作废，绝不能再被接受（否则攻击者顶着旧指纹重放即被当
    成可信主机）。只清指定的 (IP, 端口) 那一把，不动同 IP 其他端口
    的指纹（目标端口那把是 DD 后新系统的，必须留着继续钉）。
    store 为 None 或没有这把时返回 False，清掉了返回 True。
    """
    if not store:
        return False
    key = (public_ip, port)

    def _py():
        return key in store

    # 纯判定双跑（drop_pin 只消费 dropped；删除/日志留 Python）。
    # store 键不是 (str, int) 元组时 Rust entries 形状对不上，
    # 只走 Python。
    if (isinstance(public_ip, str) and type(port) is int
            and all(isinstance(k, tuple) and len(k) == 2
                    and isinstance(k[0], str) and type(k[1]) is int
                    and (v is None or isinstance(v, str))
                    for k, v in store.items())):
        dropped = _rust_op(
            "drop_pin",
            {"host": public_ip, "port": port,
             "entries": [{"host": k[0], "port": k[1],
                          "fingerprint": v}
                         for k, v in store.items()]},
            _py, lambda r: r["dropped"])
    else:
        dropped = _py()
    if dropped:
        del store[key]
        logger.info("已清除主机 %s 的 DD 前旧 host key 指纹",
                    _host_key_label(key))
        return True
    return False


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
    def _py():
        # [valid, reason_code]，判定顺序与旧实现一致
        if set(root_password) & _DD_PASSWORD_FORBIDDEN:
            return [False, "forbidden_char"]
        if any(ord(ch) < 0x20 or ord(ch) == 0x7f
               for ch in root_password):
            return [False, "control_char"]
        return [True, "ok"]

    # 纯判定双跑（dd_password_ok 只消费 valid+reason；关密码
    # 登录判定在 _maybe_disable_password_login，不在此消费）。
    # 密码只经桥 stdin 管道传给本机 Rust 进程，不进 argv/日志/
    # 结果（result 不回显，桥日志只记哈希）。
    valid, reason = _rust_op(
        "dd_password_ok",
        {"password": root_password,
         "disable_password_login": False, "user_keys_present": 0},
        _py, lambda r: [r["valid"], r["reason_code"]])
    if not valid:
        if reason == "forbidden_char":
            bad = sorted(set(root_password)
                         & _DD_PASSWORD_FORBIDDEN)
            raise ValueError(
                "DD root 密码含不允许的字符（%s），请用 UUID 形式密码"
                % "".join(bad))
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
SSH_PUBLIC_KEY_TYPES = _SSH_KEY_TYPES
_SSH_KEY_RE = re.compile(
    r"^(ssh-rsa|ssh-ed25519|ecdsa-sha2-nistp256|ecdsa-sha2-nistp384"
    r"|ecdsa-sha2-nistp521|sk-ssh-ed25519@openssh\.com"
    r"|sk-ecdsa-sha2-nistp256@openssh\.com)"
    r"[ \t]+([A-Za-z0-9+/]{16,}={0,2})"
    r"(?:[ \t]+([^\x00-\x1f\x7f]+))?$")

# ECDSA 曲线参数 (p, a, b, 坐标字节数)：校验未压缩点真在曲线上，
# 而不只是长度对。NIST P-256/384/521（FIPS 186-4）。
_ECDSA_CURVES = {
    "nistp256": (
        int("ffffffff00000001000000000000000000000000ffffffffffffffffffffffff", 16),
        int("ffffffff00000001000000000000000000000000fffffffffffffffffffffffc", 16),
        int("5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b", 16),
        32),
    "nistp384": (
        int("fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffeffffffff0000000000000000ffffffff", 16),
        int("fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffeffffffff0000000000000000fffffffc", 16),
        int("b3312fa7e23ee7e4988e056be3f82d19181d9c6efe8141120314088f5013875ac656398d8a2ed19d2a85c8edd3ec2aef", 16),
        48),
    "nistp521": (
        (1 << 521) - 1,
        (1 << 521) - 4,
        int("0051953eb9618e1c9a1f929a21a0b68540eea2da725b99b315f3b8b489918ef109e156193951ec7e937b1652c0bd3bb1bf073573df883d2c34f1ef451fd46b503f00", 16),
        66),
}


def _ssh_wire_fields(decoded):
    """把 SSH wire format（uint32 长度 + 内容）逐字段切开。

    任一字段越界、长度为负数式大值或尾部残留字节都抛 ValueError；
    返回字段 bytes 列表，调用方按算法核对字段数与各字段长度。
    """
    fields = []
    offset = 0
    while offset < len(decoded):
        if offset + 4 > len(decoded):
            raise ValueError("SSH 公钥 wire format 截断（字段长度不完整）")
        size = int.from_bytes(decoded[offset:offset + 4], "big")
        offset += 4
        if size > len(decoded) - offset:
            raise ValueError("SSH 公钥 wire format 字段长度越界")
        fields.append(decoded[offset:offset + size])
        offset += size
    return fields


def _check_ecdsa_point(curve, point):
    """校验 ECDSA 未压缩点：长度、0x04 前缀、坐标范围与曲线方程。"""
    prime, coef_a, coef_b, coord_len = _ECDSA_CURVES[curve]
    if len(point) != 1 + 2 * coord_len or point[:1] != b"\x04":
        raise ValueError("SSH 公钥 ECDSA 点格式无效（须为未压缩点）")
    x = int.from_bytes(point[1:1 + coord_len], "big")
    y = int.from_bytes(point[1 + coord_len:], "big")
    if not (0 <= x < prime and 0 <= y < prime):
        raise ValueError("SSH 公钥 ECDSA 坐标越界")
    if (y * y - (x * x * x + coef_a * x + coef_b)) % prime != 0:
        raise ValueError("SSH 公钥 ECDSA 点不在曲线上")


def _check_rsa_mpint(value, name):
    """校验 RSA mpint 规范编码并返回整数值（拒负数/多余前导零）。"""
    if not value:
        raise ValueError(f"SSH 公钥 RSA {name} 为空")
    if value[0] & 0x80:
        raise ValueError(f"SSH 公钥 RSA {name} 为负数")
    if len(value) > 1 and value[0] == 0 and not (value[1] & 0x80):
        raise ValueError(f"SSH 公钥 RSA {name} 有多余前导零")
    return int.from_bytes(value, "big")


def _validate_ssh_key_blob(key_type, decoded):
    """真解析校验公钥 blob：内嵌算法与声明一致 + 按算法核字段。"""
    if len(decoded) > 16384:
        raise ValueError("SSH 公钥过长")
    fields = _ssh_wire_fields(decoded)
    if not fields or fields[0] != key_type.encode("ascii"):
        raise ValueError("SSH 公钥内容与声明的类型不符")
    rest = fields[1:]
    if key_type == "ssh-ed25519":
        if len(rest) != 1 or len(rest[0]) != 32 or not any(rest[0]):
            raise ValueError("SSH 公钥 ed25519 密钥须为 32 字节非零值")
    elif key_type == "ssh-rsa":
        if len(rest) != 2:
            raise ValueError("SSH 公钥 RSA 字段数无效")
        exponent = _check_rsa_mpint(rest[0], "指数")
        modulus = _check_rsa_mpint(rest[1], "模数")
        if exponent < 3 or exponent % 2 == 0 or exponent.bit_length() > 33:
            raise ValueError("SSH 公钥 RSA 指数无效")
        if modulus % 2 == 0 or not (1024 <= modulus.bit_length() <= 16384):
            raise ValueError("SSH 公钥 RSA 模数无效（须为 1024-16384 位奇数）")
    elif key_type.startswith("ecdsa-sha2-"):
        curve = key_type[len("ecdsa-sha2-"):]
        if len(rest) != 2 or rest[0] != curve.encode("ascii"):
            raise ValueError("SSH 公钥 ECDSA 曲线名与类型不符")
        _check_ecdsa_point(curve, rest[1])
    elif key_type == "sk-ssh-ed25519@openssh.com":
        if (len(rest) != 2 or len(rest[0]) != 32 or not any(rest[0])
                or not rest[1] or len(rest[1]) > 255
                or any(b < 0x20 or b == 0x7f for b in rest[1])):
            raise ValueError("SSH 公钥 sk-ed25519 字段无效")
    elif key_type == "sk-ecdsa-sha2-nistp256@openssh.com":
        if (len(rest) != 3 or rest[0] != b"nistp256"
                or not rest[2] or len(rest[2]) > 255
                or any(b < 0x20 or b == 0x7f for b in rest[2])):
            raise ValueError("SSH 公钥 sk-ecdsa 字段无效")
        _check_ecdsa_point("nistp256", rest[1])
    else:  # pragma: no cover - 正则白名单已拦
        raise ValueError("不支持的 SSH 公钥类型")


def _validate_ssh_public_key_py(key):
    """严格校验单行 SSH 公钥（C-16 + wire format 真解析）。

    要求：类型在白名单里 + base64 体规范编码且真解析通过
    （内嵌算法与声明一致、各算法字段数/长度/曲线方程/RSA mpint
    均合法、无尾部残留）+ 可选注释；拒绝换行与控制字符。
    ssh-ed25519 AAAA… 这类“base64 能解码但不是真公钥”的伪造
    key 在这里被拦下——它若被当用户 key 计数，DD 后关密码登录
    会把用户锁在门外。合规返回 strip 后的 key，不合规抛 ValueError。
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
    key_type, blob = match.group(1), match.group(2)
    try:
        decoded = base64.b64decode(
            blob + "=" * (-len(blob) % 4), validate=True)
    except Exception as exc:  # noqa: BLE001 - 解码失败即格式无效
        raise ValueError("SSH 公钥 base64 体无效，不是合法的公钥") from exc
    # 规范编码：重编码须与原体一致（允许省略尾部 padding），
    # 拒 padding 位非零等一钥多写法的伪造体。
    if base64.b64encode(decoded).decode("ascii").rstrip("=") != \
            blob.rstrip("="):
        raise ValueError("SSH 公钥 base64 体不是规范编码")
    _validate_ssh_key_blob(key_type, decoded)
    return key


def validate_ssh_public_key(key):
    """validate_ssh_public_key 的桥接线版（validate_public_key）。

    纯判定双跑只消费 normalized_key（合法时 strip 后整行、非法
    None）；非法时用 Python 实现复核以保留具体错误文案（判定
    已由双跑给出，文案是 Python 副作用）。首尾 Unicode 空白的
    strip 语义两边不同，只走 Python。
    """
    if not isinstance(key, str):
        raise ValueError("SSH 公钥不是字符串")

    def _py():
        try:
            return _validate_ssh_public_key_py(key)
        except ValueError:
            return None

    if "PRIVATE KEY" in key:
        return _validate_ssh_public_key_py(key)
    if key[:1].isspace() and not key[:1].isascii() \
            or key[-1:].isspace() and not key[-1:].isascii():
        return _validate_ssh_public_key_py(key)
    normalized = _rust_op(
        "validate_public_key", {"public_key": key}, _py,
        lambda r: r["normalized_key"])
    if normalized is None:
        return _validate_ssh_public_key_py(key)  # 抛具体文案
    return normalized


def ssh_public_key_identity(key):
    """公钥身份 (类型, 解码后 blob)：注释/padding 不同仍是同一把。

    guard 公钥扣除与去重一律按身份比，绝不能按整行字符串比——
    用户把 guard 公钥改个注释粘回来，整行比对认不出，会被当成
    用户自己的 key 计数并据此关密码登录（锁死）。非法 key 返回 None。
    """
    try:
        validated = validate_ssh_public_key(key)
    except (ValueError, TypeError):
        return None
    key_type, blob = validated.split()[:2]
    decoded = base64.b64decode(blob + "=" * (-len(blob) % 4))
    return (key_type, decoded)


def dedupe_ssh_public_keys(keys):
    """按身份去重保序（非法行原样保留在末尾由调用方校验拦截）。"""
    seen = set()
    result = []
    for key in keys or []:
        if not key or not str(key).strip():
            continue
        identity = ssh_public_key_identity(key)
        marker = identity if identity is not None else ("raw", str(key).strip())
        if marker in seen:
            continue
        seen.add(marker)
        result.append(str(key).strip())
    return result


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
# dd_security.sh 的完成/失败标记（P0-15）：脚本跑完写 done，中途失败
# 写 failed；调用方（run_dd_init）据此核查加固是否真装完。
# 注意：标记由另一路改动补进 dd_security.sh；旧版脚本不写标记时
# 核查函数返回 unknown，调用方只记 debug 跳过、不据此判失败。
DD_SECURITY_DONE_PATH = "/var/log/dd-security.done"
DD_SECURITY_FAILED_PATH = "/var/log/dd-security.failed"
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
# 超时放得宽。轮询间隔 10 秒（DD 提速）：完成检测的滞后平均是间隔
# 的一半，30 秒轮询时 DD 完成与初始化完成各滞后平均 15 秒、合计
# 约 30 秒；改成 10 秒后各滞后平均 5 秒、合计约 10 秒，产品侧整轮
# 省约 20 秒。每轮只是一次 SSH 连入 + 一条命令，面板负载可忽略；
# 连入慢时本轮耗时本身已超过间隔，实际间隔只会更长，不会空转。
# Timeouts and poll intervals.
DD_WAIT_TIMEOUT_SECONDS = 30 * 60
DD_WAIT_POLL_SECONDS = 10
INIT_RUN_TIMEOUT_SECONDS = 60 * 60
INIT_RUN_POLL_SECONDS = 10
SSH_CONNECT_TIMEOUT = 15
# SSH 触发 DD 的等待参数：等原系统 SSH 22 通最长 10 分钟（正常启动
# 1-2 分钟即通），每 15 秒试一次。DD trigger wait: at most 10 minutes
# for the pre-DD Ubuntu SSH (port 22) to accept root password login.
DD_TRIGGER_WAIT_SECONDS = 10 * 60
DD_TRIGGER_POLL_SECONDS = 15
# ==================== IPv6 策略（默认关，勾选则延时开）====================
# 根因（2026-12-08 30 轮测试 9 次挂盘诊断同一结论，diag-18 的 journal
# 为证）：InstallNET 的 preseed 往新系统 /etc/network/interfaces 写
# inet6 static 段；首次启动时 ifupdown 先为 `inet dhcp` 段起 dhcpcd
# （Debian 13 里 dhcpcd 就是 ifupdown 的 DHCP 客户端），dhcpcd 经
# DHCPv6 拿到与 static 段相同的地址，随后 ifup 处理 static 段再加
# 同一地址报 "ipv6: address already assigned"，networking.service
# 失败、dhcpcd 被 SIGTERM 杀掉、网断了。盘里 interfaces 的顺序
# （IPv4 dhcp 在前、IPv6 static 在后）说明 static 段来自
# DebianModifiedPreseed 的 late_command 追加（Case B），不是 d-i
# netcfg（Case A 时顺序会反过来）。
#
# 方案选型（2026-12-08 用户定的优先顺序，结论：走 (b)；证据见下，
# 行号均为 2026-12-08 新抓的上游 InstallNET.sh，4892 行）：
#   (a) 让 InstallNET 直接写 `inet6 auto`——不可行。① 上游根本没有
#     `inet6 auto` 的代码路径（全文件 grep 0 命中）：DebianModified-
#     Preseed 的 BiStack 分支只会写 `inet6 dhcp`（L2877-2878，
#     Network6Config==isDHCP 时）或 `inet6 static`（L2881-2882）。
#     ② `inet6 dhcp` 在 Debian 13 上是错的：bin456789 在 trans.sh
#     L1370-1376 的注释里写明，它在 Debian 13 上踩过一模一样的坑——
#     ifupdown 的 `inet6 dhcp` 会再起一个 dhcp 客户端，与 dhcpcd 双
#     dhcp 抢，丢 dhcpv4；改写 `auto` 后只开 autoconf，地址全交给
#     dhcpcd 一个管理者（详见 ~/workspace/dd-bin456789-network.md）。
#     ③ 即便想走 dhcp，OCI 上也到不了：--network dhcp（L217-219
#     的 tmpDHCP，经 setDhcpOrStatic L2775-2786）虽在 checkDHCP 之后
#     把 Network6Config 置成 isDHCP，但同一主流程里 getIPv6Address
#     （L3441）在 setDhcpOrStatic（L3439）之后调，内含的
#     transferIPv6AddressFormat 在 BiStackPreferIpv6Status==1 时
#     把 Network6Config 强行改回 isStatic（L1948），--network dhcp
#     会被覆盖掉。所以 (a) 没有可用的上游开关。
#   (b) DD 脚本在 InstallNET 跑完、reboot 之前改 /tmp/boot/preseed.cfg，
#     把 static 段改成 `inet6 auto`——可行，选这条。① InstallNET.sh
#     结尾只打印 "Input 'reboot' ..." 就 exit 1，不自动重启（上游把
#     sleep 5 && reboot 注释掉了），DD 脚本在 InstallNET 返回后、
#     reboot 前有改 preseed 的窗口（build_dd_script 里 InstallNET
#     命令与 reboot 之间本来就有 P0/P1 步骤）。② preseed.cfg 由
#     InstallNET 在 L3046 写（`cat >/tmp/boot/preseed.cfg <<EOF`），
#     late_command 里的 static 五段追加（iface + address + netmask +
#     gateway + dns-nameservers，L2881-2882 的展开形式）在文件里是
#     明文，可用 rewrite_preseed_ipv6_auto 精确改成一段 `iface <iface>
#     inet6 auto` 追加。③ 改后首次启动只有 `inet dhcp` + `inet6 auto`，
#     ifupdown 自己不加任何 IPv6 地址，地址只由 dhcpcd 加一次，冲突
#     不再发生（与 bin456789 的解法同款）。④ 改不掉就失败关闭：认不出
#     格式、遇到 Case A（d-i netcfg 手动配 IPv6，static 段由安装器自己
#     写，改 late_command 够不着）、多个 static 段时一律拒绝，DD 脚本
#     写 DD_FAILED 标记、重启回原系统（复用已有的 P1 失败回退路径），
#     绝不带着没改好的 preseed 进安装器。
#     ⑤ v2.43.1 根因修正：只改 /tmp/boot/preseed.cfg 是不够的——
#     InstallNET 在 L4504 已把整个 /tmp/boot 重新打包成新 initrd
#     （`find . | cpio -o -H newc | gzip -1 >/tmp/initrd.img`），
#     loaderMode==0 时再拷到 /boot/initrd.img（L4865）；安装器靠
#     kernel cmdline 的 auto=true 从 initrd 里面读 preseed.cfg，
#     磁盘上的 /tmp/boot/preseed.cfg 只是 InstallNET 跑完后的残留
#     文件，改它安装器根本看不到。v2.43.0 的 5 轮 0/5 实测证实了这
#     一点：DD 都起来了、IPv6 地址/路由/ping6/gai 全过、面板也发了
#     ipv6_enabled，但新系统 /etc/network/interfaces 仍是
#     `iface <iface> inet6 static`、networking.service 仍报
#     address already assigned——改写“成功”了，但进安装器的是旧
#     initrd 里的旧 preseed。修法：改写成功后立即用 InstallNET
#     同款命令把 /tmp/boot 重新打包成 /tmp/initrd.img，拷回安装器
#     用的位置（/boot/initrd.img 优先，P1 校验的就是它；否则
#     $HOME/loader/initrd.img），再解包校验——解出的 preseed.cfg
#     含 inet6 auto 恰一次且无 inet6 static 才 sleep 5; reboot
#     进安装器；打包/拷贝/校验任一步失败写 DD_FAILED 标记、重启回
#     原系统（fail closed，绝不带着没校验的 initrd 进安装器）。
#   (c) --setipv6 0 安装 + 事后改 grub + 重启——不选。只在 (a)(b) 都
#     不可行时才用；(b) 可行，所以 (c) 的 grub 改动与二次重启不再做。
#     但 --setipv6 0 + --networkstack ipv4 仍保留给默认路径（不勾选
#     IPv6 时安装就纯 IPv4，见 DD_INSTALLNET_NO_IPV6_ARGS）。
# 勾选 IPv6 时的完整流程：安装不传禁 IPv6 开关（BiStack 正常探测）
# → DD 脚本改 preseed static→auto（失败关闭）→ 重新打包 initrd 并
# 解包校验 preseed（失败关闭，见 (b)⑤）→ 首次启动 dhcpcd 同时
# 拿 IPv4 与 IPv6 → DD 完成后延时开启（见 enable_ipv6_delayed）：
# 等 IPv4 就绪（地址 + 默认路由）→ 延时几秒（让 dhcpcd 把 IPv6 拿稳，
# 别抢 IPv4）→ 核实 IPv6 地址出现且与 VNIC 分配一致、有默认路由、
# 实测能通 → 写 IPv4 优先（/etc/gai.conf）。全程不改 grub、不重启。
# 未勾选时：安装即纯 IPv4，不跑延时开启、不碰 gai.conf。
# OCI 侧配置（子网 /64、路由 ::/0、安全列表 egress ::/0、VNIC 分配）
# 由 Grabber 在抢机前后自动补齐（见 oci/network.ensure_ipv6_for_
# subnet / ensure_ipv6_for_instance，已配好的层一律跳过）。
DD_INSTALLNET_NO_IPV6_ARGS = "--setipv6 0 --networkstack ipv4"
# InstallNET 快镜像（v2.43.2 DD 提速）：按区域钉镜像，安装器下载基础
# 包与新系统 sources.list 都走它。只给圣何塞（us-sanjose-1）用
# Berkeley 镜像（加州，离圣何塞近）；其他区域保持现有行为（不传
# -mirror，InstallNET 按内置顺序试 deb.debian.org 等）。
# fail-safe：InstallNET 的 selectMirror 把 -mirror 的值放第一候选，
# 3 秒 spider 不通即自动试下一个（deb.debian.org 等），镜像挂了
# 只慢 3 秒，不会卡死 DD（2026-12-08 现抓上游 InstallNET.sh
# 4892 行核实：-mirror 解析见 L256，selectMirror 见 L434）。
DD_FAST_MIRROR_BY_REGION = {
    "us-sanjose-1": "http://mirrors.ocf.berkeley.edu/debian",
}

# netboot 官方 SHA256SUMS 比对（v2.43.2 ①，DD 候选改进第 1 项）：
# DD_VERSION（"13"）→ dists 代号（trixie），sums 文件在
# {mirror}/dists/<codename>/main/installer-<arch>/current/images/
# SHA256SUMS，里面有 ./netboot/debian-installer/<arch>/linux 与
# .../initrd.gz 两条。sums 源与 InstallNET 下载同源（圣何塞 Berkeley、
# 其他区域 deb.debian.org），一律走 https；上游改代号时同步改这里，
# 查不到代号直接抛错（不在目标机上静默跳过）。
DD_DEBIAN_CODENAMES = {"13": "trixie"}
DD_NETBOOT_SUMS_BASE_DEFAULT = "https://deb.debian.org/debian"


def dd_debian_codename():
    """DD_VERSION 对应的 dists 代号（查不到直接抛错）。"""
    try:
        return DD_DEBIAN_CODENAMES[str(DD_VERSION)]
    except KeyError:
        raise ValueError(
            f"no Debian codename mapped for DD_VERSION={DD_VERSION!r}")


def dd_installnet_mirror(region):
    """给定区域的 InstallNET 快镜像 URL，没有则返回 None。"""
    if not region:
        return None
    return DD_FAST_MIRROR_BY_REGION.get(str(region).strip().lower())


def dd_netboot_sums_base(region):
    """netboot SHA256SUMS 的 base URL（一律 https）。

    与 InstallNET 下载同源：有快镜像的区域用该镜像（http → https），
    否则用 Debian 官方 deb.debian.org。sums 文件与下载文件同源，
    镜像的 sums 描述的就是它实际提供的那份安装器文件。
    """
    base = dd_installnet_mirror(region) or DD_NETBOOT_SUMS_BASE_DEFAULT
    if base.startswith("http://"):
        base = "https://" + base[len("http://"):]
    return base.rstrip("/")


# DD 后新系统 host key 指纹的强制钉住开关（P0-2，2026-12-08）：
# DD_REQUIRE_PINNED_FINGERPRINT=1 时，run_dd_init / trigger_dd_via_ssh
# 在没有预期指纹（expected_fingerprint=None）时直接阻断，不连 SSH、
# 不传文件、不跑初始化脚本，等操作方提供可信指纹后再放行。
# 默认 0（关）：保持现有无人值守流程（首次连接钉住 + 告警事件），
# 但 DD 成功后旧指纹会从钉住表里清除、首次指纹写进任务记录待核对。
DD_REQUIRE_PINNED_FINGERPRINT_ENV = "DD_REQUIRE_PINNED_FINGERPRINT"


def _require_pinned_fingerprint():
    """是否强制要求预期 host key 指纹（环境变量开关，默认关）。"""
    raw = os.environ.get(DD_REQUIRE_PINNED_FINGERPRINT_ENV, "")

    def _py():
        return raw.strip().lower() in ("1", "true", "yes", "on")

    # 纯判定双跑（require_pinned_env 只消费 require_pinned；
    # blocked 需 expected 上下文，调用方仍按本函数结果 + expected
    # 是否存在自行阻断）。env 读取留 Python。
    if raw.isascii():
        return _rust_op(
            "require_pinned_env",
            {"env_value": raw, "has_expected": True},
            _py, lambda r: r["require_pinned"])
    return _py()
# 延时开启 IPv6 的等待参数（见 enable_ipv6_delayed）：IPv4 就绪后延时
# 几秒再核查（默认 5 秒，IPV6_ENABLE_DELAY_SECONDS）；IPv6 地址出现
# 的轮询共用一个有界等待（默认 5 分钟），不占用 DD 的 10 分钟倒计时
# （DD 等待在那之前已结束）。5 分钟是上限，不是固定等待。
IPV6_ENABLE_TIMEOUT_SECONDS = 5 * 60
IPV6_ENABLE_POLL_SECONDS = 15
IPV6_ENABLE_DELAY_SECONDS = 5
# IPv4 优先写进 /etc/gai.conf 的行（与上游 InstallNET 给纯 IPv4 机加
# 的同一行，L2852 的 PreferIPv4Access；上游只给 IPv4Stack 机加，勾选
# IPv6 的 BiStack 机这里补上）。只在 assign_ipv6=True 的机器上写，
# 纯 IPv4 的机器不动。
IPV6_GAI_PRECEDENCE_LINE = "precedence ::ffff:0:0/96  100"
# 延时开启后实测 IPv6 能通的目标（Cloudflare DNS，ping6 一次）。
# RA 标志开不等于真能拿到地址（甲骨文即使没配 IPv6，RA 的 DHCPv6 标志
# 也是开的，见 bin456789 trans.sh L944-947），所以必须实测。
IPV6_CONNECTIVITY_TARGET = "2606:4700:4700::1111"
# 查 global IPv4 地址与默认路由的命令（延时开启的触发条件：IPv4 已通）。
IPV4_GLOBAL_ADDR_COMMAND = (
    "/sbin/ip -4 addr show scope global 2>/dev/null "
    "|| ip -4 addr show scope global")
IPV4_DEFAULT_ROUTE_COMMAND = (
    "/sbin/ip -4 route show default 2>/dev/null "
    "|| ip -4 route show default")
_GLOBAL_INET4_RE = re.compile(
    # 注意：`ip addr` 的输出里前缀长度与 scope 之间还有 brd 等字段
    # （`inet 10.0.0.72/24 brd 10.0.0.255 scope global ...`），
    # 不能像 IPv6 那样要求 scope 紧跟前缀长度。
    r"inet\s+(\d+\.\d+\.\d+\.\d+)/\d+[^\n]*\s+scope\s+global")
# 查 global IPv6 地址的命令与解析（与 tgbot/ipv6_toggle.py 的
# IP_GLOBAL_ADDR_COMMAND / parse_global_ipv6 同款；本模块不依赖
# tgbot，自备一份）。只认 scope global（排除 fe80::/10 link-local
# 与回环 ::1）。
IPV6_GLOBAL_ADDR_COMMAND = (
    "/sbin/ip -6 addr show scope global 2>/dev/null "
    "|| ip -6 addr show scope global")
_GLOBAL_INET6_RE = re.compile(
    r"inet6\s+([0-9a-fA-F:]+)/\d+\s+scope\s+global")
# =====================================================================


def rewrite_preseed_ipv6_auto(preseed_text):
    """把 preseed.cfg 里 InstallNET 写的 IPv6 static 配置改成 inet6 auto。

    只处理 OCI 实测的 Case B：late_command 里 in-target sed 追加的
    `iface <iface> inet6 static` + address + netmask + gateway +
    dns-nameservers 五段（InstallNET.sh L2881-2882 的展开形式）——
    把五段改成一段 `iface <iface> inet6 auto` 追加。其余内容原样不动。
    本函数是纯文本变换（不读文件、不连网），DD 脚本里嵌的是同一份
    源码（build_dd_script 用 inspect.getsource 取），单元测试直接测它。
    返回 (new_text, status, detail)，status ∈ {"rewritten",
    "already-auto", "refused"}：
      - "rewritten"：已改好，new_text 为改后全文。
      - "already-auto"：late_command 里 IPv6 已是 auto 且无 static，
        无需改动，new_text 为原文。
      - "refused"：认不出 / 不敢改，new_text 为原文，detail 说明原因。
        包括：d-i netcfg 手动配了 IPv6（Case A，static 段由安装器自己
        写，改 late_command 够不着；删 netcfg 行会让 d-i 连 IPv4 段也
        重写，可能造出重复段，不猜）；没有 late_command 行；多个
        inet6 static 段；有 static 段但五段追加的格式认不出。调用方
        （DD 脚本）遇 refused 按失败处理：写 DD_FAILED 标记、重启回
        原系统，绝不带着没改好的 preseed 进安装器。
    """
    import re
    text = preseed_text or ""
    # 1. Case A：d-i netcfg 手动配 IPv6 → 拒绝。
    for m in re.finditer(r"d-i\s+netcfg/get_ipaddress\s+string\s+(\S+)",
                         text):
        if ":" in m.group(1):
            return text, "refused", (
                "preseed 里 d-i netcfg 手动配了 IPv6（Case A），static 段"
                "由安装器自己写，不敢改")
    # 2. 找 late_command 行（单行，InstallNET 生成时即为一行）。
    late = None
    for line in text.splitlines():
        if re.match(r"d-i\s+preseed/late_command\s+string\s+", line):
            late = line
            break
    if late is None:
        return text, "refused", (
            "preseed 里没有 late_command 行，找不到要改的 static 段")
    if late.count("inet6 static") > 1:
        return text, "refused", (
            "late_command 里有多个 inet6 static 段，不敢猜改哪段")
    if "inet6 static" not in late:
        if "inet6 auto" in late:
            return text, "already-auto", (
                "late_command 里 IPv6 已是 auto，无需改动")
        return text, "refused", (
            "late_command 里没有 inet6 static 段，无可改")
    # 3. 把 static 五段追加改成一段 auto 追加。$a 后面的制表符在文件里
    # 可能是 `\t`（反斜杠+t）、`\\t`（两个反斜杠+t）或真 TAB，写
    # 法都认；段与段之间以 `;` 分隔。
    block_re = re.compile(
        r"in-target\s+sed\s+-i\s+'\$aiface\s+(\S+)\s+inet6\s+static'\s+"
        r"/etc/network/interfaces;\s*"
        r"in-target\s+sed\s+-i\s+'\$a(?:\\+t|\t| )?address\s+\S+'\s+"
        r"/etc/network/interfaces;\s*"
        r"in-target\s+sed\s+-i\s+'\$a(?:\\+t|\t| )?netmask\s+\S+'\s+"
        r"/etc/network/interfaces;\s*"
        r"in-target\s+sed\s+-i\s+'\$a(?:\\+t|\t| )?gateway\s+\S+'\s+"
        r"/etc/network/interfaces;\s*"
        r"in-target\s+sed\s+-i\s+'\$a(?:\\+t|\t| )?dns-nameservers\s+"
        r"[^']+'\s+/etc/network/interfaces")
    m = block_re.search(late)
    if m is None:
        return text, "refused", (
            "late_command 里有 inet6 static 段，但五段追加的格式认不出，"
            "不敢改")
    iface = m.group(1)
    replacement = ("in-target sed -i '$aiface %s inet6 auto' "
                   "/etc/network/interfaces" % iface)
    new_late = late[:m.start()] + replacement + late[m.end():]
    # 4. 复核：该行含 auto 恰一次、不含 static；其余行原样。
    if new_late.count("inet6 auto") != 1 or "inet6 static" in new_late:
        return text, "refused", (
            "改写后复核失败（auto 不是恰一次或 static 还在）")
    return text.replace(late, new_late, 1), "rewritten", (
        f"已把 preseed 里 {iface} 的 inet6 static 改成 inet6 auto")


def _preseed_rewrite_script_lines():
    """生成 DD 脚本里嵌的 preseed 改写 Python 程序行（heredoc 内容）。

    程序本体就是 rewrite_preseed_ipv6_auto 的源码（inspect.getsource
    取，保证 DD 脚本里跑的与单元测试测的是同一份逻辑），加一段驱动：
    读 argv[1]（默认 /tmp/boot/preseed.cfg），改写后写回并复核；
    refused 时退出 1（DD 脚本写失败标记、重启回原系统）。
    生成时拿不到源码直接抛错（fail closed，不生成缺改写步骤的脚本）。
    """
    import inspect
    try:
        fn_src = inspect.getsource(rewrite_preseed_ipv6_auto)
    except (OSError, TypeError) as exc:
        raise RuntimeError(
            f"取不到 rewrite_preseed_ipv6_auto 源码：{exc}")
    driver = [
        "import re, sys",
        "",
        fn_src.rstrip("\n"),
        "",
        "def _main():",
        "    path = sys.argv[1] if len(sys.argv) > 1 else "
        "\"/tmp/boot/preseed.cfg\"",
        "    try:",
        "        with open(path) as f:",
        "            text = f.read()",
        "    except OSError as exc:",
        "        print(f\"preseed not readable: {exc}\", file=sys.stderr)",
        "        return 1",
        "    new_text, status, detail = rewrite_preseed_ipv6_auto(text)",
        "    print(detail)",
        "    if status == \"refused\":",
        "        print(\"preseed IPv6 rewrite refused\", file=sys.stderr)",
        "        return 1",
        "    if status == \"rewritten\":",
        "        try:",
        "            with open(path, \"w\") as f:",
        "                f.write(new_text)",
        "        except OSError as exc:",
        "            print(f\"preseed not writable: {exc}\", "
        "file=sys.stderr)",
        "            return 1",
        "        with open(path) as f:",
        "            verify = f.read()",
        "        if \"inet6 static\" in verify:",
        "            print(\"verify failed: inet6 static still present\", "
        "file=sys.stderr)",
        "            return 1",
        "        if \"inet6 auto\" not in verify:",
        "            print(\"verify failed: inet6 auto missing\", "
        "file=sys.stderr)",
        "            return 1",
        "    return 0",
        "",
        "sys.exit(_main())",
    ]
    return driver


def build_dd_script(root_password, ssh_port=DD_SSH_PORT, enable_ipv6=False,
                    region=None):
    """生成 DD 命令脚本（经 SSH 传到已启动的原系统上执行，见
    trigger_dd_via_ssh；v2.41.0 起不再放进 user-data 里首启触发）。

    与用户给的命令一致：下载 InstallNET.sh，重装 Debian 13，
    SSH 端口为调用方选的端口（默认 DD_SSH_PORT），swap 1024MB，root 密码用调用方生成的 UUID。
    IPv6（2026-12-08 新策略，默认关、勾选延时开；方案走 (b)，见本
    模块顶端的 IPv6 策略注释）：
      - enable_ipv6=False（默认）：安装命令加 --setipv6 0
        --networkstack ipv4（见 DD_INSTALLNET_NO_IPV6_ARGS），新系统
        以 ipv6.disable=1 启动、preseed 不写 inet6 段，首次启动只走
        IPv4，不复发 dhcpcd/ifup 抢网卡的冲突。
      - enable_ipv6=True：安装命令不加禁 IPv6 开关（InstallNET 正常
        探测 BiStack），但在 InstallNET 跑完、reboot 之前多两步：
        ① 用内嵌的 Python 程序改 /tmp/boot/preseed.cfg，把 late_command
        里的 `iface <iface> inet6 static` 五段追加改成一段
        `iface <iface> inet6 auto` 追加（见 rewrite_preseed_ipv6_auto），
        改后复核（auto 恰一次、无 static）；② v2.43.1 新增：改写成功后
        重新打包 initrd——InstallNET 在 L4504 已把 /tmp/boot 打进 initrd，
        只改磁盘上的 preseed.cfg 安装器看不到（v2.43.0 5 轮 0/5 的根因），
        须用 InstallNET 同款命令（find . | cpio -o -H newc | gzip -1）
        把 /tmp/boot 重新打包成 /tmp/initrd.img，拷回安装器用的位置
        （/boot/initrd.img 优先，否则 $HOME/loader/initrd.img），再解包
        校验解出的 preseed.cfg 含 inet6 auto 恰一次且无 inet6 static，
        校验通过才 reboot 进安装器；改不掉（认不出格式、遇到 Case A 等）
        或打包/拷贝/校验失败时写 DD_FAILED 标记、重启回原系统，绝不带着
        没改好、没校验的 preseed/initrd 进安装器。首次启动只有
        `inet dhcp` + `inet6 auto`，
        dhcpcd 一个管理者同时拿 IPv4 与 IPv6；DD 完成后再由面板经 SSH
        延时核实 IPv6（见 enable_ipv6_delayed），全程不改 grub、不重启。
    另外在最后无条件 sleep 5 再 reboot：InstallNET.sh 上游结尾
    只打印 "Input 'reboot' ..." 就 exit 1，不会自动重启（上游把
    sleep 5 && reboot 注释掉了），不加这句 DD 会一直等不到新系统
    而 30 分钟超时。DD 命令和最后的 reboot 连成一条命令，用分号
    链起来（InstallNET.sh 正常走完也 exit 1，用 && 链永远跑不到
    reboot，所以必须用 ;，不能用 &&）；
    装失败时 reboot 只是原地重启回原系统，不会丢机器。
    region：实例所在区域（如 us-sanjose-1）；圣何塞时安装命令加
    -mirror http://mirrors.ocf.berkeley.edu/debian（Berkeley 快镜像，
    v2.43.2 DD 提速），其他区域不加（保持现有行为）。InstallNET 的
    selectMirror 先试 -mirror 的值，不通自动 fallback 到
    deb.debian.org 等下一个，所以是 fail-safe。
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
    # 勾选 IPv6 时安装命令不加禁 IPv6 开关（见 build_dd_script 的
    # docstring）；不勾选时加 --setipv6 0 --networkstack ipv4。
    # 圣何塞时再加 -mirror 快镜像（见 dd_installnet_mirror）。
    mirror = dd_installnet_mirror(region)
    sums_base = dd_netboot_sums_base(region)
    codename = dd_debian_codename()
    installnet_cmd = (
        f"bash InstallNET.sh -{DD_OS} {DD_VERSION}"
        f' -port "{ssh_port}" -pwd {quoted_password}'
        f' -swap "{DD_SWAP_MB}"'
        + (f' -mirror "{mirror}"' if mirror else "")
        + ("" if enable_ipv6 else f" {DD_INSTALLNET_NO_IPV6_ARGS}"))
    # v2.43.1：preseed 改写成功后重新打包 initrd（只在勾选 IPv6 时生成；
    # 不勾选时脚本里不出现打包步骤）。根因见本模块顶端 IPv6 策略注释 (b)⑤：
    # InstallNET 在 L4504 已把 /tmp/boot 打进 initrd，磁盘上的 preseed.cfg
    # 只是残留文件，只改它安装器看不到。打包用 InstallNET 同款命令，拷回
    # 安装器用的位置（/boot/initrd.img 优先，P1 校验的就是它；否则
    # $HOME/loader/initrd.img），再解包校验 preseed；任一步失败返回 1，
    # 原因写进 _dd_repack_reason，调用方写 DD_FAILED 标记、重启回原系统。
    # 打包/解包的层层关卡（缺 cpio/gzip、/tmp/boot 不存在、打包失败、
    # 拷回失败、gzip -t 不过、解包失败、解出的 preseed 缺失/仍有 static/
    # auto 不是恰一次）任一不过都判失败——绝不带着没校验的 initrd 进安装器。
    if enable_ipv6:
        _repack_fn_lines = [
            "# ---- v2.43.1：preseed 改写后重新打包 initrd ----",
            "# InstallNET 在 L4504 把 /tmp/boot 整个打进 initrd（find . |",
            "# cpio -o -H newc | gzip -1 >/tmp/initrd.img），loaderMode==0",
            "# 时再拷到 /boot/initrd.img（L4865）；安装器从 initrd 里读",
            "# preseed.cfg，磁盘上的 /tmp/boot/preseed.cfg 只是残留文件。",
            "# 只改它不打包，安装器看到的仍是旧 static（v2.43.0 5 轮 0/5）。",
            "# 打包后拷回安装器用的位置，再解包校验 preseed 才进安装器。",
            "_dd_repack_initrd() {",
            "  _dd_repack_reason=\"\"",
            "  command -v cpio >/dev/null 2>&1 || "
            "{ _dd_repack_reason=\"cpio not found\"; return 1; }",
            "  command -v gzip >/dev/null 2>&1 || "
            "{ _dd_repack_reason=\"gzip not found\"; return 1; }",
            "  [ -d /tmp/boot ] || "
            "{ _dd_repack_reason=\"/tmp/boot missing\"; return 1; }",
            "  [ -f /tmp/boot/preseed.cfg ] || "
            "{ _dd_repack_reason=\"/tmp/boot/preseed.cfg missing\"; "
            "return 1; }",
            "  (cd /tmp/boot && find . | cpio -o -H newc | gzip -1 "
            "> /tmp/initrd.img) 2>/dev/null || "
            "{ _dd_repack_reason=\"repack initrd failed\"; return 1; }",
            "  [ -s /tmp/initrd.img ] || "
            "{ _dd_repack_reason=\"repacked /tmp/initrd.img empty\"; "
            "return 1; }",
            "  gzip -t /tmp/initrd.img 2>/dev/null || "
            "{ _dd_repack_reason=\"repacked initrd gzip check failed\"; "
            "return 1; }",
            "  if [ -f /boot/initrd.img ]; then",
            "    cp /tmp/initrd.img /boot/initrd.img 2>/dev/null || "
            "{ _dd_repack_reason=\"copy to /boot/initrd.img failed\"; "
            "return 1; }",
            "  elif [ -f \"$HOME/loader/initrd.img\" ]; then",
            "    cp /tmp/initrd.img \"$HOME/loader/initrd.img\" "
            "2>/dev/null || "
            "{ _dd_repack_reason=\"copy to \\$HOME/loader/initrd.img "
            "failed\"; return 1; }",
            "  else",
            "    _dd_repack_reason=\"no installer initrd target found "
            "(/boot/initrd.img or \\$HOME/loader/initrd.img)\"",
            "    return 1",
            "  fi",
            "  _dd_verify_dir=\"$(mktemp -d)\" || "
            "{ _dd_repack_reason=\"mktemp failed\"; return 1; }",
            "  (cd \"$_dd_verify_dir\" && gzip -dc /tmp/initrd.img "
            "| cpio -id 2>/dev/null) || "
            "{ _dd_repack_reason=\"unpack repacked initrd failed\"; "
            "rm -rf \"$_dd_verify_dir\"; return 1; }",
            "  if [ ! -f \"$_dd_verify_dir/preseed.cfg\" ]; then",
            "    _dd_repack_reason=\"preseed.cfg missing from repacked "
            "initrd\"",
            "    rm -rf \"$_dd_verify_dir\"",
            "    return 1",
            "  fi",
            "  if grep -q \"inet6 static\" \"$_dd_verify_dir/preseed.cfg\"; "
            "then",
            "    _dd_repack_reason=\"repacked initrd preseed still has "
            "inet6 static\"",
            "    rm -rf \"$_dd_verify_dir\"",
            "    return 1",
            "  fi",
            "  _dd_auto_count=\"$(grep -o \"inet6 auto\" "
            "\"$_dd_verify_dir/preseed.cfg\" | wc -l | tr -d ' ')\"",
            "  if [ \"$_dd_auto_count\" != \"1\" ]; then",
            "    _dd_repack_reason=\"repacked initrd preseed does not "
            "have exactly one inet6 auto\"",
            "    rm -rf \"$_dd_verify_dir\"",
            "    return 1",
            "  fi",
            "  rm -rf \"$_dd_verify_dir\"",
            "  return 0",
            "}",
        ]
    else:
        _repack_fn_lines = []
    # 勾选 IPv6 时 P1 校验通过后的成功分支：先改 preseed（static→auto），
    # 再重新打包 initrd 并解包校验（v2.43.1，见上）；校验通过才 reboot
    # 进安装器；改不掉或打包/校验失败时写失败标记、重启回原系统（复用 P1
    # 失败回退路径）。不勾选时成功分支就是原来的 sleep 5; reboot。
    if enable_ipv6:
        _success_branch = [
            "  _dd_log \"installer files ok, rewriting preseed IPv6 "
            "static -> auto\"",
            "  if python3 - /tmp/boot/preseed.cfg <<'PYEOF'",
            *_preseed_rewrite_script_lines(),
            "PYEOF",
            "  then",
            "    _dd_log \"preseed IPv6 rewrite ok, repacking initrd\"",
            "    if _dd_repack_initrd; then",
            "      _dd_log \"initrd repacked and verified, rebooting "
            "into installer\"",
            "      sleep 5; reboot",
            "    else",
            "      _dd_log \"initrd repack/verify FAILED "
            "($_dd_repack_reason), aborting DD\"",
            f"      echo '{DD_FAILED_MARKER_PREFIX} initrd repack/verify "
            f"failed: '\"$_dd_repack_reason\" > {DD_FAILED_MARKER_PATH}",
            "      _dd_rollback_to_original",
            "      sleep 5; reboot",
            "    fi",
            "  else",
            "    _dd_log \"preseed IPv6 rewrite FAILED, aborting DD\"",
            f"    echo '{DD_FAILED_MARKER_PREFIX} preseed IPv6 "
            f"static->auto rewrite failed' > {DD_FAILED_MARKER_PATH}",
            "    _dd_rollback_to_original",
            "    sleep 5; reboot",
            "  fi",
        ]
    else:
        _success_branch = [
            "  _dd_log \"installer files ok, rebooting into installer\"",
            "  sleep 5; reboot",
        ]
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
        "# v2.43.2 ① netboot 官方 SHA256SUMS 比对：sums 源与 InstallNET",
        "# 下载同源（圣何塞 Berkeley、其他区域 deb.debian.org），一律",
        "# 走 https；架构在目标机上按 uname -m 判定（测试可用",
        "# DD_NETBOOT_ARCH 覆盖），sums 文件可用 DD_NETBOOT_SUMS_FILE",
        "# 注入（测试用，不碰网络）。initrd 比 pristine 件",
        "# /tmp/initrd.img.gz，不是 /boot/initrd.img——后者已被 InstallNET",
        "# 在 L4504 打包过，拿它比 sums 永远对不上（见 P1 校验块注释）。",
        f"DD_NETBOOT_SUMS_BASE=\"{sums_base}\"",
        f"DD_DEBIAN_CODENAME=\"{codename}\"",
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
        "# v2.43.2 SHA256SUMS 误报修复：InstallNET 跑之前先清掉上轮残留",
        "# 的 /tmp/initrd.img.gz、/tmp/initrd.img、/tmp/vmlinuz，确保 P1",
        "# 比对的 pristine 件是本轮新鲜下载的（陈旧件会把坏下载误放行）。",
        "# 文件不存在也不报错（rm -f），不改安装流程、不改 DD 触发逻辑。",
        "rm -f /tmp/initrd.img.gz /tmp/initrd.img /tmp/vmlinuz",
        installnet_cmd,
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
        # 失败回退（grub 回退修复）：InstallNET 把安装器菜单项插到
        # grub.cfg 第 0 项，原系统入口整体后移一位。只 unset
        # next_entry 不改默认项时，失败 reboot 仍按默认 0 进安装器
        # （回退失效、可能反复进安装器）。失败分支必须先调本函数：
        # 数字默认时按非安装项顺序定位原入口的实际索引（安装项可能
        # 前插/追加/累积，不能固定 +1）；saved/标题默认按名引用、
        # 不受插入影响，只清 next_entry。/etc/default/grub 不动
        # （下次 update-grub 重生成后安装器项消失，数字默认自动
        # 回到原义；改它反而会在重生成后错位一位）。
        "_dd_rollback_to_original() {",
        "  for _dd_cmd in grub2-editenv grub-editenv; do",
        "    if command -v \"$_dd_cmd\" >/dev/null 2>&1; then",
        "      \"$_dd_cmd\" unset next_entry >/dev/null 2>&1 && break",
        "    fi",
        "  done",
        "  case \"$DD_ORIG_DEFAULT\" in",
        "    *[!0-9]*|'') return 0 ;;",
        "  esac",
        "  for _dd_cfg in ${DD_GRUB_CFGS:-/boot/grub/grub.cfg /boot/grub2/grub.cfg}; do",
        "    [ -f \"$_dd_cfg\" ] || continue",
        # 按原系统入口定位，不固定 +1：InstallNET grub2 分支把安装项
        # 追加到末尾（原入口不后移），grub1 分支前插（重试时旧安装项
        # 累积、原入口后移多位）。数非安装项：第 DD_ORIG_DEFAULT 个
        # 非安装 menuentry 在当前 grub.cfg 里的实际索引即回退目标。
        "    _dd_target=$(awk -v want=\"$DD_ORIG_DEFAULT\" '",
        "      /^[[:space:]]*menuentry[[:space:]]/ {",
        "        idx++",
        "        if ($0 ~ /menuentry '\\''Install /) next",
        "        if (seen++ == want) { print idx - 1; exit }",
        "      }' \"$_dd_cfg\" 2>/dev/null)",
        "    [ -n \"$_dd_target\" ] || _dd_target=$DD_ORIG_DEFAULT",
        "    sed -i \"s|^[[:space:]]*set default=\\\"[0-9][0-9]*\\\"|   set default=\\\"$_dd_target\\\"|\" \"$_dd_cfg\" 2>/dev/null || true",
        "    _dd_log \"GRUB rollback: default set to original entry $_dd_target in $_dd_cfg\"",
        "  done",
        "}",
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
        "# v2.43.2 ①：架构按 uname -m 判定（测试可用 DD_NETBOOT_ARCH",
        "# 覆盖）。arm64 内核 magic 是 ARMd（偏移 56），amd64 是 bzImage",
        "# 的 HdrS（偏移 514）；之前只认 ARMd，amd64 到这步必失败。",
        "  _dd_uname_arch=\"${DD_NETBOOT_ARCH:-$(uname -m 2>/dev/null)}\"",
        "  case \"$_dd_uname_arch\" in",
        "    aarch64|arm64) _dd_deb_arch=\"arm64\" ;;",
        "    x86_64|amd64) _dd_deb_arch=\"amd64\" ;;",
        "    *) _dd_files_reason=\"unsupported architecture for "
        "installer check: $_dd_uname_arch\"; return 1 ;;",
        "  esac",
        "  if [ \"$_dd_deb_arch\" = \"arm64\" ]; then",
        "    _dd_magic=\"$(od -An -tx1 -j 56 -N 4 /boot/vmlinuz 2>/dev/null "
        "| tr -d ' \\n')\"",
        "    if [ \"$_dd_magic\" != \"41524d64\" ]; then",
        "      if [ \"$(od -An -tx1 -N 2 /boot/vmlinuz 2>/dev/null "
        "| tr -d ' \\n')\" = \"1f8b\" ]; then",
        "        _dd_magic=\"$(gzip -dc /boot/vmlinuz 2>/dev/null "
        "| od -An -tx1 -j 56 -N 4 | tr -d ' \\n')\"",
        "      fi",
        "      [ \"$_dd_magic\" = \"41524d64\" ] || "
        "{ _dd_files_reason=\"vmlinuz is not a Linux kernel ARM64 Image "
        "(bad magic)\"; return 1; }",
        "    fi",
        "  else",
        "    _dd_magic=\"$(od -An -tx1 -j 514 -N 4 /boot/vmlinuz 2>/dev/null "
        "| tr -d ' \\n')\"",
        "    if [ \"$_dd_magic\" != \"48647253\" ]; then",
        "      if [ \"$(od -An -tx1 -N 2 /boot/vmlinuz 2>/dev/null "
        "| tr -d ' \\n')\" = \"1f8b\" ]; then",
        "        _dd_magic=\"$(gzip -dc /boot/vmlinuz 2>/dev/null "
        "| od -An -tx1 -j 514 -N 4 | tr -d ' \\n')\"",
        "      fi",
        "      [ \"$_dd_magic\" = \"48647253\" ] || "
        "{ _dd_files_reason=\"vmlinuz is not a Linux kernel amd64 bzImage "
        "(bad magic)\"; return 1; }",
        "    fi",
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
        "# v2.43.2 ①：netboot 官方 SHA256SUMS 比对——只比对、不改下载",
        "# 流程。linux 比 /boot/vmlinuz（内核从不被改，InstallNET 只复制，",
        "# L4866）；initrd 比 pristine 件 /tmp/initrd.img.gz——/boot/initrd.img",
        "# 在 P1 时已被 InstallNET 在 L4504 打包过（preseed 已打进），拿它比",
        "# pristine sums 永远对不上（v2.43.2 每轮 DD 假失败的根因，2026-12-08",
        "# 第 16 轮实测）。pristine initrd.gz 在 /tmp/initrd.img.gz：InstallNET",
        "# 解包前把下载件 rename 到那里（gzip -d 从 stdin 读，不删源文件），",
        "# 且两个分支里从不删除。sums 拉不到、条目缺失、pristine 件找不到、",
        "# 哈希对不上都明确报错、不静默跳过；DD_NETBOOT_SUMS_FILE 只供测试",
        "# 注入（不碰网络）。",
        "  if [ -n \"${DD_NETBOOT_SUMS_FILE:-}\" ]; then",
        "    _dd_sums_file=\"$DD_NETBOOT_SUMS_FILE\"",
        "    [ -s \"$_dd_sums_file\" ] || "
        "{ _dd_files_reason=\"netboot SHA256SUMS file missing or empty: "
        "$_dd_sums_file\"; return 1; }",
        "  else",
        "    _dd_sums_url=\"${DD_NETBOOT_SUMS_BASE}/dists/${DD_DEBIAN_CODENAME}/main/installer-${_dd_deb_arch}/current/images/SHA256SUMS\"",
        "    _dd_sums_file=\"$(mktemp)\" || "
        "{ _dd_files_reason=\"mktemp failed for SHA256SUMS\"; return 1; }",
        "    if ! curl -fsSL --proto '=https' --tlsv1.2 --max-time 60 "
        "-o \"$_dd_sums_file\" \"$_dd_sums_url\" 2>/dev/null; then",
        "      _dd_files_reason=\"netboot SHA256SUMS download failed: "
        "$_dd_sums_url\"",
        "      rm -f \"$_dd_sums_file\"",
        "      return 1",
        "    fi",
        "    [ -s \"$_dd_sums_file\" ] || "
        "{ _dd_files_reason=\"netboot SHA256SUMS empty: $_dd_sums_url\"; "
        "rm -f \"$_dd_sums_file\"; return 1; }",
        "  fi",
        "  _dd_expected_linux=\"$(awk -v p=\"./netboot/debian-installer/${_dd_deb_arch}/linux\" "
        "'{f=$2; sub(/^\\*/, \"\", f); if (f == p) {print $1; exit}}' "
        "\"$_dd_sums_file\")\"",
        "  _dd_expected_initrd=\"$(awk -v p=\"./netboot/debian-installer/${_dd_deb_arch}/initrd.gz\" "
        "'{f=$2; sub(/^\\*/, \"\", f); if (f == p) {print $1; exit}}' "
        "\"$_dd_sums_file\")\"",
        "  if [ -z \"${DD_NETBOOT_SUMS_FILE:-}\" ]; then "
        "rm -f \"$_dd_sums_file\"; fi",
        "  case \"$_dd_expected_linux\" in",
        "    \"\"|*[!0-9a-f]*) _dd_files_reason=\"SHA256SUMS has no valid "
        "entry for netboot/debian-installer/${_dd_deb_arch}/linux\"; "
        "return 1 ;;",
        "  esac",
        "  [ \"${#_dd_expected_linux}\" = \"64\" ] || "
        "{ _dd_files_reason=\"SHA256SUMS has no valid entry for "
        "netboot/debian-installer/${_dd_deb_arch}/linux\"; return 1; }",
        "  case \"$_dd_expected_initrd\" in",
        "    \"\"|*[!0-9a-f]*) _dd_files_reason=\"SHA256SUMS has no valid "
        "entry for netboot/debian-installer/${_dd_deb_arch}/initrd.gz\"; "
        "return 1 ;;",
        "  esac",
        "  [ \"${#_dd_expected_initrd}\" = \"64\" ] || "
        "{ _dd_files_reason=\"SHA256SUMS has no valid entry for "
        "netboot/debian-installer/${_dd_deb_arch}/initrd.gz\"; return 1; }",
        "  _dd_actual_linux=\"$(sha256sum /boot/vmlinuz 2>/dev/null "
        "| awk '{print $1}')\"",
        "# v2.43.2 SHA256SUMS 误报修复：initrd 的哈希目标是 pristine 件",
        "# /tmp/initrd.img.gz（InstallNET 解包前 rename 到那里、从不删除），",
        "# 不是 /boot/initrd.img（L4504 已打包过）。缺失或为空即 fail-closed，",
        "# 不静默跳过、不回落到 /boot/initrd.img。",
        "  [ -s /tmp/initrd.img.gz ] || "
        "{ _dd_files_reason=\"pristine initrd not found: "
        "/tmp/initrd.img.gz missing or empty\"; return 1; }",
        "  _dd_actual_initrd=\"$(sha256sum /tmp/initrd.img.gz 2>/dev/null "
        "| awk '{print $1}')\"",
        "  [ \"$_dd_actual_linux\" = \"$_dd_expected_linux\" ] || "
        "{ _dd_files_reason=\"vmlinuz SHA256 mismatch with official "
        "SHA256SUMS (netboot linux)\"; return 1; }",
        "  [ \"$_dd_actual_initrd\" = \"$_dd_expected_initrd\" ] || "
        "{ _dd_files_reason=\"pristine initrd.gz (/tmp/initrd.img.gz) "
        "SHA256 mismatch with official "
        "SHA256SUMS (netboot initrd.gz)\"; return 1; }",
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
        # v2.43.1：勾选 IPv6 时这里才有 _dd_repack_initrd 定义（见上），
        # 不勾选时 _repack_fn_lines 为空、脚本里不出现打包步骤。
        *_repack_fn_lines,
        "if _dd_installer_files_ok && "
        "[ \"$_dd_cfg_found\" = \"0\" -o \"$_dd_menuentry_missing\" = \"0\" ] "
        "&& [ \"$_dd_grub_check_ok\" = \"1\" ]; then",
        *_success_branch,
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
        "  _dd_rollback_to_original",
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
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        # 只剥成对引号；strip('"').strip("'") 会把值本身的首尾引号
        # 字符也吃掉，造成误判。
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        fields[key.strip()] = value
    return fields


def _is_debian13_fields(fields):
    """os-release 字段是否 Debian 13：ID 须恰为 debian（衍生发行版
    ID_LIKE=debian 不算）；VERSION_ID 认 13 与 13.x 点版本（只认
    精确 "13" 会把点版本写法误判为没装好、DD 等到超时）；无
    VERSION_ID 时认 VERSION_CODENAME=trixie。"""
    if fields.get("ID") != "debian":
        return False
    version = (fields.get("VERSION_ID") or "").strip()
    if version:
        return re.fullmatch(r"13(\.\d+)?", version) is not None
    return fields.get("VERSION_CODENAME") == "trixie"


def _is_debian13(client):
    """检查实例系统是否为 Debian 13（读 /etc/os-release）。"""
    try:
        out, _ = _run_ssh_command(client, "cat /etc/os-release")
    except Exception:  # noqa: BLE001 - 读不到按没装好处理
        return False
    return _is_debian13_fields(_parse_os_release_fields(out))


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
    （已在文件里的跳过）；返回 (added_count, present_count,
    error_or_None)：added_count 是本次新追加的条数，present_count
    是调用后确认在 authorized_keys 里的条数（新追加 + 本来就在，
    P0-16 关密码登录的判断用它——用户 key 本来就在表里时新增数为 0
    但关密码仍是安全的）。
    keys 是公钥字符串列表（用户 keys + guard 公钥）。
    expected_fingerprint：预期 host key 指纹（见 run_dd_init），传了
    只接受该指纹。

    安全（C-16 + G-02，v2.31.2）：
      - 先逐条严格校验公钥格式（validate_ssh_public_key：类型 +
        base64 体 + 可选注释，拒绝换行/控制字符），含 ' + $(...) 或
        换行的伪造 key 在连 SSH 之前就被拒绝，绝不拼进远程命令；
      - 校验过的 key 用 shlex.quote() 引用，不用 repr()——repr() 在
        含 ' 时改用双引号包裹，$(...) 会被远程 shell 执行；
      - 去重用 grep -Fq 字面匹配完整身份（类型 + 完整 base64 blob）：
        只比前 40 字符会把所有 nistp256 公钥判成同一把（前缀相同），
        guard 公钥被误报已存在而漏加；完整身份下不同公钥分别写入，
        同一把改注释仍幂等。
    """
    keys = [k.strip() for k in (keys or []) if k and k.strip()]
    if not keys:
        return 0, 0, None
    for index, key in enumerate(keys, start=1):
        try:
            validate_ssh_public_key(key)
        except ValueError as exc:
            return 0, 0, f"第 {index} 条 SSH 公钥格式无效，已拒绝：{exc}"
    try:
        client = _ssh_connect(public_ip, port, password, timeout=timeout,
                             host_key_store=host_key_store,
                             expected_fingerprint=expected_fingerprint)
    except Exception as exc:  # noqa: BLE001 - 连不上就报给调用方
        return 0, 0, f"SSH 连接失败：{exc}"
    try:
        added = 0
        present = 0
        for key in keys:
            parts = key.split()
            marker = f"{parts[0]} {parts[1]}"
            # Single-quoted marker is safe (type/blob have no quote); the
            # key itself goes through shlex.quote() so any quote in it is
            # escaped. marker 是类型+完整 blob、无引号；key 本身用
            # shlex.quote() 转义后写进命令。行尾无注释时整行恰为
            # marker（grep -Fxq），有注释时 marker 后跟空格。
            # The shell prints ADDED only when it actually appends.
            # 只有真正追加时才打印 ADDED，已存在时打印 EXISTS。
            cmd = (
                "mkdir -p /root/.ssh && chmod 700 /root/.ssh && "
                "touch /root/.ssh/authorized_keys && "
                "chmod 600 /root/.ssh/authorized_keys && "
                f"if grep -Fq '{marker} ' /root/.ssh/authorized_keys "
                f"|| grep -Fxq '{marker}' /root/.ssh/authorized_keys; then "
                f"echo EXISTS; else echo {shlex.quote(key)} >> /root/.ssh/authorized_keys && echo ADDED; fi"
            )
            try:
                out, _err = _run_ssh_command(client, cmd, timeout=30)
            except Exception as exc:  # noqa: BLE001 - 单条失败不拖垮其余
                return added, present, f"写公钥失败：{exc}"
            if "ADDED" in out:
                added += 1
                present += 1
            elif "EXISTS" in out:
                # 已在表里：没新追加，但调用后它确实在 authorized_keys
                # 里，present 照样计（P0-16 判断关密码用）。
                present += 1
        return added, present, None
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
                expected_fingerprint=None, on_dd_failed=None,
                ready_port_out=None):
    """等 DD 完成：目标端口能用 DD 密码 SSH 登录且系统是 Debian 13。

    每轮按（目标端口 → DD_SSH_PORT → 22）顺序试（ssh_ports_to_try
    统一口径）：目标端口是 DD 时 InstallNET 与加固脚本设的端口；
    回落默认端口与 22 是兜底（DD 还没改端口、或端口被改回默认时
    仍能等到）。返回 True（DD 完成）或 False（超时/被取消）。
    期间不抛异常，连接失败都按“还没好”处理继续轮询。
    host_key_store 传了则每次连接都按 (主机, 端口) 钉住/比对 host key
    指纹：同一端点指纹变了立即停轮询（可能中间人），调
    on_host_key_mismatch(public_ip) 告警后返回 False（不等超时）。
    目标端口与 22 回落端口分开钉——DD 时 22 是旧系统、目标端口是
    新系统，指纹不同是重装的正常结果，不会误报。
    expected_fingerprint 传了则只接受该指纹（优先于 host_key_store
    的首次钉住，见 run_dd_init）。
    ready_port_out 传了（list）则成功时把实际连通端口写进
    ready_port_out[0]——回落端口（默认/22）连通时后续初始化必须
    走实际端口，不能仍按目标端口连。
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
                        if ready_port_out is not None:
                            ready_port_out[:] = [try_port]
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
    if stop_event is not None and stop_event.is_set():
        return False, None, ""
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
        cmd = ("grep -E '^(ID|VERSION_ID|VERSION_CODENAME)=' "
               "/etc/os-release; "
               "systemctl is-active ssh || systemctl is-active sshd")
        if require_dropin:
            cmd += f"; grep -h PasswordAuthentication {ROOT_LOGIN_CONF}"
        out, _ = _run_ssh_command(client, cmd)
    except Exception as exc:  # noqa: BLE001 - 读状态失败即验证不通过
        return False, f"读实例状态失败：{exc}"
    finally:
        client.close()
    fields = _parse_os_release_fields(out)
    # is-active 输出须整行恰为 active：子串匹配会把 inactive 也
    # 当成运行中（"active" in "inactive"）。
    ok = (_is_debian13_fields(fields)
          and any(line.strip() == "active"
                  for line in out.splitlines()))
    if require_dropin:
        ok = ok and "PasswordAuthentication yes" in out
    if ok:
        return True, "root 密码登录已验证可用，sshd 运行中。"
    return False, f"状态不符：{out.strip()}"


def disable_password_login_on_host(public_ip, password, port=DD_SSH_PORT,
                                   host_key_store=None,
                                   expected_fingerprint=None):
    """DD 完成后关闭密码登录（P0-16）：只留 SSH 密钥登录。

    远程写 drop-in（覆盖 run_init_script 跑完后强制写回的
    PasswordAuthentication yes）→ sshd -t 校验 → 重启 sshd → 读
    sshd -T 核实 PasswordAuthentication 已是 no。sshd -t 不过时
    把 drop-in 写回 yes + reload（回滚），再返回失败。
    返回 (ok, detail)。调用方失败时只告警、不判 DD 失败。
    expected_fingerprint：预期 host key 指纹（见 run_dd_init），传了
    只接受该指纹。
    """
    try:
        client = _ssh_connect(public_ip, port, password,
                              host_key_store=host_key_store,
                              expected_fingerprint=expected_fingerprint)
    except Exception as exc:  # noqa: BLE001 - 连不上即失败
        return False, f"关闭密码登录失败：SSH 连不上：{exc}"
    try:
        # 1. 写 drop-in：覆盖 60-mbot-root-login.conf 里的 yes。
        _run_ssh_command(
            client,
            "printf 'PermitRootLogin prohibit-password\\n"
            "PasswordAuthentication no\\n' "
            f"> {ROOT_LOGIN_CONF}",
            timeout=15)
        # 2. sshd -t 校验配置；不过即回滚（写回 yes + reload）。
        out, _ = _run_ssh_command(
            client, "sshd -t && echo SSHD_CONFIG_OK", timeout=15)
        if "SSHD_CONFIG_OK" not in out:
            try:
                _run_ssh_command(
                    client,
                    "printf 'PermitRootLogin yes\\nPasswordAuthentication "
                    f"yes\\n' > {ROOT_LOGIN_CONF}; "
                    "systemctl reload ssh || systemctl reload sshd || true",
                    timeout=15)
            except Exception:  # noqa: BLE001 - 回滚失败也只报原错
                pass
            return False, "关闭密码登录失败：sshd -t 配置校验不过，已回滚"
        # 3. 重启 sshd（Debian 下服务名可能是 ssh 或 sshd）。
        _run_ssh_command(
            client,
            "systemctl restart ssh || systemctl restart sshd",
            timeout=30)
        # 4. 核实生效配置：sshd -T 读出的 PasswordAuthentication 须是 no。
        out, _ = _run_ssh_command(
            client,
            "sshd -T 2>/dev/null | grep -i '^passwordauthentication'",
            timeout=15)
        if "no" not in out.lower():
            return False, ("关闭密码登录失败：sshd -T 核实不到 no："
                           f"{out.strip()}")
        return True, ("密码登录已关闭（PasswordAuthentication no，sshd "
                      "已重启并核实），请用 SSH 密钥登录。")
    except Exception as exc:  # noqa: BLE001 - 任一步异常都按失败报
        return False, f"关闭密码登录失败：{exc}"
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass


def check_dd_security_markers(public_ip, password, port=DD_SSH_PORT,
                              host_key_store=None,
                              expected_fingerprint=None):
    """核查 dd_security.sh 的完成/失败标记（P0-15）。

    返回 (status, detail)：status 为 "ok"（done 在、failed 不在）、
    "failed"（failed 在——优先于 done）、"unknown"（两个标记都不在：
    旧版 dd_security.sh 不写标记，无法核查，调用方只记 debug 跳过，
    不据此判失败；SSH 连不上/读标记出错同样返回 unknown）。
    expected_fingerprint：预期 host key 指纹（见 run_dd_init），传了
    只接受该指纹。
    """
    try:
        client = _ssh_connect(public_ip, port, password,
                              host_key_store=host_key_store,
                              expected_fingerprint=expected_fingerprint)
    except Exception as exc:  # noqa: BLE001 - 连不上即无法核查
        return "unknown", f"加固标记核查失败：SSH 连不上：{exc}"
    try:
        out, _ = _run_ssh_command(
            client,
            f"test -f {DD_SECURITY_DONE_PATH} && echo HAS_DONE; "
            f"test -f {DD_SECURITY_FAILED_PATH} && echo HAS_FAILED; "
            f"head -n 1 {DD_SECURITY_FAILED_PATH} 2>/dev/null",
            timeout=15)
    except Exception as exc:  # noqa: BLE001 - 读标记出错即无法核查
        return "unknown", f"加固标记核查失败：读标记出错：{exc}"
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    has_done = "HAS_DONE" in lines
    has_failed = "HAS_FAILED" in lines
    reason = next((ln for ln in lines
                   if ln not in ("HAS_DONE", "HAS_FAILED")), "")
    if has_failed:
        return "failed", ("dd_security.sh 失败标记存在"
                         f"（{DD_SECURITY_FAILED_PATH}）"
                         + (f"：{reason}" if reason else ""))
    if has_done:
        return "ok", "加固完成标记存在（/var/log/dd-security.done）。"
    return "unknown", ("未见加固完成/失败标记（旧版 dd_security.sh 不写"
                      "标记），跳过核查。")


def _parse_global_ipv6_addresses(text):
    """`ip -6 addr show scope global` 输出里取全部 scope global 地址。

    只认 scope global（排除 fe80::/10 link-local 与回环 ::1），与
    tgbot/ipv6_toggle.py 的 parse_global_ipv6 同款正则（本模块不依赖
    tgbot，自备一份）。
    """
    return _GLOBAL_INET6_RE.findall(text or "")


def _parse_global_ipv4_addresses(text):
    """`ip -4 addr show scope global` 输出里取全部 scope global 地址。"""
    return _GLOBAL_INET4_RE.findall(text or "")


def _normalize_ipv6(address):
    """IPv6 地址归一化（去压缩形式差异再比对；非法返回原值小写）。"""
    try:
        import ipaddress
        return str(ipaddress.IPv6Address(str(address).strip()))
    except ValueError:
        return str(address or "").strip().lower()


def enable_ipv6_delayed(public_ip, password, expected_ipv6=None,
                        port=DD_SSH_PORT,
                        timeout=IPV6_ENABLE_TIMEOUT_SECONDS,
                        poll_interval=IPV6_ENABLE_POLL_SECONDS,
                        sleep=time.sleep, stop_event=None,
                        host_key_store=None, expected_fingerprint=None,
                        delay_seconds=IPV6_ENABLE_DELAY_SECONDS):
    """DD 完成后延时开启 IPv6（仅 assign_ipv6=True 时由 run_dd_init 调）。

    前提（方案 (b)，见本模块顶端的 IPv6 策略注释）：DD 脚本已在安装前
    把 preseed 的 inet6 static 改成 inet6 auto，新系统首次启动只有
    `inet dhcp` + `inet6 auto`，dhcpcd 一个管理者同时拿 IPv4 与 IPv6，
    IPv6 在首次启动时就已起来。这里不改 grub、不重启，只做延时核实
    与 IPv4 优先（全部经 SSH，跨发行版只用 ip/grep/ping 等通用工具）：
      1. 等 IPv4 就绪：global IPv4 地址 + IPv4 默认路由（DD watcher
         已确认 IPv4 SSH 通，这里再核实地址与路由，触发条件就是“IPv4
         已通”，不是固定死等几分钟）；
      2. 延时几秒（默认 5 秒，delay_seconds）：IPv4 刚通，让 dhcpcd
         把 IPv6 拿稳，别抢 IPv4；
      3. 核实 global IPv6 地址已出现（dhcpcd 经 DHCPv6/SLAAC 自动拿，
         不再写静态段），且与 VNIC 分配的 IPv6 一致（expected_ipv6
         传了才比对精确地址；不传时只要求至少一个 global 地址），并
         要求有 IPv6 默认路由；
      4. 实测能通：ping6 一次 Cloudflare DNS（2606:4700:4700::1111）。
         RA 标志开不等于真能拿到地址（甲骨文即使没配 IPv6，RA 的
         DHCPv6 标志也是开的），所以必须实测；ping6 命令不存在时跳过
         该步并在结果里注明（不因此判失败）；
      5. IPv4 优先：/etc/gai.conf 追加 `precedence ::ffff:0:0/96 100`
         （幂等，已有则不动），并核实该行存在；只在 assign_ipv6=True
         的机器上做（本函数只在勾选时调），纯 IPv4 的机器不动。
    等待共用一个有界超时（默认 5 分钟），是上限、不是固定等待；不占用
    DD 的 10 分钟倒计时（DD 等待在那之前已结束）。任一步失败都返回
    (False, 原因)，绝不静默留关；成功返回 (True, 说明)。IPv6 一直不
    出现 / 不通时机器保持纯 IPv4，明确报错，不假装已开。
    host_key_store / expected_fingerprint：复用 DD 流程的 host key
    钉住。
    """
    ensure_dd_enabled()
    port = validate_ssh_port(port)
    deadline = time.monotonic() + timeout

    def _cancelled():
        return stop_event is not None and stop_event.is_set()

    def _fail(reason):
        return False, reason

    try:
        client = _ssh_connect(public_ip, port, password,
                              host_key_store=host_key_store,
                              expected_fingerprint=expected_fingerprint)
    except HostKeyChangedError as exc:
        return _fail(f"延时开启 IPv6 失败：SSH host key 指纹变化（{exc}），"
                     "可能中间人，已停止等待")
    except Exception as exc:  # noqa: BLE001 - 连不上即失败
        return _fail(f"延时开启 IPv6 失败：IPv4 SSH 连不上（{exc}）")
    try:
        # 1. 等 IPv4 就绪：global IPv4 地址 + IPv4 默认路由。
        while True:
            if _cancelled():
                return _fail("延时开启 IPv6 已取消")
            out, _ = _run_ssh_command(client, IPV4_GLOBAL_ADDR_COMMAND,
                                      timeout=15)
            has_v4 = bool(_parse_global_ipv4_addresses(out))
            route4, _ = _run_ssh_command(client, IPV4_DEFAULT_ROUTE_COMMAND,
                                         timeout=15)
            if has_v4 and route4.strip():
                break
            if time.monotonic() >= deadline:
                return _fail("延时开启 IPv6 失败：IPv4 未就绪（无 global "
                             "IPv4 地址或无默认路由）")
            sleep(poll_interval)
        # 2. 延时几秒：IPv4 刚通，让 dhcpcd 把 IPv6 拿稳，别抢 IPv4。
        sleep(delay_seconds)
        # 3. 核实 global IPv6 地址出现且与 VNIC 分配的一致，并有默认路由。
        want = (_normalize_ipv6(expected_ipv6)
                if expected_ipv6 else None)
        addr_poll = 5
        while True:
            if _cancelled():
                return _fail("延时开启 IPv6 已取消")
            out, _ = _run_ssh_command(client, IPV6_GLOBAL_ADDR_COMMAND,
                                      timeout=15)
            found = [_normalize_ipv6(a)
                     for a in _parse_global_ipv6_addresses(out)]
            if want is not None:
                if want in found:
                    break
            elif found:
                break
            if time.monotonic() >= deadline:
                if want is not None:
                    return _fail(
                        "延时开启 IPv6 失败：IPv6 地址与 VNIC 分配的"
                        f"不一致（预期 {expected_ipv6}，实际 "
                        f"{', '.join(found) or '无 global 地址'}）")
                return _fail("延时开启 IPv6 失败：未出现 global IPv6 地址")
            sleep(addr_poll)
        route_out, _ = _run_ssh_command(
            client,
            "/sbin/ip -6 route show default 2>/dev/null "
            "|| ip -6 route show default",
            timeout=15)
        if not route_out.strip():
            return _fail("延时开启 IPv6 失败：已有 global IPv6 地址"
                         f"（{', '.join(found)}），但无 IPv6 默认路由")
        # 4. 实测能通：ping6 一次；命令不存在时跳过并注明。
        ping_note = ""
        ping_out, ping_err = _run_ssh_command(
            client,
            f"ping -6 -c 1 -W 5 {IPV6_CONNECTIVITY_TARGET}",
            timeout=15)
        ping_text = (ping_out or "") + (ping_err or "")
        if "not found" in ping_text or "command not found" in ping_text:
            ping_note = "（本机无 ping6，未实测连通性）"
        elif not re.search(r"(^|[^\d])0% packet loss", ping_text):
            # 注意：不能直接查 "0% packet loss" 子串——"100% packet loss"
            # 里也含它；要求 0 前面不是数字。
            return _fail(
                "延时开启 IPv6 失败：IPv6 地址已出现"
                f"（{', '.join(found)}），但 ping6 "
                f"{IPV6_CONNECTIVITY_TARGET} 不通（可能安全列表未放行 "
                "::/0 出方向），保持纯 IPv4")
        # 5. IPv4 优先：/etc/gai.conf 加 precedence（幂等），并核实。
        gai_probe = (
            "grep -q -E '^precedence[[:space:]]+::ffff:0:0/96"
            "[[:space:]]+100' /etc/gai.conf 2>/dev/null "
            "&& echo HAS_PRECEDENCE || echo NO_PRECEDENCE")
        out, _ = _run_ssh_command(client, gai_probe, timeout=15)
        if "HAS_PRECEDENCE" not in out:
            _run_ssh_command(
                client,
                f"echo '{IPV6_GAI_PRECEDENCE_LINE}' >> /etc/gai.conf",
                timeout=15)
            out, _ = _run_ssh_command(client, gai_probe, timeout=15)
            if "HAS_PRECEDENCE" not in out:
                return _fail("延时开启 IPv6 失败：/etc/gai.conf 写入 IPv4 "
                             "优先规则后复核不到")
        shown = want if want is not None else found[0]
        return True, (f"IPv6 已延时开启：地址 {shown}（与 VNIC 分配一致），"
                     f"默认路由已就绪，实测可通{ping_note}，IPv4 优先已配置。")
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass


def run_dd_init(public_ip, password, init_script, instance_name="",
                port=DD_SSH_PORT, on_event=None, stop_event=None,
                ssh_keys=None, user_ssh_keys=None, guard_ssh_keys=None,
                files=None,
                expected_fingerprint=None,
                enable_ipv6=False, expected_ipv6=None,
                disable_password_login=True):
    """DD 等待 + 初始化执行的完整流程（同步，会阻塞到结束）。

    ssh_keys：DD 完成后要补回 authorized_keys 的公钥字符串列表
    （用户 keys + guard 公钥）。DD 会抹掉开机时 cloud-init 塞的
    公钥，不补看门狗 / CPU 检测全连不上；补钥匙失败不阻断初始化，
    只写进通知提醒用户手动补。
    user_ssh_keys：用户自己的 SSH 公钥列表（ssh_keys 的子集，只含
    用户提供的 key，不含面板的 guard 公钥）。P0-16 关密码登录的判
    断只看它：只有用户自己的 key 确认在 authorized_keys 里时才关
    密码登录。guard 公钥是面板看门狗 / 一键 SSH 用的管理 key（私钥
    在面板主机上、用户手里没有），单独存在时不算“用户的钥匙”，
    绝不能只凭它关密码（否则用户既没密码又没私钥、被锁在门外；
    v2.43.2 P0-16 guard 公钥锁死漏洞）。不传 / 为空时按“无用户
    key”处理、密码登录保持开启（fail-closed）。
    files：DD 完成后要传到实例上的文件列表（见 upload_files：每项
    {"local"/"content", "remote", "mode"}，如流量看门狗、安全守护
    脚本、Bark 配置）。传文件失败不阻断初始化，只写进通知提醒。
    init_script 为空时只等 DD 完成并验证系统就绪（不跑脚本），同样
    发 DD 完成与初始化完成通知。on_event(event_type, message)：进度
    回调，event_type 为 "dd_done" / "init_started" / "init_done" /
    "init_failed" / "dd_timeout" / "init_timeout"。返回 True（初始化
    成功）或 False。
    enable_ipv6（默认 False，勾选 IPv6 时调用方传 True）：
    DD + 初始化成功后才延时开启 IPv6（见 enable_ipv6_delayed），
    成功发 "ipv6_enabled"、失败发 "ipv6_enable_failed"（明确报错，
    不改 DD/初始化已成功的结论，返回仍是 True）。expected_ipv6：
    VNIC 上分配的 IPv6（调用方从 OCI 读），开启后核对地址与它一致；
    不传时只要求出现任一 global 地址。enable_ipv6=False 时绝不跑
    开启流程。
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
    disable_password_login（默认 True，P0-16）：DD 完成后关闭密码登录
    （只留 SSH 密钥），做完初始化脚本 + 延时开启 IPv6 之后才做（那
    两步都要用密码 SSH）；只有用户自己的 SSH 公钥确认在
    authorized_keys 里时才关（user_ssh_keys 在表里——新追加或本来
    就在都算），guard 公钥不算，没用户 key 就关密码等于把自己锁在
    门外，此时跳过并告警。失败只告警、不判 DD 失败。DD 关时本参数
    不起作用。
    """
    ensure_dd_enabled()
    def _emit(event_type, message):
        if on_event is not None:
            try:
                on_event(event_type, message)
            except Exception as exc:  # noqa: BLE001 - 回调失败不拖垮流程
                logger.warning("DD 回调失败：%s", exc)

    if _require_pinned_fingerprint() and expected_fingerprint is None:
        # P0-2 (c) 开关开时：无预期指纹即阻断，不连 SSH、不传文件、
        # 不跑初始化脚本；等操作方提供可信指纹（expected_fingerprint）
        # 后再放行。默认关时不走这里（无人值守流程照常）。
        logger.warning(
            "DD 要求提供预期 host key 指纹：实例 %s（%s）无预期指纹，"
            "已阻断 DD（DD_REQUIRE_PINNED_FINGERPRINT=1）",
            instance_name, public_ip)
        _emit("dd_fingerprint_required",
              f"实例 {instance_name}（{public_ip}）要求提供预期 SSH "
              "host key 指纹（DD_REQUIRE_PINNED_FINGERPRINT=1），无预期"
              "指纹，已阻断 DD，不继续传文件/跑初始化脚本；请提供可信"
              "指纹后再试。")
        return False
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

    def _maybe_enable_ipv6():
        # DD + 初始化成功后才延时开 IPv6（勾选时）：grub 去 token +
        # update-grub + 重启 + 核实地址；失败只发事件明确报错，不改
        # DD/初始化已成功的结论（返回仍是 True）。没勾选时绝不跑。
        if not enable_ipv6:
            return
        try:
            ok, detail = enable_ipv6_delayed(
                public_ip, password, expected_ipv6=expected_ipv6,
                port=port, stop_event=stop_event,
                host_key_store=host_key_store,
                expected_fingerprint=expected_fingerprint)
        except Exception as exc:  # noqa: BLE001 - 开启异常按失败报
            ok, detail = False, f"延时开启 IPv6 异常：{exc}"
        if ok:
            _emit("ipv6_enabled",
                  f"实例 {instance_name}（{public_ip}）{detail}")
        else:
            _emit("ipv6_enable_failed",
                  f"实例 {instance_name}（{public_ip}）{detail}")

    def _maybe_check_dd_security():
        # P0-15：初始化脚本跑完后核查 dd_security.sh 的完成/失败标记；
        # 失败记警告 + 发事件，不判 DD 失败；旧版脚本无标记时只记 debug。
        try:
            status, detail = check_dd_security_markers(
                public_ip, password, port=port,
                host_key_store=host_key_store,
                expected_fingerprint=expected_fingerprint)
        except Exception as exc:  # noqa: BLE001 - 核查异常不拖垮流程
            logger.debug("加固标记核查异常（跳过）：%s", exc)
            return
        if status == "failed":
            logger.warning("DD 加固未完成：%s", detail)
            _emit("dd_security_incomplete",
                  f"实例 {instance_name}（{public_ip}）{detail}请检查实例"
                  "上的 /var/log/dd-security.log。")
        elif status == "ok":
            logger.info("DD 加固核查通过：%s", detail)
        else:
            logger.debug("DD 加固核查跳过：%s", detail)

    def _maybe_disable_password_login():
        # P0-16：DD 完成后关闭密码登录（默认开），只留 SSH 密钥。
        # 必须在初始化脚本 + 延时开启 IPv6（都要用密码 SSH）之后做。
        # 只有用户自己的 SSH 公钥确认在 authorized_keys 里时才关——
        # guard 公钥是面板的管理 key（私钥在面板主机上、用户手里
        # 没有），单独存在时不算“用户的钥匙”，只凭它关密码等于把
        # 用户锁在门外（v2.43.2 P0-16 guard 公钥锁死漏洞）；没用户
        # key 时跳过并告警。用户 key 本来就在表里（add 时报 EXISTS、
        # 新增数为 0）也算在表里，关密码是安全的。失败只记警告 + 发
        # 事件，不判 DD 失败。返回要拼进 init_done 通知的说明（选项
        # 关时为空）。
        if not disable_password_login:
            return ""
        if user_keys_present <= 0:
            logger.warning(
                "实例 %s（%s）未确认有用户 SSH 公钥在 authorized_keys 里，"
                "为防锁死未关闭密码登录",
                instance_name, public_ip)
            _emit("password_login_disable_skipped",
                  f"实例 {instance_name}（{public_ip}）未确认有用户 SSH "
                  "公钥在 authorized_keys 里，为防锁死未关闭密码登录，"
                  "请手动补公钥后再关。")
            return "未关闭密码登录（未确认有用户 SSH 公钥，为防锁死自动保留）。"
        try:
            ok, detail = disable_password_login_on_host(
                public_ip, password, port=port,
                host_key_store=host_key_store,
                expected_fingerprint=expected_fingerprint)
        except Exception as exc:  # noqa: BLE001 - 关闭异常按失败报
            ok, detail = False, f"关闭密码登录异常：{exc}"
        if ok:
            logger.info("实例 %s（%s）%s", instance_name, public_ip, detail)
            _emit("password_login_disabled",
                  f"实例 {instance_name}（{public_ip}）{detail}")
            return "密码登录已关闭，请用 SSH 密钥登录。"
        logger.warning("DD 后关闭密码登录失败：%s", detail)
        _emit("password_login_disable_failed",
              f"实例 {instance_name}（{public_ip}）{detail}密码登录仍开着。")
        return "关闭密码登录失败，密码登录仍开着。"

    _ready_port = []
    if not wait_for_dd(public_ip, password, port=port,
                       stop_event=stop_event,
                       host_key_store=host_key_store,
                       on_host_key_mismatch=_on_host_key_mismatch,
                       expected_fingerprint=expected_fingerprint,
                       on_dd_failed=_on_dd_failed,
                       ready_port_out=_ready_port):
        if dd_failed:
            return False
        if host_key_changed:
            return False
        if stop_event is not None and stop_event.is_set():
            _emit("dd_cancelled",
                  f"实例 {instance_name}（{public_ip}）DD 监控已取消；"
                  "注意：取消只停面板侧等待/初始化，实例上已触发的 "
                  "DD/安装器不会被远程中止。")
            return False
        _emit("dd_timeout", f"实例 {instance_name}（{public_ip}）DD 等待"
                            "超时（30 分钟），未检测到 Debian 13。")
        return False
    # P0-2 (a)：DD 成功后清掉钉住表里该实例的 DD 前旧指纹。wait_for_dd
    # 轮询时会先连上 22（旧系统）钉住旧指纹；DD 成功且目标端口已钉住
    # 新指纹时，22 那把必是旧系统的，必须作废、绝不能再被接受。
    # 只有目标端口已钉住才清：DD 回落到 22 才上来时（目标端口没钉住），
    # 22 那把就是新系统指纹，不能清。
    _dd_port = validate_ssh_port(port)
    # 回落端口连通（目标端口未通、默认/22 上来 Debian 13）时，后续
    # 补公钥/传文件/初始化/验证一律走实际连通端口；仍按目标端口连
    # 会全失败甚至误报成功。实际端口写进完成通知供核对。
    _actual_port = _ready_port[0] if _ready_port else _dd_port
    _port_note = ""
    if _actual_port != _dd_port:
        logger.warning(
            "实例 %s（%s）DD 目标端口 %s 未通，回落端口 %s 连通，"
            "后续初始化走实际端口",
            instance_name, public_ip, _dd_port, _actual_port)
        _port_note = (f"SSH 实际端口 {_actual_port}（目标端口 "
                      f"{_dd_port} 未通、回落端口连通，初始化走"
                      "实际端口）。")
        port = _actual_port
    # 实际连通端口就是 22 时，22 上钉住的是新系统指纹，绝不能清
    # （清了后续补钥/验证会 TOFU 接受替换的 host key 并送密码）。
    if (_actual_port != DD_TRIGGER_SSH_PORT
            and (public_ip, _dd_port) in host_key_store):
        _drop_host_key(host_key_store, public_ip, DD_TRIGGER_SSH_PORT)
    # 实际连通端口单独发事件：消费方（凭据登记/防火墙清理/完成
    # 通知）必须用已验证的实际端口，不能用计划端口。message 是
    # 端口数字字符串，消费方解析后不直接展示。
    _emit("dd_ready_port", str(_actual_port))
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
    _pinned_fp = (host_key_store.get((public_ip, _actual_port))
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
    fp_note = _port_note + fp_note
    if expected_fingerprint is None and _pinned_fp:
        # P0-2 (b)：DD 成功后首次连接拿到的新指纹，复用
        # dd_host_key_unpinned 事件写进持久任务记录（调用方原样记进
        # 任务日志），写清这是首次连接钉住的指纹、未与可信来源核对、
        # 待人工核对。开头的第一次事件只有告警、没有指纹；这次带上
        # 指纹本身才是可核对的记录。
        _emit("dd_host_key_unpinned",
              f"实例 {instance_name}（{public_ip}）DD 后首次连接的 SSH "
              f"host key 指纹（首次指纹未钉住、待核对）："
              f"{_format_fingerprint(_pinned_fp)}。请与实例实际指纹"
              "比对，确认无中间人；该指纹已记进任务记录。")
    # DD done: re-add SSH public keys (DD wiped the boot-time authorized_keys, leaving only password login). DD 完成：把公钥补回 authorized_keys（DD 抹掉了开机时塞的公钥，只剩密码能登）；补失败不阻断初始化，只提醒。
    # 用户 key 与 guard key 分开补：用户 key 先补（它在表里的数量决定
    # P0-16 能不能关密码登录），guard key 后补（面板管理 key，只恢复
    # 看门狗 / 一键 SSH 的连入能力，绝不参与关密码的判断；v2.43.2
    # P0-16 guard 公钥锁死漏洞——以前只看总 keys_added，guard 单独
    # 存在时也会关密码登录）。
    keys_note = ""
    keys_added = 0
    user_keys_present = 0
    key_err = None
    # 第二层扣除（web/tasks._dd_security_payload 是第一层）：guard
    # 公钥按 (类型, blob) 身份从 user_keys 扣除——调用方误把 guard
    # 公钥（哪怕改了注释）塞进 user_ssh_keys 时，绝不能凭它关密码。
    guard_identities = {
        identity for identity in
        (ssh_public_key_identity(k) for k in (guard_ssh_keys or []))
        if identity is not None}
    user_keys = dedupe_ssh_public_keys(user_ssh_keys)
    if guard_identities:
        user_keys = [k for k in user_keys
                     if ssh_public_key_identity(k) not in guard_identities]
    user_identities = {ssh_public_key_identity(k) for k in user_keys}
    guard_keys = [k for k in dedupe_ssh_public_keys(
        list(ssh_keys or []) + list(guard_ssh_keys or []))
        if ssh_public_key_identity(k) not in user_identities]
    if user_keys:
        added, present, key_err = add_ssh_keys(
            public_ip, password, user_keys, port=port,
            host_key_store=host_key_store,
            expected_fingerprint=expected_fingerprint)
        keys_added += added
        user_keys_present = present
    if guard_keys:
        added, _present, guard_err = add_ssh_keys(
            public_ip, password, guard_keys, port=port,
            host_key_store=host_key_store,
            expected_fingerprint=expected_fingerprint)
        keys_added += added
        if key_err is None:
            key_err = guard_err
    if ssh_keys or user_keys:
        if key_err:
            keys_note = f"公钥补回失败（{key_err}），看门狗与一键 SSH 可能连不上，请手动把公钥加进 /root/.ssh/authorized_keys。"
        elif keys_added:
            keys_note = f"已把 {keys_added} 条 SSH 公钥补回 authorized_keys。"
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
        _maybe_enable_ipv6()
        pw_note = _maybe_disable_password_login()
        if verified:
            _emit("init_done", f"实例 {instance_name}（{public_ip}）DD 完成，"
                               f"无初始化脚本。{detail}{keys_note}{fp_note}{pw_note}")
        else:
            _emit("init_done", f"实例 {instance_name}（{public_ip}）DD 完成，"
                               f"无初始化脚本，但密码登录验证失败：{detail}{keys_note}{fp_note}{pw_note}")
        return True
    if stop_event is not None and stop_event.is_set():
        # 补钥/上传期间取消：初始化脚本还没下发就停，绝不先启动
        # 再只停监控。
        _emit("dd_cancelled",
              f"实例 {instance_name}（{public_ip}）DD 已完成但初始化"
              "已取消，初始化脚本未下发。")
        return False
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
        _maybe_check_dd_security()
        _maybe_enable_ipv6()
        pw_note = _maybe_disable_password_login()
        if verified:
            _emit("init_done", f"实例 {instance_name}（{public_ip}）初始化"
                               f"脚本执行完成。{detail}{keys_note}{fp_note}{pw_note}")
        else:
            _emit("init_done", f"实例 {instance_name}（{public_ip}）初始化"
                               f"脚本执行完成，但密码登录验证失败：{detail}{keys_note}{fp_note}{pw_note}")
        return True
    if code is None and stop_event is not None and stop_event.is_set():
        _emit("dd_cancelled",
              f"实例 {instance_name}（{public_ip}）初始化监控已取消；"
              "实例上已启动的初始化脚本不会被远程中止。")
    elif code is None:
        _emit("init_timeout", f"实例 {instance_name}（{public_ip}）初始化"
                              "脚本执行超时（60 分钟）。")
    else:
        _emit("init_failed", f"实例 {instance_name}（{public_ip}）初始化"
                             f"脚本退出码 {code}。\n{log_tail}")
    return False


def start_dd_init(public_ip, password, init_script, instance_name="",
                  port=DD_SSH_PORT, on_event=None, stop_event=None,
                  ssh_keys=None, user_ssh_keys=None, guard_ssh_keys=None,
                  files=None,
                  expected_fingerprint=None,
                  enable_ipv6=False, expected_ipv6=None,
                  disable_password_login=True):
    """开 daemon 线程跑 run_dd_init，立即返回线程对象。

    expected_fingerprint 见 run_dd_init（DD 后新系统的预期 SSH host
    key 指纹；不传则 TOFU + 告警事件）。
    enable_ipv6 / expected_ipv6 见 run_dd_init（勾选 IPv6 时 DD +
    初始化成功后延时开启，默认 False 不开启）。
    disable_password_login 见 run_dd_init（DD 完成后关闭密码登录，
    默认 True）。user_ssh_keys 见 run_dd_init（用户自己的 SSH 公钥，
    关密码登录的判断只看它，guard 公钥不算）。
    """
    thread = threading.Thread(
        target=run_dd_init,
        args=(public_ip, password, init_script, instance_name),
        kwargs={"port": port, "on_event": on_event,
                "stop_event": stop_event, "ssh_keys": ssh_keys,
                "user_ssh_keys": user_ssh_keys,
                "guard_ssh_keys": guard_ssh_keys,
                "files": files, "expected_fingerprint": expected_fingerprint,
                "enable_ipv6": enable_ipv6,
                "expected_ipv6": expected_ipv6,
                "disable_password_login": disable_password_login},
        daemon=True,
        name=f"dd-init-{instance_name or public_ip}")
    thread.start()
    return thread


def trigger_dd_via_ssh(public_ip, password, ssh_port=DD_SSH_PORT,
                       timeout=DD_TRIGGER_WAIT_SECONDS,
                       poll_interval=DD_TRIGGER_POLL_SECONDS,
                       sleep=time.sleep, stop_event=None,
                       enable_ipv6=False, region=None,
                       expected_fingerprint=None, trigger_port=None):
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
    DD_SSH_PORT）；触发本身连原系统的 SSH 端口，默认 22（新机
    Ubuntu）；已 DD 过的实例 SSH 不在 22 上，调用方须传 trigger_port
   （凭据库里记的当前端口），否则触发等不到 SSH。
    trigger_port：触发时连接原系统的 SSH 端口（默认 DD_TRIGGER_SSH_PORT
    即 22）；不传时行为与旧版完全一致。
    v2.42.0 P1：启动脚本前先清掉上次失败残留的 DD 失败标记
    （/root/mbot-dd-failed，DD 脚本开头也会再清一次，双保险；
    watcher 只认本次运行写的标记）；启动确认成功后、实例重启前，
    读回 DD 脚本已产生的进度行（最多等 30 秒，见 _read_dd_progress），
    拼进返回的 message（调用方记进任务日志，下次再黑立刻知道死在
    哪一步）。读进度失败不阻断触发。
    v2.42.1：上传后校验（SFTP stat 比大小 + 远端 sha256sum 比内容，
    不一致即触发失败，不启动可能截断/损坏的脚本）；启动前先删旧日志
    （/root/mbot-dd.log，上一轮残留会让 test -f 确认误报已启动）。
    enable_ipv6：勾选 IPv6 时传 True，DD 脚本在安装命令里不加禁 IPv6
    开关，并在 InstallNET 跑完、reboot 之前把 preseed 的 inet6 static
    改成 inet6 auto（见 build_dd_script）；默认 False（纯 IPv4 安装）。
    region：实例所在区域（见 build_dd_script）；圣何塞时安装命令加
    -mirror 快镜像，其他区域不加。
    expected_fingerprint：原系统的预期 SSH host key 指纹（传了只接受
    该指纹；不传则首次连接钉住）。DD_REQUIRE_PINNED_FINGERPRINT=1
    时不传即直接阻断触发（见 run_dd_init 的 P0-2 (c) 开关）。
    """
    if not DD_ENABLED:
        return False, DD_DISABLED_MESSAGE
    if _require_pinned_fingerprint() and expected_fingerprint is None:
        # P0-2 (c) 开关开时：触发也要密码 SSH（TOFU），无预期指纹即阻断，
        # 不连 SSH、不传 DD 脚本。
        return False, ("DD 要求提供预期 SSH host key 指纹"
                       "（DD_REQUIRE_PINNED_FINGERPRINT=1），无预期指纹，"
                       "已阻断 DD 触发。")
    script = build_dd_script(password, ssh_port=ssh_port,
                             enable_ipv6=enable_ipv6, region=region)
    trigger_port = trigger_port or DD_TRIGGER_SSH_PORT
    host_key_store = {}
    deadline = time.monotonic() + timeout
    while True:
        if stop_event is not None and stop_event.is_set():
            return False, "DD 触发已取消"
        try:
            client = _ssh_connect(public_ip, trigger_port, password,
                                  host_key_store=host_key_store,
                                  expected_fingerprint=expected_fingerprint)
        except HostKeyChangedError as exc:
            logger.warning("DD 触发中止：主机 %s host key 指纹变化：%s",
                           public_ip, exc)
            return False, f"DD 触发中止：SSH host key 指纹变化（{exc}）"
        except Exception as exc:  # noqa: BLE001 - 连不上就是还没好
            logger.debug("DD 触发等待 SSH %s 未通 %s：%s",
                         trigger_port, public_ip, exc)
            if time.monotonic() >= deadline:
                return False, (f"等 SSH {trigger_port} 超时"
                               f"（{int(timeout // 60)} 分钟），"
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
                              user_ssh_keys=None, guard_ssh_keys=None,
                              files=None, expected_fingerprint=None,
                              enable_ipv6=False, expected_ipv6=None,
                              disable_password_login=True, region=None,
                              trigger_ssh_port=None):
    """开 daemon 线程：先 SSH 触发 DD，再起 DD 等待 + 初始化（run_dd_init）。

    v2.41.0 新流程：DD 不再靠 user-data 首启触发，抢机成功后先等
    Ubuntu 的 SSH 22 通、把 DD 脚本传上去后台跑（trigger_dd_via_ssh），
    成功后再进原有的 run_dd_init（等 Debian 13 + 跑初始化脚本）。
    触发失败时发 "dd_trigger_failed" 事件（调用方按失败通知），不进
    watcher。触发成功时先发 "dd_triggered" 事件（只进任务日志，不通知）。
    立即返回线程对象。run_dd_init / start_dd_init / wait_for_dd 的
    等待与初始化逻辑一律不动。
    enable_ipv6 / expected_ipv6 见 run_dd_init（勾选 IPv6 时 DD +
    初始化成功后延时开启，默认 False 不开启）；enable_ipv6 同时传给
    trigger_dd_via_ssh（DD 脚本安装时不禁 IPv6，并在 InstallNET 跑完
    后把 preseed 的 inet6 static 改成 inet6 auto，见 build_dd_script）。
    disable_password_login 见 run_dd_init（DD 完成后关闭密码登录，
    默认 True）。user_ssh_keys 见 run_dd_init（用户自己的 SSH 公钥，
    关密码登录的判断只看它，guard 公钥不算）。region 见
    trigger_dd_via_ssh（圣何塞时安装命令加 -mirror 快镜像）。
    trigger_ssh_port 见 trigger_dd_via_ssh（触发时连原系统的 SSH
    端口；不传默认 22，新机流程一字不动；已 DD 过的实例须传凭据库
    里记的当前端口）。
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
            public_ip, password, ssh_port=port, stop_event=stop_event,
            enable_ipv6=enable_ipv6, region=region,
            expected_fingerprint=expected_fingerprint,
            trigger_port=trigger_ssh_port)
        if not ok:
            if stop_event is not None and stop_event.is_set():
                if message == "DD 触发已取消":
                    # 只有触发函数确认在下发前取消才敢说未下发。
                    _emit("dd_cancelled",
                          f"实例 {instance_name}（{public_ip}）DD 已取消"
                          "（触发前取消，未向实例下发 DD 脚本）。")
                else:
                    # 启动命令可能已执行、只是确认失败：DD 可能已
                    # 触发，取消停不了远端脚本，必须说清。
                    _emit("dd_cancelled",
                          f"实例 {instance_name}（{public_ip}）DD 已取消，"
                          f"但触发结果未确认（{message}）：DD 脚本可能"
                          "已下发/启动，取消不能远程中止，请留意实例"
                          "是否进入重装。")
                return
            _emit("dd_trigger_failed",
                  f"实例 {instance_name}（{public_ip}）DD 触发失败：{message}")
            return
        _emit("dd_triggered",
              f"实例 {instance_name}（{public_ip}）DD 已触发：{message}")
        run_dd_init(public_ip, password, init_script, instance_name,
                    port=port, on_event=on_event, stop_event=stop_event,
                    ssh_keys=ssh_keys, user_ssh_keys=user_ssh_keys,
                    guard_ssh_keys=guard_ssh_keys,
                    files=files,
                    expected_fingerprint=expected_fingerprint,
                    enable_ipv6=enable_ipv6,
                    expected_ipv6=expected_ipv6,
                    disable_password_login=disable_password_login)

    thread = threading.Thread(
        target=_run, daemon=True,
        name=f"dd-trigger-{instance_name or public_ip}")
    thread.start()
    return thread
