#!/usr/bin/env python3
"""boot_shrink.py 的单元测试（mock OCIClient 与 SSH，不碰真实 API）。

运行：python3 -m unittest tests.test_boot_shrink -v

注意：缩容是破坏性写操作，测试只 mock 命令构造检查，
绝不对真实 API 执行，也绝不跑真实 dd。

地面真相（2026-12-05 .35 上只读 lsblk 实测，测试数据按此构造）：
  - sda 46.6G：helper 自身启动盘（sda3 45.1G ext4 挂载 /）；
  - sdb 100G：旧盘（sdb3 45.1G ext4，未挂载）；
  - sdc 47G：新盘（分区与旧盘完全一致，未挂载）；
  - 两盘分区 UUID 完全相同，挂载验证必须用设备路径，绝不能用 UUID。
"""

import os
import socket
import sys
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.dd_init import DD_SSH_PORT
from oci.boot_shrink import (
    SHRINK_SSH_PORTS,
    BootShrinkError,
    _dd_commands,
    _matches_size,
    _pick_root_partition,
    _verify_boot_volume_attached,
    copy_volume_content,
    create_boot_volume_from_backup_with_size,
    detach_data_volume,
    resolve_helper_devices,
    resolve_helper_devices_verified,
    set_boot_volume,
    shrink_boot_volume,
    wait_for_ssh_port,
)
from oci.client import OCIError, _validate_cli_args

# Placeholders (no real OCID in tests). 占位符（测试里不出现真实 OCID）。
FAKE_COMPARTMENT = "ocid1.tenancy.oc1..xxxxxxxx"
FAKE_BV_OLD = "ocid1.bootvolume.oc1..aaaa"
FAKE_BV_NEW = "ocid1.bootvolume.oc1..bbbb"
FAKE_BACKUP = "ocid1.bootvolumebackup.oc1..cccc"
FAKE_INSTANCE = "ocid1.instance.oc1..dddd"
FAKE_HELPER = "ocid1.instance.oc1..eeee"
FAKE_ATTACHMENT = "ocid1.bootvolumeattachment.oc1..ffff"
FAKE_VOL_ATT_OLD = "ocid1.volumeattachment.oc1..1111"
FAKE_VOL_ATT_NEW = "ocid1.volumeattachment.oc1..2222"
FAKE_AD = "FAKE:AP-SINGAPORE-1-AD-1"
FAKE_IP = "203.0.113.10"

# Ground-truth disk sizes in bytes (2026-12-05 .35 lsblk: sda 46.6G,
# sdb 100G, sdc 47G; partitions 512M EFI + 1G swap + 45.1G ext4).
# 地面真相的磁盘字节数（.35 lsblk：sda 46.6G、sdb 100G、sdc 47G；
# 分区 512M EFI + 1G swap + 45.1G ext4）。
BYTES_SDA = 50036000000
BYTES_SDB = 107374182400
BYTES_SDC = 50465865728
BYTES_PART_EFI = 536870912
BYTES_PART_SWAP = 1073741824
# Root partition: 94576640 sectors x 512 = 48423239680 bytes = 11822080 x 4096 (ext4 block count matches exactly, so no resize is needed in whole-disk mode). 根分区：94576640 扇区 × 512 = 48423239680 字节 = 11822080 × 4096（ext4 块数精确对上，整盘模式无需扩容）。
BYTES_PART_ROOT = 48423239680
BYTES_USED = 21474836480
FILE_COUNT = 123456


def _instance_detail(state="STOPPED", instance_id=None):
    return {"data": {
        "id": instance_id or FAKE_INSTANCE,
        "display-name": "test-instance",
        "lifecycle-state": state,
        "availability-domain": FAKE_AD,
        "compartment-id": FAKE_COMPARTMENT,
        "shape": "VM.Standard.A1.Flex",
    }}


def _backup(state="AVAILABLE", size=100):
    return {"data": {
        "id": FAKE_BACKUP,
        "display-name": "test-backup",
        "boot-volume-id": FAKE_BV_OLD,
        "size-in-gbs": size,
        "lifecycle-state": state,
        "source-type": "MANUAL",
        "type": "FULL",
        "time-created": "2026-12-05T10:00:00+00:00",
    }}


def _boot_volume(volume_id, size):
    return {
        "id": volume_id,
        "display-name": "test-boot-volume",
        "size-in-gbs": size,
        "lifecycle-state": "AVAILABLE",
        "availability-domain": FAKE_AD,
    }


class _ShrinkCli:
    """按调用路由的假 CLI：读操作走 SDK 方法，写操作走 run（命令记在
    self.calls 里供断言）。实例带一个小状态机：START/STOP 改状态，
    原生换盘改当前挂着的启动盘。"""

    REPLACE_HEAD = ["compute", "instance",
                    "update-instance-update-instance-source-via-boot-volume-details"]

    def __init__(self, instance_state="STOPPED", backup_state="AVAILABLE",
                 old_size=100, new_size=47, public_ip=FAKE_IP,
                 backup_size=100,
                 fail_replace=False, fail_replace_after_attach=False,
                 never_attach_new=False, fail_detach=False,
                 fail_delete_volume=False, fail_delete_backup=False,
                 fail_attach=False,
                 no_volume_attachments=False, no_device=False):
        self.instance_state = instance_state
        self.backup_state = backup_state
        self.old_size = old_size
        self.new_size = new_size
        self.public_ip = public_ip
        self.backup_size = backup_size
        self.fail_replace = fail_replace
        self.fail_replace_after_attach = fail_replace_after_attach
        self.never_attach_new = never_attach_new
        self.fail_detach = fail_detach
        self.fail_delete_volume = fail_delete_volume
        self.fail_delete_backup = fail_delete_backup
        self.fail_attach = fail_attach
        self.no_volume_attachments = no_volume_attachments
        self.no_device = no_device
        self.calls = []
        self.attached_boot_volume_id = None

    # --- SDK 读方法 ---
    def sdk_get_instance(self, instance_id, region=None):
        if instance_id == FAKE_HELPER:
            return _instance_detail("RUNNING", FAKE_HELPER)["data"]
        return _instance_detail(self.instance_state)["data"]

    def sdk_get_boot_volume_backup(self, backup_id, region=None):
        return _backup(self.backup_state, self.backup_size)["data"]

    def sdk_get_boot_volume(self, boot_volume_id, region=None):
        if boot_volume_id == FAKE_BV_OLD:
            return _boot_volume(FAKE_BV_OLD, self.old_size)
        return _boot_volume(FAKE_BV_NEW, self.new_size)

    def sdk_list_boot_volume_attachments(self, compartment_id,
                                         availability_domain, region=None):
        if self.attached_boot_volume_id is None:
            return []
        return [{
            "id": FAKE_ATTACHMENT,
            "boot-volume-id": self.attached_boot_volume_id,
            "instance-id": FAKE_INSTANCE,
            "lifecycle-state": "ATTACHED",
        }]

    def sdk_list_vnics(self, instance_id, compartment_id=None,
                       region=None):
        return [{
            "id": "ocid1.vnic.oc1..xxxx",
            "display-name": "test-vnic",
            "public-ip": self.public_ip,
            "private-ip": "10.0.0.5",
            "is-primary": True,
        }]

    def run(self, args):
        self.calls.append(list(args))
        head = args[:3]
        if head == ["compute", "volume-attachment", "list"]:
            if self.no_volume_attachments:
                return {"data": []}
            attachments = [
                {"id": FAKE_VOL_ATT_OLD, "volume-id": FAKE_BV_OLD,
                 "instance-id": FAKE_HELPER, "lifecycle-state": "ATTACHED",
                 "attachment-type": "paravirtualized",
                 "device": "/dev/oracleoci/oraclevdb"},
                {"id": FAKE_VOL_ATT_NEW, "volume-id": FAKE_BV_NEW,
                 "instance-id": FAKE_HELPER, "lifecycle-state": "ATTACHED",
                 "attachment-type": "paravirtualized",
                 "device": "/dev/oracleoci/oraclevdc"},
            ]
            if self.no_device:
                for att in attachments:
                    del att["device"]
            return {"data": attachments}
        if head == ["compute", "volume-attachment", "detach"]:
            if self.fail_detach:
                raise OCIError("detach failed")
            return {}
        if head == ["bv", "boot-volume", "create"]:
            return {"data": {"id": FAKE_BV_NEW, "size-in-gbs": 47,
                             "lifecycle-state": "AVAILABLE",
                             "availability-domain": FAKE_AD}}
        if head == ["bv", "boot-volume", "delete"]:
            if self.fail_delete_volume:
                raise OCIError("delete volume failed")
            return {}
        if head == ["bv", "boot-volume-backup", "delete"]:
            if self.fail_delete_backup:
                raise OCIError("delete backup failed")
            return {}
        if head == self.REPLACE_HEAD:
            new_id = args[args.index(
                "--source-details-boot-volume-id") + 1]
            # Real OCI precondition (2026-12-05 live finding): the
            # instance must already have a boot volume attachment, or
            # update-instance fails with InvalidParameter "does not have
            # a boot volume attachment". 真实 OCI 前置条件（2026-12-05
            # 实测）：实例必须已挂着一块启动盘，否则换盘报
            # InvalidParameter "does not have a boot volume attachment"。
            if self.attached_boot_volume_id is None:
                raise OCIError(
                    "Instance ocid1.instance.oc1..dddd does not have a "
                    "boot volume attachment.")
            if self.fail_replace_after_attach:
                self.attached_boot_volume_id = new_id
                raise OCIError("replace failed after attach")
            if self.fail_replace:
                raise OCIError("replace failed")
            if not self.never_attach_new:
                self.attached_boot_volume_id = new_id
            return {}
        if head == ["compute", "boot-volume-attachment", "attach"]:
            if self.fail_attach:
                raise OCIError("attach failed")
            self.attached_boot_volume_id = args[
                args.index("--boot-volume-id") + 1]
            return {}
        if head == ["compute", "instance", "action"]:
            if "--action" in args:
                action = args[args.index("--action") + 1]
                if action == "START":
                    self.instance_state = "RUNNING"
                elif action == "STOP":
                    self.instance_state = "STOPPED"
            return {}
        return {}


