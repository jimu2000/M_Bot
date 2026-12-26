// Batch119 pure logic core: scripts/auto_release (VERSION 3.56, zh).
// JSON stdin/stdout, schema_version=1. No network/file/env/system time.
// Subprocess results, HEAD and dates are inputs; effects are calls/logs.
use serde_json::{json, Map, Value};
use std::io::Read;

const VERSION: &str = "3.56";
const DEFAULT_REPO: &str = "jimu2000/M_Bot";

type Inp = Map<String, Value>;

fn s(v: Option<&Value>) -> String {
    match v {
        Some(Value::String(x)) => x.clone(),
        _ => String::new(),
    }
}
fn strip(v: Option<&Value>) -> String {
    s(v).trim().to_string()
}
fn d(v: Option<&Value>) -> Inp {
    match v {
        Some(Value::Object(o)) => o.clone(),
        _ => Map::new(),
    }
}
fn lst(v: Option<&Value>) -> Vec<Value> {
    match v {
        Some(Value::Array(a)) => a.clone(),
        _ => Vec::new(),
    }
}
fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) => false,
        Some(Value::Bool(b)) => *b,
        Some(Value::Number(n)) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Some(Value::String(x)) => !x.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
    }
}
fn as_int(v: Option<&Value>) -> i64 {
    match v {
        Some(Value::Bool(b)) => *b as i64,
        Some(Value::Number(n)) => n.as_i64().unwrap_or_else(|| n.as_f64().unwrap_or(0.0) as i64),
        Some(Value::String(x)) => x.trim().parse::<i64>().unwrap_or(0),
        _ => 0,
    }
}
fn arg_list(v: Option<&Value>) -> Vec<String> {
    lst(v).iter().map(|x| match x {
        Value::String(t) => t.clone(),
        other => serde_json::to_string(other).unwrap_or_default(),
    }).collect()
}
struct Res { returncode: i64, stdout: String, stderr: String }
fn result_of(inp: &Inp) -> Res {
    let r = d(inp.get("result"));
    Res { returncode: as_int(r.get("returncode")),
          stdout: s(r.get("stdout")), stderr: s(r.get("stderr")) }
}
fn ver_key_of(tag: &str) -> Option<[i64; 3]> {
    let rest = tag.strip_prefix('v')?;
    let parts: Vec<&str> = rest.split('.').collect();
    if parts.len() != 3 { return None; }
    let mut key = [0i64; 3];
    for (i, p) in parts.iter().enumerate() {
        if p.is_empty() || !p.chars().all(|c| c.is_ascii_digit()) { return None; }
        key[i] = p.parse().ok()?;
    }
    Some(key)
}
fn first_str(inp: &Inp, keys: &[&str]) -> String {
    for k in keys {
        let v = strip(inp.get(*k));
        if !v.is_empty() { return v; }
    }
    String::new()
}

// Hand-written validators (no regex dependency): repo/path/ref are spliced
// into gh api paths and the release-notes bash install line, so anything
// outside a tight ASCII charset (newline, backtick, space, ?&#, ..) is
// rejected before any call or note is built.
fn valid_repo(repo: &str) -> bool {
    let mut parts = repo.split('/');
    let (owner, name) = match (parts.next(), parts.next(), parts.next()) {
        (Some(o), Some(n), None) => (o, n),
        _ => return false,
    };
    if owner.is_empty() || owner.chars().count() > 39
        || name.is_empty() || name.chars().count() > 100 {
        return false;
    }
    if !owner.chars().all(|c| c.is_ascii_alphanumeric() || c == '-')
        || owner.starts_with('-') || owner.ends_with('-')
        || owner.contains("--") {
        return false;
    }
    if name == "." || name == ".." { return false; }
    name.chars().all(|c| c.is_ascii_alphanumeric()
        || matches!(c, '.' | '_' | '-'))
}
fn valid_path(path: &str) -> bool {
    if path.is_empty() || path.chars().count() > 1024 { return false; }
    path.split('/').all(|seg| !seg.is_empty() && seg != "." && seg != ".."
        && seg.chars().all(|c| c.is_ascii_alphanumeric()
            || matches!(c, '.' | '_' | '-' | '~')))
}
fn valid_ref(r: &str) -> bool {
    if r.is_empty() || r.chars().count() > 255 { return false; }
    if r.starts_with('-') || r.starts_with('/') || r.ends_with('/')
        || r.starts_with('.') || r.ends_with('.')
        || r.contains("..") || r.contains("//") || r.contains("@{") {
        return false;
    }
    r.split('/').all(|seg| !seg.is_empty() && !seg.starts_with('.')
            && !seg.ends_with(".lock"))
        && r.chars().all(|c| c.is_ascii_alphanumeric()
            || matches!(c, '.' | '_' | '-' | '/'))
}

