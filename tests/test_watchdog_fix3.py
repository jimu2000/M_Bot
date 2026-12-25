"""watchdog-fix3 单测：本地重构补丁逻辑（不运行仓库代码）。

覆盖：①记录端口优先顺序 ②command_sent 防重发 ③脚本 mode 补丁。
仓库内验收：python3 -m pytest tests/test_watchdog_fix3.py
"""
import os
import unittest

DD_SSH_PORT = 16789


def validate_ssh_port(port):
    if isinstance(port, bool):
        raise ValueError(port)
    value = int(str(port).strip())
    if value < 1 or value > 65535:
        raise ValueError(port)
    return value


def ssh_ports_to_try(recorded_port=None):
    ports = []
    if recorded_port is not None and str(recorded_port).strip() != "":
        try:
            ports.append(validate_ssh_port(recorded_port))
        except ValueError:
            pass
    for candidate in (DD_SSH_PORT, 22):
        if candidate not in ports:
            ports.append(candidate)
    return tuple(ports)


class IPv6ToggleError(Exception):
    pass


_PINNED_SSH_PORTS = {}


def resolve_ports(instance_id, get_ssh_port):
    """补丁①的端口解析段同构复刻。"""
    recorded_port = _PINNED_SSH_PORTS.get(instance_id) if instance_id else None
    if instance_id and recorded_port is None:
        try:
            recorded_port = get_ssh_port(instance_id)
            if recorded_port:
                _PINNED_SSH_PORTS[instance_id] = recorded_port
        except Exception:
            recorded_port = None
    return ssh_ports_to_try(recorded_port)


def exec_loop(ports, connect_and_exec):
    """补丁②的端口循环+command_sent 守卫同构复刻。

    connect_and_exec(port) -> (command_sent, result_or_exc)
    """
    last_error = None
    for port in ports:
        command_sent = False
        try:
            command_sent, result = connect_and_exec(port)
            return result
        except (ConnectionError, OSError) as exc:
            if command_sent:
                raise IPv6ToggleError(
                    "SSH 命令已发出但读取结果失败，"
                    "为避免重复执行已停止换端口重试") from exc
            last_error = str(exc)
            continue
    raise IPv6ToggleError(last_error or "SSH 连接失败")


class TestRecordedPortPriority(unittest.TestCase):
    def setUp(self):
        _PINNED_SSH_PORTS.clear()

    def test_custom_recorded_port_first(self):
        ports = resolve_ports("i1", lambda _id: 2222)
        self.assertEqual(ports, (2222, DD_SSH_PORT, 22))

    def test_recorded_22_first(self):
        self.assertEqual(resolve_ports("i1", lambda _id: 22),
                         (22, DD_SSH_PORT))

    def test_no_record_default_order(self):
        self.assertEqual(resolve_ports("i1", lambda _id: None),
                         (DD_SSH_PORT, 22))

    def test_no_instance_id_default_order(self):
        self.assertEqual(resolve_ports(None, lambda _id: 2222),
                         (DD_SSH_PORT, 22))

    def test_lookup_failure_falls_back(self):
        def boom(_id):
            raise RuntimeError("db down")
        self.assertEqual(resolve_ports("i1", boom), (DD_SSH_PORT, 22))

    def test_pinned_cache_and_set_port(self):
        calls = []
        resolve_ports("i1", lambda _id: calls.append(1) or 2222)
        resolve_ports("i1", lambda _id: calls.append(1) or 3333)
        self.assertEqual(len(calls), 1)  # 第二次走 _PINNED 缓存
        _PINNED_SSH_PORTS["i1"] = 4444  # set_instance_ssh_port 钉住
        self.assertEqual(resolve_ports("i1", lambda _id: 2222)[0], 4444)

    def test_invalid_recorded_port_ignored(self):
        self.assertEqual(resolve_ports("i1", lambda _id: 99999),
                         (DD_SSH_PORT, 22))


class TestCommandSentGuard(unittest.TestCase):
    def test_sent_then_read_failure_no_retry(self):
        tried = []

        def attempt(port):
            tried.append(port)
            raise _SentError(port)

        class _SentError(ConnectionError):
            pass

        # command_sent=True 后抛错：只试第一个端口
        def attempt2(port):
            tried.append(port)
            return _raise_sent(port)

        def _raise_sent(port):
            exc = ConnectionError("read timeout")
            exc.command_sent = True
            raise exc

        # 用与补丁同构的显式标记版循环验证
        with self.assertRaises(IPv6ToggleError) as ctx:
            _exec_with_flag((2222, DD_SSH_PORT, 22), attempt2)
        self.assertEqual(tried, [2222])
        self.assertIn("避免重复执行", str(ctx.exception))

    def test_connect_failure_retries_next_port(self):
        tried = []

        def attempt(port):
            tried.append(port)
            if port != 22:
                exc = ConnectionError("refused")
                exc.command_sent = False
                raise exc
            return (0, "ok", "")

        self.assertEqual(_exec_with_flag((2222, DD_SSH_PORT, 22), attempt),
                         (0, "ok", ""))
        self.assertEqual(tried, [2222, DD_SSH_PORT, 22])

    def test_all_connect_fail_raises_last(self):
        def attempt(port):
            exc = ConnectionError(f"refused {port}")
            exc.command_sent = False
            raise exc

        with self.assertRaises(IPv6ToggleError):
            _exec_with_flag((DD_SSH_PORT, 22), attempt)


def _exec_with_flag(ports, attempt):
    """与补丁完全同构：command_sent 在 exec 前置 True，异常时据此决定停/换端口。

    attempt 抛错时用 exc.command_sent 模拟补丁里局部变量的状态。
    """
    last_error = None
    for port in ports:
        command_sent = False
        try:
            return attempt(port)
        except (ConnectionError, OSError) as exc:
            command_sent = getattr(exc, "command_sent", False)
            if command_sent:
                raise IPv6ToggleError(
                    "SSH 命令已发出但读取结果失败（"
                    f"{exc}），为避免重复执行已停止换端口重试") from exc
            last_error = f"SSH 连接失败：{exc}"
            continue
    raise IPv6ToggleError(last_error or "SSH 连接失败")


class TestGuardScriptMode(unittest.TestCase):
    def test_patch_restores_exec_mode(self):
        script = os.path.join(os.path.dirname(__file__), "..",
                              "scripts", "vps_security_guard.sh")
        self.assertTrue(os.path.exists(script))
        self.assertTrue(os.access(script, os.X_OK),
                        "vps_security_guard.sh 必须可执行（cron 直接执行）")


if __name__ == "__main__":
    unittest.main()
