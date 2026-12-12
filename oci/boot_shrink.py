#!/usr/bin/env python3
"""引导卷缩容：把实例的启动盘从大盘换成小盘（文件系统未扩容过的盘）。

背景（2026-11-24 事故）：实例的启动盘被误扩容 47GB→100GB，但盘内
文件系统仍是 ~47GB。缩容流程（用户定案）：
  1. 准备一块新的小启动盘（与实例同一可用域，等到 AVAILABLE）；
  2. 把旧大盘与新小盘都挂到一台 helper 实例上当数据盘；
  3. 在 helper 上把旧盘的文件系统复制到新盘（dd 前目标盘大小的字节，
     分区表与数据都在目标盘容量内），校验无误后从 helper 拆下两盘；
  4. 调 OCI 原生换盘接口（update-instance-source-via-boot-volume-details）
     把新盘设为实例的启动盘；成功返回后独立回读挂载关系确认新盘已
     ATTACHED，不符直接报错、不进第 ⑤ 步（v2.35.2）；
  5. 启动实例，验证公网 IP 不变、SSH 端口可达（端口按默认端口→22
     顺序探测，DD 加固过的实例用默认端口，未加固的用 22，v2.35.2）；
  6. 验证通过后删除旧启动盘（可选：再删除作为安全网的引导卷备份）。

为什么不用手动 detach + attach：从备份恢复的启动盘调 attach 会报
Conflict（2026-11-24 首尔真机验证实测），OCI 只支持用原生换盘接口
替换（见 oci/boot_swap.py 的模块 docstring）。本模块的换盘同样走
原生接口；set_boot_volume 与 swap_boot_volume 的区别是它不要求实例
当前挂着启动盘（目标实例可能是已停机且无启动盘的状态）。

地面真相（2026-12-05 .35 上只读 lsblk 实测，已核实）：
  - helper 自身启动盘 sda 46.6G（sda1 512M EFI、sda2 1G swap、
    sda3 45.1G ext4 挂载 /）；旧盘 sdb 100G（sdb1 512M、sdb2 1G、
    sdb3 45.1G ext4，未挂载）；新盘 sdc 47G（分区与旧盘完全一致，
    未挂载）。两盘分区表完全一致，源盘数据全部在前 47G 内，
    dd 前 47G 可完整复制。
  - 两盘的分区 UUID 完全相同（新盘是从 11-24 备份克隆的），所以挂载
    验证必须用设备路径（/dev/sdb3、/dev/sdc3），绝不能用 UUID 挂载
    （会歧义）。本模块全程用设备路径，不用 UUID、不用 blkid 定位。
  - 面板把这两块盘显示成 attached=false：面板的挂载关系查询只查
    boot-volume-attachment，没把“启动盘当数据盘挂载”算进去，这是
    面板显示缺口，不是真的没挂。当数据盘挂载的启动盘在 OCI 里是
    volume-attachment 记录（不是 boot-volume-attachment 记录）。
    所以 pre-check“两盘挂在 helper 上”不能靠
    list_boot_volume_attachments，必须以 helper 上 SSH 跑 lsblk、
    按磁盘大小匹配来确认（resolve_helper_devices）；拆盘也必须走
    volume-attachment detach（detach_data_volume），不能走
    boot-volume-attachment detach。
  - 容量匹配必须容忍两种单位：OCI 的 47GB 盘在 lsblk 里显示 47G，
    但 helper 自身启动盘（同样标称 47GB）显示 46.6G；匹配时按
    GiB 与十进制 GB 两种口径各放 2% 容差，并排除已挂载的盘（否则
    helper 自身的启动盘会与新盘撞大小）。

认盘核对（P0-9，v2.43.2）：只按容量 + 未挂载认盘不够——helper 上
  若恰好各有一块同容量的其他闲置盘（旧数据盘、残留恢复盘），会被
  误认为新旧启动盘，随后 dd 覆盖目标盘（不可逆）。所以第 ① 步改走
  resolve_helper_devices_verified：先在 OCI 侧查 helper 的
  volume-attachment 记录，取新旧盘 OCID 对应的 device（如
  /dev/oracleoci/oraclevdb），再在 helper 上 readlink -f 解析成
  /dev/sdX，最后用 lsblk 复核该盘确实存在、容量与 OCI 记录一致、
  且无分区已挂载；任一步对不上就拒绝执行、绝不继续 dd。调用方也
  可以显式传 source_dev/target_dev（两者必须同时传），此时仍用
  lsblk 复核容量与挂载状态，且 OCI 侧有 device 记录时必须与显式
  路径一致，否则同样拒绝。旧的 resolve_helper_devices（纯按容量）
  保留作底层工具与回归对照，不再是缩容主流程的认盘依据。

M_Bot 内跑（用户硬性要求）：本模块与 boot_swap.py 一样，在 M_Bot
进程内跑、用 M_Bot 自家的 oci.* 模块与 OCIClient（SDK 直调读操作、
CLI 子进程写操作由 OCIClient.run 封装），绝不直接调 oci 二进制或
外部命令；helper 上的命令经调用方传入的 ssh_runner（M_Bot 自家的
SSH 会话）执行；SSH 端口探测是普通 TCP 连接，不是 OCI API/CLI。

安全说明（重要）：
  - 本模块不读取、不打印、不外传 API 私钥。认证全部由 OCI CLI 自己读
    配置文件（~/oci_config，旧部署回退 ~/.oci/config）与 key_file
    完成，私钥只在本地用于请求签名。
  - 配置区在文件顶端，真实 OCID 一律用占位符，绝不写进代码。
  - 缩容是破坏性写操作（实例停机 + 系统盘替换 + 删旧盘），只在用户
    明确确认后调用；备份是安全网，验证通过前绝对不能删。
  - 复制过程绝不写源盘：源盘只读挂载（mount -o ro），dd 的 of
    永远是目标盘。

原创实现，参考 OCI CLI 公开命令编写：
  oci bv boot-volume create --boot-volume-backup-id ... --size-in-gbs ...
  oci compute instance update-instance-update-instance-source-via-boot-volume-details
              --instance-id ... --source-details-boot-volume-id ...
  oci compute volume-attachment list --instance-id ...
  oci compute volume-attachment detach --volume-attachment-id ...
              --wait-for-state SUCCEEDED （work-request 状态，
              不是 DETACHED；CLI 3.96.3 实查，2026-12-05。）
所有函数都接受一个 oci.client.OCIClient 对象作为第一个参数；
SSH 操作接受一个 ssh_run 可调用对象：run_command(cmd) ->
(exit_code, stdout, stderr)。
"""

import re
import socket
import time

from oci.boot_backup import (
    RESTORE_WAIT_INTERVAL_SECONDS,
    RESTORE_WAIT_MAX_SECONDS,
    delete_boot_volume_backup,
    get_boot_volume_backup,
)
from oci.dd_init import DD_SSH_PORT, ssh_ports_to_try
from oci.boot_swap import (
    attach_boot_volume,
    get_boot_volume_attachment,
    replace_boot_volume,
    wait_for_boot_volume_attachment,
    wait_for_instance_state,
)
from oci.instance import get_instance, start_instance, stop_instance
from oci.network import get_public_ip, wait_for_public_ip
from oci.volume import delete_boot_volume, get_boot_volume

