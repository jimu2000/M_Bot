#!/usr/bin/env python3
"""batch115 pure spec: tgbot/boot_form (VERSION 3.56), reconstructed.

Synthetic forms/images/presets only; fake public keys, password only
presence/length, time is an input. Side effects are calls/logs markers.
Ambiguities recorded in SPEC.md.
"""
import json
import re
from datetime import datetime, timedelta, timezone

VERSION = "3.56"
TZ_OFFSET_HOURS = 8
SHAPES = {"arm": "VM.Standard.A1.Flex", "amd": "VM.Standard.E2.1.Micro",
          "intel": "VM.Standard.E4.Flex"}
OPTIONS = {
    "cpu": ["arm", "amd", "intel", "custom"],
    "os": ["ubuntu", "centos", "oracle", "custom"],
    "ocpus": [1, 2, 3, 4],
    "mem": [6, 12, 18, 24],
    "disk": [50, 100, 150, 200],
    "count": [1, 2, 3, 4, 5, 10],
    "delay": [0, 5, 10, 20, 30, 60],
    "key": ["none", "paste", "generate", "use"],
    "root": ["none", "password", "cloud-config"],
    "pubip": ["yes", "no", "reserved", "new", "ephemeral"],
    "sshport": [22, 16789],
}
ROW_KEYS = ["cpu", "os", "ocpus", "mem", "disk", "count", "delay", "key",
            "root", "pubip", "ipv6", "script", "dd", "sec", "dpl", "sshport"]
SINGLE_ROWS = ["cpu", "os"]
BINARY_ROWS = ["ipv6", "dd", "sec", "dpl"]
DD_DISABLED_ROWS = ["os", "script"]
RANGES = {"ocpus": [1, 80], "mem": [1, 1024], "disk": [50, 200],
          "count": [1, 10], "sshport": [1, 65535], "delay": [0, 3600]}
DELAY_MAX = 2
SCRIPT_MAX = 65536
OL_ENV = ["MBOT_IMAGE_ORACLE", "OCI_IMAGE_ORACLE"]
OL_PLACEHOLDERS = ["ocid1.image.oc1..placeholder", "placeholder"]
STARTUP_PATH = "/usr/local/bin/mbot-startup.sh"
SHAPE_REGEX = r"^VM\.Standard\.[A-Za-z0-9]+(\.[A-Za-z0-9]+)*$"
DEFAULT_SSH_PORT = 16789
DEFAULT_DISK = 50

LABELS = {
    "zh": {
        "cpu": {"arm": "ARM (A1)", "amd": "AMD (E2)", "intel": "Intel (E4)",
                "custom": "自定义"},
        "os": {"ubuntu": "Ubuntu", "centos": "CentOS", "oracle": "Oracle Linux",
               "custom": "自定义镜像"},
        "key": {"none": "无密钥", "paste": "粘贴公钥", "generate": "生成密钥",
                "use": "使用已有密钥"},
        "root": {"none": "无 root 密码", "password": "root 密码",
                 "cloud-config": "cloud-config"},
        "pubip": {"yes": "分配公网 IP", "no": "无公网 IP", "reserved": "保留 IP",
                  "new": "新建保留 IP", "ephemeral": "临时公网 IP"},
        "delay": {"0": "立即", "5": "5 秒", "10": "10 秒", "20": "20 秒",
                  "30": "30 秒", "60": "60 秒"},
        "row": {"cpu": "CPU", "os": "系统", "ocpus": "核数", "mem": "内存(GB)",
                "disk": "硬盘(GB)", "count": "数量", "delay": "延迟", "key": "密钥",
                "root": "root", "pubip": "公网 IP", "ipv6": "IPv6", "script": "脚本",
                "dd": "DD", "sec": "安全加固", "dpl": "部署", "sshport": "SSH 端口"},
    },
    "en": {
        "cpu": {"arm": "ARM (A1)", "amd": "AMD (E2)", "intel": "Intel (E4)",
                "custom": "Custom"},
        "os": {"ubuntu": "Ubuntu", "centos": "CentOS", "oracle": "Oracle Linux",
               "custom": "Custom image"},
        "key": {"none": "No key", "paste": "Paste public key",
                "generate": "Generate key", "use": "Use existing key"},
        "root": {"none": "No root password", "password": "Root password",
                 "cloud-config": "cloud-config"},
        "pubip": {"yes": "Public IP", "no": "No public IP", "reserved": "Reserved IP",
                  "new": "New reserved IP", "ephemeral": "Ephemeral public IP"},
        "delay": {"0": "Immediate", "5": "5s", "10": "10s", "20": "20s",
                  "30": "30s", "60": "60s"},
        "row": {"cpu": "CPU", "os": "OS", "ocpus": "OCPUs", "mem": "Memory (GB)",
                "disk": "Disk (GB)", "count": "Count", "delay": "Delay", "key": "Key",
                "root": "root", "pubip": "Public IP", "ipv6": "IPv6", "script": "Script",
                "dd": "DD", "sec": "Security hardening", "dpl": "Deploy",
                "sshport": "SSH port"},
    },
}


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


def to_int(v):
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        s = v.strip()
        try:
            return int(s)
        except ValueError:
            try:
                return int(float(s))
            except ValueError:
                return None
    return None


def lang_of(v):
    return "en" if ss(v).strip().lower().startswith("en") else "zh"


def base_form(dd_enabled=True):
    return {"cpu": "arm", "os": "ubuntu", "shape": None, "image_id": None,
            "image_prefix": None, "ocpus": 1, "mem": 6, "disk": DEFAULT_DISK,
            "count": 1, "delays": [20], "key_mode": "none", "public_key": None,
            "key_name": None, "root_mode": "password", "pubip": "yes",
            "reserved_ip_id": None, "ipv6": False, "script": None,
            "dd": bool(dd_enabled), "sec": True, "dpl": False,
            "ssh_port": DEFAULT_SSH_PORT, "target_cpu": None, "note": ""}


