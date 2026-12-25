//! batch47 pure logic core — web/sftp (VERSION 3.42), shadow pool.
//! stdin JSON {schema_version:1, op, input} -> stdout {ok, result|error}.
//! No network/file/env/time access; paths/session/state arrive as inputs.
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::io::Read;

const MAX_UPLOAD: f64 = 104857600.0;
const MAX_EDIT: f64 = 1048576.0;
const UPLOAD_CHUNK: i64 = 1048576;
const TEXT_EXTS: &[&str] = &[
    ".txt", ".md", ".markdown", ".rst", ".log", ".json", ".json5",
    ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".config",
    ".env", ".sh", ".bash", ".zsh", ".py", ".js", ".mjs", ".cjs",
    ".ts", ".tsx", ".jsx", ".css", ".scss", ".less", ".html", ".htm",
    ".xml", ".csv", ".tsv", ".sql", ".service", ".timer", ".socket",
    ".c", ".h", ".cpp", ".cc", ".hpp", ".go", ".rs", ".java", ".rb",
    ".php", ".pl", ".lua", ".vim", ".dockerfile", ".gitignore",
    ".gitattributes", ".editorconfig", ".properties", ".gradle",
];

fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    v.as_object().and_then(|o| o.get(k))
}
fn field(v: &Value, k: &str) -> Value {
    get(v, k).cloned().unwrap_or(Value::Null)
}
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => "None".to_string(),
        Value::Bool(b) => if *b { "True" } else { "False" }.to_string(),
        Value::Number(n) => n.to_string(),
        other => other.to_string(),
    }
}
fn s(v: &Value) -> String {
    v.as_str().unwrap_or("").to_string()
}
fn num(v: &Value) -> f64 {
    match v {
        Value::Bool(b) => if *b { 1.0 } else { 0.0 },
        Value::Number(n) => n.as_f64().unwrap_or(0.0),
        _ => 0.0,
    }
}
fn int(v: &Value) -> i64 {
    num(v) as i64
}
/// Python isinstance(x, int): bool counts, float does not.
fn mode_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => n.as_i64().or_else(|| n.as_u64().map(|u| u as i64)),
        _ => None,
    }
}
fn is_lnk(v: &Value) -> bool {
    mode_int(v).map(|m| m & 0o170000 == 0o120000).unwrap_or(false)
}
fn is_dir_mode(v: &Value) -> bool {
    mode_int(v).map(|m| m & 0o170000 == 0o040000).unwrap_or(false)
}

