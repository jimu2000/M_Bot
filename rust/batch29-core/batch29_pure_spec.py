#!/usr/bin/env python3
"""Reconstructed pure-logic spec: oci/console + console_rescue (VERSION 3.42).
Mirror of老大 spec text; ambiguities noted in SPEC.md. Synthetic keys only.
"""

CREATE_FIELDS = ["id", "connection-string", "fingerprint",
                 "service-host-key-fingerprint", "lifecycle-state"]
LIST_FIELDS = ["id", "instance-id", "connection-string",
               "lifecycle-state", "time-created"]

STEP_IDS = ["preflight", "create_console", "reboot", "intercept_uefi",
            "enter_efi_shell", "config_network", "download_netboot",
            "boot_single_user"]
CONFIRM_STEPS = {"reboot", "boot_single_user"}
MANUAL_STEPS = {"enter_efi_shell", "boot_single_user"}

TITLES_ZH = {
    "preflight": "前置检查",
    "create_console": "创建串行控制台连接并接入终端",
    "reboot": "重启实例",
    "intercept_uefi": "拦截 UEFI（抢按 ESC）",
    "enter_efi_shell": "进入 EFI Shell",
    "config_network": "EFI Shell 配网（DHCP + 测通）",
    "download_netboot": "下载并启动 netboot.xyz",
    "boot_single_user": "改 GRUB 进单用户模式",
}
TITLES_EN = {
    "preflight": "Pre-checks",
    "create_console": "Create console connection and attach",
    "reboot": "Reboot instance",
    "intercept_uefi": "Intercept UEFI (press ESC)",
    "enter_efi_shell": "Enter the EFI Shell",
    "config_network": "Configure network in EFI Shell",
    "download_netboot": "Download and boot netboot.xyz",
    "boot_single_user": "Edit GRUB to boot single-user",
}

MARKERS = {
    "boot": ["Press ESC", "Press Esc", "Boot Manager",
             "UEFI Interactive Shell", "EFI Shell", "Shell>",
             "Boot Option", "Entering Setup"],
    "efi": ["Shell>"],
    "ping": ["bytes from", "Reply from", "0% packet loss", "0% loss"],
    "netboot": ["netboot.xyz", "Netboot", "iPXE"],
}


def _s(v):
    return "" if v is None else str(v)


def validate_rsa_key(text):
    s = _s(text).strip()
    if not s:
        return [False, "SSH 公钥为空"]
    ktype = s.split()[0]
    if ktype != "ssh-rsa":
        return [False,
                f"串行控制台只接受 RSA 密钥（ssh-rsa），当前密钥类型是 {ktype}，"
                "OCI 会报 400 Invalid ssh public key type。"
                "请用 ssh-keygen -t rsa 生成一把 RSA 密钥再试。"]
    return [True, s]


def resolve_key_path(explicit, env_value, home, exists):
    path = explicit or env_value or f"{home}/.ssh/id_rsa.pub"
    if not exists:
        return [False,
                f"串行控制台需要 RSA 公钥文件，未找到：{path}。"
                "请设环境变量 MBOT_CONSOLE_SSH_KEY_FILE 指向一把 RSA 公钥"
                "（ssh-keygen -t rsa 生成，ed25519 会被 OCI 拒绝）。"]
    return [True, path]


def simplify_console_create(created, detail):
    merged = dict(created) if isinstance(created, dict) else {}
    if isinstance(detail, dict):
        for k, v in detail.items():
            if v is not None:
                merged[k] = v
    return {f: merged.get(f) for f in CREATE_FIELDS}


def simplify_console_list(items):
    out = []
    for item in items if isinstance(items, list) else []:
        d = item if isinstance(item, dict) else {}
        out.append({f: d.get(f) for f in LIST_FIELDS})
    return out


def rescue_step_defs():
    return [{"id": s, "requires_confirm": s in CONFIRM_STEPS,
             "manual": s in MANUAL_STEPS} for s in STEP_IDS]


def rescue_step_title(step, lang):
    table = TITLES_EN if lang == "en" else TITLES_ZH
    return table.get(step, step)


def marker_match(kind, text):
    markers = MARKERS.get(kind)
    if not markers:
        return False
    t = _s(text)
    return any(m in t for m in markers)


def rescue_timeouts():
    return {"intercept": 120, "efi_shell": 600, "network": 120,
            "netboot": 300, "manual": 1800, "reboot_wait": 2}


def dispatch(op, inp):
    if op == "validate_rsa_key":
        return validate_rsa_key(inp.get("text"))
    if op == "resolve_key_path":
        return resolve_key_path(inp.get("explicit"), inp.get("env_value"),
                                inp.get("home"), inp.get("exists"))
    if op == "simplify_console_create":
        return simplify_console_create(inp.get("created"), inp.get("detail"))
    if op == "simplify_console_list":
        return simplify_console_list(inp.get("items"))
    if op == "rescue_step_defs":
        return rescue_step_defs()
    if op == "rescue_step_title":
        return rescue_step_title(inp.get("step"), inp.get("lang"))
    if op == "marker_match":
        return marker_match(inp.get("kind"), inp.get("text"))
    if op == "rescue_timeouts":
        return rescue_timeouts()
    raise ValueError(f"unknown op {op}")