# ================= 配置区（改这里） =================
# Default compartment OCID (placeholder). The root compartment is the tenancy OCID. 默认 compartment OCID（占位符）。根 compartment 就是 tenancy OCID。
DEFAULT_COMPARTMENT_ID = "ocid1.tenancy.oc1..xxxxxxxx"
# Per-step wait caps (seconds): native replace on a stopped instance usually takes 1-3 minutes, so 900s leaves headroom; waiting for the instance to return to its expected state, 600s; starting a stopped instance, 600s; detaching a data disk, 300s. 各步等待上限（秒）：已停机实例的原生换盘通常 1-3 分钟，900 秒留足余量；等实例回到预期状态 600 秒；开机 600 秒；拆数据盘 300 秒。
SHRINK_REPLACE_MAX_SECONDS = 900
SHRINK_STATE_MAX_SECONDS = 600
SHRINK_START_MAX_SECONDS = 600
SHRINK_DETACH_MAX_SECONDS = 300
# Poll interval (seconds) for instance state. 轮询实例状态的间隔（秒）。
SHRINK_POLL_INTERVAL_SECONDS = 10
# Max time (seconds) to wait for the instance's SSH port to answer after start, and the interval between TCP probes. 开机后等 SSH 端口响应的最长等待（秒）与每次 TCP 探测的间隔（秒）。
SSH_PORT_WAIT_MAX_SECONDS = 300
SSH_PORT_WAIT_INTERVAL_SECONDS = 5
# SSH port probe order for the post-boot check (same order as
# web/ssh.py INSTANCE_SSH_PORTS): DD_SSH_PORT first (DD / hardening script),
# then 22 (OCI default). No per-instance SSH port is stored anywhere
# (the credentials file only keeps ip/root_password/updated_at/
# instance_name), so the check probes in this order instead of assuming
# one port. 2026-12-06 ground truth: wait_for_ssh_port defaulted to
# port 22, so a DD-hardened instance (SSH on the default port) would always time
# out the 300s check even after a healthy boot (v2.35.2 fix).
# 开机后 SSH 端口探测顺序（与 web/ssh.py 的 INSTANCE_SSH_PORTS 一致）：
# 先默认端口（DD / 加固脚本改的端口），再 22（OCI 默认）。实例记录里不存
# SSH 端口（凭据库只有 ip/root 密码/时间/实例名），所以探测按这个顺序
# 逐个试，而不是假定某一个端口。2026-12-06 实测：wait_for_ssh_port
# 默认只探 22，DD 加固过的实例（SSH 在默认端口）即使正常开机也会 300 秒
# 超时（v2.35.2 修掉）。
SHRINK_SSH_PORTS = ssh_ports_to_try()
# Max time (seconds) to wait for the public IP to appear after start. 开机后等公网 IP 出现的最长等待（秒）。
SHRINK_IP_WAIT_MAX_SECONDS = 180
# Temp mount points on the helper for read-only verification mounts. helper 上只读校验挂载用的临时挂载点。
SHRINK_MOUNT_SRC = "/tmp/shrink-src"
SHRINK_MOUNT_DST = "/tmp/shrink-dst"
# Key paths that must exist on the copied root filesystem (relative to the mount point). 复制后的根文件系统上必须存在的关键路径（相对挂载点）。
SHRINK_KEY_PATHS = ("etc/passwd", "etc/fstab", "boot", "sbin/init")
# Disk-size match tolerance: OCI's "47 GB" shows as 47G on one disk and 46.6G on another in lsblk (2026-12-05 ground truth), so the GiB leg uses this relative tolerance (with a 1 GiB floor). The decimal-GB leg uses SIZE_MATCH_DECIMAL_TOLERANCE instead (see below). 磁盘容量匹配容差：OCI 的 47GB 盘在 lsblk 里一台显示 47G、一台显示 46.6G（2026-12-05 实测），GiB 口径用这个相对容差（另有 1GiB 下限）；十进制 GB 口径改用下面的 SIZE_MATCH_DECIMAL_TOLERANCE。
SIZE_MATCH_TOLERANCE = 0.02
# Decimal-GB leg tolerance: a 47 GiB disk is ~50.5 decimal GB, so the decimal leg must be nearly exact, or 47 GiB falsely matches "50" (2026-12-06 ground truth: shrink step 1 reported candidates /dev/sdb, /dev/sdc for the 50GB old disk). No 1 GiB floor here: the floor alone would pass the 0.43 GiB gap and cause the same false positive. 十进制 GB 口径容差：47GiB 盘约等于 50.5 十进制 GB，十进制口径必须接近精确匹配，否则 47GiB 会误匹配成 50GB（2026-12-06 实测：缩容第 ① 步旧盘候选报出 /dev/sdb 与 /dev/sdc 两个）。这里不设 1GiB 下限：仅下限本身就会放过 0.43GiB 的差距、造成同样的误匹配。
SIZE_MATCH_DECIMAL_TOLERANCE = 0.001
# dd block size (bytes) and disk sector size (bytes). dd 块大小（字节）与磁盘扇区大小（字节）。
DD_BLOCK_BYTES = 1024 * 1024
SECTOR_BYTES = 512
# Filesystem types considered data partitions when picking the root partition. 挑根分区时认作数据分区的文件系统类型。
DATA_FSTYPES = ("ext4", "xfs", "btrfs")
# =====================================================


class BootShrinkError(Exception):
    """缩容失败。rolled_back 表示是否已把旧盘换回（并恢复停机状态）。

    old_boot_volume_id / new_boot_volume_id 供调用方在报错消息里
    说明现场（只在对应步骤完成后才有值）；stage 说明哪一步失败
    （precheck / resolve-devices / copy:<子步骤> / detach /
    set-boot-volume / start / verify-ip / verify-ssh / rollback）。
    """

    def __init__(self, message, rolled_back=False,
                 old_boot_volume_id=None, new_boot_volume_id=None,
                 stage=None):
        super().__init__(message)
        self.rolled_back = rolled_back
        self.old_boot_volume_id = old_boot_volume_id
        self.new_boot_volume_id = new_boot_volume_id
        self.stage = stage


def _unwrap(data):
    """OCI CLI 的 get/list 响应通常包一层 {"data": ...}，这里解包。"""
    if isinstance(data, dict) and "data" in data:
        return data["data"]
    return data


def _run_ssh(ssh_run, cmd, step):
    """在 helper 上跑一条命令，返回 (stdout, stderr)。

    非零退出码时抛 BootShrinkError（stage 即子步骤名）；调用方在
    消息里只写命令摘要，不贴完整命令（命令里可能含设备路径）。
    """
    exit_code, stdout, stderr = ssh_run(cmd)
    if exit_code != 0:
        detail = (stderr or stdout or "").strip()
        raise BootShrinkError(
            f"helper 命令失败（{step}）：退出码 {exit_code}"
            + (f"，{detail[:200]}" if detail else ""),
            stage=step)
    return stdout or "", stderr or ""


def _matches_size(actual_bytes, size_gb):
    """磁盘字节数是否匹配标称 GB 数。

    OCI 的 GB 有两种口径（实测 2026-12-05：47GB 的盘 lsblk 显示
    47G，另一台同标称的盘显示 46.6G）：
    - GiB 口径（1024**3）：放 SIZE_MATCH_TOLERANCE（2%）容差，
      下限 1GiB，覆盖 46.6G 显示 47GB 的情况。
    - 十进制 GB 口径（1000**3）：只放 SIZE_MATCH_DECIMAL_TOLERANCE
      （0.1%），不设下限。47GiB 盘约等于 50.5 十进制 GB，与 50 相差
      仅 0.93%，若十进制口径也放 2% + 1GiB 下限，47GiB 会误匹配成
      50GB（2026-12-06 缩容实测：第 ① 步旧盘候选报出两个盘）。
    任一口径匹配即算匹配。
    """
    if actual_bytes is None or size_gb is None:
        return False
    try:
        size_gb = float(size_gb)
        actual = float(actual_bytes)
    except (TypeError, ValueError):
        return False
    expected_gib = size_gb * (1024 ** 3)
    if abs(actual - expected_gib) <= max(float(1024 ** 3),
                                        SIZE_MATCH_TOLERANCE * expected_gib):
        return True
    expected_decimal = size_gb * (1000 ** 3)
    if abs(actual - expected_decimal) <= (
            SIZE_MATCH_DECIMAL_TOLERANCE * expected_decimal):
        return True
    return False


def _parse_lsblk(text):
    """解析 lsblk -b -n -l -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT 输出。

    返回字典列表 {name, size_bytes, type, fstype, mountpoint}；
    lsblk 的树形前缀（├─ / └─）即使不用 -l 也可能出现，这里一并去掉。
    """
    entries = []
    for line in (text or "").splitlines():
        line = line.rstrip()
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        name = re.sub(r"^[│├└─\s]+", "", parts[0])
        try:
            size = int(parts[1])
        except ValueError:
            continue
        entries.append({
            "name": name,
            "size_bytes": size,
            "type": parts[2],
            "fstype": parts[3] if len(parts) > 3 else "",
            "mountpoint": parts[4] if len(parts) > 4 else "",
        })
    return entries


def resolve_helper_devices(ssh_run, old_size_gb, new_size_gb):
    """在 helper 上按磁盘大小找出旧盘与新盘的设备路径。

    跑 lsblk（-b 按字节，-l 列表格式），只考虑未挂载的磁盘：已挂载
    分区的盘（如 helper 自身启动盘，sda3 挂载 /）直接排除——否则
    helper 自身的 47GB 启动盘（lsblk 显示 46.6G）会与新盘撞大小。
    新旧盘容量相同时无法按大小区分，直接报错。
    返回 (source_dev, target_dev)，如 ("/dev/sdb", "/dev/sdc")。
    任一找不到或有多个候选时抛 BootShrinkError（stage=resolve-devices）。
    """
    if old_size_gb == new_size_gb:
        raise BootShrinkError(
            f"新旧盘容量相同（{old_size_gb}GB），无法按磁盘大小区分，"
            "请用不同容量的目标盘或人工指定设备路径。",
            stage="resolve-devices")
    out, _ = _run_ssh(
        ssh_run,
        "lsblk -b -n -l -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT",
        "resolve-devices")
    entries = _parse_lsblk(out)
    disks = [e for e in entries if e["type"] == "disk"]
    # A disk counts as in use when it or any of its partitions is mounted (the helper's own boot disk has a partition mounted at /). 已挂载分区的盘（helper 自身启动盘的分区挂载在 /）视为在用。
    free_disks = [
        d for d in disks
        if not any(e["mountpoint"]
                   and e["name"].startswith(d["name"])
                   for e in entries)]
    old_candidates = [d for d in free_disks
                      if _matches_size(d["size_bytes"], old_size_gb)]
    new_candidates = [d for d in free_disks
                      if _matches_size(d["size_bytes"], new_size_gb)]
    if len(old_candidates) != 1:
        found = ", ".join(
            f"/dev/{d['name']}（{d['size_bytes']} 字节）"
            for d in old_candidates) or "无"
        raise BootShrinkError(
            f"在 helper 上找不到唯一的旧盘（{old_size_gb}GB，未挂载）："
            f"候选 {found}。请确认旧盘已挂到 helper 上且未挂载。",
            stage="resolve-devices")
    if len(new_candidates) != 1:
        found = ", ".join(
            f"/dev/{d['name']}（{d['size_bytes']} 字节）"
            for d in new_candidates) or "无"
        raise BootShrinkError(
            f"在 helper 上找不到唯一的新盘（{new_size_gb}GB，未挂载）："
            f"候选 {found}。请确认新盘已挂到 helper 上且未挂载。",
            stage="resolve-devices")
    return (f"/dev/{old_candidates[0]['name']}",
            f"/dev/{new_candidates[0]['name']}")


def list_helper_volume_attachments(cli, compartment_id,
                                   availability_domain,
                                   helper_instance_id):
    """列 helper 实例上的数据盘挂载记录（volume-attachment）。

    当数据盘挂载的启动盘在 OCI 里是 volume-attachment 记录（不是
    boot-volume-attachment 记录），每条记录含 volume-id、
    lifecycle-state 与 device（如 /dev/oracleoci/oraclevdb）。
    对应命令：oci compute volume-attachment list --instance-id ...
    调用失败时原样抛异常，由调用方按自己的 stage 包装。
    """
    return _unwrap(cli.run(
        ["compute", "volume-attachment", "list",
         "--compartment-id", compartment_id,
         "--availability-domain", availability_domain,
         "--instance-id", helper_instance_id])) or []


