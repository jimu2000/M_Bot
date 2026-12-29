#!/usr/bin/env python3
"""Web 面板配置。

配置区在文件顶端，方便修改。真实 OCID / 密码一律不写进代码：
  - 管理员密码哈希从环境变量 MBOT_WEB_PASSWORD_HASH 读
    （用 `python3 -m web.auth` 生成；未设置时面板拒绝启动）。
  - 会话密钥从环境变量 MBOT_WEB_SECRET 读；未设置时启动时生成一个
    随机强密钥并写进 env 文件（只生成一次、以后复用，重启后会话不
    再失效；v2.43.3）。env 文件不存在或写不进时回落到启动时随机生
    成（重启后旧会话全部失效，生产部署请固定这个值）。
  - OCI 的 profile / region / compartment 在下面 PROFILES 里配，
    真实 OCID 用占位符，部署时改成真实值。

安全说明：
  - 本模块不读取、不打印、不外传 OCI API 私钥。认证全部由 OCI CLI
    自己读配置文件（安装目录下的 oci_config，旧部署回退 ~/oci_config
    与 ~/.oci/config）与 key_file 完成。
  - 面板默认只监听 127.0.0.1（本机访问）；要从外网访问请自行在前面
    加反向代理 + HTTPS，不要直接把 9527 暴露到公网。
"""

import os
import secrets
import sys
import tempfile
import warnings

# 统一配置文件（家目录下的 M_bot_config.conf，纯文本；root 安装时在 /root）：启动时先
# 加载它（旧部署自动从 env/oci_config 迁移，安装目录那份自动搬到家目录），把值写进 os.environ，
# 再从解析结果生成 OCI INI。必须在下面读 os.environ 之前做，否则
# conf 里的值读不到。加载失败也不炸掉面板启动（降级为空配置，继续
# 用环境变量）。
# Load the unified txt config (M_bot_config.conf in the home dir)
# before reading os.environ below: old deploys self-migrate from the
# env/OCI files, values land in os.environ, and the OCI INI is
# regenerated from it.
try:
    import mbot_config

    mbot_config.bootstrap()
except Exception:  # noqa: BLE001 - 配置加载失败时面板仍可用环境变量启动
    mbot_config = None
    warnings.warn("统一配置 M_bot_config.conf 加载失败，继续用环境变量。")

# ================= 配置区（改这里） =================
# Panel listen address and port (default 9527). 面板监听地址与端口（默认 9527）。
HOST = "127.0.0.1"
PORT = 9527

# Admin username: read from an env var, default admin. 管理员用户名：从环境变量读，默认 admin。
ADMIN_USERNAME = os.environ.get("MBOT_WEB_USER", "admin")
# Admin password hash: read from an env var; empty by default = unset. 管理员密码哈希：从环境变量读，默认空 = 未设置。
# How to generate it: python3 -m web.auth (enter the password interactively; it prints the hash). 生成方法：python3 -m web.auth（交互输入密码后打印哈希）。
# When unset, create_app() refuses to start. 未设置时 create_app() 会拒绝启动。
ADMIN_PASSWORD_HASH = os.environ.get("MBOT_WEB_PASSWORD_HASH", "")

# Login lockout: the account locks after LOCKOUT_THRESHOLD consecutive failures. 登录失败锁定：连续失败 LOCKOUT_THRESHOLD 次后锁定账号。
LOCKOUT_THRESHOLD = 5
# First lockout duration (minutes); each later lockout doubles. 首次锁定时长（分钟），之后每次锁定翻倍。
LOCKOUT_BASE_MINUTES = 1
# Lockout duration cap (minutes, 30 minutes max). 锁定时长上限（分钟，30 分钟封顶）。
LOCKOUT_MAX_MINUTES = 30

# CSRF 严格模式开关（L7，2026-11-30 第五份审计；P1-14 默认开启）：
# 默认开启——无 Origin/Referer 的 /api/* 写请求直接 403（见
# web/app.py _csrf_check）；只有显式设 MBOT_CSRF_REQUIRE_ORIGIN=0
# 才回到旧行为（无 Origin/Referer 只记告警日志、仍放行），供确认有
# 非浏览器调用（curl / API 客户端）的环境临时关闭。Telegram Bot
# 回调不走浏览器、不调面板 /api/* 写接口，不受此开关影响。
CSRF_REQUIRE_ORIGIN = os.environ.get(
    "MBOT_CSRF_REQUIRE_ORIGIN", "1") != "0"

