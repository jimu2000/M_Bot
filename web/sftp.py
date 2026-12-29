#!/usr/bin/env python3
"""SFTP 文件面板后端（阶段 3b）。

复用 web.ssh 的 SSH 会话：从 session.client.get_transport() 用
paramiko.SFTPClient.from_transport(transport) 开 SFTP 会话，每个 SSH
会话缓存一个 SFTPClient（存在 manager 记录的 entry["sftp"] 里，SSH
会话关闭时由 web.ssh.close_session 一并关闭）。

安全（硬性要求）：
  - 所有路径必须先过 resolve_safe_path() 校验，限定在家目录内，
    绝不信任前端传来的路径；符号链接先用 sftp.normalize() 解析
    真实路径再校验，跳出家目录的拒绝访问。
  - 上传 / 在线编辑有大小上限；编辑只允许文本扩展名（或无扩展名）。

分块上传（阶段 5 工作包 E，/sftp/upload* 风格）：
  init -> chunk（多轮）-> complete，另有 progress 查询与 cancel 取消。
  分块暂存 DATA_DIR/sftp_uploads/{uploadId}/，complete 成功或 cancel
  后清理；超期（UPLOAD_STALE_HOURS）未完成的由 init 时顺带清理。

认证复用 web.ssh.require_auth（与面板登录共用 SESSIONS 单例）。

残留 TOCTOU 窗口（2026-01-07 第五份审计 L8）：上面的“检查再使用”
（normalize 解析真实路径 → 再 open/stat/remove）两次远端操作之间
仍有窗口——能写远端文件系统的攻击者可在检查后把路径换成指向
家目录外的符号链接。SFTP 协议没有 O_NOFOLLOW / openat 语义，
无法彻底消除；本模块的缓解是每次真正操作前紧贴着再做一次
_resolve_real_path/_resolve_parent（_recheck_real_path），把窗口
压到最小。调用方是面板管理员本人时属自攻场景，风险有限。
"""

import json
import logging
import os
import posixpath
import re
import shutil
import stat
import time
import uuid
from typing import Optional

import paramiko
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from web import config
from web.security import (_sanitize_error_text_py,
                          content_disposition, sanitize_error_text)
from web.ssh import _session_owned_by, _session_username, manager, require_auth

logger = logging.getLogger(__name__)

# ================= 配置区（放文件顶端，方便修改）=================
MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # Single-file upload cap (100 MB); 413 when exceeded. 单文件上传上限（100MB），超限 413。
MAX_EDIT_BYTES = 1024 * 1024  # Online-edit file size cap (1 MB); 413 when exceeded. 在线编辑文件大小上限（1MB），超限 413。
CHUNK_SIZE = 64 * 1024  # Upload/download chunk size (64 KB, streamed without holding memory). 上传/下载分块大小（64KB，流式不占内存）。
CHUNK_UPLOAD_SIZE = 1024 * 1024  # Suggested chunk size for chunked uploads (1 MB). 分块上传的建议分块大小（1MB）。
UPLOAD_STALE_HOURS = 24  # How long chunked-upload temp dirs are kept (hours). 分块上传临时目录保留时长（小时）。

# Text extensions allowed for online editing (lowercase, with dot); files with no extension are also editable. 在线编辑允许的文本扩展名（小写，含点）；无扩展名文件也允许编辑。
# Anything outside the allowlist is treated as binary and refused for online editing (use download instead). 不在白名单里的按二进制处理，拒绝在线编辑（走下载）。
TEXT_EXTENSIONS = frozenset({
    ".txt", ".md", ".markdown", ".rst", ".log", ".json", ".json5",
    ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".config",
    ".env", ".sh", ".bash", ".zsh", ".py", ".js", ".mjs", ".cjs",
    ".ts", ".tsx", ".jsx", ".css", ".scss", ".less", ".html", ".htm",
    ".xml", ".csv", ".tsv", ".sql", ".service", ".timer", ".socket",
    ".c", ".h", ".cpp", ".cc", ".hpp", ".go", ".rs", ".java", ".rb",
    ".php", ".pl", ".lua", ".vim", ".dockerfile", ".gitignore",
    ".gitattributes", ".editorconfig", ".properties", ".gradle",
})
# ================================================================


def _rust_dispatch(op, payload, python_fn, extract):
    """batch47 纯判定双跑入口（rust_bridge.dispatch 薄封装）。"""
    try:
        import rust_bridge
    except Exception:  # noqa: BLE001 - 桥不可用回退 Python
        return python_fn()
    return rust_bridge.dispatch("batch47", op, payload, python_fn, extract)


def _path_guard(*paths):
    """路径双跑守卫：字符串、无 NUL、无 '//'（posixpath.normpath
    对 '//' 前缀有 POSIX 特殊保留、Rust 近似不同）。"""
    return all(isinstance(x, str) and "\x00" not in x and "//" not in x
               for x in paths)


# ================= 路径穿越防护 =================

def _is_within_py(home: str, path: str) -> bool:
    home = posixpath.normpath(home)
    path = posixpath.normpath(path)
    if path == home:
        return True
    prefix = home.rstrip("/") + "/"
    return path.startswith(prefix)


def _is_within(home: str, path: str) -> bool:
    """path 是否在 home 内（含 home 本身）。home 与 path 均须是绝对路径。

    纯判定双跑（batch47/is_within）。守卫：home 规范化后为 '/'
    （Rust 规格 prefix='//' 与原实现 '/' 不同）、'//'、非字符串
    只走 Python。
    """
    def _py():
        return _is_within_py(home, path)

    if (_path_guard(home, path)
            and posixpath.normpath(home) != "/"):
        return _rust_dispatch("is_within", {"home": home, "path": path},
                              _py, lambda r: r["value"])
    return _py()


def resolve_safe_path(home: str, requested: Optional[str]) -> str:
    """把用户传的路径规范化后限定在家目录内，返回绝对路径。

    - requested 为空/None/"." -> home 本身；
    - 相对路径拼到 home 下，绝对路径直接用；
    - 内部 ".."（如 a/../b）合法，放行；
    - 跳出 home（../、../../etc/passwd、/etc/passwd）、NUL 字节、
      非绝对路径的 home -> 抛 ValueError。

    纯函数，不碰 SFTP，供测试直接调用。注意：这里只做词法校验，
    符号链接跳出需调用方再用 sftp.normalize() 解析后复核（见
    _resolve_real_path）。

    纯判定双跑（batch47/safe_path）：判定 [ok, path|error] 双跑，
    抛错留 Python。守卫同 _is_within，另 requested 非字符串/None
    只走 Python。
    """
    def _py():
        if home is None or "\x00" in home:
            return [False, "家目录非法"]
        home_n = posixpath.normpath(home)
        if not posixpath.isabs(home_n):
            return [False, "家目录必须是绝对路径"]
        if requested is None or requested == "":
            return [True, home_n]
        if "\x00" in requested:
            return [False, "路径含非法字符"]
        if posixpath.isabs(requested):
            resolved = posixpath.normpath(requested)
        else:
            resolved = posixpath.normpath(
                posixpath.join(home_n, requested))
        if not _is_within_py(home_n, resolved):
            return [False, "路径超出家目录范围"]
        return [True, resolved]

    if (isinstance(home, str) and _path_guard(home)
            and posixpath.normpath(home) != "/"
            and (requested is None or _path_guard(requested))):
        ok, value = _rust_dispatch(
            "safe_path", {"home": home, "requested": requested},
            _py, lambda r: r["value"])
    else:
        ok, value = _py()
    if not ok:
        raise ValueError(value)
    return value


