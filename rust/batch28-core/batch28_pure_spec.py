#!/usr/bin/env python3
"""Reconstructed pure-logic spec: oci/boot_shrink (VERSION 3.42).
Mirror of老大 spec text; ambiguities noted in SPEC.md. Fake devices only.
"""

GIB = 1024 ** 3
TREE_CHARS = "│├└─|- "


def _float(v):
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def matches_size(actual, size_gb):
    a = _float(actual)
    s = _float(size_gb)
    if a is None or s is None:
        return False
    gib = s * GIB
    if abs(a - gib) <= max(GIB, 0.02 * gib):
        return True
    dec = s * 1000 ** 3
    if abs(a - dec) <= 0.001 * dec:
        return True
    return False


def parse_lsblk(text):
    out = []
    for line in str(text or "").splitlines():
        line = line.rstrip()
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            size = int(parts[1])
        except ValueError:
            continue
        out.append({
            "name": parts[0].lstrip(TREE_CHARS),
            "size_bytes": size,
            "type": parts[2],
            "fstype": parts[3] if len(parts) > 3 else "",
            "mountpoint": parts[4] if len(parts) > 4 else "",
        })
    return out


def _cand_text(cands):
    if not cands:
        return "无"
    return ", ".join(f"/dev/{c.get('name')}（{c.get('size_bytes')} 字节）"
                     for c in cands)


def resolve_devices(entries, old_gb, new_gb):
    if old_gb == new_gb:
        return [False,
                f"新旧盘容量相同（{old_gb}GB），无法按磁盘大小区分，"
                "请用不同容量的目标盘或人工指定设备路径。",
                None]
    entries = [e for e in (entries or []) if isinstance(e, dict)]
    disks = [e for e in entries if e.get("type") == "disk"]

    def free(disk):
        name = str(disk.get("name") or "")
        return not any(e.get("mountpoint")
                       and str(e.get("name") or "").startswith(name)
                       for e in entries)

    free_disks = [d for d in disks if free(d)]
    old_c = [d for d in free_disks if matches_size(d.get("size_bytes"), old_gb)]
    if len(old_c) != 1:
        return [False,
                f"在 helper 上找不到唯一的旧盘（{old_gb}GB，未挂载）："
                f"候选 {_cand_text(old_c)}。请确认旧盘已挂到 helper 上且未挂载。",
                None]
    new_c = [d for d in free_disks if matches_size(d.get("size_bytes"), new_gb)]
    if len(new_c) != 1:
        return [False,
                f"在 helper 上找不到唯一的新盘（{new_gb}GB，未挂载）："
                f"候选 {_cand_text(new_c)}。请确认新盘已挂到 helper 上且未挂载。",
                None]
    return [True, f"/dev/{old_c[0].get('name')}",
            f"/dev/{new_c[0].get('name')}"]


def pick_root_partition(parts):
    parts = [p for p in (parts or []) if isinstance(p, dict)]

    def size(p):
        v = _float(p.get("size_bytes"))
        return v if v is not None else 0

    preferred = [p for p in parts
                 if p.get("fstype") in ("ext4", "xfs", "btrfs")]
    pool = preferred or [p for p in parts if p.get("fstype")]
    if not pool:
        return None
    return max(pool, key=size)


def dd_commands(src, dst, nbytes, max_bytes):
    n = int(nbytes) if _float(nbytes) is not None else 0
    if n <= 0:
        return [False, "复制字节数必须为正数"]
    block = 1048576
    full, rem = divmod(n, block)
    cmds = []
    if full:
        cmds.append(f"dd if={src} of={dst} bs=1M count={full} "
                    "conv=fsync status=none")
    if rem and (max_bytes is None or (full + 1) * block <= max_bytes):
        cmds = [f"dd if={src} of={dst} bs=1M count={full + 1} "
                "conv=fsync status=none"]
    elif rem:
        if rem % 512:
            return [False,
                    f"尾部 {rem} 字节不是 512 的倍数，无法用 bs=512 补齐"]
        cmds.append(
            f"dd if={src} of={dst} bs=512 skip={full * 2048} "
            f"seek={full * 2048} count={rem // 512} "
            "conv=fsync,notrunc status=none")
    return [True, cmds]


def sh_quote(text):
    return "'" + str(text).replace("'", "'\\''") + "'"


def parse_fs_size(text):
    count = None
    size = None
    for line in str(text or "").splitlines():
        s = line.strip()
        for prefix, which in (("Block count:", "count"),
                              ("Block size:", "size")):
            if s.startswith(prefix):
                try:
                    value = int(s[len(prefix):].strip().split()[0])
                except (ValueError, IndexError):
                    continue
                if which == "count":
                    count = value
                else:
                    size = value
    if count is None or size is None:
        return None
    return count * size


def ssh_result(exit_code, stdout, stderr, step):
    if exit_code == 0:
        return [True, stdout or "", stderr or ""]
    detail = str(stderr or stdout or "").strip()
    msg = f"helper 命令失败（{step}）：退出码 {exit_code}"
    if detail:
        msg += f"，{detail[:200]}"
    return [False, msg]


def dispatch(op, inp):
    if op == "matches_size":
        return matches_size(inp.get("actual"), inp.get("size_gb"))
    if op == "parse_lsblk":
        return parse_lsblk(inp.get("text"))
    if op == "resolve_devices":
        return resolve_devices(inp.get("entries"), inp.get("old_gb"),
                               inp.get("new_gb"))
    if op == "pick_root_partition":
        return pick_root_partition(inp.get("parts"))
    if op == "dd_commands":
        return dd_commands(inp.get("src"), inp.get("dst"),
                           inp.get("nbytes"), inp.get("max_bytes"))
    if op == "sh_quote":
        return sh_quote(inp.get("text"))
    if op == "parse_fs_size":
        return parse_fs_size(inp.get("text"))
    if op == "ssh_result":
        return ssh_result(inp.get("exit_code"), inp.get("stdout"),
                          inp.get("stderr"), inp.get("step"))
    raise ValueError(f"unknown op {op}")
