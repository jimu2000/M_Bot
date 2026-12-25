#!/usr/bin/env python3
"""batch47 pure spec — web/sftp pure logic (VERSION 3.42).

Mirror of the leader's spec (2026-12-25). Synthetic paths/session only.
Shadow pool: not deployed, not hooked into execution.
Return shapes / input field names are reconstruction assumptions (SPEC.md).
"""
import posixpath
import re
import stat

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".rst", ".log", ".json", ".json5",
    ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".config",
    ".env", ".sh", ".bash", ".zsh", ".py", ".js", ".mjs", ".cjs",
    ".ts", ".tsx", ".jsx", ".css", ".scss", ".less", ".html", ".htm",
    ".xml", ".csv", ".tsv", ".sql", ".service", ".timer", ".socket",
    ".c", ".h", ".cpp", ".cc", ".hpp", ".go", ".rs", ".java", ".rb",
    ".php", ".pl", ".lua", ".vim", ".dockerfile", ".gitignore",
    ".gitattributes", ".editorconfig", ".properties", ".gradle",
}
MAX_UPLOAD = 104857600
MAX_EDIT = 1048576
UPLOAD_CHUNK = 1048576


def _s(v):
    return v if isinstance(v, str) else ""


def _str(v):
    return v if isinstance(v, str) else str(v)


def _num(v):
    if isinstance(v, bool):
        return 1 if v else 0
    return v if isinstance(v, (int, float)) else 0


def _int(v):
    return int(_num(v))


def _dict(v):
    return v if isinstance(v, dict) else {}


def _list(v):
    return v if isinstance(v, list) else []


def is_within(home, path):
    home_n = posixpath.normpath(_s(home))
    path_n = posixpath.normpath(_s(path))
    prefix = (home_n.rstrip("/") or "/") + "/"
    return path_n == home_n or path_n.startswith(prefix)


def safe_path(home, requested):
    if not isinstance(home, str) or "\x00" in home:
        return [False, "家目录非法"]
    home_n = posixpath.normpath(home)
    if not home_n.startswith("/"):
        return [False, "家目录必须是绝对路径"]
    if requested is None or requested == "":
        return [True, home_n]
    req = _str(requested)
    if "\x00" in req:
        return [False, "路径含非法字符"]
    if req.startswith("/"):
        candidate = posixpath.normpath(req)
    else:
        candidate = posixpath.normpath(posixpath.join(home_n, req))
    if not is_within(home_n, candidate):
        return [False, "路径超出家目录范围"]
    return [True, candidate]


def validate_real_path(home, real):
    if not is_within(home, real):
        return [False, 403, "目标路径超出家目录范围（符号链接）"]
    return [True, real]


def parent_join_path(home, real_parent, safe):
    checked = validate_real_path(home, real_parent)
    if not checked[0]:
        return checked
    return [True, posixpath.join(_s(real_parent),
                                  posixpath.basename(_s(safe)))]


def _is_lnk(mode):
    return isinstance(mode, int) and stat.S_ISLNK(mode)


def _is_dir_mode(mode):
    return isinstance(mode, int) and stat.S_ISDIR(mode)


def reject_symlink(mode, errno):
    if errno is None or errno == 2:
        return [True]
    if _is_lnk(mode):
        return [False, "目标文件是符号链接，拒绝写入"]
    return [False, errno]


def is_text_file(filename):
    ext = posixpath.splitext(_str(filename))[1]
    return ext == "" or ext.lower() in TEXT_EXTS


def entry_decision(exists, owned, username_given):
    if not exists:
        return [False, 404, "会话不存在"]
    if username_given and not owned:
        return [False, 403, "该会话属于其他用户"]
    return [True]


def sftp_error_response(kind, errno, action, sanitized):
    kind = _s(kind)
    action = _str(action)
    if "Permission" in kind:
        return [403, f"{action}失败：没有权限（{sanitized}）"]
    if "FileNotFound" in kind or errno == 2:
        return [404, f"{action}失败：文件或目录不存在"]
    if errno == 13:
        return [403, f"{action}失败：没有权限"]
    if errno == 39:
        return [400, "目录非空，请先清空目录后再删除"]
    if errno == 17:
        return [400, f"{action}失败：目标已存在"]
    if "SSH" in kind:
        return [502, "SSH 连接已断开"]
    if "OSError" in kind:
        return [400, f"{action}失败：{sanitized}"]
    return [400, f"{action}失败"]


