#!/usr/bin/env python3
"""Batch101 pure-logic spec: handlers_client middle1 (VERSION 3.52, zh).

Synthetic pubkeys/profiles only; credentials as presence only
(pass_phrase / cf_token / cf_key never echoed). Time is an input.
"""
import re

KEY_TYPES = ["ssh-rsa", "ssh-ed25519", "ecdsa-sha2-nistp256",
             "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
             "sk-ssh-ed25519@openssh.com",
             "sk-ecdsa-sha2-nistp256@openssh.com"]
PROXY_SCHEMES = ["http://", "https://", "socks5://"]
REQUIRED_KEYS = ["user", "fingerprint", "tenancy", "region", "key_file"]
ALLOWED_KEYS = REQUIRED_KEYS + ["pass_phrase", "compartment",
                                "compartment_id", "security_token_file"]
PROFILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
KEY_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*[=:]\s*(.*)$")


def _s(v):
    return v if isinstance(v, str) else ""


def _truthy(v):
    return bool(v)


def _int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v == int(v):
        return int(v)
    if isinstance(v, str):
        try:
            return int(v.strip())
        except ValueError:
            return None
    return None


def _btn(text, data):
    return {"text": text, "callback_data": data}


def _entry_key(entry):
    if isinstance(entry, dict):
        return _s(entry.get("key"))
    if isinstance(entry, str):
        return entry
    return ""


def _key_parts(entry):
    parts = _entry_key(entry).split()
    ktype = parts[0] if parts else "?"
    blob = parts[1] if len(parts) > 1 else ""
    comment = " ".join(parts[2:]) if len(parts) > 2 else ""
    return ktype, blob, comment


def _key_label(entry):
    ktype, blob, comment = _key_parts(entry)
    label = f"{ktype} …{blob[-8:]}" if blob else ktype
    if comment:
        label += f"（{comment}）"
    return label


def _keys(inp):
    k = inp.get("keys")
    return list(k) if isinstance(k, list) else []


# --- pubkey -------------------------------------------------------------
def validate_pubkey(inp):
    text = _s(inp.get("text")).strip()
    normalized = " ".join(text.split())
    parts = text.split()
    ktype = parts[0] if parts else None
    err = None
    if not text:
        err = "公钥不能为空。"
    elif "PRIVATE KEY" in text.upper():
        err = "这是私钥，不能发送到这里。"
    elif len(parts) < 2:
        err = "公钥格式不正确，应为「类型 base64 [注释]」。"
    elif ktype not in KEY_TYPES:
        err = f"不支持的公钥类型：{ktype}。"
    else:
        delegate = inp.get("delegate_error")
        if delegate is None and inp.get("error_stage") == "delegate":
            delegate = inp.get("error_text") or True
        if delegate:
            err = delegate if isinstance(delegate, str) else "公钥校验失败"
            if not err.endswith("。"):
                err += "。"
    return {"ok": True, "valid": err is None, "error": err,
            "key_type": ktype, "normalized": normalized}


def load_ssh_keys(inp):
    if inp.get("error"):
        keys = []
    else:
        data = inp.get("data")
        if isinstance(data, list):
            keys = list(data)
        elif isinstance(data, dict) and isinstance(data.get("keys"), list):
            keys = list(data["keys"])
        else:
            keys = []
    return {"ok": True, "keys": keys, "count": len(keys)}


def save_ssh_keys(inp):
    keys = _keys(inp)
    return {"ok": True, "saved": True, "keys": keys, "count": len(keys),
            "calls": ["atomic_write:ssh_keys"]}


def add_ssh_key(inp):
    keys = _keys(inp)
    normalized = " ".join(_s(inp.get("text")).split())
    for entry in keys:
        if " ".join(_entry_key(entry).split()) == normalized and normalized:
            return {"ok": True, "added": False, "duplicate": True,
                    "keys": keys, "count": len(keys), "calls": []}
    now = inp.get("now_iso", inp.get("now"))
    keys = keys + [{"key": normalized, "added_at": now}]
    return {"ok": True, "added": True, "duplicate": False, "keys": keys,
            "count": len(keys), "calls": ["atomic_write:ssh_keys"]}


