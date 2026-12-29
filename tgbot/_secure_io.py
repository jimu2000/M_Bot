#!/usr/bin/env python3
"""Bot 侧安全写盘 / 脱敏共用助手（审计修复 S3/S4 共用）。

只做三件事，不碰业务逻辑：
  - 原子写盘：mkstemp（随机临时名，不用固定 .tmp）+ os.replace，
    目标文件 0600；chmod 失败抛错，不静默吞掉。
  - 目录权限：新建数据目录 mode 0700；已存在但权限过宽时收紧并告警。
  - 日志脱敏：OCID / IPv4 / Token 形态的值在写入任务日志、
    通知摘要与审计日志前先过滤掉。
"""

import json
import logging
import os
import re
import tempfile
import time

logger = logging.getLogger(__name__)

# Stale-temp cleanup: temp files older than this are removed at startup.
# 过期临时文件清理：超过这个时间（秒）的临时文件在启动时删掉。
STALE_TMP_MAX_AGE_SECONDS = 86400
# Temp-file name prefixes created by mkstemp in this codebase
# (plus the legacy fixed ".tmp" suffix). mkstemp 临时文件名前缀
# （加旧的固定 ".tmp" 后缀）。
STALE_TMP_PREFIXES = (".mbot-", ".cf-config-", ".task-", ".bark-",
                      ".paid-", ".monitor-")
_OCID_RE = re.compile(r"ocid1\.[A-Za-z0-9._\-]+")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# token=xxx / api_key=xxx / "key": "xxx" 一类键值形态（值里含空白或
# 引号时只吞到分隔符为止，不跨行）。
_SECRET_KV_RE = re.compile(
    r"((?:token|api[_-]?key|password|passwd|secret|bearer)"
    r"\s*[:=]\s*[\"']?)([^\s\"',}\]]+)",
    re.IGNORECASE)
# Authorization 头标准形态 "Bearer <token>"（空格分隔、无 :=）：
# 上面的键值正则匹配不到，日志里出现即原样泄漏（审计实测）。
_BEARER_RE = re.compile(r"(bearer\s+)([^\s\"',}\]]+)", re.IGNORECASE)
# IPv6：完整 8 组与含 :: 压缩形式（同 mcp_server._redact，C-06）；
# 压缩形式要求含 ::，不误伤 "12:34:56" 时间写法。
_IPV6_RE = re.compile(
    r"(?<![0-9A-Fa-f:])(?:"
    r"(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}"
    r"|(?:[0-9A-Fa-f]{1,4}:)*[0-9A-Fa-f]{0,4}"
    r"::(?:[0-9A-Fa-f]{1,4}:)*[0-9A-Fa-f]{1,4}"
    r"|(?:[0-9A-Fa-f]{1,4}:)+:"
    r")(?![0-9A-Fa-f:])")


def _rust_op(op, payload, python_fn, extract):
    """state-file 纯判定双跑入口（桥不可用时纯 Python，见 _WIRING）。"""
    try:
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch("state-file", op, payload, python_fn,
                                extract)


