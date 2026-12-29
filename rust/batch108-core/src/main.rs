//! Batch108 pure-logic core: tgbot/bot + client_ops (VERSION 3.55, zh).
//! JSON stdin/stdout, schema_version=1. No network/file/env/time access;
//! time and subprocess results are inputs, credentials are presence only.
use serde_json::{json, Map, Value};
use std::io::Read;

const BOT_COMMANDS: [&str; 17] = ["start", "help", "oracle", "instances",
    "lang", "bark", "rescue", "domain", "command", "pubkey", "oproxy",
    "uploadapi", "oci", "clearlock", "raninfo", "me", "admin"];
const CALLBACK_PATTERNS: [&str; 88] = [
    "o", "i:list", "noop", "i:detail", "i:action", "boot", "bootbackup",
    "c", "raninfo", "cip", "x", "b", "boot:go", "cpu", "load", "edit",
    "del", "delok", "bf", "t", "cancel", "filter", "pr", "p", "q", "r",
    "v", "resize", "volsize", "delete", "backup", "bb:list", "paid",
    "ms", "mst", "msdel", "mscancel", "restore", "shrink", "sh:inst",
    "sh:helper", "sh:newvol", "sh:backup", "sh:toggle-delbackup", "bs",
    "wd", "ib:mst", "ib:msdel", "ib:mscancel", "ipv6:create",
    "ipv6:delete", "ipv6:disable", "ipv6:enable", "ip_create",
    "ip_delete", "u", "domain", "cf", "bd", "dom", "ba:toggle",
    "ba:next", "ba:action", "g", "cg", "mb", "gfw", "k", "s", "bark",
    "em", "fw", "sg", "tf", "a1", "os", "pl", "cl", "cmd", "hk", "pk",
    "px", "ua", "mh", "mc", "rs", "oci", "adm"];
const KNOWN_STATES: [&str; 6] = ["active", "inactive", "failed",
    "activating", "deactivating", "unknown"];
const ENV_KEYS: [&str; 8] = ["PATH", "HOME", "LANG", "LC_ALL", "USER",
    "SHELL", "TERM", "TZ"];
const DEFAULT_PATH: &str =
    "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin";
