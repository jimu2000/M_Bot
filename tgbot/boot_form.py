#!/usr/bin/env python3
"""Telegram 机器人菜单 1（开机）的 M_Bot 风格按钮矩阵创建表单。

来源：实测记录「1. 开机」一节的实测记录。
表单每行给预设值 + 自定义，点一下打 ✅ 选中，再点取消；
延迟选一个 = 固定间隔，选两个 = 区间随机延迟；批量 vps 数；
root 密码随机选项。保留我方快捷开机预设（菜单 17 不动）。

本模块是纯逻辑（状态机 / 映射 / 校验 / user-data 生成 / 键盘渲染），
不直接调 Telegram API、不碰 OCI，单元测试不用 mock 就能跑。
async handler 在 tgbot/handlers_extra.py 里（boot_form_callback 等），
本模块只被它们调用。

表单状态（context.user_data["boot_form"]，普通 dict）：
  cpu: None | "arm" | "amd" | "intel" | 自定义形状名字符串
  os: None | "ubuntu" | "centos" | 自定义镜像 OCID 字符串
  ocpus: None | int；memory_gb: None | int
  disk_gb: None（默认）| int
  count: int | None（默认 1）
  delays: list[int]（0–2 个）
  ssh_key: "none"（默认：不用公钥，只走 root 密码登录）| "use"（使用机器人
    公钥）| "paste"（粘贴的公钥）| "generate"（自动生成的公钥）
  ssh_public_key: None | 单行公钥字符串（ssh_key 为 paste/generate 时有值）
  root_login: bool（默认 True：用户要求建完实例一定能 root 登录）
  public_ip_mode: \"ephemeral\"（默认：自动分配临时 IP）|
    \"reserved_existing\"（用已有的保留 IP，reserved_ip_id/address/name
    记选中的那个）| \"reserved_new\"（新建保留 IP 并使用）
  public_ip: bool（默认 True：三种模式都有公网 IP，仅作兼容保留）
  ipv6: bool（默认 False）
  script: None | {"name": str, "content": str}

实例名（用户 2026-11-24 定）：E2（AMD 免费）-> AMD_YYYY-MM-DD，
A1（ARM）-> ARM_YYYY-MM-DD（北京时间日期）；其他形状沿用旧格式。
表单顶部有一键开机（默认 AMD）按钮（bf:oneclick:amd），点后进确认页。

映射关系（取舍见 build_preset / resolve_* 的注释）：
  - CPU：ARM → VM.Standard.A1.Flex；AMD / INTEL → VM.Standard.E2.1.Micro
    （E2 是 AMD 芯片，免费层没有 Intel 机型，选 INTEL 时提示并按 E2 创建）。
  - 系统：Ubuntu → Canonical Ubuntu 24.04（按架构选 IMAGE_IDS）；
    CentOS → Oracle Linux（OCI 已无 CentOS 平台镜像，界面上注明，
    镜像 OCID 走环境变量 MBOT_IMAGE_OL_AARCH64 / MBOT_IMAGE_OL_X86_64）。
  - 不做"传输加密"和"强开ARM"（客户端专属功能，本项目无对应实现，
    不加假开关）。

安全说明：
  - 本模块不读取、不打印、不外传 API 私钥；镜像/子网/AD/公钥文件
    全部走环境变量，代码里只有占位符。
  - root 默认密码是 UUID4 的 32 位十六进制（只含 [0-9a-f]，没有
    YAML 与 chpasswd 的特殊字符）；密码只在确认页、启动消息与
    成功通知里显示，绝不写进 presets.json / 日志 / 任务详情（见
    handlers_extra 的 boot_go_callback 与 _run_grabber_thread）。
"""

import os
import re
import uuid
from datetime import datetime, timedelta, timezone

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from oci.dd_init import DD_DISABLED_MESSAGE, DD_ENABLED, DD_SSH_PORT
from oci.grabber import TARGET_CPU
from oci.network import (PUBLIC_IP_MODE_EPHEMERAL,
                         PUBLIC_IP_MODE_RESERVED_EXISTING,
                         PUBLIC_IP_MODE_RESERVED_NEW, PUBLIC_IP_MODES)
from tgbot import i18n as bot_i18n
from tgbot.cpu_policy import get_allowed_cpu_models
from web.config import IMAGE_IDS

BEIJING_TZ = timezone(timedelta(hours=8))

# ================= 配置区（改这里） =================
# Shape names. 形状名。
SHAPE_A1_FLEX = "VM.Standard.A1.Flex"
SHAPE_E2_MICRO = "VM.Standard.E2.1.Micro"
# CPU row presets: (callback value, button text). CPU 行预设：(callback 值, 按钮文字)。
CPU_OPTIONS = [("arm", "ARM"), ("amd", "AMD"), ("intel", "INTEL")]
# OS row presets: (callback value, button text). CentOS is shown with a *, and the text notes it maps to Oracle Linux. 系统行预设：(callback 值, 按钮文字)。CentOS 显示带 *，正文里注明已映射为 Oracle Linux。
OS_OPTIONS = [("ubuntu", "Ubuntu"), ("centos", "CentOS*")]
# Preset values for the OCPU / memory / disk / count / delay rows. 核心 / 内存 / 硬盘 / 数量 / 延迟各行的预设值。
OCPU_OPTIONS = [1, 2, 4]  # A1 free-tier per-instance cap: 4 OCPUs. A1 免费额度内单台上限 4 核。
MEMORY_OPTIONS = [1, 6, 12, 24]  # A1 free-tier per-instance cap: 24 GB. A1 免费额度内单台上限 24GB。
DISK_OPTIONS = [100, 150, 200]
COUNT_OPTIONS = [1, 2, 3, 4]
DELAY_OPTIONS = [1, 5, 10, 20, 40, 60, 100, 120, 150, 200]
# Max simultaneous values on the delay row (1 = fixed interval, 2 = random within a range). 延迟行最多同时选几个值（1 个 = 固定间隔，2 个 = 区间随机）。
DELAY_MAX_SELECTED = 2
# Custom-value validation range (matches the web create form's disk range 47-200). 自定义值校验范围（与 Web 创建表单的硬盘 47–200 一致）。
DISK_MIN_GB = 50  # When a boot disk size is given explicitly, OCI requires at least 50 GB (unspecified means the image default 47 GB). 显式指定启动盘大小时 OCI 要求至少 50GB（不指定时用镜像默认 47GB）。
DISK_MAX_GB = 200
COUNT_MIN = 1
COUNT_MAX = 10
OCPU_MIN = 1
OCPU_MAX = 80
MEMORY_MIN_GB = 1
MEMORY_MAX_GB = 1024
DELAY_MIN_SECONDS = 1
DELAY_MAX_SECONDS = 3600
# Boot script cap (chars; shared by pasted text and uploaded files). 开机脚本上限（字符数；粘贴文本与上传文件共用）。
SCRIPT_MAX_CHARS = 65536
# Root default password: a UUID4 as 32 hex chars (hyphens stripped), matching the password format in the R-Bot boot notice (32 hex chars). It contains only [0-9a-f]: no colon (chpasswd splits user and password on the first colon) and no YAML/shell special chars, so it can go straight into cloud-init's chpasswd block; 128 bits of entropy is strong enough. root 默认密码：UUID4 的 32 位十六进制（去掉连字符），与 R 探长开机通知里的密码格式一致（32 位 hex）。只含 [0-9a-f]，没有冒号（chpasswd 按第一个冒号切分用户和密码）、没有 YAML/shell 特殊字符，可直接放进 cloud-init 的 chpasswd 块；128 位熵，强度足够。
# Oracle Linux image OCID (the CentOS mapping target): read per architecture from env vars; choosing CentOS while unconfigured errors on the confirm page and names the env var. Oracle Linux 镜像 OCID（CentOS 映射目标）：按架构从环境变量读，未配置时选 CentOS 会在确认页报错并提示环境变量名。
# Lookup: oci compute image list --compartment-id <compartment OCID> --operating-system "Oracle Linux" --shape <shape>. 查法：oci compute image list --compartment-id <compartment OCID> --operating-system "Oracle Linux" --shape <形状>。
OL_IMAGE_IDS = {
    "aarch64": os.environ.get(
        "MBOT_IMAGE_OL_AARCH64", "ocid1.image.oc1..xxxxxxxx"),
    "x86_64": os.environ.get(
        "MBOT_IMAGE_OL_X86_64", "ocid1.image.oc1..xxxxxxxx"),
}
# Placeholder values (used for validation errors when deploy values are unconfigured; keep in sync with web/tasks.py PLAN_DEFAULTS and web/config.py IMAGE_IDS). 各类占位符（未配置部署值时校验报错用，与 web/tasks.py 的 PLAN_DEFAULTS / web/config.py 的 IMAGE_IDS 保持一致）。
IMAGE_PLACEHOLDER = "ocid1.image.oc1..xxxxxxxx"
SUBNET_PLACEHOLDER = "ocid1.subnet.oc1..xxxxxxxx"
AD_PLACEHOLDER = "xxxx:AP-SINGAPORE-1-AD-1"
SSH_KEYS_PLACEHOLDER = "/path/to/keys.pub"
# Where the boot script lands on the instance (when both a root password and a script exist, the script is written here via cloud-init write_files and then executed). 开机脚本在实例里的落盘路径（root 密码 + 脚本同时存在时，脚本经 cloud-init write_files 写到这里再执行）。
STARTUP_SCRIPT_PATH = "/root/mbot-startup.sh"
# =====================================================

# Callback row name -> form key (row names are the short names in callback_data). callback 行名 -> 表单键名（行名是 callback_data 里的短名）。
ROW_FORM_KEY = {
    "cpu": "cpu",
    "os": "os",
    "ocpus": "ocpus",
    "mem": "memory_gb",
    "disk": "disk_gb",
    "count": "count",
    "delay": "delays",
    "key": "ssh_key",
    "root": "root_login",
    "pubip": "public_ip_mode",
    "ipv6": "ipv6",
    "script": "script",
    "dd": "dd",
    "sec": "install_security",
    "dpl": "disable_password_login",
    "sshport": "ssh_port",
}
_SINGLE_ROWS = ("cpu", "os", "ocpus", "mem", "disk", "count")
_BINARY_ROWS = {
    "key": {"use": "use", "none": "none"},
    "root": {"off": False, "on": True},
    "ipv6": {"no": False, "yes": True},
    "dd": {"off": False, "on": True},
    "sec": {"off": False, "on": True},
    "dpl": {"off": False, "on": True},
}
# Shape name validation: starts with VM. / BM., dot-separated segments (e.g. VM.Standard.A1.Flex). 形状名校验：VM. / BM. 开头，点号分隔的段（例如 VM.Standard.A1.Flex）。
_SHAPE_RE = re.compile(r"^(VM|BM)\.[A-Za-z0-9]+(\.[A-Za-z0-9_-]+)+$")


