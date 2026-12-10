#!/usr/bin/env python3
"""client_ops.py 的单元测试（mock subprocess.run，绝不真跑 systemctl /
git / pip / ufw / ssh）。

运行：python3 -m unittest tests.test_client_ops -v
"""

import os
import subprocess
import sys
import unittest
from unittest.mock import MagicMock, mock_open, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.dd_init import DD_SSH_PORT
from tgbot import client_ops
from tgbot.client_ops import (
    BOT_SERVICE,
    PINNED_COMMIT,
    PINNED_TAG,
    WEB_SERVICE,
    is_git_repo,
    restart_service,
    service_status,
    ufw_allow_port,
    upgrade_client,
    verify_pinned_head,
)


def _completed(returncode=0, stdout="", stderr=""):
    """造一个 subprocess.CompletedProcess 替身。"""
    result = MagicMock(spec=subprocess.CompletedProcess)
    result.returncode = returncode
    result.stdout = stdout
    result.stderr = stderr
    return result


class TestServiceStatus(unittest.TestCase):
    @patch.object(client_ops, "_run")
    def test_active(self, mock_run):
        mock_run.return_value = _completed(0, "active\n")
        self.assertEqual(service_status(WEB_SERVICE), "active")
        mock_run.assert_called_once_with(
            ["systemctl", "is-active", WEB_SERVICE],
            timeout=client_ops.SYSTEMCTL_TIMEOUT)

    @patch.object(client_ops, "_run")
    def test_inactive_and_failed(self, mock_run):
        # is-active returns a non-zero exit code for non-active services; that is normal. is-active 对非 active 服务返回非 0 退出码，这是正常情况。
        mock_run.return_value = _completed(3, "inactive\n")
        self.assertEqual(service_status(BOT_SERVICE), "inactive")
        mock_run.return_value = _completed(3, "failed\n")
        self.assertEqual(service_status(BOT_SERVICE), "failed")

    @patch.object(client_ops, "_run")
    def test_unknown_on_garbage_output(self, mock_run):
        mock_run.return_value = _completed(1, "", "System has not been booted with systemd")
        self.assertEqual(service_status(WEB_SERVICE), "unknown")

    @patch.object(client_ops, "_run")
    def test_unknown_on_os_error_and_timeout(self, mock_run):
        mock_run.side_effect = FileNotFoundError("no systemctl")
        self.assertEqual(service_status(WEB_SERVICE), "unknown")
        mock_run.side_effect = subprocess.TimeoutExpired("systemctl", 60)
        self.assertEqual(service_status(WEB_SERVICE), "unknown")

    def test_unknown_service_rejected(self):
        with self.assertRaises(ValueError):
            service_status("sshd")
        with self.assertRaises(ValueError):
            service_status("rbot-clone-web; rm -rf /")


