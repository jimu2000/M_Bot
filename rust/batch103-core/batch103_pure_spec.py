#!/usr/bin/env python3
"""Batch103 pure-logic spec: handlers_client middle3 (VERSION 3.52, zh).

uploadapi / document / text dispatch pure logic. Synthetic profiles and
files only; credentials as presence only, never echoed. Time is an input.
Side effects are represented as calls/pending/keyboard markers.
"""

MAX_UPLOAD = 65536
CONFIRM_TTL = 600
TARGET = "~/oci_config"
EXTENSIONS = (".txt", ".conf", ".ini")


def _s(v):
    return v if isinstance(v, str) else ""


def _list(v):
    return v if isinstance(v, list) else []


def _dict(v):
    return v if isinstance(v, dict) else {}


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _btn(text, data):
    return {"text": text, "callback_data": data}


def _cancel_kb():
    return [[_btn("❌ 取消", "x")]]


def _profile_name(p):
    p = _dict(p)
    return _s(p.get("profile")) or _s(p.get("name")) or "?"


def _field(p, key):
    p = _dict(p)
    if _s(p.get(key)):
        return _s(p.get(key))
    return _s(_dict(p.get("fields")).get(key))


def _skipped_names(skipped):
    names = []
    for item in _list(skipped):
        if isinstance(item, dict):
            names.append(_s(item.get("profile")) or _s(item.get("name"))
                         or _s(item.get("reason")) or "?")
        elif isinstance(item, str) and item:
            names.append(item)
    return names


def uploadapi_command(inp):
    text = ("📤 上传 OCI API 配置\n\n"
            "请发送 txt/conf 文件（也支持直接粘贴文本）。\n"
            "支持 R-Bot 格式与多 profile；每个 profile 需含五键："
            "user、fingerprint、tenancy、region、key_file。\n"
            "可选 [cloudflare] 段。\n"
            f"配置会写入 {TARGET}；key_file 指向 root 私钥路径，"
            "私钥文件请用 scp 自行上传到服务器对应路径。")
    return {"ok": True, "calls": ["clear_pending"], "text": text,
            "keyboard": _cancel_kb(),
            "pending": {"awaiting_uploadapi": True}}


def build_confirm_text(inp):
    profiles = _list(inp.get("profiles"))
    skipped = _skipped_names(inp.get("skipped"))
    cloudflare = inp.get("cloudflare")
    cf_exists = bool(inp.get("cf_exists"))
    lines = []
    if profiles:
        lines.append(f"📋 待写入 {len(profiles)} 个 profile：")
        for i, p in enumerate(profiles, 1):
            p = _dict(p)
            line = f"{i}. {_profile_name(p)}（{_field(p, 'region') or '?'}）"
            renamed = _s(p.get("renamed_from")) or _s(p.get("original_profile"))
            if renamed and renamed != _profile_name(p):
                line += f"（由 {renamed} 改名）"
            user = _field(p, "user")
            if user:
                line += f" user …{user[-4:]}"
            key_file = _field(p, "key_file")
            if key_file:
                line += f" key_file {key_file}"
                original = _s(p.get("original_key_file"))
                if original and original != key_file:
                    line += f"（原 {original}）"
            lines.append(line)
    else:
        lines.append("📋 没有新的 profile。")
    if cloudflare:
        if profiles:
            lines.append("")
        if cf_exists:
            lines.append("☁️ Cloudflare 凭据已存在，不会覆盖。")
        elif profiles:
            lines.append("☁️ 同时保存 Cloudflare 凭据。")
        else:
            lines.append("☁️ 保存 Cloudflare 凭据。")
    if skipped:
        lines.append("⚠️ 跳过：" + "、".join(skipped))
    if profiles:
        lines.append("🔑 profile 私钥请用 scp 上传到 key_file 路径。")
    return {"ok": True, "text": "\n".join(lines), "count": len(profiles)}


