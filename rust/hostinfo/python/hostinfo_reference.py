#!/usr/bin/env python3
"""Reference semantics for hostinfo-logic (differential oracle).

`parse_os_version` / `_short_distro_name` mirror spec v3.9
`tgbot/os_version.py`; `parse_cpu_model` mirrors
`tgbot/cpu_model.py`. Cache/SSH/file IO is not ported.
`parse_host_info` has no single spec function: it is the combined
convenience op defined here (both parses in one request).
`short_distro_name` op: non-string/missing name -> None (the spec
function itself would raise on a non-string; the JSON schema
defines this instead).
"""
import re

UNKNOWN_MAX_LEN = 40


def _short_distro_name(name, distro_id):
    if not name:
        return None
    name = name.strip().strip('"').strip("'")
    if not name:
        return None
    lowered = name.lower()
    if "debian" in lowered:
        return "Debian"
    if "ubuntu" in lowered:
        return "Ubuntu"
    if "oracle" in lowered:
        return "Oracle Linux"
    if "rocky" in lowered:
        return "Rocky Linux"
    if "almalinux" in lowered:
        return "AlmaLinux"
    if "centos" in lowered:
        return "CentOS"
    if "fedora" in lowered:
        return "Fedora"
    if "alpine" in lowered:
        return "Alpine"
    if "arch" in lowered:
        return "Arch Linux"
    if "opensuse" in lowered:
        return "openSUSE"
    return name.split()[0]


def parse_os_version(text):
    if not text:
        return None
    text = str(text)
    debian_version = None
    if "---DEBIAN_VERSION---" in text:
        head, _, tail = text.partition("---DEBIAN_VERSION---")
        text = head
        debian_version = tail.strip().splitlines()
        debian_version = debian_version[0].strip() if debian_version else None
        if debian_version and not re.match(r"^\d+(\.\d+)*$", debian_version):
            debian_version = None
    fields = {}
    for line in text.splitlines():
        line = line.strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        fields[key.strip()] = value.strip().strip('"').strip("'")
    name = fields.get("NAME") or fields.get("PRETTY_NAME") or ""
    distro_id = (fields.get("ID") or "").lower()
    short = _short_distro_name(name, distro_id)
    if not short:
        return None
    if distro_id == "debian" or short == "Debian":
        version = debian_version or fields.get("VERSION_ID")
    else:
        version = fields.get("VERSION_ID")
    if version:
        version = version.strip()
        if not re.match(r"^\d+(\.\d+)*$", version):
            m = re.match(r"^(\d+(?:\.\d+)*)", version)
            version = m.group(1) if m else None
    if not version:
        pretty = fields.get("PRETTY_NAME") or ""
        pretty = pretty.strip().strip('"').strip("'")
        if pretty:
            pretty = " ".join(pretty.split())
            pretty = re.sub(r"\s*\([^)]*\)\s*$", "", pretty)
            return pretty[:UNKNOWN_MAX_LEN] or None
        return None
    result = f"{short} {version}"
    return result[:UNKNOWN_MAX_LEN]


def parse_cpu_model(text):
    if not text:
        return None
    value = None
    for line in str(text).splitlines():
        if ":" in line:
            value = line.split(":", 1)[1].strip()
            if value:
                break
    if not value:
        return None
    value = " ".join(value.replace("(R)", "").replace("(r)", "").split())
    if not value:
        return None
    tokens = value.split()
    if tokens[:2] == ["AMD", "EPYC"] and len(tokens) >= 3:
        return " ".join(tokens[:3])
    if tokens[:1] == ["Ampere"] and len(tokens) >= 2:
        return " ".join(tokens[:2])
    if tokens[:1] == ["Intel"] and len(tokens) >= 4:
        return " ".join(tokens[:4])
    if value == "Neoverse-N1":
        return "Ampere Altra"
    return value[:UNKNOWN_MAX_LEN]


def handle(req):
    op = req.get("op")
    if op == "parse_os_version":
        return {"os_version": parse_os_version(req.get("text"))}
    if op == "parse_cpu_model":
        return {"cpu_model": parse_cpu_model(req.get("text"))}
    if op == "short_distro_name":
        name = req.get("name")
        distro_id = req.get("distro_id")
        return {"short_name": _short_distro_name(
            name if isinstance(name, str) else None,
            distro_id if isinstance(distro_id, str) else "")}
    if op == "parse_host_info":
        return {"os_version": parse_os_version(req.get("os_text")),
                "cpu_model": parse_cpu_model(req.get("cpu_text"))}
    if op == "cpu_error_labels":
        error = req.get("error")
        if not error or not isinstance(error, str):
            return {"zh": None, "en": None}
        return {"zh": f"CPU 型号：检测失败（{error}）",
                "en": f"CPU model: detection failed ({error})"}
    raise AssertionError(op)
