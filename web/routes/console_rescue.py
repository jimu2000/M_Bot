#!/usr/bin/env python3
"""串行控制台 Web 终端直连 + 半自动救砖 API（v2.43.13，Oracle only）。

复用已有的 Web 终端基础设施（web/ssh.py：POST /api/ssh/connect-console
建会话、/ws/ssh/{session_id} 推流、terminal.html 渲染），本文件只做
救机页的接线与半自动流程的 HTTP 壳：

  - POST /api/rescue/console-open：为指定实例建控制台连接 → 接通
    Web 终端会话 → 返回 terminal_url，前端新标签页打开 /terminal。
    须 confirm=true（建 OCI 连接 + 拨 SSH 会话是用户动作）。
  - POST /api/rescue/console-auto/start：建一轮半自动救砖（见
    oci/console_rescue.py），后台线程跑，返回 run_id。
  - GET /api/rescue/console-auto：列出当前用户未结束/历史轮次（摘要）。
  - GET /api/rescue/console-auto/{run_id}：轮询整轮状态（步骤列表 +
    日志 + terminal_url）。
  - POST /api/rescue/console-auto/{run_id}/confirm：确认门表态
    {step, confirm}（reboot 与 boot_single_user 两步必须经此确认
    才执行；拒绝则整轮停止）。
  - POST /api/rescue/console-auto/{run_id}/manual-done：手动步完成
    {step}（enter_efi_shell / boot_single_user）。
  - POST /api/rescue/console-auto/{run_id}/stop：随时停止（当前等待
    立刻中断，不再跑下一步）。

轮次只放内存（进程重启即丢；救砖是即时操作，不持久化）。每轮记
创建者，只允许创建者本人查/确认/停止。
"""

import logging
import threading
import uuid
from urllib.parse import quote

