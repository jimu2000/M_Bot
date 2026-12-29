#!/usr/bin/env python3
"""Oracle 公网 IP 段清单（官方公开清单，无需登录、无需 OCI 凭据）。

清单地址：
https://docs.oracle.com/en-us/iaas/tools/public_ip_ranges.json
顶层 {"last_updated_timestamp": ..., "regions": [{"region": ...,
"cidrs": [{"cidr": ..., "tags": [...]}, ...], "ipv6_cidrs": [...]}]}。

面板与机器人共用：换 IP 撞段时按实例所在区域取 OCI 段，用户不用手填。
区域名只从清单的 "regions" 数组里动态读，不写死任何区域清单——Oracle
新开区后下次刷新清单就能自动识别，不用改代码。区域一律运行时传入，
清单里没有该区域就返回 []（调用方回落到手动输入，不报错）。

缓存 7 天（Oracle 允许最快 24 小时刷新一次，每周刷新在允许范围内）。
缓存是运行期生成的数据，不要提交进仓库（web/data/ 已在 .gitignore 里）。
拉取必须带浏览器 UA：urllib 默认 UA 会被 Cloudflare 以 1010 拦掉。
"""

import json
import os
import tempfile
import time
import urllib.request
from datetime import datetime, timezone

from oci import _rust

PUBLIC_IP_RANGES_URL = (
    "https://docs.oracle.com/en-us/iaas/tools/public_ip_ranges.json")
# Browser UA is required to fetch the list: urllib's default UA gets
# blocked by Cloudflare with 1010. 拉取清单必须带浏览器 UA：urllib
# 默认 UA 会被 Cloudflare 以 1010 拦掉。
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36")
CACHE_MAX_AGE_SECONDS = 7 * 24 * 3600
CACHE_FILENAME = "oci_ip_ranges.json"


def default_cache_path():
    """默认缓存路径：<仓库根>/web/data/oci_ip_ranges.json（从 __file__ 推导）。"""
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(repo_root, "web", "data", CACHE_FILENAME)


def _iso(mtime):
    """mtime（秒）转 ISO 8601 UTC 字符串。"""
    return datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()


def _read_cache(cache_path):
    """读缓存文件，返回 (原始字节, mtime)，缺失/读失败返回 (None, None)。"""
    try:
        mtime = os.path.getmtime(cache_path)
        with open(cache_path, "rb") as f:
            return f.read(), mtime
    except (OSError, ValueError):
        return None, None


