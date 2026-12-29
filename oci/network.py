#!/usr/bin/env python3
"""网络模块：VNIC、公网 IP、内网 IP 管理（“换 IP”等功能）。

全部函数接受一个 OCIClient 对象作为第一个参数。
读接口走 OCI Python SDK 直调（cli.sdk_*，进程内 HTTP，不起 CLI 子进程）；
写操作（create / assign / delete / change）仍走 client.run()（OCI CLI）。

安全说明（重要）：
  - 本模块不读取、不打印、不外传 API 私钥。认证全部由 OCI CLI 自己读
    配置文件（~/oci_config，旧部署回退 ~/.oci/config）与 key_file
    完成，私钥只在本地用于请求签名。
  - 配置区在文件顶端，真实 OCID / IP 一律用占位符，绝不写进代码。
  - 写操作（create / assign / delete / change）会改动真实资源：换 IP 会
    断掉正在跑的服务，删 IP 会让实例失联。不要对生产实例随手执行，
    本项目的单元测试一律用 mock，不碰真实 API。

用法示例（占位符）：
    from oci.client import OCIClient
    from oci.network import get_public_ip, list_vnics
    cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
    ip = get_public_ip(cli, "ocid1.instance.oc1..xxxxxxxx")
"""

from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import logging
import time

from oci import _rust

logger = logging.getLogger(__name__)

# One reused pool for public-IP lookup parallelism. Creating a ThreadPoolExecutor
# per list refresh paid thread startup/teardown overhead for mostly I/O-bound OCI
# calls; the idle threads here stay below the existing five-way lookup width.
_IP_POOL = ThreadPoolExecutor(max_workers=5, thread_name_prefix="public-ip")

# ================= 配置区（改这里） =================
# Default display name when change_public_ip() creates a reserved IP. change_public_ip() 创建保留 IP 时的默认显示名。
DEFAULT_CHANGED_IP_NAME = "changed-ip"
# lifetime when creating a reserved IP: RESERVED (a reserved IP survives instance termination); EPHEMERAL is an ephemeral IP that is released with the instance — do not use it for IP changes. 创建保留 IP 时的 lifetime：RESERVED（保留 IP，实例释放后仍保留）；EPHEMERAL 是临时 IP，随实例释放而释放，换 IP 场景不要用。
RESERVED_LIFETIME = "RESERVED"
EPHEMERAL_LIFETIME = "EPHEMERAL"
# change_public_ip() 里 create / unassign / delete / assign 单步失败时
# 的重试次数与退避基数（秒）：OCI 瞬时失败常见，重试后仍失败即报错，
# 不无限重试。旧 IP 只在新 IP 绑成功后才删对象（保留 IP 先解绑回池，
# 绑失败可绑回去），重试耗尽仍失败时报错里写明旧 IP 状态。
CHANGE_IP_STEP_RETRIES = 3
CHANGE_IP_STEP_RETRY_DELAY_SECONDS = 0.3
# wait_for_public_ip() waits for a just-launched instance to get a public IP: the VNIC may have no IP yet right after creation, so check every 3s for up to 60s (waiting only 9s after a grab often missed the IP, and the notice would say "获取中" and never be re-sent). wait_for_public_ip() 等刚开出的实例分配公网 IP：VNIC 刚建好时可能还没 IP，3 秒查一次、最多等 60 秒（实测：抢机后只等 9 秒经常拿不到 IP，通知里写“获取中”后就再也不补发）。
BOOT_IP_WAIT_TIMEOUT_SECONDS = 60
BOOT_IP_WAIT_INTERVAL_SECONDS = 5
# ensure_ipv6_for_subnet() 在 VCN 没有 Internet Gateway 时新建一个所用的显示名。Display name for the Internet Gateway created by ensure_ipv6_for_subnet() when the VCN has none.
IPV6_INTERNET_GATEWAY_NAME = "igw-ipv6"
# ensure_ipv6_for_instance() 等主 VNIC 挂上的超时与轮询间隔：实例刚建好
# 时主 VNIC 可能还没挂上（ddtest3 实测：创建后 2 秒去查就报“没有主
# VNIC”然后放弃，实例最后一直没拿到 IPv6）。IPv6 不能跑在 IPv4 前面、
# 不能比网卡先到：先等网卡，每 5 秒查一次、最多等 60 秒，等不到再报
# 错。IPv6 is slower than the VNIC: wait for the primary VNIC to appear
# (poll every 5s, up to 60s) instead of failing on the first check.
IPV6_VNIC_WAIT_TIMEOUT_SECONDS = 60
IPV6_VNIC_WAIT_INTERVAL_SECONDS = 5
# 创建实例时“公网 IP”三选一（网页创建页与机器人开机表单共用，见
# oci/grabber.py 与 web/routes/create.py）：ephemeral = 自动分配临
# 时 IP（默认，现有行为）；reserved_existing = 用一个已有的保留 IP；
# reserved_new = 新建一个保留 IP 并使用。后两种建机时不分配临时 IP
# （launch 传 --assign-public-ip false），实例 RUNNING 后立即把保留
# IP 绑到主 VNIC 的主内网 IP 上（见 bind_reserved_ip）。
PUBLIC_IP_MODE_EPHEMERAL = "ephemeral"
PUBLIC_IP_MODE_RESERVED_EXISTING = "reserved_existing"
PUBLIC_IP_MODE_RESERVED_NEW = "reserved_new"
PUBLIC_IP_MODES = (PUBLIC_IP_MODE_EPHEMERAL,
                   PUBLIC_IP_MODE_RESERVED_EXISTING,
                   PUBLIC_IP_MODE_RESERVED_NEW)
# bind_reserved_ip() 等主 VNIC 与主内网 IP 出现的最长等待（秒）与轮询
# 间隔（秒）：与 IPv6 的等网卡逻辑同款（实例刚建好时主 VNIC 可能还没
# 挂上，第一下查不到不能直接报错，要轮询等）。
RESERVED_IP_VNIC_WAIT_TIMEOUT_SECONDS = 60
RESERVED_IP_VNIC_WAIT_INTERVAL_SECONDS = 5
# bind_reserved_ip() 新建保留 IP 时的默认显示名（调用方没传时用；
# Grabber 传实例名 + "-ip"，见 oci/grabber.py）。
NEW_RESERVED_IP_DISPLAY_NAME = "mbot-reserved-ip"
# =====================================================


def _data(result):
    """从 cli.run() 的返回值里取出 data 字段。

    OCI CLI 的 list/get 命令返回 {"data": ...}；少数命令直接返回列表或
    字典，做一层兼容。
    """
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


def list_vnics(cli, instance_id, compartment_id=None):
    """列实例的 VNIC（SDK 直调，复现 CLI list-vnics 的组合）。

    返回精简列表，每项含：vnic id、display-name、public-ip、private-ip、
    is-primary。compartment_id 传了可省一次查实例详情的调用。
    """
    vnics = cli.sdk_list_vnics(instance_id,
                               compartment_id=compartment_id) or []

    def _py():
        return [{
            "id": v.get("id"),
            "display-name": v.get("display-name"),
            "public-ip": v.get("public-ip"),
            "private-ip": v.get("private-ip"),
            "is-primary": v.get("is-primary"),
        } for v in vnics]

    # SDK 列表（IO）在 dispatch 前；精简判定双跑
    # batch37/simplify_vnics。item 非 dict 只走 Python。
    if _rust.dict_items(vnics):
        slim = _rust.items_subset(
            vnics, ("id", "display-name", "public-ip",
                    "private-ip", "is-primary"))
        if _rust.plain(slim):
            return _rust.dispatch(
                "batch37", "simplify_vnics", {"items": slim}, _py)
    return _py()


