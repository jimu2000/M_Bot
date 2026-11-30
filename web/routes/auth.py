#!/usr/bin/env python3
"""认证路由：登录 / 登出 / 当前用户 / 改密码 / 验证码 / Telegram 登录。

  - POST /api/auth/login：JSON {username, password}，锁定返回 429 + 剩余秒数，
    成功设 HttpOnly cookie mbot_session。图形验证码开启时
    （config.CAPTCHA_ENABLED）还需带 captchaId + captchaAnswer。
  - GET /api/auth/captcha：取图形验证码（未开启时返回 {enabled: false}）。
  - POST /api/auth/telegram/send-code：发 Telegram 登录验证码
    （60 秒冷却，同一 IP 冷却期内返回 429）。消息里同时带一条
    一键登录链接（/login#token=...，点开即登录，一次性、5 分钟
    过期；token 放 URL fragment，不进查询串、不进 nginx access
    log）。链接地址只用配置的 MBOT_PANEL_URL（须为 https）：
    未配置或不是合法 https 地址时直接拒绝发码，不回落到请求
    Host（C-20a）。发码前先原子化预留冷却与频控额度（C-21），
    发送失败释放预留。
    Bark 已配置且开启时，验证码与链接同步推一条加密 Bark（双通道，
    Bark 失败不影响登录）。
  - POST /api/auth/telegram/verify：验 Telegram 验证码，正确则建立会话。
  - POST /api/auth/telegram/magic-login：消费一键登录 token，正确则建立会话。
  - POST /api/auth/logout：注销会话并清除 cookie；body.all_devices=true
    时吊销该用户的全部会话（登出全部设备）。
  - POST /api/auth/reauth：重新认证（敏感操作二次确认入口）：再次
    输入当前登录密码，正确则 10 分钟内可执行敏感操作（见
    web/deps.py require_recent_auth，IAM 组在 web/routes/iam.py 接线）。
  - GET /api/auth/me：返回当前登录用户（需登录）。
  - GET /api/auth/csrf-token：取与当前会话绑定的 CSRF token。
  - POST /api/auth/change-password：改管理员密码（需登录），验旧密码 +
    新密码强度校验，通过后把新哈希写进 env 文件（web/config.py 的
    ENV_FILE），同时使全部旧会话失效，返回提示“重启 Web 面板服务后生效”。

验证码（图形 / Telegram）一律一次性、5 分钟过期，绝不写日志。
"""

import logging
import os
import tempfile
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from web import config
from web import demo_data
from web.auth import (
    LOGIN_GUARD,
    MAGIC_LOGIN_TOKENS,
    REAUTH,
    REAUTH_GUARD,
    SESSIONS,
    TELEGRAM_CODES,
    TELEGRAM_CODE_EXPIRE_SECONDS,
    hash_password,
    needs_rehash,
    verify_password,
)
from web.captcha import (CAPTCHA_RATE_LIMITER, CAPTCHAS,
                         CaptchaStoreFullError, generate_captcha)
from web.deps import error_response, get_client_ip, get_current_user
from web.security import csrf_token_for_session
from web.telegram_notify import send_to_allowed_users

from tgbot.bark import send_bark

router = APIRouter()

logger = logging.getLogger(__name__)

# New password strength: at least 8 chars, containing both letters and digits. 新密码强度要求：至少 8 位，且同时包含字母与数字。
MIN_PASSWORD_LENGTH = 8


class LoginBody(BaseModel):
    """登录请求体（图形验证码开启时 captchaId/captchaAnswer 必填）。"""

    username: str
    password: str
    captcha_id: str = None
    captcha_answer: str = None
    remember: bool = False


class TelegramVerifyBody(BaseModel):
    """Telegram 验证码登录请求体。"""

    code_id: str
    code: str


class TelegramMagicLoginBody(BaseModel):
    """Telegram 一键登录请求体：链接里的 token。"""

    token: str


class ChangePasswordBody(BaseModel):
    """改密码请求体。"""

    old_password: str
    new_password: str


class LogoutBody(BaseModel):
    """登出请求体：all_devices=true 时吊销该用户的全部会话。"""

    all_devices: bool = False


class ReauthBody(BaseModel):
    """重新认证请求体：再次输入当前登录密码。"""

    password: str


