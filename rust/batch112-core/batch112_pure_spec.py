#!/usr/bin/env python3
"""Batch112 pure spec: mbot_config (VERSION 3.56, zh).

Shadow-pool mirror only. No network/file/env/system-time access; file
contents, existence and errors are inputs, side effects are calls/logs
markers. Synthetic config only; credential values are fake/presence only.
"""
import copy

ENV_VAR = "MBOT_CONFIG"
ENV_ALIAS = "RBOT_CONFIG"
CONFIG_NAME = "M_bot_config.conf"
BLOCKS = ["oci", "bark", "azure", "ssh", "solusvm"]
RESERVED_BLOCKS = ["azure", "ssh", "solusvm"]
INI_ORDER = ["user", "fingerprint", "tenancy", "region", "key_file"]
ALLOWED_KEYS = INI_ORDER + ["pass_phrase", "security_token_file"]
TXT_KEYS = ALLOWED_KEYS[:]
CF_MAP = {"cf_email": "email", "cf_key": "key"}
SEPARATOR = "=" * 44
COMMENTS = {
    "header": ["# M.Bot 配置文件 / M.Bot configuration",
               "# 由面板或机器人维护，请勿手工删除区块标记。",
               "# Maintained by the panel/bot; keep the block markers."],
    "oci": ["# ---- OCI 账号 / OCI profiles ----",
            "# 每个 [profile] 一组 user/fingerprint/tenancy/region/key_file。"],
    "cloudflare": ["# ---- Cloudflare ----",
                   "# cf_email 与 cf_key 配套使用；token 不写在此处。"],
    "bark": ["# ---- Bark 通知 / Bark notifications ----"],
    "userinfo": ["# ---- 用户信息 / user info ----"],
    "local": ["# ---- 本机模型 / local model ----"],
    "azure": ["# ---- Azure（预留）/ Azure (reserved) ----"],
    "ssh": ["# ---- SSH（预留）/ SSH (reserved) ----"],
    "solusvm": ["# ---- SolusVM（预留）/ SolusVM (reserved) ----"],
    "examples": ["# 示例 / examples:", "# [DEFAULT]",
                 "# user=ocid1.user.oc1..example",
                 "# key_file=/root/.oci/example.pem"],
}


def truthy(v):
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v != 0
    if isinstance(v, (str, list, dict)):
        return len(v) > 0
    return bool(v)


def ss(v):
    if v is None:
        return ""
    if v is True:
        return "True"
    if v is False:
        return "False"
    if isinstance(v, float) and v.is_integer() and abs(v) < 9e15:
        return str(int(v))
    if isinstance(v, (dict, list)):
        import json
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def lst(v):
    return v if isinstance(v, list) else []


def dct(v):
    return v if isinstance(v, dict) else {}


def estage(inp):
    return ss(inp.get("error_stage"))


def pick(inp, *keys):
    for k in keys:
        if k in inp:
            return inp[k]
    return None


def expand_home(path, home):
    p = ss(path).strip()
    h = ss(home).strip().rstrip("/")
    if p == "~":
        return h or p
    if p.startswith("~/"):
        return (h + p[1:]) if h else p
    return p


def join_path(base, name):
    b = ss(base).strip().rstrip("/")
    return name if not b else b + "/" + name


def parent_of(path):
    p = ss(path).rstrip("/")
    i = p.rfind("/")
    if i < 0:
        return "."
    return p[:i] or "/"


def exists_of(inp, path):
    ex = pick(inp, "exists", "existing")
    if isinstance(ex, dict):
        return truthy(ex.get(path))
    if isinstance(ex, list):
        return path in [ss(x) for x in ex]
    return truthy(ex)


def lines_of(inp, *keys):
    v = pick(inp, *keys)
    if isinstance(v, str):
        return v.splitlines()
    return [ss(x) for x in lst(v)]


