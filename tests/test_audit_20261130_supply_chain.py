#!/usr/bin/env python3
"""v2.30.0 审计修补（供应链组）：M1 / M2 / M3 / M5 / L1-L6 的回归测试。

只用编造的测试值（运行时拼接，绝不把像真凭据的字面量写进本文件，
否则仓库自扫描会拦住）。shell 函数用提取 + stub 的方式做功能验证，
不跑真实安装、不碰生产。
"""

import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# pip 26.3 官方 PyPI 哈希（2026-11-30 直接下载核对过；64 位 hex
# 字面量本身不会被脱敏扫描命中——扫描只认 37 位 CF Key / 32 位 Bark
# hex，且都需要词边界，64 位串里没有内部边界）。
PIP_WHEEL_SHA256 = ("f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a79"
                    "7777940fad13")
PIP_SDIST_SHA256 = ("6c36ae7da8695be67e3cd9f7d87919667ced53f57ce2ede75d89"
                    "b5912ed2bc4c")

# 编造的凭据夹具（运行时拼接，文件里没有整串字面量）。
_TG_SUFFIX = "Ab3dEfGhIjKlMnOpQrStUvWxYz012345678"  # 35 位
_TG_TOKEN = "123456" + "789:" + _TG_SUFFIX
_CF_KEY = "0123456789abcdef" * 2 + "01234"  # 37 位 hex
_BARK_DEVICE_KEY = "Qa2vXy7Z" + "t9Kp3Lm5Qr8S" + "4w"  # 22 位
_BARK_HEX32 = "0123456789abcdef" * 2  # 32 位 hex


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _extract_fn(text, name):
    """提取 bash 函数体（从 `name() {` 到下一个行首 `}`）。"""
    start = text.index(f"{name}() {{")
    end = text.index("\n}\n", start)
    return text[start:end + 3]


def _py_fn_slice(text, name):
    """切出 Python 顶层函数体（到下一个顶层 def/class 或 __main__ 为止）。"""
    start = text.index(f"def {name}(")
    tail = text[start:]
    end = len(tail)
    for marker in ("\n\ndef ", "\n\nclass ", '\nif __name__ =='):
        pos = tail.find(marker)
        if pos != -1:
            end = min(end, pos)
    return tail[:end]


def _completed(returncode=0, stdout="", stderr=""):
    """造一个 subprocess.CompletedProcess 替身（client_ops mock 用）。"""
    result = MagicMock(spec=subprocess.CompletedProcess)
    result.returncode = returncode
    result.stdout = stdout
    result.stderr = stderr
    return result


def _run_bash(script, env=None, timeout=30):
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    return subprocess.run(["bash", "-c", script], capture_output=True,
                          text=True, timeout=timeout, env=full_env)