const PINNED_TAG: &str = "v3.7";

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Value::String(t) => !t.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn ss(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::Number(n) => {
            if let Some(f) = n.as_f64() {
                if f.fract() == 0.0 && f.abs() < 9e15 {
                    format!("{}", f as i64)
                } else { format!("{}", f) }
            } else { n.to_string() }
        }
        Value::String(t) => t.clone(),
        other => other.to_string(),
    }
}
fn get<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or(&Value::Null)
}
fn list(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn dict(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn num(v: &Value) -> Option<f64> {
    match v {
        Value::Bool(_) => None,
        Value::Number(n) => n.as_f64(),
        Value::String(t) => t.trim().parse::<f64>().ok(),
        _ => None,
    }
}
fn num_json(v: Option<f64>) -> Value {
    match v {
        None => Value::Null,
        Some(f) if f.fract() == 0.0 && f.abs() < 9e15 => json!(f as i64),
        Some(f) => json!(f),
    }
}
fn stage(inp: &Value) -> String { ss(get(inp, "error_stage")) }
fn err_text(inp: &Value, default: &str) -> String {
    let e = ss(get(inp, "error"));
    if e.is_empty() { default.into() } else { e }
}
fn result_of(inp: &Value) -> Map<String, Value> {
    // "outcome" is the bridge payload alias: rust_bridge reserves the
    // payload key "result" (envelope word), so wired call sites send
    // the captured subprocess outcome under "outcome". Fixtures and
    // the spec keep using "result"; both are accepted.
    let v = get(inp, "outcome");
    if v.is_null() { dict(get(inp, "result")) } else { dict(v) }
}
fn rc_of(r: &Map<String, Value>) -> i64 {
    let v = r.get("returncode").or_else(|| r.get("code"));
    match v.and_then(num) { Some(n) => n as i64, None => 0 }
}
fn detail_of(r: &Map<String, Value>) -> String {
    let e = ss(r.get("stderr").unwrap_or(&Value::Null));
    let t = if e.trim().is_empty() {
        ss(r.get("stdout").unwrap_or(&Value::Null))
    } else { e };
    t.trim().chars().take(300).collect()
}
fn jobs() -> Value {
    json!([
        {"name": "check_instances", "interval": 600, "first": 30},
        {"name": "daily_report", "time": "08:00",
         "timezone": "Asia/Shanghai"},
        {"name": "ssl_check", "time": "08:30", "timezone": "Asia/Shanghai"},
        {"name": "billing_check", "time": "08:00",
         "timezone": "Asia/Shanghai"},
        {"name": "gfw_check", "first": 60},
        {"name": "inbox_check", "interval": 60, "first": 60}])
}
fn str_list(v: &Value) -> Vec<String> {
    list(v).iter().map(ss).collect()
}

fn bot_constants(_inp: &Value) -> Value {
    json!({"ok": true, "monitor_interval": 600, "monitor_minutes": 10,
        "daily_time": "08:00", "ssl_time": "08:30",
        "billing_time": "08:00", "timezone": "Asia/Shanghai",
        "log_level": "INFO", "bootstrap": "sys.path root",
        "commands": BOT_COMMANDS, "command_count": 17, "jobs": jobs()})
}

fn setup_logging(inp: &Value) -> Value {
    let mut log_file = ss(get(inp, "log_file"));
    if log_file.is_empty() { log_file = "mbot.log".into(); }
    let mut level = ss(get(inp, "level")).trim().to_uppercase();
    if !["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        .contains(&level.as_str()) {
        level = "INFO".into();
    }
    json!({"ok": true,
        "calls": ["ensure_dir:700", "basic_config", "set_level:httpx",
                  "set_level:telegram"],
        "log_file": log_file, "level": level,
        "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        "encoding": "utf-8", "handlers": ["file", "stdout"],
        "quiet_loggers": {"httpx": "WARNING", "telegram": "WARNING"}})
}

fn post_init(inp: &Value) -> Value {
    let cmds = list(get(inp, "commands"));
    let names: Vec<String> = if cmds.is_empty() {
        BOT_COMMANDS.iter().map(|s| s.to_string()).collect()
    } else {
        cmds.iter().map(|c| {
            if c.is_object() { ss(get(c, "command")) } else { ss(c) }
        }).collect()
    };
    let mut logs = vec![format!("已设置 {} 个命令", names.len())];
    if truthy(get(inp, "warm_error")) || stage(inp) == "warm" {
        logs.push(format!("预热 profile 区域失败: {}",
                          err_text(inp, "warm failed")));
    }
    json!({"ok": true,
        "calls": ["set_my_commands", "create_task:warm_profile_regions"],
        "count": names.len(), "commands": names, "logs": logs})
}

fn build_application(inp: &Value) -> Value {
    let allowed = list(get(inp, "allowed"));
    if allowed.is_empty() {
        return json!({"ok": false, "error_kind": "runtime",
            "error": "管理员白名单为空，拒绝启动", "calls": [], "logs": []});
    }
    let jq = inp.get("job_queue").cloned().unwrap_or(json!(true));
    let mut logs: Vec<String> = vec![];
    let job_list = if truthy(&jq) { jobs() } else {
        logs.push("job_queue 缺失，定时任务未注册".into());
        json!([])
    };
    json!({"ok": true,
        "calls": ["builder", "post_init", "add_handlers", "add_jobs"],
        "token_present": truthy(get(inp, "token_present")),
        "concurrent_updates": 4, "allowed": allowed,
        "commands": BOT_COMMANDS, "command_count": 17,
        "callback_patterns": &CALLBACK_PATTERNS[..],
        "callback_count": CALLBACK_PATTERNS.len(),
        "text_handlers": [
            {"group": 0, "handler": "handlers_extra"},
            {"group": 1, "handler": "bind_domain"},
            {"group": 2, "handler": "handlers_client"},
            {"group": 3, "handler": "handlers_menu.oci"}],
        "document_handlers": ["handlers_client", "boot",
                              "handlers_menu.oci"],
        "unknown_command": true, "error_handler": true,
        "jobs": job_list, "logs": logs})
}

fn check_proxy(inp: &Value) -> Value {
    if !stage(inp).is_empty() || truthy(get(inp, "error")) {
        return json!({"ok": true, "value": true, "proxy": null,
            "logs": [format!("代理校验失败，继续直连: {}",
                             err_text(inp, "proxy invalid"))],
            "calls": ["validate_proxy"]});
    }
    let proxy = match get(inp, "result") { Value::String(s) => s.trim().to_string(), _ => String::new() };
    let v = if proxy.is_empty() { Value::Null } else { json!(proxy) };
    json!({"ok": true, "value": v.clone(), "proxy": v, "logs": [],
        "calls": ["validate_proxy"]})
}

fn bot_main(inp: &Value) -> Value {
    let allowed = list(get(inp, "allowed"));
    let st = stage(inp);
    let mut logs = vec!["setup_logging".to_string(), "bootstrap".into()];
    let mut calls = vec!["setup_logging".to_string(), "bootstrap".into()];
    if st == "guard" {
        logs.push(format!("启动守护检查失败: {}",
                          err_text(inp, "guard failed")));
    }
    calls.push("check_proxy".into());
    if allowed.is_empty() {
        return json!({"ok": false, "error_kind": "runtime",
            "error": "管理员白名单为空，拒绝启动",
            "calls": calls, "logs": logs});
    }
    calls.push("build_application".into());
    if st == "cleanup" {
        logs.push(format!("清理旧状态失败: {}",
                          err_text(inp, "cleanup failed")));
    }
    calls.push("cleanup".into());
    if st == "audit" {
        logs.push(format!("审计初始化失败: {}",
                          err_text(inp, "audit failed")));
    }
    calls.push("audit".into());
    calls.push("resume_tasks".into());
    let mut sorted = allowed.clone();
    sorted.sort_by(|a, b| {
        let (na, nb) = (num(a), num(b));
        match (na, nb) {
            (Some(x), Some(y)) => x.partial_cmp(&y)
                .unwrap_or(std::cmp::Ordering::Equal),
            (Some(_), None) => std::cmp::Ordering::Less,
            (None, Some(_)) => std::cmp::Ordering::Greater,
            (None, None) => ss(a).cmp(&ss(b)),
        }
    });
    logs.push(format!("管理员白名单: {}",
        sorted.iter().map(ss).collect::<Vec<_>>().join(",")));
    calls.push("run_polling".into());
    json!({"ok": true, "calls": calls, "logs": logs, "allowed": sorted,
        "allowed_updates": ["message", "callback_query"]})
}

fn client_ops_constants(_inp: &Value) -> Value {
    json!({"ok": true,
        "services": {"web": "mbot-web", "bot": "mbot-bot"},
        "panel_port": 9527,
        "timeouts": {"service": 60, "git": 120, "pip": 300, "ssh": 30,
                     "ufw": 30},
        "pinned_tag": PINNED_TAG, "pinned_commit_env": "MBOT_PINNED_COMMIT",
        "pip_version": "26.3", "ssh_user": "root",
        "known_states": KNOWN_STATES, "env_keys": ENV_KEYS})
}

fn subprocess_env(inp: &Value) -> Value {
    let env = dict(get(inp, "env"));
    let mut out = Map::new();
    for k in ENV_KEYS {
        if let Some(v) = env.get(k) {
            if truthy(v) { out.insert(k.into(), json!(ss(v))); }
        }
    }
    out.entry("PATH".to_string()).or_insert(json!(DEFAULT_PATH));
    let home_in = ss(get(inp, "home")).trim().to_string();
    let env_home = ss(env.get("HOME").unwrap_or(&Value::Null))
        .trim().to_string();
    let home = if !home_in.is_empty() { home_in }
        else if !env_home.is_empty() { env_home }
        else { "/root".into() };
    let cur = ss(out.get("HOME").unwrap_or(&Value::Null));
    if cur.is_empty() { out.insert("HOME".into(), json!(home)); }
    out.entry("LANG".to_string()).or_insert(json!("C.UTF-8"));
    // Rebuild in ENV_KEYS order to match Python dict order.
    let mut ordered = Map::new();
    for k in ENV_KEYS {
        if let Some(v) = out.get(k) { ordered.insert(k.into(), v.clone()); }
    }
    let keys: Vec<&str> = ENV_KEYS.iter()
        .filter(|k| ordered.contains_key(**k)).cloned().collect();
    json!({"ok": true, "env": ordered, "keys": keys})
}

fn run_command_spec(inp: &Value) -> Value {
    let cmd = str_list(get(inp, "cmd"));
    let timeout = num(get(inp, "timeout"));
    let st = stage(inp);
    let base = |mut m: Map<String, Value>| {
        m.insert("cmd".into(), json!(cmd));
        m.insert("capture_output".into(), json!(true));
        m.insert("text".into(), json!(true));
        m.insert("env".into(), json!("subprocess_env"));
        m.insert("timeout".into(), num_json(timeout));
        Value::Object(m)
    };
    if st == "file_not_found" || st == "os" {
        let mut m = Map::new();
        m.insert("ok".into(), json!(false));
        m.insert("error_kind".into(), json!("file_not_found"));
        m.insert("error".into(), json!(err_text(inp, "command not found")));
        return base(m);
    }
    if st == "timeout" {
        let mut m = Map::new();
        m.insert("ok".into(), json!(false));
        m.insert("error_kind".into(), json!("timeout"));
        m.insert("error".into(), json!(err_text(inp, "command timed out")));
        return base(m);
    }
    let r = result_of(inp);
    let mut m = Map::new();
    m.insert("ok".into(), json!(true));
    m.insert("returncode".into(), json!(rc_of(&r)));
    m.insert("stdout".into(),
             json!(ss(r.get("stdout").unwrap_or(&Value::Null))));
    m.insert("stderr".into(),
             json!(ss(r.get("stderr").unwrap_or(&Value::Null))));
    base(m)
}

fn pip_install(inp: &Value) -> Value {
    let args = str_list(get(inp, "args"));
    let mut label = ss(get(inp, "label"));
    if label.is_empty() { label = "pip".into(); }
    let mut exe = ss(get(inp, "executable"));
    if exe.is_empty() { exe = "python3".into(); }
    let mut cmd = vec![exe, "-m".into(), "pip".into(), "install".into()];
    cmd.extend(args);
    let st = stage(inp);
    if st == "timeout" {
        return json!({"ok": false, "error_kind": "timeout", "cmd": cmd,
            "timeout": 300, "error": format!("{} 超时", label)});
    }
    if st == "os" || st == "file_not_found" {
        return json!({"ok": false, "error_kind": "os", "cmd": cmd,
            "timeout": 300,
            "error": format!("无法运行 pip: {}",
                             err_text(inp, "pip missing"))});
    }
    let r = result_of(inp);
    if rc_of(&r) != 0 {
        let d = detail_of(&r);
        return json!({"ok": false, "error_kind": "runtime", "cmd": cmd,
            "timeout": 300, "returncode": rc_of(&r),
            "error": if d.is_empty() { format!("{} 失败", label) } else { d }});
    }
    json!({"ok": true, "cmd": cmd, "timeout": 300, "returncode": 0,
        "error": null})
}

fn unit_of(s: &str) -> Option<&'static str> {
    match s { "web" => Some("mbot-web"), "bot" => Some("mbot-bot"),
              _ => None }
}

fn service_status(inp: &Value) -> Value {
    let s = ss(get(inp, "service"));
    let unit = match unit_of(&s) {
        Some(u) => u,
        None => return json!({"ok": false, "error_kind": "value",
            "error": format!("未知服务: {}", s), "state": "unknown"}),
    };
    let cmd = json!(["systemctl", "is-active", unit]);
    if !stage(inp).is_empty() {
        return json!({"ok": true, "service": s, "unit": unit, "cmd": cmd,
            "timeout": 60, "state": "unknown"});
    }
    let r = result_of(inp);
    let mut state = ss(r.get("stdout").unwrap_or(&Value::Null))
        .trim().to_string();
    if !KNOWN_STATES.contains(&state.as_str()) { state = "unknown".into(); }
    json!({"ok": true, "service": s, "unit": unit, "cmd": cmd,
        "timeout": 60, "state": state})
}

fn restart_service(inp: &Value) -> Value {
    let s = ss(get(inp, "service"));
    let unit = match unit_of(&s) {
        Some(u) => u,
        None => return json!({"ok": false, "error_kind": "value",
            "error": format!("未知服务: {}", s)}),
    };
    let mut cmd = vec!["systemctl".to_string(), "restart".into()];
    if s == "bot" { cmd.push("--no-block".into()); }
    cmd.push(unit.into());
    let st = stage(inp);
    if st == "timeout" || st == "os" || st == "file_not_found" {
        return json!({"ok": false, "error_kind": "runtime", "service": s,
            "cmd": cmd, "timeout": 60,
            "error": err_text(inp, "restart failed")});
    }
    let r = result_of(inp);
    if rc_of(&r) != 0 {
        let d = detail_of(&r);
        return json!({"ok": false, "error_kind": "runtime", "service": s,
            "cmd": cmd, "timeout": 60, "returncode": rc_of(&r),
            "error": if d.is_empty() { "重启失败".into() } else { d }});
    }
    json!({"ok": true, "service": s, "cmd": cmd, "timeout": 60,
        "value": null, "error": null})
}

fn is_git_repo(inp: &Value) -> Value {
    let mut path = ss(get(inp, "path"));
    if path.is_empty() { path = ".".into(); }
    let cmd = json!(["git", "-C", path, "rev-parse",
                     "--is-inside-work-tree"]);
    if !stage(inp).is_empty() {
        return json!({"ok": true, "path": path, "cmd": cmd, "timeout": 120,
            "value": false});
    }
    let r = result_of(inp);
    let v = rc_of(&r) == 0 &&
        ss(r.get("stdout").unwrap_or(&Value::Null)).trim() == "true";
    json!({"ok": true, "path": path, "cmd": cmd, "timeout": 120,
        "value": v})
}

fn git_rev_parse(inp: &Value) -> Value {
    let mut path = ss(get(inp, "path"));
    if path.is_empty() { path = ".".into(); }
    let args = str_list(get(inp, "args"));
    let mut cmd = vec!["git".to_string(), "-C".into(), path.clone(),
                       "rev-parse".into()];
    cmd.extend(args);
    if !stage(inp).is_empty() {
        return json!({"ok": true, "path": path, "cmd": cmd, "timeout": 120,
            "value": null});
    }
    let r = result_of(inp);
    if rc_of(&r) != 0 {
        return json!({"ok": true, "path": path, "cmd": cmd, "timeout": 120,
            "value": null});
    }
    let out = ss(r.get("stdout").unwrap_or(&Value::Null))
        .trim().to_string();
    json!({"ok": true, "path": path, "cmd": cmd, "timeout": 120,
        "value": if out.is_empty() { Value::Null } else { json!(out) }})
}

fn verify_pinned_release(inp: &Value) -> Value {
    let mut path = ss(get(inp, "path"));
    if path.is_empty() { path = ".".into(); }
    let mut tag = ss(get(inp, "tag")).trim().to_string();
    if tag.is_empty() { tag = PINNED_TAG.into(); }
    let commit = ss(get(inp, "commit")).trim().to_string();
    let head = ss(get(inp, "head")).trim().to_string();
    let tag_head = ss(get(inp, "tag_head")).trim().to_string();
    if head.is_empty() || tag_head.is_empty() || head != tag_head {
        return json!({"ok": false, "error_kind": "runtime", "path": path,
            "tag": tag, "error": "当前提交与固定版本标签不一致，拒绝升级",
            "logs": []});
    }
    if !commit.is_empty() && (tag_head != commit || head != commit) {
        return json!({"ok": false, "error_kind": "runtime", "path": path,
            "tag": tag, "error": "固定提交校验失败，拒绝升级",
            "logs": []});
    }
    let tv = get(inp, "tag_verify");
    let tv_bad = stage(inp) == "tag_verify" ||
        (tv.is_object() && rc_of(&dict(tv)) != 0) ||
        tv.as_bool() == Some(false);
    let logs: Vec<String> = if tv_bad {
        vec![format!("标签签名校验失败（继续）: {}",
                     err_text(inp, "tag verify failed"))]
    } else { vec![] };
    json!({"ok": true, "path": path, "tag": tag, "value": tag_head,
        "logs": logs,
        "calls": ["git rev-parse HEAD",
                  format!("git rev-parse {}^{{commit}}", tag),
                  format!("git tag -v {}", tag)]})
}

fn stage_result(inp: &Value, name: &str) -> Map<String, Value> {
    dict(get(&Value::Object(dict(get(inp, "stage_results"))), name))
}

fn upgrade_client(inp: &Value) -> Value {
    let mut path = ss(get(inp, "path"));
    if path.is_empty() { path = ".".into(); }
    let mut tag = ss(get(inp, "tag")).trim().to_string();
    if tag.is_empty() { tag = PINNED_TAG.into(); }
    let commit = ss(get(inp, "commit")).trim().to_string();
    let mut calls: Vec<String> = vec![];
    let fail = |kind: &str, error: String, calls: &Vec<String>| {
        json!({"ok": false, "error_kind": kind, "path": path, "tag": tag,
            "error": error, "calls": calls, "logs": []})
    };
    if get(inp, "is_git").as_bool() == Some(false) ||
        stage(inp) == "not_git" {
        return fail("value", "不是 git 仓库，无法自动升级".into(), &calls);
    }
    for (name, label) in [("fetch", "拉取代码"), ("checkout", "切换版本")] {
        let r = stage_result(inp, name);
        let mut st = ss(r.get("error_stage").unwrap_or(&Value::Null));
        if st.is_empty() && name == "fetch" &&
            (stage(inp) == "timeout" || stage(inp) == "os") {
            st = stage(inp);
        }
        calls.push(format!("git {}", name));
        if st == "timeout" {
            return fail("timeout", format!("{}超时", label), &calls);
        }
        if st == "os" || st == "file_not_found" {
            let e = ss(r.get("error").unwrap_or(&Value::Null));
            return fail("os", format!("{}失败: {}", label,
                if e.is_empty() { "git missing".into() } else { e }),
                &calls);
        }
        if rc_of(&r) != 0 {
            let d = detail_of(&r);
            return fail("runtime",
                if d.is_empty() { format!("{}失败", label) } else { d },
                &calls);
        }
        if name == "fetch" {
            let mut tag_head =
                ss(r.get("tag_head").unwrap_or(&Value::Null))
                    .trim().to_string();
            if tag_head.is_empty() {
                tag_head = ss(get(inp, "tag_head")).trim().to_string();
            }
            if tag_head.is_empty() {
                return fail("runtime",
                    format!("找不到固定版本标签 {}，拒绝升级", tag),
                    &calls);
            }
            if !commit.is_empty() && tag_head != commit {
                return fail("runtime", "固定提交校验失败，拒绝升级".into(),
                            &calls);
            }
            calls.push(format!("git checkout {}", tag));
        }
    }
    calls.push("verify_pinned_release".into());
    let mut lock = get(inp, "lock_content").clone();
    if lock.is_null() {
        lock = stage_result(inp, "lock").get("content")
            .cloned().unwrap_or(Value::Null);
    }
    let lock_s = match &lock {
        Value::String(t) if !t.is_empty() => t.clone(),
        _ => return fail("runtime", "缺少 requirements.lock，拒绝升级".into(),
                         &calls),
    };
    let pip_ok = lock_s.lines().any(|l| {
        l.starts_with("pip==26.3") &&
            matches!(l.chars().nth(9), Some(' ') | Some('\t'))
    });
    if !pip_ok {
        return fail("runtime",
            "requirements.lock 未固定 pip==26.3，拒绝升级".into(), &calls);
    }
    calls.push("pip install --require-hashes -r requirements.lock".into());
    calls.push("pip install --require-hashes -r requirements.txt".into());
    calls.push("restart_service web".into());
    calls.push("restart_service bot".into());
    json!({"ok": true, "path": path, "tag": tag, "calls": calls,
        "logs": [], "text": format!("✅ 已升级到 {}", tag)})
}

fn ufw_allow_port(inp: &Value) -> Value {
    let port_n = num(get(inp, "port"));
    let port = match port_n {
        Some(n) if n.fract() == 0.0 && n >= 1.0 && n <= 65535.0 => n as i64,
        _ => return json!({"ok": false, "error_kind": "value",
            "error": format!("端口不合法: {}", ss(get(inp, "port")))}),
    };
    let host = ss(get(inp, "host")).trim().to_string();
    let mut user = ss(get(inp, "user")).trim().to_string();
    if user.is_empty() { user = "root".into(); }
    let results = list(get(inp, "results"));
    if host.is_empty() {
        let r = if !results.is_empty() { dict(&results[0]) }
            else { Map::new() };
        let mut st = ss(r.get("error_stage").unwrap_or(&Value::Null));
        if st.is_empty() { st = stage(inp); }
        let cmd = json!(["ufw", "allow", format!("{}/tcp", port)]);
        if st == "timeout" {
            return json!({"ok": false, "error_kind": "timeout", "cmd": cmd,
                "timeout": 30, "error": "本机 ufw 执行超时"});
        }
        if st == "os" || st == "file_not_found" {
            let e = ss(r.get("error").unwrap_or(&Value::Null));
            return json!({"ok": false, "error_kind": "os", "cmd": cmd,
                "timeout": 30,
                "error": format!("无法运行 ufw: {}",
                    if e.is_empty() { err_text(inp, "ufw missing") }
                    else { e })});
        }
        if rc_of(&r) != 0 {
            let d = detail_of(&r);
            return json!({"ok": false, "error_kind": "runtime", "cmd": cmd,
                "timeout": 30, "returncode": rc_of(&r),
                "error": if d.is_empty() { "ufw 执行失败".into() }
                         else { d }});
        }
        return json!({"ok": true, "cmd": cmd, "timeout": 30, "port": port,
            "via": "local", "text": format!("✅ 已放行 {}/tcp", port)});
    }
    let mut ports: Vec<i64> = vec![];
    let recorded = if inp.get("recorded_port").is_some() {
        get(inp, "recorded_port").clone()
    } else { get(inp, "ssh_port").clone() };
    let default_port = if inp.get("default_port").is_some() {
        get(inp, "default_port").clone()
    } else { json!(16789) };
    for cand in [recorded, default_port, json!(22)] {
        if let Some(n) = num(&cand) {
            if n.fract() == 0.0 && n >= 1.0 && n <= 65535.0 &&
                !ports.contains(&(n as i64)) {
                ports.push(n as i64);
            }
        }
    }
    let mut attempts: Vec<Value> = vec![];
    for (i, sp) in ports.iter().enumerate() {
        let cmd = json!(["ssh", "-o", "BatchMode=yes", "-o",
            "ConnectTimeout=10", "-p", sp.to_string(),
            format!("{}@{}", user, host), format!("ufw allow {}/tcp", port)]);
        attempts.push(json!({"ssh_port": sp, "cmd": cmd}));
        let r = if i < results.len() { dict(&results[i]) }
            else { Map::new() };
        let st = ss(r.get("error_stage").unwrap_or(&Value::Null));
        if st == "timeout" || rc_of(&r) == 255 { continue; }
        if st == "os" || st == "file_not_found" {
            let e = ss(r.get("error").unwrap_or(&Value::Null));
            return json!({"ok": false, "error_kind": "runtime",
                "port": port, "attempts": attempts,
                "error": if e.is_empty() { "无法运行 ssh".into() }
                         else { e }});
        }
        if rc_of(&r) != 0 {
            let d = detail_of(&r);
            return json!({"ok": false, "error_kind": "runtime",
                "port": port, "attempts": attempts,
                "returncode": rc_of(&r),
                "error": if d.is_empty() { "ufw 执行失败".into() }
                         else { d }});
        }
        return json!({"ok": true, "port": port, "via": "ssh",
            "ssh_port": sp, "attempts": attempts,
            "text": format!("✅ 已放行 {}/tcp", port)});
    }
    json!({"ok": false, "error_kind": "runtime", "port": port,
        "attempts": attempts, "error": "SSH 连接失败，未能放行端口"})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "bot_constants" => bot_constants(inp),
        "setup_logging" => setup_logging(inp),
        "post_init" => post_init(inp),
        "build_application" => build_application(inp),
        "check_proxy" => check_proxy(inp),
        "bot_main" => bot_main(inp),
        "client_ops_constants" => client_ops_constants(inp),
        "subprocess_env" => subprocess_env(inp),
        "run_command_spec" => run_command_spec(inp),
        "pip_install" => pip_install(inp),
        "service_status" => service_status(inp),
        "restart_service" => restart_service(inp),
        "is_git_repo" => is_git_repo(inp),
        "git_rev_parse" => git_rev_parse(inp),
        "verify_pinned_release" => verify_pinned_release(inp),
        "upgrade_client" => upgrade_client(inp),
        "ufw_allow_port" => ufw_allow_port(inp),
        _ => return None,
    })
}