def empty_cfg():
    return {"oci": {"profiles": {}}, "cloudflare": {}, "bark": {},
            "azure": {"profiles": {}}, "ssh": {"values": {}},
            "solusvm": {"profiles": {}, "values": {}}}


def norm_cfg(v):
    cfg = empty_cfg()
    src = dct(v)
    for k in cfg:
        if isinstance(src.get(k), dict):
            cfg[k] = copy.deepcopy(src[k])
    # fill sub-structures
    if not isinstance(cfg["oci"].get("profiles"), dict):
        cfg["oci"]["profiles"] = {}
    if not isinstance(cfg["azure"].get("profiles"), dict):
        cfg["azure"]["profiles"] = {}
    if not isinstance(cfg["ssh"].get("values"), dict):
        cfg["ssh"]["values"] = {}
    if not isinstance(cfg["solusvm"].get("profiles"), dict):
        cfg["solusvm"]["profiles"] = {}
    if not isinstance(cfg["solusvm"].get("values"), dict):
        cfg["solusvm"]["values"] = {}
    return cfg


def clean(v):
    return ss(v).replace("\r", "").replace("\n", "").strip()


def require_err(v):
    s = ss(v)
    if "\r" in s or "\n" in s:
        return "配置值不能包含换行 / value must not contain newlines"
    return None


def parse_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return ss(v).strip().lower() in ("true", "1", "yes", "on")


def parse_chat(v):
    if isinstance(v, bool):
        return ss(v)
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    s = ss(v).strip()
    t = s[1:] if s[:1] in "+-" else s
    if t.isdigit() and t:
        return int(s)
    return s


def parse_block_lines(lines):
    profiles, values, current = {}, {}, None
    for raw in lines:
        s = ss(raw).strip()
        if not s or s.startswith("#") or s.startswith(";"):
            continue
        if s.startswith("[") and s.endswith("]") and len(s) > 2:
            current = s[1:-1].strip()
            if current and current not in profiles:
                profiles[current] = {}
            continue
        if "=" not in s:
            continue
        k, _, val = s.partition("=")
        k = k.strip()
        if not k:
            continue
        if current is not None:
            profiles[current][k] = val.strip()
        else:
            values[k] = val.strip()
    return profiles, values


def parse_ini_lines(lines):
    """configparser approximation; returns (profiles, error_str)."""
    profiles, current = {}, None
    for raw in lines:
        s = ss(raw).strip()
        if not s or s.startswith("#") or s.startswith(";"):
            continue
        if s.startswith("["):
            if not s.endswith("]") or len(s) <= 2:
                return {}, "MissingSectionHeaderError"
            current = s[1:-1].strip()
            if current.lower() == "default":
                current = "DEFAULT"
            if current not in profiles:
                profiles[current] = {}
            continue
        if current is None:
            return {}, "MissingSectionHeaderError"
        sep = "=" if "=" in s else (":" if ":" in s else None)
        if sep is None:
            return {}, "ParsingError"
        k, _, val = s.partition(sep)
        k = k.strip().lower()
        if k:
            profiles[current][k] = val.strip()
    return profiles, ""


def block_marker(s):
    t = s.strip().lower().strip("#").strip()
    for b in BLOCKS + ["cloudflare"]:
        if t in (b + "=begin", b + " begin", "begin " + b):
            return b, "begin"
        if t in (b + "=end", b + " end", "end " + b):
            return b, "end"
    return None, None


