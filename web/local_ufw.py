#!/usr/bin/env python3
"""本机防火墙（UFW）管理：面板所在机器的系统层防火墙。

与 oci/firewall.py（OCI 安全列表 / NSG，云层）分工：本模块只管
面板本机 ufw 命令。所有写操作由路由层两步确认后才调用；本模块
不做任何自动开端口 / 自动启用。

安全守卫（防锁死）：
  - 启用 UFW 前必须已存在至少一条 ALLOW IN 规则，否则拒绝启用
    （默认入站 deny + 无放行 = SSH 与面板一起锁死）。
  - UFW 启用中删除最后一条 ALLOW IN 规则时拒绝（先加新规则）。
  - 命令一律 argv 列表执行（无 shell），参数先校验再拼。
"""

import ipaddress
import os
import re
import shutil
import subprocess

ACTIONS = ("allow", "deny", "reject", "limit")
PROTOCOLS = ("tcp", "udp", "any")

# 规则分类（面板分组折叠用，顺序即展示顺序）：大组默认折叠，
# 放行 / 手动这类少量且要紧的规则默认展开，不再 100+ 条平铺。
# 判定只看备注与动作，优先级：Fail2Ban 自动封禁 > SSH 白名单
# > 放行 > 手动（其余拒绝类，如手动封段）。
CATEGORIES = (
    ("allow", "放行"),
    ("manual", "手动"),
    ("ssh_whitelist", "SSH 白名单"),
    ("fail2ban", "Fail2Ban 封禁"),
)
CATEGORY_LABELS = dict(CATEGORIES)


def classify_rule(action, comment):
    """给一条 UFW 规则分类，返回 CATEGORIES 里的 key。"""
    low = (comment or "").lower()
    if "fail2ban" in low:
        return "fail2ban"
    if "ssh-whitelist" in low or "ssh whitelist" in low:
        return "ssh_whitelist"
    if (action or "").upper() in ("ALLOW", "LIMIT"):
        return "allow"
    return "manual"


def group_counts(rules):
    """按分类计数：[{key, label, count}, ...]，顺序同 CATEGORIES。"""
    counts = {key: 0 for key, _ in CATEGORIES}
    for rule in rules or []:
        key = rule.get("category") or classify_rule(
            rule.get("action"), rule.get("comment"))
        counts[key] = counts.get(key, 0) + 1
    return [{"key": key, "label": label, "count": counts.get(key, 0)}
            for key, label in CATEGORIES]
_RULE_RE = re.compile(
    r"^\[\s*(\d+)\]\s+(.+?)\s{2,}(ALLOW|DENY|REJECT|LIMIT)\s+"
    r"(IN|OUT|FWD)\s{2,}(.+?)(?:\s+#\s*(.*))?$")
_PORT_RE = re.compile(r"^(\d{1,5})(?::(\d{1,5}))?(?:/(tcp|udp))?$")


def ufw_bin():
    """ufw 可执行文件路径（PATH 没有 /usr/sbin 时回退常见位置）。"""
    found = shutil.which("ufw")
    if found:
        return found
    for cand in ("/usr/sbin/ufw", "/sbin/ufw"):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def run_ufw(args, timeout=20):
    """执行 ufw 子命令，返回 (rc, stdout, stderr)。无 ufw 抛 RuntimeError。"""
    binary = ufw_bin()
    if binary is None:
        raise RuntimeError("本机未安装 UFW（找不到 ufw 命令）。")
    proc = subprocess.run([binary, *args], capture_output=True,
                          text=True, timeout=timeout)
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def _rule_spec(to, action, direction, source):
    """从列表展示字段重建可删除的规则规格；复杂规则返回 None。

    只支持入方向简单规则：目标为端口[/协议] 或 Anywhere（整段
    拒绝类），来源为 Anywhere / Anywhere (v6) / CIDR。
    """
    if direction != "IN":
        return None
    src = (source or "").strip()
    to = (to or "").strip()
    v6 = to.endswith("(v6)") or src.endswith("(v6)")
    to_clean = to.replace("(v6)", "").strip()
    src_clean = src.replace("(v6)", "").strip()
    if src_clean.lower() == "anywhere":
        src_clean = "::/0" if v6 else "0.0.0.0/0"
    else:
        try:
            src_clean = str(ipaddress.ip_network(src_clean, strict=False))
        except ValueError:
            return None
    if to_clean.lower() == "anywhere":
        return {"action": action.lower(), "port": None, "port_max": None,
                "protocol": "any", "source": src_clean, "v6": v6}
    m = _PORT_RE.match(to_clean)
    if not m:
        return None
    port = int(m.group(1))
    port_max = int(m.group(2)) if m.group(2) else None
    if not (1 <= port <= 65535) or (port_max and not (port <= port_max <= 65535)):
        return None
    return {"action": action.lower(), "port": port, "port_max": port_max,
            "protocol": m.group(3) or "any", "source": src_clean, "v6": v6}