def _resolve_real_path(sftp: paramiko.SFTPClient, home: str,
                       safe_path: str) -> str:
    """对已过词法校验的路径解析符号链接，返回真实路径。

    真实路径跳出 home -> 抛 PermissionError（调用方转 403）；
    路径不存在 -> sftp.normalize 抛 IOError（调用方按 errno 转 404）。

    纯判定双跑（batch47/validate_real_path）：normalize（IO）留
    Python，包含判定双跑，抛错留 Python。守卫同 _is_within。
    """
    real = sftp.normalize(safe_path)

    def _py():
        if not _is_within_py(home, real):
            return [False, 403, "目标路径超出家目录范围（符号链接）"]
        return [True, real]

    if (_path_guard(home, real)
            and posixpath.normpath(home) != "/"):
        decision = _rust_dispatch(
            "validate_real_path", {"home": home, "real": real},
            _py, lambda r: r["value"])
    else:
        decision = _py()
    if not decision[0]:
        raise PermissionError(decision[2])
    return decision[1]


def _resolve_parent(sftp: paramiko.SFTPClient, home: str,
                    safe_path: str) -> str:
    """解析父目录的真实路径，返回“真实父目录 + 文件名”。

    用于新建文件/上传/新建目录：目标本身不存在时 normalize 无法解析
    目标，但父目录可能是跳出 home 的符号链接，必须解析父目录复核。
    父目录不存在 -> IOError errno 2；跳出 home -> PermissionError。

    纯判定双跑（batch47/parent_join_path）：normalize（IO）留
    Python，包含判定+拼接双跑，抛错留 Python。
    """
    parent = posixpath.dirname(safe_path)
    real_parent = sftp.normalize(parent)

    def _py():
        if not _is_within_py(home, real_parent):
            return [False, 403, "目标路径超出家目录范围（符号链接）"]
        return [True, posixpath.join(real_parent,
                                     posixpath.basename(safe_path))]

    if (_path_guard(home, real_parent, safe_path)
            and posixpath.normpath(home) != "/"):
        decision = _rust_dispatch(
            "parent_join_path",
            {"home": home, "real_parent": real_parent,
             "safe": safe_path},
            _py, lambda r: r["value"])
    else:
        decision = _py()
    if not decision[0]:
        raise PermissionError(decision[2])
    return decision[1]


def _recheck_real_path(sftp: paramiko.SFTPClient, home: str,
                       safe_path: str) -> str:
    """操作前最后一次复核真实路径（L8 TOCTOU 缓解）。

    就是 _resolve_real_path 的又一次调用，紧贴在真正操作（open /
    mkdir / remove / rename）之前执行，以该次结果为准；若检查后
    路径已被换成跳出 home 的符号链接，这里直接抛 PermissionError
    拒绝操作。彻底消除做不到（SFTP 没有 O_NOFOLLOW / openat，
    检查与使用之间总有残留窗口），见模块 docstring。
    """
    return _resolve_real_path(sftp, home, safe_path)


def _reject_target_symlink(sftp: paramiko.SFTPClient, home: str,
                           safe_path: str) -> None:
    """C-07：上传前检查目标文件本身是不是符号链接。

    _resolve_parent / _recheck_real_path 只校验父目录，目标本身是
    指向家目录外的符号链接时 sftp.open(..., "wb") 会跟随链接写到
    家目录外。lstat 不跟随链接：目标是符号链接就直接拒绝写入
    （PermissionError，调用方转 403），不论链接指向家目录内外——
    写路径上宁可偏严，家目录内的链接目标仍可通过下载/读取访问；
    目标不存在（errno 2）时放行（新建文件）。其余 OSError 原样上抛。
    紧贴 open 前调用，把检查与使用之间的窗口压到最小（残留窗口
    与 _recheck_real_path 相同，见模块 docstring）。
    """
    # 纯判定双跑（batch47/reject_symlink）：lstat（IO）留 Python，
    # mode/errno -> allow/symlink/reraise 判定双跑，抛错留 Python。
    # 成功时传 errno=0 与真实 OSError 的 errno 区分（规格对
    # errno=None/2 一律放行，故成功不能传 None）。
    saved_exc = None
    try:
        attr = sftp.lstat(safe_path)
    except OSError as exc:
        mode, errno, failed = None, exc.errno, True
        saved_exc = exc
    else:
        mode = getattr(attr, "st_mode", None)
        errno, failed = 0, False

    def _py():
        if failed:
            if errno in (2, None):
                # Target does not exist yet: a new file, nothing to
                # reject. errno None: paramiko raises bare
                # OSError("Failure") when the server answers generic
                # SSH_FX_FAILURE instead of NO_SUCH_FILE (the
                # loopback test server does this); proceeding to
                # open is safe there — open reports the real error
                # if the file truly cannot be created.
                # 目标不存在：新建文件，放行。
                return "allow"
            return "reraise"
        if isinstance(mode, int) and stat.S_ISLNK(mode):
            return "symlink"
        return "allow"

    def _extract(result):
        value = result["value"]
        if value == [True]:
            return "allow"
        if len(value) == 2 and isinstance(value[1], str):
            return "symlink"
        return "allow" if not failed else "reraise"

    if (mode is None or type(mode) is int) and \
            (errno is None or type(errno) is int):
        decision = _rust_dispatch(
            "reject_symlink", {"mode": mode, "errno": errno},
            _py, _extract)
    else:
        decision = _py()
    if decision == "symlink":
        raise PermissionError("目标文件是符号链接，拒绝写入")
    if decision == "reraise":
        raise saved_exc


def _seekable_upload_size(upload_file: UploadFile) -> Optional[int]:
    """返回上传流的总字节数；流不可 seek 时返回 None。

    Starlette 把 UploadFile.file 存为 SpooledTemporaryFile（可 seek），
    正常上传都能预判大小；返回 None 时调用方走原有的流式超限分支。
    无论成功与否都把流指针复位到开头，不影响后续读取。
    """
    stream = getattr(upload_file, "file", None)
    if stream is None:
        return None
    try:
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(0)
    except Exception:
        try:
            stream.seek(0)
        except Exception:
            pass
        return None
    return size


def _remote_exists(sftp: paramiko.SFTPClient, safe_path: str) -> bool:
    """目标远端文件是否存在（stat 跟随链接；调用前目标符号链接
    已由 _reject_target_symlink 排除，这里只区分存在与不存在）。"""
    try:
        sftp.stat(safe_path)
    except (OSError, paramiko.SSHException):
        return False
    return True


