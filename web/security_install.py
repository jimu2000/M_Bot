#!/usr/bin/env python3
"""安全防护单独安装（顶层入口，Web 与 Telegram 共用）。

背景：安全加固（scripts/dd_security.sh + 配套 guard 文件）以前只有
DD 时勾选 install_security 才会装（见 web/tasks.py 的
_dd_security_payload）。存量机器 / 没勾 DD 的机器想补装，只能手动
SSH。本模块把同一套加固做成可单独触发的安装：

  - install_security_guard(instance_id, profile, region)：SSH 进
    实例，SFTP 上传配套文件 + dd_security.sh 到临时目录，逐个
    sha256 校验本地与远端一致，远端 bash -n 语法检查，通过后把
    配套文件装到 /usr/local/bin/（Bark 配置装到 /root/，600），
    再以「当前连接端口」为第 1 参数执行 dd_security.sh——关键：
    dd_security.sh 不传参数默认把 SSH 端口改成公开默认端口，给已
    运行机器装必须传当前端口保持不变，否则会把机器的 SSH 端口
    改掉、甚至锁在门外。跑完刷新持久化基线（删四基线 +
    persist_sig 后跑一轮 vps_security_guard.sh 重建），最后核查
    done 标记 + cron 含 vps_security_guard + guard 文件存在，
    任一失败明确报错（抛 SecurityInstallError），绝不假成功。
  - probe_security_status(instance_id, profile, region)：只读
    探测 guard 文件 / cron / done 标记是否存在，不改任何东西。
  - preview_security_install(...)：确认前预览（目标 IP、端口
    试探顺序、是否受保护实例、将装的文件清单），不连 SSH。

SSH 凭据复用现有口径（与 web/ssh.py 的 api_ssh_connect_instance
一致）：固定密码 env MBOT_FIXED_ROOT_PASSWORD 优先，回落
tgbot.instance_credentials.get_root_password(instance_id)；端口
顺序 记录端口 → 公开默认端口 → 22（oci.dd_init.ssh_ports_to_try）；
公网 IP 走 oci.network.get_public_ip + web.deps.resolve_profile。
主机密钥校验复用 web/ssh.py 的 ConfirmingHostKeyPolicy +
known_hosts：未知 / 变更的密钥一律拒绝（fail-closed，不用
AutoAddPolicy 自动信任），须用户先在面板 Web SSH 核对指纹确认
入库后重试。密码绝不进日志 / 回报（日志尾部统一过 _scrub）。

受保护机器（面板本机 / 哨兵，oci.dd_init.is_protected_dd_target）
允许装防护——装防护不像 DD 那样清盘——但调用方（Web / TG）必须
二次确认并醒目提示；本模块只在预览 / 结果里标 protected=True，
不代替调用方做确认。

本模块放在 web/ 下：tgbot.handlers_extra 本来就 import web.tasks，
Web 路由与 TG 共用同一份实现不循环导入；web.deps /
tgbot.instance_credentials / tgbot.bark 等一律函数内延迟导入。
"""

import hashlib
import logging
import os
import secrets
import shlex
import socket
import threading
import time

import paramiko

from oci.dd_init import is_protected_dd_target, ssh_ports_to_try
from oci.network import get_public_ip

logger = logging.getLogger(__name__)

