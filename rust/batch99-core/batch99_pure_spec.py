"""Batch99 pure spec: tgbot/handlers_extra last6 finale openport/clients/
restart/upgrade/OraclePing/CF-IP + oracle dispatch table (VERSION 3.52, zh).
Synthetic OCID; credentials only as presence. Side effects as markers.
handlers_extra fully covered after this batch."""
import copy

def s(v):
    if v is None: return ""
    if isinstance(v, bool): return "True" if v else "False"
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15: return f"{v:.1f}"
    return str(v)
def truthy(v): return bool(v)
def d(v): return v if isinstance(v, dict) else {}
def lst(v): return v if isinstance(v, list) else []
def or_val(*opts, default=None):
    for o in opts:
        if truthy(o): return o
    return default
def num(v, default=None):
    if isinstance(v, bool): return 1 if v else 0
    if isinstance(v, (int, float)): return v
    if isinstance(v, str):
        try: return float(v.strip())
        except ValueError: return default
    return default
def btn(text, cb): return {"text": text, "callback_data": cb}
def url_btn(text, url): return {"text": text, "callback_data": "url:" + url, "url": url}
def ret(action, text="", keyboard=None, calls=None, logs=None, **kw):
    r = {"ok": True, "action": action, "text": text,
         "keyboard": keyboard or [], "calls": calls or [], "logs": logs or []}
    r.update(kw); return r
def back_row(cb="o:menu", label="⬅️ 返回"): return [btn(label, cb)]
def parse_idx(raw):
    try: return int(s(raw).strip())
    except ValueError: return None
def py_item(items, idx):
    if idx is None or idx < -len(items) or idx >= len(items): return None
    return items[idx]
def confirm_kb(kind, target=""):
    cb = f"confirm:{kind}:{target}" if target else f"confirm:{kind}"
    return [[btn("✅ 确认", cb), btn("❌ 取消", "o:menu")]]

# SERVICES assumed same as batch97 (SPEC ambiguity).
SERVICES = [("mbot-web", "WEB 面板"), ("mbot-bot", "机器人")]
DEFAULT_PANEL_PORT = 8080
REGIONPING_URL = "https://regionping.example.com"
CFST_GITHUB_URL = "https://github.com/XIU2/CloudflareSpeedTest"
CF_SPEED_URL = "https://speed.cloudflare.com"

DISPATCH_KEYS = ("boot ip changeip resume ipv6 resize volumes users monitor "
    "autostart openport workflows profiles clients health autoip presets "
    "subscription traffic quota tasks load cost monthly_cost mfa daily emails "
    "restart upgrade regions logs batch a1health traffic_guard keepalive "
    "sslwatch objectstorage email plans bark rescue oracleping cfip firewall "
    "a1audit emaildomains tftp cost_guard inbox security_guard domains rename "
    "dd console bootswap bootbackup bootbackup-del memballoon memclear").split()

def handler_name(key):
    fn = "handle_" + key.replace("-", "_")
    if key in ("memballoon", "memclear"):
        return "handlers_client." + fn
    return "handlers_extra." + fn

DISPATCH = {k: handler_name(k) for k in DISPATCH_KEYS}

# --- openport ---
def handle_openport(inp):
    sl_id = s(or_val(inp.get("panel_security_list_id"),
                     inp.get("security_list_id"), default=""))
    port_raw = num(or_val(inp.get("panel_port"), inp.get("port"),
                          default=DEFAULT_PANEL_PORT))
    port = int(port_raw) if port_raw is not None else DEFAULT_PANEL_PORT
    if not sl_id or "xxxxxxxx" in sl_id:
        text = ("⚠️ 面板安全组未配置（panel_security_list_id 含 xxxxxxxx "
                "占位或为空）。\n查法：在 OCI 控制台打开面板实例所在子网的"
                "安全列表，复制其 OCID 填入配置后再试。")
        return ret("handle_openport", text, keyboard=[back_row()],
                   configured=False, panel_port=port)
    tail = sl_id[-4:]
    text = (f"⚠️ 确认开放面板端口 {port}？\n"
            f"安全列表：…{tail}\n"
            f"将添加 OCI 安全列表入站规则：0.0.0.0/0 → TCP {port}，"
            f"并放行本机 UFW {port}/tcp。\n"
            "开放后公网可直连面板登录页，请确认面板已设强密码。")
    return ret("handle_openport", text, keyboard=confirm_kb("openport"),
               configured=True, panel_port=port,
               calls=[{"call": "confirm", "kind": "openport", "port": port}])

# --- clients ---
def _status_of(statuses, svc):
    if isinstance(statuses, dict):
        v = statuses.get(svc)
        if isinstance(v, dict):
            return s(or_val(v.get("state"), v.get("status"), default="unknown"))
        return s(or_val(v, default="unknown"))
    for item in lst(statuses):
        item = d(item)
        if s(or_val(item.get("service"), item.get("name"), default="")) == svc:
            return s(or_val(item.get("state"), item.get("status"),
                            default="unknown"))
    return "unknown"

def _clients_kb():
    kb = [[btn(f"🔁 重启 {label}", f"cl:restart:{i}")]
          for i, (_, label) in enumerate(SERVICES)]
    kb.append(back_row())
    return kb