fn version_key(inp: &Inp) -> Value {
    let tag = first_str(inp, &["tag", "version", "value"]);
    let key = ver_key_of(&tag);
    json!({"ok": true, "version": VERSION, "tag": tag,
           "matched": key.is_some(),
           "key": key.map(|k| json!([k[0], k[1], k[2]])),
           "calls": [], "logs": []})
}

fn gh_failure(args: &[String], stderr: &str) -> String {
    let mut msg = format!("gh {} failed", args.join(" "));
    let err = stderr.trim();
    if !err.is_empty() { msg += &format!(": {}", err); }
    msg
}

fn gh_command(inp: &Inp) -> Value {
    let args = arg_list(inp.get("args"));
    let check = if inp.contains_key("check") { truthy(inp.get("check")) } else { true };
    let r = result_of(inp);
    let (raises, message) = if check && r.returncode != 0 {
        (json!("RuntimeError"), json!(gh_failure(&args, &r.stderr)))
    } else { (Value::Null, Value::Null) };
    let mut argv = vec!["gh".to_string()];
    argv.extend(args.iter().cloned());
    json!({"ok": raises.is_null(), "version": VERSION, "argv": argv,
           "capture_output": true, "text": true, "check": check,
           "returncode": r.returncode, "stdout": r.stdout,
           "stderr": r.stderr, "raises": raises, "message": message,
           "calls": [argv], "logs": []})
}

fn gh_json(inp: &Inp) -> Value {
    let args = arg_list(inp.get("args"));
    let r = result_of(inp);
    let raw = {
        let t = r.stdout.trim();
        if t.is_empty() { "null".to_string() } else { t.to_string() }
    };
    let (value, raises, message) = if strip(inp.get("error_stage")) == "json" {
        (Value::Null, json!("JSONDecodeError"), json!("invalid JSON from gh"))
    } else {
        match serde_json::from_str::<Value>(&raw) {
            Ok(v) => (v, Value::Null, Value::Null),
            Err(_) => (Value::Null, json!("JSONDecodeError"),
                       json!("invalid JSON from gh")),
        }
    };
    let mut argv = vec!["gh".to_string()];
    argv.extend(args.iter().cloned());
    json!({"ok": raises.is_null(), "version": VERSION, "argv": argv,
           "returncode": r.returncode, "stdout": r.stdout, "value": value,
           "raises": raises, "message": message,
           "calls": [argv], "logs": []})
}

fn fetch_repo_file(inp: &Inp) -> Value {
    let repo = {
        let x = strip(inp.get("repo"));
        if x.is_empty() { DEFAULT_REPO.to_string() } else { x }
    };
    let path = strip(inp.get("path"));
    let refr = {
        let x = strip(inp.get("ref"));
        if x.is_empty() { "main".to_string() } else { x }
    };
    let invalid = if !valid_repo(&repo) { Some("invalid repo") }
        else if !valid_path(&path) { Some("invalid path") }
        else if !valid_ref(&refr) { Some("invalid ref") }
        else { None };
    if let Some(message) = invalid {
        return json!({"ok": false, "version": VERSION, "repo": repo,
            "path": path, "ref": refr, "argv": [], "check": false,
            "returncode": 1, "text": "", "raises": "ValueError",
            "message": message, "calls": [], "logs": []});
    }
    let r = result_of(inp);
    let argv = vec!["gh".to_string(), "api".to_string(),
                    format!("repos/{}/contents/{}?ref={}", repo, path, refr),
                    "-H".to_string(),
                    "Accept: application/vnd.github.raw".to_string()];
    let text = if r.returncode == 0 { r.stdout.clone() } else { String::new() };
    json!({"ok": true, "version": VERSION, "repo": repo, "path": path,
           "ref": refr, "argv": argv, "check": false,
           "returncode": r.returncode, "text": text,
           "calls": [argv], "logs": []})
}