def _dispatch115(op, payload, python_fn, extract):
    """batch115 纯判定双跑入口：桥不可用时直接走 Python。

    只消费标量判定字段；表单 dict 形状与 Rust 规格不同
    （memory_gb/disk_gb/ssh_key/... vs mem/disk/key_mode/...），
    表单本体永不跨界。守卫域外输入由调用点先行拦截走 Python。
    """
    try:
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch("batch115", op, payload,
                                python_fn, extract)


def get_deploy_defaults(region=None, profile=None):
    """部署值（可用域 / 子网 / SSH 公钥文件 + 各架构镜像 OCID）。

    与 web/tasks.py 的 PLAN_DEFAULTS 用同一批环境变量，部署时只用配一次：
      MBOT_PLAN_AD / MBOT_PLAN_SUBNET_ID / MBOT_PLAN_SSH_KEYS_FILE。
    传了 region + profile 且 region_plans.json 里有该 (profile, region)
    配置时，可用域 / 子网 / 镜像用该区域的；否则用环境变量的默认部署值
    （主区）。profile 未传时不查区域配置（子网是按租户的，不能跨账号用）。
    """
    defaults = {
        "availability_domain": os.environ.get(
            "MBOT_PLAN_AD", AD_PLACEHOLDER),
        "subnet_id": os.environ.get(
            "MBOT_PLAN_SUBNET_ID", SUBNET_PLACEHOLDER),
        "ssh_keys_file": os.environ.get(
            "MBOT_PLAN_SSH_KEYS_FILE", SSH_KEYS_PLACEHOLDER),
        "image_aarch64": IMAGE_IDS.get("aarch64") or IMAGE_PLACEHOLDER,
        "image_x86_64": IMAGE_IDS.get("x86_64") or IMAGE_PLACEHOLDER,
        "ol_aarch64": OL_IMAGE_IDS.get("aarch64") or IMAGE_PLACEHOLDER,
        "ol_x86_64": OL_IMAGE_IDS.get("x86_64") or IMAGE_PLACEHOLDER,
    }
    if region and profile:
        from tgbot.config import get_discovered_region_plan, get_region_plan
        plan = get_region_plan(profile, region)
        for key in ("availability_domain", "subnet_id", "image_aarch64",
                    "image_x86_64", "ol_aarch64", "ol_x86_64"):
            if plan.get(key):
                defaults[key] = plan[key]
        # 新账号自动识别（2026-11-30）：静态配置里缺的键现向 OCI
        # 发现一次（可用域/子网/镜像），发现失败时静默回退环境变量
        # 默认值，绝不阻塞表单；发现的值已回写进 region_plans.json。
        missing = [key for key in ("availability_domain", "subnet_id",
                                   "image_aarch64", "image_x86_64",
                                   "ol_aarch64", "ol_x86_64")
                   if not plan.get(key)]
        if missing:
            discovered = get_discovered_region_plan(profile, region)
            for key in missing:
                if discovered.get(key):
                    defaults[key] = discovered[key]
    return defaults


# ---------------- 表单状态 ----------------

def new_form():
    """新建一个空表单（带 M_Bot 风格的默认值：公网 IP 有、IPv6 无、

    脚本无、公钥默认不用（留空即不用公钥，只走 root 密码登录；三种
    填法——粘贴、自动生成、机器人公钥——全是可选的，绝不默认生成
    或默认填）、root 默认开启（用户要求建完实例一定能 root 登录）、
    数量 1 台）。"""
    return {
        "cpu": None,
        "os": None,
        "ocpus": None,
        "memory_gb": None,
        "disk_gb": None,
        "count": 1,
        "delays": [],
        "ssh_key": "none",
        "ssh_public_key": None,
        "root_login": True,
        # 公网 IP 三选一（默认临时 IP）：已有保留 IP 时 reserved_ip_id /
        # reserved_ip_address / reserved_ip_name 记选中的那个；新建保
        # 留 IP 时三者都为空。public_ip 仅作兼容保留（三种模式都有
        # 公网 IP，恒为 True）。
        "public_ip_mode": PUBLIC_IP_MODE_EPHEMERAL,
        "reserved_ip_id": None,
        "reserved_ip_address": None,
        "reserved_ip_name": None,
        "public_ip": True,
        "ipv6": False,
        "script": None,
        "dd": False,
        "install_security": True,
        # DD 完成后是否关闭密码登录（P0-16，默认关密码、只留密钥）：
        # 只在 DD 启用时生效；没补回公钥时 run_dd_init 为防锁死跳过关闭。
        "disable_password_login": True,
        "ssh_port": None,
    }


# User's preferred boot defaults (set 2026-11-28, from the user's screenshot of the boot form): delay 20s, IPv6 off, DD reinstall on. These apply only to the interactive boot form and the one-click boot; new_form() stays neutral (DD off, IPv6 off, no delay) so presets and the grabber are unaffected. 用户偏好的开机默认值（2026-11-28，用户开机表单截图定；2026-12-08 用户改 IPv6 默认关）：延迟 20 秒、IPv6 关、DD 重装开。只用于交互式开机表单与一键开机；new_form() 保持中性（DD 关、IPv6 关、无延迟），不影响预设与抢机。
USER_BOOT_DEFAULTS = {"delays": [20], "ipv6": False, "dd": True}


def new_user_form():
    """新建一个带用户偏好默认值的表单（交互式开机表单与一键开机用）。"""
    form = new_form()
    form.update(USER_BOOT_DEFAULTS)
    # v2.42.2：DD 全局禁用时默认也不开 DD（USER_BOOT_DEFAULTS 里 dd
    # 是 True，只在这里覆盖，不改默认值本身，恢复时不用再改回去）。
    if not DD_ENABLED:
        form["dd"] = False
    return form


def default_amd_form():
    """一键开机（默认 AMD）的预填表单：E2.1.Micro + Ubuntu + 1 台 +

    镜像默认盘（47GB）+ 公钥 + root 登录开 + 公网 IP 有 + IPv6 关 +
    延迟 20 秒 + DD 重装开（用户偏好默认值）。
    名字由 build_preset 按规则生成（AMD_YYYY-MM-DD）。
    """
    form = new_user_form()
    form.update({"cpu": "amd", "os": "ubuntu"})
    return form


def _parse_int(raw, what):
    """把 callback / 输入的整数字符串转 int，失败返回 (None, 错误文案)。

    batch115/parse_boot_int 双跑只消费 [ok, value]：守卫域为
    ASCII 整数串（成功）或空/纯字母串（失败）；Unicode 数字、
    下划线、浮点串等 Python/Rust 语义不同形态只走 Python。
    """
    def _py():
        try:
            return [True, int(str(raw).strip())]
        except (TypeError, ValueError):
            return [False, None]

    if isinstance(raw, str) and raw.isascii() and len(raw) <= 20:
        stripped = raw.strip()
        if re.fullmatch(r"[+-]?[0-9]+", stripped) or not stripped \
                or stripped.isalpha():
            ok, value = _dispatch115(
                "parse_boot_int", {"raw": raw, "default": 0}, _py,
                lambda r: [r["ok"],
                           r["value"] if r["ok"] else None])
            return (value, None) if ok else (None, f"{what}应为整数")
    ok, value = _py()
    return (value, None) if ok else (None, f"{what}应为整数")


def toggle_option(form, row, raw):
    """点选切换：点一下选中，再点取消；延迟行可同时选两个。

    row 是 callback 行名（cpu/os/ocpus/mem/disk/count/delay/key/root/
    pubip/ipv6/script），raw 是 callback 里的原始字符串值。
    返回 (changed, notice)：changed 表示表单是否变了（没变时调用方
    可以不刷新消息）；notice 非空时调用方用弹窗提示用户。
    """
    if row not in ROW_FORM_KEY:
        return False, "未知的表单行"
    key = ROW_FORM_KEY[row]

    # v2.42.2：DD 全局禁用时不允许把 DD 点开（旧消息残留按钮也能拦住）；
    # 点“关”放行（本来就是关）。
    if row == "dd" and raw == "on" and not DD_ENABLED:
        return False, DD_DISABLED_MESSAGE

    if row == "delay":
        value, error = _parse_int(raw, "延迟")
        if error is not None or not (DELAY_MIN_SECONDS <= value <= DELAY_MAX_SECONDS):
            return False, (f"延迟应为 {DELAY_MIN_SECONDS}–"
                           f"{DELAY_MAX_SECONDS} 的整数（秒）")
        delays = form["delays"]
        if value in delays:
            delays.remove(value)
            return True, None
        if len(delays) >= DELAY_MAX_SELECTED:
            return False, "延迟最多选两个，先点已选的取消再选。"
        delays.append(value)
        return True, None

    if row == "script":
        # Only "none" on the script row goes through the toggle ("upload" goes via pending_input, not here). 脚本行只有“无”走切换（“上传”走 pending_input，不进这里）。
        if raw != "none":
            return False, "无效的选项"
        if form["script"] is None:
            return False, None
        form["script"] = None
        return True, None

    if row == "key" and raw in ("paste", "generate"):
        # paste / generate 是动作回调（粘贴走 pending_input 等用户输入，
        # 生成走 tgbot.ssh_keygen），不在这里改表单状态，由
        # handlers_extra 的 boot_form_callback 接线；返回不变也不报错。
        return False, None

    if row == "pubip":
        # 公网 IP 三选一：ephemeral（自动分配临时 IP）/ new（新建保留
        # IP）/ reserved（已有保留 IP，走选择器，不进这里）。
        # 旧消息残留按钮：yes 按临时 IP 算（兼容），no 已取消（无公网
        # IP 的选项不再提供，点它提示无效）。
        if raw == "yes":
            raw = "ephemeral"
        if raw == "reserved":
            return False, "请在选择器里选一个保留 IP"
        if raw not in ("ephemeral", "new"):
            return False, "无效的选项"
        mode = (PUBLIC_IP_MODE_RESERVED_NEW if raw == "new"
                else PUBLIC_IP_MODE_EPHEMERAL)
        if form.get("public_ip_mode") == mode:
            return False, None
        form["public_ip_mode"] = mode
        form["reserved_ip_id"] = None
        form["reserved_ip_address"] = None
        form["reserved_ip_name"] = None
        form["public_ip"] = True
        return True, None

    if row in _BINARY_ROWS:
        choices = _BINARY_ROWS[row]
        if raw not in choices:
            return False, "无效的选项"
        if form[key] == choices[raw]:
            return False, None
        form[key] = choices[raw]
        if row == "key":
            # 切到 use/none 时丢弃已粘贴/生成的公钥内容，避免残留公钥
            # 被 build_preset 带进预设。
            form["ssh_public_key"] = None
        return True, None

    # Single-choice row: tapping the selected value deselects it. 单选行：点已选值 = 取消选择。
    if row in ("cpu", "os"):
        allowed = dict(CPU_OPTIONS if row == "cpu" else OS_OPTIONS)
        if raw not in allowed:
            return False, "无效的选项"
        value = raw
    elif row == "disk" and raw == "default":
        if form[key] is None:
            return False, None
        form[key] = None
        return True, None
    elif row == "sshport" and raw == "default":
        if form[key] is None:
            return False, None
        form[key] = None
        return True, None
    else:
        value, error = _parse_int(raw, "选项")
        if error is not None:
            return False, "无效的选项"
    if form[key] == value:
        form[key] = None
        return True, None
    form[key] = value
    return True, None


