#!/usr/bin/env python3
"""FastAPI 依赖与统一错误响应。

  - get_current_user：读 session cookie，查 SessionStore，未登录抛 401。
  - get_oci_client / resolve_profile：按 profile 与区域取 OCIClient 与
    compartment；区域不传时用该 profile 的主区，传了则校验订阅。
  - get_profile_regions / get_region_counts：各账号订阅的区域列表与区数
    （查 iam region-subscription list，缓存 1 小时），供 /api/profiles
    与区域校验共用。
  - error_response / oci_error_response：统一返回 {"ok": false, "error": ...}，
    OCIError 按 client.py 的错误分类映射到合适状态码。
"""

import logging
import math
import threading
import time

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from oci.client import (
    AuthError,
    NotFoundError,
    OCIClient,
    OCIError,
    OutOfCapacityError,
    QuotaExceededError,
    RateLimitError,
)
from web import config
from web.auth import REAUTH, SESSIONS
from web.security import get_client_ip as _get_client_ip
from web.security import sanitize_error_text

logger = logging.getLogger(__name__)


def _rust_dispatch(op, payload, python_fn, extract):
    """batch45 纯判定双跑入口（rust_bridge.dispatch 薄封装）。

    导入失败/未启用时直接走 python_fn；守卫条件在各调用点，
    语义可能与 Rust 不同的输入形态不进这里、只走 Python。
    会话 token、actor OCID、compartment OCID、异常原文永不进
    payload（见 rust_bridge._WIRING batch45 段）。
    """
    try:
        import rust_bridge
    except Exception:  # noqa: BLE001 - 桥不可用回退 Python
        return python_fn()
    return rust_bridge.dispatch("batch45", op, payload, python_fn, extract)


def _auth_extract(expected):
    """P1-1 第二道核对：extract 时把 Rust 决策与闭包里的真实
    输入（username/fresh/role 等）算出的期望决策逐项比对，
    不一致抛错让 dispatch 回退 Python，伪造放行进不了调用方。"""
    def _extract(result):
        value = result["value"]
        if value != expected:
            raise ValueError("batch45 auth decision not bound to input")
        return value
    return _extract


def _actor_extract(expected):
    """actor_role_info 的 extract 核对：变换后须与真实
    role/actor/failed 算出的期望逐项一致，否则回退 Python。"""
    def _extract(result):
        value = {"role": result["value"]["role"],
                 "role_label": result["value"]["label"],
                 "is_low_priv": result["value"]["low_privilege"],
                 "actor_known": result["value"]["known"]}
        if value != expected:
            raise ValueError("batch45 actor role not bound to input")
        return value
    return _extract


def _require_extract(info, expected):
    """require_privileged/require_admin 的 extract 核对：放行须
    role/label 与真实 info 一致且期望确为放行；拒绝须与期望
    拒绝决策逐项一致。伪造 [True, super_admin] 在此被拦。"""
    def _extract(result):
        value = result["value"]
        if expected[0]:
            if value != [True, {"role": info["role"],
                                "label": info["role_label"]}]:
                raise ValueError(
                    "batch45 require decision not bound to input")
            return [True, info]
        if value != expected:
            raise ValueError(
                "batch45 require decision not bound to input")
        return value
    return _extract


def _is_plain_json(value, depth=0):
    if depth > 8:
        return False
    if value is None or isinstance(value, (bool, int, str)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_is_plain_json(v, depth + 1) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _is_plain_json(v, depth + 1)
                   for k, v in value.items())
    return False


# OCI exception class -> HTTP status code (per client.py's error classification): not found / upstream OCI auth failure (a panel config problem) / OCI rate limit / quota shortfall or conflict with current resource state / no capacity in the region, service temporarily unavailable / other OCI call failures. OCI 异常类 -> HTTP 状态码（按 client.py 的错误分类）：资源不存在 / 上游 OCI 认证失败（面板自身配置问题）/ OCI 限流 / 配额不足，与当前资源状态冲突 / 机房无容量，服务暂时不可用 / 其他 OCI 调用失败。
_OCI_STATUS = {
    NotFoundError: 404,
    AuthError: 502,
    RateLimitError: 429,
    QuotaExceededError: 409,
    OutOfCapacityError: 503,
    OCIError: 502,
}


