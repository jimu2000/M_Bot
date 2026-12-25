//! batch28 pure logic: oci/boot_shrink (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time.
use serde_json::{json, Map, Value};
use std::io::Read;

fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map_or(false, |x| x != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else {
                let f = n.as_f64().unwrap_or(0.0);
                if f == f.trunc() && f.abs() < 1e16 { format!("{:.1}", f) }
                else { format!("{}", f) }
            }
        }
        other => other.to_string(),
    }
}
fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    v.as_object().and_then(|m| m.get(k))
}
fn field(v: &Value, k: &str) -> Value {
    get(v, k).cloned().unwrap_or(Value::Null)
}
fn to_float(v: &Value) -> Option<f64> {
    match v {
        Value::Null => None,
        Value::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Value::Number(n) => n.as_f64(),
        Value::String(s) => s.trim().parse::<f64>().ok()
            .or_else(|| s.trim().replace('_', "").parse::<f64>().ok()),
        _ => None,
    }
}

const GIB: f64 = 1073741824.0;

fn matches_size(actual: &Value, size_gb: &Value) -> bool {
    let (a, s) = match (to_float(actual), to_float(size_gb)) {
        (Some(a), Some(s)) => (a, s),
        _ => return false,
    };
    let gib = s * GIB;
    if (a - gib).abs() <= GIB.max(0.02 * gib) { return true; }
    let dec = s * 1e9;
    (a - dec).abs() <= 0.001 * dec
}

fn parse_lsblk(text: &Value) -> Value {
    let text = if truthy(text) { py_str(text) } else { String::new() };
    let mut out = Vec::new();
    for line in text.lines() {
        let line = line.trim_end();
        if line.trim().is_empty() { continue; }
        let parts: Vec<&str> = line.split_whitespace().collect();
        if parts.len() < 3 { continue; }
        let size: i64 = match parts[1].parse() {
            Ok(v) => v,
            Err(_) => continue,
        };
        let name = parts[0].trim_start_matches(
            ['│', '├', '└', '─', '|', '-', ' ']);
        let mut m = Map::new();
        m.insert("name".into(), json!(name));
        m.insert("size_bytes".into(), json!(size));
        m.insert("type".into(), json!(parts[2]));
        m.insert("fstype".into(),
                 json!(parts.get(3).copied().unwrap_or("")));
        m.insert("mountpoint".into(),
                 json!(parts.get(4).copied().unwrap_or("")));
        out.push(Value::Object(m));
    }
    json!(out)
}

fn cand_text(cands: &[&Value]) -> String {
    if cands.is_empty() { return "无".into(); }
    cands.iter().map(|c| format!("/dev/{}（{} 字节）",
        py_str(&field(c, "name")), py_str(&field(c, "size_bytes"))))
        .collect::<Vec<_>>().join(", ")
}

fn resolve_devices(entries: &Value, old_gb: &Value, new_gb: &Value) -> Value {
    let same = match (to_float(old_gb), to_float(new_gb)) {
        (Some(a), Some(b)) => a == b,
        _ => old_gb == new_gb,
    };
    if same {
        return json!([false, format!(
            "新旧盘容量相同（{}GB），无法按磁盘大小区分，请用不同容量的目标盘或人工指定设备路径。",
            py_str(old_gb)), Value::Null]);
    }
    let entries: Vec<&Value> = entries.as_array()
        .map(|a| a.iter().filter(|e| e.is_object()).collect())
        .unwrap_or_default();
    let disks: Vec<&Value> = entries.iter().copied()
        .filter(|e| get(e, "type").and_then(|v| v.as_str()) == Some("disk"))
        .collect();
    let free: Vec<&Value> = disks.into_iter().filter(|disk| {
        let name = py_str(&field(disk, "name"));
        let name = if field(disk, "name").is_null() { String::new() } else { name };
        !entries.iter().any(|e| {
            truthy(&field(e, "mountpoint")) && {
                let en = field(e, "name");
                let en = if en.is_null() { String::new() } else { py_str(&en) };
                en.starts_with(&name)
            }
        })
    }).collect();
    for (gb, label) in [(old_gb, "旧盘"), (new_gb, "新盘")] {
        let cands: Vec<&Value> = free.iter().copied()
            .filter(|d| matches_size(&field(d, "size_bytes"), gb)).collect();
        if cands.len() != 1 {
            return json!([false, format!(
                "在 helper 上找不到唯一的{}（{}GB，未挂载）：候选 {}。请确认{}已挂到 helper 上且未挂载。",
                label, py_str(gb), cand_text(&cands), label), Value::Null]);
        }
    }
    let pick = |gb: &Value| free.iter()
        .find(|d| matches_size(&field(d, "size_bytes"), gb))
        .map(|d| format!("/dev/{}", py_str(&field(d, "name"))))
        .unwrap_or_default();
    json!([true, pick(old_gb), pick(new_gb)])
}

