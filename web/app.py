#!/usr/bin/env python3
"""Web 面板入口（FastAPI）。

启动方式（三选一）：
    uvicorn web.app:app --host 127.0.0.1 --port 9527
    python3 -m web.app
    uvicorn --factory web.app:create_app --host 127.0.0.1 --port 9527

启动前必须设置管理员密码哈希（否则拒绝启动）：
    python3 -m web.auth          # 交互生成哈希
    export MBOT_WEB_PASSWORD_HASH='<生成的哈希>'

WebSocket 路由（Web SSH 终端）在 web/ssh.py 里，由另一个子代理负责；
导入失败时跳过并打印警告，不让面板崩掉。
"""

import logging
import os
import re
import sys
from contextlib import asynccontextmanager
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from web import config
from web.security import verify_csrf_token

logger = logging.getLogger(__name__)

# CSRF 校验豁免路径：登录本身还没有会话（token 无从绑定），
# Telegram 登录同理；其余 /api/* 写接口一律校验。
_CSRF_EXEMPT_PATHS = (
    "/api/auth/login",
    "/api/auth/telegram/send-code",
    "/api/auth/telegram/verify",
    "/api/auth/telegram/magic-login",
)
_WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")


def _security_headers(response):
    """安全响应头（CSP 等）。

    CSP 以 default-src 'self' 打底；script-src 不再含 'unsafe-inline'
    （2026-11-30 哨兵侦察跟进：原来 5 处内联 <script>——主题初始化、
    Clarity、Matomo 各一处，登录页另有 Clarity/Matomo 两处——已全部
    外联到 /static/js/theme-init.js、clarity-loader.js、matomo-loader.js，
    服务端值改走 script 标签的 data-* 属性传入）；xterm.js 已自托管
    （web/static/js/vendor/），CSP 不再放行任何第三方脚本源（统计除外）；Clarity（www.clarity.ms / *.clarity.ms）
    与 Matomo 只在配置了对应 ID/地址时才放行（见 config.CLARITY_ID /
    MATOMO_URL）。style-src 只放 'self'（内联 <style> 块已外联到
    pages-extra.css）；行内 style 属性仍多（300+ 处），故保留
    style-src-attr 'unsafe-inline'，只放行属性不放行 <style> 元素。
    X-Frame-Options / X-Content-Type-Options / Referrer-Policy 由
    应用层独家负责：nginx 模板不再重复加这三项，否则同一响应会
    出现 DENY + SAMEORIGIN 冲突值与重复的 nosniff（2026-11-30
    哨兵侦察：同一响应里 X-Frame-Options 同时有 DENY 与 SAMEORIGIN）。
    """
    script_src = ["'self'",
                  "https://iooc.eu.org",
                  "https://www.clarity.ms", "https://*.clarity.ms"]
    connect_src = ["'self'", "https://iooc.eu.org"]
    if config.MATOMO_URL:
        matomo_host = config.MATOMO_URL.rstrip("/")
        script_src.append(matomo_host)
        connect_src.append(matomo_host)
    csp = (
        "default-src 'self'; "
        f"script-src {' '.join(script_src)}; "
        "style-src 'self'; "
        "style-src-attr 'unsafe-inline'; "
        "img-src 'self' data: https:; "
        f"connect-src {' '.join(connect_src)}; "
        "font-src 'self'; object-src 'none'; base-uri 'self'; "
        "frame-ancestors 'none'")
    response.headers["Content-Security-Policy"] = csp
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _csrf_check(request):
    """CSRF 校验：返回 None 表示通过，否则返回错误响应体（dict）。

    规则（2026-11-29 审计，2026-11-30 第五份审计 L7 收紧，
    P1-14 起默认开启严格模式）：
      - 只对 /api/* 的写方法校验；登录/Telegram 登录豁免（无会话可绑）。
      - 带 Origin/Referer 的请求（浏览器）：跨站直接 403；同站须带
        与会话绑定的 X-CSRF-Token（一次性含义：token 随会话走，会话
        吊销/改密即失效；前端 MBot.api 自动附带，见 static/js/app.js）。
      - 不带 Origin/Referer 的请求：默认直接 403（严格模式）；
        只有显式设 MBOT_CSRF_REQUIRE_ORIGIN=0 才回到旧行为——
        记一条告警日志后仍放行，供确认有非浏览器调用的环境临时用。
      - 同站 Origin/Referer 但请求完全没有会话 cookie 时跳过
        token 校验：没有可伪造的会话，CSRF 无从谈起，交给路由
        自身的 get_current_user 返回 401（否则未登录的写请求会
        被 403 掩盖成 CSRF 失败）。
    """
    path = request.url.path
    if not path.startswith("/api/"):
        return None
    if request.method not in _WRITE_METHODS:
        return None
    if any(path == p or path.startswith(p + "/")
           for p in _CSRF_EXEMPT_PATHS):
        return None
    origin = (request.headers.get("origin") or "").strip()
    referer = (request.headers.get("referer") or "").strip()
    if not origin and not referer:
        if config.CSRF_REQUIRE_ORIGIN:
            return {"status_code": 403,
                    "content": {"ok": False,
                                "error": "缺少 Origin/Referer，请求已拒绝",
                                "code": "csrf_origin"}}
        logger.warning(
            "CSRF：%s %s 无 Origin/Referer，放行（非浏览器调用；"
            "严格模式默认开启，MBOT_CSRF_REQUIRE_ORIGIN=0 才关闭）",
            request.method, path)
        return None
    from urllib.parse import urlparse

    expected_netloc = request.url.netloc
    for value in (origin, referer):
        if not value:
            continue
        if urlparse(value).netloc != expected_netloc:
            return {"status_code": 403,
                    "content": {"ok": False,
                                "error": "跨站请求已拒绝",
                                "code": "csrf_origin"}}
    session_token = request.cookies.get(config.SESSION_COOKIE)
    if not session_token:
        # 无会话 cookie：没有可伪造的会话，放行给路由鉴权（401）。
        return None
    csrf_token = request.headers.get("x-csrf-token") or ""
    if not verify_csrf_token(session_token, csrf_token):
        return {"status_code": 403,
                "content": {"ok": False,
                            "error": "缺少有效的 CSRF token，请刷新页面重试",
                            "code": "csrf_token"}}
    return None
