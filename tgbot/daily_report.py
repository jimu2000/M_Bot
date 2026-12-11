#!/usr/bin/env python3
"""每日报告共享状态：机器人菜单 29 与网页本月消费页同一份开关。

旧版开关只存在机器人进程的 bot_data["daily_report"] 里，网页看不到，
机器人重启也会丢。本模块把状态落到 DATA_DIR/daily_report.json
（0600、原子写），字段：
  on / chat_id：开关与 Telegram 通知目标；
  last_sent_at / last_report / last_report_at：最近一次定时发送；
  last_preview / last_preview_at：网页手动生成的预览（不发送）；
  last_error / last_error_at：最近一次生成或发送失败；
  profile / updated_at：报告账号与状态更新时间。

迁移规则：共享文件不存在时，若机器人传入旧 bot_data 状态，把
on/chat_id 原样迁入并落盘；共享文件已存在但没有 updated_at
（视为尚未正式写入）且旧状态开着/有 chat_id 时，也优先迁移旧状态。
正式写过 updated_at 后以共享文件为准，网页关掉后旧 bot_data 不会
把开关“复活”。
"""

import json
import os
from datetime import datetime, timezone

from tgbot import config as bot_config
from tgbot._secure_io import atomic_write_json, ensure_dir_mode

# ================= 配置区（改这里） =================
# Daily report shared-state file (under DATA_DIR). 每日报告共享状态文件。
DAILY_REPORT_FILE = "daily_report.json"
# Daily report send time shown in the panel. The actual JobQueue
# schedule lives in tgbot/bot.py (DAILY_REPORT_TIME, bot machine
# local timezone). 面板展示的发送时间；实际调度在 tgbot/bot.py
# 的 DAILY_REPORT_TIME（机器人所在机器本地时区）。
DAILY_REPORT_TIME_TEXT = "08:00"
# Stored report/preview text cap. 保存的报告/预览文本上限。
DAILY_REPORT_TEXT_LIMIT = 8000
# =====================================================


def _state_path(path=None):
    return path or os.path.join(bot_config.DATA_DIR, DAILY_REPORT_FILE)


