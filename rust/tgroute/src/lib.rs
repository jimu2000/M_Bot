//! TG menu routing / callback-data parsing (pure logic, std-only).
//! Mirrors public Python: bot.py CallbackQueryHandler registration order
//! (first pattern match wins), keyboards.py ORACLE_MENU_ITEMS numbering
//! (13 removed, never renumbered) and MENU_PAGE_SIZE pagination, and the
//! common `(query.data or "").split(":")` parsing in handlers.
//! No execution: routing only names the handler Python would dispatch to.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Pattern {
    Prefix(&'static str),
    Exact(&'static str),
    InstanceAction,
}
pub const ROUTES: &[(&str, Pattern)] = &[
    ("handlers.oracle_menu_callback", Pattern::Prefix("o:")),
    ("handlers.instance_list_callback", Pattern::Exact("i:list")),
    ("handlers.noop_callback", Pattern::Exact("i:noop")),
    (
        "handlers.instance_detail_callback",
        Pattern::Prefix("i:detail:"),
    ),
    ("handlers.instance_action_callback", Pattern::InstanceAction),
    ("handlers.confirm_callback", Pattern::Prefix("c:")),
    (
        "handlers_menu.raninfo_callback",
        Pattern::Prefix("raninfo:"),
    ),
    (
        "handlers_extra.changeip_segment_callback",
        Pattern::Prefix("cip:"),
    ),
    ("handlers.cancel_callback", Pattern::Exact("x")),
    (
        "handlers_extra.boot_preset_callback",
        Pattern::Prefix("b:boot:"),
    ),
    ("handlers_extra.boot_go_callback", Pattern::Exact("b:go")),
    (
        "handlers_extra.boot_cpu_callback",
        Pattern::Prefix("b:cpu:"),
    ),
    (
        "handlers_extra.boot_preset_load_callback",
        Pattern::Prefix("b:load:"),
    ),
    (
        "handlers_extra.boot_preset_edit_callback",
        Pattern::Prefix("b:edit:"),
    ),
    (
        "handlers_extra.boot_preset_delete_callback",
        Pattern::Prefix("b:del:"),
    ),
    (
        "handlers_extra.boot_preset_delete_confirm_callback",
        Pattern::Prefix("b:delok:"),
    ),
    ("handlers_extra.boot_form_callback", Pattern::Prefix("bf:")),
    (
        "handlers_extra.task_cancel_callback",
        Pattern::Prefix("t:cancel:"),
    ),
    (
        "handlers_extra.task_filter_callback",
        Pattern::Prefix("t:filter:"),
    ),
    (
        "handlers_extra.profile_region_callback",
        Pattern::Prefix("pr:"),
    ),
    ("handlers_extra.profile_callback", Pattern::Prefix("p:")),
    ("handlers_extra.quota_callback", Pattern::Prefix("q:")),
    (
        "handlers_extra.resize_preset_callback",
        Pattern::Prefix("r:"),
    ),
    ("handlers.noop_callback", Pattern::Exact("v:noop")),
    (
        "handlers_extra.volume_detail_callback",
        Pattern::Prefix("v:detail:"),
    ),
    (
        "handlers_extra.volume_resize_callback",
        Pattern::Prefix("v:resize:"),
    ),
    (
        "handlers_extra.volume_size_callback",
        Pattern::Prefix("v:volsize:"),
    ),
    (
        "handlers_extra.volume_delete_callback",
        Pattern::Prefix("v:delete:"),
    ),
    (
        "handlers_extra.volume_backup_callback",
        Pattern::Prefix("v:backup:"),
    ),
    (
        "handlers_extra.boot_backups_callback",
        Pattern::Exact("bb:list"),
    ),
    (
        "handlers_extra.boot_backup_paid_callback",
        Pattern::Exact("bb:paid"),
    ),
    (
        "handlers_extra.boot_backup_multiselect_callback",
        Pattern::Exact("bb:ms"),
    ),
    (
        "handlers_extra.boot_backup_mstoggle_callback",
        Pattern::Prefix("bb:mst:"),
    ),
    (
        "handlers_extra.boot_backup_msdelete_callback",
        Pattern::Exact("bb:msdel"),
    ),
    (
        "handlers_extra.boot_backup_mscancel_callback",
        Pattern::Exact("bb:mscancel"),
    ),
    (
        "handlers_extra.boot_backup_restore_callback",
        Pattern::Prefix("bb:restore:"),
    ),
    (
        "handlers_extra.boot_backup_delete_callback",
        Pattern::Prefix("bb:delete:"),
    ),
    (
        "handlers_extra.boot_shrink_start_callback",
        Pattern::Exact("bb:shrink"),
    ),
    (
        "handlers_extra.boot_shrink_pick_instance_callback",
        Pattern::Prefix("sh:inst:"),
    ),
    (
        "handlers_extra.boot_shrink_pick_helper_callback",
        Pattern::Prefix("sh:helper:"),
    ),
    (
        "handlers_extra.boot_shrink_pick_new_volume_callback",
        Pattern::Prefix("sh:newvol:"),
    ),
    (
        "handlers_extra.boot_shrink_pick_backup_callback",
        Pattern::Prefix("sh:backup:"),
    ),
    (
        "handlers_extra.boot_shrink_toggle_delete_backup_callback",
        Pattern::Exact("sh:toggle-delbackup"),
    ),
    ("handlers_extra.bootswap_callback", Pattern::Prefix("bs:")),
    ("handlers_extra.watchdog_callback", Pattern::Prefix("wd:")),
    (
        "handlers_extra.instance_boot_backup_mstoggle_callback",
        Pattern::Prefix("ib:mst:"),
    ),
    (
        "handlers_extra.instance_boot_backup_msdelete_callback",
        Pattern::Exact("ib:msdel"),
    ),
    (
        "handlers_extra.instance_boot_backup_mscancel_callback",
        Pattern::Exact("ib:mscancel"),
    ),
    (
        "handlers_extra.ipv6_create_callback",
        Pattern::Prefix("ipv6_create:"),
    ),
    (
        "handlers_extra.ipv6_delete_callback",
        Pattern::Prefix("ipv6_delete:"),
    ),
    (
        "handlers_extra.ipv6_disable_callback",
        Pattern::Prefix("ipv6_disable:"),
    ),
    (
        "handlers_extra.ipv6_enable_callback",
        Pattern::Prefix("ipv6_enable:"),
    ),
    (
        "handlers_extra.ip_create_callback",
        Pattern::Exact("ip_create"),
    ),
    (
        "handlers_extra.ip_delete_callback",
        Pattern::Prefix("ip_delete:"),
    ),
    ("handlers_extra.user_callback", Pattern::Prefix("u:")),
    ("handlers_extra.domain_callback", Pattern::Prefix("domain:")),
    ("handlers_extra.cf_callback", Pattern::Prefix("cf:")),
    ("bind_domain.bind_domain_callback", Pattern::Prefix("bd:")),
    ("bind_domain.domains_callback", Pattern::Prefix("dom:")),
    (
        "handlers_extra.batch_toggle_callback",
        Pattern::Prefix("ba:toggle:"),
    ),
    (
        "handlers_extra.batch_next_callback",
        Pattern::Exact("ba:next"),
    ),
    (
        "handlers_extra.batch_action_callback",
        Pattern::Prefix("ba:action:"),
    ),
    (
        "handlers_extra.traffic_guard_callback",
        Pattern::Prefix("g:"),
    ),
    ("handlers_extra.cost_guard_callback", Pattern::Prefix("cg:")),
    ("handlers_extra.inbox_callback", Pattern::Prefix("mb:")),
    ("handlers_extra.gfw_callback", Pattern::Prefix("gfw:")),
    ("handlers_extra.keepalive_callback", Pattern::Prefix("k:")),
    ("handlers_extra.ssl_watch_callback", Pattern::Prefix("s:")),
    ("handlers_extra.bark_callback", Pattern::Prefix("bark:")),
    (
        "handlers_extra.email_domains_callback",
        Pattern::Prefix("em:"),
    ),
    ("handlers_extra.firewall_callback", Pattern::Prefix("fw:")),
    (
        "handlers_extra.security_guard_callback",
        Pattern::Prefix("sg:"),
    ),
    ("handlers_extra.tftp_callback", Pattern::Prefix("tf:")),
    ("handlers_extra.a1_audit_callback", Pattern::Prefix("a1:")),
    (
        "handlers_extra.objectstorage_callback",
        Pattern::Prefix("os:"),
    ),
    ("handlers_extra.plan_callback", Pattern::Prefix("pl:")),
    ("handlers_extra.client_callback", Pattern::Prefix("cl:")),
    (
        "handlers_client.command_host_callback",
        Pattern::Prefix("cmd:"),
    ),
    ("handlers_client.hostkey_callback", Pattern::Prefix("hk:")),
    ("handlers_client.pubkey_callback", Pattern::Prefix("pk:")),
    ("handlers_client.oproxy_callback", Pattern::Prefix("px:")),
    ("handlers_client.uploadapi_callback", Pattern::Prefix("ua:")),
    (
        "handlers_client.memballoon_callback",
        Pattern::Prefix("mh:"),
    ),
    ("handlers_client.memclear_callback", Pattern::Prefix("mc:")),
    ("rescue_module.rescue_callback", Pattern::Prefix("rs:")),
    ("handlers_menu.oci_callback", Pattern::Prefix("oci:")),
    ("handlers_menu.admin_callback", Pattern::Prefix("adm:")),
];
pub const INSTANCE_ACTIONS: &[&str] = &[
    "start",
    "stop",
    "restart",
    "terminate",
    "ip",
    "resize",
    "rename",
    "console",
    "bootswap",
    "bootbackup-del",
    "bootbackup",
];
/// First-match routing, same order as bot.py registration.
pub fn route_callback(data: &str) -> Option<&'static str> {
    ROUTES
        .iter()
        .find(|(_, p)| match p {
            Pattern::Prefix(s) => data.starts_with(s),
            Pattern::Exact(s) => data == *s,
            Pattern::InstanceAction => data
                .strip_prefix("i:")
                .and_then(|r| r.split_once(':'))
                .is_some_and(|(a, _)| INSTANCE_ACTIONS.contains(&a)),
        })
        .map(|(h, _)| *h)
}
/// `(query.data or "").split(":")` — empty data yields [""] like Python.
pub fn parse_callback(data: Option<&str>) -> Vec<&str> {
    data.unwrap_or("").split(':').collect()
}
/// Trailing index segment (`int(data.split(":")[-1])`); None where Python
/// would raise ValueError. Underscore digits (Python int accepts) rejected.
pub fn callback_tail_index(data: &str) -> Option<i64> {
    data.rsplit(':').next()?.parse().ok()
}
/// Telegram callback_data limit: 64 bytes (keyboards.py spec).
pub fn callback_data_valid(data: &str) -> bool {
    !data.is_empty() && data.len() <= 64
}

