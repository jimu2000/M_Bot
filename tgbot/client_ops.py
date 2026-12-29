#!/usr/bin/env python3
"""客户端本机操作：systemd 服务状态/重启、客户端升级、UFW 放行端口。

供 Telegram 机器人菜单项调用（客户端管理 / 重启机器人 / 升级客户端 /
开放云面板端口）。全部操作都在本机（机器人所在服务器）执行；UFW
放行支持 ssh 到另一台面板服务器执行。

安全说明（重要）：
  - 本模块只跑 systemctl / git / pip / ufw / ssh 这几个白名单命令，
    不拼接 shell 字符串（subprocess 列表参数，无 shell=True），
    服务名与端口都先校验再执行。
  - 重启机器人服务会杀掉当前进程：调用方必须先把“正在重启”消息
    发给用户，再调 restart_service。
  - 升级会重启面板与机器人：调用方必须先二次确认并提示约 1 分钟不可用。
  - 单元测试一律 mock subprocess.run，绝不真的执行 systemctl/git/pip。

用法示例：
    from tgbot.client_ops import service_status, restart_service
    service_status("rbot-clone-web")   # "active" / "inactive" / ...
    restart_service("rbot-clone-bot")  # 失败时抛 RuntimeError
"""

import logging
import os
import re
import subprocess
import sys

from oci.dd_init import DD_SSH_PORT, ssh_ports_to_try

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# The two systemd service names (the deployed systemd units carry exactly these names). 两个 systemd 服务名（部署时 systemd 单元就是这两个名字）。
WEB_SERVICE = "rbot-clone-web"
BOT_SERVICE = "rbot-clone-bot"
# Service list (order matches the Telegram client-management menu button indexes: 0 = panel, 1 = bot). 服务列表（顺序与 Telegram 客户端管理菜单的按钮下标一致：0=面板，1=机器人）。
SERVICES = (WEB_SERVICE, BOT_SERVICE)
# Cloud panel port (used for the UFW allow rule). 云面板端口（UFW 放行用）。
PANEL_PORT = 9527
# Project root directory (defaults to the repo root of this file; /opt/rbot-clone when deployed there; tests can override it with the path argument). 项目根目录（默认取本文件所在仓库的根目录；部署在 /opt/rbot-clone 时就是 /opt/rbot-clone；测试时可传 path 参数覆盖）。
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Timeout (seconds) per command. 各命令的超时（秒）。
SYSTEMCTL_TIMEOUT = 60
GIT_TIMEOUT = 120
PIP_TIMEOUT = 300
UFW_TIMEOUT = 30
SSH_TIMEOUT = 30
# Pinned release (same pin as install.sh / scripts/deploy.sh): the
# Telegram one-click upgrade only ever checks out this published tag
# (and, when set, this exact commit). Never `git pull` off the current
# branch: whatever branch / tag the checkout happens to be on, the
# upgrade source is always the pinned release. Env overrides exist so
# a deployment can pin a different release without editing code.
# 钉死版本（与 install.sh / scripts/deploy.sh 同值）：Telegram 一键
# 升级只签出这个已发布 tag（MBOT_PINNED_COMMIT 非空时还要是这个
# commit），绝不 git pull 跟当前分支。
# P0-1（见 install.sh）：MBOT_PINNED_TAG 已升到 v3.7（本次发版）；
# MBOT_PINNED_COMMIT 已填 v3.6 tag 的真实 commit（v3.6 tag 已推送，
# `git ls-remote` 查得并填入三处）。
PINNED_TAG = os.environ.get("MBOT_PINNED_TAG", "v3.7")
PINNED_COMMIT = os.environ.get("MBOT_PINNED_COMMIT", "f5082f17d94d25f7eb8c5240b5757947dd89e835")
# Pinned pip itself (M1, same pin as install.sh / scripts/deploy.sh):
# pip is hash-anchored in requirements-pip.lock (pip-compile emits no
# pip entry, so it cannot live in requirements.lock); upgrade_client
# installs pip from that file with --require-hashes BEFORE the
# dependency lockfile. Env override exists so a deployment can pin a
# different release without editing code; the version must match
# MBOT_PINNED_PIP in install.sh / scripts/deploy.sh and the version
# in requirements-pip.lock (tests enforce the three-way match).
# pip 自身钉死（M1，与 install.sh / scripts/deploy.sh 同值）：哈希钉在
# requirements-pip.lock 里，升级时先从该文件带哈希装 pip，再装依赖
# lockfile；版本必须与另两处及 lockfile 里的版本一致（测试强制三方一致）。
PINNED_PIP = os.environ.get("MBOT_PINNED_PIP", "26.3")
# SSH port and user for the UFW allow rule to the remote panel server. UFW 放行到远程面板服务器时的 SSH 端口与用户。端口不写死：默认就是公开版 DD 默认端口（DD_SSH_PORT，唯一事实来源见 oci/dd_init.py）；连不上时 ufw_allow_port 再按探测顺序回退。
SSH_PORT = DD_SSH_PORT
SSH_USER = "root"
# =====================================================

