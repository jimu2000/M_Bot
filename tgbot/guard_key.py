#!/usr/bin/env python3
"""守护 SSH 密钥：每套安装本机独立生成，仓库不含任何私钥。

首次安装/启动时若 MBOT_GUARD_SSH_KEY 未配置或指向的文件不存在，
在本机生成一把独有的 ed25519 密钥对（私钥 600、目录 700、公钥 644）；
已存在的私钥绝不覆盖（并发/重跑都只复用）。生成失败只记日志并返回
未配置状态，绝不拖垮面板/机器人启动——看门狗状态会明确显示未配置。
"""

import logging
import os
import shutil
import subprocess
import tempfile
import threading

from tgbot import config as bot_config
from tgbot.client_ops import _subprocess_env

logger = logging.getLogger(__name__)
_LOCK = threading.Lock()


def default_guard_key_path():
    """未配置 MBOT_GUARD_SSH_KEY 时的本机默认路径（tgbot 数据目录下）。"""
    return os.path.join(bot_config.DATA_DIR, ".ssh", "mbot_guard")


def guard_key_configured():
    """守护密钥是否已配置且私钥文件存在。"""
    path = bot_config.GUARD_SSH_KEY
    return bool(path and os.path.isfile(path))


def guard_key_label(lang="zh"):
    """守护密钥配置状态一行文案（面板详情与机器人流量页共用）。"""
    if guard_key_configured():
        return ("Guard key: configured (generated locally for this install)"
                if lang == "en" else "守护密钥：已配置（本机独立生成）")
    return ("Guard key: not configured" if lang == "en"
            else "守护密钥：未配置")


def _tighten(path):
    """收紧目录 700 / 私钥 600 / 公钥 644；失败抛 OSError。"""
    parent = os.path.dirname(path)
    if parent:
        os.chmod(parent, 0o700)
    os.chmod(path, 0o600)
    if os.path.isfile(path + ".pub"):
        os.chmod(path + ".pub", 0o644)


def ensure_guard_ssh_key(path=None):
    """确保守护密钥存在，返回 (configured, generated, path)。

    path 不传时用 bot_config.GUARD_SSH_KEY，未配置则用默认路径并
    回填 bot_config.GUARD_SSH_KEY 与环境变量（本进程后续代码直接用）。
    已存在绝不覆盖：生成先落临时名，再用 os.link 原子占位，目标
    已被别人建好时 link 失败即复用现有的。
    """
    with _LOCK:
        target = os.path.expanduser(path or bot_config.GUARD_SSH_KEY
                                     or default_guard_key_path())
        if os.path.isfile(target):
            try:
                _tighten(target)
            except OSError as exc:
                logger.warning("守护密钥权限收紧失败：%s", exc)
            bot_config.GUARD_SSH_KEY = target
            os.environ.setdefault("MBOT_GUARD_SSH_KEY", target)
            return True, False, target
        ssh_keygen = shutil.which("ssh-keygen")
        if not ssh_keygen:
            logger.warning("守护密钥未生成：系统里没有 ssh-keygen")
            return False, False, target
        parent = os.path.dirname(target) or "."
        try:
            os.makedirs(parent, mode=0o700, exist_ok=True)
            os.chmod(parent, 0o700)
            fd, tmp_path = tempfile.mkstemp(dir=parent,
                                            prefix=".mbot-guard-")
            os.close(fd)
            os.unlink(tmp_path)
            try:
                proc = subprocess.run(
                    [ssh_keygen, "-t", "ed25519", "-N", "",
                     "-C", "mbot-guard", "-f", tmp_path],
                    capture_output=True, text=True, timeout=30,
                    env=_subprocess_env())
                if proc.returncode != 0:
                    logger.warning("守护密钥生成失败：%s",
                                   (proc.stderr or "").strip()[-200:])
                    return False, False, target
                try:
                    os.link(tmp_path, target)
                except FileExistsError:
                    # 并发已建好：绝不覆盖，复用现有的。
                    _tighten(target)
                    bot_config.GUARD_SSH_KEY = target
                    os.environ.setdefault("MBOT_GUARD_SSH_KEY", target)
                    return True, False, target
                if os.path.isfile(tmp_path + ".pub") \
                        and not os.path.exists(target + ".pub"):
                    try:
                        os.link(tmp_path + ".pub", target + ".pub")
                    except FileExistsError:
                        pass
            finally:
                for leftover in (tmp_path, tmp_path + ".pub"):
                    try:
                        os.unlink(leftover)
                    except OSError:
                        pass
            _tighten(target)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("守护密钥生成失败：%s", exc)
            return False, False, target
        bot_config.GUARD_SSH_KEY = target
        os.environ["MBOT_GUARD_SSH_KEY"] = target
        logger.info("守护密钥已在本机独立生成：%s（私钥 600，目录 700）",
                    target)
        return True, True, target
