#!/usr/bin/env python3
"""磁盘模块：启动盘（Boot Volume）与块存储卷（Block Volume）管理。

原创实现，参考 OCI CLI 公开命令（oci bv ...）编写。
所有函数都接受一个 oci.client.OCIClient 对象作为第一个参数。
读操作（列表/详情/挂载关系）走 OCI Python SDK 直调，不起 CLI 子进程；
写操作（扩容/改 VPU/删除）仍走官方 OCI CLI。

安全说明（重要）：
  - 本模块不读取、不打印、不外传 API 私钥。认证全部由 OCI CLI 自己读
    配置文件（~/oci_config，旧部署回退 ~/.oci/config）与 key_file
    完成，私钥只在本地用于请求签名。
  - 配置区在文件顶端，真实 OCID / fingerprint 一律用占位符，绝不写进代码。
  - 写操作（resize_boot_volume / delete_boot_volume）只在用户明确要求时调用；
    本模块不做任何自动删除或扩容。

用法示例（占位符）：
    from oci.client import OCIClient
    from oci.volume import list_boot_volumes, total_boot_volume_gb
    cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
    volumes = list_boot_volumes(cli, "ocid1.tenancy.oc1..xxxxxxxx")
    print(total_boot_volume_gb(cli, "ocid1.tenancy.oc1..xxxxxxxx"))
"""

# ================= 配置区（改这里） =================
# Default compartment OCID (placeholder). The root compartment is the tenancy OCID. 默认 compartment OCID（占位符）。根 compartment 就是 tenancy OCID。
DEFAULT_COMPARTMENT_ID = "ocid1.tenancy.oc1..xxxxxxxx"
# Default region (e.g. ap-singapore-1 / us-sanjose-1 / us-chicago-1). 默认区域（如 ap-singapore-1 / us-sanjose-1 / us-chicago-1）。
DEFAULT_REGION = "ap-singapore-1"
# Free quota: the total block-storage volume + boot volume capacity cap (GB) for Always Free accounts. 免费额度：Always Free 账号的块存储卷 + 启动盘总容量上限（GB）。
# total_boot_volume_gb()'s return value is used with the quota module; do not exceed this number. total_boot_volume_gb() 的返回值配合 quota 模块用，不要超过这个数。
FREE_BOOT_VOLUME_GB = 200
# Valid boot volume VPU (performance units per GB) values: 10 = default (balanced), 20 = high performance, 30 = ultra-high performance (OCI only accepts these three). 启动盘 VPU（每 GB 的性能单位）的有效值：10=默认（平衡）、20=高性能、30=超高性能（OCI 只认这三档）。
VALID_VPUS_PER_GB = (10, 20, 30)

import re  # noqa: E402

from oci import _rust  # noqa: E402
# =====================================================


def _extract_data(result):
    """从 cli.run() 的返回值里取出数据列表/字典。

    list 类命令返回 {"data": [...]}，get 类命令返回 {"data": {...}}；
    兼容直接返回 list / dict 的情况。
    """
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


def _simplify_boot_volume(item):
    """把启动盘原始 JSON 精简为常用字段。

    availability-domain 也保留：查挂载关系时
    `compute boot-volume-attachment list` 必须按 AD 查询。
    """
    simplified = {
        "id": item.get("id"),
        "display-name": item.get("display-name"),
        "size-in-gbs": item.get("size-in-gbs"),
        "lifecycle-state": item.get("lifecycle-state"),
        "availability-domain": item.get("availability-domain"),
        # Creation time (used by the web disk list's timeCreated column; None when the API does not return it). 创建时间（Web 磁盘列表的 timeCreated 列用；API 未返回时为 None）。
        "time-created": item.get("time-created"),
    }
    # A boot volume resource itself carries no instance-id, but if the API ever returns that field, it is kept here as a fallback for orphan-volume detection. 启动盘资源本身不带 instance-id，但如果 API 将来返回该字段，这里会一并保留，供孤儿盘判断做兜底。
    if item.get("instance-id"):
        simplified["instance-id"] = item["instance-id"]
    # VPU (performance units per GB): kept when the API returns it, to show the current value in "改 VPU". VPU（每 GB 的性能单位）：API 返回时保留，供“改 VPU”显示当前值。
    if item.get("vpus-per-gb") is not None:
        simplified["vpus-per-gb"] = item["vpus-per-gb"]
    return simplified