struct Section { version: String, date: String, body: String }
fn parse_heading(line: &str) -> Option<(String, String)> {
    let rest = line.strip_prefix("## [")?;
    let close = rest.find(']')?;
    let ver = &rest[..close];
    let parts: Vec<&str> = ver.split('.').collect();
    if parts.len() != 3
        || parts.iter().any(|p| p.is_empty() || !p.chars().all(|c| c.is_ascii_digit())) {
        return None;
    }
    let mut tail = rest[close + 1..].trim_start_matches([' ', '\t']);
    if let Some(t) = tail.strip_prefix('-') { tail = t; }
    Some((ver.to_string(), tail.trim().to_string()))
}
fn parse_changelog(text: &str) -> Vec<Section> {
    let mut sections: Vec<Section> = Vec::new();
    let mut lines: Vec<String> = Vec::new();
    let mut cur: Option<(String, String)> = None;
    for raw in text.split('\n') {
        let line = raw.strip_suffix('\r').unwrap_or(raw);
        if let Some((ver, date)) = parse_heading(line) {
            if let Some((v, dt)) = cur.take() {
                sections.push(Section { version: v, date: dt,
                    body: lines.join("\n").trim().to_string() });
                lines = Vec::new();
            }
            cur = Some((ver, date));
        } else if cur.is_some() {
            lines.push(line.to_string());
        }
    }
    if let Some((v, dt)) = cur.take() {
        sections.push(Section { version: v, date: dt,
            body: lines.join("\n").trim().to_string() });
    }
    sections
}
fn norm_version(v: Option<&Value>) -> String {
    let t = strip(v);
    t.strip_prefix('v').map(|x| x.to_string()).unwrap_or(t)
}

fn changelog_section(inp: &Inp) -> Value {
    let text = {
        let a = s(inp.get("text"));
        if a.is_empty() { s(inp.get("changelog")) } else { a }
    };
    let version = {
        let a = norm_version(inp.get("version"));
        if a.is_empty() { norm_version(inp.get("tag")) } else { a }
    };
    let hits: Vec<Section> = parse_changelog(&text).into_iter()
        .filter(|x| x.version == version).collect();
    let bodies: Vec<String> = hits.iter().map(|x| x.body.clone())
        .filter(|b| !b.is_empty()).collect();
    let date = hits.first().map(|x| x.date.clone()).unwrap_or_default();
    json!({"ok": true, "version": VERSION, "target_version": version,
           "found": !hits.is_empty(),
           "date": if date.is_empty() { Value::Null } else { json!(date) },
           "body": bodies.join("\n\n"), "sections": hits.len(),
           "calls": [], "logs": []})
}

fn tidy_text(body: &str) -> (String, usize) {
    let mut kept: Vec<String> = Vec::new();
    let mut removed = 0usize;
    for raw in body.split('\n') {
        let line = raw.strip_suffix('\r').unwrap_or(raw);
        let t = line.trim_start();
        let is_tidy = t.strip_prefix('-').map(|rest| {
            let r = rest.trim_start();
            r.starts_with("**升版到") || r.starts_with("**Version bump")
        }).unwrap_or(false);
        if is_tidy { removed += 1; } else { kept.push(line.to_string()); }
    }
    let mut text = kept.join("\n");
    while text.contains("\n\n\n") { text = text.replace("\n\n\n", "\n\n"); }
    (text.trim().to_string(), removed)
}

