"""Spec reference for M_bot_config.conf parsing.

Written from the public mbot_config.py docstring/source semantics
(load_config / _parse_block_lines / _parse_ini_profiles / _parse_bool /
_parse_chat_id), using only the stdlib. It deliberately does NOT import
the staging tree. Differential cases compare the Rust binary's parsed
config against this reference on identical input text.
"""
import configparser

BLOCK_NAMES = ("oci", "bark", "azure", "ssh", "solusvm")
RESERVED = ("azure", "ssh", "solusvm")


def empty():
    return {"oci": {"profiles": {}}, "cloudflare": {}, "bark": {},
            "azure": {"profiles": {}, "values": {}},
            "ssh": {"profiles": {}, "values": {}},
            "solusvm": {"profiles": {}, "values": {}}}


def parse_bool(v):
    return str(v).strip().lower() in ("true", "1", "yes", "on")


def parse_chat_id(v):
    t = str(v).strip()
    try:
        return int(t)
    except ValueError:
        return t


def parse_block(lines):
    profiles, values, current = {}, {}, None
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip()
            if name:
                current = name
                profiles.setdefault(current, {})
            continue
        if "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip()
        if not k:
            continue
        if current is not None:
            profiles.setdefault(current, {})[k] = v
        else:
            values[k] = v
    return {"profiles": profiles, "values": values}


def parse_ini(lines):
    p = configparser.ConfigParser(
        default_section="__oci_no_defaults__", interpolation=None)
    try:
        p.read_string("\n".join(lines))
    except configparser.Error:
        return parse_block(lines)["profiles"]
    return {s: {k: v.strip() for k, v in p.items(s)} for s in p.sections()}


def parse(text):
    cfg = empty()
    block, block_lines, top = None, {n: [] for n in BLOCK_NAMES}, []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        lowered, matched = line.lower(), False
        for name in BLOCK_NAMES:
            if lowered == f"{name}=begin":
                block, matched = name, True
                break
            if lowered == f"{name}=end":
                block, matched = None, True
                break
        if matched:
            continue
        (block_lines[block] if block else top).append(line)
    if block_lines["oci"]:
        cfg["oci"]["profiles"] = parse_ini(block_lines["oci"])
    for line in top:
        if "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip()
        if k == "cf_email" and v:
            cfg["cloudflare"]["email"] = v
        elif k == "cf_account_key" and v:
            cfg["cloudflare"]["key"] = v
    for line in block_lines["bark"]:
        if "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip()
        if not k or v == "":
            continue
        cfg["bark"][k] = (parse_bool(v) if k == "enabled"
                          else parse_chat_id(v) if k == "chat_id" else v)
    for name in RESERVED:
        if block_lines[name]:
            cfg[name] = parse_block(block_lines[name])
    return cfg