def _simplify_volume(item):
    """把块存储卷原始 JSON 精简为常用字段。"""
    return {
        "id": item.get("id"),
        "display-name": item.get("display-name"),
        "size-in-gbs": item.get("size-in-gbs"),
        "lifecycle-state": item.get("lifecycle-state"),
    }


def simplify_boot_volumes(items):
    """把启动盘原始列表精简为常用字段（纯函数，不调 OCI）。

    供 Web 层共享缓存用：缓存存原始列表，各端点按需精简，避免重复调 SDK。
    """
    return [_simplify_boot_volume(item) for item in items]


def list_boot_volumes(cli, compartment_id):
    """列出指定 compartment 下的所有启动盘（SDK 直调）。

    返回精简列表，每项含 id、display-name、size-in-gbs、lifecycle-state、
    availability-domain，以及 instance-id（仅当 API 返回该字段时才有）。
    """
    items = cli.sdk_list_boot_volumes(compartment_id) or []
    return simplify_boot_volumes(items)


def get_boot_volume(cli, boot_volume_id):
    """查单个启动盘的详情（SDK 直调）。

    返回启动盘的完整详情字典。OCID 不存在时抛 NotFoundError。
    """
    return cli.sdk_get_boot_volume(boot_volume_id)


def list_volumes(cli, compartment_id):
    """列出指定 compartment 下的所有块存储卷（SDK 直调）。

    返回精简列表，每项含 id、display-name、size-in-gbs、lifecycle-state。
    """
    items = cli.sdk_list_volumes(compartment_id) or []

    def _py():
        return [_simplify_volume(item) for item in items]

    # SDK 列表（IO）在 dispatch 前；精简判定双跑
    # batch32/simplify_volumes。item 非 dict 只走 Python。
    if _rust.dict_items(items):
        slim = _rust.items_subset(
            items, ("id", "display-name", "size-in-gbs",
                    "lifecycle-state"))
        if _rust.plain(slim):
            return _rust.dispatch(
                "batch32", "simplify_volumes", {"items": slim}, _py)
    return _py()


def resize_boot_volume(cli, boot_volume_id, size_in_gbs):
    """启动盘扩容。

    对应命令：oci bv boot-volume update --boot-volume-id <OCID>
              --size-in-gbs <GB>

    注意：
      - 只能扩不能缩：新容量必须大于当前容量，否则 OCI 会报错。
      - 扩完只改了云盘大小，系统里还要跑 resize2fs（ext4）或
        相应的文件系统扩容命令才生效，否则 df 看到的还是旧容量。
      - 扩容是写操作，调用前请确认目标盘与容量无误。

    返回更新后的启动盘详情字典。
    """
    # 写护栏扳机 batch32/validate_resize：判定后 Python 才调
    # OCI 扩容。int() 转换失败时真实实现抛原始 ValueError/
    # TypeError（非自定义文案），故转换形态不合规只走 Python；
    # repr 复杂形态同样只走 Python。
    def _py():
        size = int(size_in_gbs)
        if size <= 0:
            return [False,
                    f"size_in_gbs 必须为正整数，收到 {size_in_gbs!r}"]
        return [True, size]

    convertible = isinstance(size_in_gbs, (int, float, bool)) \
        and _rust.plain(size_in_gbs) or (
            _rust.ascii_str(size_in_gbs)
            and re.fullmatch(
                r"[ \t]*[+-]?[0-9](?:_?[0-9])*[ \t]*",
                size_in_gbs) is not None)
    if convertible:
        ok, size = _rust.dispatch(
            "batch32", "validate_resize", {"size": size_in_gbs}, _py)
        if not ok:
            raise ValueError(size)
    else:
        size = int(size_in_gbs)
        if size <= 0:
            raise ValueError(
                f"size_in_gbs 必须为正整数，收到 {size_in_gbs!r}")
    result = cli.run(["bv", "boot-volume", "update",
                      "--boot-volume-id", boot_volume_id,
                      "--size-in-gbs", str(size),
                      # --force is required: without it the OCI CLI asks for interactive confirmation, and a subprocess with no stdin to answer hangs until timeout (the same problem as instance scale-up/down). --force 必加：不加时 OCI CLI 会交互确认，subprocess 无 stdin 应答会一直挂到超时（同类问题见实例升降配）。
                      "--force"])
    return _extract_data(result)