# Possible systemctl is-active outputs (anything outside the allowlist counts as unknown). systemctl is-active 可能返回的状态（白名单之外的输出一律当 unknown）。
def _rust_b(module, op, payload, python_fn, extract):
    """batch B 纯判定双跑入口（桥不可用时纯 Python，见 rust_bridge
    _WIRING batch B：守卫/纯度/差分依据逐 op 记录在那里）。"""
    try:
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch(module, op, payload, python_fn, extract)


_KNOWN_STATES = ("active", "inactive", "failed", "activating",
                 "deactivating", "reloading")


# Subprocess environment allowlist: child processes (systemctl / git /
# pip / ufw / ssh) only get these variables, never the full os.environ
# (which may hold tokens / passwords). 子进程环境变量白名单：只传这
# 几个，绝不全量继承 os.environ（里面可能有 Token / 密码）。
_SUBPROCESS_ENV_KEYS = ("PATH", "HOME", "LANG", "LC_ALL", "USER",
                        "LOGNAME", "TERM", "SSH_AUTH_SOCK")


def _subprocess_env():
    """拼子进程环境：白名单键 + 安全默认值（PATH/HOME 缺失时补）。"""
    env = {}
    for key in _SUBPROCESS_ENV_KEYS:
        value = os.environ.get(key)
        if value:
            env[key] = value
    env.setdefault("PATH",
                   "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:"
                   "/sbin:/bin")
    env.setdefault("HOME", os.path.expanduser("~"))
    env.setdefault("LANG", "C.UTF-8")
    return env


def _run(cmd, timeout):
    """跑一条命令，返回 CompletedProcess。

    找不到可执行文件时抛 FileNotFoundError（调用方按需处理）；
    超时抛 subprocess.TimeoutExpired。子进程只拿白名单环境变量，
    不继承全部 os.environ。
    """
    return subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout, env=_subprocess_env())


def _run_pip_install(args, label):
    """跑一条 pip install 命令（钉死 pip 自身 / 装 lockfile 依赖）。

    超时、无法执行、非 0 退出码时按 label 抛 RuntimeError（带 stderr
    摘要），调用方据此停下、不重启服务。
    """
    try:
        result = _run([sys.executable, "-m", "pip", "install", *args],
                      timeout=PIP_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{label} 超时（{PIP_TIMEOUT} 秒）") from exc
    except OSError as exc:
        raise RuntimeError(f"{label} 失败：无法执行 pip（{exc}）") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"{label} 失败：{detail[:300]}")
    return result