def get_current_user(request: Request):
    """依赖：当前登录用户。读 session cookie，查 SessionStore。

    未登录（无 cookie / token 无效 / 已过期）抛 401。
    只认 HttpOnly Cookie：查询参数 ?token= 不再接受（2026-01-06
    审计——token 进 URL 会进浏览器历史、代理与服务端访问日志）。
    """
    token = request.cookies.get(config.SESSION_COOKIE)
    username = SESSIONS.get(token) if token else None

    def _py():
        if not username:
            return [False, 401, "未登录，请先登录"]
        return [True, username]

    if username is None or isinstance(username, str):
        decision = _rust_dispatch(
            "current_user_decision", {"username": username},
            _py, _auth_extract(_py()))
    else:
        decision = _py()
    if not decision[0]:
        raise HTTPException(status_code=decision[1], detail=decision[2])
    return decision[1]


def get_client_ip(request: Request):
    """取客户端真实 IP（XFF 只信可信反代，见 web/security.py）。"""
    return _get_client_ip(request)


class ReauthRequiredError(HTTPException):
    """重新认证未通过的 403：带 code=reauth_required 供前端识别。

    前端收到 403 + code=reauth_required 时弹密码确认框，调
    POST /api/auth/reauth 后重试（见 web/static/js/app.js
    withReauth）。普通 HTTPException 走 web/app.py 的统一错误信封
    只返 {ok, error}、没有 code，前端无法区分“要重新认证”与
    其他 403，所以这里单独成类、由 handler 把 code 带出去。
    """

    code = "reauth_required"

    def __init__(self):
        super().__init__(
            status_code=403,
            detail="敏感操作需要重新认证：请重新输入登录密码确认身份")


def require_recent_auth(request: Request, max_age_seconds=600):
    """敏感操作依赖：只放行 10 分钟内重新认证过的会话。

    未登录抛 401；登录了但没在有效期内重新认证过抛 403（提示
    重新输入密码）。供 IAM 组在 web/routes/iam.py 的敏感操作
    （建/删用户、重置密码、管组/策略/受保护名单/角色等）上接线：
    在路由参数里加 `_: str = Depends(require_recent_auth)` 即可；
    前端收到 403 + code=reauth_required 时弹密码确认框，调
    POST /api/auth/reauth 后重试。重新认证的有效期与入口见
    web/auth.py ReauthStore 与 web/routes/auth.py。
    """
    token = request.cookies.get(config.SESSION_COOKIE)
    username = SESSIONS.get(token) if token else None
    fresh = bool(username) and REAUTH.is_fresh(
        token, max_age_seconds=max_age_seconds)

    def _py():
        if not username:
            return [False, 401, "未登录，请先登录"]
        if not fresh:
            return [False, 403, {
                "code": "reauth_required",
                "detail": "敏感操作需要重新认证：请重新输入登录密码确认身份"}]
        return [True, username]

    if username is None or isinstance(username, str):
        decision = _rust_dispatch(
            "recent_auth_decision",
            {"username": username, "fresh": fresh},
            _py, _auth_extract(_py()))
    else:
        decision = _py()
    if not decision[0]:
        if decision[1] == 403:
            raise ReauthRequiredError()
        raise HTTPException(status_code=decision[1], detail=decision[2])
    return decision[1]


# ---------------- 低权 Oracle 账号识别（2026-01-06 审计新增约束） ----------------
# Web 端以后用的 Oracle 账号会换成低权限账号（不是管理员 API 用户），
# 等修复好再换。Web 不能假设当前 profile 有管理员权限：识别当前
# profile 的调用方角色（调 IAM 组提供的能力：oci/iam_authz.py 的
# resolve_actor_ocid + oci/iam_roles.py 的 resolve_actor_role，
# 本模块不自己实现角色判定），低权时前端隐藏/禁用需管理员权限的
# 入口（见 GET /api/profiles/{profile}/role），后端同样拒绝。
# 角色语义（见 oci/iam_roles.py）：
#   super_admin：超级管理员（受保护名单里的账号，或引导期名单为空时）；
#   iam_admin：IAM 低权限管理员（可管普通用户，不能动管理员/组/策略）；
#   readonly：只读（无任何写操作）；bot_api：Bot API 用户（不许管 IAM）。
# 判定失败（IAM 模块读不到/异常）时按 fail closed 当 readonly 处理，
# 绝不静默放行、也不把 OCI 原始错误全文返回给前端。

