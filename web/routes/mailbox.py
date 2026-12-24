#!/usr/bin/env python3
"""收信邮箱 Web 面板路由（Cloudflare Worker 临时邮箱）。

核心逻辑在 tgbot/inbox.py（与机器人端共用配置），本模块只做
HTTP 层：鉴权、参数校验、SSRF 防护、错误转统一格式。

  - GET  /api/mailbox/config        -> public_config（密码永不返回）
  - POST /api/mailbox/config        -> 保存配置（密码留空保持不变）
  - POST /api/mailbox/test          -> 测试 Worker 连接
  - POST /api/mailbox/addresses     -> 生成地址，201 {address, address_id}
  - GET  /api/mailbox/addresses     -> {results,total,has_more}（domain/query 过滤）
  - DELETE /api/mailbox/addresses/{id}
  - GET  /api/mailbox/mails         -> {results,total,has_more}（address/domain/full）
  - GET  /api/mailbox/mails/{id}    -> {mail} 全文详情（服务端扫描定位）
  - GET  /api/mailbox/domains       -> {results}（配置域名 ∪ Worker 域名）
  - DELETE /api/mailbox/mails/{id}
  - GET  /api/mailbox/qr?text=...   -> 二维码 PNG（地址/验证码扫码复制）

未配置时列表类接口降级返回 {ok:true, configured:false, results:[]}，
不报错，页面据此提示先填配置。全部接口需登录。
"""

import logging
import re
from typing import List, Optional, Union

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from web.deps import error_response, get_current_user
from web.security import is_blocked_private_url

logger = logging.getLogger(__name__)

router = APIRouter()

try:
    from tgbot.inbox import (  # noqa: F401
        InboxError,
        MailNotFoundError,
        create_address,
        delete_address,
        delete_mail,
        fetch_domains,
        get_mail,
        inbox_configured,
        list_addresses,
        list_addresses_page,
        list_mails,
        list_mails_page,
        load_inbox_config,
        public_config,
        qr_png_bytes,
        test_connection,
        update_inbox_config,
    )
except ImportError as exc:  # 核心模块未就绪时面板不崩，接口降级为未配置
    logger.warning("tgbot.inbox 未就绪，收信邮箱接口降级：%s", exc)

    class InboxError(Exception):
        """核心模块缺失时的占位异常（与真实模块同名同义）。"""

    class MailNotFoundError(InboxError):
        """占位：邮件不存在。"""

    def _not_ready(*_args, **_kwargs):
        raise InboxError("收信邮箱核心模块未就绪，请稍后再试。")

    load_inbox_config = _not_ready
    update_inbox_config = _not_ready
    create_address = _not_ready
    list_addresses = _not_ready
    list_addresses_page = _not_ready
    delete_address = _not_ready
    list_mails = _not_ready
    list_mails_page = _not_ready
    get_mail = _not_ready
    delete_mail = _not_ready
    fetch_domains = _not_ready
    test_connection = _not_ready
    qr_png_bytes = _not_ready

    def public_config(cfg=None):
        return {"worker_url": "", "domains": [], "notify_enabled": False,
                "password_set": False, "configured": False}

    def inbox_configured():
        return False


class MailboxConfigBody(BaseModel):
    worker_url: Optional[str] = None
    admin_password: Optional[str] = None
    domains: Optional[Union[List[str], str]] = None
    notify_enabled: Optional[bool] = None


class MailboxAddressBody(BaseModel):
    name: Optional[str] = None
    domain: Optional[str] = None


def _public_payload():
    """public_config + ok，防御性剔除任何密码字段（永不返回密码）。"""
    payload = dict(public_config() or {})
    payload.pop("admin_password", None)
    payload.pop("password", None)
    payload["ok"] = True
    return payload


def _parse_domains(value):
    """域名入参归一化：list 或逗号/空白分隔字符串 -> 去重保序的 list。"""
    if value is None:
        return None
    if isinstance(value, str):
        parts = re.split(r"[\s,;，；]+", value)
    else:
        parts = []
        for item in value:
            parts.extend(re.split(r"[\s,;，；]+", str(item or "")))
    seen = set()
    domains = []
    for part in parts:
        domain = part.strip().strip(".").lower()
        if domain and domain not in seen:
            seen.add(domain)
            domains.append(domain)
    return domains


def _coerce_id(raw):
    """路径 id：纯数字转 int（核心模块多为整数主键），其余原样字符串。"""
    text = str(raw).strip()
    return int(text) if text.isdigit() else text


_DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"[a-z]{2,63}$")
_ADDRESS_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,253}$")


def _clean_domain_param(domain):
    """域名参数归一化校验：空->None，非法->抛 ValueError。"""
    wanted = (domain or "").strip().lower().strip(".")
    if not wanted:
        return None
    if not _DOMAIN_RE.match(wanted):
        raise ValueError("域名格式不正确。")
    return wanted


def _clean_address_param(address):
    wanted = (address or "").strip()
    if not wanted:
        return None
    if not _ADDRESS_RE.match(wanted):
        raise ValueError("邮箱地址格式不正确。")
    return wanted


def _page_payload(page, limit, offset):
    page = page if isinstance(page, dict) else {}
    return {"ok": True, "configured": True,
            "results": page.get("results") or [],
            "total": page.get("total"),
            "has_more": bool(page.get("has_more")),
            "limit": page.get("limit", limit),
            "offset": page.get("offset", offset)}


@router.get("/api/mailbox/config")
def mailbox_get_config(user: str = Depends(get_current_user)):
    """当前配置（脱敏：只含 password_set，不含密码原文）。"""
    try:
        return _public_payload()
    except InboxError as exc:
        return error_response(str(exc), status_code=400)


@router.post("/api/mailbox/config")
def mailbox_set_config(body: MailboxConfigBody,
                       user: str = Depends(get_current_user)):
    """保存配置：只更新传了的字段，admin_password 留空保持不变。"""
    kwargs = {}
    if body.worker_url is not None:
        worker_url = body.worker_url.strip().rstrip("/")
        if worker_url:
            if not (worker_url.startswith("http://")
                    or worker_url.startswith("https://")):
                return error_response(
                    "Worker 地址格式不正确：请以 http:// 或 https:// 开头。",
                    status_code=400)
            # SSRF（仿 bark.py）：Worker 地址由面板服务端请求，指向
            # 内网段等于把面板当跳板；fail_closed=True 时域名解析
            # 失败也拒绝保存。*.workers.dev 等公网域名解析为公网
            # IP，正常放行。
            blocked, reason = is_blocked_private_url(
                worker_url, fail_closed=True)
            if blocked:
                return error_response(f"Worker 地址被拒绝：{reason}",
                                      status_code=400)
        kwargs["worker_url"] = worker_url
    if body.admin_password:
        kwargs["admin_password"] = body.admin_password
    if body.domains is not None:
        kwargs["domains"] = _parse_domains(body.domains)
    if body.notify_enabled is not None:
        kwargs["notify_enabled"] = bool(body.notify_enabled)
    if not kwargs:
        return error_response("没有要保存的修改。", status_code=400)
    try:
        update_inbox_config(**kwargs)
        return _public_payload()
    except (InboxError, ValueError) as exc:
        return error_response(str(exc), status_code=400)


@router.post("/api/mailbox/test")
def mailbox_test(user: str = Depends(get_current_user)):
    """测试 Worker 连接，返回 {ok, domains}。"""
    try:
        result = test_connection() or {}
    except InboxError as exc:
        return error_response(str(exc), status_code=400)
    if isinstance(result, dict) and result.get("ok") is False:
        return error_response(
            str(result.get("error") or "连接测试失败，请检查 Worker 地址与管理员密码。"),
            status_code=400)
    payload = {"ok": True}
    if isinstance(result, dict):
        payload.update(result)
        payload["ok"] = True
    return payload


@router.post("/api/mailbox/addresses")
def mailbox_create_address(body: MailboxAddressBody,
                           user: str = Depends(get_current_user)):
    """生成随机地址（可选前缀 name、域名 domain），201。"""
    name = (body.name or "").strip() or None
    domain = (body.domain or "").strip() or None
    try:
        result = create_address(name=name, domain=domain) or {}
    except InboxError as exc:
        return error_response(str(exc), status_code=400)
    payload = {"ok": True}
    payload.update(result)
    return JSONResponse(status_code=201, content=payload)


@router.get("/api/mailbox/addresses")
def mailbox_list_addresses(limit: int = Query(50, ge=1, le=200),
                           offset: int = Query(0, ge=0),
                           domain: Optional[str] = None,
                           query: Optional[str] = Query(None, max_length=128),
                           user: str = Depends(get_current_user)):
    """子邮箱列表（domain 精确过滤/query 搜索，分页）；只读。

    未配置时降级返回空列表。地址行已白名单脱敏，
    password/jwt 永不返回。
    """
    try:
        wanted_domain = _clean_domain_param(domain)
        if not inbox_configured():
            return {"ok": True, "configured": False, "results": [],
                    "total": 0, "has_more": False,
                    "limit": limit, "offset": offset}
        page = list_addresses_page(limit, offset, domain=wanted_domain,
                                   query=(query or "").strip() or None)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except InboxError as exc:
        return error_response(str(exc), status_code=400)
    return _page_payload(page, limit, offset)


