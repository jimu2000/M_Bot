"""双通道通知（Telegram + Bark），daemon 线程里也能用。

Telegram 不走 python-telegram-bot 的事件循环，直接 HTTP 调
Bot API（sendMessage），所以抢机线程里也能发；Bark 走
tgbot.bark.send_bark（AES-256-CBC 加密推送）。
通知函数绝不抛异常（失败只返回错误，调用方线程不能因此死掉），
Token / Key 绝不记日志、不出现在返回值里。
开机成功通知含 root 密码明文与 SSH 端口号：用户 2026-12-07 明确
要求（v2.40.0），方便收到通知直接登录；这推翻了 2026-11-29
审计 S2“通知绝不含密码明文”的规则。密码同时仍存进凭据库
（调用方在发通知前存好），通知只发给白名单用户（Telegram 私聊
+ 加密 Bark），不要转发给别人。DD 完成通知（notify_dd_done）
与开机成功通知同一口径：同样含 root 密码明文与 SSH 端口号。
发送入口统一校验 chat_id 在白名单（ALLOWED_USER_IDS）里：
白名单外的 chat_id 直接拒绝发送（web/telegram_notify.py 的
发送入口需 Web 组同步做同样校验）。
通知正文走 tgbot/i18n.py 的 notify.boot_* 文案，按用户语言
（lang 参数，默认中文）渲染中英双语。
"""

import json
import logging
import threading
import time
import urllib.error
import urllib.request

from tgbot.bark import send_bark
from tgbot.config import ALLOWED_USER_IDS
from tgbot.i18n import t as _t

logger = logging.getLogger(__name__)


def is_allowed_chat_id(chat_id):
    """通知 chat_id 是否在白名单里（白名单为空时谁都不允许）。"""
    if not ALLOWED_USER_IDS:
        return False
    try:
        return int(chat_id) in ALLOWED_USER_IDS
    except (TypeError, ValueError):
        return False


def _check_chat_id(chat_id):
    """发送入口的 chat_id 校验：不在白名单时返回错误文案，否则 None。"""
    if not is_allowed_chat_id(chat_id):
        logger.warning("通知 chat_id 不在白名单，已拒绝发送：%s", chat_id)
        return "chat_id 不在白名单，已拒绝发送"
    return None

DEFAULT_BOOT_DISK_GB = 47
# start_ip_followup() keeps waiting for the IP: when the boot notice is already sent but the IP is not assigned yet, poll in the background for up to 10 minutes and send a follow-up TG message as soon as the IP appears. start_ip_followup() 跟进等 IP：开机通知已发出但 IP 还没分配时，后台继续轮询，最长等 10 分钟，IP 一出来就补发一条 TG 消息。
# No IP after 10 minutes: give up silently (the instance is visible in the list; do not bother the user further). 10 分钟还没 IP 就静默放弃（实例列表里能看到，不再打扰用户）。
IP_FOLLOWUP_MAX_SECONDS = 600
IP_FOLLOWUP_INTERVAL_SECONDS = 30


