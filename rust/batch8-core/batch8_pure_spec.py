#!/usr/bin/env python3
"""Reconstructed Python spec: rescue formatting (VERSION 3.42, zh).

Pure text formatting only. Synthetic fake data in fixtures.
Field-location assumptions are documented in SPEC.md.
"""

def _d(v):
    return v if isinstance(v, dict) else {}

def _lst(v):
    return v if isinstance(v, list) else []

def _s(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"
    return str(v)

def _orphan_line(i, item):
    item = _d(item)
    name = item.get("display-name") or item.get("id") or "?"
    return f"{i}. {_s(name)}（{_s(item.get('size-in-gbs'))} GB）"

def format_preflight_text(result):
    result = _d(result)
    facts = _d(result.get("facts"))
    lines = ["🔍 前置检查：" + ("✅ 可以做" if result.get("can_do") else "⛔ 不能做"), ""]
    lines += [f"⛔ {_s(x)}" for x in _lst(result.get("blockers"))]
    lines += [f"⚠️ {_s(x)}" for x in _lst(result.get("warnings"))]
    lines += ["", f"实例状态：{_s(facts.get('instance_state') or '?')}",
              "启动盘：" + ("已挂载" if facts.get("has_boot_volume") else "未挂载")]
    if facts.get("remaining_gb") is not None:
        lines.append(f"启动盘剩余额度：{_s(facts.get('remaining_gb'))} GB")
    if facts.get("is_backup_source"):
        lines.append(f"该盘是 {_s(facts.get('backup_count'))} 个备份的源盘")
    return "\n".join(lines)

def format_orphan_list_text(orphans, total_gb):
    orphans = _lst(orphans)
    if not orphans:
        return "🧹 没有孤儿盘（无挂载记录且源自备份恢复的启动盘）。"
    lines = [f"🧹 孤儿盘（{len(orphans)} 块，共占 {_s(total_gb)} GB 额度）：", ""]
    lines += [_orphan_line(i + 1, o) for i, o in enumerate(orphans)]
    lines += ["", "点一条删盘腾额度（删了不可恢复）。"]
    return "\n".join(lines)

def format_diskless_plan_text(plan):
    plan = _d(plan)
    lines = [_s(plan.get("message") or ""), "", _s(plan.get("cost_note") or "")]
    if plan.get("can_rebuild"):
        lines += ["", "可用备份："]
        lines += [_orphan_line(i + 1, o) for i, o in enumerate(_lst(plan.get("backups")))]
        lines += ["", "选一个备份，从它新建实例。"]
    return "\n".join(lines)

def format_netboot_text(guide):
    g = _d(guide)
    lines = ["🌐 Netboot 救机向导", "", f"适用场景：{_s(g.get('applies_when'))}", "",
             "先决条件："]
    lines += [f"• {_s(x)}" for x in _lst(g.get("prerequisites"))]
    lines += ["", "控制台步骤："]
    for i, step in enumerate(_lst(g.get("console_steps"))):
        step = _d(step)
        lines.append(f"{i + 1}. {_s(step.get('text'))}" + ("（手动）" if step.get("manual") else ""))
    lines += ["", "EFI Shell 命令："]
    lines += [f"  {_s(c)}" for c in _lst(g.get("efi_commands"))]
    if g.get("efi_arch_note"):
        lines.append(f"  {_s(g.get('efi_arch_note'))}")
    lines.append("")
    if g.get("tftp_available") and g.get("tftp_server"):
        lines.append(f"TFTP 节点：{_s(g.get('tftp_server'))}")
    else:
        lines.append(_s(g.get("tftp_note") or "当前无可用 TFTP 节点，Netboot 向导暂不可用。"))
    lines += ["", "netboot.xyz 菜单指引："]
    for i, item in enumerate(_lst(g.get("menu_steps"))):
        item = _d(item)
        lines.append(f"{i + 1}. {_s(item.get('text'))}（手动）")
    lines += ["", "DD 步骤："]
    lines += [f"{i + 1}. {_s(x)}" for i, x in enumerate(_lst(g.get("dd_steps")))]
    return "\n".join(lines)

def format_console_text(name, console):
    console = _d(console)
    lines = [f"🖥️ {_s(name)} 的串行控制台：", "", "连接命令：",
             _s(console.get("connection-string") or "（未返回连接命令）")]
    if console.get("lifecycle-state"):
        lines.append(f"状态：{_s(console.get('lifecycle-state'))}")
    if console.get("fingerprint"):
        lines.append(f"指纹：{_s(console.get('fingerprint'))}")
    lines += ["", "用实例的 SSH 密钥连接；首次连接需接受主机密钥。"]
    return "\n".join(lines)

def format_sftp_rescue_text(result):
    result = _d(result)
    sftp = _d(result.get("sftp"))
    transfer = _d(result.get("transfer"))
    firewall = _d(result.get("firewall"))
    lines = ["📥 一键启动 SFTP 下载启动文件", "", "✅ SFTP 已就绪", "",
             "SFTP 地址（粘进 SFTP 客户端即可下载）：",
             _s(sftp.get("address_text") or result.get("sftp_url") or "？"),
             "", "启动文件："]
    for f in _lst(result.get("files")):
        f = _d(f)
        lines.append(f"• {_s(f.get('name'))}（{_s(f.get('arch'))}，{_s(f.get('size'))} 字节）")
    skipped = _lst(transfer.get("skipped"))
    if skipped:
        lines.append("已在目标机上（跳过重传）：" + "、".join(_s(x) for x in skipped))
    warnings = _lst(firewall.get("warnings"))
    if warnings:
        lines.append("")
        lines.append("防火墙提醒：")
        lines += [f"⚠️ {_s(x)}" for x in warnings]
    return "\n".join(lines)

def dispatch(op, inp):
    inp = inp or {}
    if op == "format_preflight_text":
        return format_preflight_text(inp.get("result"))
    if op == "format_orphan_list_text":
        return format_orphan_list_text(inp.get("orphans"), inp.get("total_gb"))
    if op == "format_diskless_plan_text":
        return format_diskless_plan_text(inp.get("plan"))
    if op == "format_netboot_text":
        return format_netboot_text(inp.get("guide"))
    if op == "format_console_text":
        return format_console_text(inp.get("name"), inp.get("console"))
    if op == "format_sftp_rescue_text":
        return format_sftp_rescue_text(inp.get("result"))
    raise KeyError(op)