# Login captcha switch: off by default, login flow unchanged. 登录图形验证码开关：默认关闭，登录流程不变。
# To enable: set env var MBOT_CAPTCHA_ENABLED=1; the login page shows a captcha, and POST /api/auth/login needs captchaId + captchaAnswer. 开启：设环境变量 MBOT_CAPTCHA_ENABLED=1，登录页显示图形验证码，POST /api/auth/login 需带 captchaId + captchaAnswer。
CAPTCHA_ENABLED = os.environ.get("MBOT_CAPTCHA_ENABLED", "") == "1"

# Trusted reverse proxies for X-Forwarded-For (comma-separated IPs).
# Only a direct peer in this list may vouch for the client IP via XFF;
# anyone else's XFF header is ignored (see web/security.py
# get_client_ip). Default: loopback only (uvicorn binds 127.0.0.1 and
# the nginx reverse proxy runs on the same host).
# 可信反代列表（逗号分隔的 IP）：只有直连 IP 在此列表里时才信
# X-Forwarded-For 的最后一条（最近反代追加的），否则一律用直连 IP。默认只信本机反代。
TRUSTED_PROXIES = tuple(
    item.strip() for item in
    os.environ.get("MBOT_TRUSTED_PROXIES", "127.0.0.1,::1").split(",")
    if item.strip())

# Microsoft Clarity project ID, for login-page analytics. Empty string = do not load Clarity. Microsoft Clarity 项目 ID：登录页统计用。空字符串 = 不加载 Clarity。
# Create a project at clarity.microsoft.com, then put its ID in env var MBOT_CLARITY_ID; never hardcode any project ID in the public repo. 在 clarity.microsoft.com 建项目后把 ID 填进环境变量 MBOT_CLARITY_ID；公开仓库里不硬编码任何项目 ID。
CLARITY_ID = os.environ.get("MBOT_CLARITY_ID", "")

# Matomo (self-hosted analytics) tracker base URL and site ID. Both must be
# set for the Matomo snippet to load; empty = do not load Matomo.
# Matomo（自建统计）追踪地址与站点 ID，两项都配了才加载统计代码；为空 = 不加载。
# Example: MBOT_MATOMO_URL=https://matomo.example.com/ MBOT_MATOMO_SITE_ID=1
# Never hardcode a tracker URL or site ID in the public repo. 公开仓库里不硬编码追踪地址与站点 ID。
_MATOMO_URL = os.environ.get("MBOT_MATOMO_URL", "").rstrip("/")
MATOMO_URL = (_MATOMO_URL + "/") if _MATOMO_URL else ""
MATOMO_SITE_ID = os.environ.get("MBOT_MATOMO_SITE_ID", "")

# Minilytics (self-hosted analytics on Cloudflare Workers) site ID for the
# panel (bot.136137.xyz). Empty string = do not load Minilytics.
# Minilytics（自建统计，Cloudflare Workers）面板站点 ID：为空 = 不加载。
# Put it in env var MBOT_MINILYTICS_SITE_ID; never hardcode any site ID in
# the public repo. 在环境变量 MBOT_MINILYTICS_SITE_ID 里填；公开仓库里不硬编码任何站点 ID。
MINILYTICS_SITE_ID = os.environ.get("MBOT_MINILYTICS_SITE_ID", "")

# Optional operator note shown next to the TextVerified link on the mailbox
# page. Empty string = show nothing. 邮箱页 TextVerified 链接旁的可选备注：
# 为空 = 不显示。Put it in env var MBOT_TEXTVERIFIED_NOTE.
TEXTVERIFIED_NOTE = os.environ.get("MBOT_TEXTVERIFIED_NOTE", "")

# Panel public URL (e.g. https://panel.example.com): used to build the Telegram one-click login link. 面板公网地址（如 https://panel.example.com）：Telegram 一键登录链接用它拼地址。
# When empty, build from the request's own Host (the reverse proxy must forward Host and X-Forwarded-Proto correctly, or the link may come out http or an internal address). 为空时用请求自身的 Host 拼（反代需正确透传 Host 与 X-Forwarded-Proto，否则链接可能是 http 或内网地址）。
PANEL_URL = os.environ.get("MBOT_PANEL_URL", "").rstrip("/")