def _now_iso(now=None):
    if isinstance(now, datetime):
        value = now
    else:
        value = datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _clean_chat_id(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number or None


def _clean_text(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text[:DAILY_REPORT_TEXT_LIMIT] if text else None


def default_daily_report():
    """每日报告默认状态：关、无 chat_id、无历史报告。"""
    return {
        "on": False,
        "chat_id": None,
        "profile": None,
        "updated_at": None,
        "last_sent_at": None,
        "last_report": None,
        "last_report_at": None,
        "last_preview": None,
        "last_preview_at": None,
        "last_error": None,
        "last_error_at": None,
    }


def normalize_daily_report(raw):
    """把任意原始状态归一化为完整每日报告状态。"""
    state = default_daily_report()
    if not isinstance(raw, dict):
        return state
    state["on"] = bool(raw.get("on"))
    state["chat_id"] = _clean_chat_id(raw.get("chat_id"))
    profile = raw.get("profile")
    state["profile"] = profile if isinstance(profile, str) and profile else None
    for key in ("updated_at", "last_sent_at", "last_report_at",
                "last_preview_at", "last_error_at"):
        value = raw.get(key)
        state[key] = value if isinstance(value, str) and value else None
    for key in ("last_report", "last_preview", "last_error"):
        state[key] = _clean_text(raw.get(key))
    return state


def _read_raw(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_daily_report_state(state, path=None):
    """保存每日报告状态（归一化后原子写盘，0600）。"""
    data = normalize_daily_report(state)
    target = _state_path(path)
    parent = os.path.dirname(target)
    if parent:
        ensure_dir_mode(parent)
    atomic_write_json(target, data, mode=0o600)
    return data


def load_daily_report_state(path=None, legacy_state=None):
    """读共享状态；必要时迁移机器人旧 bot_data 状态。

    legacy_state 是旧 bot_data["daily_report"]。共享文件不存在时，
    旧状态只要开着或有 chat_id 就迁入落盘。共享文件存在但没有
    updated_at、且旧状态有开关/chat_id 时也迁移；正式写过
    updated_at 后不再让旧 bot_data 覆盖网页/机器人新状态。
    """
    target = _state_path(path)
    raw = _read_raw(target)
    legacy = normalize_daily_report(legacy_state)
    legacy_meaningful = bool(legacy["on"] or legacy["chat_id"])
    if raw is None:
        if legacy_meaningful:
            legacy["updated_at"] = _now_iso()
            return save_daily_report_state(legacy, target)
        return default_daily_report()
    state = normalize_daily_report(raw)
    if legacy_meaningful and not state.get("updated_at"):
        migrated = dict(state)
        migrated["on"] = legacy["on"]
        migrated["chat_id"] = legacy["chat_id"] or state["chat_id"]
        migrated["updated_at"] = _now_iso()
        return save_daily_report_state(migrated, target)
    return state


def update_daily_report(fields, path=None, legacy_state=None):
    """更新开关/chat_id/profile，保留报告历史，返回新状态。"""
    state = load_daily_report_state(path, legacy_state=legacy_state)
    if "on" in fields and fields["on"] is not None:
        state["on"] = bool(fields["on"])
    if "chat_id" in fields and fields["chat_id"] is not None:
        state["chat_id"] = _clean_chat_id(fields["chat_id"])
    if "profile" in fields and fields["profile"]:
        state["profile"] = str(fields["profile"])
    state["updated_at"] = _now_iso()
    return save_daily_report_state(state, path)


def record_daily_report_sent(text, profile=None, path=None, now=None,
                             legacy_state=None):
    """记录一次定时报告已发送，网页预览随之更新。"""
    state = load_daily_report_state(path, legacy_state=legacy_state)
    at = _now_iso(now)
    state["last_sent_at"] = at
    state["last_report"] = _clean_text(text)
    state["last_report_at"] = at
    state["last_error"] = None
    state["last_error_at"] = None
    if profile:
        state["profile"] = str(profile)
    state["updated_at"] = at
    return save_daily_report_state(state, path)


def record_daily_report_preview(text, profile=None, path=None, now=None,
                                legacy_state=None):
    """记录网页手动生成的预览（不发送、不改开关）。"""
    state = load_daily_report_state(path, legacy_state=legacy_state)
    at = _now_iso(now)
    state["last_preview"] = _clean_text(text)
    state["last_preview_at"] = at
    if profile:
        state["profile"] = str(profile)
    state["updated_at"] = at
    return save_daily_report_state(state, path)


def record_daily_report_error(error, path=None, now=None,
                              legacy_state=None):
    """记录最近一次每日报告生成/发送失败。"""
    state = load_daily_report_state(path, legacy_state=legacy_state)
    at = _now_iso(now)
    state["last_error"] = _clean_text(str(error))
    state["last_error_at"] = at
    state["updated_at"] = at
    return save_daily_report_state(state, path)


def public_daily_report(state=None, path=None, legacy_state=None):
    """面板展示形状：不回显 chat_id，只报是否已记录通知目标。"""
    if state is None:
        state = load_daily_report_state(path, legacy_state=legacy_state)
    else:
        state = normalize_daily_report(state)
    preview = state.get("last_report") or state.get("last_preview")
    preview_at = (state.get("last_report_at")
                  or state.get("last_preview_at"))
    return {
        "on": state["on"],
        "send_time": DAILY_REPORT_TIME_TEXT,
        "schedule_time": DAILY_REPORT_TIME_TEXT,
        "timezone": "bot_local",
        "has_chat_id": bool(state.get("chat_id")),
        "profile": state.get("profile"),
        "updated_at": state.get("updated_at"),
        "last_sent_at": state.get("last_sent_at"),
        "last_report": state.get("last_report"),
        "last_report_at": state.get("last_report_at"),
        "last_preview": state.get("last_preview"),
        "last_preview_at": state.get("last_preview_at"),
        "preview": preview,
        "preview_at": preview_at,
        "last_error": state.get("last_error"),
        "last_error_at": state.get("last_error_at"),
    }


def build_daily_report_text(summary, usage_items, label,
                            fmt_quota_summary, fmt_usage_total,
                            lang="zh"):
    """拼每日报告全文（机器人发送与网页预览共用同一格式）。"""
    return ("📰 每日报告\n\n"
            + fmt_quota_summary(summary, label, lang=lang)
            + "\n\n" + fmt_usage_total(usage_items, lang=lang))