def _lsblk_disks(extra_47g_disk=False):
    """resolve 用的 lsblk 全表（地面真相值：sda 46.6G 已挂载 /，
    sdb 100G、sdc 47G 未挂载）。"""
    lines = [
        f"sda {BYTES_SDA} disk",
        f"sda1 {BYTES_PART_EFI} part vfat",
        f"sda2 {BYTES_PART_SWAP} part swap",
        f"sda3 {BYTES_PART_ROOT} part ext4 /",
        f"sdb {BYTES_SDB} disk",
        f"sdb1 {BYTES_PART_EFI} part vfat",
        f"sdb2 {BYTES_PART_SWAP} part swap",
        f"sdb3 {BYTES_PART_ROOT} part ext4",
        f"sdc {BYTES_SDC} disk",
        f"sdc1 {BYTES_PART_EFI} part vfat",
        f"sdc2 {BYTES_PART_SWAP} part swap",
        f"sdc3 {BYTES_PART_ROOT} part ext4",
    ]
    if extra_47g_disk:
        lines += [
            f"sdd {BYTES_SDC} disk",
            f"sdd1 {BYTES_PART_EFI} part vfat",
            f"sdd2 {BYTES_PART_SWAP} part swap",
            f"sdd3 {BYTES_PART_ROOT} part ext4",
        ]
    return "\n".join(lines) + "\n"


def _sfdisk_dump(partition_aware=False):
    """sfdisk -d 输出：整盘模式 sdb3 在 47G 内；分区感知模式
    sdb3 扩到 100G，超出目标盘。"""
    root_size = 206567424 if partition_aware else 94576640
    return (
        "label: gpt\n"
        "label-id: 12345678-1234-1234-1234-123456789ABC\n"
        "device: /dev/sdb\n"
        "unit: sectors\n"
        "first-lba: 34\n"
        "last-lba: 209715166\n"
        "sector-size: 512\n"
        "\n"
        "/dev/sdb1 : start=        2048, size=     1048576, "
        "type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, "
        "uuid=AAAAAAAA-1111-1111-1111-111111111111, "
        "name=\"EFI System Partition\"\n"
        "/dev/sdb2 : start=     1050624, size=     2097152, "
        "type=0657FD6D-A4AB-43C4-84E5-0933C84B4F4F, "
        "uuid=BBBBBBBB-2222-2222-2222-222222222222, "
        "name=\"Swap\"\n"
        "/dev/sdb3 : start=     3147776, size=%10d, "
        "type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, "
        "uuid=CCCCCCCC-3333-3333-3333-333333333333, "
        "name=\"Root\"\n" % root_size
    )


class FakeSSH:
    """假 helper SSH：按命令子串返回 canned 输出，命令记在
    self.commands 里供断言。fail 注入单点失败。"""

    def __init__(self, partition_aware=False, fail=None,
                 target_used=None, target_count=None,
                 missing_key_path=None, extra_47g_disk=False,
                 source_used=None, readlink=None):
        self.partition_aware = partition_aware
        self.fail = fail
        self.target_used = (BYTES_USED if target_used is None
                            else target_used)
        self.target_count = (FILE_COUNT if target_count is None
                             else target_count)
        self.missing_key_path = missing_key_path
        self.extra_47g_disk = extra_47g_disk
        self.source_used = (BYTES_USED if source_used is None
                            else source_used)
        # OCI device path -> canonical device (readlink -f). Unknown
        # paths echo back unchanged, like real readlink -f on a
        # missing symlink. OCI device 路径 → 真实设备（readlink -f）；
        # 未列出的路径原样返回（与真实 readlink -f 在链接缺失时的
        # 行为一致）。
        self.readlink = (readlink if readlink is not None else
                         {"/dev/oracleoci/oraclevdb": "/dev/sdb",
                          "/dev/oracleoci/oraclevdc": "/dev/sdc"})
        self.commands = []
        # Set once the sfdisk script rebuilds the target partition table (the rebuilt root partition is larger than its filesystem, so resize2fs must run). sfdisk 脚本重建目标盘分区表后置位（重建后的根分区比文件系统大，resize2fs 必须跑）。
        self._sdc_rebuilt = False
        # Rebuilt target root partition size in bytes (95416320 sectors). 重建后的目标根分区字节数（95416320 扇区）。
        self._sdc3_rebuilt_bytes = 48861276160

    def __call__(self, cmd):
        self.commands.append(cmd)
        # verified resolve: readlink -f on the OCI device path.
        # 映射核对：readlink -f 解析 OCI device 路径。
        if cmd.startswith("readlink -f "):
            device = cmd[len("readlink -f "):].strip()
            return 0, self.readlink.get(device, device) + "\n", ""
        # resolve: full lsblk table (no device argument). resolve：整张 lsblk 表（无设备参数）。
        if "MOUNTPOINT" in cmd:
            return 0, _lsblk_disks(self.extra_47g_disk), ""
        if "lsblk -b -n -d -o SIZE /dev/sdb" in cmd:
            return 0, f"{BYTES_SDB}\n", ""
        if "lsblk -b -n -d -o SIZE /dev/sdc" in cmd:
            return 0, f"{BYTES_SDC}\n", ""
        if "lsblk -b -n -l -o NAME,SIZE,TYPE,FSTYPE /dev/sdb" in cmd:
            return 0, (
                f"sdb {BYTES_SDB} disk\n"
                f"sdb1 {BYTES_PART_EFI} part vfat\n"
                f"sdb2 {BYTES_PART_SWAP} part swap\n"
                f"sdb3 {BYTES_PART_ROOT} part ext4\n"), ""
        if "lsblk -b -n -l -o NAME,SIZE,TYPE,FSTYPE /dev/sdc" in cmd:
            root_bytes = (self._sdc3_rebuilt_bytes if self._sdc_rebuilt
                          else BYTES_PART_ROOT)
            return 0, (
                f"sdc {BYTES_SDC} disk\n"
                f"sdc1 {BYTES_PART_EFI} part vfat\n"
                f"sdc2 {BYTES_PART_SWAP} part swap\n"
                f"sdc3 {root_bytes} part ext4\n"), ""
        if "sfdisk -d /dev/sdb" in cmd:
            return 0, _sfdisk_dump(self.partition_aware), ""
        if "dumpe2fs -h" in cmd:
            # Block count 11822080 x 4096 = 48423239680 (45.1G ext4). Block count 11822080 × 4096 = 48423239680（45.1G ext4）。
            return 0, "Block count: 11822080\nBlock size: 4096\n", ""
        if cmd.startswith("dd if="):
            if self.fail == "dd":
                return 1, "", "dd: error writing to output"
            return 0, "", ""
        if "sfdisk /dev/sdc" in cmd:
            self._sdc_rebuilt = True
            return 0, "", ""
        if "partprobe" in cmd:
            if self.fail == "partprobe":
                return 1, "", "partprobe failed"
            return 0, "", ""
        if "resize2fs" in cmd:
            return 0, "", ""
        if "fsck -n" in cmd:
            if self.fail == "fsck":
                return 1, "", "fsck: errors found"
            return 0, "", ""
        if "xfs_repair -n" in cmd:
            return 0, "", ""
        if "df -B1 --output=used,size /tmp/shrink-src" in cmd:
            return 0, ("Used 1B-blocks\n"
                       f"{self.source_used} {BYTES_PART_ROOT}\n"), ""
        if "df -B1 --output=used,size /tmp/shrink-dst" in cmd:
            return 0, ("Used 1B-blocks\n"
                       f"{self.target_used} {BYTES_PART_ROOT}\n"), ""
        if "find /tmp/shrink-src" in cmd:
            return 0, f"{FILE_COUNT}\n", ""
        if "find /tmp/shrink-dst" in cmd:
            return 0, f"{self.target_count}\n", ""
        if "mount -o ro /dev/sdc3 /tmp/shrink-dst" in cmd:
            if self.fail == "mount-target":
                return 1, "", "mount: no such device"
            return 0, "", ""
        if cmd.startswith("test -e /tmp/shrink-dst/"):
            path = cmd[len("test -e /tmp/shrink-dst/"):]
            if path == self.missing_key_path:
                return 1, "", ""
            return 0, "", ""
        return 0, "", ""