fn tidy_changelog(inp: &Inp) -> Value {
    let body = {
        let a = s(inp.get("body"));
        if a.is_empty() { s(inp.get("text")) } else { a }
    };
    let (text, removed) = tidy_text(&body);
    json!({"ok": true, "version": VERSION, "text": text,
           "removed": removed, "calls": [], "logs": []})
}

fn section_body(v: Option<&Value>) -> (String, String) {
    match v {
        Some(Value::Object(o)) => (strip(o.get("date")),
                                   tidy_text(&s(o.get("body"))).0),
        Some(Value::String(t)) => (String::new(), tidy_text(t).0),
        _ => (String::new(), String::new()),
    }
}

fn build_notes(repo: &str, tag: &str, cn: Option<&Value>,
               en: Option<&Value>, date: Option<&Value>) -> (String, String) {
    let (cn_date, mut cn_body) = section_body(cn);
    let (en_date, mut en_body) = section_body(en);
    let mut when = strip(date);
    if when.is_empty() { when = cn_date; }
    if when.is_empty() { when = en_date; }
    if cn_body.is_empty() { cn_body = en_body.clone(); }
    if en_body.is_empty() { en_body = cn_body.clone(); }
    if cn_body.is_empty() {
        cn_body = "- 本次发布无详细说明。".to_string();
        en_body = "- No detailed notes for this release.".to_string();
    }
    let mut meta = if when.is_empty() {
        format!("> 标签：{}", tag)
    } else {
        format!("> 发布日期：{} · 标签：{}", when, tag)
    };
    meta += &format!(
        " · [文档](https://github.com/{}/blob/main/README.md) · [更新日志](https://github.com/{}/blob/main/CHANGELOG.md) · [Changelog](https://github.com/{}/blob/main/CHANGELOG.en.md)",
        repo, repo, repo);
    let lines = vec![
        format!("# M.Bot {}", tag), String::new(), meta, String::new(),
        "## 中文".to_string(), String::new(), cn_body, String::new(),
        "## English".to_string(), String::new(), en_body, String::new(),
        "## 安装 / Install".to_string(), String::new(),
        "```bash".to_string(),
        format!("wget -O install.sh https://raw.githubusercontent.com/{}/main/install.sh", repo),
        "bash install.sh".to_string(),
        "# 已安装升级 / Upgrade an existing install:".to_string(),
        "bash install.sh --upgrade".to_string(),
        "```".to_string(),
    ];
    (lines.join("\n") + "\n", when)
}

fn release_notes(inp: &Inp) -> Value {
    let repo = {
        let x = strip(inp.get("repo"));
        if x.is_empty() { DEFAULT_REPO.to_string() } else { x }
    };
    let tag = strip(inp.get("tag"));
    if !valid_repo(&repo) {
        return json!({"ok": false, "version": VERSION, "repo": repo,
            "tag": tag, "date": Value::Null,
            "title": format!("M.Bot {}", tag), "notes": "",
            "raises": "ValueError", "message": "invalid repo",
            "calls": [], "logs": []});
    }
    let (notes, when) = build_notes(&repo, &tag, inp.get("cn"),
                                    inp.get("en"), inp.get("date"));
    json!({"ok": true, "version": VERSION, "repo": repo, "tag": tag,
           "date": if when.is_empty() { Value::Null } else { json!(when) },
           "title": format!("M.Bot {}", tag), "notes": notes,
           "calls": [], "logs": []})
}

fn parse_main_args(inp: &Inp) -> (String, bool, bool) {
    let mut repo = String::new();
    let mut dry = false;
    let mut refresh = false;
    match inp.get("args") {
        Some(Value::Object(a)) => {
            repo = strip(a.get("repo"));
            dry = truthy(a.get("dry")) || truthy(a.get("dry_run"));
            refresh = truthy(a.get("refresh"));
        }
        Some(Value::Array(_)) => {
            let items = arg_list(inp.get("args"));
            let mut i = 0;
            while i < items.len() {
                let a = items[i].clone();
                if a == "--dry" || a == "--dry-run" { dry = true; }
                else if a == "--refresh" { refresh = true; }
                else if a == "--repo" && i + 1 < items.len() {
                    i += 1;
                    repo = items[i].trim().to_string();
                } else if let Some(v) = a.strip_prefix("--repo=") {
                    repo = v.trim().to_string();
                }
                i += 1;
            }
        }
        _ => {}
    }
    if repo.is_empty() { repo = strip(inp.get("repo")); }
    if truthy(inp.get("dry")) || truthy(inp.get("dry_run")) { dry = true; }
    if truthy(inp.get("refresh")) { refresh = true; }
    if repo.is_empty() { repo = DEFAULT_REPO.to_string(); }
    (repo, dry, refresh)
}