def load_cfg(lines):
    cfg = empty_cfg()
    block, buf = None, []
    top = {}

    def flush():
        if block is None:
            return
        profiles, values = parse_block_lines(buf)
        if block == "oci":
            cfg["oci"]["profiles"] = profiles
            for k, v in values.items():
                if k in CF_MAP and v:
                    cfg["cloudflare"][CF_MAP[k]] = v
        elif block == "bark":
            for k, v in values.items():
                if k == "enabled":
                    cfg["bark"][k] = parse_bool(v)
                elif k == "chat":
                    cfg["bark"][k] = parse_chat(v)
                elif v:
                    cfg["bark"][k] = v
        elif block == "cloudflare":
            for k, v in values.items():
                key = CF_MAP.get(k, k)
                if v:
                    cfg["cloudflare"][key] = v
        elif block == "azure":
            cfg["azure"]["profiles"] = profiles
            if values:
                cfg["azure"]["values"] = values
        elif block == "ssh":
            cfg["ssh"]["values"] = values
            if profiles:
                cfg["ssh"]["profiles"] = profiles
        elif block == "solusvm":
            cfg["solusvm"]["profiles"] = profiles
            cfg["solusvm"]["values"] = values

    for raw in lines:
        s = ss(raw)
        b, kind = block_marker(s)
        if kind == "begin":
            flush()
            block, buf = b, []
            continue
        if kind == "end":
            flush()
            block, buf = None, []
            continue
        if block is not None:
            buf.append(s)
            continue
        t = s.strip()
        if not t or t.startswith("#") or t.startswith(";") or "=" not in t:
            continue
        k, _, val = t.partition("=")
        top[k.strip()] = val.strip()
    flush()
    for k, v in top.items():
        if k in CF_MAP and v:
            cfg["cloudflare"].setdefault(CF_MAP[k], v)
        elif k.startswith("bark_"):
            key = k[5:]
            if key == "enabled":
                cfg["bark"][key] = parse_bool(v)
            elif key == "chat":
                cfg["bark"][key] = parse_chat(v)
            elif v:
                cfg["bark"].setdefault(key, v)
    return cfg


def profile_lines_list(profiles, order, allowed):
    """Returns (lines, error)."""
    lines = []
    for name in sorted(profiles.keys(), key=lambda x: ss(x)):
        fields = dct(profiles[name])
        for k in sorted(fields.keys(), key=lambda x: ss(x)):
            ks = ss(k)
            if ks.startswith("_"):
                continue
            if ks not in allowed and clean(fields[k]):
                return [], "未知配置键 / unknown key: " + ks
        lines.append("[" + ss(name) + "]")
        done = set()
        for k in order:
            if k in fields and clean(fields[k]):
                e = require_err(fields[k])
                if e:
                    return [], e
                lines.append(k + "=" + clean(fields[k]))
                done.add(k)
        for k in sorted(fields.keys(), key=lambda x: ss(x)):
            ks = ss(k)
            if ks in done or ks.startswith("_") or not clean(fields[k]):
                continue
            e = require_err(fields[k])
            if e:
                return [], e
            lines.append(ks + "=" + clean(fields[k]))
        lines.append("")
    return lines, ""


def flat_lines_list(values):
    lines = []
    for k in sorted(dct(values).keys(), key=lambda x: ss(x)):
        ks = ss(k)
        if ks.startswith("_"):
            continue
        lines.append(ks + "=" + clean(values[k]))
    return lines


def bark_lines_list(bark):
    bark = dct(bark)
    lines = ["# BEGIN bark", ""]
    for k in ("url", "key"):
        lines.append(k + "=" + clean(bark.get(k)))
    lines.append("enabled=" + ("true" if parse_bool(bark.get("enabled")) else "false"))
    chat = bark.get("chat")
    lines.append("chat=" + ("" if chat is None else clean(chat)))
    for k in sorted(bark.keys(), key=lambda x: ss(x)):
        ks = ss(k)
        if ks in ("url", "key", "enabled", "chat") or ks.startswith("_"):
            continue
        lines.append(ks + "=" + clean(bark[k]))
    lines += ["", "# END bark"]
    return lines


def reserved_norm(block, data):
    if not isinstance(data, dict):
        return None, "预留区块必须是对象 / reserved block must be an object"
    out = copy.deepcopy(data)
    if block in ("azure", "solusvm"):
        if not isinstance(out.get("profiles"), dict):
            out["profiles"] = {}
    if block in ("ssh", "solusvm"):
        if not isinstance(out.get("values"), dict):
            out["values"] = {}
    return out, ""


