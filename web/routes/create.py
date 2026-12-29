#!/usr/bin/env python3
"""创建实例路由 + 任务路由。

  - GET /api/create/defaults：创建表单的网络默认值（可用域 / 子网 /
    SSH 公钥文件），按 profile + region 从部署配置里取（与机器人开机
    表单同一套 get_deploy_defaults：环境变量 MBOT_PLAN_* 是主区默认
    值，region_plans.json 里有该 (profile, region) 配置时用该区域
    的；region 不传时用该 profile 的主区）。SSH 公钥文件只在服务器
    上真实存在时才返回路径，没有就不填；可用域/子网未配置时返回空串。
  - POST /api/create：先 can_launch 预检，不通过返回 400；通过则建
    任务、后台线程跑 Grabber 抢机，返回 {task_id}。
  - GET /api/tasks：任务列表。
  - GET /api/tasks/{id}：单个任务（含日志与结果）。
  - POST /api/tasks/{id}/cancel：取消任务。

注意：A1.Flex 的 ocpus / memory_gb 透传给 Grabber，以 --shape-config
传给 launch（E2.1.Micro 是固定规格，Grabber 不传 shape-config）；
boot_volume_size_gbs / assign_public_ip / assign_ipv6 / min_delay /
max_delay / user_data 也全部透传给 Grabber（见 oci/grabber.py）。
ssh_keys_file 是可选项：为空时 Grabber 不传 --ssh-authorized-keys-file
（root 密码登录默认开启，建完实例仍能 root 登录）。v2.39.0 起公钥
有三种填法（粘贴内容 ssh_public_key / 自动生成 / 上传 .pub 到服务
器 keys 文件），任选其一；内容非空时优先于文件路径。三种全留空
就是不用公钥——后端绝不回退到部署配置的 keys 文件，默认值接口
也不再返回 keys 路径，表单开机时公钥栏留空。

镜像解析：前端创建表单下拉传的是架构占位符
（ocid1.image.oc1..xxxxxxxx-aarch64 / -x86），resolve_image_id()
先看 config.IMAGE_IDS 表里有没有所选区域的镜像，没有时按区域
现查（oci/images.py，v2.37.0）；部署时必须把 IMAGE_IDS 填成真实值，
否则创建会报 400 提示配置镜像。
"""

import os
import shutil
import subprocess
import tempfile
from typing import Optional

from fastapi import (APIRouter, Depends, File, HTTPException, Query,
                     UploadFile)
from pydantic import BaseModel, Field

from oci.client import OCIError
from oci.dd_init import (DD_DISABLED_MESSAGE, DD_ENABLED,
                         dedupe_ssh_public_keys,
                         validate_ssh_public_key)
from oci.images import resolve_region_image_id
from oci.instance import get_image_arch
from oci.network import (PUBLIC_IP_MODE_EPHEMERAL,
                         PUBLIC_IP_MODE_RESERVED_EXISTING,
                         PUBLIC_IP_MODE_RESERVED_NEW, PUBLIC_IP_MODES,
                         list_unbound_reserved_ips)
from oci.quota import can_launch, check_a1_single_instance_cap
from tgbot import config as bot_config
from tgbot.bark import load_bark_config
from tgbot.i18n import get_user_lang
from tgbot.boot_form import (
    AD_PLACEHOLDER,
    SSH_KEYS_PLACEHOLDER,
    SUBNET_PLACEHOLDER,
    build_user_data,
    generate_root_password,
    get_deploy_defaults,
)
from web import config
from web.deps import (
    effective_region,
    error_response,
    get_current_user,
    oci_error_response,
    resolve_profile,
    require_privileged_profile,
)
from web.tasks import (PLAN_DEFAULTS, TASKS, image_region,
                       start_grab_task, subnet_region,
                       validate_image_region, validate_subnet_region)

router = APIRouter()

# Frontend image dropdown arch placeholder suffix -> key in IMAGE_IDS. 前端镜像下拉的架构占位符后缀 -> IMAGE_IDS 的键。
_IMAGE_PLACEHOLDER_SUFFIX = {
    "-aarch64": "aarch64",
    "-x86": "x86_64",
}

# Shape -> required image architecture (only the two free shapes are supported). 形状 -> 要求的镜像架构（只支持两种免费形状）。
_SHAPE_ARCH = {
    "VM.Standard.A1.Flex": "aarch64",
    "VM.Standard.E2.1.Micro": "x86_64",
}

# Shape to suggest when the image architecture matches the other shape. 镜像架构对上另一个形状时，建议换成的形状。
_ARCH_SHAPE = {
    "aarch64": "VM.Standard.A1.Flex",
    "x86_64": "VM.Standard.E2.1.Micro",
}

# SSH 公钥上传：单次上传上限 16KB（.pub 文本很小，超了必是传错文件）。
MAX_SSH_KEY_BYTES = 16 * 1024

