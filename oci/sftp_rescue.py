#!/usr/bin/env python3
"""SFTP 救机启动文件投递（v2.37.0；v2.43.12 改目标机）：一键把 netboot
启动文件从 GitHub Release 下到用户指定的待救实例上，确认 SFTP 可用，
并自动识别系统层 + OCI 层防火墙是否放行 SSH 端口。

流程（start_sftp_rescue）：
  1. 必须给 instance_id（待救实例）；按实例形状识别架构选文件；
  2. 从 GitHub Release 下载缺失的 .efi，校验 SHA256 与大小；
  3. 经 SFTP 传到该实例自己的 /root/sftp-rescue（已存在且 SHA256
     一致就跳过），传完在该实例上 sha256sum 复核；
  4. 查 SFTP 连通 + 列出目录；
  5. 查该实例系统层防火墙（UFW / firewalld / iptables / nftables），
     缺 SSH 端口就尝试补一条只放行该端口的规则；
  6. 查该实例所在子网的安全列表 / NSG，缺 SSH 端口就尝试补，
     权限不够时返回明确警告（不静默跳过）。

v2.43.12 改动原因：v2.37.0 把文件备到一台固定中转机（.121）再让
用户从那里下，公开版里所有人都会用同一台私人哨兵机——错误的选择。
改后目标机永远是用户在面板 / 机器人里选的那台待救实例：公网 IP
走 OCI 查主 VNIC，SSH 端口先试实例记录里存的端口，再试默认端口与
22；.121 不再出现在本模块的任何默认路径里。

安全说明：
  - 本模块不含任何密码、私钥、Token；SSH 只走密钥文件
    （显式给的 ssh_key_file，或 paramiko 默认密钥查找）。返回值里
    只有公开的 SFTP 地址文本，没有任何凭据。
  - Host key 不自动信任：RejectPolicy + 系统 known_hosts，
    未知主机直接报错（与 oci/dd_init.py 同款做法）。
  - 防火墙补规则只开 SSH 端口一个端口；安全列表 / NSG 是子网级
    共享规则，补之前先读出现有规则再追加，绝不覆盖原有规则。
  - 关闭 SFTP 待以后加（本次不做）：见 start_sftp_rescue 末尾注释。

可测试性：download_boot_files / ensure_files_on_target /
check_sftp / check_firewall_system / check_firewall_oci 都接受注入
（downloader / ssh_client_factory / conn / run），单元测试用 mock，
不碰真实网络与真实 API。
"""

import errno
import hashlib
import json
import logging
import os
import re
import tempfile
import urllib.request

from oci.client import AuthError, OCIError
from oci.dd_init import DD_SSH_PORT, ssh_ports_to_try

logger = logging.getLogger(__name__)

# ================= 常量 =================
# 目标机永远是用户指定的待救实例（v2.43.12）：这里不再写死任何一台
# 中转机，也不读 MBOT_SFTP_HOST / MBOT_SFTP_PORT。公网 IP 与 SSH 端口
# 在 start_sftp_rescue 里按 instance_id 现查：IP 走 OCI 主 VNIC，
# 端口先试实例记录里存的端口，再试默认端口与 22（与面板一键直连同款
# 顺序，见 web/ssh.py INSTANCE_SSH_PORTS）。
SFTP_USER = "root"
SFTP_REMOTE_DIR = "/root/sftp-rescue"
# 未明确端口时防火墙检查 / 补规则用的默认 SSH 端口。
FIREWALL_PORT = DD_SSH_PORT
# 目标机 SSH 端口探测顺序（记录的端口由 resolve_target_ports 插到最前）。
TARGET_SSH_PORTS = ssh_ports_to_try()

GITHUB_RELEASE_TAG = "netboot-efi-v1"
GITHUB_RELEASE_URL = (
    "https://github.com/jimu2000/M_Bot/releases/tag/netboot-efi-v1")
GITHUB_RELEASE_BASE = (
    "https://github.com/jimu2000/M_Bot/releases/download/netboot-efi-v1")

# 两个启动文件：SHA256 与大小均经实测核对（2026-12-06）。
BOOT_FILES = (
    {
        "name": "netboot.xyz.efi",
        "arch": "amd64",
        "size": 1197056,
        "sha256": ("41c0761e437b774581e6e81efdee0d8040c4cf91a7f694ffcc"
                   "05695450b8ac1d"),
    },
    {
        "name": "netboot.xyz-arm64.efi",
        "arch": "arm64",
        "size": 1198080,
        "sha256": ("d1a3e05303a05bca1cee67f8ca1feb4fd2141245580785b9eb"
                   "a43b034a37e8ed"),
    },
)
_BOOT_FILE_BY_ARCH = {f["arch"]: f for f in BOOT_FILES}

# 防火墙要放行的端口就是 SFTP 走的 SSH 端口（目标机连上的实际端口；
# 未连上时用默认端口 DD_SSH_PORT，即 FIREWALL_PORT）。

# SSH / 下载超时（秒）。
SSH_CONNECT_TIMEOUT = 30
DOWNLOAD_TIMEOUT = 120

# 默认守护密钥候选（与 web/routes/boot_shrink.py、tgbot/config.py 一致）。
DEFAULT_GUARD_KEY = "/root/.ssh/rbot_guard"


def sftp_address_text(host, port, remote_dir=SFTP_REMOTE_DIR):
    """可直接粘进 SFTP 客户端的地址文本（不含任何凭据）。

    host/port 是待救实例自己的公网 IP 与连上的 SSH 端口。
    """
    return f"sftp://{SFTP_USER}@{host}:{port}{remote_dir}"