def set_custom(form, row, text):
    """自定义输入：校验后写入表单。返回 (ok, error)，ok 为 False 时
    error 是中文错误文案，表单不变。row 是 callback 行名
    （cpu/os/ocpus/mem/disk/count/delay）。"""
    text = (text or "").strip()
    if row == "cpu":
        if not _SHAPE_RE.match(text):
            return False, "形状名格式不对（例如 VM.Standard.A1.Flex）"
        form["cpu"] = text
        return True, None
    if row == "os":
        if not text.startswith("ocid1.image.oc1.") or len(text) < 30:
            return False, "镜像 OCID 格式不对，应以 ocid1.image.oc1. 开头"
        form["os"] = text
        return True, None
    if row == "delay":
        value, error = _parse_int(text, "延迟")
        if error is not None or not (DELAY_MIN_SECONDS <= value <= DELAY_MAX_SECONDS):
            return False, (f"延迟应为 {DELAY_MIN_SECONDS}–"
                           f"{DELAY_MAX_SECONDS} 的整数（秒）")
        if value in form["delays"]:
            return True, None
        if len(form["delays"]) >= DELAY_MAX_SELECTED:
            return False, "延迟最多选两个，先取消一个再添加。"
        form["delays"].append(value)
        return True, None
    ranges = {
        "ocpus": (OCPU_MIN, OCPU_MAX, "核心数"),
        "mem": (MEMORY_MIN_GB, MEMORY_MAX_GB, "内存（GB）"),
        "disk": (DISK_MIN_GB, DISK_MAX_GB, "硬盘（GB）"),
        "count": (COUNT_MIN, COUNT_MAX, "数量"),
        "sshport": (1, 65535, "SSH 端口"),
    }
    if row not in ranges:
        return False, "未知的表单行"
    low, high, what = ranges[row]
    value, error = _parse_int(text, what)
    if error is not None or not (low <= value <= high):
        return False, f"{what}应为 {low}–{high} 的整数"
    form[ROW_FORM_KEY[row]] = value
    return True, None


def set_script(form, content, name=None):
    """设置开机脚本（粘贴文本或上传文件的内容）。"""
    form["script"] = {"name": name or "开机脚本", "content": content}


def set_ssh_public_key(form, text):
    """粘贴公钥：严格校验后写入表单。返回 (ok, error)，ok 为 False 时
    error 是中文错误文案，表单不变。合法时 form["ssh_public_key"] 为
    校验后的单行公钥，form["ssh_key"] 置为 "paste"。多行文本、含
    PRIVATE KEY 的私钥内容、类型不在白名单里的，一律拒绝（校验见
    oci.dd_init.validate_ssh_public_key，函数内懒导入避循环导入，
    与 build_user_data 的用法一致）。"""
    from oci.dd_init import validate_ssh_public_key  # noqa: PLC0415 - 避免循环导入
    text = (text or "").strip()
    if "PRIVATE KEY" in text:
        return False, ("这是私钥，不是公钥：请只粘贴公钥内容（以 ssh-rsa / "
                       "ssh-ed25519 等开头的一行），不要把私钥发给机器人。")
    try:
        key = validate_ssh_public_key(text)
    except ValueError as exc:
        return False, str(exc)
    form["ssh_public_key"] = key
    form["ssh_key"] = "paste"
    return True, None


# ---------------- 映射解析 ----------------

def resolve_shape(form):
    """CPU 类型 -> OCI 形状名。返回 (shape, note)，shape 为 None 表示未选。

    INTEL 没有免费机型：提示后按 E2.1.Micro（AMD）创建。
    """
    cpu = form.get("cpu")
    if cpu in (None, "arm", "amd"):
        # batch115/shape_note 只消费 shape；note 文案 Python 出。
        # intel（规格 E4 vs 实际 E2）/自定义形状只走 Python。
        shape = _dispatch115(
            "shape_note", {"form": {"cpu": cpu}},
            lambda: {None: None, "arm": SHAPE_A1_FLEX,
                     "amd": SHAPE_E2_MICRO}[cpu],
            lambda r: r["shape"])
        return shape, None
    if cpu == "intel":
        return SHAPE_E2_MICRO, "免费层无 Intel 机型，已按 E2.1.Micro（AMD）创建"
    return cpu, None


def resolve_arch(form):
    """CPU 类型 -> 镜像架构。自定义形状无法从名字判断架构，默认 x86_64
    （免费 ARM 形状只有 A1.Flex，已由 ARM 选项覆盖）。"""
    cpu = form.get("cpu")
    if cpu in (None, "arm", "amd", "intel"):
        return _dispatch115(
            "arch_for_shape", {"form": {"cpu": cpu}},
            lambda: "aarch64" if cpu == "arm" else "x86_64",
            lambda r: r["arch"])
    return "x86_64"


def _image_region(image_id):
    """从镜像 OCID 里解析区域代码（与 web/tasks.py 的 image_region
    同逻辑；本模块不 import web.tasks，避免循环依赖）。

    ocid1.image.oc1.<region>.<unique> -> <region>；占位符或格式
    不对时返回 None。
    """
    def _py():
        if not isinstance(image_id, str):
            return None
        parts = image_id.split(".")
        if (len(parts) >= 4 and parts[0] == "ocid1"
                and parts[1] == "image" and parts[2] == "oc1"):
            region = parts[3]
            return region.lower() if region else None
        return None

    # batch115/image_region 守卫：规格不验 image/oc1 段且要求
    # 至少 5 段；只对完整 OCID / 占位符 / None 双跑。
    if image_id is None or image_id == IMAGE_PLACEHOLDER or (
            isinstance(image_id, str)
            and re.fullmatch(
                r"ocid1\.image\.oc1\.[A-Za-z0-9-]+\..+",
                image_id)):
        return _dispatch115(
            "image_region", {"image_id": image_id}, _py,
            lambda r: r["region"])
    return _py()


def resolve_image_id(form, deploy=None, region=None, cli=None,
                     compartment_id=None):
    """系统 -> 镜像 OCID。返回 (image_id, error)，error 非空时 image_id
    为 None。Ubuntu 按架构取 deploy 里的 image_*；CentOS 取 Oracle Linux
    镜像（ol_*）；自定义直接用输入的 OCID。deploy 未传时用默认部署值。

    v2.37.0 区域感知（Ubuntu）：region 传了时，deploy 里的镜像若
    已是该区域的直接用；若是另一区的真实 OCID（get_deploy_defaults
    对没配 region plan 的账号+区域会回落到主区默认值，正是本次
    bug 的场景）且 cli 可用，按该区域走 oci/images.py 现查镜像，
    查不到返回查找失败的文案；deploy 还是占位符（未配置）或没传
    region / cli 时保持旧行为与旧报错文案。
    """
    os_value = form.get("os")
    if os_value is None:
        return None, "未选系统"
    deploy = deploy or get_deploy_defaults()
    arch = resolve_arch(form)
    if os_value == "ubuntu":
        image_id = deploy.get(f"image_{arch}") or IMAGE_PLACEHOLDER
        if region:
            wanted = region.lower()
            dep_region = _image_region(image_id)
            if dep_region == wanted:
                return image_id, None
            if dep_region is not None and dep_region != wanted \
                    and cli is not None and compartment_id and callable(
                        getattr(cli, "sdk_list_images", None)):
                # deploy 是另一区的真实镜像：现查所选区域的镜像。
                from oci.images import resolve_region_image_id
                try:
                    return resolve_region_image_id(
                        cli, compartment_id, wanted, arch,
                        fallback_image_id=image_id), None
                except ValueError as exc:
                    return None, str(exc)
            if (not image_id or image_id == IMAGE_PLACEHOLDER
                    or "xxxxxxxx" in image_id) \
                    and cli is not None and compartment_id and callable(
                        getattr(cli, "sdk_list_images", None)):
                # deploy 未配置镜像：现查所选区域的镜像；查不到时
                # 仍用旧报错文案（未配置某架构的 Ubuntu 镜像）。
                from oci.images import resolve_region_image_id
                try:
                    return resolve_region_image_id(
                        cli, compartment_id, wanted, arch), None
                except ValueError:
                    pass
        if image_id == IMAGE_PLACEHOLDER:
            env = ("MBOT_IMAGE_AARCH64" if arch == "aarch64"
                   else "MBOT_IMAGE_X86_64")
            return None, (f"未配置 {arch} 的 Ubuntu 镜像"
                          f"（环境变量 {env} 或 region_plans.json）")
        return image_id, None
    if os_value == "centos":
        image_id = deploy.get(f"ol_{arch}") or IMAGE_PLACEHOLDER
        if image_id == IMAGE_PLACEHOLDER:
            env = ("MBOT_IMAGE_OL_AARCH64" if arch == "aarch64"
                   else "MBOT_IMAGE_OL_X86_64")
            return None, (f"未配置 {arch} 的 Oracle Linux 镜像"
                          f"（环境变量 {env} 或 region_plans.json）")
        return image_id, None
    return os_value, None


def resolve_delay(form):
    """延迟选择 -> (min_delay, max_delay)，供 Grabber 构造用。

    未选返回 (None, None)（Grabber 用默认 25±5 秒）；选一个返回
    (v, v)（固定间隔）；选两个返回 (小, 大)（区间随机）。
    """
    raw = form.get("delays") or []

    def _py():
        delays = sorted(raw)
        if not delays:
            return [None, None]
        return [delays[0], delays[-1]]

    # batch115/delay_summary 只消费排序后首尾；非 int 延迟
    # （规格会过滤/转换）只走 Python。
    if isinstance(raw, list) and len(raw) <= 10 and all(
            type(v) is int and 0 <= v <= 86400 for v in raw):
        lo, hi = _dispatch115(
            "delay_summary", {"delays": list(raw)}, _py,
            lambda r: [r["delays"][0], r["delays"][-1]]
            if r["delays"] else [None, None])
        return lo, hi
    lo, hi = _py()
    return lo, hi