def parse_status_numbered(text):
    """解析 `ufw status numbered`：返回 {active, rules:[...]}。"""
    active = bool(re.search(r"^Status:\s*active", text or "", re.M))
    rules = []
    for line in (text or "").splitlines():
        m = _RULE_RE.match(line.rstrip())
        if not m:
            continue
        number, to, action, direction, source, comment = m.groups()
        spec = _rule_spec(to, action, direction, source)
        comment = (comment or "").strip()
        rules.append({
            "number": int(number), "to": to.strip(), "action": action,
            "direction": direction, "from": source.strip(),
            "comment": comment,
            "category": classify_rule(action, comment),
            "deletable": spec is not None, "spec": spec,
        })
    return {"active": active, "rules": rules, "groups": group_counts(rules)}


def parse_status_verbose(text):
    """解析 `ufw status verbose` 的默认策略与日志级别。"""
    out = {"default_in": None, "default_out": None, "logging": None}
    m = re.search(r"Default:\s*(\w+) \(incoming\),\s*(\w+) \(outgoing\)",
                  text or "")
    if m:
        out["default_in"], out["default_out"] = m.group(1), m.group(2)
    m = re.search(r"Logging:\s*(\S+)", text or "")
    if m:
        out["logging"] = m.group(1)
    return out


def local_status():
    """本机 UFW 状态：未安装 / 未启用 / 规则列表 + 默认策略。"""
    if ufw_bin() is None:
        return {"installed": False, "active": False, "rules": [],
                "groups": group_counts([]),
                "default_in": None, "default_out": None, "logging": None}
    rc, out, err = run_ufw(["status", "numbered"])
    if rc != 0:
        raise RuntimeError(f"读取 UFW 状态失败：{(err or out).strip()[:200]}")
    data = parse_status_numbered(out)
    try:
        rc2, out2, _ = run_ufw(["status", "verbose"])
        verbose = parse_status_verbose(out2) if rc2 == 0 else {}
    except Exception:  # noqa: BLE001 - verbose 读不到不影响规则列表
        verbose = {}
    return {"installed": True, **data,
            "default_in": verbose.get("default_in"),
            "default_out": verbose.get("default_out"),
            "logging": verbose.get("logging")}


def validate_rule_input(action, port=None, protocol="tcp", source="",
                        comment="", port_max=None):
    """校验待加规则，返回规范化 dict；非法抛 ValueError。"""
    action = (action or "").strip().lower()
    if action not in ACTIONS:
        raise ValueError(f"action 非法（只支持 {' / '.join(ACTIONS)}）。")
    protocol = (protocol or "tcp").strip().lower()
    if protocol not in PROTOCOLS:
        raise ValueError(f"protocol 非法（只支持 {' / '.join(PROTOCOLS)}）。")
    if port is None:
        raise ValueError("缺少 port（本机规则必须指定端口）。")
    try:
        port = int(port)
        port_max = int(port_max) if port_max is not None else None
    except (TypeError, ValueError):
        raise ValueError("port 必须是整数。") from None
    if not 1 <= port <= 65535:
        raise ValueError("port 须在 1-65535。")
    if port_max is not None and not port <= port_max <= 65535:
        raise ValueError("port_max 须在 port-65535。")
    source = (source or "").strip()
    if source:
        try:
            source = str(ipaddress.ip_network(source, strict=False))
        except ValueError:
            raise ValueError("source 必须是合法 IP / CIDR。") from None
    else:
        source = "0.0.0.0/0"
    comment = (comment or "").strip()
    if len(comment) > 80 or any(c in comment for c in "\r\n\"'"):
        raise ValueError("comment 过长或含非法字符。")
    return {"action": action, "port": port, "port_max": port_max,
            "protocol": protocol, "source": source, "comment": comment}