pub const MENU_PAGE_SIZE: usize = 22;
/// (number, callback key) from ORACLE_MENU_ITEMS; 13 intentionally absent.
pub const ORACLE_MENU: &[(u32, &str)] = &[
    (1, "boot"),
    (2, "ip"),
    (3, "resume"),
    (4, "ipv6"),
    (5, "resize"),
    (6, "instances"),
    (7, "volumes"),
    (8, "users"),
    (9, "monitor"),
    (10, "autostart"),
    (11, "openport"),
    (12, "workflows"),
    (14, "clients"),
    (15, "health"),
    (16, "autoip"),
    (17, "presets"),
    (18, "subscription"),
    (19, "traffic"),
    (20, "quota"),
    (21, "tasks"),
    (22, "load"),
    (23, "memballoon"),
    (24, "memclear"),
    (25, "cost"),
    (26, "mfa"),
    (27, "disable"),
    (28, "delapi"),
    (29, "daily"),
    (30, "emails"),
    (31, "restart"),
    (32, "upgrade"),
    (33, "regions"),
    (34, "logs"),
    (35, "batch"),
    (36, "a1health"),
    (37, "traffic_guard"),
    (38, "keepalive"),
    (39, "sslwatch"),
    (40, "objectstorage"),
    (41, "email"),
    (42, "plans"),
    (43, "bark"),
    (44, "rescue"),
    (45, "oracleping"),
    (46, "cfip"),
    (47, "monthly_cost"),
    (48, "firewall"),
    (49, "a1audit"),
    (50, "emaildomains"),
    (51, "tftp"),
    (52, "cost_guard"),
    (53, "inbox"),
    (54, "security_guard"),
    (55, "domains"),
];
pub fn menu_key(number: u32) -> Option<&'static str> {
    ORACLE_MENU
        .iter()
        .find(|(n, _)| *n == number)
        .map(|(_, k)| *k)
}
pub fn menu_number(key: &str) -> Option<u32> {
    ORACLE_MENU.iter().find(|(_, k)| *k == key).map(|(n, _)| *n)
}
pub fn menu_callback(number: u32) -> Option<String> {
    menu_key(number).map(|k| format!("o:{k}"))
}
pub fn menu_page_count() -> usize {
    ORACLE_MENU.len().div_ceil(MENU_PAGE_SIZE)
}
pub fn menu_page(page: usize) -> &'static [(u32, &'static str)] {
    let start = page.saturating_mul(MENU_PAGE_SIZE);
    if start >= ORACLE_MENU.len() {
        return &[];
    }
    &ORACLE_MENU[start..(start + MENU_PAGE_SIZE).min(ORACLE_MENU.len())]
}