def get_public_ip(cli, instance_id, compartment_id=None):
    """返回实例主 VNIC 的公网 IPv4，没有则返回 None。"""
    for vnic in list_vnics(cli, instance_id,
                           compartment_id=compartment_id):
        if vnic.get("is-primary"):
            return vnic.get("public-ip")
    return None


def wait_for_public_ip(cli, instance_id, timeout_seconds=None,
                       interval_seconds=None):
    """轮询等一台实例分配公网 IPv4（刚开出时 VNIC 可能还没 IP）。

    查到就返回 IP；超时返回 None。单次查询异常按无 IP 处理继续等，
    绝不抛异常（调用方是通知流程，不能让查 IP 拖垮开机通知）。
    timeout_seconds / interval_seconds 不传时用配置区默认值。
    """
    timeout = (BOOT_IP_WAIT_TIMEOUT_SECONDS if timeout_seconds is None
               else timeout_seconds)
    interval = (BOOT_IP_WAIT_INTERVAL_SECONDS if interval_seconds is None
                else interval_seconds)
    deadline = time.monotonic() + timeout
    while True:
        try:
            ip = get_public_ip(cli, instance_id)
        except Exception:  # noqa: BLE001 - 查询失败按无 IP 处理继续等
            ip = None
        if ip:
            return ip
        if time.monotonic() >= deadline:
            return None
        time.sleep(interval)


def attach_public_ips(cli, instances, max_workers=5):
    """并行给实例精简列表补 public-ip 字段（原地修改并返回同一列表）。

    每台查主 VNIC 的公网 IPv4（get_public_ip），写入
    inst["public-ip"]。TERMINATED / TERMINATING 的实例跳过不查
    （已无 VNIC，直接记 None）；单台查询失败（异常）或无公网 IP
    时该台记 None，不抛异常，不让一台实例拖垮整个列表。
    max_workers 控制并行度（默认 5；OCI CLI 调用是 subprocess，
    并行安全）。
    """
    todo = []
    for idx, inst in enumerate(instances):
        state = (inst.get("lifecycle-state") or "").upper()
        if state in ("TERMINATED", "TERMINATING") or not inst.get("id"):
            inst["public-ip"] = None
        else:
            todo.append(idx)
    if not todo:
        return instances

    def _fetch(idx):
        try:
            return get_public_ip(cli, instances[idx]["id"])
        except Exception:  # noqa: BLE001 - 单台失败记 None，不拖垮列表
            return None

    ips = list(_IP_POOL.map(_fetch, todo))
    for idx, ip in zip(todo, ips):
        instances[idx]["public-ip"] = ip
    return instances


def attach_public_ips_bulk(cli, instances, compartment_id, max_workers=5,
                           attachments=None, ip_map=None):
    """批量给实例精简列表补 public-ip（返回与输入等长的 IP 列表）。

    与 attach_public_ips 的逐台查法不同：先一次 compartment 级
    list-vnic-attachments（不按实例过滤）拿到全部挂载关系，再按
    实例分发、每台只查自己 VNIC 的详情（get-vnic）。实例列表页
    从 1 + 2N 次 SDK 调用降到 2 + N 次（N 为实例数），冷缓存时
    少一次 TLS 握手 + 签名 + 解析；实例越多省得越多。

    第 7 轮：attachments / ip_map 传了就直接用，不再调 SDK——
    web 层从共享缓存（web.oci_cache）里取，命中时 0 次 SDK 调用。
    attachments 是 sdk_list_vnic_attachments 的原始返回值；
    ip_map 是 {vnic-id: {"is-primary": bool, "public-ip": str|None}}
    （cached_vnic_public_ips 的返回值）。只传其一时，另一半仍走
    旧的 SDK 路径；都不传时行为与以前完全一致。

    语义与 get_public_ip 一致：返回主 VNIC（is-primary）的公网
    IPv4，没有主 VNIC 时返回 None。TERMINATED / TERMINATING 的
    实例不查（直接记 None）；单台查询失败（异常、VNIC 已删 404
    等）该台记 None，不拖垮整个列表。批量挂载列表本身失败时回
    退到逐台 get_public_ip（与旧路径完全一致的结果），绝不因
    优化本身让列表页报错。
    max_workers 控制并行度（默认 5）。
    """
    todo = []
    results = [None] * len(instances)
    for idx, inst in enumerate(instances):
        state = (inst.get("lifecycle-state") or "").upper()
        if state in ("TERMINATED", "TERMINATING") or not inst.get("id"):
            results[idx] = None
        else:
            todo.append(idx)
    if not todo:
        return results

    def _fetch_one(idx):
        try:
            return get_public_ip(cli, instances[idx]["id"], compartment_id)
        except Exception:  # noqa: BLE001 - 单台失败记 None，不拖垮列表
            return None

    if attachments is None:
        try:
            attachments = cli.sdk_list_vnic_attachments(compartment_id) or []
        except Exception:  # noqa: BLE001 - 批量列表失败，回退逐台查
            ips = list(_IP_POOL.map(_fetch_one, todo))
            for idx, ip in zip(todo, ips):
                results[idx] = ip
            return results

    by_instance = {}
    for att in attachments:
        iid = att.get("instance-id")
        vnic_id = att.get("vnic-id")
        if iid and vnic_id:
            by_instance.setdefault(iid, []).append(vnic_id)

    if ip_map is not None:
        # 缓存路径：直接查映射，不调 get-vnic。语义与下面 _fetch_bulk
        # 完全一致：取该实例 VNIC 里第一个主 VNIC 的公网 IP，主 VNIC
        # 本身无 IP 时返回 None。映射里缺失的 VNIC 按非主 VNIC 处理。
        for idx in todo:
            ip = None
            for vnic_id in by_instance.get(instances[idx]["id"]) or []:
                info = ip_map.get(vnic_id) or {}
                if info.get("is-primary"):
                    ip = info.get("public-ip")
                    break
            results[idx] = ip
        return results

    def _fetch_bulk(idx):
        try:
            vnic_ids = by_instance.get(instances[idx]["id"]) or []
            for vnic_id in vnic_ids:
                vnic = cli.sdk_get_vnic(vnic_id) or {}
                if vnic.get("is-primary"):
                    return vnic.get("public-ip")
            return None
        except Exception:  # noqa: BLE001 - 单台失败记 None，不拖垮列表
            return None

    ips = list(_IP_POOL.map(_fetch_bulk, todo))
    for idx, ip in zip(todo, ips):
        results[idx] = ip
    return results


def get_vnic(cli, vnic_id):
    """查 VNIC 详情（SDK 直调）。

    返回完整的 VNIC 详情字典。VNIC 不存在时抛 NotFoundError
    （OCI 返回 NotAuthorizedOrNotFound，client 已分类）。
    """
    return cli.sdk_get_vnic(vnic_id)


def list_public_ips(cli, compartment_id, availability_domain=None):
    """列公网 IP（SDK 直调）。

    返回精简列表，每项含：id、ip-address、lifetime、lifecycle-state、
    assigned-entity（绑定的 VNIC / 私有 IP 的 OCID，没有则为 None）。

    注意：不传 availability_domain 时用 REGION 作用域，返回区域级公网 IP
    （保留 IP）。实例的临时公网 IP 是可用区级的，不会出现在 REGION 结果里；
    要列临时 IP 需传 availability_domain，此时用 AVAILABILITY_DOMAIN 作用域。
    """
    ips = cli.sdk_list_public_ips(
        compartment_id, availability_domain=availability_domain) or []
    return [{
        "id": ip.get("id"),
        "ip-address": ip.get("ip-address"),
        "lifetime": ip.get("lifetime"),
        "lifecycle-state": ip.get("lifecycle-state"),
        "assigned-entity": ip.get("assigned-entity-id"),
        "display-name": ip.get("display-name"),
    } for ip in ips]