def atomic_write_text(path, text, mode=0o600):
    """原子写文本文件：mkstemp + os.replace，目标权限 mode。

    chmod 失败抛 OSError（调用方决定是告警还是失败，不静默吞）。
    失败时清掉残留临时文件。
    """
    def _py_plan():
        parent = os.path.dirname(path)
        return [parent, parent or ".", mode]

    # 纯计划（父目录/临时目录/mode）可经 Rust 双跑；路径形态与
    # Python dirname 不一致（尾斜杠、//、. / .. 基名）或 mode 含
    # 组/其他位（Rust 判 mode_too_wide、Python 允许）时只走 Python。
    if (isinstance(path, str) and path and not path.endswith("/")
            and "//" not in path
            and os.path.basename(path) not in ("", ".", "..")
            and not any(ord(c) < 0x20 or ord(c) == 0x7F for c in path)
            and type(mode) is int and 0 <= mode <= 0o700
            and not mode & 0o077):
        parent, temp_dir, file_mode = _rust_op(
            "atomic_write_plan", {"path": path, "mode": mode}, _py_plan,
            lambda r: [r["parent"], r["temp_dir"], r["file_mode"]])
    else:
        parent, temp_dir, file_mode = _py_plan()
    if parent:
        os.makedirs(parent, mode=0o700, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=temp_dir, prefix=".mbot-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp_path, path)
    except BaseException:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise
    os.chmod(path, file_mode)


def atomic_write_json(path, data, mode=0o600):
    """原子写 JSON 文件（同 atomic_write_text，内容先 json.dumps）。"""
    atomic_write_text(
        path, json.dumps(data, ensure_ascii=False, indent=2), mode=mode)


def ensure_dir_mode(path, mode=0o700):
    """新建目录用 mode；已存在但权限过宽（组/其他可读）时收紧并告警。

    失败只记 warning，不抛异常（目录权限收紧失败不应拖垮启动）。
    """
    if not path:
        return
    os.makedirs(path, mode=mode, exist_ok=True)
    try:
        current = os.stat(path).st_mode & 0o777
    except OSError:
        return
    # 纯判定：目录只收紧 mask 外的位（file_mode_plan kind=dir）。
    if type(mode) is int and 0 <= mode <= 0o777:
        action = _rust_op(
            "file_mode_plan",
            {"kind": "dir", "exists": True, "current_mode": current,
             "expected_mode": mode},
            lambda: "chmod" if current & ~mode else "none",
            lambda r: r["action"])
    else:
        action = "chmod" if current & ~mode else "none"
    if action == "chmod":
        try:
            os.chmod(path, mode)
            logger.warning("数据目录权限过宽已收紧：%s (%o -> %o)",
                           path, current, mode)
        except OSError:
            logger.warning("数据目录权限收紧失败：%s (%o)，请手动 chmod %o",
                           path, current, mode)


def audit_file_mode(path, expected=0o600):
    """启动自检：文件存在但权限不是 expected 时告警并尝试收紧。

    返回 True 表示权限已是 expected（或文件不存在，无需检查）；
    收紧失败返回 False（调用方记日志，不抛异常）。
    """
    if not path or not os.path.exists(path):
        return True
    try:
        current = os.stat(path).st_mode & 0o777
    except OSError:
        return False
    # 纯判定：文件 mode 精确等于 expected 才不收紧（kind=file）。
    if type(expected) is int and 0 <= expected <= 0o777:
        action = _rust_op(
            "file_mode_plan",
            {"kind": "file", "exists": True, "current_mode": current,
             "expected_mode": expected},
            lambda: "none" if current == expected else "chmod",
            lambda r: r["action"])
    else:
        action = "none" if current == expected else "chmod"
    if action == "none":
        return True
    logger.warning("敏感文件权限不是 %o：%s（当前 %o），正在收紧",
                   expected, path, current)
    try:
        os.chmod(path, expected)
    except OSError:
        logger.warning("敏感文件权限收紧失败：%s，请手动 chmod %o",
                       path, expected)
        return False
    return True


def cleanup_stale_temp_files(directory, max_age_seconds=None,
                             prefixes=STALE_TMP_PREFIXES):
    """清理数据目录下过期的临时文件（mkstemp 残留与旧 .tmp 文件）。

    只删顶层文件（不递归），只删前缀命中或以 .tmp 结尾、且
    mtime 超过 max_age_seconds 的文件；返回删掉的数量。
    """
    if not directory or not os.path.isdir(directory):
        return 0
    max_age = (STALE_TMP_MAX_AGE_SECONDS if max_age_seconds is None
               else max_age_seconds)
    now = time.time()
    cutoff = now - max_age
    try:
        names = os.listdir(directory)
    except OSError:
        return 0
    # 先扫描（IO 留 Python），再纯判定要删的名单（stale_temp_plan
    # 双跑），最后 Python 逐个 unlink。扫描与删除之间文件被换掉的
    # 窗口与旧实现同级（旧实现也是 stat 后 unlink 非原子）。
    entries = []
    for name in names:
        path = os.path.join(directory, name)
        try:
            is_file = os.path.isfile(path)
            mtime = os.stat(path).st_mtime if is_file else 0.0
        except OSError:
            continue
        entries.append({"name": name, "mtime": mtime,
                        "is_file": is_file})

    def _py_remove():
        return [e["name"] for e in entries
                if e["is_file"] and e["mtime"] < cutoff
                and (e["name"].endswith(".tmp")
                     or e["name"].startswith(prefixes))]

    # Rust 语义差异守卫：cutoff 按毫秒取整（mtime 距 cutoff <1ms
    # 时只走 Python）、空前缀（Python startswith("") 恒真、Rust
    # 忽略）、控制字符文件名（Rust 判非顶层）、负 max_age。
    if (isinstance(prefixes, (tuple, list))
            and isinstance(max_age, (int, float))
            and not isinstance(max_age, bool) and max_age >= 0
            and all(isinstance(p, str) and p for p in prefixes)
            and all("/" not in e["name"]
                    and not any(ord(c) < 0x20 or ord(c) == 0x7F
                                for c in e["name"])
                    and abs(e["mtime"] - cutoff) >= 0.001
                    for e in entries)):
        remove = _rust_op(
            "stale_temp_plan",
            {"entries": entries, "now": now,
             "max_age_seconds": max_age,
             "prefixes": list(prefixes)},
            _py_remove, lambda r: r["remove"])
    else:
        remove = _py_remove()
    removed = 0
    for name in remove:
        try:
            os.unlink(os.path.join(directory, name))
            removed += 1
        except OSError:
            continue
    if removed:
        logger.info("已清理 %s 下 %d 个过期临时文件", directory, removed)
    return removed


def redact_sensitive_text(text):
    """脱敏一段文本：OCID 只留后 4 位，IPv4 与 Token/密码键值打码。

    只做形态过滤，不识别业务语义；无敏感形态时原文返回。
    """
    if not text:
        return text
    text = _OCID_RE.sub(lambda m: "ocid1.…%s" % m.group(0)[-4:], text)
    text = _IPV4_RE.sub("203.0.113.x", text)
    text = _IPV6_RE.sub("2001:db8::x", text)
    text = _SECRET_KV_RE.sub(r"\1[已脱敏]", text)
    text = _BEARER_RE.sub(r"\1[已脱敏]", text)
    return text
