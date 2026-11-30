#!/usr/bin/env python3
"""C-07 / C-08 回归测试（ChatGPT v2.30.0 审计，2026-01-07 核实报告）。

C-07（中）：SFTP 上传目标本身是符号链接时可绕过家目录限制。
  直接上传与分块上传完成两处在 open 前 lstat 目标，符号链接直接
  拒绝写入（403），远端不写出。
C-08（低）：超限直接上传先 open("wb") 截断、再 remove，会把事前
  已存在的原文件一并销毁。修复为 open 前先预判总大小，超限直接
  413、根本不开远端文件；旧文件仍在，超限的新文件不留残留。

Mock 方式沿用 tests/test_web_sftp.py：mock SFTPClient（normalize
原样返回），lstat/stat 按测试需要显式设定——目标不存在时抛
OSError(2)，目标是符号链接/普通文件时返回对应 st_mode 的替身。
"""

import io
import os
import stat
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from web.sftp import CHUNK_UPLOAD_SIZE, router

HOME = "/home/testuser"
SESSION_ID = "session-1234"

app = FastAPI()
app.include_router(router)


class _StubSessionStore:
    """测试用认证存储：只有 token=good-token 能登录。"""

    def get(self, token):
        return {"username": "tester"} if token == "good-token" else None


def _make_attr(name, mode, size=0, mtime=1700000000):
    """造一个 SFTPAttributes 替身（只含接口用到的字段）。"""
    return SimpleNamespace(filename=name, st_mode=mode,
                           st_size=size, st_mtime=mtime)


def _make_mock_sftp():
    """造一个 mock SFTPClient：normalize 原样返回；lstat/stat 默认
    目标不存在（OSError errno 2，即新建文件）。"""
    sftp = MagicMock()
    sftp.normalize.side_effect = lambda p: p
    sftp.lstat.side_effect = OSError(2, "No such file")
    sftp.stat.side_effect = OSError(2, "No such file")
    return sftp


def _make_entry(sftp=None, home=HOME):
    """造一条 manager 会话记录（sftp 已缓存，家目录已知）。"""
    return {"session": MagicMock(),
            "sftp": sftp if sftp is not None else _make_mock_sftp(),
            "sftp_home": home}