from web.routes import auth as auth_routes
from web.routes import batch as batch_routes
from web.routes import boot_backups as boot_backups_routes
from web.routes import boot_shrink as boot_shrink_routes
from web.routes import bark as bark_routes
from web.routes import cert as cert_routes
from web.routes import cloudreport as cloudreport_routes
from web.routes import create as create_routes
from web.routes import bind_domain as bind_domain_routes
from web.routes import dns as dns_routes
from web.routes import email as email_routes
from web.routes import favorites as favorites_routes
from web.routes import firewall as firewall_routes
from web.routes import gfw as gfw_routes
from web.routes import hosts as hosts_routes
from web.routes import iam as iam_routes
from web.routes import inspect as inspect_routes
from web.routes import mailbox as mailbox_routes
from web.routes import instances as instances_routes
from web.routes import monitor as monitor_routes
from web.routes import monthly_cost as monthly_cost_routes
from web.routes import objectstorage as objectstorage_routes
from web.routes import pages as pages_routes
from web.routes import plans as plans_routes
from web.routes import profiles as profiles_routes
from web.routes import quota as quota_routes
from web.routes import rescue as rescue_routes
from web.routes import security_guard as security_guard_routes
from web.routes import settings as settings_routes
from web.routes import system as system_routes
from web.routes import volumes as volumes_routes


# 模板给静态资源带的 ?v= 是内容哈希（web/routes/pages.py
# _asset_version，12 位 hex）：带哈希的 URL 内容变了哈希必变，
# 可以长缓存 immutable，浏览器连校验请求都不发；无哈希（直连
# /static/... 或 ?v= 不是哈希形态）保持 no-cache 每次校验，
# 避免 Safari 启发式缓存旧 JS/CSS（v1.45.0 教训）。
_ASSET_HASH_RE = re.compile(r"^[0-9a-f]{8,64}$")
STATIC_IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"


class NoCacheStaticFiles(StaticFiles):
    """静态文件缓存策略：?v=<内容哈希> 长缓存，其余 no-cache。"""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        query = parse_qs((scope.get("query_string") or b"").decode(
            "latin-1", "replace"))
        version = (query.get("v") or [""])[0]
        # 必须等于当前内容哈希才给 immutable：只验形态时任何人都能
        # 伪造 ?v=<任意hex> 把当前文件钉进浏览器/CDN 缓存一年
        # （缓存投毒，审计实测）；哈希不符一律 no-cache 每次校验。
        if (response.status_code == 200
                and _ASSET_HASH_RE.match(version)
                and version == pages_routes.ASSET_VERSION):
            response.headers["Cache-Control"] = \
                STATIC_IMMUTABLE_CACHE_CONTROL
        else:
            response.headers["Cache-Control"] = "no-cache"
        return response