# ================= 配置区（文件顶端，方便修改）=================
# 配套文件清单：与 web/tasks.py _dd_security_payload 同一份
# （文件名, 远端目标路径, 权限）。改清单时两处一起改。
SUPPORT_FILES = (
    ("oracle_traffic_guard.py",
     "/usr/local/bin/oracle_traffic_guard.py", 0o755),
    ("vps_security_guard.sh",
     "/usr/local/bin/vps_security_guard.sh", 0o755),
    ("mbot_guard_selfheal.sh",
     "/usr/local/bin/mbot_guard_selfheal.sh", 0o755),
    ("nginx-auto-update.sh",
     "/usr/local/bin/nginx-auto-update.sh", 0o700),
    ("xray-auto-update.sh",
     "/usr/local/bin/xray-auto-update.sh", 0o700),
)
# Bark 配置目标（600）：流量看门狗 / 安全守护推送用，与 DD 同款。
BARK_FILES = (
    (".traffic_guard_bark", "/root/.traffic_guard_bark", 0o600),
    (".bark_enc_key", "/root/.bark_enc_key", 0o600),
)
SECURITY_SCRIPT = "dd_security.sh"
DONE_MARKER = "/var/log/dd-security.done"
FAILED_MARKER = "/var/log/dd-security.failed"
# 持久化基线四件套（scripts/vps_security_guard.sh 的 baseline_check）；
# persist_sig 实际在状态目录 /root/.security_guard/ 下，基线目录下
# 同名文件一并删（不存在时 rm -f 无害），免得旧签名残留误判。
BASELINE_DIR = "/root/.security_baseline"
BASELINE_FILES = ("crontab.txt", "cron_d.txt", "systemd.txt",
                  "authorized_keys.txt")
PERSIST_SIG_FILES = ("/root/.security_guard/persist_sig",
                     "/root/.security_baseline/persist_sig")
SSH_CONNECT_TIMEOUT = 15  # 单端口 SSH 连接超时（秒）。
EXEC_TIMEOUT = 120  # 普通远端命令超时（秒）。
# dd_security.sh 要 apt 装包（fail2ban / UFW / rkhunter 等），可能
# 数分钟；给足 30 分钟，超时明确报错（脚本可能仍在远端跑，日志
# 在 /var/log/dd-security.log，提示用户稍后用状态探测确认）。
INSTALL_TIMEOUT = 1800
GUARD_TIMEOUT = 300  # 基线重建跑一轮 vps_security_guard.sh 的超时。
PROBE_TIMEOUT = 60  # 只读探测超时。
LOG_TAIL_CHARS = 8000  # 回报的日志尾部长度（字符）。
# ================================================================

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPTS_DIR = os.path.join(_REPO_ROOT, "scripts")

# 同一实例并发安装互斥（Web 同步等待 + TG 异步可能同时点）：进程内
# 锁，Web / bot 是两个进程时挡不住跨进程并发，但远端脚本本身幂等
# （重跑即重装），锁只是减少无谓的双跑。
_RUNNING = set()
_RUNNING_LOCK = threading.Lock()


class SecurityInstallError(Exception):
    """安全防护安装 / 探测失败（明确报错，不假成功）。

    log_tail：已脱敏的执行日志尾部（可能为空）；checks：失败时已
    拿到的核查结果（可能为空 dict）。调用方原样展示给用户。
    """

    def __init__(self, message, log_tail="", checks=None):
        super().__init__(message)
        self.log_tail = log_tail or ""
        self.checks = checks or {}


def _scrub(text, secret_values=()):
    """日志脱敏：把密码 / Bark Key 等敏感值从文本里抹掉。

    远端脚本输出理论上不含密码，但 fail-closed：凡是经本模块
    回报 / 记日志的文本，先把已知敏感值替换成 ***。
    """
    out = text or ""
    for value in secret_values:
        if value:
            out = out.replace(str(value), "***")
    return out


def _log_tail(lines, secret_values=()):
    """日志行列表 -> 尾部文本（限长 + 脱敏）。"""
    text = "\n".join(lines)
    if len(text) > LOG_TAIL_CHARS:
        text = "…（日志过长，只显示尾部）\n" + text[-LOG_TAIL_CHARS:]
    return _scrub(text, secret_values)