/// posixpath.normpath (leading exactly-two slashes preserved).
fn normpath(p: &str) -> String {
    if p.is_empty() {
        return ".".to_string();
    }
    let initial = if p.starts_with("//") && !p.starts_with("///") {
        2
    } else if p.starts_with('/') {
        1
    } else {
        0
    };
    let mut comps: Vec<&str> = Vec::new();
    for comp in p.split('/') {
        if comp.is_empty() || comp == "." {
            continue;
        }
        if comp != ".."
            || (initial == 0 && (comps.is_empty() || *comps.last().unwrap() == ".."))
        {
            comps.push(comp);
        } else if !comps.is_empty() {
            comps.pop();
        }
    }
    let joined = comps.join("/");
    if initial > 0 {
        format!("{}{}", "/".repeat(initial), joined)
    } else if joined.is_empty() {
        ".".to_string()
    } else {
        joined
    }
}
fn basename(p: &str) -> String {
    match p.rfind('/') {
        Some(i) => p[i + 1..].to_string(),
        None => p.to_string(),
    }
}
fn posix_join(a: &str, b: &str) -> String {
    if b.starts_with('/') {
        return b.to_string();
    }
    if a.is_empty() || a.ends_with('/') {
        format!("{}{}", a, b)
    } else {
        format!("{}/{}", a, b)
    }
}
fn splitext_ext(p: &str) -> String {
    let sep = p.rfind('/').map(|i| i as i64).unwrap_or(-1);
    let dot = p.rfind('.').map(|i| i as i64).unwrap_or(-1);
    if dot > sep {
        let before = &p[(sep + 1) as usize..dot as usize];
        if !before.chars().all(|c| c == '.') {
            return p[dot as usize..].to_string();
        }
    }
    String::new()
}
fn filemode(mode: i64) -> String {
    let tc = match mode & 0o170000 {
        0o140000 => 's',
        0o120000 => 'l',
        0o100000 => '-',
        0o060000 => 'b',
        0o040000 => 'd',
        0o020000 => 'c',
        0o010000 => 'p',
        _ => '?',
    };
    let mut out = String::new();
    out.push(tc);
    let perms = [(0o400, 'r'), (0o200, 'w'), (0o100, 'x'),
                 (0o040, 'r'), (0o020, 'w'), (0o010, 'x'),
                 (0o004, 'r'), (0o002, 'w'), (0o001, 'x')];
    for (i, (bit, ch)) in perms.iter().enumerate() {
        let mut c = if mode & bit != 0 { *ch } else { '-' };
        if i == 2 && mode & 0o4000 != 0 {
            c = if c == 'x' { 's' } else { 'S' };
        }
        if i == 5 && mode & 0o2000 != 0 {
            c = if c == 'x' { 's' } else { 'S' };
        }
        if i == 8 && mode & 0o1000 != 0 {
            c = if c == 'x' { 't' } else { 'T' };
        }
        out.push(c);
    }
    out
}

fn is_within(home: &Value, path: &Value) -> bool {
    let home_n = normpath(&s(home));
    let path_n = normpath(&s(path));
    let stripped = home_n.trim_end_matches('/');
    let prefix = format!("{}/", if stripped.is_empty() { "/" } else { stripped });
    path_n == home_n || path_n.starts_with(&prefix)
}

fn safe_path(home: &Value, requested: &Value) -> Value {
    let home_s = match home.as_str() {
        Some(h) if !h.contains('\0') => h.to_string(),
        _ => return json!([false, "家目录非法"]),
    };
    let home_n = normpath(&home_s);
    if !home_n.starts_with('/') {
        return json!([false, "家目录必须是绝对路径"]);
    }
    if requested.is_null() || requested.as_str() == Some("") {
        return json!([true, home_n]);
    }
    let req = py_str(requested);
    if req.contains('\0') {
        return json!([false, "路径含非法字符"]);
    }
    let candidate = if req.starts_with('/') {
        normpath(&req)
    } else {
        normpath(&posix_join(&home_n, &req))
    };
    if !is_within(&json!(home_n), &json!(candidate)) {
        return json!([false, "路径超出家目录范围"]);
    }
    json!([true, candidate])
}

fn validate_real_path(home: &Value, real: &Value) -> Value {
    if !is_within(home, real) {
        return json!([false, 403, "目标路径超出家目录范围（符号链接）"]);
    }
    json!([true, real.clone()])
}

fn parent_join_path(home: &Value, real_parent: &Value, safe: &Value) -> Value {
    let checked = validate_real_path(home, real_parent);
    if checked[0] != json!(true) {
        return checked;
    }
    json!([true, posix_join(&s(real_parent), &basename(&s(safe)))])
}

fn reject_symlink(mode: &Value, errno: &Value) -> Value {
    if errno.is_null() || errno_is(errno, 2.0) {
        return json!([true]);
    }
    if is_lnk(mode) {
        return json!([false, "目标文件是符号链接，拒绝写入"]);
    }
    json!([false, errno.clone()])
}

fn is_text_file(filename: &Value) -> bool {
    let ext = splitext_ext(&py_str(filename));
    ext.is_empty() || TEXT_EXTS.contains(&ext.to_lowercase().as_str())
}

fn entry_decision(exists: &Value, owned: &Value, given: &Value) -> Value {
    if !truthy(exists) {
        return json!([false, 404, "会话不存在"]);
    }
    if truthy(given) && !truthy(owned) {
        return json!([false, 403, "该会话属于其他用户"]);
    }
    json!([true])
}