# 合法 SSH 公钥行前缀（OpenSSH 公钥第一段）。只认这些，私钥/其他
# 文本直接拒绝，避免把私钥误当公钥写进 keys 文件。
_SSH_KEY_PREFIXES = (
    "ssh-rsa ", "ssh-dss ", "ssh-ed25519 ", "ecdsa-sha2-nistp256 ",
    "ecdsa-sha2-nistp384 ", "ecdsa-sha2-nistp521 ",
    "sk-ssh-ed25519@openssh.com ", "sk-ecdsa-sha2-nistp256@openssh.com ",
)


def _ssh_keys_target_path():
    """上传的 .pub 要追加到的 keys 文件路径。

    优先用部署配置里的 MBOT_PLAN_SSH_KEYS_FILE（.160 上是
    /root/admin_ssh_keys.pub）；没配时落到 ~/admin_ssh_keys.pub
    （root 跑面板时即 /root/admin_ssh_keys.pub）。创建表单的
    loadDefaults 读的是同一路径，上传完自动填入。
    """
    configured = (PLAN_DEFAULTS.get("ssh_keys_file") or "").strip()
    if configured and configured != SSH_KEYS_PLACEHOLDER \
            and os.path.isabs(configured):
        return configured
    return os.path.expanduser("~/admin_ssh_keys.pub")