def save_text(cfg):
    lines = list(COMMENTS["header"]) + [""]
    lines += COMMENTS["oci"] + ["# BEGIN oci"]
    pl, err = profile_lines_list(cfg["oci"]["profiles"], INI_ORDER, ALLOWED_KEYS)
    if err:
        return [], err
    lines += pl + ["# END oci", ""]
    lines += COMMENTS["cloudflare"]
    lines.append("cf_email=" + clean(cfg["cloudflare"].get("email")))
    lines.append("cf_key=" + clean(cfg["cloudflare"].get("key")))
    lines += [""] + COMMENTS["bark"] + bark_lines_list(cfg["bark"]) + [""]
    lines += [SEPARATOR] + COMMENTS["userinfo"] + COMMENTS["local"] + [""]
    for block in RESERVED_BLOCKS:
        data = cfg[block]
        has = truthy(dct(data.get("profiles"))) or truthy(dct(data.get("values")))
        if block == "solusvm" and not has:
            continue
        lines += COMMENTS[block] + ["# BEGIN " + block]
        if dct(data.get("profiles")):
            pl, err = profile_lines_list(data["profiles"], [], list(
                {ss(k) for p in data["profiles"].values() for k in dct(p)}))
            if err:
                return [], err
            lines += pl
        lines += flat_lines_list(data.get("values"))
        lines += ["# END " + block, ""]
    lines += COMMENTS["examples"]
    return lines, ""


def atomic_calls(path):
    return [{"call": "makedirs", "path": parent_of(path), "mode": "0700"},
            {"call": "mkstemp", "dir": parent_of(path)},
            {"call": "replace", "path": path},
            {"call": "chmod", "path": path, "mode": "0600"}]


# ---- ops ----

def op_constants(inp):
    return {"ok": True, "env_var": ENV_VAR, "env_alias": ENV_ALIAS,
            "config_name": CONFIG_NAME, "blocks": BLOCKS,
            "reserved_blocks": RESERVED_BLOCKS, "txt_keys": TXT_KEYS,
            "ini_order": INI_ORDER, "allowed_keys": ALLOWED_KEYS,
            "cf_map": CF_MAP, "separator": SEPARATOR, "comments": COMMENTS}


def op_legacy_env_paths(inp):
    root = ss(pick(inp, "root", "install_root")).strip() or "/root"
    home = ss(inp.get("home")).strip() or "~"
    return {"ok": True, "paths": [join_path(root, ".rbot-clone.env"),
                                  join_path(root, ".mbot.env"),
                                  join_path(home, ".rbot-clone.env"),
                                  join_path(home, ".mbot.env")]}


def op_legacy_txt_paths(inp):
    root = ss(pick(inp, "root", "install_root")).strip() or "/root"
    home = ss(inp.get("home")).strip() or "~"
    return {"ok": True, "paths": [join_path(root, "M_bot_config.txt"),
                                  join_path(home, "M_bot_config.txt")]}


def op_home_config_path(inp):
    home = ss(inp.get("home")).strip() or "~"
    return {"ok": True, "path": join_path(home, CONFIG_NAME)}


def op_resolve_config_path(inp):
    env = dct(inp.get("env"))
    home = ss(inp.get("home")).strip() or "~"
    root = ss(pick(inp, "root", "install_root")).strip() or "/root"
    for var in (ENV_VAR, ENV_ALIAS):
        v = ss(env.get(var)).strip()
        if v:
            return {"ok": True, "path": expand_home(v, home), "source": var}
    home_path = join_path(home, CONFIG_NAME)
    if exists_of(inp, home_path):
        return {"ok": True, "path": home_path, "source": "home"}
    install_path = join_path(root, CONFIG_NAME)
    if exists_of(inp, install_path):
        return {"ok": True, "path": install_path, "source": "install"}
    return {"ok": True, "path": home_path, "source": "home"}


def op_empty_config(inp):
    return {"ok": True, "config": empty_cfg()}