def resolve_spec(form):
    """核心/内存 -> (ocpus, memory_gb)。E2.1.Micro 是固定规格 1 核/1GB，
    核心/内存选择不生效，统一归一为 (1, 1)。"""
    cpu = form.get("cpu")
    ocpus, memory_gb = form.get("ocpus"), form.get("memory_gb")
    # batch115/spec_for_form：规格只认 amd=E2、arm 缺省 1/6；
    # intel/自定义 E2 与 arm 未选规格只走 Python。
    if cpu == "amd" or (cpu == "arm" and type(ocpus) is int
                        and type(memory_gb) is int
                        and 0 < ocpus <= 1024
                        and 0 < memory_gb <= 8192):
        spec_form = {"cpu": cpu,
                     "ocpus": ocpus if cpu == "arm" else 1,
                     "mem": memory_gb if cpu == "arm" else 1}
        result = _dispatch115(
            "spec_for_form", {"form": spec_form},
            lambda: [1, 1] if cpu == "amd" else [ocpus, memory_gb],
            lambda r: [r["ocpus"], r["mem"]])
        return result[0], result[1]
    # 回退路径内联形状判定，避免嵌套 dispatch shape_note
    if cpu in ("amd", "intel") or cpu == SHAPE_E2_MICRO:
        return 1, 1
    return ocpus, memory_gb


# ---------------- 校验与预设生成 ----------------

def region_of_availability_domain(availability_domain):
    """从可用域字符串里解析区域代码。

    如 wgwP:AP-SINGAPORE-1-AD-1 -> ap-singapore-1；格式不对或为空
    时返回 None（调用方不做区域一致性判断）。
    与 web/routes/create.py 的 _ad_region 同逻辑（两边各一份，
    避免 web 与 tgbot 互相 import）。
    """
    def _py():
        if not availability_domain:
            return None
        middle = availability_domain.split(":")[-1]
        idx = middle.rfind("-AD-")
        if idx <= 0:
            return None
        return middle[:idx].lower()

    # batch115/ad_region 守卫：规格无 -AD-<n> 后缀时回尾段
    # 小写（实际回 None）、且大小写不敏感；只对标准形态双跑。
    if not availability_domain or (
            isinstance(availability_domain, str)
            and re.fullmatch(
                r"([^:]+:)?[A-Za-z0-9-]+-AD-[0-9]+",
                availability_domain)):
        return _dispatch115(
            "ad_region", {"ad": availability_domain or ""}, _py,
            lambda r: r["region"])
    return _py()


def deploy_region_mismatch(deploy, region, profile=None):
    """部署值与工作区域不一致时返回错误文案，否则返回 None。

    get_deploy_defaults 对没有 region plan 的账号+区域会回落到主区
    （新加坡）默认值；直接拿它去别的区开机，OCI 会报
    CannotParseRequest（2026-11-24 用户在 ACCOUNT2/ACCOUNT3 上
    一键开机实测复现）。开机入口必须先调这个拦住。
    """
    if not region:
        return None
    ad = (deploy or {}).get("availability_domain")

    def _ad_region_py():
        if not ad:
            return None
        middle = str(ad).split(":")[-1]
        idx = middle.rfind("-AD-")
        return middle[:idx].lower() if idx > 0 else None

    ad_region = _ad_region_py()
    # batch115/region_mismatch 只消费 mismatch 布尔；规格对
    # region 做 strip/lower、AD 无后缀回尾段，守卫域外走 Python。
    if isinstance(region, str) and re.fullmatch(
            r"[a-z0-9-]+", region) and (not ad or (
                isinstance(ad, str) and re.fullmatch(
                    r"([^:]+:)?[A-Za-z0-9-]+-AD-[0-9]+", ad))):
        mismatch = _dispatch115(
            "region_mismatch",
            {"ad": ad or "", "region": region,
             "profile": profile or "DEFAULT"},
            lambda: ad_region is not None and ad_region != region,
            lambda r: r["mismatch"])
    else:
        mismatch = ad_region is not None and ad_region != region
    if not mismatch:
        # v3.66：AD 对上还不够——新区 plan 有 AD/镜像但缺 subnet_id
        # 时子网会回退主区（大阪带新加坡子网实测），launch 报
        # NotAuthorizedOrNotFound。子网 OCID 区域不一致同样拦住。
        subnet = (deploy or {}).get("subnet_id") or ""
        parts = str(subnet).split(".")
        sub_region = (parts[3].lower() if len(parts) >= 4
                      and parts[0] == "ocid1" and parts[1] == "subnet"
                      and parts[2] == "oc1" and parts[3] else None)
        if sub_region is not None and sub_region != region.lower():
            where = f"{profile}/{region}" if profile else region
            return (f"子网是 {sub_region} 区的，与当前工作区域 "
                    f"{region} 不一致：{where} 还没有配置开机子网"
                    "（region_plans.json 缺 subnet_id 时会回退主区"
                    "子网），请先在该区建 VCN/子网并写入 "
                    "region_plans.json，或切到已配置的账号/区域再开机。")
        return None
    where = f"{profile}/{region}" if profile else region
    return (f"部署值是 {ad_region} 区的，与当前工作区域 {region} 不一致："
            f"{where} 还没有配置开机网络（可用域/子网/镜像），直接开机 "
            "Oracle 会报 CannotParseRequest。请先在 region_plans.json "
            "里给该账号+区域配好，或切到已配置的账号/区域再开机。")


def validate_form(form, deploy=None, region=None, profile=None,
                  cli=None, compartment_id=None):
    """校验表单完整性与部署配置，返回错误文案列表（空列表 = 通过）。

    deploy 是 get_deploy_defaults() 的返回值；不传时现读环境变量。
    region/profile 传了时额外校验部署值与工作区域是否一致（见
    deploy_region_mismatch）。cli/compartment_id 传了时，Ubuntu
    镜像按区域现查（见 resolve_image_id，v2.37.0）。
    """
    deploy = deploy or get_deploy_defaults()
    errors = []
    shape, _ = resolve_shape(form)
    if shape is None:
        errors.append("未选 CPU 类型")
    if form.get("os") is None:
        errors.append("未选系统")
    else:
        _, image_error = resolve_image_id(form, deploy, region=region,
                                          cli=cli,
                                          compartment_id=compartment_id)
        if image_error is not None:
            errors.append(image_error)
    if shape != SHAPE_E2_MICRO:
        # E2 is a fixed 1 OCPU / 1 GB shape, so no OCPU/memory choice; still prompt when the CPU is unselected (most users pick ARM, so list everything missing at once). E2 是固定规格 1 核/1GB，不用选核心/内存；CPU 未选时也先提示（多数用户选 ARM，一次把缺的都列出来）。
        if form.get("ocpus") is None:
            errors.append("未选核心数")
        if form.get("memory_gb") is None:
            errors.append("未选内存")
    if shape == SHAPE_A1_FLEX:
        # A1 free-tier per-instance cap is 4 OCPUs / 24 GB; beyond that it bills. A1 免费额度内单台上限 4 核 / 24GB，超过会产生费用。
        if (form.get("ocpus") or 0) > 4:
            errors.append("A1 免费额度内单台上限 4 核")
        if (form.get("memory_gb") or 0) > 24:
            errors.append("A1 免费额度内单台上限 24GB 内存")
    disk = form.get("disk_gb")
    if disk is not None and not (DISK_MIN_GB <= disk <= DISK_MAX_GB):
        errors.append(f"硬盘应为 {DISK_MIN_GB}–{DISK_MAX_GB}GB")
    count = form.get("count")
    if count is None:
        errors.append("未选数量")
    elif not (COUNT_MIN <= count <= COUNT_MAX):
        errors.append(f"数量应为 {COUNT_MIN}–{COUNT_MAX} 台")
    if (form.get("public_ip_mode") == PUBLIC_IP_MODE_RESERVED_EXISTING
            and not form.get("reserved_ip_id")):
        errors.append("已选使用已有保留 IP，但还没选是哪一个")
    for delay in form.get("delays") or []:
        if not (DELAY_MIN_SECONDS <= delay <= DELAY_MAX_SECONDS):
            errors.append(f"延迟 {delay} 秒超出范围 "
                          f"({DELAY_MIN_SECONDS}–{DELAY_MAX_SECONDS})")
            break
    if form.get("ssh_key") == "none" and not form.get("root_login"):
        errors.append("不用公钥时必须开启 root 登录，否则无法登录实例。")
    script = form.get("script") or {}
    if (script.get("content") or "").lstrip().startswith("#cloud-config") \
            and form.get("root_login"):
        errors.append("开机脚本已是 #cloud-config 格式时不能同时开 root "
                      "密码登录，请二选一。")
    if form.get("dd") and not form.get("root_login"):
        errors.append("开 DD 重装时必须开 root 登录（DD 后的 SSH 靠 "
                      "root 密码进）。")
    ssh_port = form.get("ssh_port")
    if ssh_port is not None:
        try:
            value = int(ssh_port)
        except (TypeError, ValueError):
            errors.append("SSH 端口应为 1–65535 的整数")
            value = None
        if value is not None and not 1 <= value <= 65535:
            errors.append("SSH 端口应为 1–65535 的整数")
    if deploy.get("availability_domain") in (None, "", AD_PLACEHOLDER):
        errors.append("未配置可用域（环境变量 MBOT_PLAN_AD）")
    if deploy.get("subnet_id") in (None, "", SUBNET_PLACEHOLDER):
        errors.append("未配置子网（环境变量 MBOT_PLAN_SUBNET_ID）")
    if form.get("ssh_key") == "use" and deploy.get("ssh_keys_file") in (
            None, "", SSH_KEYS_PLACEHOLDER):
        errors.append("未配置 SSH 公钥文件（环境变量 MBOT_PLAN_SSH_KEYS_FILE）")
    if form.get("ssh_key") in ("paste", "generate"):
        # 粘贴/自动生成的公钥：必须已有合法的公钥内容，否则拦住。
        public_key = form.get("ssh_public_key")
        if not public_key:
            errors.append("已选粘贴/自动生成公钥，但还未设置公钥内容")
        else:
            from oci.dd_init import validate_ssh_public_key  # noqa: PLC0415 - 避免循环导入
            try:
                validate_ssh_public_key(public_key)
            except ValueError as exc:
                errors.append(str(exc))
    if deploy.get("availability_domain") not in (None, "", AD_PLACEHOLDER):
        # v2.37.1：裸可用域（不带租户前缀）不是合法可用域，OCI
        # launch 会报 CannotParseRequest；在校验里就拦住，不要等
        # 任务跑起来再失败（v2.37.0 面板实测教训）。
        if ":" not in str(deploy["availability_domain"]):
            errors.append(
                "可用域格式不对：须带租户前缀，如 "
                "amiO:US-SANJOSE-1-AD-1，不带前缀的可用域 OCI 会报 "
                "CannotParseRequest。请在 region_plans.json 里配完整"
                "可用域。")
        mismatch = deploy_region_mismatch(deploy, region, profile)
        if mismatch is not None:
            errors.append(mismatch)
    return errors