class TestM1PipPinnedWithHash(unittest.TestCase):
    """M1：pip 自身哈希钉死，四条升级路径先装钉死版 pip 再装 lockfile。"""

    def test_pip_lockfile_has_pip_with_both_hashes(self):
        lock = _read("requirements-pip.lock")
        self.assertIn("pip==26.3", lock)
        hashes = re.findall(r"--hash=sha256:([0-9a-f]{64})", lock)
        self.assertEqual(len(hashes), 2)
        self.assertIn(PIP_WHEEL_SHA256, hashes)
        self.assertIn(PIP_SDIST_SHA256, hashes)

    def test_pip_version_matches_in_all_three_scripts(self):
        install = _read("install.sh")
        deploy = _read("scripts/deploy.sh")
        client_ops = _read("tgbot/client_ops.py")
        lock = _read("requirements-pip.lock")
        self.assertEqual(
            re.search(r'MBOT_PINNED_PIP="([^"]+)"', install).group(1),
            "26.3")
        self.assertEqual(
            re.search(r'MBOT_PINNED_PIP="([^"]+)"', deploy).group(1),
            "26.3")
        self.assertEqual(
            re.search(r'PINNED_PIP = os\.environ\.get\("MBOT_PINNED_PIP", '
                      r'"([^"]+)"\)', client_ops).group(1),
            "26.3")
        self.assertIn("pip==26.3", lock)

    def test_install_sh_pip_lock_before_dep_lock(self):
        text = _read("install.sh")
        pip_line = ('install --quiet --require-hashes -r '
                    '"$INSTALL_DIR/requirements-pip.lock"')
        dep_line = ('install --quiet --require-hashes -r '
                    '"$INSTALL_DIR/requirements.lock"')
        for fn_name in ("setup_venv", "cmd_auto_upgrade", "cmd_upgrade"):
            fn = _extract_fn(text, fn_name)
            self.assertIn(pip_line, fn, fn_name)
            self.assertIn(dep_line, fn, fn_name)
            self.assertLess(fn.index(pip_line), fn.index(dep_line),
                            f"{fn_name}：必须先装 pip 再装依赖")
        # 不再有无哈希的 pip==... 安装。
        self.assertNotIn('"pip==$MBOT_PINNED_PIP"', text)

    def test_install_code_requires_pip_lockfile(self):
        fn = _extract_fn(_read("install.sh"), "install_code")
        self.assertIn("requirements-pip.lock", fn)
        self.assertIn("requirements.lock", fn)

    def test_deploy_sh_pip_lock_before_dep_lock(self):
        text = _read("scripts/deploy.sh")
        for fn_name in ("cmd_install", "cmd_upgrade"):
            fn = _extract_fn(text, fn_name)
            self.assertIn("requirements-pip.lock", fn, fn_name)
        upgrade_fn = _extract_fn(text, "cmd_upgrade")
        pip_line = ('install --require-hashes -r '
                    '"$INSTALL_DIR/requirements-pip.lock"')
        dep_line = ('install --require-hashes -r '
                    '"$INSTALL_DIR/requirements.lock"')
        self.assertLess(upgrade_fn.index(pip_line),
                        upgrade_fn.index(dep_line),
                        "cmd_upgrade：必须先装 pip 再装依赖")
        # 升级同步新版 pip lockfile：备份 / 移动 / 回滚列表里都有它。
        # v2.29.2（M-1）：cmd_rollback 改为复用 restore_backup()，条目
        # 列表只在 restore_backup 里维护一处；cmd_upgrade 与
        # restore_backup 里仍须有它，cmd_rollback 里须调 restore_backup。
        self.assertIn("requirements-pip.lock",
                      _extract_fn(text, "cmd_upgrade"), "cmd_upgrade")
        self.assertIn("requirements-pip.lock",
                      _extract_fn(text, "restore_backup"), "restore_backup")
        self.assertIn("restore_backup",
                      _extract_fn(text, "cmd_rollback"), "cmd_rollback")
        self.assertNotIn('"pip==$MBOT_PINNED_PIP"', text)

    def test_client_ops_pins_pip_first(self):
        text = _read("tgbot/client_ops.py")
        self.assertIn('PINNED_PIP = os.environ.get("MBOT_PINNED_PIP", "26.3")',
                      text)
        fn = _py_fn_slice(text, "upgrade_client")
        pip_call = fn.index("requirements-pip.lock")
        dep_call = fn.index('"--require-hashes", "-r", lockfile')
        self.assertLess(pip_call, dep_call,
                        "upgrade_client：必须先钉死 pip 再装依赖")
        self.assertIn('_run_pip_install(["--require-hashes", "-r", '
                      'pip_lockfile]', fn)

    def test_pip_lockfile_installs_in_clean_venv(self):
        """端到端：干净 venv 里 --require-hashes 装 pip lockfile，
        装出来就是 26.3。PyPI 不可达时跳过（不是代码问题）。"""
        with tempfile.TemporaryDirectory() as tmp:
            venv = os.path.join(tmp, "venv")
            r = subprocess.run([sys.executable, "-m", "venv", venv],
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            pip = os.path.join(venv, "bin", "pip")
            r = subprocess.run(
                [pip, "install", "--require-hashes", "-r",
                 os.path.join(ROOT, "requirements-pip.lock")],
                capture_output=True, text=True, timeout=180)
            if r.returncode != 0 and (
                    "Could not fetch URL" in r.stderr
                    or "Name or service not known" in r.stderr
                    or "Temporary failure" in r.stderr
                    or "Connection" in r.stderr):
                self.skipTest(f"PyPI 不可达，跳过端到端安装：{r.stderr[:200]}")
            self.assertEqual(r.returncode, 0, r.stderr)
            out = subprocess.run([pip, "--version"], capture_output=True,
                                 text=True, timeout=30).stdout
            self.assertIn("pip 26.3", out)


class TestM2RenewScriptReverifiesLego(unittest.TestCase):
    """M2：续期脚本先重验 lego 二进制哈希，不符跳过、不执行。"""

    def _generate(self, tmp, lego_bin, sha_file, lego_dir):
        fn = _extract_fn(_read("install.sh"), "write_renew_script")
        harness = (
            'L() { printf "%s" "$1"; }\n'
            'ok() { echo "OK: $*"; }\n'
            'die() { echo "DIE: $*" >&2; exit 1; }\n'
            f'LEGO_DIR="{lego_dir}"\n'
            f'RENEW_SCRIPT="{tmp}/renew.sh"\n'
            f'LEGO_BIN="{lego_bin}"\n'
            f'LEGO_SHA_FILE="{sha_file}"\n'
            + fn +
            '\nwrite_renew_script run --domains 203.0.113.10\n'
        )
        result = _run_bash(harness)
        self.assertEqual(result.returncode, 0, result.stderr)
        return os.path.join(tmp, "renew.sh")

    def _fake_lego(self, tmp):
        path = os.path.join(tmp, "lego")
        with open(path, "w", encoding="utf-8") as f:
            f.write('#!/bin/sh\necho "LEGO RAN: $@"\n')
        os.chmod(path, 0o755)
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        return path, digest

    def test_template_contains_hash_check_before_exec(self):
        fn = _extract_fn(_read("install.sh"), "write_renew_script")
        self.assertIn("LEGO_SHA_FILE", fn)
        self.assertIn("sha256sum", fn)
        self.assertLess(fn.index("sha256sum"),
                        fn.index("exec $LEGO_BIN run"),
                        "哈希校验必须在 exec lego 之前")
        self.assertIn("exit 1", fn)

    def test_runs_when_hash_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            lego_bin, digest = self._fake_lego(tmp)
            sha_file = os.path.join(tmp, "lego.sha256")
            with open(sha_file, "w", encoding="utf-8") as f:
                f.write(digest)
            script = self._generate(tmp, lego_bin, sha_file,
                                    os.path.join(tmp, "lego-dir"))
            result = _run_bash(f"bash {script}")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("LEGO RAN", result.stdout)

    def test_skips_on_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            lego_bin, _digest = self._fake_lego(tmp)
            sha_file = os.path.join(tmp, "lego.sha256")
            with open(sha_file, "w", encoding="utf-8") as f:
                f.write("0" * 64)
            script = self._generate(tmp, lego_bin, sha_file,
                                    os.path.join(tmp, "lego-dir"))
            result = _run_bash(f"bash {script}")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("LEGO RAN", result.stdout + result.stderr)
            self.assertIn("WARNING", result.stdout + result.stderr)

    def test_skips_when_record_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            lego_bin, _digest = self._fake_lego(tmp)
            script = self._generate(tmp, lego_bin,
                                    os.path.join(tmp, "no-such.sha256"),
                                    os.path.join(tmp, "lego-dir"))
            result = _run_bash(f"bash {script}")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("LEGO RAN", result.stdout + result.stderr)


class TestM3NginxAutoUpdate(unittest.TestCase):
    """M3：nginx 自动升级有回滚、健康检查、备份清理、去 epoch 比较。"""

    def setUp(self):
        self.text = _read("scripts/nginx-auto-update.sh")

    def test_bash_syntax_ok(self):
        result = subprocess.run(["bash", "-n", os.path.join(
            ROOT, "scripts", "nginx-auto-update.sh")],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_strip_version_strips_epoch(self):
        fn = _extract_fn(self.text, "strip_version")
        cases = (("1:1.29.1-1", "1.29.1"),
                 ("1.27.4-1~trixie", "1.27.4"),
                 ("1.29.1", "1.29.1"),
                 ("2:1.26.3-2", "1.26.3"),
                 ("1.25.5-1~bookworm", "1.25.5"))
        for raw, want in cases:
            result = subprocess.run(
                ["bash", "-c", fn + '\nstrip_version "$1"\n', "_", raw],
                capture_output=True, text=True, timeout=30)
            self.assertEqual(result.stdout.strip(), want, raw)

    def test_upgrade_block_rolls_back_on_every_failure(self):
        for stage in ("安装新版", "配置校验 nginx -t", "重启",
                      "重启后健康检查"):
            self.assertIn(f'rollback_nginx "{stage}"', self.text, stage)
        self.assertIn("rollback_nginx() {", self.text)
        self.assertIn("nginx_healthy", self.text)
        self.assertIn("prune_backups", self.text)
        self.assertIn("BACKUP_KEEP=5", self.text)
        # 旧的裸跑三连已不存在（set -e 下直接退出、无回滚）。
        self.assertNotIn("  nginx -t >> \"$LOG\" 2>&1\n"
                         "  systemctl restart nginx >> \"$LOG\" 2>&1",
                         self.text)

    def test_success_line_states_coraza_status(self):
        # Gemini 批 5（低）：成功行里明确写清 Coraza 状态，不只靠中途一条
        # WARNING（成功行是运维最后看的一行）。只改日志，不改升级逻辑。
        self.assertIn("CORAZA_NOTE=", self.text)
        self.assertIn("CORAZA_NOTE=\"已同步升级\"", self.text)
        self.assertIn("upgraded to ${CANDIDATE_VER} (Coraza: ${CORAZA_NOTE})",
                      self.text)
        # 批 5（v2.29.2）改了 WARNING 措辞：现在明确区分“模块未装、
        # 允许只升 nginx”与“模块已装、跳过升级”，并点名缺了哪个包；
        # 旧的“源里没有 libnginx-mod-http-coraza”一句已不再逐字出现。
        self.assertIn("WARNING: Coraza 模块未装，允许只升级 nginx", self.text)
        self.assertIn("源里没有候选包：", self.text)

    def test_nginx_healthy_probes_ports(self):
        fn = _extract_fn(self.text, "nginx_healthy")
        harness = ('curl() { printf "%s" "$CURL_CODE"; }\n' + fn +
                   "\nnginx_healthy\n")
        ok = _run_bash(harness, env={"CURL_CODE": "200"})
        self.assertEqual(ok.returncode, 0)
        down = _run_bash(harness, env={"CURL_CODE": "000"})
        self.assertNotEqual(down.returncode, 0)

    def test_rollback_restores_backup_and_restarts(self):
        fn = _extract_fn(self.text, "rollback_nginx")
        with tempfile.TemporaryDirectory() as tmp:
            backup = os.path.join(tmp, "nginx.bak.2026-11-30_000000")
            os.mkdir(backup)
            log = os.path.join(tmp, "test.log")
            calls = os.path.join(tmp, "calls.txt")
            harness = (
                f'LOG="{log}"\nBACKUP_DIR="{backup}"\nCALLS="{calls}"\n'
                'rm() { echo "rm $*" >> "$CALLS"; }\n'
                'cp() { echo "cp $*" >> "$CALLS"; }\n'
                'systemctl() { echo "systemctl $*" >> "$CALLS"; }\n'
                + fn + '\nrollback_nginx "nginx -t"\n'
            )
            result = _run_bash(harness)
            self.assertEqual(result.returncode, 0, result.stderr)
            with open(calls, encoding="utf-8") as f:
                calls_text = f.read()
            self.assertIn("rm -rf /etc/nginx", calls_text)
            self.assertIn(f"cp -a {backup} /etc/nginx", calls_text)
            self.assertIn("systemctl restart nginx", calls_text)
            with open(log, encoding="utf-8") as f:
                log_text = f.read()
            self.assertIn("nginx -t", log_text)
            self.assertIn("回滚", log_text)

    def test_rollback_without_backup_reports_and_fails(self):
        fn = _extract_fn(self.text, "rollback_nginx")
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "test.log")
            harness = (
                f'LOG="{log}"\nBACKUP_DIR="{tmp}/no-such-backup"\n'
                'rm() { echo "rm $*" >> /dev/null; }\n'
                'cp() { echo "cp $*" >> /dev/null; }\n'
                'systemctl() { echo "systemctl $*" >> /dev/null; }\n'
                + fn + '\nrollback_nginx "重启"\n'
            )
            result = _run_bash(harness)
            self.assertNotEqual(result.returncode, 0)
            with open(log, encoding="utf-8") as f:
                self.assertIn("无可用备份", f.read())


class TestM5PinnedTagCommit(unittest.TestCase):
    """M5/H-01：钉死 tag/commit 三处一致；GPG 只 warn 不阻止（预期内，
    待用户定）；TAG 为 v2.43.15，COMMIT 已填 v2.43.15 tag 的真实 commit
    （v2.43.14 tag 推送后用 `git ls-remote` 查得并填入三处）。"""

    def _pins(self, text):
        tag = re.search(r'MBOT_PINNED_TAG="\$\{MBOT_PINNED_TAG:-([^}]+)\}"',
                        text)
        commit = re.search(
            r'MBOT_PINNED_COMMIT="\$\{MBOT_PINNED_COMMIT:-([^}]*)\}"', text)
        return tag.group(1), commit.group(1)

    def test_tag_and_commit_consistent_across_three_files(self):
        install_tag, install_commit = self._pins(_read("install.sh"))
        deploy_tag, deploy_commit = self._pins(
            _read("scripts/deploy.sh"))
        client_ops = _read("tgbot/client_ops.py")
        py_tag = re.search(
            r'PINNED_TAG = os\.environ\.get\("MBOT_PINNED_TAG", "([^"]+)"\)',
            client_ops).group(1)
        py_commit = re.search(
            r'"MBOT_PINNED_COMMIT", "([^"]*)"',
            client_ops).group(1)
        self.assertEqual((install_tag, deploy_tag, py_tag),
                         ("v2.43.18", "v2.43.18", "v2.43.18"))
        # P0-1（v2.43.14）：COMMIT 已填 v2.43.15 tag 的真实 commit，
        # 三处一致（旧版 commit 绝不能填回来，否则新 tag
        # 永远校验失败）。
        self.assertEqual((install_commit, deploy_commit, py_commit),
                         ("5549355559e3756b18bf65240216e4b5fa5dacc6",) * 3)

    def test_pinned_tag_matches_version(self):
        # P0-1：钉死 tag 必须等于 VERSION（发版时一起动；锚点漂移即
        # 测试失败，不再出现“新装装回 13 个版本前的旧代码”）。
        version = _read("VERSION").strip()
        install_tag, _ = self._pins(_read("install.sh"))
        deploy_tag, _ = self._pins(_read("scripts/deploy.sh"))
        py_tag = re.search(
            r'PINNED_TAG = os\.environ\.get\("MBOT_PINNED_TAG", "([^"]+)"\)',
            _read("tgbot/client_ops.py")).group(1)
        self.assertEqual(install_tag, "v" + version)
        self.assertEqual(deploy_tag, "v" + version)
        self.assertEqual(py_tag, "v" + version)

    def test_verify_pinned_head_logic_consistent(self):
        for rel in ("install.sh", "scripts/deploy.sh"):
            fn = _extract_fn(_read(rel), "verify_pinned_head")
            # HEAD 必须等于 tag 的 commit。
            self.assertIn('[ "$head" = "$tag_head" ]', fn, rel)
            # COMMIT 非空时双向比对。
            self.assertIn('[ "$tag_head" = "$MBOT_PINNED_COMMIT" ]', fn, rel)
            self.assertIn('[ "$head" = "$MBOT_PINNED_COMMIT" ]', fn, rel)
            # git tag -v 尽力校验，未签名只告警、不阻止。
            self.assertIn('tag -v "$MBOT_PINNED_TAG"', fn, rel)
        py = _read("tgbot/client_ops.py")
        fn = _py_fn_slice(py, "verify_pinned_head")
        self.assertIn("head != tag_head", fn)
        self.assertIn("tag_head != commit", fn)
        self.assertIn('"tag", "-v", tag', fn)
        self.assertIn("只告警、不阻止升级", fn)


class TestH01PinnedCommit(unittest.TestCase):
    """H-01：COMMIT 已填 v2.43.15 tag 的真实 commit
    5549355559e3756b18bf65240216e4b5fa5dacc6（v2.43.17 tag 已推送，
    `git ls-remote` 查得并填入三处）；
    TAG 为 v2.43.18（与 VERSION 一致，见 TestM5 的
    test_pinned_tag_matches_version）。默认校验 tag + commit（HEAD 必须
    等于 tag 的 commit，且等于 COMMIT），移动过的 tag 会被拦住
    （COMMIT 为空时放行移动 tag 的已知缺口已随填好而关闭）——下面的用例把“显式传 COMMIT
    时仍拒绝移动 tag”与“显式传空 COMMIT 时接受移动 tag（测代码路径）”
    分开断言，空 COMMIT 的用例是显式传空值测代码路径，不是测默认值。"""

    HEAD = "65a64c3c4f68398174e75f7ed637c04b5aa175ac"

    def test_module_defaults_are_v2_43_11_tag_and_commit(self):
        # 默认钉死 v2.43.15（与 install.sh / scripts/deploy.sh 同值）；
        # COMMIT 已填 v2.43.15 tag 的真实 commit（v2.43.14 tag 已推送填入）。
        from tgbot.client_ops import PINNED_COMMIT, PINNED_TAG
        self.assertEqual(PINNED_TAG, "v2.43.18")
        self.assertEqual(
            PINNED_COMMIT, "5549355559e3756b18bf65240216e4b5fa5dacc6")

    @patch("tgbot.client_ops._run")
    def test_verify_with_explicit_empty_commit_accepts_matching_tag(
            self, mock_run):
        # COMMIT 显式传空时只校验 tag：HEAD == tag 即通过。
        # （默认 COMMIT 已填 v2.43.11 真实 commit；空值只测代码路径。）
        from tgbot.client_ops import verify_pinned_head
        mock_run.side_effect = [
            _completed(0, self.HEAD + "\n"),
            _completed(0, self.HEAD + "\n"),
            _completed(0, "gpg: Good signature\n"),
        ]
        self.assertEqual(
            verify_pinned_head("/opt/rbot-clone", pinned_tag="v2.43.7",
                               pinned_commit=""),
            self.HEAD)

    @patch("tgbot.client_ops._run")
    def test_verify_with_explicit_commit_rejects_moved_tag(
            self, mock_run):
        # 显式传 COMMIT 时 tag 被移动仍拒绝：HEAD==tag 仍成立，但
        # tag != 钉死的 commit——commit 校验分支本身没有退化。
        from tgbot.client_ops import verify_pinned_head
        mock_run.side_effect = [
            _completed(0, "deadbee\n"),
            _completed(0, "deadbee\n"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            verify_pinned_head("/opt/rbot-clone", pinned_tag="v2.43.3",
                               pinned_commit=self.HEAD)
        self.assertIn("MBOT_PINNED_COMMIT", str(ctx.exception))

    @patch("tgbot.client_ops._run")
    def test_verify_with_explicit_empty_commit_accepts_moved_tag(
            self, mock_run):
        # COMMIT 显式传空时只校验 tag：tag 被移动到别的 commit 时
        # HEAD == tag 仍放行（空 COMMIT 代码路径的行为，与默认值无关）。
        from tgbot.client_ops import verify_pinned_head
        mock_run.side_effect = [
            _completed(0, "deadbee\n"),
            _completed(0, "deadbee\n"),
            _completed(0, "gpg: Good signature\n"),
        ]
        self.assertEqual(
            verify_pinned_head("/opt/rbot-clone", pinned_tag="v2.43.7",
                               pinned_commit=""),
            "deadbee")

    @patch("tgbot.client_ops._run")
    def test_verify_with_filled_default_commit_rejects_moved_tag(
            self, mock_run):
        # 缺口已关闭：默认 COMMIT 已填 v2.43.7 真实 commit，
        # tag 被移动到别的 commit 时必须拒绝（tag + commit 双重校验）。
        from tgbot.client_ops import verify_pinned_head
        mock_run.side_effect = [
            _completed(0, "deadbee\n"),
            _completed(0, "deadbee\n"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            verify_pinned_head("/opt/rbot-clone", pinned_tag="v2.43.7",
                               pinned_commit=None)
        self.assertIn("MBOT_PINNED_COMMIT", str(ctx.exception))

    @patch("tgbot.client_ops._run")
    def test_verify_with_default_commit_rejects_missing_tag(
            self, mock_run):
        # tag 不存在时拒绝，不回落、不告警放行。
        from tgbot.client_ops import verify_pinned_head
        mock_run.side_effect = [
            _completed(0, self.HEAD + "\n"),
            _completed(1, "", "unknown revision"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            verify_pinned_head("/opt/rbot-clone", pinned_tag="v2.43.7",
                               pinned_commit=None)
        self.assertIn("升级拒绝", str(ctx.exception))

    @patch("os.path.isfile", return_value=True)
    @patch("tgbot.client_ops.restart_service")
    @patch("tgbot.client_ops._run")
    def test_upgrade_with_explicit_commit_refuses_moved_tag(
            self, mock_run, mock_restart, _mock_isfile):
        # 显式传 COMMIT 时升级仍在 checkout 之前拒绝移动过的 tag，
        # 不装 pip、不重启。
        from tgbot.client_ops import upgrade_client
        mock_run.side_effect = [
            _completed(0, "true\n"),
            _completed(0, ""),
            _completed(0, "deadbee\n"),
        ]
        with self.assertRaises(RuntimeError) as ctx:
            upgrade_client("/opt/rbot-clone", pinned_tag="v2.43.3",
                           pinned_commit=self.HEAD)
        self.assertIn("MBOT_PINNED_COMMIT", str(ctx.exception))
        commands = [call[0][0] for call in mock_run.call_args_list]
        self.assertFalse(any("checkout" in cmd for cmd in commands))
        self.assertFalse(any("pip" in cmd for cmd in commands))
        mock_restart.assert_not_called()

    def test_tag_and_commit_moved_together_to_v2_43_11(self):
        # TAG 与 COMMIT 必须配对：v2.43.15 挪锚时 TAG 升到 v2.43.15，
        # COMMIT 已填 v2.43.15 tag 的真实 commit（v2.43.14 tag 已推送，
        # `git ls-remote` 查得并填入）。
        # 旧配对的 commit 不得残留（旧值填回来会让新 tag 永远校验失败）。
        for rel in ("install.sh", "scripts/deploy.sh"):
            text = _read(rel)
            self.assertIn(
                'MBOT_PINNED_TAG="${MBOT_PINNED_TAG:-v2.43.18}"', text)
            self.assertIn(
                'MBOT_PINNED_COMMIT="${MBOT_PINNED_COMMIT:-5549355559e3756b18bf65240216e4b5fa5dacc6}"',
                text)
        for rel in ("install.sh", "scripts/deploy.sh",
                    "tgbot/client_ops.py"):
            self.assertNotIn("138aac6ed13d12317642f0ddd2470b83dd4a2a6b",
                             _read(rel))
            self.assertNotIn("fa7adb19fe78f26f290e5f625c28a26d6fbb58dc",
                             _read(rel))
            self.assertNotIn("ff7660b65de382a4a8f6e31e721fc1736ab7dc80",
                             _read(rel))
            self.assertNotIn("ed493b83a8561869a8597bf065a22121397844ef",
                             _read(rel))
            self.assertNotIn("53ba3ab31b38b8851f96a779ea341f8f238f3fae",
                             _read(rel))
            self.assertNotIn("65a64c3c4f68398174e75f7ed637c04b5aa175ac",
                             _read(rel))
            self.assertNotIn("e420ed83760b4181394fb8d82e707a64e512955f",
                             _read(rel))


class TestL1NginxKeyCurl(unittest.TestCase):
    """L1：拉 nginx 签名密钥的 curl 带 --proto/--tlsv1.2。"""

    def test_install_sh_key_curl_is_hardened(self):
        text = _read("install.sh")
        self.assertIn(
            "curl -fsSL --proto '=https' --tlsv1.2 "
            "https://nginx.org/keys/nginx_signing.key", text)
        self.assertNotIn(
            "curl -fsSL https://nginx.org/keys/nginx_signing.key", text)

    def test_all_key_downloads_use_https_tls(self):
        for rel in ("install.sh", "scripts/nginx-auto-update.sh"):
            text = _read(rel)
            for line in text.splitlines():
                if "nginx_signing.key" in line and "curl" in line:
                    self.assertIn("--proto '=https'", line, rel)
                    self.assertIn("--tlsv1.2", line, rel)


class TestL2DdSecurityGate(unittest.TestCase):
    """L2：dd_security.sh 自身有发行版门禁，非 apt 系明确报错退出。"""

    def setUp(self):
        self.text = _read("scripts/dd_security.sh")

    def test_bash_syntax_ok(self):
        result = subprocess.run(["bash", "-n", os.path.join(
            ROOT, "scripts", "dd_security.sh")],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_gate_present_before_apt(self):
        self.assertIn("check_distro_gate() {", self.text)
        self.assertIn("check_distro_gate || exit 1", self.text)
        self.assertIn("debian|ubuntu", self.text)
        self.assertLess(self.text.index("check_distro_gate || exit 1"),
                        self.text.index("apt-get update"),
                        "门禁必须在第一次 apt-get 之前")

    def test_gate_functional(self):
        fn = _extract_fn(self.text, "check_distro_gate")
        for os_id, want_ok in (("debian", True), ("ubuntu", True),
                               ("fedora", False), ("arch", False)):
            with tempfile.TemporaryDirectory() as tmp:
                fake = os.path.join(tmp, "os-release")
                with open(fake, "w", encoding="utf-8") as f:
                    f.write(f'ID={os_id}\nVERSION_ID="13"\n')
                code = fn.replace("/etc/os-release", fake)
                result = _run_bash(code + "\ncheck_distro_gate\n")
                if want_ok:
                    self.assertEqual(result.returncode, 0,
                                     f"{os_id} 应放行：{result.stderr}")
                else:
                    self.assertNotEqual(result.returncode, 0,
                                        f"{os_id} 应拒绝")
        # /etc/os-release 不存在时也拒绝。
        code = fn.replace("/etc/os-release", "/no/such/os-release")
        result = _run_bash(code + "\ncheck_distro_gate\n")
        self.assertNotEqual(result.returncode, 0)


class TestL3Debian13Detection(unittest.TestCase):
    """L3：verify 复用 _is_debian13 的解析逻辑，带引号/不带引号都认。"""

    def setUp(self):
        from oci.dd_init import (_is_debian13, _parse_os_release_fields,
                                 verify_password_login)
        self._is_debian13 = _is_debian13
        self._parse = _parse_os_release_fields
        self._verify = verify_password_login

    def test_parse_strips_quotes(self):
        self.assertEqual(
            self._parse('ID=debian\nVERSION_ID="13"\n'),
            {"ID": "debian", "VERSION_ID": "13"})
        self.assertEqual(
            self._parse("ID=debian\nVERSION_ID=13\n"),
            {"ID": "debian", "VERSION_ID": "13"})
        self.assertEqual(
            self._parse('ID=ubuntu\nVERSION_ID="24.04"\n'),
            {"ID": "ubuntu", "VERSION_ID": "24.04"})

    def test_is_debian13_quoted_and_unquoted(self):
        for text, want in (
                ('ID=debian\nVERSION_ID="13"\n', True),
                ("ID=debian\nVERSION_ID=13\n", True),
                ('ID=ubuntu\nVERSION_ID="24.04"\n', False),
                ('ID=debian\nVERSION_ID="12"\n', False)):
            with patch("oci.dd_init._run_ssh_command",
                       return_value=(text, "")):
                self.assertEqual(self._is_debian13(MagicMock()), want,
                                 text)

    def test_verify_accepts_unquoted_version(self):
        # 旧实现用子串 '"VERSION_ID=\\"13\\"" in out'，不带引号的
        # VERSION_ID=13 会被误判为状态不符；现在走解析逻辑，应通过。
        out = "ID=debian\nVERSION_ID=13\nactive\nPasswordAuthentication yes\n"
        with patch("oci.dd_init._ssh_connect",
                   return_value=MagicMock()), \
                patch("oci.dd_init._run_ssh_command",
                      return_value=(out, "")):
            ok, detail = self._verify("1.2.3.4", "pw")
        self.assertTrue(ok, detail)

    def test_verify_still_accepts_quoted_version(self):
        out = ('ID=debian\nVERSION_ID="13"\nactive\n'
               'PasswordAuthentication yes\n')
        with patch("oci.dd_init._ssh_connect",
                   return_value=MagicMock()), \
                patch("oci.dd_init._run_ssh_command",
                      return_value=(out, "")):
            ok, detail = self._verify("1.2.3.4", "pw")
        self.assertTrue(ok, detail)


class TestL4Desensitize(unittest.TestCase):
    """L4：脱敏扫描补三类凭据；screenshots 只跳图片；可选扫 git 历史。"""

    SCRIPT = os.path.join(ROOT, "scripts", "check_desensitize.sh")

    def _run_scan(self, *args):
        return subprocess.run(["bash", self.SCRIPT, *args],
                              capture_output=True, text=True, timeout=120)

    def _write(self, tmp, name, content):
        path = os.path.join(tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return path

    def test_telegram_token_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.md", f"token={_TG_TOKEN}\n")
            r = self._run_scan(tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Telegram Token", r.stdout)

    def test_cloudflare_global_key_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.md", f"cf_key={_CF_KEY}\n")
            r = self._run_scan(tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Cloudflare Key", r.stdout)

    def test_bark_keys_blocked_in_bark_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.md",
                        f"bark key = {_BARK_DEVICE_KEY}\n"
                        f"bark 加密 key = {_BARK_HEX32}\n")
            r = self._run_scan(tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Bark Key", r.stdout)
            self.assertIn("Bark 加密 Key", r.stdout)

    def test_fake_markers_pass(self):
        fake_tg = "123456789:" + "TEST" + "Ab3dEfGhIjKlMnOpQrStUvWxYz01234"
        fake_bark = "fake" + "K7m2Qp9xRt4Vb6N" + "1a2"  # 22 位，含 fake
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "a.md",
                        f"token={fake_tg}\n"
                        f"cf_key={'a' * 37}\n"
                        f"bark key = {fake_bark}\n"
                        "bark key = PasswordAuthentication\n")
            r = self._run_scan(tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_screenshots_text_files_are_scanned(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "screenshots/note.txt",
                        "server: " + "45.67.89." + "10" + "\n")
            r = self._run_scan(tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("IPv4", r.stdout)

    def test_screenshots_images_still_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write(tmp, "screenshots/shot.png", "\x89PNG fake\n")
            r = self._run_scan(tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_git_history_scan_flags_old_commit(self):
        if not shutil.which("git"):
            self.skipTest("无 git")
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, GIT_AUTHOR_NAME="t",
                       GIT_AUTHOR_EMAIL="t@t.t",
                       GIT_COMMITTER_NAME="t",
                       GIT_COMMITTER_EMAIL="t@t.t")
            subprocess.run(["git", "init", "-q", tmp], check=True,
                           timeout=30, env=env)
            self._write(tmp, "a.md", f"token={_TG_TOKEN}\n")
            subprocess.run(["git", "-C", tmp, "add", "."],
                           check=True, timeout=30, env=env)
            subprocess.run(["git", "-C", tmp, "commit", "-qm", "leak"],
                           check=True, timeout=30, env=env)
            self._write(tmp, "a.md", "clean\n")
            subprocess.run(["git", "-C", tmp, "add", "."],
                           check=True, timeout=30, env=env)
            subprocess.run(["git", "-C", tmp, "commit", "-qm", "clean"],
                           check=True, timeout=30, env=env)
            # 工作树本身是干净的（只扫工作树应通过）。
            self.assertEqual(self._run_scan(tmp).returncode, 0)
            # 历史里有泄露过：--git-history 必须报出来。
            r = self._run_scan("--git-history", tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Telegram Token", r.stdout)
            self.assertIn("git-history:", r.stdout)

    def test_repo_tree_passes(self):
        r = self._run_scan(ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class TestL5WatchdogRequiresIptables(unittest.TestCase):
    """L5：看门狗启动时明确要求 iptables（缺失写清告警并记日志）；
    nft 原生后端本次不做（见报告）。"""

    def _load(self, rel, name):
        spec = importlib.util.spec_from_file_location(
            name, os.path.join(ROOT, rel))
        module = importlib.util.module_from_spec(spec)
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout="default via 10.0.0.1 dev eth0\n", stderr="")
            spec.loader.exec_module(module)
        return module

    def test_warn_function_exists_in_watchdog(self):
        # P0-14：只剩 guard.py 一个看门狗实现。
        for rel in ("scripts/oracle_traffic_guard.py",):
            text = _read(rel)
            self.assertIn("def warn_if_no_iptables():", text, rel)
            self.assertIn("def firewall_backend():", text, rel)
            # check（cron）与 test（DD 自检）入口都先调它。
            check_fn = _py_fn_slice(text, "check_traffic")
            self.assertIn("warn_if_no_iptables()", check_fn, rel)
            self.assertIn("warn_if_no_iptables()", text, rel)

    def test_warns_when_iptables_missing(self):
        for rel, name in (
                ("scripts/oracle_traffic_guard.py", "guard_tpl_l5"),):
            mod = self._load(rel, name)
            with patch.object(mod, "log_msg") as mock_log, \
                    patch("shutil.which", return_value=None):
                self.assertFalse(mod.warn_if_no_iptables())
            logged = " ".join(c[0][0] for c in mock_log.call_args_list)
            self.assertIn("iptables", logged)
            self.assertIn("fail-closed", logged)

    def test_quiet_when_iptables_present(self):
        for rel, name in (
                ("scripts/oracle_traffic_guard.py", "guard_tpl_l5b"),):
            mod = self._load(rel, name)
            with patch.object(mod, "log_msg") as mock_log, \
                    patch("shutil.which",
                          return_value="/usr/sbin/iptables"):
                self.assertTrue(mod.warn_if_no_iptables())
            mock_log.assert_not_called()


class TestL6TagVerifyUnrunnableWarns(unittest.TestCase):
    """L6：git tag -v 超时/执行失败时也记 warning（功能测试在
    tests/test_client_ops.py，这里锁静态契约）。"""

    def test_none_branch_logs_warning(self):
        text = _read("tgbot/client_ops.py")
        fn = _py_fn_slice(text, "verify_pinned_head")
        self.assertIn("tag_verify = None", fn)
        self.assertIn("if tag_verify is None:", fn)
        self.assertIn("logger.warning(", fn)
        # 仍是 warn-only：None 分支里没有 raise。
        none_branch = fn[fn.index("if tag_verify is None:"):]
        none_branch = none_branch[:none_branch.index("elif ")]
        self.assertNotIn("raise ", none_branch)


if __name__ == "__main__":
    unittest.main()