def remove_ssh_key(inp):
    keys = _keys(inp)
    idx = _int(inp.get("idx"))
    if idx is None or idx < 0 or idx >= len(keys):
        return {"ok": True, "removed": None, "keys": keys,
                "count": len(keys), "calls": []}
    removed = keys[idx]
    keys = keys[:idx] + keys[idx + 1:]
    return {"ok": True, "removed": removed, "keys": keys,
            "count": len(keys), "calls": ["atomic_write:ssh_keys"]}


def fmt_key_line(inp):
    entry = inp.get("entry")
    idx = _int(inp.get("idx")) or 0
    ktype, blob, comment = _key_parts(entry)
    label = _key_label(entry)
    return {"ok": True, "text": f"{idx + 1}. {label}", "label": label,
            "key_type": ktype, "comment": comment}


def _fmt_key_list(keys):
    if not keys:
        return "还没有保存的 SSH 公钥。\n点下方「添加公钥」粘贴一行公钥即可。"
    lines = [f"已保存 {len(keys)} 把 SSH 公钥："]
    for i, e in enumerate(keys):
        lines.append(f"{i + 1}. {_key_label(e)}")
    lines.append("点「添加公钥」新增，点公钥按钮可删除。")
    return "\n".join(lines)


def fmt_key_list(inp):
    keys = _keys(inp)
    return {"ok": True, "text": _fmt_key_list(keys), "count": len(keys)}


def _pubkey_keyboard(keys):
    rows = [[_btn("➕ 添加公钥", "pk:add")]]
    for i, e in enumerate(keys):
        ktype, blob, comment = _key_parts(e)
        tail = comment or (f"…{blob[-8:]}" if blob else "?")
        rows.append([_btn(f"🗑 {ktype} {tail}", f"pk:del:{i}")])
    rows.append([_btn("❌ 取消", "x")])
    return rows


def pubkey_keyboard(inp):
    return {"ok": True, "keyboard": _pubkey_keyboard(_keys(inp))}


def pubkey_command(inp):
    keys = _keys(inp)
    return {"ok": True, "text": _fmt_key_list(keys),
            "keyboard": _pubkey_keyboard(keys), "calls": ["clear_pending"]}


def _resolve(keys, raw):
    idx = _int(raw)
    if idx is None:
        return None, None
    pos = idx + len(keys) if idx < 0 else idx
    if pos < 0 or pos >= len(keys):
        return None, None
    return pos, keys[pos]


def pubkey_callback(inp):
    keys = _keys(inp)
    data = _s(inp.get("data"))
    parts = data.split(":")
    base = {"ok": True, "answer": None, "text": None, "keyboard": None,
            "pending": None, "keys": keys, "calls": []}
    if data == "pk:add":
        base.update(pending={"awaiting_pubkey": True},
                    text="请发送一行 SSH 公钥（例如 ssh-ed25519 AAAA... 注释）。\n⚠️ 不要发送私钥。",
                    keyboard=[[_btn("❌ 取消", "x")]])
        return base
    if len(parts) == 3 and parts[0] == "pk" and parts[1] in ("del", "confirmdel"):
        pos, entry = _resolve(keys, parts[2])
        if entry is None:
            base["answer"] = "列表已过期，请重新打开。"
            return base
        line = f"{pos + 1}. {_key_label(entry)}"
        if parts[1] == "del":
            base.update(text=f"⚠️ 确定删除这把公钥？\n{line}",
                        keyboard=[[_btn("🗑 确定删除", f"pk:confirmdel:{pos}")],
                                  [_btn("❌ 取消", "x")]])
            return base
        removed_in = inp.get("removed", "unset")
        if removed_in is None:
            base.update(text="这把公钥不存在了。",
                        keyboard=_pubkey_keyboard(keys))
            return base
        new_keys = keys[:pos] + keys[pos + 1:]
        base.update(text=f"✅ 已删除公钥：{line}", keys=new_keys,
                    keyboard=_pubkey_keyboard(new_keys),
                    calls=["atomic_write:ssh_keys"])
        return base
    base["answer"] = "参数错误，请重新打开菜单。"
    return base