fn names_from(items: Vec<Value>) -> Vec<String> {
    let mut out = Vec::new();
    for item in items {
        let name = match &item {
            Value::Object(o) => {
                let a = strip(o.get("name"));
                if a.is_empty() { strip(o.get("tag_name")) } else { a }
            }
            _ => strip(Some(&item)),
        };
        if !name.is_empty() { out.push(name); }
    }
    out
}
fn release_tags(inp: &Inp) -> Vec<String> {
    match inp.get("releases") {
        Some(Value::Object(rel)) => {
            let mut names = Vec::new();
            let a = strip(rel.get("tag_name"));
            let name = if a.is_empty() { strip(rel.get("tag")) } else { a };
            if !name.is_empty() { names.push(name); }
            for item in lst(rel.get("items")) {
                let n = match &item {
                    Value::Object(o) => {
                        let x = strip(o.get("tag_name"));
                        if x.is_empty() { strip(o.get("tag")) } else { x }
                    }
                    _ => strip(Some(&item)),
                };
                if !n.is_empty() { names.push(n); }
            }
            names
        }
        _ => {
            let mut names = Vec::new();
            for item in lst(inp.get("releases")) {
                let n = match &item {
                    Value::Object(o) => {
                        let x = strip(o.get("tag_name"));
                        if x.is_empty() { strip(o.get("tag")) } else { x }
                    }
                    _ => strip(Some(&item)),
                };
                if !n.is_empty() { names.push(n); }
            }
            names
        }
    }
}

fn normalize_release_version(v: Option<&Value>) -> Option<String> {
    let t = norm_version(v);
    let mut parts: Vec<&str> = t.split('.').collect();
    if parts.len() == 2 && parts.iter().all(|p| !p.is_empty()
        && p.chars().all(|c| c.is_ascii_digit())) {
        parts.push("0");
    }
    if parts.len() == 3 && parts.iter().all(|p| !p.is_empty()
        && p.chars().all(|c| c.is_ascii_digit())) {
        let nums: Vec<String> = parts.iter()
            .map(|p| p.parse::<i64>().unwrap_or(0).to_string()).collect();
        return Some(nums.join("."));
    }
    None
}

