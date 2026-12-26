use serde_json::{json, Map, Value};
use std::io::Read;

const VERSION: &str = "3.56";
const TZ_OFFSET_HOURS: i64 = 8;
const DELAY_MAX: usize = 2;
const SCRIPT_MAX: usize = 65536;
const STARTUP_PATH: &str = "/usr/local/bin/mbot-startup.sh";
const SHAPE_REGEX: &str = r"^VM\.Standard\.[A-Za-z0-9]+(\.[A-Za-z0-9]+)*$";
const DEFAULT_SSH_PORT: i64 = 16789;
const DEFAULT_DISK: i64 = 50;
const LABELS_JSON: &str = include_str!("../../labels.json");
const ROW_KEYS: [&str; 16] = ["cpu", "os", "ocpus", "mem", "disk", "count",
    "delay", "key", "root", "pubip", "ipv6", "script", "dd", "sec", "dpl",
    "sshport"];
const BINARY_ROWS: [&str; 4] = ["ipv6", "dd", "sec", "dpl"];

fn labels() -> Value {
    serde_json::from_str(LABELS_JSON).unwrap_or(Value::Null)
}
fn shapes() -> Value {
    json!({"arm": "VM.Standard.A1.Flex", "amd": "VM.Standard.E2.1.Micro",
           "intel": "VM.Standard.E4.Flex"})
}
fn options() -> Value {
    json!({"cpu": ["arm", "amd", "intel", "custom"],
           "os": ["ubuntu", "centos", "oracle", "custom"],
           "ocpus": [1, 2, 3, 4], "mem": [6, 12, 18, 24],
           "disk": [50, 100, 150, 200], "count": [1, 2, 3, 4, 5, 10],
           "delay": [0, 5, 10, 20, 30, 60],
           "key": ["none", "paste", "generate", "use"],
           "root": ["none", "password", "cloud-config"],
           "pubip": ["yes", "no", "reserved", "new", "ephemeral"],
           "sshport": [22, 16789]})
}
fn ranges() -> Value {
    json!({"ocpus": [1, 80], "mem": [1, 1024], "disk": [50, 200],
           "count": [1, 10], "sshport": [1, 65535], "delay": [0, 3600]})
}
fn range_of(row: &str) -> (i64, i64) {
    match row {
        "ocpus" => (1, 80), "mem" => (1, 1024), "disk" => (50, 200),
        "count" => (1, 10), "sshport" => (1, 65535), _ => (0, 3600),
    }
}
fn dump_str(s: &str) -> String {
    let mut out = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}
fn num_str(n: &serde_json::Number) -> String {
    if let Some(i) = n.as_i64() { return i.to_string(); }
    if let Some(u) = n.as_u64() { return u.to_string(); }
    let f = n.as_f64().unwrap_or(0.0);
    if f.fract() == 0.0 && f.abs() < 9e15 { return format!("{}", f as i64); }
    n.to_string()
}
fn dump_compact(v: &Value) -> String {
    match v {
        Value::Null => "null".into(),
        Value::Bool(b) => b.to_string(),
        Value::Number(n) => num_str(n),
        Value::String(s) => dump_str(s),
        Value::Array(a) => format!("[{}]",
            a.iter().map(dump_compact).collect::<Vec<_>>().join(",")),
        Value::Object(o) => format!("{{{}}}",
            o.iter().map(|(k, x)| format!("{}:{}", dump_str(k), dump_compact(x)))
             .collect::<Vec<_>>().join(",")),
    }
}
fn ss(v: &Value) -> String {
    match v {
        Value::Null => String::new(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Number(n) => num_str(n),
        Value::String(s) => s.clone(),
        _ => dump_compact(v),
    }
}
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null | Value::Bool(false) => false,
        Value::Bool(true) => true,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}