class TestMatchesSize(unittest.TestCase):
    """_matches_size：GiB 口径放 2% 容差，十进制 GB 口径只放 0.1%
    （47GiB 约等于 50.5 十进制 GB，十进制口径放宽会把 47GiB 误匹配成 50GB）。"""

    def test_gib_exact(self):
        self.assertTrue(_matches_size(BYTES_SDC, 47))
        self.assertTrue(_matches_size(BYTES_SDB, 100))

    def test_helper_boot_disk_matches_47_within_tolerance(self):
        # sda 46.6G 同样匹配 47GB（这就是必须排除已挂载盘的原因）。sda 46.6G 同样匹配 47GB（所以必须排除已挂载的盘）。
        self.assertTrue(_matches_size(BYTES_SDA, 47))

    def test_decimal_gb(self):
        self.assertTrue(_matches_size(47000000000, 47))
        self.assertTrue(_matches_size(100000000000, 100))

    def test_no_match(self):
        self.assertFalse(_matches_size(BYTES_SDC, 100))
        self.assertFalse(_matches_size(BYTES_SDB, 47))
        self.assertFalse(_matches_size(None, 47))

    def test_47gib_does_not_match_50(self):
        # 2026-12-06 缩容实测回归：47GiB 盘约等于 50.5 十进制 GB，
        # 旧的十进制口径（2% + 1GiB 下限）把它也算成 50GB，导致
        # 第 ① 步旧盘候选报出 /dev/sdb 与 /dev/sdc 两个。
        self.assertFalse(_matches_size(BYTES_SDC, 50))
        self.assertFalse(_matches_size(53687091200, 47))
        self.assertTrue(_matches_size(53687091200, 50))


class TestPickRootPartition(unittest.TestCase):
    """_pick_root_partition：取最大的 ext4 分区。"""

    def test_picks_largest_ext4(self):
        parts = [
            {"name": "sdb1", "size_bytes": BYTES_PART_EFI,
             "fstype": "vfat"},
            {"name": "sdb2", "size_bytes": BYTES_PART_SWAP,
             "fstype": "swap"},
            {"name": "sdb3", "size_bytes": BYTES_PART_ROOT,
             "fstype": "ext4"},
        ]
        self.assertEqual(_pick_root_partition(parts)["name"], "sdb3")

    def test_none_without_fs(self):
        self.assertIsNone(_pick_root_partition([
            {"name": "sdb1", "size_bytes": 100, "fstype": ""}]))


class TestDdCommands(unittest.TestCase):
    """_dd_commands：整块 + 尾部补齐逻辑（纯函数）。"""

    def test_exact_multiple(self):
        cmds = _dd_commands("/dev/sdb", "/dev/sdc", 100 * 1024 * 1024)
        self.assertEqual(cmds, [
            "dd if=/dev/sdb of=/dev/sdc bs=1M count=100 "
            "conv=fsync status=none"])

    def test_remainder_with_room_uses_ceil(self):
        cmds = _dd_commands("/dev/sdb", "/dev/sdc",
                            100 * 1024 * 1024 + 512,
                            200 * 1024 * 1024)
        self.assertEqual(len(cmds), 1)
        self.assertIn("count=101", cmds[0])

    def test_remainder_without_room_uses_tail(self):
        cmds = _dd_commands("/dev/sdb", "/dev/sdc",
                            100 * 1024 * 1024 + 512,
                            100 * 1024 * 1024 + 512)
        self.assertEqual(len(cmds), 2)
        self.assertIn("count=100", cmds[0])
        self.assertIn("bs=512", cmds[1])
        self.assertIn("count=1", cmds[1])
        self.assertIn("notrunc", cmds[1])

    def test_bad_remainder_raises(self):
        with self.assertRaises(ValueError):
            _dd_commands("/dev/sdb", "/dev/sdc",
                         100 * 1024 * 1024 + 100,
                         100 * 1024 * 1024 + 100)

    def test_zero_raises(self):
        with self.assertRaises(ValueError):
            _dd_commands("/dev/sdb", "/dev/sdc", 0)


class TestResolveHelperDevices(unittest.TestCase):
    """resolve_helper_devices：按大小找盘，排除已挂载的盘。"""

    def test_finds_old_and_new(self):
        ssh = FakeSSH()
        source, target = resolve_helper_devices(ssh, 100, 47)
        self.assertEqual(source, "/dev/sdb")
        self.assertEqual(target, "/dev/sdc")

    def test_excludes_mounted_helper_boot_disk(self):
        # sda 46.6G 按大小也匹配 47GB，但 sda3 挂载 /，必须排除；否则新盘会有两个候选。sda 46.6G 按大小也匹配 47GB，但 sda3 挂载 /，必须排除，否则新盘会有两个候选。
        ssh = FakeSSH()
        _, target = resolve_helper_devices(ssh, 100, 47)
        self.assertEqual(target, "/dev/sdc")
        self.assertNotIn("sda", ssh.commands[0])

    def test_not_found(self):
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError) as ctx:
            resolve_helper_devices(ssh, 200, 47)
        self.assertEqual(ctx.exception.stage, "resolve-devices")
        self.assertIn("旧盘", str(ctx.exception))

    def test_ambiguous(self):
        ssh = FakeSSH(extra_47g_disk=True)
        with self.assertRaises(BootShrinkError) as ctx:
            resolve_helper_devices(ssh, 100, 47)
        self.assertEqual(ctx.exception.stage, "resolve-devices")
        self.assertIn("新盘", str(ctx.exception))

    def test_same_size_rejected(self):
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError):
            resolve_helper_devices(ssh, 47, 47)

    def test_production_50_vs_47(self):
        # 2026-12-06 实测布局：sda 46.6G 已挂载（helper 自身启动盘），
        # sdb 50G、sdc 47G 未挂载；旧盘 50GB 与新盘 47GB 必须唯一区分。
        # 回归：旧逻辑下 47GiB 盘在十进制口径也匹配 50，旧盘候选会报出
        # /dev/sdb 与 /dev/sdc 两个。
        table = "\n".join([
            f"sda {BYTES_SDA} disk",
            f"sda1 {BYTES_PART_EFI} part vfat",
            f"sda2 {BYTES_PART_SWAP} part swap",
            f"sda3 {BYTES_PART_ROOT} part ext4 /",
            "sdb 53687091200 disk",
            f"sdb1 {BYTES_PART_EFI} part vfat",
            f"sdb2 {BYTES_PART_SWAP} part swap",
            f"sdb3 {BYTES_PART_ROOT} part ext4",
            f"sdc {BYTES_SDC} disk",
            f"sdc1 {BYTES_PART_EFI} part vfat",
            f"sdc2 {BYTES_PART_SWAP} part swap",
            f"sdc3 {BYTES_PART_ROOT} part ext4",
        ]) + "\n"
        source, target = resolve_helper_devices(
            lambda cmd: (0, table, ""), 50, 47)
        self.assertEqual(source, "/dev/sdb")
        self.assertEqual(target, "/dev/sdc")


class TestResolveHelperDevicesVerified(unittest.TestCase):
    """resolve_helper_devices_verified（P0-9）：OCID → device →
    /dev/sdX 三重核对，任一步对不上就拒绝，绝不返回存疑的设备路径。"""

    def _resolve(self, cli=None, ssh=None, **kwargs):
        return resolve_helper_devices_verified(
            cli if cli is not None else _ShrinkCli(),
            FAKE_COMPARTMENT, FAKE_AD, FAKE_HELPER,
            ssh if ssh is not None else FakeSSH(),
            FAKE_BV_OLD, FAKE_BV_NEW, 100, 47, **kwargs)

    def test_verified_happy_path(self):
        ssh = FakeSSH()
        source, target = self._resolve(ssh=ssh)
        self.assertEqual(source, "/dev/sdb")
        self.assertEqual(target, "/dev/sdc")
        # The OCI device paths were resolved on the helper before lsblk ran. 先在 helper 上解析 OCI device 路径，再跑 lsblk 复核。
        readlinks = [c for c in ssh.commands
                     if c.startswith("readlink -f ")]
        self.assertEqual(readlinks, [
            "readlink -f /dev/oracleoci/oraclevdb",
            "readlink -f /dev/oracleoci/oraclevdc"])
        lsblk_i = next(i for i, c in enumerate(ssh.commands)
                       if "MOUNTPOINT" in c)
        self.assertLess(max(ssh.commands.index(c) for c in readlinks),
                        lsblk_i)

    def test_extra_same_size_disk_ignored(self):
        # P0-9 核心回归：helper 上多一块同容量闲置盘 sdd，纯容量认盘
        # 会报两个新盘候选而失败；映射核对直接定位 sdc，sdd 被忽略。
        ssh = FakeSSH(extra_47g_disk=True)
        self.assertEqual(self._resolve(ssh=ssh),
                         ("/dev/sdb", "/dev/sdc"))

    def test_missing_attachment_record(self):
        cli = _ShrinkCli(no_volume_attachments=True)
        with self.assertRaises(BootShrinkError) as ctx:
            self._resolve(cli=cli)
        self.assertEqual(ctx.exception.stage, "resolve-devices")
        self.assertIn("拒绝执行", str(ctx.exception))

    def test_missing_device_field(self):
        cli = _ShrinkCli(no_device=True)
        with self.assertRaises(BootShrinkError) as ctx:
            self._resolve(cli=cli)
        self.assertEqual(ctx.exception.stage, "resolve-devices")
        self.assertIn("device", str(ctx.exception))

    def test_size_mismatch_after_readlink(self):
        # OCI device 解析到一块 47G 的盘，却声称是 100G 的旧盘：
        # 容量与 OCI 记录不一致，拒绝。
        ssh = FakeSSH(
            extra_47g_disk=True,
            readlink={"/dev/oracleoci/oraclevdb": "/dev/sdd",
                      "/dev/oracleoci/oraclevdc": "/dev/sdc"})
        with self.assertRaises(BootShrinkError) as ctx:
            self._resolve(ssh=ssh)
        self.assertEqual(ctx.exception.stage, "resolve-devices")
        self.assertIn("不一致", str(ctx.exception))

    def test_mounted_disk_rejected(self):
        # 新盘 device 解析到 helper 自身启动盘 sda：46.6G 按容量也
        # 匹配 47GB，但它有分区挂载 /，必须拒绝。
        ssh = FakeSSH(readlink={"/dev/oracleoci/oraclevdb": "/dev/sdb",
                                "/dev/oracleoci/oraclevdc": "/dev/sda"})
        with self.assertRaises(BootShrinkError) as ctx:
            self._resolve(ssh=ssh)
        self.assertEqual(ctx.exception.stage, "resolve-devices")
        self.assertIn("挂载", str(ctx.exception))

    def test_same_device_rejected(self):
        ssh = FakeSSH(readlink={"/dev/oracleoci/oraclevdb": "/dev/sdb",
                                "/dev/oracleoci/oraclevdc": "/dev/sdb"})
        with self.assertRaises(BootShrinkError) as ctx:
            self._resolve(ssh=ssh)
        self.assertEqual(ctx.exception.stage, "resolve-devices")

    def test_same_size_rejected(self):
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError):
            resolve_helper_devices_verified(
                _ShrinkCli(), FAKE_COMPARTMENT, FAKE_AD, FAKE_HELPER,
                ssh, FAKE_BV_OLD, FAKE_BV_NEW, 47, 47)

    def test_explicit_paths_accepted(self):
        ssh = FakeSSH()
        self.assertEqual(
            self._resolve(ssh=ssh, source_dev="/dev/sdb",
                          target_dev="/dev/sdc"),
            ("/dev/sdb", "/dev/sdc"))

    def test_explicit_path_disagrees_with_mapping(self):
        # 显式源盘写成 /dev/sdd，与 OCI 映射（oraclevdb → sdb）不一致：拒绝。
        ssh = FakeSSH(extra_47g_disk=True)
        with self.assertRaises(BootShrinkError) as ctx:
            self._resolve(ssh=ssh, source_dev="/dev/sdd",
                          target_dev="/dev/sdc")
        self.assertEqual(ctx.exception.stage, "resolve-devices")
        self.assertIn("不一致", str(ctx.exception))

    def test_explicit_paths_without_mapping(self):
        # OCI 侧查不到挂载记录时，显式路径仍可走（调用方自担认盘责任），
        # 但仍要过容量与挂载状态复核。
        cli = _ShrinkCli(no_volume_attachments=True)
        ssh = FakeSSH()
        self.assertEqual(
            self._resolve(cli=cli, ssh=ssh, source_dev="/dev/sdb",
                          target_dev="/dev/sdc"),
            ("/dev/sdb", "/dev/sdc"))

    def test_explicit_path_wrong_size_rejected(self):
        # 显式路径容量与 OCI 记录不符：拒绝（这里用无映射记录的 CLI，
        # 让流程走到 lsblk 容量复核而不是映射交叉核对）。
        cli = _ShrinkCli(no_volume_attachments=True)
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError) as ctx:
            self._resolve(cli=cli, ssh=ssh, source_dev="/dev/sdc",
                          target_dev="/dev/sdb")
        self.assertEqual(ctx.exception.stage, "resolve-devices")
        self.assertIn("不一致", str(ctx.exception))

    def test_only_one_explicit_path_rejected(self):
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError) as ctx:
            self._resolve(ssh=ssh, source_dev="/dev/sdb")
        self.assertEqual(ctx.exception.stage, "resolve-devices")