def shape_for(form):
    cpu = ss(form.get("cpu"))
    if cpu == "custom":
        return form.get("shape")
    return SHAPES.get(cpu)


def arch_for(form):
    cpu = ss(form.get("cpu"))
    if cpu == "arm":
        return "aarch64"
    if cpu in ("amd", "intel"):
        return "x86_64"
    shape = ss(form.get("shape"))
    return "aarch64" if ".A1." in shape else "x86_64"


def image_region_of(image_id):
    s = ss(image_id).strip()
    parts = s.split(".")
    if len(parts) >= 5 and parts[0] == "ocid1" and parts[3]:
        return parts[3].lower()
    return None


def is_placeholder(v):
    s = ss(v).strip()
    return (not s) or s in OL_PLACEHOLDERS or s.endswith("placeholder")


def deploy_parts(deploy):
    d = dct(deploy)
    images = dct(d.get("images"))
    return {"ad": get(d, "ad", "availability_domain"),
            "subnet_id": get(d, "subnet_id", "subnet"),
            "images": images}


def resolve_image(form, deploy, region, cli, compartment, lookup, error_stage):
    """Returns (image_id, error, calls)."""
    os_name = ss(form.get("os"))
    if not os_name:
        return None, "请先选择系统", []
    if os_name == "custom":
        image_id = form.get("image_id")
        if not ss(image_id).strip():
            return None, "请填写自定义镜像 ID", []
        return image_id, None, []
    images = deploy_parts(deploy)["images"]
    if os_name == "ubuntu":
        arch = arch_for(form)
        key = "ubuntu_arm" if arch == "aarch64" else "ubuntu_amd"
        image_id = get(images, key, "ubuntu")
        if is_placeholder(image_id) or (
                region and image_region_of(image_id)
                and image_region_of(image_id) != ss(region).strip().lower()):
            calls = [{"call": "lookup_image", "os": "ubuntu", "arch": arch,
                      "region": region, "cli": cli, "compartment": compartment}]
            if error_stage == "lookup":
                return None, "镜像查询失败", calls
            found = get(dct(lookup), "image_id", "id")
            if ss(found).strip():
                return found, None, calls
            if is_placeholder(image_id):
                return None, "Ubuntu 镜像未配置", calls
            return None, "镜像区域不一致且查询无结果", calls
        return image_id, None, []
    if os_name in ("centos", "oracle"):
        image_id = images.get(os_name)
        if is_placeholder(image_id):
            return None, f"{os_name} 镜像环境变量未配置（{OL_ENV[0]}）", []
        return image_id, None, []
    return None, f"未知系统：{os_name}", []


def ad_region_of(ad):
    s = ss(ad).strip()
    if not s:
        return None
    tail = s.split(":")[-1]
    m = re.match(r"^(.*)-AD-\d+$", tail, re.IGNORECASE)
    if m:
        return m.group(1).lower()
    return tail.lower() or None


def mismatch_text(ad, region, profile):
    ar = ad_region_of(ad)
    r = ss(region).strip().lower()
    if ar and r and ar != r:
        return f"可用域区域 {ar} 与所选区域 {r} 不一致（profile={ss(profile) or 'DEFAULT'}）"
    return None


def delays_of(form):
    raw = form.get("delays")
    if isinstance(raw, list):
        out = []
        for v in raw:
            iv = to_int(v)
            if iv is not None:
                out.append(iv)
        return out
    iv = to_int(raw)
    return [iv] if iv is not None else []


def spec_of(form):
    if ss(form.get("cpu")) == "amd":
        return 1, 1
    ocpus = to_int(form.get("ocpus"))
    mem = to_int(form.get("mem"))
    return (ocpus if ocpus is not None else 1, mem if mem is not None else 6)


def validate(form, deploy, region, profile, cli, compartment, error_stage,
             password_present):
    """Returns (error, stage, image_id, calls). First error wins."""
    cpu = ss(form.get("cpu"))
    if not cpu:
        return "请先选择 CPU", "cpu", None, []
    if cpu not in OPTIONS["cpu"]:
        return f"未知 CPU：{cpu}", "cpu", None, []
    if cpu == "custom" and not re.match(SHAPE_REGEX, ss(form.get("shape"))):
        return "自定义 shape 格式不正确", "cpu", None, []
    os_name = ss(form.get("os"))
    if not os_name:
        return "请先选择系统", "os", None, []
    image_id, err, calls = resolve_image(form, deploy, region, cli,
                                         compartment, None, error_stage)
    if err:
        return err, "image", None, calls
    if cpu != "amd":
        ocpus, mem = spec_of(form)
        if ocpus < 1:
            return "核数必须大于 0", "ocpus", None, calls
        if mem < 1:
            return "内存必须大于 0", "mem", None, calls
        if cpu == "arm" and (ocpus > 4 or mem > 24):
            return "A1 免费额度上限为 4 核 / 24GB", "quota", None, calls
    disk = to_int(form.get("disk"))
    if disk is None or not (RANGES["disk"][0] <= disk <= RANGES["disk"][1]):
        return "硬盘范围为 50-200GB", "disk", None, calls
    count = to_int(form.get("count"))
    if count is None or not (RANGES["count"][0] <= count <= RANGES["count"][1]):
        return "数量范围为 1-10", "count", None, calls
    if ss(form.get("pubip")) == "reserved" and not ss(form.get("reserved_ip_id")).strip():
        return "请选择保留 IP", "reserved", None, calls
    delays = delays_of(form)
    if len(delays) > DELAY_MAX:
        return "最多选择 2 个延迟", "delay", None, calls
    for dv in delays:
        if not (RANGES["delay"][0] <= dv <= RANGES["delay"][1]):
            return "延迟范围为 0-3600 秒", "delay", None, calls
    key_mode = ss(form.get("key_mode")) or "none"
    root_mode = ss(form.get("root_mode")) or "none"
    if key_mode == "none" and root_mode == "none":
        return "无密钥时必须设置 root 密码", "root", None, calls
    script = dct(form.get("script"))
    if root_mode == "cloud-config" and not ss(script.get("content")).lstrip().startswith("#cloud-config"):
        return "cloud-config 模式需要 cloud-config 脚本", "root", None, calls
    if truthy(form.get("dd")) and root_mode != "password" and not truthy(password_present):
        return "DD 模式需要 root 密码", "root", None, calls
    ssh_port = to_int(form.get("ssh_port"))
    if ssh_port is None or not (1 <= ssh_port <= 65535):
        return "SSH 端口范围为 1-65535", "sshport", None, calls
    parts = deploy_parts(deploy)
    if deploy:
        if not ss(parts["ad"]).strip():
            return "未配置可用域（AD）", "ad", None, calls
        if not ss(parts["subnet_id"]).strip():
            return "未配置子网", "subnet", None, calls
    if key_mode == "use" and not ss(form.get("key_name")).strip():
        return "请选择已有密钥", "key", None, calls
    if key_mode == "paste":
        if not ss(form.get("public_key")).strip():
            return "请粘贴公钥", "key", None, calls
        if error_stage == "validate":
            return "公钥校验失败", "key", None, calls
    mm = mismatch_text(parts["ad"], region, profile)
    if mm:
        return mm, "region", None, calls
    return None, None, image_id, calls