def handle_pubkey_text(inp):
    valid = inp.get("valid", inp.get("ok_input", True))
    if not valid:
        err = _s(inp.get("error")) or "公钥格式不正确。"
        return {"ok": True, "text": f"❌ {err}\n请重新发送一行公钥。",
                "pending": {"awaiting_pubkey": True}, "calls": []}
    if inp.get("added") is False:
        text = "⚠️ 这把公钥已经保存过了。"
    else:
        text = "✅ 公钥已保存。"
    return {"ok": True, "text": text, "pending": None,
            "calls": ["pop:awaiting_pubkey"]}


# --- proxy --------------------------------------------------------------
def _validate_proxy(url):
    text = _s(url).strip()
    if not text:
        return False, "代理地址不能为空。"
    lower = text.lower()
    for scheme in PROXY_SCHEMES:
        if lower.startswith(scheme):
            rest = text[len(scheme):]
            if rest and not any(c.isspace() for c in text):
                return True, None
            break
    return False, "代理地址格式不正确，应以 http://、https:// 或 socks5:// 开头。"


def validate_proxy(inp):
    valid, err = _validate_proxy(inp.get("url", inp.get("text")))
    return {"ok": True, "valid": valid, "error": err,
            "url": _s(inp.get("url", inp.get("text"))).strip()}


def load_proxy(inp):
    current = None
    if not inp.get("error"):
        data = inp.get("data")
        if isinstance(data, dict):
            v = data.get("proxy_url")
            if isinstance(v, str) and v.strip():
                current = v.strip()
    return {"ok": True, "current": current}


def save_proxy(inp):
    url = _s(inp.get("url")).strip() or None
    calls = []
    if inp.get("parent"):
        calls.append("makedirs:700")
    calls.append("atomic_write:proxy")
    return {"ok": True, "saved": True, "current": url,
            "payload": {"proxy_url": url} if url else {}, "calls": calls}


def _proxy_keyboard(current):
    rows = [[_btn("✏️ 设置代理", "px:set")]]
    if current:
        rows.append([_btn("🗑 清除代理", "px:clear")])
    rows.append([_btn("❌ 取消", "x")])
    return rows


def proxy_keyboard(inp):
    return {"ok": True, "keyboard": _proxy_keyboard(inp.get("current"))}


def oproxy_command(inp):
    current = inp.get("current") or None
    if current:
        text = f"当前 OCI 代理：{current}\n修改后重启机器人/面板生效。"
    else:
        text = "当前未设置 OCI 代理（直连）。\n设置后重启机器人/面板生效。"
    return {"ok": True, "text": text, "keyboard": _proxy_keyboard(current),
            "calls": ["clear_pending"]}


def oproxy_callback(inp):
    data = _s(inp.get("data"))
    current = inp.get("current") or None
    base = {"ok": True, "answer": None, "text": None, "keyboard": None,
            "pending": None, "current": current, "calls": []}
    if data == "px:set":
        base.update(pending={"awaiting_proxy": True},
                    text="请发送代理地址（http://、https:// 或 socks5:// 开头）。",
                    keyboard=[[_btn("❌ 取消", "x")]])
    elif data == "px:clear":
        if not current:
            base["answer"] = "当前没有设置代理，无需清除。"
        else:
            base.update(text=f"⚠️ 确定清除当前代理？\n{current}",
                        keyboard=[[_btn("🗑 确定清除", "px:confirmclear")],
                                  [_btn("❌ 取消", "x")]])
    elif data == "px:confirmclear":
        base.update(text="✅ 已清除代理，重启后生效。", current=None,
                    keyboard=_proxy_keyboard(None),
                    calls=["atomic_write:proxy"])
    else:
        base["answer"] = "参数错误，请重新打开菜单。"
    return base


