"""Rust 执行核桥（第一批：batch112 mbot_config / batch114 i18n 纯函数）。

开关 MBOT_RUST_EXEC=off（默认）/shadow/on，未知值按 off。
MBOT_RUST_EXEC_MODULES 未设=全部已接线模块；设了则只放行列出的，
空字符串=不放行任何模块（fail-closed），未知/空段/重复条目忽略并告警。
shadow 双跑以 Python 结果为准，不一致只告警（限频、只记哈希不记原文）；
on 以 Rust 结果为准，任何失败回退 Python。副作用永远只由 Python 产生：
Rust result 出现 calls/logs 标记或结构不符一律拒绝并回退。
"""
import hashlib
import json
import logging
import os
import selectors
import signal
import subprocess
import threading
import time

log = logging.getLogger("mbot.rust_bridge")

_INSTALL_ROOT = os.path.dirname(os.path.abspath(__file__))
_STDIN_CAP = 1024 * 1024
_STDOUT_CAP = 1024 * 1024
_STDERR_CAP = 64 * 1024
_TIMEOUT_ON = 2.0
_TIMEOUT_SHADOW = 0.5

# 模块 -> rust-bin 内二进制名（白名单映射，禁止 cwd/PATH 查找、禁止 env 覆盖路径）
_BINARIES = {
    "batch112": "batch112-core",
    "batch114": "batch114-core",
}
# 每模块只放行已接线的纯函数 op
_OPS = {
    "batch112": {"parse_config_bool", "parse_chat_value",
                 "clean_config_value", "unquote_env_value"},
    "batch114": {"normalize_lang", "translate_text"},
}

_shadow_sem = threading.BoundedSemaphore(2)
_log_lock = threading.Lock()
_log_last = {}
_shadow_rate_lock = threading.Lock()
_shadow_last = [0.0]


def _warn_rate_limited(key, msg, *args):
    now = time.monotonic()
    with _log_lock:
        if now - _log_last.get(key, 0.0) < 60.0:
            return
        _log_last[key] = now
    log.warning(msg, *args)


def mode():
    raw = os.environ.get("MBOT_RUST_EXEC", "off").strip().lower()
    if raw in ("off", "shadow", "on"):
        return raw
    _warn_rate_limited("mode", "MBOT_RUST_EXEC 未知值 %r，按 off 处理", raw)
    return "off"


def _modules():
    raw = os.environ.get("MBOT_RUST_EXEC_MODULES")
    if raw is None:
        return set(_BINARIES)
    allowed = set()
    for part in raw.split(","):
        name = part.strip()
        if not name:
            continue
        if name not in _BINARIES:
            _warn_rate_limited("mod:" + name,
                               "MBOT_RUST_EXEC_MODULES 未知模块 %r，已忽略", name)
            continue
        allowed.add(name)
    return allowed


def _binary_path(module):
    name = _BINARIES.get(module)
    if not name:
        return None
    bin_dir = os.path.realpath(os.path.join(_INSTALL_ROOT, "rust-bin"))
    path = os.path.realpath(os.path.join(bin_dir, name))
    # 软链解析后仍须在 rust-bin 内
    if os.path.dirname(path) != bin_dir:
        _warn_rate_limited("path:" + module, "rust 二进制路径逃逸 rust-bin: %s", module)
        return None
    if not os.path.isfile(path) or not os.access(path, os.X_OK):
        return None
    return path


def _hash(data):
    return hashlib.sha256(data).hexdigest()[:12]


