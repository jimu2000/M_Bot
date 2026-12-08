#!/usr/bin/env python3
"""MBOT_WEB_SECRET 自动补齐测试（v2.43.3）。

覆盖点：
  - scripts/deploy.sh / install.sh 的 ensure_web_secret：env 文件里
    缺失时生成并持久化（64 位 hex，600 权限，其他行不动）；已有值
    时不动；只有空值行时替换；env 文件不存在时不新建、不报错。
  - web/config.py 启动时自动补齐：未设时生成并写进 env 文件；重启
    （第二次启动，systemd 已把 env 文件里的值读进环境变量）后会话
    密钥不变；已设时用环境变量的值、文件不动；env 文件不存在时回
    落到内存随机密钥、不新建文件。
  - 调用点：deploy.sh 的 cmd_install / cmd_upgrade 与 install.sh 的
    主安装流程 / nightly 自动升级都调了 ensure_web_secret。

注意：本文件测试用的密钥全是临时目录里现生成的抛弃值，不含任何
真实凭据；断言只比格式与相等性，不把值写进失败信息。
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DEPLOY_SH = os.path.join(ROOT, "scripts", "deploy.sh")
INSTALL_SH = os.path.join(ROOT, "install.sh")
CONFIG_PY = os.path.join(ROOT, "web", "config.py")

HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _extract_shell_function(text, name):
    """从 shell 脚本里抠出一个函数定义（到下一个顶层 ^} 为止）。"""
    start = text.index(name + "() {")
    end = text.index("\n}\n", start) + 3
    return text[start:end]


def _run_ensure(fn_text, env_file, stubs=""):
    """真跑 ensure_web_secret（ENV_FILE 指到临时文件），返回 (rc, out, err)。"""
    script = (stubs + fn_text
              + "\nENV_FILE=%s\nexport ENV_FILE\nensure_web_secret\n"
              % _shell_quote(env_file))
    proc = subprocess.run(["bash", "-c", script],
                          capture_output=True, text=True, timeout=30)
    return proc.returncode, proc.stdout, proc.stderr


def _shell_quote(path):
    return "'" + path.replace("'", "'\\''") + "'"


def _env_lines(path):
    with open(path, encoding="utf-8") as f:
        return f.read().splitlines()


def _secret_lines(path):
    return [line for line in _env_lines(path)
            if line.startswith("MBOT_WEB_SECRET=")]


class TestEnsureWebSecretShell(unittest.TestCase):
    """ensure_web_secret（deploy.sh / install.sh）真跑。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", self.tmp]))
        self.deploy_fn = _extract_shell_function(
            _read(DEPLOY_SH), "ensure_web_secret")
        self.install_fn = _extract_shell_function(
            _read(INSTALL_SH), "ensure_web_secret")
        # install.sh 版用到 warn/info/L，给桩。
        self.install_stubs = (
            "L() { printf '%s' \"$1\"; }\n"
            "warn() { echo \"WARN: $*\" >&2; }\n"
            "info() { echo \"INFO: $*\"; }\n")

    def _env_file(self, content):
        path = os.path.join(self.tmp, ".test.env")
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        os.chmod(path, 0o600)
        return path

    def test_deploy_appends_missing_key(self):
        path = self._env_file(
            "# comment\nMBOT_WEB_PASSWORD_HASH='x'\n")
        rc, _out, _err = _run_ensure(self.deploy_fn, path)
        self.assertEqual(rc, 0)
        lines = _secret_lines(path)
        self.assertEqual(len(lines), 1)
        value = lines[0].split("=", 1)[1]
        self.assertRegex(value, HEX64)
        self.assertIn("MBOT_WEB_PASSWORD_HASH='x'", _env_lines(path))
        self.assertIn("# comment", _env_lines(path))
        self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")

    def test_deploy_leaves_existing_key_alone(self):
        before = ("MBOT_WEB_SECRET=" + "a" * 64 + "\n"
                  "MBOT_WEB_PASSWORD_HASH='x'\n")
        path = self._env_file(before)
        rc, _out, _err = _run_ensure(self.deploy_fn, path)
        self.assertEqual(rc, 0)
        self.assertEqual(_read(path), before)

    def test_deploy_replaces_empty_value(self):
        path = self._env_file("MBOT_WEB_SECRET=\nMBOT_OTHER=1\n")
        rc, _out, _err = _run_ensure(self.deploy_fn, path)
        self.assertEqual(rc, 0)
        lines = _secret_lines(path)
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0].split("=", 1)[1], HEX64)
        self.assertIn("MBOT_OTHER=1", _env_lines(path))

    def test_install_appends_missing_key(self):
        path = self._env_file("MBOT_WEB_PASSWORD_HASH='x'\n")
        rc, _out, _err = _run_ensure(self.install_fn, path,
                                     stubs=self.install_stubs)
        self.assertEqual(rc, 0)
        lines = _secret_lines(path)
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0].split("=", 1)[1], HEX64)

    def test_install_leaves_existing_key_alone(self):
        before = "MBOT_WEB_SECRET=" + "b" * 64 + "\n"
        path = self._env_file(before)
        rc, _out, _err = _run_ensure(self.install_fn, path,
                                     stubs=self.install_stubs)
        self.assertEqual(rc, 0)
        self.assertEqual(_read(path), before)

    def test_missing_env_file_is_noop(self):
        path = os.path.join(self.tmp, "no-such.env")
        rc, _out, _err = _run_ensure(self.deploy_fn, path)
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(path))