def beijing_date(now):
    ts = to_int(now)
    if ts is None and isinstance(now, str):
        try:
            dt = datetime.fromisoformat(now.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            ts = int(dt.timestamp())
        except ValueError:
            ts = None
    if ts is None:
        ts = 0
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) + timedelta(hours=TZ_OFFSET_HOURS)
    return dt


def display_name(form, now):
    cpu = ss(form.get("cpu"))
    dt = beijing_date(now)
    date = dt.strftime("%Y-%m-%d")
    if cpu == "amd":
        return f"AMD_{date}"
    if cpu == "arm":
        return f"ARM_{date}"
    ocpus, mem = spec_of(form)
    shape = ss(shape_for(form)) or "custom"
    short = shape.split(".")[-2] if shape.count(".") >= 2 else shape
    return f"{short}_{ocpus}C{mem}G_{dt.strftime('%Y%m%d')}"


def normalize_script_text(content):
    s = ss(content).strip("\n")
    if not s.strip():
        return ""
    if s.lstrip().startswith("#cloud-config") or s.startswith("#!"):
        out = s
    else:
        out = "#!/bin/bash\n" + s
    return out if out.endswith("\n") else out + "\n"


def password_cloud(password_present):
    if not truthy(password_present):
        return ""
    return ("#cloud-config\nchpasswd:\n  list: |\n"
            "    root:<root-password>\n  expire: false\n"
            "ssh_pwauth: true\n")


def build_user_data(password_present, script, dd, ssh_port, public_key_present):
    content = ss(dct(script).get("content")) if isinstance(script, dict) else ss(script)
    normalized = normalize_script_text(content)
    port = to_int(ssh_port)
    # Out-of-range ports fall back to the default, like a missing value:
    # never emit an sshd Port outside 1..=65535.
    if port is None or not 1 <= port <= 65535:
        port = DEFAULT_SSH_PORT
    if normalized.lstrip().startswith("#cloud-config"):
        out = normalized
        if truthy(password_present) and "chpasswd" not in out:
            out += ("chpasswd:\n  list: |\n    root:<root-password>\n"
                    "  expire: false\nssh_pwauth: true\n")
        return out
    lines = ["#cloud-config"]
    if truthy(password_present):
        lines += ["chpasswd:", "  list: |", "    root:<root-password>",
                  "  expire: false", "ssh_pwauth: true"]
    # Single top-level write_files list: a second write_files key would
    # shadow the first under YAML duplicate-key semantics, dropping the
    # sshd Port / authorized_keys entries when dd and a script combine.
    write_files = []
    if truthy(dd):
        write_files += ["  - path: /etc/ssh/sshd_config.d/99-mbot.conf",
                        "    content: |", f"      Port {port}",
                        "      PasswordAuthentication yes"]
        if truthy(public_key_present):
            write_files += ["  - path: /root/.ssh/authorized_keys",
                            "    content: |", "      <public-key>"]
    if normalized:
        write_files += [f"  - path: {STARTUP_PATH}",
                        "    permissions: '0755'", "    content: |"]
        write_files += ["      " + ln
                        for ln in normalized.rstrip("\n").split("\n")]
    if write_files:
        lines += ["write_files:"] + write_files
    if normalized:
        lines += ["runcmd:", f"  - bash {STARTUP_PATH}"]
    if len(lines) == 1:
        return ""
    return "\n".join(lines) + "\n"


def row_value(form, row):
    return {"cpu": form.get("cpu"), "os": form.get("os"),
            "ocpus": form.get("ocpus"), "mem": form.get("mem"),
            "disk": form.get("disk"), "count": form.get("count"),
            "delay": delays_of(form), "key": form.get("key_mode"),
            "root": form.get("root_mode"), "pubip": form.get("pubip"),
            "ipv6": truthy(form.get("ipv6")),
            "script": dct(form.get("script")).get("name"),
            "dd": truthy(form.get("dd")), "sec": truthy(form.get("sec")),
            "dpl": truthy(form.get("dpl")),
            "sshport": form.get("ssh_port")}.get(row)