def generate_display_name(shape, ocpus, memory_gb, now=None):
    """生成实例显示名（用户 2026-11-24 定：免费实例按类型 + 北京时间日期）。

    E2（AMD 免费）-> AMD_YYYY-MM-DD；A1（ARM）-> ARM_YYYY-MM-DD；
    其他形状沿用旧格式 bot-<短名>-<核>c<内存>g-<UTC 时间戳>。
    同日同类型第二台由调用方加后缀去重（见 handlers_extra 的
    uniquify_display_name）；Grabber 的 find_existing 只认 15 分钟内
    同名实例为重复响应，不会把旧实例误当新开的。
    now 供测试注入（aware datetime，未传则取当前北京时间）。
    """
    if shape in (SHAPE_A1_FLEX, SHAPE_E2_MICRO):
        # 时钟由 Python 读入后作 epoch 输入；batch115 只判
        # A1/E2 日期名，其他形状旧格式与规格不同只走 Python。
        moment = now or datetime.now(BEIJING_TZ)
        if moment.tzinfo is not None:
            cpu = "arm" if shape == SHAPE_A1_FLEX else "amd"

            def _py():
                date = moment.astimezone(BEIJING_TZ).strftime(
                    "%Y-%m-%d")
                prefix = "ARM" if shape == SHAPE_A1_FLEX else "AMD"
                return f"{prefix}_{date}"

            return _dispatch115(
                "display_name_for_shape",
                {"form": {"cpu": cpu},
                 "now": int(moment.timestamp())},
                _py, lambda r: r["name"])
        date = moment.astimezone(BEIJING_TZ).strftime("%Y-%m-%d")
        prefix = "ARM" if shape == SHAPE_A1_FLEX else "AMD"
        return f"{prefix}_{date}"
    short = (shape or "vm").replace("VM.Standard.", "").replace(
        "BM.Standard.", "").lower().replace(".", "-").replace("_", "-")[:20]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"bot-{short}-{ocpus}c{memory_gb}g-{stamp}"


def build_preset(form, deploy=None, region=None, cli=None,
                 compartment_id=None):
    """表单 -> Grabber 预设 dict（与 BOOT_PRESETS 同构，可直接存
    pending_boot / presets.json）。校验不通过时抛 ValueError（文案为
    validate_form 的错误，用中文分号连接）。region/cli/compartment_id
    传了时，Ubuntu 镜像按区域现查（见 resolve_image_id，v2.37.0）。"""
    errors = validate_form(form, deploy, region=region, cli=cli,
                           compartment_id=compartment_id)
    if errors:
        raise ValueError("；".join(errors))
    deploy = deploy or get_deploy_defaults()
    shape, note = resolve_shape(form)
    image_id, _ = resolve_image_id(form, deploy, region=region, cli=cli,
                                   compartment_id=compartment_id)
    ocpus, memory_gb = resolve_spec(form)
    min_delay, max_delay = resolve_delay(form)
    script = form.get("script") or {}
    return {
        "shape": shape,
        "ocpus": ocpus,
        "memory_gb": memory_gb,
        # E2 filters by CPU by default: keep only the configured models (cpu_policy.json, default 7J13). A non-empty target_cpu enables the filter; the actual list is read from the config at grab time, see handlers_extra._run_grabber_thread. E2 默认筛 CPU：只留配置里的型号（cpu_policy.json，默认 7J13）。target_cpu 非空即开筛，实际列表在抢机时从配置读，见 handlers_extra._run_grabber_thread。
        "target_cpu": TARGET_CPU if shape == SHAPE_E2_MICRO else None,
        "display_name": generate_display_name(shape, ocpus, memory_gb),
        "image_id": image_id,
        "subnet_id": deploy["subnet_id"],
        "availability_domain": deploy["availability_domain"],
        # Without a public key, ssh_keys_file is None and the Grabber does not pass --ssh-authorized-keys-file (root password login is used instead). 不用公钥时 ssh_keys_file 为 None，Grabber 不传 --ssh-authorized-keys-file（配合 root 密码登录）。
        # ssh_keys_file 只在用户明确选了“使用机器人公钥”时才带（默认
        # 不用公钥，见 new_form）；paste/generate 带 ssh_public_key
        # 内容（内容优先于文件，底下 plumbing 由 web/tasks.py 接）；
        # none 时两者都不带，只走 root 密码登录。
        "ssh_keys_file": (deploy["ssh_keys_file"]
                          if form.get("ssh_key") == "use" else None),
        "ssh_public_key": (form.get("ssh_public_key")
                           if form.get("ssh_key") in ("paste", "generate")
                           else None),
        "count": form.get("count") or 1,
        "boot_volume_size_gbs": form.get("disk_gb"),
        # 公网 IP 三选一：临时 IP 时 launch 分配临时 IP；已有保留 IP
        # 时建机不分临时 IP、RUNNING 后绑选中的那个；新建保留 IP 时
        # 同样不分临时 IP、RUNNING 后新建并绑定（见 oci/grabber.py）。
        # 旧表单没有 public_ip_mode 时按旧 public_ip 兜底（True 即
        # 临时 IP；False 在新版里没有无公网 IP 的选项，也按临时 IP）。
        "assign_public_ip": (
            (form.get("public_ip_mode") or PUBLIC_IP_MODE_EPHEMERAL)
            == PUBLIC_IP_MODE_EPHEMERAL),
        "public_ip_mode": (form.get("public_ip_mode")
                           or PUBLIC_IP_MODE_EPHEMERAL),
        "reserved_ip_id": (
            form.get("reserved_ip_id")
            if form.get("public_ip_mode")
            == PUBLIC_IP_MODE_RESERVED_EXISTING else None),
        "reserved_ip_create": (
            form.get("public_ip_mode") == PUBLIC_IP_MODE_RESERVED_NEW),
        "reserved_ip_address": (
            form.get("reserved_ip_address")
            if form.get("public_ip_mode")
            == PUBLIC_IP_MODE_RESERVED_EXISTING else None),
        "assign_ipv6": bool(form.get("ipv6")),
        "startup_script": script.get("content"),
        "root_login": bool(form.get("root_login")),
        "dd": bool(form.get("dd")),
        # DD 后是否安装 VPS 安全加固脚本（v2.35.0 开关，默认装；
        # 旧预设没有这项时 .get 兜底 True，保持现有行为）。
        "install_security": bool(form.get("install_security", True)),
        # DD 完成后是否关闭密码登录（P0-16，默认关；旧预设没有这项
        # 时 .get 兜底 True，保持现有行为）。
        "disable_password_login": bool(
            form.get("disable_password_login", True)),
        # SSH 端口（开机/DD 表单选的端口；不填即 None，调用方按默认
        # DD_SSH_PORT 处理）。DD 开时 InstallNET 与加固脚本设成该端口；
        # DD 关时实例留在 22，该值只作连机时的优先试探。
        "ssh_port": form.get("ssh_port"),
        "min_delay": min_delay,
        "max_delay": max_delay,
        # The three items below are for the confirm page and quick-boot display (old saved presets lack them, so display uses .get as a fallback). 以下三项供确认页与快捷开机展示用（旧版保存的预设没有它们，展示时用 .get 兜底）。
        "cpu": form.get("cpu"),
        "os": form.get("os"),
        "note": note,
    }


_PRESET_FIELDS = {
    "shape", "ocpus", "memory_gb", "target_cpu", "display_name",
    "image_id", "subnet_id", "availability_domain", "ssh_keys_file",
    "ssh_public_key", "count", "boot_volume_size_gbs",
    "assign_public_ip", "public_ip_mode", "reserved_ip_id",
    "reserved_ip_create", "reserved_ip_address", "reserved_ip_name",
    "assign_ipv6", "startup_script", "root_login", "dd",
    "install_security", "disable_password_login", "ssh_port",
    "min_delay", "max_delay", "cpu", "os", "note", "saved_at"}


def _preset_count(preset):
    """预设 count 归一（缺失/空 -> 1）：纯判定，preset_validate
    双跑只消费 normalized_count。count 非 1-10 整数时 Python
    旧语义（原样保留/0->1）与 Rust（None）不同，只走 Python；
    startup_script/ssh_public_key 内容不跨界，换成存在标记
    （normalized_count 与之无关）。"""
    def _py():
        return preset.get("count") or 1

    count = preset.get("count")
    if count is not None and not (type(count) is int
                                  and 1 <= count <= 10):
        return _py()
    if not set(preset) <= _PRESET_FIELDS:
        return _py()
    payload_preset = {}
    for key, value in preset.items():
        if key in ("startup_script", "ssh_public_key"):
            payload_preset[key] = "x" if value else value
        elif value is None or isinstance(value, (str, int, bool)) \
                or (isinstance(value, float)
                    and value == value and abs(value) != float("inf")):
            payload_preset[key] = value
        else:
            return _py()
    try:
        import rust_bridge
    except Exception:
        return _py()
    return rust_bridge.dispatch(
        "state-file", "preset_validate", {"preset": payload_preset},
        _py, lambda r: r["normalized_count"])