def _attachment_device_map(cli, compartment_id, availability_domain,
                           helper_instance_id):
    """helper 上 volume-id -> device 的映射（只认 ATTACHED /
    ATTACHING 的记录）。

    值是 device 路径字符串；记录存在但没有 device 字段时值为 None
    （调用方按“有记录、无设备路径”拒绝，而不是按“没挂盘”处理）。
    """
    mapping = {}
    for att in list_helper_volume_attachments(
            cli, compartment_id, availability_domain, helper_instance_id):
        if not isinstance(att, dict):
            continue
        volume_id = att.get("volume-id")
        if not volume_id:
            continue
        if att.get("lifecycle-state") not in ("ATTACHED", "ATTACHING"):
            continue
        device = (att.get("device") or "").strip()
        if volume_id not in mapping:
            mapping[volume_id] = device or None
        elif device and not mapping[volume_id]:
            mapping[volume_id] = device
    return mapping


def _readlink_device(ssh_run, device_path, role_label):
    """在 helper 上把 OCI 的 device 路径解析成真实设备路径。

    如 /dev/oracleoci/oraclevdb -> /dev/sdb。device_path 来自 OCI
    API，先做格式校验（只允许 /dev/ 下的路径字符），防止异常值进
    shell；解析结果同样只接受 /dev/<设备名> 的形式。
    解析失败或结果不合法时抛 BootShrinkError（stage=resolve-devices）。
    """
    if not re.fullmatch(r"/dev/[A-Za-z0-9_.\-/]+", device_path or ""):
        raise BootShrinkError(
            f"OCI 挂载记录里的{role_label}设备路径不合法："
            f"{device_path!r}，无法定位磁盘，拒绝执行。",
            stage="resolve-devices")
    out, _ = _run_ssh(ssh_run, f"readlink -f {device_path}",
                      "resolve-devices")
    canonical = (out or "").strip().split()[0] if (out or "").strip() \
        else ""
    if not re.fullmatch(r"/dev/[A-Za-z0-9_.\-]+", canonical):
        raise BootShrinkError(
            f"helper 上解析{role_label}设备路径 {device_path} 失败"
            f"（得到 {canonical!r}），无法定位磁盘，拒绝执行。",
            stage="resolve-devices")
    return canonical


def _verify_disk_on_helper(entries, dev, size_gb, role_label):
    """用一张 lsblk 表复核一块盘：必须是磁盘、容量与 OCI 记录一致、
    且没有任何分区已挂载。任一项不符抛 BootShrinkError
    （stage=resolve-devices）。"""
    name = dev[len("/dev/"):]
    disk = next((e for e in entries
                 if e["type"] == "disk" and e["name"] == name), None)
    if disk is None:
        raise BootShrinkError(
            f"{role_label}设备 {dev} 在 helper 上不是一块磁盘，"
            "无法确认它是缩容目标盘，拒绝执行。",
            stage="resolve-devices")
    if not _matches_size(disk["size_bytes"], size_gb):
        raise BootShrinkError(
            f"{role_label}设备 {dev} 在 helper 上是 "
            f"{disk['size_bytes']} 字节，与 OCI 记录的 {size_gb}GB "
            "不一致，可能是别的盘，拒绝执行。",
            stage="resolve-devices")
    if any(e["mountpoint"] and e["name"].startswith(name)
           for e in entries):
        raise BootShrinkError(
            f"{role_label}设备 {dev} 在 helper 上已有分区挂载，"
            "不是闲置的数据盘，拒绝执行。",
            stage="resolve-devices")


def resolve_helper_devices_verified(cli, compartment_id,
                                    availability_domain, helper_instance_id,
                                    ssh_run, old_volume_id, new_volume_id,
                                    old_size_gb, new_size_gb,
                                    source_dev=None, target_dev=None):
    """在 helper 上核对新旧启动盘的设备路径（P0-9 认盘核对）。

    只按容量认盘会在 helper 上有同容量闲置盘时认错盘，随后 dd 会
    不可逆地覆盖错盘，所以这里做三重交叉核对：
      1. OCI 侧：查 helper 的 volume-attachment 记录，取新旧盘
         OCID 对应的 device（如 /dev/oracleoci/oraclevdb）；任一
         OCID 无挂载记录、或记录无 device 字段时直接拒绝。
      2. helper 侧：readlink -f 把 device 解析成 /dev/sdX；两盘
         解析结果必须不同。
      3. helper 侧：用一张 lsblk 表复核解析出的两块盘确实存在、
         容量与 OCI 记录一致、且无分区已挂载。
    调用方也可显式传 source_dev/target_dev（两者必须同时传）：
    此时仍做第 3 步复核，且 OCI 侧有 device 记录时必须与显式路径
    一致，否则拒绝；OCI 侧查挂载关系失败时不阻塞显式路径（调用方
    自担认盘责任）。
    任一步不符都抛 BootShrinkError（stage=resolve-devices），绝不
    返回存疑的设备路径。返回 (source_dev, target_dev)。
    """
    if old_size_gb == new_size_gb:
        raise BootShrinkError(
            f"新旧盘容量相同（{old_size_gb}GB），无法按磁盘大小区分，"
            "请用不同容量的目标盘或人工指定设备路径。",
            stage="resolve-devices")
    if (source_dev is None) != (target_dev is None):
        raise BootShrinkError(
            "显式设备路径必须同时传源盘与目标盘（source_dev 与 "
            "target_dev），只传一个无法核对。",
            stage="resolve-devices")
    explicit = source_dev is not None
    if explicit:
        for dev in (source_dev, target_dev):
            if not re.fullmatch(r"/dev/[A-Za-z0-9_.\-]+", dev or ""):
                raise BootShrinkError(
                    f"显式设备路径不合法：{dev!r}，拒绝执行。",
                    stage="resolve-devices")
        if source_dev == target_dev:
            raise BootShrinkError(
                "显式源盘与目标盘是同一设备，拒绝执行。",
                stage="resolve-devices")
    try:
        mapping = _attachment_device_map(
            cli, compartment_id, availability_domain, helper_instance_id)
        mapping_error = None
    except Exception as exc:  # noqa: BLE001 - 映射查不到时按路径分流处理
        mapping = None
        mapping_error = exc
    if not explicit:
        if mapping_error is not None:
            raise BootShrinkError(
                "查 helper 的 OCI 挂载记录失败，无法核对新旧盘是"
                f"否挂在 helper 上：{mapping_error}，拒绝执行。",
                stage="resolve-devices") from mapping_error
        old_device = mapping.get(old_volume_id)
        new_device = mapping.get(new_volume_id)
        for volume_id, device, role in (
                (old_volume_id, old_device, "旧盘"),
                (new_volume_id, new_device, "新盘")):
            if volume_id not in mapping:
                raise BootShrinkError(
                    f"OCI 侧查不到{role} …{volume_id[-4:]} 挂在 "
                    "helper 上的记录，请确认该盘已作为数据盘挂到 "
                    "helper 上，拒绝执行。",
                    stage="resolve-devices")
            if not device:
                raise BootShrinkError(
                    f"OCI 侧{role} …{volume_id[-4:]} 的挂载记录没有 "
                    "device 字段，无法定位它在 helper 上的设备，"
                    "请确认该盘以 paravirtualized 方式挂载，"
                    "拒绝执行。",
                    stage="resolve-devices")
        if old_device == new_device:
            raise BootShrinkError(
                f"OCI 侧新旧盘挂载记录指向同一设备 {old_device}，"
                "无法区分，拒绝执行。",
                stage="resolve-devices")
        source_dev = _readlink_device(ssh_run, old_device, "旧盘")
        target_dev = _readlink_device(ssh_run, new_device, "新盘")
        if source_dev == target_dev:
            raise BootShrinkError(
                f"OCI 侧新旧盘在 helper 上解析到同一设备 "
                f"{source_dev}，无法区分，拒绝执行。",
                stage="resolve-devices")
    elif mapping is not None:
        # Explicit paths: cross-check against the OCI mapping when it
        # is available; a mismatch means the caller's path is not the
        # volume it claims to be. 显式路径：OCI 映射可查时必须一致，
        # 不一致说明调用方给的路径不是它声称的那块盘。
        for volume_id, dev, role in (
                (old_volume_id, source_dev, "旧盘"),
                (new_volume_id, target_dev, "新盘")):
            mapped = mapping.get(volume_id)
            if mapped:
                canonical = _readlink_device(ssh_run, mapped, role)
                if canonical != dev:
                    raise BootShrinkError(
                        f"显式{role}设备 {dev} 与 OCI 挂载记录不一致"
                        f"（OCI 记录 {mapped} 对应 {canonical}），"
                        "拒绝执行。",
                        stage="resolve-devices")
    out, _ = _run_ssh(
        ssh_run,
        "lsblk -b -n -l -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT",
        "resolve-devices")
    entries = _parse_lsblk(out)
    _verify_disk_on_helper(entries, source_dev, old_size_gb, "旧盘")
    _verify_disk_on_helper(entries, target_dev, new_size_gb, "新盘")
    return source_dev, target_dev


def _disk_bytes(ssh_run, dev):
    """查一块盘的字节数（lsblk -b -d）。"""
    out, _ = _run_ssh(ssh_run, f"lsblk -b -n -d -o SIZE {dev}",
                      "inspect-disk")
    return int(out.strip().split()[0])


