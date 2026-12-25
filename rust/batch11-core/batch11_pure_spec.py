#!/usr/bin/env python3
"""services2 pure logic spec (VERSION 3.42 zh), reconstructed. Synthetic only."""

def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def _state(inst):
    if not isinstance(inst, dict):
        return ""
    return str(inst.get("lifecycle-state") or "").upper()

def _group_title(state):
    return {"RUNNING": "🟢 运行中", "STOPPED": "🟡 已停止",
            "TERMINATED": "⚫ 已终止"}.get(state, "❓ 其他")

def _fmt_shape_spec(shape, ocpus, memory):
    short = str(shape or "?").replace("VM.Standard.", "")
    text = f"{short}（{ocpus} 核 / {memory}GB）"
    if short == "E2.1.Micro":
        text += "永久免费"
    return text

def tail(ocid):
    if not ocid:
        return "?"
    return "…" + str(ocid)[-4:]

def fmt_instance_list(instances, profile):
    instances = instances if isinstance(instances, list) else []
    if not instances:
        return f"[{profile}] 该账号下没有实例。"
    visible = [i for i in instances if _state(i) != "TERMINATED"]
    if not visible:
        return f"[{profile}] 没有可显示的实例（已终止的实例已隐藏）。"
    counts = {"RUNNING": 0, "STOPPED": 0, "OTHER": 0}
    for i in visible:
        s = _state(i)
        counts[s if s in counts else "OTHER"] += 1
    parts = []
    for key in ("RUNNING", "STOPPED", "OTHER"):
        if counts[key]:
            parts.append(f"{_group_title(key)} {counts[key]} 台")
    return "\n".join([f"[{profile}] 实例列表（{len(visible)} 台）：",
                      " · ".join(parts), "", "点下面按钮查看详情或操作。"])

def fmt_quota_summary(summary, profile):
    s = summary if isinstance(summary, dict) else {}
    flag = "✅ 未超限" if s.get("overall_ok") else "⚠️ 已超限"
    return "\n".join([
        f"[{profile}] 免费额度（{flag}）：", "",
        f"A1.Flex：{s.get('ocpu_used')}/{s.get('ocpu_limit')} 核，"
        f"{s.get('memory_used_gb')}/{s.get('memory_limit_gb')}GB",
        f"E2.1.Micro：{s.get('count')}/{s.get('limit')} 台",
        f"启动盘：{s.get('used_gb')}/{s.get('limit_gb')}GB"])

_ERRORS = {
    "capacity": "❌ 无容量（Out of host capacity）：机房暂时没货，请稍后再试。",
    "rate_limit": "❌ API 限流（429）：请求太频繁，机器人已自动退避，请稍后再试。",
    "quota": "❌ 配额不足：免费额度已用完，继续重试也没用，请先释放资源或换账号。",
    "auth": "❌ 认证失败：请检查 ~/oci_config 与 API 密钥是否正确。",
    "not_found": "❌ 资源不存在：可能已被删除，请刷新列表后再试。",
}

def fmt_error(kind, detail):
    if kind in _ERRORS:
        return _ERRORS[kind]
    if kind == "oci":
        return f"❌ OCI 调用失败：{detail}"
    return f"❌ 出错了：{detail}"

def fmt_instance_detail(inst, public_ip, cpu_model, cpu_error, os_version,
                        has_root_password, domains, domain_status):
    inst = inst if isinstance(inst, dict) else {}
    data = inst.get("data")
    if data is None:
        data = inst
    if not isinstance(data, dict):
        data = {}
    name = _esc(data.get("display-name") if data.get("display-name") is not None else "?")
    cfg = data.get("shape-config")
    cfg = cfg if isinstance(cfg, dict) else {}
    ocpus = cfg.get("ocpus") if cfg.get("ocpus") is not None else "?"
    memory = cfg.get("memory-in-gbs") if cfg.get("memory-in-gbs") is not None else "?"
    shape = str(data.get("shape") or "").replace("VM.Standard.", "")
    spec = _fmt_shape_spec(shape, ocpus, memory)
    state = data.get("lifecycle-state")
    state = state if state is not None else "?"
    ad = data.get("availability-domain")
    ad = ad if ad is not None else "?"
    created_raw = data.get("time-created")
    created = str(created_raw)[:19].replace("T", " ") if created_raw else "?"
    cpu = cpu_model or (f"检测失败（{cpu_error}）" if cpu_error else "未知")
    lines = [f"🖥️ {name}", f"ID：{tail(data.get('id'))}", f"状态：{state}",
             f"规格：{spec}", f"CPU 型号：{cpu}",
             f"系统版本：{os_version or '未知'}", f"可用域：{ad}",
             f"创建时间：{created}",
             "SSH连接密码：" + ("已保存" if has_root_password else "未保存")]
    if public_ip:
        lines.append(f"公网 IP：{public_ip}")
    if domain_status is not None:
        domains = domains if isinstance(domains, list) else []
        if domains:
            line = "域名：" + "、".join(_esc(d) for d in domains)
            if domain_status == "partial":
                line += "（部分 Zone 查询失败，可能不完整）"
            lines.append(line)
        elif domain_status == "unknown":
            lines.append("域名：未知（查不到绑定关系）")
        elif domain_status == "no_ip":
            lines.append("域名：无公网 IP")
        else:
            lines.append("域名：未绑定（点下方🌐绑定域名）")
    return "\n".join(lines)

def dispatch(op, inp):
    inp = inp or {}
    if op == "tail":
        return tail(inp.get("ocid"))
    if op == "fmt_instance_list":
        return fmt_instance_list(inp.get("instances"), inp.get("profile"))
    if op == "fmt_quota_summary":
        return fmt_quota_summary(inp.get("summary"), inp.get("profile"))
    if op == "fmt_error":
        return fmt_error(inp.get("kind"), inp.get("detail"))
    if op == "fmt_instance_detail":
        return fmt_instance_detail(inp.get("inst"), inp.get("public_ip"),
            inp.get("cpu_model"), inp.get("cpu_error"), inp.get("os_version"),
            inp.get("has_root_password"), inp.get("domains"),
            inp.get("domain_status"))
    raise KeyError(op)