def list_unbound_reserved_ips(cli, compartment_id):
    """列该区域/账号下未绑定的保留 IP（创建页“使用已有保留 IP”下拉用）。

    REGION 作用域（不传 availability_domain）只返回保留 IP；再筛
    lifetime=RESERVED 且未分配（assigned-entity 为空）。返回每项含
    id、ip-address、display-name。临时 IP 是可用区级的，不会出现在
    REGION 结果里，不用再过滤 lifetime。
    """
    return [ip for ip in list_public_ips(cli, compartment_id)
            if ip.get("lifetime") == RESERVED_LIFETIME
            and not ip.get("assigned-entity")]


def create_reserved_ip(cli, compartment_id, display_name):
    """创建保留公网 IP（oci network public-ip create --lifetime RESERVED）。

    返回 (新 IP 的 OCID, IP 地址) 二元组。
    注意：保留 IP 每租户有 2 个免费额度（绑在运行中的实例上免费）；
    超出额度或长期不绑实例的才收费，不用了及时删除。
    """
    result = cli.run(["network", "public-ip", "create",
                      "--compartment-id", compartment_id,
                      "--lifetime", RESERVED_LIFETIME,
                      "--display-name", display_name])
    data = _data(result) or {}
    return data.get("id"), data.get("ip-address")


def assign_public_ip(cli, public_ip_id, private_ip_id):
    """把保留 IP 绑到指定内网 IP 上（oci network public-ip update）。

    注意：该内网 IP 上不能已有公网 IP，否则 OCI 报 409 Conflict；
    换 IP 时须先把旧 IP 解绑/删除（见 change_public_ip：保留 IP
    先解绑回池、绑上新 IP 后再删旧对象；临时 IP 只能先删）。
    返回更新后的公网 IP 详情字典。
    """
    result = cli.run(["network", "public-ip", "update",
                      "--public-ip-id", public_ip_id,
                      "--private-ip-id", private_ip_id])
    return _data(result)


def unassign_public_ip(cli, public_ip_id):
    """把一个保留 IP 从它当前绑定的内网 IP 上解绑（不删除对象）。

    OCI CLI 的正式解绑写法（见 OCI CLI 文档 network public-ip
    update）：--private-ip-id 传空字符串即解绑，解绑后该保留 IP
    回到池里（lifecycle-state 变 AVAILABLE），之后可重新绑定或
    删除；临时 IP 不能解绑（只能删除，见 change_public_ip）。
    返回更新后的公网 IP 详情字典。
    """
    result = cli.run(["network", "public-ip", "update",
                      "--public-ip-id", public_ip_id,
                      "--private-ip-id", ""])
    return _data(result)


def bind_reserved_ip(cli, compartment_id, instance_id, reserved_ip_id=None,
                     display_name=None):
    """把一个保留 IP 绑到实例主 VNIC 的主内网 IP 上（创建时选保留 IP 用）。

    调用方（oci/grabber.py）建机时传 --assign-public-ip false，实例
    RUNNING 后立即调本函数；IPv6 分配不受影响（另走 ensure_ipv6）。

    reserved_ip_id 传了：用已有的保留 IP。先核实它存在且未绑定：
    不存在/已删时抛 ValueError（请重新选择）；已被别的实例占用时也
    抛 ValueError（竞态：用户选完后被别人先绑走了，绝不静默回落到
    临时 IP）。已绑到本实例主内网 IP 时视为成功（幂等：同一轮抢机
    因响应丢失复用了同名实例时，重复绑定不再报错）。
    reserved_ip_id 不传：新建一个保留 IP 再绑（display_name 不传时
    用配置区默认值）；新建后绑定失败时顺手删掉刚建的 IP，不留孤儿
    保留 IP（用户自己选的已有 IP 绝不删）。

    主 VNIC 不是创建瞬间就挂上的：先轮询等主 VNIC 与主内网 IP 出现
    （默认最多 60 秒、每 5 秒查一次，与 IPv6 的等网卡逻辑同款），
    等不到抛 RuntimeError。绑定失败（OCI 报错，如 409）抛
    ValueError，文案写明原因，调用方据此让任务直接失败。
    返回绑上的保留 IP 地址字符串。
    """
    created_here = False
    if reserved_ip_id is None:
        reserved_ip_id, address = create_reserved_ip(
            cli, compartment_id,
            display_name or NEW_RESERVED_IP_DISPLAY_NAME)
        if not reserved_ip_id:
            raise RuntimeError("新建保留 IP 后未返回 OCID")
        created_here = True
    else:
        known = {ip.get("id"): ip for ip in
                 list_public_ips(cli, compartment_id)}
        target = known.get(reserved_ip_id)
        if target is None:
            raise ValueError(
                f"保留 IP {reserved_ip_id} 不存在或已被删除，"
                "请重新选择一个未绑定的保留 IP")
        address = target.get("ip-address")
        if target.get("lifetime") != RESERVED_LIFETIME:
            raise ValueError(
                f"保留 IP {address or reserved_ip_id} 不是保留 IP"
                "（lifetime 不是 RESERVED），请重新选择")
    try:
        deadline = (time.monotonic()
                    + RESERVED_IP_VNIC_WAIT_TIMEOUT_SECONDS)
        primary_vnic = None
        primary_private = None
        while True:
            try:
                primary_vnic = get_primary_vnic(
                    cli, instance_id, compartment_id=compartment_id)
                primary_private = get_primary_private_ip(
                    cli, primary_vnic["id"])
                break
            except ValueError:
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        f"实例 {instance_id} 在 "
                        f"{RESERVED_IP_VNIC_WAIT_TIMEOUT_SECONDS} 秒内"
                        "一直没有主 VNIC / 主内网 IP，"
                        "无法绑定保留 IP")
                time.sleep(RESERVED_IP_VNIC_WAIT_INTERVAL_SECONDS)
        if not created_here and address is not None:
            # 已绑到本实例时直接成功（幂等）；绑到别处时明确报错。
            # 新建的 IP 不可能已被绑定，跳过这次查询。
            bound = next(
                (ip for ip in list_public_ips(cli, compartment_id)
                 if ip.get("id") == reserved_ip_id), None)
            if bound is not None and bound.get("assigned-entity"):
                if bound["assigned-entity"] == primary_private["id"]:
                    return address
                raise ValueError(
                    f"保留 IP {address} 已被绑定到其他实例，"
                    "请重新选择一个未绑定的保留 IP")
        try:
            updated = assign_public_ip(cli, reserved_ip_id,
                                       primary_private["id"])
        except Exception as exc:
            raise ValueError(
                f"保留 IP {address or reserved_ip_id} 绑定失败：{exc}"
                "（可能刚被别人占用，请重新选择）") from exc
        bound_address = (updated or {}).get("ip-address") or address
        if not bound_address:
            raise ValueError(
                f"保留 IP {reserved_ip_id} 绑定后未返回地址")
        return bound_address
    except Exception:
        if created_here:
            try:
                delete_public_ip(cli, reserved_ip_id)
            except Exception:  # noqa: BLE001 - 清理失败不掩盖原错
                pass
        raise


def delete_public_ip(cli, public_ip_id):
    """删除公网 IP（oci network public-ip delete --force）。

    注意：删除已绑定的公网 IP 后实例立即失联，确认无误再执行。
    成功时 OCI CLI 无输出，本函数返回 None。
    """
    return cli.run(["network", "public-ip", "delete",
                    "--public-ip-id", public_ip_id, "--force"])


def get_primary_vnic(cli, instance_id, compartment_id=None):
    """返回实例的主 VNIC 字典，没有主 VNIC 时抛 ValueError。"""
    vnics = list_vnics(cli, instance_id, compartment_id=compartment_id)
    primary = next((v for v in vnics if v.get("is-primary")), None)
    if primary is None:
        raise ValueError(f"实例 {instance_id} 没有主 VNIC")
    return primary