def form_from_preset(preset):
    """已保存的快捷开机预设 -> 开机表单 dict（编辑用，build_preset 的反向）。

    优先用预设里存的 cpu/os（build_preset 会存）；旧版预设没有这两项
    时反推：形状 E2 -> cpu=amd、A1 -> cpu=arm；镜像 OCID 对得上部署值
    里的 Ubuntu/OL 镜像时反推 os，对不上时把 OCID 本身当自定义镜像
    （resolve_image_id 会原样返回，仍能开机）。
    E2 是固定规格，表单里 ocpus/memory_gb 留 None（resolve_spec 归一
    为 1/1）。display_name 不进表单（build_preset 会重新生成；编辑保
    存时由调用方把原名写回去，见 handlers_extra._boot_form_save）。
    """
    form = new_form()
    preset = preset or {}
    shape = preset.get("shape") or ""
    cpu = preset.get("cpu")
    if cpu is None:
        if shape == SHAPE_E2_MICRO:
            cpu = "amd"
        elif shape == SHAPE_A1_FLEX:
            cpu = "arm"
    form["cpu"] = cpu
    os_value = preset.get("os")
    if os_value is None:
        image_id = preset.get("image_id")
        deploy = get_deploy_defaults()
        if image_id in (deploy.get("image_aarch64"),
                        deploy.get("image_x86_64")):
            os_value = "ubuntu"
        elif image_id in (deploy.get("ol_aarch64"),
                          deploy.get("ol_x86_64")):
            os_value = "centos"
        elif image_id:
            os_value = image_id
    form["os"] = os_value
    if shape != SHAPE_E2_MICRO:
        form["ocpus"] = preset.get("ocpus")
        form["memory_gb"] = preset.get("memory_gb")
    form["disk_gb"] = preset.get("boot_volume_size_gbs")
    form["count"] = _preset_count(preset)
    min_delay = preset.get("min_delay")
    max_delay = preset.get("max_delay")
    if min_delay is None and max_delay is None:
        form["delays"] = []
    elif min_delay == max_delay:
        form["delays"] = [min_delay]
    else:
        form["delays"] = [min_delay, max_delay]
    public_key = preset.get("ssh_public_key")
    if public_key:
        # 粘贴或自动生成的公钥：内容在即视为已设置（generate 生成的
        # 也按此还原，预设里不区分 paste/generate）。
        form["ssh_public_key"] = public_key
        form["ssh_key"] = "paste"
    elif preset.get("ssh_keys_file"):
        form["ssh_key"] = "use"
    else:
        # 预设无公钥信息（旧预设 / 明确不用）：默认不用公钥。
        form["ssh_key"] = "none"
    form["root_login"] = bool(preset.get("root_login"))
    # 公网 IP 三选一：旧预设没有 public_ip_mode 时按 assign_public_ip
    # 兜底（True 即临时 IP；False 在新版里没有无公网 IP 的选项，也按
    # 临时 IP）。三种模式都有公网 IP，public_ip 恒为 True。
    mode = preset.get("public_ip_mode")
    if mode not in PUBLIC_IP_MODES:
        mode = PUBLIC_IP_MODE_EPHEMERAL
    form["public_ip_mode"] = mode
    form["reserved_ip_id"] = preset.get("reserved_ip_id")
    form["reserved_ip_address"] = preset.get("reserved_ip_address")
    form["reserved_ip_name"] = preset.get("reserved_ip_name")
    form["public_ip"] = True
    form["ipv6"] = bool(preset.get("assign_ipv6"))
    form["dd"] = bool(preset.get("dd"))
    form["install_security"] = bool(preset.get("install_security", True))
    form["disable_password_login"] = bool(
        preset.get("disable_password_login", True))
    form["ssh_port"] = preset.get("ssh_port")
    script = preset.get("startup_script")
    form["script"] = ({"name": "开机脚本", "content": script}
                      if script else None)
    return form


# ---------------- root 密码与 user-data ----------------

def generate_root_password():
    """生成默认 root 密码。

    固定密码优先：环境变量 MBOT_FIXED_ROOT_PASSWORD 非空时直接用它
    （用户自定、所有新机共用，记一个就行；存在安装目录的
    .rbot-clone.env 里，600 权限，面板不存、不读、不展示，
    面板被入侵也拿不到它）。固定密码过弱（短于 12 位、字符集不合
    格、或不同时含字母与数字）时抛 ValueError 拒绝创建——弱密码
    绝不能用来开新机（校验见 instance_credentials.
    validate_root_password_strength）。未设置时回落到 UUID4 的
    32 位十六进制。

    UUID 只含 [0-9a-f]，可直接放进 cloud-init 的 chpasswd 块标量里，
    不用转义；128 位熵。每次调用生成一个全新的 UUID。
    """
    fixed = os.environ.get("MBOT_FIXED_ROOT_PASSWORD", "").strip()
    if fixed:
        from tgbot.instance_credentials import \
            validate_root_password_strength
        ok, reason = validate_root_password_strength(fixed)
        if not ok:
            raise ValueError(f"MBOT_FIXED_ROOT_PASSWORD 过弱：{reason}，"
                             "请换一个更强的固定密码后再开机")
        return fixed
    return uuid.uuid4().hex


def _normalize_script(script):
    """开机脚本归一化：去掉首尾空白；全空白时返回空字符串；
    既不是 #! 脚本也不是 #cloud-config 时自动补 #!/bin/bash
    （cloud-init 靠文件头判断类型，无文件头会被忽略）。"""
    def _py():
        text = (script or "").strip()
        if not text:
            return ""
        if text.startswith("#!") or text.startswith(
                "#cloud-config"):
            return text
        return "#!/bin/bash\n" + text

    # batch115/normalize_boot_script：规格只 strip 换行并补
    # 尾换行（extract 去掉）；首尾空格/Tab/CR 只走 Python。
    if isinstance(script, str) and len(script) <= 65536 and (
            not script.strip()
            or (script == script.strip(" \t\r")
                and "\r" not in script)):
        return _dispatch115(
            "normalize_boot_script", {"content": script}, _py,
            lambda r: r["text"][:-1]
            if r["text"].endswith("\n") else r["text"])
    return _py()


def _password_cloud_config(root_password):
    """只含 root 密码的 #cloud-config（build_user_data 的“只有 root
    密码”分支与 dd=True 分支共用同一份内容：chpasswd 设 root 密码 +
    ssh_pwauth + disable_root: false + drop-in 放行 root 密码登录）。"""
    return ("#cloud-config\n"
            "disable_root: false\n"
            "chpasswd:\n"
            "  list: |\n"
            f"    root:{root_password}\n"
            "  expire: false\n"
            "ssh_pwauth: true\n"
            "write_files:\n"
            "  - path: /etc/ssh/sshd_config.d/60-mbot-root-login.conf\n"
            '    permissions: "0644"\n'
            "    content: |\n"
            "      PermitRootLogin yes\n"
            "runcmd:\n"
            "  - systemctl reload ssh || systemctl reload sshd || true\n")


def build_user_data(root_password=None, startup_script=None, dd=False,
                    ssh_port=None):
    """生成传给 Grabber 的 user-data（cloud-init 内容）。

    dd=True（DD 重装开）时：user-data 是纯密码 cloud-config（与“只有
    root 密码”分支同样内容），实例先正常启动到 Ubuntu；DD 不再靠
    user-data 首启触发——cloud-init 跑 DD 脚本不可靠（2026-12-07 实测
    实例 30 多分钟无响应），改由 oci/dd_init.trigger_dd_via_ssh 在
    SSH 22 通后把 DD 脚本传上去后台跑（见 oci/dd_init.build_dd_script）。
    开机脚本不拼进 user-data——DD 后的新系统不会再跑 cloud-init，
    脚本改由 DD 完成后再经 SSH 执行（见 oci/dd_init.run_dd_init）。
    此时 root 密码必填（DD 触发与 DD 后的 SSH 都靠它登录），否则抛
    ValueError。ssh_port：DD 时 InstallNET 设的 SSH 端口（默认
    DD_SSH_PORT）；user-data 里不再含它，触发时由 trigger_dd_via_ssh
    传给 build_dd_script。dd=False 时该参数无用（原系统 SSH 仍在 22）。

    dd=False 时沿用旧逻辑：
    - 只有 root 密码：#cloud-config，chpasswd 设 root 密码 + ssh_pwauth。
    - 只有脚本：原样返回（自动补 #!/bin/bash 头）。
    - 两者都有：#cloud-config，chpasswd + write_files 写脚本到
      STARTUP_SCRIPT_PATH 再 runcmd 执行。
    - 都没有：返回 None（Grabber 不传 --user-data-file）。
    脚本本身已是 #cloud-config 时不能与 root 密码共存（两份
    cloud-config 无法合并），抛 ValueError。

    有 root 密码时还必须加两样（2026-11-24 实测：Ubuntu 24.04 镜像
    默认 disable_root: true，root 的 key 会被加强制命令，只能看到
    "Please login as the user ubuntu"；且 PermitRootLogin 默认
    prohibit-password，密码也登不进）：
    - disable_root: false：cloud-init 不再给 root 的 key 加强制命令，
      密钥登录 root 直接可用；
    - write_files 写 /etc/ssh/sshd_config.d/60-mbot-root-login.conf
      （PermitRootLogin yes）+ runcmd reload sshd：密码登录 root 可用
      （ssh 服务名 Ubuntu 是 ssh、Oracle Linux 是 sshd，两边都试）。
    """
    script = _normalize_script(startup_script)
    if dd:
        # DD 重装（v2.41.0）：user-data 不再是 DD 命令脚本，只放纯密码
        # cloud-config，实例先正常启动到 Ubuntu，DD 改由 SSH 触发；
        # 开机脚本不拼进来，DD 完成后再由 oci/dd_init 经 SSH 执行。
        # root 密码必填（DD 触发与 DD 后的 SSH 都靠它登录）。
        if not root_password:
            raise ValueError("开 DD 重装时必须开 root 登录（DD 触发与 DD "
                             "后的 SSH 都靠 root 密码进）。")
        return _password_cloud_config(root_password)
    if root_password and script.startswith("#cloud-config"):
        raise ValueError("开机脚本已是 #cloud-config 格式时不能同时开 "
                         "root 密码登录，请二选一。")
    if not root_password and not script:
        return None
    if root_password and not script:
        return _password_cloud_config(root_password)
    if script and not root_password:
        return script
    lines = [
        "#cloud-config",
        "disable_root: false",
        "chpasswd:",
        "  list: |",
        f"    root:{root_password}",
        "  expire: false",
        "ssh_pwauth: true",
        "write_files:",
        f"  - path: {STARTUP_SCRIPT_PATH}",
        '    permissions: "0755"',
        "    content: |",
    ]
    for line in script.split("\n"):
        lines.append("      " + line if line else "")
    lines.extend([
        "  - path: /etc/ssh/sshd_config.d/60-mbot-root-login.conf",
        '    permissions: "0644"',
        "    content: |",
        "      PermitRootLogin yes",
        "runcmd:",
        "  - systemctl reload ssh || systemctl reload sshd || true",
        f"  - {STARTUP_SCRIPT_PATH}",
    ])
    return "\n".join(lines) + "\n"


