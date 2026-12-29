#!/usr/bin/env python3
"""Cloudflare API v4 客户端：DNS 记录管理（Zone / DNS record 增删改查）。

安全说明（重要）：
  - 本模块只通过环境变量或调用方显式传入的参读取 API Token / Global API Key，
    从不读取、不打印、不外传真实凭据，也不在任何服务器或文件里找密钥。
  - 配置区在文件顶端，真实 Token / Key / 邮箱一律用占位符，绝不写进代码。

认证（两种，二选一，Token 优先）：
  1. API Token（推荐）：Authorization: Bearer <token>
  2. Global API Key + Email：X-Auth-Key / X-Auth-Email

用法示例（占位符）：
    from clouds.cloudflare import get_client
    client = get_client()  # 从环境变量 CF_API_TOKEN 或 CF_API_KEY/CF_EMAIL 读
    zones = client.list_zones()
    records = client.list_dns_records("zone-id-123")
"""

import ipaddress
import json
import os
import re
import socket
import ssl
from datetime import datetime, timezone

import httpx

# ================= 配置区（改这里） =================
# Cloudflare API v4 base URL. Cloudflare API v4 基础地址。
API_BASE_URL = "https://api.cloudflare.com/client/v4"
# Per-request timeout (seconds). 单次请求超时（秒）。
DEFAULT_TIMEOUT = 30
# Items per page for list endpoints (used when paging list_zones / list_dns_records). 列表接口每页条数（list_zones / list_dns_records 翻页时用）。
DEFAULT_PER_PAGE = 50
# Direct-connect timeout (seconds) for SSL cert expiry checks (check_ssl_expiry; does not go through the Cloudflare API). SSL 证书检查直连超时（秒，check_ssl_expiry 用，不走 Cloudflare API）。
SSL_CHECK_TIMEOUT = 10
# Env var names (real credentials go only in env vars, never in code): 环境变量名（真实凭据只放环境变量，不要写进代码）：
#   CF_API_TOKEN  - API Token (recommended, preferred), example placeholder: cf-token-xxxxxxxx. CF_API_TOKEN - API Token（推荐，优先使用），示例占位符：cf-token-xxxxxxxx。
#   CF_API_KEY    - Global API Key (used with CF_EMAIL), example: cf-key-xxxxxxxx. CF_API_KEY - Global API Key（与 CF_EMAIL 配合使用），示例：cf-key-xxxxxxxx。
#   CF_EMAIL      - Account email for the Global API Key, example: user@example.com. CF_EMAIL - Global API Key 对应的账号邮箱，示例：user@example.com。
ENV_API_TOKEN = "CF_API_TOKEN"
ENV_API_KEY = "CF_API_KEY"
ENV_EMAIL = "CF_EMAIL"
# =====================================================

# Cloudflare ID format: every Zone / DNS record ID is 32 lowercase hex
# chars. Anything else must never be spliced into a request path:
# record_id=".." used to normalise "/zones/{zone}/dns_records/.."
# into "/zones/{zone}", i.e. DELETE would delete the whole Zone
# (C-14). Cloudflare ID 格式：Zone / DNS 记录 ID 均为 32 位小写十六进制，
# 其他任何值都绝不能拼进请求路径：record_id=".." 时
# "/zones/{zone}/dns_records/.." 会被规范化成 "/zones/{zone}"，
# DELETE 就变成删整个 Zone（C-14）。
CF_ID_RE = re.compile(r"^[0-9a-f]{32}$")
# Allowlist for every API path this client may request: /zones,
# /zones/<id>, /zones/<id>/dns_records, /zones/<id>/dns_records/<id>.
# _request / _list_paged re-check each path against it (second layer).
# 本客户端允许请求的 API 路径白名单：_request / _list_paged
# 每次发请求前再按它复核一遍（第二层校验）。
_API_PATH_RE = re.compile(
    r"^/zones(?:/[0-9a-f]{32}(?:/dns_records(?:/[0-9a-f]{32})?)?)?$")


def _dispatch116(op, payload, python_fn, extract):
    """batch116 纯判定双跑入口：桥不可用时直接走 Python。

    只消费判定字段；凭据值永不跨界（client_init 只传存在性），
    HTTP 发送/抛错文案由 Python 在 dispatch 后恰执行一次。
    """
    try:
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch("batch116", op, payload,
                                python_fn, extract)