def _list_partitions(ssh_run, dev):
    """查一块盘的分区：[{name, size_bytes, fstype}]（只要 TYPE=part 的行）。"""
    out, _ = _run_ssh(
        ssh_run, f"lsblk -b -n -l -o NAME,SIZE,TYPE,FSTYPE {dev}",
        "inspect-disk")
    parts = []
    for entry in _parse_lsblk(out):
        if entry["type"] == "part":
            parts.append({
                "name": entry["name"],
                "size_bytes": entry["size_bytes"],
                "fstype": entry["fstype"],
            })
    return parts


def _sfdisk_dump(ssh_run, dev):
    """解析 sfdisk -d 的分区表。

    返回 {"label": "gpt"/"dos", "sector_size": 512,
          "partitions": [{name, start, size, type, uuid, bootable}]}，
    start/size 单位是扇区。
    """
    out, _ = _run_ssh(ssh_run, f"sfdisk -d {dev}", "inspect-disk")
    label = None
    sector_size = SECTOR_BYTES
    partitions = []
    for line in (out or "").splitlines():
        line = line.strip()
        if line.startswith("label:"):
            label = line.split(":", 1)[1].strip()
        elif line.startswith("sector-size:"):
            try:
                sector_size = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        else:
            match = re.match(
                r"^(\S+)\s*:\s*start=\s*(\d+),\s*size=\s*(\d+),\s*"
                r"type=([0-9A-Fa-f-]+)"
                r"(?:,\s*uuid=([0-9A-Fa-f-]+))?"
                r"(?:,\s*name=\"([^\"]*)\")?"
                r"(?:,\s*(bootable))?", line)
            if match:
                name, start, size, ptype, uuid, pname, bootable = \
                    match.groups()
                partitions.append({
                    "name": name,
                    "start": int(start),
                    "size": int(size),
                    "type": ptype,
                    "uuid": uuid,
                    "part_name": pname,
                    "bootable": bool(bootable),
                })
    if not partitions:
        raise BootShrinkError(
            f"无法从 {dev} 读到分区表（sfdisk -d 无分区行），"
            "请确认源盘分区表完好。",
            stage="copy:inspect")
    return {"label": label or "gpt", "sector_size": sector_size,
            "partitions": partitions}


def _fs_size_bytes(ssh_run, part_dev):
    """查 ext4 分区的文件系统字节数（dumpe2fs Block count × Block size）。

    非 ext4 或 dumpe2fs 读不到时返回 None（调用方按分区大小处理）。
    """
    exit_code, stdout, _ = ssh_run(f"dumpe2fs -h {part_dev} 2>/dev/null")
    if exit_code != 0:
        return None
    blocks = block_size = None
    for line in (stdout or "").splitlines():
        if line.startswith("Block count:"):
            try:
                blocks = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("Block size:"):
            try:
                block_size = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
    if blocks is None or block_size is None:
        return None
    return blocks * block_size


def _pick_root_partition(parts):
    """从分区列表里挑根分区：最大的 ext4/xfs/btrfs 分区；没有则取
    最大的有文件系统的分区；都没有返回 None（纯函数，方便单测）。"""
    data_parts = [p for p in parts if p["fstype"] in DATA_FSTYPES]
    if data_parts:
        return max(data_parts, key=lambda p: p["size_bytes"])
    fs_parts = [p for p in parts if p["fstype"]]
    if fs_parts:
        return max(fs_parts, key=lambda p: p["size_bytes"])
    return None


def _root_partition(ssh_run, dev):
    """找一块盘上的根分区（见 _pick_root_partition）。"""
    return _pick_root_partition(_list_partitions(ssh_run, dev))


def _mount_ro(ssh_run, dev, mountpoint):
    """只读挂载一个分区（设备路径挂载，绝不用 UUID——新旧盘分区
    UUID 完全相同，UUID 挂载会歧义，2026-12-05 实测）。"""
    _run_ssh(ssh_run, f"mkdir -p {mountpoint}", "mount")
    _run_ssh(ssh_run, f"mount -o ro {dev} {mountpoint}", "mount")


def _unmount(ssh_run, mountpoint):
    """尽力卸载（清理步骤，失败不抛异常）。"""
    try:
        exit_code, _, _ = ssh_run(f"umount {mountpoint}")
        return exit_code == 0
    except Exception:  # noqa: BLE001 - 清理失败不阻塞主流程
        return False


def _fs_stats(ssh_run, part_dev, mountpoint):
    """只读挂载一个分区，取已用字节、文件系统字节与文件数。

    返回 {"partition", "used_bytes", "fs_bytes", "file_count"}；
    挂载后一定卸载（finally）。
    """
    _mount_ro(ssh_run, part_dev, mountpoint)
    try:
        out, _ = _run_ssh(
            ssh_run,
            f"df -B1 --output=used,size {mountpoint}",
            "inspect-fs")
        lines = [line.split() for line in out.strip().splitlines()
                 if line.split()]
        if len(lines) < 2 or len(lines[1]) < 2:
            raise BootShrinkError(
                f"无法从 df 读到 {part_dev} 的已用空间。",
                stage="copy:inspect")
        used_bytes = int(lines[1][0])
        fs_bytes = int(lines[1][1])
        out, _ = _run_ssh(
            ssh_run, f"find {mountpoint} | wc -l", "inspect-fs")
        file_count = int(out.strip().split()[0])
        return {"partition": part_dev,
                "used_bytes": used_bytes,
                "fs_bytes": fs_bytes,
                "file_count": file_count}
    finally:
        _unmount(ssh_run, mountpoint)