class TestConfigSessionSecretPersist(unittest.TestCase):
    """web/config.py 启动时自动补齐：子进程模拟重启。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", self.tmp]))
        self.home = os.path.join(self.tmp, "home")
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.home)
        os.makedirs(self.data)
        self.env_file = os.path.join(self.tmp, ".rbot-clone.env")

    def _run_config(self, extra_env=None):
        """子进程 import web.config 并打印 SESSION_SECRET；返回 (secret, stderr)。"""
        env = dict(os.environ)
        env["HOME"] = self.home
        env["MBOT_WEB_ENV_FILE"] = self.env_file
        env["MBOT_WEB_DATA_DIR"] = self.data
        env["PYTHONPATH"] = ROOT
        env.pop("MBOT_WEB_SECRET", None)
        if extra_env:
            env.update(extra_env)
        proc = subprocess.run(
            [sys.executable, "-c",
             "import web.config; print(web.config.SESSION_SECRET)"],
            capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip(), proc.stderr

    def test_unset_secret_is_generated_and_persisted(self):
        with open(self.env_file, "w", encoding="utf-8") as f:
            f.write("MBOT_WEB_PASSWORD_HASH='x'\n")
        os.chmod(self.env_file, 0o600)
        secret, stderr = self._run_config()
        self.assertRegex(secret, HEX64)
        lines = _secret_lines(self.env_file)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].split("=", 1)[1] == secret,
                        "env 文件里的值应与本次启动用的密钥一致")
        self.assertEqual(oct(os.stat(self.env_file).st_mode & 0o777),
                         "0o600")
        self.assertIn("已生成随机密钥并写入 env 文件", stderr)

    def test_restart_keeps_same_secret(self):
        with open(self.env_file, "w", encoding="utf-8") as f:
            f.write("MBOT_WEB_PASSWORD_HASH='x'\n")
        first, _ = self._run_config()
        persisted = _secret_lines(self.env_file)[0].split("=", 1)[1]
        self.assertTrue(persisted == first, "第一次启动应把密钥写进文件")
        # 模拟重启：systemd 已把 env 文件里的值读进环境变量。
        second, _ = self._run_config(
            {"MBOT_WEB_SECRET": persisted})
        self.assertTrue(second == first, "重启后会话密钥必须不变")
        self.assertEqual(len(_secret_lines(self.env_file)), 1)

    def test_set_secret_is_used_and_file_untouched(self):
        with open(self.env_file, "w", encoding="utf-8") as f:
            f.write("MBOT_WEB_PASSWORD_HASH='x'\n")
        before = _read(self.env_file)
        given = "c" * 64
        secret, _ = self._run_config({"MBOT_WEB_SECRET": given})
        self.assertTrue(secret == given, "已设时用环境变量的值")
        self.assertEqual(_read(self.env_file), before)

    def test_missing_env_file_falls_back_to_random(self):
        self.assertFalse(os.path.exists(self.env_file))
        secret, stderr = self._run_config()
        self.assertRegex(secret, HEX64)
        self.assertFalse(os.path.exists(self.env_file),
                         "env 文件不存在时不新建")
        self.assertIn("会话密钥为随机值", stderr)

    def test_empty_value_line_is_replaced(self):
        with open(self.env_file, "w", encoding="utf-8") as f:
            f.write("MBOT_WEB_SECRET=\nMBOT_OTHER=1\n")
        secret, _ = self._run_config()
        self.assertRegex(secret, HEX64)
        lines = _secret_lines(self.env_file)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].split("=", 1)[1] == secret,
                        "空值行应被替换成生成的密钥")
        self.assertIn("MBOT_OTHER=1", _env_lines(self.env_file))


class TestEnsureCallSites(unittest.TestCase):
    """调用点：安装/部署流程都调了 ensure_web_secret。"""

    def test_deploy_sh_calls_ensure_in_install_and_upgrade(self):
        text = _read(DEPLOY_SH)
        self.assertIn("ensure_web_secret() {", text)
        install_body = text[text.index("cmd_install() {"):
                            text.index("cmd_upgrade() {")]
        self.assertIn("ensure_web_secret", install_body)
        upgrade_body = text[text.index("cmd_upgrade() {"):]
        self.assertIn("ensure_web_secret", upgrade_body)

    def test_install_sh_calls_ensure_in_main_and_update(self):
        text = _read(INSTALL_SH)
        self.assertIn("ensure_web_secret() {", text)
        self.assertIn("\n    write_env_file\n    # v2.43.3", text)
        self.assertIn("\n    ensure_web_secret\n", text)
        self.assertIn("\n            ensure_web_secret\n", text)

    def test_config_persist_helper_present(self):
        text = _read(CONFIG_PY)
        self.assertIn("def _persist_session_secret(", text)
        self.assertIn("def _read_secret_from_env_file(", text)
        self.assertIn("_persist_session_secret(SESSION_SECRET)", text)


if __name__ == "__main__":
    unittest.main()