def build_result_text(inp):
    results = _list(inp.get("results"))
    target = _s(inp.get("target")) or TARGET
    names = [_profile_name(r) for r in results]
    lines = [f"✅ 已写入 {len(results)} 个 profile 到 {target}："
             + ("、".join(names) if names else "无")]
    ready = [_profile_name(r) for r in results if _dict(r).get("key_ready")]
    not_ready = [_profile_name(r) for r in results
                 if not _dict(r).get("key_ready")]
    if ready:
        lines.append("🔑 私钥已就位：" + "、".join(ready))
    if not_ready:
        lines.append("🔑 请用 scp 上传私钥：" + "、".join(not_ready))
    cf_saved = inp.get("cf_saved")
    if cf_saved is True or cf_saved == "saved":
        lines.append("☁️ Cloudflare 凭据已保存。")
    elif cf_saved == "exists":
        lines.append("☁️ Cloudflare 凭据已存在，未覆盖。")
    added = inp.get("added_vars")
    if isinstance(added, dict):
        added = list(added.keys())
    added = sorted(x for x in _list(added) if isinstance(x, str) and x)
    if added:
        lines.append("🧩 新增环境变量：" + "、".join(added)
                     + "，重启后可切换 profile。")
    return {"ok": True, "text": "\n".join(lines), "count": len(results)}


def _reply(text, keyboard=None, pending=None, calls=None):
    return {"ok": True, "calls": calls or [], "text": text,
            "keyboard": keyboard if keyboard is not None else _cancel_kb(),
            "pending": pending or {}}


def handle_uploadapi_text(inp):
    text = _s(inp.get("text"))
    if len(text) > MAX_UPLOAD:
        return _reply("❌ 内容过长（超过 64K），请拆分后重试。",
                      pending={"awaiting_uploadapi": True})
    parsed = _dict(inp.get("parsed"))
    if parsed.get("error"):
        return _reply(f"❌ 配置解析失败：{_s(parsed.get('error')) or '格式错误'}",
                      pending={"awaiting_uploadapi": True})
    prepared = _dict(inp.get("prepared"))
    if prepared.get("error"):
        return _reply(f"❌ 配置准备失败：{_s(prepared.get('error')) or '格式错误'}",
                      pending={"awaiting_uploadapi": True})
    profiles = _list(prepared.get("profiles") or prepared.get("new")
                     or parsed.get("profiles"))
    skipped = prepared.get("skipped") or parsed.get("skipped") or []
    cloudflare = prepared.get("cloudflare") or parsed.get("cloudflare")
    cf_exists = bool(inp.get("cf_exists"))
    if not profiles and not (cloudflare and not cf_exists):
        msg = "⚠️ 没有可写入的新 profile"
        names = _skipped_names(skipped)
        if names:
            msg += "（跳过：" + "、".join(names) + "，可能重名或已存在）"
        msg += "。"
        return _reply(msg, calls=["pop_awaiting"])
    confirm = build_confirm_text({"profiles": profiles, "skipped": skipped,
                                  "cloudflare": cloudflare,
                                  "cf_exists": cf_exists})["text"]
    pending = {"profiles": profiles, "cloudflare": cloudflare or None,
               "created_at": inp.get("now")}
    return _reply(confirm,
                  keyboard=[[_btn("✅ 确认写入", "ua:confirm")],
                            [_btn("❌ 取消", "x")]],
                  pending={"uploadapi": pending},
                  calls=["store_pending"])