def _resolve_target(instance_id, profile, region):
    """解析目标：(host, recorded_port, password, protected)。

    host 为 None 时由调用方报错；password 可能为空（预览时只标
    has_password，安装时才硬性要求）。不连 SSH。
    """
    if not (instance_id or "").strip():
        raise SecurityInstallError("缺少 instance_id（要装防护的实例）。")
    # 延迟导入：web.deps 拉 oci + web.auth，模块顶层导入可能与
    # 应用装配循环（与 web/ssh.py 同款做法）。
    from web.deps import resolve_profile

    try:
        cli, _compartment_id = resolve_profile(profile, region)
    except ValueError as exc:
        raise SecurityInstallError(str(exc)) from exc
    try:
        host = get_public_ip(cli, instance_id)
    except Exception as exc:  # noqa: BLE001 - 查 IP 失败明确报错
        raise SecurityInstallError(
            f"查实例公网 IP 失败：{exc}") from exc
    # 密码：固定密码优先，回落凭据库（与一键直连同口径）。
    password = os.environ.get("MBOT_FIXED_ROOT_PASSWORD", "").strip()
    recorded_port = None
    try:
        from tgbot.instance_credentials import (get_root_password,
                                                get_ssh_port)
        recorded_port = get_ssh_port(instance_id)
        if not password:
            password = get_root_password(instance_id) or ""
    except Exception:  # noqa: BLE001 - 凭据库读不到按无密码处理
        recorded_port = None
    protected = bool(host and is_protected_dd_target(host))
    return host, recorded_port, password, protected


def preview_security_install(instance_id, profile=None, region=None):
    """确认前预览：目标 / 端口顺序 / 受保护标记 / 文件清单。

    只查 OCI 公网 IP 与本地凭据记录，不连 SSH、不改任何东西。
    受保护机器 protected=True，调用方必须二次确认并醒目提示。
    """
    host, recorded_port, password, protected = _resolve_target(
        instance_id, profile, region)
    if not host:
        raise SecurityInstallError(
            "实例暂无公网 IP，无法 SSH 安装安全防护。")
    warnings = []
    if protected:
        warnings.append(
            "该实例是受保护实例（面板本机 / 哨兵）：装防护不会清盘、"
            "不会改 SSH 端口，但会装包并改防火墙 / fail2ban 配置，"
            "请确认后再执行。")
    if not password:
        warnings.append(
            "未设置固定 root 密码（MBOT_FIXED_ROOT_PASSWORD），且该"
            "实例没有保存的 root 密码，安装将无法 SSH 登录。")
    warnings.append(
        "安装会 apt 装包（fail2ban / UFW / rkhunter 等）并启用 "
        "UFW（放行当前 SSH 端口 + 80/443），可能耗时数分钟；"
        "SSH 端口保持当前连接端口不变。")
    return {
        "instance_id": instance_id,
        "host": host,
        "profile": profile,
        "region": region,
        "protected": protected,
        "has_password": bool(password),
        "recorded_ssh_port": recorded_port,
        "ports_to_try": list(ssh_ports_to_try(recorded_port)),
        "files": [remote for _name, remote, _mode in SUPPORT_FILES]
                 + [remote for _name, remote, _mode in BARK_FILES],
        "warnings": warnings,
    }


def _guard_pkey():
    """守护私钥（paramiko PKey）或 None（未配置/不可用）。"""
    try:
        from tgbot.guard_key import ensure_guard_ssh_key
        configured, _gen, key_path = ensure_guard_ssh_key()
        if configured:
            return paramiko.Ed25519Key.from_private_key_file(key_path)
    except Exception:  # noqa: BLE001 - 密钥不可用就只走密码
        pass
    return None