# ---------------- 展示与键盘 ----------------

def _cpu_label(form):
    """CPU 行的当前值展示文字（未选时返回 None）。"""
    cpu = form.get("cpu")
    if cpu is None:
        return None
    return {"arm": "ARM（A1.Flex）",
            "amd": "AMD（E2.1.Micro）",
            "intel": "INTEL（→E2.1.Micro）"}.get(cpu, cpu)


def _os_label(form, lang="zh"):
    """系统行的当前值展示文字（未选时返回 None）。"""
    os_value = form.get("os")
    if os_value is None:
        return None
    if os_value == "ubuntu":
        return "Ubuntu 24.04"
    if os_value == "centos":
        return "CentOS（→Oracle Linux）"
    return bot_i18n.t(lang, "boot.summary_os_custom",
                      tail=os_value[-4:])


def _ssh_key_display(public_key, use_bot_key, lang="zh"):
    """公钥行展示文字：粘贴/生成的公钥只显示类型与 base64 体末 4 位，
    绝不把整行公钥印进表单消息或确认页；机器人公钥 / 不用公钥按旧文案。"""
    if public_key:
        parts = str(public_key).split()
        keytype = parts[0] if parts else "?"
        tail = parts[1][-4:] if len(parts) > 1 else ""
        return bot_i18n.t(lang, "boot.key_set", keytype=keytype, tail=tail)
    if use_bot_key:
        return bot_i18n.t(lang, "boot.use_bot_key")
    return bot_i18n.t(lang, "boot.no_key")


def _delay_label(form, lang="zh"):
    """延迟行的当前值展示文字。"""
    delays = sorted(form.get("delays") or [])
    if not delays:
        return bot_i18n.t(lang, "boot.delay_not_selected")
    if len(delays) == 1:
        return bot_i18n.t(lang, "boot.delay_fixed", seconds=delays[0])
    return bot_i18n.t(lang, "boot.delay_range", low=delays[0],
                      high=delays[-1])


def pubip_display(form_or_preset, lang="zh"):
    """公网 IP 选项的展示文案（表单正文与确认页摘要共用）。

    已有保留 IP 时显示选中的地址（没有地址时显示 OCID 尾段）；
    新建保留 IP 显示“新建保留 IP”；临时 IP 显示“临时 IP（自动分
    配）”。旧表单/旧预设没有 public_ip_mode 时按 public_ip /
    assign_public_ip 兜底（False 即“无”，新版已不再提供该选项）。
    """
    mode = form_or_preset.get("public_ip_mode")
    if mode == PUBLIC_IP_MODE_RESERVED_EXISTING:
        address = (form_or_preset.get("reserved_ip_address")
                   or form_or_preset.get("reserved_ip_id") or "?")
        return bot_i18n.t(lang, "boot.pubip_mode_reserved", ip=address)
    if mode == PUBLIC_IP_MODE_RESERVED_NEW:
        return bot_i18n.t(lang, "boot.pubip_mode_new")
    if mode is None and not form_or_preset.get(
            "public_ip", form_or_preset.get("assign_public_ip", True)):
        return bot_i18n.t(lang, "boot.has_not")
    return bot_i18n.t(lang, "boot.pubip_mode_ephemeral")


def fmt_form_text(form, lang="zh"):
    """表单消息正文：当前各行选择 + 操作提示。"""
    cpu = _cpu_label(form) or bot_i18n.t(lang, "boot.not_selected")
    os_text = _os_label(form, lang=lang) or bot_i18n.t(lang,
                                                      "boot.not_selected")
    ocpus = form.get("ocpus")
    memory_gb = form.get("memory_gb")
    shape, _ = resolve_shape(form)
    if shape == SHAPE_E2_MICRO:
        spec = bot_i18n.t(lang, "boot.spec_e2_fixed")
    else:
        spec = bot_i18n.t(
            lang, "boot.spec_a1",
            ocpus=ocpus if ocpus is not None
            else bot_i18n.t(lang, "boot.not_selected"),
            memory=memory_gb if memory_gb is not None
            else bot_i18n.t(lang, "boot.not_selected"))
    disk = form.get("disk_gb")
    disk_text = (bot_i18n.t(lang, "boot.default_disk") if disk is None
                 else f"{disk}GB")
    count = form.get("count")
    count_text = (bot_i18n.t(lang, "boot.not_selected") if count is None
                  else f"{count} 台" if lang == "zh" else f"{count}")
    script = form.get("script")
    script_text = (bot_i18n.t(lang, "boot.script_none") if script is None
                   else bot_i18n.t(lang, "boot.script_uploaded",
                                   chars=len(script.get("content") or "")))
    ssh_port = form.get("ssh_port")
    ssh_port_text = (bot_i18n.t(lang, "boot.ssh_port_default",
                                port=DD_SSH_PORT)
                     if ssh_port is None else str(ssh_port))
    lines = [
        bot_i18n.t(lang, "boot.form_title"),
        "",
        f"{bot_i18n.t(lang, 'boot.label_cpu')}：{cpu}",
        f"{bot_i18n.t(lang, 'boot.label_os')}：{os_text}",
        f"{bot_i18n.t(lang, 'boot.label_spec')}：{spec}",
        f"{bot_i18n.t(lang, 'boot.label_disk')}：{disk_text}",
        f"{bot_i18n.t(lang, 'boot.label_count')}：{count_text}",
        f"{bot_i18n.t(lang, 'boot.label_delay')}："
        f"{_delay_label(form, lang=lang)}",
        f"{bot_i18n.t(lang, 'boot.label_ssh_key')}："
        f"{_ssh_key_display(form.get('ssh_public_key'), form.get('ssh_key') == 'use', lang)}",
        f"{bot_i18n.t(lang, 'boot.label_root')}："
        f"{bot_i18n.t(lang, 'boot.root_on') if form.get('root_login') else bot_i18n.t(lang, 'boot.root_off')}",
        f"{bot_i18n.t(lang, 'boot.label_pubip')}："
        f"{pubip_display(form, lang=lang)}",
        f"{bot_i18n.t(lang, 'boot.label_ipv6')}："
        f"{bot_i18n.t(lang, 'boot.has') if form.get('ipv6') else bot_i18n.t(lang, 'boot.has_not')}",
        f"{bot_i18n.t(lang, 'boot.label_script')}：{script_text}",
        f"{bot_i18n.t(lang, 'boot.label_ssh_port')}：{ssh_port_text}",
        "",
        bot_i18n.t(lang, "boot.hint_toggle"),
        bot_i18n.t(lang, "boot.hint_key_root"),
        bot_i18n.t(lang, "boot.ssh_key_hint"),
        bot_i18n.t(lang, "boot.hint_centos"),
        bot_i18n.t(lang, "boot.ssh_port_hint", port=DD_SSH_PORT),
    ]
    return "\n".join(lines)


def _opt(label, selected, callback):
    """单个选项按钮：选中时前面加 ✅。"""
    return InlineKeyboardButton(("✅ " if selected else "") + label,
                                callback_data=callback)


def _label(text):
    """行标签按钮：点它无操作（callback bf:noop 只消掉转圈）。"""
    return InlineKeyboardButton(text, callback_data="bf:noop")


def _is_custom_selected(form, key, presets):
    """某行当前值是不是自定义值（不在预设列表里的已选值）。"""
    value = form.get(key)
    return value is not None and value not in presets