def get_primary_private_ip(cli, vnic_id):
    """返回 VNIC 的主内网 IP 字典，没有时抛 ValueError。"""
    private_ips = list_private_ips(cli, vnic_id)
    primary = next((p for p in private_ips if p.get("is-primary")), None)
    if primary is None:
        raise ValueError(f"VNIC {vnic_id} 没有主内网 IP")
    return primary


def list_ipv6_for_vnic(cli, vnic_id):
    """查某 VNIC 上的 IPv6 列表（SDK 直调）。"""
    return cli.sdk_list_ipv6s(vnic_id) or []


def get_instance_ipv6(cli, instance_id, compartment_id=None):
    """读实例主 VNIC 上已分配的 IPv6 地址（只读，不分配）。

    延时开启 IPv6 时用：DD 完成后拿它当预期地址，核对客机里出现的
    global IPv6 与它一致。主 VNIC 还没挂上、或 VNIC 上没有 IPv6 时
    返回 None（调用方按“预期地址未知”处理，只核对任一 global 地址，
    不静默当作已对上）。
    """
    try:
        primary = get_primary_vnic(cli, instance_id,
                                   compartment_id=compartment_id)
        for item in list_ipv6_for_vnic(cli, primary.get("id")):
            address = (item or {}).get("ip-address")
            if address:
                return address
    except Exception:  # noqa: BLE001 - 读不到按无地址处理
        return None
    return None


def create_ipv6(cli, vnic_id, ip_address=None, region=None):
    """给 VNIC 分配一个 IPv6（network ipv6 create）。

    写操作：调用方应在用户确认后才调用。ip_address 可选，不传由 OCI 分配。
    region 不传时用 cli 自身的区域。返回创建后的 IPv6 详情字典。
    ip_address 传了时先用 ipaddress.IPv6Address() 严格校验格式
    （非法地址直接抛 ValueError，不送到 CLI 去）。
    """
    if ip_address is not None:
        try:
            ipaddress.IPv6Address(str(ip_address))
        except ValueError:
            raise ValueError(f"IPv6 地址格式非法：{ip_address!r}")
    args = ["network", "ipv6", "create", "--vnic-id", vnic_id]
    if ip_address:
        args += ["--ip-address", ip_address]
    return _data(cli.run(args, region=region))


def delete_ipv6(cli, ipv6_id):
    """删除（解绑）一个 IPv6（network ipv6 delete --force）。

    写操作：调用方应在用户确认后才调用。成功时 OCI CLI 无输出，返回 None。
    """
    return cli.run(["network", "ipv6", "delete",
                    "--ipv6-id", ipv6_id, "--force"])


def _pick_free_ipv6_64(vcn_ipv6_blocks, used_blocks):
    """从 VCN 的 IPv6 /56 列表里找一个未被占用的 /64；没有返回 None。

    used_blocks 是已被子网占用的 /64 字符串集合（比较前统一转成
    规范形式）。VCN 的 IPv6 前缀固定是 /56，一个 /56 含 256 个 /64。
    """
    def _py():
        used = set()
        for block in used_blocks or []:
            try:
                used.add(str(ipaddress.IPv6Network(block)))
            except ValueError:
                used.add(block)
        for block in vcn_ipv6_blocks or []:
            try:
                net = ipaddress.IPv6Network(block)
            except ValueError:
                continue
            try:
                subnets = net.subnets(new_prefix=64)
            except ValueError:
                continue
            for sub in subnets:
                text = str(sub)
                if text not in used:
                    return text
        return None

    # 纯判定双跑 batch37/pick_free_64；block 非 ASCII 字符串
    # 列表（规范化语义不同）只走 Python。
    def _blocks_ok(blocks):
        return blocks is None or (
            isinstance(blocks, (list, tuple, set, frozenset))
            and all(_rust.ascii_str(b) for b in blocks))

    if _blocks_ok(vcn_ipv6_blocks) and _blocks_ok(used_blocks):
        return _rust.dispatch(
            "batch37", "pick_free_64",
            {"vcn_blocks": list(vcn_ipv6_blocks or []),
             "used_blocks": list(used_blocks or [])}, _py)
    return _py()


def _has_ipv6_default_route(route_rules):
    """路由表里是否已有目标 ::/0 的 IPv6 默认路由。"""
    def _py():
        for rule in route_rules or []:
            if ((rule.get("destination") == "::/0")
                    and (rule.get("destination-type") or "CIDR_BLOCK")
                    == "CIDR_BLOCK"):
                return True
        return False

    # 纯判定双跑 batch37/has_default_ipv6_route；rule 非 dict
    # 只走 Python。
    if route_rules is None or _rust.dict_items(route_rules):
        slim = _rust.items_subset(
            route_rules or [], ("destination", "destination-type"))
        if _rust.plain(slim):
            return _rust.dispatch(
                "batch37", "has_default_ipv6_route",
                {"rules": slim}, _py)
    return _py()


# 子网安全列表的 IPv6 出方向放行规则：只做 egress ::/0（出方向），不做
# ingress（面板 SSH 全走 IPv4，加 IPv6 SSH 入方向会扩大暴露面、无用例）。
# 2026-12-08 IPv6 新策略第 4 层：没有这条规则，实例的 IPv6 地址即使拿
# 到了也出不去（ping6 不通）；见 ensure_ipv6_for_subnet。
_IPV6_EGRESS_RULE = {
    "destination": "::/0",
    "destination-type": "CIDR_BLOCK",
    "protocol": "all",
    "is-stateless": False,
}


def _has_ipv6_egress_rule(egress_rules):
    """安全列表的 egress 规则里是否已有 destination ::/0 + protocol all。"""
    def _py():
        for rule in egress_rules or []:
            if ((rule.get("destination") == "::/0")
                    and (rule.get("protocol") in ("all", "0", 0))):
                return True
        return False

    # 纯判定双跑 batch37/has_ipv6_egress；rule 非 dict 只走 Python。
    if egress_rules is None or _rust.dict_items(egress_rules):
        slim = _rust.items_subset(
            egress_rules or [], ("destination", "protocol"))
        if _rust.plain(slim):
            return _rust.dispatch(
                "batch37", "has_ipv6_egress", {"rules": slim}, _py)
    return _py()