def handle_proxy_text(inp):
    text = _s(inp.get("text")).strip()
    valid, err = _validate_proxy(text)
    if not valid:
        return {"ok": True, "text": f"❌ {err}\n请重新发送代理地址。",
                "pending": {"awaiting_proxy": True}, "calls": []}
    return {"ok": True, "text": f"✅ 代理已保存：{text}\n重启后生效。",
            "pending": None, "current": text,
            "calls": ["atomic_write:proxy", "pop:awaiting_proxy"]}


# --- OCI config ---------------------------------------------------------
def _extract_block(text):
    lines = text.split("\n")
    start = None
    for i, line in enumerate(lines):
        if line.strip().lower().startswith("oci=begin"):
            start = i
    if start is None:
        return text, False
    for j in range(start + 1, len(lines)):
        if lines[j].strip().lower().startswith("oci=end"):
            return "\n".join(lines[start + 1:j]), True
    return None, True


def extract_oci_block(inp):
    text = _s(inp.get("text"))
    block, found = _extract_block(text)
    return {"ok": True, "text": block, "found": found}


def _parse_ini(block):
    """configparser approximation. Returns (sections, error)."""
    sections = {}
    order = []
    current = None
    last_key = None
    for raw in block.split("\n"):
        line = raw.strip()
        if not line or line.startswith(";") or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]") and len(line) >= 2:
            name = line[1:-1].strip()
            if not name:
                return None, "配置解析失败：空段落名"
            current = name
            last_key = None
            if name not in sections:
                sections[name] = {}
                order.append(name)
            continue
        if raw[:1] in (" ", "\t") and current is not None and last_key:
            sections[current][last_key] += "\n" + line
            continue
        m = KEY_RE.match(line)
        if not m:
            return None, f"配置解析失败：{line}"
        if current is None:
            return None, "配置缺少 [profile] 段落。"
        key = m.group(1).lower()
        sections[current][key] = m.group(2).strip()
        last_key = key
    return (sections, order), None


def parse_oci_config(inp):
    text = _s(inp.get("text"))
    if text.startswith("\ufeff"):
        text = text[1:]
    base = {"ok": True, "valid": False, "error": None, "profile": None,
            "fields": {}, "missing": [], "profiles": [], "extra": [],
            "cloudflare": None}
    if not text.strip():
        base["error"] = "配置内容为空。"
        return base
    block, _found = _extract_block(text)
    if block is None:
        base["error"] = "OCI 配置块未结束（缺少 oci=end）。"
        return base
    parsed, err = _parse_ini(block)
    if err:
        base["error"] = err
        return base
    sections, order = parsed
    if not order:
        base["error"] = "没有找到任何 [profile] 段落。"
        return base
    for name in order:
        if "azure" in name.lower() or any(
                k.startswith("azure") for k in sections[name]):
            base["error"] = "这是 Azure 配置，不是 OCI 配置。"
            return base
    cf = None
    profiles = []
    for name in order:
        if name.lower() == "cloudflare":
            f = sections[name]
            token = _s(f.get("cf_token")).strip()
            key = _s(f.get("cf_key") or f.get("cf_account_key")).strip()
            email = _s(f.get("cf_email")).strip()
            if not token and not (key and email):
                base["error"] = ("Cloudflare 配置不完整：需要 cf_token，"
                                 "或 cf_key + cf_email。")
                return base
            cf = {"cf_token_present": bool(token),
                  "cf_key_present": bool(key),
                  "cf_email_present": bool(email)}
        else:
            profiles.append(name)
    base["cloudflare"] = cf
    base["profiles"] = profiles
    if not profiles:
        base["valid"] = True
        return base
    for name in profiles:
        if not PROFILE_RE.match(name):
            base["error"] = f"profile 名不合法：{name}"
            return base
    first = profiles[0]
    fields = {k: v.strip() for k, v in sections[first].items()}
    for k, v in fields.items():
        if "\n" in v or "\r" in v:
            base["error"] = f"字段 {k} 的值不能包含换行。"
            base["profile"] = first
            return base
    unknown = [k for k in fields if k not in ALLOWED_KEYS]
    if unknown:
        base["error"] = f"未知字段：{', '.join(unknown)}"
        base["profile"] = first
        return base
    key_file = fields.get("key_file", "")
    if key_file and not key_file.lower().endswith(".pem"):
        base["error"] = "key_file 必须是 .pem 文件。"
        base["profile"] = first
        return base
    missing = [k for k in REQUIRED_KEYS if not fields.get(k)]
    out_fields = {}
    for k, v in fields.items():
        out_fields[k] = {"present": bool(v)} if k == "pass_phrase" else v
    base.update(profile=first, fields=out_fields, missing=missing,
                extra=profiles[1:])
    if missing:
        base["error"] = f"profile {first} 缺少字段：{', '.join(missing)}"
        return base
    base["valid"] = True
    return base