def _is_text_file(filename: str) -> bool:
    """按扩展名判断是否可在线编辑：无扩展名或在白名单里。

    纯判定双跑（batch47/is_text_file）。守卫：非字符串、扩展名
    非 ASCII（lower 语义差异）只走 Python。
    """
    def _py():
        _, ext = posixpath.splitext(filename)
        if not ext:
            return True
        return ext.lower() in TEXT_EXTENSIONS

    if isinstance(filename, str) and \
            posixpath.splitext(filename)[1].isascii():
        return _rust_dispatch("is_text_file", {"filename": filename},
                              _py, lambda r: r["value"])
    return _py()


# ================= 会话 / SFTP 客户端 =================

def _get_entry(session_id: str, username=None):
    """取 SSH 会话记录，不存在 -> 404。

    username 传了时校验创建者绑定（见 web.ssh._session_owned_by）：
    不是自己的会话 -> 403。SFTP 与 SSH 终端共用同一会话记录，别人
    的会话不能用来读/写文件（2026-01-06 审计跟进，第四份审计）。
    """
    entry = manager.get(session_id)
    # 纯判定双跑（batch47/entry_decision）：只传布尔标志，
    # 会话记录本身不跨界；抛错留 Python。
    exists = entry is not None
    owned = bool(exists and username is not None
                 and _session_owned_by(entry, username))

    def _py():
        if not exists:
            return [False, 404, "会话不存在"]
        if username is not None and not owned:
            return [False, 403, "该会话属于其他用户"]
        return [True]

    decision = _rust_dispatch(
        "entry_decision",
        {"exists": exists, "owned": owned,
         "username_given": username is not None},
        _py, lambda r: r["value"])
    if not decision[0]:
        raise HTTPException(status_code=decision[1],
                            detail=decision[2])
    return entry


def _get_sftp(entry) -> paramiko.SFTPClient:
    """取（或新建并缓存）该 SSH 会话的 SFTPClient。

    SFTP 不可用（如远端无 sftp-server、transport 已断）-> 502 友好错误，
    不把 paramiko 原始异常堆栈漏给前端。
    """
    sftp = entry.get("sftp")
    if sftp is not None:
        return sftp
    session = entry.get("session")
    client = getattr(session, "client", None) if session is not None else None
    if client is None:
        raise HTTPException(status_code=502,
                            detail="SSH 会话已断开，无法使用 SFTP")
    try:
        transport = client.get_transport()
    except Exception:
        transport = None
    if transport is None:
        raise HTTPException(status_code=502,
                            detail="SSH 会话已断开，无法使用 SFTP")
    try:
        if not transport.is_active():
            raise HTTPException(status_code=502,
                                detail="SSH 会话已断开，无法使用 SFTP")
        sftp = paramiko.SFTPClient.from_transport(transport)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("SFTP 打开失败：%s", exc)
        raise HTTPException(
            status_code=502,
            detail="远端 SFTP 不可用（可能未安装 sftp-server），"
                   "请检查远端 sftp 子系统")
    entry["sftp"] = sftp
    return sftp


def _get_home(entry, sftp: paramiko.SFTPClient) -> str:
    """取远端家目录（首次用 sftp.normalize(".")，之后缓存到会话记录）。"""
    home = entry.get("sftp_home")
    if home:
        return home
    try:
        home = sftp.normalize(".")
    except Exception as exc:
        logger.warning("获取远端家目录失败：%s", exc)
        raise HTTPException(status_code=502, detail="无法获取远端家目录")
    entry["sftp_home"] = home
    return home


def _safe_path_or_400(home: str, requested: Optional[str]) -> str:
    """resolve_safe_path 的接口包装：ValueError -> 400。"""
    try:
        return resolve_safe_path(home, requested)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=sanitize_error_text(str(exc)))


def _sftp_error(exc: Exception, action: str) -> HTTPException:
    """把 SFTP 层异常转成友好 HTTP 错误（不漏堆栈）。

    errno 2 -> 404（不存在），13 -> 403（无权限），39 -> 400（目录非空），
    其他 IOError -> 400，SSH 层异常 -> 502。

    纯判定双跑（batch47/sftp_error_response）：异常类型名/errno/
    已脱敏文本 -> [status, detail] 双跑；日志留 Python。
    守卫：未知异常类型名含 Permission/FileNotFound/SSH/OSError
    子串（规格按子串分类、原实现按 isinstance）只走 Python。
    """
    kind = type(exc).__name__
    errno = getattr(exc, "errno", None)
    sanitized = _sanitize_error_text_py(str(exc))

    def _py():
        if isinstance(exc, PermissionError):
            return [403, f"{action}失败：没有权限（{sanitized}）"]
        if isinstance(exc, FileNotFoundError):
            return [404, f"{action}失败：文件或目录不存在"]
        if isinstance(exc, OSError):
            if errno == 2:
                return [404, f"{action}失败：文件或目录不存在"]
            if errno == 13:
                return [403, f"{action}失败：没有权限"]
            if errno == 39:
                return [400, "目录非空，请先清空目录后再删除"]
            if errno == 17:
                return [400, f"{action}失败：目标已存在"]
            return [400, f"{action}失败：{sanitized}"]
        if isinstance(exc, paramiko.SSHException):
            return [502, "SSH 连接已断开"]
        return [400, f"{action}失败"]

    known = isinstance(exc, (PermissionError, FileNotFoundError,
                             OSError, paramiko.SSHException))
    # SSH 异常带非常规 errno 时原实现走 OSError 分支、规格走 SSH
    # 分支；未知异常带 errno 时规格会按 errno 分类、原实现不会。
    ssh_errno_clash = isinstance(exc, paramiko.SSHException) and \
        errno not in (None, 2, 13, 39, 17)
    unknown_errno_clash = not known and errno in (2, 13, 39, 17)
    if (known and not ssh_errno_clash) or (
            not unknown_errno_clash and not any(
                t in kind for t in
                ("Permission", "FileNotFound", "SSH", "OSError"))):
        status, detail = _rust_dispatch(
            "sftp_error_response",
            {"kind": kind, "errno": errno, "action": action,
             "sanitized": sanitized},
            _py, lambda r: r["value"])
    else:
        status, detail = _py()
    if isinstance(exc, paramiko.SSHException):
        logger.warning("SFTP %s 时 SSH 异常：%s", action, exc)
    elif not known:
        logger.warning("SFTP %s 时未知异常：%s", action, exc)
    return HTTPException(status_code=status, detail=detail)


