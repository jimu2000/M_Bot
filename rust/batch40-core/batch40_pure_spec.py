"""batch40 pure spec: oci/tftp_server pure logic (VERSION 3.42).

Behaviour baseline for the Rust mirror. Bytes travel as int arrays.
Synthetic IP/OCID only. No network/file/env/time.
"""
import ipaddress
from datetime import datetime, timezone

FILES = ("netboot.xyz.efi", "netboot.xyz-arm64.efi")


def _bytes(value):
    """Coerce a JSON int array to bytes (mask 0xff; non-list -> empty)."""
    if not isinstance(value, list):
        return b""
    out = bytearray()
    for item in value:
        if isinstance(item, bool):
            out.append(1 if item else 0)
        elif isinstance(item, (int, float)):
            out.append(int(item) & 0xFF)
        else:
            out.append(0)
    return bytes(out)


def panel_security_list_id(value):
    text = str(value or "").strip()
    if not text or "xxxxxxxx" in text:
        return ""
    return text


def panel_region(value):
    panel_id = panel_security_list_id(value)
    if not panel_id:
        return None
    parts = panel_id.split(".")
    if len(parts) >= 4 and parts[0] == "ocid1" and parts[1] == "securitylist":
        return parts[3]
    return None


def in_allowlist(ip, allowlist):
    if not isinstance(ip, str):
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if not isinstance(allowlist, list):
        return False
    for entry in allowlist:
        if not isinstance(entry, str):
            continue
        try:
            net = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if addr.version == net.version and addr in net:
            return True
    return False


def error_packet(code, message):
    try:
        code_int = int(code)
    except (TypeError, ValueError):
        code_int = 0
    code_int &= 0xFFFF
    raw = str(message).encode("utf-8")
    return [0, 5, code_int >> 8, code_int & 0xFF] + list(raw) + [0]


def dispatch_packet(data):
    raw = _bytes(data)
    if len(raw) < 4:
        return ["ignore"]
    opcode = (raw[0] << 8) | raw[1]
    if opcode == 1:
        return ["rrq"]
    if opcode == 2:
        return ["error", 4, "TFTP 写操作不允许（本节点只读）"]
    return ["ignore"]


def rrq_decision(data, client_ip, allowlist, file_exists):
    raw = _bytes(data)
    parts = raw[2:].split(b"\x00")
    filename = parts[0].decode("utf-8", "ignore") if parts else ""
    mode = parts[1].decode("utf-8", "ignore").lower() if len(parts) > 1 else ""
    if not in_allowlist(client_ip, allowlist):
        return ["error", 2, "拒绝访问：你的 IP 不在本次 TFTP 允许来源里"]
    if mode != "octet":
        return ["error", 4, "只支持 octet 模式"]
    if filename not in FILES:
        return ["error", 1, "文件不存在：" + filename]
    if not file_exists:
        return ["error", 1, "文件不可读：" + filename]
    return ["serve", filename]


def data_packets(content):
    raw = _bytes(content)
    packets = []
    chunks = [raw[i:i + 512] for i in range(0, len(raw), 512)]
    if len(raw) % 512 == 0:
        chunks.append(b"")
    for idx, chunk in enumerate(chunks):
        block = (1 + idx) % 65536
        packets.append([0, 3, block >> 8, block & 0xFF] + list(chunk))
    return packets


def default_state():
    return {
        "enabled": False,
        "node_ip": None,
        "started_at": None,
        "expires_at": None,
        "auto_off_minutes": None,
        "allowed_source": None,
        "allowed_source_kind": None,
        "stop_after_run_id": None,
        "firewall": None,
        "operator": None,
        "history": [],
    }


def merge_state(state):
    merged = default_state()
    if isinstance(state, dict):
        merged.update(state)
    return merged


def record_history(state, action, operator, detail, ts):
    new_state = dict(state) if isinstance(state, dict) else {}
    history = new_state.get("history") or []
    if isinstance(history, dict):
        history = list(history.keys())
    elif isinstance(history, str):
        history = list(history)
    elif not isinstance(history, list):
        history = []
    history = list(history)
    history.append({
        "ts": ts,
        "action": action,
        "operator": operator or "",
        "detail": detail or "",
    })
    new_state["history"] = history[-50:]
    return new_state


def _parse_iso_epoch(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def is_expired(state, now_epoch):
    if not isinstance(state, dict) or not state.get("enabled"):
        return False
    expires = _parse_iso_epoch(state.get("expires_at"))
    if expires is None:
        return True
    try:
        now = float(now_epoch)
    except (TypeError, ValueError):
        return True
    return now >= expires


def ufw_active(text):
    if text is None:
        return None
    text = str(text)
    if "Status: active" in text:
        return True
    if "Status: inactive" in text:
        return False
    return None


def ufw_already_allowed(text):
    if text is None:
        return False
    for line in str(text).splitlines():
        if "69/udp" in line and "ALLOW" in line.upper():
            return True
    return False


def tftp_constants():
    return {
        "port": 69,
        "block_size": 512,
        "download_timeout": 60,
        "min_bytes": 1024,
        "rule_description": "M_Bot TFTP 救砖节点：69/udp",
        "auto_off_default_minutes": 30,
        "auto_off_min_minutes": 5,
        "auto_off_max_minutes": 480,
        "state_file": "tftp_state.json",
        "state_dirname": "tftp",
        "max_history": 50,
        "placeholder": "ocid1.securitylist.oc1..xxxxxxxx",
        "missing_error": (
            "未配置面板安全组，无法自动放行 UDP 69：请在部署环境变量里配 "
            "MBOT_PANEL_SECURITY_LIST_ID（面板服务器所在子网的安全列表 OCID）"
            "后再开启 TFTP 节点。"
        ),
        "files": {
            "netboot.xyz.efi": "https://boot.netboot.xyz/ipxe/netboot.xyz.efi",
            "netboot.xyz-arm64.efi":
                "https://boot.netboot.xyz/ipxe/netboot.xyz-arm64.efi",
        },
        "ack_timeout": 5,
        "retries": 3,
    }


def dispatch(op, inp):
    inp = inp or {}
    if op == "panel_security_list_id":
        return panel_security_list_id(inp.get("value"))
    if op == "panel_region":
        return panel_region(inp.get("value"))
    if op == "in_allowlist":
        return in_allowlist(inp.get("ip"), inp.get("allowlist"))
    if op == "error_packet":
        return error_packet(inp.get("code"), inp.get("message"))
    if op == "dispatch_packet":
        return dispatch_packet(inp.get("data"))
    if op == "rrq_decision":
        return rrq_decision(inp.get("data"), inp.get("client_ip"),
                            inp.get("allowlist"), inp.get("file_exists"))
    if op == "data_packets":
        return data_packets(inp.get("content"))
    if op == "default_state":
        return default_state()
    if op == "merge_state":
        return merge_state(inp.get("state"))
    if op == "record_history":
        return record_history(inp.get("state"), inp.get("action"),
                              inp.get("operator"), inp.get("detail"),
                              inp.get("ts"))
    if op == "is_expired":
        return is_expired(inp.get("state"), inp.get("now_epoch"))
    if op == "ufw_active":
        return ufw_active(inp.get("text"))
    if op == "ufw_already_allowed":
        return ufw_already_allowed(inp.get("text"))
    if op == "tftp_constants":
        return tftp_constants()
    raise KeyError(op)
