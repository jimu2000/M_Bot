#!/usr/bin/env python3
"""I 组（实例侧脚本跨发行版审计）新增测试。

覆盖点：
  - scripts/dd_security.sh：无 grep -P、SSH 端口识别含 drop-in、
    装包清单含 cron/iptables/iproute2、unattended-upgrades 与
    fail2ban 的失败不拖垮后续步骤、BBR 模块写 systemd 通用位置。
    apt 段（v2.43.2 第 17 轮修复）：_apt_locked 三层递进只认进程
    （fuser → pgrep → /proc 扫 fd，锁文件常驻存在不算占用）、
    install 列表去掉与 ufw 硬冲突的 iptables-persistent、装包前
    apt-get update + apt-cache policy 留档、重试 3 次每次先刷新列表。
    cron 写入防空表自杀（v2.43.2 第 18 轮）：三处写入的列出/过滤段
    后加 `|| true`（空表时 echo 一定能跑到），pipefail 不去掉，
    写失败仍由 verify_cron_contains 兜底；真跑覆盖空表写入、去重
    保留、静默丢失兜底。
  - scripts/nginx-auto-update.sh：仓库按 ID 分支（debian/ubuntu）、
    Coraza 包缺失时只升 nginx、gpg 缺失明确报错。
  - scripts/xray-auto-update.sh：无发行版专属假设。
  - scripts/oracle_traffic_guard.py：sshd -T 优先于文件、drop-in
    优先于主文件、纯 IPv6 下 IP/地理仍能查、无 iptables 时熔断
    fail-closed（不写状态、不下 DROP）。
  - tgbot/monitoring.py：包管理器按 /etc/os-release 分支、熔断命令
    无 iptables 时报 GUARD-NO-IPTABLES、SSH 端口探测含 sshd -T。
  - tgbot/boot_form.py：cloud-init 里 ssh/sshd 两个服务名都试（回归）。
"""

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from oci.dd_init import DD_SSH_PORT