def update_boot_volume_vpus(cli, boot_volume_id, vpus_per_gb):
    """修改启动盘 VPU（每 GB 的性能单位）。

    对应命令：oci bv boot-volume update --boot-volume-id <OCID>
              --vpus-per-gb <N> --force

    有效值只有 10 / 20 / 30（见 VALID_VPUS_PER_GB）：10 是默认
    （平衡性能），20 高性能，30 超高性能。其他值抛 ValueError。
    --force 必加：不加时 OCI CLI 会交互确认，subprocess 无 stdin
    应答会一直挂到超时（同 resize_boot_volume）。

    注意：改 VPU 不影响盘上数据，只改性能档位；高档位可能产生
    费用（超出免费层时），调用前请确认。
    返回更新后的启动盘详情字典。
    """
    # 写护栏扳机 batch32/validate_vpus；repr 复杂形态只走 Python。
    def _py():
        try:
            vpus = int(vpus_per_gb)
        except (TypeError, ValueError):
            return [False,
                    f"vpus_per_gb 必须是整数，收到 {vpus_per_gb!r}"]
        if vpus not in VALID_VPUS_PER_GB:
            return [False, f"vpus_per_gb 必须是 {VALID_VPUS_PER_GB} "
                           f"之一，收到 {vpus}"]
        return [True, vpus]

    if vpus_per_gb is None or isinstance(
            vpus_per_gb, (int, bool)) and _rust.plain(vpus_per_gb) \
            or (_rust.ascii_str(vpus_per_gb)
                and not any(c in vpus_per_gb for c in "'\"\\")
                and all(0x20 <= ord(c) < 0x7F for c in vpus_per_gb)):
        ok, vpus = _rust.dispatch(
            "batch32", "validate_vpus", {"value": vpus_per_gb}, _py)
        if not ok:
            raise ValueError(vpus)
    else:
        ok, vpus = _py()
        if not ok:
            raise ValueError(vpus)
    result = cli.run(["bv", "boot-volume", "update",
                      "--boot-volume-id", boot_volume_id,
                      "--vpus-per-gb", str(vpus),
                      "--force"])
    return _extract_data(result)


def delete_boot_volume(cli, boot_volume_id):
    """删除启动盘。

    对应命令：oci bv boot-volume delete --boot-volume-id <OCID> --force

    注意：
      - 只能删未附加的盘：挂在实例上的启动盘（IN-USE 状态）删不掉，
        必须先终止实例（或先分离）才能删除。
      - 删了不可恢复：启动盘删除后数据永久丢失，调用前请再三确认。
      - 本函数不做任何二次确认，调用方应在用户明确同意后才调用。

    删除成功返回 None（OCI CLI 无输出）。
    """
    return cli.run(["bv", "boot-volume", "delete",
                    "--boot-volume-id", boot_volume_id,
                    "--force"])


def list_boot_volume_attachments(cli, compartment_id, availability_domain,
                                 include_id=False):
    """列出指定 compartment + 可用域下的启动盘挂载关系（SDK 直调）。

    注意：该查询在 compute 服务下（bv 组没有这个操作），且
    --availability-domain 是必填参数。

    返回精简列表，每项含 boot-volume-id、instance-id、lifecycle-state
    （ATTACHED / ATTACHING / DETACHING / DETACHED）。
    include_id=True 时每项额外含挂载记录自身的 id（attachmentId，
    Web 磁盘列表用；默认不带，保持原有精简形状不变）。
    """
    items = cli.sdk_list_boot_volume_attachments(
        compartment_id, availability_domain) or []

    def _py():
        simplified = []
        for item in items:
            entry = {
                "boot-volume-id": item.get("boot-volume-id"),
                "instance-id": item.get("instance-id"),
                "lifecycle-state": item.get("lifecycle-state"),
            }
            if include_id:
                entry["id"] = item.get("id")
            simplified.append(entry)
        return simplified

    # SDK 列表（IO）在 dispatch 前；精简判定双跑
    # batch32/simplify_attachments。item 非 dict 只走 Python。
    if _rust.dict_items(items):
        slim = _rust.items_subset(
            items, ("id", "boot-volume-id", "instance-id",
                    "lifecycle-state"))
        if _rust.plain(slim):
            return _rust.dispatch(
                "batch32", "simplify_attachments",
                {"items": slim, "include_id": bool(include_id)}, _py)
    return _py()