class TestCreateBootVolumeFromBackupWithSize(unittest.TestCase):
    """create_boot_volume_from_backup_with_size：--size-in-gbs 存在，
    容量小于备份时直接拒绝。"""

    def test_command_and_return(self):
        cli = _ShrinkCli(backup_size=47)
        volume = create_boot_volume_from_backup_with_size(
            cli, FAKE_COMPARTMENT, FAKE_BACKUP, 47, "new-47gb",
            FAKE_AD)
        self.assertEqual(volume["id"], FAKE_BV_NEW)
        creates = [c for c in cli.calls
                   if c[:3] == ["bv", "boot-volume", "create"]]
        self.assertEqual(len(creates), 1)
        args = creates[0]
        self.assertIn("--size-in-gbs", args)
        self.assertIn("47", args)
        self.assertIn(FAKE_BACKUP, args)
        self.assertIn(FAKE_AD, args)
        self.assertIn("AVAILABLE", args)

    def test_smaller_than_backup_rejected(self):
        cli = _ShrinkCli()
        with self.assertRaises(ValueError) as ctx:
            create_boot_volume_from_backup_with_size(
                cli, FAKE_COMPARTMENT, FAKE_BACKUP, 47, "new-47gb",
                FAKE_AD)
        self.assertIn("小于备份", str(ctx.exception))
        # The backup is 100GB, so 47GB is rejected; a 100GB create is fine. 备份是 100GB，47GB 被拒；建 100GB 可以。
        volume = create_boot_volume_from_backup_with_size(
            cli, FAKE_COMPARTMENT, FAKE_BACKUP, 100, "new-100gb",
            FAKE_AD)
        self.assertEqual(volume["id"], FAKE_BV_NEW)

    def test_bad_size(self):
        cli = _ShrinkCli()
        with self.assertRaises(ValueError):
            create_boot_volume_from_backup_with_size(
                cli, FAKE_COMPARTMENT, FAKE_BACKUP, 0, "x", FAKE_AD)


class TestSetBootVolume(unittest.TestCase):
    """set_boot_volume：不要求当前挂着启动盘；原生换盘接口 + 等挂上 +
    等回到预期状态。"""

    def test_success_without_current_boot_volume(self):
        # 2026-12-05 实测修正：OCI 原生换盘要求实例当前已挂着一块启动
        # 盘，无盘时直接换盘报 InvalidParameter "does not have a boot
        # volume attachment"（.66 事故态正是如此）。所以 set_boot_volume
        # 在无现挂启动盘时先把旧盘挂回去、再换盘；旧测试“无盘也能直接
        # 换成功”的假设是错的（假 CLI 没建模这个前置条件）。
        cli = _ShrinkCli(instance_state="STOPPED")
        # The instance starts with no boot volume attached at all. 实例一开始根本没挂启动盘。
        self.assertIsNone(cli.attached_boot_volume_id)
        with patch("oci.boot_shrink.time.sleep"):
            att = set_boot_volume(cli, FAKE_INSTANCE, FAKE_BV_NEW,
                                  compartment_id=FAKE_COMPARTMENT,
                                  old_boot_volume_id=FAKE_BV_OLD)
        self.assertEqual(att["boot-volume-id"], FAKE_BV_NEW)
        self.assertEqual(cli.attached_boot_volume_id, FAKE_BV_NEW)
        # The old volume is attached first, then replaced by the new one. 先挂回旧盘，再换成新盘。
        attaches = [c for c in cli.calls
                    if c[:3] == ["compute", "boot-volume-attachment",
                                 "attach"]]
        self.assertEqual(len(attaches), 1)
        self.assertIn(FAKE_BV_OLD, attaches[0])
        replaces = [c for c in cli.calls
                    if c[:3] == _ShrinkCli.REPLACE_HEAD]
        self.assertEqual(len(replaces), 1)
        args = replaces[0]
        self.assertIn(FAKE_INSTANCE, args)
        self.assertIn(FAKE_BV_NEW, args)
        self.assertIn("--force", args)
        self.assertNotIn("--wait-for-state", args)
        self.assertLess(cli.calls.index(attaches[0]),
                        cli.calls.index(replaces[0]))

    def test_no_attachment_and_no_old_volume_id(self):
        # 无现挂启动盘、又没给旧盘 ID 时，直接报明错，不让 OCI 的
        # InvalidParameter 晦涩报错漏出去。
        cli = _ShrinkCli(instance_state="STOPPED")
        with patch("oci.boot_shrink.time.sleep"):
            with self.assertRaises(BootShrinkError) as ctx:
                set_boot_volume(cli, FAKE_INSTANCE, FAKE_BV_NEW,
                                compartment_id=FAKE_COMPARTMENT)
        self.assertEqual(ctx.exception.stage, "set-boot-volume")
        self.assertEqual(ctx.exception.new_boot_volume_id, FAKE_BV_NEW)
        replaces = [c for c in cli.calls
                    if c[:3] == _ShrinkCli.REPLACE_HEAD]
        self.assertEqual(replaces, [])

    def test_attach_old_failure(self):
        cli = _ShrinkCli(instance_state="STOPPED", fail_attach=True)
        with patch("oci.boot_shrink.time.sleep"):
            with self.assertRaises(BootShrinkError) as ctx:
                set_boot_volume(cli, FAKE_INSTANCE, FAKE_BV_NEW,
                                compartment_id=FAKE_COMPARTMENT,
                                old_boot_volume_id=FAKE_BV_OLD)
        self.assertEqual(ctx.exception.stage, "set-boot-volume")
        self.assertEqual(ctx.exception.old_boot_volume_id, FAKE_BV_OLD)

    def test_compartment_from_instance_detail(self):
        cli = _ShrinkCli(instance_state="STOPPED")
        with patch("oci.boot_shrink.time.sleep"):
            set_boot_volume(cli, FAKE_INSTANCE, FAKE_BV_NEW,
                            old_boot_volume_id=FAKE_BV_OLD)
        self.assertEqual(cli.attached_boot_volume_id, FAKE_BV_NEW)

    def test_replace_failure(self):
        cli = _ShrinkCli(instance_state="STOPPED", fail_replace=True)
        with patch("oci.boot_shrink.time.sleep"):
            with self.assertRaises(BootShrinkError) as ctx:
                set_boot_volume(cli, FAKE_INSTANCE, FAKE_BV_NEW,
                                compartment_id=FAKE_COMPARTMENT,
                                old_boot_volume_id=FAKE_BV_OLD)
        self.assertEqual(ctx.exception.stage, "set-boot-volume")
        self.assertEqual(ctx.exception.new_boot_volume_id, FAKE_BV_NEW)

    def test_attachment_timeout(self):
        cli = _ShrinkCli(instance_state="STOPPED", never_attach_new=True)
        with patch("oci.boot_shrink.time.sleep"), \
                patch("oci.boot_shrink.SHRINK_REPLACE_MAX_SECONDS", 0):
            with self.assertRaises(BootShrinkError) as ctx:
                set_boot_volume(cli, FAKE_INSTANCE, FAKE_BV_NEW,
                                compartment_id=FAKE_COMPARTMENT,
                                old_boot_volume_id=FAKE_BV_OLD)
        self.assertEqual(ctx.exception.stage, "wait-attachment")

    def test_state_timeout(self):
        cli = _ShrinkCli(instance_state="STOPPED")
        with patch("oci.boot_shrink.time.sleep"), \
                patch("oci.boot_shrink.SHRINK_STATE_MAX_SECONDS", 0):
            with self.assertRaises(BootShrinkError) as ctx:
                set_boot_volume(cli, FAKE_INSTANCE, FAKE_BV_NEW,
                                compartment_id=FAKE_COMPARTMENT,
                                expected_state="RUNNING",
                                old_boot_volume_id=FAKE_BV_OLD)
        self.assertEqual(ctx.exception.stage, "wait-state")