fn errno_is(errno: &Value, want: f64) -> bool {
    (errno.is_number() || errno.is_boolean()) && num(errno) == want
}

fn sftp_error_response(kind: &Value, errno: &Value, action: &Value,
                       sanitized: &Value) -> Value {
    let kind = s(kind);
    let action = py_str(action);
    if kind.contains("Permission") {
        json!([403, format!("{}失败：没有权限（{}）", action, py_str(sanitized))])
    } else if kind.contains("FileNotFound") || errno_is(errno, 2.0) {
        json!([404, format!("{}失败：文件或目录不存在", action)])
    } else if errno_is(errno, 13.0) {
        json!([403, format!("{}失败：没有权限", action)])
    } else if errno_is(errno, 39.0) {
        json!([400, "目录非空，请先清空目录后再删除"])
    } else if errno_is(errno, 17.0) {
        json!([400, format!("{}失败：目标已存在", action)])
    } else if kind.contains("SSH") {
        json!([502, "SSH 连接已断开"])
    } else if kind.contains("OSError") {
        json!([400, format!("{}失败：{}", action, py_str(sanitized))])
    } else {
        json!([400, format!("{}失败", action)])
    }
}

fn entry_info(attr: &Value, target_mode: &Value, real: &Value,
              home: &Value, stat_failed: &Value,
              normalize_failed: &Value) -> Value {
    let mode = {
        let m = field(attr, "mode");
        if truthy(&m) { m } else { json!(0) }
    };
    let symlink = is_lnk(&mode);
    let mut is_dir = is_dir_mode(&mode);
    let mut broken = false;
    let mut outside = false;
    if symlink {
        if truthy(stat_failed) {
            broken = true;
        } else {
            is_dir = is_dir_mode(target_mode);
        }
    }
    if truthy(normalize_failed) {
        broken = true;
    } else if truthy(real) {
        outside = !is_within(home, real);
    }
    let permissions = match mode_int(&mode) {
        Some(m) => filemode(m),
        None => String::new(),
    };
    let or0 = |k: &str| {
        let v = field(attr, k);
        if truthy(&v) { v } else { json!(0) }
    };
    json!({
        "name": field(attr, "name"),
        "size": or0("size"),
        "mtime": or0("mtime"),
        "mode": mode,
        "is_symlink": symlink,
        "is_dir": is_dir,
        "broken": broken,
        "outside": outside,
        "permissions": permissions,
    })
}

fn sort_entries(entries: &Value) -> Value {
    let mut list: Vec<Value> = entries.as_array().cloned().unwrap_or_default();
    list.sort_by(|a, b| {
        let da = truthy(&field(a, "is_dir"));
        let db = truthy(&field(b, "is_dir"));
        db.cmp(&da).then_with(|| {
            let na = {
                let v = field(a, "name");
                py_str(&if truthy(&v) { v } else { json!("") }).to_lowercase()
            };
            let nb = {
                let v = field(b, "name");
                py_str(&if truthy(&v) { v } else { json!("") }).to_lowercase()
            };
            na.cmp(&nb)
        })
    });
    Value::Array(list)
}

fn upload_id_valid(id: &Value) -> bool {
    match id.as_str() {
        Some(t) => t.len() == 32
            && t.chars().all(|c| c.is_ascii_digit() || ('a'..='f').contains(&c)),
        None => false,
    }
}

fn total_chunks(size: &Value) -> i64 {
    let size = num(size);
    if size <= 0.0 {
        0
    } else {
        (size / UPLOAD_CHUNK as f64).ceil() as i64
    }
}