// ---------- schema v1 wire format (stdin JSON envelope) ----------
// Request:  {"schema_version":1,"op":"<op>","input":{...}}
// Success:  {"schema_version":1,"op":"<op>","ok":true,"result":{...}}
// Error:    {"schema_version":1,"ok":false,"error":"bad_input: ..."}
// Unknown top-level/input keys and wrong types are rejected (fail-closed);
// decision variants (action/command/url/calls/logs/...) never pass through
// because result keys are built here from an allowlist only.
pub mod json;
use json::Json;
use std::collections::BTreeMap;

pub fn error_json(message: &str) -> Json {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(1.0));
    m.insert("ok".into(), Json::Bool(false));
    m.insert("error".into(), Json::Str(message.to_string()));
    Json::Obj(m)
}
fn ok_json(op: &str, result: Json) -> String {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(1.0));
    m.insert("op".into(), Json::Str(op.to_string()));
    m.insert("ok".into(), Json::Bool(true));
    m.insert("result".into(), result);
    json::to_string(&Json::Obj(m))
}
fn obj(pairs: Vec<(&str, Json)>) -> Json {
    Json::Obj(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect())
}
fn envelope<'a>(root: &'a Json, ops: &[&str]) -> Result<(&'a str, &'a Json), String> {
    let Json::Obj(map) = root else { return Err("bad_input: root must be object".into()) };
    for k in map.keys() {
        if !matches!(k.as_str(), "schema_version" | "op" | "input") {
            return Err(format!("bad_input: unknown field '{k}'"));
        }
    }
    match root.get("schema_version") {
        Some(Json::Num(n)) if *n == 1.0 => {}
        _ => return Err("bad_input: schema_version must be 1".into()),
    }
    let op = root.get("op").and_then(Json::as_str)
        .ok_or("bad_input: op must be a string")?;
    if !ops.contains(&op) {
        return Err(format!("bad_input: unknown op '{op}'"));
    }
    let input = root.get("input").ok_or("bad_input: missing input")?;
    if !matches!(input, Json::Obj(_)) {
        return Err("bad_input: input must be object".into());
    }
    Ok((op, input))
}
fn check_keys(input: &Json, allowed: &[&str]) -> Result<(), String> {
    if let Json::Obj(map) = input {
        for k in map.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(format!("bad_input: unknown input field '{k}'"));
            }
        }
    }
    Ok(())
}
#[allow(dead_code)]
fn req_str<'a>(o: &'a Json, k: &str) -> Result<&'a str, String> {
    o.get(k).and_then(Json::as_str)
        .ok_or_else(|| format!("bad_input: field '{k}' must be a string"))
}
#[allow(dead_code)]
fn req_bool(o: &Json, k: &str) -> Result<bool, String> {
    o.get(k).and_then(Json::as_bool)
        .ok_or_else(|| format!("bad_input: field '{k}' must be a boolean"))
}
#[allow(dead_code)]
fn req_int(o: &Json, k: &str) -> Result<i64, String> {
    match o.get(k) {
        Some(Json::Num(n)) if n.is_finite() && n.fract() == 0.0
            && *n >= i64::MIN as f64 && *n <= i64::MAX as f64 => Ok(*n as i64),
        _ => Err(format!("bad_input: field '{k}' must be an integer")),
    }
}