def _connect_ssh(host, recorded_port, password, instance_id=None):
    """按 记录端口 → 公开默认端口 → 22 顺序连 SSH（root 密码）。

    返回 (client, 实际连接端口)。主机密钥走 web/ssh.py 的
    ConfirmingHostKeyPolicy + known_hosts：未知 / 变更一律拒绝
    并明确报错（带指纹），不换端口重试、不自动信任。认证失败 /
    连接失败才试下一个端口（与一键直连同口径）。连上后实际端口
    与记录不一致时回填凭据库（best-effort，失败不阻断）。
    """
    from web.ssh import (KNOWN_HOSTS_PATH, ConfirmingHostKeyPolicy,
                         HostKeyChangedError, UnknownHostKeyError)

    ports = list(ssh_ports_to_try(recorded_port))
    auth_failed = False
    last_error = None
    # 守护密钥优先（关了密码登录的机器靠它），密码回落。
    guard_key = _guard_pkey()
    auth_methods = []
    if guard_key is not None:
        auth_methods.append({"pkey": guard_key})
    if password:
        auth_methods.append({"password": password})
    if not auth_methods:
        raise SecurityInstallError(
            "无可用 SSH 凭据：守护密钥未配置且无 root 密码。")
    for port in ports:
        for auth in auth_methods:
            client = paramiko.SSHClient()
            try:
                if KNOWN_HOSTS_PATH.exists():
                    try:
                        client.load_host_keys(str(KNOWN_HOSTS_PATH))
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("known_hosts 读取失败：%s", exc)
                client.set_missing_host_key_policy(
                    ConfirmingHostKeyPolicy(host, port))
                client.connect(
                    hostname=host, port=port, username="root",
                    **auth, timeout=SSH_CONNECT_TIMEOUT,
                    banner_timeout=SSH_CONNECT_TIMEOUT,
                    look_for_keys=False, allow_agent=False)
            except (UnknownHostKeyError, HostKeyChangedError) as exc:
                client.close()
                kind = ("已变更" if isinstance(exc, HostKeyChangedError)
                        else "未知")
                raise SecurityInstallError(
                    f"主机密钥{kind}，已拒绝连接：{host}:{port}"
                    f"（{exc.key_type} {exc.fingerprint}）。"
                    "请先在面板 Web SSH 里连接该实例、核对指纹并确认"
                    "入库，再重试安装。") from exc
            except paramiko.BadHostKeyException as exc:
                client.close()
                raise SecurityInstallError(
                    f"主机密钥与 known_hosts 里存的不符：{host}:{port}，"
                    "已拒绝连接。请在面板 Web SSH 里核对指纹后确认"
                    "替换，再重试安装。") from exc
            except paramiko.AuthenticationException:
                client.close()
                auth_failed = True
                last_error = "SSH 认证失败：守护密钥与 root 密码均被拒绝"
                continue
            except (paramiko.SSHException, OSError, socket.timeout) as exc:
                client.close()
                last_error = f"SSH 连接失败：{exc}"
                continue
            if instance_id and recorded_port != port:
                try:
                    from tgbot.instance_credentials import (
                        update_credential_ssh_port)
                    update_credential_ssh_port(instance_id, port, ip=host)
                except Exception:  # noqa: BLE001 - 回填失败不阻断安装
                    pass
            return client, port
    if auth_failed:
        raise SecurityInstallError(last_error or "SSH 认证失败")
    detail = last_error or "SSH 连接失败"
    if recorded_port is None:
        detail += ("；未记录 SSH 端口（已试公开默认端口与 22），"
                   "若该机改过自定义端口，请在实例详情设置 "
                   "SSH 端口后重试")
    raise SecurityInstallError(detail)


