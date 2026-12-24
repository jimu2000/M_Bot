#!/usr/bin/env python3
"""新建实例看门狗自动安装编排 + 状态持久化 + 巡检判定。

建机成功（网页/机器人、跨区同样）后后台自动安装并开启流量看门狗
（含安全守护与防篡改双触发，见 tgbot.watchdog.install_watchdog）；
SSH 未就绪时重试，失败把真实原因持久化并 TG+Bark 通知，详情/卡片/
机器人三处读同一份状态。主机密钥走守护路径自动确认（未知自动记录，
变更阻断报警，绝不自动放行）。
"""

import fcntl
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

from tgbot._secure_io import atomic_write_json
from tgbot.watchdog import guard_status_label

logger = logging.getLogger(__name__)
_LOCK = threading.Lock()
_IN_FLIGHT = set()
# 新机 SSH 就绪通常 1-3 分钟；重试 12 次、间隔 30 秒覆盖慢启动与
# DD 后初始化尾巴。测试可传 attempts/interval 缩短。
AUTO_INSTALL_ATTEMPTS = 12
AUTO_INSTALL_INTERVAL_SECONDS = 30


def status_file_path():
    """自动安装状态文件（web/bot 共享数据目录，0600）。"""
    override = os.environ.get("MBOT_WATCHDOG_STATUS_FILE")
    if override:
        return os.path.expanduser(override)
    data_dir = os.environ.get("MBOT_WEB_DATA_DIR")
    if not data_dir:
        try:
            from web import config as web_config
            data_dir = str(web_config.DATA_DIR)
        except Exception:  # noqa: BLE001 - web 不可用时回退默认路径
            data_dir = "~/workspace/rbot-clone/web/data"
    return os.path.join(os.path.expanduser(data_dir),
                        "watchdog_auto_status.json")