def _validate_cf_id(value, label="ID"):
    """Reject anything that is not a 32-char lowercase hex Cloudflare ID.

    Raises ValueError with a fixed message (the offending value is
    never echoed — it may contain traversal / encoded payloads).
    batch116/validate_cf_id 双跑只消费 ok 布尔。
    """
    def _py():
        return isinstance(value, str) and bool(
            CF_ID_RE.fullmatch(value))

    if isinstance(value, str) and value.isascii() \
            and len(value) <= 128:
        ok = _dispatch116("validate_cf_id", {"value": value},
                          _py, lambda r: r["ok"])
    else:
        ok = _py()
    if not ok:
        raise ValueError(f"无效的 Cloudflare {label}：须为 32 位十六进制")
    return value


def _safe_path(template, **ids):
    """Build an API path from a template, validating every ID first.

    The single choke point for path construction: all client methods
    build their paths through here, so no ID ever reaches an f-string
    unvalidated. Example: _safe_path("/zones/{zone_id}/dns_records/"
    "{record_id}", zone_id=zone_id, record_id=record_id).
    """
    # batch116/cf_api_path：规格模板无前导斜杠；只对白名单
    # 模板 + zone_id/record_id 键双跑，非法/缺失时 Python
    # 复核抛原错误（ValueError/KeyError 形态不变）。
    templates = {"/zones", "/zones/{zone_id}",
                 "/zones/{zone_id}/dns_records",
                 "/zones/{zone_id}/dns_records/{record_id}"}
    if template in templates and set(ids) <= {"zone_id",
                                              "record_id"} and all(
            isinstance(v, str) and v.isascii() and len(v) <= 128
            for v in ids.values()):
        def _py():
            for value in ids.values():
                if not CF_ID_RE.fullmatch(value):
                    return None
            try:
                return template.format(**ids)
            except KeyError:
                return None

        path = _dispatch116(
            "cf_api_path",
            {"template": template.lstrip("/"), "ids": dict(ids)},
            _py,
            lambda r: "/" + r["path"] if r["ok"] else None)
        if path is not None:
            return path
        for label, value in ids.items():
            _validate_cf_id(value, label)
        return template.format(**ids)
    for label, value in ids.items():
        _validate_cf_id(value, label)
    return template.format(**ids)


def _validate_api_path(path):
    """Second-layer check on the final path before any HTTP request.

    Catches hand-built paths that bypass _safe_path (now or in future
    methods): anything outside the allowlist raises ValueError and
    no request is issued.
    """
    def _py():
        return isinstance(path, str) and bool(
            _API_PATH_RE.fullmatch(path))

    # batch116/safe_cf_path：规格 strip 并容忍无前导斜杠；
    # 首尾空白/无斜杠形态只走 Python（实际一律拒绝）。
    if isinstance(path, str) and path.isascii() \
            and len(path) <= 256 and path == path.strip() \
            and path.startswith("/"):
        ok = _dispatch116("safe_cf_path", {"path": path}, _py,
                          lambda r: r["ok"])
    else:
        ok = _py()
    if not ok:
        raise ValueError("无效的 Cloudflare API 路径")
    return path


# DNS record types allowed by create_dns_record / update_dns_record. create_dns_record / update_dns_record 允许的 DNS 记录类型。
ALLOWED_RECORD_TYPES = {"A", "AAAA", "CNAME", "TXT", "MX", "NS", "SRV", "CAA"}
# Cloudflare error codes meaning the zone / record does not exist (also judged not_found by code when HTTP 200 but success=false). 7003: No route for that URI; 7000: No route for that URI (old version); 7001: Method not allowed often accompanies a missing path; 7007: Cannot find zone; 7008: Cannot find record. Add more as needed. Cloudflare error code 中表示 zone / record 不存在的（HTTP 200 但 success=false 时也能按 code 判为 not_found）。7003: No route for that URI；7000: No route for that URI（旧版）；7001: Method not allowed 也常伴随不存在的路径；7007: Cannot find zone；7008: Cannot find record。按需补充。
NOT_FOUND_ERROR_CODES = {7000, 7003, 7007, 7008}