def service_status(service):
    """查一个 systemd 服务的状态。

    跑 `systemctl is-active <服务>`：返回 "active" / "inactive" /
    "failed" 等；systemctl 不存在、没 systemd 或输出无法识别时
    返回 "unknown"（不抛异常，调用方可以直接展示）。

    注意：is-active 对非 active 的服务返回非 0 退出码，这是正常情况，
    不能按“退出码非 0 = 出错”处理。
    """
    if service not in SERVICES:
        raise ValueError(f"未知的服务名：{service}（只允许 {SERVICES}）")
    try:
        result = _run(["systemctl", "is-active", service],
                      timeout=SYSTEMCTL_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    stdout = result.stdout or ""
    # batch108 service_status：服务名映射 web/bot，子进程仍 Python。
    mapped = {WEB_SERVICE: "web", BOT_SERVICE: "bot"}.get(service)
    if mapped is not None:
        return _rust_b(
            "batch108", "service_status",
            {"service": mapped,
             "outcome": {"returncode": result.returncode,
                        "stdout": stdout}},
            lambda: (stdout.strip()
                     if stdout.strip() in _KNOWN_STATES
                     else "unknown"),
            lambda r: r["state"])
    state = stdout.strip()
    return state if state in _KNOWN_STATES else "unknown"


def restart_service(service):
    """重启一个 systemd 服务（`systemctl restart <服务>`）。

    成功返回 None；失败抛 RuntimeError（带 stderr 摘要）。
    注意：重启 rbot-clone-bot 会杀掉当前机器人进程，调用方必须先
    把“正在重启”消息发给用户。

    机器人重启自身时必须加 --no-block：systemctl 是机器人进程的
    子进程，落在同一个 cgroup 里；不加时 systemd 停服务会把这个
    systemctl 子进程一起杀掉，它永远回不了 0，调用方就会误报
    “重启失败”（实际服务已经重启了）。--no-block 让 systemctl
    下发任务就立即返回 0，之后 systemd 再停服务、起新进程。
    面板服务不在机器人自己的 cgroup 里，不用加，照常等任务完成
    以便确认重启真的成功了。
    """
    if service not in SERVICES:
        raise ValueError(f"未知的服务名：{service}（只允许 {SERVICES}）")
    cmd = ["systemctl", "restart", service]
    if service == BOT_SERVICE:
        cmd = ["systemctl", "restart", "--no-block", service]
    try:
        result = _run(cmd, timeout=SYSTEMCTL_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"重启 {service} 超时（{SYSTEMCTL_TIMEOUT} 秒）") from exc
    except OSError as exc:
        raise RuntimeError(f"重启 {service} 失败：无法执行 systemctl（{exc}）") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"重启 {service} 失败：{detail[:300]}")
    return None