fn dct(v: &Value) -> Map<String, Value> {
    match v { Value::Object(o) => o.clone(), _ => Map::new() }
}
fn get(inp: &Map<String, Value>, keys: &[&str]) -> Value {
    for k in keys {
        if let Some(v) = inp.get(*k) { return v.clone(); }
    }
    Value::Null
}
fn fget(form: &Map<String, Value>, key: &str) -> Value {
    form.get(key).cloned().unwrap_or(Value::Null)
}
fn to_int(v: &Value) -> Option<i64> {
    match v {
        Value::Bool(b) => Some(if *b { 1 } else { 0 }),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { Some(i) }
            else if let Some(u) = n.as_u64() { i64::try_from(u).ok() }
            else { n.as_f64().map(|f| f as i64) }
        }
        Value::String(s) => {
            let t = s.trim();
            t.parse::<i64>().ok()
                .or_else(|| t.parse::<f64>().ok().map(|f| f as i64))
        }
        _ => None,
    }
}
fn lang_of(v: &Value) -> &'static str {
    if ss(v).trim().to_lowercase().starts_with("en") { "en" } else { "zh" }
}
fn base_form(dd_enabled: bool) -> Map<String, Value> {
    let v = json!({"cpu": "arm", "os": "ubuntu", "shape": null,
        "image_id": null, "image_prefix": null, "ocpus": 1, "mem": 6,
        "disk": DEFAULT_DISK, "count": 1, "delays": [20],
        "key_mode": "none", "public_key": null, "key_name": null,
        "root_mode": "password", "pubip": "yes", "reserved_ip_id": null,
        "ipv6": false, "script": null, "dd": dd_enabled, "sec": true,
        "dpl": false, "ssh_port": DEFAULT_SSH_PORT, "target_cpu": null,
        "note": ""});
    dct(&v)
}
fn shape_for(form: &Map<String, Value>) -> Value {
    let cpu = ss(&fget(form, "cpu"));
    if cpu == "custom" { return fget(form, "shape"); }
    shapes().get(&cpu).cloned().unwrap_or(Value::Null)
}
fn arch_for(form: &Map<String, Value>) -> &'static str {
    match ss(&fget(form, "cpu")).as_str() {
        "arm" => "aarch64",
        "amd" | "intel" => "x86_64",
        _ => if ss(&fget(form, "shape")).contains(".A1.") {
            "aarch64"
        } else { "x86_64" },
    }
}
fn image_region_of(image_id: &Value) -> Option<String> {
    let s = ss(image_id);
    let s = s.trim();
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() >= 5 && parts[0] == "ocid1" && !parts[3].is_empty() {
        Some(parts[3].to_lowercase())
    } else { None }
}
fn is_placeholder(v: &Value) -> bool {
    let s = ss(v);
    let s = s.trim();
    s.is_empty() || s == "ocid1.image.oc1..placeholder" || s == "placeholder"
        || s.ends_with("placeholder")
}
fn deploy_parts(deploy: &Value) -> (Value, Value, Map<String, Value>) {
    let d = dct(deploy);
    (get(&d, &["ad", "availability_domain"]),
     get(&d, &["subnet_id", "subnet"]),
     dct(&fget(&d, "images")))
}
fn resolve_image(form: &Map<String, Value>, deploy: &Value, region: &Value,
                 cli: &Value, compartment: &Value, lookup: &Value,
                 error_stage: &str)
    -> (Value, Option<String>, Value) {
    let os_name = ss(&fget(form, "os"));
    if os_name.is_empty() {
        return (Value::Null, Some("请先选择系统".into()), json!([]));
    }
    if os_name == "custom" {
        let image_id = fget(form, "image_id");
        if ss(&image_id).trim().is_empty() {
            return (Value::Null, Some("请填写自定义镜像 ID".into()), json!([]));
        }
        return (image_id, None, json!([]));
    }
    let (_, _, images) = deploy_parts(deploy);
    if os_name == "ubuntu" {
        let arch = arch_for(form);
        let key = if arch == "aarch64" { "ubuntu_arm" } else { "ubuntu_amd" };
        let image_id = get(&images, &[key, "ubuntu"]);
        let region_s = ss(region).trim().to_lowercase();
        let img_region = image_region_of(&image_id);
        let mismatch = !region_s.is_empty()
            && img_region.as_deref().map(|r| r != region_s).unwrap_or(false);
        if is_placeholder(&image_id) || mismatch {
            let calls = json!([{"call": "lookup_image", "os": "ubuntu",
                "arch": arch, "region": region, "cli": cli,
                "compartment": compartment}]);
            if error_stage == "lookup" {
                return (Value::Null, Some("镜像查询失败".into()), calls);
            }
            let found = get(&dct(lookup), &["image_id", "id"]);
            if !ss(&found).trim().is_empty() {
                return (found, None, calls);
            }
            if is_placeholder(&image_id) {
                return (Value::Null, Some("Ubuntu 镜像未配置".into()), calls);
            }
            return (Value::Null,
                    Some("镜像区域不一致且查询无结果".into()), calls);
        }
        return (image_id, None, json!([]));
    }
    if os_name == "centos" || os_name == "oracle" {
        let image_id = fget(&images, &os_name);
        if is_placeholder(&image_id) {
            return (Value::Null,
                    Some(format!("{} 镜像环境变量未配置（MBOT_IMAGE_ORACLE）",
                                 os_name)),
                    json!([]));
        }
        return (image_id, None, json!([]));
    }
    (Value::Null, Some(format!("未知系统：{}", os_name)), json!([]))
}
fn ad_region_of(ad: &Value) -> Option<String> {
    let s = ss(ad);
    let s = s.trim();
    if s.is_empty() { return None; }
    let tail = s.rsplit(':').next().unwrap_or(s);
    let lower = tail.to_lowercase();
    // greedy (.*)-AD-\d+$ case-insensitive: last "-ad-" with digits to end
    let mut idx = None;
    let bytes = lower.as_bytes();
    let mut i = 0;
    while i + 4 <= lower.len() {
        if &lower[i..i + 4] == "-ad-" {
            let rest = &lower[i + 4..];
            if !rest.is_empty() && rest.bytes().all(|b| b.is_ascii_digit()) {
                idx = Some(i);
            }
        }
        i += 1;
        let _ = bytes;
    }
    if let Some(i) = idx {
        return Some(tail[..i].to_lowercase());
    }
    let out = tail.to_lowercase();
    if out.is_empty() { None } else { Some(out) }
}
fn mismatch_text(ad: &Value, region: &Value, profile: &Value) -> Option<String> {
    let ar = ad_region_of(ad)?;
    let r = ss(region).trim().to_lowercase();
    if !r.is_empty() && ar != r {
        let p = ss(profile);
        let p = if p.is_empty() { "DEFAULT".to_string() } else { p };
        Some(format!("可用域区域 {} 与所选区域 {} 不一致（profile={}）", ar, r, p))
    } else { None }
}
fn delays_of(form: &Map<String, Value>) -> Vec<i64> {
    match form.get("delays") {
        Some(Value::Array(a)) => a.iter().filter_map(to_int).collect(),
        Some(v) => to_int(v).map(|i| vec![i]).unwrap_or_default(),
        None => vec![],
    }
}
fn spec_of(form: &Map<String, Value>) -> (i64, i64) {
    if ss(&fget(form, "cpu")) == "amd" { return (1, 1); }
    (to_int(&fget(form, "ocpus")).unwrap_or(1),
     to_int(&fget(form, "mem")).unwrap_or(6))
}
fn shape_regex_ok(s: &str) -> bool {
    let rest = match s.strip_prefix("VM.Standard.") {
        Some(r) => r,
        None => return false,
    };
    !rest.is_empty() && rest.split('.').all(|seg| {
        !seg.is_empty() && seg.bytes().all(|b| b.is_ascii_alphanumeric())
    })
}
fn validate(form: &Map<String, Value>, deploy: &Value, region: &Value,
            profile: &Value, cli: &Value, compartment: &Value,
            error_stage: &str, password_present: &Value)
    -> (Option<String>, Option<&'static str>, Value, Value) {
    let cpu = ss(&fget(form, "cpu"));
    if cpu.is_empty() {
        return (Some("请先选择 CPU".into()), Some("cpu"), Value::Null, json!([]));
    }
    if !["arm", "amd", "intel", "custom"].contains(&cpu.as_str()) {
        return (Some(format!("未知 CPU：{}", cpu)), Some("cpu"),
                Value::Null, json!([]));
    }
    if cpu == "custom" && !shape_regex_ok(&ss(&fget(form, "shape"))) {
        return (Some("自定义 shape 格式不正确".into()), Some("cpu"),
                Value::Null, json!([]));
    }
    if ss(&fget(form, "os")).is_empty() {
        return (Some("请先选择系统".into()), Some("os"), Value::Null, json!([]));
    }
    let (image_id, err, calls) = resolve_image(
        form, deploy, region, cli, compartment, &Value::Null, error_stage);
    if let Some(e) = err {
        return (Some(e), Some("image"), Value::Null, calls);
    }
    if cpu != "amd" {
        let (ocpus, mem) = spec_of(form);
        if ocpus < 1 {
            return (Some("核数必须大于 0".into()), Some("ocpus"),
                    Value::Null, calls);
        }
        if mem < 1 {
            return (Some("内存必须大于 0".into()), Some("mem"),
                    Value::Null, calls);
        }
        if cpu == "arm" && (ocpus > 4 || mem > 24) {
            return (Some("A1 免费额度上限为 4 核 / 24GB".into()),
                    Some("quota"), Value::Null, calls);
        }
    }
    let disk = to_int(&fget(form, "disk"));
    if disk.map(|d| !(50..=200).contains(&d)).unwrap_or(true) {
        return (Some("硬盘范围为 50-200GB".into()), Some("disk"),
                Value::Null, calls);
    }
    let count = to_int(&fget(form, "count"));
    if count.map(|c| !(1..=10).contains(&c)).unwrap_or(true) {
        return (Some("数量范围为 1-10".into()), Some("count"),
                Value::Null, calls);
    }
    if ss(&fget(form, "pubip")) == "reserved"
        && ss(&fget(form, "reserved_ip_id")).trim().is_empty() {
        return (Some("请选择保留 IP".into()), Some("reserved"),
                Value::Null, calls);
    }
    let delays = delays_of(form);
    if delays.len() > DELAY_MAX {
        return (Some("最多选择 2 个延迟".into()), Some("delay"),
                Value::Null, calls);
    }
    for dv in &delays {
        if !(0..=3600).contains(dv) {
            return (Some("延迟范围为 0-3600 秒".into()), Some("delay"),
                    Value::Null, calls);
        }
    }
    let key_mode = { let s = ss(&fget(form, "key_mode"));
                     if s.is_empty() { "none".into() } else { s } };
    let root_mode = { let s = ss(&fget(form, "root_mode"));
                      if s.is_empty() { "none".into() } else { s } };
    if key_mode == "none" && root_mode == "none" {
        return (Some("无密钥时必须设置 root 密码".into()), Some("root"),
                Value::Null, calls);
    }
    let script = dct(&fget(form, "script"));
    if root_mode == "cloud-config"
        && !ss(&fget(&script, "content")).trim_start()
            .starts_with("#cloud-config") {
        return (Some("cloud-config 模式需要 cloud-config 脚本".into()),
                Some("root"), Value::Null, calls);
    }
    if truthy(&fget(form, "dd")) && root_mode != "password"
        && !truthy(password_present) {
        return (Some("DD 模式需要 root 密码".into()), Some("root"),
                Value::Null, calls);
    }
    let ssh_port = to_int(&fget(form, "ssh_port"));
    if ssh_port.map(|p| !(1..=65535).contains(&p)).unwrap_or(true) {
        return (Some("SSH 端口范围为 1-65535".into()), Some("sshport"),
                Value::Null, calls);
    }
    let (ad, subnet_id, _) = deploy_parts(deploy);
    if truthy(deploy) {
        if ss(&ad).trim().is_empty() {
            return (Some("未配置可用域（AD）".into()), Some("ad"),
                    Value::Null, calls);
        }
        if ss(&subnet_id).trim().is_empty() {
            return (Some("未配置子网".into()), Some("subnet"),
                    Value::Null, calls);
        }
    }
    if key_mode == "use" && ss(&fget(form, "key_name")).trim().is_empty() {
        return (Some("请选择已有密钥".into()), Some("key"), Value::Null, calls);
    }
    if key_mode == "paste" {
        if ss(&fget(form, "public_key")).trim().is_empty() {
            return (Some("请粘贴公钥".into()), Some("key"), Value::Null, calls);
        }
        if error_stage == "validate" {
            return (Some("公钥校验失败".into()), Some("key"),
                    Value::Null, calls);
        }
    }
    if let Some(mm) = mismatch_text(&ad, region, profile) {
        return (Some(mm), Some("region"), Value::Null, calls);
    }
    (None, None, image_id, calls)
}
fn civil_from_days(z: i64) -> (i64, u32, u32) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (if m <= 2 { y + 1 } else { y }, m, d)
}
fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = if m > 2 { m - 3 } else { m + 9 };
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}
fn parse_iso_ts(s: &str) -> Option<i64> {
    let s = s.trim();
    let (date, rest) = match s.find(['T', ' ']) {
        Some(i) => (&s[..i], &s[i + 1..]),
        None => (s, ""),
    };
    let dp: Vec<&str> = date.split('-').collect();
    if dp.len() != 3 { return None; }
    let y: i64 = dp[0].parse().ok()?;
    let m: i64 = dp[1].parse().ok()?;
    let d: i64 = dp[2].parse().ok()?;
    if !(1..=12).contains(&m) || !(1..=31).contains(&d) { return None; }
    let mut secs = days_from_civil(y, m, d) * 86400;
    if !rest.is_empty() {
        let (time, offset) = if let Some(t) = rest.strip_suffix('Z') {
            (t, 0i64)
        } else if let Some(i) = rest.rfind(['+', '-']) {
            if i == 0 { return None; }
            let off = &rest[i + 1..];
            let sign = if rest.as_bytes()[i] == b'+' { 1 } else { -1 };
            let op: Vec<&str> = off.split(':').collect();
            let oh: i64 = op[0].parse().ok()?;
            let om: i64 = if op.len() > 1 { op[1].parse().ok()? } else { 0 };
            (&rest[..i], sign * (oh * 3600 + om * 60))
        } else { (rest, 0) };
        let tp: Vec<&str> = time.split(':').collect();
        if tp.len() < 2 { return None; }
        let hh: i64 = tp[0].parse().ok()?;
        let mm: i64 = tp[1].parse().ok()?;
        let sec: f64 = if tp.len() > 2 { tp[2].parse().ok()? } else { 0.0 };
        secs += hh * 3600 + mm * 60 + sec as i64 - offset;
    }
    Some(secs)
}
fn beijing_ymd(now: &Value) -> (i64, u32, u32) {
    let ts = to_int(now).or_else(|| match now {
        Value::String(s) => parse_iso_ts(s),
        _ => None,
    }).unwrap_or(0);
    let shifted = ts + TZ_OFFSET_HOURS * 3600;
    civil_from_days(shifted.div_euclid(86400))
}
fn display_name(form: &Map<String, Value>, now: &Value) -> String {
    let cpu = ss(&fget(form, "cpu"));
    let (y, m, d) = beijing_ymd(now);
    let date = format!("{:04}-{:02}-{:02}", y, m, d);
    if cpu == "amd" { return format!("AMD_{}", date); }
    if cpu == "arm" { return format!("ARM_{}", date); }
    let (ocpus, mem) = spec_of(form);
    let shape = ss(&shape_for(form));
    let shape = if shape.is_empty() { "custom".to_string() } else { shape };
    let parts: Vec<&str> = shape.split('.').collect();
    let short = if parts.len() >= 3 { parts[parts.len() - 2] } else { &shape };
    format!("{}_{}C{}G_{:04}{:02}{:02}", short, ocpus, mem, y, m, d)
}
fn normalize_script_text(content: &Value) -> String {
    let s_full = ss(content);
    let s = s_full.trim_matches('\n');
    if s.trim().is_empty() { return String::new(); }
    let out = if s.trim_start().starts_with("#cloud-config")
        || s.starts_with("#!") {
        s.to_string()
    } else {
        format!("#!/bin/bash\n{}", s)
    };
    if out.ends_with('\n') { out } else { format!("{}\n", out) }
}
fn password_cloud(password_present: &Value) -> String {
    if !truthy(password_present) { return String::new(); }
    "#cloud-config\nchpasswd:\n  list: |\n    root:<root-password>\n  \
     expire: false\nssh_pwauth: true\n".into()
}
fn build_user_data(password_present: &Value, script: &Value, dd: &Value,
                   ssh_port: &Value, public_key_present: &Value) -> String {
    let content = match script {
        Value::Object(o) => fget(o, "content"),
        _ => script.clone(),
    };
    let normalized = normalize_script_text(&content);
    // Out-of-range ports fall back to the default, like a missing value:
    // never emit an sshd Port outside 1..=65535.
    let port = to_int(ssh_port)
        .filter(|p| (1..=65535).contains(p))
        .unwrap_or(DEFAULT_SSH_PORT);
    if normalized.trim_start().starts_with("#cloud-config") {
        let mut out = normalized;
        if truthy(password_present) && !out.contains("chpasswd") {
            out.push_str("chpasswd:\n  list: |\n    root:<root-password>\n  \
                          expire: false\nssh_pwauth: true\n");
        }
        return out;
    }
    let mut lines: Vec<String> = vec!["#cloud-config".into()];
    if truthy(password_present) {
        lines.extend(["chpasswd:", "  list: |", "    root:<root-password>",
                      "  expire: false", "ssh_pwauth: true"]
                     .iter().map(|s| s.to_string()));
    }
    // Single top-level write_files list: a second write_files key would
    // shadow the first under YAML duplicate-key semantics, dropping the
    // sshd Port / authorized_keys entries when dd and a script combine.
    let mut write_files: Vec<String> = Vec::new();
    if truthy(dd) {
        write_files.extend([
            "  - path: /etc/ssh/sshd_config.d/99-mbot.conf".into(),
            "    content: |".into(), format!("      Port {}", port),
            "      PasswordAuthentication yes".into()]);
        if truthy(public_key_present) {
            write_files.extend(["  - path: /root/.ssh/authorized_keys".into(),
                "    content: |".into(), "      <public-key>".into()]);
        }
    }
    if !normalized.is_empty() {
        write_files.extend([
            format!("  - path: {}", STARTUP_PATH),
            "    permissions: '0755'".into(), "    content: |".into()]);
        for ln in normalized.trim_end_matches('\n').split('\n') {
            write_files.push(format!("      {}", ln));
        }
    }
    if !write_files.is_empty() {
        lines.push("write_files:".into());
        lines.extend(write_files);
    }
    if !normalized.is_empty() {
        lines.extend(["runcmd:".into(), format!("  - bash {}", STARTUP_PATH)]);
    }
    if lines.len() == 1 { return String::new(); }
    format!("{}\n", lines.join("\n"))
}
fn row_value(form: &Map<String, Value>, row: &str) -> Value {
    match row {
        "cpu" => fget(form, "cpu"),
        "os" => fget(form, "os"),
        "ocpus" => fget(form, "ocpus"),
        "mem" => fget(form, "mem"),
        "disk" => fget(form, "disk"),
        "count" => fget(form, "count"),
        "delay" => json!(delays_of(form)),
        "key" => fget(form, "key_mode"),
        "root" => fget(form, "root_mode"),
        "pubip" => fget(form, "pubip"),
        "ipv6" => json!(truthy(&fget(form, "ipv6"))),
        "script" => fget(&dct(&fget(form, "script")), "name"),
        "dd" => json!(truthy(&fget(form, "dd"))),
        "sec" => json!(truthy(&fget(form, "sec"))),
        "dpl" => json!(truthy(&fget(form, "dpl"))),
        "sshport" => fget(form, "ssh_port"),
        _ => Value::Null,
    }
}
fn label_lookup(lang: &str, row: &str, key: &str) -> Option<String> {
    labels().get(lang)?.get(row)?.get(key).map(|v| ss(v))
}
fn value_label(row: &str, value: &Value, lang: &str) -> String {
    if row == "delay" {
        let mut vals: Vec<i64> = match value {
            Value::Array(a) => a.iter().filter_map(to_int).collect(),
            _ => vec![],
        };
        if vals.is_empty() {
            return if lang == "zh" { "立即".into() } else { "Immediate".into() };
        }
        vals.sort();
        return vals.iter().map(|v| {
            label_lookup(lang, "delay", &v.to_string()).unwrap_or_else(|| {
                if lang == "zh" { format!("{} 秒", v) } else { format!("{}s", v) }
            })
        }).collect::<Vec<_>>().join("、");
    }
    if BINARY_ROWS.contains(&row) {
        return if lang == "zh" {
            if truthy(value) { "开".into() } else { "关".into() }
        } else if truthy(value) { "On".into() } else { "Off".into() };
    }
    if value.is_null() || ss(value).is_empty() {
        return if lang == "zh" { "未选".into() } else { "Not selected".into() };
    }
    label_lookup(lang, row, &ss(value)).unwrap_or_else(|| ss(value))
}
fn is_selected(form: &Map<String, Value>, row: &str, value: &Value) -> bool {
    if row == "delay" {
        return to_int(value).map(|v| delays_of(form).contains(&v))
            .unwrap_or(false);
    }
    if BINARY_ROWS.contains(&row) {
        return truthy(&row_value(form, row)) == truthy(value);
    }
    ss(&row_value(form, row)) == ss(value)
}
fn option_label(form: &Map<String, Value>, row: &str, value: &Value,
                lang: &str) -> String {
    let label = if row == "delay" {
        label_lookup(lang, "delay", &ss(value)).unwrap_or_else(|| {
            if lang == "zh" { format!("{} 秒", ss(value)) }
            else { format!("{}s", ss(value)) }
        })
    } else if ["ocpus", "mem", "disk", "count", "sshport"].contains(&row) {
        ss(value)
    } else {
        value_label(row, value, lang)
    };
    format!("{}{}", if is_selected(form, row, value) { "✅ " } else { "" }, label)
}

