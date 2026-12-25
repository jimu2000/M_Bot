#!/usr/bin/env python3
"""Batch104 pure-logic spec: handlers_client last (VERSION 3.52, zh).

Memory balloon / clear pure logic. Synthetic instances only; credentials
as presence only (key path never echoed). Time is an input. Side effects
are represented as calls/store/keyboard markers. handlers_client finale.
"""

DEFAULT_FRACTION = 0.25
LOG_PATH = "/tmp/mbot_memhog.log"
SLEEP_SECONDS = 1000000000
DEFAULT_TIMEOUT = 30


def _s(v):
    return v if isinstance(v, str) else ""


def _list(v):
    return v if isinstance(v, list) else []


def _dict(v):
    return v if isinstance(v, dict) else {}


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _int_like(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        t = v.strip()
        if t and (t.isdigit() or (t[0] in "+-" and t[1:].isdigit()
                                  and t[1:])):
            try:
                return int(t)
            except ValueError:
                return None
    return None


def _num_str(v):
    n = _num(v)
    if n is None:
        return _s(v)
    if isinstance(n, int):
        return str(n)
    return ("%.10f" % n).rstrip("0").rstrip(".") or "0"


def _btn(text, data):
    return {"text": text, "callback_data": data}


def _cancel_kb():
    return [[_btn("❌ 取消", "x")]]


def _back_kb():
    return [[_btn("⬅️ 返回菜单", "o:menu")]]


def _fmt_error(err):
    return "❌ " + (_s(err) or "未知错误")


def _inst_name(inst):
    inst = _dict(inst)
    return _s(inst.get("display_name")) or _s(inst.get("name")) or "?"


def _inst_id(inst):
    return _s(_dict(inst).get("id"))


def _inst_shape(inst):
    shape = _s(_dict(inst).get("shape"))
    if shape.startswith("VM.Standard."):
        shape = shape[len("VM.Standard."):]
    return shape


def _inst_state(inst):
    inst = _dict(inst)
    return (_s(inst.get("state")) or _s(inst.get("lifecycle_state"))
            or _s(inst.get("lifecycle-state")))


def _fraction_str(v):
    n = _num(v)
    if n is None and isinstance(v, str):
        try:
            n = float(v.strip())
        except ValueError:
            n = None
    if n is None or n != n or n in (float("inf"), float("-inf")):
        n = DEFAULT_FRACTION
    return ("%.10f" % n).rstrip("0").rstrip(".") or "0"


def build_memhog_command(inp):
    frac = _fraction_str(inp.get("fraction"))
    command = (
        "nohup python3 -c '\n"
        "import time\n"
        "total = int([l for l in open(\"/proc/meminfo\")"
        " if l.startswith(\"MemTotal\")][0].split()[1]) * 1024\n"
        f"size = int(total * {frac})\n"
        "buf = bytearray(size)\n"
        "for i in range(0, size, 4096):\n"
        "    buf[i] = 1\n"
        f"time.sleep({SLEEP_SECONDS})\n"
        f"' >{LOG_PATH} 2>&1 & echo $!"
    )
    return {"ok": True, "command": command, "fraction": frac,
            "log_path": LOG_PATH}


def parse_hog_pid(inp):
    output = _s(inp.get("output"))
    pid = None
    whole = output.strip()
    if whole.isascii() and whole.isdigit():
        pid = int(whole)
    else:
        for line in reversed(output.splitlines()):
            t = line.strip()
            if t.isascii() and t.isdigit():
                pid = int(t)
                break
    return {"ok": True, "pid": pid}


def build_kill_command(inp):
    pid = _int_like(inp.get("pid"))
    if pid is None:
        return {"ok": True, "command": "", "pid": None,
                "error": "invalid pid"}
    return {"ok": True, "pid": pid, "error": None,
            "command": f"kill {pid} 2>/dev/null && echo KILLED || echo GONE"}


def parse_kill_output(inp):
    return {"ok": True, "killed": "KILLED" in _s(inp.get("output"))}


def build_drop_caches(inp):
    if inp.get("sudo"):
        command = "sync; sudo sh -c 'echo 3 > /proc/sys/vm/drop_caches'"
    else:
        command = "sync; echo 3 > /proc/sys/vm/drop_caches"
    return {"ok": True, "command": command, "sudo": bool(inp.get("sudo"))}


def load_hogs(inp):
    if inp.get("error"):
        return {"ok": True, "records": {}}
    data = inp.get("data")
    return {"ok": True, "records": data if isinstance(data, dict) else {}}


def save_hogs(inp):
    records = inp.get("records")
    return {"ok": True, "calls": ["atomic_write"],
            "records": records if isinstance(records, dict) else {}}


def record_hog(inp):
    records = dict(_dict(inp.get("records")))
    rid = _s(inp.get("id")) or _num_str(inp.get("id"))
    pid = _int_like(inp.get("pid"))
    if not rid or pid is None:
        return {"ok": True, "records": records, "saved": False, "calls": []}
    now = inp.get("now")
    started = now if isinstance(now, str) else _num_str(now)
    records[rid] = {"pid": pid, "host": _s(inp.get("host")),
                    "started": started}
    return {"ok": True, "records": records, "saved": True,
            "calls": ["atomic_write"]}


def remove_hog(inp):
    records = dict(_dict(inp.get("records")))
    rid = _s(inp.get("id")) or _num_str(inp.get("id"))
    if not rid or rid not in records:
        return {"ok": True, "records": records, "removed": False,
                "calls": []}
    del records[rid]
    return {"ok": True, "records": records, "removed": True,
            "calls": ["atomic_write"]}


def _target(host, port, username, key_present, source):
    p = _int_like(port)
    return {"host": host, "port": p if p else 22,
            "username": _s(username) or "root",
            "key_present": bool(key_present), "source": source}


def resolve_mem_target(inp):
    ip = _s(inp.get("public_ip")) or _s(inp.get("public-ip"))
    if not ip:
        return {"ok": True, "target": None, "error": "实例没有公网 IP",
                "calls": []}
    hosts = inp.get("hosts")
    calls = []
    if hosts is None:
        calls.append("load_hosts")
        hosts = []
    for h in _list(hosts):
        h = _dict(h)
        hhost = _s(h.get("host")) or _s(h.get("ip"))
        if hhost == ip and (_s(h.get("key_path")) or h.get("key_present")):
            return {"ok": True, "error": None, "calls": calls,
                    "target": _target(ip, h.get("port"),
                                      h.get("username"), True, "hosts")}
    d = _dict(inp.get("defaults"))
    return {"ok": True, "error": None, "calls": calls,
            "target": _target(ip, d.get("port"),
                              d.get("username") or d.get("user"),
                              _s(d.get("key_path")) or d.get("key_present"),
                              "defaults")}


def _timeout(inp):
    t = _int_like(inp.get("timeout"))
    return t if t else DEFAULT_TIMEOUT


def start_hog(inp):
    result = _dict(inp.get("result"))
    code = _int_like(result.get("exit_status"))
    if code is None:
        code = _int_like(result.get("code"))
    if code is None:
        code = 0
    stdout = _s(result.get("stdout"))
    stderr = _s(result.get("stderr"))
    base = {"ok": True, "calls": ["run_remote_command"],
            "timeout": _timeout(inp)}
    if code != 0:
        detail = (stdout + stderr).strip()[:200]
        return {**base, "pid": None,
                "error": detail or f"远程命令退出码 {code}"}
    pid = parse_hog_pid({"output": stdout})["pid"]
    if pid is None:
        detail = stdout.strip()[:200]
        return {**base, "pid": None,
                "error": detail or "远程未返回 PID"}
    return {**base, "pid": pid, "error": None}


def _result_output(result):
    if isinstance(result, str):
        return result
    result = _dict(result)
    if _s(result.get("output")):
        return _s(result.get("output"))
    return _s(result.get("stdout")) + _s(result.get("stderr"))


def _result_code(result):
    result = _dict(result)
    code = _int_like(result.get("exit_status"))
    if code is None:
        code = _int_like(result.get("code"))
    return code


def clear_hog(inp):
    pid = _int_like(inp.get("pid"))
    sudo = bool(inp.get("sudo"))
    calls = []
    killed = None
    kill_command = ""
    if pid is not None:
        kill_command = build_kill_command({"pid": pid})["command"]
        calls.append("run_kill")
        killed = parse_kill_output(
            {"output": _result_output(inp.get("kill_result"))})["killed"]
    drop_command = build_drop_caches({"sudo": sudo})["command"]
    calls.append("run_drop_caches")
    drop_result = inp.get("drop_result")
    drop_ok = _result_code(drop_result) == 0
    drop_output = _result_output(drop_result).strip()[:300]
    return {"ok": True, "killed": killed, "drop_ok": drop_ok,
            "drop_output": drop_output, "sudo": sudo,
            "timeout": _timeout(inp), "calls": calls,
            "commands": {"kill": kill_command, "drop_caches": drop_command}}


def mem_pick_keyboard(inp):
    hogs = _dict(inp.get("hogs"))
    prefix = _s(inp.get("prefix")) or "mh"
    rows = []
    for idx, inst in enumerate(_list(inp.get("instances"))):
        name = _s(_dict(inst).get("display_name")) \
            or _s(_dict(inst).get("name"))
        if not name:
            iid = _inst_id(inst)
            name = iid[-4:] if iid else "?"
        if _inst_id(inst) and _inst_id(inst) in hogs:
            name = "🧠 " + name
        rows.append([_btn(name, f"{prefix}:pick:{idx}")])
    rows.append([_btn("❌ 取消", "x")])
    return {"ok": True, "keyboard": rows}


def mem_confirm_keyboard(inp):
    prefix = _s(inp.get("prefix")) or "mh"
    idx = _int_like(inp.get("idx"))
    text = _s(inp.get("text")) or "✅ 确认执行"
    return {"ok": True,
            "keyboard": [[_btn(text, f"{prefix}:go:{idx if idx is not None else 0}")],
                         [_btn("❌ 取消", "x")]]}


def load_running_instances(inp):
    if inp.get("error"):
        err = _s(inp.get("error")) or "未知错误"
        return {"ok": True, "running": None, "error": err,
                "text": _fmt_error(err)}
    running = [i for i in _list(inp.get("instances"))
               if _inst_state(i) == "RUNNING"]
    return {"ok": True, "running": running, "error": None, "text": ""}


def _mem_lines(running, hogs, occupied_word):
    lines = []
    for idx, inst in enumerate(running, 1):
        line = f"{idx}. {_inst_name(inst)}"
        shape = _inst_shape(inst)
        if shape:
            line += f"（{shape}）"
        if _inst_id(inst) and _inst_id(inst) in hogs:
            line += f" 🧠 {occupied_word}"
        lines.append(line)
    return lines


def handle_memballoon(inp):
    if inp.get("error"):
        return {"ok": True, "calls": [], "text": _fmt_error(inp.get("error")),
                "keyboard": _back_kb(), "store": {}}
    running = _list(inp.get("running"))
    if not running:
        return {"ok": True, "calls": [], "text": "没有运行中的实例。",
                "keyboard": _back_kb(), "store": {}}
    hogs = _dict(inp.get("hogs"))
    lines = ["🧠 内存占用（菜单 23）", ""]
    lines += _mem_lines(running, hogs, "已占用")
    lines += ["", "选择实例后将占用其约 25% 内存（常驻进程），"
              "可在菜单 24 清除。"]
    kb = mem_pick_keyboard({"instances": running, "prefix": "mh",
                            "hogs": hogs})["keyboard"]
    return {"ok": True, "calls": ["store_instances"],
            "text": "\n".join(lines), "keyboard": kb,
            "store": {"instances": running}}


def handle_memclear(inp):
    if inp.get("error"):
        return {"ok": True, "calls": [], "text": _fmt_error(inp.get("error")),
                "keyboard": _back_kb(), "store": {}}
    running = _list(inp.get("running"))
    if not running:
        return {"ok": True, "calls": [], "text": "没有运行中的实例。",
                "keyboard": _back_kb(), "store": {}}
    hogs = _dict(inp.get("hogs"))
    lines = ["🧹 内存清除（菜单 24）", ""]
    lines += _mem_lines(running, hogs, "有占用")
    lines += ["", "选择实例后将杀掉占用进程（如有）并清除系统缓存。"]
    kb = mem_pick_keyboard({"instances": running, "prefix": "mc",
                            "hogs": hogs})["keyboard"]
    return {"ok": True, "calls": ["store_instances"],
            "text": "\n".join(lines), "keyboard": kb,
            "store": {"instances": running}}


def _parse_callback(data):
    parts = _s(data).split(":")
    action = parts[1] if len(parts) >= 2 else ""
    idx = _int_like(parts[2]) if len(parts) >= 3 else None
    return action, idx


def _record_pid(record):
    return _int_like(_dict(record).get("pid"))


def _record_started(record):
    return _s(_dict(record).get("started"))


def memballoon_callback(inp):
    action, idx = _parse_callback(inp.get("data"))
    if action not in ("pick", "go") or idx is None:
        return {"ok": True, "handled": False, "calls": [],
                "text": "❌ 参数错误，请重新打开菜单。",
                "keyboard": _cancel_kb()}
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        return {"ok": True, "handled": True, "calls": [],
                "text": "⌛ 实例已过期，请重新打开菜单 23。",
                "keyboard": _back_kb()}
    name = _inst_name(inst)
    if action == "go":
        return {"ok": True, "handled": True, "action": "go", "idx": idx,
                "calls": ["memballoon_go"], "text": "", "keyboard": []}
    record = inp.get("record")
    if isinstance(record, dict) and record:
        pid = _record_pid(record)
        started = _record_started(record)
        text = f"⚠️ {name} 已有内存占用进程"
        if pid is not None:
            text += f"（PID {pid}"
            if started:
                text += f"，{started} 启动"
            text += "）"
        text += "，请先在菜单 24 清除。"
        return {"ok": True, "handled": True, "action": "pick", "idx": idx,
                "calls": [], "text": text, "keyboard": _back_kb()}
    text = (f"🧠 确认在 {name} 上占用约 25% 内存？\n"
            "将启动常驻进程，可在菜单 24 清除。")
    kb = mem_confirm_keyboard({"prefix": "mh", "idx": idx,
                               "text": "✅ 确认占用 25%"})["keyboard"]
    return {"ok": True, "handled": True, "action": "pick", "idx": idx,
            "calls": [], "text": text, "keyboard": kb}


def memclear_callback(inp):
    action, idx = _parse_callback(inp.get("data"))
    if action not in ("pick", "go") or idx is None:
        return {"ok": True, "handled": False, "calls": [],
                "text": "❌ 参数错误，请重新打开菜单。",
                "keyboard": _cancel_kb()}
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        return {"ok": True, "handled": True, "calls": [],
                "text": "⌛ 实例已过期，请重新打开菜单 24。",
                "keyboard": _back_kb()}
    name = _inst_name(inst)
    if action == "go":
        return {"ok": True, "handled": True, "action": "go", "idx": idx,
                "calls": ["memclear_go"], "text": "", "keyboard": []}
    record = inp.get("record")
    if isinstance(record, dict) and record:
        pid = _record_pid(record)
        started = _record_started(record)
        text = f"🧹 确认清除 {name} 的内存占用？"
        if pid is not None:
            text += f"\n占用进程 PID {pid}"
            if started:
                text += f"（{started} 启动）"
            text += " 将被杀掉，并清除系统缓存。"
    else:
        text = f"🧹 {name} 无占用记录，确认只清除系统缓存？"
    kb = mem_confirm_keyboard({"prefix": "mc", "idx": idx,
                               "text": "✅ 确认清除"})["keyboard"]
    return {"ok": True, "handled": True, "action": "pick", "idx": idx,
            "calls": [], "text": text, "keyboard": kb}


def _resolve_error(inp):
    target = _dict(inp.get("target"))
    if _s(target.get("error")):
        return _s(target.get("error"))
    if _s(inp.get("error")) and _s(inp.get("error_stage")) != "remote":
        return _s(inp.get("error"))
    return ""


def memballoon_go(inp):
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        return {"ok": True, "calls": [],
                "text": "⌛ 实例已过期，请重新打开菜单 23。",
                "keyboard": _back_kb(), "pid": None}
    name = _s(inp.get("name")) or _inst_name(inst)
    hogs = _dict(inp.get("hogs"))
    iid = _inst_id(inst)
    if iid and iid in hogs:
        pid = _record_pid(hogs.get(iid))
        text = f"⚠️ {name} 已有内存占用进程"
        if pid is not None:
            text += f"（PID {pid}）"
        text += "，请先在菜单 24 清除。"
        return {"ok": True, "calls": [], "text": text,
                "keyboard": _back_kb(), "pid": pid}
    rerr = _resolve_error(inp)
    if rerr:
        return {"ok": True, "calls": [], "text": _fmt_error(rerr),
                "keyboard": _back_kb(), "pid": None}
    target = _dict(inp.get("target"))
    host = _s(target.get("host"))
    progress = f"⏳ 正在 {name} 上启动内存占用进程…"
    if _s(inp.get("error_stage")) == "remote":
        err = _s(inp.get("error")) or _s(inp.get("error_text")) or "未知错误"
        return {"ok": True, "calls": ["run_remote_command"],
                "progress_text": progress,
                "text": f"❌ 远程执行失败：{err}",
                "keyboard": _back_kb(), "pid": None}
    pid = _int_like(inp.get("pid"))
    if pid is None:
        return {"ok": True, "calls": ["run_remote_command"],
                "progress_text": progress,
                "text": "❌ 远程未返回 PID，占用可能未启动。",
                "keyboard": _back_kb(), "pid": None}
    return {"ok": True,
            "calls": ["run_remote_command", "record_hog"],
            "progress_text": progress,
            "text": (f"✅ {name} 已占用约 25% 内存（PID {pid}），"
                     "可在菜单 24 清除。"),
            "keyboard": _back_kb(), "pid": pid, "host": host}


def memclear_go(inp):
    inst = inp.get("inst")
    if not isinstance(inst, dict):
        return {"ok": True, "calls": [],
                "text": "⌛ 实例已过期，请重新打开菜单 24。",
                "keyboard": _back_kb(), "pid": None}
    name = _s(inp.get("name")) or _inst_name(inst)
    record = _dict(inp.get("record"))
    pid = _record_pid(record)
    rerr = _resolve_error(inp)
    if rerr:
        return {"ok": True, "calls": [], "text": _fmt_error(rerr),
                "keyboard": _back_kb(), "pid": pid}
    target = _dict(inp.get("target"))
    username = _s(target.get("username")) or "root"
    sudo = username != "root"
    progress = f"⏳ 正在清除 {name} 的内存占用…"
    if _s(inp.get("error_stage")) == "remote":
        err = _s(inp.get("error")) or _s(inp.get("error_text")) or "未知错误"
        return {"ok": True, "calls": ["run_remote_command"],
                "progress_text": progress, "sudo": sudo,
                "text": f"❌ 远程执行失败：{err}",
                "keyboard": _back_kb(), "pid": pid}
    result = _dict(inp.get("result"))
    killed = result.get("killed")
    drop_ok = bool(result.get("drop_ok") or result.get("drop_success"))
    drop_output = _s(result.get("drop_output")) or _s(result.get("output"))
    calls = ["run_remote_command"]
    if record:
        calls.append("remove_hog")
    lines = [f"🧹 {name} 内存清除完成："]
    if pid is None:
        lines.append("无占用记录，未杀进程。")
    elif killed:
        lines.append(f"已杀掉占用进程 PID {pid}。")
    else:
        lines.append(f"占用进程 PID {pid} 已不存在。")
    if drop_ok:
        lines.append("系统缓存已清除。")
    else:
        lines.append("系统缓存清除失败：" + (drop_output or "未知错误"))
    if record:
        lines.append("占用记录已删除。" if inp.get("removed")
                     else "占用记录未删除。")
    return {"ok": True, "calls": calls, "progress_text": progress,
            "sudo": sudo, "text": "\n".join(lines),
            "keyboard": _back_kb(), "pid": pid}


OPS = {
    "build_memhog_command": build_memhog_command,
    "parse_hog_pid": parse_hog_pid,
    "build_kill_command": build_kill_command,
    "parse_kill_output": parse_kill_output,
    "build_drop_caches": build_drop_caches,
    "load_hogs": load_hogs,
    "save_hogs": save_hogs,
    "record_hog": record_hog,
    "remove_hog": remove_hog,
    "resolve_mem_target": resolve_mem_target,
    "start_hog": start_hog,
    "clear_hog": clear_hog,
    "mem_pick_keyboard": mem_pick_keyboard,
    "mem_confirm_keyboard": mem_confirm_keyboard,
    "load_running_instances": load_running_instances,
    "handle_memballoon": handle_memballoon,
    "memballoon_callback": memballoon_callback,
    "memballoon_go": memballoon_go,
    "handle_memclear": handle_memclear,
    "memclear_callback": memclear_callback,
    "memclear_go": memclear_go,
}