def _parse_ssh_public_keys(raw):
    """从上传的 .pub 文本里提取合法公钥行。

    返回 (keys, error)：keys 是去重后的公钥行列表；error 非空时
    说明内容不对（空文件 / 没有合法公钥行 / 含私钥标记），调用方
    直接报给用户。私钥绝不写入。
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return [], "上传的不是文本文件"
    if "PRIVATE KEY-----" in text:
        return [], "上传的是私钥，不是公钥（.pub 文件）"
    keys = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # 真解析校验（含 ecdsa/sk）：只看前缀会把 ssh-ed25519
        # AAAA… 伪造公钥写进 keys 文件，DD 后当用户 key 计数。
        try:
            keys.append(validate_ssh_public_key(line))
        except ValueError:
            return [], f"有一行不是合法的 SSH 公钥：{line[:40]}……"
    if not keys:
        return [], "文件里没有合法的 SSH 公钥"
    # 按 (类型, blob) 身份去重（改注释重复上传只留一条）。
    return dedupe_ssh_public_keys(keys), None


def check_image_shape_match(shape, image_arch):
    """镜像架构与形状事前校验（ARM 全功能测试 Bug 6）。

    image_arch 是已知的镜像架构（占位符取自后缀，真实 OCID 由
    get_image_arch 查 display-name 推断）；推断不出（None）或形状
    不在免费形状表里时不校验、不阻塞。不匹配时抛 ValueError，
    路由转成 400 明文报错，不等抢机任务跑到 OCI 才报 InvalidParameter。
    """
    required_arch = _SHAPE_ARCH.get(shape)
    if not image_arch or not required_arch or image_arch == required_arch:
        return
    arch_label = "ARM" if image_arch == "aarch64" else "x86"
    raise ValueError(
        f"镜像架构与形状不匹配：镜像是 {image_arch}（{arch_label}），"
        f"形状 {shape} 需要 {required_arch} 镜像。"
        f"请换成 {required_arch} 镜像，或把形状改成 "
        f"{_ARCH_SHAPE[image_arch]}。")


def resolve_image_id(image_id, region=None, cli=None,
                     compartment_id=None):
    """把前端传来的镜像值解析成真实镜像 OCID。

    - 架构占位符（如 ocid1.image.oc1..xxxxxxxx-aarch64）：v2.37.0
      起区域感知。region 没传时保持旧行为（查 config.IMAGE_IDS）；
      传了 region 时：
        * 表里已有同区域的真实镜像：直接用它（不调 OCI）；
        * 表里的镜像是另一区的真实 OCID（本次 bug 的场景：表里只有
          新加坡镜像，却要在圣何塞建机）：按所选区域走
          oci/images.py 的 resolve_region_image_id() 现查该区域
          镜像，绝不把新加坡镜像拿去圣何塞建；
        * 表里未配置（占位符）且 cli 可用时：同样现查该区域镜像，
          查不到时抛错（文案保留 IMAGE_IDS 关键字）；
        * cli 不可用（测试替身等）时：保持旧行为（返回表值或旧报错），
          下游的 validate_image_region 再拦跨区镜像。
    - 其他值（部署时直接传的真实 OCID）：原样返回，下游
      validate_image_region 校验区域。
    """
    for suffix, arch in _IMAGE_PLACEHOLDER_SUFFIX.items():
        if image_id.endswith(suffix):
            table_id = config.IMAGE_IDS.get(arch, "")
            if region:
                wanted = region.lower()
                table_region = image_region(table_id)
                if table_region == wanted:
                    return table_id
                usable_cli = (cli is not None and compartment_id
                              and callable(
                                  getattr(cli, "sdk_list_images", None)))
                if table_region is not None and table_region != wanted:
                    # 表里是另一区的真实镜像：现查所选区域的镜像。
                    if usable_cli:
                        return resolve_region_image_id(
                            cli, compartment_id, wanted, arch,
                            fallback_image_id=table_id)
                    return table_id
                if (not table_id or "xxxxxxxx" in table_id) \
                        and usable_cli:
                    # 表里未配置：现查所选区域的镜像。
                    try:
                        return resolve_region_image_id(
                            cli, compartment_id, wanted, arch)
                    except ValueError as exc:
                        raise ValueError(
                            f"{exc}请在 web/config.py 的 IMAGE_IDS 里"
                            "填入真实值后再创建。") from exc
            real_id = table_id
            if not real_id or "xxxxxxxx" in real_id:
                raise ValueError(
                    f"未配置 {arch} 架构的真实镜像 OCID：请在 "
                    "web/config.py 的 IMAGE_IDS 里填入真实值后再创建。")
            return real_id
    if "xxxxxxxx" in image_id:
        raise ValueError(
            "镜像 OCID 是占位符：请在 web/config.py 的 IMAGE_IDS 里"
            "填入真实镜像 OCID 后再创建。")
    return image_id


class CreateBody(BaseModel):
    """创建实例请求体。

    boot_volume_size_gbs: 引导卷大小（GB），OCI 要求 47-200，超范围 422。
    min_delay / max_delay: 抢机延迟区间（秒），0 表示不指定（用 Grabber
        默认 25 +/- 5 秒）；max < min 时路由返回 400。
    root_login: 是否用 cloud-init 设 root 密码（默认开启；用户要求建完
        实例一定能 root 登录）。开启且 root_password 为空时后端生成
        UUID 密码；密码随响应返回一次（前端弹窗展示），并在抢机成功
        的双通道通知里带上，不写进任务详情。
    user_data: 开机脚本原文；与 root 密码共存时拼进同一份 cloud-init，
        脚本本身是 #cloud-config 时与密码冲突，返回 400。
    ssh_keys_file: SSH 公钥文件路径（可选项，默认空）：为空时 Grabber
        不传 --ssh-authorized-keys-file，实例只靠 root 密码登录。
    ssh_public_key: 粘贴 / 自动生成的 SSH 公钥内容（可选项，默认空，
        v2.39.0）：单行公钥，非空时用 validate_ssh_public_key 严格
        校验（非法报 400）；内容优先于 ssh_keys_file。两者都空就是
        不用公钥，后端绝不回退到部署配置的 keys 文件。
    region: 工作区域（可选项）：不传时用该 profile 的主区；传了则在
        该订阅区域创建（须是该账号的订阅区域，否则 400）。
    """

    profile: str = None
    region: str = None
    shape: str
    ocpus: int = 0
    memory_gb: int = 0
    image_id: str
    subnet_id: str
    availability_domain: str
    display_name: str
    ssh_keys_file: str = ""
    ssh_public_key: str = ""
    target_cpu: str = None
    # Disk: None means the image default (47 GB); an explicit size must be at least 50 GB — an explicit 47 is rejected by OCI (InvalidParameter). 硬盘：None 表示用镜像默认（47GB）；显式指定最少 50GB——显式传 47 会被 OCI 拒绝（InvalidParameter）。
    # The frontend form treats 47 as the default and converts it to null when sending the request (see create.js). 前端表单 47 即默认，发请求时转成 null（见 create.js）。
    boot_volume_size_gbs: Optional[int] = Field(default=None, ge=50,
                                                le=200)
    assign_public_ip: bool = True
    # IPv6 默认关闭（2026-12-08 用户定：默认不开，勾选则延时开——安装时
    # IPv6 一律关，DD 完成后再由面板经 SSH 延时开启，见
    # oci/dd_init.enable_ipv6_delayed；勾选时建机仍分配 VNIC IPv6，
    # 只不开客机侧）。
    assign_ipv6: bool = False
    # 公网 IP 三选一（见 oci/network.py 的 PUBLIC_IP_MODE_*）：
    # ephemeral = 自动分配临时 IP（默认）；reserved_existing = 用一个
    # 已有的保留 IP（reserved_ip_id 必填）；reserved_new = 新建一个
    # 保留 IP 并使用。后两种建机时不分配临时 IP，实例 RUNNING 后立
    # 即绑定保留 IP，绑定失败任务直接报错（见 oci/grabber.py）。
    public_ip_mode: str = PUBLIC_IP_MODE_EPHEMERAL
    reserved_ip_id: Optional[str] = None
    min_delay: int = Field(default=0, ge=0)
    max_delay: int = Field(default=0, ge=0)
    user_data: str = ""
    root_login: bool = True
    root_password: str = ""
    # DD 重装（v2.41.0）：开时 user-data 是纯密码 cloud-config，实例先
    # 正常启动到 Ubuntu，DD 改由 SSH 触发（见 oci/dd_init.
    # trigger_dd_via_ssh）；user_data 原文改作 DD 完成后的初始化脚本
    # （经 SSH 执行，不进 user-data）。
    dd: bool = False
    # DD 后是否安装 VPS 安全加固脚本（v2.35.0 开关，默认装）：
    # 关时 DD 完成后只跑用户自己的初始化脚本，不传、不跑 dd_security.sh。
    install_security: bool = True
    # DD 完成后是否关闭密码登录（P0-16，默认关密码、只留 SSH 密钥）：
    # 只在 DD 启用时生效；DD 关时实例留在 Ubuntu，密码登录保持原样。
    # 关密码须同时满足两条（用户定规则 2026-12-08）：(1) 用户提供了
    # 自己的 SSH 公钥（粘贴/生成或 ssh_keys_file 里有），(2) 本复选框
    # 勾上。选密码（没提供自己的 key）时哪怕勾上也不关；guard 公钥
    # （面板管理 key）永远不计入。用户 key 已在表里也算满足 (1)。
    # run_dd_init 里以后端判断为准（fail-closed）。
    disable_password_login: bool = True
    # SSH 端口（开机/DD 表单，默认 DD_SSH_PORT）：DD 开时 InstallNET 与
    # 加固脚本把 SSH 改成这个端口；DD 关时实例留在 22，该值只作记录
    # （连机时优先试它，再回落 22）。不填/空即默认；非法值报 400。
    ssh_port: int | None = Field(default=None, ge=1, le=65535)


def _notify_chat_id():
    """通知用的 chat_id：Bark 配置里记的 > 白名单第一个用户 ID。"""
    chat_id = load_bark_config().get("chat_id")
    if not chat_id and bot_config.ALLOWED_USER_IDS:
        chat_id = next(iter(bot_config.ALLOWED_USER_IDS))
    return chat_id


def _ad_region(availability_domain):
    """从可用域字符串里解析区域代码（如 wgwP:AP-SINGAPORE-1-AD-1 ->
    ap-singapore-1）；格式不对时返回 None（调用方不过滤）。
    v2.37.1：不带租户前缀的 US-SANJOSE-1-AD-1 也能解析（以前
    split(":") 要求至少两段，裸可用域返回 None，一致性校验直接
    放行，任务里 OCI 才报 CannotParseRequest）。"""
    if not availability_domain:
        return None
    middle = availability_domain.split(":")[-1]
    idx = middle.rfind("-AD-")
    if idx <= 0:
        return None
    return middle[:idx].lower()


def _normalize_availability_domain(availability_domain, profile, region):
    """可用域补全租户前缀：OCI 的可用域名是 <前缀>:<区域>-AD-<N>
    形式（如 amiO:US-SANJOSE-1-AD-1），不带前缀的
    US-SANJOSE-1-AD-1 不是合法可用域，launch 会报
    CannotParseRequest（v2.37.0 面板实测：表单手填了不带前缀的
    可用域，一致性校验因 _ad_region 返回 None 而放行，任务里
    OCI 报 CannotParseRequest，任务日志却只剩“OCI 调用失败”）。
    有 region plan 时按 plan 的完整可用域补全（后缀须一致）；
    补不上时抛 ValueError，提交前就报清楚，不要进任务再失败。"""
    ad = (availability_domain or "").strip()
    if not ad or ":" in ad:
        return ad
    # 只有形如 <区域>-AD-<N> 的裸可用域才走补全/拒绝逻辑；"AD-1"
    # 这类不含区域信息的值（旧测试与历史配置里有）保持原样透传，
    # 不要在这里硬拦——以前就是这么透传的，OCI 真不对时下游会报错。
    if _ad_region(ad) is None:
        return ad
    try:
        deploy = get_deploy_defaults(region=region, profile=profile)
    except Exception:  # noqa: BLE001 - 部署值读不到时按补不上处理
        deploy = {}
    planned = ((deploy or {}).get("availability_domain") or "").strip()
    if planned and planned.split(":")[-1].upper() == ad.upper():
        return planned
    raise ValueError(
        f"可用域 {ad} 缺少租户前缀，OCI 不接受：请填完整可用域"
        f"（如 {planned or 'amiO:US-SANJOSE-1-AD-1'}），面板创建页"
        "的默认值里有；或先在 region_plans.json 里配好该区域。")


@router.get("/api/create/defaults")
def create_defaults(profile: str = None, region: str = None,
                    username: str = Depends(get_current_user)):
    """创建表单的网络默认值：可用域 / 子网 / SSH 公钥文件。

    与机器人开机表单用同一套部署值（get_deploy_defaults）：环境变量
    MBOT_PLAN_* 是主区默认值，region_plans.json 里有该 (profile,
    region) 配置时用该区域的。region 不传时用该 profile 的主区。
    v2.39.0：留空即不用公钥——SSH 公钥文件路径不再作为默认值返回
    （哪怕服务器上已有 keys 文件），表单开机时公钥栏留空；提交时
    空就是不用公钥，后端不回退到部署配置（见 POST /api/create）。
    可用域 / 子网未配置时返回空串，前端留空让用户手填。
    环境变量的默认部署值属于主区：所选区域与之不符且
    region_plans.json 里又没有该 (profile, region) 配置时，返回的
    AD 与所选区域对不上——此时可用域/子网留空，避免把主区的子网
    填到别的区域导致创建失败。
    """
    try:
        profile_name = profile or config.DEFAULT_PROFILE
        eff_region = effective_region(profile_name, region)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    deploy = get_deploy_defaults(region=eff_region, profile=profile_name)
    ad = deploy.get("availability_domain") or ""
    subnet = deploy.get("subnet_id") or ""
    if ad == AD_PLACEHOLDER:
        ad = ""
    if subnet == SUBNET_PLACEHOLDER:
        subnet = ""
    ad_region = _ad_region(ad) if ad else None
    if ad_region is not None and ad_region != eff_region:
        ad = ""
        subnet = ""
    # v3.66：子网区域与所选区域不一致时留空。新区 plan 有 AD/镜像
    # 但缺 subnet_id 时，部署默认值会回退主区子网（大阪表单带进
    # 新加坡子网，launch 报 NotAuthorizedOrNotFound）；留空让用户
    # 手填/先配 region_plans，绝不把异区子网填进表单。
    sub_region = subnet_region(subnet) if subnet else None
    if sub_region is not None and sub_region != eff_region:
        subnet = ""
    # v2.39.0：留空即不用公钥——默认值不再返回 keys 路径（哪怕服务器
    # 上已有 keys 文件），表单开机时公钥文件路径输入框留空；提交时
    # 空就是不用公钥，后端不回退到部署配置。字段名保留，前端按空串
    # 处理，不填。
    return {
        "ok": True,
        "profile": profile_name,
        "region": eff_region,
        "availability_domain": ad,
        "subnet_id": subnet,
        "ssh_keys_file": "",
        "ssh_keys_file_exists": False,
    }


@router.get("/api/reserved-ips")
def list_reserved_ips(profile: str = None, region: str = None,
                      username: str = Depends(get_current_user)):
    """未绑定的保留 IP 列表（创建页“使用已有保留 IP”下拉的数据源）。

    按 profile + region 解析账号与区域，返回该区域下未绑定的保留
    IP（lifetime=RESERVED 且未分配，见 oci/network.py 的
    list_unbound_reserved_ips）。region 不传时用该 profile 的主区。
    """
    try:
        cli, compartment_id = resolve_profile(profile, region)
        ips = list_unbound_reserved_ips(cli, compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True, "reserved_ips": ips}


@router.post("/api/create")
def create_instance(body: CreateBody,
                    username: str = Depends(get_current_user)):
    """创建实例（抢机）：配额预检通过后在后台线程跑 Grabber。"""
    # v2.42.2：DD 全局禁用——DD 开时直接 400 拒绝，不进配额预检、
    # 不建任务，绝不走到 DD 触发。
    if body.dd and not DD_ENABLED:
        return error_response(DD_DISABLED_MESSAGE, status_code=400)
    if body.max_delay < body.min_delay:
        return error_response(
            f"最大延迟（{body.max_delay} 秒）不能小于最小延迟"
            f"（{body.min_delay} 秒）", status_code=400)
    # 公网 IP 选项校验（提交前拦住，不进配额预检、不建任务）：
    # 模式非法、或选了“已有保留 IP”却没给 OCID，都直接 400。
    if body.public_ip_mode not in PUBLIC_IP_MODES:
        return error_response(
            f"公网 IP 选项无效：{body.public_ip_mode}（应为 "
            f"{' / '.join(PUBLIC_IP_MODES)}）", status_code=400)
    if (body.public_ip_mode == PUBLIC_IP_MODE_RESERVED_EXISTING
            and not (body.reserved_ip_id or "").strip()):
        return error_response(
            "已选“使用已有保留 IP”，但没有指定保留 IP",
            status_code=400)
    if body.shape == "VM.Standard.A1.Flex":
        cap_error = check_a1_single_instance_cap(body.ocpus,
                                                 body.memory_gb)
        if cap_error:
            return error_response(cap_error, status_code=400)
    # 低权账号守卫（2026-11-29 审计新增约束）：只读 / Bot API 账号
    # 没有创建实例的权限，直接 403 中文报错，不等 OCI 报错再转述；
    # iam_admin 不拦（计算权限由 OCI Policy 另定，OCI 调用失败时走脱敏错误）。
    try:
        require_privileged_profile(body.profile)
    except HTTPException as exc:
        return error_response(exc.detail, status_code=exc.status_code)
    try:
        cli, compartment_id = resolve_profile(body.profile, body.region)
        # Availability-domain / region consistency check: the deploy values are for the home region, so without a region plan for another region the form may carry the home region's AD, and the task would then fail in Oracle with CannotParseRequest (the bot has the same problem, see tgbot/boot_form.py's deploy_region_mismatch). 可用域与所选区域一致性校验：部署值是主区的，别的区没配 region plan 时表单可能填进主区的 AD，提交后任务里 Oracle 会报 CannotParseRequest（机器人端同类问题，见 tgbot/boot_form.py 的 deploy_region_mismatch）。
        profile_name = body.profile or config.DEFAULT_PROFILE
        region = effective_region(profile_name, body.region)
        # v2.37.1：裸可用域（不带租户前缀）先补全，补不上在提交前
        # 就报 400，不要放进任务再让 OCI 报 CannotParseRequest。
        body.availability_domain = _normalize_availability_domain(
            body.availability_domain, profile_name, region)
        ad_region = _ad_region(body.availability_domain)
        if ad_region is not None and ad_region != region:
            raise ValueError(
                f"可用域是 {ad_region} 区的，与所选区域 {region} 不一致："
                f"{profile_name}/{region} 还没有配置开机网络，请先在 "
                "region_plans.json 里配好，或切到已配置的账号/区域再创建。")
        ok, reason = can_launch(cli, compartment_id, body.shape,
                                ocpus=body.ocpus, memory_gb=body.memory_gb)
        if not ok:
            return error_response(f"配额预检不通过：{reason}", status_code=400)
        image_id = resolve_image_id(body.image_id, region=region,
                                    cli=cli,
                                    compartment_id=compartment_id)
        # Image region vs task region check (v2.32.3): OCI images are
        # regional — a Singapore image OCID launched in San Jose fails
        # with ResourceNotFound. Same idea as the AD check above:
        # reject at submit time instead of failing the grab.
        # 镜像区域与任务区域一致性校验（v2.32.3）：OCI 镜像是区域性的，
        # 新加坡镜像在圣何塞 launch 会报 ResourceNotFound；与可用域
        # 校验同理，提交前拦住（start_grab_task 里还有同一道关）。
        validate_image_region(image_id, region)
        # v3.66：子网区域校验同理，提交前 400，不进任务再失败。
        validate_subnet_region(body.subnet_id, region)
        # Image arch vs shape pre-check: the placeholder's arch comes from its suffix (no OCI call); a real OCID is looked up via image get and inferred from its display name. 镜像架构与形状事前校验：占位符的架构取自后缀（不调 OCI），真实 OCID 查 image get 从显示名推断。
        placeholder_arch = None
        for suffix, arch in _IMAGE_PLACEHOLDER_SUFFIX.items():
            if body.image_id.endswith(suffix):
                placeholder_arch = arch
                break
        check_image_shape_match(
            body.shape, placeholder_arch or get_image_arch(cli, image_id))
        # Root password: when enabled and empty, the backend generates a UUID; it is combined with the boot script into the same cloud-init (a script that is itself #cloud-config conflicts and returns 400). root 密码：开启时为空则后端生成 UUID；与开机脚本拼进同一份 cloud-init（脚本本身是 #cloud-config 时冲突，报 400）。
        root_password = None
        if body.root_login:
            root_password = body.root_password.strip() or \
                generate_root_password()
        # The script is passed through verbatim (only checked for blankness, never stripped). 脚本原文透传（只判断是否为空白，不 strip 内容）。
        script = body.user_data or None
        if script is not None and not script.strip():
            script = None
        user_data = None
        if root_password or body.dd:
            # The password and the script are combined into one cloud-init (a script that is itself #cloud-config conflicts, so build_user_data raises ValueError -> 400). 密码与脚本拼进同一份 cloud-init（脚本本身是 #cloud-config 时冲突，build_user_data 抛 ValueError -> 400）。DD 开时 user-data 是纯密码 cloud-config（v2.41.0：不再是 DD 命令脚本，实例先正常启动到 Ubuntu，DD 改由 SSH 触发，见 oci/dd_init.trigger_dd_via_ssh），脚本原文改作 DD 后的初始化脚本。
            user_data = build_user_data(root_password, script,
                                        dd=bool(body.dd),
                                        ssh_port=body.ssh_port)
        else:
            # Without a root password, the script goes straight through to the Grabber (old behavior, no normalization). 不设 root 密码时脚本原文直通 Grabber（旧行为，不做归一化）。
            user_data = script
        # SSH 公钥内容（粘贴 / 生成，v2.39.0）：非空时严格校验，非法
        # 报 400；内容优先于 ssh_keys_file（见 web/tasks.py）。两者
        # 都空就是不用公钥，只靠 root 密码登录——后端绝不回退到部署
        # 配置的 keys 文件。
        ssh_public_key = (body.ssh_public_key or "").strip()
        if ssh_public_key:
            try:
                ssh_public_key = validate_ssh_public_key(ssh_public_key)
            except ValueError as exc:
                return error_response(
                    f"SSH 公钥内容无效：{exc}", status_code=400)
        params = {
            "availability_domain": body.availability_domain,
            "shape": body.shape,
            "ocpus": body.ocpus,
            "memory_gb": body.memory_gb,
            "image_id": image_id,
            "subnet_id": body.subnet_id,
            "display_name": body.display_name,
            "ssh_keys_file": body.ssh_keys_file,
            "ssh_public_key": ssh_public_key,
            "target_cpu": body.target_cpu,
            "boot_volume_size_gbs": body.boot_volume_size_gbs,
            # 公网 IP：临时 IP 时按表单值（默认 True）；选了保留 IP
            # 时强制 False（不产生临时 IP），保留 IP 选择透传给
            # Grabber（RUNNING 后绑定，见 oci/grabber.py）。
            "assign_public_ip": (
                body.assign_public_ip
                if body.public_ip_mode == PUBLIC_IP_MODE_EPHEMERAL
                else False),
            "reserved_ip_id": (
                body.reserved_ip_id.strip()
                if body.public_ip_mode == PUBLIC_IP_MODE_RESERVED_EXISTING
                and body.reserved_ip_id else None),
            "reserved_ip_create": (
                body.public_ip_mode == PUBLIC_IP_MODE_RESERVED_NEW),
            "assign_ipv6": body.assign_ipv6,
            "min_delay": body.min_delay,
            "max_delay": body.max_delay,
            "user_data": user_data,
            # DD 重装：初始化脚本原文与开关透传给抢机成功后的 DD 任务。
            "dd": bool(body.dd),
            "install_security": bool(body.install_security),
            "disable_password_login": bool(body.disable_password_login),
            "ssh_port": body.ssh_port,
            "init_script": script,
        }
        # Dual-channel notification info (passed in memory to the thread; the password is saved to the per-instance credential store when the instance boots successfully, for later SSH / DD logins). 双通道通知信息（内存里传给线程；开机成功后密码会按实例存进凭据库，供之后 SSH / DD 登录用）。
        _notify_cid = _notify_chat_id()
        notify = {
            "token": bot_config.TELEGRAM_BOT_TOKEN,
            "chat_id": _notify_cid,
            "profile_label": bot_config.profile_display_name(profile_name),
            "region_label": bot_config.get_region_label(region),
            "region_code": region,
            "home_region_code": bot_config.get_profile_config(
                profile_name)["region"],
            "root_password": root_password,
            # v2.40.0：通知语言随收通知的 Telegram 用户（机器人端存的
            # 语言偏好，读不到时默认中文）。
            "lang": get_user_lang(_notify_cid),
        }
        task_id = start_grab_task(TASKS, cli, compartment_id, params,
                                  notify=notify)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    # The root password is returned with the response once (shown once in the frontend modal); the server also keeps it in the per-instance credential store for later SSH / DD logins (tgbot/instance_credentials.py). It is also included in the boot-success Telegram/Bark notification together with the SSH port (v2.40.0, user explicitly requested on 2026-12-07; this overrides the 2026-11-29 audit S2 rule that kept it out of notifications). It is NEVER returned again by any later API (GET /api/instances/{id}/password only reports has_root_password). root 密码随响应返回一次（前端弹窗展示一次，并注明只显示一次）；服务端还会把它按实例存进凭据库，供之后 SSH / DD 登录用。开机成功通知（Telegram/Bark）里也会带密码和 SSH 端口（v2.40.0，用户 2026-12-07 明确要求，推翻 2026-11-29 审计 S2 的旧规则），之后任何接口也不再返回它（GET 密码接口只返回是否已保存）。
    return {"ok": True, "task_id": task_id,
            "root_password": root_password,
            "one_time": True,
            "notice": "root 密码只显示一次，请立即记下；"
                      "之后任何接口都不会再返回它，"
                      "开机成功通知里会带密码和 SSH 端口。"}


@router.get("/api/tasks")
def list_tasks(limit: int = Query(default=100, ge=0, le=1000),
               username: str = Depends(get_current_user)):
    """任务摘要列表：最近 limit 条（默认 100）+ 全部运行中。

    摘要不含 logs/result 大字段（详情走 GET /api/tasks/{id} 全量）；
    响应结构向后兼容 {ok, tasks}，另加 total/limit 供前端知总数。
    前端每 5 秒轮询本接口，全量返回曾达数 MB。
    """
    tasks, total = TASKS.list_summary(limit=limit)
    return {"ok": True, "tasks": tasks, "total": total, "limit": limit}


@router.get("/api/tasks/{task_id}")
def get_task(task_id: str, username: str = Depends(get_current_user)):
    """单个任务详情（含日志与结果）。"""
    task = TASKS.get(task_id)
    if task is None:
        return error_response(f"任务不存在：{task_id}", status_code=404)
    return {"ok": True, "task": task}


@router.post("/api/tasks/{task_id}/cancel")
def cancel_task(task_id: str, username: str = Depends(get_current_user)):
    """取消任务（只对 pending/running 的任务有效）。"""
    if TASKS.get(task_id) is None:
        return error_response(f"任务不存在：{task_id}", status_code=404)
    if not TASKS.cancel(task_id):
        return error_response("任务已结束，无法取消", status_code=400)
    return {"ok": True, "task_id": task_id}


@router.delete("/api/tasks/{task_id}")
def delete_task(task_id: str, username: str = Depends(get_current_user)):
    """删除任务（只对已结束的任务有效；运行中的任务须先取消）。"""
    if TASKS.get(task_id) is None:
        return error_response(f"任务不存在：{task_id}", status_code=404)
    if not TASKS.delete(task_id):
        return error_response("任务还在运行中，请先取消", status_code=400)
    return {"ok": True, "task_id": task_id}


@router.post("/api/ssh-keys/generate")
def generate_ssh_keypair(username: str = Depends(get_current_user)):
    """自动生成一对 ed25519 SSH 密钥（v2.39.0，须登录）。

    只在用户点了“自动生成密钥对”后才跑，页面加载时绝不自动生成。
    用 ssh-keygen（不用 shell、加 timeout）在临时目录里生成，读出
    公钥与私钥后立即删掉整个临时目录；私钥只随本次响应返回一次，
    服务端不保存、不记日志，前端也不得存 localStorage（只显示一次
    供用户下载保存）。ssh-keygen 不存在报 500 明文。
    返回 {ok, public_key, private_key}。
    """
    if shutil.which("ssh-keygen") is None:
        return error_response(
            "服务器上没有 ssh-keygen，无法生成密钥对", status_code=500)
    tmpdir = tempfile.mkdtemp(prefix="mbot-ssh-keygen-")
    try:
        key_path = os.path.join(tmpdir, "id_ed25519")
        proc = subprocess.run(
            ["ssh-keygen", "-t", "ed25519", "-N", "", "-f", key_path],
            capture_output=True, text=True, timeout=30)
        if proc.returncode != 0:
            return error_response("生成密钥对失败：ssh-keygen 未成功",
                                  status_code=500)
        with open(key_path + ".pub", encoding="utf-8") as f:
            public_key = f.read().strip()
        with open(key_path, encoding="utf-8") as f:
            private_key = f.read()
        try:
            public_key = validate_ssh_public_key(public_key)
        except ValueError:
            return error_response("生成的公钥校验失败",
                                  status_code=500)
        if not private_key.startswith("-----BEGIN OPENSSH PRIVATE KEY-----"):
            return error_response("生成的私钥格式异常",
                                  status_code=500)
        return {"ok": True, "public_key": public_key,
                "private_key": private_key}
    except subprocess.TimeoutExpired:
        return error_response("生成密钥对超时", status_code=500)
    finally:
        # 临时目录（含私钥）立即删掉，不留盘；私钥绝不记日志。
        shutil.rmtree(tmpdir, ignore_errors=True)


@router.post("/api/ssh-keys/upload")
async def upload_ssh_keys(key_file: UploadFile = File(...),
                          username: str = Depends(get_current_user)):
    """上传 SSH 公钥（.pub）到面板服务器的 keys 文件（multipart，key_file 字段）。

    追加（去重）到 _ssh_keys_target_path() 的文件里：创建表单的
    SSH 公钥路径指向的就是它，上传完前端自动把该路径填进表单；
    DD 开时 _dd_security_payload 会读这个文件，DD 完成后用
    add_ssh_keys 把里面的公钥补回新系统的 authorized_keys。
    只接受合法公钥行，私钥与超大文件直接拒绝；响应只回路径与条
    数，不回显公钥内容。
    """
    raw = await key_file.read(MAX_SSH_KEY_BYTES + 1)
    await key_file.close()
    if len(raw) > MAX_SSH_KEY_BYTES:
        return error_response("公钥文件超过 16KB", status_code=400)
    keys, err = _parse_ssh_public_keys(raw)
    if err:
        return error_response(err, status_code=400)
    target = _ssh_keys_target_path()
    try:
        existing = []
        if os.path.isfile(target):
            with open(target, encoding="utf-8") as f:
                existing = []
                for ln in f:
                    ln = ln.strip()
                    if not ln or ln.startswith("#"):
                        continue
                    try:
                        existing.append(validate_ssh_public_key(ln))
                    except ValueError:
                        continue
        # 先对 existing 按身份去重再算 added：旧文件可能有同一公钥
        # 不同注释的多行，不去重会算出负数/少报新增。
        existing = dedupe_ssh_public_keys(existing)
        merged = dedupe_ssh_public_keys(existing + keys)
        added = len(merged) - len(existing)
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            f.write("\n".join(merged) + "\n")
        os.chmod(target, 0o600)
    except OSError as exc:
        return error_response(f"写入公钥文件失败：{exc}", status_code=500)
    return {"ok": True, "ssh_keys_file": target, "added": added,
            "total": len(merged)}
