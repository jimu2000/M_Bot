#!/usr/bin/env python3
"""batch38 pure spec: oci/client (VERSION 3.42). Synthetic OCID/IP only."""
import re
from urllib.parse import urlparse

VALUE_ARGS = frozenset("""
--public-ip-id --security-rule-ids --assign-ipv6-ip --security-list-id
--availability-domain --instance-console-connection-id --volume-attachment-id
--operating-system --auth --time-invoice-end --image-id --port --granularity
--user-id --shape-config --wait-for-state --generate-param-json-input
--osp-home-region --group-id --vpus-per-gb --security-rules --tenancy-id
--namespace-name --key-file --query --display-name --max-wait-seconds
--egress-security-rules --vcn-id --vnic-id --subnet-id --sender-id --instance-id
--endpoint --ip-address --content-type --time-invoice-start
--ssh-public-key-file --boot-volume-attachment-id --time-usage-ended --host
--type --nsg-id --statements --wait-interval-seconds --region --private-ip-id
--scope --size-in-gbs --operating-system-version --email --fingerprint
--mfa-totp-device-id --source-details --email-address --sort-order
--bucket-name --assign-public-ip --source-details-boot-volume-id --sort-by
--shape --compartment-id --name --description --boot-volume-id --ipv6-id
--ssh-authorized-keys-file --version-date --limit --user-data-file --profile
--lifetime --action --boot-volume-size-in-gbs --file --output --tenant-id
--time-usage-started --boot-volume-backup-id --preserve-boot-volume
--ingress-security-rules --source-boot-volume-id --config-file --policy-id
--smtp-credential-id
""".split())

BOOL_ARGS = frozenset("""
--json --no-block --renew --force --raw-output --assign-ipv6 --help
--no-retry --all --version --debug --empty
""".split())


def validate_cli_args(args, allow_insecure):
    if not isinstance(args, list) or not args:
        return [False, "OCI CLI 参数不能为空"]
    i = 0
    while i < len(args):
        item = args[i]
        if not isinstance(item, str) or not item:
            return [False, f"OCI CLI 参数非法：{item!r}"]
        if not item.startswith("-"):
            i += 1
            continue
        name, sep, value = item.partition("=")
        if name == "--no-check-certificate":
            if not allow_insecure:
                return [False, "--no-check-certificate 已禁用（关闭 TLS 证书校验，"
                               "中间人可顶替 API 端点）；确需调试时设环境变量 "
                               "MBOT_ALLOW_INSECURE_OCI_TLS=1"]
            i += 1
            continue
        if name not in VALUE_ARGS and name not in BOOL_ARGS:
            return [False, f"不允许的 OCI CLI 参数：{item!r}"]
        if sep and value.startswith("-"):
            return [False, f"参数 {name} 的值不得以 - 开头：{value!r}"]
        if name in VALUE_ARGS and not sep:
            if i + 1 >= len(args):
                return [False, f"参数 {name} 缺少值"]
            nxt = args[i + 1]
            if not isinstance(nxt, str) or nxt.startswith("-"):
                return [False, f"参数 {name} 的值不得以 - 开头：{nxt!r}"]
            i += 2
            continue
        i += 1
    return [True, args]


def _text(text):
    if isinstance(text, str):
        return text
    return str(text) if text else ""


def sanitize_error(text):
    s = _text(text)
    s = re.sub(r"ocid1\.[a-z0-9._-]+", "ocid1.<redacted>", s, flags=re.I)
    s = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "xxx.xxx.xxx.xxx", s)
    s = re.sub(r"(Bearer\s+)[A-Za-z0-9._-]+", r"\1<redacted>", s, flags=re.I)
    return s


_MESSAGES = {
    "OutOfCapacityError": "无容量（Out of host capacity），可稍后重试。",
    "RateLimitError": "请求过于频繁（429 限流），请稍后重试。",
    "QuotaExceededError": "配额不足，请检查免费额度。",
    "AuthError": "认证失败，请检查 OCI 配置与 API 密钥。",
    "NotFoundError": "资源不存在。",
}


def classified_message(name):
    if isinstance(name, str):
        return _MESSAGES.get(name, "OCI 调用失败。")
    return "OCI 调用失败。"


def classify_error(text):
    s = _text(text)
    if "Out of host capacity" in s or "OutOfCapacity" in s:
        return "OutOfCapacityError"
    if "TooManyRequests" in s or "429" in s:
        return "RateLimitError"
    if "LimitExceeded" in s or "QuotaExceeded" in s or "service limits" in s:
        return "QuotaExceededError"
    if "NotAuthorizedOrNotFound" in s:
        return "NotFoundError"
    if "NotAuthenticated" in s or "NotAuthorized" in s:
        return "AuthError"
    if "NotFound" in s or "404" in s:
        return "NotFoundError"
    return "OCIError"


def validate_proxy(proxy):
    if not isinstance(proxy, str) or not proxy.strip():
        return [False, "代理地址为空"]
    s = proxy.strip()
    if not s.startswith(("http://", "https://", "socks5://")):
        return [False, "代理协议只支持 http/https/socks5"]
    try:
        parsed = urlparse(s)
        username, password, hostname = (parsed.username, parsed.password,
                                        parsed.hostname)
    except ValueError:
        return [False, "代理地址缺少 host"]
    if username or password:
        return [False, "代理地址不得携带账号密码（userinfo）"]
    if not hostname:
        return [False, "代理地址缺少 host"]
    try:
        port = parsed.port
    except ValueError:
        return [False, "代理端口必须在 1-65535 之间"]
    if port is not None and not 1 <= port <= 65535:
        return [False, "代理端口必须在 1-65535 之间"]
    return [True, ""]


def snake_to_kebab(value):
    if isinstance(value, dict):
        return {str(k).replace("_", "-"): snake_to_kebab(v)
                for k, v in value.items()}
    if isinstance(value, list):
        return [snake_to_kebab(v) for v in value]
    return value


def proxy_env_decision(proxy, valid, use_ok):
    if not proxy or not valid or not use_ok:
        return {}
    return {"HTTPS_PROXY": proxy, "HTTP_PROXY": proxy,
            "https_proxy": proxy, "http_proxy": proxy}


def dispatch(op, inp):
    if op == "validate_cli_args":
        return validate_cli_args(inp.get("args"), inp.get("allow_insecure"))
    if op == "sanitize_error":
        return sanitize_error(inp.get("text"))
    if op == "classified_message":
        return classified_message(inp.get("name"))
    if op == "classify_error":
        return classify_error(inp.get("text"))
    if op == "validate_proxy":
        return validate_proxy(inp.get("proxy"))
    if op == "snake_to_kebab":
        return snake_to_kebab(inp.get("value"))
    if op == "proxy_env_decision":
        return proxy_env_decision(inp.get("proxy"), inp.get("valid"),
                                  inp.get("use_ok"))
    raise KeyError(op)
