"""batch41 pure spec: oci/sftp_rescue pure logic (VERSION 3.42).

Behaviour baseline for the Rust mirror. Synthetic IP only.
No network/file/env/time.
"""
import re

AMD64_SPEC = {
    "arch": "amd64",
    "name": "netboot.xyz.efi",
    "size": 1197056,
    "sha256": "41c0761e437b774581e6e81efdee0d8040c4cf91a7f694ffcc05695450b8ac1d",
}
ARM64_SPEC = {
    "arch": "arm64",
    "name": "netboot.xyz-arm64.efi",
    "size": 1198080,
    "sha256": "d1a3e05303a05bca1cee67f8ca1feb4fd2141245580785b9eba43b034a37e8ed",
}
_ARM_WORDS = ("arm64", "aarch64", "arm")
_AMD_WORDS = ("amd64", "x86_64", "x86-64", "x64", "x86", "amd")
_AMD_SHAPE_RE = re.compile(r"\b(?:E2|E3|E4|E5|OPTIMIZED)\d*\b")
_TCP_KINDS = ("ConnectionRefusedError", "TimeoutError",
              "ConnectionResetError", "ConnectionAbortedError")
_TCP_ERRNOS = (111, 110, 113, 101, 112, 100, 104, 103)


def sftp_address(host, port, remote_dir):
    remote = remote_dir if remote_dir is not None else "/root/sftp-rescue"
    return f"sftp://root@{host}:{port}{remote}"


def arch_file_spec(value):
    if not value:
        return None
    text = str(value).strip()
    lowered = text.lower()
    if lowered in _ARM_WORDS:
        return dict(ARM64_SPEC)
    if lowered in _AMD_WORDS:
        return dict(AMD64_SPEC)
    upper = text.upper()
    if "A1" in upper:
        return dict(ARM64_SPEC)
    if _AMD_SHAPE_RE.search(upper):
        return dict(AMD64_SPEC)
    return None


def shape_arch(value):
    spec = arch_file_spec(value)
    return spec["arch"] if spec else None


def verify_file_decision(spec, actual_size, actual_sha):
    spec = spec if isinstance(spec, dict) else {}
    name = spec.get("name")
    if actual_size != spec.get("size"):
        return [False,
                f"{name} 大小不符：实测 {actual_size} 字节，"
                f"期望 {spec.get('size')} 字节（文件可能未下全或被篡改）"]
    if actual_sha != spec.get("sha256"):
        return [False,
                f"{name} SHA256 不符：实测 {actual_sha}，"
                f"期望 {spec.get('sha256')}（文件可能被篡改，拒绝使用）"]
    return [True, "ok"]


def _tcp_node(node, depth):
    if depth > 100 or not isinstance(node, dict):
        return False
    kind = node.get("kind")
    if kind in _TCP_KINDS:
        return True
    if kind == "OSError" and node.get("errno") in _TCP_ERRNOS:
        return True
    errors = node.get("errors")
    if isinstance(errors, dict) and errors:
        return all(_tcp_value(v, depth + 1) for v in errors.values())
    return False


def _tcp_value(value, depth):
    if isinstance(value, list):
        return any(_tcp_node(n, depth) for n in value)
    return _tcp_node(value, depth)


def is_tcp_failure(chain):
    if isinstance(chain, list):
        return any(_tcp_node(n, 0) for n in chain)
    return _tcp_node(chain, 0)


def connect_decision(host, ports, results):
    ports = ports if isinstance(ports, list) else []
    results = results if isinstance(results, list) else []
    last_error = None
    for port, result in zip(ports, results):
        result = result if isinstance(result, dict) else {}
        if result.get("success"):
            return [True, port]
        if result.get("tcp"):
            last_error = result.get("error")
            continue
        return [False,
                f"SSH 连接目标机 {host}:{port} 失败"
                f"（非 TCP 层失败，不换端口重试）：{result.get('error')}"]
    return [False,
            f"SSH 连不上目标机 {host}（试过端口 {ports!r}）：{last_error}"]


def _text(value):
    return value if isinstance(value, str) else str(value or "")


def parse_ufw(out, port):
    text = _text(out)
    needle = f"{port}/tcp"
    allowed = any(needle in line and "ALLOW" in line.upper()
                  for line in text.splitlines())
    return {"active": "Status: active" in text, "allowed": allowed}


def _entry(results, key):
    entry = results.get(key) if isinstance(results, dict) else None
    return entry if isinstance(entry, dict) else {}


def _detail(prefix, port, allowed):
    return f"{prefix}，{port}/tcp {'已放行' if allowed else '未放行'}"