DD_SECURITY = os.path.join(ROOT, "scripts", "dd_security.sh")
NGINX_UPD = os.path.join(ROOT, "scripts", "nginx-auto-update.sh")
XRAY_UPD = os.path.join(ROOT, "scripts", "xray-auto-update.sh")
GUARD_PATH = os.path.join(ROOT, "scripts", "oracle_traffic_guard.py")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _load_py(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(
            returncode=0, stdout="default via 10.0.0.1 dev eth0\n",
            stderr="")
        spec.loader.exec_module(module)
    return module


def _extract_shell_function(text, name):
    """从 shell 脚本里抠出一个函数定义（到下一个顶层 ^} 为止）。"""
    start = text.index(name + "() {")
    end = text.index("\n}\n", start) + 3
    return text[start:end]


class TestDdSecurityScript(unittest.TestCase):

    def setUp(self):
        self.text = _read(DD_SECURITY)

    def test_bash_syntax(self):
        rc = subprocess.run(["bash", "-n", DD_SECURITY]).returncode
        self.assertEqual(rc, 0)

    def test_no_grep_pcre(self):
        # grep -P 只在 GNU grep 上有：BusyBox/Alpine 等没有。
        # 只查非注释行（注释里提到“不用 grep -P”是说明文字）。
        code = "\n".join(
            line for line in self.text.splitlines()
            if not line.strip().startswith("#"))
        self.assertNotIn("grep -oP", code)
        self.assertNotRegex(code, r"grep\s+[^|]*-P\b")

    def test_ssh_port_detection_reads_dropins(self):
        self.assertIn("sshd_config.d", self.text)
        self.assertIn("sshd -T", self.text)
        self.assertIn("awk '/sshd/", self.text)

    def test_detect_ssh_port_live_with_stubs(self):
        """真跑 detect_ssh_port：桩 ss/sshd 决定返回值。"""
        fn = _extract_shell_function(self.text, "detect_ssh_port")
        stub = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", stub]))
        with open(os.path.join(stub, "ss"), "w") as f:
            f.write("#!/bin/sh\n"
                    f"echo 'LISTEN 0 128 0.0.0.0:{DD_SSH_PORT} 0.0.0.0:* "
                    "users:((\"sshd\",pid=1,fd=3))'\n")
        with open(os.path.join(stub, "sshd"), "w") as f:
            f.write("#!/bin/sh\necho 'port 2222'\n")
        for name in ("ss", "sshd"):
            os.chmod(os.path.join(stub, name), 0o755)
        env = dict(os.environ, PATH=stub + ":/usr/bin:/bin")
        # 1. ss 监听端口优先。
        out = subprocess.run(
            ["bash", "-c", fn + "\ndetect_ssh_port"],
            capture_output=True, text=True, env=env)
        self.assertEqual(out.stdout.strip(), str(DD_SSH_PORT))
        # 2. ss 无输出时 sshd -T 接管。
        with open(os.path.join(stub, "ss"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        out = subprocess.run(
            ["bash", "-c", fn + "\ndetect_ssh_port"],
            capture_output=True, text=True, env=env)
        self.assertEqual(out.stdout.strip(), "2222")

    def test_install_list_covers_cross_distro_prereqs(self):
        # cron（最小化镜像可能没装，后面 crontab 要用）、iptables
        # （fail2ban 与看门狗熔断）、iproute2（ss/ip/tc）。
        # iptables-persistent 不在列表里：Debian trixie 上 ufw 的
        # Breaks 未加版本限定，ufw 与它硬冲突、不能共存（第 17 轮
        # 同批装 3 次同一错；拆开装也救不了，后装的一方会删先装的），
        # 二选一留 ufw（见 test_install_list_drops_iptables_persistent）。
        m = re.search(r"apt-get install -y ([^\n;]+)", self.text)
        self.assertIsNotNone(m)
        for pkg in ("cron", "iptables", "iproute2", "fail2ban",
                    "unattended-upgrades", "rkhunter", "vnstat", "ufw"):
            self.assertIn(pkg, m.group(1))
        self.assertNotIn("iptables-persistent", m.group(1))
        self.assertNotIn("netfilter-persistent", m.group(1))

    def test_install_list_drops_iptables_persistent_keeps_ufw(self):
        # v2.43.2 第 17 轮修复：install 列表无 iptables-persistent、
        # 有 ufw；但 apt-cache policy 留档里仍列出它俩，证明镜像里
        # 有包、失败不是缺包（下次失败能一次钉死是列表还是解析问题）。
        m = re.search(r"apt-get install -y ([^\n;]+)", self.text)
        self.assertIsNotNone(m)
        self.assertNotIn("iptables-persistent", m.group(1))
        self.assertIn("ufw", m.group(1).split())
        self.assertIn(
            "apt-cache policy ufw iptables iptables-persistent "
            "netfilter-persistent unattended-upgrades fail2ban vnstat",
            self.text)

    def test_apt_update_and_policy_before_install(self):
        # v2.43.2 第 17 轮修复：装包前先刷新列表（输出进日志）并用
        # apt-cache policy 留档，再进重试函数；重试循环里每次先
        # update 再 install，不对同一份陈旧列表重试 3 次同一错。
        update_idx = self.text.index("apt-get update || echo")
        policy_idx = self.text.index("apt-cache policy ufw iptables")
        retry_call_idx = self.text.index("if ! apt_install_with_retry; then")
        self.assertLess(update_idx, policy_idx,
                        "apt-get update 必须在 apt-cache policy 留档之前")
        self.assertLess(policy_idx, retry_call_idx,
                        "留档必须在进 apt_install_with_retry 之前")
        fn = _extract_shell_function(self.text, "apt_install_with_retry")
        self.assertIn('"$attempt" -lt 3', fn)
        self.assertLess(fn.index("apt-get update"),
                        fn.index("apt-get install -y"),
                        "每次重试必须先刷新列表再装包")
        self.assertEqual(fn.count("sleep 10"), 2,
                         "update 失败与 install 失败两处各 sleep 10 秒")

    def test_apt_locked_only_trusts_processes(self):
        # v2.43.2 第 17 轮修复：_apt_locked 不再含“锁文件存在即占用”
        # 的退化逻辑（/var/lib/apt/lists/lock 是常驻文件，只看它存在
        # 会在无人占锁时也等满 600 秒）。三层递进全部只认进程：
        # fuser → pgrep（install.sh 同款）→ /proc 扫 fd。
        fn = _extract_shell_function(self.text, "_apt_locked")
        self.assertNotIn("[ -f /var/lib/apt/lists/lock ]", fn)
        self.assertNotIn("[ -f /var/lib/dpkg/lock", fn)
        self.assertNotIn("test -f /var/lib/apt/lists/lock", fn)
        self.assertNotRegex(fn, r"\[\s+-e\s+/var/lib/(apt|dpkg)/")
        for probe in ("command -v fuser", "fuser /var/lib/apt/lists/lock",
                      "fuser /var/lib/dpkg/lock-frontend",
                      "command -v pgrep", "pgrep -x apt",
                      "pgrep -x apt-get", "pgrep -x dpkg",
                      "/proc/[0-9]*", "readlink"):
            self.assertIn(probe, fn)
        self.assertLess(fn.index("command -v fuser"),
                        fn.index("command -v pgrep"),
                        "fuser 优先于 pgrep")
        self.assertLess(fn.index("command -v pgrep"),
                        fn.index("/proc/[0-9]*"),
                        "pgrep 优先于 /proc 兜底")
        # pgrep 只认 apt/apt-get/dpkg：unattended-upgrade-shutdown
        # --wait-for-signal 是常驻守护、不占 apt 锁，匹配它会永远等下去。
        self.assertNotIn("pgrep -x unattended", fn)
        self.assertNotIn("pgrep -f unattended", fn)

    def _run_apt_locked_live(self, stub_files, extra=""):
        """真跑 _apt_locked：stub 目录决定 fuser/pgrep 是否存在及其行为。"""
        fn = _extract_shell_function(self.text, "_apt_locked")
        stub = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", stub]))
        for name, body in stub_files.items():
            path = os.path.join(stub, name)
            if body is None:  # 软链到系统工具（如 readlink）
                os.symlink(name if name.startswith("/") else
                           "/usr/bin/" + name, path)
            else:
                with open(path, "w") as f:
                    f.write(body)
                os.chmod(path, 0o755)
        env = dict(os.environ, PATH=stub)
        # 注意：bash 必须用绝对路径——PATH 已收窄到 stub 目录，子进程
        # 按 PATH 找 "bash" 会找不到。
        out = subprocess.run(
            ["/bin/bash", "-c", fn + "\n" + extra + "_apt_locked"],
            capture_output=True, text=True, env=env)
        return out, stub

    def test_apt_locked_live_lock_file_present_is_not_locked(self):
        # 本机 /var/lib/apt/lists/lock 与 /var/lib/dpkg/lock-frontend
        # 常驻存在（无进程占锁）：无 fuser、无 pgrep 时走 /proc 兜底，
        # 必须返回 1（未占用），而不是只看锁文件存在就判占用。
        self.assertTrue(os.path.exists("/var/lib/apt/lists/lock"))
        out, _stub = self._run_apt_locked_live(
            {"readlink": None})  # 只有 readlink，供 /proc 层用
        self.assertEqual(out.returncode, 1,
                         "锁文件存在、无进程占锁时 _apt_locked 必须返回 1\n"
                         + out.stdout + out.stderr)

    def test_apt_locked_live_fuser_reports_locked(self):
        out, _stub = self._run_apt_locked_live(
            {"fuser": "#!/bin/sh\nexit 0\n",
             "readlink": None})
        self.assertEqual(out.returncode, 0,
                         "fuser 报有进程占锁时 _apt_locked 必须返回 0\n"
                         + out.stdout + out.stderr)

    def test_apt_locked_live_pgrep_reports_locked_and_skips_daemon(self):
        # 无 fuser、有 pgrep：桩 pgrep 记录每次参数并报“无进程”
        # （exit 1）——既验三层递进走到 pgrep，又验它从不匹配
        # unattended-upgrade 常驻守护。
        args_file = os.path.join(tempfile.mkdtemp(), "pgrep_args")
        self.addCleanup(lambda: subprocess.run(
            ["rm", "-rf", os.path.dirname(args_file)]))
        pgrep_stub = ("#!/bin/sh\n"
                      f"printf '%s\\n' \"$*\" >> \"{args_file}\"\n"
                      "exit 1\n")
        out, _stub = self._run_apt_locked_live(
            {"pgrep": pgrep_stub, "readlink": None})
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        with open(args_file) as f:
            seen = f.read()
        for pattern in ("-x apt\n", "-x apt-get\n", "-x dpkg\n"):
            self.assertIn(pattern, seen)
        self.assertNotIn("unattended", seen)
        # pgrep 报有进程（任一模式命中）即占用。
        out, _stub = self._run_apt_locked_live(
            {"pgrep": "#!/bin/sh\nexit 0\n", "readlink": None})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_wait_for_apt_live_timeout_is_explicit(self):
        # 真跑 wait_for_apt：sleep 桩成空操作、_apt_locked 桩成恒占用，
        # 600 秒上限必须走到、明确报错并返回 1；反之锁空闲时立即返回 0。
        apt_locked = _extract_shell_function(self.text, "_apt_locked")
        wait_fn = _extract_shell_function(self.text, "wait_for_apt")
        script = (apt_locked + wait_fn +
                  "sleep() { :; }\n"
                  "_apt_locked() { return 0; }\n"
                  "wait_for_apt\n")
        out = subprocess.run(["bash", "-c", script],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("超过 10 分钟", out.stdout)
        script_free = (apt_locked + wait_fn +
                       "sleep() { :; }\n"
                       "_apt_locked() { return 1; }\n"
                       "wait_for_apt\n")
        out = subprocess.run(["bash", "-c", script_free],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("超过 10 分钟", out.stdout)

    def test_apt_install_with_retry_live_update_before_each_install(self):
        # 真跑 apt_install_with_retry：桩 apt-get 按次数失败，桩 sleep
        # 为空操作。update 失败 1 次 + install 失败 1 次时，调用序列
        # 必须是 update, update, install, update, install——每次
        # install 前都有一次成功的 update；update 连败 3 次则 0 次
        # install、返回 1（重试上限 3 次）。
        fn = _extract_shell_function(self.text, "apt_install_with_retry")
        logdir = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", logdir]))
        stub = os.path.join(logdir, "bin")
        os.mkdir(stub)
        apt_log = os.path.join(logdir, "apt.log")
        with open(os.path.join(stub, "apt-get"), "w") as f:
            f.write("#!/bin/sh\n"
                    f"echo \"$1\" >> \"{apt_log}\"\n"
                    "n=$(grep -c \"^$1$\" \"" + apt_log + "\")\n"
                    "if [ \"$1\" = \"update\" ] && "
                    "[ \"$n\" -le \"${FAIL_UPDATE_TIMES:-0}\" ]; then "
                    "exit 1; fi\n"
                    "if [ \"$1\" = \"install\" ] && "
                    "[ \"$n\" -le \"${FAIL_INSTALL_TIMES:-0}\" ]; then "
                    "exit 1; fi\n"
                    "exit 0\n")
        os.chmod(os.path.join(stub, "apt-get"), 0o755)
        env = dict(os.environ, PATH=stub + ":/usr/bin:/bin",
                   FAIL_UPDATE_TIMES="1", FAIL_INSTALL_TIMES="1")
        script = fn + "\nsleep() { :; }\napt_install_with_retry\n"
        out = subprocess.run(["bash", "-c", script],
                             capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        with open(apt_log) as f:
            calls = [line.strip() for line in f if line.strip()]
        self.assertEqual(calls, ["update", "update", "install",
                                 "update", "install"])
        # update 连败 3 次：只调 3 次 update、0 次 install，返回 1。
        os.unlink(apt_log)
        env["FAIL_UPDATE_TIMES"] = "3"
        env["FAIL_INSTALL_TIMES"] = "0"
        out = subprocess.run(["bash", "-c", script],
                             capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        with open(apt_log) as f:
            calls = [line.strip() for line in f if line.strip()]
        self.assertEqual(calls, ["update", "update", "update"])

    def test_apt_failure_marks_failed_and_exits(self):
        # P0-15：apt 段重试 3 次，失败即写 /var/log/dd-security.failed
        # 并 exit 1，不再静默半加固（新端口 + 无防火墙/无 fail2ban）。
        self.assertIn("apt_install_with_retry", self.text)
        self.assertIn("/var/log/dd-security.failed", self.text)
        self.assertIn("exit 1", self.text)
        # 成功跑完写完成标记；开头清掉旧标记，避免旧标记误判本次结果。
        self.assertIn("/var/log/dd-security.done", self.text)
        self.assertIn("rm -f /var/log/dd-security.done "
                      "/var/log/dd-security.failed", self.text)
        # set -e 下补 -u 与 pipefail（未初始化变量/管道失败也不静默）。
        self.assertIn("set -euo pipefail", self.text)

    def test_cron_writes_verified_afterwards(self):
        # P2-20：三处 cron 写入后都立即校验标记，缺失即报错退出。
        self.assertIn("verify_cron_contains", self.text)
        for marker in ("oracle_traffic_guard.py", "vps_security_guard",
                       "vps_security_guard.sh --rkhunter",
                       "xray-auto-update", "nginx-auto-update"):
            self.assertIn(
                f'verify_cron_contains "{marker}" || exit 1', self.text)
        # 校验函数本身：crontab 里找不到标记即写失败标记并返回 1。
        fn = _extract_shell_function(self.text, "verify_cron_contains")
        self.assertIn("crontab -l", fn)
        self.assertIn("grep -qF", fn)
        self.assertIn("/var/log/dd-security.failed", fn)
        self.assertIn("return 1", fn)

    def test_verify_cron_contains_live_with_stub_crontab(self):
        # 真跑 verify_cron_contains：桩 crontab 决定成败。
        fn = _extract_shell_function(self.text, "verify_cron_contains")
        stub = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", stub]))
        with open(os.path.join(stub, "crontab"), "w") as f:
            f.write("#!/bin/sh\n"
                    "if [ \"$1\" = \"-l\" ]; then\n"
                    "  printf '%s\\n' \"$FAKE_CRONTAB\"\n"
                    "  exit 0\n"
                    "fi\n"
                    "exit 0\n")
        os.chmod(os.path.join(stub, "crontab"), 0o755)
        env = dict(os.environ, PATH=stub + ":/usr/bin:/bin",
                   FAKE_CRONTAB="*/10 * * * * /usr/bin/python3 "
                   "/usr/local/bin/oracle_traffic_guard.py check")
        out = subprocess.run(
            ["bash", "-c",
             fn + "\nverify_cron_contains oracle_traffic_guard.py"],
            capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    # --- cron 写入防空表自杀（v2.43.2 第 18 轮） ---
    # 桩 crontab：贴近真实 crontab 的行为——-l 无表退 1、有表打印退 0；
    # - 把 stdin 写临时文件再原子 mv（真实 crontab 经 spool 临时文件 +
    # rename，正在读的 -l 不会被截断；桩里直接 cat > 会截断竞态，
    # 导致 -l 读到空表、测不出真行为）。
    _CRONTAB_STUB = (
        "#!/bin/sh\n"
        "if [ \"$1\" = \"-l\" ]; then\n"
        "  if [ -s \"$CRONFILE\" ]; then cat \"$CRONFILE\"; exit 0; else exit 1; fi\n"
        "fi\n"
        "tmp=\"$CRONFILE.tmp.$$\"\n"
        "cat > \"$tmp\"\n"
        "mv \"$tmp\" \"$CRONFILE\"\n"
        "exit 0\n")
    # 丢弃型桩：-l 正常读表，- 退 0 但丢弃内容——模拟“写成功、表里
    # 没标记”的静默丢失，verify_cron_contains 必须兜底。
    _CRONTAB_DISCARD_STUB = (
        "#!/bin/sh\n"
        "if [ \"$1\" = \"-l\" ]; then\n"
        "  if [ -s \"$CRONFILE\" ]; then cat \"$CRONFILE\"; exit 0; else exit 1; fi\n"
        "fi\n"
        "cat > /dev/null\n"
        "exit 0\n")

    def _cron_write_lines(self):
        # 三处 cron 写入行（原样从脚本里抠出来，不手写副本，防漂移）。
        lines = [line.strip() for line in self.text.splitlines()
                 if "crontab -l" in line and "| crontab -" in line]
        self.assertEqual(len(lines), 3)
        return lines

    def _run_cron_writes_live(self, stub_crontab, initial="", extra=""):
        """真跑三处 cron 写入：桩 crontab 决定 -l/- 的行为。

        extra：写完后追加执行的 shell 代码（如 verify 调用）。
        返回 (CompletedProcess, 写完后表文件内容)。
        """
        stub = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", stub]))
        cronfile = os.path.join(stub, "crontab.out")
        with open(cronfile, "w") as f:
            f.write(initial)
        with open(os.path.join(stub, "crontab"), "w") as f:
            f.write(stub_crontab)
        os.chmod(os.path.join(stub, "crontab"), 0o755)
        env = dict(os.environ, PATH=stub + ":/usr/bin:/bin",
                   CRONFILE=cronfile)
        script = ("set -euo pipefail\n" +
                  "\n".join(self._cron_write_lines()) + "\n" +
                  extra + "echo SURVIVED\n")
        out = subprocess.run(["/bin/bash", "-c", script],
                             capture_output=True, text=True, env=env)
        with open(cronfile) as f:
            content = f.read()
        return out, content

    def test_cron_writes_survive_empty_crontab(self):
        # 第 18 轮：新装机 root 无 crontab，`crontab -l` 退 1、
        # `grep -v` 对空输入退 1；set -euo pipefail 下子 shell 在
        # echo 前退出、脚本无声退 1。三处写入的列出/过滤段后都加
        # `|| true`，echo 一定能跑到；pipefail 本身不去掉（P0-15），
        # 写失败仍由 verify_cron_contains 兜底。
        for line in self._cron_write_lines():
            self.assertIn("|| true;", line,
                          "cron 写入的过滤段后必须加 || true：\n" + line)
        self.assertIn("set -euo pipefail", self.text)
        for marker in ("oracle_traffic_guard.py", "vps_security_guard",
                       "vps_security_guard.sh --rkhunter",
                       "xray-auto-update", "nginx-auto-update"):
            self.assertIn(
                f'verify_cron_contains "{marker}" || exit 1', self.text)

    def test_cron_writes_live_empty_crontab(self):
        # 真跑：空表起步，三处写入全过、5 条全进表、5 个标记逐个校验通过。
        verify_fn = _extract_shell_function(self.text,
                                            "verify_cron_contains")
        extra = (verify_fn +
                 'verify_cron_contains "oracle_traffic_guard.py" || exit 1\n'
                 'verify_cron_contains "vps_security_guard" || exit 1\n'
                 'verify_cron_contains "vps_security_guard.sh --rkhunter" || exit 1\n'
                 'verify_cron_contains "xray-auto-update" || exit 1\n'
                 'verify_cron_contains "nginx-auto-update" || exit 1\n')
        out, content = self._run_cron_writes_live(
            self._CRONTAB_STUB, extra=extra)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("SURVIVED", out.stdout)
        lines = [line for line in content.splitlines() if line.strip()]
        self.assertEqual(len(lines), 5, content)
        for marker in ("oracle_traffic_guard.py check",
                       "vps_security_guard.sh >> /var/log/vps_security_guard.log",
                       "vps_security_guard.sh --rkhunter",
                       "xray-auto-update.sh", "nginx-auto-update.sh"):
            self.assertIn(marker, content)

    def test_cron_writes_live_dedup_and_preserve(self):
        # 真跑：表里已有无关行 + 一条旧 traffic 行；重跑三处写入后
        # 无关行保留、traffic 恰 1 条（grep -v 去重仍在），共 6 行。
        initial = ("0 0 * * * /usr/bin/echo keep-me\n"
                   "*/10 * * * * /usr/bin/python3 "
                   "/usr/local/bin/oracle_traffic_guard.py check\n")
        out, content = self._run_cron_writes_live(
            self._CRONTAB_STUB, initial=initial)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        lines = [line for line in content.splitlines() if line.strip()]
        self.assertEqual(len(lines), 6, content)
        self.assertIn("keep-me", content)
        self.assertEqual(content.count("oracle_traffic_guard.py"), 1)

    def test_verify_cron_contains_live_write_silently_lost(self):
        # 真跑：桩 crontab 的 - 退 0 但丢弃内容（写成功、表里没标记），
        # verify 必须失败退出 1、报“校验失败”并写失败标记文件。
        failed_marker = "/var/log/dd-security.failed"
        if not os.access("/var/log", os.W_OK):
            self.skipTest("/var/log 不可写，跳过失败标记落盘断言")
        if os.path.exists(failed_marker):
            os.remove(failed_marker)

        def _cleanup_failed_marker():
            if os.path.exists(failed_marker):
                os.remove(failed_marker)
        self.addCleanup(_cleanup_failed_marker)
        verify_fn = _extract_shell_function(self.text,
                                            "verify_cron_contains")
        script = ("set -euo pipefail\n" + verify_fn +
                  self._cron_write_lines()[0] + "\n"
                  'verify_cron_contains "oracle_traffic_guard.py" || exit 1\n'
                  "echo SURVIVED\n")
        stub = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", stub]))
        cronfile = os.path.join(stub, "crontab.out")
        with open(cronfile, "w") as f:
            f.write("")
        with open(os.path.join(stub, "crontab"), "w") as f:
            f.write(self._CRONTAB_DISCARD_STUB)
        os.chmod(os.path.join(stub, "crontab"), 0o755)
        env = dict(os.environ, PATH=stub + ":/usr/bin:/bin",
                   CRONFILE=cronfile)
        out = subprocess.run(["/bin/bash", "-c", script],
                             capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertNotIn("SURVIVED", out.stdout)
        self.assertIn("校验失败", out.stderr)
        self.assertTrue(os.path.exists(failed_marker), "失败标记文件应落盘")
        with open(failed_marker) as f:
            self.assertIn("oracle_traffic_guard.py", f.read())

    def test_watchdog_cron_uses_guard_not_ultimate(self):
        # P0-14：看门狗 cron 装 guard.py，不再装已删的 ultimate.py。
        self.assertIn("/usr/local/bin/oracle_traffic_guard.py check",
                      self.text)
        self.assertNotIn("oracle_traffic_ultimate", self.text)

    def test_apt_lock_released_before_wait(self):
        # DD 提速（v2.43.2）：等锁之前先停掉占锁的自动更新（本脚本自己
        # 也要装 unattended-upgrades），让 wait_for_apt 跳过或大幅缩短；
        # 停失败忽略错误，wait_for_apt 兜底仍在（锁还在就等）。
        text = self.text
        stop_idx = text.index("systemctl stop unattended-upgrades")
        wait_idx = text.index("wait_for_apt || true")
        self.assertLess(stop_idx, wait_idx,
                        "停占锁服务必须在 wait_for_apt 调用之前")
        self.assertIn("systemctl stop unattended-upgrades "
                      "2>/dev/null || true", text)
        self.assertIn("systemctl stop apt-daily.timer "
                      "apt-daily-upgrade.timer 2>/dev/null || true", text)
        self.assertIn("wait_for_apt() {", text)
        self.assertIn("waited", text)

    def test_unattended_upgrades_guarded_and_timers_enabled(self):
        self.assertIn('[ -f "$UUA_CONF" ]', self.text)
        self.assertIn("apt-daily.timer", self.text)
        self.assertIn("apt-daily-upgrade.timer", self.text)
        self.assertIn("systemctl restart unattended-upgrades 2>/dev/null ||",
                      self.text)

    def test_fail2ban_failure_does_not_abort_script(self):
        self.assertIn("systemctl restart fail2ban ||", self.text)

    def test_bbr_module_persisted_to_systemd_location(self):
        self.assertIn("/etc/modules-load.d/mbot-bbr.conf", self.text)
        # 旧的 /etc/modules 只在文件存在时才追加（非 Debian 系不建）。
        self.assertIn('[ -f /etc/modules ]', self.text)

    def test_wait_for_apt_survives_missing_fuser(self):
        self.assertIn("command -v fuser", self.text)


class TestNginxAutoUpdateScript(unittest.TestCase):

    def setUp(self):
        self.text = _read(NGINX_UPD)

    def test_bash_syntax(self):
        rc = subprocess.run(["bash", "-n", NGINX_UPD]).returncode
        self.assertEqual(rc, 0)

    def test_repo_branches_on_os_id(self):
        # 以前写死 .../packages/mainline/debian，Ubuntu 机器会把 noble
        # 写进 debian 仓库行，apt update 直接 404。
        self.assertIn("https://nginx.org/packages/mainline/debian",
                      self.text)
        self.assertIn("https://nginx.org/packages/mainline/ubuntu",
                      self.text)
        self.assertIn('case "$OS_ID" in', self.text)
        self.assertNotRegex(self.text, r'REPO_URL="https://nginx\.org'
                            r'/packages/mainline/debian"\s*$')

    def test_unsupported_distro_skips_without_writing_repo(self):
        self.assertIn("SKIP: 不支持的发行版", self.text)

    def test_coraza_only_upgraded_when_available(self):
        self.assertIn("apt-cache policy libnginx-mod-http-coraza",
                      self.text)
        self.assertIn("CORAZA_PKGS", self.text)
        self.assertIn("只升级 nginx", self.text)

    def test_missing_gpg_fails_loudly(self):
        self.assertIn("command -v gpg", self.text)


class TestXrayAutoUpdateScript(unittest.TestCase):

    def setUp(self):
        self.text = _read(XRAY_UPD)

    def test_bash_syntax(self):
        rc = subprocess.run(["bash", "-n", XRAY_UPD]).returncode
        self.assertEqual(rc, 0)

    def test_no_distro_specific_assumptions(self):
        # 只用 curl/unzip|python3/sha256sum/systemctl，全发行版通用。
        self.assertNotIn("apt-get", self.text)
        self.assertNotIn("os-release", self.text)
        self.assertNotIn("grep -oP", self.text)


class TestGuardSshPortDetection(unittest.TestCase):
    """oracle_traffic_guard.py：sshd -T 与 drop-in。"""

    def setUp(self):
        self.mod = _load_py(GUARD_PATH, "guard_xdistro_tpl")

    def test_sshd_t_beats_config_file(self):
        def fake_run(argv):
            if argv[0] == "ss":
                return 1, "", ""
            if argv[0] == "sshd":
                return 0, "port 2022\n", ""
            return 1, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run):
            self.assertEqual(self.mod.detect_ssh_port(), 2022)

    def test_dropin_beats_main_config(self):
        real_open = open
        with tempfile.NamedTemporaryFile(
                "w", suffix=".conf", delete=False) as f:
            f.write("Port 3333\n")
            dropin = f.name
        with tempfile.NamedTemporaryFile(
                "w", suffix=".conf", delete=False) as f:
            f.write("Port 2222\n")
            main = f.name
        try:
            fake_glob = MagicMock()
            fake_glob.glob.return_value = [dropin]

            def fake_open(path, **kw):
                if path == dropin:
                    return real_open(dropin, **kw)
                if path == "/etc/ssh/sshd_config":
                    return real_open(main, **kw)
                return real_open(path, **kw)

            with patch.object(self.mod, "run_cmd_argv",
                              return_value=(1, "", "")), \
                    patch.object(self.mod, "glob", fake_glob), \
                    patch("builtins.open", side_effect=fake_open):
                self.assertEqual(self.mod.detect_ssh_port(), 3333)
        finally:
            os.unlink(dropin)
            os.unlink(main)


class TestGuardIpv6OnlyGeo(unittest.TestCase):
    """oracle_traffic_guard.py：纯 IPv6 主机上 -4 失败要回落。"""

    def setUp(self):
        self.mod = _load_py(GUARD_PATH, "guard_xdistro_tpl")

    def test_ip_lookup_falls_back_without_dash4(self):
        calls = []

        def fake_run(argv):
            calls.append(argv)
            if "-4" in argv:
                return 1, "", ""
            if argv[-1] == "https://api.ipify.org":
                return 0, "2001:db8::1", ""
            if "geoip" in argv[-1]:
                return 0, '{"country": "Singapore", "city": "Singapore"}', ""
            return 1, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run):
            ip, geo = self.mod.get_ip_and_geo()
        self.assertEqual(ip, "2001:db8::1")
        self.assertIn("Singapore", geo)
        self.assertTrue(any("-4" not in c for c in calls))


class TestGuardFailClosed(unittest.TestCase):
    """oracle_traffic_guard.py：无 iptables 时熔断拒绝生效。"""

    def setUp(self):
        self.mod = _load_py(GUARD_PATH, "guard_xdistro_tpl")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._dir_patch = patch.object(
            self.mod, "STATE_DIR", self._tmp.name)
        self._dir_patch.start()
        self.addCleanup(self._dir_patch.stop)
        self._state_patch = patch.object(
            self.mod, "CIRCUIT_STATE_FILE",
            os.path.join(self._tmp.name, "circuit_broken"))
        self._state_patch.start()
        self.addCleanup(self._state_patch.stop)

    def test_ensure_chain_false_when_iptables_missing(self):
        with patch.object(self.mod, "run_cmd_argv",
                          return_value=(127, "", "not found")):
            self.assertFalse(self.mod.ensure_chain())
            self.assertFalse(self.mod.ensure_chain6())

    def test_ensure_chain_true_when_commands_succeed(self):
        with patch.object(self.mod, "run_cmd_argv",
                          return_value=(0, "", "")):
            self.assertTrue(self.mod.ensure_chain())
            self.assertTrue(self.mod.ensure_chain6())

    def test_trip_refuses_without_iptables(self):
        commands = []
        with patch.object(self.mod, "run_cmd_argv",
                          side_effect=lambda a: (127, "", "not found")
                          if a[0] in ("iptables", "ip6tables")
                          else (0, "", "")), \
                patch.object(self.mod, "send_bark_notification") as bark:
            result = self.mod.trip_circuit_breaker("测试")
        self.assertFalse(result)
        # 没下任何 DROP，也没写熔断状态文件，不谎报已熔断。
        self.assertFalse(os.path.exists(
            os.path.join(self._tmp.name, "circuit_broken")))
        bark.assert_not_called()

    def test_trip_still_works_with_iptables(self):
        commands = []

        def fake_run(argv):
            commands.append(argv)
            return 0, "", ""

        with patch.object(self.mod, "run_cmd_argv", side_effect=fake_run), \
                patch.object(self.mod, "detect_ssh_port",
                             return_value=DD_SSH_PORT), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, 2.0)), \
                patch.object(self.mod, "send_bark_notification"):
            self.assertTrue(self.mod.trip_circuit_breaker("测试"))
        self.assertTrue(any(c[-2:] == ["-j", "DROP"] for c in commands))

    def test_firewall_backend_reports_missing(self):
        with patch("shutil.which", return_value=None):
            self.assertIsNone(self.mod.firewall_backend())
        with patch("shutil.which", return_value="/usr/sbin/iptables"):
            self.assertEqual(self.mod.firewall_backend(), "iptables")

    def test_check_traffic_skips_trip_without_chain(self):
        state_file = os.path.join(self._tmp.name, "state.json")
        with patch.object(self.mod, "STATE_FILE", state_file), \
                patch.object(self.mod, "get_monthly_tx_bytes",
                             return_value=int(250 * (1024 ** 3))), \
                patch.object(self.mod, "OVER_LIMIT_MODE", 0), \
                patch.object(self.mod, "ensure_chain",
                             return_value=False), \
                patch.object(self.mod, "ensure_chain6",
                             return_value=False), \
                patch.object(self.mod, "get_ip_and_geo",
                             return_value=("203.0.113.10", "新加坡")), \
                patch.object(self.mod, "get_monthly_rx_tx_gb",
                             return_value=(1.0, 250.0)), \
                patch.object(self.mod, "send_bark_notification"), \
                patch.object(self.mod, "trip_circuit_breaker") as trip:
            self.mod.check_traffic()
        trip.assert_not_called()


class TestMonitoringCrossDistro(unittest.TestCase):

    def test_ensure_vnstat_branches_on_os_release(self):
        from tgbot import monitoring as mon
        cmd = mon.guard_ensure_vnstat_command()
        # 旧断言保留：apt 分支原文一个不少。
        self.assertIn("command -v", cmd)
        self.assertIn("vnstat python3 curl", cmd)
        self.assertIn("exit 0", cmd)
        self.assertIn("DEBIAN_FRONTEND=noninteractive apt-get update", cmd)
        self.assertIn("apt-get install -y vnstat python3 curl", cmd)
        self.assertIn("systemctl enable --now vnstat", cmd)
        # 新分支：按 ID/ID_LIKE 选包管理器，未知发行版明确报错。
        self.assertIn("/etc/os-release", cmd)
        self.assertIn("*debian*)", cmd)
        self.assertIn("dnf install -y vnstat python3 curl", cmd)
        self.assertIn("pacman -Sy --noconfirm vnstat python curl", cmd)
        self.assertIn("zypper --non-interactive install -y", cmd)
        self.assertIn("GUARD-ERROR unsupported-distro", cmd)

    def test_block_command_reports_missing_iptables(self):
        from tgbot import monitoring as mon
        cmd = mon.guard_block_command()
        self.assertIn("GUARD-NO-IPTABLES", cmd)
        self.assertIn("command -v iptables", cmd)
        # 旧断言保留。
        self.assertIn("TRAFFIC_GUARD", cmd)
        self.assertIn('--sport "$SSH_PORT"', cmd)
        self.assertIn('-o "$IF" -j DROP', cmd)
        self.assertIn("GUARD-BLOCKED", cmd)

    def test_ssh_port_detect_uses_sshd_t_and_dropins(self):
        from tgbot import monitoring as mon
        self.assertIn("sshd -T", mon._GUARD_SSH_PORT_DETECT)
        self.assertIn("/etc/ssh/sshd_config.d/*.conf",
                      mon._GUARD_SSH_PORT_DETECT)


class TestBootFormCloudInitDualSshService(unittest.TestCase):
    """cloud-init 的 runcmd 里 ssh/sshd 两个服务名都试（回归）。"""

    def test_reload_tries_both_service_names(self):
        from tgbot import boot_form as bf
        data = bf.build_user_data("Ab1!xxxx", None)
        self.assertIn("systemctl reload ssh || systemctl reload sshd",
                      data)


if __name__ == "__main__":
    unittest.main()