def get_profile_actor_role(profile=None):
    """识别某 profile 当前 API 用户的角色。

    返回 {"role", "role_label", "is_low_priv", "actor_known"}：
    role 是 super_admin / iam_admin / readonly / bot_api 之一；
    is_low_priv=True 表示低权（非 super_admin）；actor_known=False
    表示解析不出调用方 OCID（配置缺失，按只读处理）。
    角色判定本身在 oci/iam_roles.py（IAM 组），这里只调用。
    """
    role = None
    actor_known = False
    failed = False
    try:
        from oci.iam_authz import resolve_actor_ocid
        from oci.iam_roles import ROLE_LABELS, resolve_actor_role
    except Exception as exc:  # noqa: BLE001 - IAM 模块不可用时 fail closed
        logger.warning("低权识别：IAM 角色模块不可用，按只读处理：%s", exc)
        failed = True
    else:
        try:
            name = profile or config.DEFAULT_PROFILE
            actor_ocid = resolve_actor_ocid(name)
            role = resolve_actor_role(actor_ocid)
            actor_known = bool(actor_ocid)
        except Exception as exc:  # noqa: BLE001 - 解析失败时 fail closed
            logger.warning("低权识别：角色解析失败，按只读处理：%s", exc)
            failed = True

    def _py():
        if failed:
            return {"role": "readonly", "role_label": "只读用户",
                    "is_low_priv": True, "actor_known": False}
        return {"role": role,
                "role_label": ROLE_LABELS.get(role, role),
                "is_low_priv": role != "super_admin",
                "actor_known": actor_known}

    if failed or (isinstance(role, str) and 0 < len(role) <= 64):
        return _rust_dispatch(
            "actor_role_info",
            {"role": role, "actor": actor_known, "failed": failed},
            _py,
            _actor_extract(_py()))
    return _py()


def is_low_priv_profile(profile=None):
    """该 profile 是不是低权账号（非超级管理员）。"""
    return bool(get_profile_actor_role(profile).get("is_low_priv"))


def require_privileged_profile(profile=None):
    """计算类写操作的守卫：只读 / Bot API 账号拒绝。

    低权账号（readonly / bot_api）连实例/卷等计算资源也写不了；
    iam_admin 虽是 IAM 维度的低权，但计算权限由 OCI Policy 另定，
    这里不拦（OCI 自己会在调用时拒绝，错误经 oci_error_response
    脱敏后返回）。拒绝时返回明确中文错误，不透 OCI 原始错误全文。
    调用方在路由里传 body.profile / query profile；不传时用默认账号。
    """
    info = get_profile_actor_role(profile)

    def _py():
        if info["role"] in ("readonly", "bot_api"):
            return [False, 403,
                    "当前 Oracle 账号权限不足（角色：%s）："
                    "该操作需要管理员权限的 Oracle 账号，"
                    "请切换账号或请管理员授权" % info["role_label"]]
        return [True, info]

    decision = _rust_dispatch(
        "require_privileged",
        {"info": {"role": info["role"], "label": info["role_label"]}},
        _py,
        _require_extract(info, _py()))
    if not decision[0]:
        raise HTTPException(status_code=decision[1], detail=decision[2])
    return decision[1]


def require_admin_profile(profile=None):
    """敏感 IAM 操作的守卫：只有超级管理员放行。

    供 IAM 组在 web/routes/iam.py 接线（本文件不碰 iam.py）：
    建/删高级管理员、管组/策略/受保护名单/角色等操作先调它；
    iam_admin / readonly / bot_api 一律 403，中文明确报错，
    不透 OCI 原始错误全文。
    """
    info = get_profile_actor_role(profile)

    def _py():
        if info["role"] != "super_admin":
            return [False, 403,
                    "当前 Oracle 账号权限不足（角色：%s）："
                    "该敏感操作只有超级管理员账号可以执行，"
                    "请切换账号或请管理员授权" % info["role_label"]]
        return [True, info]

    decision = _rust_dispatch(
        "require_admin",
        {"info": {"role": info["role"], "label": info["role_label"]}},
        _py,
        _require_extract(info, _py()))
    if not decision[0]:
        raise HTTPException(status_code=decision[1], detail=decision[2])
    return decision[1]