class TestVerifyBootVolumeAttached(unittest.TestCase):
    """_verify_boot_volume_attached：换盘后独立回读（v2.35.2）。

    2026-12-06 第 5 次缩容：面板日志称第 ④ 步成功，事后 OCI 实查
    旧盘仍挂着、新盘未挂接——换盘调用成功返回不等于 OCI 里真的换了。
    """

    def test_new_disk_attached_passes(self):
        cli = _ShrinkCli()
        cli.attached_boot_volume_id = FAKE_BV_NEW
        att = _verify_boot_volume_attached(
            cli, FAKE_COMPARTMENT, FAKE_INSTANCE, FAKE_BV_NEW)
        self.assertEqual(att["boot-volume-id"], FAKE_BV_NEW)
        self.assertEqual(att["lifecycle-state"], "ATTACHED")

    def test_old_disk_still_attached_fails(self):
        cli = _ShrinkCli()
        cli.attached_boot_volume_id = FAKE_BV_OLD
        with self.assertRaises(BootShrinkError) as ctx:
            _verify_boot_volume_attached(
                cli, FAKE_COMPARTMENT, FAKE_INSTANCE, FAKE_BV_NEW)
        err = ctx.exception
        self.assertEqual(err.stage, "set-boot-volume")
        self.assertEqual(err.new_boot_volume_id, FAKE_BV_NEW)
        self.assertIn("换盘未生效", str(err))
        self.assertIn(FAKE_BV_OLD, str(err))
        self.assertIn(FAKE_BV_NEW, str(err))

    def test_no_attachment_fails(self):
        cli = _ShrinkCli()
        cli.attached_boot_volume_id = None
        with self.assertRaises(BootShrinkError) as ctx:
            _verify_boot_volume_attached(
                cli, FAKE_COMPARTMENT, FAKE_INSTANCE, FAKE_BV_NEW)
        self.assertEqual(ctx.exception.stage, "set-boot-volume")
        self.assertIn("换盘未生效", str(ctx.exception))
        self.assertIn("没有挂启动盘", str(ctx.exception))

    def test_read_failure_fails(self):
        cli = _ShrinkCli()
        with patch("oci.boot_shrink.get_boot_volume_attachment",
                   side_effect=OCIError("list failed")):
            with self.assertRaises(BootShrinkError) as ctx:
                _verify_boot_volume_attached(
                    cli, FAKE_COMPARTMENT, FAKE_INSTANCE, FAKE_BV_NEW)
        self.assertEqual(ctx.exception.stage, "set-boot-volume")
        self.assertIn("换盘未生效", str(ctx.exception))
        self.assertIn("回读", str(ctx.exception))


class TestDetachDataVolume(unittest.TestCase):
    """detach_data_volume：走 volume-attachment detach（数据盘），
    不是 boot-volume-attachment detach。"""

    def test_detach_command(self):
        cli = _ShrinkCli()
        detach_data_volume(cli, FAKE_COMPARTMENT, FAKE_AD, FAKE_HELPER,
                           FAKE_BV_OLD)
        detaches = [c for c in cli.calls
                    if c[:3] == ["compute", "volume-attachment", "detach"]]
        self.assertEqual(len(detaches), 1)
        args = detaches[0]
        self.assertIn(FAKE_VOL_ATT_OLD, args)
        self.assertIn("--force", args)
        # detach waits on the work request (SUCCEEDED), not DETACHED. detach 等的是 work-request 状态 SUCCEEDED，不是 DETACHED。
        self.assertIn("SUCCEEDED", args)
        self.assertNotIn("DETACHED", args)
        # No boot-volume-attachment detach was used. 没走 boot-volume-attachment detach。
        boot_detaches = [c for c in cli.calls
                         if c[:3] == ["compute", "boot-volume-attachment",
                                      "detach"]]
        self.assertEqual(boot_detaches, [])

    def test_detach_args_pass_cli_validation(self):
        # 2026-12-05 回归（v2.33.3）：实跑 web-b2 在第 ③ 步失败，
        # _validate_cli_args 拒了 --volume-attachment-id——S6 白名单
        # 里只有 --boot-volume-attachment-id，漏了数据盘 detach 用的
        # --volume-attachment-id。detach 拼出的参数必须原样过白名单，
        # 否则缩容每次都在拆盘这步失败（dd 拷完 40 分钟全白费）。
        cli = _ShrinkCli()
        detach_data_volume(cli, FAKE_COMPARTMENT, FAKE_AD, FAKE_HELPER,
                           FAKE_BV_OLD)
        detaches = [c for c in cli.calls
                    if c[:3] == ["compute", "volume-attachment", "detach"]]
        self.assertEqual(len(detaches), 1)
        _validate_cli_args(detaches[0])  # 不抛错即通过

    def test_no_attachment_record(self):
        cli = _ShrinkCli(no_volume_attachments=True)
        with self.assertRaises(BootShrinkError) as ctx:
            detach_data_volume(cli, FAKE_COMPARTMENT, FAKE_AD,
                               FAKE_HELPER, FAKE_BV_OLD)
        self.assertEqual(ctx.exception.stage, "detach")