def _password_matches_login(username, password):
    """密码是否与登录口令一致（与 login() 同一套判定）。

    管理员走 ADMIN_PASSWORD_HASH；演示模式下 demo 用户走
    demo/demo。返回 True/False，不抛异常。
    """
    if not password:
        return False
    if (username == config.ADMIN_USERNAME
            and config.ADMIN_PASSWORD_HASH
            and verify_password(password, config.ADMIN_PASSWORD_HASH)):
        return True
    if demo_data.is_demo():
        return (username == demo_data.DEMO_USERNAME
                and password == demo_data.DEMO_PASSWORD)
    return False


def validate_new_password(password):
    """校验新密码强度：至少 8 位，且同时包含字母与数字。

    不合要求抛 ValueError（带中文原因）。
    """
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"新密码至少 {MIN_PASSWORD_LENGTH} 位")
    has_letter = any(c.isalpha() for c in password)
    has_digit = any(c.isdigit() for c in password)
    if not (has_letter and has_digit):
        raise ValueError("新密码必须同时包含字母和数字")


def update_password_hash_in_env_file(new_hash, env_file=None):
    """把新密码哈希写进 env 文件的 MBOT_WEB_PASSWORD_HASH 行。

    env_file 默认取 web/config.py 的 ENV_FILE（不要写死路径）。
    保留文件里的其他行（会话密钥等）；没有该行时追加一行；
    文件不存在时新建。写操作是原子的（先写临时文件再替换），
    写完后文件权限设为 600（只允许属主读写）。
    失败时抛 OSError，调用方转成 500 响应。
    """
    path = env_file or config.ENV_FILE
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    new_line = f"MBOT_WEB_PASSWORD_HASH='{new_hash}'\n"
    found = False
    output = []
    for line in lines:
        if line.startswith("MBOT_WEB_PASSWORD_HASH="):
            output.append(new_line)
            found = True
        else:
            output.append(line)
    if not found:
        output.append(new_line)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=parent or ".",
                                    prefix=".mbot-env-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(output)
        os.replace(tmp_path, path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise
    os.chmod(path, 0o600)


def _is_https_request(request):
    """请求是否走 HTTPS：优先 X-Forwarded-Proto（nginx 反代透传），
    否则看直连 scheme。uvicorn 只绑 127.0.0.1，头只能来自本机 nginx，
    不可从外网伪造；即使被伪造，也只会让 Secure 更严格（不是漏洞）。"""
    if request is None:
        return False
    forwarded = (request.headers.get("x-forwarded-proto") or ""
                 ).split(",")[0].strip().lower()
    if forwarded:
        return forwarded == "https"
    return request.url.scheme == "https"


def _set_session_cookie(response, username, remember=False, request=None):
    """给响应设 HttpOnly 会话 cookie（密码登录与 Telegram 登录共用）。

    remember=True（登录页勾选“记住我”）时服务端会话与 cookie
    同时延长到 REMEMBER_ME_DAYS 天，否则默认 SESSION_EXPIRE_HOURS。
    Secure 只在 HTTPS 请求时设：生产面板走 nginx HTTPS，cookie 必须
    Secure（修 L-2）；测试与直连 http 时不设，否则 TestClient 与
    curl 回环登录收不到 cookie、会话直接断掉。
    """
    max_age = (int(config.REMEMBER_ME_DAYS * 24 * 3600) if remember
               else int(config.SESSION_EXPIRE_HOURS * 3600))
    token = SESSIONS.create(username, expire_seconds=max_age)
    response.set_cookie(
        config.SESSION_COOKIE, token,
        httponly=True, secure=_is_https_request(request),
        samesite="lax", path="/",
        max_age=max_age)
    return response


@router.get("/api/auth/captcha")
def get_captcha(request: Request):
    """取图形验证码：未开启时返回 {enabled: false}；开启时返回
    {enabled: true, captchaId, image}（image 是 data URL，前端直接
    当 <img> src 用；答案存服务端 SQLite，5 分钟过期，一次性）。
    按客户端 IP 限流（默认每分钟 20 次），超了返回 429。"""
    if not config.CAPTCHA_ENABLED:
        return {"ok": True, "enabled": False}
    allowed, retry_after = CAPTCHA_RATE_LIMITER.check(
        get_client_ip(request))
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"ok": False,
                     "error": f"取验证码太频繁，请 {retry_after} 秒后再试",
                     "retry_after_seconds": retry_after})
    try:
        captcha_id, data_url = generate_captcha()
    except CaptchaStoreFullError:
        # 存储已满（第 5 批审计 P2）：503 而不是 500，提示稍后再试。
        return JSONResponse(
            status_code=503,
            content={"ok": False,
                     "error": "验证码服务繁忙，请稍后再试"})
    return {"ok": True, "enabled": True,
            "captchaId": captcha_id, "image": data_url}