def is_git_repo(path=None):
    """指定目录（默认项目根目录）是否在 git 仓库里。

    跑 `git -C <目录> rev-parse --is-inside-work-tree`，输出 "true"
    且退出码 0 时返回 True；其余情况一律返回 False（不抛异常）。
    """
    path = path or PROJECT_ROOT
    try:
        result = _run(["git", "-C", path, "rev-parse",
                       "--is-inside-work-tree"], timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return False
    # batch108 is_git_repo：路径不跨桥，只传 returncode/stdout。
    return _rust_b(
        "batch108", "is_git_repo",
        {"path": "",
         "outcome": {"returncode": result.returncode,
                    "stdout": result.stdout or ""}},
        lambda: result.returncode == 0
        and result.stdout.strip() == "true",
        lambda r: r["value"])


def _git_rev_parse(path, *args):
    """跑 `git -C <目录> rev-parse <参数>`，成功返回 stdout（去空白），
    失败返回 None（不抛异常；调用方按校验失败处理）。"""
    try:
        result = _run(["git", "-C", path, "rev-parse", *args],
                      timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return (result.stdout or "").strip() or None


def verify_pinned_head(path=None, pinned_tag=None, pinned_commit=None):
    """校验签出的代码就是钉死的版本，返回该 tag 的 commit。

    HEAD 必须等于钉死 tag 的 commit；MBOT_PINNED_COMMIT 非空时 tag
    本身也必须指向它（tag 被移动到恶意 commit 上时拒绝）。任一不符
    抛 RuntimeError，调用方必须就此停下：不装依赖、不重启服务。
    另尽力跑一次 `git tag -v`（GPG 签名校验，v2.29.0 A2）：tag 未
    签名、或本地没有签名者公钥时只记 warning、不失败（与 install.sh
    同款；仓库尚未建立 GPG 签名基础设施，等用户打了签名 tag 并
    提供公钥后，再把这一项收紧为失败项）。
    """
    path = path or PROJECT_ROOT
    tag = pinned_tag or PINNED_TAG
    commit = pinned_commit if pinned_commit is not None else PINNED_COMMIT
    head = _git_rev_parse(path, "HEAD")
    tag_head = _git_rev_parse(
        path, "--verify", "-q", "refs/tags/%s^{commit}" % tag)
    if not head or not tag_head or head != tag_head:
        raise RuntimeError(
            f"升级拒绝：签出的代码不是钉死的已发布版本 {tag}"
            "（HEAD 与 tag 不一致），未安装任何依赖、未重启服务")
    if commit:
        if tag_head != commit or head != commit:
            raise RuntimeError(
                f"升级拒绝：钉死的 tag {tag} 指向的 commit 与"
                " MBOT_PINNED_COMMIT 不一致（tag 可能被移动），"
                "未安装任何依赖、未重启服务")
    # GPG tag 签名尽力校验（v2.29.0 A2）：只告警、不失败。
    try:
        tag_verify = _run(["git", "-C", path, "tag", "-v", tag],
                          timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        tag_verify = None
    if tag_verify is None:
        # L6：校验没跑起来（超时 / 无法执行 git）也不能静默跳过：与未
        # 签名同等处理，记一条 warning（仍不阻止升级）。
        logger.warning(
            "钉死的 tag %s 的 GPG 签名校验未能执行（git tag -v 超时"
            "或无法执行），只告警、不阻止升级", tag)
    elif tag_verify.returncode != 0:
        logger.warning(
            "钉死的 tag %s 未通过 GPG 签名校验（未签名或本地无签名者"
            "公钥），只告警、不阻止升级：%s",
            tag, (tag_verify.stderr or "").strip()[:200])
    return tag_head


def upgrade_client(path=None, pinned_tag=None, pinned_commit=None):
    """升级客户端：只签出钉死的已发布 tag + pip 装带哈希的 lockfile + 重启两个服务。

    步骤：
      1. 不是 git 仓库时抛 ValueError（调用方提示用户手动升级）；
      2. `git fetch origin --tags`（钉死的 tag 在本地不存在时先拉下来）；
      3. 解析钉死 tag 的 commit；MBOT_PINNED_COMMIT 非空时必须与它一致，
         否则拒绝升级（tag 可能被移动）；
      4. `git checkout -q <钉死的 tag>`（detach 到该 tag，绝不
         `git pull` 跟当前分支）；
      5. 校验 HEAD == tag commit（不符拒绝，不装依赖、不重启）；
      6. 用当前 Python 解释器先钉死 pip 自身
         `pip install --require-hashes -r requirements-pip.lock`
         （M1：带哈希，防篡改的 pip 下载换掉安装器本身），再
         `pip install --require-hashes -r requirements.lock`
         （保证装进机器人所在的 venv；lockfile 缺失时拒绝，不回落到
         无哈希的 requirements.txt）；
      7. 先重启面板服务，再重启机器人服务（重启机器人会杀掉当前进程，
         调用方必须在调用前把“开始升级”消息发给用户）。

    成功返回 f"已升级到 {tag}"；任一步失败抛 RuntimeError
    （已执行的步骤不回滚）。
    """
    path = path or PROJECT_ROOT
    tag = pinned_tag or PINNED_TAG
    commit = pinned_commit if pinned_commit is not None else PINNED_COMMIT
    if not is_git_repo(path):
        raise ValueError("当前目录不是 git 仓库，无法自动升级，请手动升级")
    try:
        fetch = _run(["git", "-C", path, "fetch", "origin", "--tags"],
                     timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"git fetch --tags 超时（{GIT_TIMEOUT} 秒）") from exc
    except OSError as exc:
        raise RuntimeError(f"git fetch --tags 失败：无法执行 git（{exc}）") from exc
    if fetch.returncode != 0:
        detail = (fetch.stderr or fetch.stdout or "").strip()
        raise RuntimeError(f"git fetch --tags 失败：{detail[:300]}")
    # Resolve the pinned tag before checking anything out: a missing
    # tag or a tag whose commit disagrees with the pinned commit
    # refuses the upgrade here, before any code changes. 先解析钉死
    # tag：tag 不存在、或其 commit 与钉死的 commit 不符时在这里拒绝，
    # 此时代码还没动。
    tag_head = _git_rev_parse(
        path, "--verify", "-q", "refs/tags/%s^{commit}" % tag)
    if not tag_head:
        raise RuntimeError(
            f"升级拒绝：钉死的已发布版本 {tag} 在本地不存在"
            "（git fetch --tags 后仍找不到），未安装任何依赖、未重启服务")
    if commit and tag_head != commit:
        raise RuntimeError(
            f"升级拒绝：钉死的 tag {tag} 指向的 commit 与"
            " MBOT_PINNED_COMMIT 不一致（tag 可能被移动），"
            "未安装任何依赖、未重启服务")
    try:
        checkout = _run(["git", "-C", path, "checkout", "-q", tag],
                        timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"git checkout 超时（{GIT_TIMEOUT} 秒）") from exc
    except OSError as exc:
        raise RuntimeError(f"git checkout 失败：无法执行 git（{exc}）") from exc
    if checkout.returncode != 0:
        detail = (checkout.stderr or checkout.stdout or "").strip()
        raise RuntimeError(f"git checkout {tag} 失败：{detail[:300]}")
    # The checkout takes effect only after HEAD is verified against
    # the pinned tag (and pinned commit when set). 签出后先校验 HEAD
    # 再继续：不符就停，不装依赖、不重启。
    verify_pinned_head(path, pinned_tag=tag, pinned_commit=commit)
    pip_lockfile = os.path.join(path, "requirements-pip.lock")
    if not os.path.isfile(pip_lockfile):
        raise RuntimeError(
            "升级拒绝：缺 requirements-pip.lock（带哈希的 pip 钉死文件），"
            "不回落到无哈希的 pip 安装，未重启服务")
    # L-2（v2.29.2）：升级前核对 pip 钉死版本（与 install.sh /
    # scripts/deploy.sh 的 grep 检查同款 Python 实现；lockfile 里
    # 的 pip 不是 PINNED_PIP 时拒绝，不装任何依赖、不重启服务）。
    try:
        with open(pip_lockfile, encoding="utf-8") as _pip_file:
            _pip_lock_text = _pip_file.read()
    except OSError as exc:
        raise RuntimeError(
            "升级拒绝：读不到 requirements-pip.lock，"
            "未安装任何依赖、未重启服务") from exc
    if not re.search(r"^pip==%s[ \t]" % re.escape(PINNED_PIP),
                     _pip_lock_text, re.MULTILINE):
        raise RuntimeError(
            "升级拒绝：requirements-pip.lock 里的 pip 版本不是钉死的 "
            f"{PINNED_PIP}，未安装任何依赖、未重启服务")
    lockfile = os.path.join(path, "requirements.lock")
    if not os.path.isfile(lockfile):
        raise RuntimeError(
            "升级拒绝：缺 requirements.lock（带哈希的依赖锁定文件），"
            "不回落到无哈希的 requirements.txt，未重启服务")
    # pip itself first, hash-anchored (M1): install pip from
    # requirements-pip.lock before the dependency lockfile, so a
    # tampered pip download cannot replace the installer itself.
    # pip 自身先钉死（带哈希的 requirements-pip.lock，M1），再装依赖
    # lockfile；被篡改的 pip 下载换不掉包安装器本身。
    _run_pip_install(["--require-hashes", "-r", pip_lockfile], "pip 钉死安装")
    _run_pip_install(["--require-hashes", "-r", lockfile], "pip install")
    # Restart the panel first, then the bot (restarting the bot kills the current process). 先重启面板，再重启机器人（重启机器人会杀掉当前进程）。
    restart_service(WEB_SERVICE)
    restart_service(BOT_SERVICE)
    return f"已升级到 {tag}"


def ufw_allow_port(port, host=None, ssh_port=SSH_PORT, ssh_user=SSH_USER):
    """UFW 放行一个 TCP 端口。

    host 为空时在本机执行 `ufw allow <端口>/tcp`（面板服务器就是本机
    的情况）；host 不为空时 ssh 到该主机执行（密钥登录，BatchMode，
    不交互问密码）。ssh 端口按探测顺序试：调用方给的端口（常是凭据里
    记的）→ 默认端口（DD_SSH_PORT）→ 22；只有连不上（ssh 超时或
    255）才换端口，ssh 连上后 ufw 本身报错直接抛，不换端口重试。

    成功返回 None；失败抛 RuntimeError。端口范围 1-65535，否则 ValueError。
    """
    try:
        port = int(port)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"端口必须是 1-65535 的整数，收到 {port!r}") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"端口必须在 1-65535 之间，收到 {port}")
    if host:
        try:
            ssh_port = int(ssh_port)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"SSH 端口必须是 1-65535 的整数，收到 {ssh_port!r}") from exc
        if not 1 <= ssh_port <= 65535:
            raise ValueError(f"SSH 端口必须在 1-65535 之间，收到 {ssh_port}")
        try_ports = list(ssh_ports_to_try(ssh_port))
        timeout = SSH_TIMEOUT
        last_error = None
        for try_port in try_ports:
            cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                   "-p", str(try_port), f"{ssh_user}@{host}",
                   "ufw", "allow", f"{port}/tcp"]
            try:
                result = _run(cmd, timeout=timeout)
            except subprocess.TimeoutExpired:
                last_error = RuntimeError(
                    f"UFW 放行 {port}/tcp 超时（{timeout} 秒）")
                logger.warning("SSH 连接 %s:%s 超时，尝试备用端口",
                               host, try_port)
                continue
            except OSError as exc:
                raise RuntimeError(
                    f"UFW 放行 {port}/tcp 失败：无法执行命令（{exc}）") from exc
            if result.returncode == 0:
                return None
            detail = (result.stderr or result.stdout or "").strip()
            if result.returncode == 255:
                # ssh 本身没连上（端口不对 / 主机不可达）：换下一个端口试。
                last_error = RuntimeError(
                    f"UFW 放行 {port}/tcp 失败：{detail[:300]}")
                logger.warning("SSH 连接 %s:%s 失败，尝试备用端口",
                               host, try_port)
                continue
            raise RuntimeError(f"UFW 放行 {port}/tcp 失败：{detail[:300]}")
        raise last_error
    cmd = ["ufw", "allow", f"{port}/tcp"]
    timeout = UFW_TIMEOUT
    try:
        result = _run(cmd, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"UFW 放行 {port}/tcp 超时（{timeout} 秒）") from exc
    except OSError as exc:
        raise RuntimeError(f"UFW 放行 {port}/tcp 失败：无法执行命令（{exc}）") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"UFW 放行 {port}/tcp 失败：{detail[:300]}")
    return None