def _exec(client, command, timeout=EXEC_TIMEOUT):
    """远端执行一条命令，返回 (exit_code, 合并输出文本)。

    stdout / stderr 双线程排空（防管道填满死锁）；超时关 channel
    并抛 SecurityInstallError 明确报错，绝不无限等。
    """
    try:
        _stdin, stdout, stderr = client.exec_command(
            command, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        raise SecurityInstallError(f"远端命令启动失败：{exc}") from exc
    chunks = []

    def _drain(stream):
        try:
            while True:
                data = stream.read(65536)
                if not data:
                    break
                if isinstance(data, bytes):
                    data = data.decode("utf-8", errors="replace")
                chunks.append(data)
        except Exception:  # noqa: BLE001 - channel 关闭时读端报错属正常
            pass

    threads = [threading.Thread(target=_drain, args=(s,), daemon=True)
               for s in (stdout, stderr)]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + timeout
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    if any(thread.is_alive() for thread in threads):
        try:
            stdout.channel.close()
        except Exception:  # noqa: BLE001
            pass
        raise SecurityInstallError(
            f"远端命令执行超时（{timeout} 秒），已终止等待："
            f"{command.split()[0] if command.split() else command}")
    try:
        exit_code = stdout.channel.recv_exit_status()
    except Exception:  # noqa: BLE001
        exit_code = -1
    return exit_code, "".join(chunks)


def _local_file_bytes(name):
    """读本地 scripts/<name> 内容；缺失明确报错（fail-closed）。"""
    path = os.path.join(_SCRIPTS_DIR, name)
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError as exc:
        raise SecurityInstallError(
            f"本地配套文件缺失，拒绝安装：scripts/{name}（{exc}）"
        ) from exc


def _bark_payloads():
    """Bark 配置文件内容清单 [(文件名, 目标路径, 权限, bytes)]。

    与 _dd_security_payload 同款渲染（KEY=value 格式）；面板没配
    Bark 时返回空列表（guard 仍可装，只是推送发不出，调用方在
    checks 里标 bark_configured=False 并警告，不假装已配置）。
    """
    try:
        from tgbot.bark import load_bark_config
        bark = load_bark_config()
    except Exception:  # noqa: BLE001 - 读不到按未配置处理
        bark = {}
    if not bark.get("key"):
        return [], ""
    from tgbot.watchdog import parse_bark_url, render_bark_config
    server, device_key = parse_bark_url(bark.get("url") or "")
    if not (server and device_key):
        return [], bark["key"]
    contents = {
        ".traffic_guard_bark": render_bark_config(
            server, device_key, bark["key"]),
        ".bark_enc_key": bark["key"] + "\n",
    }
    payloads = [(name, remote, mode,
                 contents[name].encode("utf-8"))
                for name, remote, mode in BARK_FILES]
    return payloads, bark["key"]


def _upload_and_verify(client, temp_dir, payloads, log):
    """SFTP 上传到临时目录并逐个 sha256 校验远端与本地一致。

    payloads：[(文件名, 目标路径, 权限, 内容 bytes)]。任一文件
    哈希不一致明确报错、绝不继续执行（防传输损坏 / 被替换）。
    """
    sftp = client.open_sftp()
    try:
        for name, _remote, mode, content in payloads:
            remote_temp = f"{temp_dir}/{name}"
            with sftp.open(remote_temp, "wb") as fh:
                fh.write(content)
            sftp.chmod(remote_temp, mode)
    finally:
        try:
            sftp.close()
        except Exception:  # noqa: BLE001
            pass
    for name, _remote, _mode, content in payloads:
        local_hash = hashlib.sha256(content).hexdigest()
        exit_code, out = _exec(
            client, f"sha256sum {shlex.quote(temp_dir + '/' + name)}")
        remote_hash = out.split()[0] if out.split() else ""
        if exit_code != 0 or remote_hash != local_hash:
            raise SecurityInstallError(
                f"文件哈希校验失败，拒绝执行：{name}"
                f"（本地 sha256={local_hash[:16]}…，"
                f"远端 sha256={remote_hash[:16] or '取不到'}…）")
        log.append(f"已上传并校验：{name}（sha256 一致）")


# 只读探测命令：输出 KEY=1/0 行，parse_probe_output 解析。
_PROBE_COMMAND = (
    "for f in " + " ".join(
        shlex.quote(remote) for _n, remote, _m in SUPPORT_FILES)
    + "; do if [ -f \"$f\" ]; then echo \"file:$f=1\"; "
      "else echo \"file:$f=0\"; fi; done; "
    f"if [ -f {DONE_MARKER} ]; then echo 'done=1'; else echo 'done=0'; fi; "
    f"if [ -f {FAILED_MARKER} ]; then echo 'failed=1'; "
    "else echo 'failed=0'; fi; "
    "if crontab -l 2>/dev/null | grep -q 'vps_security_guard'; "
    "then echo 'cron=1'; else echo 'cron=0'; fi; "
    + " ".join(
        f"if [ -f {BASELINE_DIR}/{name} ]; then echo 'baseline:{name}=1'; "
        f"else echo 'baseline:{name}=0'; fi;"
        for name in BASELINE_FILES)
)


def parse_probe_output(text):
    """解析探测命令输出为 checks dict（纯函数，供测试）。

    缺行按不存在处理（fail-closed：没探测到就不算装好）。
    """
    values = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if "=" not in line:
            continue
        key, _sep, value = line.partition("=")
        values[key.strip()] = value.strip() == "1"
    guard_files = {
        remote: bool(values.get(f"file:{remote}"))
        for _name, remote, _mode in SUPPORT_FILES
    }
    baselines = {
        name: bool(values.get(f"baseline:{name}"))
        for name in BASELINE_FILES
    }
    checks = {
        "done_marker": bool(values.get("done")),
        "failed_marker": bool(values.get("failed")),
        "cron_vps_security_guard": bool(values.get("cron")),
        "guard_files": guard_files,
        "baselines": baselines,
    }
    checks["installed"] = bool(
        checks["done_marker"]
        and checks["cron_vps_security_guard"]
        and all(guard_files.values()))
    return checks


def _probe_over_client(client):
    """已连接 client 上跑只读探测，返回 checks dict。"""
    exit_code, out = _exec(client, _PROBE_COMMAND, timeout=PROBE_TIMEOUT)
    if exit_code != 0:
        raise SecurityInstallError(
            f"状态探测命令失败（退出码 {exit_code}）：{out.strip()[-500:]}")
    return parse_probe_output(out)


def probe_security_status(instance_id, profile=None, region=None):
    """只读探测某实例安全防护状态（不改任何东西）。

    返回 {ok, installed, host, ssh_port, protected, checks}。
    连不上 / 无 IP / 无密码时抛 SecurityInstallError 明确报错。
    """
    host, recorded_port, password, protected = _resolve_target(
        instance_id, profile, region)
    if not host:
        raise SecurityInstallError("实例暂无公网 IP，无法探测。")
    if not password:
        raise SecurityInstallError(
            "未设置固定 root 密码（MBOT_FIXED_ROOT_PASSWORD），且该"
            "实例没有保存的 root 密码，无法 SSH 探测。")
    client, port = _connect_ssh(host, recorded_port, password,
                                 instance_id=instance_id)
    try:
        checks = _probe_over_client(client)
    finally:
        client.close()
    return {"ok": True, "installed": checks["installed"],
            "host": host, "ssh_port": port, "protected": protected,
            "checks": checks}


def install_security_guard(instance_id, profile=None, region=None):
    """给已运行实例单独安装 / 重装安全防护（同步等待完成）。

    返回 {ok: True, host, ssh_port, protected, log_tail, checks}；
    任一步失败抛 SecurityInstallError（带 log_tail / checks），
    绝不假成功。SSH 端口保持当前连接端口不变（传给
    dd_security.sh 的第 1 参数就是实际连上的端口）。
    """
    with _RUNNING_LOCK:
        if instance_id in _RUNNING:
            raise SecurityInstallError(
                "该实例正在安装安全防护，请等当前安装完成后再试。")
        _RUNNING.add(instance_id)
    try:
        return _install_security_guard_locked(instance_id, profile,
                                              region)
    finally:
        with _RUNNING_LOCK:
            _RUNNING.discard(instance_id)


def _install_security_guard_locked(instance_id, profile, region):
    host, recorded_port, password, protected = _resolve_target(
        instance_id, profile, region)
    if not host:
        raise SecurityInstallError(
            "实例暂无公网 IP，无法 SSH 安装安全防护。")
    # 无密码时靠守护密钥（关密码登录的机器）；两者皆无时
    # _connect_ssh 明确报错。
    # 本地文件先齐备再连机：缺文件直接报错，不连上才发现。
    payloads = [(name, remote, mode, _local_file_bytes(name))
                for name, remote, mode in SUPPORT_FILES]
    script_content = _local_file_bytes(SECURITY_SCRIPT)
    bark_payloads, bark_key = _bark_payloads()
    secrets_to_scrub = [password, bark_key]
    log = [f"目标实例 {host}，准备安装安全防护"
           + ("（受保护实例）" if protected else "")]
    if not bark_payloads:
        log.append("⚠️ 面板未配置 Bark：guard 照常安装，但报警推送"
                   "发不出，请在 Bark 通知页配置后重装。")
    client, port = _connect_ssh(host, recorded_port, password,
                                 instance_id=instance_id)
    temp_dir = f"/tmp/mbot-security-{secrets.token_hex(8)}"
    try:
        log.append(f"SSH 已连接 {host}:{port}（端口保持不变）")
        exit_code, out = _exec(
            client, f"mkdir -p -m 700 {shlex.quote(temp_dir)}")
        if exit_code != 0:
            raise SecurityInstallError(
                f"远端临时目录创建失败：{out.strip()[-500:]}",
                log_tail=_log_tail(log, secrets_to_scrub))
        all_payloads = payloads + bark_payloads + [
            (SECURITY_SCRIPT, f"{temp_dir}/{SECURITY_SCRIPT}",
             0o700, script_content)]
        try:
            _upload_and_verify(client, temp_dir, all_payloads, log)
        except SecurityInstallError as exc:
            exc.log_tail = exc.log_tail or _log_tail(
                log, secrets_to_scrub)
            raise
        # 远端语法检查：dd_security.sh + 配套 .sh 逐个 bash -n，
        # 不过绝不执行。
        for name in [SECURITY_SCRIPT] + [
                n for n, _r, _m in SUPPORT_FILES if n.endswith(".sh")]:
            exit_code, out = _exec(
                client,
                f"bash -n {shlex.quote(temp_dir + '/' + name)}")
            if exit_code != 0:
                raise SecurityInstallError(
                    f"远端 bash -n 语法检查失败，拒绝执行：{name}"
                    f"（{out.strip()[-500:]}）",
                    log_tail=_log_tail(log, secrets_to_scrub))
        log.append("bash -n 语法检查通过")
        # 配套文件装到目标路径（dd_security.sh 靠它们已在
        # /usr/local/bin 才挂 cron；Bark 配置 600 进 /root）。
        install_cmd = " && ".join(
            f"install -m {mode:o} "
            f"{shlex.quote(temp_dir + '/' + name)} {shlex.quote(remote)}"
            for name, remote, mode, _content
            in payloads + bark_payloads)
        exit_code, out = _exec(client, install_cmd)
        if exit_code != 0:
            raise SecurityInstallError(
                f"配套文件安装失败（退出码 {exit_code}）："
                f"{out.strip()[-500:]}",
                log_tail=_log_tail(log, secrets_to_scrub))
        log.append("配套文件已安装到 /usr/local/bin/"
                   + ("，Bark 配置已写入 /root（600）"
                      if bark_payloads else ""))
        # 执行加固脚本：第 1 参数 = 当前连接端口（保持不变，
        # 绝不让它默认改端口）。长超时等 apt 装包。
        log.append(f"开始执行 dd_security.sh {port}（apt 装包可能"
                   "数分钟，请等待）…")
        try:
            exit_code, out = _exec(
                client,
                f"bash {shlex.quote(temp_dir + '/' + SECURITY_SCRIPT)}"
                f" {port}",
                timeout=INSTALL_TIMEOUT)
        except SecurityInstallError as exc:
            raise SecurityInstallError(
                f"{exc}。脚本可能仍在远端运行，日志见远端 "
                "/var/log/dd-security.log；稍后用状态探测确认"
                "是否装完，不要重复点击安装。",
                log_tail=_log_tail(log, secrets_to_scrub)) from exc
        log.append(out.rstrip())
        if exit_code != 0:
            raise SecurityInstallError(
                f"dd_security.sh 执行失败（退出码 {exit_code}），"
                "详见日志尾部与远端 /var/log/dd-security.log。",
                log_tail=_log_tail(log, secrets_to_scrub))
        log.append("dd_security.sh 执行完成，刷新持久化基线…")
        # 刷新持久化基线：删四基线 + persist_sig 后跑一轮 guard
        # 重建。否则新装的 cron / 服务会被旧基线判为可疑持久化
        # 变化报警（或旧基线掩盖真变化）。guard 本身退出码可能
        # 因发现变化非 0，不以它判成败，以基线文件重建为准。
        rm_targets = " ".join(
            shlex.quote(f"{BASELINE_DIR}/{name}")
            for name in BASELINE_FILES)
        rm_targets += " " + " ".join(
            shlex.quote(path) for path in PERSIST_SIG_FILES)
        exit_code, out = _exec(client, f"rm -f {rm_targets}")
        if exit_code != 0:
            raise SecurityInstallError(
                f"旧持久化基线删除失败：{out.strip()[-500:]}",
                log_tail=_log_tail(log, secrets_to_scrub))
        _guard_code, guard_out = _exec(
            client, "/usr/local/bin/vps_security_guard.sh",
            timeout=GUARD_TIMEOUT)
        if guard_out.strip():
            log.append(guard_out.rstrip())
        # 最终核查：done 标记 + cron + guard 文件 + 基线重建，
        # 任一缺失明确报失败（脚本退出 0 也不算装好）。
        checks = _probe_over_client(client)
        checks["bark_configured"] = bool(bark_payloads)
        checks["ssh_port"] = port
        problems = []
        if not checks["done_marker"]:
            problems.append("完成标记 /var/log/dd-security.done 缺失")
        if checks["failed_marker"]:
            problems.append("存在失败标记 /var/log/dd-security.failed")
        if not checks["cron_vps_security_guard"]:
            problems.append("crontab 里没有 vps_security_guard")
        missing = [remote for remote, ok
                   in checks["guard_files"].items() if not ok]
        if missing:
            problems.append("guard 文件缺失：" + "、".join(missing))
        missing_baselines = [name for name, ok
                             in checks["baselines"].items() if not ok]
        if missing_baselines:
            problems.append("持久化基线未重建："
                            + "、".join(missing_baselines))
        if problems:
            raise SecurityInstallError(
                "安全防护安装未完成：" + "；".join(problems)
                + "。详见日志尾部与远端 /var/log/dd-security.log。",
                log_tail=_log_tail(log, secrets_to_scrub),
                checks=checks)
        log.append("核查通过：done 标记、cron、guard 文件、"
                   "持久化基线齐全。")
        logger.info("安全防护安装完成：%s:%s（受保护=%s）",
                    host, port, protected)
        return {"ok": True, "host": host, "ssh_port": port,
                "protected": protected,
                "log_tail": _log_tail(log, secrets_to_scrub),
                "checks": checks}
    finally:
        # 清临时目录（best-effort，短超时，失败不推翻结果）。
        try:
            _exec(client, f"rm -rf {shlex.quote(temp_dir)}",
                  timeout=30)
        except Exception:  # noqa: BLE001
            pass
        client.close()