def _entry_info(sftp: paramiko.SFTPClient, home: str, dir_path: str,
                attr) -> dict:
    """把 SFTPAttributes 转成接口返回的条目 dict。

    符号链接：跟随 stat 判断目标是否目录，并用 normalize 解析真实路径，
    跳出 home 的标记 outside_home=True（前端置灰，下载/打开时后端再拒）。

    纯判定双跑（batch47/entry_info）：stat/normalize（IO）留
    Python，结果字段判定双跑（outside 改名 outside_home、mode
    不对外）。守卫：字段形状不符、home='/' 只走 Python。
    """
    name = attr.filename
    mode = attr.st_mode or 0
    is_symlink = stat.S_ISLNK(mode)
    target_mode = None
    real = None
    stat_failed = False
    normalize_failed = False
    if is_symlink:
        full = posixpath.join(dir_path, name)
        try:
            target_stat = sftp.stat(full)
            target_mode = target_stat.st_mode or 0
        except (OSError, paramiko.SSHException):
            stat_failed = True  # Broken link: shown as a plain file, cannot be entered. 断链：按普通文件展示，不可进入。
        try:
            real = sftp.normalize(full)
        except (OSError, paramiko.SSHException):
            normalize_failed = True

    def _py():
        is_dir = stat.S_ISDIR(mode)
        outside_home = False
        broken = False
        if is_symlink:
            if stat_failed:
                broken = True
            else:
                is_dir = stat.S_ISDIR(target_mode or 0)
            if normalize_failed:
                broken = True
            elif real is not None:
                outside_home = not _is_within_py(home, real)
        try:
            permissions = stat.filemode(mode)
        except Exception:  # noqa: BLE001 - 权限串生成失败留空
            permissions = ""
        return {
            "name": name,
            "size": attr.st_size or 0,
            "mtime": attr.st_mtime or 0,
            "is_dir": is_dir,
            "is_symlink": is_symlink,
            "permissions": permissions,
            "outside_home": outside_home,
            "broken": broken,
        }

    def _extract(result):
        value = result["value"]
        return {
            "name": value["name"],
            "size": value["size"],
            "mtime": value["mtime"],
            "is_dir": value["is_dir"],
            "is_symlink": value["is_symlink"],
            "permissions": value["permissions"],
            "outside_home": value["outside"],
            "broken": value["broken"],
        }

    if (isinstance(name, str) and type(mode) is int
            and type(attr.st_size or 0) is int
            and (attr.st_size or 0) >= 0
            and type(attr.st_mtime or 0) is int
            and (attr.st_mtime or 0) >= 0
            and mode >= 0
            and (target_mode is None or type(target_mode) is int)
            and (real is None or _path_guard(real))
            and _path_guard(home)
            and posixpath.normpath(home) != "/"):
        return _rust_dispatch(
            "entry_info",
            {"attr": {"name": name, "size": attr.st_size or 0,
                      "mtime": attr.st_mtime or 0, "mode": mode},
             "target_mode": target_mode, "real": real, "home": home,
             "stat_failed": stat_failed,
             "normalize_failed": normalize_failed},
            _py, _extract)
    return _py()


# ================= FastAPI 路由 =================

router = APIRouter()


class MkdirRequest(BaseModel):
    """POST mkdir 请求体：{path, name} 或只给 {path}（path 即新目录全路径）。"""
    path: Optional[str] = None
    name: Optional[str] = None


class RenameRequest(BaseModel):
    """POST rename 请求体：{src, dst}。"""
    src: str
    dst: str


class WriteFileRequest(BaseModel):
    """PUT file 请求体：{path, content}。"""
    path: str
    content: str = ""


@router.get("/api/ssh/sessions/{session_id}/sftp/list")
def api_sftp_list(session_id: str, path: Optional[str] = None,
                  _session=Depends(require_auth)):
    """列目录。path 缺省为家目录；返回 {path, entries: [...]}。"""
    entry = _get_entry(session_id, _session_username(_session))
    sftp = _get_sftp(entry)
    home = _get_home(entry, sftp)
    safe_path = _safe_path_or_400(home, path)
    try:
        # The directory itself may be a symlink escaping home; resolve and re-check first. 目录本身也可能是跳出 home 的符号链接，先解析复核。
        _resolve_real_path(sftp, home, safe_path)
        attrs = sftp.listdir_attr(safe_path)
    except (OSError, paramiko.SSHException, PermissionError) as exc:
        raise _sftp_error(exc, "列目录")
    entries = [_entry_info(sftp, home, safe_path, attr) for attr in attrs]
    # Directories first, then files, each sorted by name. 目录在前、文件在后，各按名字排序。
    # 纯判定双跑（batch47/sort_entries）：只传 {name,is_dir}，
    # 按返回的名字顺序重排完整条目。守卫：重名、名字非 ASCII
    # （lower 语义差异）只走 Python。
    names = [e["name"] for e in entries]
    if (len(set(names)) == len(names)
            and all(isinstance(n, str) and n.isascii() for n in names)):
        redacted = [{"name": e["name"], "is_dir": e["is_dir"]}
                    for e in entries]

        def _py_order():
            return [e["name"] for e in sorted(
                redacted,
                key=lambda e: (not e["is_dir"], e["name"].lower()))]

        order = _rust_dispatch(
            "sort_entries", {"entries": redacted}, _py_order,
            lambda r: [e["name"] for e in r["value"]])
        by_name = {e["name"]: e for e in entries}
        entries = [by_name[n] for n in order]
    else:
        entries.sort(key=lambda e: (not e["is_dir"], e["name"].lower()))
    manager.touch(session_id)
    return {"path": safe_path, "home": home, "entries": entries}


@router.get("/api/ssh/sessions/{session_id}/sftp/download")
def api_sftp_download(session_id: str, path: str,
                      _session=Depends(require_auth)):
    """下载文件（StreamingResponse 分块读，不一次读进内存）。"""
    entry = _get_entry(session_id, _session_username(_session))
    sftp = _get_sftp(entry)
    home = _get_home(entry, sftp)
    safe_path = _safe_path_or_400(home, path)
    try:
        _resolve_real_path(sftp, home, safe_path)  # Resolve symlinks, then validate. 解析符号链接再校验。
        info = sftp.stat(safe_path)
        if stat.S_ISDIR(info.st_mode or 0):
            raise HTTPException(status_code=400, detail="不能下载目录")
        _recheck_real_path(sftp, home, safe_path)  # L8：紧贴 open 前再复核一次。
        remote_file = sftp.open(safe_path, "rb")
    except HTTPException:
        raise
    except (OSError, paramiko.SSHException, PermissionError) as exc:
        raise _sftp_error(exc, "下载")

    def _iter_chunks():
        try:
            while True:
                chunk = remote_file.read(CHUNK_SIZE)
                if not chunk:
                    break
                yield chunk
        finally:
            try:
                remote_file.close()
            except Exception:
                pass

    manager.touch(session_id)
    filename = posixpath.basename(safe_path)
    # RFC5987：中文/空格文件名用 filename*=UTF-8'' 百分号编码，
    # 只用 filename="..." 会被浏览器截断或乱码（2026-01-06 审计）。
    headers = {"Content-Disposition": content_disposition(filename)}
    return StreamingResponse(_iter_chunks(),
                             media_type="application/octet-stream",
                             headers=headers)