def value_label(row, value, lang):
    table = LABELS[lang].get(row, {})
    if row == "delay":
        vals = value if isinstance(value, list) else []
        if not vals:
            return "立即" if lang == "zh" else "Immediate"
        return "、".join(table.get(ss(v), f"{ss(v)} 秒" if lang == "zh" else f"{ss(v)}s")
                         for v in sorted(vals))
    if row in BINARY_ROWS:
        return ("开" if truthy(value) else "关") if lang == "zh" else \
            ("On" if truthy(value) else "Off")
    if value is None or ss(value) == "":
        return "未选" if lang == "zh" else "Not selected"
    return table.get(ss(value), ss(value))


def is_selected(form, row, value):
    cur = row_value(form, row)
    if row == "delay":
        return to_int(value) in delays_of(form)
    if row in BINARY_ROWS:
        return truthy(cur) == truthy(value)
    return ss(cur) == ss(value)


# ---- ops ----

def op_constants(inp):
    return {"ok": True, "version": VERSION, "tz_offset_hours": TZ_OFFSET_HOURS,
            "shapes": SHAPES, "options": OPTIONS, "row_keys": ROW_KEYS,
            "single_rows": SINGLE_ROWS, "binary_rows": BINARY_ROWS,
            "dd_disabled_rows": DD_DISABLED_ROWS, "ranges": RANGES,
            "delay_max": DELAY_MAX, "script_max": SCRIPT_MAX,
            "ol_env": OL_ENV, "ol_placeholders": OL_PLACEHOLDERS,
            "startup_path": STARTUP_PATH, "shape_regex": SHAPE_REGEX,
            "default_ssh_port": DEFAULT_SSH_PORT, "default_disk": DEFAULT_DISK}


def op_deploy_config(inp):
    env = dct(inp.get("env"))
    image_ids = dct(inp.get("image_ids"))
    region = ss(inp.get("region")).strip()
    profile = ss(inp.get("profile")).strip() or "DEFAULT"
    plan = dct(inp.get("plan"))
    discovered = dct(inp.get("discovered"))
    plan_entry = dct(dct(plan.get(region)).get(profile)) or dct(plan.get(f"{region}|{profile}"))
    fields = {"ad": ["ad", "availability_domain", "MBOT_AD", "OCI_AD"],
              "subnet_id": ["subnet_id", "subnet", "MBOT_SUBNET_ID", "OCI_SUBNET_ID"]}
    deploy, source = {}, {}
    for field, keys in fields.items():
        val = get(plan_entry, *keys[:2])
        src = "plan"
        if not ss(val).strip():
            val = get(env, *keys)
            src = "env"
        if not ss(val).strip():
            val = get(discovered, *keys[:2])
            src = "discovered"
        if ss(val).strip():
            deploy[field] = val
            source[field] = src
        else:
            deploy[field] = None
            source[field] = "missing"
    images, image_source = {}, {}
    for key in ["ubuntu_arm", "ubuntu_amd", "centos", "oracle"]:
        val = dct(plan_entry.get("images")).get(key)
        src = "plan"
        if is_placeholder(val):
            val = image_ids.get(key)
            src = "image_ids"
        if is_placeholder(val):
            val = get(env, f"MBOT_IMAGE_{key.upper()}", f"OCI_IMAGE_{key.upper()}")
            src = "env"
        if is_placeholder(val):
            val = dct(discovered.get("images")).get(key)
            src = "discovered"
        if is_placeholder(val):
            images[key] = None
            image_source[key] = "missing"
        else:
            images[key] = val
            image_source[key] = src
    deploy["images"] = images
    source["images"] = image_source
    missing = [f for f in ["ad", "subnet_id"] if source[f] == "missing"]
    missing += [f"images.{k}" for k, v in image_source.items() if v == "missing"]
    return {"ok": True, "deploy": deploy, "source": source, "missing": missing,
            "region": region or None, "profile": profile}


def _form_op(form):
    return {"ok": True, "form": form}


def op_new_boot_form(inp):
    return _form_op(base_form(truthy(get(inp, "dd_enabled")) if "dd_enabled" in inp else True))


def op_user_boot_form(inp):
    form = base_form(truthy(inp["dd_enabled"]) if "dd_enabled" in inp else True)
    saved = dct(get(inp, "saved", "defaults"))
    for k, v in saved.items():
        if k in form:
            form[k] = v
    if "dd_enabled" in inp and not truthy(inp["dd_enabled"]):
        form["dd"] = False
    return _form_op(form)


def op_amd_boot_form(inp):
    form = base_form(truthy(inp["dd_enabled"]) if "dd_enabled" in inp else True)
    form.update({"cpu": "amd", "os": "ubuntu", "ocpus": 1, "mem": 1})
    return _form_op(form)


def op_parse_boot_int(inp):
    raw = inp.get("raw")
    default = to_int(inp.get("default"))
    val = to_int(raw)
    if val is None:
        return {"ok": False, "value": default, "error": "请输入整数"}
    return {"ok": True, "value": val, "error": None}