@router.get("/api/auth/csrf-token")
def get_csrf_token(username: str = Depends(get_current_user),
                   request: Request = None):
    """取与当前会话绑定的 CSRF token（前端写接口随请求头带上）。

    token 由会话 token 经 HMAC 生成，服务端不存；会话吊销/改密后
    旧 token 自动失效。前端 MBot.api 在每次写请求前自动取用。
    """
    token = request.cookies.get(config.SESSION_COOKIE) if request else None
    return {"ok": True,
            "csrfToken": csrf_token_for_session(token)}


@router.post("/api/auth/login")
def login(body: LoginBody, request: Request):
    """登录：验证用户名密码，成功后设 HttpOnly 会话 cookie。

    图形验证码默认关闭（config.CAPTCHA_ENABLED，环境变量
    MBOT_CAPTCHA_ENABLED=1 才开启）；开启时先验验证码（一次性，
    错了直接 400，不计登录失败）。默认关闭的原因：面板只绑本机
    回环 + nginx 反代、登录已有用户名+IP 双维锁定限流，验证码
    是可选的第二道防线；需要时用环境变量打开，不用改代码。
    """
    if config.CAPTCHA_ENABLED:
        if not body.captcha_id or not body.captcha_answer:
            return error_response("请填写图形验证码", status_code=400)
        if not CAPTCHAS.verify(body.captcha_id, body.captcha_answer):
            return error_response("验证码错误或已过期，请刷新验证码重试",
                                  status_code=400)
    if LOGIN_GUARD.is_locked(body.username, get_client_ip(request)):
        remaining = LOGIN_GUARD.remaining_lock_seconds(
            body.username, get_client_ip(request))
        return JSONResponse(
            status_code=429,
            content={"ok": False,
                     "error": f"登录失败次数过多，已锁定，{remaining} 秒后重试",
                     "remaining_seconds": remaining})
    ok = (body.username == config.ADMIN_USERNAME
          and config.ADMIN_PASSWORD_HASH
          and verify_password(body.password, config.ADMIN_PASSWORD_HASH))
    if not ok and demo_data.is_demo():
        # Demo login: demo/demo works in demo mode without depending on the
        # real admin password hash; the real admin login still works too.
        # 演示登录：演示模式下 demo/demo 可登录，不依赖真实管理员密码哈希；
        # 真实管理员登录在演示模式下仍可用。
        ok = (body.username == demo_data.DEMO_USERNAME
              and body.password == demo_data.DEMO_PASSWORD)
    if not ok:
        LOGIN_GUARD.record_failure(body.username, get_client_ip(request))
        return error_response("用户名或密码错误", status_code=401)
    LOGIN_GUARD.record_success(body.username)
    # L5（2026-01-07 第五份审计）：旧 100k 次哈希仍可验证，登录
    # 成功时若迭代数低于当前强度（600k），用 hash_password 重算
    # 并更新存储（env 文件 + 内存里的 config），登录本身不受影响；
    # 写盘失败只记日志、不让登录失败（下次登录再试一次）。
    # 演示登录（demo/demo）不走这条：demo 账号没有持久化哈希。
    if (body.username == config.ADMIN_USERNAME
            and config.ADMIN_PASSWORD_HASH
            and needs_rehash(config.ADMIN_PASSWORD_HASH)):
        try:
            new_hash = hash_password(body.password)
            update_password_hash_in_env_file(new_hash)
            config.ADMIN_PASSWORD_HASH = new_hash
        except OSError:
            import logging as _logging

            _logging.getLogger(__name__).warning(
                "登录哈希升级失败（下次登录重试）：旧哈希仍可用",
                exc_info=True)
    return _set_session_cookie(
        JSONResponse({"ok": True, "username": body.username,
                      "demoMode": config.DEMO_MODE}),
        body.username, remember=body.remember, request=request)