# Region-subscription cache: region-subscription rarely changes, so cache it for 1 hour to avoid calling OCI once per account on every page open. 订阅区域缓存：region-subscription 很少变，缓存 1 小时，避免每次打开页面都对每个账号调一次 OCI。
_REGION_TTL = 3600
_profile_regions = {}
_profile_regions_at = 0


def get_profile_regions():
    """返回 {profile: [订阅区域代码, ...]}；单个账号查失败时跳过。

    结果缓存 1 小时；缓存命中时直接返回副本（调用方不要改原 dict）。
    与机器人端 tgbot.handlers_extra.get_profile_regions 同源（查
    iam region-subscription list），只不过这里只留区域代码。
    """
    global _profile_regions, _profile_regions_at
    now = time.time()

    def _hit_py():
        return bool(_profile_regions) and \
            now - _profile_regions_at < _REGION_TTL

    hit = _rust_dispatch(
        "regions_cache_hit",
        {"regions": {k: list(v) for k, v in _profile_regions.items()},
         "at": _profile_regions_at, "now": now},
        _hit_py, lambda r: r["value"])
    if hit:
        return {k: list(v) for k, v in _profile_regions.items()}
    regions = {}
    for name in config.PROFILES:
        try:
            cfg = config.get_profile_config(name)
            cli = OCIClient(profile=name, region=cfg["region"])
            result = cli.run(["iam", "region-subscription", "list",
                              "--tenancy-id", cfg["compartment_id"]])
            data = result.get("data") if isinstance(result, dict) else None
            if isinstance(data, list):
                # 只传 region-name 子集：tenancy/compartment 等
                # OCI 返回字段不跨桥。
                stripped = [
                    {"region-name": item.get("region-name")}
                    if isinstance(item, dict) else item
                    for item in data]

                def _codes_py(stripped=stripped):
                    return [item.get("region-name") for item in stripped
                            if isinstance(item, dict)
                            and item.get("region-name")]

                if all(not isinstance(item, dict)
                       or item.get("region-name") is None
                       or isinstance(item.get("region-name"), str)
                       for item in stripped):
                    codes = _rust_dispatch(
                        "region_codes", {"data": stripped},
                        _codes_py, lambda r: r["value"])
                else:
                    codes = _codes_py()
                regions[name] = codes
        except Exception:  # noqa: BLE001 - 单账号失败不影响其他账号
            continue
    _profile_regions = regions
    _profile_regions_at = now
    return {k: list(v) for k, v in regions.items()}


def get_region_counts():
    """返回 {profile: 订阅区域数}；由 get_profile_regions 派生，共享缓存。"""
    regions = get_profile_regions()

    def _py():
        return {name: len(codes) for name, codes in regions.items()}

    return _rust_dispatch(
        "region_counts", {"regions": regions}, _py,
        lambda r: r["value"])


def effective_region(profile=None, region=None):
    """返回实际生效的区域：显式传了 region 就用它，否则用 profile 的主区。"""
    home = "" if region else config.get_profile_config(profile)["region"]

    def _py():
        return region or home

    if (region is None or isinstance(region, str)) \
            and isinstance(home, str):
        return _rust_dispatch(
            "effective_region", {"region": region, "home": home},
            _py, lambda r: r["value"])
    return _py()