fn fail(code: &str, message: &str) -> ! {
    println!("{}", json!({"ok": false,
        "error": {"code": code, "message": message}}));
    std::process::exit(1);
}

fn main() {
    let mut raw = String::new();
    let mut buf = [0u8; 8192];
    let mut stdin = std::io::stdin().lock();
    loop {
        match stdin.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                raw.push_str(&String::from_utf8_lossy(&buf[..n]));
                if raw.len() > 1024 * 1024 {
                    fail("bad_input", "input exceeds 1MiB");
                }
            }
            Err(_) => fail("bad_json", "cannot read stdin"),
        }
    }
    let req: Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid JSON"),
    };
    if req.get("schema_version").and_then(|v| v.as_i64()) != Some(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = ss(get(&req, "op"));
    let inp = get(&req, "input").clone();
    if !inp.is_object() && !inp.is_null() {
        fail("bad_input", "input must be an object");
    }
    let inp = if inp.is_null() { json!({}) } else { inp };
    match dispatch(&op, &inp) {
        Some(result) => println!("{}", json!({"ok": true, "result": result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn constants_counts() {
        let r = bot_constants(&json!({}));
        assert_eq!(get(&r, "command_count").as_i64(), Some(17));
        let c = client_ops_constants(&json!({}));
        assert_eq!(get(&c, "panel_port").as_i64(), Some(9527));
    }
    #[test]
    fn allowed_empty_rejected() {
        let r = build_application(&json!({"allowed": []}));
        assert_eq!(get(&r, "ok").as_bool(), Some(false));
        let r = bot_main(&json!({"allowed": [2, 1]}));
        assert_eq!(get(&r, "allowed"), &json!([1, 2]));
    }
    #[test]
    fn service_and_ufw() {
        let r = service_status(&json!({"service": "web",
            "result": {"stdout": "active\n"}}));
        assert_eq!(ss(get(&r, "state")), "active");
        let r = ufw_allow_port(&json!({"port": 9527,
            "host": "203.0.113.10", "recorded_port": 16789,
            "results": [{"returncode": 255}, {"returncode": 0}]}));
        assert_eq!(get(&r, "ssh_port").as_i64(), Some(22));
    }
    #[test]
    fn upgrade_lock_pin() {
        let r = upgrade_client(&json!({"path": "/opt/rbot-clone",
            "stage_results": {"fetch": {"tag_head": "abc"},
                              "checkout": {}},
            "lock_content": "pip==26.3 --hash=sha256:x\n"}));
        assert_eq!(get(&r, "ok").as_bool(), Some(true));
        let r = verify_pinned_release(&json!({"head": "a",
            "tag_head": "b"}));
        assert_eq!(get(&r, "ok").as_bool(), Some(false));
    }
}