def boot_form_keyboard(form, lang="zh"):
    """按钮矩阵键盘（开机表单布局：每行标签 + 预设 + 自定义）。

    callback_data 规范（见 tgbot/keyboards.py 模块 docstring 的 bf: 一节）：
      bf:<row>:<value> 点选（row 见 ROW_FORM_KEY；value 是预设值或 custom）
      bf:confirm 确定开机（进配置摘要确认页）
      bf:save 保存为快捷开机
      bf:oneclick:amd 一键开机（默认 AMD：E2.1.Micro + Ubuntu + root 开）
      bf:noop 行标签（无操作）
    """
    cpu = form.get("cpu")
    os_value = form.get("os")
    ocpus = form.get("ocpus")
    memory_gb = form.get("memory_gb")
    disk = form.get("disk_gb")
    count = form.get("count")
    delays = form.get("delays") or []
    custom = bot_i18n.t(lang, "boot.custom")
    rows = [
        [InlineKeyboardButton(bot_i18n.t(lang, "boot.oneclick"),
                              callback_data="bf:oneclick:amd")],
        [_label(bot_i18n.t(lang, "boot.label_cpu") + "▸"),
         _opt("ARM", cpu == "arm", "bf:cpu:arm"),
         _opt("AMD", cpu == "amd", "bf:cpu:amd"),
         _opt("INTEL", cpu == "intel", "bf:cpu:intel"),
         _opt(custom, _is_custom_selected(
             form, "cpu", ["arm", "amd", "intel"]), "bf:cpu:custom")],
        [_label(bot_i18n.t(lang, "boot.label_os") + "▸"),
         _opt("Ubuntu", os_value == "ubuntu", "bf:os:ubuntu"),
         _opt("CentOS*", os_value == "centos", "bf:os:centos"),
         _opt(custom, _is_custom_selected(
             form, "os", ["ubuntu", "centos"]), "bf:os:custom")],
        [_label(bot_i18n.t(lang, "boot.label_ocpus") + "▸")] + [
            _opt(str(n), ocpus == n, f"bf:ocpus:{n}") for n in OCPU_OPTIONS
        ] + [_opt(custom, _is_custom_selected(
            form, "ocpus", OCPU_OPTIONS), "bf:ocpus:custom")],
        [_label(bot_i18n.t(lang, "boot.label_memory") + "▸")] + [
            _opt(str(n), memory_gb == n, f"bf:mem:{n}") for n in MEMORY_OPTIONS
        ] + [_opt(custom, _is_custom_selected(
            form, "memory_gb", MEMORY_OPTIONS), "bf:mem:custom")],
        [_label(bot_i18n.t(lang, "boot.label_disk") + "▸"),
         _opt(bot_i18n.t(lang, "boot.default"), disk is None,
             "bf:disk:default")] + [
            _opt(str(n), disk == n, f"bf:disk:{n}") for n in DISK_OPTIONS
        ] + [_opt(custom, _is_custom_selected(
            form, "disk_gb", DISK_OPTIONS + [None]), "bf:disk:custom")],
        [_label(bot_i18n.t(lang, "boot.label_count") + "▸")] + [
            _opt(str(n), count == n, f"bf:count:{n}") for n in COUNT_OPTIONS
        ] + [_opt(custom, _is_custom_selected(
            form, "count", COUNT_OPTIONS), "bf:count:custom")],
        [_label(bot_i18n.t(lang, "boot.label_delay") + "▸")] + [
            _opt(str(n), n in delays, f"bf:delay:{n}")
            for n in DELAY_OPTIONS[:5]
        ],
        [_label(bot_i18n.t(lang, "boot.label_delay") + "▸")] + [
            _opt(str(n), n in delays, f"bf:delay:{n}")
            for n in DELAY_OPTIONS[5:]
        ] + [_opt(custom, any(d not in DELAY_OPTIONS for d in delays),
                  "bf:delay:custom")],
        [_label(bot_i18n.t(lang, "boot.label_ssh_key") + "▸"),
         _opt(bot_i18n.t(lang, "boot.key_paste"),
             form.get("ssh_key") == "paste", "bf:key:paste"),
         _opt(bot_i18n.t(lang, "boot.key_generate"),
             form.get("ssh_key") == "generate", "bf:key:generate")],
        [_label(bot_i18n.t(lang, "boot.label_ssh_key") + "▸"),
         _opt(bot_i18n.t(lang, "boot.key_use"),
             form.get("ssh_key") == "use", "bf:key:use"),
         _opt(bot_i18n.t(lang, "boot.key_none"),
             form.get("ssh_key") == "none", "bf:key:none")],
        [_label(bot_i18n.t(lang, "boot.label_root") + "▸"),
         _opt(bot_i18n.t(lang, "boot.root_off"), not form.get("root_login"),
             "bf:root:off"),
         _opt(bot_i18n.t(lang, "boot.root_on"), bool(form.get("root_login")),
             "bf:root:on")],
        [_label(bot_i18n.t(lang, "boot.label_pubip") + "▸"),
         _opt(bot_i18n.t(lang, "boot.pubip_ephemeral"),
             (form.get("public_ip_mode") or PUBLIC_IP_MODE_EPHEMERAL)
             == PUBLIC_IP_MODE_EPHEMERAL,
             "bf:pubip:ephemeral"),
         _opt(bot_i18n.t(lang, "boot.pubip_reserved"),
             form.get("public_ip_mode")
             == PUBLIC_IP_MODE_RESERVED_EXISTING,
             "bf:pubip:reserved"),
         _opt(bot_i18n.t(lang, "boot.pubip_new"),
             form.get("public_ip_mode") == PUBLIC_IP_MODE_RESERVED_NEW,
             "bf:pubip:new")],
        [_label(bot_i18n.t(lang, "boot.label_ipv6") + "▸"),
         _opt(bot_i18n.t(lang, "boot.has_not"), not form.get("ipv6"),
             "bf:ipv6:no"),
         _opt(bot_i18n.t(lang, "boot.has"), bool(form.get("ipv6")),
             "bf:ipv6:yes")],
        [_label(bot_i18n.t(lang, "boot.label_script") + "▸"),
         _opt(bot_i18n.t(lang, "boot.script_none"),
             form.get("script") is None, "bf:script:none"),
         _opt(bot_i18n.t(lang, "boot.upload"),
             form.get("script") is not None, "bf:script:upload")],
        [_label(bot_i18n.t(lang, "boot.label_ssh_port") + "▸"),
         _opt(bot_i18n.t(lang, "boot.default"),
             form.get("ssh_port") is None, "bf:sshport:default"),
         _opt(custom, _is_custom_selected(
             form, "ssh_port", [None]), "bf:sshport:custom")],
        # v2.42.2：DD 全局禁用时不显示 DD 行（旧消息里的残留按钮点
        # “开”时由 toggle_option 拦回，见下）。
        *([[_label(bot_i18n.t(lang, "boot.label_dd") + "▸"),
            _opt(bot_i18n.t(lang, "boot.dd_off"), not form.get("dd"),
                "bf:dd:off"),
            _opt(bot_i18n.t(lang, "boot.dd_on"), bool(form.get("dd")),
                "bf:dd:on")]] if DD_ENABLED else []),
        [_label(bot_i18n.t(lang, "boot.label_sec") + "▸"),
         _opt(bot_i18n.t(lang, "boot.sec_off"),
             not form.get("install_security", True), "bf:sec:off"),
         _opt(bot_i18n.t(lang, "boot.sec_on"),
             bool(form.get("install_security", True)), "bf:sec:on")],
        [_label(bot_i18n.t(lang, "boot.label_dpl") + "▸"),
         _opt(bot_i18n.t(lang, "boot.dpl_off"),
             not form.get("disable_password_login", True), "bf:dpl:off"),
         _opt(bot_i18n.t(lang, "boot.dpl_on"),
             bool(form.get("disable_password_login", True)), "bf:dpl:on")],
        [InlineKeyboardButton(bot_i18n.t(lang, "boot.confirm"),
                              callback_data="bf:confirm"),
         InlineKeyboardButton(bot_i18n.t(lang, "boot.save_preset"),
                              callback_data="bf:save")],
        [InlineKeyboardButton(bot_i18n.t(lang, "common.back_oracle"),
                              callback_data="o:menu")],
    ]
    return InlineKeyboardMarkup(rows)


def fmt_boot_form_summary(preset, ok, reason, lang="zh"):
    """配置摘要确认页（表单确认 / 菜单 17 一键开机共用）。

    preset 是 build_preset 的产物或 presets.json 里保存的旧预设
    （旧预设没有 count / root_login 等新字段，一律用 .get 兜底）。
    """
    shape = (preset.get("shape") or "?").replace("VM.Standard.", "")
    count = preset.get("count", 1) or 1
    spec = bot_i18n.t(lang, "boot.spec_a1", ocpus=preset.get("ocpus"),
                      memory=preset.get("memory_gb"))
    lines = [
        bot_i18n.t(lang, "boot.summary_title"),
        "",
        f"{bot_i18n.t(lang, 'boot.label_spec')}：{shape}（{spec}）",
    ]
    os_value = preset.get("os")
    if os_value == "ubuntu":
        os_text = "Ubuntu 24.04"
    elif os_value == "centos":
        os_text = "Oracle Linux（CentOS 映射）"
    elif os_value:
        os_text = bot_i18n.t(lang, "boot.summary_os_custom",
                             tail=str(os_value)[-4:])
    else:
        os_text = bot_i18n.t(lang, "boot.summary_os_image",
                             tail=(preset.get("image_id") or "")[-4:])
    lines.append(f"{bot_i18n.t(lang, 'boot.label_os')}：{os_text}")
    name = preset.get("display_name", "?")
    if count == 1:
        lines.append(f"{bot_i18n.t(lang, 'boot.summary_name')}：{name}")
    else:
        lines.append(bot_i18n.t(lang, "boot.summary_names", name=name,
                                count=count))
    disk = preset.get("boot_volume_size_gbs")
    lines.append(f"{bot_i18n.t(lang, 'boot.label_disk')}："
                 f"{bot_i18n.t(lang, 'boot.default_disk') if disk is None else f'{disk}GB'}")
    min_delay = preset.get("min_delay")
    max_delay = preset.get("max_delay")
    if min_delay and max_delay:
        if min_delay == max_delay:
            delay_text = bot_i18n.t(lang, "boot.delay_fixed",
                                    seconds=min_delay)
        else:
            delay_text = bot_i18n.t(lang, "boot.delay_range", low=min_delay,
                                    high=max_delay)
    else:
        delay_text = bot_i18n.t(lang, "boot.delay_default")
    lines.append(f"{bot_i18n.t(lang, 'boot.label_delay')}：{delay_text}")
    lines.append(bot_i18n.t(lang, "boot.label_ssh_key") + "："
                 + _ssh_key_display(preset.get("ssh_public_key"),
                                    bool(preset.get("ssh_keys_file")), lang))
    if preset.get("root_login"):
        lines.append(bot_i18n.t(lang, "boot.label_root") + "："
                     + bot_i18n.t(lang, "common.on"))
        # 确认页摘要不印密码明文：只说“已生成”，密码只在点“确定开机”
        # 后由 boot_go_callback 一次性展示一次（并提示登录后轮换）。
        if preset.get("root_password"):
            lines.append(bot_i18n.t(lang, "boot.summary_root_password"))
            lines.append(bot_i18n.t(
                lang, "boot.summary_root_password_generated"))
    else:
        lines.append(bot_i18n.t(lang, "boot.label_root") + "："
                     + bot_i18n.t(lang, "common.off"))
    lines.append(bot_i18n.t(lang, "boot.label_pubip") + "："
                 + pubip_display(preset, lang=lang))
    lines.append(bot_i18n.t(lang, "boot.label_ipv6") + "："
                 + (bot_i18n.t(lang, "boot.has")
                    if preset.get("assign_ipv6")
                    else bot_i18n.t(lang, "boot.has_not")))
    script = preset.get("startup_script")
    lines.append(bot_i18n.t(lang, "boot.label_script") + "："
                 + (bot_i18n.t(lang, "boot.script_uploaded",
                               chars=len(script)) if script
                    else bot_i18n.t(lang, "boot.script_none")))
    ssh_port = preset.get("ssh_port")
    lines.append(bot_i18n.t(lang, "boot.label_ssh_port") + "："
                 + (bot_i18n.t(lang, "boot.ssh_port_default",
                               port=DD_SSH_PORT)
                    if ssh_port is None else str(ssh_port)))
    lines.append(bot_i18n.t(lang, "boot.ssh_port_hint", port=DD_SSH_PORT))
    if preset.get("dd"):
        from oci.dd_init import normalize_ssh_port
        lines.append(bot_i18n.t(
            lang, "boot.dd_summary",
            port=normalize_ssh_port(ssh_port)))
        lines.append(bot_i18n.t(
            lang, "boot.sec_summary_on" if preset.get(
                "install_security", True) else "boot.sec_summary_off"))
        lines.append(bot_i18n.t(
            lang, "boot.dpl_summary_on" if preset.get(
                "disable_password_login", True)
            else "boot.dpl_summary_off"))
    if preset.get("shape") == SHAPE_E2_MICRO:
        if preset.get("target_cpu"):
            lines.append(bot_i18n.t(lang, "boot.summary_target_cpu_only",
                                    models="/".join(get_allowed_cpu_models())))
        else:
            lines.append(bot_i18n.t(lang, "boot.summary_target_cpu_any"))
    if preset.get("note"):
        lines.append(f"⚠️ {preset['note']}")
    lines.append("")
    lines.append(bot_i18n.t(lang, "boot.summary_quota_check",
                            result="✅ " if ok else "❌ ", reason=reason))
    if not ok:
        lines.append(bot_i18n.t(lang, "boot.summary_quota_short"))
    return "\n".join(lines)