fn auto_release_main(inp: &Inp) -> Value {
    let (repo, dry, refresh) = parse_main_args(inp);
    if !valid_repo(&repo) {
        return json!({"version": VERSION, "repo": repo, "dry_run": dry,
            "refresh": refresh, "tags_sorted": [], "latest_tag": Value::Null,
            "ok": false, "release_version": Value::Null, "tag": Value::Null,
            "tag_exists": false, "release_exists": false,
            "latest_release": Value::Null, "action": "INVALID_REPO",
            "actions": ["INVALID_REPO"], "notes": Value::Null,
            "title": Value::Null, "return_code": 1,
            "raises": "ValueError", "message": "invalid repo",
            "calls": [], "logs": ["INVALID_REPO"]});
    }
    let mut calls: Vec<Value> = Vec::new();
    let mut logs: Vec<String> = Vec::new();
    let mut actions: Vec<String> = Vec::new();
    calls.push(json!(["gh", "api",
        format!("repos/{}/tags?per_page=100", repo), "--paginate"]));
    let all_tags = names_from(lst(inp.get("tags")));
    let mut version_tags: Vec<String> = all_tags.iter()
        .filter(|t| ver_key_of(t).is_some()).cloned().collect();
    version_tags.sort_by_key(|t| ver_key_of(t).unwrap());
    let latest_tag = version_tags.last().cloned();
    let rel_version = normalize_release_version(inp.get("version"));
    let head = strip(inp.get("head"));
    let base = |extra: Value| -> Value {
        let mut m = Map::new();
        m.insert("version".into(), json!(VERSION));
        m.insert("repo".into(), json!(repo));
        m.insert("dry_run".into(), json!(dry));
        m.insert("refresh".into(), json!(refresh));
        m.insert("tags_sorted".into(), json!(version_tags));
        m.insert("latest_tag".into(), json!(latest_tag));
        if let Value::Object(o) = extra {
            for (k, v) in o { m.insert(k, v); }
        }
        // reorder: ok first like Python dict(base, ok=...) keeps base order;
        // comparison is by value, order does not matter.
        Value::Object(m)
    };
    if rel_version.is_none() {
        logs.push("NO_CHANGE".to_string());
        return base(json!({"ok": true, "release_version": null,
            "tag": null, "tag_exists": false, "release_exists": false,
            "latest_release": null, "action": "NO_CHANGE",
            "actions": ["NO_CHANGE"], "notes": null, "title": null,
            "return_code": 0, "raises": null, "message": null,
            "calls": calls, "logs": logs}));
    }
    let rel_version = rel_version.unwrap();
    let tag = format!("v{}", rel_version);
    let tag_exists = all_tags.contains(&tag);
    if !tag_exists {
        let head7: String = head.chars().take(7).collect();
        actions.push(format!("TAG {} {}", tag, head7));
        logs.push(format!("TAG {} {}", tag, head7));
        if !dry {
            calls.push(json!(["gh", "api",
                format!("repos/{}/git/refs", repo),
                "-f", format!("ref=refs/tags/{}", tag),
                "-f", format!("sha={}", head)]));
        }
    }
    calls.push(json!(["gh", "api",
        format!("repos/{}/releases?per_page=100", repo), "--paginate"]));
    let rel_tags = release_tags(inp);
    let latest_release = rel_tags.first().cloned();
    let release_exists = rel_tags.contains(&tag);
    if release_exists && !refresh {
        if actions.is_empty() { actions.push("NO_CHANGE".to_string()); }
        logs.push("NO_CHANGE".to_string());
        return base(json!({"ok": true, "release_version": rel_version,
            "tag": tag, "tag_exists": tag_exists, "release_exists": true,
            "latest_release": latest_release, "action": "NO_CHANGE",
            "actions": actions, "notes": null,
            "title": format!("M.Bot {}", tag), "return_code": 0,
            "raises": null, "message": null,
            "calls": calls, "logs": logs}));
    }
    let verb = if release_exists { "REFRESH" } else { "RELEASE" };
    actions.push(format!("{} {}", verb, tag));
    logs.push(format!("{} {}", verb, tag));
    let (notes, _when) = build_notes(&repo, &tag, inp.get("cn"),
                                     inp.get("en"), inp.get("date"));
    if strip(inp.get("error_stage")) == "runtime" && !dry {
        let sub = if release_exists { "edit" } else { "create" };
        let msg = gh_failure(
            &["release".to_string(), sub.to_string(), tag.clone()],
            &strip(inp.get("error")));
        return base(json!({"ok": false, "release_version": rel_version,
            "tag": tag, "tag_exists": tag_exists,
            "release_exists": release_exists,
            "latest_release": latest_release, "action": verb,
            "actions": actions, "notes": notes,
            "title": format!("M.Bot {}", tag), "return_code": 1,
            "raises": "RuntimeError", "message": msg,
            "calls": calls, "logs": logs}));
    }
    if !dry {
        let sub = if release_exists { "edit" } else { "create" };
        calls.push(json!(["gh", "release", sub, tag, "--repo", repo,
            "--title", format!("M.Bot {}", tag),
            "--notes-file", "<tempfile>"]));
        calls.push(json!(["gh", "release", "view", "--repo", repo,
            "--json", "tagName"]));
        logs.push(format!("LATEST {}", tag));
    }
    base(json!({"ok": true, "release_version": rel_version, "tag": tag,
        "tag_exists": tag_exists, "release_exists": release_exists,
        "latest_release": latest_release, "action": verb,
        "actions": actions, "notes": notes,
        "title": format!("M.Bot {}", tag), "return_code": 0,
        "raises": null, "message": null, "calls": calls, "logs": logs}))
}

