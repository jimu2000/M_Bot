#!/usr/bin/env python3
"""按区域解析系统镜像（v2.37.0，修“镜像按区域”bug）。

背景：面板以前只存了一套新加坡镜像（web/config.py 的 IMAGE_IDS），
web/routes/create.py 与 tgbot/boot_form.py 的 resolve_image_id()
都不管区域、直接查这张表；圣何塞建 3c18g ARM 时
web/tasks.py 的 validate_image_region() 再拿镜像 OCID 里的区域与
任务区域比对，不一致就抛“镜像区域不匹配”，根本建不了。

修法：占位符 / 主区默认值跨区时，不再直接用新加坡镜像，而是按
所选区域现查该区域的系统镜像（OCI SDK list_images），取指定架构
创建时间最新的一条。web 端与机器人端共用本模块这一份逻辑，
不要各写一份。

本模块是纯逻辑（只调传入的 cli.sdk_list_images），mock 友好：
单元测试传一个 sdk_list_images 返回假镜像列表的 fake cli 即可，
不碰网络、不读配置、不写真实 OCID。
"""

from oci.instance import image_arch_from_name

# 默认系统镜像（与面板创建表单一致：Canonical Ubuntu 24.04）。
DEFAULT_OPERATING_SYSTEM = "Canonical Ubuntu"
DEFAULT_OPERATING_SYSTEM_VERSION = "24.04"


def _ocid_region(image_id):
    """从镜像 OCID 里解析区域代码（与 web/tasks.py 的 image_region
    同逻辑，这里留一份本地实现，避免 oci 层反向依赖 web 层）。

    ocid1.image.oc1.<region>.<unique> -> <region>；占位符或格式
    不对时返回 None。
    """
    if not isinstance(image_id, str):
        return None
    parts = image_id.split(".")
    if (len(parts) >= 4 and parts[0] == "ocid1"
            and parts[1] == "image" and parts[2] == "oc1"):
        region = parts[3]
        return region.lower() if region else None
    return None


def _image_field(item, *names):
    """取镜像字典里的字段：SDK 返回 kebab-case（如 display-name），
    mock / 旧数据可能是 snake_case，两边都认。"""
    item = item or {}
    for name in names:
        value = item.get(name)
        if value is not None:
            return value
    return None


def get_region_image(cli, compartment_id, region, arch,
                     operating_system=DEFAULT_OPERATING_SYSTEM,
                     operating_system_version=(
                         DEFAULT_OPERATING_SYSTEM_VERSION)):
    """列出指定区域的系统镜像，取指定架构创建时间最新的一条，返回其 OCID。

    用 cli.sdk_list_images(compartment_id, operating_system,
    operating_system_version, region=region) 列出该区域的系统镜像，
    按 oci/instance.py 的 image_arch_from_name 从 display-name
    筛出指定架构，取 time-created 最新的一条。

    列不到（空列表）、或没有该架构的镜像时抛 ValueError，文案写明
    区域、架构、操作系统版本。SDK 本身的调用失败（认证 / 限流 /
    网络等 OCIError）原样抛出，调用方按 OCI 错误处理，不伪装成
    “该区没有镜像”。
    """
    if arch not in ("aarch64", "x86_64"):
        raise ValueError(
            f"未知的镜像架构：{arch!r}（只支持 aarch64 / x86_64）")
    region = (region or "").strip().lower()
    if not region:
        raise ValueError("未指定区域：无法按区域解析系统镜像")
    images = cli.sdk_list_images(
        compartment_id, operating_system, operating_system_version,
        region=region)
    if not isinstance(images, list):
        raise ValueError(
            f"列出 {region} 区的 {operating_system} "
            f"{operating_system_version} 镜像失败："
            "镜像列表返回异常（不是列表）")
    candidates = []
    for item in images:
        if not isinstance(item, dict):
            continue
        name = _image_field(item, "display-name", "display_name")
        inferred = image_arch_from_name(name)
        if inferred is None and arch == "x86_64":
            # OCI 的 x86_64 镜像名里不带架构后缀（如
            # Canonical-Ubuntu-24.04-2026.11.05-0），只有 aarch64
            # 的才带 -aarch64-；列表已按操作系统过滤过，名字里
            # 推断不出架构的即默认 x86_64（.160 只读验证实测：
            # 圣何塞 3 条无后缀镜像均为此命名）。
            inferred = "x86_64"
        if inferred != arch:
            continue
        image_id = _image_field(item, "id")
        if not image_id:
            continue
        created = _image_field(item, "time-created", "time_created") or ""
        candidates.append((str(created), image_id))
    if not candidates:
        raise ValueError(
            f"在 {region} 区找不到 {arch} 架构的 {operating_system} "
            f"{operating_system_version} 镜像：请确认该区域有该系统镜像，"
            "或先在 region_plans.json 里给该账号+区域配好镜像 OCID。")
    # time-created 是 ISO 时间字符串，字典序即时间序；取最大的一条。
    candidates.sort(key=lambda pair: pair[0])
    return candidates[-1][1]


def resolve_region_image_id(cli, compartment_id, region, arch,
                            fallback_image_id=None):
    """按区域解析镜像 OCID，带同区 fallback。

    先调 get_region_image() 现查该区域镜像；查不到时，若 fallback
    是同区域的有效 OCID（用 web/tasks.py 的 image_region /
    validate_image_region 判断）就用 fallback，否则抛错——绝不静默
    回落到新加坡（或其他区）的镜像，那正是本次要修的 bug。
    """
    try:
        return get_region_image(cli, compartment_id, region, arch)
    except ValueError as exc:
        lookup_error = exc
    fallback = (fallback_image_id or "").strip()
    if fallback and "xxxxxxxx" not in fallback:
        # 与 web/tasks.py 用同一套区域判断（懒加载：oci 层不反向
        # 依赖 web 层；导不进来时用本地同逻辑解析兜底）。
        try:
            from web.tasks import image_region, validate_image_region
        except Exception:  # noqa: BLE001 - 导不进来就用本地解析
            image_region = _ocid_region

            def validate_image_region(image_id, region):
                img_region = _ocid_region(image_id)
                if img_region is None:
                    return
                if (region or "").lower() and \
                        img_region != (region or "").lower():
                    raise ValueError(
                        f"镜像是 {img_region} 区的，与所选区域 "
                        f"{(region or '').lower()} 不一致")
        if image_region(fallback) == (region or "").lower():
            try:
                validate_image_region(fallback, region)
            except ValueError:
                pass
            else:
                return fallback
    raise ValueError(
        f"{lookup_error}（fallback 镜像不是 {region} 区的有效 OCID，"
        "未回落到异区镜像）")
