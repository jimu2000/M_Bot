"""Batch59 pure-logic spec mirror: web/routes/pages (VERSION 3.42).

Synthetic cookie/file inputs only. Reconstruction of the spec handed over in
chat; ambiguities are recorded in SPEC.md. No network/file/env/time access:
file contents and errors arrive as inputs.
"""
import hashlib
import posixpath

ROUTES = [
    ("/overview", "overview.html", "概览", False),
    ("/instances", "instances.html", "实例管理", True),
    ("/create", "create.html", "创建实例", True),
    ("/quota", "quota.html", "配额", False),
    ("/monthly-cost", "monthly_cost.html", "本月消费", False),
    ("/volumes", "volumes.html", "启动盘", False),
    ("/gfw", "gfw.html", "GFW 自动换 IP", False),
    ("/bark", "bark.html", "Bark 通知设置", False),
    ("/tasks", "tasks.html", "任务管理", False),
    ("/dns", "dns.html", "DNS 管理", False),
    ("/objectstorage", "objectstorage.html", "对象存储", False),
    ("/email", "email.html", "Email Delivery", False),
    ("/mailbox", "mailbox.html", "收信邮箱", False),
    ("/terminal", "terminal.html", "SSH 终端", False),
    ("/sftp", "sftp.html", "文件管理", False),
    ("/cert", "cert.html", "证书管理", False),
    ("/accounts", "accounts.html", "云账户", False),
    ("/inspect", "inspect.html", "巡检计划", False),
    ("/rescue", "rescue.html", "救机", False),
    ("/monitor", "monitor.html", "流量看门狗", False),
    ("/firewall", "firewall.html", "防火墙", False),
    ("/security-guard", "security_guard.html", "安全防护", False),
    ("/domains", "domains.html", "域名", False),
]

CONFIG_KEYS = ["clarity_id", "matomo_url", "matomo_site_id",
               "minilytics_site_id", "textverified_note"]
LOGIN_CONFIG_KEYS = CONFIG_KEYS[:4]


def _s(v):
    return v if isinstance(v, str) else ""


def _abspath(p):
    p = _s(p)
    if not p.startswith("/"):
        p = "/" + p
    return posixpath.normpath(p)


def _dirname(p):
    return posixpath.dirname(p)


def templates_dir(inp):
    module_file = inp.get("module_file")
    return _dirname(_dirname(_abspath(module_file))) + "/templates"


def read_app_version(inp):
    td = _s(inp.get("templates_dir"))
    path = _dirname(_dirname(td)) + "/VERSION"
    if inp.get("error"):
        version = ""
    else:
        text = inp.get("text")
        version = text.strip() if isinstance(text, str) else ""
    return {"path": path, "version": version}


def _content_bytes(content):
    if isinstance(content, str):
        return content.encode("utf-8")
    if isinstance(content, list):
        return bytes((int(b) & 0xFF) for b in content
                     if isinstance(b, (int, float)) and not isinstance(b, bool)
                     or isinstance(b, bool))
    return b""


def asset_version(inp):
    h = hashlib.sha256()
    entries = inp.get("walk_entries")
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            d = _s(entry.get("dir"))
            files = entry.get("files")
            if not isinstance(files, list):
                continue
            named = [f for f in files if isinstance(f, dict)]
            for f in sorted(named, key=lambda f: _s(f.get("name"))):
                name = _s(f.get("name"))
                rel = name if d in ("", ".") else d.rstrip("/") + "/" + name
                h.update(rel.encode("utf-8"))
                if not f.get("error"):
                    h.update(_content_bytes(f.get("content")))
    return h.hexdigest()[:12]


def placeholder_html(inp):
    title = _s(inp.get("title"))
    name = _s(inp.get("name"))
    return ("<!DOCTYPE html>\n"
            "<html lang=\"zh-CN\">\n"
            f"<head><meta charset=\"utf-8\"><title>{title}</title></head>\n"
            "<body>\n"
            f"<h1>{title}</h1>\n"
            f"<p>页面模板 {name} 尚未就绪（前端开发中），请稍后再来。</p>\n"
            "<p><a href=\"/login\">去登录</a> · "
            "<a href=\"/overview\">去概览</a></p>\n"
            "</body>\n"
            "</html>")


def is_logged_in(inp):
    return bool(inp.get("token") and inp.get("username"))


def current_username(inp):
    return inp.get("username") if inp.get("token") else None


def _config_values(config, keys):
    cfg = config if isinstance(config, dict) else {}
    return {k: cfg.get(k) for k in keys}


def render_context(inp):
    name = _s(inp.get("name"))
    base = posixpath.basename(name)
    current_page = posixpath.splitext(base)[0]
    ctx = {"request": "<request>", "title": inp.get("title"),
           "current_page": current_page, "username": inp.get("username"),
           "app_version": inp.get("app_version"),
           "asset_version": inp.get("asset_version")}
    ctx.update(_config_values(inp.get("config"), CONFIG_KEYS))
    extra = inp.get("context")
    if isinstance(extra, dict):
        ctx.update(extra)
    return ctx


def render_decision(inp):
    name = _s(inp.get("name"))
    title = _s(inp.get("title"))
    if inp.get("render_error"):
        return {"status": 200, "template": None,
                "html": placeholder_html({"title": title, "name": name})}
    context = inp.get("context")
    return {"status": 200, "template": name, "title": inp.get("title"),
            "context": context if isinstance(context, dict) else {}}


def require_login(inp):
    if inp.get("logged_in"):
        return None
    return {"status": 302, "redirect": "/login"}


def page_route(inp):
    path = _s(inp.get("path"))
    if path == "/":
        return {"status": 302, "redirect": "/overview"}
    if path == "/login":
        return {"status": 200, "template": "login.html", "title": "登录",
                "context": _config_values(inp.get("config"),
                                          LOGIN_CONFIG_KEYS)}
    if not inp.get("logged_in"):
        return {"status": 302, "redirect": "/login"}
    for route_path, template, title, dd in ROUTES:
        if path == route_path:
            context = {"dd_enabled": bool(inp.get("dd_enabled"))} if dd else {}
            return {"status": 200, "template": template, "title": title,
                    "context": context}
    return {"status": 404, "template": None,
            "body": {"ok": False, "error": "not found"}}


def page_routes_table(inp):
    return [{"path": p, "template": t, "title": title, "dd_context": dd}
            for p, t, title, dd in ROUTES]


def pages_constants(inp):
    return {"redirect_status": 302, "asset_version_len": 12,
            "login_path": "/login", "root_redirect": "/overview",
            "route_count": len(ROUTES),
            "config_keys": list(CONFIG_KEYS)}


OPS = {
    "templates_dir": templates_dir,
    "read_app_version": read_app_version,
    "asset_version": asset_version,
    "placeholder_html": placeholder_html,
    "is_logged_in": is_logged_in,
    "current_username": current_username,
    "render_context": render_context,
    "render_decision": render_decision,
    "require_login": require_login,
    "page_route": page_route,
    "page_routes_table": page_routes_table,
    "pages_constants": pages_constants,
}