def _client_key(request):
    """发码冷却的客户端标识：可信反代时取 XFF 首个 IP，否则直连 IP。

    XFF 只信可信反代（见 web/security.py get_client_ip），不加限制
    地信任等于让调用方自己报 IP、绕过冷却与限流。
    """
    return get_client_ip(request)


def _configured_panel_base_url():
    """一键登录链接用的面板公网地址（C-20a）。

    只认配置的 MBOT_PANEL_URL，且须为合法 https 地址；返回去掉
    末尾斜杠的地址，未配置或不合法返回 None。绝不回落到请求
    Host——请求 Host 是调用方完全可控的，用它拼登录链接等于把
    一次性登录 token 送到攻击者手里。
    """
    raw = (config.PANEL_URL or "").strip().rstrip("/")
    if not raw:
        return None
    parsed = urlparse(raw)
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    return raw


def _push_bark_login_code(code, base_url, magic_token):
    """登录码同步推一条加密 Bark（双通道，尽力而为）。

    Bark 未配置/未开启时 send_bark 直接返回失败，不发请求；
    推送失败或异常都静默吞掉，绝不影响 Telegram 登录流程。
    验证码绝不写日志。
    点通知直接打开一键登录链接（Bark 的 url 字段）。iOS 的
    验证码自动填充能从 Bark 通知里抓码（实测键盘显示"来自 Bark"），
    但时灵时不灵，点通知登录是最稳的零输入路径。
    C-20c：链接用 /login#token=...（fragment），token 不进查询串。
    """
    login_url = f"{base_url}/login#token={magic_token}"
    try:
        send_bark(
            "M_Bot 面板登录",
            f"验证码：{code}，5 分钟内有效。\n"
            f"点这里直接登录：{login_url}",
            url=login_url)
    except Exception:  # noqa: BLE001 - Bark 是辅助通道，失败不影响登录
        pass


