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
_UNSET = object()  # CAS 参数哨兵：区分未传与传 None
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
    target = path or status_file_path()
    try:
        with open(target, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        # 损坏/不可读不静默冒充无记录：打日志，展示侧可用
        # status_file_error() 区分（文件不存在才真无记录）。
        logger.warning("看门狗状态文件损坏/不可读，按无记录处理：%s（%s）",
                       target, exc)
        return {}
    if not isinstance(data, dict):
        logger.warning("看门狗状态文件格式异常（非对象），按无记录处理：%s",
                       target)
        return {}
    return data


def status_file_error(path=None):
    """状态文件损坏原因；正常或不存在返回 None。

    供展示/巡检区分「真无记录」与「文件损坏全机无记录」。
    """
    target = path or status_file_path()
    try:
        with open(target, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        return str(exc)
    return None if isinstance(data, dict) else "状态文件格式异常（非对象）"


def _load_all_for_write(target):
    """写前加载（调用方已持文件锁）：文件损坏先备份再重建。

    原实现损坏时 _load_all 返回 {}，下一次写入会把全部记录
    静默覆盖丢失；现在损坏文件改名 .corrupt-<时间> 保留现场。
    """
    error = status_file_error(target)
    if error is None:
        return _load_all(target)
    backup = "{}.corrupt-{:%Y%m%d%H%M%S}".format(
        target, datetime.now(timezone.utc))
    try:
        os.replace(target, backup)
        logger.warning("看门狗状态文件损坏（%s），已备份到 %s 后重建",
                       error, backup)
    except OSError:
        logger.warning("看门狗状态文件损坏（%s）且备份失败：%s",
                       error, target, exc_info=True)
    return {}


def _key(instance_id=None, public_ip=None):
    return instance_id or (f"ip:{public_ip}" if public_ip else None)


def record_status(state, instance_id=None, public_ip=None, name=None,
                  region=None, error=None, action=None, path=None,
                  expected_updated_at=_UNSET, probe_writeback=False):
    """持久化一台实例的自动安装状态。

    state 取值：installing/enabled/failed/disabled（自动安装/开关）+
    not_installed/tampered/tripped/limited（详情实时探测回写）。
    成功写入新状态即清掉 last_probe_error（本次已探到/已操作）。

    详情探测回写传 probe_writeback=True +
    expected_updated_at=探测开始时记录的 updated_at（无记录传 None）：
    锁内重读比对，探测期间状态已被更新（用户开关/自动安装完成）
    则跳过回写返回 None，不回滚新状态；installing 期间不回写
    （等安装线程写终态）；state/error 无变化且无失败标记时
    不写文件、返回现记录（打开详情不再每次落盘）。
    """
    key = _key(instance_id, public_ip)
    if not key:
        return None
    target = path or status_file_path()
    os.makedirs(os.path.dirname(target) or ".", mode=0o700, exist_ok=True)
    with _LOCK:
        with open(target + ".lock", "a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                records = _load_all_for_write(target)
                found_key, current = _find_record(records, instance_id,
                                                  public_ip)
                if probe_writeback and current \
                        and current.get("state") == "installing":
                    return None
                if expected_updated_at is not _UNSET and \
                        (current or {}).get("updated_at") \
                        != expected_updated_at:
                    return None
                if probe_writeback and current \
                        and current.get("state") == state \
                        and current.get("error") == error \
                        and not current.get("last_probe_error"):
                    return current
                record = dict(current or {})
                record.update({
                    "instance_id": instance_id or record.get("instance_id"),
                    "public_ip": public_ip or record.get("public_ip"),
                    "name": name or record.get("name"),
                    "region": region or record.get("region"),
                    "state": state,
                    "error": error,
                    "action": action,
                    "last_probe_error": None,
                    "last_probe_at": None,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                })
                records[found_key or key] = record
                atomic_write_json(target, records)
                return record
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)


def _record_matches(record, instance_id):
    """IP 兜底防复用：记录属于别的实例时不算命中（新机拿到旧 IP）。"""
    owner = record.get("instance_id")
    return not instance_id or not owner or owner == instance_id


def _find_record(records, instance_id=None, public_ip=None):
    """在已加载 records 里找记录，返回 (key, record) 或 (None, None)。"""
    for key in (_key(instance_id), _key(None, public_ip)):
        record = records.get(key) if key else None
        if isinstance(record, dict) and _record_matches(record, instance_id):
            return key, record
    if public_ip:
        for key, record in records.items():
            if isinstance(record, dict) \
                    and record.get("public_ip") == public_ip \
                    and _record_matches(record, instance_id):
                return key, record
    return None, None


def get_status(instance_id=None, public_ip=None, path=None):
    """按实例 OCID 或公网 IP 查自动安装记录；没有返回 None。"""
    _found_key, record = _find_record(_load_all(path), instance_id,
                                      public_ip)
    return record


def probe_output_valid(code, out):
    """探针输出是否可信：退出码 0 且含 SCRIPT= 关键键。

    空/截断/垃圾输出（SSH 成功但命令在目标机部分失败）不可信，
    调用方应按探测失败处理、不得回写覆盖已有记录。
    """
    if code != 0 or not out:
        return False
    return any(line.strip().startswith("SCRIPT=")
               for line in out.splitlines())


def probe_record_state(status):
    """探针结果 → 回写记录 state（不压扁成 enabled/disabled/failed）。

    优先级与 guard_status_label 一致：篡改 > 未安装 > 熔断 > 限速 >
    用户关闭 > 已开启 > 已安装未开启（failed）。
    tampered/tripped/limited 不得写 enabled，避免卡片掩盖异常。
    """
    status = status or {}
    if status.get("tampered"):
        return "tampered"
    if not status.get("installed"):
        return "not_installed"
    if status.get("tripped"):
        return "tripped"
    if status.get("limited"):
        return "limited"
    if status.get("disabled"):
        return "disabled"
    if status.get("enabled"):
        return "enabled"
    return "failed"


def probe_record_error(state):
    """探针回写 state 对应的 error 文案（正常态为 None）。"""
    return {
        "tampered": "实时探测：脚本被篡改（哈希不一致）",
        "tripped": "实时探测：已熔断断网",
        "limited": "实时探测：限速中",
        "failed": "实时探测：已安装，未开启",
    }.get(state)


def record_probe_failure(instance_id=None, public_ip=None, error=None,
                         path=None):
    """探测失败回写 last_probe_error/at，不动 state/error/updated_at。

    卡片据此加「最近探测失败」后缀，与详情一致；无记录时不建
    空记录（避免冒充有自动安装记录），返回 None。
    """
    key = _key(instance_id, public_ip)
    if not key:
        return None
    target = path or status_file_path()
    os.makedirs(os.path.dirname(target) or ".", mode=0o700, exist_ok=True)
    with _LOCK:
        with open(target + ".lock", "a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                records = _load_all_for_write(target)
                record = records.get(key)
                if not isinstance(record, dict) or not record.get("state"):
                    record = get_status(instance_id, public_ip, path=target)
                    if not record or not record.get("state"):
                        return None
                    key = _key(record.get("instance_id"),
                               record.get("public_ip"))
                    if key not in records:
                        return None
                record = dict(records[key])
                record["last_probe_error"] = str(error) if error else ""
                record["last_probe_at"] = \
                    datetime.now(timezone.utc).isoformat()
                records[key] = record
                atomic_write_json(target, records)
                return record
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)


_PROBE_STATE_LABELS = {
    "not_installed": ("看门狗：未安装", "Watchdog: not installed"),
    "tampered": ("看门狗：脚本被篡改（哈希不一致），请一键重装",
                 "Watchdog: script tampered (hash mismatch), "
                 "reinstall advised"),
    "tripped": ("看门狗：已熔断断网！",
                "Watchdog: circuit breaker tripped!"),
    "limited": ("看门狗：限速中", "Watchdog: rate-limiting"),
}


def _probe_failure_suffix(record):
    """卡片标签的最近探测失败后缀（zh, en）；无失败记录为空串。"""
    if not (record or {}).get("last_probe_error"):
        return "", ""
    date = str(record.get("last_probe_at") or "")[:10]
    if date:
        return (f"（最近探测失败：{date}）",
                f" (last probe failed: {date})")
    return "（最近探测失败）", " (last probe failed)"


def status_labels(record, probe=None):
    """卡片/详情用双语状态：合并自动安装记录与实时探针。"""
    state = (record or {}).get("state")
    error = (record or {}).get("error")
    if probe is not None:
        # 详情：state/error 按探针结果算（与回写记录一致），
        # 不再用回写前的旧 record，避免详情与卡片不一致。
        probe_state = probe_record_state(probe)
        return {
            "state": probe_state,
            "label_zh": guard_status_label(probe, "zh", state, error),
            "label_en": guard_status_label(probe, "en", state, error),
            "error": probe_record_error(probe_state),
        }
    suffix_zh, suffix_en = _probe_failure_suffix(record)
    if state == "enabled":
        return {"state": state, "error": None,
                "label_zh": "看门狗：已开启" + suffix_zh,
                "label_en": "Watchdog: enabled" + suffix_en}
    if state == "disabled":
        return {"state": state, "error": None,
                "label_zh": "看门狗：已关闭（用户主动关闭）" + suffix_zh,
                "label_en": "Watchdog: disabled by user" + suffix_en}
    if state in _PROBE_STATE_LABELS:
        label_zh, label_en = _PROBE_STATE_LABELS[state]
        return {"state": state, "error": error,
                "label_zh": label_zh + suffix_zh,
                "label_en": label_en + suffix_en}
    if state in ("installing", "failed"):
        return {"state": state, "error": error,
                "label_zh": guard_status_label(None, "zh", state, error)
                + suffix_zh,
                "label_en": guard_status_label(None, "en", state, error)
                + suffix_en}
    if record:
        # 有记录但 state 为空/未知（notify-only、旧版/损坏记录）：
        # 不冒充无自动安装记录，未知 state 原样透出。
        if state:
            return {"state": state, "error": error,
                    "label_zh": f"看门狗：未知状态（{state}，打开详情实时探测）"
                    + suffix_zh,
                    "label_en": f"Watchdog: unknown state ({state}; "
                    "open details to probe)" + suffix_en}
        return {"state": None, "error": error,
                "label_zh": "看门狗：未知状态（有记录但无状态，打开详情实时探测）"
                + suffix_zh,
                "label_en": "Watchdog: unknown state (record without "
                "state; open details to probe)" + suffix_en}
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
                records = _load_all_for_write(target)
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
