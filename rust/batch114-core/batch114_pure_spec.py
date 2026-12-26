#!/usr/bin/env python3
"""batch114 pure spec: tgbot/i18n (VERSION 3.56), reconstructed from circled spec.

Synthetic text/language state only. Side effects are calls/logs markers.
The 534-key zh/en table lives in strings_table.json (raw 535 entries,
duplicate changeip.confirm, later value wins) and is embedded into the
Rust binary from the same file. Ambiguities are recorded in SPEC.md.
"""
import json
import pathlib

VERSION = "3.56"
LANGUAGES = ["zh", "en"]
DEFAULT_LANG = "zh"
LANG_FILE = "user_lang.json"
_HERE = pathlib.Path(__file__).parent
RAW_ENTRIES = json.loads((_HERE / "strings_table.json").read_text(encoding="utf-8"))

STRINGS = {}
for _k, _zh, _en in RAW_ENTRIES:
    STRINGS[_k] = {"zh": _zh, "en": _en}

ZH_ALIASES = ["zh", "zh-cn", "zh-tw", "zh-hans", "chinese", "中文"]
EN_ALIASES = ["en", "en-us", "en-gb", "english"]


def dct(v):
    return v if isinstance(v, dict) else {}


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
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def truthy(v):
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v != 0
    if isinstance(v, (str, list, dict)):
        return len(v) > 0
    return bool(v)


def get(inp, *keys):
    for k in keys:
        if k in inp:
            return inp[k]
    return None


def dump_str(s):
    out = ['"']
    for c in s:
        if c == '"':
            out.append('\\"')
        elif c == "\\":
            out.append("\\\\")
        elif c == "\n":
            out.append("\\n")
        elif c == "\r":
            out.append("\\r")
        elif c == "\t":
            out.append("\\t")
        elif c == "\b":
            out.append("\\b")
        elif c == "\f":
            out.append("\\f")
        elif ord(c) < 0x20:
            out.append("\\u%04x" % ord(c))
        else:
            out.append(c)
    out.append('"')
    return "".join(out)