fn dd_flag(inp: &Map<String, Value>) -> bool {
    if inp.contains_key("dd_enabled") {
        truthy(&fget(inp, "dd_enabled"))
    } else { true }
}
fn dispatch(op: &str, inp: &Map<String, Value>) -> Option<Value> {
    let form = dct(&fget(inp, "form"));
    let result = match op {
        "boot_form_constants" => json!({"ok": true, "version": VERSION,
            "tz_offset_hours": TZ_OFFSET_HOURS, "shapes": shapes(),
            "options": options(), "row_keys": ROW_KEYS,
            "single_rows": ["cpu", "os"], "binary_rows": BINARY_ROWS,
            "dd_disabled_rows": ["os", "script"], "ranges": ranges(),
            "delay_max": DELAY_MAX, "script_max": SCRIPT_MAX,
            "ol_env": ["MBOT_IMAGE_ORACLE", "OCI_IMAGE_ORACLE"],
            "ol_placeholders": ["ocid1.image.oc1..placeholder", "placeholder"],
            "startup_path": STARTUP_PATH, "shape_regex": SHAPE_REGEX,
            "default_ssh_port": DEFAULT_SSH_PORT, "default_disk": DEFAULT_DISK}),
        "deploy_config" => {
            let env = dct(&fget(inp, "env"));
            let image_ids = dct(&fget(inp, "image_ids"));
            let region = ss(&fget(inp, "region")).trim().to_string();
            let profile = { let p = ss(&fget(inp, "profile")).trim().to_string();
                            if p.is_empty() { "DEFAULT".into() } else { p } };
            let plan = dct(&fget(inp, "plan"));
            let discovered = dct(&fget(inp, "discovered"));
            let mut plan_entry = dct(&fget(&dct(&fget(&plan, &region)), &profile));
            if plan_entry.is_empty() {
                plan_entry = dct(&fget(&plan, &format!("{}|{}", region, profile)));
            }
            let mut deploy = Map::new();
            let mut source = Map::new();
            for (field, keys) in [
                ("ad", vec!["ad", "availability_domain", "MBOT_AD", "OCI_AD"]),
                ("subnet_id", vec!["subnet_id", "subnet", "MBOT_SUBNET_ID",
                                   "OCI_SUBNET_ID"])] {
                let mut val = get(&plan_entry, &keys[..2]);
                let mut src = "plan";
                if ss(&val).trim().is_empty() {
                    val = get(&env, &keys);
                    src = "env";
                }
                if ss(&val).trim().is_empty() {
                    val = get(&discovered, &keys[..2]);
                    src = "discovered";
                }
                if ss(&val).trim().is_empty() {
                    deploy.insert(field.into(), Value::Null);
                    source.insert(field.into(), json!("missing"));
                } else {
                    deploy.insert(field.into(), val);
                    source.insert(field.into(), json!(src));
                }
            }
            let mut images = Map::new();
            let mut image_source = Map::new();
            for key in ["ubuntu_arm", "ubuntu_amd", "centos", "oracle"] {
                let mut val = fget(&dct(&fget(&plan_entry, "images")), key);
                let mut src = "plan";
                if is_placeholder(&val) {
                    val = fget(&image_ids, key);
                    src = "image_ids";
                }
                if is_placeholder(&val) {
                    val = get(&env, &[&format!("MBOT_IMAGE_{}", key.to_uppercase()),
                                      &format!("OCI_IMAGE_{}", key.to_uppercase())]);
                    src = "env";
                }
                if is_placeholder(&val) {
                    val = fget(&dct(&fget(&discovered, "images")), key);
                    src = "discovered";
                }
                if is_placeholder(&val) {
                    images.insert(key.into(), Value::Null);
                    image_source.insert(key.into(), json!("missing"));
                } else {
                    images.insert(key.into(), val);
                    image_source.insert(key.into(), json!(src));
                }
            }
            deploy.insert("images".into(), Value::Object(images));
            let mut missing: Vec<Value> = vec![];
            for f in ["ad", "subnet_id"] {
                if source.get(f) == Some(&json!("missing")) {
                    missing.push(json!(f));
                }
            }
            for (k, v) in &image_source {
                if *v == json!("missing") {
                    missing.push(json!(format!("images.{}", k)));
                }
            }
            source.insert("images".into(), Value::Object(image_source));
            json!({"ok": true, "deploy": deploy, "source": source,
                   "missing": missing,
                   "region": if region.is_empty() { Value::Null }
                             else { json!(region) },
                   "profile": profile})
        }
        "new_boot_form" => json!({"ok": true, "form": base_form(dd_flag(inp))}),
        "user_boot_form" => {
            let mut form = base_form(dd_flag(inp));
            let saved = dct(&get(inp, &["saved", "defaults"]));
            for (k, v) in saved {
                if form.contains_key(&k) { form.insert(k, v); }
            }
            if inp.contains_key("dd_enabled") && !truthy(&fget(inp, "dd_enabled")) {
                form.insert("dd".into(), json!(false));
            }
            json!({"ok": true, "form": form})
        }
        "amd_boot_form" => {
            let mut form = base_form(dd_flag(inp));
            form.insert("cpu".into(), json!("amd"));
            form.insert("os".into(), json!("ubuntu"));
            form.insert("ocpus".into(), json!(1));
            form.insert("mem".into(), json!(1));
            json!({"ok": true, "form": form})
        }
        "parse_boot_int" => {
            let default = to_int(&fget(inp, "default"));
            match to_int(&fget(inp, "raw")) {
                Some(v) => json!({"ok": true, "value": v, "error": null}),
                None => json!({"ok": false,
                               "value": default.map(|d| json!(d))
                                        .unwrap_or(Value::Null),
                               "error": "请输入整数"}),
            }
        }
        "toggle_boot_row" => {
            let mut form = form.clone();
            let row = ss(&fget(inp, "row"));
            let raw = fget(inp, "raw");
            let dd_enabled = dd_flag(inp);
            let fail = |form: &Map<String, Value>, msg: String| {
                json!({"ok": false, "form": form, "error": msg,
                       "changed": false})
            };
            if !ROW_KEYS.contains(&row.as_str()) {
                return Some(fail(&form, format!("未知行：{}", row)));
            }
            if row == "dd" && !dd_enabled && raw != json!(false) {
                return Some(fail(&form, "DD 已禁用".into()));
            }
            if truthy(&fget(&form, "dd")) && ["os", "script"].contains(&row.as_str()) {
                return Some(fail(&form, "DD 模式下不可修改此项".into()));
            }
            let before = form.clone();
            match row.as_str() {
                "delay" => {
                    let val = to_int(&raw);
                    match val {
                        Some(v) if (0..=3600).contains(&v) => {
                            let mut delays = delays_of(&form);
                            if delays.contains(&v) {
                                delays.retain(|d| *d != v);
                                // Python remove() removes first occurrence
                                let mut orig = delays_of(&form);
                                if let Some(pos) = orig.iter().position(|d| *d == v) {
                                    orig.remove(pos);
                                }
                                delays = orig;
                            } else if delays.len() >= DELAY_MAX {
                                return Some(fail(&form, "最多选择 2 个延迟".into()));
                            } else {
                                delays.push(v);
                            }
                            delays.sort();
                            form.insert("delays".into(), json!(delays));
                        }
                        _ => return Some(fail(&form, "延迟范围为 0-3600 秒".into())),
                    }
                }
                "script" => {
                    if raw.is_null() {
                        form.insert("script".into(), Value::Null);
                    } else {
                        let name = ss(&raw);
                        let content = ss(&fget(&dct(&fget(&form, "script")),
                                               "content"));
                        form.insert("script".into(), json!({
                            "name": if name.is_empty() { "startup.sh".into() }
                                    else { name },
                            "content": content}));
                    }
                }
                "key" => {
                    let val = ss(&raw);
                    if !["none", "paste", "generate", "use"].contains(&val.as_str()) {
                        return Some(fail(&form, format!("未知密钥方式：{}", val)));
                    }
                    form.insert("key_mode".into(), json!(val));
                    if val == "none" {
                        form.insert("public_key".into(), Value::Null);
                    }
                }
                "pubip" => {
                    let val = ss(&raw);
                    if !["yes", "no", "reserved", "new", "ephemeral"]
                        .contains(&val.as_str()) {
                        return Some(fail(&form,
                                         format!("未知公网 IP 方式：{}", val)));
                    }
                    form.insert("pubip".into(), json!(val));
                    if val != "reserved" {
                        form.insert("reserved_ip_id".into(), Value::Null);
                    }
                }
                "ipv6" | "dd" | "sec" | "dpl" => {
                    let new_val = if raw.is_null() {
                        !truthy(&fget(&form, &row))
                    } else { truthy(&raw) };
                    form.insert(row.clone(), json!(new_val));
                    if row == "dd" && new_val && !dd_enabled {
                        return Some(fail(&form, "DD 已禁用".into()));
                    }
                }
                "cpu" | "os" => {
                    let val = ss(&raw);
                    let opts: Vec<&str> = if row == "cpu" {
                        vec!["arm", "amd", "intel", "custom"]
                    } else { vec!["ubuntu", "centos", "oracle", "custom"] };
                    if !opts.contains(&val.as_str()) {
                        return Some(fail(&form, format!("未知选项：{}", val)));
                    }
                    if ss(&fget(&form, &row)) == val {
                        form.insert(row.clone(), Value::Null);
                    } else {
                        form.insert(row.clone(), json!(val));
                    }
                }
                "disk" | "sshport" => {
                    let key = if row == "disk" { "disk" } else { "ssh_port" };
                    let default = if row == "disk" { DEFAULT_DISK }
                                  else { DEFAULT_SSH_PORT };
                    let val = if raw.is_null() { Some(default) }
                              else { to_int(&raw) };
                    match val {
                        Some(v) => { form.insert(key.into(), json!(v)); }
                        None => return Some(fail(&form, "请输入整数".into())),
                    }
                }
                "ocpus" | "mem" | "count" => {
                    match to_int(&raw) {
                        Some(v) => { form.insert(row.clone(), json!(v)); }
                        None => return Some(fail(&form, "请输入整数".into())),
                    }
                }
                "root" => {
                    let val = ss(&raw);
                    if !["none", "password", "cloud-config"]
                        .contains(&val.as_str()) {
                        return Some(fail(&form,
                                         format!("未知 root 方式：{}", val)));
                    }
                    form.insert("root_mode".into(), json!(val));
                }
                _ => unreachable!(),
            }
            json!({"ok": true, "form": form, "error": null,
                   "changed": before != form})
        }
        "custom_boot_value" => {
            let mut form = form.clone();
            let row = ss(&fget(inp, "row"));
            let text = ss(&fget(inp, "text")).trim().to_string();
            let fail = |form: &Map<String, Value>, msg: String| {
                json!({"ok": false, "form": form, "error": msg})
            };
            match row.as_str() {
                "shape" => {
                    if !shape_regex_ok(&text) {
                        return Some(fail(&form, "shape 格式不正确".into()));
                    }
                    form.insert("shape".into(), json!(text));
                    form.insert("cpu".into(), json!("custom"));
                }
                "image" => {
                    if text.is_empty() {
                        return Some(fail(&form, "请填写镜像 ID".into()));
                    }
                    let prefix: String = text.chars().take(30).collect();
                    form.insert("image_id".into(), json!(text));
                    form.insert("image_prefix".into(), json!(prefix));
                    form.insert("os".into(), json!("custom"));
                }
                "delay" => {
                    match to_int(&json!(text)) {
                        Some(v) if (0..=3600).contains(&v) => {
                            form.insert("delays".into(), json!([v]));
                        }
                        _ => return Some(fail(&form, "延迟范围为 0-3600 秒".into())),
                    }
                }
                "ocpus" | "mem" | "disk" | "count" | "sshport" => {
                    let (lo, hi) = range_of(&row);
                    match to_int(&json!(text)) {
                        Some(v) if v >= lo && v <= hi => {
                            let key = if row == "sshport" { "ssh_port" }
                                      else { row.as_str() };
                            form.insert(key.into(), json!(v));
                        }
                        _ => return Some(fail(&form,
                            format!("{} 范围为 {}-{}", row, lo, hi))),
                    }
                }
                "note" | "reserved_ip_id" | "key_name" | "target_cpu" => {
                    if row == "note" {
                        form.insert(row.clone(), json!(text));
                    } else if text.is_empty() {
                        form.insert(row.clone(), Value::Null);
                    } else {
                        form.insert(row.clone(), json!(text));
                    }
                }
                _ => return Some(fail(&form, format!("未知行：{}", row))),
            }
            json!({"ok": true, "form": form, "error": null})
        }
        "boot_script_upload" => {
            let mut form = form.clone();
            let content = ss(&fget(inp, "content"));
            let name = { let n = ss(&fget(inp, "name")).trim().to_string();
                         if n.is_empty() { "startup.sh".into() } else { n } };
            if content.len() > SCRIPT_MAX {
                json!({"ok": false, "form": form,
                       "error": "脚本超过 65536 字节"})
            } else {
                form.insert("script".into(),
                            json!({"name": name, "content": content}));
                json!({"ok": true, "form": form, "error": null,
                       "script": {"name": name, "length": content.len(),
                           "cloud_config": content.trim_start()
                               .starts_with("#cloud-config")}})
            }
        }
        "boot_ssh_key_paste" => {
            let mut form = form.clone();
            let text = ss(&get(inp, &["text", "public_key"])).trim().to_string();
            if text.contains("PRIVATE KEY") {
                json!({"ok": false, "form": form,
                       "error": "拒绝私钥，请粘贴公钥"})
            } else if text.is_empty() {
                json!({"ok": false, "form": form, "error": "请粘贴公钥"})
            } else if ss(&fget(inp, "error_stage")) == "validate"
                || fget(inp, "validate") == json!(false) {
                json!({"ok": false, "form": form, "error": "公钥校验失败"})
            } else {
                form.insert("key_mode".into(), json!("paste"));
                form.insert("public_key".into(), json!(text));
                json!({"ok": true, "form": form, "error": null,
                       "calls": [{"call": "validate_public_key",
                                  "present": true}]})
            }
        }
        "shape_note" => {
            let form = if form.is_empty() {
                let mut m = Map::new();
                m.insert("cpu".into(), fget(inp, "cpu"));
                m.insert("shape".into(), fget(inp, "shape"));
                m
            } else { form.clone() };
            let cpu = ss(&fget(&form, "cpu"));
            let note = match cpu.as_str() {
                "arm" => "A1 免费额度：4 核 / 24GB",
                "amd" => "E2.1.Micro 永久免费",
                "intel" => "E4 Flex 按量计费",
                "custom" => "自定义 shape",
                _ => "未选 CPU",
            };
            json!({"ok": true, "shape": shape_for(&form),
                   "cpu": if cpu.is_empty() { Value::Null } else { json!(cpu) },
                   "note": note})
        }
        "arch_for_shape" => {
            let form = if form.is_empty() {
                let mut m = Map::new();
                m.insert("cpu".into(), fget(inp, "cpu"));
                m.insert("shape".into(), fget(inp, "shape"));
                m
            } else { form.clone() };
            json!({"ok": true, "arch": arch_for(&form),
                   "shape": shape_for(&form)})
        }
        "image_region" => {
            let image_id = get(inp, &["image_id", "id"]);
            json!({"ok": true,
                   "region": image_region_of(&image_id)
                       .map(|r| json!(r)).unwrap_or(Value::Null),
                   "placeholder": is_placeholder(&image_id)})
        }
        "resolve_boot_image" => {
            let (image_id, err, calls) = resolve_image(
                &form, &fget(inp, "deploy"), &fget(inp, "region"),
                &fget(inp, "cli"), &fget(inp, "compartment"),
                &fget(inp, "lookup"), &ss(&fget(inp, "error_stage")));
            json!({"ok": err.is_none(), "image_id": image_id,
                   "error": err.map(|e| json!(e)).unwrap_or(Value::Null),
                   "calls": calls, "arch": arch_for(&form)})
        }
        "delay_summary" => {
            let delays = if inp.contains_key("delays") {
                let mut m = Map::new();
                m.insert("delays".into(), fget(inp, "delays"));
                delays_of(&m)
            } else { delays_of(&form) };
            let mut sorted = delays.clone();
            sorted.sort();
            let lang = lang_of(&fget(inp, "lang"));
            json!({"ok": true, "delays": sorted,
                   "text": value_label("delay", &json!(sorted), lang)})
        }
        "spec_for_form" => {
            let (ocpus, mem) = spec_of(&form);
            json!({"ok": true, "ocpus": ocpus, "mem": mem,
                   "shape": shape_for(&form),
                   "e2": ss(&fget(&form, "cpu")) == "amd"})
        }
        "ad_region" => {
            let ad = get(inp, &["ad", "availability_domain"]);
            json!({"ok": true,
                   "region": ad_region_of(&ad).map(|r| json!(r))
                       .unwrap_or(Value::Null)})
        }
        "region_mismatch" => {
            let (deploy_ad, _, _) = deploy_parts(&fget(inp, "deploy"));
            let ad = { let a = fget(inp, "ad");
                       if truthy(&a) { a } else { deploy_ad } };
            let mm = mismatch_text(&ad, &fget(inp, "region"),
                                   &fget(inp, "profile"));
            json!({"ok": true, "mismatch": mm.is_some(),
                   "error": mm.map(|e| json!(e)).unwrap_or(Value::Null),
                   "ad_region": ad_region_of(&ad).map(|r| json!(r))
                       .unwrap_or(Value::Null)})
        }
        "validate_boot_form" => {
            let (err, stage, image_id, calls) = validate(
                &form, &fget(inp, "deploy"), &fget(inp, "region"),
                &fget(inp, "profile"), &fget(inp, "cli"),
                &fget(inp, "compartment"), &ss(&fget(inp, "error_stage")),
                &fget(inp, "password_present"));
            json!({"ok": err.is_none(), "valid": err.is_none(),
                   "error": err.map(|e| json!(e)).unwrap_or(Value::Null),
                   "stage": stage.map(|s| json!(s)).unwrap_or(Value::Null),
                   "image_id": image_id, "calls": calls})
        }
        "display_name_for_shape" => {
            let form = if form.is_empty() {
                let mut m = Map::new();
                m.insert("cpu".into(), fget(inp, "cpu"));
                m.insert("shape".into(), fget(inp, "shape"));
                m.insert("ocpus".into(), fget(inp, "ocpus"));
                m.insert("mem".into(), fget(inp, "mem"));
                m
            } else { form.clone() };
            json!({"ok": true, "name": display_name(&form, &fget(inp, "now"))})
        }
        "build_boot_preset" => {
            let (err, stage, image_id, calls) = validate(
                &form, &fget(inp, "deploy"), &fget(inp, "region"),
                &fget(inp, "profile"), &fget(inp, "cli"),
                &fget(inp, "compartment"), &ss(&fget(inp, "error_stage")),
                &fget(inp, "password_present"));
            if let Some(e) = err {
                json!({"ok": false, "preset": null, "error": e,
                       "stage": stage, "calls": calls})
            } else {
                let (ocpus, mem) = spec_of(&form);
                let script = dct(&fget(&form, "script"));
                let mut delays = delays_of(&form);
                delays.sort();
                let key_mode = { let s = ss(&fget(&form, "key_mode"));
                                 if s.is_empty() { "none".into() } else { s } };
                let root_mode = { let s = ss(&fget(&form, "root_mode"));
                                  if s.is_empty() { "none".into() } else { s } };
                let pubip = { let s = ss(&fget(&form, "pubip"));
                              if s.is_empty() { "yes".into() } else { s } };
                let preset = json!({
                    "name": display_name(&form, &fget(inp, "now")),
                    "shape": shape_for(&form), "cpu": fget(&form, "cpu"),
                    "os": fget(&form, "os"), "image_id": image_id,
                    "ocpus": ocpus, "mem": mem,
                    "disk": to_int(&fget(&form, "disk")),
                    "count": to_int(&fget(&form, "count")),
                    "delays": delays, "key_mode": key_mode,
                    "public_key_present":
                        !ss(&fget(&form, "public_key")).trim().is_empty(),
                    "key_name": fget(&form, "key_name"),
                    "root_mode": root_mode,
                    "password_present": truthy(&fget(inp, "password_present")),
                    "pubip": pubip,
                    "reserved_ip_id": fget(&form, "reserved_ip_id"),
                    "ipv6": truthy(&fget(&form, "ipv6")),
                    "script": if script.is_empty() { Value::Null } else {
                        let n = fget(&script, "name");
                        json!({"name": if truthy(&n) { n }
                                       else { json!("startup.sh") },
                               "present": true})
                    },
                    "dd": truthy(&fget(&form, "dd")),
                    "sec": truthy(&fget(&form, "sec")),
                    "dpl": truthy(&fget(&form, "dpl")),
                    "ssh_port": to_int(&fget(&form, "ssh_port")),
                    "target_cpu": fget(&form, "target_cpu"),
                    "note": ss(&fget(&form, "note")),
                    "region": fget(inp, "region"),
                    "profile": fget(inp, "profile")});
                json!({"ok": true, "preset": preset, "error": null,
                       "calls": calls})
            }
        }
        "form_from_preset" => {
            let preset = dct(&fget(inp, "preset"));
            let mut form = base_form(true);
            let mut cpu = ss(&fget(&preset, "cpu"));
            if cpu.is_empty() {
                let shape = ss(&fget(&preset, "shape"));
                cpu = match shape.as_str() {
                    "VM.Standard.A1.Flex" => "arm".into(),
                    "VM.Standard.E2.1.Micro" => "amd".into(),
                    "VM.Standard.E4.Flex" => "intel".into(),
                    _ => if shape.is_empty() { "arm".into() }
                         else { "custom".into() },
                };
            }
            let os = fget(&preset, "os");
            let image_id = fget(&preset, "image_id");
            let prefix = ss(&image_id);
            let prefix: String = prefix.chars().take(30).collect();
            let delays = delays_of(&preset);
            let script = fget(&preset, "script");
            form.insert("cpu".into(), json!(cpu));
            form.insert("os".into(),
                        if truthy(&os) { os } else { json!("ubuntu") });
            form.insert("shape".into(), if cpu == "custom" {
                fget(&preset, "shape") } else { Value::Null });
            form.insert("image_id".into(), image_id);
            form.insert("image_prefix".into(),
                        if prefix.is_empty() { Value::Null }
                        else { json!(prefix) });
            form.insert("ocpus".into(),
                        json!(to_int(&fget(&preset, "ocpus"))
                              .filter(|v| *v != 0).unwrap_or(1)));
            form.insert("mem".into(),
                        json!(to_int(&fget(&preset, "mem"))
                              .filter(|v| *v != 0).unwrap_or(6)));
            form.insert("disk".into(),
                        json!(to_int(&fget(&preset, "disk"))
                              .filter(|v| *v != 0).unwrap_or(DEFAULT_DISK)));
            form.insert("count".into(),
                        json!(to_int(&fget(&preset, "count"))
                              .filter(|v| *v != 0).unwrap_or(1)));
            form.insert("delays".into(),
                        json!(if delays.is_empty() { vec![20] } else { delays }));
            let key_mode = ss(&fget(&preset, "key_mode"));
            form.insert("key_mode".into(),
                        json!(if key_mode.is_empty() { "none".into() }
                              else { key_mode }));
            form.insert("public_key".into(), Value::Null);
            form.insert("key_name".into(), fget(&preset, "key_name"));
            let root_mode = ss(&fget(&preset, "root_mode"));
            form.insert("root_mode".into(),
                        json!(if root_mode.is_empty() { "password".into() }
                              else { root_mode }));
            let pubip = ss(&fget(&preset, "pubip"));
            form.insert("pubip".into(),
                        json!(if pubip.is_empty() { "yes".into() } else { pubip }));
            form.insert("reserved_ip_id".into(),
                        fget(&preset, "reserved_ip_id"));
            form.insert("ipv6".into(), json!(truthy(&fget(&preset, "ipv6"))));
            form.insert("script".into(), if truthy(&script) {
                let n = fget(&dct(&script), "name");
                json!({"name": if truthy(&n) { n } else { json!("startup.sh") },
                       "content": ""})
            } else { Value::Null });
            form.insert("dd".into(), json!(if preset.contains_key("dd") {
                truthy(&fget(&preset, "dd")) } else { true }));
            form.insert("sec".into(), json!(if preset.contains_key("sec") {
                truthy(&fget(&preset, "sec")) } else { true }));
            form.insert("dpl".into(), json!(truthy(&fget(&preset, "dpl"))));
            form.insert("ssh_port".into(),
                        json!(to_int(&fget(&preset, "ssh_port"))
                              .filter(|v| *v != 0).unwrap_or(DEFAULT_SSH_PORT)));
            form.insert("target_cpu".into(), fget(&preset, "target_cpu"));
            form.insert("note".into(), json!(ss(&fget(&preset, "note"))));
            json!({"ok": true, "form": form})
        }
        "root_password_shape" => json!({"ok": true,
            "present": truthy(&get(inp, &["uuid_present", "present"])),
            "length": 32, "charset": "hex", "source": "uuid4"}),
        "normalize_boot_script" => {
            let mut content = get(inp, &["content", "script"]);
            if let Value::Object(o) = &content {
                content = fget(o, "content");
            }
            let out = normalize_script_text(&content);
            json!({"ok": true, "text": out,
                   "cloud_config": out.trim_start().starts_with("#cloud-config"),
                   "shebang": out.starts_with("#!")
                       && !out.trim_start().starts_with("#cloud-config")})
        }
        "password_cloud_config" => {
            let out = password_cloud(&fget(inp, "password_present"));
            json!({"ok": true, "text": out, "present": !out.is_empty()})
        }
        "build_boot_user_data" => {
            let out = build_user_data(&fget(inp, "password_present"),
                &fget(inp, "script"), &fget(inp, "dd"),
                &fget(inp, "ssh_port"), &fget(inp, "public_key_present"));
            json!({"ok": true, "text": out, "present": !out.is_empty(),
                   "startup_path": if out.contains(STARTUP_PATH) {
                       json!(STARTUP_PATH) } else { Value::Null }})
        }
        "boot_labels" => {
            let lang = lang_of(&fget(inp, "lang"));
            let all = labels();
            let table = all.get(lang).cloned().unwrap_or(Value::Null);
            let mut lbl = Map::new();
            let mut keys = Map::new();
            for row in ["cpu", "os", "key", "root", "pubip", "delay"] {
                let sub = table.get(row).cloned().unwrap_or(json!({}));
                lbl.insert(row.into(), sub.clone());
                let mut km = Map::new();
                if let Value::Object(o) = sub {
                    for v in o.keys() {
                        km.insert(v.clone(), json!(format!("boot.{}.{}", row, v)));
                    }
                }
                keys.insert(row.into(), Value::Object(km));
            }
            json!({"ok": true, "lang": lang, "labels": lbl,
                   "rows": table.get("row").cloned().unwrap_or(Value::Null),
                   "keys": keys})
        }
        "format_boot_form" => {
            let lang = lang_of(&fget(inp, "lang"));
            let mut lines: Vec<String> = vec![
                if lang == "zh" { "🖥 开机表单".into() }
                else { "🖥 Boot form".into() }];
            for row in ROW_KEYS {
                let row_label = label_lookup(lang, "row", row)
                    .unwrap_or_else(|| row.to_string());
                let val = value_label(row, &row_value(&form, row), lang);
                lines.push(if lang == "zh" {
                    format!("{}：{}", row_label, val)
                } else {
                    format!("{}: {}", row_label, val)
                });
            }
            lines.push(if lang == "zh" {
                "点选下方按钮修改，确认后开机。".into()
            } else {
                "Tap a button below to edit, then confirm to launch.".into()
            });
            json!({"ok": true, "text": lines.join("\n"), "lines": lines})
        }
        "boot_option_label" => {
            let row = ss(&fget(inp, "row"));
            let lang = lang_of(&fget(inp, "lang"));
            let value = fget(inp, "value");
            json!({"ok": true,
                   "label": option_label(&form, &row, &value, lang),
                   "selected": is_selected(&form, &row, &value),
                   "callback_data": format!("bf:{}:{}", row, ss(&value))})
        }
        "custom_selected_label" => {
            let row = ss(&fget(inp, "row"));
            let lang = lang_of(&fget(inp, "lang"));
            let custom = if lang == "zh" { "自定义" } else { "Custom" };
            let mut detail: Option<String> = None;
            if row == "cpu" && ss(&fget(&form, "cpu")) == "custom" {
                detail = Some(ss(&fget(&form, "shape")));
            } else if row == "os" && ss(&fget(&form, "os")) == "custom" {
                let p = ss(&fget(&form, "image_prefix"));
                detail = Some(if !p.is_empty() { p } else {
                    ss(&fget(&form, "image_id")).chars().take(30).collect()
                });
            } else if ["ocpus", "mem", "disk", "count", "sshport"]
                .contains(&row.as_str()) {
                let cur = row_value(&form, &row);
                if let Some(v) = to_int(&cur) {
                    let opts: Vec<i64> = match options().get(&row) {
                        Some(Value::Array(a)) =>
                            a.iter().filter_map(to_int).collect(),
                        _ => vec![],
                    };
                    if !opts.contains(&v) { detail = Some(ss(&cur)); }
                }
            }
            let selected = detail.as_deref().map(|d| !d.is_empty())
                .unwrap_or(false);
            // Python: detail "" is falsy -> plain label, selected False
            let label = if selected {
                format!("✅ {}：{}", custom, detail.unwrap())
            } else { custom.to_string() };
            json!({"ok": true, "label": label, "selected": selected,
                   "callback_data": format!("bf:custom:{}", row)})
        }
        "boot_form_keyboard" => {
            let lang = lang_of(&fget(inp, "lang"));
            let dd_enabled = dd_flag(inp);
            let mut rows: Vec<Value> = vec![];
            for row in ROW_KEYS {
                if BINARY_ROWS.contains(&row) {
                    if row == "dd" && !dd_enabled { continue; }
                    let row_label = label_lookup(lang, "row", row)
                        .unwrap_or_else(|| row.to_string());
                    let val = value_label(row, &row_value(&form, row), lang);
                    let text = if lang == "zh" {
                        format!("{}：{}", row_label, val)
                    } else {
                        format!("{}: {}", row_label, val)
                    };
                    rows.push(json!([{"text": text,
                        "callback_data": format!("bf:{}:toggle", row)}]));
                } else if row == "script" {
                    let name = fget(&dct(&fget(&form, "script")), "name");
                    let text = if lang == "zh" {
                        if truthy(&name) { format!("脚本：{}", ss(&name)) }
                        else { "上传脚本".into() }
                    } else if truthy(&name) {
                        format!("Script: {}", ss(&name))
                    } else { "Upload script".into() };
                    rows.push(json!([
                        {"text": text, "callback_data": "bf:script:upload"},
                        {"text": if lang == "zh" { "清除" } else { "Clear" },
                         "callback_data": "bf:script:none"}]));
                } else {
                    let opts = options().get(row).cloned()
                        .unwrap_or(json!([]));
                    let mut buttons = vec![];
                    if let Value::Array(a) = opts {
                        for v in a {
                            buttons.push(json!({
                                "text": option_label(&form, row, &v, lang),
                                "callback_data":
                                    format!("bf:{}:{}", row, ss(&v))}));
                        }
                    }
                    rows.push(Value::Array(buttons));
                }
            }
            let actions: [(&str, &str, &str); 7] = [
                ("oneclick", "一键开机", "One-click"),
                ("custom", "自定义", "Custom"),
                ("upload", "上传脚本", "Upload"),
                ("paste", "粘贴公钥", "Paste key"),
                ("generate", "生成密钥", "Generate"),
                ("confirm", "确认开机", "Confirm"),
                ("save", "保存预设", "Save preset")];
            let label = |a: &str| -> String {
                for (k, zh, en) in actions {
                    if k == a {
                        return if lang == "zh" { zh.into() } else { en.into() };
                    }
                }
                a.into()
            };
            rows.push(json!([
                {"text": label("oneclick"),
                 "callback_data": "bf:action:oneclick"},
                {"text": label("custom"),
                 "callback_data": "bf:action:custom"}]));
            rows.push(Value::Array(["upload", "paste", "generate"].iter()
                .map(|a| json!({"text": label(a),
                                "callback_data": format!("bf:action:{}", a)}))
                .collect()));
            rows.push(Value::Array(["confirm", "save"].iter()
                .map(|a| json!({"text": label(a),
                                "callback_data": format!("bf:action:{}", a)}))
                .collect()));
            json!({"ok": true, "rows": rows, "row_keys": ROW_KEYS})
        }
        "boot_preset_summary" => {
            let preset = dct(&fget(inp, "preset"));
            let lang = lang_of(&fget(inp, "lang"));
            let ok = if inp.contains_key("ok") {
                truthy(&fget(inp, "ok"))
            } else { true };
            let reason = ss(&fget(inp, "reason"));
            let mut lines: Vec<String> = vec![];
            if !ok {
                lines.push(if reason.is_empty() { "❌".into() }
                           else { format!("❌ {}", reason) });
            }
            let name = { let n = ss(&fget(&preset, "name"));
                         if n.is_empty() { "-".into() } else { n } };
            lines.push(if lang == "zh" { format!("名称：{}", name) }
                       else { format!("Name: {}", name) });
            let shape = { let s = ss(&fget(&preset, "shape"));
                          if s.is_empty() { "-".into() } else { s } };
            lines.push(format!("Shape：{}", shape));
            lines.push(if lang == "zh" {
                format!("规格：{} 核 / {}GB", ss(&fget(&preset, "ocpus")),
                        ss(&fget(&preset, "mem")))
            } else {
                format!("Spec: {} OCPU / {}GB", ss(&fget(&preset, "ocpus")),
                        ss(&fget(&preset, "mem")))
            });
            lines.push(if lang == "zh" {
                format!("系统：{}", value_label("os", &fget(&preset, "os"), lang))
            } else {
                format!("OS: {}", value_label("os", &fget(&preset, "os"), lang))
            });
            lines.push(if lang == "zh" {
                format!("硬盘：{}GB × {}", ss(&fget(&preset, "disk")),
                        ss(&fget(&preset, "count")))
            } else {
                format!("Disk: {}GB x {}", ss(&fget(&preset, "disk")),
                        ss(&fget(&preset, "count")))
            });
            let delays = fget(&preset, "delays");
            let delays = if truthy(&delays) { delays } else { json!([]) };
            lines.push(if lang == "zh" {
                format!("延迟：{}", value_label("delay", &delays, lang))
            } else {
                format!("Delay: {}", value_label("delay", &delays, lang))
            });
            lines.push(if lang == "zh" {
                format!("密钥：{}", value_label("key", &fget(&preset, "key_mode"), lang))
            } else {
                format!("Key: {}", value_label("key", &fget(&preset, "key_mode"), lang))
            });
            lines.push(format!("root：{}",
                value_label("root", &fget(&preset, "root_mode"), lang)));
            lines.push(if lang == "zh" {
                format!("公网 IP：{}", value_label("pubip", &fget(&preset, "pubip"), lang))
            } else {
                format!("Public IP: {}", value_label("pubip", &fget(&preset, "pubip"), lang))
            });
            lines.push(format!("IPv6：{}",
                value_label("ipv6", &fget(&preset, "ipv6"), lang)));
            let script = dct(&fget(&preset, "script"));
            let sname = ss(&fget(&script, "name"));
            lines.push(if lang == "zh" {
                format!("脚本：{}", if sname.is_empty() { "无".into() } else { sname })
            } else {
                format!("Script: {}", if sname.is_empty() { "None".into() } else { sname })
            });
            lines.push(if lang == "zh" {
                format!("SSH 端口：{}", ss(&fget(&preset, "ssh_port")))
            } else {
                format!("SSH port: {}", ss(&fget(&preset, "ssh_port")))
            });
            lines.push(if lang == "zh" {
                format!("DD：{} 安全加固：{} 部署：{}",
                    value_label("dd", &fget(&preset, "dd"), lang),
                    value_label("sec", &fget(&preset, "sec"), lang),
                    value_label("dpl", &fget(&preset, "dpl"), lang))
            } else {
                format!("DD: {} Security: {} Deploy: {}",
                    value_label("dd", &fget(&preset, "dd"), lang),
                    value_label("sec", &fget(&preset, "sec"), lang),
                    value_label("dpl", &fget(&preset, "dpl"), lang))
            });
            if !ss(&fget(&preset, "target_cpu")).is_empty() {
                lines.push(if lang == "zh" {
                    format!("目标 CPU：{}", ss(&fget(&preset, "target_cpu")))
                } else {
                    format!("Target CPU: {}", ss(&fget(&preset, "target_cpu")))
                });
            }
            if !ss(&fget(&preset, "note")).is_empty() {
                lines.push(if lang == "zh" {
                    format!("备注：{}", ss(&fget(&preset, "note")))
                } else {
                    format!("Note: {}", ss(&fget(&preset, "note")))
                });
            }
            if let Value::Array(allowed) = fget(inp, "allowed_models") {
                let inside = allowed.iter().any(|a| ss(a) == shape);
                lines.push(if lang == "zh" {
                    if inside { "额度：免费额度内".into() }
                    else { "额度：不在允许模型列表".into() }
                } else if inside {
                    "Quota: within free tier".into()
                } else { "Quota: model not allowed".into() });
            }
            json!({"ok": ok, "text": lines.join("\n"), "lines": lines})
        }
        _ => return None,
    };
    Some(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn constants_and_forms() {
        let inp = Map::new();
        let r = dispatch("boot_form_constants", &inp).unwrap();
        assert_eq!(r["delay_max"], json!(2));
        let r = dispatch("amd_boot_form", &inp).unwrap();
        assert_eq!(r["form"]["cpu"], json!("amd"));
        assert_eq!(r["form"]["delays"], json!([20]));
    }
    #[test]
    fn toggle_delay_max() {
        let mut inp = Map::new();
        inp.insert("form".into(), Value::Object(base_form(true)));
        inp.insert("row".into(), json!("delay"));
        inp.insert("raw".into(), json!(5));
        let r = dispatch("toggle_boot_row", &inp).unwrap();
        assert_eq!(r["form"]["delays"], json!([5, 20]));
        inp.insert("form".into(), r["form"].clone());
        inp.insert("raw".into(), json!(10));
        let r = dispatch("toggle_boot_row", &inp).unwrap();
        assert_eq!(r["ok"], json!(false));
    }
    #[test]
    fn display_name_beijing() {
        let form = base_form(true);
        // 2026-12-25T20:00:00Z = 2026-12-26 Beijing
        assert_eq!(display_name(&form, &json!(1798228800)), "ARM_2026-12-26");
    }
    #[test]
    fn user_data_cloud() {
        let out = build_user_data(&json!(true), &json!("echo hi"),
                                  &json!(true), &json!(16789), &json!(true));
        assert!(out.contains("chpasswd"));
        assert!(out.contains(STARTUP_PATH));
        assert!(out.contains("Port 16789"));
    }
    #[test]
    fn user_data_single_write_files() {
        // dd + startup script: exactly one top-level write_files key,
        // holding sshd, authorized_keys and the script in that order.
        let out = build_user_data(&json!(true), &json!("echo hi"),
                                  &json!(true), &json!(16789), &json!(true));
        assert_eq!(out.matches("\nwrite_files:").count(), 1);
        let sshd = out.find("99-mbot.conf").unwrap();
        let keys = out.find("authorized_keys").unwrap();
        let script = out.find(STARTUP_PATH).unwrap();
        assert!(sshd < keys && keys < script);
        assert!(out.find("runcmd:").unwrap() > script);
        // Script only and dd only keep their previous shape.
        let out = build_user_data(&json!(false), &json!("echo hi"),
                                  &json!(false), &json!(22), &json!(false));
        assert_eq!(out.matches("\nwrite_files:").count(), 1);
        assert!(!out.contains("Port"));
        let out = build_user_data(&json!(false), &json!(""),
                                  &json!(true), &json!(22), &json!(false));
        assert_eq!(out.matches("\nwrite_files:").count(), 1);
        assert!(out.contains("Port 22"));
        assert!(!out.contains("runcmd:"));
    }
    #[test]
    fn user_data_ssh_port_range() {
        for bad in [json!(99999), json!(65536), json!(0), json!(-1),
                    json!("99999"), json!(null)] {
            let out = build_user_data(&json!(false), &json!(""),
                                      &json!(true), &bad, &json!(false));
            assert!(out.contains("Port 16789"), "port {:?}: {}", bad, out);
        }
        for good in [1, 22, 16789, 65535] {
            let out = build_user_data(&json!(false), &json!(""),
                                      &json!(true), &json!(good), &json!(false));
            assert!(out.contains(&format!("Port {}", good)), "{}", out);
        }
    }
}

fn main() {
    let mut buf = String::new();
    let mut limited = std::io::stdin().take(1024 * 1024 + 1);
    let _ = limited.read_to_string(&mut buf);
    let fail = |code: &str, msg: &str| -> ! {
        println!("{}", json!({"ok":false,"error":{"code":code,"message":msg}}));
        std::process::exit(1);
    };
    if buf.len() > 1024 * 1024 {
        fail("bad_input", "input exceeds 1MiB");
    }
    let req: Value = match serde_json::from_str(&buf) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    let obj = match &req {
        Value::Object(o) => o.clone(),
        _ => fail("bad_input", "request must be an object"),
    };
    if obj.get("schema_version") != Some(&json!(1)) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = ss(obj.get("op").unwrap_or(&Value::Null));
    let input = match obj.get("input") {
        Some(Value::Object(o)) => o.clone(),
        Some(_) => fail("bad_input", "input must be an object"),
        None => Map::new(),
    };
    match dispatch(&op, &input) {
        Some(result) => println!("{}", json!({"ok":true,"result":result})),
        None => fail("unknown_op", "unknown op"),
    }
}