fn received_bytes(parts: &Value) -> (Value, Vec<i64>) {
    let mut total_i: i64 = 0;
    let mut total_f: f64 = 0.0;
    let mut any_float = false;
    let mut indexes = BTreeSet::new();
    if let Some(list) = parts.as_array() {
        for part in list {
            if truthy(&field(part, "exists")) {
                let sz = field(part, "size");
                match &sz {
                    Value::Number(n) if n.is_f64() => {
                        any_float = true;
                        total_f += n.as_f64().unwrap_or(0.0);
                    }
                    _ => {
                        total_i += int(&sz);
                        total_f += num(&sz);
                    }
                }
                indexes.insert(int(&field(part, "index")));
            }
        }
    }
    let total = if any_float { json!(total_f) } else { json!(total_i) };
    (total, indexes.into_iter().collect())
}

fn upload_progress(id: &Value, meta: &Value, parts: &Value) -> Value {
    let total = {
        let t = field(meta, "size");
        if truthy(&t) { t } else { json!(0) }
    };
    let (received, indexes) = received_bytes(parts);
    let chunks = total_chunks(&total);
    let percent = if truthy(&total) {
        let p = 100.0 * num(&received) / num(&total);
        (p * 10.0).round_ties_even() / 10.0
    } else {
        0.0
    };
    let complete = chunks != 0 && indexes.len() as i64 >= chunks
        && num(&received) >= num(&total);
    json!({
        "uploadId": id.clone(),
        "filename": field(meta, "filename"),
        "receivedBytes": received,
        "totalBytes": total,
        "percent": percent,
        "chunksReceived": indexes.len(),
        "totalChunks": chunks,
        "status": if complete { "complete" } else { "uploading" },
    })
}

fn stale_decision(name: &Value, created: &Value, mtime: &Value,
                  now: &Value) -> Value {
    if !upload_id_valid(name) {
        return json!("skip");
    }
    let cutoff = num(now) - 86400.0;
    if truthy(created) {
        return json!(if num(created) > cutoff { "keep" } else { "delete" });
    }
    json!(if num(mtime) > cutoff { "keep" } else { "delete" })
}

fn upload_owner_decision(meta: &Value, session: &Value) -> Value {
    if !meta.is_object() || field(meta, "sessionId") != *session {
        return json!([false, 404, "上传任务不存在"]);
    }
    json!([true])
}

fn init_upload_validate(filename: &Value, size: &Value) -> Value {
    let base = basename(&py_str(filename));
    if base.is_empty() || base == "." || base == ".." || base.contains('\0') {
        return json!([false, 400, "文件名非法"]);
    }
    if size.is_null() || num(size) <= 0.0 {
        return json!([false, 400, "文件大小必须大于 0"]);
    }
    if num(size) > MAX_UPLOAD {
        return json!([false, 413, "文件超过上传上限（100MB）"]);
    }
    json!([true, {"filename": base, "totalChunks": total_chunks(size),
                  "chunkSize": UPLOAD_CHUNK}])
}

fn chunk_validate(total: &Value, index: &Value, data_len: &Value) -> Value {
    let chunks = total_chunks(total);
    let index = int(index);
    let data_len = int(data_len);
    if index < 0 || index >= chunks {
        return json!([false, 400,
                      format!("chunkIndex 超出范围（0-{}）", chunks - 1)]);
    }
    let expected = if index == chunks - 1 {
        int(total) - index * UPLOAD_CHUNK
    } else {
        UPLOAD_CHUNK
    };
    if data_len > expected {
        return json!([false, 400, "分块数据超过应有大小"]);
    }
    if data_len != expected {
        return json!([false, 400, format!(
            "分块数据不完整（应 {} 字节，收到 {} 字节）", expected, data_len)]);
    }
    json!([true])
}