class CloudflareError(Exception):
    """Cloudflare 调用失败。kind 字段分类错误：

    config     - 凭据未配置（构造时两种认证都没有）
    auth       - 401 / 403，凭据无效或权限不足
    not_found  - 404，或 error code 7003/7000/7007/7008（zone/record 不存在）
    rate_limit - 429（Retry-After 只记录在 retry_after，不自动重试，调用方决定）
    api        - 其他 Cloudflare 返回 success=false
    network    - httpx 异常（连接失败、超时等）
    """

    def __init__(self, message, kind="api", retry_after=None):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after


class CloudflareClient:
    """Cloudflare API v4 的同步客户端（httpx）。"""

    def __init__(self, api_token=None, api_key=None, email=None, timeout=None):
        """参数不传时读环境变量（CF_API_TOKEN / CF_API_KEY / CF_EMAIL）。

        Token 优先；两种认证都没有时抛 CloudflareError(kind="config")。
        """
        api_token = api_token or os.environ.get(ENV_API_TOKEN)
        api_key = api_key or os.environ.get(ENV_API_KEY)
        email = email or os.environ.get(ENV_EMAIL)

        # batch116/cloudflare_client_init 只传凭据存在性判
        # auth_mode；env 读取与带密钥的 header 构造留 Python。
        auth_mode = _dispatch116(
            "cloudflare_client_init",
            {"token_present": bool(api_token),
             "key_present": bool(api_key),
             "email_present": bool(email), "timeout": 30},
            lambda: "token" if api_token else (
                "api_key" if api_key and email else None),
            lambda r: {"bearer": "token",
                       "x-auth": "api_key"}.get(r["auth_mode"]))
        if auth_mode == "token":
            self._auth_headers = {"Authorization": f"Bearer {api_token}"}
            self._auth_mode = "token"
        elif auth_mode == "api_key":
            self._auth_headers = {
                "X-Auth-Key": api_key,
                "X-Auth-Email": email,
            }
            self._auth_mode = "api_key"
        else:
            raise CloudflareError(
                f"未配置 Cloudflare 凭据：请设置环境变量 {ENV_API_TOKEN}，"
                f"或同时设置 {ENV_API_KEY} 与 {ENV_EMAIL}",
                kind="config",
            )
        self.timeout = timeout if timeout is not None else DEFAULT_TIMEOUT
        self._client = None  # Created lazily, so tests can patch it. 惰性创建，方便测试 patch。

    @property
    def auth_mode(self):
        """当前认证方式：'token' 或 'api_key'。"""
        return self._auth_mode

    # ---------- 内部 ----------

    def _get_http_client(self):
        # Note: do not use base_url. In httpx, an absolute path like "/zones" overrides base_url's /client/v4 prefix, so _request/_list_paged build the full URL instead. 注意：不用 base_url。httpx 里 "/zones" 这种绝对路径会顶掉 base_url 的 /client/v4 前缀，改由 _request/_list_paged 拼完整 URL。
        if self._client is None:
            self._client = httpx.Client(
                headers=self._auth_headers,
                timeout=self.timeout,
            )
        return self._client

    def _request(self, method, path, **kwargs):
        """统一请求入口：发请求、解析 success/result/errors、按状态码与
        error code 分类抛错。429 时读 Retry-After 头（只记录，不重试）。

        返回 Cloudflare 响应的 result 字段（dict 或 list）。
        """
        _validate_api_path(path)
        try:
            response = self._get_http_client().request(
                method, API_BASE_URL + path, **kwargs)
        except httpx.HTTPError as exc:
            raise CloudflareError(f"网络请求失败：{exc}", kind="network") from exc
        return self._parse_response(response, path).get("result")

    @staticmethod
    def _parse_response(response, path):
        """解析 Cloudflare 响应：429/auth/not_found/api 按状态码与 error code
        分类抛错；成功时返回解析后的 payload（dict）。"""
        try:
            payload = response.json()
        except ValueError:
            payload = {}

        success = payload.get("success", False)
        errors = payload.get("errors") or []
        error_codes = {e.get("code") for e in errors if isinstance(e, dict)}
        error_text = "; ".join(
            e.get("message", str(e)) for e in errors if isinstance(e, dict)
        ) or response.text[:500]
        status = response.status_code

        def _py_kind():
            if status == 429:
                return "rate_limit"
            if status in (401, 403):
                return "auth"
            if status == 404 or error_codes & NOT_FOUND_ERROR_CODES:
                return "not_found"
            if not success:
                return "api"
            return "ok"

        # batch116/parse_cf_response 只消费分类 kind；文案/
        # retry_after/抛错留 Python。守卫：规格成功须
        # success is True 且 2xx，实际 truthy success 任意
        # 状态都回 payload——该形态及非 dict payload、深层/
        # 带 calls/logs 键的 payload 只走 Python。
        def _plain(obj, depth=0):
            if depth > 6:
                return False
            if obj is None or isinstance(obj, (bool, int, float,
                                               str)):
                return True
            if isinstance(obj, list):
                return all(_plain(v, depth + 1) for v in obj)
            if isinstance(obj, dict):
                return all(
                    isinstance(k, str)
                    and k not in ("calls", "logs")
                    and _plain(v, depth + 1)
                    for k, v in obj.items())
            return False

        guard = (
            isinstance(payload, dict) and _plain(payload)
            and success in (True, False, None)
            and isinstance(errors, list)
            and all(isinstance(e, dict)
                    and (e.get("code") is None
                         or type(e.get("code")) is int)
                    and (e.get("message") is None
                         or isinstance(e.get("message"), str))
                    for e in errors)
            and type(status) is int and 100 <= status <= 599
            and isinstance(response.text, str)
            and len(json.dumps(payload)) <= 100000
            and (success is not True or (
                200 <= status < 300
                and not error_codes & NOT_FOUND_ERROR_CODES)))
        if guard:
            headers = {}
            retry = response.headers.get("Retry-After")
            if isinstance(retry, str):
                headers["Retry-After"] = retry
            kind = _dispatch116(
                "parse_cf_response",
                {"status": status, "headers": headers,
                 "payload": payload,
                 "text": response.text[:500]},
                _py_kind,
                lambda r: "ok" if r["ok"] else r["error"]["kind"])
        else:
            kind = _py_kind()
        if kind == "rate_limit":
            retry_after = response.headers.get("Retry-After")
            raise CloudflareError(
                f"Cloudflare 限流（429）{path}："
                + (f"Retry-After={retry_after}" if retry_after else "未返回 Retry-After"),
                kind="rate_limit",
                retry_after=retry_after,
            )
        if kind == "auth":
            raise CloudflareError(
                f"Cloudflare 认证失败（{status}）{path}：{error_text}",
                kind="auth",
            )
        if kind == "not_found":
            raise CloudflareError(
                f"Cloudflare 资源不存在（{status}）{path}：{error_text}",
                kind="not_found",
            )
        if kind == "api":
            raise CloudflareError(
                f"Cloudflare API 错误（{status}）{path}：{error_text}",
                kind="api",
            )
        return payload

    def _list_paged(self, path, params=None):
        """翻页取全：per_page=50，按 result_info.total_pages 翻完所有页。"""
        _validate_api_path(path)
        all_items = []
        page = 1
        while True:
            query = dict(params or {})
            query.update({"page": page, "per_page": DEFAULT_PER_PAGE})
            try:
                response = self._get_http_client().request(
                    "GET", API_BASE_URL + path, params=query)
            except httpx.HTTPError as exc:
                raise CloudflareError(
                    f"网络请求失败：{exc}", kind="network") from exc
            payload = self._parse_response(response, path)
            result = payload.get("result") or []
            all_items.extend(result)
            result_info = payload.get("result_info") or {}
            total_pages = result_info.get("total_pages") or 1
            if page >= total_pages or not result:
                break
            page += 1
        return all_items

    # ---------- Zone ----------

    def list_zones(self, name=None, status=None):
        """列出所有 Zone（自动翻页取全）。

        每项含 id / name / status / paused / name_servers。
        name/status 为过滤条件（透传给 API）。
        """
        params = {}
        if name is not None:
            params["name"] = name
        if status is not None:
            params["status"] = status
        zones = self._list_paged("/zones", params=params)
        return [
            {
                "id": z.get("id"),
                "name": z.get("name"),
                "status": z.get("status"),
                "paused": z.get("paused"),
                "name_servers": z.get("name_servers") or [],
            }
            for z in zones
        ]

    def get_zone(self, zone_id):
        """取单个 Zone 详情。返回原样 result（id/name/status/paused 等）。"""
        return self._request("GET", _safe_path("/zones/{zone_id}",
                                               zone_id=zone_id))

    # ---------- DNS 记录 ----------

    def list_dns_records(self, zone_id, type=None, name=None):
        """列出某 Zone 的 DNS 记录（自动翻页取全）。

        每项含 id / type / name / content / proxied / ttl / zone_id / zone_name。
        type/name 为过滤条件（透传给 API）。
        """
        params = {}
        if type is not None:
            params["type"] = type
        if name is not None:
            params["name"] = name
        records = self._list_paged(_safe_path(
            "/zones/{zone_id}/dns_records", zone_id=zone_id),
            params=params)
        return [
            {
                "id": r.get("id"),
                "type": r.get("type"),
                "name": r.get("name"),
                "content": r.get("content"),
                "proxied": r.get("proxied"),
                "ttl": r.get("ttl"),
                "zone_id": r.get("zone_id"),
                "zone_name": r.get("zone_name"),
            }
            for r in records
        ]

    def create_dns_record(self, zone_id, type, name, content,
                          proxied=False, ttl=1):
        """新建 DNS 记录。type 必须在允许列表内，name/content 非空。

        ttl=1 表示自动（Cloudflare 默认）。
        """
        self._validate_record_fields(type, name, content)
        return self._request(
            "POST", _safe_path("/zones/{zone_id}/dns_records",
                               zone_id=zone_id),
            json={"type": type, "name": name, "content": content,
                  "proxied": proxied, "ttl": ttl},
        )

    def update_dns_record(self, zone_id, record_id, type, name, content,
                          proxied=False, ttl=1):
        """全量更新 DNS 记录（PUT）。校验同 create_dns_record。"""
        self._validate_record_fields(type, name, content)
        return self._request(
            "PUT", _safe_path("/zones/{zone_id}/dns_records/{record_id}",
                              zone_id=zone_id, record_id=record_id),
            json={"type": type, "name": name, "content": content,
                  "proxied": proxied, "ttl": ttl},
        )

    def delete_dns_record(self, zone_id, record_id):
        """删除 DNS 记录，成功返回 True。"""
        self._request("DELETE", _safe_path(
            "/zones/{zone_id}/dns_records/{record_id}",
            zone_id=zone_id, record_id=record_id))
        return True

    def set_proxied(self, zone_id, record_id, proxied):
        """只改 proxied 字段：先 GET 读出现有记录，再 PUT 只改 proxied。"""
        path = _safe_path("/zones/{zone_id}/dns_records/{record_id}",
                          zone_id=zone_id, record_id=record_id)
        existing = self._request("GET", path)
        return self._request(
            "PUT", path,
            json={
                "type": existing.get("type"),
                "name": existing.get("name"),
                "content": existing.get("content"),
                "proxied": proxied,
                "ttl": existing.get("ttl", 1),
            },
        )

    @staticmethod
    def _validate_record_fields(type, name, content):
        def _py_ok():
            return (type in ALLOWED_RECORD_TYPES
                    and bool(name and str(name).strip())
                    and bool(content and str(content).strip()))

        # batch116/validate_cf_fields 只消费 ok；规格对 type
        # 大小写不敏感并 strip 字段，实际 type 须大写原样——
        # 小写 type/非 ASCII/非 str 字段只走 Python。
        if isinstance(type, str) and type.isascii() \
                and type == type.upper() \
                and isinstance(name, str) and name.isascii() \
                and isinstance(content, str) \
                and content.isascii() \
                and len(name) <= 1024 and len(content) <= 8192:
            ok = _dispatch116(
                "validate_cf_fields",
                {"type": type, "name": name, "content": content},
                _py_ok, lambda r: r["ok"])
        else:
            ok = _py_ok()
        if ok:
            return
        if type not in ALLOWED_RECORD_TYPES:
            raise ValueError(
                f"不支持的 DNS 记录类型 {type!r}，"
                f"只允许：{sorted(ALLOWED_RECORD_TYPES)}")
        if not name or not str(name).strip():
            raise ValueError("name 不能为空")
        if not content or not str(content).strip():
            raise ValueError("content 不能为空")

    def close(self):
        """关闭底层 httpx 客户端（可选，进程退出前调用即可）。"""
        if self._client is not None:
            self._client.close()
            self._client = None


