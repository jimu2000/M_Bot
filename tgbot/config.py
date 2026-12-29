#!/usr/bin/env python3
"""Telegram 机器人配置。

配置区在文件顶端，方便修改。真实 Token / OCID 一律不写进代码：
  - 机器人 Token 从环境变量 MBOT_TELEGRAM_TOKEN 读。
  - 允许操作的用户 ID 从环境变量 MBOT_ALLOWED_USERS 读（逗号分隔的数字）。
  - OCI 的 profile / region / compartment 在下面 PROFILES 里配，
    真实 OCID 用占位符，部署时改成真实值。

安全说明：
  - 本模块不读取、不打印、不外传 OCI API 私钥。认证全部由 OCI CLI
    自己读配置文件（安装目录下的 oci_config，旧部署回退 ~/oci_config
    与 ~/.oci/config）与
    key_file 完成。
  - 白名单是硬规则：不在 ALLOWED_USER_IDS 里的用户发任何命令都直接拒绝。
"""

import json
import logging
import os
import sys
import tempfile
import threading
import time

from tgbot._secure_io import (atomic_write_json,
                              cleanup_stale_temp_files as _cleanup_tmp,
                              ensure_dir_mode)

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# Telegram bot Token: read from an env var, never hardcode it. Telegram 机器人 Token：从环境变量读，不要硬编码。
# How to get one: find @BotFather on Telegram; /newbot creates a bot and returns its Token. 获取方式：Telegram 上找 @BotFather，/newbot 创建机器人后会给 Token。
TELEGRAM_BOT_TOKEN = os.environ.get("MBOT_TELEGRAM_TOKEN", "")

# Telegram user IDs allowed to use the bot (allowlist), comma-separated. 允许使用机器人的 Telegram 用户 ID（白名单），逗号分隔。
# Find your own ID: find @userinfobot on Telegram; any message returns your ID. 查自己的 ID：Telegram 上找 @userinfobot，发任意消息即返回你的 ID。
# When empty, nobody is allowed (the bot refuses to start and explains why). 为空时不允许任何人操作（机器人启动时会拒绝启动并提示）。
ALLOWED_USER_IDS = {
    int(x) for x in os.environ.get("MBOT_ALLOWED_USERS", "").split(",")
    if x.strip().isdigit()
}

# Default OCI profile (a profile name in the OCI config file). 默认 OCI profile（OCI 配置文件里的 profile 名）。
DEFAULT_PROFILE = "DEFAULT"
# Default region. 默认区域。
DEFAULT_REGION = "ap-singapore-1"
# Default compartment OCID (placeholder; the root compartment is the tenancy OCID). 默认 compartment OCID（占位符；根 compartment 即 tenancy OCID）。
# At deploy time fill the real value via env var MBOT_COMPARTMENT_DEFAULT. 部署时用环境变量 MBOT_COMPARTMENT_DEFAULT 填真实值。
DEFAULT_COMPARTMENT_ID = os.environ.get(
    "MBOT_COMPARTMENT_DEFAULT", "ocid1.tenancy.oc1..xxxxxxxx")

# Multi-account config: profile name -> {region, compartment_id}. 多账号配置：profile 名 -> {region, compartment_id}。
# Each account maps to one profile in the OCI config file (oci_config in the install dir). 每个账号在 OCI 配置文件（安装目录下的 oci_config）里对应一个 profile。
# Register via env var MBOT_COMPARTMENT_<PROFILE>, whose value is that account's compartment OCID (the root compartment is the tenancy OCID). When the bot imports a new account (/oci / /uploadapi) it appends this entry to the env file automatically, and the new account appears in the switch menu after a bot restart. 注册方式：环境变量 MBOT_COMPARTMENT_<PROFILE>，值是该账号的 compartment OCID（根 compartment 即 tenancy OCID）。机器人导入新账号（/oci / /uploadapi）时会自动往 env 文件里加这一项，重启机器人后新账号就出现在切换菜单里。
# The region is read from that profile's region field in the config file; when unreadable, use the fallback table below (old accounts) or DEFAULT_REGION (new accounts). region 从配置文件里该 profile 的 region 字段读；读不到时用下面的回退表（旧账号）或 DEFAULT_REGION（新账号）。
# Profiles with no MBOT_COMPARTMENT_* in env are still added after deriving their compartment from the OCI config's tenancy (a clean install works by just copying oci_config); an env value that is a placeholder counts as unconfigured and is likewise derived from the tenancy. env 没配 MBOT_COMPARTMENT_* 的 profile 也会从 OCI 配置的 tenancy 推导 compartment 后加入（干净安装后复制 oci_config 即可用）；env 值是占位符时当成未配置，同样从 tenancy 推导。
LEGACY_PROFILE_REGIONS = {
    "DEFAULT": "ap-singapore-1",
    "ACCOUNT2": "us-sanjose-1",
    "ACCOUNT3": "us-chicago-1",
}


# Placeholder compartment (an invalid value written into the env file by an old install.sh; treated as unconfigured and derived from the OCI config's tenancy). 占位符 compartment（install.sh 旧版写进 env 文件的无效值；当成未配置，从 OCI 配置的 tenancy 推导）。
PLACEHOLDER_COMPARTMENT_ID = "ocid1.tenancy.oc1..xxxxxxxx"