def op_toggle_boot_row(inp):
    form = dict(dct(inp.get("form")))
    row = ss(inp.get("row"))
    raw = inp.get("raw")
    dd_enabled = truthy(inp["dd_enabled"]) if "dd_enabled" in inp else True
    def fail(msg):
        return {"ok": False, "form": form, "error": msg, "changed": False}
    if row not in ROW_KEYS:
        return fail(f"未知行：{row}")
    if row == "dd" and not dd_enabled and raw is not False:
        return fail("DD 已禁用")
    if truthy(form.get("dd")) and row in DD_DISABLED_ROWS:
        return fail("DD 模式下不可修改此项")
    before = json.dumps(form, ensure_ascii=False, sort_keys=True, default=str)
    if row == "delay":
        val = to_int(raw)
        if val is None or not (RANGES["delay"][0] <= val <= RANGES["delay"][1]):
            return fail("延迟范围为 0-3600 秒")
        delays = delays_of(form)
        if val in delays:
            delays.remove(val)
        elif len(delays) >= DELAY_MAX:
            return fail("最多选择 2 个延迟")
        else:
            delays.append(val)
        form["delays"] = sorted(delays)
    elif row == "script":
        if raw is None:
            form["script"] = None
        else:
            form["script"] = {"name": ss(raw) or "startup.sh",
                              "content": ss(dct(form.get("script")).get("content"))}
    elif row == "key":
        val = ss(raw)
        if val not in OPTIONS["key"]:
            return fail(f"未知密钥方式：{val}")
        form["key_mode"] = val
        if val == "none":
            form["public_key"] = None
    elif row == "pubip":
        val = ss(raw)
        if val not in OPTIONS["pubip"]:
            return fail(f"未知公网 IP 方式：{val}")
        form["pubip"] = val
        if val != "reserved":
            form["reserved_ip_id"] = None
    elif row in BINARY_ROWS:
        key = {"ipv6": "ipv6", "dd": "dd", "sec": "sec", "dpl": "dpl"}[row]
        form[key] = (not truthy(form.get(key))) if raw is None else truthy(raw)
        if row == "dd" and form[key] and not dd_enabled:
            return fail("DD 已禁用")
    elif row in SINGLE_ROWS:
        val = ss(raw)
        if val not in OPTIONS[row]:
            return fail(f"未知选项：{val}")
        form[row] = None if ss(form.get(row)) == val else val
    elif row in ("disk", "sshport"):
        key = "disk" if row == "disk" else "ssh_port"
        default = DEFAULT_DISK if row == "disk" else DEFAULT_SSH_PORT
        val = default if raw is None else to_int(raw)
        if val is None:
            return fail("请输入整数")
        form[key] = val
    elif row in ("ocpus", "mem", "count"):
        val = to_int(raw)
        if val is None:
            return fail("请输入整数")
        form[row] = val
    elif row == "root":
        val = ss(raw)
        if val not in OPTIONS["root"]:
            return fail(f"未知 root 方式：{val}")
        form["root_mode"] = val
    after = json.dumps(form, ensure_ascii=False, sort_keys=True, default=str)
    return {"ok": True, "form": form, "error": None, "changed": before != after}


def op_custom_boot_value(inp):
    form = dict(dct(inp.get("form")))
    row = ss(inp.get("row"))
    text = ss(inp.get("text")).strip()
    def fail(msg):
        return {"ok": False, "form": form, "error": msg}
    if row == "shape":
        if not re.match(SHAPE_REGEX, text):
            return fail("shape 格式不正确")
        form["shape"] = text
        form["cpu"] = "custom"
    elif row == "image":
        if not text:
            return fail("请填写镜像 ID")
        form["image_id"] = text
        form["image_prefix"] = text[:30]
        form["os"] = "custom"
    elif row == "delay":
        val = to_int(text)
        if val is None or not (0 <= val <= 3600):
            return fail("延迟范围为 0-3600 秒")
        form["delays"] = [val]
    elif row in ("ocpus", "mem", "disk", "count", "sshport"):
        val = to_int(text)
        lo, hi = RANGES[row]
        if val is None or not (lo <= val <= hi):
            return fail(f"{row} 范围为 {lo}-{hi}")
        form["ssh_port" if row == "sshport" else row] = val
    elif row in ("note", "reserved_ip_id", "key_name", "target_cpu"):
        form[row] = text or None if row != "note" else text
    else:
        return fail(f"未知行：{row}")
    return {"ok": True, "form": form, "error": None}


def op_boot_script_upload(inp):
    form = dict(dct(inp.get("form")))
    content = ss(inp.get("content"))
    name = ss(inp.get("name")).strip() or "startup.sh"
    if len(content.encode("utf-8")) > SCRIPT_MAX:
        return {"ok": False, "form": form, "error": "脚本超过 65536 字节"}
    form["script"] = {"name": name, "content": content}
    return {"ok": True, "form": form, "error": None,
            "script": {"name": name, "length": len(content.encode("utf-8")),
                       "cloud_config": content.lstrip().startswith("#cloud-config")}}


def op_boot_ssh_key_paste(inp):
    form = dict(dct(inp.get("form")))
    text = ss(get(inp, "text", "public_key")).strip()
    if "PRIVATE KEY" in text:
        return {"ok": False, "form": form, "error": "拒绝私钥，请粘贴公钥"}
    if not text:
        return {"ok": False, "form": form, "error": "请粘贴公钥"}
    if ss(inp.get("error_stage")) == "validate" or inp.get("validate") is False:
        return {"ok": False, "form": form, "error": "公钥校验失败"}
    form["key_mode"] = "paste"
    form["public_key"] = text
    return {"ok": True, "form": form, "error": None,
            "calls": [{"call": "validate_public_key", "present": True}]}


def op_shape_note(inp):
    form = dct(inp.get("form")) or {"cpu": inp.get("cpu"), "shape": inp.get("shape")}
    cpu = ss(form.get("cpu"))
    notes = {"arm": "A1 免费额度：4 核 / 24GB", "amd": "E2.1.Micro 永久免费",
             "intel": "E4 Flex 按量计费", "custom": "自定义 shape"}
    return {"ok": True, "shape": shape_for(form), "cpu": cpu or None,
            "note": notes.get(cpu, "未选 CPU")}


def op_arch_for_shape(inp):
    form = dct(inp.get("form")) or {"cpu": inp.get("cpu"), "shape": inp.get("shape")}
    return {"ok": True, "arch": arch_for(form), "shape": shape_for(form)}


def op_image_region(inp):
    image_id = get(inp, "image_id", "id")
    return {"ok": True, "region": image_region_of(image_id),
            "placeholder": is_placeholder(image_id)}


