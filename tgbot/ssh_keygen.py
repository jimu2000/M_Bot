#!/usr/bin/env python3
"""SSH 密钥对生成与粘贴公钥校验（纯 helper，不 import Telegram）。

机器人开机表单“自动生成”用：调系统 ssh-keygen 生成一对 ed25519
密钥，公钥进表单/预设，私钥由调用方当文档发给用户一次、机器人
不保存。私钥绝不写进日志、预设或任何持久化文件。
"""

import os
import shutil
import subprocess
import tempfile

# ssh-keygen 生成密钥的超时（秒）：本地生成本应瞬间完成，超时只防
# 进程挂住。
_KEYGEN_TIMEOUT_SECONDS = 30


class SSHKeygenUnavailable(RuntimeError):
    """系统里没有 ssh-keygen，或生成失败，无法自动生成密钥。"""


def generate_keypair():
    """生成一对 ed25519 密钥，返回 (public_key, private_key)。

    subprocess 跑 ssh-keygen -t ed25519 -N "" -f <临时目录>/id_ed25519
    （不用 shell、加 timeout）；读出内容后删临时目录，私钥只经
    返回值交给调用方（由调用方发给用户一次），本模块绝不 log 私钥。
    系统没有 ssh-keygen 时抛 SSHKeygenUnavailable（带明文说明）。
    """
    ssh_keygen = shutil.which("ssh-keygen")
    if not ssh_keygen:
        raise SSHKeygenUnavailable(
            "系统里没有 ssh-keygen，无法自动生成密钥：请改用“粘贴公钥”"
            "或“机器人公钥”。")
    tmpdir = tempfile.mkdtemp(prefix="mbot-sshkeygen-")
    try:
        key_path = os.path.join(tmpdir, "id_ed25519")
        try:
            subprocess.run(
                [ssh_keygen, "-t", "ed25519", "-N", "", "-f", key_path],
                check=True, timeout=_KEYGEN_TIMEOUT_SECONDS,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        except subprocess.TimeoutExpired as exc:
            raise SSHKeygenUnavailable(
                "ssh-keygen 生成密钥超时，请重试或改用“粘贴公钥”。") from exc
        except subprocess.CalledProcessError as exc:
            raise SSHKeygenUnavailable(
                "ssh-keygen 生成密钥失败，请重试或改用“粘贴公钥”。") from exc
        with open(key_path, "r", encoding="utf-8") as fh:
            private_key = fh.read()
        with open(key_path + ".pub", "r", encoding="utf-8") as fh:
            public_key = fh.read().strip()
        return public_key, private_key
    finally:
        # 临时目录（含私钥文件）用完即删，不留磁盘痕迹。
        shutil.rmtree(tmpdir, ignore_errors=True)


def validate_pasted_key(text):
    """包装 oci.dd_init.validate_ssh_public_key：合法返回 (True, None)，
    非法返回 (False, 中文错误文案)。"""
    from oci.dd_init import validate_ssh_public_key  # noqa: PLC0415 - 避免循环导入
    try:
        validate_ssh_public_key(text)
    except ValueError as exc:
        return False, str(exc)
    return True, None