fn request_validate(input: &Value) -> Value {
    let kind = s(&field(input, "kind"));
    let home = field(input, "home");
    let safe = field(input, "safe");
    let name = field(input, "name");
    let filename = field(input, "filename");
    let size = field(input, "size");
    let content_len = field(input, "content_len");
    let is_dir = field(input, "is_dir");
    match kind.as_str() {
        "mkdir" => {
            let name_s = s(&name);
            if name_s.contains('/') || name_s == "." || name_s == ".."
                || name_s.contains('\0') {
                return json!([false, 400, "目录名非法"]);
            }
            if !truthy(&safe) && !truthy(&name) {
                return json!([false, 400, "path 与 name 至少给一个"]);
            }
        }
        "delete" => {
            if safe == home {
                return json!([false, 400, "不能删除家目录本身"]);
            }
        }
        "rename" => {
            if safe == home {
                return json!([false, 400, "不能重命名家目录本身"]);
            }
        }
        "download" => {
            if truthy(&is_dir) {
                return json!([false, 400, "不能下载目录"]);
            }
        }
        "read" => {
            if !is_text_file(&filename) {
                return json!([false, 415, "仅支持编辑文本文件，请下载查看"]);
            }
            if truthy(&is_dir) {
                return json!([false, 400, "不能编辑目录"]);
            }
            if num(&size) > MAX_EDIT {
                return json!([false, 413,
                              "文件超过在线编辑上限（1024KB），请下载编辑"]);
            }
        }
        "write" => {
            if !is_text_file(&filename) {
                return json!([false, 415, "仅支持编辑文本文件"]);
            }
            if num(&content_len) > MAX_EDIT {
                return json!([false, 413, "内容超过在线编辑上限（1MB）"]);
            }
        }
        "upload" => {
            let base = basename(&py_str(&filename));
            if base.is_empty() || base.contains('\0') {
                return json!([false, 400, "文件名非法"]);
            }
            if truthy(&size) && num(&size) > MAX_UPLOAD {
                return json!([false, 413, "文件超过上传上限（100MB）"]);
            }
        }
        _ => {}
    }
    json!([true])
}