def _resolve_compartment(profile_name, file_profiles, env_value=""):
    """解析某 profile 的 compartment OCID。

    优先级：env 里 MBOT_COMPARTMENT_* 的真实值 > 该 profile 在 OCI
    配置文件里的 tenancy（根 compartment 即 tenancy）> ""（解析不出）。
    env 值是占位符或空时当成未配置。
    """
    if env_value and env_value != PLACEHOLDER_COMPARTMENT_ID:
        return env_value
    return (file_profiles.get(profile_name, {}) or {}).get("tenancy", "") or ""


def _env_file_compartments():
    """从 env 文件读 MBOT_COMPARTMENT_*（持久化状态，与 web 同款逻辑）。

    机器人与面板共用同一份 env 文件（web.config.ENV_FILE）：
    删账号只改 env 文件时，进程环境变量里可能还留着已删账号的
    MBOT_COMPARTMENT_*，只扫 os.environ 会把已删账号“复活”。
    所以 compartment 一律以 env 文件为准；文件不存在/读不出时
    返回 None，调用方回落到 os.environ（开发环境）。
    返回 dict：profile 名 -> compartment OCID。
    """
    try:
        from web import config as web_config
        env_file = web_config.ENV_FILE
    except Exception:  # noqa: BLE001 - web.config 不可用时回退默认路径
        env_file = os.path.join(_PROJECT_ROOT, ".rbot-clone.env")
    try:
        with open(env_file, encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError:
        return None
    out = {}
    for raw in lines:
        line = raw.strip()
        if not line.startswith("MBOT_COMPARTMENT_"):
            continue
        key, sep, value = line.partition("=")
        if not sep:
            continue
        name = key[len("MBOT_COMPARTMENT_"):]
        value = value.strip().strip("\"'")
        if name and value:
            out[name] = value
    return out


def effective_default_profile(profiles):
    """在已配置账号里挑默认账号：DEFAULT 在就用它；否则优先主区
    （ap-singapore-1）的账号；都没有时取名字排序第一的；一个没有
    时返回空串。

    2026-01-07 修：DEFAULT 删掉后不再留一个无凭据的死账号占位，
    默认账号要回落到真实存在的账号上。
    """
    if not profiles:
        return ""
    if "DEFAULT" in profiles:
        return "DEFAULT"
    home = sorted(name for name, cfg in profiles.items()
                  if cfg.get("region") == DEFAULT_REGION)
    if home:
        return home[0]
    return sorted(profiles)[0]


def _build_profiles():
    from oci.client import read_oci_config_profiles
    file_profiles = read_oci_config_profiles()
    # compartment 来源：优先读 env 文件（持久化，与 web 一致）；
    # 文件不存在时回落到进程环境变量（开发环境）。只扫 os.environ
    # 会让已删账号复活（H2）：删账号只改 env 文件，进程环境变量里
    # 还留着旧 MBOT_COMPARTMENT_*。
    env_compartments = _env_file_compartments()
    if env_compartments is None:
        env_compartments = {
            key[len("MBOT_COMPARTMENT_"):]: value
            for key, value in os.environ.items()
            if key.startswith("MBOT_COMPARTMENT_") and value
        }
    profiles = {}
    # DEFAULT 只有真实凭据时才进列表：配置文件里有 [DEFAULT] 段，
    # 或 env 里有真实的 MBOT_COMPARTMENT_DEFAULT。两个都没有时不
    # 再合成一个占位符账号（旧行为会让机器人一直挂着一个点开就报
    # 错的死 DEFAULT，删了管理员账号也去不掉）。
    default_env = env_compartments.get("DEFAULT", "")
    if "DEFAULT" in file_profiles or (
            default_env and default_env != PLACEHOLDER_COMPARTMENT_ID):
        default_comp = _resolve_compartment(
            "DEFAULT", file_profiles, default_env)
        profiles["DEFAULT"] = {
            "region": file_profiles.get("DEFAULT", {}).get("region")
                      or LEGACY_PROFILE_REGIONS["DEFAULT"],
            "compartment_id": default_comp or PLACEHOLDER_COMPARTMENT_ID,
        }
    # 例外（见函数末尾）：一个账号都没有时仍保留占位 DEFAULT。
    # Other accounts with an explicitly configured compartment in env. env 显式配了 compartment 的其他账号。
    for name, value in sorted(env_compartments.items()):
        if name == "DEFAULT":
            continue
        comp = _resolve_compartment(name, file_profiles, value)
        if not comp:
            continue
        profiles[name] = {
            "region": file_profiles.get(name, {}).get("region")
                      or LEGACY_PROFILE_REGIONS.get(name, DEFAULT_REGION),
            "compartment_id": comp,
        }
    # Accounts present in the config file but without a compartment in env: derive from the tenancy and add (a clean install with oci_config copied just works for multi-account; sections with no tenancy, like [cloudflare], yield no compartment and are skipped). 配置文件里有、但 env 没配 compartment 的账号：从 tenancy 推导补上（干净安装后复制 oci_config，多账号场景直接可用；没 tenancy 的段（如 [cloudflare]）解析不出 compartment，跳过）。
    for name in sorted(file_profiles):
        if name in profiles:
            continue
        comp = _resolve_compartment(name, file_profiles, "")
        if not comp:
            continue
        profiles[name] = {
            "region": file_profiles.get(name, {}).get("region")
                      or LEGACY_PROFILE_REGIONS.get(name, DEFAULT_REGION),
            "compartment_id": comp,
        }
    # 例外：一个账号都没有时仍保留占位 DEFAULT（全新安装未配任何
    # 账号的状态）：面板要靠它显示“未配置”并引导添加账号；且大量
    # 代码默认走 DEFAULT，空表会让它们直接抛错而不是报配置错误。
    # 有任何真实账号时绝不合成它。注意：必须放在最后判断，前面的
    # 循环还可能加进真实账号。
    if not profiles:
        profiles["DEFAULT"] = {
            "region": LEGACY_PROFILE_REGIONS["DEFAULT"],
            "compartment_id": PLACEHOLDER_COMPARTMENT_ID,
        }
    return profiles


PROFILES = _build_profiles()

# 默认账号随账号表走：DEFAULT 在就用它，否则回落到现存账号
# （主区优先）。机器人改配置要重启，新进程启动时重新算。
DEFAULT_PROFILE = effective_default_profile(PROFILES)


def reload_profiles():
    """重新读取账号表（与 web/config.py 的 reload_profiles 同款）。

    从磁盘重读（oci_config + env 文件），删账号后机器人不用重启
    也能看到最新账号表；已删账号不再出现（H2）。同时清掉缓存的
    OCIClient（旧账号的客户端不能再用）。
    """
    global DEFAULT_PROFILE
    fresh = dict(_build_profiles())
    PROFILES.clear()
    PROFILES.update(fresh)
    DEFAULT_PROFILE = effective_default_profile(PROFILES)
    clear_oci_client_cache()


def _quote_env_value(value):
    """env 文件里的值：含空格或 shell 特殊字符时用单引号包起来。"""
    text = str(value)
    if not text:
        return "''"
    import re
    if re.fullmatch(r"[A-Za-z0-9_@%+=:,./-]+", text):
        return text
    return "'" + text.replace("'", "'\"'\"'") + "'"


def update_env_file_vars(updates, env_file=None):
    """把一批 KEY=VALUE 写进 env 文件（原子替换，权限 600）。

    已有的键原地替换，没有的键追加；其余行原样保留。
    值含空格或特殊字符时用单引号包起来（单引号本身转义为 '"'"'）。
    env_file 默认取 web/config.py 的 ENV_FILE（不要写死路径）。
    """
    if env_file is None:
        try:
            from web import config as web_config
            env_file = web_config.ENV_FILE
        except Exception:  # noqa: BLE001 - web.config 不可用时回退默认路径
            env_file = os.path.join(_PROJECT_ROOT, ".rbot-clone.env")
    path = env_file
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    remaining = dict(updates)
    output = []
    for line in lines:
        replaced = False
        for key, value in updates.items():
            if line.startswith(f"{key}="):
                output.append(f"{key}={_quote_env_value(value)}\n")
                remaining.pop(key, None)
                replaced = True
                break
        if not replaced:
            output.append(line)
    for key, value in remaining.items():
        output.append(f"{key}={_quote_env_value(value)}\n")
    parent = os.path.dirname(path)
    if parent:
        ensure_dir_mode(parent)
    fd, tmp_path = tempfile.mkstemp(dir=parent or ".", prefix=".mbot-env-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(output)
        os.replace(tmp_path, path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise
    os.chmod(path, 0o600)
    return path


def cleanup_stale_temp_files(max_age_seconds=None):
    """启动清理：删 DATA_DIR 下过期的临时文件（mkstemp 残留与旧 .tmp）。

    由 bot.main() 启动时调用一次；返回删掉的数量。
    """
    return _cleanup_tmp(DATA_DIR, max_age_seconds=max_age_seconds)


def remove_env_file_vars(keys, env_file=None):
    """从 env 文件里删掉一批 KEY= 行（原子替换，权限 600）。

    与 update_env_file_vars 同构：其余行原样保留；文件不存在或
    没有命中时什么都不做。返回实际删掉的键列表。
    """
    if env_file is None:
        try:
            from web import config as web_config
            env_file = web_config.ENV_FILE
        except Exception:  # noqa: BLE001 - web.config 不可用时回退默认路径
            env_file = os.path.join(_PROJECT_ROOT, ".rbot-clone.env")
    path = env_file
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    wanted = set(keys)
    removed = []
    output = []
    for line in lines:
        hit = None
        for key in wanted:
            if line.startswith(f"{key}="):
                hit = key
                break
        if hit is not None:
            removed.append(hit)
        else:
            output.append(line)
    if not removed:
        return []
    parent = os.path.dirname(path)
    if parent:
        ensure_dir_mode(parent)
    fd, tmp_path = tempfile.mkstemp(dir=parent or ".", prefix=".mbot-env-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(output)
        os.replace(tmp_path, path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise
    os.chmod(path, 0o600)
    return removed


# Region display names (keep in sync with web/config.py REGION_LABELS; unknown regions show the raw code). 区域中文名（与 web/config.py 的 REGION_LABELS 保持同步；未知区域显示原代码）。
# The account switch (the "switch account" button at the top of the /oracle menu) shows accounts by home-region display name, no longer by profile names like DEFAULT/ACCOUNT2, which users could not tell apart. 账号切换（/oracle 菜单顶行“切换账号”按钮）按主区中文名显示账号，不再显示 DEFAULT/ACCOUNT2 这类 profile 名（用户反馈：看着乱，分不清是哪个账号）。
REGION_LABELS = {
    "ap-singapore-1": "新加坡",
    "ap-seoul-1": "首尔",
    "us-sanjose-1": "圣何塞",
    "us-chicago-1": "芝加哥",
}


def get_region_label(region):
    """区域代码 -> 中文名；未知区域返回原代码。"""
    return REGION_LABELS.get(region, region)


def _needs_profile_suffix(name):
    """同主区的已注册账号里，自己是不是第一个（按 PROFILES 顺序）。

    不是第一个时显示名要加“·profile”区分，否则切换菜单里分不清
    （例如 DEFAULT/sg1/sg2 都在新加坡时，sg1 显示“新加坡·sg1”，
    DEFAULT 保持“新加坡”不变）。
    """
    region = get_profile_config(name)["region"]
    for other, cfg in PROFILES.items():
        if cfg.get("region") == region:
            return other != name
    return False


def profile_display_name(name, region_count=None):
    """账号（profile）的显示名：主区中文名；订阅了多个区域时后缀（N 个区）。

    例：DEFAULT（新加坡，订阅 3 个区）-> "新加坡（3 个区）"；
    ACCOUNT2（圣何塞，1 个区）-> "圣何塞"。region_count 为 None 或 <=1
    时不加后缀（查不到区数时只显示主区名，不阻塞切换菜单）。
    同主区有多个账号时，非第一个加“·profile”后缀区分（如“新加坡·sg1”）。
    """
    region = get_profile_config(name)["region"]
    label = get_region_label(region)
    if _needs_profile_suffix(name):
        label += f"·{name}"
    if region_count and region_count > 1:
        label += f"（{region_count} 个区）"
    return label


def profile_display_name_list(name, region_count=None):
    """账号切换列表里的显示名：主区中文名；订阅了多个区域时后缀
    “、N 个区”（如“新加坡、3 个区”）；只有一个主区时不加后缀。

    与 profile_display_name 的区别只是分隔符（列表里用顿号，菜单
    顶行用括号）；区数同样是实查的订阅区域数（iam
    region-subscription list），不是写死的。
    同主区有多个账号时，非第一个同样加“·profile”后缀区分。
    """
    region = get_profile_config(name)["region"]
    label = get_region_label(region)
    if _needs_profile_suffix(name):
        label += f"·{name}"
    if region_count and region_count > 1:
        label += f"、{region_count} 个区"
    return label

# Bot log file (read by the show-latest-logs command). 机器人日志文件（查询最新日志命令读这个文件）。
LOG_FILE = os.path.expanduser("~/workspace/rbot-clone/telegram-bot.log")
# Quick-boot config save file (JSON). 快捷开机配置保存文件（JSON）。
PRESETS_FILE = os.path.expanduser("~/workspace/rbot-clone/tgbot/presets.json")
# Data directory: monitoring configs (traffic guard / stop-keepalive / SSL watch) live here (traffic_guard.json / keepalive.json / ssl_watch.json, etc.). 数据目录：监控类配置（流量守护 / 停机保活 / SSL 监控）存这里（traffic_guard.json / keepalive.json / ssl_watch.json 等）。
# At deploy time point MBOT_TGBOT_DATA_DIR at the deploy path (e.g. /opt/rbot-clone/tgbot/data). 部署时用 MBOT_TGBOT_DATA_DIR 指到部署路径（如 /opt/rbot-clone/tgbot/data）。
DATA_DIR = os.path.expanduser(os.environ.get(
    "MBOT_TGBOT_DATA_DIR", "~/workspace/rbot-clone/tgbot/data"))
# Region boot config (availability domain / subnet / image OCIDs per account per region): a JSON file; fill real values at deploy time, never commit it to the repo. Format: 区域开机配置（每个账号每个区域的可用域 / 子网 / 镜像 OCID）：JSON 文件，部署时填真实值，不进仓库。格式：
#   {"DEFAULT": {"ap-seoul-1": {"availability_domain": "...",
#                               "subnet_id": "...",
#                               "image_aarch64": "...", "image_x86_64": "...",
#                               "ol_aarch64": "...", "ol_x86_64": "..."}}}
# Look up by the (profile, region) pair: subnets/VCNs belong to a tenancy, so different accounts in the same region have different subnet OCIDs and a region-only lookup is wrong. When a (profile, region) pair is unconfigured, booting falls back to the env default deploy values (home region). 按 (profile, region) 双键查：子网/VCN 是按租户的，不同账号同区域的子网 OCID 不同，不能只按区域查。某 (profile, region) 未配时开机回退到环境变量的默认部署值（主区）。
REGION_PLANS_FILE = os.path.expanduser(os.environ.get(
    "MBOT_REGION_PLANS_FILE", os.path.join(DATA_DIR, "region_plans.json")))
# Traffic guard SSH private key: blocking / rate-limiting / vnstat traffic queries SSH into instances to run, using this dedicated key (its public key must be added to each instance's authorized_keys). When unconfigured, the traffic guard can only "notify"; the block / rate-limit / unblock buttons report it as unconfigured. 流量守护的 SSH 私钥：阻断 / 限速 / vnstat 查流量要 SSH 到实例上执行，用这把专用密钥（公钥需加到各实例的 authorized_keys）。未配置时流量守护只能“仅通知”，阻断/限速/解除按钮会提示未配置。
# Deploy example: MBOT_GUARD_SSH_KEY=/root/.ssh/rbot_guard. 部署示例：MBOT_GUARD_SSH_KEY=/root/.ssh/rbot_guard
GUARD_SSH_KEY = os.path.expanduser(os.environ.get(
    "MBOT_GUARD_SSH_KEY", "")) if os.environ.get("MBOT_GUARD_SSH_KEY") else ""
# Traffic guard SSH username (standard instance setup: root; port is the default SSH port, see GUARD_SSH_PORT below). 流量守护 SSH 用户名（实例标准配置：root；端口是默认 SSH 端口，见下面的 GUARD_SSH_PORT）。
GUARD_SSH_USER = "root"
# =====================================================

# Prepend the project root to sys.path so `import oci` resolves to this project's oci/ package (not a same-named OCI Python SDK that may be installed system-wide). 把项目根目录加到 sys.path 开头，保证 `import oci` 解析到本项目的 oci/ 包（而不是系统里可能装的 OCI Python SDK 同名包）。
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from oci.dd_init import DD_SSH_PORT

# Traffic guard SSH port: the default SSH port (single source of truth: oci/dd_init.DD_SSH_PORT). 流量守护 SSH 端口：默认 SSH 端口（唯一事实来源见 oci/dd_init.DD_SSH_PORT）。主机记录里的 port 只是优先试探的端口，连机时按记录的端口 → 默认端口 → 22 试探（见 handlers_client._connect_host）。
GUARD_SSH_PORT = DD_SSH_PORT


def get_region_plan(profile, region):
    """返回某账号某区域的开机配置 dict；文件不存在、格式不对或该
    (profile, region) 未配时返回 {}（调用方回退到环境变量的默认部署值）。"""
    try:
        with open(REGION_PLANS_FILE, encoding="utf-8") as handle:
            plans = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(plans, dict):
        return {}
    by_region = plans.get(profile)
    if not isinstance(by_region, dict):
        return {}
    plan = by_region.get(region)
    return dict(plan) if isinstance(plan, dict) else {}


# ---------------- 新账号自动识别（2026-01-07） ----------------
# region_plans.json 是按 (profile, region) 双键的手工配置：账号改名
# （如低权迁移 DEFAULT -> API_USER_SG）或新加账号时，键名对不上就
# 查不到，创建表单的可用域/子网只能回退主区默认值、再因区域对不上
# 被清空（2026-01-07 圣何塞/芝加哥报“请填写此字段”就是这么来的）。
# 现在静态配置缺失时现向 OCI 发现一次：可用域 + 子网 + 镜像
# （Canonical Ubuntu 24.04 与 Oracle Linux 各架构最新版），发现
# 的值回写进 region_plans.json（只补缺失的键，不覆盖手工值），
# 下次直接走静态配置。发现失败一律静默返回 {}，调用方按旧回退
# 逻辑走，表单永不因此阻塞。
_DISCOVERY_CACHE_TTL_OK = 3600     # 发现成功：缓存 1 小时
_DISCOVERY_CACHE_TTL_EMPTY = 300   # 发现为空/失败：只缓存 5 分钟
_discovered_plans = {}


def _pick_subnet(subnets):
    """从子网列表里挑一个当默认子网（只返回一个，不猜）。

    只考虑 lifecycle-state 为 AVAILABLE 的；名字里带 public 的优先
    （默认 VCN 向导建的公有子网）；没有 public 标记时，有且仅有
    一个可用子网才用它；多个且分不出公有子网时返回 None（不猜，
    留空让用户手选，错填私有子网建出的实例连不上更糟）。
    """
    available = [s for s in (subnets or [])
                 if isinstance(s, dict)
                 and s.get("lifecycle-state") == "AVAILABLE"]
    if not available:
        return None
    public = [s for s in available
              if "public" in (s.get("display-name") or "").lower()]
    if public:
        return public[0]
    if len(available) == 1:
        return available[0]
    return None


# 新区自动建网络（v3.67）：账号刚订阅新区时该区没有 VCN/子网，
# 只读发现挑不到子网，开机只能报错让用户去控制台手建（大阪/东京
# 实测）。现在发现不到可用子网时自动建一套：VCN 10.0.0.0/16 +
# IGW + 默认路由表 0.0.0.0/0→IGW + 默认安全列表放行 SSH 端口 +
# 区域级公有子网 10.0.0.0/24，建好的 subnet_id 随发现结果回写
# region_plans.json。幂等：固定显示名 mbot-vcn / mbot-igw /
# mbot-public-subnet，中途失败下次发现复用已建的 VCN/IGW 只补缺
# 的部分；已有多个可用子网分不出公有时不建（不猜，见 _pick_subnet）。
# 设 MBOT_AUTO_CREATE_NETWORK=0 可关（只读发现，旧行为）。
_AUTO_NETWORK_LOCK = threading.Lock()
_AUTO_VCN_NAME = "mbot-vcn"
_AUTO_IGW_NAME = "mbot-igw"
_AUTO_SUBNET_NAME = "mbot-public-subnet"
_AUTO_VCN_CIDR = "10.0.0.0/16"
_AUTO_SUBNET_CIDR = "10.0.0.0/24"


def _auto_create_network_enabled():
    return os.environ.get(
        "MBOT_AUTO_CREATE_NETWORK", "1").strip().lower() not in (
            "0", "false", "no", "off", "")


def _wait_available(getter, label, timeout=120):
    """轮询等资源变 AVAILABLE；超时/查询失败抛异常由调用方记日志。"""
    deadline = time.time() + timeout
    while True:
        obj = getter() or {}
        if obj.get("lifecycle-state") == "AVAILABLE":
            return obj
        if time.time() >= deadline:
            raise TimeoutError(
                f"{label} 未在 {timeout}s 内变 AVAILABLE"
                f"（当前 {obj.get('lifecycle-state')}）")
        time.sleep(3)


def _subnet_cidr_for_vcn(vcn):
    """子网 CIDR：VCN 含 10.0.0.0/24 就用它，否则取 VCN 第一个 /24。"""
    import ipaddress
    want = ipaddress.ip_network(_AUTO_SUBNET_CIDR)
    for cidr in (vcn.get("cidr-blocks") or []):
        try:
            net = ipaddress.ip_network(cidr)
        except ValueError:
            continue
        if want.subnet_of(net):
            return _AUTO_SUBNET_CIDR
        if net.prefixlen <= 24:
            return str(next(net.subnets(new_prefix=24)))
    return _AUTO_SUBNET_CIDR


def ensure_region_network(cli, compartment_id, region):
    """确保该区域有一套可开机的网络，返回公有子网 dict（幂等）。

    已有 mbot-vcn 就复用（补 IGW/路由/安全列表/子网缺的部分），
    没有才新建。任一步失败抛异常，调用方记日志后按无子网处理。
    """
    with _AUTO_NETWORK_LOCK:
        vcns = cli.sdk_list_vcns(compartment_id, region=region) or []
        vcn = next((v for v in vcns if isinstance(v, dict)
                    and v.get("display-name") == _AUTO_VCN_NAME
                    and v.get("lifecycle-state") == "AVAILABLE"), None)
        if vcn is None:
            vcn = cli.sdk_create_vcn(
                compartment_id, cidr_block=_AUTO_VCN_CIDR,
                display_name=_AUTO_VCN_NAME, dns_label="mbotvcn",
                region=region)
            vcn = _wait_available(
                lambda: cli.sdk_get_vcn(vcn["id"], region=region),
                "VCN")
            logger.info("新区自动建网络（%s）：已建 VCN %s",
                        region, _AUTO_VCN_NAME)
        # 已有子网（上次建到一半/用户手建在 mbot-vcn 里）直接复用。
        existing = cli.sdk_list_subnets(
            compartment_id, vcn_id=vcn["id"], region=region) or []
        subnet = _pick_subnet(existing)
        igws = cli.sdk_list_internet_gateways(
            compartment_id, vcn_id=vcn["id"], region=region) or []
        igw = next((g for g in igws if isinstance(g, dict)
                    and g.get("lifecycle-state") == "AVAILABLE"
                    and g.get("is-enabled", True)), None)
        if igw is None:
            igw = cli.sdk_create_internet_gateway(
                compartment_id, vcn["id"],
                display_name=_AUTO_IGW_NAME, region=region)
            logger.info("新区自动建网络（%s）：已建 IGW %s",
                        region, _AUTO_IGW_NAME)
        route_table_id = vcn.get("default-route-table-id")
        if route_table_id:
            rt = cli.sdk_get_route_table(
                route_table_id, region=region) or {}
            rules = list(rt.get("route-rules") or [])
            if not any(r.get("destination") == "0.0.0.0/0"
                       and r.get("network-entity-id") == igw["id"]
                       for r in rules if isinstance(r, dict)):
                rules = [r for r in rules if not (
                    isinstance(r, dict)
                    and r.get("destination") == "0.0.0.0/0")]
                rules.append({
                    "destination": "0.0.0.0/0",
                    "destination-type": "CIDR_BLOCK",
                    "network-entity-id": igw["id"]})
                cli.sdk_update_route_table(
                    route_table_id, rules, region=region)
                logger.info("新区自动建网络（%s）：默认路由 "
                            "0.0.0.0/0→IGW 已写入", region)
        security_list_id = vcn.get("default-security-list-id")
        if security_list_id:
            sl = cli.sdk_get_security_list(
                security_list_id, region=region) or {}
            ingress = list(sl.get("ingress-security-rules") or [])
            egress = list(sl.get("egress-security-rules") or [])

            def _tcp_open(port):
                for rule in ingress:
                    if not isinstance(rule, dict):
                        continue
                    if rule.get("source") != "0.0.0.0/0":
                        continue
                    if str(rule.get("protocol")) not in ("6", "all"):
                        continue
                    rng = ((rule.get("tcp-options") or {})
                           .get("destination-port-range") or {})
                    lo, hi = rng.get("min"), rng.get("max")
                    if lo is None or (lo <= port <= (hi or lo)):
                        return True
                return False

            added = []
            for port in dict.fromkeys((22, GUARD_SSH_PORT)):
                if not _tcp_open(port):
                    ingress.append({
                        "source": "0.0.0.0/0",
                        "source-type": "CIDR_BLOCK",
                        "protocol": "6", "is-stateless": False,
                        "tcp-options": {"destination-port-range": {
                            "min": port, "max": port}},
                        "description": "M_Bot auto network SSH"})
                    added.append(port)
            if added:
                cli.sdk_update_security_list(
                    security_list_id, ingress, egress, region=region)
                logger.info("新区自动建网络（%s）：安全列表放行 "
                            "TCP %s", region, added)
        if subnet is not None:
            return subnet
        subnet = cli.sdk_create_subnet(
            compartment_id, vcn["id"],
            cidr_block=_subnet_cidr_for_vcn(vcn),
            display_name=_AUTO_SUBNET_NAME, dns_label="mbotpub",
            route_table_id=route_table_id,
            security_list_ids=([security_list_id]
                               if security_list_id else []),
            region=region)
        subnet = _wait_available(
            lambda: cli.sdk_get_subnet(subnet["id"], region=region),
            "子网")
        logger.info("新区自动建网络（%s）：已建子网 %s",
                    region, _AUTO_SUBNET_NAME)
        return subnet


def discover_region_plan(profile, region):
    """现向 OCI 发现某账号某区域的开机配置（可用域/子网/镜像）。

    该区一个可用子网都没有时自动建一套网络（见 ensure_region_
    network，MBOT_AUTO_CREATE_NETWORK=0 可关）。任一步失败只记
    日志、返回已发现的部分（或 {}），绝不抛异常——调用方
    get_deploy_defaults 永远有环境变量默认值可回退。
    """
    plan = {}
    try:
        cli = get_oci_client(profile, region)
        compartment_id = get_compartment_id(profile)
    except Exception as exc:  # noqa: BLE001 - 发现失败不是致命错误
        logger.warning("自动识别部署值失败（%s/%s）：%s",
                       profile, region, type(exc).__name__)
        return {}
    ad_names = []
    try:
        ads = cli.sdk_list_availability_domains(
            compartment_id, region=region) or []
        ad_names = [a.get("name") for a in ads
                    if isinstance(a, dict) and a.get("name")]
    except Exception as exc:  # noqa: BLE001 - 单步失败不影响其他项
        logger.warning("自动识别可用域失败（%s/%s）：%s",
                       profile, region, type(exc).__name__)
    subnet = None
    try:
        subnets = cli.sdk_list_subnets(
            compartment_id, region=region) or []
        subnet = _pick_subnet(subnets)
        available = [s for s in subnets if isinstance(s, dict)
                     and s.get("lifecycle-state") == "AVAILABLE"]
        if subnet is None and not available \
                and _auto_create_network_enabled():
            # 新区无 VCN/子网：自动建一套（幂等），建好直接用。
            # 已有多个可用子网分不出公有时 available 非空、不建。
            try:
                subnet = ensure_region_network(
                    cli, compartment_id, region)
            except Exception as exc:  # noqa: BLE001 - 建网失败不阻塞
                logger.warning(
                    "新区自动建网络失败（%s/%s）：%s（权限不足时需给"
                    "账号加 manage virtual-network-family 策略，"
                    "或在控制台手建 VCN/公有子网后重试）",
                    profile, region, type(exc).__name__)
    except Exception as exc:  # noqa: BLE001 - 单步失败不影响其他项
        logger.warning("自动识别子网失败（%s/%s）：%s",
                       profile, region, type(exc).__name__)
    if subnet is not None:
        if subnet.get("availability-domain"):
            plan["availability_domain"] = subnet["availability-domain"]
        elif ad_names:
            # 区域级子网（自动建的）不绑 AD，用第一个可用域。
            plan["availability_domain"] = ad_names[0]
        if subnet.get("id"):
            plan["subnet_id"] = subnet["id"]
    elif ad_names:
        # 没挑到子网时至少把可用域填上（第一个，通常是 AD-1），
        # 子网留空让用户手填或建好 VCN 后下次再识别。
        plan["availability_domain"] = ad_names[0]
    try:
        from oci.instance import image_arch_from_name
        for os_name, os_version, keys in (
                ("Canonical Ubuntu", "24.04",
                 ("image_aarch64", "image_x86_64")),
                ("Oracle Linux", None,
                 ("ol_aarch64", "ol_x86_64"))):
            images = cli.sdk_list_images(
                compartment_id, operating_system=os_name,
                operating_system_version=os_version,
                region=region) or []
            found = {}
            for image in images:
                if not isinstance(image, dict):
                    continue
                arch = image_arch_from_name(image.get("display-name"))
                # 列表已按创建时间倒序，每架构第一条即最新版。
                if (arch in ("aarch64", "x86_64")
                        and arch not in found and image.get("id")):
                    found[arch] = image["id"]
            for arch, key in (("aarch64", keys[0]),
                              ("x86_64", keys[1])):
                if found.get(arch):
                    plan[key] = found[arch]
    except Exception as exc:  # noqa: BLE001 - 镜像发现失败不阻塞 AD/子网
        logger.warning("自动识别镜像失败（%s/%s）：%s",
                       profile, region, type(exc).__name__)
    return plan


def save_region_plan(profile, region, plan):
    """把发现的配置合并写进 region_plans.json（只补缺失的键）。

    已有的手工值绝不覆盖；文件不存在/损坏时从空表重建。写盘失败
    抛异常，由调用方决定是否静默（自动识别路径静默，手工调用可报错）。
    返回合并后的该 (profile, region) 配置 dict。
    """
    if not plan:
        return dict(get_region_plan(profile, region))
    try:
        with open(REGION_PLANS_FILE, encoding="utf-8") as handle:
            plans = json.load(handle)
    except (OSError, ValueError):
        plans = {}
    if not isinstance(plans, dict):
        plans = {}
    by_region = plans.get(profile)
    if not isinstance(by_region, dict):
        by_region = {}
        plans[profile] = by_region
    current = by_region.get(region)
    if not isinstance(current, dict):
        current = {}
    merged = dict(current)
    # 纯判定双跑（region_plan_validate 只消费 added_keys；合并与
    # 写盘留 Python）。plan/current 含未知键或非字符串值时
    # Python 合并语义更宽（真值即补），只走 Python。
    plan_keys = {"availability_domain", "subnet_id", "image_aarch64",
                 "image_x86_64", "ol_aarch64", "ol_x86_64"}

    def _py_added():
        return [key for key, value in plan.items()
                if value and not merged.get(key)]

    if (isinstance(profile, str) and isinstance(region, str)
            and set(plan) <= plan_keys and set(current) <= plan_keys
            and all(v is None or isinstance(v, str)
                    for v in list(plan.values())
                    + list(current.values()))):
        try:
            import rust_bridge
        except Exception:
            rust_bridge = None
        if rust_bridge is None:
            added = _py_added()
        else:
            # added_keys 顺序是字段表序，_py_added 是 plan 插入序；
            # 统一按字段表序比较/消费（合并结果与顺序无关）。
            order = ["availability_domain", "subnet_id",
                     "image_aarch64", "image_x86_64", "ol_aarch64",
                     "ol_x86_64"]
            added = rust_bridge.dispatch(
                "state-file", "region_plan_validate",
                {"profile": profile, "region": region, "plan": plan,
                 "existing": current},
                lambda: [k for k in order if k in _py_added()],
                lambda r: r["added_keys"])
    else:
        added = _py_added()
    for key in added:
        merged[key] = plan[key]
    by_region[region] = merged
    atomic_write_json(REGION_PLANS_FILE, plans)
    return dict(merged)


def get_discovered_region_plan(profile, region):
    """带缓存的自动识别：先读缓存，过期再现向 OCI 发现并回写文件。

    发现成功缓存 1 小时；发现为空/失败只缓存 5 分钟（用户刚建好
    VCN/子网时下次加载就能识别到，不用等 1 小时）。
    """
    key = (profile, region)
    now = time.time()
    entry = _discovered_plans.get(key)
    if entry is not None:
        plan, at, ttl = entry
        if now - at < ttl:
            return dict(plan)
    plan = discover_region_plan(profile, region)
    ttl = (_DISCOVERY_CACHE_TTL_OK if plan
           else _DISCOVERY_CACHE_TTL_EMPTY)
    _discovered_plans[key] = (dict(plan), now, ttl)
    if plan:
        try:
            save_region_plan(profile, region, plan)
        except Exception as exc:  # noqa: BLE001 - 回写失败不影响本次使用
            logger.warning("自动识别结果回写 %s 失败：%s",
                           REGION_PLANS_FILE, type(exc).__name__)
    return dict(plan)


def get_token():
    """返回机器人 Token；未配置时抛 RuntimeError（启动时检查）。"""
    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError(
            "未配置 Telegram 机器人 Token：请设置环境变量 MBOT_TELEGRAM_TOKEN "
            "（找 @BotFather 创建机器人后获取）")
    return TELEGRAM_BOT_TOKEN


def is_allowed(user_id):
    """用户 ID 是否在白名单里。白名单为空时谁都不允许。"""
    if not ALLOWED_USER_IDS:
        return False
    return user_id in ALLOWED_USER_IDS


def get_profile_config(profile=None):
    """返回指定 profile 的 {region, compartment_id}；未知 profile 抛 ValueError。"""
    name = profile or DEFAULT_PROFILE
    cfg = PROFILES.get(name)
    if cfg is None:
        raise ValueError(f"未知 profile：{name}（已配置：{', '.join(PROFILES)}）")
    return cfg


def get_compartment_id(profile=None):
    """返回指定 profile 的 compartment OCID。"""
    return get_profile_config(profile)["compartment_id"]


def get_region(profile=None):
    """返回指定 profile 的区域。"""
    return get_profile_config(profile)["region"]


# OCIClient cache, keyed by (profile, region). OCIClient 缓存，按
# (profile, region) 键保存；见 get_oci_client。
_OCI_CLIENTS = {}
_OCI_CLIENTS_LOCK = threading.Lock()


def get_oci_client(profile=None, region=None):
    """返回指定 profile 的 OCIClient（认证由 OCI CLI 自己处理）。

    注意：这里延迟 import，避免 config 被无 oci 环境的测试 import 时失败。

    客户端按 (profile, region) 缓存复用：新建一个 OCIClient 要读
    配置 + 私钥建 signer（冷启动约 0.2 秒），每次点击都新建等于
    每点一次多付一次；SDK 服务端 client 缓存是按 OCIClient 实例
    存的，新对象等于全部重建。复用后点击只付热调用的成本。
    线程安全：调用方经 run_sync 在线程里跑 OCI 调用；共享的
    SDK client 只被并发读/调（urllib3 连接池本身线程安全），
    代理每次使用时重设为同一值；创建时用锁 guard，避免重复建。
    配置文件本身没有进程内重载路径（改配置要重启机器人，新进程
    本来就是空缓存），见 clear_oci_client_cache。
    """
    from oci.client import OCIClient

    cfg = get_profile_config(profile)
    key = (profile or DEFAULT_PROFILE, region or cfg["region"])
    with _OCI_CLIENTS_LOCK:
        client = _OCI_CLIENTS.get(key)
        if client is None:
            client = OCIClient(profile=key[0], region=key[1])
            _OCI_CLIENTS[key] = client
        return client


def clear_oci_client_cache():
    """丢掉缓存的 OCIClient（如下次要重建，如配置重载后）。

    目前没有进程内重载配置的路径（改配置要重启机器人，重启后
    本来就是空缓存）；留给未来重载路径与测试用。
    """
    with _OCI_CLIENTS_LOCK:
        _OCI_CLIENTS.clear()