@router.post("/api/ssh/sessions/{session_id}/sftp/upload")
def api_sftp_upload(session_id: str, path: Optional[str] = None,
                    file: UploadFile = File(...),
                    _session=Depends(require_auth)):
    """上传文件到 path 目录（缺省家目录），流式写入，超限 413。"""
    entry = _get_entry(session_id, _session_username(_session))
    sftp = _get_sftp(entry)
    home = _get_home(entry, sftp)
    safe_dir = _safe_path_or_400(home, path)
    filename = posixpath.basename(file.filename or "")
    if not filename or "\x00" in filename:
        raise HTTPException(status_code=400, detail="文件名非法")
    safe_path = posixpath.join(safe_dir, filename)
    if not _is_within(home, safe_path):
        raise HTTPException(status_code=400, detail="路径超出家目录范围")
    existed = False  # C-08：目标事前是否存在（流式超限兜底分支只删新建文件）。
    try:
        # The target directory itself may be a symlink escaping home; resolve the real path and re-check. 目标目录本身可能是跳出 home 的符号链接，解析真实路径复核。
        safe_path = _resolve_parent(sftp, home, safe_path)
        # L8：紧贴 open 前再复核一次父目录真实路径（见 _recheck_real_path）。
        safe_path = posixpath.join(
            _recheck_real_path(sftp, home, posixpath.dirname(safe_path)),
            posixpath.basename(safe_path))
        # C-07：目标文件本身也可能是跳出 home 的符号链接，open 前 lstat 拒写。
        _reject_target_symlink(sftp, home, safe_path)
        # C-08：先预判总大小再 open——超限直接 413，绝不截断事前已存在的原文件。
        upload_size = _seekable_upload_size(file)
        if upload_size is not None and upload_size > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"文件超过上传上限（{MAX_UPLOAD_BYTES // 1024 // 1024}MB）")
        existed = _remote_exists(sftp, safe_path)
        remote_file = sftp.open(safe_path, "wb")
    except HTTPException:
        raise
    except (OSError, paramiko.SSHException, PermissionError) as exc:
        raise _sftp_error(exc, "上传")
    written = 0
    try:
        while True:
            chunk = file.file.read(CHUNK_SIZE)
            if not chunk:
                break
            written += len(chunk)
            if written > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"文件超过上传上限（{MAX_UPLOAD_BYTES // 1024 // 1024}MB）")
            remote_file.write(chunk)
    except HTTPException:
        # Over the limit on a non-seekable stream (the pre-check above could not run):
        # only delete a file this upload created; a pre-existing file must survive. 流不可 seek、预判没跑起来时的兜底：只删本次新建的文件，事前已存在的文件不删。
        try:
            remote_file.close()
        except Exception:
            pass
        if not existed:
            try:
                sftp.remove(safe_path)
            except Exception:
                pass
        raise
    except (OSError, paramiko.SSHException) as exc:
        try:
            remote_file.close()
        except Exception:
            pass
        raise _sftp_error(exc, "上传")
    finally:
        try:
            remote_file.close()
        except Exception:
            pass
    manager.touch(session_id)
    return {"ok": True, "path": safe_path, "size": written}


@router.post("/api/ssh/sessions/{session_id}/sftp/mkdir")
def api_sftp_mkdir(session_id: str, body: MkdirRequest,
                   _session=Depends(require_auth)):
    """新建目录。body: {path, name} 或 {path}（path 即新目录全路径）。"""
    entry = _get_entry(session_id, _session_username(_session))
    sftp = _get_sftp(entry)
    home = _get_home(entry, sftp)
    if body.name:
        if "/" in body.name or body.name in (".", "..") or "\x00" in body.name:
            raise HTTPException(status_code=400, detail="目录名非法")
        base = _safe_path_or_400(home, body.path)
        safe_path = posixpath.join(base, body.name)
        if not _is_within(home, safe_path):
            raise HTTPException(status_code=400, detail="路径超出家目录范围")
    else:
        if not body.path:
            raise HTTPException(status_code=400, detail="path 与 name 至少给一个")
        safe_path = _safe_path_or_400(home, body.path)
    try:
        # The parent directory may be a symlink escaping home; resolve the real path and re-check. 父目录可能是跳出 home 的符号链接，解析真实路径复核。
        safe_path = _resolve_parent(sftp, home, safe_path)
        # L8：紧贴 mkdir 前再复核一次父目录真实路径（见 _recheck_real_path）。
        safe_path = posixpath.join(
            _recheck_real_path(sftp, home, posixpath.dirname(safe_path)),
            posixpath.basename(safe_path))
        sftp.mkdir(safe_path)
    except (OSError, paramiko.SSHException, PermissionError) as exc:
        raise _sftp_error(exc, "新建目录")
    manager.touch(session_id)
    return {"ok": True, "path": safe_path}


@router.delete("/api/ssh/sessions/{session_id}/sftp")
def api_sftp_delete(session_id: str, path: str,
                    _session=Depends(require_auth)):
    """删除文件或空目录；目录非空时 400 提示先清空（不递归删）。"""
    entry = _get_entry(session_id, _session_username(_session))
    sftp = _get_sftp(entry)
    home = _get_home(entry, sftp)
    safe_path = _safe_path_or_400(home, path)
    if safe_path == home:
        raise HTTPException(status_code=400, detail="不能删除家目录本身")
    try:
        _resolve_real_path(sftp, home, safe_path)  # Refuse when a symlink escapes. 符号链接跳出则拒。
        info = sftp.stat(safe_path)
        # L8：紧贴删除前再复核一次（见 _recheck_real_path）。
        _recheck_real_path(sftp, home, safe_path)
        if stat.S_ISDIR(info.st_mode or 0):
            sftp.rmdir(safe_path)  # A non-empty directory raises OSError errno 39. 非空目录会抛 OSError errno 39。
        else:
            sftp.remove(safe_path)
    except HTTPException:
        raise
    except (OSError, paramiko.SSHException, PermissionError) as exc:
        raise _sftp_error(exc, "删除")
    manager.touch(session_id)
    return {"ok": True, "path": safe_path}


@router.post("/api/ssh/sessions/{session_id}/sftp/rename")
def api_sftp_rename(session_id: str, body: RenameRequest,
                    _session=Depends(require_auth)):
    """重命名 / 移动（src 与 dst 都必须在家目录内）。"""
    entry = _get_entry(session_id, _session_username(_session))
    sftp = _get_sftp(entry)
    home = _get_home(entry, sftp)
    safe_src = _safe_path_or_400(home, body.src)
    safe_dst = _safe_path_or_400(home, body.dst)
    if safe_src == home or safe_dst == home:
        raise HTTPException(status_code=400, detail="不能重命名家目录本身")
    try:
        _resolve_real_path(sftp, home, safe_src)
        # dst's parent directory may be a symlink escaping home; resolve and re-check. dst 的父目录可能是跳出 home 的符号链接，解析复核。
        safe_dst = _resolve_parent(sftp, home, safe_dst)
        # L8：紧贴 rename 前再复核一次源路径（见 _recheck_real_path）。
        _recheck_real_path(sftp, home, safe_src)
        sftp.rename(safe_src, safe_dst)
    except HTTPException:
        raise
    except (OSError, paramiko.SSHException, PermissionError) as exc:
        raise _sftp_error(exc, "重命名")
    manager.touch(session_id)
    return {"ok": True, "src": safe_src, "dst": safe_dst}