def dump_compact(v):
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, (int, float)):
        return ss(v) if isinstance(v, float) and not v.is_integer() else str(v)
    if isinstance(v, str):
        return dump_str(v)
    if isinstance(v, list):
        return "[" + ",".join(dump_compact(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ",".join(dump_str(str(k)) + ":" + dump_compact(x)
                               for k, x in v.items()) + "}"
    return dump_str(ss(v))


def dump_indent2(v, level=0):
    pad = "  " * level
    pad2 = "  " * (level + 1)
    if isinstance(v, dict):
        if not v:
            return "{}"
        items = [pad2 + dump_str(str(k)) + ": " + dump_indent2(x, level + 1)
                 for k, x in v.items()]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    if isinstance(v, list):
        if not v:
            return "[]"
        items = [pad2 + dump_indent2(x, level + 1) for x in v]
        return "[\n" + ",\n".join(items) + "\n" + pad + "]"
    return dump_compact(v)


# --- core helpers (mirrored in Rust) ---

def normalize(value):
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    if v in ZH_ALIASES:
        return "zh"
    if v in EN_ALIASES:
        return "en"
    return None


def user_key(user):
    if user is None:
        return None
    if isinstance(user, dict):
        uid = get(user, "id", "user_id", "effective_user_id")
        if uid is None:
            return None
        return ss(uid)
    return ss(user)


def load_map(data, error_stage):
    if error_stage in ("os", "value"):
        return {}, [{"level": "warning", "message": "load user_lang failed"}]
    if not isinstance(data, dict):
        return {}, []
    mapping = {}
    for k, v in data.items():
        mapping[ss(k)] = normalize(v) or DEFAULT_LANG
    return mapping, []


def save_calls(error_stage):
    calls = [{"call": "makedirs", "mode": "700"},
             {"call": "mkstemp", "prefix": ".user-lang-"},
             {"call": "write_json", "ensure_ascii": False, "indent": 2}]
    if error_stage == "os":
        calls.append({"call": "unlink_tmp"})
        return calls, False
    calls.append({"call": "replace"})
    calls.append({"call": "chmod", "mode": "600"})
    return calls, True


def get_lang(user, mapping):
    key = user_key(user)
    if key is None:
        return DEFAULT_LANG
    return mapping.get(key, DEFAULT_LANG)


def set_lang(user, lang, mapping, error_stage):
    normalized = normalize(lang) or DEFAULT_LANG
    key = user_key(user)
    new_mapping = dict(mapping)
    if key is None:
        return normalized, new_mapping, [], [{"level": "warning",
                                             "message": "no user"}]
    new_mapping[key] = normalized
    calls, ok = save_calls(error_stage)
    logs = [] if ok else [{"level": "warning", "message": "save user_lang failed"}]
    return normalized, new_mapping, calls, logs


def effective_user_id(context, update):
    upd = dct(update)
    eu = upd.get("effective_user")
    if isinstance(eu, dict) and eu.get("id") is not None:
        return eu["id"]
    if upd.get("user_id") is not None:
        return upd["user_id"]
    if upd.get("effective_user_id") is not None:
        return upd["effective_user_id"]
    ctx = dct(context)
    if ctx.get("user_id") is not None:
        return ctx["user_id"]
    return None


def lang_of(context, update, mapping, error_stage):
    ctx = dct(context)
    if error_stage != "attribute":
        user_data = ctx.get("user_data")
        if isinstance(user_data, dict) and "lang" in user_data:
            cached = normalize(user_data.get("lang"))
            if cached:
                return cached, "context"
    uid = effective_user_id(context, update)
    if uid is not None:
        key = ss(uid)
        if key in mapping:
            return mapping[key], "mapping"
    return DEFAULT_LANG, "default"


def format_text(text, kwargs):
    """str.format subset: {name} {0} {} {{ }} {name!r} {name:spec}.
    Returns (result, ok). Key/Index/Value errors -> (text, False)."""
    if not isinstance(kwargs, dict) or not kwargs:
        # still validate braces like Python would with no args? Original
        # only formats when kwargs given; caller handles that.
        return text, True
    args = kwargs.get("_args")
    args = args if isinstance(args, list) else []
    out = []
    i = 0
    auto = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "{":
            if i + 1 < n and text[i + 1] == "{":
                out.append("{")
                i += 2
                continue
            j = text.find("}", i + 1)
            if j < 0:
                return text, False
            field = text[i + 1:j]
            if "{" in field:
                return text, False
            name, conv, spec = field, None, None
            if ":" in field:
                name, spec = field.split(":", 1)
            if "!" in name:
                name, conv = name.split("!", 1)
                if conv not in ("r", "s", "a"):
                    return text, False
            if name == "":
                if auto >= len(args):
                    return text, False
                value = args[auto]
                auto += 1
            elif name.isdigit() and name.isascii():
                if len(name.lstrip("0")) > 18:
                    return text, False
                idx = int(name)
                if idx >= len(args):
                    return text, False
                value = args[idx]
            else:
                if name not in kwargs:
                    return text, False
                value = kwargs[name]
            if conv == "r":
                rendered = "'" + ss(value) + "'"
            elif conv == "a":
                rendered = "'" + ss(value).encode("unicode_escape").decode("ascii") + "'"
            else:
                rendered = ss(value)
            if spec:
                rendered, ok = apply_spec(rendered, value, spec)
                if not ok:
                    return text, False
            out.append(rendered)
            i = j + 1
        elif c == "}":
            if i + 1 < n and text[i + 1] == "}":
                out.append("}")
                i += 2
                continue
            return text, False
        else:
            out.append(c)
            i += 1
    return "".join(out), True


MAX_WIDTH = 1000
MAX_PRECISION = 100


def _capped(digits, limit):
    """int(digits) if <= limit else None; safe on huge digit strings
    (no big-int conversion) and non-ASCII digits."""
    d = digits.lstrip("0")
    if not d:
        return 0
    if not d.isascii() or len(d) > len(str(limit)):
        return None
    v = int(d)
    return v if v <= limit else None


def apply_spec(rendered, value, spec):
    # subset: [[fill]align][sign][#][0][width][.precision][type]
    # width <= MAX_WIDTH and precision <= MAX_PRECISION; over the cap
    # is an invalid spec: (rendered, False), so the caller returns the
    # original text with formatted=false, same as any bad spec.
    s = spec
    fill = " "
    align = None
    if len(s) >= 2 and s[1] in "<>^=":
        fill, align, s = s[0], s[1], s[2:]
    elif s[:1] in ("<", ">", "^", "="):
        align, s = s[0], s[1:]
    sign = ""
    if s[:1] in ("+", "-", " "):
        sign, s = s[0], s[1:]
    if s[:1] == "#":
        s = s[1:]
    zero = False
    if s[:1] == "0":
        zero, s = True, s[1:]
    width = ""
    while s[:1].isdigit():
        width, s = width + s[0], s[1:]
    precision = None
    if s[:1] == ".":
        s = s[1:]
        p = ""
        while s[:1].isdigit():
            p, s = p + s[0], s[1:]
        if not p:
            return rendered, False
        precision = _capped(p, MAX_PRECISION)
        if precision is None:
            return rendered, False
    typ = s
    if len(typ) > 1:
        return rendered, False
    width_val = None
    if width:
        width_val = _capped(width, MAX_WIDTH)
        if width_val is None:
            return rendered, False
    is_num = isinstance(value, (int, float)) and not isinstance(value, bool)
    if typ in ("d", "b", "o", "x", "X"):
        if not is_num:
            return rendered, False
        iv = int(value)
        if typ == "d":
            rendered = str(iv)
        elif typ == "b":
            rendered = format(iv, "b")
        elif typ == "o":
            rendered = format(iv, "o")
        elif typ == "x":
            rendered = format(iv, "x")
        else:
            rendered = format(iv, "X")
        if sign == "+" and not rendered.startswith("-"):
            rendered = "+" + rendered
    elif typ in ("f", "F", "e", "E", "g", "G", "%"):
        if not is_num:
            return rendered, False
        prec = 6 if precision is None else precision
        fv = float(value)
        if typ in ("f", "F"):
            rendered = "%.*f" % (prec, fv)
        elif typ == "e":
            rendered = "%.*e" % (prec, fv)
        elif typ == "E":
            rendered = "%.*E" % (prec, fv)
        elif typ in ("g", "G"):
            rendered = "%.*g" % (prec, fv)
            if typ == "G":
                rendered = rendered.upper()
        else:
            rendered = "%.*f%%" % (prec, fv * 100)
        if sign == "+" and not rendered.startswith("-"):
            rendered = "+" + rendered
    elif typ == "s" or typ == "":
        if precision is not None:
            rendered = rendered[:precision]
    else:
        return rendered, False
    if width_val is not None:
        w = width_val
        if len(rendered) < w:
            pad_len = w - len(rendered)
            if align is None:
                align = ">" if (is_num or typ) else "<"
            if zero and align == ">" and fill == " ":
                fill = "0"
                if rendered[:1] in ("-", "+"):
                    rendered = rendered[0] + fill * pad_len + rendered[1:]
                    return rendered, True
            if align == "<":
                rendered = rendered + fill * pad_len
            elif align == ">":
                rendered = fill * pad_len + rendered
            elif align == "^":
                left = pad_len // 2
                rendered = fill * left + rendered + fill * (pad_len - left)
            elif align == "=":
                if rendered[:1] in ("-", "+"):
                    rendered = rendered[0] + fill * pad_len + rendered[1:]
                else:
                    rendered = fill * pad_len + rendered
    return rendered, True


def translate(lang, key, kwargs, strings):
    table = strings if isinstance(strings, dict) and strings else STRINGS
    normalized = normalize(lang) or DEFAULT_LANG
    key_s = ss(key)
    entry = table.get(key_s)
    if not isinstance(entry, dict):
        return key_s, normalized, False, "missing_key"
    text = entry.get(normalized)
    source = normalized
    if not isinstance(text, str):
        text = entry.get(DEFAULT_LANG)
        source = DEFAULT_LANG
    if not isinstance(text, str):
        return key_s, normalized, False, "missing_zh"
    if isinstance(kwargs, dict) and kwargs:
        result, ok = format_text(text, kwargs)
        return result, normalized, ok, source
    return text, normalized, True, source


# --- ops ---

def op_i18n_constants(inp):
    return {"ok": True, "version": VERSION, "languages": list(LANGUAGES),
            "default_lang": DEFAULT_LANG, "lang_file": LANG_FILE,
            "string_count": len(STRINGS), "raw_entry_count": len(RAW_ENTRIES),
            "zh_aliases": list(ZH_ALIASES), "en_aliases": list(EN_ALIASES)}


def op_i18n_strings_table(inp):
    dup = []
    seen = set()
    for k, _zh, _en in RAW_ENTRIES:
        if k in seen and k not in dup:
            dup.append(k)
        seen.add(k)
    menu = sorted(int(k.split(".")[1]) for k in STRINGS
                  if k.startswith("menu.") and k.split(".")[1].isdigit())
    missing = [n for n in range(1, 56) if n not in menu]
    return {"ok": True, "count": len(STRINGS),
            "raw_entry_count": len(RAW_ENTRIES), "keys": list(STRINGS.keys()),
            "strings": {k: dict(v) for k, v in STRINGS.items()},
            "duplicates": dup, "menu_missing": missing}


def op_normalize_lang(inp):
    lang = normalize(get(inp, "value", "lang"))
    return {"ok": True, "lang": lang, "normalized": lang is not None}


def op_lang_file_path(inp):
    data_dir = ss(get(inp, "data_dir", "dir"))
    home = ss(inp.get("home"))
    if data_dir == "~" and home:
        data_dir = home
    elif data_dir.startswith("~/") and home:
        data_dir = home.rstrip("/") + data_dir[1:]
    if not data_dir:
        path = LANG_FILE
    elif data_dir.endswith("/"):
        path = data_dir + LANG_FILE
    else:
        path = data_dir + "/" + LANG_FILE
    return {"ok": True, "path": path, "file": LANG_FILE}


def op_load_lang_map(inp):
    mapping, logs = load_map(inp.get("data"), ss(inp.get("error_stage")))
    return {"ok": True, "mapping": mapping, "logs": logs}


def op_save_lang_map(inp):
    mapping = inp.get("mapping")
    mapping = mapping if isinstance(mapping, dict) else {}
    calls, ok = save_calls(ss(inp.get("error_stage")))
    return {"ok": ok, "mapping": mapping, "text": dump_indent2(mapping),
            "calls": calls,
            "logs": [] if ok else [{"level": "warning",
                                     "message": "save user_lang failed"}]}


def op_get_user_lang(inp):
    mapping = dct(inp.get("mapping"))
    user = get(inp, "user", "user_id")
    return {"ok": True, "lang": get_lang(user, mapping),
            "user_key": user_key(user)}


def op_set_user_lang(inp):
    mapping = dct(inp.get("mapping"))
    user = get(inp, "user", "user_id")
    lang, new_mapping, calls, logs = set_lang(
        user, get(inp, "lang", "value"), mapping, ss(inp.get("error_stage")))
    return {"ok": True, "lang": lang, "mapping": new_mapping,
            "calls": calls, "logs": logs}


def op_toggle_user_lang(inp):
    mapping = dct(inp.get("mapping"))
    user = get(inp, "user", "user_id")
    current = get_lang(user, mapping)
    target = "en" if current == "zh" else "zh"
    lang, new_mapping, calls, logs = set_lang(
        user, target, mapping, ss(inp.get("error_stage")))
    return {"ok": True, "lang": lang, "previous": current,
            "mapping": new_mapping, "calls": calls, "logs": logs}


def op_lang_of(inp):
    mapping = dct(inp.get("mapping"))
    lang, source = lang_of(inp.get("context"), inp.get("update"), mapping,
                           ss(inp.get("error_stage")))
    return {"ok": True, "lang": lang, "source": source}


def op_set_context_lang(inp):
    context = inp.get("context")
    context = dict(context) if isinstance(context, dict) else {}
    lang = normalize(get(inp, "lang", "value")) or DEFAULT_LANG
    if ss(inp.get("error_stage")) == "attribute":
        return {"ok": True, "lang": lang, "context": context, "logs": []}
    user_data = context.get("user_data")
    user_data = dict(user_data) if isinstance(user_data, dict) else {}
    user_data["lang"] = lang
    context["user_data"] = user_data
    return {"ok": True, "lang": lang, "context": context, "logs": []}


def op_translate_text(inp):
    text, lang, formatted, source = translate(
        get(inp, "lang", "value"), inp.get("key"), inp.get("kwargs"),
        inp.get("strings"))
    return {"ok": True, "text": text, "lang": lang,
            "formatted": formatted, "source": source}


def op_translate_update(inp):
    mapping = dct(inp.get("mapping"))
    lang, source = lang_of(inp.get("context"), inp.get("update"), mapping,
                           ss(inp.get("error_stage")))
    text, _lang, formatted, text_source = translate(
        lang, inp.get("key"), inp.get("kwargs"), inp.get("strings"))
    return {"ok": True, "text": text, "lang": lang, "source": source,
            "formatted": formatted, "text_source": text_source}


def op_menu_label(inp):
    key = get(inp, "key", "menu_key", "number")
    full_key = "menu." + ss(key)
    text, lang, formatted, source = translate(
        get(inp, "lang", "value"), full_key, inp.get("kwargs"),
        inp.get("strings"))
    return {"ok": True, "text": text, "lang": lang, "key": full_key,
            "formatted": formatted, "source": source}


OPS = {
    "i18n_constants": op_i18n_constants,
    "i18n_strings_table": op_i18n_strings_table,
    "normalize_lang": op_normalize_lang,
    "lang_file_path": op_lang_file_path,
    "load_lang_map": op_load_lang_map,
    "save_lang_map": op_save_lang_map,
    "get_user_lang": op_get_user_lang,
    "set_user_lang": op_set_user_lang,
    "toggle_user_lang": op_toggle_user_lang,
    "lang_of": op_lang_of,
    "set_context_lang": op_set_context_lang,
    "translate_text": op_translate_text,
    "translate_update": op_translate_update,
    "menu_label": op_menu_label,
}