def op_resolve_boot_image(inp):
    form = dct(inp.get("form"))
    image_id, err, calls = resolve_image(
        form, inp.get("deploy"), inp.get("region"), inp.get("cli"),
        inp.get("compartment"), inp.get("lookup"), ss(inp.get("error_stage")))
    return {"ok": err is None, "image_id": image_id, "error": err, "calls": calls,
            "arch": arch_for(form)}


def op_delay_summary(inp):
    delays = delays_of({"delays": inp.get("delays")}) if "delays" in inp \
        else delays_of(dct(inp.get("form")))
    lang = lang_of(inp.get("lang"))
    return {"ok": True, "delays": sorted(delays),
            "text": value_label("delay", sorted(delays), lang)}


def op_spec_for_form(inp):
    form = dct(inp.get("form"))
    ocpus, mem = spec_of(form)
    return {"ok": True, "ocpus": ocpus, "mem": mem, "shape": shape_for(form),
            "e2": ss(form.get("cpu")) == "amd"}


def op_ad_region(inp):
    ad = get(inp, "ad", "availability_domain")
    return {"ok": True, "region": ad_region_of(ad)}


def op_region_mismatch(inp):
    parts = deploy_parts(inp.get("deploy"))
    ad = get(inp, "ad") or parts["ad"]
    mm = mismatch_text(ad, inp.get("region"), inp.get("profile"))
    return {"ok": True, "mismatch": mm is not None, "error": mm,
            "ad_region": ad_region_of(ad)}


def op_validate_boot_form(inp):
    form = dct(inp.get("form"))
    err, stage, image_id, calls = validate(
        form, inp.get("deploy"), inp.get("region"), inp.get("profile"),
        inp.get("cli"), inp.get("compartment"), ss(inp.get("error_stage")),
        inp.get("password_present"))
    return {"ok": err is None, "valid": err is None, "error": err,
            "stage": stage, "image_id": image_id, "calls": calls}


def op_display_name(inp):
    form = dct(inp.get("form")) or {"cpu": inp.get("cpu"), "shape": inp.get("shape"),
                                    "ocpus": inp.get("ocpus"), "mem": inp.get("mem")}
    return {"ok": True, "name": display_name(form, inp.get("now"))}


def op_build_boot_preset(inp):
    form = dct(inp.get("form"))
    err, stage, image_id, calls = validate(
        form, inp.get("deploy"), inp.get("region"), inp.get("profile"),
        inp.get("cli"), inp.get("compartment"), ss(inp.get("error_stage")),
        inp.get("password_present"))
    if err:
        return {"ok": False, "preset": None, "error": err, "stage": stage,
                "calls": calls}
    ocpus, mem = spec_of(form)
    script = dct(form.get("script"))
    preset = {"name": display_name(form, inp.get("now")),
              "shape": shape_for(form), "cpu": form.get("cpu"),
              "os": form.get("os"), "image_id": image_id,
              "ocpus": ocpus, "mem": mem,
              "disk": to_int(form.get("disk")), "count": to_int(form.get("count")),
              "delays": sorted(delays_of(form)),
              "key_mode": ss(form.get("key_mode")) or "none",
              "public_key_present": bool(ss(form.get("public_key")).strip()),
              "key_name": form.get("key_name"),
              "root_mode": ss(form.get("root_mode")) or "none",
              "password_present": truthy(inp.get("password_present")),
              "pubip": ss(form.get("pubip")) or "yes",
              "reserved_ip_id": form.get("reserved_ip_id"),
              "ipv6": truthy(form.get("ipv6")),
              "script": ({"name": script.get("name") or "startup.sh",
                          "present": True} if script else None),
              "dd": truthy(form.get("dd")), "sec": truthy(form.get("sec")),
              "dpl": truthy(form.get("dpl")),
              "ssh_port": to_int(form.get("ssh_port")),
              "target_cpu": form.get("target_cpu"),
              "note": ss(form.get("note")),
              "region": inp.get("region"), "profile": inp.get("profile")}
    return {"ok": True, "preset": preset, "error": None, "calls": calls}


def op_form_from_preset(inp):
    preset = dct(inp.get("preset"))
    form = base_form(True)
    cpu = ss(preset.get("cpu"))
    if not cpu:
        shape = ss(preset.get("shape"))
        cpu = next((k for k, v in SHAPES.items() if v == shape),
                   "custom" if shape else "arm")
    form.update({
        "cpu": cpu, "os": preset.get("os") or "ubuntu",
        "shape": preset.get("shape") if cpu == "custom" else None,
        "image_id": preset.get("image_id"),
        "image_prefix": ss(preset.get("image_id"))[:30] or None,
        "ocpus": to_int(preset.get("ocpus")) or 1,
        "mem": to_int(preset.get("mem")) or 6,
        "disk": to_int(preset.get("disk")) or DEFAULT_DISK,
        "count": to_int(preset.get("count")) or 1,
        "delays": delays_of(preset) or [20],
        "key_mode": ss(preset.get("key_mode")) or "none",
        "public_key": None, "key_name": preset.get("key_name"),
        "root_mode": ss(preset.get("root_mode")) or "password",
        "pubip": ss(preset.get("pubip")) or "yes",
        "reserved_ip_id": preset.get("reserved_ip_id"),
        "ipv6": truthy(preset.get("ipv6")),
        "script": ({"name": dct(preset.get("script")).get("name") or "startup.sh",
                    "content": ""} if preset.get("script") else None),
        "dd": truthy(preset["dd"]) if "dd" in preset else True,
        "sec": truthy(preset["sec"]) if "sec" in preset else True,
        "dpl": truthy(preset.get("dpl")),
        "ssh_port": to_int(preset.get("ssh_port")) or DEFAULT_SSH_PORT,
        "target_cpu": preset.get("target_cpu"), "note": ss(preset.get("note"))})
    return {"ok": True, "form": form}