fn pick_root(parts: &Value) -> Value {
    let parts: Vec<&Value> = parts.as_array()
        .map(|a| a.iter().filter(|p| p.is_object()).collect())
        .unwrap_or_default();
    let size = |p: &Value| to_float(&field(p, "size_bytes")).unwrap_or(0.0);
    let preferred: Vec<&Value> = parts.iter().copied().filter(|p| {
        matches!(get(p, "fstype").and_then(|v| v.as_str()),
                 Some("ext4") | Some("xfs") | Some("btrfs"))
    }).collect();
    let pool: Vec<&Value> = if !preferred.is_empty() { preferred } else {
        parts.iter().copied()
            .filter(|p| truthy(&field(p, "fstype"))).collect()
    };
    // Python max: first maximal element.
    let mut best: Option<&Value> = None;
    for p in pool {
        if best.map_or(true, |b| size(p) > size(b)) { best = Some(p); }
    }
    best.cloned().unwrap_or(Value::Null)
}

fn dd_commands(src: &Value, dst: &Value, nbytes: &Value,
               max_bytes: &Value) -> Value {
    let n = to_float(nbytes).map(|f| f as i64).unwrap_or(0);
    if n <= 0 { return json!([false, "复制字节数必须为正数"]); }
    let block: i64 = 1048576;
    let full = n / block;
    let rem = n % block;
    let (src, dst) = (py_str(src), py_str(dst));
    let main_cmd = |count: i64| format!(
        "dd if={} of={} bs=1M count={} conv=fsync status=none",
        src, dst, count);
    let mut cmds: Vec<String> = Vec::new();
    if full > 0 { cmds.push(main_cmd(full)); }
    if rem > 0 && (max_bytes.is_null()
        || to_float(max_bytes).map_or(false,
            |m| ((full + 1) * block) as f64 <= m)) {
        cmds = vec![main_cmd(full + 1)];
    } else if rem > 0 {
        if rem % 512 != 0 {
            return json!([false, format!(
                "尾部 {} 字节不是 512 的倍数，无法用 bs=512 补齐", rem)]);
        }
        cmds.push(format!(
            "dd if={} of={} bs=512 skip={} seek={} count={} conv=fsync,notrunc status=none",
            src, dst, full * 2048, full * 2048, rem / 512));
    }
    json!([true, cmds])
}

fn sh_quote(text: &Value) -> String {
    format!("'{}'", py_str(text).replace('\'', "'\\''"))
}

fn parse_fs_size(text: &Value) -> Value {
    let text = if truthy(text) { py_str(text) } else { String::new() };
    let (mut count, mut size) = (None::<i64>, None::<i64>);
    for line in text.lines() {
        let s = line.trim();
        for (prefix, is_count) in [("Block count:", true),
                                   ("Block size:", false)] {
            if let Some(rest) = s.strip_prefix(prefix) {
                if let Some(tok) = rest.trim().split_whitespace().next() {
                    if let Ok(v) = tok.parse::<i64>() {
                        if is_count { count = Some(v); } else { size = Some(v); }
                    }
                }
            }
        }
    }
    match (count, size) {
        (Some(c), Some(s)) => json!(c * s),
        _ => Value::Null,
    }
}