@router.post("/api/auth/telegram/send-code")
def telegram_send_code(request: Request):
    """发 Telegram 登录验证码：6 位数字码经 Bot API 发给白名单用户。

    C-20a：链接地址只用配置的 MBOT_PANEL_URL（合法 https）；未
    配置或不合法时直接拒绝发码（503），不发码、不发 Telegram
    消息、不生成验证码与 token，绝不回落到请求 Host。
    C-21：发码前先原子化预留（reserve_send，在同一个 BEGIN
    IMMEDIATE 事务里查冷却 + 查小时/日限流 + 预留），同一客户端
    60 秒内只能发一次（冷却期内返回 429 + retry_after_seconds），
    小时/日超限同样 429。机器人未配置（无 Token 或白名单为空）
    时返回 503。验证码本身绝不返回给前端、不写日志。
    发送失败（发给 0 人或发送调用抛异常）时作废本次验证码与
    token 并释放预留（不进冷却、不占额度，用户可立即重试）。
    """
    client_key = _client_key(request)
    # C-20a：PANEL_URL 是唯一可信的链接地址；未配置/不合法时拒绝，
    # 且放在预留之前——拒绝不消耗任何冷却与频控额度。
    base_url = _configured_panel_base_url()
    if base_url is None:
        return error_response(
            "一键登录链接未配置：请在面板服务器上配置 "
            "MBOT_PANEL_URL（https 地址）后再发码",
            status_code=503)
    # C-21：先原子化预留，再生成码、再发送；查与记之间不再隔着
    # 一次 Telegram API 调用，并发请求无法同时读到旧状态。
    reserved, remaining, scope = TELEGRAM_CODES.reserve_send(client_key)
    if not reserved:
        if scope == "cooldown":
            return JSONResponse(
                status_code=429,
                content={"ok": False,
                         "error": f"发送太频繁，请 {remaining} 秒后再试",
                         "retry_after_seconds": remaining})
        # M14（2026-01-07 第五份审计）：60 秒冷却之外再加每小时/每天
        # 上限，超限返回 429 且不发任何 Telegram/Bark 消息（防未登录
        # 者用发码轰炸白名单用户的 Telegram 与 Bark）。
        return JSONResponse(
            status_code=429,
            content={"ok": False,
                     "error": f"今日发送次数已达上限，请 {remaining} 秒后再试",
                     "retry_after_seconds": remaining})
    code_id, code = TELEGRAM_CODES.create()
    magic_token = MAGIC_LOGIN_TOKENS.create()
    try:
        sent = send_to_allowed_users(
            f"【M_Bot 面板登录】验证码：{code}，5 分钟内有效，"
            f"请勿告诉他人。如非本人操作请忽略。\n"
            f"点这里直接登录：{base_url}/login#token={magic_token}")
    except Exception:
        # 发送调用本身抛异常：同样作废本次码与链接、释放预留，
        # 再原样上抛（与旧行为一致，返回 500）。
        TELEGRAM_CODES.revoke(code_id)
        MAGIC_LOGIN_TOKENS.revoke(magic_token)
        TELEGRAM_CODES.release_send(client_key)
        raise
    if sent <= 0:
        # Send failure: void this code and link and release the
        # reservation (no cooldown, no quota consumed; the user can
        # retry immediately). 发送失败：作废这条码与链接并释放预留
        # （不进冷却、不占额度，用户可立即重试）。
        TELEGRAM_CODES.revoke(code_id)
        MAGIC_LOGIN_TOKENS.revoke(magic_token)
        TELEGRAM_CODES.release_send(client_key)
        return error_response(
            "Telegram 机器人未配置或发送失败：请检查面板服务器的 "
            "MBOT_TELEGRAM_TOKEN 与 MBOT_ALLOWED_USERS",
            status_code=503)
    # Dual channel: when Bark is configured and enabled, push one message in sync (with the code and the one-click login link). 双通道：Bark 已配置且开启时同步推一条（含验证码与一键登录链接）。
    _push_bark_login_code(code, base_url, magic_token)
    return {"ok": True, "codeId": code_id,
            "expiresInSeconds": TELEGRAM_CODE_EXPIRE_SECONDS}


@router.post("/api/auth/telegram/verify")
def telegram_verify(body: TelegramVerifyBody, request: Request):
    """验 Telegram 登录验证码：正确则建立登录会话（管理员账号）。

    验证码一次性、5 分钟过期；错了直接 401，不计密码登录失败次数。
    """
    if not TELEGRAM_CODES.verify(body.code_id, body.code):
        return error_response("验证码错误或已过期，请重新发送",
                              status_code=401)
    return _set_session_cookie(
        JSONResponse({"ok": True, "username": config.ADMIN_USERNAME}),
        config.ADMIN_USERNAME, request=request)


@router.post("/api/auth/telegram/magic-login")
def telegram_magic_login(body: TelegramMagicLoginBody, request: Request):
    """一键登录：消费链接里的 token，正确则建立登录会话（管理员账号）。

    token 一次性、5 分钟过期；错了或过期直接 401。token 值绝不写日志。
    """
    if not MAGIC_LOGIN_TOKENS.consume(body.token):
        return error_response("登录链接已失效，请重新发送验证码",
                              status_code=401)
    return _set_session_cookie(
        JSONResponse({"ok": True, "username": config.ADMIN_USERNAME}),
        config.ADMIN_USERNAME, request=request)


@router.post("/api/auth/logout")
def logout(request: Request, body: LogoutBody = None):
    """登出：注销当前会话并清除 cookie（未登录时也返回成功）。

    body.all_devices=true 时吊销该用户的全部会话（“登出全部设备”，
    其他设备/浏览器也一并下线）。
    """
    token = request.cookies.get(config.SESSION_COOKIE)
    username = SESSIONS.get(token) if token else None
    if body is not None and body.all_devices and username:
        SESSIONS.revoke_user(username)
    else:
        SESSIONS.revoke(token)
    REAUTH.clear(token)
    response = JSONResponse({"ok": True})
    response.delete_cookie(config.SESSION_COOKIE, path="/")
    return response