pub fn run(input_text: &str) -> Result<String, String> {
    let root = json::parse(input_text).map_err(|e| format!("bad_input: {e}"))?;
    let (op, input) = envelope(&root,
        &["route_callback","parse_callback","callback_tail_index",
          "callback_data_valid","menu_key","menu_number","menu_callback",
          "menu_page_count","menu_page"])?;
    let result = match op {
        "route_callback" | "parse_callback" | "callback_tail_index"
        | "callback_data_valid" => {
            check_keys(input, &["data"])?;
            // parse_callback mirrors Python (data or ""): null allowed there only
            let data: Option<&str> = match input.get("data") {
                Some(Json::Null) if op == "parse_callback" => None,
                _ => Some(req_str(input, "data")?),
            };
            match op {
                "route_callback" => obj(vec![("ok", Json::Bool(true)),
                    ("handler", route_callback(data.unwrap())
                        .map(|h| Json::Str(h.into())).unwrap_or(Json::Null))]),
                "parse_callback" => obj(vec![("ok", Json::Bool(true)),
                    ("parts", Json::Arr(parse_callback(data).iter()
                        .map(|p| Json::Str(p.to_string())).collect()))]),
                "callback_tail_index" => obj(vec![("ok", Json::Bool(true)),
                    ("index", callback_tail_index(data.unwrap())
                        .map(|i| Json::Num(i as f64)).unwrap_or(Json::Null))]),
                _ => obj(vec![("ok", Json::Bool(true)),
                    ("valid", Json::Bool(callback_data_valid(data.unwrap())))]),
            }
        }
        "menu_key" | "menu_callback" => {
            check_keys(input, &["number"])?;
            let n = req_int(input, "number")?;
            if n < 0 || n > u32::MAX as i64 {
                return Err("bad_input: field 'number' out of range".into());
            }
            if op == "menu_key" {
                obj(vec![("ok", Json::Bool(true)),
                    ("key", menu_key(n as u32)
                        .map(|k| Json::Str(k.into())).unwrap_or(Json::Null))])
            } else {
                obj(vec![("ok", Json::Bool(true)),
                    ("callback", menu_callback(n as u32)
                        .map(Json::Str).unwrap_or(Json::Null))])
            }
        }
        "menu_number" => {
            check_keys(input, &["key"])?;
            obj(vec![("ok", Json::Bool(true)),
                ("number", menu_number(req_str(input, "key")?)
                    .map(|n| Json::Num(n as f64)).unwrap_or(Json::Null))])
        }
        "menu_page_count" => {
            check_keys(input, &[])?;
            obj(vec![("ok", Json::Bool(true)),
                ("count", Json::Num(menu_page_count() as f64))])
        }
        _ => { // menu_page
            check_keys(input, &["page"])?;
            let p = req_int(input, "page")?;
            if p < 0 { return Err("bad_input: field 'page' must be >= 0".into()); }
            obj(vec![("ok", Json::Bool(true)),
                ("items", Json::Arr(menu_page(p as usize).iter().map(|(n, k)|
                    Json::Arr(vec![Json::Num(*n as f64), Json::Str(k.to_string())])
                ).collect()))])
        }
    };
    Ok(ok_json(op, result))
}