def resolve_target_ports(instance_id):
    """待救实例的 SSH 端口探测顺序：记录里存的端口在最前，再试
    默认端口与 22（与面板一键直连同款顺序）。

    实例凭据模块不可用 / 没记端口时返回默认顺序。"""
    try:
        from tgbot.instance_credentials import get_ssh_port
        recorded = get_ssh_port(instance_id)
    except Exception:  # noqa: BLE001 - 拿不到记录端口就走默认顺序
        recorded = None
    return list(ssh_ports_to_try(recorded))


def resolve_target_host(cli, instance_id, compartment_id=None,
                        region=None):
    """待救实例的公网 IPv4（OCI 主 VNIC），没有返回 None。"""
    try:
        from oci.network import get_public_ip
        return get_public_ip(cli, instance_id,
                             compartment_id=compartment_id)
    except Exception:  # noqa: BLE001 - 查不到按无 IP 处理
        return None


# TCP 层失败的 errno：只有这类失败才说明“这个端口没在听 SSH”，
# 换下一个端口才有意义（P1）。认证失败 / 主机密钥不符 / 协议
# 错误说明端口上就是 SSH 服务、问题不在端口，换端口只会掩盖
# 真问题（甚至连到别的服务），必须立即停并报原错误。
_TCP_FAILURE_ERRNOS = frozenset({
    errno.ECONNREFUSED, errno.ETIMEDOUT, errno.EHOSTUNREACH,
    errno.ENETUNREACH, errno.EHOSTDOWN, errno.ENETDOWN,
    errno.ECONNRESET, errno.ECONNABORTED,
})


def _is_tcp_connect_failure(exc):
    """异常链里是否是 TCP 层连接失败（拒绝/超时/不可达/重置）。

    _ParamikoConnection 把 paramiko 异常包成 ValueError 并保留
    __cause__，注入的工厂也可能直接抛 OSError；沿 __cause__ /
    __context__ 链找。paramiko NoValidConnectionsError 的
    errors 字典里全是 TCP 失败时也算。DNS 解析失败（gaierror）
    与端口无关，不算。
    """
    # paramiko SSHException（banner/协议/认证阶段，连接已建立）
    # 不是 TCP 建连失败，即使其 __cause__ 是 TimeoutError（banner
    # 超时）也不换端口；NoValidConnectionsError 是建连失败的
    # 汇总（errors 字典全 TCP 时算），单独放行走下面的判断。
    try:
        import paramiko
        ssh_exc = paramiko.SSHException
        no_valid = getattr(paramiko, "NoValidConnectionsError", ())
    except Exception:  # noqa: BLE001 - 无 paramiko 时按类名兜底
        ssh_exc = ()
        no_valid = ()
    stage = getattr(exc, "_mbot_stage", None)
    if stage == "post_connect":
        return False
    if stage == "connect":
        return True
    seen = set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if ssh_exc and isinstance(current, ssh_exc) and not (
                no_valid and isinstance(current, no_valid)):
            return False
        if isinstance(current, (ConnectionRefusedError, TimeoutError,
                                ConnectionResetError,
                                ConnectionAbortedError)):
            return True
        if isinstance(current, OSError) \
                and current.errno in _TCP_FAILURE_ERRNOS:
            return True
        errors = getattr(current, "errors", None)
        if isinstance(errors, dict) and errors and all(
                _is_tcp_connect_failure(err)
                for err in errors.values()):
            return True
        current = current.__cause__ or current.__context__
    return False


def _connect_target(factory, host, ports, user, key_file):
    """按端口顺序试连目标机，返回 (connection, 连上的端口)。

    仅 TCP 层失败（拒绝/超时/不可达）换下一个端口；认证失败、
    主机密钥不符等非 TCP 失败立即抛 ValueError，不换端口
    （P1）。全部端口 TCP 失败时抛 ValueError（带最后一次错误
    与试过的端口）。"""
    last_error = None
    for port in ports:
        try:
            return factory(host, port, user, key_file), port
        except Exception as exc:  # noqa: BLE001 - 按失败类型决定换不换端口
            if not _is_tcp_connect_failure(exc):
                raise ValueError(
                    f"SSH 连接目标机 {host}:{port} 失败（非 TCP 层"
                    f"失败，不换端口重试）：{exc}") from exc
            last_error = exc
            logger.warning("SSH 连接 %s:%s TCP 失败：%s，"
                           "尝试下一个端口", host, port, exc)
    raise ValueError(
        f"SSH 连不上目标机 {host}（试过端口 {ports}）：{last_error}")


# ================= 架构识别 =================

def arch_file(arch_or_shape):
    """按架构或实例形状返回对应的启动文件 spec（dict 副本），识别不出返回 None。

    接受："arm64" / "aarch64" / "amd64" / "x86_64" / "x64" 等架构名，
    以及实例形状如 "VM.Standard.A1.Flex"（ARM）、"VM.Standard.E2.1.Micro"
    （AMD）。None / 空串返回 None（调用方备两个文件）。
    """
    def _py_arch():
        if not arch_or_shape:
            return None
        key = str(arch_or_shape).strip().lower()
        if key in ("arm64", "aarch64", "arm"):
            return "arm64"
        if key in ("amd64", "x86_64", "x86-64", "x64", "x86", "amd"):
            return "amd64"
        upper = str(arch_or_shape).strip().upper()
        if "A1" in upper:
            # A1.Flex 是 ARM 形状（圣何塞 / 新加坡的 ARM 实例都长这样）。
            return "arm64"
        if re.search(r"\b(E2|E3|E4|E5|OPTIMIZED\d*)\b", upper):
            return "amd64"
        return None

    # 纯判定双跑（sftp_arch 只消费 arch；spec 查表留 Python，
    # BOOT_FILES 仍是文件大小/哈希的单一事实来源）。
    if arch_or_shape is None or (isinstance(arch_or_shape, str)
                                 and arch_or_shape.isascii()):
        try:
            import rust_bridge
        except Exception:
            rust_bridge = None
        if rust_bridge is not None:
            arch = rust_bridge.dispatch(
                "machine-ops", "sftp_arch",
                {"arch_or_shape": arch_or_shape}, _py_arch,
                lambda r: r["arch"])
            return dict(_BOOT_FILE_BY_ARCH[arch]) if arch else None
    arch = _py_arch()
    return dict(_BOOT_FILE_BY_ARCH[arch]) if arch else None