def _run(module, op, payload, timeout):
    """跑 Rust 二进制，返回 result dict 或 None（任何失败）。"""
    path = _binary_path(module)
    if path is None:
        return None
    body = json.dumps({"schema_version": 1, "op": op, "input": payload},
                      ensure_ascii=False).encode("utf-8")
    if len(body) > _STDIN_CAP:
        _warn_rate_limited("stdin:" + module, "rust stdin 超 1MiB，%s/%s 回退", module, op)
        return None
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
    try:
        proc = subprocess.Popen(
            [path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, shell=False, env=env,
            cwd=os.path.dirname(path), start_new_session=True)
    except OSError as exc:
        _warn_rate_limited("spawn:" + module, "rust 启动失败 %s: %s", module, exc)
        return None
    out, err = bytearray(), bytearray()
    deadline = time.monotonic() + timeout
    sel = selectors.DefaultSelector()
    for stream, buf, cap in ((proc.stdout, out, _STDOUT_CAP),
                             (proc.stderr, err, _STDERR_CAP)):
        os.set_blocking(stream.fileno(), False)
        sel.register(stream, selectors.EVENT_READ, (buf, cap))
    oversize = False
    try:
        proc.stdin.write(body)
        proc.stdin.close()
        while sel.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(path, timeout)
            for key, _ in sel.select(remaining):
                buf, cap = key.data
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    sel.unregister(key.fileobj)
                    continue
                buf += chunk
                if len(buf) > cap:
                    oversize = True
                    raise subprocess.TimeoutExpired(path, timeout)
        proc.wait(timeout=max(0.1, deadline - time.monotonic()))
    except (subprocess.TimeoutExpired, OSError, BrokenPipeError) as exc:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
        _warn_rate_limited(
            "run:%s:%s" % (module, op),
            "rust 调用失败 %s/%s oversize=%s err_len=%d err_hash=%s: %s",
            module, op, oversize, len(err), _hash(bytes(err)), type(exc).__name__)
        return None
    finally:
        sel.close()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                stream.close()
            except Exception:
                pass
    if proc.returncode != 0:
        _warn_rate_limited("rc:%s:%s" % (module, op),
                           "rust 非零退出 %s/%s rc=%s err_len=%d err_hash=%s",
                           module, op, proc.returncode, len(err), _hash(bytes(err)))
        return None
    try:
        doc = json.loads(bytes(out).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        _warn_rate_limited("json:%s:%s" % (module, op),
                           "rust 输出非 JSON %s/%s out_hash=%s", module, op, _hash(bytes(out)))
        return None
    if not isinstance(doc, dict) or doc.get("ok") is not True \
            or not isinstance(doc.get("result"), dict):
        _warn_rate_limited("env:%s:%s" % (module, op),
                           "rust 信封不符 %s/%s out_hash=%s", module, op, _hash(bytes(out)))
        return None
    return doc["result"]


def _has_side_effect_markers(obj, depth=0):
    if depth > 8:
        return True
    if isinstance(obj, dict):
        if "calls" in obj or "logs" in obj:
            return True
        return any(_has_side_effect_markers(v, depth + 1) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_side_effect_markers(v, depth + 1) for v in obj)
    return False


# result 深校验：每 op 允许键与值类型，防类型漂移/副作用标记带出
_RESULT_SPEC = {
    ("batch112", "parse_config_bool"): {"ok": bool, "value": bool},
    ("batch112", "parse_chat_value"): {"ok": bool, "value": (int, str)},
    ("batch112", "clean_config_value"): {"ok": bool, "value": str},
    ("batch112", "unquote_env_value"): {"ok": bool, "value": str},
    ("batch114", "normalize_lang"): {"ok": bool, "lang": (str, type(None)),
                                     "normalized": bool},
    ("batch114", "translate_text"): {"ok": bool, "text": str, "lang": str,
                                     "formatted": bool, "source": str},
}


def _validate(module, op, result):
    spec = _RESULT_SPEC.get((module, op))
    if spec is None or _has_side_effect_markers(result):
        return False
    if set(result) != set(spec) or result.get("ok") is not True:
        return False
    for key, types in spec.items():
        value = result[key]
        # bool 是 int 子类，int 字段不接受 bool
        if types is int or (isinstance(types, tuple) and int in types):
            if isinstance(value, bool):
                return False
        if not isinstance(value, types):
            return False
    if (module, op) == ("batch114", "normalize_lang") \
            and result["lang"] not in ("zh", "en", None):
        return False
    return True


def dispatch(module, op, payload, python_fn, extract):
    """纯函数双跑入口。python_fn() 返回 Python 结果；extract(result) 取 Rust 值。"""
    current = mode()
    if current == "off" or module not in _modules() or op not in _OPS.get(module, ()):
        return python_fn()
    if current == "shadow":
        result_py = python_fn()
        # shadow 并发闸 + 全局限频（≥100ms 间隔），忙则跳过，绝不拖慢生产
        now = time.monotonic()
        with _shadow_rate_lock:
            if now - _shadow_last[0] < 0.1:
                return result_py
            _shadow_last[0] = now
        if not _shadow_sem.acquire(blocking=False):
            return result_py
        try:
            result = _run(module, op, payload, _TIMEOUT_SHADOW)
        finally:
            _shadow_sem.release()
        if result is not None and _validate(module, op, result):
            try:
                rust_value = extract(result)
            except Exception:
                rust_value = None
            if rust_value != result_py:
                _warn_rate_limited(
                    "diff:%s:%s" % (module, op),
                    "rust shadow 不一致 %s/%s py_hash=%s rust_hash=%s",
                    module, op,
                    _hash(json.dumps(result_py, ensure_ascii=False, default=str).encode()),
                    _hash(json.dumps(rust_value, ensure_ascii=False, default=str).encode()))
        return result_py
    # on
    result = _run(module, op, payload, _TIMEOUT_ON)
    if result is not None and _validate(module, op, result):
        try:
            return extract(result)
        except Exception:
            pass
    return python_fn()