class TestCopyVolumeContent(unittest.TestCase):
    """copy_volume_content：整盘 dd / 分区感知两种路径 + 校验。"""

    def test_whole_disk_happy_path(self):
        ssh = FakeSSH()
        evidence = copy_volume_content(ssh, "/dev/sdb", "/dev/sdc")
        self.assertEqual(evidence["mode"], "whole-disk")
        self.assertEqual(evidence["source_dev"], "/dev/sdb")
        self.assertEqual(evidence["target_dev"], "/dev/sdc")
        self.assertEqual(evidence["copied_bytes"], BYTES_SDC)
        self.assertEqual(evidence["source_used_bytes"], BYTES_USED)
        self.assertEqual(evidence["target_used_bytes"], BYTES_USED)
        self.assertEqual(evidence["source_file_count"], FILE_COUNT)
        self.assertEqual(evidence["target_file_count"], FILE_COUNT)
        self.assertEqual(evidence["resized_partitions"], [])
        self.assertEqual(evidence["target_root_partition"], "/dev/sdc3")
        dds = [c for c in ssh.commands if c.startswith("dd if=")]
        self.assertEqual(len(dds), 1)
        # Whole-disk dd copies exactly the first 47 GiB (48128 x 1MiB). 整盘 dd 复制前 47 GiB（48128 × 1MiB）。
        self.assertEqual(
            dds[0],
            "dd if=/dev/sdb of=/dev/sdc bs=1M count=48128 "
            "conv=fsync status=none")
        # Never writes to the source device. 绝不写源盘。
        for cmd in ssh.commands:
            self.assertNotIn("of=/dev/sdb", cmd)
        # No partition-table rebuild in whole-disk mode. 整盘模式不重建分区表。
        self.assertFalse(any("| sfdisk /dev/sdc" in c
                             for c in ssh.commands))
        # No resize needed: the target partition equals the source filesystem. 无需扩容：目标分区与源文件系统一样大。
        self.assertFalse(any("resize2fs" in c for c in ssh.commands))
        # Verification mounts by device path, never by UUID (the two disks share partition UUIDs). 校验挂载用设备路径，绝不用 UUID（两盘分区 UUID 相同）。
        self.assertFalse(any("UUID" in c for c in ssh.commands))
        self.assertTrue(any(
            "mount -o ro /dev/sdb3 /tmp/shrink-src" in c
            for c in ssh.commands))
        self.assertTrue(any(
            "mount -o ro /dev/sdc3 /tmp/shrink-dst" in c
            for c in ssh.commands))
        self.assertTrue(any("fsck -n /dev/sdc3" in c
                            for c in ssh.commands))
        self.assertTrue(any("partprobe /dev/sdc" in c
                            for c in ssh.commands))

    def test_partition_aware_path(self):
        ssh = FakeSSH(partition_aware=True)
        evidence = copy_volume_content(ssh, "/dev/sdb", "/dev/sdc")
        self.assertEqual(evidence["mode"], "partition-aware")
        # The partition table is rebuilt on the target (last partition shrunk to fit 47 GiB: 95416320 sectors). 目标盘上重建分区表（最后分区缩到 95416320 扇区）。
        script_cmds = [c for c in ssh.commands
                       if "| sfdisk /dev/sdc" in c]
        self.assertEqual(len(script_cmds), 1)
        self.assertIn("size=95416320", script_cmds[0])
        self.assertIn("label: gpt", script_cmds[0])
        # Per-partition dd, not whole-disk dd. 逐分区 dd，不是整盘 dd。
        dds = [c for c in ssh.commands if c.startswith("dd if=")]
        self.assertEqual(len(dds), 3)
        self.assertTrue(any("dd if=/dev/sdb1 of=/dev/sdc1" in c
                            for c in dds))
        self.assertTrue(any("dd if=/dev/sdb3 of=/dev/sdc3" in c
                            for c in dds))
        self.assertFalse(any("dd if=/dev/sdb of=/dev/sdc" in c
                             for c in dds))
        # The shrunk target root partition is larger than its filesystem, so resize2fs runs. 缩后根分区比文件系统大，resize2fs 会跑。
        self.assertTrue(any("resize2fs /dev/sdc3" in c
                            for c in ssh.commands))
        self.assertEqual(evidence["resized_partitions"], ["/dev/sdc3"])

    def test_dd_failure(self):
        ssh = FakeSSH(fail="dd")
        with self.assertRaises(BootShrinkError) as ctx:
            copy_volume_content(ssh, "/dev/sdb", "/dev/sdc")
        self.assertEqual(ctx.exception.stage, "copy:copy")

    def test_fsck_failure(self):
        ssh = FakeSSH(fail="fsck")
        with self.assertRaises(BootShrinkError) as ctx:
            copy_volume_content(ssh, "/dev/sdb", "/dev/sdc")
        self.assertEqual(ctx.exception.stage, "copy:fsck")

    def test_verify_used_bytes_mismatch(self):
        ssh = FakeSSH(target_used=BYTES_USED + 4096)
        with self.assertRaises(BootShrinkError) as ctx:
            copy_volume_content(ssh, "/dev/sdb", "/dev/sdc")
        self.assertEqual(ctx.exception.stage, "copy:verify")
        self.assertIn("已用空间", str(ctx.exception))

    def test_verify_file_count_mismatch(self):
        ssh = FakeSSH(target_count=FILE_COUNT - 1)
        with self.assertRaises(BootShrinkError) as ctx:
            copy_volume_content(ssh, "/dev/sdb", "/dev/sdc")
        self.assertEqual(ctx.exception.stage, "copy:verify")
        self.assertIn("文件数", str(ctx.exception))

    def test_verify_missing_key_path(self):
        ssh = FakeSSH(missing_key_path="etc/passwd")
        with self.assertRaises(BootShrinkError) as ctx:
            copy_volume_content(ssh, "/dev/sdb", "/dev/sdc")
        self.assertEqual(ctx.exception.stage, "copy:verify")
        self.assertIn("etc/passwd", str(ctx.exception))

    def test_target_not_smaller(self):
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError) as ctx:
            copy_volume_content(ssh, "/dev/sdc", "/dev/sdc")
        self.assertEqual(ctx.exception.stage, "copy:inspect")