def list_orphan_boot_volumes(cli, compartment_id):
    """列出孤儿启动盘：AVAILABLE 状态且无对应实例的盘。

    释放实例时如果保留了引导卷（--preserve-boot-volume true，OCI 的默认
    行为），启动盘会留下来，既占免费额度又容易被遗忘。本函数找出这些盘，
    方便用户清理。

    判断标准（实测修正，2026-11-23）：
      - 不能只看 lifecycle-state：启动盘没有 IN-USE 状态，挂在运行中
        实例上的盘同样是 AVAILABLE（新加坡 3 台在跑实例的启动盘实测
        全是 AVAILABLE）。只按 AVAILABLE 判断会把正常在用的盘全误判
        成孤儿。
      - 正确做法是查挂载关系：孤儿盘 = AVAILABLE 状态，且在
        boot-volume-attachment 列表里没有任何 ATTACHED / ATTACHING
        记录，且没有 instance-id 字段（兜底）。
    """
    volumes = list_boot_volumes(cli, compartment_id)
    # Check the attachment relation per availability domain where the boot volume actually lives (attachment list requires the AD). 按启动盘实际所在的 AD 逐个查挂载关系（attachment list 必须带 AD）。
    attachments = []
    for ad in {v.get("availability-domain") for v in volumes if v.get("availability-domain")}:
        attachments.extend(
            list_boot_volume_attachments(cli, compartment_id, ad))

    def _py():
        attached_ids = {
            att.get("boot-volume-id") for att in attachments
            if att.get("lifecycle-state") in ("ATTACHED", "ATTACHING")}
        return [v for v in volumes
                if v.get("lifecycle-state") == "AVAILABLE"
                and v.get("id") not in attached_ids
                and not v.get("instance-id")]

    # 列表 IO 在 dispatch 前；孤儿判定双跑 batch32/orphan_volumes
    # （只读判定，删除仍由调用方确认后 Python 执行）。
    if _rust.plain(volumes) and _rust.plain(attachments):
        return _rust.dispatch(
            "batch32", "orphan_volumes",
            {"volumes": volumes, "attachments": attachments}, _py)
    return _py()


def total_boot_volume_gb(cli, compartment_id):
    """返回该 compartment 下所有启动盘的总 GB 数。

    统计除 TERMINATING / TERMINATED 之外的全部启动盘：免费额度的 200GB
    上限按所有块存储卷 + 启动盘的总容量计算，挂在实例上的盘同样
    占用额度（实测：挂在运行中实例上的启动盘也是 AVAILABLE 状态，
    启动盘没有 IN-USE 状态）。已删除（TERMINATED）与删除中
    （TERMINATING）的盘不占额度，要排除——否则圣何塞这种删过盘的
    账号会把已删除的盘也算进去（2026-11-23 协调员复核发现）。
    配合 quota 模块判断当前已用多少免费额度。
    如只想看可清理的孤儿盘容量，改用 list_orphan_boot_volumes()
    再对 size-in-gbs 求和。
    """
    volumes = list_boot_volumes(cli, compartment_id)

    def _py():
        return sum(v.get("size-in-gbs") or 0 for v in volumes
                   if v.get("lifecycle-state")
                   not in ("TERMINATING", "TERMINATED"))

    # 列表 IO 在 dispatch 前；额度求和判定双跑 batch32/total_gb。
    # size 非数字（真实实现求和抛错、规格按 0）只走 Python。
    slim = _rust.items_subset(
        volumes, ("size-in-gbs", "lifecycle-state"))
    if _rust.plain(slim) and all(
            row["size-in-gbs"] is None
            or isinstance(row["size-in-gbs"], (int, float))
            for row in slim):
        return _rust.dispatch(
            "batch32", "total_gb", {"volumes": slim}, _py)
    return _py()