def entry_info(attr, target_mode, real, home, stat_failed,
               normalize_failed):
    attr = _dict(attr)
    mode = attr.get("mode") or 0
    is_symlink = _is_lnk(mode)
    is_dir = _is_dir_mode(mode)
    broken = False
    outside = False
    if is_symlink:
        if stat_failed:
            broken = True
        else:
            is_dir = _is_dir_mode(target_mode)
    if normalize_failed:
        broken = True
    elif real:
        outside = not is_within(home, real)
    try:
        permissions = stat.filemode(mode)
    except Exception:
        permissions = ""
    return {
        "name": attr.get("name"),
        "size": attr.get("size") or 0,
        "mtime": attr.get("mtime") or 0,
        "mode": mode,
        "is_symlink": is_symlink,
        "is_dir": is_dir,
        "broken": broken,
        "outside": outside,
        "permissions": permissions,
    }


def sort_entries(entries):
    return sorted(_list(entries),
                  key=lambda e: (not _dict(e).get("is_dir"),
                                 _str(_dict(e).get("name") or "").lower()))


def upload_id_valid(upload_id):
    return isinstance(upload_id, str) and \
        re.fullmatch(r"[0-9a-f]{32}", upload_id) is not None


def total_chunks(size):
    size = _num(size)
    if size <= 0:
        return 0
    return -(-int(size) // UPLOAD_CHUNK) if float(size).is_integer() \
        else int(size // UPLOAD_CHUNK) + 1


def received_bytes(parts):
    total = 0
    indexes = set()
    for part in _list(parts):
        part = _dict(part)
        if part.get("exists"):
            total += _num(part.get("size"))
            indexes.add(_int(part.get("index")))
    return [total, sorted(indexes)]


def upload_progress(upload_id, meta, parts):
    meta = _dict(meta)
    total = meta.get("size") or 0
    received, indexes = received_bytes(parts)
    chunks = total_chunks(total)
    percent = round(100 * received / total, 1) if total else 0.0
    complete = bool(chunks) and len(indexes) >= chunks and \
        received >= _num(total)
    return {
        "uploadId": upload_id,
        "filename": meta.get("filename"),
        "receivedBytes": received,
        "totalBytes": total,
        "percent": percent,
        "chunksReceived": len(indexes),
        "totalChunks": chunks,
        "status": "complete" if complete else "uploading",
    }


def stale_decision(name, created, mtime, now):
    if not upload_id_valid(name):
        return "skip"
    cutoff = _num(now) - 86400
    if created:
        return "keep" if _num(created) > cutoff else "delete"
    return "keep" if _num(mtime) > cutoff else "delete"


def upload_owner_decision(meta, session):
    if not isinstance(meta, dict) or meta.get("sessionId") != session:
        return [False, 404, "上传任务不存在"]
    return [True]


def init_upload_validate(filename, size):
    base = posixpath.basename(_str(filename))
    if base in ("", ".", "..") or "\x00" in base:
        return [False, 400, "文件名非法"]
    if size is None or _num(size) <= 0:
        return [False, 400, "文件大小必须大于 0"]
    if _num(size) > MAX_UPLOAD:
        return [False, 413, "文件超过上传上限（100MB）"]
    return [True, {"filename": base, "totalChunks": total_chunks(size),
                   "chunkSize": UPLOAD_CHUNK}]


def chunk_validate(total, index, data_len):
    chunks = total_chunks(total)
    index = _int(index)
    data_len = _int(data_len)
    if index < 0 or index >= chunks:
        return [False, 400, f"chunkIndex 超出范围（0-{chunks - 1}）"]
    if index == chunks - 1:
        expected = _int(total) - index * UPLOAD_CHUNK
    else:
        expected = UPLOAD_CHUNK
    if data_len > expected:
        return [False, 400, "分块数据超过应有大小"]
    if data_len != expected:
        return [False, 400,
                f"分块数据不完整（应 {expected} 字节，收到 {data_len} 字节）"]
    return [True]


def request_validate(kind, home, safe, name, filename, size,
                     content_len, is_dir):
    if kind == "mkdir":
        name_s = _s(name)
        if "/" in name_s or name_s in (".", "..") or "\x00" in name_s:
            return [False, 400, "目录名非法"]
        if not safe and not name:
            return [False, 400, "path 与 name 至少给一个"]
    elif kind == "delete":
        if safe == home:
            return [False, 400, "不能删除家目录本身"]
    elif kind == "rename":
        if safe == home:
            return [False, 400, "不能重命名家目录本身"]
    elif kind == "download":
        if is_dir:
            return [False, 400, "不能下载目录"]
    elif kind == "read":
        if not is_text_file(filename):
            return [False, 415, "仅支持编辑文本文件，请下载查看"]
        if is_dir:
            return [False, 400, "不能编辑目录"]
        if _num(size) > MAX_EDIT:
            return [False, 413, "文件超过在线编辑上限（1024KB），请下载编辑"]
    elif kind == "write":
        if not is_text_file(filename):
            return [False, 415, "仅支持编辑文本文件"]
        if _num(content_len) > MAX_EDIT:
            return [False, 413, "内容超过在线编辑上限（1MB）"]
    elif kind == "upload":
        base = posixpath.basename(_str(filename))
        if base == "" or "\x00" in base:
            return [False, 400, "文件名非法"]
        if size and _num(size) > MAX_UPLOAD:
            return [False, 413, "文件超过上传上限（100MB）"]
    return [True]


def sftp_constants():
    return {
        "max_upload": MAX_UPLOAD,
        "max_edit": MAX_EDIT,
        "chunk_size": 65536,
        "upload_chunk_size": UPLOAD_CHUNK,
        "stale_hours": 24,
        "text_ext_count": len(TEXT_EXTS),
    }


def dispatch(op, inp):
    g = lambda k: inp.get(k)
    if op == "is_within":
        return is_within(g("home"), g("path"))
    if op == "safe_path":
        return safe_path(g("home"), g("requested"))
    if op == "validate_real_path":
        return validate_real_path(g("home"), g("real"))
    if op == "parent_join_path":
        return parent_join_path(g("home"), g("real_parent"), g("safe"))
    if op == "reject_symlink":
        return reject_symlink(g("mode"), g("errno"))
    if op == "is_text_file":
        return is_text_file(g("filename"))
    if op == "entry_decision":
        return entry_decision(g("exists"), g("owned"),
                              g("username_given"))
    if op == "sftp_error_response":
        return sftp_error_response(g("kind"), g("errno"), g("action"),
                                   g("sanitized"))
    if op == "entry_info":
        return entry_info(g("attr"), g("target_mode"), g("real"),
                          g("home"), g("stat_failed"),
                          g("normalize_failed"))
    if op == "sort_entries":
        return sort_entries(g("entries"))
    if op == "upload_id_valid":
        return upload_id_valid(g("id"))
    if op == "total_chunks":
        return total_chunks(g("size"))
    if op == "received_bytes":
        return received_bytes(g("parts"))
    if op == "upload_progress":
        return upload_progress(g("id"), g("meta"), g("parts"))
    if op == "stale_decision":
        return stale_decision(g("name"), g("created"), g("mtime"),
                              g("now"))
    if op == "upload_owner_decision":
        return upload_owner_decision(g("meta"), g("session"))
    if op == "init_upload_validate":
        return init_upload_validate(g("filename"), g("size"))
    if op == "chunk_validate":
        return chunk_validate(g("total"), g("index"), g("data_len"))
    if op == "request_validate":
        return request_validate(g("kind"), g("home"), g("safe"),
                                g("name"), g("filename"), g("size"),
                                g("content_len"), g("is_dir"))
    if op == "sftp_constants":
        return sftp_constants()
    raise KeyError(op)