def get_client():
    """从环境变量构建 CloudflareClient（供 Web / Telegram / MCP 调用）。

    读 CF_API_TOKEN，缺失时读 CF_API_KEY + CF_EMAIL；都没有则抛
    CloudflareError(kind="config")。
    """
    return CloudflareClient()


# ---------- SSL 证书到期检查（不走 Cloudflare API，直连 443） ----------

def _public_endpoint_addresses(domain):
    """解析域名并返回允许直连的公网 IP 列表。

    内网、回环、链路本地、多播、保留段和未指定地址一律拒绝；云元数据
    地址落在链路本地段，随 link-local 规则一起拦截。
    """
    if not isinstance(domain, str) or not domain.strip():
        raise CloudflareError("SSL 检查域名不能为空", kind="api")
    host = domain.strip()
    if "/" in host or "@" in host or host.startswith("-"):
        raise CloudflareError("SSL 检查域名格式不合法", kind="api")
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise CloudflareError(
            f"无法解析 {host} 的 SSL 检查主机地址",
            kind="network") from exc
    addresses = [info[4][0] for info in infos]
    if not addresses:
        raise CloudflareError(
            f"无法解析 {host} 的 SSL 检查主机地址", kind="network")

    def _is_public(parsed):
        return not (parsed.is_loopback or parsed.is_private
                    or parsed.is_link_local or parsed.is_multicast
                    or parsed.is_reserved or parsed.is_unspecified)

    # batch116/public_addresses：DNS 由 Python 解析后只判
    # 全公网布尔。规格与 ipaddress 在 IPv6 特殊段
    # （64:ff9b::/96、2001::/23、2002::/16 等）判定不同，
    # 命中只走 Python；域名形态规格更严，亦守卫。
    divergent = [ipaddress.ip_network(net) for net in (
        "64:ff9b::/96", "64:ff9b:1::/48", "2001::/23",
        "2002::/16")]
    try:
        parsed_all = [ipaddress.ip_address(a) for a in addresses]
    except ValueError:
        parsed_all = None
    if parsed_all is not None and len(addresses) <= 64 \
            and re.fullmatch(
                r"[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?"
                r"(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*\.?",
                host) \
            and all(not (isinstance(parsed,
                                   ipaddress.IPv6Address)
                         and any(parsed in net
                                 for net in divergent))
                    for parsed in parsed_all):
        ok = _dispatch116(
            "public_addresses",
            {"domain": host, "infos": list(addresses)},
            lambda: all(_is_public(parsed)
                        for parsed in parsed_all),
            lambda r: r["ok"])
        if not ok:
            raise CloudflareError(
                f"SSL 检查目标 {host} 解析到内网或保留地址，已拒绝",
                kind="network")
        return addresses
    for address in addresses:
        parsed = ipaddress.ip_address(address)
        if not _is_public(parsed):
            raise CloudflareError(
                f"SSL 检查目标 {host} 解析到内网或保留地址，已拒绝",
                kind="network")
    return addresses