@router.delete("/api/mailbox/addresses/{address_id}")
def mailbox_delete_address(address_id: str,
                           user: str = Depends(get_current_user)):
    """删除一个地址。"""
    try:
        delete_address(_coerce_id(address_id))
    except InboxError as exc:
        return error_response(str(exc), status_code=400)
    return {"ok": True}


@router.get("/api/mailbox/mails")
def mailbox_list_mails(limit: int = Query(50, ge=1, le=200),
                       offset: int = Query(0, ge=0),
                       address: Optional[str] = None,
                       domain: Optional[str] = None,
                       full: bool = False,
                       user: str = Depends(get_current_user)):
    """邮件历史列表（子邮箱/域名过滤，分页，full=1 带全文）；只读。

    域名过滤由核心层服务端扫描分页（精确后缀），一页满额、
    has_more 真实；管理员密码只在服务端使用，永不下发。
    """
    try:
        wanted_address = _clean_address_param(address)
        wanted_domain = _clean_domain_param(domain)
        if not inbox_configured():
            return {"ok": True, "configured": False, "results": [],
                    "total": 0, "has_more": False,
                    "limit": limit, "offset": offset}
        page = list_mails_page(limit, offset, address=wanted_address,
                               domain=wanted_domain, full=full)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except InboxError as exc:
        return error_response(str(exc), status_code=400)
    return _page_payload(page, limit, offset)


@router.get("/api/mailbox/mails/{mail_id}")
def mailbox_get_mail(mail_id: str,
                     address: Optional[str] = None,
                     user: str = Depends(get_current_user)):
    """单封邮件全文详情；只读，需管理员登录。

    Worker 无详情端点，核心层按 address 扫描定位同 id，
    正文纯文本优先、HTML 服务端消毒。
    """
    try:
        wanted_address = _clean_address_param(address)
        if not inbox_configured():
            return error_response("收信邮箱还没配置。", status_code=400)
        mail = get_mail(_coerce_id(mail_id), address=wanted_address)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except MailNotFoundError as exc:
        return error_response(str(exc), status_code=404)
    except InboxError as exc:
        return error_response(str(exc), status_code=400)
    return {"ok": True, "configured": True, "mail": mail}


@router.delete("/api/mailbox/mails/{mail_id}")
def mailbox_delete_mail(mail_id: str,
                        user: str = Depends(get_current_user)):
    """删除一封邮件。"""
    try:
        delete_mail(_coerce_id(mail_id))
    except InboxError as exc:
        return error_response(str(exc), status_code=400)
    return {"ok": True}


@router.get("/api/mailbox/domains")
def mailbox_list_domains(user: str = Depends(get_current_user)):
    """可用域名：配置 domains ∪ Worker /open_api/settings 域名。

    不写死真实域名；未配置时降级返回配置里已填的域名。
    """
    configured_domains = list(public_config().get("domains") or [])
    try:
        if not inbox_configured():
            return {"ok": True, "configured": False,
                    "results": configured_domains}
        merged = list(configured_domains)
        try:
            worker_domains = fetch_domains() or []
        except InboxError:
            # Worker 暂时拉不到域名时降级用配置域名，不让
            # 历史筛选下拉整体失效。
            worker_domains = []
        for domain in worker_domains:
            if domain not in merged:
                merged.append(domain)
        return {"ok": True, "configured": True, "results": merged}
    except InboxError as exc:
        return error_response(str(exc), status_code=400)


@router.get("/api/mailbox/qr")
def mailbox_qr(text: str = Query(..., min_length=1, max_length=512),
               user: str = Depends(get_current_user)):
    """把地址/验证码编成二维码 PNG（扫码复制，复制内容给二维码）。

    需登录；text 长度上限 512（Query 校验，超限 422），空/编码
    失败由核心层抛 InboxError 转 400。响应 no-store：图里是
    地址/验证码原文，不进浏览器/代理缓存。
    """
    try:
        png = qr_png_bytes(text)
    except InboxError as exc:
        return error_response(str(exc), status_code=400)
    return Response(content=png, media_type="image/png",
                    headers={"Cache-Control": "private, no-store"})