def ensure_ipv6_for_subnet(cli, subnet_id, compartment_id=None,
                           region=None):
    """补齐子网的 IPv6 支持（VCN /56 → 子网 /64 → 路由表 ::/0 → 安全列表 egress ::/0）。

    创建表单的 IPv6 开关只在 launch 时加 --assign-ipv6-ip true，
    子网本身不支持 IPv6 时等于摆设；本函数在开机前把缺的层补齐，
    已配的层一律跳过（幂等）：
      1. VCN 无 IPv6 前缀 → 加一个 Oracle 分配的 GUA /56
         （一经添加不可删除、不可修改）；
      2. 子网无 IPv6 /64 → 从 VCN 的 /56 里找一个未被其他子网
         占用的 /64 设上；
      3. 子网所挂路由表无 ::/0 规则 → 找该 VCN 的 Internet Gateway
         （没有则新建一个），追加一条经 IGW 到 ::/0 的路由规则，
         原有规则原样保留；
      4. 子网的每个安全列表无 egress ::/0（protocol all）规则 →
         追加一条，入方向规则原样保留。只做 egress，不做 ingress
         （面板 SSH 全走 IPv4，加 IPv6 SSH 入方向会扩大暴露面、无
         用例）；NSG 不处理（M_Bot 建机不挂 NSG）。子网未关联安全
         列表时记 note 跳过（可能走 NSG，人工检查）。

    返回报告 dict：
    {ok, subnet_id, vcn_id, ipv6_cidr_block（子网的 /64）,
     vcn_ipv6_cidr_block（VCN 的 /56）, changed（改了哪几层：
     "vcn-ipv6" / "subnet-ipv6" / "route-ipv6" / "internet-gateway" /
     "security-list-ipv6"）, notes（中文说明）, error（成功为 None）}。
    中途失败时 ok=False，changed / notes 保留已完成的部分，
    error 说明卡在哪一层；调用方不要因此抛未分类异常。
    """
    report = {"ok": False, "subnet_id": subnet_id, "vcn_id": None,
              "ipv6_cidr_block": None, "vcn_ipv6_cidr_block": None,
              "changed": [], "notes": [], "error": None}
    try:
        subnet = cli.sdk_get_subnet(subnet_id, region=region) or {}
        if not subnet.get("id"):
            report["error"] = f"子网不存在：{subnet_id}"
            return report
        vcn_id = subnet.get("vcn-id")
        if not vcn_id:
            report["error"] = f"子网 {subnet_id} 未关联 VCN"
            return report
        report["vcn_id"] = vcn_id
        compartment = compartment_id or subnet.get("compartment-id")
        if not compartment:
            report["error"] = f"子网 {subnet_id} 没有 compartment，无法补 IPv6"
            return report
        route_table_id = subnet.get("route-table-id")

        # 第 1 层：VCN 的 IPv6 /56。Layer 1: VCN IPv6 /56.
        vcn = cli.sdk_get_vcn(vcn_id, region=region) or {}
        vcn_blocks = vcn.get("ipv6-cidr-blocks") or []
        if vcn_blocks:
            report["vcn_ipv6_cidr_block"] = vcn_blocks[0]
            report["notes"].append(
                f"VCN 已有 IPv6 前缀 {vcn_blocks[0]}，跳过")
        else:
            vcn = cli.sdk_add_ipv6_vcn_cidr(vcn_id, region=region) or {}
            vcn_blocks = vcn.get("ipv6-cidr-blocks") or []
            if not vcn_blocks:
                report["error"] = "VCN 的 IPv6 前缀分配后仍为空"
                return report
            report["vcn_ipv6_cidr_block"] = vcn_blocks[0]
            report["changed"].append("vcn-ipv6")
            report["notes"].append(
                f"已给 VCN 分配 Oracle GUA IPv6 前缀 {vcn_blocks[0]}")

        # 第 2 层：子网的 IPv6 /64。Layer 2: subnet IPv6 /64.
        subnet_block = subnet.get("ipv6-cidr-block")
        if subnet_block:
            report["ipv6_cidr_block"] = subnet_block
            report["notes"].append(
                f"子网已有 IPv6 地址段 {subnet_block}，跳过")
        else:
            others = cli.sdk_list_subnets(
                compartment, vcn_id=vcn_id, region=region) or []
            used = {s.get("ipv6-cidr-block") for s in others
                    if s.get("ipv6-cidr-block")}
            free = _pick_free_ipv6_64(vcn_blocks, used)
            if not free:
                report["error"] = (
                    f"VCN 前缀 {vcn_blocks[0]} 的 /64 已全部被占用，"
                    "无法再给子网分配 IPv6 地址段")
                return report
            updated = cli.sdk_add_ipv6_subnet_cidr(
                subnet_id, free, region=region) or {}
            report["ipv6_cidr_block"] = (
                updated.get("ipv6-cidr-block") or free)
            report["changed"].append("subnet-ipv6")
            report["notes"].append(
                f"已给子网分配 IPv6 地址段 {report['ipv6_cidr_block']}")

        # 第 3 层：路由表 ::/0。Layer 3: route table ::/0.
        if not route_table_id:
            report["error"] = f"子网 {subnet_id} 未关联路由表"
            return report
        rt = cli.sdk_get_route_table(route_table_id, region=region) or {}
        rules = list(rt.get("route-rules") or [])
        if _has_ipv6_default_route(rules):
            report["notes"].append("路由表已有 ::/0 默认路由，跳过")
        else:
            igws = cli.sdk_list_internet_gateways(
                compartment, vcn_id=vcn_id, region=region) or []
            igw = next(
                (g for g in igws
                 if (g.get("lifecycle-state") or "AVAILABLE") == "AVAILABLE"
                 and g.get("is-enabled") is not False),
                None)
            if igw is None:
                igw = cli.sdk_create_internet_gateway(
                    compartment, vcn_id,
                    display_name=IPV6_INTERNET_GATEWAY_NAME,
                    region=region) or {}
                if not igw.get("id"):
                    report["error"] = "Internet Gateway 创建后仍无 OCID"
                    return report
                report["changed"].append("internet-gateway")
                report["notes"].append(
                    "VCN 没有 Internet Gateway，已新建一个")
            new_rules = list(rules) + [{
                "destination": "::/0",
                "destination-type": "CIDR_BLOCK",
                "network-entity-id": igw["id"],
                "route-type": "STATIC",
            }]
            cli.sdk_update_route_table(route_table_id, new_rules,
                                       region=region)
            report["changed"].append("route-ipv6")
            report["notes"].append(
                "路由表已追加 ::/0 默认路由（经 Internet Gateway）")

        # 第 4 层：安全列表 egress ::/0。Layer 4: security-list egress ::/0.
        # 没有这条规则，实例的 IPv6 地址即使拿到了也出不去（ping6 不通）。
        # 每个安全列表单独处理：已有规则跳过，没有才追加并写后复核。
        sl_ids = list(subnet.get("security-list-ids") or [])
        if not sl_ids:
            report["notes"].append(
                "子网未关联安全列表，跳过 IPv6 出方向规则检查"
                "（可能走 NSG，请人工检查）")
        for sl_id in sl_ids:
            sl = _data(cli.run([
                "network", "security-list", "get",
                "--security-list-id", sl_id])) or {}
            egress = list(sl.get("egress-security-rules") or [])
            if _has_ipv6_egress_rule(egress):
                report["notes"].append(
                    f"安全列表 {sl_id} 已有 IPv6 出方向规则，跳过")
                continue
            desired = egress + [dict(_IPV6_EGRESS_RULE)]
            cli.run([
                "network", "security-list", "update",
                "--security-list-id", sl_id,
                "--egress-security-rules", json.dumps(desired),
                "--force"])
            verify = _data(cli.run([
                "network", "security-list", "get",
                "--security-list-id", sl_id])) or {}
            if not _has_ipv6_egress_rule(
                    verify.get("egress-security-rules") or []):
                report["error"] = (
                    f"安全列表 {sl_id} 更新后复核失败："
                    "IPv6 出方向规则未生效")
                return report
            report["changed"].append("security-list-ipv6")
            report["notes"].append(
                f"安全列表 {sl_id} 已追加 IPv6 出方向规则（::/0）")
        report["ok"] = True
        return report
    except Exception as exc:  # noqa: BLE001 - 失败进报告，不抛给调用方
        report["error"] = f"补齐子网 IPv6 失败：{exc}"
        return report