fn dispatch(op: &str, inp: &Inp) -> Option<Value> {
    Some(match op {
        "version_key" => version_key(inp),
        "gh_command" => gh_command(inp),
        "gh_json" => gh_json(inp),
        "fetch_repo_file" => fetch_repo_file(inp),
        "changelog_section" => changelog_section(inp),
        "tidy_changelog" => tidy_changelog(inp),
        "release_notes" => release_notes(inp),
        "auto_release_main" => auto_release_main(inp),
        _ => return None,
    })
}

fn main() {
    let mut buf = String::new();
    let _ = std::io::stdin().take(1024 * 1024 + 1).read_to_string(&mut buf);
    if buf.len() > 1024 * 1024 {
        println!("{}", json!({"ok": false,
            "error": {"code": "bad_input", "message": "input exceeds 1MiB"}}));
        std::process::exit(1);
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => {
            println!("{}", json!({"ok": false,
                "error": {"code": "bad_json", "message": "invalid json"}}));
            std::process::exit(1);
        }
    };
    let obj = match req.as_object() {
        Some(o) => o.clone(),
        None => {
            println!("{}", json!({"ok": false,
                "error": {"code": "bad_input", "message": "request must be object"}}));
            std::process::exit(1);
        }
    };
    if obj.get("schema_version") != Some(&json!(1)) {
        println!("{}", json!({"ok": false,
            "error": {"code": "bad_schema_version", "message": "schema_version must be 1"}}));
        std::process::exit(1);
    }
    let op = s(obj.get("op"));
    let inp = d(obj.get("input"));
    match dispatch(&op, &inp) {
        Some(result) => {
            println!("{}", json!({"ok": true, "schema_version": 1, "result": result}));
        }
        None => {
            println!("{}", json!({"ok": false,
                "error": {"code": "unknown_op", "message": "unknown op"}}));
            std::process::exit(1);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn inp(v: Value) -> Inp { v.as_object().cloned().unwrap_or_default() }

    #[test]
    fn version_key_regex() {
        let r = dispatch("version_key", &inp(json!({"tag": "v3.56.1"}))).unwrap();
        assert_eq!(r["key"], json!([3, 56, 1]));
        let r = dispatch("version_key", &inp(json!({"tag": "3.56.1"}))).unwrap();
        assert_eq!(r["matched"], json!(false));
        assert_eq!(r["key"], Value::Null);
    }

    #[test]
    fn gh_check_runtime() {
        let r = dispatch("gh_command", &inp(json!({
            "args": ["api", "x"],
            "result": {"returncode": 1, "stderr": "boom"}}))).unwrap();
        assert_eq!(r["raises"], json!("RuntimeError"));
        assert_eq!(r["message"], json!("gh api x failed: boom"));
        let r = dispatch("fetch_repo_file", &inp(json!({
            "path": "VERSION", "result": {"returncode": 1}}))).unwrap();
        assert_eq!(r["text"], json!(""));
    }

    #[test]
    fn changelog_merge_and_tidy() {
        let text = "## [3.56.0] - 2026-12-25\n- **升版到 v3.56.0**\n- 新增甲\n\n## [3.56.0] - 2026-12-26\n- 修复乙\n\n## [3.55.0] - 2026-12-24\n- 旧\n";
        let r = dispatch("changelog_section", &inp(json!({
            "text": text, "version": "v3.56.0"}))).unwrap();
        assert_eq!(r["sections"], json!(2));
        assert_eq!(r["date"], json!("2026-12-25"));
        let t = dispatch("tidy_changelog", &inp(json!({
            "body": r["body"]}))).unwrap();
        assert_eq!(t["removed"], json!(1));
        assert!(!t["text"].as_str().unwrap().contains("升版到"));
    }

    #[test]
    fn main_release_flow() {
        let r = dispatch("auto_release_main", &inp(json!({
            "tags": ["v3.55.0", "junk", "v3.54.9"],
            "version": "3.56.0", "head": "abcdef123456",
            "releases": [{"tag_name": "v3.55.0"}],
            "cn": "- 新增甲", "en": "- Added A",
            "date": "2026-12-25"}))).unwrap();
        assert_eq!(r["action"], json!("RELEASE"));
        assert_eq!(r["actions"], json!(["TAG v3.56.0 abcdef1", "RELEASE v3.56.0"]));
        assert_eq!(r["return_code"], json!(0));
        let r = dispatch("auto_release_main", &inp(json!({
            "tags": ["v3.56.0"], "version": "3.56.0",
            "releases": [{"tag_name": "v3.56.0"}]}))).unwrap();
        assert_eq!(r["action"], json!("NO_CHANGE"));
    }

    #[test]
    fn repo_path_ref_validation() {
        for good in ["jimu2000/M_Bot", "owner/synthetic", "a-b/c.d_e-f",
                     "o/.github"] {
            assert!(valid_repo(good), "{}", good);
        }
        for bad in ["owner/repo\n```\nrm -rf /", "owner/repo`id`",
                    "owner/repo;id", "owner", "a/b/c", "/repo", "owner/",
                    "-owner/repo", "owner-/repo", "own--er/repo",
                    "owner/..", "owner/.", "owner/re po", "owner/repo?x=1",
                    "owner/repo#frag", "owner\\repo", ""] {
            assert!(!valid_repo(bad), "{:?}", bad);
        }
        for good in ["VERSION", "CHANGELOG.en.md", "docs/a-b_c~d.txt"] {
            assert!(valid_path(good), "{}", good);
        }
        for bad in ["", "../VERSION", "a/../b", "/VERSION", "a//b",
                    "VERSION?x=1", "a b", "a`b", "a\nb", "a\\b", "./a"] {
            assert!(!valid_path(bad), "{:?}", bad);
        }
        for good in ["main", "v3.56.0", "feature/x-1.2", "release_1"] {
            assert!(valid_ref(good), "{}", good);
        }
        for bad in ["", "-main", "main&x=1", "a..b", "a//b", "/main",
                    "main/", ".main", "main.", "a/.hidden", "a.lock",
                    "main\nfoo", "a@{1}", "a b", "a~1", "a^", "a:b"] {
            assert!(!valid_ref(bad), "{:?}", bad);
        }
    }

    #[test]
    fn invalid_repo_rejected_everywhere() {
        let evil = "owner/repo\n```\nrm -rf / #`id`";
        let r = dispatch("release_notes", &inp(json!({
            "repo": evil, "tag": "v3.56.0", "cn": "- x"}))).unwrap();
        assert_eq!(r["ok"], json!(false));
        assert_eq!(r["notes"], json!(""));
        assert_eq!(r["message"], json!("invalid repo"));
        let r = dispatch("fetch_repo_file", &inp(json!({
            "repo": "o/r", "path": "VERSION?x=1#frag",
            "result": {"returncode": 0, "stdout": "x"}}))).unwrap();
        assert_eq!(r["ok"], json!(false));
        assert_eq!(r["message"], json!("invalid path"));
        assert_eq!(r["calls"], json!([]));
        let r = dispatch("fetch_repo_file", &inp(json!({
            "repo": "o/r", "path": "VERSION", "ref": "main&per_page=1",
            "result": {"returncode": 0, "stdout": "x"}}))).unwrap();
        assert_eq!(r["message"], json!("invalid ref"));
        let r = dispatch("auto_release_main", &inp(json!({
            "args": ["--repo", evil], "tags": [], "version": "3.56.0",
            "head": "abcdef123456", "releases": []}))).unwrap();
        assert_eq!(r["ok"], json!(false));
        assert_eq!(r["action"], json!("INVALID_REPO"));
        assert_eq!(r["calls"], json!([]));
        assert_eq!(r["return_code"], json!(1));
    }
}