class TestWaitForSshPort(unittest.TestCase):
    """wait_for_ssh_port：真实本地 TCP 服务成功 / 关着的端口超时。"""

    def test_open_port(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
        server.listen(1)
        stop = threading.Event()

        def _serve():
            while not stop.is_set():
                try:
                    server.settimeout(0.2)
                    conn, _ = server.accept()
                    conn.sendall(b"SSH-2.0-test\r\n")
                    conn.close()
                except socket.timeout:
                    pass
                except OSError:
                    break

        thread = threading.Thread(target=_serve, daemon=True)
        thread.start()
        try:
            self.assertTrue(wait_for_ssh_port(
                "127.0.0.1", port=port, timeout_seconds=5,
                interval_seconds=0.1))
        finally:
            stop.set()
            server.close()

    def test_closed_port(self):
        # 探测顺序统一口径（记录 → 默认端口 → 22）：用假连接器
        # 避免本机 22/默认端口真开着时误判成功。
        calls, fake = self._fake_connector(set())
        with patch("oci.boot_shrink.socket.create_connection", fake):
            with self.assertRaises(BootShrinkError) as ctx:
                wait_for_ssh_port(FAKE_IP, port=59999,
                                  timeout_seconds=1,
                                  interval_seconds=0.1)
        self.assertEqual(ctx.exception.stage, "verify-ssh")
        self.assertIn((FAKE_IP, 59999), calls)

    def _fake_connector(self, open_ports):
        """按端口开/关伪造 socket.create_connection，记录探测顺序。"""
        calls = []

        def _connect(address, timeout=None):
            calls.append(address)
            _host, port = address
            if port in open_ports:
                sock = MagicMock()
                sock.recv.return_value = b"SSH-2.0-test\r\n"
                return sock
            raise OSError(f"Connection refused: {port}")

        return calls, _connect

    def test_default_probes_default_port_first(self):
        # DD 加固过的实例 SSH 在默认端口：默认不传端口时先探默认端口，通了
        # 立刻返回，不再探 22（v2.35.2：以前默认只探 22，DD 实例即使
        # 正常开机也会 300 秒超时）。
        calls, fake = self._fake_connector({DD_SSH_PORT})
        with patch("oci.boot_shrink.socket.create_connection", fake):
            self.assertTrue(wait_for_ssh_port(
                FAKE_IP, timeout_seconds=5, interval_seconds=0.1))
        self.assertEqual(calls, [(FAKE_IP, DD_SSH_PORT)])

    def test_default_falls_back_to_22(self):
        # 默认端口不通、22 通（未加固的实例）：先探默认端口再探 22，通了
        # 即返回。
        calls, fake = self._fake_connector({22})
        with patch("oci.boot_shrink.socket.create_connection", fake):
            self.assertTrue(wait_for_ssh_port(
                FAKE_IP, timeout_seconds=5, interval_seconds=0.1))
        self.assertEqual(calls, [(FAKE_IP, DD_SSH_PORT), (FAKE_IP, 22)])

    def test_default_both_closed_times_out(self):
        calls, fake = self._fake_connector(set())
        with patch("oci.boot_shrink.socket.create_connection", fake):
            with self.assertRaises(BootShrinkError) as ctx:
                wait_for_ssh_port(FAKE_IP, timeout_seconds=1,
                                  interval_seconds=0.1)
        self.assertEqual(ctx.exception.stage, "verify-ssh")
        self.assertIn(f"{DD_SSH_PORT}/22", str(ctx.exception))
        self.assertTrue(all(port in (DD_SSH_PORT, 22)
                            for _host, port in calls))
        self.assertIn((FAKE_IP, DD_SSH_PORT), calls)
        self.assertIn((FAKE_IP, 22), calls)

    def test_explicit_port_first_then_fallback(self):
        # P1 统一口径：记录端口先探，通了立刻返回；记录端口不通
        # 时回落默认端口 → 22（不再只探记录端口卡死）。
        calls, fake = self._fake_connector({2222})
        with patch("oci.boot_shrink.socket.create_connection", fake):
            self.assertTrue(wait_for_ssh_port(
                FAKE_IP, port=2222, timeout_seconds=5,
                interval_seconds=0.1))
        self.assertEqual(calls, [(FAKE_IP, 2222)])
        calls, fake = self._fake_connector({22})
        with patch("oci.boot_shrink.socket.create_connection", fake):
            self.assertTrue(wait_for_ssh_port(
                FAKE_IP, port=2222, timeout_seconds=5,
                interval_seconds=0.1))
        self.assertEqual(calls, [(FAKE_IP, 2222),
                                 (FAKE_IP, DD_SSH_PORT),
                                 (FAKE_IP, 22)])

    def test_probe_order_constant(self):
        # 探测顺序与 web/ssh.py 的 INSTANCE_SSH_PORTS 一致：先默认端口再 22。
        self.assertEqual(SHRINK_SSH_PORTS, (DD_SSH_PORT, 22))


def _no_mutating_calls(cli):
    """缩容失败时“什么都没改”的断言：只读的 volume-attachment list
    查询（第 ① 步认盘核对用）不算改动；拆盘/换盘/开机/删盘一律不许有。"""
    mutating_heads = {
        ("compute", "volume-attachment", "detach"),
        ("compute", "boot-volume-attachment", "attach"),
        ("compute", "instance", "action"),
        ("bv", "boot-volume", "delete"),
        ("bv", "boot-volume-backup", "delete"),
    }
    for call in cli.calls:
        if tuple(call[:3]) in mutating_heads:
            return False
        if call[:3] == list(_ShrinkCli.REPLACE_HEAD):
            return False
    return True


def _run_shrink(cli, ssh, **kwargs):
    """跑 shrink_boot_volume 全流程（SSH 端口探测默认 mock 成功）。"""
    kwargs.setdefault("delete_backup", False)
    with patch("oci.boot_shrink.time.sleep"), \
            patch("oci.boot_shrink.wait_for_ssh_port",
                  return_value=True) as mock_port:
        result = shrink_boot_volume(
            cli, FAKE_COMPARTMENT, FAKE_INSTANCE, FAKE_BV_NEW,
            FAKE_BV_OLD, FAKE_BACKUP, FAKE_HELPER, ssh, 47, **kwargs)
    return result, mock_port


class TestShrinkHappyPath(unittest.TestCase):
    """shrink_boot_volume 全流程：预检 → 复制 → 拆盘 → 换盘 → 开机
    验证 → 删旧盘 → 删备份。"""

    def test_full_flow_with_backup_delete(self):
        cli = _ShrinkCli()
        ssh = FakeSSH()
        steps = []
        result, mock_port = _run_shrink(
            cli, ssh, delete_backup=True, on_step=steps.append)
        self.assertEqual(result["old_boot_volume_id"], FAKE_BV_OLD)
        self.assertEqual(result["new_boot_volume_id"], FAKE_BV_NEW)
        self.assertFalse(result["rolled_back"])
        self.assertTrue(result["old_volume_deleted"])
        self.assertTrue(result["backup_deleted"])
        self.assertEqual(result["public_ip"], FAKE_IP)
        self.assertEqual(result["target_size_gb"], 47)
        self.assertEqual(cli.instance_state, "RUNNING")
        self.assertEqual(cli.attached_boot_volume_id, FAKE_BV_NEW)
        mock_port.assert_called_once_with(FAKE_IP, port=None)
        self.assertEqual(len(steps), 7)
        for i, text in enumerate(steps):
            self.assertTrue(text.startswith("①②③④⑤⑥⑦"[i]),
                            f"step {i} should start with a circled number")
        # Order: detach both data disks -> native replace -> start -> delete old volume -> delete backup. 顺序：拆两数据盘 → 原生换盘 → 开机 → 删旧盘 → 删备份。
        heads = [tuple(c[:3]) for c in cli.calls]
        detach_i = [i for i, h in enumerate(heads)
                    if h == ("compute", "volume-attachment", "detach")]
        self.assertEqual(len(detach_i), 2)
        replace_i = heads.index(tuple(_ShrinkCli.REPLACE_HEAD))
        start_i = [i for i, c in enumerate(cli.calls)
                   if c[:3] == ["compute", "instance", "action"]
                   and "START" in c][0]
        vol_del_i = heads.index(("bv", "boot-volume", "delete"))
        backup_del_i = heads.index(("bv", "boot-volume-backup", "delete"))
        self.assertLess(max(detach_i), replace_i)
        self.assertLess(replace_i, start_i)
        self.assertLess(start_i, vol_del_i)
        self.assertLess(vol_del_i, backup_del_i)
        # The deleted volume is the old one; the deleted backup is the safety-net backup. 删的是旧盘；删的备份是安全网备份。
        self.assertIn(FAKE_BV_OLD, cli.calls[vol_del_i])
        self.assertIn(FAKE_BACKUP, cli.calls[backup_del_i])
        # Both data disks were detached via volume-attachment (not boot-volume-attachment). 两数据盘都经 volume-attachment 拆下。
        detach_args = [cli.calls[i] for i in detach_i]
        self.assertIn(FAKE_VOL_ATT_OLD, detach_args[0])
        self.assertIn(FAKE_VOL_ATT_NEW, detach_args[1])
        boot_detaches = [c for c in cli.calls
                         if c[:3] == ["compute", "boot-volume-attachment",
                                      "detach"]]
        self.assertEqual(boot_detaches, [])
        # No UUID anywhere in the SSH commands (the two disks share partition UUIDs). SSH 命令里没有任何 UUID（两盘分区 UUID 相同）。
        self.assertFalse(any("UUID" in c for c in ssh.commands))
        # Singapore totals: 194GB before (47 + 100 + 47), 141GB after (47 + 47 + 47). 新加坡总量：缩前 194GB（47+100+47），缩后 141GB（47+47+47）。
        self.assertEqual(47 + 100 + 47, 194)
        self.assertEqual(47 + 47 + 47, 141)
        self.assertEqual(194 - (100 - 47), 141)

    def test_default_flags_keep_backup(self):
        cli = _ShrinkCli()
        ssh = FakeSSH()
        steps = []
        result, _ = _run_shrink(cli, ssh, on_step=steps.append)
        self.assertTrue(result["old_volume_deleted"])
        self.assertFalse(result["backup_deleted"])
        self.assertEqual(len(steps), 6)
        backup_deletes = [c for c in cli.calls
                          if c[:3] == ["bv", "boot-volume-backup",
                                       "delete"]]
        self.assertEqual(backup_deletes, [])

    def test_expected_public_ip_checked(self):
        cli = _ShrinkCli()
        ssh = FakeSSH()
        result, _ = _run_shrink(cli, ssh,
                                expected_public_ip=FAKE_IP)
        self.assertEqual(result["public_ip"], FAKE_IP)


class TestShrinkPrechecks(unittest.TestCase):
    """前置校验：任一项不通过都不动实例、不碰 helper 磁盘。"""

    def test_instance_not_stopped(self):
        cli = _ShrinkCli(instance_state="RUNNING")
        ssh = FakeSSH()
        with self.assertRaises(ValueError) as ctx:
            _run_shrink(cli, ssh)
        self.assertIn("已停止", str(ctx.exception))
        self.assertEqual(cli.calls, [])
        self.assertEqual(ssh.commands, [])

    def test_backup_not_available(self):
        cli = _ShrinkCli(backup_state="CREATING")
        ssh = FakeSSH()
        with self.assertRaises(ValueError) as ctx:
            _run_shrink(cli, ssh)
        self.assertIn("AVAILABLE", str(ctx.exception))
        self.assertEqual(ssh.commands, [])

    def test_new_size_not_target(self):
        cli = _ShrinkCli(new_size=50)
        ssh = FakeSSH()
        with self.assertRaises(ValueError) as ctx:
            _run_shrink(cli, ssh)
        self.assertIn("目标容量", str(ctx.exception))

    def test_new_size_not_smaller(self):
        cli = _ShrinkCli(old_size=47, new_size=47)
        ssh = FakeSSH()
        with self.assertRaises(ValueError) as ctx:
            _run_shrink(cli, ssh)
        self.assertIn("不小于旧盘", str(ctx.exception))

    def test_helper_disk_not_found(self):
        # OCI 侧查不到新旧盘挂在 helper 上的记录：第 ① 步直接拒绝，
        # 什么都没拆、没换、没开机（只读的挂载关系查询不算改动）。
        cli = _ShrinkCli(no_volume_attachments=True)
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError) as ctx:
            _run_shrink(cli, ssh)
        self.assertEqual(ctx.exception.stage, "resolve-devices")
        self.assertIn("拒绝执行", str(ctx.exception))
        self.assertTrue(_no_mutating_calls(cli))
        self.assertFalse(any(c.startswith("dd if=") for c in ssh.commands))

    def test_extra_same_size_disk_ignored_by_mapping(self):
        # P0-9 回归：helper 上多一块同容量（47G）的闲置盘 sdd，旧的
        # 纯容量认盘会在新盘候选里报出 sdc 与 sdd 两个而失败；映射核对
        # 按 OCID → device 定位，sdd 直接被忽略，全流程照常成功，
        # dd 的源与目标仍是 sdb → sdc。
        cli = _ShrinkCli()
        ssh = FakeSSH(extra_47g_disk=True)
        result, _ = _run_shrink(cli, ssh)
        self.assertEqual(result["new_boot_volume_id"], FAKE_BV_NEW)
        self.assertEqual(cli.attached_boot_volume_id, FAKE_BV_NEW)
        dds = [c for c in ssh.commands if c.startswith("dd if=")]
        self.assertEqual(len(dds), 1)
        self.assertIn("dd if=/dev/sdb of=/dev/sdc", dds[0])
        self.assertFalse(any("of=/dev/sdd" in c for c in ssh.commands))

    def test_missing_device_field_blocks_shrink(self):
        # 挂载记录存在但没有 device 字段：无法定位设备，拒绝执行。
        cli = _ShrinkCli(no_device=True)
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError) as ctx:
            _run_shrink(cli, ssh)
        self.assertEqual(ctx.exception.stage, "resolve-devices")
        self.assertIn("device", str(ctx.exception))
        self.assertTrue(_no_mutating_calls(cli))
        self.assertFalse(any(c.startswith("dd if=") for c in ssh.commands))

    def test_used_space_exceeds_target(self):
        cli = _ShrinkCli()
        ssh = FakeSSH(source_used=BYTES_SDC + 1)
        with self.assertRaises(BootShrinkError) as ctx:
            _run_shrink(cli, ssh)
        self.assertEqual(ctx.exception.stage, "precheck")
        self.assertIn("放不下", str(ctx.exception))
        self.assertTrue(_no_mutating_calls(cli))


class TestShrinkCopyFailure(unittest.TestCase):
    """复制失败：实例未做任何改动，消息里写明，无需回滚。"""

    def test_copy_failure_leaves_instance_untouched(self):
        cli = _ShrinkCli()
        ssh = FakeSSH(fail="dd")
        with self.assertRaises(BootShrinkError) as ctx:
            _run_shrink(cli, ssh)
        err = ctx.exception
        self.assertEqual(err.stage, "copy:copy")
        self.assertFalse(err.rolled_back)
        self.assertIn("未做任何改动", str(err))
        self.assertIn("无需回滚", str(err))
        # No replace / start / delete happened. 没换盘、没开机、没删盘。
        self.assertTrue(_no_mutating_calls(cli))
        self.assertEqual(cli.instance_state, "STOPPED")


class TestShrinkDetachFailure(unittest.TestCase):
    """拆盘失败：不继续换盘，实例未动。"""

    def test_detach_failure(self):
        cli = _ShrinkCli(fail_detach=True)
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError) as ctx:
            _run_shrink(cli, ssh)
        self.assertEqual(ctx.exception.stage, "detach")
        replaces = [c for c in cli.calls
                    if c[:3] == _ShrinkCli.REPLACE_HEAD]
        self.assertEqual(replaces, [])
        self.assertEqual(cli.instance_state, "STOPPED")