def ensure_ipv6_for_instance(cli, instance_id, compartment_id=None,
                             region=None, timeout_seconds=None,
                             interval_seconds=None):
    """给实例主 VNIC 分配 IPv6（已有则直接返回，不重复分配）。

    第 4 层：查主 VNIC 上已有的 IPv6，有就返回现有的；没有则
    create_ipv6 分一个。返回报告 dict：
    {ok, instance_id, vnic_id, ipv6_address, created（是否新建）,
     error（成功为 None）}。失败时 ok=False 并给出中文错误。

    主 VNIC 不是创建瞬间就挂上的：实例刚建好时查 VNIC 列表可能还
    是空的（ddtest3 实测创建后 2 秒就报“没有主 VNIC”然后放弃，
    实例最后一直没拿到 IPv6）。所以先轮询等主 VNIC 出现（默认
    最多 60 秒、每 5 秒查一次），等不到才报错；IPv6 不能跑在网
    卡前面。
    """
    timeout = (IPV6_VNIC_WAIT_TIMEOUT_SECONDS if timeout_seconds is None
               else timeout_seconds)
    interval = (IPV6_VNIC_WAIT_INTERVAL_SECONDS if interval_seconds is None
                else interval_seconds)
    report = {"ok": False, "instance_id": instance_id, "vnic_id": None,
              "ipv6_address": None, "created": False, "error": None}
    try:
        primary = None
        deadline = time.monotonic() + timeout
        while True:
            vnics = cli.sdk_list_vnics(instance_id,
                                       compartment_id=compartment_id,
                                       region=region) or []
            primary = next((v for v in vnics if v.get("is-primary")), None)
            if primary is not None:
                break
            if time.monotonic() >= deadline:
                report["error"] = (
                    f"实例 {instance_id} 在 {timeout} 秒内一直没有主 VNIC，"
                    f"无法分配 IPv6")
                return report
            time.sleep(interval)
        vnic_id = primary.get("id")
        report["vnic_id"] = vnic_id
        existing = cli.sdk_list_ipv6s(vnic_id, region=region) or []
        for item in existing:
            address = item.get("ip-address")
            if address:
                report["ipv6_address"] = address
                report["created"] = False
                report["ok"] = True
                return report
        created = create_ipv6(cli, vnic_id, region=region) or {}
        address = created.get("ip-address")
        if not address:
            report["error"] = "IPv6 分配后仍无地址"
            return report
        report["ipv6_address"] = address
        report["created"] = True
        report["ok"] = True
        return report
    except Exception as exc:  # noqa: BLE001 - 失败进报告，不抛给调用方
        report["error"] = f"给实例分配 IPv6 失败：{exc}"
        return report


def create_ephemeral_public_ip(cli, compartment_id, private_ip_id):
    """给指定内网 IP 创建并绑定一个临时公网 IP。

    一步完成创建 + 绑定（create 时直接传 --private-ip-id）。
    注意：该内网 IP 上不能已有公网 IP，否则 OCI 报 409 Conflict；
    调用前应先确认未绑定（见 repair_instance_ip）。
    返回 (新 IP 的 OCID, IP 地址) 二元组。
    """
    result = cli.run(["network", "public-ip", "create",
                      "--compartment-id", compartment_id,
                      "--lifetime", "EPHEMERAL",
                      "--private-ip-id", private_ip_id])
    data = _data(result) or {}
    return data.get("id"), data.get("ip-address")


def repair_instance_ip(cli, compartment_id, instance_id):
    """尝试修复实例的公网 IP（Web 面板“尝试修复”）。

    保守策略，只做检查 + 补缺，不做破坏性操作：
      1. 查实例状态（已终止的实例无法修复，抛 ValueError）；
      2. 查主 VNIC（没有主 VNIC 时抛 ValueError）；
      3. 主 VNIC 已有公网 IP（无论临时还是保留）即正常，不动任何资源；
      4. 缺失时给主内网 IP 创建并绑定一个临时公网 IP。

    返回修复报告字典：
    {instance_id, state, public_ip, repaired, new_ip, checks}，
    checks 是 [{name, status, detail}]，status 为 ok / fixed。
    """
    inst = cli.sdk_get_instance(instance_id) or {}
    state = inst.get("lifecycle-state") or ""
    if state == "TERMINATED":
        raise ValueError(f"实例 {instance_id} 已终止，无法修复")
    checks = [{"name": "实例状态", "status": "ok",
               "detail": state or "未知"}]
    vnic = get_primary_vnic(cli, instance_id, compartment_id=compartment_id)
    checks.append({"name": "主 VNIC", "status": "ok",
                   "detail": vnic.get("display-name") or vnic["id"]})
    current_ip = vnic.get("public-ip")
    if current_ip:
        checks.append({"name": "公网 IP", "status": "ok",
                       "detail": f"已绑定 {current_ip}，无需修复"})
        return {"instance_id": instance_id, "state": state,
                "public_ip": current_ip, "repaired": False,
                "new_ip": None, "checks": checks}
    checks.append({"name": "公网 IP", "status": "fixed",
                   "detail": "缺失，正在重新附加临时公网 IP…"})
    private_ip = get_primary_private_ip(cli, vnic["id"])
    _new_id, new_ip = create_ephemeral_public_ip(
        cli, compartment_id, private_ip["id"])
    checks[-1]["detail"] = f"缺失，已重新附加临时公网 IP {new_ip}"
    return {"instance_id": instance_id, "state": state,
            "public_ip": new_ip, "repaired": True,
            "new_ip": new_ip, "checks": checks}


def list_private_ips(cli, vnic_id):
    """列 VNIC 的内网 IP（SDK 直调）。

    返回精简列表，每项含：id、ip-address、is-primary、display-name。
    """
    ips = cli.sdk_list_private_ips(vnic_id) or []
    return [{
        "id": ip.get("id"),
        "ip-address": ip.get("ip-address"),
        "is-primary": ip.get("is-primary"),
        "display-name": ip.get("display-name"),
    } for ip in ips]


def ip_matches_prefix(ip, prefix):
    """判断 IP 是否命中目标网段前缀（换 IP 撞段用）。

    prefix 为 None 或空字符串时不过滤，返回 True。
    含 "/" 时按 CIDR 网段判断（ipaddress.ip_network，strict=False）；
    否则按点分十进制前缀判断：去掉末尾 "." 后 split，最多 4 段、
    每段 0–255 的整数，IP 的前 N 段须相等（如 "129.150" 命中
    129.150.*.*，"129.150.48" 命中 129.150.48.*）。
    前缀格式非法时抛 ValueError（带明文原因）。
    """
    def _py():
        if prefix is None:
            return [True, None]
        if not isinstance(prefix, str):
            return [False,
                    f"网段前缀须为字符串，收到 {type(prefix).__name__}"]
        stripped = prefix.strip()
        if not stripped:
            return [True, None]
        if "/" in stripped:
            try:
                network = ipaddress.ip_network(stripped, strict=False)
            except ValueError as exc:
                return [False, f"网段前缀格式非法：{stripped!r} 不是"
                               f"有效 CIDR（{exc}）"]
            try:
                addr = ipaddress.ip_address(ip)
            except ValueError as exc:
                return [False, f"IP 地址格式非法：{ip!r}（{exc}）"]
            return [addr in network, None]
        text = stripped[:-1] if stripped.endswith(".") else stripped
        parts = text.split(".")
        if not 1 <= len(parts) <= 4:
            return [False, f"网段前缀格式非法：{stripped!r} 须为 "
                           "1–4 段点分十进制"]
        octets = []
        for part in parts:
            if not part.isdigit():
                return [False, f"网段前缀格式非法：{stripped!r} "
                               "每段须为 0–255 的数字"]
            value = int(part)
            if not 0 <= value <= 255:
                return [False, f"网段前缀格式非法：{stripped!r} "
                               "每段须在 0–255 之间"]
            octets.append(value)
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError as exc:
            return [False, f"IP 地址格式非法：{ip!r}（{exc}）"]
        if addr.version != 4:
            return [False, None]
        return [addr.packed[:len(octets)] == bytes(octets), None]

    # 纯判定双跑 batch37/ip_matches_prefix，抛错在 dispatch 后。
    # 守卫：ip 非 ASCII 字符串、prefix 非 ASCII/None/int/bool、
    # prefix 以 ".." 结尾（规格 rstrip 与真实去单尾点不同）
    # 只走 Python。
    if _rust.ascii_str(ip) and (
            prefix is None or _rust.ascii_str(prefix)
            or isinstance(prefix, (int, bool))) and not (
            isinstance(prefix, str)
            and prefix.strip().endswith("..")):
        ok, error = _rust.dispatch(
            "batch37", "ip_matches_prefix",
            {"ip": ip, "prefix": prefix}, _py)
    else:
        ok, error = _py()
    if error is not None:
        raise ValueError(error)
    return ok