@router.get("/api/ssh/sessions/{session_id}/sftp/file")
def api_sftp_read_file(session_id: str, path: str,
                       _session=Depends(require_auth)):
    """读小文本文件内容（在线编辑用）：上限 1MB，只允许文本扩展名。"""
    entry = _get_entry(session_id, _session_username(_session))
    sftp = _get_sftp(entry)
    home = _get_home(entry, sftp)
    safe_path = _safe_path_or_400(home, path)
    if not _is_text_file(safe_path):
        raise HTTPException(status_code=415, detail="仅支持编辑文本文件，请下载查看")
    try:
        _resolve_real_path(sftp, home, safe_path)
        info = sftp.stat(safe_path)
        if stat.S_ISDIR(info.st_mode or 0):
            raise HTTPException(status_code=400, detail="不能编辑目录")
        if (info.st_size or 0) > MAX_EDIT_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"文件超过在线编辑上限（{MAX_EDIT_BYTES // 1024}KB），请下载编辑")
        _recheck_real_path(sftp, home, safe_path)  # L8：紧贴 open 前再复核一次。
        with sftp.open(safe_path, "r") as remote_file:
            raw = remote_file.read(MAX_EDIT_BYTES + 1)
    except HTTPException:
        raise
    except (OSError, paramiko.SSHException, PermissionError) as exc:
        raise _sftp_error(exc, "读取文件")
    if len(raw) > MAX_EDIT_BYTES:  # Fallback when stat disagrees with the actual size. stat 与实际大小不一致时兜底。
        raise HTTPException(status_code=413, detail="文件超过在线编辑上限")
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="文件不是有效的 UTF-8 文本")
    manager.touch(session_id)
    return {"path": safe_path, "content": content, "size": len(raw)}


@router.put("/api/ssh/sessions/{session_id}/sftp/file")
def api_sftp_write_file(session_id: str, body: WriteFileRequest,
                        _session=Depends(require_auth)):
    """写文本文件（在线编辑保存）：上限 1MB，只允许文本扩展名。"""
    entry = _get_entry(session_id, _session_username(_session))
    sftp = _get_sftp(entry)
    home = _get_home(entry, sftp)
    safe_path = _safe_path_or_400(home, body.path)
    if not _is_text_file(safe_path):
        raise HTTPException(status_code=415, detail="仅支持编辑文本文件")
    data = body.content.encode("utf-8")
    if len(data) > MAX_EDIT_BYTES:
        raise HTTPException(status_code=413, detail="内容超过在线编辑上限（1MB）")
    try:
        try:
            _resolve_real_path(sftp, home, safe_path)
        except OSError as exc:
            if exc.errno == 2:
                # New file: the target does not exist, so check the parent directory's real path instead (guarding against a parent that is a symlink escaping home). 新文件：目标不存在，改查父目录真实路径（防父目录是跳出 home 的符号链接）。
                _resolve_parent(sftp, home, safe_path)
            else:
                raise
        # L8：紧贴 open 前再复核一次；新文件目标不存在时复核父目录。
        try:
            _recheck_real_path(sftp, home, safe_path)
        except OSError as exc:
            if exc.errno == 2:
                safe_path = _resolve_parent(sftp, home, safe_path)
            else:
                raise
        with sftp.open(safe_path, "w") as remote_file:
            remote_file.write(data)
    except HTTPException:
        raise
    except (OSError, paramiko.SSHException, PermissionError) as exc:
        raise _sftp_error(exc, "保存文件")
    manager.touch(session_id)
    return {"ok": True, "path": safe_path, "size": len(data)}


# ================= 分块上传（带进度） =================

# uploadId format: uuid4 hex (32 lowercase hex chars), prevents path traversal. uploadId 格式：uuid4 hex（32 位小写十六进制），防路径穿越。
_UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _uploads_dir():
    """分块上传临时根目录（每次都从 config 读 DATA_DIR，方便测试替换）。"""
    return os.path.join(config.DATA_DIR, "sftp_uploads")


def _upload_dir(upload_id):
    """某次上传的临时目录；uploadId 格式非法时抛 ValueError。

    纯判定双跑（batch47/upload_id_valid）。守卫：非字符串只走
    Python 原路径。
    """
    def _py():
        return bool(_UPLOAD_ID_RE.match(upload_id or ""))

    if isinstance(upload_id, str):
        valid = _rust_dispatch("upload_id_valid", {"id": upload_id},
                               _py, lambda r: r["value"])
    else:
        valid = _py()
    if not valid:
        raise ValueError("uploadId 格式非法")
    return os.path.join(_uploads_dir(), upload_id)


def _upload_meta_path(upload_id):
    """某次上传的元信息文件路径。"""
    return os.path.join(_upload_dir(upload_id), "meta.json")