fn ssh_result(exit_code: &Value, stdout: &Value, stderr: &Value,
              step: &Value) -> Value {
    if to_float(exit_code) == Some(0.0) {
        let out = if truthy(stdout) { stdout.clone() } else { json!("") };
        let err = if truthy(stderr) { stderr.clone() } else { json!("") };
        return json!([true, out, err]);
    }
    let detail_src = if truthy(stderr) { stderr }
                     else if truthy(stdout) { stdout }
                     else { &Value::Null };
    let detail = if detail_src.is_null() { String::new() }
                 else { py_str(detail_src).trim().to_string() };
    let mut msg = format!("helper 命令失败（{}）：退出码 {}",
                          py_str(step), py_str(exit_code));
    if !detail.is_empty() {
        let head: String = detail.chars().take(200).collect();
        msg += &format!("，{}", head);
    }
    json!([false, msg])
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let g = |k: &str| field(input, k);
    Some(match op {
        "matches_size" => json!(matches_size(&g("actual"), &g("size_gb"))),
        "parse_lsblk" => parse_lsblk(&g("text")),
        "resolve_devices" => resolve_devices(&g("entries"), &g("old_gb"),
                                             &g("new_gb")),
        "pick_root_partition" => pick_root(&g("parts")),
        "dd_commands" => dd_commands(&g("src"), &g("dst"), &g("nbytes"),
                                     &g("max_bytes")),
        "sh_quote" => json!(sh_quote(&g("text"))),
        "parse_fs_size" => parse_fs_size(&g("text")),
        "ssh_result" => ssh_result(&g("exit_code"), &g("stdout"),
                                   &g("stderr"), &g("step")),
        _ => return None,
    })
}

fn main() {
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    if raw.len() > 1_048_576 { println!("{}", json!({"schema_version":1,"ok":false,"error":{"code":"bad_input","message":"stdin exceeds 1MiB"}})); std::process::exit(1); }
    let parsed: Result<Value, _> = serde_json::from_str(&raw);
    let (code, out) = match parsed {
        Err(_) => (1, json!({"ok": false, "error": {"code": "bad_json"}})),
        Ok(v) => {
            if get(&v, "schema_version").and_then(|x| x.as_i64()) != Some(1) {
                (1, json!({"ok": false, "error": {"code": "bad_schema_version"}}))
            } else {
                let op = get(&v, "op").and_then(|x| x.as_str()).unwrap_or("");
                let input = get(&v, "input").cloned().unwrap_or(json!({}));
                if !input.is_object() {
                    (1, json!({"ok": false, "error": {"code": "bad_input"}}))
                } else {
                    match dispatch(op, &input) {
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
    fn size_match() {
        assert!(matches_size(&json!(47 * 1073741824i64), &json!(47)));
        assert!(matches_size(&json!(47000000000i64), &json!(47)));
        assert!(!matches_size(&json!(1000), &json!(47)));
        assert!(!matches_size(&Value::Null, &json!(47)));
    }
    #[test]
    fn lsblk_and_resolve() {
        let text = "sda 50465865728 disk\n├─sda1 1073741824 part vfat /boot\nsdb 21474836480 disk";
        let entries = parse_lsblk(&json!(text));
        assert_eq!(entries[1]["name"], json!("sda1"));
        assert_eq!(entries[1]["mountpoint"], json!("/boot"));
        let r = resolve_devices(&entries, &json!(47), &json!(20));
        assert_eq!(r[0], json!(false)); // sda mounted via sda1
    }
    #[test]
    fn dd_and_quote() {
        assert_eq!(dd_commands(&json!("/dev/a"), &json!("/dev/b"),
                               &json!(1048576), &Value::Null)[1][0],
                   json!("dd if=/dev/a of=/dev/b bs=1M count=1 conv=fsync status=none"));
        assert_eq!(sh_quote(&json!("a'b")), "'a'\\''b'");
        assert_eq!(dd_commands(&json!("a"), &json!("b"), &json!(0),
                               &Value::Null)[0], json!(false));
    }
    #[test]
    fn fs_and_ssh() {
        assert_eq!(parse_fs_size(&json!("Block count: 100\nBlock size: 4096")),
                   json!(409600));
        assert_eq!(parse_fs_size(&json!("Block count: 100")), Value::Null);
        assert_eq!(ssh_result(&json!(1), &json!(""), &json!("boom"),
                              &json!("dd"))[0], json!(false));
        assert_eq!(ssh_result(&json!(0), &json!("ok"), &Value::Null,
                              &json!("dd")), json!([true, "ok", ""]));
    }
}