# Login session lifetime (hours). 登录会话有效期（小时）。
SESSION_EXPIRE_HOURS = 12
# Session lifetime with "remember me" checked (days): server session and cookie are extended together. 勾选“记住我”时会话有效期（天）：服务端会话与 cookie 同时延长。
REMEMBER_ME_DAYS = 30
# Session cookie name. 会话 cookie 名。
SESSION_COOKIE = "mbot_session"

# Data directory: stores hosts.json (saved SSH hosts) and tasks.json (task records). 数据目录：存 hosts.json（已保存 SSH 主机）与 tasks.json（任务记录）。
# At deploy time point MBOT_WEB_DATA_DIR at the deploy path (e.g. /opt/rbot-clone/web/data). 部署时用 MBOT_WEB_DATA_DIR 指到部署路径（如 /opt/rbot-clone/web/data）。
DATA_DIR = os.path.expanduser(os.environ.get(
    "MBOT_WEB_DATA_DIR", "~/workspace/rbot-clone/web/data"))

# Project root (this package lives one level under it). 项目根目录
# （本包在它下一层）。
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Env file: all MBOT_* values live here (read by systemd via
# EnvironmentFile; a password change writes the new hash here, and it
# takes effect after a service restart). The deploy path is
# <install dir>/.rbot-clone.env; in development MBOT_WEB_ENV_FILE can
# point elsewhere. The unified txt config (M_bot_config.conf in the
# home dir) holds only the user-managed sections (oci / cloudflare /
# bark); it is loaded by mbot_config.bootstrap() above and does not
# replace this file.
# 环境变量文件：所有 MBOT_* 值都在这里（systemd 经 EnvironmentFile
# 读入；改密码时把新哈希写到这里，重启服务后生效）。部署路径是安装
# 目录下的 .rbot-clone.env；开发时可用 MBOT_WEB_ENV_FILE 指到别处。
# 统一配置文件（家目录下的 M_bot_config.conf）只放用户手动管的三节
# （oci / cloudflare / bark），由上面 mbot_config.bootstrap() 加载，
# 不取代这个文件。
ENV_FILE = os.environ.get(
    "MBOT_WEB_ENV_FILE", os.path.join(PROJECT_ROOT, ".rbot-clone.env"))


def _read_secret_from_env_file():
    """从 env 文件读 MBOT_WEB_SECRET 的非空值；没有/读不到返回 ""。

    env 文件里有值、但进程环境变量里没有时（比如不用 systemd 直接
    跑），用文件里的值——它是已持久化的稳定密钥。
    """
    try:
        with open(ENV_FILE, encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError:
        return ""
    for raw in lines:
        line = raw.strip()
        if not line.startswith("MBOT_WEB_SECRET="):
            continue
        value = line.split("=", 1)[1].strip().strip("\"'")
        if value:
            return value
    return ""


def _persist_session_secret(secret):
    """把 MBOT_WEB_SECRET 写进 env 文件（v2.43.3，启动时自动补齐）。

    只在未设时生成一次、以后复用：文件里已有非空值时返回 False（不
    覆盖）；只有空值行时替换它；没有该行时追加一行；文件不存在时不
    新建、返回 False（调用方回落到内存随机密钥 + 原警告）。写操作是
    原子的（先写临时文件再替换），写完权限 600。成功返回 True，失败
    返回 False（不抛异常、不影响面板启动）。
    """
    try:
        if not os.path.exists(ENV_FILE):
            return False
        with open(ENV_FILE, encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError:
        return False
    new_line = f"MBOT_WEB_SECRET={secret}\n"
    found = False
    output = []
    for line in lines:
        if line.startswith("MBOT_WEB_SECRET="):
            value = line.split("=", 1)[1].strip().strip("\"'")
            if value:
                return False
            if found:
                continue
            output.append(new_line)
            found = True
        else:
            output.append(line)
    if not found:
        output.append(new_line)
    parent = os.path.dirname(ENV_FILE)
    try:
        fd, tmp_path = tempfile.mkstemp(dir=parent or ".",
                                        prefix=".mbot-env-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.writelines(output)
            os.replace(tmp_path, ENV_FILE)
        except BaseException:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise
        os.chmod(ENV_FILE, 0o600)
    except OSError:
        return False
    return True


# Session key: read from an env var; when unset, fall back to the value
# already persisted in the env file, else generate a random one at
# startup and persist it (v2.43.3: generated once, reused afterwards,
# sessions survive restarts). When the env file is missing or not
# writable, fall back to an in-memory random key with a warning.
# 会话密钥：先读环境变量；没有时读 env 文件里已持久化的值；都没有时
# 启动时生成一个随机强密钥并写进 env 文件（v2.43.3：只生成一次、以
# 后复用，重启后会话不再失效）。env 文件不存在或写不进时回落到内存
# 随机密钥并警告。
SESSION_SECRET = os.environ.get("MBOT_WEB_SECRET", "")
if not SESSION_SECRET:
    SESSION_SECRET = _read_secret_from_env_file()
if not SESSION_SECRET:
    SESSION_SECRET = secrets.token_hex(32)
    if _persist_session_secret(SESSION_SECRET):
        warnings.warn(
            "未设置环境变量 MBOT_WEB_SECRET，已生成随机密钥并写入 env "
            "文件；本次重启前登录的会话会失效一次，之后重启不再失效。")
    else:
        warnings.warn(
            "未设置环境变量 MBOT_WEB_SECRET，会话密钥为随机值，"
            "重启面板后所有已登录会话失效。生产部署请固定该值。")

# Grabber-plan scheduler switch: set MBOT_ENABLE_PLAN_SCHEDULER=1 to start APScheduler when the panel starts (runs grabber plans from grabber_plans.json on schedule). 抢机计划调度器开关：设 MBOT_ENABLE_PLAN_SCHEDULER=1 才在面板启动时启动 APScheduler（按 grabber_plans.json 里的计划定时抢机）。
# Off by default (tests and deploys without scheduled grabbing are unaffected). 默认关闭（测试与不需要定时抢机的部署不受影响）。
ENABLE_PLAN_SCHEDULER = os.environ.get(
    "MBOT_ENABLE_PLAN_SCHEDULER", "") == "1"

# Default OCI profile (a profile name in the OCI config file). 默认 OCI profile（OCI 配置文件里的 profile 名）。
DEFAULT_PROFILE = "DEFAULT"
# Default region. 默认区域。
DEFAULT_REGION = "ap-singapore-1"
# Default compartment OCID (placeholder; the root compartment is the tenancy OCID). 默认 compartment OCID（占位符；根 compartment 即 tenancy OCID）。
DEFAULT_COMPARTMENT_ID = os.environ.get(
    "MBOT_COMPARTMENT_DEFAULT", "ocid1.tenancy.oc1..xxxxxxxx")

# Multi-account config: profile name -> {region, compartment_id}. 多账号配置：profile 名 -> {region, compartment_id}。
# Keep in sync with tgbot/config.py _build_profiles: register via env var MBOT_COMPARTMENT_<PROFILE> (value is the compartment OCID; the root compartment is the tenancy OCID); the region is read from that profile's region field in the config file, falling back to the legacy table (old accounts) or DEFAULT_REGION (new accounts). 与 tgbot/config.py 的 _build_profiles 保持同步：注册方式是环境变量 MBOT_COMPARTMENT_<PROFILE>（值是 compartment OCID，根 compartment 即 tenancy OCID）；region 从配置文件里该 profile 的 region 字段读，读不到时用回退表（旧账号）或 DEFAULT_REGION（新账号）。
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
    """从 env 文件读 MBOT_COMPARTMENT_*（持久化状态，各 worker 一致）。

    面板以多 worker 运行，各 worker 的 os.environ 是启动时的快照：
    删账号只改了 env 文件 + 当次 worker 的 os.environ，其余 worker
    的 os.environ 里还留着已删账号的 MBOT_COMPARTMENT_*，于是
    _build_profiles() 会把已删账号加回来，列表里删不掉。
    所以 compartment 一律以 env 文件为准；文件不存在/读不出时
    返回 None，调用方回落到 os.environ（开发环境）。
    返回 dict：profile 名 -> compartment OCID。
    """
    try:
        with open(ENV_FILE, encoding="utf-8") as handle:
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


def _rust_dispatch(op, payload, python_fn, extract):
    """batch46 纯判定双跑入口（rust_bridge.dispatch 薄封装）。"""
    try:
        import rust_bridge
    except Exception:  # noqa: BLE001 - 桥不可用回退 Python
        return python_fn()
    return rust_bridge.dispatch("batch46", op, payload, python_fn, extract)


def _redacted_profiles(profiles):
    """profiles 脱敏：只留 {name: {region}}，compartment_id 不跨界。

    形状不符（name 非字符串、cfg 非 dict、region 非字符串/None）
    返回 None，调用方只走 Python。
    """
    if not isinstance(profiles, dict):
        return None
    out = {}
    for name, cfg in profiles.items():
        if not isinstance(name, str) or not isinstance(cfg, dict):
            return None
        region = cfg.get("region")
        if region is not None and not isinstance(region, str):
            return None
        out[name] = {"region": region}
    return out


def effective_default_profile(profiles):
    """在已配置账号里挑默认账号：DEFAULT 在就用它；否则优先主区
    （ap-singapore-1）的账号；都没有时取名字排序第一的；一个没有
    时返回空串。

    2026-11-30 修：DEFAULT 删掉后不再留一个无凭据的死账号占位，
    默认账号要回落到真实存在的账号上。
    """
    def _py():
        if not profiles:
            return ""
        if "DEFAULT" in profiles:
            return "DEFAULT"
        home = sorted(name for name, cfg in profiles.items()
                      if cfg.get("region") == DEFAULT_REGION)
        if home:
            return home[0]
        return sorted(profiles)[0]

    # 纯判定双跑（batch46/effective_default_profile）：只传脱敏
    # profiles。守卫：形状不符（见 _redacted_profiles）只走 Python。
    redacted = _redacted_profiles(profiles)
    if redacted is not None:
        return _rust_dispatch("effective_default_profile",
                              {"profiles": redacted},
                              _py, lambda r: r["value"])
    return _py()


def _build_profiles():
    from oci.client import read_oci_config_profiles
    file_profiles = read_oci_config_profiles()
    # compartment 来源：优先读 env 文件（持久化，各 worker 一致）；
    # 文件不存在时回落到进程环境变量（开发环境）。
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
    # 再合成一个占位符账号（旧行为会让面板一直挂着一个点开就报
    # 错的死 DEFAULT，删了管理员账号也去不掉）。DEFAULT is only
    # listed when it has real credentials: a [DEFAULT] section in
    # the config file, or a real MBOT_COMPARTMENT_DEFAULT in env.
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
# （主区优先）。删账号后 reload_profiles() 会重新算。
DEFAULT_PROFILE = effective_default_profile(PROFILES)


def reload_profiles():
    """重新读取账号表（删除账号后让面板列表立即更新，不用重启）。

    从磁盘重读（oci_config + env 文件），各 worker 读到同一份
    状态；机器人是独立进程，仍需重启才生效。
    """
    global DEFAULT_PROFILE
    PROFILES.clear()
    PROFILES.update(_build_profiles())
    DEFAULT_PROFILE = effective_default_profile(PROFILES)

# Region display names (the frontend profile dropdown shows "name · region display name"; regions not listed here show the raw region code). Model: a region is just a display field each profile carries; switching account/region is switching profiles, there is no standalone region selector. 区域中文名（前端 profile 下拉显示“名字 · 区域中文名”用；未列出的区域显示原始区域代码）。模型：区域只是每个 profile 自带的一个显示字段，账号/区域切换就是切换 profile，没有独立的区域选择器。
REGION_LABELS = {
    "ap-singapore-1": "新加坡",
    "ap-seoul-1": "首尔",
    "us-sanjose-1": "圣何塞",
    "us-chicago-1": "芝加哥",
}

# System image OCID for instance creation (looked up by architecture; after the create form's architecture dropdown is chosen, the backend resolves the real image OCID from this table and passes it to the OCI CLI). 创建实例用的系统镜像 OCID（按架构查表；创建表单下拉选架构后，后端按这张表解析成真实镜像 OCID 再传给 OCI CLI）。
# At deploy time fill the real values via env vars MBOT_IMAGE_AARCH64 / MBOT_IMAGE_X86_64. 部署时用环境变量 MBOT_IMAGE_AARCH64 / MBOT_IMAGE_X86_64 填真实值。
# How to find the real image OCID (replace <compartment> with your compartment OCID): 查真实镜像 OCID 的方法（替换 <compartment> 为你的 compartment OCID）：
#   oci compute image list --compartment-id <compartment> \
#     --operating-system "Canonical Ubuntu" --operating-system-version "24.04" \
#     --shape "VM.Standard.A1.Flex" --query 'data[].{id:id, name:"display-name"}'
IMAGE_IDS = {
    # ARM architecture (for A1.Flex): Canonical Ubuntu 24.04 aarch64 image OCID. ARM 架构（A1.Flex 用）：Canonical Ubuntu 24.04 aarch64 镜像 OCID。
    "aarch64": os.environ.get(
        "MBOT_IMAGE_AARCH64", "ocid1.image.oc1..xxxxxxxx"),
    # x86_64 architecture (for E2.1.Micro): Canonical Ubuntu 24.04 x86_64 image OCID. x86_64 架构（E2.1.Micro 用）：Canonical Ubuntu 24.04 x86_64 镜像 OCID。
    "x86_64": os.environ.get(
        "MBOT_IMAGE_X86_64", "ocid1.image.oc1..xxxxxxxx"),
}
# =====================================================

# Prepend the project root to sys.path so `import oci` resolves to this project's oci/ package (not a same-named OCI Python SDK that may be installed system-wide). 把项目根目录加到 sys.path 开头，保证 `import oci` 解析到本项目的 oci/ 包（而不是系统里可能装的 OCI Python SDK 同名包）。
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)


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


def get_region_label(region):
    """返回区域的中文名；未列出的区域返回原始区域代码。

    纯判定双跑（batch46/region_label）。守卫：非字符串只走
    Python（原实现对不可哈希抛错、规格原样返回）。
    """
    def _py():
        return REGION_LABELS.get(region, region)

    if isinstance(region, str):
        return _rust_dispatch("region_label", {"region": region},
                              _py, lambda r: r["value"])
    return _py()


def _needs_suffix_py(profiles, name):
    """_needs_profile_suffix 的纯判定（profiles 为已读入的表）。"""
    region = profiles[name].get("region")
    for other, cfg in profiles.items():
        if cfg.get("region") == region:
            return other != name
    return False


def _needs_profile_suffix(name):
    """同主区的已注册账号里，自己是不是第一个（按 PROFILES 顺序）。

    不是第一个时显示名要加“·profile”区分（与 tgbot/config.py 的
    同名函数保持一致）。

    纯判定双跑（batch46/profile_needs_suffix）：只传脱敏
    profiles。守卫：未知 name（原实现抛 ValueError、规格返
    False）、形状不符只走 Python。
    """
    def _py():
        region = get_profile_config(name)["region"]
        for other, cfg in PROFILES.items():
            if cfg.get("region") == region:
                return other != name
        return False

    redacted = _redacted_profiles(PROFILES)
    if redacted is not None and isinstance(name, str) and name in PROFILES:
        return _rust_dispatch(
            "profile_needs_suffix",
            {"profiles": redacted, "name": name},
            _py, lambda r: r["value"])
    return _py()


def profile_display_name(name, region_count=None):
    """账号（profile）的显示名：主区中文名；订阅了多个区域时后缀（N 个区）。

    与 tgbot/config.py 的同名函数保持一致（机器人切换菜单与面板
    下拉用同一套显示名；用户要求 2026-11-24：bot 改完的网页版也要
    相应调整）。region_count 为 None 或 <=1 时不加后缀。
    同主区有多个账号时，非第一个加“·profile”后缀区分（如“新加坡·sg1”）。

    纯判定双跑（batch46/profile_display_name）：只传脱敏
    profiles。守卫：未知 name、region_count 非 int/None 只走
    Python。
    """
    def _py():
        region = get_profile_config(name)["region"]
        label = REGION_LABELS.get(region, region)
        if _needs_suffix_py(PROFILES, name):
            label += f"·{name}"
        if region_count and region_count > 1:
            label += f"（{region_count} 个区）"
        return label

    redacted = _redacted_profiles(PROFILES)
    if (redacted is not None and isinstance(name, str)
            and name in PROFILES
            and (region_count is None
                 or (type(region_count) is int))):
        return _rust_dispatch(
            "profile_display_name",
            {"profiles": redacted, "name": name, "count": region_count},
            _py, lambda r: r["value"])
    return _py()