def _find_bound_public_ip(cli, compartment_id, private_ip_id, ad):
    """查当前绑到指定内网 IP 的公网 IP（保留 IP 与临时 IP 都查）。

    REGION 作用域列保留 IP、AD 作用域列临时 IP；正常情况下至多
    一个。找不到时返回 None。供 change_public_ip 每轮换 IP 前调用。
    """
    scopes = [None]  # REGION 作用域：保留 IP。REGION scope: reserved IPs.
    if ad:
        scopes.append(ad)  # AD 作用域：临时 IP。AD scope: ephemeral IPs.
    for scope in scopes:
        for pub in list_public_ips(cli, compartment_id,
                                   availability_domain=scope):
            if pub.get("assigned-entity") == private_ip_id:
                return pub
    return None


def _call_with_retries(fn, what, attempts=CHANGE_IP_STEP_RETRIES):
    """调一次 OCI 写操作，失败时有限重试（指数退避）。

    attempts 次都失败时抛最后一次异常（调用方按步骤决定是回滚
    还是直接报错）。重试间隔很小，单元测试的假客户端不受影响。
    """
    last_exc = None
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - 任何失败都重试
            last_exc = exc
            if attempt < attempts:
                time.sleep(CHANGE_IP_STEP_RETRY_DELAY_SECONDS * attempt)
    raise last_exc


def _delete_public_ip_best_effort(cli, public_ip_id):
    """尽力删一个公网 IP 对象：失败只记 warning，不抛异常。

    供换 IP 失败路径的清理用（新 IP 建出来后旧 IP 解绑/删除失败，
    实例仍在旧 IP 上，新 IP 留着只会占保留 IP 额度）。
    """
    try:
        delete_public_ip(cli, public_ip_id)
    except Exception as exc:  # noqa: BLE001 - 清理失败不掩盖主错误
        logger.warning("换 IP 清理：删除多余的保留 IP %s 失败（%s），"
                       "请手动删除（否则占 1 个保留 IP 额度）",
                       public_ip_id, exc)