def _dd_commands(source_dev, target_dev, nbytes, max_bytes=None):
    """生成 dd 复制命令（纯函数，方便单测）。

    nbytes 是要复制的字节数（一般是文件系统字节数或目标盘字节数），
    max_bytes 是目标端能容纳的字节数（分区字节数或整盘字节数）。
    用 bs=1M 整块复制；尾部不足 1M 时，若整块向上取整仍在 max_bytes
    内就一次 dd 复制完，否则先复制整块部分，再用 bs=512 补尾部
    （尾部必须是 512 的倍数，否则抛错——ext4 文件系统字节数是
    4096 的倍数，分区字节数是 512 的倍数，都满足）。
    返回命令字符串列表（按顺序执行）。
    """
    if nbytes <= 0:
        raise ValueError("复制字节数必须为正数")
    full_blocks = nbytes // DD_BLOCK_BYTES
    remainder = nbytes % DD_BLOCK_BYTES
    commands = []
    if full_blocks:
        commands.append(
            f"dd if={source_dev} of={target_dev} bs=1M "
            f"count={full_blocks} conv=fsync status=none")
    if remainder:
        ceil_bytes = (full_blocks + 1) * DD_BLOCK_BYTES
        if max_bytes is None or ceil_bytes <= max_bytes:
            if full_blocks:
                commands[0] = (
                    f"dd if={source_dev} of={target_dev} bs=1M "
                    f"count={full_blocks + 1} conv=fsync status=none")
            else:
                commands.append(
                    f"dd if={source_dev} of={target_dev} bs=1M "
                    f"count=1 conv=fsync status=none")
        else:
            if remainder % SECTOR_BYTES != 0:
                raise ValueError(
                    f"尾部 {remainder} 字节不是 {SECTOR_BYTES} 的倍数，"
                    "无法用 bs=512 补齐")
            skip_sectors = full_blocks * (DD_BLOCK_BYTES // SECTOR_BYTES)
            commands.append(
                f"dd if={source_dev} of={target_dev} bs=512 "
                f"skip={skip_sectors} seek={skip_sectors} "
                f"count={remainder // SECTOR_BYTES} "
                f"conv=fsync,notrunc status=none")
    if not commands:
        raise ValueError("复制字节数必须为正数")
    return commands


def _sh_single_quote(text):
    """把一段文本包成 shell 单引号（给 printf 传 sfdisk 脚本行用）。"""
    return "'" + str(text).replace("'", "'\\''") + "'"


def copy_volume_content(ssh_run, source_dev, target_dev):
    """把源盘的文件系统复制到目标盘并校验。

    源盘比目标盘大，但源盘的分区表与数据都在目标盘容量内（事故盘
    的文件系统从未扩容过）。复制方式按分区表实测决定：
      -  whole-disk：源盘最后一个分区结束位置在目标盘容量内时，
        整盘 dd 前目标盘大小的字节（分区表 + 全部数据一次复制，
        2026-12-05 .35 实测的分区布局属于这种情况）；
      -  partition-aware：最后一个分区超出目标盘时，用 sfdisk 按
        源表重建目标盘分区表（最后一个分区缩到目标盘内），再逐分区
        dd（只复制文件系统实际占用的字节数），最后 resize2fs 把
        文件系统扩到分区大小。
    随后 sync + partprobe、按需 resize2fs、fsck、只读挂载目标盘
    校验（已用空间、文件数、关键路径与源盘一致），再卸载。
    全程用设备路径挂载（新旧盘分区 UUID 相同，UUID 挂载会歧义）；
    绝不写源盘（源盘只读挂载，dd 的 of 永远是目标盘）。
    每一步失败都抛 BootShrinkError（stage=copy:<子步骤>）。
    成功返回校验证据字典 {"mode", "source_dev", "target_dev",
    "copied_bytes", "source_used_bytes", "target_used_bytes",
    "source_file_count", "target_file_count",
    "key_paths_checked", "resized_partitions",
    "target_root_partition"}。
    """
    stage = "copy:inspect"
    try:
        target_bytes = _disk_bytes(ssh_run, target_dev)
        source_bytes = _disk_bytes(ssh_run, source_dev)
        if target_bytes >= source_bytes:
            raise BootShrinkError(
                f"目标盘（{target_bytes} 字节）不小于源盘"
                f"（{source_bytes} 字节），缩容要求目标盘更小。",
                stage="copy:inspect")
        table = _sfdisk_dump(ssh_run, source_dev)
        sector_size = table["sector_size"]
        target_sectors = target_bytes // sector_size
        parts = table["partitions"]
        last = parts[-1]
        last_end = last["start"] + last["size"]
        non_last_end = max((p["start"] + p["size"] for p in parts[:-1]),
                           default=0)
        source_parts = _list_partitions(ssh_run, source_dev)
        source_root = _pick_root_partition(source_parts)
        if source_root is None:
            raise BootShrinkError(
                f"在源盘 {source_dev} 上找不到带文件系统的分区。",
                stage="copy:inspect")
        source_root_dev = source_root["name"]
        if not source_root_dev.startswith("/"):
            source_root_dev = f"/dev/{source_root_dev}"
        source_stats = _fs_stats(ssh_run, source_root_dev,
                                 SHRINK_MOUNT_SRC)
        if last_end * sector_size <= target_bytes:
            mode = "whole-disk"
            last_fs_bytes = None
        else:
            # Partition-aware: every partition except the last must fit, the last one must start inside the target, and its filesystem must fit in the shrunk partition. 分区感知：除最后一个分区外都必须在目标盘内，最后一个分区必须起于目标盘内、其文件系统必须放得进缩后的分区。
            if non_last_end * sector_size > target_bytes:
                raise BootShrinkError(
                    f"源盘分区表放不进目标盘：除最后一个分区外已有分区"
                    f"超出目标盘 {target_bytes} 字节，无法缩容。",
                    stage="copy:inspect")
            if last["start"] >= target_sectors:
                raise BootShrinkError(
                    "源盘最后一个分区起始于目标盘容量之外，无法缩容。",
                    stage="copy:inspect")
            shrunk_last_sectors = (target_sectors - last["start"]
                                   - 2048)  # 1MiB trailing reserve for the GPT backup header. 末尾留 1MiB 给 GPT 备份头。
            shrunk_last_bytes = shrunk_last_sectors * sector_size
            last_name = last["name"]
            if not last_name.startswith("/"):
                last_name = f"/dev/{last_name}"
            last_fstype = ""
            for part in source_parts:
                part_name = part["name"]
                if not part_name.startswith("/"):
                    part_name = f"/dev/{part_name}"
                if part_name == last_name:
                    last_fstype = part["fstype"]
                    break
            last_fs_bytes = None
            if last_fstype == "ext4":
                last_fs_bytes = _fs_size_bytes(ssh_run, last_name)
                if last_fs_bytes is None:
                    raise BootShrinkError(
                        f"读不到最后一个分区 {last_name} 的文件系统"
                        "大小，无法确认它放得进缩后的分区。",
                        stage="copy:inspect")
                if last_fs_bytes > shrunk_last_bytes:
                    raise BootShrinkError(
                        f"最后一个分区的文件系统（{last_fs_bytes} 字节）"
                        f"大于缩后分区（{shrunk_last_bytes} 字节），"
                        "无法缩容。",
                        stage="copy:inspect")
            elif last_fstype not in ("swap", ""):
                raise BootShrinkError(
                    f"最后一个分区是 {last_fstype or '未知类型'}，"
                    "不是 ext4/swap，无法安全缩小，请人工处理。",
                    stage="copy:inspect")
            mode = "partition-aware"

        # Step copy: whole-disk dd, or rebuild the partition table and copy partition by partition. 复制：整盘 dd，或重建分区表后逐分区 dd。
        stage = "copy:copy"
        copied_bytes = 0
        if mode == "whole-disk":
            for cmd in _dd_commands(source_dev, target_dev,
                                    target_bytes, target_bytes):
                _run_ssh(ssh_run, cmd, stage)
            copied_bytes = target_bytes
        else:
            target_label = table["label"]
            script_lines = [f"label: {target_label}"]
            if target_label == "gpt":
                script_lines.append(
                    f"last-lba: {target_sectors - 34}")
            for part in parts:
                size = part["size"]
                if part is last:
                    size = target_sectors - last["start"] - 2048
                target_name = part["name"].replace(source_dev, target_dev)
                line = (f"{target_name} : start={part['start']}, "
                        f"size={size}, type={part['type']}")
                if part.get("uuid"):
                    line += f", uuid={part['uuid']}"
                if part.get("part_name"):
                    line += f", name=\"{part['part_name']}\""
                if part.get("bootable"):
                    line += ", bootable"
                script_lines.append(line)
            printf_args = " ".join(
                _sh_single_quote(line) for line in script_lines)
            _run_ssh(ssh_run,
                     f"printf '%s\\n' {printf_args} | sfdisk {target_dev}",
                     stage)
            for part in parts:
                source_part = part["name"]
                if not source_part.startswith("/"):
                    source_part = f"/dev/{source_part}"
                target_part = source_part.replace(source_dev, target_dev)
                part_bytes = part["size"] * sector_size
                if part is last:
                    target_part_bytes = (target_sectors - last["start"]
                                         - 2048) * sector_size
                    # ext4 last partition: only copy the filesystem's real bytes (checked in the inspect step to fit the shrunk partition); swap/empty: copy up to the shrunk partition size. ext4 末分区只复制文件系统实际字节数（检查步已确认放得进缩后分区）；swap/空分区复制到缩后分区大小为止。
                    copy_bytes = part_bytes
                    if last_fs_bytes is not None:
                        copy_bytes = min(part_bytes, last_fs_bytes)
                    copy_bytes = min(copy_bytes, target_part_bytes)
                else:
                    target_part_bytes = part_bytes
                    copy_bytes = part_bytes
                for cmd in _dd_commands(source_part, target_part,
                                        copy_bytes, target_part_bytes):
                    _run_ssh(ssh_run, cmd, stage)
                copied_bytes += copy_bytes

        # Step sync + re-read the partition table. 同步并重读分区表。
        stage = "copy:sync"
        _run_ssh(ssh_run,
                 f"sync; partprobe {target_dev} || "
                 f"blockdev --rereadpt {target_dev}",
                 stage)

        # Step resize: grow any target ext4 filesystem that is smaller than its partition (partition-aware path; whole-disk copy has nothing to grow). 按需扩容：目标盘上有 ext4 分区小于其分区时 resize2fs 扩到分区大小（分区感知路径；整盘复制无此事）。
        stage = "copy:resize"
        resized = []
        target_parts = _list_partitions(ssh_run, target_dev)
        for part in target_parts:
            if part["fstype"] != "ext4":
                continue
            part_dev = part["name"]
            if not part_dev.startswith("/"):
                part_dev = f"/dev/{part_dev}"
            fs_bytes = _fs_size_bytes(ssh_run, part_dev)
            if fs_bytes is not None and part["size_bytes"] > fs_bytes:
                _run_ssh(ssh_run, f"resize2fs {part_dev}", stage)
                resized.append(part_dev)

        # Step fsck: read-only check on the target root partition. 文件系统检查：目标盘根分区只读检查。
        stage = "copy:fsck"
        target_root = _root_partition(ssh_run, target_dev)
        if target_root is None:
            raise BootShrinkError(
                f"在目标盘 {target_dev} 上找不到带文件系统的分区，"
                "复制可能失败。",
                stage="copy:fsck")
        target_root_dev = target_root["name"]
        if not target_root_dev.startswith("/"):
            target_root_dev = f"/dev/{target_root_dev}"
        if target_root["fstype"] == "xfs":
            _run_ssh(ssh_run, f"xfs_repair -n {target_root_dev}", stage)
        else:
            _run_ssh(ssh_run, f"fsck -n {target_root_dev}", stage)

        # Step verify: read-only mount the target root partition and compare used bytes, file count and key paths with the source. 校验：只读挂载目标盘根分区，与源盘比已用空间、文件数与关键路径。
        stage = "copy:verify"
        target_stats = _fs_stats(ssh_run, target_root_dev,
                                 SHRINK_MOUNT_DST)
        _mount_ro(ssh_run, target_root_dev, SHRINK_MOUNT_DST)
        try:
            if target_stats["used_bytes"] != source_stats["used_bytes"]:
                raise BootShrinkError(
                    f"校验失败：目标盘已用空间 "
                    f"{target_stats['used_bytes']} 字节与源盘 "
                    f"{source_stats['used_bytes']} 字节不一致。",
                    stage="copy:verify")
            if target_stats["file_count"] != source_stats["file_count"]:
                raise BootShrinkError(
                    f"校验失败：目标盘文件数 "
                    f"{target_stats['file_count']} 与源盘 "
                    f"{source_stats['file_count']} 不一致。",
                    stage="copy:verify")
            missing = []
            for key_path in SHRINK_KEY_PATHS:
                exit_code, _, _ = ssh_run(
                    f"test -e {SHRINK_MOUNT_DST}/{key_path}")
                if exit_code != 0:
                    missing.append(key_path)
            if missing:
                raise BootShrinkError(
                    f"校验失败：目标盘缺少关键路径："
                    f"{', '.join(missing)}。",
                    stage="copy:verify")
        finally:
            _unmount(ssh_run, SHRINK_MOUNT_DST)
    except BootShrinkError as exc:
        # Normalise the stage so every failure inside the copy reports copy:<sub-step>. 归一化 stage：复制内的失败一律报 copy:<子步骤>。
        if not (exc.stage or "").startswith("copy:"):
            exc.stage = f"copy:{exc.stage or 'failed'}"
        raise
    except (ValueError, TypeError) as exc:
        raise BootShrinkError(f"复制失败（{stage}）：{exc}",
                              stage=stage) from exc
    return {"mode": mode,
            "source_dev": source_dev,
            "target_dev": target_dev,
            "copied_bytes": copied_bytes,
            "source_used_bytes": source_stats["used_bytes"],
            "target_used_bytes": target_stats["used_bytes"],
            "source_file_count": source_stats["file_count"],
            "target_file_count": target_stats["file_count"],
            "key_paths_checked": list(SHRINK_KEY_PATHS),
            "resized_partitions": resized,
            "target_root_partition": target_root_dev}


def set_boot_volume(cli, instance_id, new_boot_volume_id,
                    compartment_id=None, expected_state="STOPPED",
                    old_boot_volume_id=None):
    """用 OCI 原生换盘接口把指定盘设为实例的启动盘。

    OCI 原生换盘（update-instance）要求实例当前已挂着一块启动盘，
    否则报 InvalidParameter "does not have a boot volume
    attachment"（2026-12-05 实测：事故后停机且无启动盘的 .66，
    换盘直接报这个错）。所以实例当前无启动盘时，先把旧盘（原启动
    盘，可直接 attach；从备份恢复的新盘不能走 attach，会报
    Conflict）挂回去、等 ATTACHED，再走原生换盘换成新盘。没传
    old_boot_volume_id 又无现挂启动盘时直接报明错，不让 OCI 的
    晦涩报错漏出去。
    换盘后轮询挂载关系确认新盘已 ATTACHED，再等实例回到预期状态。
    失败抛 BootShrinkError（stage=set-boot-volume / wait-attachment /
    wait-state）。
    返回挂载记录字典。
    """
    if compartment_id is None:
        detail = _unwrap(get_instance(cli, instance_id)) or {}
        compartment_id = detail.get("compartment-id")
        if not compartment_id:
            raise BootShrinkError(
                "无法获取实例的 compartment，无法设置启动盘。",
                stage="set-boot-volume",
                new_boot_volume_id=new_boot_volume_id)
    current = get_boot_volume_attachment(cli, compartment_id, instance_id)
    if current is None:
        if not old_boot_volume_id:
            raise BootShrinkError(
                "实例当前没有挂启动盘，OCI 原生换盘要求先挂一块启动盘，"
                "但未提供旧启动盘 ID（old_boot_volume_id），无法换盘。",
                stage="set-boot-volume",
                new_boot_volume_id=new_boot_volume_id)
        try:
            attach_boot_volume(cli, old_boot_volume_id, instance_id)
            wait_for_boot_volume_attachment(
                cli, compartment_id, instance_id, old_boot_volume_id,
                SHRINK_REPLACE_MAX_SECONDS)
        except Exception as exc:  # noqa: BLE001 - 换盘失败要报告现场
            raise BootShrinkError(
                f"先挂回旧启动盘失败：{exc}",
                stage="set-boot-volume",
                new_boot_volume_id=new_boot_volume_id,
                old_boot_volume_id=old_boot_volume_id) from exc
    try:
        replace_boot_volume(cli, instance_id, new_boot_volume_id)
    except Exception as exc:  # noqa: BLE001 - 换盘失败要报告现场
        raise BootShrinkError(
            f"设置启动盘失败：{exc}",
            stage="set-boot-volume",
            new_boot_volume_id=new_boot_volume_id) from exc
    try:
        attachment = wait_for_boot_volume_attachment(
            cli, compartment_id, instance_id, new_boot_volume_id,
            SHRINK_REPLACE_MAX_SECONDS)
    except TimeoutError as exc:
        raise BootShrinkError(
            f"新启动盘 {SHRINK_REPLACE_MAX_SECONDS} 秒未挂上实例，"
            "请在控制台检查。",
            stage="wait-attachment",
            new_boot_volume_id=new_boot_volume_id) from exc
    try:
        wait_for_instance_state(cli, instance_id, expected_state,
                                SHRINK_STATE_MAX_SECONDS)
    except TimeoutError as exc:
        raise BootShrinkError(
            f"新启动盘已挂上，但实例 {SHRINK_STATE_MAX_SECONDS} 秒未回到"
            f"{expected_state} 状态，请在控制台检查。",
            stage="wait-state",
            new_boot_volume_id=new_boot_volume_id) from exc
    return attachment


def _verify_boot_volume_attached(cli, compartment_id, instance_id,
                                 expected_volume_id):
    """换盘后独立回读：确认实例当前挂的启动盘就是 expected_volume_id。

    set_boot_volume 内部已轮询过一次，但 2026-12-06 第 5 次缩容实测
    表明“换盘调用成功返回”不等于“OCI 里真的换了”（面板日志称第 ④
    步成功，事后 OCI 实查旧盘仍挂着、新盘未挂接），所以第 ④ 步成功
    返回后必须再独立读一次挂载关系确认；不符直接报错、不进第 ⑤ 步。
    回读本身失败（API 异常）也按换盘未生效处理：无法确认新盘已挂上。
    失败抛 BootShrinkError（stage=set-boot-volume）；通过返回挂载记录。
    """
    try:
        current = get_boot_volume_attachment(cli, compartment_id,
                                             instance_id)
    except Exception as exc:  # noqa: BLE001 - 回读失败按换盘未生效报告
        raise BootShrinkError(
            "换盘未生效：换盘后回读启动盘挂载关系失败"
            f"（{exc}），无法确认新盘已挂上，无法进入第 ⑤ 步"
            "开机验证；请在控制台检查。",
            stage="set-boot-volume",
            new_boot_volume_id=expected_volume_id) from exc
    attached_id = (current or {}).get("boot-volume-id")
    if attached_id != expected_volume_id:
        if attached_id:
            detail = f"当前启动盘仍是 {attached_id}"
        else:
            detail = "实例当前没有挂启动盘"
        raise BootShrinkError(
            f"换盘未生效：{detail}（期望新盘 {expected_volume_id}），"
            "无法进入第 ⑤ 步开机验证；请在控制台检查。",
            stage="set-boot-volume",
            new_boot_volume_id=expected_volume_id)
    if (current or {}).get("lifecycle-state") != "ATTACHED":
        raise BootShrinkError(
            f"换盘未生效：新盘 {expected_volume_id} 已挂上但状态是"
            f"{(current or {}).get('lifecycle-state') or '未知'}"
            "（不是 ATTACHED），无法进入第 ⑤ 步开机验证；"
            "请在控制台检查。",
            stage="set-boot-volume",
            new_boot_volume_id=expected_volume_id)
    return current


def create_boot_volume_from_backup_with_size(cli, compartment_id, backup_id,
                                             size_gb, display_name,
                                             availability_domain):
    """从备份创建一个指定大小的启动卷（等到 AVAILABLE），返回卷字典。

    对应命令：oci bv boot-volume create --boot-volume-backup-id ...
              --size-in-gbs ... --wait-for-state AVAILABLE
    （--size-in-gbs 经 .160 的 OCI CLI 3.96.3 --help 核实存在，
    2026-12-05。）
    注意：OCI 要求新盘容量不小于备份容量——从 100GB 备份建不出
    47GB 的盘；缩容主流程因此不用这个函数，而是先建一块空小盘
    再 dd 复制（见模块 docstring）。本函数供“小盘尚不存在、且备份
    本身就比目标盘小”的场景用，容量小于备份时直接拒绝。
    """
    try:
        size = int(size_gb)
    except (TypeError, ValueError):
        raise ValueError(f"size_gb 必须是正整数，收到 {size_gb!r}")
    if size <= 0:
        raise ValueError(f"size_gb 必须是正整数，收到 {size_gb!r}")
    backup = get_boot_volume_backup(cli, backup_id) or {}
    backup_size = backup.get("size-in-gbs") or 0
    if backup_size and size < backup_size:
        raise ValueError(
            f"新盘容量（{size}GB）小于备份容量（{backup_size}GB），"
            "OCI 不允许从备份创建更小的启动卷；缩容请走 dd 复制流程。")
    created = _unwrap(cli.run(
        ["bv", "boot-volume", "create",
         "--availability-domain", availability_domain,
         "--compartment-id", compartment_id,
         "--boot-volume-backup-id", backup_id,
         "--size-in-gbs", str(size),
         "--display-name", display_name,
         "--wait-for-state", "AVAILABLE",
         "--max-wait-seconds", str(RESTORE_WAIT_MAX_SECONDS),
         "--wait-interval-seconds",
         str(RESTORE_WAIT_INTERVAL_SECONDS)])) or {}
    volume_id = created.get("id")
    if not volume_id:
        raise ValueError("从备份创建启动卷后未返回 OCID，创建中止。")
    return created


def detach_data_volume(cli, compartment_id, availability_domain,
                       instance_id, volume_id):
    """把一块当数据盘挂在实例上的启动盘拆下来（等到拆卸完成）。

    当数据盘挂载的启动盘在 OCI 里是 volume-attachment 记录（不是
    boot-volume-attachment 记录），所以先按实例列 volume-attachment
    找到挂载记录，再 detach。对应命令：
      oci compute volume-attachment list --compartment-id ...
          --availability-domain ... --instance-id ...
      oci compute volume-attachment detach --volume-attachment-id ...
          --wait-for-state SUCCEEDED --force
    注意：detach 的 --wait-for-state 是 work-request 状态
    （ACCEPTED/IN_PROGRESS/FAILED/SUCCEEDED），不是 DETACHED；
    --force 必加（不加时 OCI CLI 会交互确认，非交互下直接 Abort，
    同 boot_swap.py 的 detach 教训）。
    找不到挂载记录或拆卸调用失败时抛 BootShrinkError（stage=detach）。
    """
    try:
        attachments = list_helper_volume_attachments(
            cli, compartment_id, availability_domain, instance_id)
    except Exception as exc:  # noqa: BLE001 - 查不到挂载关系按拆盘失败报告
        raise BootShrinkError(
            f"查 helper 上启动盘 …{volume_id[-4:]} 的数据盘挂载记录"
            f"失败：{exc}",
            stage="detach") from exc
    attachment_id = None
    for att in attachments:
        if (att.get("volume-id") == volume_id
                and att.get("lifecycle-state") in ("ATTACHED",
                                                   "ATTACHING")):
            attachment_id = att.get("id")
            break
    if not attachment_id:
        raise BootShrinkError(
            f"在实例上找不到启动盘 …{volume_id[-4:]} 的数据盘挂载记录，"
            "无法拆盘（可能已被拆下或根本没挂上）。",
            stage="detach")
    try:
        cli.run(["compute", "volume-attachment", "detach",
                 "--volume-attachment-id", attachment_id,
                 "--wait-for-state", "SUCCEEDED",
                 "--max-wait-seconds", str(SHRINK_DETACH_MAX_SECONDS),
                 "--wait-interval-seconds",
                 str(RESTORE_WAIT_INTERVAL_SECONDS),
                 "--force"])
    except Exception as exc:  # noqa: BLE001 - 拆盘失败按 stage=detach 报告
        raise BootShrinkError(
            f"从 helper 拆下启动盘 …{volume_id[-4:]} 失败：{exc}",
            stage="detach") from exc


def wait_for_ssh_port(host, port=None,
                      timeout_seconds=None, interval_seconds=None):
    """等主机的 SSH 端口 TCP 可连通（开机验证用）。

    port：实例记录里存的 SSH 端口（调用方知道时传）。探测顺序
    统一口径（P1）：记录端口 → DD_SSH_PORT → 22（ssh_ports_to_try），
    任一端口通即返回 True；不传记录端口时就是默认顺序。DD 加固
    过的实例用默认端口、未加固的用 22，顺序探测同时覆盖。
    成功返回 True；超时抛 BootShrinkError（stage=verify-ssh）。
    这是普通 TCP 连接探测，不是 OCI API/CLI。连上后须读到 SSH
    banner（"SSH-" 开头）才算成功：回退端口上若是非 SSH 服务
    在监听，TCP 通也不能放行后续删旧盘/备份（审查修复）。
    """
    ports = ssh_ports_to_try(port)
    timeout = (SSH_PORT_WAIT_MAX_SECONDS if timeout_seconds is None
               else timeout_seconds)
    interval = (SSH_PORT_WAIT_INTERVAL_SECONDS if interval_seconds is None
                else interval_seconds)
    deadline = time.monotonic() + timeout
    last_exc = None
    while True:
        for probe_port in ports:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            port_deadline = min(deadline, time.monotonic() + 10)
            try:
                sock = socket.create_connection(
                    (host, probe_port), timeout=min(5, remaining))
                try:
                    # RFC 4253 允许标识行前有前置行，且标识可能
                    # 分片到达：累积读行（总字节/行数有界），任一
                    # 行以 SSH- 开头才算 SSH 服务（审查修复）。
                    buf = b""
                    banner = b""
                    total_read = 0
                    for _ in range(200):
                        while b"\n" not in buf and len(buf) <= 1024:
                            # 单次 recv 超时受总 deadline 约束，
                            # 慢速滴字节也不能拖过 timeout。
                            remaining = min(
                                deadline, port_deadline) \
                                - time.monotonic()
                            if remaining <= 0:
                                break
                            sock.settimeout(min(5, remaining))
                            chunk = sock.recv(256)
                            if not chunk:
                                break
                            total_read += len(chunk)
                            if total_read > 8192:
                                break
                            buf += chunk
                        line, sep, buf = buf.partition(b"\n")
                        banner = line.strip()
                        # 只认完整标识行：SSH-<协议版本>-<软件>
                        # 且以换行结尾；截断的 SSH- 后断开不算。
                        if sep and len(banner) <= 255 and re.fullmatch(
                                rb"SSH-(?:1\.99|2\.0)-"
                                rb"[\x21-\x7e]+(?: [\x20-\x7e]*)?",
                                banner):
                            return True
                        if not sep:
                            break
                finally:
                    sock.close()
                last_exc = OSError(
                    f"{host}:{probe_port} 不是 SSH 服务"
                    f"（banner={banner!r:.60}）")
            except OSError as exc:  # noqa: BLE001 - 端口未开就继续等
                last_exc = exc
        if time.monotonic() >= deadline:
            port_text = "/".join(str(p) for p in ports)
            raise BootShrinkError(
                f"实例开机后 {timeout} 秒内 SSH 端口 {host}:{port_text} "
                f"仍未响应（{last_exc}），请在控制台检查。",
                stage="verify-ssh")
        time.sleep(min(interval,
                       max(0, deadline - time.monotonic())))


def _attempt_rollback(cli, compartment_id, instance_id,
                      old_volume_id, new_volume_id):
    """换盘/开机失败后尽力把旧盘换回去，并恢复停机状态。

    步骤：实例当前无启动盘时直接 attach 旧盘（OCI 原生换盘要求先
    有一块启动盘挂着，无盘时 replace 同样报 InvalidParameter，
    2026-12-05 实测）；已挂着新盘时用原生换盘接口换回旧盘 →
    轮询挂载关系确认旧盘已 ATTACHED → 若实例在运行则停机 →
    确认实例 STOPPED。任一步失败返回 False，绝不抛异常（调用方按
    False 报告“回滚失败，请手动处理”）。旧盘换回且实例 STOPPED
    时返回 True。
    """
    try:
        current = get_boot_volume_attachment(cli, compartment_id,
                                             instance_id)
        if current is None:
            attach_boot_volume(cli, old_volume_id, instance_id)
        elif current.get("boot-volume-id") != old_volume_id:
            replace_boot_volume(cli, instance_id, old_volume_id)
        wait_for_boot_volume_attachment(cli, compartment_id, instance_id,
                                        old_volume_id,
                                        SHRINK_REPLACE_MAX_SECONDS)
        state = wait_for_instance_state(cli, instance_id,
                                        {"RUNNING", "STOPPED"},
                                        SHRINK_STATE_MAX_SECONDS)
        if state == "RUNNING":
            stop_instance(cli, instance_id)
            wait_for_instance_state(cli, instance_id, "STOPPED",
                                    SHRINK_STATE_MAX_SECONDS)
        return True
    except Exception:  # noqa: BLE001 - 回滚失败只报告，不掩盖原始异常
        return False


def shrink_boot_volume(cli, compartment_id, instance_id, new_boot_volume_id,
                       old_boot_volume_id, backup_id, helper_instance_id,
                       ssh_runner, target_size_gb, on_step=None,
                       delete_old_volume=True, delete_backup=False,
                       expected_public_ip=None, ssh_port=None,
                       source_dev=None, target_dev=None):
    """把实例的启动盘从旧大盘缩到新小盘（完整流程，见模块 docstring）。

    on_step：可选回调，每步开始时调 on_step(中文进度文本)。
    ssh_runner：helper 实例的 SSH 执行器，run_command(cmd) ->
    (exit_code, stdout, stderr)；实例本身的 SSH 不在这里用（开机
    验证只做 TCP 端口探测，服务级检查由调用方在之后做）。
    expected_public_ip：传了则开机后校验公网 IP 与之相同；不传则
    开机后取到 IP 返回，由调用方核对。
    ssh_port：第 ⑤ 步 SSH 探测的记录端口（实例记录里存的端口，
    调用方知道时传）；探测顺序统一口径：记录端口 → DD_SSH_PORT
    → 22（ssh_ports_to_try），不传时走默认顺序。
    source_dev / target_dev：调用方已知 helper 上新旧盘设备路径时
    可显式传入（两者必须同时传）；此时第 ① 步仍用 lsblk 复核容量
    与挂载状态，且 OCI 侧有 device 记录时必须与显式路径一致，否
    则拒绝。不传时第 ① 步按 OCI 挂载记录的 device 映射核对认盘
    （见 resolve_helper_devices_verified），映射对不上绝不继续 dd。
    delete_backup=True 时，在开机验证通过、且旧盘已删（或已尝试删）
    之后才删备份（备份是安全网，验证没通过之前绝对不能删）；删备份
    失败只警告，不影响缩容成功。旧盘删除步骤没跑（delete_old_volume
    =False）时备份也不删（顺序锚点未到，留给人工处理）。
    成功返回 {"old_boot_volume_id", "new_boot_volume_id",
              "rolled_back": False, "old_volume_deleted": bool,
              "backup_deleted": bool, "public_ip": str,
              "target_size_gb": int}。
    失败抛 BootShrinkError（换盘/开机失败时 rolled_back 说明旧盘
    是否已换回；复制失败时实例未做任何改动，消息里会写明）或
    ValueError（前置校验不通过）。
    """
    def step(text):
        if on_step is not None:
            on_step(text)

    # Pre-check 1: the instance must be STOPPED. 前置校验 1：实例必须已停机。
    detail = _unwrap(get_instance(cli, instance_id)) or {}
    state = detail.get("lifecycle-state")
    if state != "STOPPED":
        raise ValueError(
            f"实例当前状态是 {state or '未知'}，只有已停止的实例才能"
            "缩容启动盘（请先停机）。")
    ad = detail.get("availability-domain")
    # Pre-check 2: the backup must be AVAILABLE (the safety net). 前置校验 2：备份必须 AVAILABLE（安全网）。
    backup = get_boot_volume_backup(cli, backup_id)
    if backup.get("lifecycle-state") != "AVAILABLE":
        backup_state = backup.get("lifecycle-state") or "未知"
        raise ValueError(
            f"备份「{backup.get('display-name') or backup_id}」当前状态是 "
            f"{backup_state}，只有 AVAILABLE 状态的备份才能做安全网。")
    # Pre-check 3: both volumes exist, and the new size equals the target size and is smaller than the old size. 前置校验 3：新旧盘都存在，新盘容量等于目标容量且小于旧盘。
    try:
        target_size_gb = int(target_size_gb)
    except (TypeError, ValueError):
        raise ValueError(
            f"target_size_gb 必须是正整数，收到 {target_size_gb!r}")
    if target_size_gb <= 0:
        raise ValueError(
            f"target_size_gb 必须是正整数，收到 {target_size_gb!r}")
    old_volume = get_boot_volume(cli, old_boot_volume_id) or {}
    new_volume = get_boot_volume(cli, new_boot_volume_id) or {}
    old_size = old_volume.get("size-in-gbs")
    new_size = new_volume.get("size-in-gbs")
    if old_size is None or new_size is None:
        raise ValueError("查不到新旧启动盘的容量，无法校验缩容目标。")
    if new_size != target_size_gb:
        raise ValueError(
            f"新盘容量是 {new_size}GB，与目标容量 {target_size_gb}GB"
            "不一致。")
    if new_size >= old_size:
        raise ValueError(
            f"新盘（{new_size}GB）不小于旧盘（{old_size}GB），"
            "缩容要求新盘更小。")
    # Pre-check 4: the helper instance must exist and have an availability domain (needed for the volume-attachment list at detach time). 前置校验 4：helper 实例存在且有可用域（拆盘时查 volume-attachment 要用）。
    helper_detail = _unwrap(get_instance(cli, helper_instance_id)) or {}
    helper_ad = helper_detail.get("availability-domain")
    if not helper_ad:
        raise ValueError("查不到 helper 实例的可用域，无法缩容。")
    public_ip_before = expected_public_ip
    if public_ip_before is None:
        try:
            public_ip_before = get_public_ip(cli, instance_id,
                                             compartment_id)
        except Exception:  # noqa: BLE001 - 停机实例可能查不到 IP，不阻塞
            public_ip_before = None

    # Step 1: resolve the two disks on the helper via the OCI volume-attachment device mapping (OCID -> device -> /dev/sdX), cross-checked against lsblk size and mount state; then check the source filesystem's used space fits the target disk. The lsblk match alone is NOT the proof that both volumes are attached to the helper (a same-size idle disk would match too, see P0-9): the proof is the OCI attachment record for each volume OCID. list_boot_volume_attachments must not be used here (a boot volume attached as a data disk has no boot-volume-attachment record; the panel shows attached=false for the same reason). 第 1 步：按 OCI 挂载记录的 device 映射核对 helper 上两盘（OCID → device → /dev/sdX），再用 lsblk 复核容量与挂载状态，并检查源文件系统已用空间放得进目标盘。单靠 lsblk 容量匹配不能证明“两盘挂在 helper 上”（同容量的闲置盘也会匹配，见 P0-9），证明是每块盘 OCID 对应的 OCI 挂载记录；不能用 list_boot_volume_attachments——当数据盘挂的启动盘没有 boot-volume-attachment 记录，面板也因此显示 attached=false。
    step("① 按 OCI 挂载记录核对 helper 磁盘并检查已用空间…")
    source_dev, target_dev = resolve_helper_devices_verified(
        cli, compartment_id, helper_ad, helper_instance_id, ssh_runner,
        old_boot_volume_id, new_boot_volume_id, old_size, new_size,
        source_dev=source_dev, target_dev=target_dev)
    target_bytes = _disk_bytes(ssh_runner, target_dev)
    source_root = _root_partition(ssh_runner, source_dev)
    if source_root is None:
        raise BootShrinkError(
            f"在源盘 {source_dev} 上找不到带文件系统的分区。",
            stage="precheck")
    source_root_dev = source_root["name"]
    if not source_root_dev.startswith("/"):
        source_root_dev = f"/dev/{source_root_dev}"
    source_stats = _fs_stats(ssh_runner, source_root_dev,
                             SHRINK_MOUNT_SRC)
    if source_stats["used_bytes"] > target_bytes:
        raise BootShrinkError(
            f"源文件系统已用 {source_stats['used_bytes']} 字节，"
            f"大于目标盘 {target_bytes} 字节，放不下，无法缩容。",
            stage="precheck",
            old_boot_volume_id=old_boot_volume_id,
            new_boot_volume_id=new_boot_volume_id)
    if source_stats["fs_bytes"] > target_bytes:
        raise BootShrinkError(
            f"源文件系统本身（{source_stats['fs_bytes']} 字节）大于"
            f"目标盘（{target_bytes} 字节），无法缩容。",
            stage="precheck",
            old_boot_volume_id=old_boot_volume_id,
            new_boot_volume_id=new_boot_volume_id)

    # Step 2: copy the filesystem to the new disk and verify. 第 2 步：复制启动盘内容到新盘并校验。
    step("② 复制启动盘内容到新盘并校验…")
    try:
        copy_evidence = copy_volume_content(ssh_runner, source_dev,
                                            target_dev)
    except BootShrinkError as exc:
        # The copy failed before anything on the instance changed: the instance is still STOPPED with no boot volume swapped, so there is nothing to roll back — say so in the message. 复制失败时实例未做任何改动（仍停机、未换盘），无需回滚，在消息里写明。
        raise BootShrinkError(
            f"{exc}实例未做任何改动（仍停机、未换盘），无需回滚。",
            rolled_back=False,
            old_boot_volume_id=old_boot_volume_id,
            new_boot_volume_id=new_boot_volume_id,
            stage=exc.stage) from exc

    # Step 3: detach both disks from the helper (volume-attachment detach, not boot-volume-attachment detach — these are data disks). 第 3 步：从 helper 拆下旧盘与新盘（volume-attachment detach，不是 boot-volume-attachment detach——这两块是数据盘）。
    step("③ 从 helper 拆下旧盘与新盘…")
    try:
        detach_data_volume(cli, compartment_id, helper_ad,
                           helper_instance_id, old_boot_volume_id)
        detach_data_volume(cli, compartment_id, helper_ad,
                           helper_instance_id, new_boot_volume_id)
    except BootShrinkError as exc:
        exc.old_boot_volume_id = old_boot_volume_id
        exc.new_boot_volume_id = new_boot_volume_id
        raise

    # Step 4: set the new disk as the instance's boot volume via the native replace API. 第 4 步：OCI 原生换盘接口把新盘设为实例启动盘。实例当前无启动盘时（如事故后的 .66），set_boot_volume 会先把旧盘挂回去再换盘（OCI 换盘要求先挂一块启动盘）。
    step("④ 设置新盘为实例启动盘（OCI 原生换盘）…")
    try:
        set_boot_volume(cli, instance_id, new_boot_volume_id,
                        compartment_id=compartment_id,
                        old_boot_volume_id=old_boot_volume_id)
        # 独立回读校验（v2.35.2）：set_boot_volume 成功返回不等于
        # OCI 里真的换了——2026-12-06 第 5 次缩容面板日志称第 ④ 步
        # 成功，事后 OCI 实查旧盘仍挂着。不符直接报错、不进第 ⑤ 步。
        _verify_boot_volume_attached(cli, compartment_id, instance_id,
                                     new_boot_volume_id)
    except BootShrinkError as exc:
        rolled_back = _attempt_rollback(cli, compartment_id, instance_id,
                                        old_boot_volume_id,
                                        new_boot_volume_id)
        exc.rolled_back = rolled_back
        exc.old_boot_volume_id = old_boot_volume_id
        exc.new_boot_volume_id = new_boot_volume_id
        raise

    # Step 5: start the instance, wait for RUNNING, verify the public IP is unchanged and the SSH port answers. 第 5 步：启动实例，验证公网 IP 不变、SSH 端口可达。
    step("⑤ 启动实例并验证（公网 IP、SSH 端口）…")
    try:
        start_instance(cli, instance_id)
        wait_for_instance_state(cli, instance_id, "RUNNING",
                                SHRINK_START_MAX_SECONDS)
        public_ip = wait_for_public_ip(
            cli, instance_id, timeout_seconds=SHRINK_IP_WAIT_MAX_SECONDS,
            interval_seconds=SHRINK_POLL_INTERVAL_SECONDS)
        if public_ip is None:
            raise BootShrinkError(
                "实例已 RUNNING，但等不到公网 IP，请在控制台检查。",
                stage="verify-ip")
        if (public_ip_before is not None
                and public_ip != public_ip_before):
            raise BootShrinkError(
                f"实例公网 IP 变了：开机前 {public_ip_before}，"
                f"开机后 {public_ip}，请在控制台检查。",
                stage="verify-ip")
        wait_for_ssh_port(public_ip, port=ssh_port)
    except BootShrinkError as exc:
        rolled_back = _attempt_rollback(cli, compartment_id, instance_id,
                                        old_boot_volume_id,
                                        new_boot_volume_id)
        exc.rolled_back = rolled_back
        exc.old_boot_volume_id = old_boot_volume_id
        exc.new_boot_volume_id = new_boot_volume_id
        raise

    # Step 6: after a successful start and verification, delete the old boot volume (a delete failure only warns). 第 6 步：开机验证通过后删除旧启动盘（删失败只警告）。
    old_volume_deleted = False
    if delete_old_volume:
        step("⑥ 正在删除旧启动盘…")
        old_volume_deleted = True
        try:
            delete_boot_volume(cli, old_boot_volume_id)
        except Exception:  # noqa: BLE001 - 删盘失败只警告，不影响缩容结果
            old_volume_deleted = False

    # Step 7: only after the boot verification passed AND the old volume was deleted (or its delete was attempted), delete the backup safety net (a delete failure only warns). 第 7 步：开机验证通过、且旧盘已删（或已尝试删）之后，才删引导卷备份（删失败只警告）。
    backup_deleted = False
    if delete_backup and delete_old_volume:
        step("⑦ 正在删除引导卷备份…")
        backup_deleted = True
        try:
            delete_boot_volume_backup(cli, backup_id)
        except Exception:  # noqa: BLE001 - 删备份失败只警告，不影响缩容结果
            backup_deleted = False

    return {"old_boot_volume_id": old_boot_volume_id,
            "new_boot_volume_id": new_boot_volume_id,
            "rolled_back": False,
            "old_volume_deleted": old_volume_deleted,
            "backup_deleted": backup_deleted,
            "public_ip": public_ip,
            "target_size_gb": target_size_gb}