@router.get("/api/auth/me")
def me(username: str = Depends(get_current_user)):
    """返回当前登录用户。"""
    return {"ok": True, "username": username,
            "demoMode": config.DEMO_MODE}


@router.post("/api/auth/reauth")
def reauthenticate(body: ReauthBody, request: Request,
                   username: str = Depends(get_current_user)):
    """重新认证（敏感操作二次确认入口，2026-01-06 审计）。

    再次输入当前登录密码，正确则把本次会话记为“刚认证过”
    （10 分钟内有效，见 web/auth.py REAUTH_MAX_AGE_SECONDS）；
    敏感 IAM 操作入口（web/deps.py require_recent_auth，IAM 组
    在 web/routes/iam.py 里接线）只放行刚认证过的会话，超时后
    须重新输入密码。
    M10（2026-01-07 第五份审计）：密码错误计入二次认证锁定
    （REAUTH_GUARD，用户维 + IP 维，与登录口分开计数）；连续
    失败达阈值后锁定该入口，返回 429 + 剩余秒数。已登录态的
    暴力猜测面虽比登录口小，但无锁定时仍可无限试密码。
    """
    ip = get_client_ip(request)
    if REAUTH_GUARD.is_locked(username, ip):
        remaining = REAUTH_GUARD.remaining_lock_seconds(username, ip)
        return JSONResponse(
            status_code=429,
            content={"ok": False,
                     "error": f"重新认证失败次数过多，已锁定，{remaining} 秒后重试",
                     "remaining_seconds": remaining})
    if not _password_matches_login(username, body.password):
        REAUTH_GUARD.record_failure(username, ip)
        return error_response("密码不正确", status_code=401)
    REAUTH_GUARD.record_success(username, ip)
    token = request.cookies.get(config.SESSION_COOKIE)
    REAUTH.mark(token)
    return {"ok": True,
            "message": "已重新认证，10 分钟内可执行敏感操作",
            "valid_seconds": 600}


@router.post("/api/auth/change-password")
def change_password(body: ChangePasswordBody, request: Request,
                    username: str = Depends(get_current_user)):
    """改管理员密码：验旧密码 + 新密码强度校验，通过后更新 env 文件。

    改密即全部旧会话失效（password_version +1 并吊销该用户全部
    会话，含当前会话与其他设备；2026-01-06 审计）。
    注意：运行中的面板进程读的是启动时加载的旧哈希，改密码后
    必须重启 Web 面板服务新密码才生效（响应里明确提示这一点），
    重启后请用新密码重新登录。
    M10（2026-01-07 第五份审计）：旧密码校验失败同样计入二次
    认证锁定（REAUTH_GUARD，与登录口分开计数），连续失败达阈值
    后锁定该入口，返回 429。
    """
    ip = get_client_ip(request)
    if REAUTH_GUARD.is_locked(username, ip):
        remaining = REAUTH_GUARD.remaining_lock_seconds(username, ip)
        return JSONResponse(
            status_code=429,
            content={"ok": False,
                     "error": f"改密码失败次数过多，已锁定，{remaining} 秒后重试",
                     "remaining_seconds": remaining})
    if not verify_password(body.old_password, config.ADMIN_PASSWORD_HASH):
        REAUTH_GUARD.record_failure(username, ip)
        return error_response("旧密码不正确", status_code=401)
    REAUTH_GUARD.record_success(username, ip)
    try:
        validate_new_password(body.new_password)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    if body.new_password == body.old_password:
        return error_response("新密码不能与旧密码相同", status_code=400)
    new_hash = hash_password(body.new_password)
    try:
        update_password_hash_in_env_file(new_hash)
    except OSError:
        # C-25：异常原文只进服务端日志，不返回给前端（原文可含
        # env 文件路径与权限细节）。
        logger.exception("改密码写入 env 文件失败")
        return error_response("写入 env 文件失败，请检查面板服务器"
                              "权限与磁盘空间", status_code=500)
    SESSIONS.bump_password_version()
    SESSIONS.revoke_user(username)
    REAUTH.clear(request.cookies.get(config.SESSION_COOKIE)
                 if request is not None else None)
    return {"ok": True,
            "message": "密码已更新，全部旧会话已失效；"
                       "重启 Web 面板服务后生效，重启后请用新密码重新登录"}