def uploadapi_callback(inp):
    if _s(inp.get("data")) != "ua:confirm":
        return {"ok": True, "handled": False, "calls": [],
                "text": "❌ 参数错误，请重新打开菜单。", "keyboard": _cancel_kb(),
                "pending": {}}
    pending = _dict(inp.get("pending"))
    profiles = _list(pending.get("profiles"))
    cloudflare = pending.get("cloudflare")
    if not pending or (not profiles and not cloudflare):
        return _reply("⌛ 上传确认已过期，请重新上传。",
                      calls=["pop_pending", "pop_awaiting"])
    created = _num(pending.get("created_at"))
    now = _num(inp.get("now"))
    if created is not None and now is not None and now - created > CONFIRM_TTL:
        return _reply("⌛ 确认已过期（超过 10 分钟），请重新上传。",
                      calls=["pop_pending", "pop_awaiting"])
    stage = _s(inp.get("error_stage"))
    err = _s(inp.get("error_text")) or "未知错误"
    calls = []
    if profiles:
        calls.append("commit_profiles")
        if stage in ("value", "os"):
            return _reply(f"❌ 写入失败：{err}", calls=calls,
                          pending={"uploadapi": pending})
    cf_saved = inp.get("cf_saved")
    if cloudflare:
        calls.append("commit_cf")
        if stage == "cf":
            return _reply(f"❌ Cloudflare 凭据保存失败：{err}", calls=calls,
                          pending={"uploadapi": pending})
        if cf_saved is None:
            cf_saved = True
    results = _list(inp.get("commit_results") or inp.get("results"))
    if profiles and not results:
        results = [{"profile": _profile_name(p),
                    "key_ready": bool(_dict(p).get("key_ready"))}
                   for p in profiles]
    added_vars = inp.get("added_vars") or []
    if profiles:
        calls.append("add_compartments")
    result_text = build_result_text(
        {"results": results, "added_vars": added_vars,
         "target": inp.get("target"), "cf_saved": cf_saved})["text"]
    if stage == "compartments":
        result_text += f"\n⚠️ 环境变量写入失败：{err}"
    calls += ["pop_pending", "pop_awaiting"]
    return _reply(result_text, keyboard=[[_btn("⬅️ 返回菜单", "o:menu")]],
                  calls=calls)


def handle_document(inp):
    silent = {"ok": True, "silent": True, "calls": [], "text": "",
              "keyboard": [], "pending": {}}
    if not inp.get("awaiting"):
        return silent
    document = inp.get("document")
    if not isinstance(document, dict):
        return silent
    name = _s(document.get("file_name"))
    if name and not name.lower().endswith(EXTENSIONS):
        return _reply("❌ 只支持 txt/conf/ini 文件，请重新发送。",
                      pending={"awaiting_uploadapi": True})
    size = _num(document.get("file_size"))
    raw = inp.get("raw")
    raw_len = _num(inp.get("raw_len"))
    if raw_len is None and isinstance(raw, str):
        raw_len = len(raw)
    if (size is not None and size > MAX_UPLOAD) or \
            (raw_len is not None and raw_len > MAX_UPLOAD):
        return _reply("❌ 文件过长（超过 64K），请拆分后重试。",
                      pending={"awaiting_uploadapi": True})
    stage = _s(inp.get("error_stage"))
    if stage in ("decode", "download", "other"):
        return _reply("❌ 文件读取失败，请确认是 UTF-8 文本后重试。",
                      pending={"awaiting_uploadapi": True},
                      calls=["download_document"])
    sub = dict(inp)
    sub["text"] = raw if isinstance(raw, str) else _s(inp.get("text"))
    out = handle_uploadapi_text(sub)
    out["calls"] = ["download_document"] + out["calls"]
    return out


def handle_text_input_dispatch(inp):
    state = _dict(inp.get("state"))
    silent = {"ok": True, "silent": True, "dispatch": None, "text": ""}
    if state.get("pending_input"):
        return silent
    if state.get("bind_domain_zone") or state.get("bd_zone"):
        return silent
    text = _s(inp.get("message_text")) or _s(inp.get("text"))
    for flag, name in (("cmd_awaiting", "command"), ("pk_awaiting", "pubkey"),
                       ("px_awaiting", "proxy"), ("ua_awaiting", "uploadapi")):
        if state.get(flag) or state.get(name + "_awaiting"):
            return {"ok": True, "silent": False, "dispatch": name,
                    "text": text}
    return silent


OPS = {
    "uploadapi_command": uploadapi_command,
    "build_confirm_text": build_confirm_text,
    "build_result_text": build_result_text,
    "handle_uploadapi_text": handle_uploadapi_text,
    "uploadapi_callback": uploadapi_callback,
    "handle_document": handle_document,
    "handle_text_input_dispatch": handle_text_input_dispatch,
}
