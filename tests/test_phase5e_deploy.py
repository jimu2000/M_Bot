#!/usr/bin/env python3
"""阶段 5 工作包 E：部署脚本与文档的测试。

覆盖：scripts/deploy.sh 语法检查（bash -n，不执行）、借鉴点标记齐全、
docs/deployment.md 与 docs/phase5-todo.md 存在且含关键内容。
不执行部署脚本，不碰真实服务器。
"""

import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEPLOY_SH = os.path.join(PROJECT_ROOT, "scripts", "deploy.sh")
DEPLOYMENT_MD = os.path.join(PROJECT_ROOT, "docs", "deployment.md")
TODO_MD = os.path.join(PROJECT_ROOT, "docs", "phase5-todo.md")


class DeployScriptTest(unittest.TestCase):
    """scripts/deploy.sh：语法 + 借鉴点标记。"""

    def test_bash_syntax_ok(self):
        result = subprocess.run(["bash", "-n", DEPLOY_SH],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_script_is_executable(self):
        self.assertTrue(os.access(DEPLOY_SH, os.X_OK))

    def test_borrowed_points_present(self):
        with open(DEPLOY_SH, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("Restart=always", content)
        self.assertIn("RestartSec=10", content)
        # Atomic upgrade: a temp dir on the same filesystem + mv to overwrite. 原子升级：同文件系统临时目录 + mv 覆盖。
        self.assertIn("mktemp -d", content)
        self.assertIn("mv ", content)
        self.assertIn("flock", content)
        # Port resolution priority: argument > process command line > file > default. 端口解析优先级：参数 > 进程命令行 > 文件 > 默认。
        self.assertIn("resolve_port", content)
        self.assertIn("--port=", content)
        self.assertIn("PORT_FILE", content)
        self.assertIn("DEFAULT_PORT=9527", content)
        self.assertIn("rollback", content)
        self.assertIn("BACKUP_DIR", content)
        self.assertIn("health_check", content)

    def test_ensure_web_secret(self):
        # v2.43.3：env 文件缺 MBOT_WEB_SECRET 时生成并持久化（只生成
        # 一次、以后复用）；cmd_install 与 cmd_upgrade 在重启服务前都
        # 要调。
        with open(DEPLOY_SH, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("ensure_web_secret() {", content)
        install_body = content[content.index("cmd_install() {"):
                               content.index("cmd_upgrade() {")]
        self.assertIn("ensure_web_secret", install_body)
        upgrade_body = content[content.index("cmd_upgrade() {"):]
        self.assertIn("ensure_web_secret", upgrade_body)

    def test_no_real_secrets(self):
        """模板里不含真实 IP / 密码 / Token（只有占位符）。"""
        with open(DEPLOY_SH, encoding="utf-8") as f:
            content = f.read()
        self.assertNotIn("MBOT_WEB_PASSWORD_HASH='", content)
        # deploy.sh 的仓库地址已确认为公开仓库 jimu2000/M_Bot（不是秘密），
        # 不再用 <你的账号> 占位符。
        self.assertIn("https://github.com/jimu2000/M_Bot.git", content)
        self.assertIn("<面板服务器 IP>", content)

    def test_deploy_pinned_release(self):
        """H6b/M7/M8：deploy.sh 安装与升级只签出钉死的已发布 tag
        （v2.43.13），升级前先校验 tag/commit，依赖走带哈希的
        lockfile，pip 自身钉死；绝不无 pin 克隆、不装无哈希依赖。"""
        with open(DEPLOY_SH, encoding="utf-8") as f:
            content = f.read()
        # P0-1 挪锚：TAG 升到 v2.43.13；COMMIT 仍填 v2.43.11 tag 的
        # 真实 commit（v2.43.13 tag 推送后用 `git ls-remote` 查得填入三处，
        # 见 test_audit_20261130_supply_chain.py）。
        self.assertIn(
            'MBOT_PINNED_TAG="${MBOT_PINNED_TAG:-v2.43.13}"', content)
        self.assertIn(
            'MBOT_PINNED_COMMIT="${MBOT_PINNED_COMMIT:-3786de280e7b3e890bb23d50194140f93a08c818}"',
            content)
        self.assertNotIn(
            'MBOT_PINNED_COMMIT="${MBOT_PINNED_COMMIT:-'
            'fa7adb19fe78f26f290e5f625c28a26d6fbb58dc}"', content)
        self.assertNotIn(
            'MBOT_PINNED_COMMIT="${MBOT_PINNED_COMMIT:-'
            '53ba3ab31b38b8851f96a779ea341f8f238f3fae}"', content)
        self.assertNotIn(
            'MBOT_PINNED_COMMIT="${MBOT_PINNED_COMMIT:-'
            '65a64c3c4f68398174e75f7ed637c04b5aa175ac}"', content)
        self.assertNotIn(
            'MBOT_PINNED_COMMIT="${MBOT_PINNED_COMMIT:-'
            'e420ed83760b4181394fb8d82e707a64e512955f}"', content)
        self.assertIn("verify_pinned_head() {", content)
        verify_fn = content.split("verify_pinned_head() {")[1].split(
            "\n}\n")[0]
        self.assertIn(
            'git -C "$dir" rev-parse --verify -q '
            '"refs/tags/$MBOT_PINNED_TAG^{commit}"', verify_fn)
        self.assertIn('[ "$tag_head" = "$MBOT_PINNED_COMMIT" ]',
                      verify_fn)
        # v2.29.0 A2：deploy.sh 的 verify_pinned_head 也尽力跑
        # `git tag -v`（未签名只告警、不失败，与 install.sh 同款）。
        self.assertIn('git -C "$dir" tag -v "$MBOT_PINNED_TAG"',
                      verify_fn)
        # 安装与升级都 clone --branch 钉死的 tag，且升级在动线上版本
        # 前先校验（verify_pinned_head 在 git clone 之后、mv 之前）。
        self.assertEqual(
            content.count(
                'git clone --branch "$MBOT_PINNED_TAG" --depth 1'),
            2)
        self.assertNotIn('git clone "$REPO_URL"', content)
        self.assertNotIn('git clone --depth 1 "$REPO_URL"', content)
        upgrade_fn = content.split("cmd_upgrade() {")[1].split(
            "\n}\n")[0]
        self.assertIn("verify_pinned_head", upgrade_fn)
        self.assertLess(upgrade_fn.find("verify_pinned_head"),
                        upgrade_fn.find('mv "$tmp_dir/new/$entry"'))
        self.assertIn("requirements.lock", upgrade_fn)
        # pip：钉死自身版本，走 --require-hashes + lockfile；不再有
        # --upgrade pip 与无哈希的 requirements.txt 安装。
        # M1（v2.29.1）：旧契约的无哈希 `"pip==$MBOT_PINNED_PIP"` 安装
        # 已废弃，改走带哈希的 requirements-pip.lock（-r 需求文件；
        # 实测：pip 没有 --hash 命令行选项，约束文件里的哈希不生效）；
        # 安装与升级都在装依赖 lockfile 之前先装 pip lockfile，且升级
        # 会同步新版的 requirements-pip.lock（备份 / 移动 / 回滚列表
        # 里都有它）。
        self.assertIn('MBOT_PINNED_PIP="26.3"', content)
        self.assertNotIn('"pip==$MBOT_PINNED_PIP"', content)
        self.assertNotIn('install "pip==', content)
        self.assertIn("--require-hashes -r requirements-pip.lock", content)
        self.assertIn(
            '--require-hashes -r "$INSTALL_DIR/requirements-pip.lock"',
            content)
        self.assertIn("requirements-pip.lock", upgrade_fn)
        self.assertIn(
            '--require-hashes -r "$INSTALL_DIR/requirements.lock"',
            content)
        self.assertNotIn("install --upgrade pip", content)
        self.assertNotIn("install -r requirements.txt", content)
        self.assertNotIn('install -r "$INSTALL_DIR/requirements.txt"',
                         content)


class NginxAutoUpdateRepoTest(unittest.TestCase):
    """L10：scripts/nginx-auto-update.sh 的 apt 源走 https。"""

    def test_repo_url_is_https(self):
        path = os.path.join(PROJECT_ROOT, "scripts",
                            "nginx-auto-update.sh")
        with open(path, encoding="utf-8") as f:
            content = f.read()
        self.assertIn(
            'REPO_URL="https://nginx.org/packages/mainline/debian"',
            content)
        self.assertNotIn(
            'REPO_URL="http://nginx.org/packages/mainline/debian"',
            content)


class DeploymentDocsTest(unittest.TestCase):
    """docs/deployment.md 与 docs/phase5-todo.md。"""

    def test_deployment_md(self):
        self.assertTrue(os.path.exists(DEPLOYMENT_MD))
        with open(DEPLOYMENT_MD, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("部署步骤", content)
        self.assertIn("回滚", content)
        self.assertIn("Restart=always", content)
        self.assertIn("flock", content)
        self.assertIn("端口解析", content)
        self.assertIn("原子升级", content)

    def test_phase5_todo(self):
        """两项低优先级缺口标注待做并写清原因。"""
        self.assertTrue(os.path.exists(TODO_MD))
        with open(TODO_MD, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("resolve-by-ip", content)
        self.assertIn("paste-image", content)
        self.assertIn("剪贴板", content)
        self.assertIn("工作量与收益不成正比", content)


if __name__ == "__main__":
    unittest.main()
