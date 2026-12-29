#!/usr/bin/env python3
"""HTML 页面路由（Jinja2 模板，目录 web/templates）。

  - GET / → 重定向 /overview。
  - GET /login、/overview、/instances、/create、/quota、/monthly-cost、
    /volumes、/tasks、/dns、/terminal、/objectstorage、/email、/cert、/inspect。
  - 除 /login 外，未登录时全部重定向到 /login。

模板文件由前端子代理负责；模板缺失时 _render() 返回最小占位 HTML，
不报错（方便后端先行联调）。
"""

import hashlib
import os

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from oci.dd_init import DD_ENABLED
from web import config
from web.auth import SESSIONS

router = APIRouter()

_TEMPLATES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates")
templates = Jinja2Templates(directory=_TEMPLATES_DIR)


def _read_app_version():
    """读项目根目录的 VERSION 文件返回版本号（如 "2.24.0"）；读不到返回空字符串。"""
    try:
        version_path = os.path.join(
            os.path.dirname(os.path.dirname(_TEMPLATES_DIR)), "VERSION")
        with open(version_path, encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


# 当前版本号（顶栏显示，见 base.html 的 logo-version；VERSION 文件改了重启 web 即更新）。
APP_VERSION = _read_app_version()


def _asset_version():
    """Static-asset cache key: content hash, never the app version
    (unauthenticated pages must not leak the release number).
    静态资源缓存键：内容哈希，绝不用版本号（未登录页不泄版本）。"""
    h = hashlib.sha256()
    static_dir = os.path.join(os.path.dirname(_TEMPLATES_DIR), "static")
    for dirpath, _dirs, files in os.walk(static_dir):
        for name in sorted(files):
            path = os.path.join(dirpath, name)
            h.update(os.path.relpath(path, static_dir).encode())
            try:
                with open(path, "rb") as fh:
                    h.update(fh.read())
            except OSError:
                pass
    return h.hexdigest()[:12]


ASSET_VERSION = _asset_version()

# A minimal placeholder page when a template is missing (no longer used once the frontend templates are in place). 模板缺失时的最小占位页面（前端模板到位后不再用到）。
_PLACEHOLDER_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{title}</title></head>
<body>
<h1>{title}</h1>
<p>页面模板 {name} 尚未就绪（前端开发中），请稍后再来。</p>
<p><a href="/login">去登录</a> · <a href="/overview">去概览</a></p>
</body>
</html>"""


def _is_logged_in(request):
    """请求是否带有效会话 cookie。"""
    token = request.cookies.get(config.SESSION_COOKIE)
    return bool(token and SESSIONS.get(token))


def _current_username(request):
    """当前登录用户名；未登录返回 None。"""
    token = request.cookies.get(config.SESSION_COOKIE)
    return SESSIONS.get(token) if token else None


def _render(request, name, title, context=None):
    """渲染模板；模板不存在或渲染失败时返回最小占位 HTML。

    每个页面自动带上 current_page（模板文件名去后缀，供侧边栏高亮）
    与 username（当前登录用户，供顶栏显示）。
    """
    ctx = {
        "request": request,
        "title": title,
        "current_page": os.path.splitext(os.path.basename(name))[0],
        "username": _current_username(request),
        # 当前版本号（顶栏 logo 后显示，见 base.html 的 logo-version）。
        "app_version": APP_VERSION,
        "asset_version": ASSET_VERSION,
        # Microsoft Clarity project ID (empty = do not load): every page
        # rendered here carries it, so the stats snippet in base.html
        # loads on inner pages too, not only on the login page.
        # Microsoft Clarity 项目 ID（空 = 不加载）：经这里渲染的每个页面
        # 都带上，base.html 里的统计代码在内页也能加载，不只登录页。
        "clarity_id": config.CLARITY_ID,
        # Matomo tracker URL + site ID (both empty = do not load).
        # Matomo 追踪地址与站点 ID（都为空 = 不加载）。
        "matomo_url": config.MATOMO_URL,
        "matomo_site_id": config.MATOMO_SITE_ID,
        # Minilytics site ID (empty = do not load).
        # Minilytics 站点 ID（为空 = 不加载）。
        "minilytics_site_id": config.MINILYTICS_SITE_ID,
    }
    ctx.update(context or {})
    try:
        return templates.TemplateResponse(request, name, ctx)
    except Exception:
        return HTMLResponse(
            _PLACEHOLDER_HTML.format(title=title, name=name))


def _require_login(request):
    """未登录时返回到 /login 的重定向；已登录返回 None。"""
    if not _is_logged_in(request):
        return RedirectResponse("/login", status_code=302)
    return None


@router.get("/")
def index(request: Request):
    """根路径重定向到概览。"""
    return RedirectResponse("/overview", status_code=302)


@router.get("/login")
def login_page(request: Request):
    """登录页（不需要登录）。Clicky 只在配置了站点 ID 时加载。"""
    return _render(request, "login.html", "登录",
                   {"clarity_id": config.CLARITY_ID,
                    "matomo_url": config.MATOMO_URL,
                    "matomo_site_id": config.MATOMO_SITE_ID,
                    "minilytics_site_id": config.MINILYTICS_SITE_ID})


@router.get("/overview")
def overview_page(request: Request):
    """概览页。"""
    redirect = _require_login(request)
    return redirect or _render(request, "overview.html", "概览")


@router.get("/instances")
def instances_page(request: Request):
    """实例管理页。"""
    redirect = _require_login(request)
    # 一键 DD 开关传给模板：DD 全局禁用时不显示一键 DD 按钮与弹框
    # （与创建页同款；后端 /dd 接口仍会再校验一次）。
    return redirect or _render(request, "instances.html", "实例管理",
                               {"dd_enabled": DD_ENABLED})


@router.get("/create")
def create_page(request: Request):
    """创建实例页。"""
    redirect = _require_login(request)
    # v2.42.2：DD 全局开关传给模板——关时创建页不显示 DD 勾选框。
    return redirect or _render(request, "create.html", "创建实例",
                               {"dd_enabled": DD_ENABLED})


@router.get("/quota")
def quota_page(request: Request):
    """配额页（免费额度汇总）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "quota.html", "配额")