def _shape_arch(shape):
    """实例形状 → "arm64" / "amd64"，识别不出返回 None。"""
    spec = arch_file(shape)
    return spec["arch"] if spec else None


# ================= 下载与校验 =================

def sha256_file(path):
    """文件 SHA256（hex 小写）。"""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_file(path, spec):
    """校验文件大小与 SHA256；不符抛 ValueError（带文件名与期望值）。"""
    actual_size = os.path.getsize(path)
    if actual_size != spec["size"]:
        raise ValueError(
            f"{spec['name']} 大小不符：实测 {actual_size} 字节，"
            f"期望 {spec['size']} 字节（文件可能未下全或被篡改）")
    actual_sha = sha256_file(path)
    if actual_sha != spec["sha256"]:
        raise ValueError(
            f"{spec['name']} SHA256 不符：实测 {actual_sha}，"
            f"期望 {spec['sha256']}（文件可能被篡改，拒绝使用）")


def _default_downloader(url, dest_path):
    """默认下载器：urllib 拉到 dest_path（写临时文件再换名，不留半截文件）。"""
    request = urllib.request.Request(
        url, headers={"User-Agent": "M-Bot/2.37.2 (sftp-rescue)"})
    tmp_path = dest_path + ".part"
    try:
        with urllib.request.urlopen(request,
                                    timeout=DOWNLOAD_TIMEOUT) as resp, \
                open(tmp_path, "wb") as f:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
        os.replace(tmp_path, dest_path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def download_boot_files(dest_dir, specs=None, downloader=None):
    """从 GitHub Release 下载启动文件到 dest_dir，逐个校验 SHA256 与大小。

    已存在且校验通过的文件不重下。失败抛 ValueError / OSError。
    返回 [{name, sha256, size, arch, path}]（path 是本地路径）。
    downloader 可注入：callable(url, dest_path)，供单元测试 mock。
    """
    specs = list(specs) if specs else list(BOOT_FILES)
    download = downloader or _default_downloader
    os.makedirs(dest_dir, exist_ok=True)
    results = []
    for spec in specs:
        dest_path = os.path.join(dest_dir, spec["name"])
        need_download = True
        if os.path.exists(dest_path):
            try:
                _verify_file(dest_path, spec)
                need_download = False
            except ValueError:
                logger.warning("%s 本地副本校验失败，重新下载",
                               spec["name"])
        if need_download:
            url = f"{GITHUB_RELEASE_BASE}/{spec['name']}"
            try:
                download(url, dest_path)
            except Exception as exc:  # noqa: BLE001 - 下载失败转中文报错
                raise ValueError(
                    f"下载 {spec['name']} 失败：{exc}") from exc
            _verify_file(dest_path, spec)
        results.append({
            "name": spec["name"],
            "sha256": spec["sha256"],
            "size": spec["size"],
            "arch": spec["arch"],
            "path": dest_path,
        })
    return results


# ================= SSH / SFTP 连接 =================
# 连接对象协议（duck-typed，测试可注入假对象）：
#   run(cmd) -> (rc, stdout, stderr)；sftp_listdir(path) -> [名字]；
#   remote_sha256(path) -> hex 或 None（不存在时）；
#   sftp_put(local, remote)；close()。

def default_ssh_key_file():
    """守护密钥路径：环境变量优先，其次 /root/.ssh/rbot_guard，
    都没有返回 None（paramiko 走默认密钥查找）。

    注意：v2.43.12 起 start_sftp_rescue 不再默认用这把密钥——目标机
    是用户指定的待救实例，SSH 走默认密钥查找（与面板一键直连一致）；
    本函数只保留给仍需守护密钥的调用方。"""
    env_key = (os.environ.get("MBOT_GUARD_SSH_KEY") or "").strip()
    if env_key:
        return env_key
    if os.path.exists(DEFAULT_GUARD_KEY):
        return DEFAULT_GUARD_KEY
    return None


def _load_paramiko():
    """延迟导入 Paramiko（模块被无 Paramiko 环境 import 时不炸）。"""
    import paramiko  # noqa: PLC0415 - 延迟导入，与 oci/dd_init.py 一致
    return paramiko


class _ParamikoConnection:
    """paramiko 实现的连接对象（见上面协议）。"""

    def __init__(self, host, port, user, key_file=None,
                 timeout=SSH_CONNECT_TIMEOUT):
        paramiko = _load_paramiko()
        client = paramiko.SSHClient()
        client.load_system_host_keys()
        # 不自动信任未知主机：不在 known_hosts 里直接报错，不静默接受。
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        kwargs = {
            "hostname": host,
            "port": port,
            "username": user,
            "timeout": timeout,
            "banner_timeout": timeout,
            "auth_timeout": timeout,
            "allow_agent": False,
        }
        if key_file:
            kwargs["key_filename"] = key_file
            kwargs["look_for_keys"] = False
        # 先做 TCP 建连探针记录失败阶段（审查修复）：探针失败
        # 才是可换端口的建连失败；探针通了之后 paramiko 握手
        # 阶段的重置/超时不换端口，不掩盖握手真问题。
        import socket as _socket
        try:
            probe = _socket.create_connection((host, port),
                                              timeout=timeout)
        except OSError as exc:
            err = ValueError(
                f"SSH 连接 {user}@{host}:{port} 失败：{exc}")
            err._mbot_stage = "connect"
            raise err from exc
        try:
            # 复用探针连接，避免第二次拨号的建连失败被误判为
            # 握手失败（审查修复）。
            client.connect(sock=probe, **kwargs)
        except Exception as exc:  # noqa: BLE001 - 统一转中文报错
            try:
                probe.close()
            except Exception:  # noqa: BLE001
                pass
            err = ValueError(
                f"SSH 连接 {user}@{host}:{port} 失败：{exc}")
            err._mbot_stage = "post_connect"
            raise err from exc
        self._client = client
        self._sftp = None

    def _get_sftp(self):
        if self._sftp is None:
            try:
                self._sftp = self._client.open_sftp()
            except Exception as exc:  # noqa: BLE001 - SFTP 打不开转中文报错
                raise ValueError(f"SFTP 打开失败：{exc}") from exc
        return self._sftp

    def run(self, cmd):
        """跑一条命令，返回 (rc, stdout, stderr)。"""
        _stdin, stdout, stderr = self._client.exec_command(cmd)
        channel = stdout.channel
        rc = channel.recv_exit_status()
        return (rc,
                stdout.read().decode("utf-8", "replace"),
                stderr.read().decode("utf-8", "replace"))

    def sftp_listdir(self, path):
        return sorted(self._get_sftp().listdir(path))

    def remote_sha256(self, path):
        rc, out, _err = self.run(f"sha256sum {path}")
        if rc != 0:
            return None
        parts = out.split()
        return parts[0] if parts else None

    def sftp_put(self, local, remote):
        self._get_sftp().put(local, remote)

    def close(self):
        try:
            if self._sftp is not None:
                self._sftp.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass
        try:
            self._client.close()
        except Exception:  # noqa: BLE001 - 关闭失败忽略
            pass


def default_ssh_client_factory(host, port, user, key_file=None):
    """默认 SSH 连接工厂（供注入点替换）。"""
    return _ParamikoConnection(host, port, user, key_file=key_file)


def _get_connection(host, port, user, key_file, ssh_client_factory, conn):
    """取连接：conn 给了直接用（调用方负责 close），否则建一个。"""
    if conn is not None:
        return conn, False
    factory = ssh_client_factory or default_ssh_client_factory
    return factory(host, port, user, key_file), True


# ================= SFTP 检查与投递 =================

def check_sftp(host, port, user=SFTP_USER,
               remote_dir=SFTP_REMOTE_DIR, ssh_key_file=None,
               ssh_client_factory=None, conn=None):
    """SFTP 连通 + 列出目录（host/port 是待救实例自己的地址）。
    返回 dict；连不上时 reachable=False，不抛异常。

    conn 给了用 conn（不 close），没给自己建一个并 close。
    """
    connection, owned = _get_connection(
        host, port, user, ssh_key_file, ssh_client_factory, conn)
    try:
        names = connection.sftp_listdir(remote_dir)
        return {
            "reachable": True,
            "host": host,
            "port": port,
            "user": user,
            "path": remote_dir,
            "files": names,
        }
    except Exception as exc:  # noqa: BLE001 - 连通检查失败记结果不抛
        return {
            "reachable": False,
            "host": host,
            "port": port,
            "user": user,
            "path": remote_dir,
            "files": [],
            "error": str(exc),
        }
    finally:
        if owned:
            connection.close()


def ensure_files_on_target(local_dir=None, specs=None, downloader=None,
                           ssh_key_file=None, ssh_client_factory=None,
                           conn=None, host=None, port=None,
                           user=SFTP_USER, remote_dir=SFTP_REMOTE_DIR):
    """把启动文件备到待救实例自己的 remote_dir（默认 /root/sftp-rescue）。

    已存在且 SHA256 一致就跳过不重传；缺失/损坏才传，传完在目标机上
    sha256sum 复核，复核不过抛 ValueError。返回
    {"files": [{name, sha256, size, arch, status}],
     "uploaded": [名字], "skipped": [名字]}。
    host/port 必须给（conn 给了也一样，用于报错文案）。
    """
    specs = list(specs) if specs else list(BOOT_FILES)
    staging = local_dir or tempfile.mkdtemp(prefix="sftp-rescue-")
    downloaded = download_boot_files(staging, specs=specs,
                                     downloader=downloader)
    connection, owned = _get_connection(
        host, port, user, ssh_key_file, ssh_client_factory, conn)
    try:
        rc, _out, err = connection.run(f"mkdir -p {remote_dir}")
        if rc != 0:
            raise ValueError(f"创建 {remote_dir} 失败：{err.strip()}")
        uploaded, skipped, files = [], [], []
        for item in downloaded:
            remote_path = f"{remote_dir}/{item['name']}"
            remote_sha = connection.remote_sha256(remote_path)
            if remote_sha == item["sha256"]:
                skipped.append(item["name"])
                status = "skipped"
            else:
                try:
                    connection.sftp_put(item["path"], remote_path)
                except Exception as exc:  # noqa: BLE001 - 传文件失败转中文报错
                    raise ValueError(
                        f"传 {item['name']} 到 {host} 失败：{exc}") from exc
                after_sha = connection.remote_sha256(remote_path)
                if after_sha != item["sha256"]:
                    raise ValueError(
                        f"{item['name']} 传完复核失败：{host} 上的 SHA256 "
                        f"{after_sha} 与期望 {item['sha256']} 不符")
                uploaded.append(item["name"])
                status = "uploaded"
            files.append({
                "name": item["name"],
                "sha256": item["sha256"],
                "size": item["size"],
                "arch": item["arch"],
                "status": status,
            })
        return {"files": files, "uploaded": uploaded, "skipped": skipped}
    finally:
        if owned:
            connection.close()


# ================= 系统层防火墙 =================

def _parse_ufw_status(out, port=FIREWALL_PORT):
    """解析 `ufw status`：返回 (active, port_allowed)。"""
    active = "Status: active" in out
    allowed = False
    for line in out.splitlines():
        if f"{port}/tcp" in line and "ALLOW" in line.upper():
            allowed = True
    return active, allowed


def _check_system_firewall(run, port=FIREWALL_PORT):
    """用 run(cmd)->(rc,out,err) 识别系统层防火墙与 SSH 端口是否放行。

    识别顺序：UFW → firewalld → nftables → iptables。
    注意：UFW 不是常驻服务，绝不用 `systemctl is-active ufw` 判断，
    只看 `ufw status` 的 "Status: active"。
    返回 (manager, allowed, detail)。
    """
    rc, out, _err = run("ufw status")
    if rc == 0:
        active, allowed = _parse_ufw_status(out, port)
        if active:
            return ("ufw", allowed,
                    f"UFW 已启用，{port}/tcp "
                    + ("已放行" if allowed else "未放行"))
        # UFW 已装但未启用：它不拦流量，继续看下面几层。
    rc, out, _err = run("firewall-cmd --state")
    if rc == 0 and out.strip() == "running":
        rc2, _out2, _err2 = run(
            f"firewall-cmd --query-port={port}/tcp")
        allowed = rc2 == 0
        return ("firewalld", allowed,
                f"firewalld 运行中，{port}/tcp "
                + ("已放行" if allowed else "未放行"))
    rc, out, _err = run("nft list ruleset")
    if rc == 0 and out.strip():
        allowed = str(port) in out and "accept" in out.lower()
        return ("nftables", allowed,
                f"nftables 有规则，{port}/tcp "
                + ("已放行" if allowed else "未放行"))
    rc, out, _err = run("iptables -S INPUT")
    if rc == 0 and out.strip():
        allowed = any(f"--dport {port}" in line and "ACCEPT" in line
                      for line in out.splitlines())
        return ("iptables", allowed,
                f"iptables 有规则，{port}/tcp "
                + ("已放行" if allowed else "未放行"))
    return ("none", True,
            "未检测到系统层防火墙（UFW / firewalld / iptables / "
            f"nftables 均无生效规则），{port}/tcp 默认放行")


def _firewall_fix_command(manager, port=FIREWALL_PORT):
    """给 manager 补放行 port 的命令；补不了返回 None。"""
    commands = {
        "ufw": f"ufw allow {port}/tcp",
        # firewalld：--permanent 写配置 + reload 生效。
        "firewalld": (f"firewall-cmd --permanent --add-port={port}/tcp "
                      "&& firewall-cmd --reload"),
        # iptables：只改运行态，重启后失效（调用方在 warning 里说明）。
        "iptables": (f"iptables -I INPUT -p tcp --dport {port} "
                     "-j ACCEPT"),
        # nftables：规则挂在哪张表/哪条链因机器而异，不自动猜，直接报警告。
    }
    return commands.get(manager)


def check_firewall_system(host=None, port=FIREWALL_PORT,
                          ssh_key_file=None, ssh_client_factory=None,
                          conn=None, run=None, allow_fix=True):
    """在待救实例上自动识别系统层防火墙，确认 SSH 端口是否放行。

    run 可注入：callable(cmd)->(rc, stdout, stderr)，供单元测试 mock；
    不给则经 SSH 在 host 上执行。缺了就尝试补一条只放行 SSH 端口
    的规则（目标机就是待救实例本身，确认缺失就动手，补完复核；
    补不上返回明确警告，不静默跳过）。
    返回 {"manager", "port", "allowed", "fixed", "detail", "warning"}。
    """
    if run is None:
        connection, owned = _get_connection(
            host, port, SFTP_USER, ssh_key_file, ssh_client_factory, conn)
        run = connection.run
    else:
        connection, owned = None, False
    try:
        manager, allowed, detail = _check_system_firewall(run, port)
        warning = None
        fixed = False
        if manager == "none":
            warning = (f"未检测到系统层防火墙，{port}/tcp 按默认放行处理；"
                       "若目标机另有上层防火墙拦截，请以实际连通测试为准。")
        elif not allowed:
            if not allow_fix:
                warning = (f"系统层防火墙（{manager}）未放行 {port}/tcp，"
                           "未尝试自动补规则。")
            else:
                fix_cmd = _firewall_fix_command(manager, port)
                if fix_cmd is None:
                    warning = (f"系统层防火墙（{manager}）未放行 {port}/tcp，"
                               "无法安全自动补规则（规则位置因机器而异），"
                               f"请人工放行 {port}/tcp。")
                else:
                    rc, _out, err = run(fix_cmd)
                    if rc != 0:
                        warning = (f"尝试补系统层防火墙规则失败（{manager}："
                                   f"{fix_cmd}）：{err.strip() or '未知错误'}，"
                                   f"{port}/tcp 仍未放行，请人工处理。")
                    else:
                        _m2, allowed2, detail2 = _check_system_firewall(run, port)
                        if allowed2:
                            allowed = True
                            fixed = True
                            detail = detail2 + "（已自动补规则）"
                            if manager == "iptables":
                                warning = ("iptables 规则只在运行态生效，重启后"
                                           "失效；建议改用 UFW / firewalld 做"
                                           "持久放行。")
                        else:
                            warning = (f"已执行补规则命令（{manager}），复核仍"
                                       f"未见 {port}/tcp 放行，请人工检查。")
        return {
            "manager": manager,
            "port": port,
            "allowed": allowed,
            "fixed": fixed,
            "detail": detail,
            "warning": warning,
        }
    finally:
        if owned and connection is not None:
            connection.close()


# ================= OCI 层防火墙 =================

def _missing_ingress_rule(port=FIREWALL_PORT):
    """缺失时应补的入方向规则（只开 SSH 端口，安全列表 / NSG 通用形状）。"""
    return {
        "protocol": "6",
        "source": "0.0.0.0/0",
        "source-type": "CIDR_BLOCK",
        "tcp-options": {"destination-port-range": {"min": port,
                                                   "max": port}},
        "description": f"M_Bot SFTP rescue: allow {port}/tcp",
    }


def _port_range_covers(rule, port):
    """规则的 tcp-options 目的端口范围是否覆盖 port；无端口限制视为全覆盖。"""
    tcp_opts = rule.get("tcp-options") or {}
    port_range = tcp_opts.get("destination-port-range")
    if not port_range:
        return True
    try:
        return int(port_range.get("min", 0)) <= port <= int(
            port_range.get("max", 65535))
    except (TypeError, ValueError):
        return False


def _rule_allows_port(rule, port):
    """一条入方向规则是否放行 port（TCP 协议 + 来源 0.0.0.0/0 + 端口覆盖）。"""
    def _py():
        if str(rule.get("protocol")) not in ("6", "all"):
            return False
        if (rule.get("source") or "") not in ("0.0.0.0/0", "0.0.0.0"):
            return False
        return _port_range_covers(rule, port)

    # 纯判定双跑（sftp_rule_allows_port 只消费 allows）。只传
    # 判定需要的 rule 子集；min/max 的 Python int() 特殊形态
    # （Unicode 数字/下划线/非有限 float）只走 Python。
    tcp_opts = rule.get("tcp-options") if isinstance(rule, dict) \
        else None
    port_range = tcp_opts.get("destination-port-range") \
        if isinstance(tcp_opts, dict) else None
    bounds_ok = True
    if isinstance(port_range, dict):
        for bound in (port_range.get("min"), port_range.get("max")):
            if bound is None or type(bound) in (int, bool):
                continue
            if isinstance(bound, str) and bound.isascii() \
                    and "_" not in bound:
                continue
            if type(bound) is float and bound == bound \
                    and abs(bound) != float("inf"):
                continue
            bounds_ok = False
    if (isinstance(rule, dict) and type(port) is int
            and 1 <= port <= 65535 and bounds_ok
            and (tcp_opts is None or isinstance(tcp_opts, dict))
            and (port_range is None
                 or isinstance(port_range, dict))):
        subset = {k: rule[k] for k in
                  ("protocol", "source", "tcp-options") if k in rule}
        # tcp-options 里只留 destination-port-range（其余键 Rust
        # schema 不认，判定也不需要）
        if isinstance(tcp_opts, dict):
            subset["tcp-options"] = {
                k: tcp_opts[k] for k in ("destination-port-range",)
                if k in tcp_opts}
            if isinstance(port_range, dict):
                subset["tcp-options"]["destination-port-range"] = {
                    k: port_range[k] for k in ("min", "max")
                    if k in port_range}
        protocol = subset.get("protocol")
        source = subset.get("source")
        if (protocol is None
                or type(protocol) in (int, bool)
                or (type(protocol) is float
                    and protocol == protocol
                    and abs(protocol) != float("inf"))
                or isinstance(protocol, str)) \
                and (source is None or isinstance(source, str)):
            try:
                import rust_bridge
            except Exception:
                rust_bridge = None
            if rust_bridge is not None:
                return rust_bridge.dispatch(
                    "machine-ops", "sftp_rule_allows_port",
                    {"port": port, "rule": subset}, _py,
                    lambda r: r["allows"])
    return _py()

def _unwrap(result):
    """OCI CLI get/list 返回的 {"data": ...} 取 data 字段（与 oci/network.py 同款）。"""
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


def _is_permission_error(exc):
    """是否是权限不足（低权 api_user 无权改网络规则）。"""
    if isinstance(exc, AuthError):
        return True
    text = getattr(exc, "raw_output", "") or str(exc)
    return "NotAuthorized" in text or "NotAuthenticated" in text


def check_firewall_oci(cli, compartment_id, instance_id=None,
                       subnet_id=None, region=None, allow_fix=True,
                       port=FIREWALL_PORT):
    """查待救实例主 VNIC 所在子网的安全列表 / NSG，
    看入方向是否放行 SSH 端口。

    instance_id（待救实例）或 subnet_id 二选一；都不给返回 skipped
    （明确说明未检查，不静默成功）。缺了就尝试补（只开 SSH 端口）；
    权限不够时返回明确的缺失规则 + 权限不足警告，不静默跳过、不改其他端口。
    返回 {"checked", "status", "allowed", "security_lists", "nsgs",
          "fixed", "missing_rule", "warning"}。
    """
    if not subnet_id and not instance_id:
        return {
            "checked": False,
            "status": "skipped",
            "allowed": None,
            "security_lists": [],
            "nsgs": [],
            "fixed": False,
            "missing_rule": None,
            "warning": ("未指定待救实例或子网，OCI 层防火墙未检查；"
                        "请给 instance_id 或直接传 subnet_id。"),
        }
    try:
        nsg_ids = []
        if not subnet_id:
            vnics = cli.sdk_list_vnics(instance_id, compartment_id) or []
            primary = next((v for v in vnics if v.get("is-primary")),
                           vnics[0] if vnics else None)
            if not primary:
                return {
                    "checked": False,
                    "status": "error",
                    "allowed": None,
                    "security_lists": [],
                    "nsgs": [],
                    "fixed": False,
                    "missing_rule": None,
                    "warning": "实例没有 VNIC，无法确定所在子网，OCI 层未检查。",
                }
            subnet_id = primary.get("subnet-id")
            nsg_ids = list(primary.get("nsg-ids") or [])
        subnet = cli.sdk_get_subnet(subnet_id, region=region) or {}
        sl_ids = list(subnet.get("security-list-ids") or [])
        if not nsg_ids:
            nsg_ids = list(subnet.get("nsg-ids") or [])

        sl_results, nsg_results = [], []
        sl_allowed = None
        for sl_id in sl_ids:
            sl = _unwrap(cli.run([
                "network", "security-list", "get",
                "--security-list-id", sl_id])) or {}
            rules = sl.get("ingress-security-rules") or []
            allowed = any(_rule_allows_port(r, port)
                          for r in rules)
            sl_results.append({
                "id": sl_id,
                "allowed": allowed,
                "rule_count": len(rules),
                "rules": rules,
            })
            sl_allowed = True if sl_allowed or allowed else False
        nsg_allowed = None
        for nsg_id in nsg_ids:
            rules = _unwrap(cli.run([
                "network", "nsg", "rules", "list",
                "--nsg-id", nsg_id, "--all"])) or []
            allowed = any(
                (r.get("direction") or "INGRESS") == "INGRESS"
                and _rule_allows_port(r, port) for r in rules)
            nsg_results.append({
                "id": nsg_id,
                "allowed": allowed,
                "rule_count": len(rules),
            })
            nsg_allowed = True if nsg_allowed or allowed else False

        # 流量要同时过安全列表与 NSG（挂了 NSG 才算 NSG 这层）。
        if sl_allowed is None and nsg_allowed is None:
            allowed = None
        elif nsg_allowed is None:
            allowed = sl_allowed
        elif sl_allowed is None:
            allowed = nsg_allowed
        else:
            allowed = bool(sl_allowed and nsg_allowed)
        if allowed:
            return {
                "checked": True,
                "status": "allowed",
                "allowed": True,
                "security_lists": sl_results,
                "nsgs": nsg_results,
                "fixed": False,
                "missing_rule": None,
                "warning": None,
            }

        missing_rule = _missing_ingress_rule(port)
        if not allow_fix:
            return {
                "checked": True,
                "status": "missing",
                "allowed": False,
                "security_lists": sl_results,
                "nsgs": nsg_results,
                "fixed": False,
                "missing_rule": missing_rule,
                "warning": (f"OCI 层未放行 {port}/tcp（安全列表 / NSG 缺入方"
                            "向规则），未尝试自动补规则；请手动添加："
                            f"{json.dumps(missing_rule)}"),
            }
        # 尝试补：先补安全列表（子网级标准层），再补 NSG（挂了才补）。
        fix_error = None
        fixed_any = False
        try:
            if sl_results and not sl_allowed:
                target = sl_results[0]
                new_rules = list(target["rules"]) + [missing_rule]
                cli.run([
                    "network", "security-list", "update",
                    "--security-list-id", target["id"],
                    "--ingress-security-rules", json.dumps(new_rules)])
                verify = _unwrap(cli.run([
                    "network", "security-list", "get",
                    "--security-list-id", target["id"]])) or {}
                verify_rules = verify.get("ingress-security-rules") or []
                if any(_rule_allows_port(r, port)
                       for r in verify_rules):
                    target["allowed"] = True
                    sl_allowed = True
                    fixed_any = True
            if nsg_results and not nsg_allowed:
                target = nsg_results[0]
                cli.run([
                    "network", "nsg", "rules", "add",
                    "--nsg-id", target["id"],
                    "--security-rules",
                    json.dumps([dict(missing_rule,
                                     direction="INGRESS")])])
                target["allowed"] = True
                nsg_allowed = True
                fixed_any = True
        except Exception as exc:  # noqa: BLE001 - 补规则失败转警告，不抛
            fix_error = exc
        # 补完重算：流量要同时过安全列表与 NSG（挂了 NSG 才算 NSG 这层）。
        if sl_allowed is None and nsg_allowed is None:
            allowed = None
        elif nsg_allowed is None:
            allowed = sl_allowed
        elif sl_allowed is None:
            allowed = nsg_allowed
        else:
            allowed = bool(sl_allowed and nsg_allowed)
        if allowed:
            return {
                "checked": True,
                "status": "fixed",
                "allowed": True,
                "security_lists": sl_results,
                "nsgs": nsg_results,
                "fixed": fixed_any,
                "missing_rule": None,
                "warning": None,
            }
        if fix_error is not None and _is_permission_error(fix_error):
            return {
                "checked": True,
                "status": "missing_permission_denied",
                "allowed": False,
                "security_lists": sl_results,
                "nsgs": nsg_results,
                "fixed": False,
                "missing_rule": missing_rule,
                "warning": (f"OCI 层未放行 {port}/tcp，且当前 OCI 账号权限不"
                            "足以补规则（低权 api_user 无权改安全列表 / "
                            "NSG）。请用有网络管理权限的账号手动添加下面"
                            f"的入方向规则（只开 {port}/tcp）："
                            f"{json.dumps(missing_rule)}"),
            }
        return {
            "checked": True,
            "status": "missing_fix_failed",
            "allowed": False,
            "security_lists": sl_results,
            "nsgs": nsg_results,
            "fixed": False,
            "missing_rule": missing_rule,
            "warning": (f"OCI 层未放行 {port}/tcp，尝试自动补规则失败"
                        f"（{fix_error or '未知错误'}）；请手动添加："
                        f"{json.dumps(missing_rule)}"),
        }
    except OCIError as exc:
        return {
            "checked": False,
            "status": "error",
            "allowed": None,
            "security_lists": [],
            "nsgs": [],
            "fixed": False,
            "missing_rule": _missing_ingress_rule(port),
            "warning": f"OCI 层防火墙检查失败：{exc}，请人工确认 {port}/tcp 是否放行。",
        }


# ================= 顶层串联 =================

def start_sftp_rescue(cli=None, compartment_id=None, instance_id=None,
                      subnet_id=None, arch=None, ssh_key_file=None,
                      downloader=None, ssh_client_factory=None,
                      allow_firewall_fix=True, local_dir=None, region=None,
                      target_host=None, target_ports=None):
    """一键启动 SFTP 下载启动文件（Web 与 Bot 共用同一份核心逻辑）。

    instance_id：待救实例（必填）——启动文件从 GitHub 下到这台实例
    自己的 /root/sftp-rescue，不再经过任何中转机；arch 直接指定架构
    （"arm64"/"amd64"，优先于形状识别）；subnet_id：待救实例所在子网
    （OCI 层防火墙检查用，不给时按 instance_id 查主 VNIC）；cli 不给
    时 OCI 层记 skipped。target_host / target_ports 是测试注入点：
    给了就跳过 OCI 查 IP / 端口探测，直接用给定的目标地址。
    返回 {"files": [{name, sha256, size, arch}],
          "transfer": {"uploaded": [...], "skipped": [...]},
          "sftp": {"host", "port", "user", "path", "sftp_url",
                   "address_text"},
          "firewall": {"system": {...}, "oci": {...}, "warnings": [...]}}。
    任何一步失败抛 ValueError（调用方转错误响应）。
    """
    if not instance_id:
        raise ValueError("请先选一台待救实例（instance_id 必填）")
    # 0. 目标机地址：公网 IP 走 OCI 主 VNIC，端口按记录→默认→22 探测。
    host = target_host
    if host is None:
        if cli is None:
            raise ValueError("查不到待救实例的公网 IP：未传 OCI 客户端")
        host = resolve_target_host(cli, instance_id,
                                   compartment_id=compartment_id,
                                   region=region)
    if not host:
        raise ValueError(f"实例 {instance_id} 暂无公网 IP，无法投递启动文件")
    ports = list(target_ports) if target_ports else         resolve_target_ports(instance_id)

    # 1. 选文件：arch 参数优先，其次实例形状，没给就备两个。
    wanted = None
    if arch:
        wanted = arch_file(arch)
        if wanted is None:
            raise ValueError(f"未知架构：{arch}（可选 arm64 / amd64）")
    elif cli is not None:
        try:
            instance = cli.sdk_get_instance(instance_id, region=region) or {}
            wanted = arch_file(instance.get("shape"))
        except OCIError:
            wanted = None
        if wanted is None:
            logger.warning("实例 %s 形状识别不出架构，备两个文件",
                           instance_id)
    specs = [wanted] if wanted else list(BOOT_FILES)

    factory = ssh_client_factory or default_ssh_client_factory
    connection, connected_port = _connect_target(
        factory, host, ports, SFTP_USER, ssh_key_file)
    try:
        # 2+3. 下载并传到目标机（缺失/损坏才传，传完 sha256sum 复核）。
        ensured = ensure_files_on_target(
            local_dir=local_dir, specs=specs, downloader=downloader,
            conn=connection, host=host, port=connected_port)
        # 4. SFTP 连通 + 列出目录。
        sftp_info = check_sftp(host, connected_port, conn=connection)
        if not sftp_info.get("reachable"):
            raise ValueError(
                "SFTP 连通检查失败："
                + str(sftp_info.get("error") or "未知错误"))
        # 5. 系统层防火墙（目标机上）。
        firewall_system = check_firewall_system(
            host, connected_port, conn=connection)
    finally:
        connection.close()

    # 6. OCI 层防火墙（待救实例所在子网；cli 不给就 skipped）。
    if cli is None:
        firewall_oci = {
            "checked": False,
            "status": "skipped",
            "allowed": None,
            "security_lists": [],
            "nsgs": [],
            "fixed": False,
            "missing_rule": None,
            "warning": "未传 OCI 客户端，OCI 层防火墙未检查。",
        }
    else:
        firewall_oci = check_firewall_oci(
            cli, compartment_id, instance_id=instance_id,
            subnet_id=subnet_id, region=region,
            allow_fix=allow_firewall_fix, port=connected_port)

    warnings = []
    for layer in (firewall_system, firewall_oci):
        warning = layer.get("warning")
        if warning:
            warnings.append(warning)

    files = [{
        "name": f["name"],
        "sha256": f["sha256"],
        "size": f["size"],
        "arch": f["arch"],
    } for f in ensured["files"]]
    address = sftp_address_text(host, connected_port)
    return {
        "files": files,
        "transfer": {
            "uploaded": ensured["uploaded"],
            "skipped": ensured["skipped"],
        },
        "sftp": {
            "host": host,
            "port": connected_port,
            "user": SFTP_USER,
            "path": SFTP_REMOTE_DIR,
            "sftp_url": address,
            "address_text": address,
        },
        "firewall": {
            "system": firewall_system,
            "oci": firewall_oci,
            "warnings": warnings,
        },
    }


# 关闭 SFTP 待以后加：本次只做“一键启动”，不实现关闭入口。
# （关闭要删 /root/sftp-rescue 下的文件并收回 SSH 端口放行规则，
#  涉及删文件与改防火墙，需另立任务做两步确认。）