def _load_upload_meta(upload_id):
    """读上传元信息；不存在 / 损坏 / 格式非法时返回 None。"""
    try:
        with open(_upload_meta_path(upload_id), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def _save_upload_meta(upload_id, meta):
    """写上传元信息（目录已存在时直接写）。"""
    with open(_upload_meta_path(upload_id), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)


def _total_chunks(size):
    """文件总分块数（向上取整；size 为 0 时为 0）。

    纯判定双跑（batch47/total_chunks）。守卫：非 int 只走 Python。
    """
    def _py():
        if size <= 0:
            return 0
        return (size + CHUNK_UPLOAD_SIZE - 1) // CHUNK_UPLOAD_SIZE

    if type(size) is int:
        return _rust_dispatch("total_chunks", {"size": size},
                              _py, lambda r: r["value"])
    return _py()


def _scan_parts(upload_id, meta):
    """扫描磁盘分块（IO，留 Python）：[{index,size,exists}]。"""
    parts = []
    directory = _upload_dir(upload_id)
    for index in meta.get("chunks") or []:
        part = os.path.join(directory, f"{index}.part")
        try:
            size = os.path.getsize(part)
        except OSError:
            parts.append({"index": index, "size": 0, "exists": False})
        else:
            parts.append({"index": index, "size": size, "exists": True})
    return parts


def _received_bytes(upload_id, meta):
    """按磁盘上已有的分块文件重新统计已收字节（重传分块时不重复计）。

    纯判定双跑（batch47/received_bytes）：磁盘扫描留 Python，
    求和/去重判定双跑。守卫：index 非 int 只走 Python。
    """
    parts = _scan_parts(upload_id, meta)

    def _py():
        total = 0
        chunks = set()
        for part in parts:
            if part["exists"]:
                total += part["size"]
                chunks.add(part["index"])
        return [total, sorted(chunks)]

    if all(type(part["index"]) is int for part in parts):
        total, chunks = _rust_dispatch(
            "received_bytes", {"parts": parts}, _py,
            lambda r: r["value"])
    else:
        total, chunks = _py()
    return total, chunks


def _upload_progress(upload_id, meta):
    """返回上传进度字典（progress / chunk 接口共用）。

    纯判定双跑（batch47/upload_progress）：磁盘扫描留 Python。
    守卫：size 非 int、filename 非字符串/None、percent 恰在
    四舍五入边界（Python banker's rounding 与 Rust 可能不同）
    只走 Python。
    """
    parts = _scan_parts(upload_id, meta)
    total = meta.get("size") or 0
    received = sum(part["size"] for part in parts if part["exists"])
    indexes = {part["index"] for part in parts if part["exists"]}

    def _py():
        total_chunks = (0 if total <= 0 else
                        (total + CHUNK_UPLOAD_SIZE - 1)
                        // CHUNK_UPLOAD_SIZE)
        percent = round(100.0 * received / total, 1) if total else 0.0
        return {
            "uploadId": upload_id,
            "filename": meta.get("filename"),
            "receivedBytes": received,
            "totalBytes": total,
            "percent": percent,
            "chunksReceived": len(indexes),
            "totalChunks": total_chunks,
            "status": "complete" if (total_chunks
                                     and len(indexes) >= total_chunks
                                     and received >= total)
                      else "uploading",
        }

    # percent*10 = 1000*received/total，小数部分距 0.5 太近时
    # 浮点/取整规则差异可能翻转最后一位，只走 Python。
    near_rounding = False
    if type(total) is int and total > 0:
        frac = (1000 * received / total) % 1
        near_rounding = abs(frac - 0.5) < 1e-9
    if (isinstance(upload_id, str) and type(total) is int
            and (meta.get("filename") is None
                 or isinstance(meta.get("filename"), str))
            and all(type(part["index"]) is int for part in parts)
            and not near_rounding):
        return _rust_dispatch(
            "upload_progress",
            {"id": upload_id,
             "meta": {"size": total, "filename": meta.get("filename")},
             "parts": parts},
            _py, lambda r: r["value"])
    return _py()


def _cleanup_stale_uploads():
    """清理超期未完成的上传临时目录（best-effort，失败静默跳过）。

    纯判定双跑（batch47/stale_decision）：目录扫描/meta/mtime
    读取留 Python，skip/keep/delete 判定双跑，rmtree 留 Python。
    """
    root = _uploads_dir()
    try:
        names = os.listdir(root)
    except OSError:
        return
    now = time.time()
    for name in names:
        directory = os.path.join(root, name)
        try:
            meta = _load_upload_meta(name) \
                if _UPLOAD_ID_RE.match(name) else None
            created = (meta or {}).get("createdAt") or 0
            mtime = 0
            if not created and _UPLOAD_ID_RE.match(name):
                mtime = os.path.getmtime(directory)
        except OSError:
            continue

        def _py(name=name, created=created, mtime=mtime):
            if not _UPLOAD_ID_RE.match(name):
                return "skip"
            cutoff = now - UPLOAD_STALE_HOURS * 3600
            if created:
                return "keep" if created > cutoff else "delete"
            return "keep" if mtime > cutoff else "delete"

        if (isinstance(created, (int, float))
                and not isinstance(created, bool)
                and isinstance(mtime, (int, float))):
            decision = _rust_dispatch(
                "stale_decision",
                {"name": name, "created": created, "mtime": mtime,
                 "now": now},
                _py, lambda r: r["value"])
        else:
            decision = _py()
        if decision == "delete":
            shutil.rmtree(directory, ignore_errors=True)


def _get_upload_or_404(session_id, upload_id):
    """取上传元信息：不存在、格式非法、或不属于该会话时抛 404。"""
    try:
        meta = _load_upload_meta(upload_id)
    except ValueError:
        meta = None
    # 纯判定双跑（batch47/upload_owner_decision）：session 相等性
    # 脱敏为 match/other，session id 本身不跨界；抛错留 Python。
    def _py():
        if meta is None or meta.get("sessionId") != session_id:
            return [False, 404, "上传任务不存在"]
        return [True]

    if meta is None:
        payload = {"meta": None, "session": "match"}
    elif meta.get("sessionId") == session_id:
        payload = {"meta": {"sessionId": "match"}, "session": "match"}
    else:
        payload = {"meta": {"sessionId": "other"}, "session": "match"}
    decision = _rust_dispatch("upload_owner_decision", payload,
                              _py, lambda r: r["value"])
    if not decision[0]:
        raise HTTPException(status_code=decision[1],
                            detail=decision[2])
    return meta


class ChunkUploadInitRequest(BaseModel):
    """POST upload/init 请求体：{filename, size, path?}。"""
    filename: str
    size: int
    path: Optional[str] = None


class ChunkUploadCompleteRequest(BaseModel):
    """POST upload/complete 请求体：{uploadId}。"""
    uploadId: str


class ChunkUploadCancelRequest(BaseModel):
    """POST upload/cancel 请求体：{uploadId, confirm}（取消需明确确认）。"""
    uploadId: str
    confirm: bool = False


@router.post("/api/ssh/sessions/{session_id}/sftp/upload/init")
@router.post("/api/terminal/{session_id}/sftp/upload/init")
def api_sftp_upload_init(session_id: str, body: ChunkUploadInitRequest,
                         _session=Depends(require_auth)):
    """分块上传第一步：建上传任务，返回 uploadId + 分块大小。

    filename 只取 basename（防路径穿越）；size 超过 MAX_UPLOAD_BYTES
    时 413；目标目录先做词法校验（真实路径在 complete 时再解析复核）。
    """
    entry = _get_entry(session_id, _session_username(_session))
    sftp = _get_sftp(entry)
    home = _get_home(entry, sftp)
    safe_dir = _safe_path_or_400(home, body.path)
    # 纯判定双跑（batch47/init_upload_validate）：filename/size
    # 校验判定双跑；建目录/meta 写留 Python。守卫：非字符串/
    # 非 int 只走 Python 原校验。
    def _py_init():
        base = posixpath.basename(body.filename or "")
        if not base or base in (".", "..") or "\x00" in base:
            return [False, 400, "文件名非法"]
        if body.size is None or body.size <= 0:
            return [False, 400, "文件大小必须大于 0"]
        if body.size > MAX_UPLOAD_BYTES:
            return [False, 413,
                    f"文件超过上传上限"
                    f"（{MAX_UPLOAD_BYTES // 1024 // 1024}MB）"]
        chunks = (body.size + CHUNK_UPLOAD_SIZE - 1) // CHUNK_UPLOAD_SIZE
        return [True, {"filename": base,
                       "totalChunks": chunks,
                       "chunkSize": CHUNK_UPLOAD_SIZE}]

    if isinstance(body.filename, str) and type(body.size) is int:
        init_decision = _rust_dispatch(
            "init_upload_validate",
            {"filename": body.filename, "size": body.size},
            _py_init, lambda r: r["value"])
    else:
        init_decision = _py_init()
    if not init_decision[0]:
        raise HTTPException(status_code=init_decision[1],
                            detail=init_decision[2])
    filename = init_decision[1]["filename"]
    _cleanup_stale_uploads()
    upload_id = uuid.uuid4().hex
    directory = _upload_dir(upload_id)
    os.makedirs(directory, exist_ok=True)
    meta = {
        "uploadId": upload_id,
        "sessionId": session_id,
        "filename": filename,
        "size": body.size,
        "chunkSize": CHUNK_UPLOAD_SIZE,
        "path": safe_dir,
        "createdAt": time.time(),
        "chunks": [],
    }
    _save_upload_meta(upload_id, meta)
    manager.touch(session_id)
    return {"ok": True, "uploadId": upload_id,
            "chunkSize": CHUNK_UPLOAD_SIZE,
            "totalChunks": init_decision[1]["totalChunks"]}


@router.post("/api/ssh/sessions/{session_id}/sftp/upload/chunk")
@router.post("/api/terminal/{session_id}/sftp/upload/chunk")
def api_sftp_upload_chunk(session_id: str, uploadId: str, chunkIndex: int,
                          file: UploadFile = File(...),
                          _session=Depends(require_auth)):
    """分块上传第二步：上传一分块（multipart：uploadId + chunkIndex + file）。

    分块大小不得超过 CHUNK_UPLOAD_SIZE（最后一块除外，按剩余算）；
    同一 chunkIndex 重传时覆盖旧分块（不断点续传时前端可重传失败块）。
    返回当前进度。
    """
    _get_entry(session_id, _session_username(_session))
    meta = _get_upload_or_404(session_id, uploadId)
    total = meta.get("size") or 0
    total_chunks = _total_chunks(total)
    if chunkIndex < 0 or chunkIndex >= total_chunks:
        raise HTTPException(
            status_code=400,
            detail=f"chunkIndex 超出范围（0-{total_chunks - 1}）")
    # Expected size of this chunk: the last chunk uses the remaining bytes, the rest use CHUNK_UPLOAD_SIZE. 该块应有的大小：最后一块按剩余字节算，其余按 CHUNK_UPLOAD_SIZE。
    expected = (total - chunkIndex * CHUNK_UPLOAD_SIZE
                if chunkIndex == total_chunks - 1 else CHUNK_UPLOAD_SIZE)
    data = file.file.read(expected + 1)
    # 纯判定双跑（batch47/chunk_validate）：数据已由 Python 读入，
    # 长度判定双跑；写盘留 Python。守卫：total 非 int 只走 Python。
    def _py_chunk():
        if len(data) > expected:
            return [False, 400, "分块数据超过应有大小"]
        if len(data) != expected:
            return [False, 400,
                    f"分块数据不完整（应 {expected} 字节，"
                    f"收到 {len(data)} 字节）"]
        return [True]

    if type(total) is int and type(chunkIndex) is int:
        chunk_decision = _rust_dispatch(
            "chunk_validate",
            {"total": total, "index": chunkIndex,
             "data_len": len(data)},
            _py_chunk, lambda r: r["value"])
    else:
        chunk_decision = _py_chunk()
    if not chunk_decision[0]:
        raise HTTPException(status_code=chunk_decision[1],
                            detail=chunk_decision[2])
    part_path = os.path.join(_upload_dir(uploadId), f"{chunkIndex}.part")
    with open(part_path, "wb") as f:
        f.write(data)
    chunks = set(meta.get("chunks") or [])
    chunks.add(chunkIndex)
    meta["chunks"] = sorted(chunks)
    _save_upload_meta(uploadId, meta)
    manager.touch(session_id)
    return {"ok": True, **_upload_progress(uploadId, meta)}


@router.get("/api/ssh/sessions/{session_id}/sftp/upload/progress")
@router.get("/api/terminal/{session_id}/sftp/upload/progress")
def api_sftp_upload_progress(session_id: str, uploadId: str,
                             _session=Depends(require_auth)):
    """查分块上传进度：已上传字节 / 总字节 / 百分比 / 分块数。"""
    _get_entry(session_id, _session_username(_session))
    meta = _get_upload_or_404(session_id, uploadId)
    manager.touch(session_id)
    return {"ok": True, **_upload_progress(uploadId, meta)}


@router.post("/api/ssh/sessions/{session_id}/sftp/upload/complete")
@router.post("/api/terminal/{session_id}/sftp/upload/complete")
def api_sftp_upload_complete(session_id: str,
                             body: ChunkUploadCompleteRequest,
                             _session=Depends(require_auth)):
    """分块上传第三步：分块齐了就按序合并写到远端，成功后清理临时分块。

    分块不齐时 400；远端写入失败时保留临时分块（前端可重试 complete，
    不用重新上传）。目标路径同样做符号链接复核（防跳出家目录）。
    """
    entry = _get_entry(session_id, _session_username(_session))
    sftp = _get_sftp(entry)
    home = _get_home(entry, sftp)
    meta = _get_upload_or_404(session_id, body.uploadId)
    progress = _upload_progress(body.uploadId, meta)
    if progress["status"] != "complete":
        raise HTTPException(
            status_code=400,
            detail=f"分块不完整：已收到 {progress['chunksReceived']}/"
                   f"{progress['totalChunks']} 块")
    safe_path = posixpath.join(meta.get("path") or home,
                               meta.get("filename") or "")
    if not _is_within(home, safe_path):
        raise HTTPException(status_code=400, detail="路径超出家目录范围")
    try:
        safe_path = _resolve_parent(sftp, home, safe_path)
        # L8：紧贴 open 前再复核一次父目录真实路径（见 _recheck_real_path）。
        safe_path = posixpath.join(
            _recheck_real_path(sftp, home, posixpath.dirname(safe_path)),
            posixpath.basename(safe_path))
        # C-07：目标文件本身也可能是跳出 home 的符号链接，open 前 lstat 拒写。
        _reject_target_symlink(sftp, home, safe_path)
        remote_file = sftp.open(safe_path, "wb")
    except (OSError, paramiko.SSHException, PermissionError) as exc:
        raise _sftp_error(exc, "上传")
    written = 0
    try:
        for index in range(progress["totalChunks"]):
            part_path = os.path.join(_upload_dir(body.uploadId),
                                     f"{index}.part")
            with open(part_path, "rb") as part:
                while True:
                    chunk = part.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    remote_file.write(chunk)
                    written += len(chunk)
    except (OSError, paramiko.SSHException) as exc:
        try:
            remote_file.close()
        except Exception:
            pass
        raise _sftp_error(exc, "上传")
    finally:
        try:
            remote_file.close()
        except Exception:
            pass
    shutil.rmtree(_upload_dir(body.uploadId), ignore_errors=True)
    manager.touch(session_id)
    return {"ok": True, "path": safe_path, "size": written}


@router.post("/api/ssh/sessions/{session_id}/sftp/upload/cancel")
@router.post("/api/terminal/{session_id}/sftp/upload/cancel")
def api_sftp_upload_cancel(session_id: str,
                           body: ChunkUploadCancelRequest,
                           _session=Depends(require_auth)):
    """取消分块上传：删除临时分块（需 confirm=true 明确确认）。"""
    if not body.confirm:
        raise HTTPException(status_code=400,
                            detail="取消上传需要确认：请求体须含 confirm=true")
    _get_entry(session_id, _session_username(_session))
    meta = _get_upload_or_404(session_id, body.uploadId)
    shutil.rmtree(_upload_dir(body.uploadId), ignore_errors=True)
    manager.touch(session_id)
    return {"ok": True, "uploadId": body.uploadId,
            "filename": meta.get("filename")}