def check_ssl_expiry(domain, port=443):
    """直连 domain:port 取 TLS 证书到期日（标准库 ssl，不需要凭据）。

    返回 {"domain": 域名, "expires": "YYYY-MM-DD", "days_left": 剩余天数}；
    days_left 为 0 表示今天到期，负数表示已过期 N 天。
    连接失败 / 证书无到期日时抛 CloudflareError（kind="network"/"api"），
    错误信息只带域名，不裸露 socket 细节。
    """
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise CloudflareError("SSL 检查端口必须在 1-65535 之间", kind="api")
    _public_endpoint_addresses(domain)
    context = ssl.create_default_context()
    try:
        with socket.create_connection((domain, port),
                                      timeout=SSL_CHECK_TIMEOUT) as sock:
            with context.wrap_socket(sock, server_hostname=domain) as ssock:
                cert = ssock.getpeercert()
    except (OSError, ssl.SSLError) as exc:
        raise CloudflareError(
            f"无法获取 {domain} 的 SSL 证书：连接失败",
            kind="network") from exc
    not_after = (cert or {}).get("notAfter")
    if not not_after:
        raise CloudflareError(
            f"无法获取 {domain} 的 SSL 证书：证书无到期日", kind="api")
    try:
        expires = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z")
    except ValueError:
        raise CloudflareError(
            f"无法获取 {domain} 的 SSL 证书：到期日格式无法解析",
            kind="api") from None
    expires = expires.replace(tzinfo=timezone.utc)
    days_left = (expires.date() - datetime.now(timezone.utc).date()).days
    return {"domain": domain, "expires": expires.date().isoformat(),
            "days_left": days_left}
