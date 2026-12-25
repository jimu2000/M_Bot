#!/usr/bin/env python3
"""batch35 pure spec: oci/rescue decisions (VERSION 3.42). Synthetic IPs only."""
import ipaddress


def _get(item, key):
    return item.get(key) if isinstance(item, dict) else None


def _items(v):
    return v if isinstance(v, list) else []


def _num(v):
    """Numeric value or 0 (bool counts 1/0); non-numeric approx 0."""
    if isinstance(v, bool):
        return int(v)
    return v if isinstance(v, (int, float)) else 0


def parse_tftp_node(raw):
    s = str(raw or "").strip()
    if not s:
        return None
    try:
        ipaddress.ip_address(s)
    except ValueError:
        return None
    return s


def volume_quota(used, needed):
    used, needed = _num(used), _num(needed)
    remaining = 200 - used
    return {"ok": remaining >= needed, "used_gb": used,
            "remaining_gb": remaining, "needed_gb": needed}


def backups_by_source(backups, volume_id):
    return [b for b in _items(backups)
            if _get(b, "boot-volume-id") == volume_id]


def delete_safety(backups, volume_id):
    src = backups_by_source(backups, volume_id)
    warning = ""
    if src:
        names = "、".join(str(_get(b, "display-name") or _get(b, "id") or "")
                           for b in src)
        warning = (f"该启动盘是 {len(src)} 个备份的源盘（{names}）。"
                   "删除后源盘数据永久丢失，这些备份本身仍可用于安全恢复"
                   "或从备份新建实例，但无法再从源盘增量备份。")
    return {"is_backup_source": bool(src), "backups": src,
            "warning": warning}


def delete_guard(confirm, allow_source, is_source, warning):
    if not confirm:
        return [False, "删除启动盘需要确认：请传 confirm=true"]
    if is_source and not allow_source:
        return [False,
                f"已拦截：{warning}确认要删请显式传 allow_backup_source=true。"]
    return [True, {"deleted": True, "was_backup_source": bool(is_source)}]


def is_orphan_volume(detail, attached_ids):
    vid = _get(detail, "id")
    if not vid or vid in _items(attached_ids):
        return False
    sd = _get(detail, "source-details")
    return isinstance(sd, dict) and sd.get("type") == "bootVolumeBackup"


def orphan_total_gb(orphans):
    return sum(_num(_get(o, "size-in-gbs")) for o in _items(orphans))


def infer_arch(arch, shape):
    a = str(arch or "").strip().lower()
    if a in ("amd", "x86_64", "x86-64", "amd64"):
        return "amd"
    if a in ("arm", "arm64", "aarch64"):
        return "arm"
    s = str(shape or "").strip()
    if "A1" in s:
        return "arm"
    if s.startswith("VM.Standard.E"):
        return "amd"
    return None


def efi_commands(arch, shape, tftp_server):
    cmds = ["FS0:", "ls", "ifconfig -s eth0 dhcp", "ping 8.8.8.8"]
    inferred = infer_arch(arch, shape)
    if inferred == "amd":
        files = ["netboot.xyz.efi"]
    elif inferred == "arm":
        files = ["netboot.xyz-arm64.efi"]
    else:
        files = ["netboot.xyz.efi", "netboot.xyz-arm64.efi"]
    server = str(tftp_server) if tftp_server else "<TFTP节点IP>"
    for f in files:
        cmds.append(f"tftp {server} {f}")
        cmds.append(f)
    return cmds


COST_NOTE = ("代价：新实例有新的 OCID 与新的公网 IP（旧 IP 不继承），"
             "旧实例无法复活，终止旧实例前请确认数据已迁移。")


def diskless_plan(detail, instance_id, has_boot, backups):
    name = _get(detail, "display-name") or instance_id
    avail = [b for b in _items(backups)
             if _get(b, "lifecycle-state") == "AVAILABLE"]
    if has_boot:
        can = False
        message = (f"实例「{name}」当前挂着启动盘，不需要无盘救机。"
                   "系统砖了请走 Netboot 向导；要恢复系统请走安全恢复。")
    elif not avail:
        can = False
        message = (f"实例「{name}」没有挂载启动盘，且当前没有任何可用备份，"
                   "无法凭空恢复。只能新建实例重装系统（数据无法找回）。"
                   "以后请先给启动盘建备份。")
    else:
        can = True
        message = (f"实例「{name}」没有挂载启动盘，原实例无法原地救回。"
                   f"可从以下 {len(avail)} 个可用备份新建一台实例"
                   "（恢复成盘 → launch 新实例，复用原 SSH 密钥）。")
    return {"instance_id": instance_id, "instance_name": name,
            "instance_state": _get(detail, "lifecycle-state"),
            "has_boot_volume": bool(has_boot), "backups": avail,
            "can_rebuild": can, "message": message, "cost_note": COST_NOTE}


def dispatch(op, inp):
    g = inp.get
    if op == "parse_tftp_node":
        return parse_tftp_node(g("raw"))
    if op == "volume_quota":
        return volume_quota(g("used"), g("needed"))
    if op == "backups_by_source":
        return backups_by_source(g("backups"), g("volume_id"))
    if op == "delete_safety":
        return delete_safety(g("backups"), g("volume_id"))
    if op == "delete_guard":
        return delete_guard(g("confirm"), g("allow_source"),
                            g("is_source"), g("warning"))
    if op == "is_orphan_volume":
        return is_orphan_volume(g("detail"), g("attached_ids"))
    if op == "orphan_total_gb":
        return orphan_total_gb(g("orphans"))
    if op == "infer_arch":
        return infer_arch(g("arch"), g("shape"))
    if op == "efi_commands":
        return efi_commands(g("arch"), g("shape"), g("tftp_server"))
    if op == "diskless_plan":
        return diskless_plan(g("detail"), g("instance_id"),
                             g("has_boot"), g("backups"))
    raise ValueError(op)
