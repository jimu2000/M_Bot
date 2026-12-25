#!/usr/bin/env python3
"""Reconstructed pure-logic spec: keyboards + task list (VERSION 3.42, zh).

Mirror of老大 spec text; ambiguities noted in SPEC.md.
Empty task-list texts have NO 📋 prefix (correction); titles keep 📋.
"""
import re


def btn(text, callback_data=None, url=None):
    b = {"text": text}
    if url is not None:
        b["url"] = url
    else:
        b["callback_data"] = callback_data
    return b


def main_menu_keyboard():
    return [
        [btn("☁️ Oracle 菜单", "o:menu"), btn("🖥️ 实例列表", "i:list")],
        [btn("📊 查询配额", "o:quota"), btn("📈 本月流量", "o:traffic")],
        [btn("📋 任务管理", "o:tasks"),
         btn("GitHub 免费开源项目", url="https://github.com/jimu2000/M_Bot")],
        [btn("🌐 Language: English", "o:lang")],
    ]


def instance_actions_keyboard(idx, state):
    state = str(state or "")  # exact compare, no uppercasing (老大核原文)
    rows = []
    if state == "RUNNING":
        rows.append([btn("⏹️ 停止", f"i:stop:{idx}"),
                     btn("🔄 重启", f"i:restart:{idx}")])
    elif state == "STOPPED":
        rows.append([btn("▶️ 启动", f"i:start:{idx}")])
    rows.append([btn("🔁 换 IP", f"i:ip:{idx}"),
                 btn("📐 升/降配", f"i:resize:{idx}")])
    rows.append([btn("✏️ 改名", f"i:rename:{idx}"),
                 btn("⚡ 一键DD", f"i:dd:{idx}")])
    if state in ("RUNNING", "STOPPED"):
        rows.append([btn("💾 引导卷备份", f"i:bootbackup:{idx}"),
                     btn("💾 引导卷恢复", f"i:bootswap:{idx}")])
        rows.append([btn("🗑️ 删除历史备份", f"i:bootbackup-del:{idx}")])
    rows.append([btn("🌐 绑定域名", f"bd:start:{idx}")])
    rows.append([btn("🖥️ 串行控制台", f"i:console:{idx}")])
    rows.append([btn("🗑️ 终止实例", f"i:terminate:{idx}"),
                 btn("◀ 实例列表", "i:list")])
    return rows


def batch_select_keyboard(instances, selected):
    selected = selected or []
    rows = []
    for i, inst in enumerate(instances or []):
        if not isinstance(inst, dict):
            inst = {}
        name = inst.get("display-name") or str(inst.get("id") or "")[-4:]
        state = inst.get("lifecycle-state") or "?"
        mark = "✅" if i in selected else "☐"
        rows.append([btn(f"{mark} {name} ({state})", f"ba:toggle:{i}")])
    rows.append([btn("➡️ 下一步：选动作", "ba:next")])
    rows.append([btn("◀ Oracle 菜单", "o:menu")])
    return rows


def batch_action_keyboard():
    return [
        [btn("▶️ 批量开机", "ba:action:start"),
         btn("⏹️ 批量关机", "ba:action:stop")],
        [btn("🔄 批量重启", "ba:action:restart"),
         btn("🗑️ 批量删除", "ba:action:terminate")],
        [btn("◀ 返回选择", "o:batch")],
    ]


def _confirm_tail(target_id):
    if not target_id:
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", str(target_id))
    return cleaned[-8:] if cleaned else ""


def confirm_keyboard(action, idx, confirm_text, target_id):
    tail = _confirm_tail(target_id)
    cb = f"c:{action}:{idx}:{tail}" if tail else f"c:{action}:{idx}"
    return [
        [btn(confirm_text or "✅ 确认执行", cb)],
        [btn("❌ 取消", "x")],
    ]


_EMPTY = {
    "running": "当前没有运行中的任务。",
    "failed": "当前没有失败的任务。",
    "success": "当前没有成功的任务。",
    "all": "暂无任务。",
}
_TITLE = {
    "running": "📋 运行中的任务：",
    "failed": "📋 失败的任务：",
    "success": "📋 成功的任务：",
    "all": "📋 全部任务：",
}


def fmt_task_list(tasks, filter_value):
    f = filter_value if filter_value in _EMPTY else "running"
    tasks = tasks or []
    if not tasks:
        return _EMPTY[f]
    lines = [_TITLE[f], ""]
    for t in tasks:
        if not isinstance(t, dict):
            t = {}
        lines.append(f"• {t.get('label') or '任务 ' + str(t.get('id'))}")
    return "\n".join(lines)


def dispatch(op, inp):
    inp = inp or {}
    if op == "main_menu_keyboard":
        return main_menu_keyboard()
    if op == "instance_actions_keyboard":
        return instance_actions_keyboard(inp.get("idx"), inp.get("state"))
    if op == "batch_select_keyboard":
        return batch_select_keyboard(inp.get("instances"), inp.get("selected"))
    if op == "batch_action_keyboard":
        return batch_action_keyboard()
    if op == "confirm_keyboard":
        return confirm_keyboard(inp.get("action"), inp.get("idx"),
                                inp.get("confirm_text"), inp.get("target_id"))
    if op == "fmt_task_list":
        return fmt_task_list(inp.get("tasks"), inp.get("filter"))
    raise ValueError(f"unknown op {op}")
