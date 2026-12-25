"""Batch62 pure-logic spec mirror: web/routes/console_rescue (VERSION 3.42).

Synthetic instance/session only. Side effects (cleanup/log/thread/stop)
are markers; nothing here connects anywhere.
"""
MAX_RUNS = 50
FINISHED = ("done", "failed", "stopped")
LABEL = "串行控制台"


def _d(v):
    return v if isinstance(v, dict) else {}


def _l(v):
    return v if isinstance(v, list) else []


def _py_str(v):
    if v is None:
        return "None"
    if v is True:
        return "True"
    if v is False:
        return "False"
    return v if isinstance(v, str) else str(v)


def _quote(text):
    safe = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-~/"
    out = []
    for ch in text:
        if ch in safe:
            out.append(ch)
        else:
            for b in ch.encode("utf-8"):
                out.append("%%%02X" % b)
    return "".join(out)


def terminal_url(inp):
    session = _py_str(inp.get("session"))
    instance = _py_str(inp.get("instance"))
    return (f"/terminal?session={session}"
            f"&console_instance={_quote(instance)}"
            f"&label={_quote(LABEL)}")


def driver_send(inp):
    if not inp.get("entry_present"):
        return {"ok": False, "error_kind": "RuntimeError",
                "error": "控制台会话已关闭"}
    return {"ok": True, "send": inp.get("text")}


def driver_read(inp):
    snap = inp.get("snapshot")
    return snap if snap else ""


def console_factory(inp):
    conn = _d(inp.get("connection"))
    if not conn.get("conn_str"):
        return {"ok": False, "error_kind": "ValueError",
                "error": "控制台连接未返回连接串"}
    parsed = _d(inp.get("parsed"))
    return {"ok": True,
            "parse": {"host": parsed.get("host"),
                      "port": parsed.get("port"),
                      "conn_str": conn.get("conn_str"),
                      "instance_id": parsed.get("instance_id")},
            "create": {"key_path": "<key_path>",
                       "creator": inp.get("username")},
            "driver": {"session_id": inp.get("session_id"),
                       "connection_id": conn.get("id")}}


def _sort_key(v):
    # updated_at homogeneous in practice (epoch number or ISO string);
    # numbers sort numerically before strings, stable within a kind.
    if isinstance(v, bool):
        return (0, float(v), "")
    if isinstance(v, (int, float)):
        return (0, float(v), "")
    if isinstance(v, str):
        return (1, 0.0, v)
    return (2, 0.0, _py_str(v))


def register_run(inp):
    runs = list(_l(inp.get("runs")))
    run = inp.get("run")
    if len(runs) >= MAX_RUNS:
        finished = [(i, r) for i, r in enumerate(runs)
                    if _d(r).get("status") in FINISHED]
        finished.sort(
            key=lambda p: _sort_key(_d(p[1]).get("updated_at")))
        drop_idx = {i for i, _ in
                    finished[:len(runs) - MAX_RUNS + 1]}
        runs = [r for i, r in enumerate(runs) if i not in drop_idx]
    rid = _d(run).get("run_id")
    for i, r in enumerate(runs):
        if _d(r).get("run_id") == rid:
            runs[i] = run
            return runs
    runs.append(run)
    return runs


def _get_run(runs, run_id, username):
    for r in _l(runs):
        if _d(r).get("run_id") == run_id:
            if _d(r).get("creator") != username:
                return None, {"status": 403, "body": {
                    "ok": False, "error": "该救砖轮次属于其他用户"}}
            return r, None
    return None, {"status": 404, "body": {
        "ok": False, "error": f"救砖轮次不存在：{_py_str(run_id)}"}}


def get_run(inp):
    run, err = _get_run(inp.get("runs"), inp.get("run_id"),
                        inp.get("username"))
    if err:
        return err
    return {"status": 200, "run": run}


def _summary(run):
    r = _d(run)
    return {k: r.get(k) for k in
            ("run_id", "instance_id", "status", "current_step",
             "terminal_url", "created_at", "updated_at")}


def run_summary(inp):
    return _summary(inp.get("run"))


def cleanup_connection(inp):
    conn = _d(inp.get("connection"))
    if not inp.get("cli_present") or not conn.get("id"):
        return {"action": "skip"}
    err = inp.get("delete_error")
    if err:
        return {"action": "delete", "warning": True, "error": err}
    return {"action": "delete", "warning": False}


def _oci(text):
    return f"<oci_error:{text or ''}>"


def console_open_route(inp):
    body = _d(inp.get("body"))
    if not body.get("confirm"):
        return {"status": 400, "cleanup": False, "body": {
            "ok": False,
            "error": "打开控制台终端需要确认：请求体须含 confirm=true"}}
    stage = inp.get("error_stage")
    text = inp.get("error_text")
    conn = _d(inp.get("connection"))
    if stage in ("resolve_value", "create_value", "parse_value"):
        return {"status": 400, "cleanup": True,
                "body": {"ok": False, "error": text}}
    if stage in ("resolve_oci", "create_oci", "parse_oci"):
        return {"status": 502, "cleanup": False,
                "body": {"ok": False, "error": _oci(text)}}
    known = ("resolve_value", "create_value", "parse_value",
             "resolve_oci", "create_oci", "parse_oci", "no_conn",
             "session_hostkey", "session_auth", "session_ssh",
             "session_other")
    if stage == "no_conn" or (stage not in known
                              and not conn.get("conn_str")):
        return {"status": 502, "cleanup": True, "body": {
            "ok": False, "error": "控制台连接未返回连接串"}}
    if stage == "session_hostkey":
        return {"status": 409, "cleanup": True, "body": {
            "ok": False, "code": "host_key_error",
            "error": f"<host_key_error:{text or ''}>"}}
    if stage == "session_auth":
        return {"status": 401, "cleanup": True, "body": {
            "ok": False,
            "error": "串行控制台认证失败：服务端没有注册连接时那把 RSA "
                     "密钥对应的私钥，请检查后重试"}}
    if stage == "session_ssh":
        return {"status": 502, "cleanup": True, "body": {
            "ok": False,
            "error": f"串行控制台连接失败：{_py_str(text)}"}}
    if stage == "session_other":
        return {"status": 500, "cleanup": True, "raise": True,
                "body": {"ok": False, "error": text}}
    instance = body.get("instance_id")
    return {"status": 200, "cleanup": False,
            "log": {"username": inp.get("username"),
                    "profile": inp.get("profile"),
                    "region": inp.get("region"),
                    "instance_id": instance,
                    "connection_id": conn.get("id")},
            "body": {"ok": True, "session_id": inp.get("session_id"),
                     "instance_id": instance,
                     "connection_id": conn.get("id"),
                     "terminal_url": terminal_url(
                         {"session": inp.get("session_id"),
                          "instance": instance})}}