def op_parse_config_bool(inp):
    return {"ok": True, "value": parse_bool(pick(inp, "value", "text"))}


def op_parse_chat_value(inp):
    return {"ok": True, "value": parse_chat(pick(inp, "value", "text"))}


def op_parse_config_block(inp):
    profiles, values = parse_block_lines(lines_of(inp, "lines", "text"))
    return {"ok": True, "profiles": profiles, "values": values}


def op_parse_ini_profiles(inp):
    lines = lines_of(inp, "lines", "text")
    if estage(inp) == "ini":
        profiles, values = parse_block_lines(lines)
        return {"ok": True, "profiles": profiles, "values": values,
                "error": "Error", "fallback": True}
    profiles, err = parse_ini_lines(lines)
    if err:
        bp, bv = parse_block_lines(lines)
        return {"ok": True, "profiles": bp, "values": bv,
                "error": err, "fallback": True}
    return {"ok": True, "profiles": profiles, "values": {},
            "error": "", "fallback": False}


def op_load_mbot_config(inp):
    stage = estage(inp)
    if stage == "file_not_found":
        return {"ok": True, "config": empty_cfg(), "logs": []}
    if stage == "os":
        return {"ok": True, "config": empty_cfg(),
                "logs": [{"level": "warning", "message": "读取配置失败 / load failed"}]}
    lines = lines_of(inp, "lines", "text")
    # OCI ini embedded without markers: sections are profiles.
    cfg = load_cfg(lines)
    if not cfg["oci"]["profiles"] and not any(block_marker(x)[1] for x in lines):
        profiles, err = parse_ini_lines(lines)
        known = [p for p in profiles if p.lower() != "cloudflare"]
        if known and not err:
            cfg["oci"]["profiles"] = {p: profiles[p] for p in known}
            for p in profiles:
                if p.lower() == "cloudflare":
                    for k, v in profiles[p].items():
                        key = CF_MAP.get(k, k)
                        if v:
                            cfg["cloudflare"].setdefault(key, v)
    return {"ok": True, "config": cfg, "logs": []}


def op_clean_config_value(inp):
    return {"ok": True, "value": clean(pick(inp, "value", "text"))}


def op_require_config_value(inp):
    v = pick(inp, "value", "text")
    e = require_err(v)
    if e:
        return {"ok": False, "error": e, "value": ""}
    return {"ok": True, "error": "", "value": ss(v).strip()}


def op_profile_lines(inp):
    profiles = dct(pick(inp, "profiles", "config"))
    order = [ss(x) for x in lst(inp.get("order"))] or list(INI_ORDER)
    allowed = [ss(x) for x in lst(inp.get("allowed"))] or list(ALLOWED_KEYS)
    lines, err = profile_lines_list(profiles, order, allowed)
    return {"ok": not err, "error": err, "lines": lines}


def op_flat_block_lines(inp):
    return {"ok": True, "lines": flat_lines_list(pick(inp, "values", "data", "config"))}


def op_bark_block_lines(inp):
    return {"ok": True, "lines": bark_lines_list(pick(inp, "bark", "data", "config"))}


def op_reserved_block(inp):
    block = ss(inp.get("block")).strip() or "azure"
    data, err = reserved_norm(block, pick(inp, "data", "config", "value"))
    return {"ok": not err, "error": err, "block": block,
            "data": data if data is not None else {}}


def op_save_mbot_config(inp):
    cfg = norm_cfg(pick(inp, "config", "data"))
    path = ss(inp.get("path")).strip() or join_path(
        ss(inp.get("home")).strip() or "~", CONFIG_NAME)
    lines, err = save_text(cfg)
    if err:
        return {"ok": False, "error": err, "path": path, "text": "",
                "lines": [], "calls": []}
    if estage(inp) == "os":
        return {"ok": False, "error": "写入配置失败 / save failed",
                "path": path, "text": "", "lines": lines,
                "calls": atomic_calls(path)[:2] + [{"call": "unlink_tmp"}]}
    return {"ok": True, "error": "", "path": path,
            "text": "\n".join(lines) + "\n", "lines": lines,
            "calls": atomic_calls(path)}