def _load_all(path=None):
    try:
        with open(path or status_file_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _key(instance_id=None, public_ip=None):
    return instance_id or (f"ip:{public_ip}" if public_ip else None)


def record_status(state, instance_id=None, public_ip=None, name=None,
                  region=None, error=None, action=None, path=None):
    """持久化一台实例的自动安装状态（installing/enabled/failed/disabled）。"""
    key = _key(instance_id, public_ip)
    if not key:
        return None
    target = path or status_file_path()
    os.makedirs(os.path.dirname(target) or ".", mode=0o700, exist_ok=True)
    with _LOCK:
        with open(target + ".lock", "a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                records = _load_all(target)
                record = dict(records.get(key) or {})
                record.update({
                    "instance_id": instance_id or record.get("instance_id"),
                    "public_ip": public_ip or record.get("public_ip"),
                    "name": name or record.get("name"),
                    "region": region or record.get("region"),
                    "state": state,
                    "error": error,
                    "action": action,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                })
                records[key] = record
                atomic_write_json(target, records)
                return record
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)


def get_status(instance_id=None, public_ip=None, path=None):
    """按实例 OCID 或公网 IP 查自动安装记录；没有返回 None。"""
    records = _load_all(path)
    for key in (_key(instance_id), _key(None, public_ip)):
        if key and isinstance(records.get(key), dict):
            return records[key]
    if public_ip:
        for record in records.values():
            if isinstance(record, dict) \
                    and record.get("public_ip") == public_ip:
                return record
    return None


def status_labels(record, probe=None):
    """卡片/详情用双语状态：合并自动安装记录与实时探针。"""
    state = (record or {}).get("state")
    error = (record or {}).get("error")
    if probe is not None:
        return {
            "state": ("enabled" if probe.get("enabled") else state),
            "label_zh": guard_status_label(probe, "zh", state, error),
            "label_en": guard_status_label(probe, "en", state, error),
            "error": error,
        }
    if state == "enabled":
        return {"state": state, "error": None,
                "label_zh": "看门狗：已开启", "label_en": "Watchdog: enabled"}
    if state == "disabled":
        return {"state": state, "error": None,
                "label_zh": "看门狗：已关闭（用户主动关闭）",
                "label_en": "Watchdog: disabled by user"}
    if state in ("installing", "failed"):
        return {"state": state, "error": error,
                "label_zh": guard_status_label(None, "zh", state, error),
                "label_en": guard_status_label(None, "en", state, error)}
    # 无自动安装记录（存量机器）：明确原因，不误报成看门狗不存在；
    # 打开详情会实时 SSH 探测并回写记录（见 web watchdog_status）。
    return {"state": None, "error": None,
            "label_zh": "看门狗：未检测（无自动安装记录，打开详情实时探测）",
            "label_en": "Watchdog: not checked (no auto-install record; open details to probe)"}


# 巡检/自动安装失败报警冷却：同一机器同原因 1 小时内只报一次。
NOTIFY_COOLDOWN_SECONDS = 3600


def should_notify_failure(record, error, now_ts=None):
    """同签名失败 1 小时内已报过则 False（防每小时刷屏）。"""
    if not record:
        return True
    if record.get("notify_signature") != (error or ""):
        return True
    last = record.get("last_notified_at")
    if not last:
        return True
    try:
        last_ts = datetime.fromisoformat(last).timestamp()
    except (ValueError, TypeError):
        return True
    now_ts = time.time() if now_ts is None else now_ts
    return now_ts - last_ts >= NOTIFY_COOLDOWN_SECONDS


def mark_failure_notified(instance_id=None, public_ip=None, error=None,
                          path=None):
    """记下本次失败报警签名与时间（冷却判定用），保留原状态字段。"""
    key = _key(instance_id, public_ip)
    if not key:
        return None
    target = path or status_file_path()
    os.makedirs(os.path.dirname(target) or ".", mode=0o700, exist_ok=True)
    with _LOCK:
        with open(target + ".lock", "a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                records = _load_all(target)
                record = dict(records.get(key) or {})
                record.update({
                    "instance_id": instance_id or record.get("instance_id"),
                    "public_ip": public_ip or record.get("public_ip"),
                    "notify_signature": error or "",
                    "last_notified_at":
                        datetime.now(timezone.utc).isoformat(),
                })
                records[key] = record
                atomic_write_json(target, records)
                return record
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)


def evaluate_probe(status):
    """巡检判定：返回问题列表（中文），健康/用户主动关闭返回 []。"""
    if not status or status.get("disabled"):
        return []
    issues = []
    if not status.get("installed"):
        issues.append("流量看门狗未安装")
    if status.get("tampered"):
        issues.append("守卫脚本哈希与基线不一致（疑似被篡改）")
    elif status.get("installed") and not status.get("integrity_ok"):
        issues.append("守卫脚本完整性基线缺失")
    if status.get("installed") and not status.get("cron"):
        issues.append("流量看门狗 cron 条目缺失")
    if not status.get("security_installed"):
        issues.append("安全守护未安装")
    elif not status.get("security_cron"):
        issues.append("安全守护 cron 条目缺失")
    if status.get("systemd_available"):
        if status.get("installed") and not status.get("timer"):
            issues.append("流量看门狗 systemd timer 未启用")
        if status.get("security_installed") \
                and not status.get("security_timer"):
            issues.append("安全守护 systemd timer 未启用")
    if not status.get("selfheal_installed"):
        issues.append("防篡改自愈脚本未安装")
    if status.get("network_conflict"):
        issues.append(
            "网络配置冲突（inet dhcp + inet6 static，DHCP 租约到期"
            "会失联）：可在实例详情一键改 inet6 auto")
    return issues


def _default_install(host):
    from tgbot.bark import load_bark_config
    from tgbot.handlers_client import put_remote_file, run_remote_command
    from tgbot.monitoring import guard_ensure_vnstat_command
    from tgbot.watchdog import install_watchdog
    return install_watchdog(host, load_bark_config(), run_remote_command,
                            put_remote_file, guard_ensure_vnstat_command())


def _default_notify(title, body, token=None, chat_id=None):
    from tgbot import config as bot_config
    from tgbot.bark import load_bark_config
    from tgbot.notify import notify_dual
    return notify_dual(token or bot_config.TELEGRAM_BOT_TOKEN,
                       chat_id or load_bark_config().get("chat_id"),
                       title, body, group="watchdog-auto")


def run_auto_install(instance_id=None, public_ip=None, name=None,
                     region=None, token=None, chat_id=None,
                     attempts=AUTO_INSTALL_ATTEMPTS,
                     interval=AUTO_INSTALL_INTERVAL_SECONDS,
                     install_fn=None, host_fn=None, notify_fn=None,
                     sleep_fn=time.sleep, status_path=None):
    """同步执行自动安装（重试 SSH 就绪）；返回最终记录。"""
    from tgbot.cpu_model import host_for_ip
    from tgbot.handlers_client import HostKeyPendingError
    from tgbot.watchdog import WatchdogError

    record_status("installing", instance_id, public_ip, name, region,
                  path=status_path)
    try:
        host = (host_fn or host_for_ip)(public_ip, instance_id)
    except TypeError:
        host = (host_fn or host_for_ip)(public_ip)
    last_error = None
    if host is None:
        last_error = "未配置守护 SSH 密钥或无公网 IP"
        attempts = 1
    for attempt in range(max(1, attempts)):
        try:
            if host is None:
                raise WatchdogError(last_error)
            result = (install_fn or _default_install)(host)
        except HostKeyPendingError as exc:
            # 密钥变更：绝不重试放行，立即失败报警。
            last_error = f"主机密钥已变更，已阻断：{exc}"
            break
        except WatchdogError as exc:
            last_error = str(exc)
            if "还没配 Bark" in last_error or host is None:
                break
        except Exception as exc:  # noqa: BLE001 - SSH 未就绪等重试
            last_error = str(exc)
        else:
            record = record_status(
                "enabled", instance_id, public_ip, name, region,
                action=result.get("action"), path=status_path)
            logger.info("看门狗自动安装成功：%s（%s，%s）",
                        name or instance_id, public_ip,
                        result.get("action"))
            return record
        if attempt + 1 < attempts:
            sleep_fn(interval)
    record = record_status("failed", instance_id, public_ip, name, region,
                           error=last_error, path=status_path)
    logger.warning("看门狗自动安装失败：%s（%s）：%s",
                   name or instance_id, public_ip, last_error)
    if not should_notify_failure(
            get_status(instance_id, public_ip, path=status_path),
            last_error):
        logger.info("看门狗自动安装失败报警冷却中（同原因 1 小时内"
                    "已报），跳过通知：%s", name or instance_id)
        return record
    mark_failure_notified(instance_id, public_ip, last_error,
                          path=status_path)
    try:
        (notify_fn or _default_notify)(
            "⚠️ 看门狗自动安装失败",
            f"实例 {name or '?'}（{public_ip or '?'}"
            f"{'，' + region if region else ''}）流量看门狗自动安装失败："
            f"{last_error}\n可在实例详情点“开启看门狗”一键重装。",
            token=token, chat_id=chat_id)
    except Exception as exc:  # noqa: BLE001 - 通知失败不掩盖安装失败
        logger.warning("看门狗自动安装失败通知发送失败：%s", exc)
    return record


def schedule_auto_install(instance_id=None, public_ip=None, name=None,
                          region=None, token=None, chat_id=None, **kwargs):
    """后台线程自动安装；同实例已在途时去重。返回是否已起线程。"""
    force = kwargs.pop("force", False)
    key = _key(instance_id, public_ip)
    if not force:
        existing = get_status(instance_id, public_ip,
                              path=kwargs.get("status_path"))
        if existing and existing.get("state") == "enabled" \
                and existing.get("public_ip") == public_ip:
            return False
    if not key or not public_ip:
        if key:
            record_status("failed", instance_id, public_ip, name, region,
                          error="无公网 IP，无法自动安装看门狗",
                          path=kwargs.get("status_path"))
        return False
    with _LOCK:
        if key in _IN_FLIGHT:
            return False
        _IN_FLIGHT.add(key)
    record_status("installing", instance_id, public_ip, name, region,
                  path=kwargs.get("status_path"))

    def _run():
        try:
            run_auto_install(instance_id, public_ip, name, region,
                             token=token, chat_id=chat_id, **kwargs)
        finally:
            with _LOCK:
                _IN_FLIGHT.discard(key)

    threading.Thread(target=_run, daemon=True,
                     name=f"watchdog-auto-{key[:24]}").start()
    return True