def handle_clients(inp):
    statuses = inp.get("statuses")
    lines = ["🖥️ 客户端服务状态"]
    states = []
    for svc, label in SERVICES:
        state = _status_of(statuses, svc)
        states.append({"service": svc, "label": label, "state": state})
        mark = "✅" if state == "active" else "❌"
        lines.append(f"{mark} {label}（{svc}）：{state}")
    lines.append("点下方按钮可重启对应服务。")
    return ret("handle_clients", "\n".join(lines), keyboard=_clients_kb(),
               states=states,
               calls=[{"call": "service_status", "service": svc}
                      for svc, _ in SERVICES])

def client_callback(inp):
    data = s(or_val(inp.get("data"), default=""))
    parts = data.split(":")
    if len(parts) != 3 or parts[1] != "restart":
        return ret("client_callback", "参数错误，请重新打开菜单。",
                   keyboard=[back_row()], handled=False)
    idx = parse_idx(parts[2])
    item = py_item(SERVICES, idx)
    if item is None:
        return ret("client_callback", "服务不存在或列表已过期。",
                   keyboard=[back_row()], handled=False)
    svc, label = item
    norm = idx if idx >= 0 else len(SERVICES) + idx
    text = f"⚠️ 确认重启{label}（{svc}）？重启期间服务短暂不可用。"
    return ret("client_callback", text,
               keyboard=confirm_kb("restartsvc", str(norm)), handled=True,
               service=svc, label=label, index=norm,
               calls=[{"call": "confirm", "kind": "restartsvc",
                       "service": svc, "index": norm}])

# --- restart / upgrade ---
def handle_restart(inp):
    text = ("⚠️ 确认重启机器人（rbot-clone-bot）？\n"
            "将通过 systemd 重启服务，约 10 秒后恢复，"
            "期间机器人不响应消息。")
    return ret("handle_restart", text, keyboard=confirm_kb("restartbot"),
               calls=[{"call": "confirm", "kind": "restartbot"}])

def handle_upgrade(inp):
    text = ("⚠️ 确认升级？\n"
            "将拉取最新代码、安装依赖，并重启面板与机器人，"
            "约 1 分钟后恢复。升级期间请勿重复操作。")
    return ret("handle_upgrade", text, keyboard=confirm_kb("upgrade"),
               calls=[{"call": "confirm", "kind": "upgrade"}])

# --- oracleping / cfip ---
def handle_oracleping(inp):
    url = s(or_val(inp.get("url"), inp.get("regionping_url"),
                   default=REGIONPING_URL))
    text = ("🌍 Oracle 区域延迟（OraclePing）\n"
            "覆盖 43 个区域，以 HTTPS 请求预热后采样往返延迟，"
            "不是 ICMP ping，结果供选区参考。\n"
            "点下方按钮打开 regionping 页面查看。")
    kb = [[url_btn("🌍 打开 regionping", url)], back_row()]
    return ret("handle_oracleping", text, keyboard=kb, url=url, regions=43)

def handle_cfip(inp):
    text = ("⚡ Cloudflare 优选 IP\n"
            "Cloudflare 为 Anycast，同一 IP 在不同网络延迟差异大，"
            "可用 CloudflareSpeedTest 以 TCP/HTTPS 测速筛选。\n"
            "流程：① 下载 CloudflareSpeedTest；② 运行测速（TCPing/HTTPS）；"
            "③ 按延迟与下载速度挑 IP；④ 手动把域名解析改到优选 IP。\n"
            "安全提示：本机器人不自动改 DNS，改解析前先确认 IP 可用。")
    kb = [[url_btn("CloudflareSpeedTest（GitHub）", CFST_GITHUB_URL)],
          [url_btn("speed.cloudflare.com", CF_SPEED_URL)],
          back_row()]
    return ret("handle_cfip", text, keyboard=kb)

# --- dispatch ---
def oracle_dispatch_table(inp):
    table = dict(DISPATCH)
    return ret("oracle_dispatch_table",
               f"Oracle 动作分发表：{len(table)} 项",
               table=table, keys=list(table.keys()), count=len(table))

def dispatch_oracle_action(inp):
    item = s(or_val(inp.get("item"), inp.get("action"), inp.get("key"),
                    default=""))
    table = inp.get("table")
    table = table if isinstance(table, dict) else DISPATCH
    handler = table.get(item)
    if not truthy(handler):
        return ret("dispatch_oracle_action", "", handled=False, item=item,
                   handler=None)
    return ret("dispatch_oracle_action", "", handled=True, item=item,
               handler=s(handler),
               calls=[{"call": "dispatch", "item": item,
                       "handler": s(handler), "await": True}])

OPS = {
    "handle_openport": handle_openport,
    "handle_clients": handle_clients,
    "client_callback": client_callback,
    "handle_restart": handle_restart,
    "handle_upgrade": handle_upgrade,
    "handle_oracleping": handle_oracleping,
    "handle_cfip": handle_cfip,
    "oracle_dispatch_table": oracle_dispatch_table,
    "dispatch_oracle_action": dispatch_oracle_action,
}