def system_firewall_decision(results, port):
    ufw = _entry(results, "ufw")
    if ufw.get("rc") == 0:
        parsed = parse_ufw(ufw.get("out"), port)
        if parsed["active"]:
            return {"manager": "ufw", "allowed": parsed["allowed"],
                    "detail": _detail("UFW 已启用", port, parsed["allowed"])}
    state = _entry(results, "firewalld_state")
    if state.get("rc") == 0 and _text(state.get("out")).strip() == "running":
        allowed = _entry(results, "firewalld_query").get("rc") == 0
        return {"manager": "firewalld", "allowed": allowed,
                "detail": _detail("firewalld 运行中", port, allowed)}
    nft = _entry(results, "nft")
    nft_out = _text(nft.get("out"))
    if nft.get("rc") == 0 and nft_out.strip():
        allowed = str(port) in nft_out and "accept" in nft_out.lower()
        return {"manager": "nft", "allowed": allowed,
                "detail": _detail("nftables 有规则", port, allowed)}
    ipt = _entry(results, "iptables")
    ipt_out = _text(ipt.get("out"))
    if ipt.get("rc") == 0 and ipt_out.strip():
        needle = f"--dport {port}"
        allowed = any(needle in line and "ACCEPT" in line
                      for line in ipt_out.splitlines())
        return {"manager": "iptables", "allowed": allowed,
                "detail": _detail("iptables 有规则", port, allowed)}
    return {"manager": "none", "allowed": True,
            "detail": "未检测到系统层防火墙（UFW / firewalld / iptables / "
                      f"nftables 均无生效规则），{port}/tcp 默认放行"}


def fix_command(manager, port):
    if manager == "ufw":
        return f"ufw allow {port}/tcp"
    if manager == "firewalld":
        return (f"firewall-cmd --permanent --add-port={port}/tcp"
                " && firewall-cmd --reload")
    if manager == "iptables":
        return f"iptables -I INPUT -p tcp --dport {port} -j ACCEPT"
    return None


def missing_ingress_rule(port):
    return {
        "protocol": "6",
        "source": "0.0.0.0/0",
        "source-type": "CIDR_BLOCK",
        "tcp-options": {"destination-port-range": {"min": port, "max": port}},
        "description": f"M_Bot SFTP rescue: allow {port}/tcp",
    }


def _py_int(value):
    """Python int() approximation; raises ValueError on failure."""
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        return int(value.strip(), 10)
    raise ValueError("not int-convertible")


def port_range_covers(rule, port):
    rule = rule if isinstance(rule, dict) else {}
    options = rule.get("tcp-options") or {}
    if not isinstance(options, dict):
        options = {}
    port_range = options.get("destination-port-range")
    if not port_range:
        return True
    if not isinstance(port_range, dict):
        return False
    try:
        low = _py_int(port_range.get("min", 0))
        high = _py_int(port_range.get("max", 65535))
        target = _py_int(port)
    except (ValueError, OverflowError):
        return False
    return low <= target <= high


def rule_allows_port(rule, port):
    rule = rule if isinstance(rule, dict) else {}
    if str(rule.get("protocol")) not in ("6", "all"):
        return False
    if (rule.get("source") or "") not in ("0.0.0.0/0", "0.0.0.0"):
        return False
    return port_range_covers(rule, port)


def is_permission_error(kind, raw, text):
    if kind == "AuthError":
        return True
    haystack = _text(raw or text)
    return "NotAuthorized" in haystack or "NotAuthenticated" in haystack


def sftp_constants():
    return {
        "user": "root",
        "remote_dir": "/root/sftp-rescue",
        "firewall_port": 16789,
        "target_ports": [16789, 22],
        "release_tag": "netboot-efi-v1",
        "ssh_timeout": 30,
        "download_timeout": 120,
        "guard_key": "/root/.ssh/rbot_guard",
    }


def dispatch(op, inp):
    inp = inp or {}
    if op == "sftp_address":
        return sftp_address(inp.get("host"), inp.get("port"),
                            inp.get("remote_dir"))
    if op == "arch_file_spec":
        return arch_file_spec(inp.get("value"))
    if op == "shape_arch":
        return shape_arch(inp.get("value"))
    if op == "verify_file_decision":
        return verify_file_decision(inp.get("spec"), inp.get("actual_size"),
                                    inp.get("actual_sha"))
    if op == "is_tcp_failure":
        return is_tcp_failure(inp.get("chain"))
    if op == "connect_decision":
        return connect_decision(inp.get("host"), inp.get("ports"),
                                inp.get("results"))
    if op == "parse_ufw":
        return parse_ufw(inp.get("out"), inp.get("port"))
    if op == "system_firewall_decision":
        return system_firewall_decision(inp.get("results"), inp.get("port"))
    if op == "fix_command":
        return fix_command(inp.get("manager"), inp.get("port"))
    if op == "missing_ingress_rule":
        return missing_ingress_rule(inp.get("port"))
    if op == "port_range_covers":
        return port_range_covers(inp.get("rule"), inp.get("port"))
    if op == "rule_allows_port":
        return rule_allows_port(inp.get("rule"), inp.get("port"))
    if op == "is_permission_error":
        return is_permission_error(inp.get("kind"), inp.get("raw"),
                                   inp.get("text"))
    if op == "sftp_constants":
        return sftp_constants()
    raise KeyError(op)