def op_apply_config_env(inp):
    cfg = norm_cfg(pick(inp, "config", "data"))
    env = copy.deepcopy(dct(inp.get("env")))
    pairs = [("CF_EMAIL", cfg["cloudflare"].get("email")),
             ("CF_KEY", cfg["cloudflare"].get("key")),
             ("BARK_URL", cfg["bark"].get("url")),
             ("BARK_KEY", cfg["bark"].get("key"))]
    applied = []
    for var, val in pairs:
        if truthy(val) and not truthy(env.get(var)):
            env[var] = ss(val)
            applied.append(var)
    return {"ok": True, "env": env, "applied": applied}


def op_write_oci_ini(inp):
    cfg = norm_cfg(pick(inp, "config", "data"))
    profiles = dct(pick(inp, "profiles")) or cfg["oci"]["profiles"]
    path = ss(inp.get("path")).strip() or "/root/oci_config"
    lines = ["# OCI 配置 / OCI configuration",
             "# 由 M.Bot 维护 / maintained by M.Bot", ""]
    for name in sorted(profiles.keys(), key=lambda x: ss(x)):
        fields = dct(profiles[name])
        for k in sorted(fields.keys(), key=lambda x: ss(x)):
            ks = ss(k)
            if not ks.startswith("_") and ks not in ALLOWED_KEYS and clean(fields[k]):
                return {"ok": False, "error": "未知配置键 / unknown key: " + ks,
                        "path": path, "text": "", "lines": [], "calls": []}
        lines.append("[" + ss(name) + "]")
        done = set()
        for k in INI_ORDER:
            if k in fields:
                e = require_err(fields[k])
                if e:
                    return {"ok": False, "error": e, "path": path,
                            "text": "", "lines": [], "calls": []}
                lines.append(k + " = " + clean(fields[k]))
                done.add(k)
        for k in sorted(fields.keys(), key=lambda x: ss(x)):
            ks = ss(k)
            if ks in done or ks.startswith("_"):
                continue
            e = require_err(fields[k])
            if e:
                return {"ok": False, "error": e, "path": path,
                        "text": "", "lines": [], "calls": []}
            lines.append(ks + " = " + clean(fields[k]))
        lines.append("")
    if lines and lines[-1] == "":
        lines.pop()
    if estage(inp) == "os":
        return {"ok": False, "error": "写入 OCI 配置失败 / write failed",
                "path": path, "text": "", "lines": lines,
                "calls": atomic_calls(path)[:2] + [{"call": "unlink_tmp"}]}
    return {"ok": True, "error": "", "path": path,
            "text": "\n".join(lines), "lines": lines,
            "calls": atomic_calls(path)}


def op_unquote_env_value(inp):
    s = ss(pick(inp, "value", "text")).strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        q = s[0]
        return {"ok": True, "value": s[1:-1].replace("\\" + q, q)}
    return {"ok": True, "value": s}


def op_default_bark_path(inp):
    env = dct(inp.get("env"))
    home = ss(inp.get("home")).strip() or "~"
    base = ss(pick(inp, "data_dir") or env.get("MBOT_WEB_DATA_DIR")).strip()
    if not base:
        base = "~/workspace/rbot-clone/web/data"
    return {"ok": True, "path": join_path(expand_home(base, home), "bark.json")}