@router.get("/monthly-cost")
def monthly_cost_page(request: Request):
    """本月消费页（各账号本月至今费用汇总）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "monthly_cost.html", "本月消费")


@router.get("/volumes")
def volumes_page(request: Request):
    """启动盘页。"""
    redirect = _require_login(request)
    return redirect or _render(request, "volumes.html", "启动盘")


@router.get("/gfw")
def gfw_page(request: Request):
    """GFW 自动换 IP 页（菜单 16 的网页版）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "gfw.html", "GFW 自动换 IP")


@router.get("/bark")
def bark_page(request: Request):
    """Bark 通知设置页（菜单 43 的网页版）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "bark.html", "Bark 通知设置")


@router.get("/tasks")
def tasks_page(request: Request):
    """任务管理页。"""
    redirect = _require_login(request)
    return redirect or _render(request, "tasks.html", "任务管理")


@router.get("/dns")
def dns_page(request: Request):
    """DNS 管理页（Cloudflare DNS 记录管理）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "dns.html", "DNS 管理")


@router.get("/objectstorage")
def objectstorage_page(request: Request):
    """对象存储页（Bucket 与对象管理）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "objectstorage.html", "对象存储")


@router.get("/email")
def email_page(request: Request):
    """Email Delivery 页（发件人 + SMTP 凭据一键搭建）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "email.html", "Email Delivery")


@router.get("/mailbox")
def mailbox_page(request: Request):
    """Worker邮件页（Cloudflare Worker 临时邮箱）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "mailbox.html", "Worker邮件")


@router.get("/terminal")
def terminal_page(request: Request):
    """SSH 终端页。"""
    redirect = _require_login(request)
    return redirect or _render(request, "terminal.html", "SSH 终端")


@router.get("/sftp")
def sftp_page(request: Request):
    """文件管理页（SFTP 后端的独立页面，复用 SSH 会话）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "sftp.html", "文件管理")


@router.get("/cert")
def cert_page(request: Request):
    """证书管理页（ACME 证书状态与续期，阶段 5 工作包 E）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "cert.html", "证书管理")


@router.get("/accounts")
def accounts_page(request: Request):
    """云账户页（已配置账号列表 + 添加租户）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "accounts.html", "云账户")


@router.get("/inspect")
def inspect_page(request: Request):
    """巡检计划页（阶段 5 工作包 E）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "inspect.html", "巡检计划")


@router.get("/rescue")
def rescue_page(request: Request):
    """救机页（v2.01：安全恢复 / 无盘救机 / 孤儿盘 / Netboot 向导 /
    前置检查 / 控制台连接）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "rescue.html", "救机")


@router.get("/monitor")
def monitor_page(request: Request):
    """云监控规则页（v2.43.13：流量守护 / 停机保活 / 自动关机 /
    停机通知）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "monitor.html", "流量看门狗")


@router.get("/firewall")
def firewall_page(request: Request):
    """防火墙页（v2.43.13：安全列表 / NSG 规则增删 + 一键放行）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "firewall.html", "防火墙")


@router.get("/security-guard")
def security_guard_page(request: Request):
    """安全防护页（顶层入口：给已运行实例单独安装 / 重装加固）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "security_guard.html", "安全防护")


@router.get("/domains")
def domains_page(request: Request):
    """域名页（顶层入口：实例↔域名绑定一览 + 绑/改/解绑，
    原实例详情里的绑定域名挪到这里；?instance=<id> 预选实例）。"""
    redirect = _require_login(request)
    return redirect or _render(request, "domains.html", "域名")