class TestShrinkRollback(unittest.TestCase):
    """换盘/开机失败：尽力把旧盘换回去并恢复停机，rolled_back 如实报告。"""

    def test_replace_failure_rolls_back(self):
        cli = _ShrinkCli(fail_replace=True)
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError) as ctx:
            _run_shrink(cli, ssh)
        err = ctx.exception
        self.assertEqual(err.stage, "set-boot-volume")
        # The replace failed cleanly, so the old disk is still attached:
        # rollback checks the live attachment first and skips the pointless
        # replace-back, reporting rolled_back=True (the instance is already
        # back on the old disk and STOPPED). 换盘干净失败，旧盘本来就挂着：
        # 回滚先查实时挂载关系，跳过无意义的换回调用，rolled_back 如实为
        # True（实例本来就在旧盘上且已停机）。旧的断言（两次 replace、回滚
        # 也失败）是回滚查挂载关系之前的行为，2026-12-06 已过时。
        replaces = [c for c in cli.calls
                    if c[:3] == _ShrinkCli.REPLACE_HEAD]
        self.assertEqual(len(replaces), 1)
        self.assertIn(FAKE_BV_NEW, replaces[0])
        self.assertTrue(err.rolled_back)
        self.assertEqual(cli.instance_state, "STOPPED")
        # No old-volume or backup delete after a failed shrink. 缩容失败后不删旧盘、不删备份。
        self.assertFalse(any(c[:3] == ("bv", "boot-volume", "delete")
                             for c in cli.calls))
        self.assertFalse(any(c[:3] == ("bv", "boot-volume-backup",
                                       "delete")
                             for c in cli.calls))

    def test_replace_failure_after_attach_rolls_back(self):
        cli = _ShrinkCli(fail_replace_after_attach=True)
        ssh = FakeSSH()
        # First replace "fails" after attaching the new volume; the rollback replace then succeeds (the fake only fails the first replace call pattern is not stateful, so emulate by allowing the second replace: use fail_replace_after_attach only once via a wrapper). 第一次 replace 在挂上新盘后“失败”；回滚 replace 需要成功——假 CLI 的 fail 标志不是一次性的，这里直接验证报错与回滚尝试发生。
        with self.assertRaises(BootShrinkError) as ctx:
            _run_shrink(cli, ssh)
        err = ctx.exception
        self.assertEqual(err.stage, "set-boot-volume")
        replaces = [c for c in cli.calls
                    if c[:3] == _ShrinkCli.REPLACE_HEAD]
        self.assertGreaterEqual(len(replaces), 2)
        self.assertIn(FAKE_BV_OLD, replaces[1])

    def test_ssh_port_failure_rolls_back(self):
        cli = _ShrinkCli()
        ssh = FakeSSH()
        with patch("oci.boot_shrink.time.sleep"), \
                patch("oci.boot_shrink.wait_for_ssh_port",
                      side_effect=BootShrinkError(
                          "SSH 端口未响应", stage="verify-ssh")):
            with self.assertRaises(BootShrinkError) as ctx:
                shrink_boot_volume(
                    cli, FAKE_COMPARTMENT, FAKE_INSTANCE, FAKE_BV_NEW,
                    FAKE_BV_OLD, FAKE_BACKUP, FAKE_HELPER, ssh, 47)
        err = ctx.exception
        self.assertEqual(err.stage, "verify-ssh")
        self.assertTrue(err.rolled_back)
        # The instance was started, then rolled back to STOPPED with the old volume. 实例已开机，随后回滚到停机 + 旧盘。
        self.assertEqual(cli.instance_state, "STOPPED")
        self.assertEqual(cli.attached_boot_volume_id, FAKE_BV_OLD)
        self.assertFalse(any(c[:3] == ("bv", "boot-volume", "delete")
                             for c in cli.calls))
        self.assertFalse(any(c[:3] == ("bv", "boot-volume-backup",
                                       "delete")
                             for c in cli.calls))

    def test_ip_change_rolls_back(self):
        cli = _ShrinkCli()
        ssh = FakeSSH()
        with self.assertRaises(BootShrinkError) as ctx:
            _run_shrink(cli, ssh, expected_public_ip="203.0.113.99")
        err = ctx.exception
        self.assertEqual(err.stage, "verify-ip")
        self.assertIn("公网 IP 变了", str(err))
        self.assertTrue(err.rolled_back)
        self.assertEqual(cli.instance_state, "STOPPED")
        self.assertEqual(cli.attached_boot_volume_id, FAKE_BV_OLD)


class TestShrinkSwapVerify(unittest.TestCase):
    """第 ④ 步回读校验（v2.35.2）+ 第 ⑤ 步 SSH 端口透传。

    2026-12-06 第 5 次缩容：面板日志称第 ④ 步成功，事后 OCI 实查
    旧盘仍挂着——换盘调用成功返回不等于 OCI 里真的换了。"""

    def test_step4_readback_failure_blocks_step5(self):
        # replace 调成功了但挂载关系仍是旧盘（never_attach_new 模拟）：
        # set_boot_volume 内部轮询这里用桩顶过去（模拟“轮询当时以为
        # 挂上了”），第 ④ 步末尾的独立回读必须发现旧盘仍挂着并报错，
        # 实例绝不能开机、绝不能删盘。
        cli = _ShrinkCli(never_attach_new=True)
        ssh = FakeSSH()
        stub = {"boot-volume-id": FAKE_BV_NEW,
                "lifecycle-state": "ATTACHED"}
        with patch("oci.boot_shrink.time.sleep"), \
                patch("oci.boot_shrink.wait_for_ssh_port",
                      return_value=True), \
                patch("oci.boot_shrink.wait_for_boot_volume_attachment",
                      return_value=stub):
            with self.assertRaises(BootShrinkError) as ctx:
                shrink_boot_volume(
                    cli, FAKE_COMPARTMENT, FAKE_INSTANCE, FAKE_BV_NEW,
                    FAKE_BV_OLD, FAKE_BACKUP, FAKE_HELPER, ssh, 47)
        err = ctx.exception
        self.assertEqual(err.stage, "set-boot-volume")
        self.assertIn("换盘未生效", str(err))
        self.assertIn(FAKE_BV_OLD, str(err))
        self.assertIn(FAKE_BV_NEW, str(err))
        self.assertTrue(err.rolled_back)
        # The instance was never started (no START action) and stays STOPPED. 实例根本没开机，仍停机。
        starts = [c for c in cli.calls
                  if c[:3] == ["compute", "instance", "action"]
                  and "START" in c]
        self.assertEqual(starts, [])
        self.assertEqual(cli.instance_state, "STOPPED")
        self.assertEqual(cli.attached_boot_volume_id, FAKE_BV_OLD)
        self.assertFalse(any(c[:3] == ("bv", "boot-volume", "delete")
                             for c in cli.calls))
        self.assertFalse(any(c[:3] == ("bv", "boot-volume-backup",
                                       "delete")
                             for c in cli.calls))

    def test_shrink_passes_explicit_ssh_port(self):
        # 调用方指定 ssh_port 时，第 ⑤ 步只探该端口（优先实例记录里
        # 存的端口）。
        cli = _ShrinkCli()
        ssh = FakeSSH()
        _result, mock_port = _run_shrink(cli, ssh, ssh_port=2222)
        mock_port.assert_called_once_with(FAKE_IP, port=2222)
        self.assertEqual(cli.attached_boot_volume_id, FAKE_BV_NEW)
        self.assertEqual(cli.instance_state, "RUNNING")


class TestShrinkDeleteFlags(unittest.TestCase):
    """删盘/删备份的开关：删失败只警告；备份只在开机验证通过、
    且旧盘已删（或已尝试删）之后才删。"""

    def test_old_volume_delete_failure_still_succeeds(self):
        cli = _ShrinkCli(fail_delete_volume=True)
        ssh = FakeSSH()
        result, _ = _run_shrink(cli, ssh, delete_backup=True)
        self.assertFalse(result["old_volume_deleted"])
        # The backup delete was still attempted after the old-volume delete was attempted. 旧盘删失败（已尝试）后，备份删除仍会尝试。
        self.assertTrue(result["backup_deleted"])
        self.assertFalse(result["rolled_back"])

    def test_backup_delete_failure_still_succeeds(self):
        cli = _ShrinkCli(fail_delete_backup=True)
        ssh = FakeSSH()
        result, _ = _run_shrink(cli, ssh, delete_backup=True)
        self.assertTrue(result["old_volume_deleted"])
        self.assertFalse(result["backup_deleted"])
        self.assertFalse(result["rolled_back"])

    def test_keep_old_volume_skips_backup_delete(self):
        # delete_old_volume=False means the old-volume step never runs, so the backup (whose deletion is sequenced after that step) is not deleted either. delete_old_volume=False 时旧盘删除步骤没跑，备份也不删（顺序锚点未到）。
        cli = _ShrinkCli()
        ssh = FakeSSH()
        steps = []
        result, _ = _run_shrink(cli, ssh, delete_old_volume=False,
                                delete_backup=True, on_step=steps.append)
        self.assertFalse(result["old_volume_deleted"])
        self.assertFalse(result["backup_deleted"])
        self.assertEqual(len(steps), 5)
        backup_deletes = [c for c in cli.calls
                          if c[:3] == ("bv", "boot-volume-backup",
                                       "delete")]
        self.assertEqual(backup_deletes, [])


if __name__ == "__main__":
    unittest.main()