def _norm_sections(sections):
    out = {}
    if isinstance(sections, dict):
        for name, fields in sections.items():
            if isinstance(fields, dict):
                out[name] = {k: _s(v).strip() for k, v in fields.items()}
            else:
                out[name] = {}
    return out


def read_oci_sections(inp):
    if not inp.get("path_exists", True) or inp.get("error"):
        return {"ok": True, "sections": {}}
    return {"ok": True, "sections": _norm_sections(inp.get("sections"))}


def existing_oci_identities(inp):
    by_path = inp.get("sections_by_path")
    groups = []
    if isinstance(by_path, dict):
        groups = [by_path[k] for k in by_path]
    elif isinstance(by_path, list):
        for item in by_path:
            if isinstance(item, dict):
                groups.append(item.get("sections", item))
    names, identities, known = [], [], []
    for sections in groups:
        for name, fields in _norm_sections(sections).items():
            if name not in names:
                names.append(name)
            tenancy = _s(fields.get("tenancy")).strip()
            user = _s(fields.get("user")).strip()
            if tenancy and user:
                ident = {"tenancy": tenancy, "user": user}
                if ident not in identities:
                    identities.append(ident)
                if name not in known:
                    known.append(name)
    return {"ok": True, "names": names, "identities": identities,
            "known_names": known,
            "calls": ["read_sections:~/.oci/config",
                      "read_sections:/root/.oci/config",
                      "read_sections:./oci_config"]}


OPS = {
    "validate_pubkey": validate_pubkey,
    "load_ssh_keys": load_ssh_keys,
    "save_ssh_keys": save_ssh_keys,
    "add_ssh_key": add_ssh_key,
    "remove_ssh_key": remove_ssh_key,
    "fmt_key_line": fmt_key_line,
    "fmt_key_list": fmt_key_list,
    "pubkey_keyboard": pubkey_keyboard,
    "pubkey_command": pubkey_command,
    "pubkey_callback": pubkey_callback,
    "handle_pubkey_text": handle_pubkey_text,
    "validate_proxy": validate_proxy,
    "load_proxy": load_proxy,
    "save_proxy": save_proxy,
    "proxy_keyboard": proxy_keyboard,
    "oproxy_command": oproxy_command,
    "oproxy_callback": oproxy_callback,
    "handle_proxy_text": handle_proxy_text,
    "extract_oci_block": extract_oci_block,
    "parse_oci_config": parse_oci_config,
    "read_oci_sections": read_oci_sections,
    "existing_oci_identities": existing_oci_identities,
}


def run(op, inp):
    return OPS[op](inp or {})
