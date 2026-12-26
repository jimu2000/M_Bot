#!/usr/bin/env python3
"""Web 层共享 OCI 数据缓存（第 5 轮 CPU 优化：跨端点去重；第 6 轮：后台预热）。

问题：实例列表 / 配额 / 磁盘三个端点在冷请求里重复查同一份数据——
  /api/instances 调 list_instances，
  /api/volumes 调 list_boot_volumes + list_instances（实例名映射），
  /api/quota/a1 调 list_instances；
  5 个端点并行打过来时 list_instances 被重复调 3 次。
各端点自己的响应缓存（30 秒）只对“同一端点重复访问”有效，
跨端点去重要靠这一层：原始列表按 (profile, region, compartment)
缓存 30 秒，各端点按需精简，不再重复调 SDK。

只影响 Web 面板读接口：机器人抢机（Grabber）与 MCP 直接调 SDK，
不走这里，新鲜度不受影响。缓存只存原始列表，调用方只读不改
（slim_instances / quota 统计都只读原始项并新建结果）。

刷新：refresh=true 时绕过本缓存（与各端点响应缓存的 refresh 语义一致）。
写操作（启停/终止/改规格/扩容/删盘/抢机完成等）成功后调
clear_oci_cache() 清掉，避免面板显示旧数据。

第 6 轮后台预热（start_cache_prewarm）：守护线程每 10 秒扫一次缓存，
把“已有人访问过、且 10 秒内就要过期”的条目提前刷一遍——
只保暖、不点火：缓存里没有的条目（没人看过的账号/区域）不预热，
面板闲置时不产生后台 OCI 调用；有人在用时缓存永不过期，
冷请求变成缓存命中，点面板不再等 OCI。单条刷新失败只记日志，
不影响其他条目与线程本身。

第 7 轮 VNIC 缓存 + 单飞（防缓存踩踏）：
  - 实例列表页每次冷请求还要调 1 次挂载列表 + 每台 1 次 get-vnic，
    即使实例原始列表已缓存；现在挂载列表与 VNIC 公网 IP 映射也进
    共享缓存（同 30 秒 TTL、同 key 规则），命中时冷请求 0 次 VNIC
    调用，并随预热线程一起保暖。
  - 单飞（singleflight）：同一个 key 冷加载时只让一个请求调 OCI，
    其他并发请求等同一个结果。10 个人同时点菜单冷加载，原来是
    10 次 OCI 调用，现在是 1 次——否则缓存刚过期那一刻，所有并发
    请求都会穿透缓存各自调 OCI，突发直接翻倍。
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)

# ==================== 配置区（放文件顶端，方便修改）====================
# 数据缓存 TTL（秒）：与各端点响应缓存的 30 秒一致。面板是只读展示，
# 30 秒内的旧数据可接受；机器人抢机不走这里，不受影响。
OCI_CACHE_TTL = 30
# 预热线程唤醒间隔（秒）：每轮只扫一次缓存，本身不调 OCI。
OCI_CACHE_PREWARM_INTERVAL = 10
# 提前刷新窗口（秒）：条目在这么久内过期就提前刷，保持缓存常热。
# 须小于 TTL，否则每轮都刷；与唤醒间隔相等时最坏在过期前一轮刷到。
OCI_CACHE_PREWARM_AHEAD = 10
# VNIC 公网 IP 映射的并行取数路数：与 attach_public_ips_bulk 的默认
# max_workers=5 一致。
VNIC_IP_MAP_WORKERS = 5
# 预热淘汰窗口（秒）：条目超过这么久没被真实请求访问过就淘汰、
# 停预热。否则点过一次的账号/区域会被预热线程每 ~20 秒无限刷新，
# 面板闲置也持续打 OCI（预热只保暖、不该永生）。
OCI_CACHE_PREWARM_IDLE_SECONDS = 300
# 失败负缓存退避（秒）：加载失败后 base 起、每次翻倍、上限封顶，
# 退避期内不重试（有旧值返旧值，无旧值返同一错误）；手动
# refresh=true 绕过负缓存立即重试。VNIC 单台权限失败同理（起步
# 更长：权限问题不会几十秒自愈）。
OCI_CACHE_NEGATIVE_BASE_SECONDS = 30
OCI_CACHE_NEGATIVE_MAX_SECONDS = 300
VNIC_NEGATIVE_BASE_SECONDS = 60
# =====================================================================

_CACHE = {}
_CACHE_LOCK = threading.Lock()
_prewarm_thread = None
_prewarm_stop = threading.Event()
_prewarm_lock = threading.Lock()

# In-flight 单飞表：key -> {"event": threading.Event, "result": ...,
# "error": ...}。同一个 key 冷加载时只让一个请求调 OCI，其他并发
# 请求等同一个结果（防缓存踩踏）。加载完成（成功或失败）后条目立即
# 删除，下一次请求重新走缓存或重新加载；leader 的 finally 一定会
# set event，等待者不会无限挂住。
_INFLIGHT = {}
_INFLIGHT_LOCK = threading.Lock()

# Reuse one small pool for VNIC IP expansion instead of creating and shutting
# down a ThreadPoolExecutor on every cached list refresh.
_VNIC_POOL = ThreadPoolExecutor(
    max_workers=VNIC_IP_MAP_WORKERS, thread_name_prefix="vnic-ip")

# VNIC 单台失败负缓存：(profile, region, compartment, vnic-id) ->
# (退避到期 monotonic, 连续失败次数)。key 带账号维度：换凭据/
# 权限修好后不被旧账号的失败记录继续压制（审计）。
# 低权账号 sdk_get_vnic 恒报权限错时，没有它则每次刷新都对每台
# VNIC 重打一次注定失败的调用；退避期内直接记无公网 IP 跳过。
_VNIC_NEGATIVE = {}
_VNIC_NEGATIVE_LOCK = threading.Lock()


def _singleflight(key, loader):
    """单飞加载：同 key 并发冷请求只调一次 loader，其余等同一个结果。

    返回 loader() 的返回值；loader 抛异常时等待者同样拿到该异常
    （与直接冷加载失败的行为一致，下一次请求会重试）。
    """
    with _INFLIGHT_LOCK:
        entry = _INFLIGHT.get(key)
        if entry is None:
            entry = {"event": threading.Event(), "result": None,
                     "error": None}
            _INFLIGHT[key] = entry
            leader = True
        else:
            leader = False
    if leader:
        try:
            entry["result"] = loader()
        except Exception as exc:  # noqa: BLE001 - 失败要通知等待者
            entry["error"] = exc
        finally:
            with _INFLIGHT_LOCK:
                _INFLIGHT.pop(key, None)
            entry["event"].set()
        if entry["error"] is not None:
            raise entry["error"]
        return entry["result"]
    entry["event"].wait()
    if entry["error"] is not None:
        raise entry["error"]
    return entry["result"]


def _key(cli, compartment_id, kind):
    return (cli.profile, cli.region, compartment_id, kind)


def _backoff_seconds(base, failures):
    """负缓存退避时长：base 起翻倍，OCI_CACHE_NEGATIVE_MAX_SECONDS 封顶。"""
    return min(OCI_CACHE_NEGATIVE_MAX_SECONDS,
               base * (2 ** max(0, failures - 1)))


def _get(key, refresh, touch=True):
    """读缓存：新鲜值直接返；负缓存退避期内返旧值/抛同一错误。

    touch=True 表示真实请求访问，刷新 last_access（预热淘汰依据）；
    预热自己的刷新 touch=False，不能把自己算成“有人在用”。
    refresh=True 绕过缓存与负缓存（手动刷新立即重试）。
    """
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry is not None and touch:
            entry["last_access"] = now
    if refresh or entry is None:
        return None
    if entry.get("value") is not None and now < entry["expires"]:
        return entry["value"]
    if now < entry.get("negative_until", 0):
        if entry.get("value") is not None:
            # 旧值只容忍过期后 OCI_CACHE_NEGATIVE_MAX_SECONDS 内：
            # OCI 长时间故障时无限期返旧值会掩盖故障（实例已删/
            # 凭据已换面板还显示旧数据，审计实测），超限抛同一错误。
            if now - entry["expires"] <= OCI_CACHE_NEGATIVE_MAX_SECONDS:
                return entry["value"]
            if entry.get("error") is not None:
                raise entry["error"]
            return None
        if entry.get("error") is not None:
            raise entry["error"]
    return None


def _put(key, value, cli=None, compartment_id=None, touch=True):
    now = time.monotonic()
    with _CACHE_LOCK:
        old = _CACHE.get(key) or {}
        _CACHE[key] = {
            "expires": now + OCI_CACHE_TTL,
            "value": value,
            "cli": cli, "compartment_id": compartment_id,
            # 预热刷新（touch=False）保留原 last_access，淘汰时钟
            # 只认真实请求；新条目/真实请求记当前时刻。
            "last_access": now if touch else old.get("last_access", now),
            "negative_until": 0, "failures": 0, "error": None}


def _put_negative(key, exc, cli=None, compartment_id=None, touch=True):
    """记录一次加载失败：退避期内不再重试（见配置区负缓存说明）。"""
    now = time.monotonic()
    with _CACHE_LOCK:
        old = _CACHE.get(key) or {}
        failures = old.get("failures", 0) + 1
        backoff = _backoff_seconds(OCI_CACHE_NEGATIVE_BASE_SECONDS,
                                   failures)
        _CACHE[key] = {
            "expires": old.get("expires", now + backoff),
            "value": old.get("value"),
            "cli": cli if cli is not None else old.get("cli"),
            "compartment_id": (compartment_id
                               if compartment_id is not None
                               else old.get("compartment_id")),
            "last_access": now if touch else old.get("last_access", now),
            "negative_until": now + backoff,
            "failures": failures, "error": exc}


def clear_oci_cache(profile=None):
    """清共享数据缓存：指定 profile 时只清该账号，否则全清。

    实例/启动盘写操作成功后调用；单元测试在 setUp 里调用，
    避免缓存跨测试串数据。
    """
    with _CACHE_LOCK:
        if profile is None:
            _CACHE.clear()
        else:
            for key in [k for k in _CACHE if k[0] == profile]:
                del _CACHE[key]
    if profile is None:
        with _VNIC_NEGATIVE_LOCK:
            _VNIC_NEGATIVE.clear()


def _load_and_put(kind, cli, compartment_id, fetch, touch=True):
    """单飞加载体：调 fetch() 取数、写入缓存、返回同一份值。

    fetch 抛错时记负缓存退避再原样抛出（退避期内 _get 返旧值/
    同一错误，预热也跳过，不再每轮重打注定失败的调用）。
    """
    key = _key(cli, compartment_id, kind)
    try:
        value = fetch()
    except Exception as exc:
        _put_negative(key, exc, cli=cli,
                      compartment_id=compartment_id, touch=touch)
        raise
    _put(key, value, cli=cli, compartment_id=compartment_id, touch=touch)
    return value


def _cached(kind, cli, compartment_id, refresh, fetch, touch=True):
    """共享缓存读路径：命中直接返回；未命中走单飞加载一次。"""
    key = _key(cli, compartment_id, kind)
    cached = _get(key, refresh, touch=touch)
    if cached is not None:
        return cached
    return _singleflight(
        key, lambda: _load_and_put(kind, cli, compartment_id, fetch,
                                   touch=touch))


def cached_raw_instances(cli, compartment_id, refresh=False,
                         _prewarm=False):
    """取实例原始列表（sdk_list_instances 的返回值），跨端点共享缓存。

    返回原始列表本身（调用方只读不改；精简用 oci.instance.slim_instances）。
    _prewarm 仅预热线程内部用（不刷新 last_access，见 _get）。
    """
    return _cached("instances", cli, compartment_id, refresh,
                   lambda: cli.sdk_list_instances(compartment_id) or [],
                   touch=not _prewarm)


def cached_raw_boot_volumes(cli, compartment_id, refresh=False,
                            _prewarm=False):
    """取启动盘原始列表（sdk_list_boot_volumes 的返回值），跨端点共享缓存。

    返回原始列表本身（调用方只读不改；精简用 oci.volume.simplify_boot_volumes）。
    """
    return _cached("boot_volumes", cli, compartment_id, refresh,
                   lambda: cli.sdk_list_boot_volumes(compartment_id) or [],
                   touch=not _prewarm)


def cached_raw_vnic_attachments(cli, compartment_id, refresh=False,
                                _prewarm=False):
    """取 compartment 下 VNIC 挂载关系原始列表（sdk_list_vnic_attachments 的返回值）。

    实例列表页用它代替每次冷请求都调一次挂载列表；与实例/启动盘
    同一个 30 秒 TTL、同一个 key 规则（profile, region, compartment）。
    返回原始列表本身（调用方只读不改）。
    """
    return _cached(
        "vnic_attachments", cli, compartment_id, refresh,
        lambda: cli.sdk_list_vnic_attachments(compartment_id) or [],
        touch=not _prewarm)


def _load_vnic_public_ips(cli, compartment_id, bypass_negative=False,
                          _prewarm=False):
    """展开 VNIC 公网 IP 映射（单飞加载体，不直接调）。

    由 cached_raw_vnic_attachments 的挂载关系展开，每个 VNIC 一次
    sdk_get_vnic（5 路并行）；单台失败记 {"is-primary": False,
    "public-ip": None}，不拖垮整表，并记负缓存退避（权限失败类
    不会自愈，退避期内跳过该 VNIC 不再重打；手动 refresh 传
    bypass_negative=True 立即重试，预热不绕过）。
    """
    attachments = cached_raw_vnic_attachments(
        cli, compartment_id, _prewarm=_prewarm)
    vnic_ids = []
    seen = set()
    for att in attachments:
        vid = att.get("vnic-id")
        if vid and vid not in seen:
            seen.add(vid)
            vnic_ids.append(vid)

    def _fetch(vid):
        neg_key = (cli.profile, cli.region, compartment_id, vid)
        if not bypass_negative:
            with _VNIC_NEGATIVE_LOCK:
                negative = _VNIC_NEGATIVE.get(neg_key)
            if negative and time.monotonic() < negative[0]:
                return vid, {"is-primary": False, "public-ip": None}
        try:
            vnic = cli.sdk_get_vnic(vid) or {}
        except Exception:  # noqa: BLE001 - 单台失败记 None，不拖垮整表
            with _VNIC_NEGATIVE_LOCK:
                failures = _VNIC_NEGATIVE.get(neg_key, (0, 0))[1] + 1
                _VNIC_NEGATIVE[neg_key] = (
                    time.monotonic() + _backoff_seconds(
                        VNIC_NEGATIVE_BASE_SECONDS, failures),
                    failures)
            return vid, {"is-primary": False, "public-ip": None}
        with _VNIC_NEGATIVE_LOCK:
            _VNIC_NEGATIVE.pop(neg_key, None)
        return vid, {"is-primary": bool(vnic.get("is-primary")),
                     "public-ip": vnic.get("public-ip")}

    # 顺手清掉已过期的负缓存条目，防失败 VNIC 长期累积无界增长。
    _now = time.monotonic()
    with _VNIC_NEGATIVE_LOCK:
        for _k in [k for k, v in _VNIC_NEGATIVE.items() if v[0] <= _now]:
            del _VNIC_NEGATIVE[_k]
    mapping = {}
    for vid, info in _VNIC_POOL.map(_fetch, vnic_ids):
        mapping[vid] = info
    return mapping


def cached_vnic_public_ips(cli, compartment_id, refresh=False,
                           _prewarm=False):
    """取 compartment 下全部 VNIC 的公网 IP 映射。

    返回 {vnic-id: {"is-primary": bool, "public-ip": str|None}}。
    实例列表页用它代替每台实例逐个查 VNIC；缓存命中时冷请求
    0 次 VNIC 调用。注意映射按挂载关系展开：只含挂载列表里出现过
    的 VNIC，未挂载的 VNIC 不在表里（查不到时按无公网 IP 处理，
    与 attach_public_ips_bulk 的旧行为一致）。
    """
    return _cached(
        "vnic_public_ips", cli, compartment_id, refresh,
        lambda: _load_vnic_public_ips(
            cli, compartment_id,
            bypass_negative=refresh and not _prewarm,
            _prewarm=_prewarm),
        touch=not _prewarm)


def _prewarm_once(now=None):
    """刷一轮：淘汰 idle 条目，把 10 秒内要过期的条目提前刷新。

    只动已缓存的条目（cli 与 compartment_id 随条目存着，刷新时直接用）；
    超过 OCI_CACHE_PREWARM_IDLE_SECONDS 未被真实请求访问的条目淘汰
    停预热，负缓存退避期内的条目本轮跳过。单条失败记日志、不中断
    本轮；返回值是本轮刷新的条目数（测试用）。
    """
    now = time.monotonic() if now is None else now
    with _CACHE_LOCK:
        # Idle 淘汰：超过 OCI_CACHE_PREWARM_IDLE_SECONDS 没被真实
        # 请求访问过的条目直接删掉停预热（预热刷新本身不算访问，
        # 见 _get touch）。下次有人点时冷加载重建。
        idle = [key for key, entry in _CACHE.items()
                if now - entry.get("last_access", now)
                > OCI_CACHE_PREWARM_IDLE_SECONDS]
        for key in idle:
            del _CACHE[key]
        # 负缓存退避期内的条目本轮跳过（到期后再刷，退避翻倍封顶）。
        due = [(key, entry["cli"], entry["compartment_id"])
               for key, entry in _CACHE.items()
               if entry["cli"] is not None
               and entry["expires"] - now <= OCI_CACHE_PREWARM_AHEAD
               and entry.get("negative_until", 0) <= now]
    refreshed = 0
    for key, cli, compartment_id in due:
        kind = key[3]
        try:
            if kind == "instances":
                cached_raw_instances(cli, compartment_id, refresh=True,
                                     _prewarm=True)
            elif kind == "boot_volumes":
                cached_raw_boot_volumes(cli, compartment_id, refresh=True,
                                        _prewarm=True)
            elif kind == "vnic_attachments":
                cached_raw_vnic_attachments(cli, compartment_id,
                                            refresh=True, _prewarm=True)
            elif kind == "vnic_public_ips":
                cached_vnic_public_ips(cli, compartment_id, refresh=True,
                                       _prewarm=True)
            else:
                continue
            refreshed += 1
        except Exception as exc:  # noqa: BLE001 - 单条失败不影响其他条目
            logger.warning("缓存预热失败 %s：%s", key, exc)
    return refreshed


def _prewarm_loop():
    while not _prewarm_stop.wait(OCI_CACHE_PREWARM_INTERVAL):
        try:
            _prewarm_once()
        except Exception as exc:  # noqa: BLE001 - 线程本身不因单轮异常退出
            logger.warning("缓存预热轮次异常：%s", exc)


def start_cache_prewarm():
    """启动后台预热线程（幂等：已启动时直接返回）。

    面板启动时调用（web/app.py 的 lifespan）；演示模式不调
    （演示数据不走 OCI 缓存，预热线程无事可做）。
    """
    global _prewarm_thread
    with _prewarm_lock:
        if _prewarm_thread is not None and _prewarm_thread.is_alive():
            return
        _prewarm_stop.clear()
        _prewarm_thread = threading.Thread(target=_prewarm_loop,
                                           name="oci-cache-prewarm",
                                           daemon=True)
        _prewarm_thread.start()


def stop_cache_prewarm(timeout=5):
    """停掉预热线程（关机与测试用；未启动时直接返回）。"""
    global _prewarm_thread
    with _prewarm_lock:
        thread = _prewarm_thread
        _prewarm_thread = None
    if thread is None:
        return
    _prewarm_stop.set()
    thread.join(timeout=timeout)