def _spec_args(spec, verb):
    """把规则规格转成 ufw argv（verb 为 '' 添加 / 'delete' 删除）。"""
    args = ([verb] if verb else []) + [spec["action"]]
    if spec.get("port") is None:
        args += ["from", spec["source"], "to", "any"]
        return args
    port = str(spec["port"])
    if spec.get("port_max") and spec["port_max"] != spec["port"]:
        port += f":{spec['port_max']}"
    if spec["source"] in ("0.0.0.0/0", "::/0") and not spec.get("v6"):
        # 全来源：简式 port/proto（与 ufw 展示形态一致，删除能对上）
        if spec["protocol"] in ("tcp", "udp"):
            args.append(f"{port}/{spec['protocol']}")
        else:
            args.append(port)
        return args
    if spec["protocol"] in ("tcp", "udp"):
        args += ["proto", spec["protocol"]]
    args += ["from", spec["source"], "to", "any", "port", port]
    return args


def describe_local_rule(spec):
    """规则中文摘要（预览 / 确认框展示确切内容）。"""
    action_zh = {"allow": "放行", "deny": "拒绝(丢弃)",
                 "reject": "拒绝(回 RST)", "limit": "限速放行"}
    if spec.get("port") is None:
        target = "全部端口"
    else:
        target = f"端口 {spec['port']}"
        if spec.get("port_max") and spec["port_max"] != spec["port"]:
            target += f"-{spec['port_max']}"
        target += f"/{spec['protocol']}"
    return (f"本机 UFW {action_zh.get(spec['action'], spec['action'])} "
            f"{target}，来源 {spec['source']}")


def _allow_in_count(rules):
    return sum(1 for r in rules
               if r["action"] in ("ALLOW", "LIMIT") and r["direction"] == "IN")


def add_local_rule(spec):
    """添加一条本机规则；返回 ufw 输出摘要。重复规则 ufw 自行幂等。"""
    args = _spec_args(spec, "")
    if spec.get("comment"):
        args += ["comment", spec["comment"]]
    rc, out, err = run_ufw(args)
    if rc != 0:
        raise RuntimeError(f"添加 UFW 规则失败：{(err or out).strip()[:200]}")
    return (out or "").strip()


def delete_local_rule(spec):
    """删除一条本机规则（防锁死：启用中不删最后一条 ALLOW IN）。"""
    if spec.get("action") not in ACTIONS:
        raise ValueError("规则 action 非法。")
    status = local_status()
    if status["active"] and spec["action"] in ("allow", "limit"):
        if _allow_in_count(status["rules"]) <= 1:
            raise ValueError(
                "这是本机最后一条 ALLOW IN 规则，UFW 启用中删除会锁死"
                "SSH 与面板，已拒绝；请先添加新的放行规则再删。")
    rc, out, err = run_ufw(_spec_args(spec, "delete"))
    if rc != 0:
        raise RuntimeError(f"删除 UFW 规则失败：{(err or out).strip()[:200]}")
    return (out or "").strip()


def set_local_enabled(enabled):
    """启用 / 停用本机 UFW（防锁死：无 ALLOW IN 时拒绝启用）。"""
    if enabled:
        status = local_status()
        if not status["installed"]:
            raise RuntimeError("本机未安装 UFW，无法启用。")
        if _allow_in_count(status["rules"]) == 0:
            raise ValueError(
                "本机没有任何 ALLOW IN 规则，启用 UFW（默认入站 deny）"
                "会锁死 SSH 与面板，已拒绝；请先添加放行规则。")
    rc, out, err = run_ufw(["--force", "enable" if enabled else "disable"])
    if rc != 0:
        raise RuntimeError(
            f"{'启用' if enabled else '停用'} UFW 失败："
            f"{(err or out).strip()[:200]}")
    return (out or "").strip()