class SelectiveGZipMiddleware(GZipMiddleware):
    """Gzip 压缩，但跳过 SFTP 文件下载（流式二进制）。

    下载响应是 StreamingResponse 分块读远程文件：gzip 会白耗 CPU
    压已压缩的二进制、还破坏分块流式语义；其余响应（静态
    JS/CSS、JSON API、HTML）照常压缩。
    """

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and scope.get(
                "path", "").endswith("/sftp/download"):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


@asynccontextmanager
async def _lifespan(app):
    """应用生命周期：启动时按需启动抢机计划与巡检调度器，关闭时停掉。

    调度器默认关闭（config.ENABLE_PLAN_SCHEDULER，环境变量
    MBOT_ENABLE_PLAN_SCHEDULER=1 才启动；巡检调度器同理，
    环境变量 MBOT_ENABLE_INSPECT_SCHEDULER=1），测试不受影响。
    """
    # 守护密钥：首次启动若不存在则本机独立生成（已存在绝不覆盖）。
    try:
        from tgbot.guard_key import ensure_guard_ssh_key
        ensure_guard_ssh_key()
    except Exception as exc:  # noqa: BLE001 - 生成失败不拦启动
        logger.warning("守护密钥自检失败（看门狗将显示未配置）：%s", exc)

    # TFTP 救砖节点开关：web 重启时按状态文件恢复（未到期则恢复服务
    # 与 env，已到期保持关闭）。恢复失败只记日志，绝不拦面板启动。
    try:
        from oci.tftp_server import get_manager
        get_manager().restore_on_startup()
    except Exception as exc:  # noqa: BLE001 - TFTP 恢复失败不拦启动
        logger.warning("TFTP 节点启动恢复失败（保持关闭）：%s", exc)

    # Startup recovery: grab tasks from this source that are still running resume from their grab_spec; other unfinished tasks are marked interrupted (bot-side tasks are untouched). 启动恢复：本来源还在跑的抢机任务按 grab_spec 恢复重跑，其余未结束任务标为已中断（机器人端的任务不动）。
    # L4（v2.29.2）：启动时对当前生效的 OCI 代理（环境变量优先，
    # 其次配置文件）跑一次 SSRF 校验；指向内网段的代理记 error 并
    # 拒绝使用（之后 get_oci_proxy 不再返回它），面板继续启动。
    # 校验本身绝不能拖垮启动：异常时只记日志。
    try:
        from oci.client import validate_effective_oci_proxy

        validate_effective_oci_proxy()
    except Exception as exc:  # noqa: BLE001 - 启动代理校验失败不拦启动
        logger.warning("启动代理校验异常（已跳过校验）：%s", exc)

    # C-20a：MBOT_PANEL_URL 未配置时 Telegram 一键登录链接无法生成
    # （telegram_send_code 会直接拒绝发码），只打一条醒目 warning，
    # 绝不拒绝启动——IP 安装等场景下 env 里本来就没有它，面板必须
    # 照常启动。
    if not config.PANEL_URL:
        logger.warning(
            "MBOT_PANEL_URL 未配置：Telegram 一键登录不可用，"
            "发码接口将返回 503；如需一键登录请在 env 里设置 "
            "MBOT_PANEL_URL=https://<面板域名>")

    from web.tasks import TASKS, resume_interrupted_grabs

    # Unified JSON config: (re)load it at startup so a config change
    # made while the panel was down is picked up, and regenerate the
    # OCI INI from JSON (the CLI and OCIClient still read the INI).
    # Idempotent; web/config.py already bootstrapped once at import.
    # 统一 JSON 配置：启动时再加载一次（面板停机期间改的配置能生效），
    # 并从 JSON 重生成 OCI INI（CLI 与 OCIClient 仍读 INI）。幂等；
    # web/config.py 在 import 时已引导过一次。
    import mbot_config

    mbot_config.bootstrap()

    resume_interrupted_grabs(TASKS)
    # 第 6 轮 CPU 优化：启动 OCI 数据缓存预热线程。只保暖、不点火——
    # 缓存里没有的条目不预热，面板闲置时不产生后台 OCI 调用。
    from web.oci_cache import start_cache_prewarm

    start_cache_prewarm()
    if config.ENABLE_PLAN_SCHEDULER:
        from web.tasks import start_plan_scheduler

        start_plan_scheduler()
    if inspect_routes.ENABLE_INSPECT_SCHEDULER:
        inspect_routes.start_inspect_scheduler()
    yield
    from web.tasks import stop_plan_scheduler

    stop_plan_scheduler()
    inspect_routes.stop_inspect_scheduler()
    from web.oci_cache import stop_cache_prewarm

    stop_cache_prewarm()