fn sftp_constants() -> Value {
    json!({
        "max_upload": 104857600,
        "max_edit": 1048576,
        "chunk_size": 65536,
        "upload_chunk_size": UPLOAD_CHUNK,
        "stale_hours": 24,
        "text_ext_count": TEXT_EXTS.len(),
    })
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let f = |k: &str| field(input, k);
    let result = match op {
        "is_within" => json!(is_within(&f("home"), &f("path"))),
        "safe_path" => safe_path(&f("home"), &f("requested")),
        "validate_real_path" => validate_real_path(&f("home"), &f("real")),
        "parent_join_path" => {
            parent_join_path(&f("home"), &f("real_parent"), &f("safe"))
        }
        "reject_symlink" => reject_symlink(&f("mode"), &f("errno")),
        "is_text_file" => json!(is_text_file(&f("filename"))),
        "entry_decision" => entry_decision(
            &f("exists"), &f("owned"), &f("username_given")),
        "sftp_error_response" => sftp_error_response(
            &f("kind"), &f("errno"), &f("action"), &f("sanitized")),
        "entry_info" => entry_info(
            &f("attr"), &f("target_mode"), &f("real"), &f("home"),
            &f("stat_failed"), &f("normalize_failed")),
        "sort_entries" => sort_entries(&f("entries")),
        "upload_id_valid" => json!(upload_id_valid(&f("id"))),
        "total_chunks" => json!(total_chunks(&f("size"))),
        "received_bytes" => {
            let (total, indexes) = received_bytes(&f("parts"));
            json!([total, indexes])
        }
        "upload_progress" => {
            upload_progress(&f("id"), &f("meta"), &f("parts"))
        }
        "stale_decision" => stale_decision(
            &f("name"), &f("created"), &f("mtime"), &f("now")),
        "upload_owner_decision" => {
            upload_owner_decision(&f("meta"), &f("session"))
        }
        "init_upload_validate" => {
            init_upload_validate(&f("filename"), &f("size"))
        }
        "chunk_validate" => chunk_validate(
            &f("total"), &f("index"), &f("data_len")),
        "request_validate" => request_validate(input),
        "sftp_constants" => sftp_constants(),
        _ => return None,
    };
    Some(result)
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let (code, out) = match serde_json::from_str::<Value>(&raw) {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json"}})),
        Ok(v) => {
            if field(&v, "schema_version") != json!(1) {
                (1, json!({"ok": false,
                           "error": {"code": "bad_schema_version"}}))
            } else {
                let op = field(&v, "op");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false,
                               "error": {"code": "bad_input"}}))
                } else {
                    match op.as_str().and_then(|o| dispatch(o, &input)) {
                        Some(r) => (0, json!({"ok": true, "result": r})),
                        None => (1, json!({"ok": false,
                                           "error": {"code": "unknown_op"}})),
                    }
                }
            }
        }
    };
    println!("{}", out);
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paths() {
        assert_eq!(normpath("//a//b/../c"), "//a/c");
        assert_eq!(normpath("///a"), "/a");
        assert_eq!(normpath(""), ".");
        assert_eq!(normpath("a/../../b"), "../b");
        assert!(!is_within(&json!("/"), &json!("/etc")));
        // home=/ prefix is // per spec: /etc not within via prefix,
        // only equality would pass; normpath(/etc)=/etc, prefix //.
        assert_eq!(dispatch("safe_path", &json!({
            "home": "/home/fake", "requested": "../etc"})).unwrap(),
            json!([false, "路径超出家目录范围"]));
        assert_eq!(dispatch("safe_path", &json!({
            "home": "/home/fake", "requested": "a/./b"})).unwrap(),
            json!([true, "/home/fake/a/b"]));
    }

    #[test]
    fn text_and_entry() {
        assert!(is_text_file(&json!("a.TXT")));
        assert!(is_text_file(&json!("Makefile")));
        assert!(!is_text_file(&json!("a.tar.gz")));
        assert_eq!(filemode(0o40755), "drwxr-xr-x");
        assert_eq!(filemode(0), "?---------");
        let info = dispatch("entry_info", &json!({
            "attr": {"name": "link", "size": 3, "mtime": 9,
                     "mode": 0o120777},
            "target_mode": 0o40755, "real": "/home/fake/dir",
            "home": "/home/fake", "stat_failed": false,
            "normalize_failed": false})).unwrap();
        assert_eq!(info["is_symlink"], json!(true));
        assert_eq!(info["is_dir"], json!(true));
        assert_eq!(info["permissions"], json!("lrwxrwxrwx"));
    }

    #[test]
    fn upload_math() {
        assert_eq!(total_chunks(&json!(1048577)), 2);
        assert_eq!(total_chunks(&json!(0)), 0);
        let prog = dispatch("upload_progress", &json!({
            "id": "0123456789abcdef0123456789abcdef",
            "meta": {"filename": "a.bin", "size": 2097152},
            "parts": [{"index": 0, "size": 1048576, "exists": true},
                      {"index": 0, "size": 1048576, "exists": true},
                      {"index": 1, "size": 1048576, "exists": false}]}
        )).unwrap();
        assert_eq!(prog["receivedBytes"], json!(2097152));
        assert_eq!(prog["chunksReceived"], json!(1));
        assert_eq!(prog["status"], json!("uploading"));
        assert_eq!(dispatch("chunk_validate", &json!({
            "total": 10, "index": 0, "data_len": 9})).unwrap(),
            json!([false, 400,
                   "分块数据不完整（应 10 字节，收到 9 字节）"]));
    }

    #[test]
    fn errors_and_requests() {
        assert_eq!(dispatch("sftp_error_response", &json!({
            "kind": "OSError", "errno": 39, "action": "删除",
            "sanitized": "x"})).unwrap(),
            json!([400, "目录非空，请先清空目录后再删除"]));
        assert_eq!(dispatch("request_validate", &json!({
            "kind": "read", "filename": "a.bin", "is_dir": false,
            "size": 1})).unwrap(),
            json!([false, 415, "仅支持编辑文本文件，请下载查看"]));
        assert_eq!(sftp_constants()["text_ext_count"], json!(56));
    }
}