def auto_start_route(inp):
    body = _d(inp.get("body"))
    stage = inp.get("error_stage")
    text = inp.get("error_text")
    if stage in ("resolve_value", "run_value"):
        return {"status": 400, "body": {"ok": False, "error": text}}
    if stage in ("resolve_oci", "run_oci"):
        return {"status": 502,
                "body": {"ok": False, "error": _oci(text)}}
    run_id = inp.get("run_id")
    status = _d(inp.get("status"))
    return {"status": 200, "register": True,
            "thread": {"daemon": True,
                       "name": f"console-rescue-{_py_str(run_id)[:8]}"},
            "background_error_log": True,
            "log": {"username": inp.get("username"),
                    "profile": inp.get("profile"),
                    "region": inp.get("region"),
                    "instance_id": body.get("instance_id"),
                    "run_id": run_id},
            "body": {"ok": True, **status, "run_id": run_id}}


def auto_list_route(inp):
    mine = [r for r in _l(inp.get("runs"))
            if _d(r).get("creator") == inp.get("username")]
    mine.sort(key=lambda r: _sort_key(_d(r).get("updated_at")),
              reverse=True)
    return {"status": 200, "body": {
        "ok": True, "runs": [_summary(r) for r in mine]}}


def auto_status_route(inp):
    _, err = _get_run(inp.get("runs"), inp.get("run_id"),
                      inp.get("username"))
    if err:
        return err
    return {"status": 200,
            "body": {"ok": True, **_d(inp.get("status"))}}


def _gate_route(inp, kind):
    _, err = _get_run(inp.get("runs"), inp.get("run_id"),
                      inp.get("username"))
    if err:
        return err
    body = _d(inp.get("body"))
    step = body.get("step")
    if not inp.get("confirm_result"):
        gate = "确认门" if kind == "confirm" else "手动等待"
        return {"status": 409, "body": {"ok": False, "error":
                f"轮次当前不在步骤 {_py_str(step)} 的{gate}上"
                f"（状态 {_py_str(inp.get('run_status'))}，"
                f"当前步 {_py_str(inp.get('current_step'))}）"}}
    out = {"ok": True, **_d(inp.get("status")),
           "run_id": inp.get("run_id"), "step": step}
    if kind == "confirm":
        out["confirmed"] = bool(body.get("confirm"))
    return {"status": 200, "body": out}


def auto_confirm_route(inp):
    return _gate_route(inp, "confirm")


def auto_manual_route(inp):
    return _gate_route(inp, "manual")


def auto_stop_route(inp):
    _, err = _get_run(inp.get("runs"), inp.get("run_id"),
                      inp.get("username"))
    if err:
        return err
    return {"status": 200, "stop": True, "body": {
        "ok": True, **_d(inp.get("status")),
        "run_id": inp.get("run_id")}}


def console_body_defaults(inp):
    return {
        "open": {"instance_id": None, "confirm": False},
        "start": {"instance_id": None, "arch": None, "tftp": None},
        "confirm": {"step": None, "confirm": False},
        "manual": {"step": None},
        "required": {"open": ["instance_id"],
                     "start": ["instance_id"],
                     "confirm": ["step"], "manual": ["step"]}}


def console_constants(inp):
    return {
        "max_runs": MAX_RUNS,
        "finished_statuses": list(FINISHED),
        "label": LABEL,
        "routes": [
            {"method": "POST",
             "path": "/api/console-rescue/console-open"},
            {"method": "POST", "path": "/api/console-rescue/start"},
            {"method": "GET", "path": "/api/console-rescue/list"},
            {"method": "GET",
             "path": "/api/console-rescue/status/{run_id}"},
            {"method": "POST",
             "path": "/api/console-rescue/confirm/{run_id}"},
            {"method": "POST",
             "path": "/api/console-rescue/manual/{run_id}"},
            {"method": "POST",
             "path": "/api/console-rescue/stop/{run_id}"}]}


OPS = {
    "terminal_url": terminal_url,
    "driver_send": driver_send,
    "driver_read": driver_read,
    "console_factory": console_factory,
    "register_run": register_run,
    "get_run": get_run,
    "run_summary": run_summary,
    "cleanup_connection": cleanup_connection,
    "console_open_route": console_open_route,
    "auto_start_route": auto_start_route,
    "auto_list_route": auto_list_route,
    "auto_status_route": auto_status_route,
    "auto_confirm_route": auto_confirm_route,
    "auto_manual_route": auto_manual_route,
    "auto_stop_route": auto_stop_route,
    "console_body_defaults": console_body_defaults,
    "console_constants": console_constants,
}
