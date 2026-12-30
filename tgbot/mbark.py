"""mbark topic 双推：所有推主人的 Bark 通知同时 publish 到
mbark topic ``muse-alerts``，让老大 Muse 长连收到（零轮询唤醒）。

口径（主人 2026-12-27 定）：推主人 Bark 的全部双推，不排除
验证码类。统一挂在 tgbot.bark.send_bark 一层，TG-only 的告警
（巡检摘要、IP 跟进）由调用方直接调 publish_muse_alert。

凭据只读不写死：环境变量 MBARK_PUB_TOKEN / MBARK_SERVER 优先，
否则读凭据文件（默认 /root/.mbark_alerts，600 权限，KEY=value
行，路径可用 MBARK_ALERTS_FILE 覆盖）。文件不存在/未配齐时
静默跳过（返回未配置），不影响 Bark/TG 原通道；mbark 发送
失败只记日志、绝不抛异常、绝不改变 send_bark 的返回值。
Token 绝不记日志、不出现在返回值里。
MBOT_DISABLE_MBARK=1 时整体跳过。测试隔离（2026-12-30 事故后）：
unittest 进程内默认禁发（不读生产凭据绝对路径），mock 测试须显式
MBOT_ALLOW_ALERT_PUSH=1 才放行；测试标题统一加 [test] 前缀。

publish 协议（mbark 服务端 route_topic.go）：POST
{MBARK_SERVER}/topic/{topic}/publish，Authorization: Bearer
<pub-token>，body 任意 JSON <=8KB；带 Idempotency-Key 头
（每次一条新 UUID）防重试双发。
"""

import json
import logging
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# mbark topic 名（老大 Muse 订阅的告警通道）。
MBARK_TOPIC = "muse-alerts"
# 凭据文件默认路径（600 权限，KEY=value：MBARK_PUB_TOKEN / MBARK_SERVER）。
MBARK_ALERTS_FILE = "/root/.mbark_alerts"
# publish 超时（秒）：告警通道不能拖住 Bark/TG 主通道太久。
PUBLISH_TIMEOUT_SECONDS = 10
# =====================================================

# 服务端 publish body 上限 8KB；正文按字节截断留足余量。
_MAX_BODY_BYTES = 6000



def alert_push_disabled(environ=None):
    """告警外发禁用判定：显式禁用或 unittest 进程（未显式放行）。"""
    env = os.environ if environ is None else environ
    if env.get("MBOT_DISABLE_MBARK") == "1":
        return True
    if "unittest" in sys.modules \
            and env.get("MBOT_ALLOW_ALERT_PUSH") != "1":
        return True
    return False


def _load_settings(environ=None):
    """读 mbark 凭据，返回 (server, token, topic)；未配齐返回 None。"""
    env = os.environ if environ is None else environ
    if alert_push_disabled(env):
        return None
    values = {}
    path = env.get("MBARK_ALERTS_FILE") or MBARK_ALERTS_FILE
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                values[key.strip()] = val.strip().strip("\"'")
    except OSError:
        pass
    server = (env.get("MBARK_SERVER") or values.get("MBARK_SERVER")
              or "").strip().rstrip("/")
    token = (env.get("MBARK_PUB_TOKEN")
             or values.get("MBARK_PUB_TOKEN") or "").strip()
    topic = (env.get("MBARK_TOPIC") or values.get("MBARK_TOPIC")
             or MBARK_TOPIC).strip()
    if not server or not token or not topic:
        return None
    parsed = urllib.parse.urlparse(server)
    # 只允许 https；http 仅限本机回环（本地联调），防凭据明文外发。
    if parsed.scheme == "https" and parsed.netloc:
        pass
    elif parsed.scheme == "http" and parsed.hostname in (
            "127.0.0.1", "localhost", "::1"):
        pass
    else:
        logger.warning("mbark 服务器地址不合法，已跳过双推")
        return None
    return server, token, topic


def _truncate_bytes(text, limit):
    raw = str(text or "").encode("utf-8")
    if len(raw) <= limit:
        return str(text or "")
    return raw[:limit].decode("utf-8", errors="ignore") + "…（截断）"


def publish_muse_alert(title, body, group="m-bot", source="m-bot"):
    """publish 一条告警到 mbark topic，返回 (ok, error)。绝不抛异常。

    未配置时返回 (False, "mbark 未配置")，调用方据此静默跳过；
    真实发送失败返回 (False, "mbark HTTP <code>") 或异常摘要，
    不含 Token、不含正文。
    """
    try:
        settings = _load_settings()
        if settings is None:
            return False, "mbark 未配置"
        server, token, topic = settings
        if "unittest" in sys.modules \
                and not str(title).startswith("[test]"):
            title = "[test] " + str(title)
        title_text = _truncate_bytes(title, 500)
        body_text = _truncate_bytes(body, _MAX_BODY_BYTES)
        payload = json.dumps({
            "title": title_text,
            "body": body_text,
            "msg": f"{title_text}\n\n{body_text}" if body_text
                   else title_text,
            "group": group,
            "source": source,
        }, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{server}/topic/{urllib.parse.quote(topic, safe='')}"
            "/publish",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": uuid.uuid4().hex,
            },
            method="POST")
        with urllib.request.urlopen(
                req, timeout=PUBLISH_TIMEOUT_SECONDS) as resp:
            status = resp.status
            resp.read()
        if status == 200:
            return True, ""
        return False, f"mbark HTTP {status}"
    except urllib.error.HTTPError as exc:
        return False, f"mbark HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001 - 双推失败绝不影响主通道
        return False, f"mbark 发送失败：{type(exc).__name__}"


def dual_push(title, body, group="m-bot", source="m-bot"):
    """send_bark 层双推入口：失败只记日志（未配置静默），无返回值。"""
    ok, err = publish_muse_alert(title, body, group=group, source=source)
    if not ok and "未配置" not in err:
        logger.warning("mbark 双推失败（Bark/TG 不受影响）：%s", err)
    return ok


# 实例侧凭据文件路径（guard 脚本读它双推；安装流程 600 下发）。
MBARK_ALERTS_REMOTE_PATH = "/root/.mbark_alerts"


def render_mbark_alerts_file(environ=None):
    """渲染下发到实例的 /root/.mbark_alerts 内容；未配齐返回 None。

    面板主机 env / 凭据文件里配了 MBARK_SERVER + MBARK_PUB_TOKEN
    时，安装安全防护 / 看门狗 / DD 加固的流程把同一份凭据以 600
    下发到实例，实例侧 guard 脚本（vps_security_guard /
    mbot_guard_selfheal / oracle_traffic_guard）据此双推
    muse-alerts。未配置（多数用户）返回 None，安装流程不下发、
    实例 Bark 行为不变。MBOT_DISABLE_MBARK=1 时同样不下发。
    返回值含 Token：调用方只能以 600 文件下发，绝不记日志。
    topic 不下发：实例侧固定 publish 到 muse-alerts。
    """
    settings = _load_settings(environ)
    if settings is None:
        return None
    server, token, _topic = settings
    return f"MBARK_SERVER={server}\nMBARK_PUB_TOKEN={token}\n"