def op_migrate_legacy_config(inp):
    cfg = empty_cfg()
    env_lines = lines_of(inp, "env_lines")
    remaining, changed = [], False
    seen = set()
    for raw in env_lines:
        s = ss(raw).strip()
        body = s[7:].strip() if s.startswith("export ") else s
        key = body.split("=", 1)[0].strip() if "=" in body else ""
        if key in ("CF_EMAIL", "CF_KEY") and key not in seen:
            seen.add(key)
            val = op_unquote_env_value({"value": body.split("=", 1)[1]})["value"]
            if val:
                cfg["cloudflare"][CF_MAP[key.lower()]] = val
            changed = True
            continue
        remaining.append(ss(raw))
    oci_lines = lines_of(inp, "oci_lines")
    if oci_lines:
        profiles, err = parse_ini_lines(oci_lines)
        if err:
            profiles, _ = parse_block_lines(oci_lines)
        for name, fields in profiles.items():
            if name.lower() == "cloudflare":
                for k, v in fields.items():
                    key = CF_MAP.get(k, k)
                    if v and not cfg["cloudflare"].get(key):
                        cfg["cloudflare"][key] = v
            else:
                cfg["oci"]["profiles"][name] = fields
    bark = dct(pick(inp, "bark_data", "bark"))
    for k in ("url", "key", "enabled", "chat"):
        if k in bark and truthy(bark[k]) or k == "enabled" and k in bark:
            cfg["bark"][k] = bark[k]
    calls = []
    if changed:
        calls = [{"call": "atomic_write_env", "mode": "0600"}]
    logs = []
    if estage(inp) == "os":
        logs = [{"level": "warning", "message": "迁移旧配置失败 / migrate failed"}]
    return {"ok": True, "config": cfg, "env_lines": remaining,
            "changed": changed, "calls": calls, "logs": logs}


def op_oci_write_path(inp):
    env = dct(inp.get("env"))
    home = ss(inp.get("home")).strip() or "~"
    root = ss(pick(inp, "root", "install_root")).strip() or "/root"
    for var in ("MBOT_OCI_CONFIG", "OCI_CONFIG"):
        v = ss(env.get(var)).strip()
        if v:
            return {"ok": True, "path": expand_home(v, home), "source": var}
    return {"ok": True, "path": join_path(root, "oci_config"), "source": "root"}


def op_resolve_oci_path(inp):
    env = dct(inp.get("env"))
    home = ss(inp.get("home")).strip() or "~"
    root = ss(pick(inp, "root", "install_root")).strip() or "/root"
    for var in ("MBOT_OCI_CONFIG", "OCI_CONFIG"):
        v = ss(env.get(var)).strip()
        if v:
            return {"ok": True, "path": expand_home(v, home), "source": var}
    candidates = [(join_path(root, "oci_config"), "root"),
                  (join_path(home, "oci_config"), "legacy"),
                  (join_path(join_path(home, ".oci"), "config"), "sdk")]
    for path, source in candidates:
        if exists_of(inp, path):
            return {"ok": True, "path": path, "source": source}
    return {"ok": True, "path": candidates[0][0], "source": "root"}


def op_migrate_install_config(inp):
    env = dct(inp.get("env"))
    home = ss(inp.get("home")).strip() or "~"
    root = ss(pick(inp, "root", "install_root")).strip() or "/root"
    home_path = join_path(home, CONFIG_NAME)
    install_path = join_path(root, CONFIG_NAME)
    state = dct(inp.get("state"))
    explicit = ss(env.get(ENV_VAR)).strip() or ss(env.get(ENV_ALIAS)).strip()
    reason = ""
    if explicit:
        reason = "explicit"
    elif expand_home(home_path, home) == expand_home(install_path, home):
        reason = "same"
    elif exists_of(inp, home_path) or truthy(state.get("home_exists")):
        reason = "home_exists"
    elif not (exists_of(inp, install_path) or truthy(state.get("install_exists"))):
        reason = "install_missing"
    elif truthy(pick(inp, "is_link") or state.get("is_link")):
        reason = "link"
    elif not truthy(pick(inp, "is_file") if "is_file" in inp else state.get("is_file", True)):
        reason = "not_file"
    if reason:
        return {"ok": True, "migrated": False, "reason": reason,
                "from": install_path, "to": home_path, "calls": [], "logs": []}
    if estage(inp) == "os":
        return {"ok": True, "migrated": False, "reason": "os_error",
                "from": install_path, "to": home_path, "calls": [],
                "logs": [{"level": "warning",
                          "message": "迁移安装配置失败 / migrate install failed"}]}
    return {"ok": True, "migrated": True, "reason": "",
            "from": install_path, "to": home_path,
            "calls": [{"call": "replace", "from": install_path, "to": home_path}],
            "logs": [{"level": "info",
                      "message": "已迁移配置到 " + home_path}]}