class _SFTPTestCase(unittest.TestCase):
    """REST 测试基类：认证走 stub，manager 走 mock，DATA_DIR 走临时目录。"""

    def setUp(self):
        self._auth_patch = patch("web.ssh.session_store", _StubSessionStore())
        self._auth_patch.start()
        self.addCleanup(self._auth_patch.stop)
        self._mgr_patch = patch("web.sftp.manager")
        self.mock_manager = self._mgr_patch.start()
        self.addCleanup(self._mgr_patch.stop)
        self.sftp = _make_mock_sftp()
        self.entry = _make_entry(self.sftp)
        self.mock_manager.get.return_value = self.entry
        self._tmp = tempfile.TemporaryDirectory()
        self._data_dir_patcher = patch("web.config.DATA_DIR", self._tmp.name)
        self._data_dir_patcher.start()
        self.addCleanup(self._data_dir_patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        self.client = TestClient(app, raise_server_exceptions=False)

    def _auth_cookies(self):
        return {"mbot_session": "good-token"}

    def _set_target_symlink(self):
        """远端预置指向家目录外的符号链接：lstat 见到链接本身。"""
        self.sftp.lstat.side_effect = None
        self.sftp.lstat.return_value = _make_attr(
            "link.txt", stat.S_IFLNK | 0o777)

    def _set_target_regular(self, size=7):
        """远端目标是已存在的普通文件：lstat/stat 均见到它。"""
        attr = _make_attr("old.txt", stat.S_IFREG | 0o644, size=size)
        self.sftp.lstat.side_effect = None
        self.sftp.lstat.return_value = attr
        self.sftp.stat.side_effect = None
        self.sftp.stat.return_value = attr

    def _init_chunked(self, filename, size):
        r = self.client.post(
            f"/api/ssh/sessions/{SESSION_ID}/sftp/upload/init",
            json={"filename": filename, "size": size},
            headers={"Cookie": "mbot_session=good-token"})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["uploadId"]

    def _upload_chunk(self, upload_id, index, data):
        return self.client.post(
            f"/api/ssh/sessions/{SESSION_ID}/sftp/upload/chunk"
            f"?uploadId={upload_id}&chunkIndex={index}",
            files={"file": ("chunk", io.BytesIO(data))},
            headers={"Cookie": "mbot_session=good-token"})


class TestC07SymlinkTarget(_SFTPTestCase):
    """C-07：上传目标是符号链接时拒绝写入。"""

    def test_direct_upload_symlink_target_rejected(self):
        # Target is a symlink escaping home: direct upload must fail 403 and never open the target. 目标是跳出家目录的符号链接：直接上传必须 403，且绝不打开目标。
        self._set_target_symlink()
        self.sftp.open.return_value = MagicMock()
        resp = self.client.post(
            "/api/ssh/sessions/sid-1/sftp/upload",
            files={"file": ("link.txt", b"evil")},
            cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 403)
        self.sftp.open.assert_not_called()
        self.sftp.remove.assert_not_called()

    def test_chunked_complete_symlink_target_rejected(self):
        # Same for chunked-upload complete: all chunks arrive, but complete must fail 403 without writing. 分块上传完成同样：分块都到了，complete 也必须 403 且不写出。
        upload_id = self._init_chunked("link.txt", 100)
        r = self._upload_chunk(upload_id, 0, b"x" * 100)
        self.assertEqual(r.status_code, 200, r.text)
        self._set_target_symlink()
        self.sftp.open.return_value = MagicMock()
        resp = self.client.post(
            f"/api/ssh/sessions/{SESSION_ID}/sftp/upload/complete",
            json={"uploadId": upload_id},
            headers={"Cookie": "mbot_session=good-token"})
        self.assertEqual(resp.status_code, 403)
        self.sftp.open.assert_not_called()
        # A failed complete keeps the temp chunks so the frontend can retry. 失败的 complete 保留临时分块，供前端重试。
        upload_dir = os.path.join(self._tmp.name, "sftp_uploads", upload_id)
        self.assertTrue(os.path.exists(upload_dir))

    def test_direct_upload_regular_file_still_works(self):
        # Normal overwrite of an existing regular file is unaffected. 覆盖已存在的普通文件不受影响。
        self._set_target_regular()
        mock_file = MagicMock()
        self.sftp.open.return_value = mock_file
        resp = self.client.post(
            "/api/ssh/sessions/sid-1/sftp/upload",
            files={"file": ("old.txt", b"newdata")},
            cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.sftp.open.assert_called_once_with("/home/testuser/old.txt", "wb")
        mock_file.write.assert_called_once_with(b"newdata")

    def test_direct_upload_new_file_still_works(self):
        # A brand-new target (lstat errno 2) is unaffected. 全新目标（lstat 报不存在）不受影响。
        mock_file = MagicMock()
        self.sftp.open.return_value = mock_file
        resp = self.client.post(
            "/api/ssh/sessions/sid-1/sftp/upload",
            files={"file": ("fresh.txt", b"hi")},
            cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.sftp.open.assert_called_once_with(
            "/home/testuser/fresh.txt", "wb")

    def test_direct_upload_lstat_generic_failure_treated_as_new_file(self):
        # Paramiko raises bare OSError("Failure") with errno None when the
        # server answers generic SSH_FX_FAILURE for a missing file (the
        # loopback test server does this): that must not block a new upload.
        # 服务端回通用 Failure、无 errno 时也按新建文件放行（回环服务端实测行为）。
        self.sftp.lstat.side_effect = OSError("Failure")
        mock_file = MagicMock()
        self.sftp.open.return_value = mock_file
        resp = self.client.post(
            "/api/ssh/sessions/sid-1/sftp/upload",
            files={"file": ("fresh2.txt", b"hi")},
            cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.sftp.open.assert_called_once_with(
            "/home/testuser/fresh2.txt", "wb")

    def test_chunked_complete_regular_file_still_works(self):
        # Chunked complete onto a regular file still writes in order. 分块完成写普通文件仍按序写入。
        upload_id = self._init_chunked("big.bin", 100)
        self._upload_chunk(upload_id, 0, b"x" * 100)
        self._set_target_regular(size=100)
        remote_file = MagicMock()
        self.sftp.open.return_value = remote_file
        resp = self.client.post(
            f"/api/ssh/sessions/{SESSION_ID}/sftp/upload/complete",
            json={"uploadId": upload_id},
            headers={"Cookie": "mbot_session=good-token"})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["size"], 100)
        self.sftp.open.assert_called_once_with("/home/testuser/big.bin", "wb")


class TestC08OversizePreservesOldFile(_SFTPTestCase):
    """C-08：超限上传不得销毁事前已存在的原文件。"""

    def test_oversize_preserves_preexisting_file(self):
        # Pre-existing file + oversize upload: 413, remote file never opened (never truncated) and never removed. 同名旧文件 + 超限上传：413，远端文件既不开（不截断）也不删。
        self._set_target_regular(size=7)
        mock_file = MagicMock()
        self.sftp.open.return_value = mock_file
        with patch("web.sftp.MAX_UPLOAD_BYTES", 5):
            resp = self.client.post(
                "/api/ssh/sessions/sid-1/sftp/upload",
                files={"file": ("old.txt", b"0123456789")},
                cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 413)
        self.sftp.open.assert_not_called()
        self.sftp.remove.assert_not_called()
        mock_file.write.assert_not_called()

    def test_oversize_new_file_leaves_no_residue(self):
        # No pre-existing file + oversize upload: 413 and nothing is created on the remote side. 超限的新文件：413，远端不留残留。
        mock_file = MagicMock()
        self.sftp.open.return_value = mock_file
        with patch("web.sftp.MAX_UPLOAD_BYTES", 5):
            resp = self.client.post(
                "/api/ssh/sessions/sid-1/sftp/upload",
                files={"file": ("big.bin", b"0123456789")},
                cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 413)
        self.sftp.open.assert_not_called()
        self.sftp.remove.assert_not_called()

    def test_upload_exactly_at_limit_ok(self):
        # Boundary: exactly MAX_UPLOAD_BYTES is allowed. 边界：恰好等于上限时放行。
        self._set_target_regular(size=5)
        mock_file = MagicMock()
        self.sftp.open.return_value = mock_file
        with patch("web.sftp.MAX_UPLOAD_BYTES", 5):
            resp = self.client.post(
                "/api/ssh/sessions/sid-1/sftp/upload",
                files={"file": ("old.txt", b"01234")},
                cookies=self._auth_cookies())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["size"], 5)
        self.sftp.open.assert_called_once_with("/home/testuser/old.txt", "wb")

    def test_chunked_complete_size_already_capped_at_init(self):
        # Chunked complete is out of scope for C-08 (init already caps size); a complete within the cap still works. 分块完成不在 C-08 范围内（init 已限大小）；限额内的完成仍正常。
        upload_id = self._init_chunked("ok.bin", 100)
        self._upload_chunk(upload_id, 0, b"x" * 100)
        remote_file = MagicMock()
        self.sftp.open.return_value = remote_file
        resp = self.client.post(
            f"/api/ssh/sessions/{SESSION_ID}/sftp/upload/complete",
            json={"uploadId": upload_id},
            headers={"Cookie": "mbot_session=good-token"})
        self.assertEqual(resp.status_code, 200, resp.text)


if __name__ == "__main__":
    unittest.main()