def create_app():
    """FastAPI 应用工厂。

    ADMIN_PASSWORD_HASH 未设置时抛 RuntimeError 拒绝启动
    （测试时可通过环境变量 MBOT_WEB_PASSWORD_HASH 设一个测试哈希绕过）。
    """
    if not config.ADMIN_PASSWORD_HASH:
        raise RuntimeError(
            "未设置管理员密码哈希，拒绝启动。"
            "先运行 python3 -m web.auth 生成哈希，"
            "再设环境变量 MBOT_WEB_PASSWORD_HASH 后启动。")

    # FastAPI auto-docs (/docs, /redoc, /openapi.json) are visible without login by default and would expose every endpoint and parameter shape: disable them (vuln test M-1). FastAPI 自动文档（/docs、/redoc、/openapi.json）默认未登录就能看，会暴露全部接口与参数结构：关掉（漏洞测试 M-1）。
    app = FastAPI(title="M_Bot Web 面板", version="1.2.0",
                  docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=_lifespan)

    # Gzip 压缩：每页静态 JS/CSS 约 400-500KB 未压缩（i18n.js 单个
    # 244KB），/api/tasks 等 JSON 同理；minimum_size=1024 小响应
    # 不压（压了反而变大）。客户端不带 Accept-Encoding: gzip 时
    # 中间件自动透传。
    app.add_middleware(SelectiveGZipMiddleware, minimum_size=1024)

    # Unified error envelope: HTTPException / validation failures also return {"ok": false, "error": "..."}, matching the manual error responses in each route. 统一错误信封：HTTPException / 参数校验失败也返回 {"ok": false, "error": "..."}，与各路由的手动错误响应一致。
    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        content = {"ok": False, "error": exc.detail}
        # 带 code 的异常（如 ReauthRequiredError 的 reauth_required）
        # 把 code 一并返给前端识别；其他异常响应形状不变。
        code = getattr(exc, "code", None)
        if code:
            content["code"] = code
        return JSONResponse(status_code=exc.status_code, content=content)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request,
                                           exc: RequestValidationError):
        # Only field-level errors are returned: str(exc) carries server file paths and line numbers (e.g. web/routes/auth.py line 164) and must never be returned to clients as-is. 只返回字段级错误：str(exc) 会带服务器文件路径与行号（如 web/routes/auth.py line 164），不能原样返回给客户端。
        try:
            details = "; ".join(
                f"{'.'.join(str(p) for p in err.get('loc', []))}: "
                f"{err.get('msg', '')}"
                for err in exc.errors()
            )
        except Exception:
            details = ""
        if not details:
            details = "请求参数错误"
        return JSONResponse(status_code=422,
                            content={"ok": False,
                                     "error": f"请求参数错误：{details}"})

    # Static files (owned by the frontend subagent; skip the mount when the directory does not exist, without erroring). 静态文件（前端子代理负责；目录不存在时跳过挂载，不报错）。
    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "static")
    if os.path.isdir(static_dir):
        app.mount("/static", NoCacheStaticFiles(directory=static_dir),
                  name="static")
    else:
        print(f"警告：静态文件目录不存在，跳过 /static 挂载：{static_dir}")

    # robots.txt + favicon（2026-11-30 哨兵侦察：两者都 404）。
    # robots.txt：面板是私有管理后台，不应被任何爬虫索引——全站禁爬，
    # 不写任何路径，不暴露接口前缀。favicon：/static/favicon.png 的
    # 同一文件（浏览器默认请求 /favicon.ico）。
    @app.get("/robots.txt", include_in_schema=False)
    async def _robots_txt():
        return PlainTextResponse("User-agent: *\nDisallow: /\n")

    @app.get("/favicon.ico", include_in_schema=False)
    async def _favicon_ico():
        favicon = os.path.join(static_dir, "favicon.png")
        if os.path.isfile(favicon):
            return FileResponse(favicon, media_type="image/png")
        return PlainTextResponse("not found", status_code=404)

    # 安全头 + CSRF 中间件。
    @app.middleware("http")
    async def _security_middleware(request, call_next):
        failure = _csrf_check(request)
        if failure is not None:
            return _security_headers(JSONResponse(
                status_code=failure["status_code"],
                content=failure["content"]))
        response = await call_next(request)
        return _security_headers(response)

    app.include_router(auth_routes.router)
    app.include_router(system_routes.router)
    app.include_router(instances_routes.router)
    app.include_router(volumes_routes.router)
    app.include_router(boot_backups_routes.router)
    app.include_router(boot_shrink_routes.router)
    app.include_router(rescue_routes.router)
    app.include_router(gfw_routes.router)
    app.include_router(bark_routes.router)
    app.include_router(quota_routes.router)
    app.include_router(monthly_cost_routes.router)
    app.include_router(dns_routes.router)
    app.include_router(bind_domain_routes.router)
    app.include_router(create_routes.router)
    app.include_router(hosts_routes.router)
    app.include_router(objectstorage_routes.router)
    app.include_router(email_routes.router)
    app.include_router(mailbox_routes.router)
    app.include_router(plans_routes.router)
    app.include_router(profiles_routes.router)
    app.include_router(iam_routes.router)
    app.include_router(batch_routes.router)
    app.include_router(favorites_routes.router)
    app.include_router(firewall_routes.router)
    app.include_router(security_guard_routes.router)
    app.include_router(cert_routes.router)
    app.include_router(inspect_routes.router)
    app.include_router(cloudreport_routes.router)
    app.include_router(monitor_routes.router)
    app.include_router(settings_routes.router)
    app.include_router(pages_routes.router)

    # WebSocket routes (web SSH terminal, written by another subagent): WebSocket 路由（Web SSH 终端，另一个子代理在写）：
    # on import failure, skip and print a warning instead of crashing the panel. 导入失败时跳过并打印警告，不要让面板崩掉。
    try:
        from web.ssh import router as ssh_router
        app.include_router(ssh_router)
    except ImportError as exc:
        print(f"警告：Web SSH 模块未就绪，跳过 WebSocket 路由（{exc}）")

    # Serial console web terminal + semi-auto rescue (v2.43.13): same
    # fault-tolerant approach as the ssh router. 串行控制台 Web 终端 +
    # 半自动救砖：与 ssh router 同样的容错方式。
    try:
        from web.routes.console_rescue import router as console_rescue_router
        app.include_router(console_rescue_router)
    except ImportError as exc:
        print(f"警告：控制台救砖模块未就绪，跳过相关路由（{exc}）")

    # TFTP 救砖节点开关：与控制台救砖模块同样的容错方式。
    try:
        from web.routes.tftp import router as tftp_router
        app.include_router(tftp_router)
    except ImportError as exc:
        print(f"警告：TFTP 节点模块未就绪，跳过相关路由（{exc}）")

    # SFTP file-panel routes: same fault-tolerant approach as the ssh router. SFTP 文件面板路由：与 ssh router 同样的容错方式。
    try:
        from web.sftp import router as sftp_router
        app.include_router(sftp_router)
    except ImportError as exc:
        print(f"警告：SFTP 模块未就绪，跳过 SFTP 路由（{exc}）")

    return app


# Module-level app instance, for `uvicorn web.app:app`. 模块级 app 实例，供 `uvicorn web.app:app` 使用。
# Not created when the password hash is unset (create_app raises RuntimeError; set MBOT_WEB_PASSWORD_HASH first per the module docstring, then start). Tests importing this module have no hash set, so no creation is triggered and tests are unaffected. 密码哈希未设置时不创建（create_app 会抛 RuntimeError；此时按模块 docstring 先设 MBOT_WEB_PASSWORD_HASH 再启动）。测试 import 本模块时哈希未设置，不会触发创建，不影响测试。
if config.ADMIN_PASSWORD_HASH:
    app = create_app()


if __name__ == "__main__":
    import uvicorn

    try:
        _app = create_app()
    except RuntimeError as exc:
        print(f"启动失败：{exc}")
        sys.exit(1)
    uvicorn.run(_app, host=config.HOST, port=config.PORT)