def op_root_password_shape(inp):
    return {"ok": True, "present": truthy(get(inp, "uuid_present", "present")),
            "length": 32, "charset": "hex", "source": "uuid4"}


def op_normalize_boot_script(inp):
    content = get(inp, "content", "script")
    if isinstance(content, dict):
        content = content.get("content")
    out = normalize_script_text(content)
    return {"ok": True, "text": out,
            "cloud_config": out.lstrip().startswith("#cloud-config"),
            "shebang": out.startswith("#!") and not out.lstrip().startswith("#cloud-config")}


def op_password_cloud_config(inp):
    out = password_cloud(inp.get("password_present"))
    return {"ok": True, "text": out, "present": bool(out)}


def op_build_boot_user_data(inp):
    out = build_user_data(inp.get("password_present"), inp.get("script"),
                          inp.get("dd"), inp.get("ssh_port"),
                          inp.get("public_key_present"))
    return {"ok": True, "text": out, "present": bool(out),
            "startup_path": STARTUP_PATH if STARTUP_PATH in out else None}


def op_boot_labels(inp):
    lang = lang_of(inp.get("lang"))
    return {"ok": True, "lang": lang,
            "labels": {row: LABELS[lang][row] for row in
                       ["cpu", "os", "key", "root", "pubip", "delay"]},
            "rows": LABELS[lang]["row"],
            "keys": {row: {v: f"boot.{row}.{v}" for v in LABELS[lang][row]}
                     for row in ["cpu", "os", "key", "root", "pubip", "delay"]}}


def op_format_boot_form(inp):
    form = dct(inp.get("form"))
    lang = lang_of(inp.get("lang"))
    title = "🖥 开机表单" if lang == "zh" else "🖥 Boot form"
    lines = [title]
    for row in ROW_KEYS:
        lines.append(f"{LABELS[lang]['row'][row]}：{value_label(row, row_value(form, row), lang)}"
                     if lang == "zh" else
                     f"{LABELS[lang]['row'][row]}: {value_label(row, row_value(form, row), lang)}")
    lines.append("点选下方按钮修改，确认后开机。" if lang == "zh"
                 else "Tap a button below to edit, then confirm to launch.")
    return {"ok": True, "text": "\n".join(lines), "lines": lines}


def option_label(form, row, value, lang):
    label = value_label(row, value, lang) if row != "delay" else \
        LABELS[lang]["delay"].get(ss(value), f"{ss(value)} 秒" if lang == "zh" else f"{ss(value)}s")
    if row in ("ocpus", "mem", "disk", "count", "sshport"):
        label = ss(value)
    return ("✅ " if is_selected(form, row, value) else "") + label


def op_boot_option_label(inp):
    form = dct(inp.get("form"))
    row = ss(inp.get("row"))
    lang = lang_of(inp.get("lang"))
    return {"ok": True, "label": option_label(form, row, inp.get("value"), lang),
            "selected": is_selected(form, row, inp.get("value")),
            "callback_data": f"bf:{row}:{ss(inp.get('value'))}"}


def op_custom_selected_label(inp):
    form = dct(inp.get("form"))
    row = ss(inp.get("row"))
    lang = lang_of(inp.get("lang"))
    custom = "自定义" if lang == "zh" else "Custom"
    detail = None
    if row == "cpu" and ss(form.get("cpu")) == "custom":
        detail = ss(form.get("shape"))
    elif row == "os" and ss(form.get("os")) == "custom":
        detail = ss(form.get("image_prefix")) or ss(form.get("image_id"))[:30]
    elif row in ("ocpus", "mem", "disk", "count", "sshport"):
        cur = row_value(form, row)
        if to_int(cur) is not None and to_int(cur) not in OPTIONS[row]:
            detail = ss(cur)
    label = f"✅ {custom}：{detail}" if detail else custom
    return {"ok": True, "label": label, "selected": detail is not None,
            "callback_data": f"bf:custom:{row}"}


def op_boot_form_keyboard(inp):
    form = dct(inp.get("form"))
    lang = lang_of(inp.get("lang"))
    dd_enabled = truthy(inp["dd_enabled"]) if "dd_enabled" in inp else True
    rows = []
    for row in ROW_KEYS:
        if row in BINARY_ROWS:
            if row == "dd" and not dd_enabled:
                continue
            rows.append([{"text": f"{LABELS[lang]['row'][row]}：{value_label(row, row_value(form, row), lang)}"
                          if lang == "zh" else
                          f"{LABELS[lang]['row'][row]}: {value_label(row, row_value(form, row), lang)}",
                          "callback_data": f"bf:{row}:toggle"}])
        elif row == "script":
            name = dct(form.get("script")).get("name")
            text = (f"脚本：{name}" if name else "上传脚本") if lang == "zh" else \
                (f"Script: {name}" if name else "Upload script")
            rows.append([{"text": text, "callback_data": "bf:script:upload"},
                         {"text": "清除" if lang == "zh" else "Clear",
                          "callback_data": "bf:script:none"}])
        else:
            rows.append([{"text": option_label(form, row, v, lang),
                          "callback_data": f"bf:{row}:{ss(v)}"}
                         for v in OPTIONS[row]])
    actions = [("oneclick", "一键开机", "One-click"), ("custom", "自定义", "Custom"),
               ("upload", "上传脚本", "Upload"), ("paste", "粘贴公钥", "Paste key"),
               ("generate", "生成密钥", "Generate"), ("confirm", "确认开机", "Confirm"),
               ("save", "保存预设", "Save preset")]
    label = {a: (zh if lang == "zh" else en) for a, zh, en in actions}
    rows.append([{"text": label["oneclick"], "callback_data": "bf:action:oneclick"},
                 {"text": label["custom"], "callback_data": "bf:action:custom"}])
    rows.append([{"text": label[a], "callback_data": f"bf:action:{a}"}
                 for a in ["upload", "paste", "generate"]])
    rows.append([{"text": label[a], "callback_data": f"bf:action:{a}"}
                 for a in ["confirm", "save"]])
    return {"ok": True, "rows": rows, "row_keys": ROW_KEYS}