def _parse(raw):
    """解析清单 JSON，返回 dict；解析失败返回 None。"""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _fetch_raw():
    """拉取官方清单原始字节（urllib，timeout 30，带浏览器 UA）。"""
    req = urllib.request.Request(
        PUBLIC_IP_RANGES_URL, headers={"User-Agent": BROWSER_USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def _write_cache_atomic(cache_path, raw):
    """原子写缓存（同目录临时文件 + os.replace）。"""
    directory = os.path.dirname(cache_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        dir=directory or ".", prefix=".oci_ip_ranges.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        os.replace(tmp_path, cache_path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _extract_segments(data, region):
    """从清单 dict 里取指定区域 tags 含 "OCI" 的 IPv4 CIDR 列表（已排序）。

    只读 "cidrs"，不要 "ipv6_cidrs"；含 ":" 的一律跳过（IPv6）；
    tags 同时含 OCI 与别的也算含 OCI。区域名只认清单 "regions" 数组里
    出现的 region 名，清单里没有该区域返回 []。不做白名单校验。
    """
    def _py():
        if not isinstance(data, dict):
            return []
        for entry in data.get("regions") or []:
            if not isinstance(entry, dict):
                continue
            if entry.get("region") != region:
                continue
            segments = set()
            for item in entry.get("cidrs") or []:
                if not isinstance(item, dict):
                    continue
                cidr = item.get("cidr")
                if not isinstance(cidr, str) or ":" in cidr:
                    continue
                tags = item.get("tags") or []
                if "OCI" in tags:
                    segments.add(cidr)
            return sorted(segments)
        return []

    # 纯判定双跑 batch21/extract_segments：清单已由 Python 拉取/
    # 读缓存并解析；只传 regions/cidrs/tags 子集。tags 非 list/str
    # （Python `in` 语义不同）或非 plain 时只走 Python。
    if isinstance(data, dict) and _rust.ascii_or_none(region):
        regions = data.get("regions")
        if isinstance(regions, list) and all(
                isinstance(e, dict) for e in regions):
            slim = []
            ok = True
            for entry in regions:
                cidrs = entry.get("cidrs") or []
                if not isinstance(cidrs, list) or not all(
                        isinstance(c, dict) for c in cidrs):
                    ok = False
                    break
                rows = []
                for c in cidrs:
                    tags = c.get("tags") or []
                    if not isinstance(tags, (list, str)) or not all(
                            isinstance(t, str) for t in tags
                            if isinstance(tags, list)):
                        ok = False
                        break
                    rows.append({"cidr": c.get("cidr"), "tags": tags})
                if not ok:
                    break
                slim.append({"region": entry.get("region"),
                             "cidrs": rows})
            if ok and _rust.plain(slim):
                return _rust.dispatch(
                    "batch21", "extract_segments",
                    {"data": {"regions": slim}, "region": region},
                    _py)
    return _py()


def _load_segments(cache_path, region, max_age_seconds):
    """取段列表 + 状态，返回 (segments, source, updated_at)。

    source：fresh（本次刚拉取）/ cache（新鲜缓存，未拉取）/
    stale（拉取失败，用过期缓存）/ none（无缓存且拉取失败）。
    updated_at：缓存文件 mtime 的 ISO 时间，无缓存时为 None。
    """
    cache_path = cache_path or default_cache_path()
    raw, mtime = _read_cache(cache_path)
    if (raw is not None and mtime is not None
            and time.time() - mtime <= max_age_seconds):
        data = _parse(raw)
        if data is not None:
            return _extract_segments(data, region), "cache", _iso(mtime)
        # 缓存损坏：当作无缓存，继续拉取。Corrupt cache: treat as
        # missing and fetch.
    try:
        fetched = _fetch_raw()
        data = _parse(fetched)
        if data is None:
            raise ValueError("清单 JSON 解析失败")
    except Exception:  # noqa: BLE001 - 拉取失败一律回落缓存/空列表
        if raw is not None:
            data = _parse(raw)
            if data is not None:
                return (_extract_segments(data, region), "stale",
                        _iso(mtime))
        return [], "none", None
    try:
        _write_cache_atomic(cache_path, fetched)
    except Exception:  # noqa: BLE001 - 缓存写失败不影响本次返回
        pass
    return _extract_segments(data, region), "fresh", _iso(time.time())


def get_oci_segments(cache_path=None, region=None,
                     max_age_seconds=CACHE_MAX_AGE_SECONDS):
    """返回指定区域 tags 含 "OCI" 的 IPv4 CIDR 字符串列表（已排序）。

    流程：缓存新鲜（mtime 在有效期内）直接读缓存不拉取；过期或无缓存
    则拉取，拉取成功原子写缓存；拉取失败 → 有缓存（哪怕过期）就用缓存；
    缓存也没有 → 返回 []。绝不抛异常，调用方回落到手动输入。
    """
    try:
        segments, _source, _updated_at = _load_segments(
            cache_path, region, max_age_seconds)
        return segments
    except Exception:  # noqa: BLE001 - 任何异常都回落为空列表
        return []


def get_oci_segments_with_status(cache_path=None, region=None,
                                 max_age_seconds=CACHE_MAX_AGE_SECONDS):
    """同 get_oci_segments，另带缓存状态。

    返回 {"segments", "source", "updated_at"}，source 为 fresh / cache /
    stale / none（见 _load_segments），updated_at 为缓存文件 mtime 的
    ISO 时间，无缓存时为 None。绝不抛异常。供面板端点直接返回。
    """
    try:
        segments, source, updated_at = _load_segments(
            cache_path, region, max_age_seconds)
        return {"segments": segments, "source": source,
                "updated_at": updated_at}
    except Exception:  # noqa: BLE001 - 任何异常都回落为空结果
        return {"segments": [], "source": "none", "updated_at": None}


def get_cache_status(cache_path=None, max_age_seconds=CACHE_MAX_AGE_SECONDS):
    """轻量缓存状态（不拉取，只看缓存文件）。

    返回 {"source", "updated_at"}，source 为 cache（新鲜）/ stale
    （过期）/ none（无缓存或损坏），updated_at 为缓存文件 mtime 的
    ISO 时间，无缓存时为 None。
    """
    cache_path = cache_path or default_cache_path()
    raw, mtime = _read_cache(cache_path)
    if raw is None or mtime is None or _parse(raw) is None:
        return {"source": "none", "updated_at": None}
    if time.time() - mtime <= max_age_seconds:
        return {"source": "cache", "updated_at": _iso(mtime)}
    return {"source": "stale", "updated_at": _iso(mtime)}