def change_public_ip(cli, compartment_id, instance_id,
                     display_name=DEFAULT_CHANGED_IP_NAME,
                     prefix=None, max_retries=10,
                     on_old_ip_record=None, stop_event=None):
    """换 IP 的完整流程（“换 IP”功能），可选按目标网段重试撞段。

    先建后删（P0-8）：每轮先建新保留 IP 并绑成功，再删旧 IP 对象；
    建/绑失败时旧 IP 保留、明确报错。
      1. 查实例主 VNIC 及其主内网 IP；
      2. 查当前已绑的公网 IP（保留 IP 与临时 IP 都查）；
      3. 创建一个新的保留公网 IP（有限重试；建失败时旧 IP 完全
         未动，直接报错——旧流程先删旧 IP 再建，建失败即失联）；
      4. 删旧 IP 之前，先把旧 IP 的 OCID/地址交给 on_old_ip_record
         回调（调用方写入持久任务记录；回调抛错即中止，绝不在没
         记下来时删 IP；不传回调时跳过记录）；
      5. 解绑旧 IP：
         - 旧 IP 是保留 IP：用 update --private-ip-id "" 解绑（对
           象回池，不删），绑上新 IP 成功后再删旧对象；绑新 IP 失
           败时把旧 IP 重新绑回去（回滚），回滚也失败时报错里写明
           两个 IP 的 OCID（都还在池里未绑定，可手动绑回）；
         - 旧 IP 是临时 IP：OCI 不提供解绑，只能先删除再绑新 IP；
           绑失败时旧 IP 已无法找回，报错里写明旧 IP 的地址与
           OCID，并留下已创建的新保留 IP 供手动绑定；
      6. 把新 IP 绑到该内网 IP 上（有限重试）；
      7. 新 IP 命中 prefix 即停；不命中且未用完 max_retries 时再
         换一轮（上一轮刚绑的保留 IP 会在下一轮按第 5 步解绑后删掉，
         全程同时只存在一个已绑 IP，不堆积）。

    参数：
      prefix：目标网段，可空；空表示不过滤、只换一次。支持 CIDR
        （如 "203.0.113.105/24"）或点分十进制前缀（如 "129.150.48."、
        "129.150"）；格式非法抛 ValueError。
      max_retries：总尝试次数，默认 10，须为 1–200 的整数，超范围
        抛 ValueError。
      on_old_ip_record：可选回调，每轮删旧 IP 前调一次，参数是
        {"instance_id", "public_ip_id", "ip_address", "lifetime"}；
        调用方在里面把旧 IP 写进持久任务记录。
      stop_event：可选协作式停止信号（threading.Event）；只在两轮
        换 IP 之间检查。信号置位后不中断本轮已开始的 OCI 写操作，
        也不回滚当前已绑 IP；停下时返回带 stopped/cancelled 的结果。

    返回 dict：{"new_ip", "attempts", "matched", "tried_ips",
    "old_ip", "old_ip_id", "old_ip_released",
    "old_ip_released_note", "stopped", "cancelled"}。
    停下时 stopped 与 cancelled 均为 True，new_ip 为停止时的当前
    绑定 IP，matched 为 False，attempts 为已完成轮次；正常结束时
    两者均为 False。
    prefix 为空时只换一次（attempts=1，matched=True，保持旧行为）。
    撞段耗尽 max_retries 仍未命中时不抛错：返回最后一次的新 IP，
    matched=False，attempts=max_retries；old_ip_released 只在原始
    旧 IP 的对象确实已被删掉时才为 True（没删掉时为 False，调用方
    据此决定是否向用户标注“旧 IP 已释放”）。

    注意：
      - 换 IP 后指向旧 IP 的 DNS 记录（A 记录、反代、客户端配置等）
        必须同步更新，否则服务不可达。
      - 每次换 IP 都会短暂断网（所有基于旧 IP 的连接都会断开）；
        撞段重试多次会断多次。
      - 保留 IP 本身是计费资源；若之后不再需要，应及时删除。
    """
    if max_retries is None:
        max_retries = 10
    if (isinstance(max_retries, bool)
            or not isinstance(max_retries, int)
            or not 1 <= max_retries <= 200):
        raise ValueError("max_retries 须为 1–200 的整数")
    if isinstance(prefix, str):
        prefix = prefix.strip() or None
    if prefix is not None:
        # 先校验格式（哑地址只触发前缀本身的格式检查），格式非法
        # 在碰任何 OCI 资源前就报错。
        ip_matches_prefix("0.0.0.0", prefix)

    vnics = list_vnics(cli, instance_id, compartment_id=compartment_id)
    primary_vnic = next((v for v in vnics if v.get("is-primary")), None)
    if primary_vnic is None:
        raise ValueError(f"实例 {instance_id} 没有主 VNIC，无法换 IP")

    private_ips = list_private_ips(cli, primary_vnic["id"])
    primary_private = next((p for p in private_ips if p.get("is-primary")),
                           None)
    if primary_private is None:
        raise ValueError(f"VNIC {primary_vnic['id']} 没有主内网 IP，无法换 IP")

    inst = cli.sdk_get_instance(instance_id) or {}
    ad = inst.get("availability-domain")
    private_ip_id = primary_private["id"]

    # 原始旧 IP（第 1 轮绑定的那个）：第 1 轮直接复用这次查询结果，
    # 避免重复列 IP；old_ip_released 只在它的对象确实被删掉后才置 True。
    original_old = _find_bound_public_ip(cli, compartment_id,
                                         private_ip_id, ad)
    original_old_id = (original_old or {}).get("id")
    original_old_ip = (original_old or {}).get("ip-address")
    old_ip_released = False
    old_ip_released_note = ""

    tried_ips = []
    new_ip_address = None
    matched = False
    attempts = 0

    def _stop_requested():
        return stop_event is not None and stop_event.is_set()

    for _ in range(max_retries):
        if _stop_requested():
            # 只在轮次之间停：本轮还没开始，当前绑定 IP 保持不动。
            current = (original_old if attempts == 0 else
                       _find_bound_public_ip(cli, compartment_id,
                                             private_ip_id, ad))
            current_ip = (current or {}).get("ip-address")
            return {"new_ip": current_ip, "attempts": attempts,
                    "matched": False, "tried_ips": tried_ips,
                    "old_ip": original_old_ip, "old_ip_id": original_old_id,
                    "old_ip_released": old_ip_released,
                    "old_ip_released_note": old_ip_released_note,
                    "stopped": True, "cancelled": True}
        bound = (original_old if attempts == 0 else
                 _find_bound_public_ip(cli, compartment_id,
                                       private_ip_id, ad))
        # 第 3 步：先建新保留 IP（有限重试）。建失败时旧 IP 完全未动。
        try:
            new_ip_id, new_ip_address = _call_with_retries(
                lambda: create_reserved_ip(cli, compartment_id,
                                           display_name),
                "创建新保留 IP")
        except Exception as exc:  # noqa: BLE001 - 任何失败都按建失败处理
            raise RuntimeError(
                f"换 IP 失败：创建新保留 IP 多次重试后仍失败（{exc}）；"
                f"旧 IP {bound.get('ip-address') if bound else '无'}未动，"
                "实例仍可通过旧 IP 访问") from exc
        if not new_ip_id or not new_ip_address:
            raise RuntimeError(
                "换 IP 失败：创建新保留 IP 后未返回 OCID/地址；"
                f"旧 IP {bound.get('ip-address') if bound else '无'}未动，"
                "实例仍可通过旧 IP 访问")
        # 第 4 步：删旧 IP 之前，先把旧 IP 的 OCID/地址记下来。
        if bound:
            record = {"instance_id": instance_id,
                      "public_ip_id": bound.get("id"),
                      "ip_address": bound.get("ip-address"),
                      "lifetime": bound.get("lifetime")}
            if on_old_ip_record is not None:
                on_old_ip_record(record)
        # 第 5 步：解绑旧 IP。
        old_unassigned_only = False  # 旧保留 IP 是否只解绑、对象还在
        if bound:
            if bound.get("lifetime") == RESERVED_LIFETIME:
                try:
                    _call_with_retries(
                        lambda: unassign_public_ip(cli, bound["id"]),
                        "解绑旧保留 IP")
                except Exception as exc:  # noqa: BLE001 - 解绑失败即中止
                    _delete_public_ip_best_effort(cli, new_ip_id)
                    raise RuntimeError(
                        f"换 IP 失败：解绑旧保留 IP "
                        f"{bound.get('ip-address')} 多次重试后仍失败"
                        f"（{exc}）；旧 IP 仍绑定，实例未断网；刚创建的新"
                        f"保留 IP {new_ip_address} 已尽力删除") from exc
                old_unassigned_only = True
            else:
                try:
                    _call_with_retries(
                        lambda: delete_public_ip(cli, bound["id"]),
                        "删除旧临时 IP")
                except Exception as exc:  # noqa: BLE001 - 删除失败即中止
                    _delete_public_ip_best_effort(cli, new_ip_id)
                    raise RuntimeError(
                        f"换 IP 失败：删除旧临时 IP "
                        f"{bound.get('ip-address')} 多次重试后仍失败"
                        f"（{exc}）；旧 IP 仍绑定，实例未断网；刚创建的新"
                        f"保留 IP {new_ip_address} 已尽力删除") from exc
                if bound.get("id") == original_old_id:
                    old_ip_released = True
        # 第 6 步：绑新 IP（有限重试）。
        try:
            _call_with_retries(
                lambda: assign_public_ip(cli, new_ip_id, private_ip_id),
                "绑定新保留 IP")
        except Exception as exc:  # noqa: BLE001 - 绑失败按旧 IP 类型回滚/报错
            if old_unassigned_only:
                # 旧保留 IP 对象还在池里：尽力绑回去（回滚）。
                rollback_error = None
                try:
                    _call_with_retries(
                        lambda: assign_public_ip(cli, bound["id"],
                                                 private_ip_id),
                        "回滚：重新绑定旧保留 IP")
                except Exception as rollback_exc:  # noqa: BLE001 - 回滚失败另报
                    rollback_error = rollback_exc
                if rollback_error is None:
                    _delete_public_ip_best_effort(cli, new_ip_id)
                    raise RuntimeError(
                        f"换 IP 失败：绑定新 IP {new_ip_address} 多次重试"
                        f"后仍失败（{exc}）；已把旧 IP "
                        f"{bound.get('ip-address')} 重新绑回，实例仍可"
                        "通过旧 IP 访问；新保留 IP 已尽力删除") from exc
                raise RuntimeError(
                    f"换 IP 失败：绑定新 IP {new_ip_address} 失败（{exc}），"
                    f"且回滚旧 IP {bound.get('ip-address')} 也失败"
                    f"（{rollback_error}）；旧保留 IP {bound.get('id')} 与"
                    f"新保留 IP {new_ip_id} 都还在池里未绑定，请手动把"
                    "其中一个绑回该实例") from exc
            # 临时旧 IP 已删：无法回滚，明确报错，并留下新 IP 供手动绑定。
            raise RuntimeError(
                f"换 IP 失败：绑定新 IP {new_ip_address} 多次重试后仍失败"
                f"（{exc}）；旧 IP "
                f"{bound.get('ip-address') if bound else '无'} 已释放无法"
                f"找回（旧 IP OCID：{bound.get('id') if bound else '无'}）；"
                f"新保留 IP {new_ip_id}（{new_ip_address}）已创建但未绑定，"
                "请手动绑到该实例的主内网 IP 上") from exc
        # 第 5 步收尾：新 IP 已绑上，旧保留 IP 对象现在可以删了。
        if old_unassigned_only:
            try:
                _call_with_retries(
                    lambda: delete_public_ip(cli, bound["id"]),
                    "删除已解绑的旧保留 IP")
            except Exception as exc:  # noqa: BLE001 - 删旧对象失败只告警
                logger.warning(
                    "换 IP：新 IP %s 已绑上，但删除已解绑的旧保留 IP %s "
                    "失败（%s），旧 IP 对象仍留在池里未绑定，请手动删除"
                    "（否则占 1 个保留 IP 额度）",
                    new_ip_address, bound.get("ip-address"), exc)
                old_ip_released_note = (
                    f"旧保留 IP {bound.get('ip-address')} 已解绑但对象"
                    "删除失败，仍在池里未绑定")
            else:
                if bound.get("id") == original_old_id:
                    old_ip_released = True
        attempts += 1
        tried_ips.append(new_ip_address)
        if prefix is None or ip_matches_prefix(new_ip_address, prefix):
            matched = True
            break
    return {"new_ip": new_ip_address, "attempts": attempts,
            "matched": matched, "tried_ips": tried_ips,
            "old_ip": original_old_ip, "old_ip_id": original_old_id,
            "old_ip_released": old_ip_released,
            "old_ip_released_note": old_ip_released_note,
            "stopped": False, "cancelled": False}