def get_oci_client(profile=None, region=None):
    """返回指定 profile 与区域的 OCIClient；未知 profile 抛 ValueError。

    region 不传时用该 profile 的主区；传了则校验必须在该账号的订阅
    区域里（订阅列表查不到时放行，与机器人端一致）。

    客户端按 (profile, region) 缓存复用（第 2 轮性能修复）：新建
    OCIClient 本身很便宜，但第一次调 SDK 时要建 service client，
    SDK 会重读私钥文件并解析（load_pem_private_key，约 0.08 秒/次
    调用；每次强制刷新约 5 次调用，合计约 0.39 秒）还要建 TLS
    连接、加载 CA；每请求新建客户端等于每次强制刷新都重付这笔账。
    复用后私钥只解析一次、TLS 连接池也跨请求复用。
    代理仍每次调用时重解析（见 OCIClient._sdk_service_client），
    改代理无需重启。配置变更（删账号）时调
    clear_oci_client_cache() 清掉，见 web/routes/profiles.py。
    与机器人端 tgbot/config.py 的 get_oci_client 缓存同源。
    """
    cfg = config.get_profile_config(profile)
    name = profile or config.DEFAULT_PROFILE
    subs = get_profile_regions().get(name) or [] if region else []

    def _validate_py():
        if region and subs and region not in subs:
            return [False, f"账号 {name} 未订阅该区域：{region}"]
        return [True, "ok"]

    if isinstance(name, str) and (region is None
                                  or isinstance(region, str)):
        decision = _rust_dispatch(
            "validate_region",
            {"name": name, "region": region, "subs": list(subs)},
            _validate_py, lambda r: r["value"])
    else:
        decision = _validate_py()
    if not decision[0]:
        raise ValueError(decision[1])

    def _key_py():
        return [name, region or cfg["region"]]

    if isinstance(name, str) and (region is None
                                  or isinstance(region, str)) \
            and isinstance(cfg["region"], str):
        key = tuple(_rust_dispatch(
            "client_key",
            {"name": name, "region": region, "home": cfg["region"]},
            _key_py, lambda r: r["value"]))
    else:
        key = tuple(_key_py())
    with _OCI_CLIENTS_LOCK:
        client = _OCI_CLIENTS.get(key)
        if client is None:
            client = OCIClient(profile=name, region=key[1])
            _OCI_CLIENTS[key] = client
        return client


# OCIClient 缓存：按 (profile, region) 复用，避免每请求重建 service
# client 并重读私钥。见 get_oci_client。
_OCI_CLIENTS = {}
_OCI_CLIENTS_LOCK = threading.Lock()


def clear_oci_client_cache(profile=None):
    """清 OCIClient 缓存：不传 profile 时全清；传了只清该账号。

    账号删除后调用（见 web/routes/profiles.py），避免删掉的账号
    的旧客户端被复用；新账号要重启面板才生效，重启即清空缓存。
    """
    with _OCI_CLIENTS_LOCK:
        if profile is None:
            _OCI_CLIENTS.clear()
        else:
            for key in [k for k in _OCI_CLIENTS if k[0] == profile]:
                del _OCI_CLIENTS[key]


def resolve_profile(profile=None, region=None):
    """返回 (OCIClient, compartment_id)；未知 profile 或未订阅区域抛 ValueError。"""
    cli = get_oci_client(profile, region)
    return cli, config.get_profile_config(profile)["compartment_id"]


def _exc_kind_chain(exc):
    """异常类名+MRO 类名（不含异常原文，供 batch45 判定）。"""
    cls = type(exc)
    return cls.__name__, [c.__name__ for c in cls.__mro__]


def oci_status(exc):
    """按 OCI 异常类型返回 HTTP 状态码（未分类的 OCIError 返回 502）。"""

    def _py():
        for exc_class, status in _OCI_STATUS.items():
            if isinstance(exc, exc_class):
                return status
        return 502

    kind, chain = _exc_kind_chain(exc)
    return _rust_dispatch(
        "oci_status", {"kind": kind, "chain": chain},
        _py, lambda r: r["value"])