class TestRestartService(unittest.TestCase):
    @patch.object(client_ops, "_run")
    def test_success(self, mock_run):
        mock_run.return_value = _completed(0, "")
        self.assertIsNone(restart_service(BOT_SERVICE))
        mock_run.assert_called_once_with(
            ["systemctl", "restart", "--no-block", BOT_SERVICE],
            timeout=client_ops.SYSTEMCTL_TIMEOUT)

    @patch.object(client_ops, "_run")
    def test_web_restart_blocks_without_no_block(self, mock_run):
        """面板服务不在机器人自己的 cgroup 里，照常等任务完成。"""
        mock_run.return_value = _completed(0, "")
        self.assertIsNone(restart_service(WEB_SERVICE))
        mock_run.assert_called_once_with(
            ["systemctl", "restart", WEB_SERVICE],
            timeout=client_ops.SYSTEMCTL_TIMEOUT)

    @patch.object(client_ops, "_run")
    def test_failure_raises_runtime_error(self, mock_run):
        mock_run.return_value = _completed(1, "", "Failed to restart: not found")
        with self.assertRaises(RuntimeError) as ctx:
            restart_service(WEB_SERVICE)
        self.assertIn("not found", str(ctx.exception))

    @patch.object(client_ops, "_run")
    def test_timeout_raises_runtime_error(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired("systemctl", 60)
        with self.assertRaises(RuntimeError):
            restart_service(WEB_SERVICE)

    @patch.object(client_ops, "_run")
    def test_os_error_raises_runtime_error(self, mock_run):
        mock_run.side_effect = FileNotFoundError("no systemctl")
        with self.assertRaises(RuntimeError):
            restart_service(WEB_SERVICE)

    def test_unknown_service_rejected(self):
        with self.assertRaises(ValueError):
            restart_service("nginx")


class TestIsGitRepo(unittest.TestCase):
    @patch.object(client_ops, "_run")
    def test_true(self, mock_run):
        mock_run.return_value = _completed(0, "true\n")
        self.assertTrue(is_git_repo("/opt/rbot-clone"))
        mock_run.assert_called_once_with(
            ["git", "-C", "/opt/rbot-clone", "rev-parse",
             "--is-inside-work-tree"],
            timeout=client_ops.GIT_TIMEOUT)

    @patch.object(client_ops, "_run")
    def test_false_on_nonzero_exit(self, mock_run):
        mock_run.return_value = _completed(128, "", "not a git repository")
        self.assertFalse(is_git_repo("/tmp"))

    @patch.object(client_ops, "_run")
    def test_false_on_os_error(self, mock_run):
        mock_run.side_effect = FileNotFoundError("no git")
        self.assertFalse(is_git_repo("/tmp"))


class TestVerifyPinnedHead(unittest.TestCase):
    """verify_pinned_head：HEAD 必须等于钉死 tag 的 commit，钉死的
    commit 非空时 tag 本身也必须指向它；任一不符抛 RuntimeError。"""

    @patch.object(client_ops, "_run")
    def test_match_returns_tag_commit(self, mock_run):
        mock_run.side_effect = [
            _completed(0, "abc123\n"),  # HEAD
            _completed(0, "abc123\n"),  # refs/tags/v2.28.0^{commit}
            # git tag -v（v2.29.0 A2）：未签名只告警、不失败。
            _completed(1, "", "error: no signature found"),
        ]
        self.assertEqual(
            verify_pinned_head("/opt/rbot-clone", pinned_tag="v2.28.0",
                               pinned_commit=""),
            "abc123")
        self.assertNotIn("pull", str(mock_run.call_args_list))

    @patch.object(client_ops, "_run")
    def test_head_mismatch_raises(self, mock_run):
        mock_run.side_effect = [
            _completed(0, "deadbee\n"),
            _completed(0, "abc123\n"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            verify_pinned_head("/opt/rbot-clone", pinned_tag="v2.28.0",
                               pinned_commit="")
        self.assertIn("升级拒绝", str(ctx.exception))

    @patch.object(client_ops, "_run")
    def test_pinned_commit_mismatch_raises(self, mock_run):
        # HEAD 与 tag 一致，但都不是钉死的 commit：tag 可能被移动，拒绝。
        mock_run.side_effect = [
            _completed(0, "abc123\n"),
            _completed(0, "abc123\n"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            verify_pinned_head("/opt/rbot-clone", pinned_tag="v2.28.0",
                               pinned_commit="feedface")
        self.assertIn("MBOT_PINNED_COMMIT", str(ctx.exception))

    @patch.object(client_ops, "_run")
    def test_pinned_commit_match_ok(self, mock_run):
        mock_run.side_effect = [
            _completed(0, "abc123\n"),
            _completed(0, "abc123\n"),
            # git tag -v（v2.29.0 A2）：签名校验通过，不告警。
            _completed(0, "gpg: Good signature\n"),
        ]
        self.assertEqual(
            verify_pinned_head("/opt/rbot-clone", pinned_tag="v2.28.0",
                               pinned_commit="abc123"),
            "abc123")

    @patch.object(client_ops, "_run")
    def test_unsigned_tag_warns_but_passes(self, mock_run):
        """v2.29.0 A2：tag 未签名时 `git tag -v` 失败只记 warning，
        不阻止升级（仓库尚未建立 GPG 签名基础设施）。"""
        mock_run.side_effect = [
            _completed(0, "abc123\n"),
            _completed(0, "abc123\n"),
            _completed(1, "", "error: no signature found"),
        ]
        with self.assertLogs("tgbot.client_ops", level="WARNING") as logs:
            result = verify_pinned_head(
                "/opt/rbot-clone", pinned_tag="v2.28.0", pinned_commit="")
        self.assertEqual(result, "abc123")
        self.assertTrue(any("GPG" in line for line in logs.output))
        tag_verify_cmd = mock_run.call_args_list[2][0][0]
        self.assertEqual(tag_verify_cmd,
                         ["git", "-C", "/opt/rbot-clone", "tag", "-v",
                          "v2.28.0"])

    @patch.object(client_ops, "_run")
    def test_tag_verify_unrunnable_warns_but_passes(self, mock_run):
        """L6（v2.29.1）：`git tag -v` 没跑起来（超时 / 无法执行 git）
        时也不能静默跳过：与未签名同等处理，记一条 warning，仍返回
        tag commit、不阻止升级。"""
        mock_run.side_effect = [
            _completed(0, "abc123\n"),
            _completed(0, "abc123\n"),
            OSError("git not found"),
        ]
        with self.assertLogs("tgbot.client_ops", level="WARNING") as logs:
            result = verify_pinned_head(
                "/opt/rbot-clone", pinned_tag="v2.28.0", pinned_commit="")
        self.assertEqual(result, "abc123")
        self.assertTrue(any("GPG" in line for line in logs.output))

    @patch.object(client_ops, "_run")
    def test_signed_tag_verifies_quietly(self, mock_run):
        """v2.29.0 A2：tag 签名校验通过时不告警，正常返回。"""
        mock_run.side_effect = [
            _completed(0, "abc123\n"),
            _completed(0, "abc123\n"),
            _completed(0, "gpg: Good signature\n"),
        ]
        with self.assertNoLogs("tgbot.client_ops", level="WARNING"):
            result = verify_pinned_head(
                "/opt/rbot-clone", pinned_tag="v2.28.0", pinned_commit="")
        self.assertEqual(result, "abc123")

    @patch.object(client_ops, "_run")
    def test_missing_tag_raises(self, mock_run):
        mock_run.side_effect = [
            _completed(0, "abc123\n"),
            _completed(1, "", "unknown revision"),
        ]
        with self.assertRaises(RuntimeError):
            verify_pinned_head("/opt/rbot-clone", pinned_tag="v2.28.0",
                               pinned_commit="")

    def test_default_pinned_tag_is_v2_43_11(self):
        # 默认钉死 v2.43.13（与 install.sh / scripts/deploy.sh 同值，
        # P0-1 挪锚）；COMMIT 仍填 v2.43.11 tag 的真实 commit（v2.43.13 tag
        # 推送后用 `git ls-remote` 查得填入）；环境变量 MBOT_PINNED_TAG 未设置时生效。
        self.assertEqual(PINNED_TAG, "v2.43.13")
        self.assertEqual(
            PINNED_COMMIT, "3786de280e7b3e890bb23d50194140f93a08c818")


class TestUpgradeClient(unittest.TestCase):
    # _run 调用顺序（成功流程）：仓库检查 -> fetch --tags -> 解析 tag
    # -> checkout tag -> 校验 HEAD -> 校验 tag -> git tag -v（尽力
    # 校验，v2.29.0 A2；未签名只告警）-> pip 先钉死自身（带哈希的
    # requirements-pip.lock，M1）-> pip 装依赖 lockfile。
    _SUCCESS_RUNS = [
        _completed(0, "true\n"),
        _completed(0, ""),
        _completed(0, "abc123\n"),
        _completed(0, ""),
        _completed(0, "abc123\n"),
        _completed(0, "abc123\n"),
        _completed(1, "", "error: no signature found"),
        _completed(0, "Successfully installed pip\n"),
        _completed(0, "Successfully installed x\n"),
    ]

    @patch("os.path.isfile", return_value=True)
    @patch.object(client_ops, "restart_service")
    @patch("builtins.open", new=mock_open(read_data="pip==26.3 --hash=sha256:00\n"))
    @patch.object(client_ops, "_run")
    def test_success_flow_order(self, mock_run, mock_restart, _mock_isfile):
        """成功流程：fetch tags -> checkout 钉死的 tag -> 校验 HEAD ->
        pip 先钉死自身（带哈希的 requirements-pip.lock，M1）-> pip
        --require-hashes 装依赖 lockfile -> 先重启面板再重启机器人。"""
        mock_run.side_effect = list(self._SUCCESS_RUNS)
        summary = upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                                 pinned_commit="")
        self.assertEqual(summary, "已升级到 v2.28.0")
        commands = [call[0][0] for call in mock_run.call_args_list]
        self.assertEqual(len(commands), 9)
        # 绝不 git pull：没有任何一条命令含 pull。
        self.assertFalse(any("pull" in cmd for cmd in commands),
                         "升级绝不能 git pull")
        self.assertEqual(commands[1],
                         ["git", "-C", "/opt/rbot-clone", "fetch",
                          "origin", "--tags"])
        self.assertEqual(commands[3],
                         ["git", "-C", "/opt/rbot-clone", "checkout",
                          "-q", "v2.28.0"])
        # git tag -v 尽力校验（v2.29.0 A2）：在 pip 之前、HEAD 校验之后。
        self.assertEqual(commands[6],
                         ["git", "-C", "/opt/rbot-clone", "tag", "-v",
                          "v2.28.0"])
        # M1：先钉死 pip 自身（带哈希的 requirements-pip.lock），
        # 再装依赖 lockfile；两步都走 --require-hashes。
        pin_cmd = commands[7]
        self.assertEqual(pin_cmd[:3], [sys.executable, "-m", "pip"])
        self.assertIn("--require-hashes", pin_cmd)
        self.assertIn("/opt/rbot-clone/requirements-pip.lock", pin_cmd)
        pip_cmd = commands[8]
        self.assertEqual(pip_cmd[:3], [sys.executable, "-m", "pip"])
        self.assertIn("--require-hashes", pip_cmd)
        self.assertIn("/opt/rbot-clone/requirements.lock", pip_cmd)
        self.assertNotIn("/opt/rbot-clone/requirements.txt", pip_cmd)
        # Restart order: panel first, then the bot. 重启顺序：先面板，后机器人。
        self.assertEqual([c[0][0] for c in mock_restart.call_args_list],
                         [WEB_SERVICE, BOT_SERVICE])

    @patch("os.path.isfile", return_value=True)
    @patch.object(client_ops, "restart_service")
    @patch("builtins.open", new=mock_open(read_data="pip==26.3 --hash=sha256:00\n"))
    @patch.object(client_ops, "_run")
    def test_pinned_commit_match_allows(self, mock_run, mock_restart,
                                        _mock_isfile):
        """钉死的 commit 与 tag 指向一致时放行。"""
        mock_run.side_effect = list(self._SUCCESS_RUNS)
        self.assertEqual(
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                           pinned_commit="abc123"),
            "已升级到 v2.28.0")
        mock_restart.assert_called()

    @patch.object(client_ops, "is_git_repo", return_value=False)
    @patch.object(client_ops, "_run")
    def test_not_a_git_repo(self, mock_run, _mock_is_repo):
        """不是 git 仓库时抛 ValueError，什么都不执行。"""
        with self.assertRaises(ValueError) as ctx:
            upgrade_client("/tmp/not-a-repo")
        self.assertIn("手动升级", str(ctx.exception))
        mock_run.assert_not_called()

    @patch.object(client_ops, "restart_service")
    @patch.object(client_ops, "_run")
    def test_tag_missing_refuses_before_checkout(self, mock_run,
                                                mock_restart):
        """钉死的 tag 在本地不存在（fetch 后仍解析不到）时拒绝升级，
        不 checkout、不装 pip、不重启。"""
        mock_run.side_effect = [
            _completed(0, "true\n"),
            _completed(0, ""),
            _completed(1, "", "unknown revision"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                           pinned_commit="")
        self.assertIn("升级拒绝", str(ctx.exception))
        commands = [call[0][0] for call in mock_run.call_args_list]
        self.assertEqual(len(commands), 3)
        self.assertFalse(any("checkout" in cmd for cmd in commands))
        self.assertFalse(any("pip" in cmd for cmd in commands))
        mock_restart.assert_not_called()

    @patch.object(client_ops, "restart_service")
    @patch.object(client_ops, "_run")
    def test_pinned_commit_mismatch_refuses(self, mock_run, mock_restart):
        """tag 指向的 commit 与钉死的 commit 不符（tag 可能被移动）时
        拒绝升级，不 checkout、不装 pip、不重启。"""
        mock_run.side_effect = [
            _completed(0, "true\n"),
            _completed(0, ""),
            _completed(0, "abc123\n"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                           pinned_commit="feedface")
        self.assertIn("MBOT_PINNED_COMMIT", str(ctx.exception))
        commands = [call[0][0] for call in mock_run.call_args_list]
        self.assertEqual(len(commands), 3)
        self.assertFalse(any("checkout" in cmd for cmd in commands))
        mock_restart.assert_not_called()

    @patch.object(client_ops, "restart_service")
    @patch.object(client_ops, "_run")
    def test_fetch_failure_aborts(self, mock_run, mock_restart):
        """git fetch --tags 失败时抛错，不继续 checkout 与 pip。"""
        mock_run.side_effect = [
            _completed(0, "true\n"),
            _completed(1, "", "fatal: unable to connect"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                           pinned_commit="")
        self.assertIn("git fetch --tags 失败", str(ctx.exception))
        mock_restart.assert_not_called()

    @patch.object(client_ops, "restart_service")
    @patch.object(client_ops, "_run")
    def test_checkout_failure_aborts(self, mock_run, mock_restart):
        """git checkout 钉死的 tag 失败时抛错，不继续 pip 与重启。"""
        mock_run.side_effect = [
            _completed(0, "true\n"),
            _completed(0, ""),
            _completed(0, "abc123\n"),
            _completed(1, "", "error: pathspec did not match"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                           pinned_commit="")
        self.assertIn("git checkout", str(ctx.exception))
        mock_restart.assert_not_called()

    @patch("os.path.isfile", return_value=True)
    @patch.object(client_ops, "restart_service")
    @patch.object(client_ops, "_run")
    def test_head_mismatch_after_checkout_refuses_before_pip(
            self, mock_run, mock_restart, _mock_isfile):
        """签出后 HEAD 与 tag 不一致时拒绝，不装 pip、不重启。"""
        mock_run.side_effect = [
            _completed(0, "true\n"),
            _completed(0, ""),
            _completed(0, "abc123\n"),
            _completed(0, ""),
            _completed(0, "deadbee\n"),  # HEAD != tag
            _completed(0, "abc123\n"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                           pinned_commit="")
        self.assertIn("升级拒绝", str(ctx.exception))
        commands = [call[0][0] for call in mock_run.call_args_list]
        self.assertFalse(any("pip" in cmd for cmd in commands))
        mock_restart.assert_not_called()

    @patch("os.path.isfile")
    @patch.object(client_ops, "restart_service")
    @patch("builtins.open", new=mock_open(read_data="pip==26.3 --hash=sha256:00\n"))
    @patch.object(client_ops, "_run")
    def test_missing_lockfile_refuses_before_pip(self, mock_run,
                                                 mock_restart,
                                                 mock_isfile):
        """缺 requirements.lock 时拒绝升级，不回落到无哈希的
        requirements.txt，不装 pip、不重启。"""
        # M1：pip lockfile 在、依赖 lockfile 缺失：拒绝点必须是后者
        # （pip lockfile 先被检查，通过后才轮到依赖 lockfile）。
        mock_isfile.side_effect = lambda p: p.endswith(
            "requirements-pip.lock")
        mock_run.side_effect = [
            _completed(0, "true\n"),
            _completed(0, ""),
            _completed(0, "abc123\n"),
            _completed(0, ""),
            _completed(0, "abc123\n"),
            _completed(0, "abc123\n"),
            _completed(1, "", "error: no signature found"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                           pinned_commit="")
        self.assertIn("requirements.lock", str(ctx.exception))
        self.assertNotIn("requirements-pip.lock", str(ctx.exception))
        commands = [call[0][0] for call in mock_run.call_args_list]
        self.assertFalse(any("pip" in cmd for cmd in commands))
        mock_restart.assert_not_called()

    @patch("os.path.isfile", return_value=False)
    @patch.object(client_ops, "restart_service")
    @patch.object(client_ops, "_run")
    def test_missing_pip_lockfile_refuses_before_pip(
            self, mock_run, mock_restart, _mock_isfile):
        """M1：缺 requirements-pip.lock 时拒绝升级，不回落到无哈希的
        pip 安装，不装依赖、不重启。"""
        mock_run.side_effect = [
            _completed(0, "true\n"),
            _completed(0, ""),
            _completed(0, "abc123\n"),
            _completed(0, ""),
            _completed(0, "abc123\n"),
            _completed(0, "abc123\n"),
            _completed(1, "", "error: no signature found"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                           pinned_commit="")
        self.assertIn("requirements-pip.lock", str(ctx.exception))
        commands = [call[0][0] for call in mock_run.call_args_list]
        self.assertFalse(any("pip" in cmd for cmd in commands))
        mock_restart.assert_not_called()

    @patch("os.path.isfile", return_value=True)
    @patch.object(client_ops, "restart_service")
    @patch("builtins.open", new=mock_open(read_data="pip==26.3 --hash=sha256:00\n"))
    @patch.object(client_ops, "_run")
    def test_pip_failure_aborts(self, mock_run, mock_restart, _mock_isfile):
        """pip 失败时抛错，不重启服务。"""
        runs = list(self._SUCCESS_RUNS)
        runs[8] = _completed(1, "", "ERROR: Could not install packages")
        mock_run.side_effect = runs
        with self.assertRaises(RuntimeError) as ctx:
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                           pinned_commit="")
        self.assertIn("pip install 失败", str(ctx.exception))
        mock_restart.assert_not_called()

    @patch("os.path.isfile", return_value=True)
    @patch.object(client_ops, "restart_service")
    @patch("builtins.open", new=mock_open(read_data="pip==26.3 --hash=sha256:00\n"))
    @patch.object(client_ops, "_run")
    def test_pip_pin_failure_aborts(self, mock_run, mock_restart,
                                    _mock_isfile):
        """M1：钉死 pip 自身失败时抛错，不装依赖、不重启服务。"""
        runs = list(self._SUCCESS_RUNS)
        runs[7] = _completed(1, "", "ERROR: hash mismatch")
        mock_run.side_effect = runs
        with self.assertRaises(RuntimeError) as ctx:
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.28.0",
                           pinned_commit="")
        self.assertIn("pip 钉死安装 失败", str(ctx.exception))
        mock_restart.assert_not_called()


class TestUfwAllowPort(unittest.TestCase):
    @patch.object(client_ops, "_run")
    def test_local(self, mock_run):
        mock_run.return_value = _completed(0, "Rule added\n")
        self.assertIsNone(ufw_allow_port(9527))
        mock_run.assert_called_once_with(
            ["ufw", "allow", "9527/tcp"], timeout=client_ops.UFW_TIMEOUT)

    @patch.object(client_ops, "_run")
    def test_remote_via_ssh(self, mock_run):
        mock_run.return_value = _completed(0, "Rule added\n")
        self.assertIsNone(ufw_allow_port(9527, host="203.0.113.10"))
        mock_run.assert_called_once_with(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
             "-p", str(DD_SSH_PORT), "root@203.0.113.10",
             "ufw", "allow", "9527/tcp"],
            timeout=client_ops.SSH_TIMEOUT)

    @patch.object(client_ops, "_run")
    def test_remote_custom_ssh(self, mock_run):
        mock_run.return_value = _completed(0, "")
        ufw_allow_port(9527, host="203.0.113.10", ssh_port=22,
                       ssh_user="admin")
        args = mock_run.call_args[0][0]
        self.assertIn("admin@203.0.113.10", args)
        self.assertIn("22", args)

    @patch.object(client_ops, "_run")
    def test_failure_raises(self, mock_run):
        mock_run.return_value = _completed(1, "", "ERROR: ufw not enabled")
        with self.assertRaises(RuntimeError) as ctx:
            ufw_allow_port(9527)
        self.assertIn("ufw not enabled", str(ctx.exception))

    def test_invalid_port_rejected(self):
        for bad in (0, 65536, -1, "abc", None):
            with self.assertRaises(ValueError, msg=bad):
                ufw_allow_port(bad)


if __name__ == "__main__":
    unittest.main()