import paramiko
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from oci.client import OCIError
from oci.console_rescue import ConsoleRescueRun, OCIInstanceOps
from oci.rescue import create_console as rescue_create_console
from oci.rescue import delete_console as rescue_delete_console
from web import config
from web import ssh as web_ssh
from web.deps import (
    error_response,
    get_current_user,
    oci_error_response,
    resolve_profile,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# 内存轮次表：run_id -> ConsoleRescueRun（只放内存，进程重启即丢）。
_RUNS = {}
_RUNS_LOCK = threading.Lock()
_MAX_RUNS = 50


def _terminal_url(session_id, instance_id):
    """控制台终端页地址（terminal.html 经 ?session= 直连会话）。"""
    label = quote("串行控制台")
    return (f"/terminal?session={session_id}"
            f"&console_instance={quote(instance_id)}"
            f"&label={label}")


class _WebConsoleDriver:
    """oci.console_rescue 的控制台驱动协议（send / read_output），
    背后是 web/ssh.py 的会话管理器。"""

    def __init__(self, session_id, connection_id):
        self.session_id = session_id
        self.connection_id = connection_id

    def send(self, text):
        entry = web_ssh.manager.get(self.session_id)
        if entry is None:
            raise RuntimeError("控制台会话已关闭")
        entry["session"].send(text)

    def read_output(self):
        return web_ssh.manager.snapshot(self.session_id) or ""


def _web_console_factory(cli, instance_id, username):
    """建控制台驱动的工厂（供 ConsoleRescueRun 的 create_console 步用）。

    先走 oci.console 建 OCI 控制台连接，再按连接串两阶段直连
    （与 POST /api/ssh/connect-console 同款路径）。
    """

    def factory():
        connection = rescue_create_console(cli, instance_id)
        conn_str = (connection or {}).get("connection-string")
        if not conn_str:
            raise ValueError("控制台连接未返回连接串")
        host, port, conn_ocid, inst_id = \
            web_ssh.parse_console_connection_string(conn_str)
        session_id = web_ssh.manager.create_console_session(
            host, port, conn_ocid, inst_id,
            key_path=web_ssh._console_private_key_path(),
            creator=username)
        return _WebConsoleDriver(session_id, connection.get("id"))

    return factory


def _register_run(run):
    """入库；超量时先清掉最旧的已结束轮次。"""
    with _RUNS_LOCK:
        if len(_RUNS) >= _MAX_RUNS:
            finished = [rid for rid, r in _RUNS.items()
                        if r.status in ("done", "failed", "stopped")]
            for rid in sorted(
                    finished,
                    key=lambda r: _RUNS[r].updated_at)[:len(_RUNS) - _MAX_RUNS + 1]:
                _RUNS.pop(rid, None)
        _RUNS[run.run_id] = run


def _get_run(run_id, username):
    """取轮次：不存在 404，不是本人的 403。"""
    with _RUNS_LOCK:
        run = _RUNS.get(run_id)
    if run is None:
        return None, error_response(f"救砖轮次不存在：{run_id}",
                                    status_code=404)
    if run.creator != username:
        return None, error_response("该救砖轮次属于其他用户",
                                    status_code=403)
    return run, None


def _run_summary(run):
    return {
        "run_id": run.run_id,
        "instance_id": run.instance_id,
        "status": run.status,
        "current_step": run.current_step,
        "terminal_url": run.terminal_url,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


def _cleanup_console_connection(cli, connection):
    """尽力删掉刚建的 OCI 控制台连接（孤儿清理）。

    只在连接已建好、会话又没接通时调用；删除本身失败只记日志，
    绝不能掩盖原始错误。connection 为 None 或缺 id 时跳过。
    """
    if cli is None:
        return
    connection_id = (connection or {}).get("id")
    if not connection_id:
        return
    try:
        rescue_delete_console(cli, connection_id)
    except Exception:  # noqa: BLE001 - 清理失败不掩盖原始错误
        logger.warning("删除孤儿控制台连接失败：%s",
                       connection_id, exc_info=True)


class ConsoleOpenBody(BaseModel):
    """打开控制台终端请求体。"""

    instance_id: str
    confirm: bool = False


class ConsoleAutoStartBody(BaseModel):
    """开始半自动救砖请求体。"""

    instance_id: str
    arch: str = None
    tftp_server: str = None


class ConsoleAutoConfirmBody(BaseModel):
    """确认门表态请求体。"""

    step: str
    confirm: bool = False


class ConsoleAutoManualBody(BaseModel):
    """手动步完成请求体。"""

    step: str


@router.post("/api/rescue/console-open")
def console_open_endpoint(body: ConsoleOpenBody,
                          profile: str = Query(default=None),
                          region: str = Query(default=None),
                          username: str = Depends(get_current_user)):
    """为指定实例打开串行控制台 Web 终端：建 OCI 控制台连接 → 接通
    Web 终端会话 → 返回 terminal_url（前端新标签页打开）。

    须 confirm=true。连接串解析失败报 400；主机密钥未确认/已变更
    报 409（与 /api/ssh/connect-console 同款）；认证失败报 401；
    连不上报 502。

    幂等性：OCI 连接一旦建好、会话又没接通（409 / 401 / 502 /
    其它异常），立即尽力删掉刚建的连接，避免留下孤儿连接导致
    重试时 OCI 拒绝再建。成功返回时绝不删。
    """
    if not body.confirm:
        return error_response(
            "打开控制台终端需要确认：请求体须含 confirm=true",
            status_code=400)
    cli = None
    connection = None
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        connection = rescue_create_console(cli, body.instance_id)
        conn_str = (connection or {}).get("connection-string")
        if not conn_str:
            _cleanup_console_connection(cli, connection)
            return error_response("控制台连接未返回连接串",
                                  status_code=502)
        host, port, conn_ocid, inst_id = \
            web_ssh.parse_console_connection_string(conn_str)
    except ValueError as exc:
        _cleanup_console_connection(cli, connection)
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    try:
        session_id = web_ssh.manager.create_console_session(
            host, port, conn_ocid, inst_id,
            key_path=web_ssh._console_private_key_path(),
            creator=username)
    except (web_ssh.UnknownHostKeyError,
            web_ssh.HostKeyChangedError) as exc:
        _cleanup_console_connection(cli, connection)
        return web_ssh._host_key_error_response(exc)
    except paramiko.AuthenticationException:
        _cleanup_console_connection(cli, connection)
        return error_response(
            "串行控制台认证失败：服务端没有注册连接时那把 RSA 密钥对应"
            "的私钥，请检查后重试", status_code=401)
    except (paramiko.SSHException, OSError) as exc:
        _cleanup_console_connection(cli, connection)
        return error_response(
            f"串行控制台连接失败：{exc}", status_code=502)
    except Exception:
        _cleanup_console_connection(cli, connection)
        raise
    logger.info("串行控制台终端已打开：实例 %s -> 会话 %s",
                body.instance_id, session_id)
    return {"ok": True,
            "session_id": session_id,
            "instance_id": body.instance_id,
            "connection_id": connection.get("id"),
            "terminal_url": _terminal_url(session_id, body.instance_id)}


@router.post("/api/rescue/console-auto/start")
def console_auto_start_endpoint(body: ConsoleAutoStartBody,
                                profile: str = Query(default=None),
                                region: str = Query(default=None),
                                username: str = Depends(get_current_user)):
    """开始一轮半自动救砖（后台线程跑；重启与改启动参数前会停下
    等确认，随时可停）。返回 run_id 与初始状态，前端轮询
    GET /api/rescue/console-auto/{run_id}。"""
    try:
        cli, compartment_id = resolve_profile(profile, region)
        run = ConsoleRescueRun(
            run_id=str(uuid.uuid4()),
            instance_id=body.instance_id,
            instance_ops=OCIInstanceOps(cli, compartment_id),
            console_factory=_web_console_factory(
                cli, body.instance_id, username),
            tftp_server=body.tftp_server,
            arch=body.arch,
            creator=username)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    _register_run(run)

    def _background():
        try:
            run.run()
        except Exception as exc:  # noqa: BLE001 - 后台线程兜底，不静默丢异常
            logger.exception("半自动救砖轮次 %s 异常退出：%s",
                             run.run_id, exc)

    threading.Thread(target=_background, daemon=True,
                     name=f"console-rescue-{run.run_id[:8]}").start()
    logger.info("半自动救砖开始：实例 %s，轮次 %s",
                body.instance_id, run.run_id)
    return {"ok": True, "run_id": run.run_id, **run.status_dict()}


@router.get("/api/rescue/console-auto")
def console_auto_list(username: str = Depends(get_current_user)):
    """列出当前用户的救砖轮次（摘要，按更新时间倒序）。"""
    with _RUNS_LOCK:
        runs = [r for r in _RUNS.values() if r.creator == username]
    runs.sort(key=lambda r: r.updated_at, reverse=True)
    return {"ok": True, "runs": [_run_summary(r) for r in runs]}


@router.get("/api/rescue/console-auto/{run_id}")
def console_auto_status(run_id: str,
                        username: str = Depends(get_current_user)):
    """轮询一轮半自动救砖的状态（步骤列表 + 日志 + 终端地址）。"""
    run, err = _get_run(run_id, username)
    if err is not None:
        return err
    return {"ok": True, **run.status_dict()}


@router.post("/api/rescue/console-auto/{run_id}/confirm")
def console_auto_confirm(run_id: str,
                         body: ConsoleAutoConfirmBody,
                         username: str = Depends(get_current_user)):
    """确认门表态：{step, confirm}。只有轮次正停在该步的确认门上时
    有效，否则报 409；confirm=false 等于拒绝，整轮停止。"""
    run, err = _get_run(run_id, username)
    if err is not None:
        return err
    if not run.confirm(body.step, approved=body.confirm):
        return error_response(
            f"轮次当前不在步骤 {body.step} 的确认门上（状态 "
            f"{run.status}，当前步 {run.current_step}）",
            status_code=409)
    return {"ok": True, "run_id": run_id, "step": body.step,
            "confirmed": bool(body.confirm), **run.status_dict()}


@router.post("/api/rescue/console-auto/{run_id}/manual-done")
def console_auto_manual_done(run_id: str,
                             body: ConsoleAutoManualBody,
                             username: str = Depends(get_current_user)):
    """手动步完成：{step}。只有轮次正停在该步的手动等待上时有效，
    否则报 409。"""
    run, err = _get_run(run_id, username)
    if err is not None:
        return err
    if not run.mark_manual_done(body.step):
        return error_response(
            f"轮次当前不在步骤 {body.step} 的手动等待上（状态 "
            f"{run.status}，当前步 {run.current_step}）",
            status_code=409)
    return {"ok": True, "run_id": run_id, "step": body.step,
            **run.status_dict()}


@router.post("/api/rescue/console-auto/{run_id}/stop")
def console_auto_stop(run_id: str,
                      username: str = Depends(get_current_user)):
    """停止一轮半自动救砖：当前等待立刻中断，不再跑下一步。"""
    run, err = _get_run(run_id, username)
    if err is not None:
        return err
    run.stop()
    return {"ok": True, "run_id": run_id, **run.status_dict()}