def op_boot_preset_summary(inp):
    preset = dct(inp.get("preset"))
    lang = lang_of(inp.get("lang"))
    ok = truthy(inp["ok"]) if "ok" in inp else True
    reason = ss(inp.get("reason"))
    allowed = inp.get("allowed_models")
    lines = []
    if not ok:
        lines.append(f"❌ {reason}" if reason else "❌")
    name = ss(preset.get("name")) or "-"
    lines.append(f"名称：{name}" if lang == "zh" else f"Name: {name}")
    shape = ss(preset.get("shape")) or "-"
    lines.append(f"Shape：{shape}")
    lines.append(f"规格：{ss(preset.get('ocpus'))} 核 / {ss(preset.get('mem'))}GB"
                 if lang == "zh" else
                 f"Spec: {ss(preset.get('ocpus'))} OCPU / {ss(preset.get('mem'))}GB")
    lines.append(f"系统：{value_label('os', preset.get('os'), lang)}" if lang == "zh"
                 else f"OS: {value_label('os', preset.get('os'), lang)}")
    lines.append(f"硬盘：{ss(preset.get('disk'))}GB × {ss(preset.get('count'))}"
                 if lang == "zh" else
                 f"Disk: {ss(preset.get('disk'))}GB x {ss(preset.get('count'))}")
    lines.append(f"延迟：{value_label('delay', preset.get('delays') or [], lang)}"
                 if lang == "zh" else
                 f"Delay: {value_label('delay', preset.get('delays') or [], lang)}")
    lines.append(f"密钥：{value_label('key', preset.get('key_mode'), lang)}"
                 if lang == "zh" else
                 f"Key: {value_label('key', preset.get('key_mode'), lang)}")
    lines.append(f"root：{value_label('root', preset.get('root_mode'), lang)}")
    lines.append(f"公网 IP：{value_label('pubip', preset.get('pubip'), lang)}"
                 if lang == "zh" else
                 f"Public IP: {value_label('pubip', preset.get('pubip'), lang)}")
    lines.append(f"IPv6：{value_label('ipv6', preset.get('ipv6'), lang)}")
    script = dct(preset.get("script"))
    lines.append(f"脚本：{ss(script.get('name')) or '无'}" if lang == "zh"
                 else f"Script: {ss(script.get('name')) or 'None'}")
    lines.append(f"SSH 端口：{ss(preset.get('ssh_port'))}" if lang == "zh"
                 else f"SSH port: {ss(preset.get('ssh_port'))}")
    lines.append(f"DD：{value_label('dd', preset.get('dd'), lang)}"
                 f" 安全加固：{value_label('sec', preset.get('sec'), lang)}"
                 f" 部署：{value_label('dpl', preset.get('dpl'), lang)}" if lang == "zh"
                 else f"DD: {value_label('dd', preset.get('dd'), lang)}"
                 f" Security: {value_label('sec', preset.get('sec'), lang)}"
                 f" Deploy: {value_label('dpl', preset.get('dpl'), lang)}")
    if ss(preset.get("target_cpu")):
        lines.append(f"目标 CPU：{ss(preset.get('target_cpu'))}" if lang == "zh"
                     else f"Target CPU: {ss(preset.get('target_cpu'))}")
    if ss(preset.get("note")):
        lines.append(f"备注：{ss(preset.get('note'))}" if lang == "zh"
                     else f"Note: {ss(preset.get('note'))}")
    if isinstance(allowed, list):
        inside = shape in [ss(a) for a in allowed]
        lines.append("额度：免费额度内" if inside else "额度：不在允许模型列表"
                     ) if lang == "zh" else lines.append(
                     "Quota: within free tier" if inside else "Quota: model not allowed")
    return {"ok": ok, "text": "\n".join(lines), "lines": lines}


OPS = {
    "boot_form_constants": op_constants,
    "deploy_config": op_deploy_config,
    "new_boot_form": op_new_boot_form,
    "user_boot_form": op_user_boot_form,
    "amd_boot_form": op_amd_boot_form,
    "parse_boot_int": op_parse_boot_int,
    "toggle_boot_row": op_toggle_boot_row,
    "custom_boot_value": op_custom_boot_value,
    "boot_script_upload": op_boot_script_upload,
    "boot_ssh_key_paste": op_boot_ssh_key_paste,
    "shape_note": op_shape_note,
    "arch_for_shape": op_arch_for_shape,
    "image_region": op_image_region,
    "resolve_boot_image": op_resolve_boot_image,
    "delay_summary": op_delay_summary,
    "spec_for_form": op_spec_for_form,
    "ad_region": op_ad_region,
    "region_mismatch": op_region_mismatch,
    "validate_boot_form": op_validate_boot_form,
    "display_name_for_shape": op_display_name,
    "build_boot_preset": op_build_boot_preset,
    "form_from_preset": op_form_from_preset,
    "root_password_shape": op_root_password_shape,
    "normalize_boot_script": op_normalize_boot_script,
    "password_cloud_config": op_password_cloud_config,
    "build_boot_user_data": op_build_boot_user_data,
    "boot_labels": op_boot_labels,
    "format_boot_form": op_format_boot_form,
    "boot_option_label": op_boot_option_label,
    "custom_selected_label": op_custom_selected_label,
    "boot_form_keyboard": op_boot_form_keyboard,
    "boot_preset_summary": op_boot_preset_summary,
}
