#!/usr/bin/env python3
"""安全防护 Web 入口（顶层 /security-guard 页的 API）。

给已运行实例单独安装 / 重装安全加固（dd_security.sh + 配套
guard 文件），不再只能靠 DD 时勾选。底层逻辑在
web/security_install.py（与 Telegram 菜单 54 共用）；本模块只做
HTTP 接线与两步确认：

  - GET /api/security-guard/status?instance_id=&profile=&region=：
    只读探测（guard 文件 / cron / done 标记），不改任何东西。
  - POST /api/security-guard/install：body {instance_id, profile,
    region, confirmed}。未确认时只返回预览（目标 IP、端口试探
    顺序、是否受保护实例、文件清单、警告），绝不连 SSH 执行；
    confirmed=true 才同步执行（apt 装包可能数分钟，前端显示
    等待），返回日志尾部 + 核查结果；超时 / 失败明确报错。

受保护机器（面板本机 / 哨兵）允许装，但预览里 protected=true，
前端必须醒目提示并二次确认。鉴权走 get_current_user（与防火墙 /
一键 DD 同规矩）；CSRF 由 web/app.py 中间件统一校验 /api/* 写
接口，本模块不另开后门。
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from web.deps import error_response, get_current_user
from web.security_install import (SecurityInstallError,
                                  install_security_guard,
                                  preview_security_install,
                                  probe_security_status)

router = APIRouter()


class InstallBody(BaseModel):
    instance_id: str = ""
    profile: str = ""
    region: str = None
    confirmed: bool = False


def _install_error(exc):
    """SecurityInstallError -> 502 统一错误响应（带日志尾部/核查）。"""
    extra = {}
    if exc.log_tail:
        extra["log_tail"] = exc.log_tail
    if exc.checks:
        extra["checks"] = exc.checks
    return error_response(str(exc), status_code=502, extra=extra)


@router.get("/api/security-guard/status")
def security_guard_status(instance_id: str = Query(default=""),
                          profile: str = Query(default=None),
                          region: str = Query(default=None),
                          user: str = Depends(get_current_user)):
    """某实例安全防护状态（只读探测）。"""
    if not (instance_id or "").strip():
        return error_response("缺少 instance_id（要探测的实例）。",
                              status_code=400)
    try:
        result = probe_security_status(
            instance_id, profile=profile or None, region=region)
    except SecurityInstallError as exc:
        return _install_error(exc)
    return {"ok": True, **result}


@router.post("/api/security-guard/install")
def security_guard_install(body: InstallBody,
                           user: str = Depends(get_current_user)):
    """安装 / 重装安全防护（两步确认：未确认只返回预览）。"""
    instance_id = (body.instance_id or "").strip()
    if not instance_id:
        return error_response("缺少 instance_id（要装防护的实例）。",
                              status_code=400)
    profile = body.profile or None
    if not body.confirmed:
        try:
            preview = preview_security_install(
                instance_id, profile=profile, region=body.region)
        except SecurityInstallError as exc:
            return _install_error(exc)
        return {"ok": True, "needs_confirm": True, "preview": preview}
    try:
        result = install_security_guard(
            instance_id, profile=profile, region=body.region)
    except SecurityInstallError as exc:
        return _install_error(exc)
    return {"ok": True, **result}