def error_response(message, status_code=400, extra=None):
    """统一错误响应：{"ok": false, "error": "..."}。

    extra 是可选的附加字段字典（原样并进响应体，如备份已满时的
    full/count/limit，前端据此决定弹什么弹窗）。

    2026-01-06 审计：所有经此 funnel 的错误文案一律过
    sanitize_error_text 再对外返回（遮 OCID / 绝对路径 / 邮箱），
    这样各 routes 的 error_response(str(exc)) 不再需要逐处改写；
    完整原文调用方自行记日志。
    """
    sanitized = sanitize_error_text(message)

    def _py():
        content = {"ok": False, "error": sanitized}
        if extra:
            content.update(extra)
        return {"status": status_code, "content": content}

    # 原文 message 不跨桥，只传已脱敏文本；extra 须纯 JSON 且
    # status 为正常 HTTP 码，否则只走 Python（规格 status 假值
    # 按 400 与现行行为不同，守卫排除）。
    if type(status_code) is int and 100 <= status_code <= 599 \
            and (extra is None or (isinstance(extra, dict)
                                   and _is_plain_json(extra))):
        decision = _rust_dispatch(
            "error_response",
            {"message": sanitized, "status": status_code,
             "extra": extra, "sanitized": sanitized},
            _py, lambda r: r["value"])
    else:
        decision = _py()
    return JSONResponse(status_code=decision["status"],
                        content=decision["content"])


def sanitized_error_response(exc, status_code=400, fallback="操作失败"):
    """对外错误响应（脱敏版）：只返分类错误 + 错误码，不返原文。

    异常原文可能含 OCID / 服务器路径 / 邮箱，只记进服务端日志，
    绝不原样返回给客户端。调用方在 except OSError / Exception 等
    可能带路径的分支里用它代替 error_response(str(exc))。
    """
    logger.warning("操作失败（%s）：%s", type(exc).__name__, exc)

    # fallback 先脱敏（旧行为经 error_response 的 sanitize），
    # 未脱敏文本不跨桥也不对外。
    safe_fallback = None if fallback is None else \
        sanitize_error_text(fallback) \
        if isinstance(fallback, str) else fallback

    def _py():
        text = "操作失败" if safe_fallback is None else safe_fallback
        return {"status": status_code,
                "content": {"ok": False, "error": text,
                            "code": "operation_failed"}}

    if type(status_code) is int and 100 <= status_code <= 599 \
            and (fallback is None or isinstance(fallback, str)):
        decision = _rust_dispatch(
            "sanitized_error_response",
            {"status": status_code, "fallback": safe_fallback},
            _py, lambda r: r["value"])
    else:
        decision = _py()
    return JSONResponse(status_code=decision["status"],
                        content=decision["content"])


# OCI 异常类 -> 对外分类错误文案（不含任何异常原文：原文可能带
# OCID、compartment、服务器路径，只进服务端日志）。
_OCI_PUBLIC_ERROR = {
    NotFoundError: (404, "not_found", "请求的资源不存在"),
    AuthError: (502, "oci_auth_error", "OCI 认证失败（面板配置问题）"),
    RateLimitError: (429, "oci_rate_limited", "OCI 请求限流，请稍后重试"),
    QuotaExceededError: (409, "quota_exceeded", "配额不足"),
    OutOfCapacityError: (503, "out_of_capacity", "该区域暂无容量，请稍后重试"),
    OCIError: (502, "oci_error", "OCI 调用失败"),
}


def oci_error_response(exc):
    """把 OCI 异常转成统一错误响应（脱敏版，2026-01-06 审计）。

    对外只返分类错误 + 错误码（OCID/路径只进日志）；状态码仍按
    错误分类映射。旧行为 error_response(str(exc)) 会把 OCI 返回的
    原文（含 OCID、compartment、请求细节）直接暴露给前端。
    """
    logger.warning("OCI 调用失败（%s）：%s", type(exc).__name__, exc)

    def _py():
        status, code, message = _OCI_PUBLIC_ERROR.get(
            type(exc), (502, "oci_error", "OCI 调用失败"))
        for exc_class, (s, c, m) in _OCI_PUBLIC_ERROR.items():
            if isinstance(exc, exc_class):
                status, code, message = s, c, m
                break
        return {"status": status,
                "content": {"ok": False,
                            "error": sanitize_error_text(message),
                            "code": code}}

    kind, chain = _exc_kind_chain(exc)
    decision = _rust_dispatch(
        "oci_error_response", {"kind": kind, "chain": chain},
        _py, lambda r: r["value"])
    return JSONResponse(status_code=decision["status"],
                        content=decision["content"])