def op_bootstrap_mbot_config(inp):
    state = dct(inp.get("state"))
    errors = dct(inp.get("errors"))
    calls, logs = [], []
    mig = op_migrate_install_config({**inp, "state": state})
    calls += mig["calls"]
    logs += mig["logs"]
    resolved = op_resolve_config_path(inp)
    path = ss(state.get("path")).strip() or resolved["path"]
    cfg = norm_cfg(pick(inp, "config") or state.get("config"))
    migrated = mig["migrated"]
    if not truthy(state.get("target_exists")):
        txt = state.get("txt_lines")
        if isinstance(txt, list) and txt and isinstance(txt[0], list):
            cfg = load_cfg([ss(x) for x in txt[0]])
            if ss(errors.get("save")) == "os":
                logs.append({"level": "warning",
                             "message": "保存迁移配置失败 / save migrated failed"})
            else:
                calls.append({"call": "save", "path": path})
                migrated = True
        elif isinstance(state.get("env_lines"), list) and state["env_lines"]:
            first = state["env_lines"][0]
            m = op_migrate_legacy_config({
                "env_lines": first if isinstance(first, list) else state["env_lines"],
                "oci_lines": state.get("oci_lines") or [],
                "bark_data": state.get("bark_data") or {}})
            cfg = m["config"]
            calls += m["calls"]
            if ss(errors.get("save")) == "os":
                logs.append({"level": "warning",
                             "message": "保存迁移配置失败 / save migrated failed"})
            else:
                calls.append({"call": "save", "path": path})
                migrated = True
    applied = op_apply_config_env({"config": cfg, "env": inp.get("env") or {}})
    if cfg["oci"]["profiles"]:
        if ss(errors.get("oci_write")) == "os":
            logs.append({"level": "warning",
                         "message": "写入 OCI 配置失败 / write oci failed"})
        else:
            calls.append({"call": "write_oci_ini",
                          "path": op_resolve_oci_path(inp)["path"]})
    return {"ok": True, "config": cfg, "path": path, "migrated": migrated,
            "env": applied["env"], "applied": applied["applied"],
            "calls": calls, "logs": logs}


OPS = {
    "mbot_config_constants": op_constants,
    "legacy_env_paths": op_legacy_env_paths,
    "legacy_txt_paths": op_legacy_txt_paths,
    "home_config_path": op_home_config_path,
    "resolve_config_path": op_resolve_config_path,
    "empty_config": op_empty_config,
    "parse_config_bool": op_parse_config_bool,
    "parse_chat_value": op_parse_chat_value,
    "parse_config_block": op_parse_config_block,
    "parse_ini_profiles": op_parse_ini_profiles,
    "load_mbot_config": op_load_mbot_config,
    "clean_config_value": op_clean_config_value,
    "require_config_value": op_require_config_value,
    "profile_lines": op_profile_lines,
    "flat_block_lines": op_flat_block_lines,
    "bark_block_lines": op_bark_block_lines,
    "reserved_block": op_reserved_block,
    "save_mbot_config": op_save_mbot_config,
    "apply_config_env": op_apply_config_env,
    "write_oci_ini": op_write_oci_ini,
    "unquote_env_value": op_unquote_env_value,
    "default_bark_path": op_default_bark_path,
    "migrate_legacy_config": op_migrate_legacy_config,
    "oci_write_path": op_oci_write_path,
    "resolve_oci_path": op_resolve_oci_path,
    "migrate_install_config": op_migrate_install_config,
    "bootstrap_mbot_config": op_bootstrap_mbot_config,
}