def send_telegram_message_full(token, chat_id, text, parse_mode=None):
    """直接 HTTP 调 Telegram Bot API 发一条消息。

    供 daemon 线程使用（无事件循环）。token 缺失时直接返回失败。
    返回 (ok, error, message_id)：message_id 供置顶用，发送失败时为 None。
    """
    if not token or chat_id is None:
        return False, "Telegram token 或 chat_id 未配置", None
    blocked = _check_chat_id(chat_id)
    if blocked:
        return False, blocked, None
    payload = {"chat_id": chat_id, "text": text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return False, f"Telegram HTTP {exc.code}", None
    except Exception as exc:  # noqa: BLE001
        return False, str(exc), None
    if result.get("ok"):
        message_id = (result.get("result") or {}).get("message_id")
        return True, "", message_id
    return False, str(result.get("description") or "Telegram API 返回失败"), None


def send_telegram_message(token, chat_id, text, parse_mode=None):
    """直接 HTTP 调 Telegram Bot API 发一条消息，返回 (ok, error)。"""
    ok, err, _mid = send_telegram_message_full(token, chat_id, text,
                                               parse_mode)
    return ok, err


def start_ip_followup(get_ip, instance_name, token, chat_id,
                      timeout_seconds=None, interval_seconds=None,
                      on_ip=None):
    """IP 跟进线程：开机通知已发但 IP 还没分配时，后台继续等。

    get_ip 是无参回调（调用方传 lambda: get_public_ip(cli, id)）；
    每隔 interval 查一次，查到 IP 就补发一条 Telegram 消息即停；
    超时还没 IP 就静默放弃。daemon 线程，绝不抛异常。
    token / chat_id / get_ip 缺失时不启动，返回 None。
    on_ip 是可选回调：IP 查到时调用 on_ip(ip)，调用方用它把后到的
    IP 补记进实例凭据库；回调异常不影响跟进线程。
    返回启动的 Thread（测试用 join 等它结束），未启动返回 None。
    """
    if not callable(get_ip) or not token or chat_id is None:
        return None
    timeout = (IP_FOLLOWUP_MAX_SECONDS if timeout_seconds is None
               else timeout_seconds)
    interval = (IP_FOLLOWUP_INTERVAL_SECONDS if interval_seconds is None
                else interval_seconds)

    def _worker():
        try:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    ip = get_ip()
                except Exception:  # noqa: BLE001 - 查询失败继续等
                    ip = None
                if ip:
                    send_telegram_message(
                        token, chat_id,
                        f"🌐 实例「{instance_name}」的公网 IP 已分配：{ip}")
                    if callable(on_ip):
                        try:
                            on_ip(ip)
                        except Exception:  # noqa: BLE001 - 回调异常不影响跟进
                            pass
                    return
                if time.monotonic() >= deadline:
                    return
                time.sleep(interval)
        except Exception:  # noqa: BLE001 - 跟进线程绝不能抛异常
            logger.warning("IP 跟进线程异常退出", exc_info=True)

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    return thread


def pin_telegram_message(token, chat_id, message_id):
    """置顶一条已发送的消息（1:1 私聊实测可用，2026-01-01）。

    返回 (ok, error)。置顶失败不影响消息本身（调用方只记日志）。
    """
    if not token or chat_id is None or message_id is None:
        return False, "Telegram token、chat_id 或 message_id 未配置"
    blocked = _check_chat_id(chat_id)
    if blocked:
        return False, blocked
    payload = {"chat_id": chat_id, "message_id": message_id,
               "disable_notification": True}
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/pinChatMessage",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return False, f"Telegram HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    if result.get("ok"):
        return True, ""
    return False, str(result.get("description") or "Telegram API 返回失败")


def cpu_type_label(shape):
    """形状 -> CPU 类型中文（A1 是 ARM，E2 是 AMD，其他显示形状名）。"""
    if shape == "VM.Standard.A1.Flex":
        return "ARM"
    if shape == "VM.Standard.E2.1.Micro":
        return "AMD"
    return shape or "未知"


def _region_line(lang, region_text, region_code, home_region_code):
    """开机地区行：跨区时明确标注实例区域与账号 home 区不同。"""
    if region_code and home_region_code \
            and region_code != home_region_code:
        return _t(lang, "notify.boot_region_cross",
                  region=region_text, home=home_region_code)
    return _t(lang, "notify.boot_region", region=region_text)


def fmt_boot_success(profile_label, region_label, shape, ocpus,
                     memory_gb, disk_gb, instances, root_password=None,
                     region_code=None, home_region_code=None, ssh_key_set=False,
                     cpu_unverified=False, cpu_model=None,
                     ssh_port=None, dd=False, lang="zh"):
    """开机成功通知全文（照 R 探长成功消息的字段结构）。

    instances：每台 {"name", "public_ip", "attempts", "elapsed_seconds"}。
    root_password 有值时直接写进正文（v2.40.0，用户 2026-12-07 明确
    要求，方便收到通知直接登录；推翻 2026-11-29 审计 S2 的旧规则）。
    ssh_port 有值时写一行 SSH 端口（DD 开时是表单选的端口，DD 关时
    是 22，由调用方按 _effective_ssh_port 算好传进来）。
    dd 为 True 时末尾写“正在 DD”（DD 进行中，完成后会再通知）；
    为 False 时写“可以正常登录了”。
    lang：通知语言（"zh"/"en"），文案走 tgbot/i18n.py 的 notify.boot_*
    键；默认中文。disk_gb 为 None 时硬盘行显示"默认"（镜像默认大小）。
    region_code 是区域代码（如 ap-seoul-1），有则与中文名一起显示。
    cpu_unverified 为 True 时追加一行 CPU 未验明提醒（抢机时 SSH
    查不到 CPU 型号，实例暂留未释放）。
    cpu_model: measured CPU model (e.g. "AMD EPYC 7J13"); when given, the
    cpu line shows it, otherwise it falls back to cpu_type_label(shape).
    cpu_model 有值时 cpu 类型行显示具体型号（如 "AMD EPYC 7J13"），
    否则回落到 cpu_type_label(shape) 的 AMD/ARM。
    """
    lines = [_t(lang, "notify.boot_title")]
    # 账号名常是 home 区城市名，跨区建机时只写账号会被误读建错区：
    # 账号行标 home 区，地区行标实例实际区域并注明跨区收费。
    if home_region_code:
        lines.append(_t(lang, "notify.boot_account_home",
                        label=profile_label, home=home_region_code))
    else:
        lines.append(_t(lang, "notify.boot_account", label=profile_label))
    lines.append(_t(lang, "notify.boot_cpu_type",
                    cpu=cpu_model or cpu_type_label(shape)))
    lines.append(_t(lang, "notify.boot_cpu_count", count=ocpus))
    lines.append(_t(lang, "notify.boot_memory", size=memory_gb))
    disk_text = (_t(lang, "notify.boot_disk_default")
                 if disk_gb is None else f"{disk_gb} GB")
    lines.append(_t(lang, "notify.boot_disk", disk=disk_text))
    if root_password:
        lines.append(_t(lang, "notify.boot_root_password",
                        password=root_password))
    if ssh_port is not None:
        lines.append(_t(lang, "notify.boot_ssh_port", port=ssh_port))
    lines.append(_t(lang, "notify.boot_ssh_key",
                    status=_t(lang, "notify.boot_ssh_key_set")
                    if ssh_key_set
                    else _t(lang, "notify.boot_ssh_key_unset")))
    if region_code and region_label and region_code != region_label:
        # 括号随语言：中文用全角（），英文用半角 ()。
        region_text = (f"{region_code}（{region_label}）"
                       if lang == "zh"
                       else f"{region_code} ({region_label})")
    else:
        region_text = region_code or region_label
    total = len(instances)
    if total == 1:
        inst = instances[0]
        lines.append(_t(lang, "notify.boot_count"))
        lines.append(_t(lang, "notify.boot_instance", name=inst["name"]))
        lines.append(_t(lang, "notify.boot_elapsed",
                        seconds=f"{inst['elapsed_seconds']:.0f}"))
        lines.append(_t(lang, "notify.boot_attempts",
                        count=inst["attempts"]))
        lines.append(_region_line(lang, region_text, region_code,
                                  home_region_code))
        lines.append(_t(lang, "notify.boot_ip",
                        ip=inst.get("public_ip")
                        or _t(lang, "notify.boot_ip_pending")))
    else:
        lines.append(_region_line(lang, region_text, region_code,
                                  home_region_code))
        for i, inst in enumerate(instances, start=1):
            lines.append("")
            lines.append(_t(lang, "notify.boot_item", i=i, total=total,
                            name=inst["name"]))
            lines.append(_t(lang, "notify.boot_ip",
                            ip=inst.get("public_ip")
                            or _t(lang, "notify.boot_ip_pending")))
            lines.append(_t(lang, "notify.boot_elapsed",
                            seconds=f"{inst['elapsed_seconds']:.0f}"))
            lines.append(_t(lang, "notify.boot_attempts",
                            count=inst["attempts"]))
    # DD 状态：选了 DD 的写“正在 DD”（DD 进行中，完成后会再通知）；
    # 没选 DD 的写“可以正常登录了”。
    lines.append(_t(lang, "notify.boot_dd_running")
                 if dd else _t(lang, "notify.boot_ready"))
    if cpu_unverified:
        lines.append(_t(lang, "notify.boot_cpu_unverified"))
    if root_password:
        lines.append(_t(lang, "notify.boot_password_note"))
    return "\n".join(lines)


def _is_not_configured(err):
    """错误是否表示“该通道未配置/未开启”（正常状态，静默跳过，不记进 errors）。

    Telegram 未配时 send_telegram_message 返回 "Telegram token 或 chat_id
    未配置"；Bark 未配时 send_bark 返回 "Bark 推送未开启" 或 "Bark 地址或加密
    Key 未配置"。两种都含“未配置”或“未开启”，用子串判断（真实发送失败的
    文案里不会出现这两个词）。
    """
    err = err or ""
    return "未配置" in err or "未开启" in err


def fmt_notify_outcome(outcome):
    """通知结果的一行摘要（写进任务日志，方便追溯推送丢没丢）。

    outcome 是 notify_boot_success / notify_dual 的返回值
    {"telegram": bool, "bark": bool, "errors": [str]}。某通道没发时
    分两种：errors 里有该通道的错误是发送失败，没有就是未配置/未开
    启被跳过（notify_boot_success / notify_dual 不把未配置记进 errors）。
    """
    if outcome.get("telegram"):
        tg = "Telegram 已发送"
    elif any(str(e).startswith("Telegram：")
             for e in outcome.get("errors", [])):
        tg = "Telegram 发送失败"
    else:
        tg = "Telegram 未配置，已跳过"
    if outcome.get("bark"):
        bark = "Bark 已发送"
    elif any(str(e).startswith("Bark：")
             for e in outcome.get("errors", [])):
        bark = "Bark 发送失败"
    else:
        bark = "Bark 未配置，已跳过"
    return f"通知：{tg}，{bark}"


def notify_boot_success(token, chat_id, profile_label, region_label,
                        shape, ocpus, memory_gb, disk_gb, instances,
                        root_password=None, region_code=None, home_region_code=None,
                        ssh_key_set=False, cpu_unverified=False,
                        cpu_model=None, ssh_port=None, dd=False,
                        lang="zh"):
    """开机成功双通道推送：Telegram + Bark。

    任一通道未配置时只跳过该通道（不记错误），两通道都未配置时静默
    跳过；只把真实发送失败记进 errors。返回
    {"telegram": bool, "bark": bool, "errors": [str]}。绝不抛异常。
    root_password / ssh_port / dd 直接写进通知正文（v2.40.0，用户
    明确要求）；lang 决定通知语言（"zh"/"en"，默认中文）。
    """
    text = fmt_boot_success(profile_label, region_label, shape, ocpus,
                            memory_gb, disk_gb, instances,
                            root_password=root_password,
                            region_code=region_code,
                            home_region_code=home_region_code,
                            ssh_key_set=ssh_key_set,
                            cpu_unverified=cpu_unverified,
                            cpu_model=cpu_model,
                            ssh_port=ssh_port, dd=dd, lang=lang)
    result = {"telegram": False, "bark": False, "errors": []}
    try:
        ok, err = send_telegram_message(token, chat_id, text)
        result["telegram"] = ok
        # Telegram 未配置（token/chat_id 缺失）是正常状态，不记为错误；
        # 只把真实发送失败记进 errors（与 Bark 同一套规则）。
        if not ok and not _is_not_configured(err):
            result["errors"].append(f"Telegram：{err}")
    except Exception as exc:  # noqa: BLE001
        result["errors"].append(f"Telegram：{exc}")
    try:
        ok, err = send_bark(_t(lang, "notify.boot_title"), text)
        result["bark"] = ok
        # Bark not enabled / not configured is a normal state, not an error. Bark 未开启/未配置是正常状态，不记为错误。
        if not ok and not _is_not_configured(err):
            result["errors"].append(f"Bark：{err}")
    except Exception as exc:  # noqa: BLE001
        result["errors"].append(f"Bark：{exc}")
    return result


def fmt_dd_done(instance_name, public_ip, root_password=None,
                ssh_port=None, has_init_script=False, lang="zh"):
    """DD 完成通知全文（v2.40.0：与开机成功通知同一口径）。

    实例名/IP、DD 已完成、可以登录了，附 root 密码明文与 SSH 端口号
    （用户 2026-12-07 明确要求，DD 完成后直接登录；推翻 2026-11-29
    审计 S2“通知绝不含密码明文”的旧规则，与开机通知同一天改）。
    密码/端口/“可以登录”三行复用开机通知的 notify.boot_* 文案。
    has_init_script 为 True 时多一行“初始化脚本开始执行，完成后会
    再通知”（DD 完成时初始化脚本才刚开始跑，之后还有一条初始化完成
    通知；没脚本时只有“可以正常登录了”一行）。lang：通知语言
    （"zh"/"en"），默认中文。public_ip 为空时写“获取中”。
    """
    lines = [_t(lang, "notify.dd_done_title")]
    lines.append(_t(lang, "notify.dd_done_instance",
                    name=instance_name or "?"))
    lines.append(_t(lang, "notify.dd_done_ip",
                    ip=public_ip or _t(lang, "notify.boot_ip_pending")))
    if root_password:
        lines.append(_t(lang, "notify.boot_root_password",
                        password=root_password))
    if ssh_port is not None:
        lines.append(_t(lang, "notify.boot_ssh_port", port=ssh_port))
    lines.append(_t(lang, "notify.boot_ready"))
    if has_init_script:
        lines.append(_t(lang, "notify.dd_done_init_running"))
    return "\n".join(lines)


def notify_dd_done(token, chat_id, instance_name, public_ip,
                   root_password=None, ssh_port=None,
                   has_init_script=False, lang="zh"):
    """DD 完成双通道推送：Telegram + Bark（与 notify_boot_success 同逻辑）。

    任一通道未配置时只跳过该通道（不记错误），两通道都未配置时静默
    跳过；只把真实发送失败记进 errors。返回
    {"telegram": bool, "bark": bool, "errors": [str]}。绝不抛异常。
    root_password / ssh_port 直接写进通知正文（v2.40.0，用户明确要求）；
    lang 决定通知语言（"zh"/"en"，默认中文）。
    """
    text = fmt_dd_done(instance_name, public_ip,
                       root_password=root_password, ssh_port=ssh_port,
                       has_init_script=has_init_script, lang=lang)
    result = {"telegram": False, "bark": False, "errors": []}
    try:
        ok, err = send_telegram_message(token, chat_id, text)
        result["telegram"] = ok
        # Telegram 未配置（token/chat_id 缺失）是正常状态，不记为错误；
        # 只把真实发送失败记进 errors（与 Bark 同一套规则）。
        if not ok and not _is_not_configured(err):
            result["errors"].append(f"Telegram：{err}")
    except Exception as exc:  # noqa: BLE001
        result["errors"].append(f"Telegram：{exc}")
    try:
        ok, err = send_bark(_t(lang, "notify.dd_done_title"), text)
        result["bark"] = ok
        # Bark not enabled / not configured is a normal state, not an error. Bark 未开启/未配置是正常状态，不记为错误。
        if not ok and not _is_not_configured(err):
            result["errors"].append(f"Bark：{err}")
    except Exception as exc:  # noqa: BLE001
        result["errors"].append(f"Bark：{exc}")
    return result


def notify_dual(token, chat_id, title, body, group="m-bot", pin=False):
    """通用双通道推送：Telegram + Bark，返回同 notify_boot_success。

    pin=True 时把 Telegram 消息置顶（1:1 私聊实测可用）；置顶失败
    只记进 errors，不影响消息与 Bark 推送本身。
    """
    result = {"telegram": False, "bark": False, "errors": []}
    try:
        ok, err, message_id = send_telegram_message_full(
            token, chat_id, f"{title}\n\n{body}")
        result["telegram"] = ok
        if not ok:
            if not _is_not_configured(err):
                result["errors"].append(f"Telegram：{err}")
        elif pin:
            pinned, pin_err = pin_telegram_message(token, chat_id, message_id)
            if not pinned:
                result["errors"].append(f"置顶失败：{pin_err}")
    except Exception as exc:  # noqa: BLE001
        result["errors"].append(f"Telegram：{exc}")
    try:
        ok, err = send_bark(title, body, group=group)
        result["bark"] = ok
        if not ok and not _is_not_configured(err):
            result["errors"].append(f"Bark：{err}")
    except Exception as exc:  # noqa: BLE001
        result["errors"].append(f"Bark：{exc}")
    return result


def fmt_paid_instance_alert(profile_label, region_label, shape, instances,
                            home_region_code=None, region_code=None):
    """付费实例提醒正文（标题由 notify_dual 加）：实例名 + 形状 +
    公网 IP，提醒会产生费用。

    instances 是 [{name, public_ip}]（与 fmt_boot_success 的入参同形，
    只取名字与 IP 两个字段）。
    """
    account_line = f"账号：{profile_label}"
    if home_region_code:
        account_line += f"（home 区 {home_region_code}）"
    region_line = f"地区：{region_label}"
    if region_code and home_region_code and region_code != home_region_code:
        region_line += f"（{region_code}，跨区）"
    lines = [
        account_line,
        region_line,
        f"形状：{shape}（不在免费层内，会产生费用）",
        "",
    ]
    for inst in instances:
        ip = inst.get("public_ip") or "获取中"
        lines.append(f"• {inst.get('name') or '?'}：{ip}")
    lines.append("")
    lines.append("不需要请尽快停止或释放，避免持续扣费。")
    return "\n".join(lines)
