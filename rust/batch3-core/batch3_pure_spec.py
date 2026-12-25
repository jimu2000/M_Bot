#!/usr/bin/env python3
"""Reconstructed Python spec: paid_profiles + boot_form pure logic (VERSION 3.42).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
"""
import json
import sys

SHAPE_A1_FLEX = "VM.Standard.A1.Flex"
SHAPE_E2_MICRO = "VM.Standard.E2.1.Micro"


def normalize_paid(data):
    if isinstance(data, dict) and isinstance(data.get("paid"), list):
        return sorted({str(p) for p in data["paid"] if p})
    return []


def set_paid(current, profile, paid):
    s = set(current or [])
    if paid:
        s.add(profile)
    else:
        s.discard(profile)
    return [sorted(s), paid]


def is_paid(current, profile):
    return profile in set(current or [])


def parse_int(raw, what):
    try:
        return [int(str(raw).strip()), None]
    except (TypeError, ValueError):
        return [None, f"{what}应为整数"]


def resolve_shape(form):
    cpu = (form or {}).get("cpu")
    if cpu is None:
        return [None, None]
    if cpu == "arm":
        return [SHAPE_A1_FLEX, None]
    if cpu == "amd":
        return [SHAPE_E2_MICRO, None]
    if cpu == "intel":
        return [SHAPE_E2_MICRO, "免费层无 Intel 机型，已按 E2.1.Micro（AMD）创建"]
    return [cpu, None]


def resolve_arch(form):
    return "aarch64" if (form or {}).get("cpu") == "arm" else "x86_64"


def image_region(image_id):
    if not isinstance(image_id, str):
        return None
    parts = image_id.split(".")
    if len(parts) >= 4 and parts[:3] == ["ocid1", "image", "oc1"]:
        region = parts[3].lower()
        return region or None
    return None


def _delays(form):
    return sorted((form or {}).get("delays") or [])


def resolve_delay(form):
    d = _delays(form)
    if not d:
        return [None, None]
    return [d[0], d[-1]]


def region_of_availability_domain(ad):
    if not ad:
        return None
    seg = str(ad).rsplit(":", 1)[-1]
    pos = seg.rfind("-AD-")
    if pos <= 0:
        return None
    return seg[:pos].lower()


def generate_display_name(shape, ocpus, memory_gb, now_date, now_timestamp):
    if shape == SHAPE_A1_FLEX:
        return f"ARM_{now_date}"
    if shape == SHAPE_E2_MICRO:
        return f"AMD_{now_date}"
    # Original: str.replace removes every occurrence of both
    # substrings (not prefix-only, not once). now_timestamp must be
    # caller-formatted %Y%m%d-%H%M%S.
    short = (shape or "vm").replace("VM.Standard.", "").replace("BM.Standard.", "")
    short = short.lower().replace(".", "-").replace("_", "-")[:20]
    return f"bot-{short}-{ocpus}c{memory_gb}g-{now_timestamp}"


def normalize_script(script):
    s = (script or "").strip()
    if not s:
        return ""
    if s.startswith("#!") or s.startswith("#cloud-config"):
        return s
    return "#!/bin/bash\n" + s


def cpu_label(form):
    cpu = (form or {}).get("cpu")
    if cpu is None:
        return None
    return {"arm": "ARM（A1.Flex）", "amd": "AMD（E2.1.Micro）",
            "intel": "INTEL（→E2.1.Micro）"}.get(cpu, cpu)


def os_label(form):
    os_ = (form or {}).get("os")
    if os_ is None:
        return None
    if os_ == "ubuntu":
        return "Ubuntu 24.04"
    if os_ == "centos":
        return "CentOS（→Oracle Linux）"
    return "自定义镜像 …" + str(os_)[-4:]


def ssh_key_display(public_key, use_bot_key):
    if public_key:
        parts = str(public_key).split()
        ktype = parts[0] if parts else "?"
        tail = parts[1][-4:] if len(parts) > 1 else ""
        return f"已设置（{ktype}，…{tail}）"
    if use_bot_key:
        return "使用机器人公钥"
    return "不用公钥"


def delay_label(form):
    d = _delays(form)
    if not d:
        return "未选（默认 25±5 秒）"
    if len(d) == 1:
        return f"固定 {d[0]} 秒"
    return f"区间 {d[0]}–{d[-1]} 秒随机"


def pubip_display(form):
    form = form or {}
    mode = form.get("mode")
    if mode == "reserved_existing":
        addr = form.get("reserved_ip_address") or form.get("reserved_ip_id") or "?"
        return f"保留 IP {addr}"
    if mode == "reserved_new":
        return "新建保留 IP"
    if mode is None:
        public_ip = form.get("public_ip", form.get("assign_public_ip", True))
        if not public_ip:
            return "无"
    return "临时 IP（自动分配）"


OPS = {
    "normalize_paid": lambda i: normalize_paid(i.get("data")),
    "set_paid": lambda i: set_paid(i.get("current"), i.get("profile"), i.get("paid")),
    "is_paid": lambda i: is_paid(i.get("current"), i.get("profile")),
    "parse_int": lambda i: parse_int(i.get("raw"), i.get("what")),
    "resolve_shape": lambda i: resolve_shape(i.get("form")),
    "resolve_arch": lambda i: resolve_arch(i.get("form")),
    "image_region": lambda i: image_region(i.get("image_id")),
    "resolve_delay": lambda i: resolve_delay(i.get("form")),
    "region_of_availability_domain": lambda i: region_of_availability_domain(i.get("ad")),
    "generate_display_name": lambda i: generate_display_name(
        i.get("shape"), i.get("ocpus"), i.get("memory_gb"),
        i.get("now_date"), i.get("now_timestamp")),
    "normalize_script": lambda i: normalize_script(i.get("script")),
    "cpu_label": lambda i: cpu_label(i.get("form")),
    "os_label": lambda i: os_label(i.get("form")),
    "ssh_key_display": lambda i: ssh_key_display(i.get("public_key"), i.get("use_bot_key")),
    "delay_label": lambda i: delay_label(i.get("form")),
    "pubip_display": lambda i: pubip_display(i.get("form")),
}


def dispatch(op, inp):
    return OPS[op](inp or {})


if __name__ == "__main__":
    req = json.load(sys.stdin)
    print(json.dumps(dispatch(req["op"], req.get("input")), ensure_ascii=False))
