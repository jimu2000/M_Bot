#!/usr/bin/env python3
"""Reconstructed pure-logic spec: confirm + markup (VERSION 3.42).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
"""
import copy
import re

CONFIRM_TTL_SECONDS = 600
REAUTH_TTL_SECONDS = 600
REAUTH_PENDING_TTL_SECONDS = 600
REAUTH_MAX_ATTEMPTS = 3

NONCE_REQUIRED_ACTIONS = {
    "delgroup", "delpolicy", "rmgroup", "deluser", "delapikey",
    "terminate", "delvol", "delpubip", "delbucket", "batchterminate",
    "delbb", "delbbsel", "delibbsel", "resetadminpw",
}
REAUTH_REQUIRED_ACTIONS = {"delgroup", "delpolicy", "rmgroup"}
UNMIGRATED_CONFIRM_ACTIONS = {
    "start", "stop", "restart", "changeip", "resize", "dd",
    "restorebb", "bootswap", "bootshrink", "deloldestbb", "delipv6",
    "delobj", "delplan", "delmfa", "addadmin", "addiamuser",
    "addlowpriv", "createbotuser", "createapikey", "resetpwd",
    "userdesc", "useremail", "batchstart", "batchstop",
    "batchrestart", "createsender", "openport", "restartsvc",
    "restartbot", "upgrade", "rename",
}

ERR_MISSING = "确认已过期或不存在，请重新打开列表再点一次删除（确认只在发起后 10 分钟内有效，且只能用一次）。"
ERR_TIMEOUT = "确认已超时（超过 10 分钟），请重新打开列表再点一次删除。"
ERR_NO_TARGET = "确认记录缺少目标，请重新打开列表再点一次删除。"
ERR_MISMATCH = "确认目标与发起时不一致（列表可能已变化），已拒绝执行；请重新打开列表再点一次删除。"


def action_classify(action):
    return {
        "nonce_required": action in NONCE_REQUIRED_ACTIONS,
        "reauth_required": action in REAUTH_REQUIRED_ACTIONS,
        "unmigrated": action in UNMIGRATED_CONFIRM_ACTIONS,
    }


def confirm_target_tail(target_id):
    if not target_id:
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", str(target_id))
    if not cleaned:
        return ""
    return cleaned[-8:]


def build_confirm_callback(action, idx, target_id):
    tail = confirm_target_tail(target_id)
    if tail:
        return f"c:{action}:{idx}:{tail}"
    return f"c:{action}:{idx}"


def register_pending(pending, action, idx, target_id, target_name, now):
    new = copy.deepcopy(pending) if isinstance(pending, dict) else {}
    record = {"target_id": target_id, "target_name": target_name,
              "created_at": now}
    new[f"{action}:{idx}"] = record
    return {"pending": new, "record": record}


def validate_pending(pending, action, idx, tail, consume, now):
    new = copy.deepcopy(pending) if isinstance(pending, dict) else {}
    key = f"{action}:{idx}"
    record = new.get(key)
    if not isinstance(record, dict):
        return {"ok": False, "error": ERR_MISSING, "target_id": None,
                "pending": new}
    created = record.get("created_at") or 0
    if now - created > CONFIRM_TTL_SECONDS:
        del new[key]
        return {"ok": False, "error": ERR_TIMEOUT, "target_id": None,
                "pending": new}
    target_id = record.get("target_id")
    if not target_id:
        return {"ok": False, "error": ERR_NO_TARGET, "target_id": None,
                "pending": new}
    if not tail or tail != confirm_target_tail(target_id):
        return {"ok": False, "error": ERR_MISMATCH, "target_id": None,
                "pending": new}
    if consume:
        del new[key]
    return {"ok": True, "error": None, "target_id": target_id,
            "pending": new}


def is_reauth_valid(until, now):
    return now < (until or 0)


def mark_reauth(now):
    return now + REAUTH_TTL_SECONDS


def _normalize_markup(markup):
    if markup is None:
        return None
    if isinstance(markup, dict):
        if not markup.get("inline_keyboard"):
            return None
        return markup
    return markup


def markup_equal(old, new):
    return _normalize_markup(old) == _normalize_markup(new)


def dispatch(op, inp):
    inp = inp or {}
    if op == "action_classify":
        return action_classify(inp.get("action"))
    if op == "confirm_target_tail":
        return confirm_target_tail(inp.get("target_id"))
    if op == "build_confirm_callback":
        return build_confirm_callback(inp.get("action"), inp.get("idx"),
                                      inp.get("target_id"))
    if op == "register_pending":
        return register_pending(inp.get("pending"), inp.get("action"),
                                inp.get("idx"), inp.get("target_id"),
                                inp.get("target_name"), inp.get("now"))
    if op == "validate_pending":
        return validate_pending(inp.get("pending"), inp.get("action"),
                                inp.get("idx"), inp.get("tail"),
                                inp.get("consume"), inp.get("now"))
    if op == "is_reauth_valid":
        return is_reauth_valid(inp.get("until"), inp.get("now"))
    if op == "mark_reauth":
        return mark_reauth(inp.get("now"))
    if op == "markup_equal":
        return markup_equal(inp.get("old"), inp.get("new"))
    raise KeyError(op)
