//! Batch73 pure-logic core: web/routes/cert (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic only.
use serde_json::{json, Map, Value};
use std::io::Read;

const NGINX_GLOBS: [&str; 3] = [
    "/etc/nginx/conf.d/*.conf",
    "/etc/nginx/sites-enabled/*",
    "/usr/local/etc/nginx/conf.d/*.conf",
];
const LEGO_DIRS: [&str; 2] = ["/etc/lego/certificates", "/root/.lego/certificates"];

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
fn get<'a>(inp: &'a Value, k: &str) -> &'a Value {
    inp.get(k).unwrap_or(&Value::Null)
}
fn arr(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}
fn obj(v: &Value) -> Map<String, Value> {
    v.as_object().cloned().unwrap_or_default()
}
fn s(v: &Value) -> &str {
    v.as_str().unwrap_or("")
}
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(t) => t.clone(),
        other => other.to_string(),
    }
}
fn err(status: i64, msg: String) -> Value {
    json!({"status":status,"body":{"ok":false,"error":msg}})
}
fn ok(body: Value, status: i64) -> Value {
    let mut b = Map::new();
    b.insert("ok".into(), json!(true));
    for (k, v) in obj(&body) {
        b.insert(k, v);
    }
    json!({"status":status,"body":Value::Object(b)})
}
fn domain_regex_ok(d: &str) -> bool {
    let cs: Vec<char> = d.chars().collect();
    if cs.is_empty() {
        return false;
    }
    let alnum = |c: char| c.is_ascii_alphanumeric();
    if !alnum(cs[0]) || !alnum(cs[cs.len() - 1]) {
        return false;
    }
    cs.iter().all(|c| alnum(*c) || *c == '.' || *c == '-')
}
fn valid_domain_val(v: &Value) -> bool {
    match v.as_str() {
        Some(d) => !d.is_empty() && d.chars().count() <= 253 && domain_regex_ok(d),
        None => false,
    }
}
fn normpath(p: &str) -> String {
    if p.is_empty() {
        return ".".into();
    }
    let double = p.starts_with("//") && !p[2..].starts_with('/');
    let absolute = p.starts_with('/');
    let mut parts: Vec<&str> = Vec::new();
    for seg in p.split('/') {
        match seg {
            "" | "." => {}
            ".." => {
                if matches!(parts.last(), Some(x) if *x != "..") {
                    parts.pop();
                } else if !absolute {
                    parts.push("..");
                }
            }
            x => parts.push(x),
        }
    }
    let joined = parts.join("/");
    if absolute {
        if double {
            format!("//{}", joined)
        } else {
            format!("/{}", joined)
        }
    } else if joined.is_empty() {
        ".".into()
    } else {
        joined
    }
}
fn norm_val(v: &Value) -> String {
    match v {
        Value::String(t) => normpath(t),
        Value::Null => normpath(""),
        other => normpath(&py_str(other)),
    }
}
fn within(base: &Value, path: &Value) -> bool {
    let b = norm_val(base);
    let p = norm_val(path);
    p == b || p.starts_with(&format!("{}/", b.trim_end_matches('/')))
}
fn join_parts(parts: &[String]) -> String {
    let mut out = String::new();
    for p in parts {
        if out.is_empty() {
            out = p.clone();
        } else if p.starts_with('/') {
            out = p.clone();
        } else if out == "/" {
            out = format!("/{}", p);
        } else {
            out = format!("{}/{}", out.trim_end_matches('/'), p);
        }
    }
    out
}
fn basename(p: &str) -> &str {
    let t = p.trim_end_matches('/');
    match t.rfind('/') {
        Some(i) => &t[i + 1..],
        None => t,
    }
}
fn dirname(p: &str) -> &str {
    let t = p.trim_end_matches('/');
    match t.rfind('/') {
        Some(0) => "/",
        Some(i) => &t[..i],
        None => "",
    }
}
fn str_list(v: &Value) -> Vec<String> {
    arr(v)
        .iter()
        .filter_map(|x| x.as_str().map(|t| t.to_string()))
        .collect()
}
fn sorted(mut v: Vec<String>) -> Vec<String> {
    v.sort();
    v
}
fn none_pair() -> Value {
    json!({"domain":null,"path":null})
}

fn op_valid_domain(inp: &Value) -> Value {
    json!({"valid":valid_domain_val(get(inp,"domain")),"domain":get(inp,"domain")})
}
fn op_within_dir(inp: &Value) -> Value {
    json!({"within":within(get(inp,"base"),get(inp,"path")),
           "base":norm_val(get(inp,"base")),"path":norm_val(get(inp,"path")),
           "call":["normpath"]})
}
fn op_acme_enabled(inp: &Value) -> Value {
    let v = if inp.get("isfile").is_some() {
        get(inp, "isfile")
    } else {
        get(inp, "enabled")
    };
    json!({"enabled":truthy(v),"call":["isfile:acme.sh"]})
}
fn op_find_acme(inp: &Value) -> Value {
    let domain = get(inp, "domain");
    let home = if truthy(get(inp, "home")) { s(get(inp, "home")).to_string() } else { String::new() };
    let files = str_list(get(inp, "files"));
    if truthy(domain) {
        if !valid_domain_val(domain) {
            return none_pair();
        }
        let d = s(domain);
        for sub in [d.to_string(), format!("{}_ecc", d)] {
            let path = join_parts(&[home.clone(), sub, format!("{}.cer", d)]);
            if within(&json!(home), &json!(path)) && files.contains(&path) {
                return json!({"domain":d,"path":path});
            }
        }
        return none_pair();
    }
    let matches: Vec<String> = str_list(get(inp, "matches"))
        .into_iter()
        .filter(|m| basename(m) != "ca.cer")
        .collect();
    if matches.is_empty() {
        return none_pair();
    }
    let path = sorted(matches)[0].clone();
    let mut name = basename(dirname(&path)).to_string();
    if name.ends_with("_ecc") {
        name.truncate(name.len() - 4);
    }
    json!({"domain":name,"path":path})
}
fn op_find_certbot(inp: &Value) -> Value {
    let domain = get(inp, "domain");
    let live = if truthy(get(inp, "live")) { s(get(inp, "live")).to_string() } else { String::new() };
    let files = str_list(get(inp, "files"));
    if truthy(domain) {
        if !valid_domain_val(domain) {
            return none_pair();
        }
        let d = s(domain);
        let path = join_parts(&[live.clone(), d.to_string(), "fullchain.pem".into()]);
        if !within(&json!(live), &json!(path)) || !files.contains(&path) {
            return none_pair();
        }
        return json!({"domain":d,"path":path});
    }
    let matches = str_list(get(inp, "matches"));
    if matches.is_empty() {
        return none_pair();
    }
    let path = sorted(matches)[0].clone();
    json!({"domain":basename(dirname(&path)),"path":path})
}
fn op_find_lego(inp: &Value) -> Value {
    let domain = get(inp, "domain");
    let dirs: Vec<String> = if get(inp, "dirs").is_array() {
        str_list(get(inp, "dirs"))
    } else {
        LEGO_DIRS.iter().map(|x| x.to_string()).collect()
    };
    let files = str_list(get(inp, "files"));
    if truthy(domain) {
        if !valid_domain_val(domain) {
            return none_pair();
        }
        let d = s(domain);
        for dir in &dirs {
            let path = join_parts(&[dir.clone(), format!("{}.crt", d)]);
            if within(&json!(dir), &json!(path)) && files.contains(&path) {
                return json!({"domain":d,"path":path});
            }
        }
        return none_pair();
    }
    let by_dir = obj(get(inp, "matches_by_dir"));
    for dir in &dirs {
        let matches = str_list(by_dir.get(dir).unwrap_or(&Value::Null));
        if !matches.is_empty() {
            let path = sorted(matches)[0].clone();
            let mut name = basename(&path).to_string();
            if name.ends_with(".crt") {
                name.truncate(name.len() - 4);
            }
            return json!({"domain":name,"path":path});
        }
    }
    none_pair()
}
fn nginx_scan(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    for line in text.lines() {
        let t = line.trim_start();
        if let Some(rest) = t.strip_prefix("ssl_certificate") {
            if rest.starts_with(|c: char| c.is_whitespace()) {
                let rest = rest.trim_start();
                let end = rest
                    .find(|c: char| c == ';' || c.is_whitespace())
                    .unwrap_or(rest.len());
                if end > 0 {
                    let tail = rest[end..].trim_start();
                    if tail.starts_with(';') {
                        out.push(rest[..end].to_string());
                    }
                }
            }
        }
    }
    out
}
fn op_nginx_paths(inp: &Value) -> Value {
    let patterns: Vec<String> = if get(inp, "patterns").is_array() {
        str_list(get(inp, "patterns"))
    } else {
        NGINX_GLOBS.iter().map(|x| x.to_string()).collect()
    };
    let confs = get(inp, "confs");
    let contents = obj(get(inp, "contents"));
    let exists: Option<Vec<String>> = if get(inp, "exists").is_array() {
        Some(str_list(get(inp, "exists")))
    } else {
        None
    };
    let mut paths: Vec<String> = Vec::new();
    let mut seen: Vec<String> = Vec::new();
    for pat in &patterns {
        let lst = if confs.is_object() {
            str_list(confs.get(pat).unwrap_or(&Value::Null))
        } else if confs.is_array() {
            str_list(confs)
        } else {
            Vec::new()
        };
        for conf in sorted(lst) {
            let text = match contents.get(&conf).and_then(|v| v.as_str()) {
                Some(t) => t.to_string(),
                None => continue,
            };
            for p in nginx_scan(&text) {
                if seen.contains(&p) {
                    continue;
                }
                seen.push(p.clone());
                if exists.as_ref().map(|e| e.contains(&p)).unwrap_or(true) {
                    paths.push(p);
                }
            }
        }
    }
    json!({"paths":paths,"patterns":patterns,"call":["glob","read"]})
}
fn op_common_name(inp: &Value) -> Value {
    let stage = s(get(inp, "error_stage"));
    if truthy(get(inp, "crypto_available")) && stage != "crypto" {
        let attrs = arr(get(inp, "attrs"));
        if !attrs.is_empty() {
            let first = &attrs[0];
            let value = if first.is_object() {
                get(first, "value").clone()
            } else {
                first.clone()
            };
            return json!({"cn":value,"source":"crypto","call":["crypto_subject"]});
        }
    }
    let call = json!(["openssl", "x509", "-noout", "-subject", "-nameopt",
                      "RFC2253", "timeout=30"]);
    if stage == "os" || stage == "subprocess" {
        return json!({"cn":null,"source":"openssl","call":call});
    }
    let code = get(inp, "returncode").as_f64().unwrap_or(0.0);
    if code != 0.0 {
        return json!({"cn":null,"source":"openssl","call":call});
    }
    let stdout = s(get(inp, "stdout"));
    let mut cn: Option<String> = None;
    for (_i, part) in stdout.split(',').enumerate() {
        if let Some(rest) = part.strip_prefix("CN=") {
            if !rest.is_empty() {
                cn = Some(rest.to_string());
                break;
            }
        }
    }
    // regex (?:^|,)CN=([^,]+): also matches CN= at very start only via ^,
    // or after comma; split approach above matches those positions.
    json!({"cn":cn,"source":"openssl","call":call})
}
fn op_domain_from_path(inp: &Value) -> Value {
    let path = s(get(inp, "path"));
    let parts: Vec<&str> = path.split('/').collect();
    if let Some(idx) = parts.iter().position(|p| *p == "live") {
        if idx + 1 < parts.len() && !parts[idx + 1].is_empty() {
            return json!({"domain":parts[idx+1],"source":"live","call":[]});
        }
    }
    let base = basename(path);
    if base.ends_with(".crt") {
        return json!({"domain":&base[..base.len()-4],"source":"basename","call":[]});
    }
    json!({"domain":get(inp,"cn"),"source":"cn","call":["common_name"]})
}
fn op_find_nginx(inp: &Value) -> Value {
    let domain = get(inp, "domain");
    let paths = arr(get(inp, "paths"));
    let found = get(inp, "found_domains");
    for (i, path) in paths.iter().enumerate() {
        let name = if found.is_object() {
            path.as_str()
                .and_then(|p| found.get(p))
                .cloned()
                .unwrap_or(Value::Null)
        } else if found.is_array() {
            arr(found).get(i).cloned().unwrap_or(Value::Null)
        } else {
            Value::Null
        };
        if truthy(domain) && &name != domain {
            continue;
        }
        return json!({"domain":name,"path":path});
    }
    none_pair()
}
fn op_find_any(inp: &Value) -> Value {
    let results = get(inp, "results");
    for (key, source) in [
        ("acme", "acme.sh"),
        ("certbot", "certbot"),
        ("lego", "lego"),
        ("nginx", "nginx"),
    ] {
        let r = if results.is_object() && results.get(key).is_some() {
            results.get(key).unwrap().clone()
        } else {
            get(inp, key).clone()
        };
        let (name, path) = if r.is_object() {
            (get(&r, "domain").clone(), get(&r, "path").clone())
        } else if r.is_array() && arr(&r).len() >= 2 {
            (arr(&r)[0].clone(), arr(&r)[1].clone())
        } else {
            (Value::Null, Value::Null)
        };
        if !path.is_null() {
            return json!({"domain":name,"path":path,"source":source});
        }
    }
    json!({"domain":null,"path":null,"source":null})
}
fn op_parse_crypto(inp: &Value) -> Value {
    let before = if inp.get("not_before").is_some() {
        get(inp, "not_before").clone()
    } else {
        get(inp, "before").clone()
    };
    let after = if inp.get("not_after").is_some() {
        get(inp, "not_after").clone()
    } else {
        get(inp, "after").clone()
    };
    json!({"issuer":get(inp,"issuer"),"not_before":before,"not_after":after,
           "call":["load_pem_x509_certificate"]})
}
fn days_from_civil(y0: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y0 - 1 } else { y0 };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}
fn civil_from_days(z0: i64) -> (i64, i64, i64) {
    let z = z0 + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }, m, d)
}
fn epoch_of(y: i64, mo: i64, d: i64, h: i64, mi: i64, sec: i64) -> i64 {
    days_from_civil(y, mo, d) * 86400 + h * 3600 + mi * 60 + sec
}
fn iso_from_epoch(epoch: i64) -> String {
    let days = epoch.div_euclid(86400);
    let rem = epoch.rem_euclid(86400);
    let (y, mo, d) = civil_from_days(days);
    format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
        y,
        mo,
        d,
        rem / 3600,
        (rem % 3600) / 60,
        rem % 60
    )
}
fn parse_openssl_date(text: &Value) -> Option<String> {
    let t = text.as_str()?;
    let parts: Vec<&str> = t.split_whitespace().collect();
    if parts.len() != 5 {
        return None;
    }
    let months = [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct",
        "Nov", "Dec",
    ];
    let mo = months.iter().position(|m| *m == parts[0])? as i64 + 1;
    let day: i64 = parts[1].parse().ok()?;
    let hms: Vec<&str> = parts[2].split(':').collect();
    if hms.len() != 3 {
        return None;
    }
    let h: i64 = hms[0].parse().ok()?;
    let mi: i64 = hms[1].parse().ok()?;
    let sec: i64 = hms[2].parse().ok()?;
    let year: i64 = parts[3].parse().ok()?;
    if !(1..=31).contains(&day) || !(0..=23).contains(&h)
        || !(0..=59).contains(&mi) || !(0..=60).contains(&sec)
    {
        return None;
    }
    Some(iso_from_epoch(epoch_of(year, mo, day, h, mi, sec)))
}
fn op_parse_openssl(inp: &Value) -> Value {
    let call = json!(["openssl", "x509", "-noout"]);
    if get(inp, "returncode").as_f64().unwrap_or(0.0) != 0.0 {
        return json!({"parsed":null,"call":call});
    }
    let mut fields = Map::new();
    for line in s(get(inp, "stdout")).lines() {
        if let Some(idx) = line.find('=') {
            fields.insert(
                line[..idx].trim().to_string(),
                json!(line[idx + 1..].trim()),
            );
        }
    }
    let supplied = obj(get(inp, "parsed_dates"));
    let pick = |keys: [&str; 2], field: &str| -> Value {
        for k in keys {
            if let Some(v) = supplied.get(k) {
                if truthy(v) {
                    return v.clone();
                }
            }
        }
        match parse_openssl_date(fields.get(field).unwrap_or(&Value::Null)) {
            Some(x) => json!(x),
            None => Value::Null,
        }
    };
    let before = pick(["not_before", "notBefore"], "notBefore");
    let after = pick(["not_after", "notAfter"], "notAfter");
    if before.is_null() || after.is_null() {
        return json!({"parsed":null,"call":call});
    }
    let issuer = fields.get("issuer").cloned().unwrap_or(json!(""));
    let issuer = if truthy(&issuer) { issuer } else { json!("") };
    json!({"parsed":{"issuer":issuer,"not_before":before,"not_after":after},
           "call":call})
}
fn op_parse_cert(inp: &Value) -> Value {
    let stage = s(get(inp, "error_stage"));
    if truthy(get(inp, "crypto_available")) && stage != "crypto"
        && !get(inp, "crypto_result").is_null()
    {
        return json!({"parsed":get(inp,"crypto_result"),"source":"crypto",
                      "call":["load_pem_x509_certificate"]});
    }
    if stage == "os" || stage == "subprocess" {
        return json!({"parsed":null,"source":"openssl",
                      "call":["openssl","x509","-noout"]});
    }
    json!({"parsed":get(inp,"openssl_result"),"source":"openssl",
           "call":["openssl","x509","-noout"]})
}
fn op_cert_iso(inp: &Value) -> Value {
    let dt = if inp.get("dt").is_some() {
        get(inp, "dt").clone()
    } else if inp.get("epoch").is_some() {
        get(inp, "epoch").clone()
    } else {
        get(inp, "value").clone()
    };
    let iso: Value = match &dt {
        Value::Bool(_) => Value::Null,
        Value::Number(n) => json!(iso_from_epoch(n.as_f64().unwrap_or(0.0) as i64)),
        Value::Object(_) => {
            let gi = |k: &str, dflt: i64| -> i64 {
                let v = get(&dt, k);
                if truthy(v) {
                    v.as_f64().map(|x| x as i64).unwrap_or(dflt)
                } else {
                    dflt
                }
            };
            json!(iso_from_epoch(epoch_of(
                gi("year", 1970),
                gi("month", 1),
                gi("day", 1),
                gi("hour", 0),
                gi("minute", 0),
                gi("second", 0)
            )))
        }
        Value::String(t) => {
            let b = t.as_bytes();
            if t.len() >= 19 && b[4] == b'-' && b[7] == b'-'
                && (b[10] == b'T' || b[10] == b' ')
            {
                json!(format!("{}T{}Z", &t[..10], &t[11..19]))
            } else {
                Value::Null
            }
        }
        _ => Value::Null,
    };
    json!({"iso":iso,"call":["iso"]})
}
fn iso_epoch(text: &Value) -> Option<i64> {
    let t = text.as_str()?;
    if t.len() < 19 {
        return None;
    }
    Some(epoch_of(
        t[0..4].parse().ok()?,
        t[5..7].parse().ok()?,
        t[8..10].parse().ok()?,
        t[11..13].parse().ok()?,
        t[14..16].parse().ok()?,
        t[17..19].parse().ok()?,
    ))
}
fn op_cert_status(inp: &Value) -> Value {
    let resolved = if truthy(get(inp, "domain")) {
        get(inp, "domain").clone()
    } else if truthy(get(inp, "default_domain")) {
        get(inp, "default_domain").clone()
    } else {
        Value::Null
    };
    let found = get(inp, "found");
    let path = get(found, "path").clone();
    let domain = if truthy(&resolved) {
        resolved
    } else if truthy(get(found, "domain")) {
        get(found, "domain").clone()
    } else {
        Value::Null
    };
    let acme = truthy(get(inp, "acme_enabled"));
    let mut base = json!({"domain":domain,"path":path,"acme_enabled":acme,
        "issuer":null,"not_before":null,"not_after":null,
        "hours_remaining":null,"status":"none","source":null});
    if path.is_null() {
        return base;
    }
    let parsed = get(inp, "parsed");
    if !parsed.is_object() {
        base["source"] = get(found, "source").clone();
        return base;
    }
    let before = if truthy(get(inp, "before_iso")) {
        get(inp, "before_iso").clone()
    } else if parsed.get("not_before").is_some() {
        get(parsed, "not_before").clone()
    } else {
        get(parsed, "before").clone()
    };
    let after = if truthy(get(inp, "after_iso")) {
        get(inp, "after_iso").clone()
    } else if parsed.get("not_after").is_some() {
        get(parsed, "not_after").clone()
    } else {
        get(parsed, "after").clone()
    };
    let mut after_epoch: Option<f64> = get(inp, "after_epoch").as_f64();
    if after_epoch.is_none() {
        after_epoch = get(parsed, "after_epoch").as_f64();
    }
    if after_epoch.is_none() {
        after_epoch = iso_epoch(&after).map(|x| x as f64);
    }
    let now = get(inp, "now_epoch").as_f64().unwrap_or(0.0);
    let hours: Option<i64> =
        after_epoch.map(|a| ((a - now) / 3600.0).floor() as i64);
    let status = match hours {
        None => "none",
        Some(h) if h < 0 => "expired",
        Some(h) if h < 168 => "expiring",
        Some(_) => "valid",
    };
    json!({"domain":base["domain"],"path":path,"acme_enabled":acme,
           "issuer":get(parsed,"issuer"),"not_before":before,
           "not_after":after,"hours_remaining":hours,"status":status,
           "source":get(found,"source")})
}
fn tasks_list(inp: &Value) -> Vec<Value> {
    arr(get(inp, "tasks"))
        .into_iter()
        .filter(|t| t.is_object())
        .collect()
}
fn op_registry_create(inp: &Value) -> Value {
    let tasks = tasks_list(inp);
    let task_id = if truthy(get(inp, "task_id")) {
        get(inp, "task_id").clone()
    } else {
        json!(format!("task-{}", tasks.len() + 1))
    };
    let task = json!({"id":task_id,"domain":get(inp,"domain"),
        "status":"running","output":"","error":null,
        "started_at":get(inp,"now"),"finished_at":null});
    let mut kept: Vec<Value> = tasks
        .into_iter()
        .filter(|t| get(t, "id") != &task_id)
        .collect();
    kept.push(task.clone());
    json!({"task":task,"tasks":kept,"call":["token_urlsafe"]})
}
fn op_registry_get(inp: &Value) -> Value {
    let mut task = Value::Null;
    for t in arr(get(inp, "tasks")) {
        if t.is_object() && get(&t, "id") == get(inp, "id") {
            task = t;
        }
    }
    json!({"task":task})
}
fn op_registry_reset(inp: &Value) -> Value {
    let n = arr(get(inp, "tasks")).len();
    json!({"tasks":[],"cleared":n,"call":["clear"]})
}
fn op_run_renew(inp: &Value) -> Value {
    let mut task = obj(get(inp, "task"));
    task.entry("output".to_string()).or_insert(json!(""));
    task.entry("error".to_string()).or_insert(Value::Null);
    let acme = if truthy(get(inp, "acme_sh")) {
        s(get(inp, "acme_sh")).to_string()
    } else {
        "acme.sh".into()
    };
    let domain = task.get("domain").cloned().unwrap_or(Value::Null);
    let stage = s(get(inp, "error_stage"));
    if stage == "timeout" {
        task.insert("status".into(), json!("failed"));
        task.insert("error".into(), json!("续期超时（超过 300 秒）"));
        task.insert("finished_at".into(), get(inp, "now").clone());
    } else if stage == "os" {
        task.insert("status".into(), json!("failed"));
        task.insert(
            "error".into(),
            json!(format!(
                "无法执行 acme.sh：{}",
                if truthy(get(inp, "error_text")) {
                    py_str(get(inp, "error_text"))
                } else {
                    String::new()
                }
            )),
        );
        task.insert("finished_at".into(), get(inp, "now").clone());
    } else {
        let combined = format!(
            "{}{}",
            if truthy(get(inp, "stdout")) { s(get(inp, "stdout")) } else { "" },
            if truthy(get(inp, "stderr")) { s(get(inp, "stderr")) } else { "" }
        );
        let truncated: String = combined.chars().take(10000).collect();
        task.insert("output".into(), json!(truncated));
        task.insert("finished_at".into(), get(inp, "now").clone());
        let code_v = get(inp, "returncode");
        let code = code_v.as_f64().unwrap_or(0.0);
        if code == 0.0 {
            task.insert("status".into(), json!("done"));
            task.insert("error".into(), Value::Null);
        } else {
            task.insert("status".into(), json!("failed"));
            task.insert(
                "error".into(),
                json!(format!("acme.sh 续期失败（退出码 {}）", py_str(code_v))),
            );
        }
    }
    json!({"task":Value::Object(task),
           "call":["run",acme,"--renew","-d",domain],"timeout":300})
}
fn op_status_route(inp: &Value) -> Value {
    let domain = get(inp, "domain");
    if truthy(domain)
        && !(domain.is_string() && domain_regex_ok(s(domain)))
    {
        return err(400, format!("域名格式非法：{}", py_str(domain)));
    }
    ok(get(inp, "payload").clone(), 200)
}
fn op_renew_route(inp: &Value) -> Value {
    let body = get(inp, "body");
    if !truthy(get(body, "confirm")) {
        return err(400, "续期证书需要确认：请求体须含 confirm=true".into());
    }
    let domain = if truthy(get(body, "domain")) {
        get(body, "domain").clone()
    } else if truthy(get(inp, "default_domain")) {
        get(inp, "default_domain").clone()
    } else {
        Value::Null
    };
    if !domain.is_null() && !valid_domain_val(&domain) {
        return err(400, format!("域名格式非法：{}", py_str(&domain)));
    }
    let found = get(inp, "found_domain");
    if found.is_null() {
        return err(404, "没有可续期的证书（请先确认域名与证书路径）".into());
    }
    if !(found.is_string() && domain_regex_ok(s(found))) {
        return err(400, format!("域名格式非法：{}", py_str(found)));
    }
    if !truthy(get(inp, "acme_enabled")) {
        return err(503, "acme.sh 不可用（未找到可执行文件）".into());
    }
    let mut task = obj(get(inp, "task"));
    task.entry("id".to_string()).or_insert(json!("task-1"));
    task.insert("domain".into(), found.clone());
    task.insert("status".into(), json!("running"));
    let id = task.get("id").cloned().unwrap_or(json!("task-1"));
    let mut out = ok(
        json!({"taskId":id,"domain":found,"status":"running"}),
        202,
    );
    out["task"] = Value::Object(task);
    out["call"] = json!(["registry_create", "thread_daemon"]);
    out
}
fn op_renew_status_route(inp: &Value) -> Value {
    if get(inp, "task").is_null() {
        return err(404, format!("续期任务不存在：{}", py_str(get(inp, "id"))));
    }
    ok(json!({"task":get(inp,"task")}), 200)
}
fn op_body_defaults(_inp: &Value) -> Value {
    json!({"domain":null,"confirm":false,"required":[]})
}
fn op_constants(_inp: &Value) -> Value {
    json!({"version":"3.42","renew_timeout":300,"expiring_hours":168,
           "output_limit":10000,"domain_max_length":253,
           "nginx_globs":NGINX_GLOBS,"lego_dirs":LEGO_DIRS,
           "routes":[
             {"method":"GET","path":"/api/cert/status"},
             {"method":"POST","path":"/api/cert/renew"},
             {"method":"GET","path":"/api/cert/renew/{task_id}"}]})
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "valid_domain" => op_valid_domain(inp),
        "within_dir" => op_within_dir(inp),
        "acme_enabled" => op_acme_enabled(inp),
        "find_acme_cert" => op_find_acme(inp),
        "find_certbot_cert" => op_find_certbot(inp),
        "find_lego_cert" => op_find_lego(inp),
        "nginx_cert_paths" => op_nginx_paths(inp),
        "cert_common_name" => op_common_name(inp),
        "domain_from_cert_path" => op_domain_from_path(inp),
        "find_nginx_cert" => op_find_nginx(inp),
        "find_any_cert" => op_find_any(inp),
        "parse_crypto_cert" => op_parse_crypto(inp),
        "parse_openssl_cert" => op_parse_openssl(inp),
        "parse_cert" => op_parse_cert(inp),
        "cert_iso" => op_cert_iso(inp),
        "cert_status" => op_cert_status(inp),
        "renew_registry_create" => op_registry_create(inp),
        "renew_registry_get" => op_registry_get(inp),
        "renew_registry_reset" => op_registry_reset(inp),
        "run_renew" => op_run_renew(inp),
        "cert_status_route" => op_status_route(inp),
        "cert_renew_route" => op_renew_route(inp),
        "cert_renew_status_route" => op_renew_status_route(inp),
        "cert_body_defaults" => op_body_defaults(inp),
        "cert_constants" => op_constants(inp),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!(
        "{}",
        json!({"schema_version":1,"ok":false,
               "error":{"code":code,"message":msg}})
    );
    std::process::exit(1);
}

fn main() {
    let mut text = String::new();
    if std::io::stdin().read_to_string(&mut text).is_err() {
        fail("bad_json", "read failed");
    }
    if text.len() > 1_048_576 { fail("bad_input", "stdin exceeds 1MiB"); }
    let req: Value = match serde_json::from_str(&text) {
        Ok(v) => v,
        Err(_) => fail("bad_json", "invalid json"),
    };
    if get(&req, "schema_version") != &json!(1) {
        fail("bad_schema_version", "schema_version must be 1");
    }
    let op = s(get(&req, "op")).to_string();
    let inp = get(&req, "input").clone();
    if !inp.is_object() {
        fail("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => println!(
            "{}",
            json!({"schema_version":1,"ok":true,"result":result})
        ),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn t_domain_within() {
        assert_eq!(
            dispatch("valid_domain", &json!({"domain":"a.example.com"})).unwrap()["valid"],
            json!(true)
        );
        assert_eq!(
            dispatch("valid_domain", &json!({"domain":"-bad-.com"})).unwrap()["valid"],
            json!(false)
        );
        assert_eq!(
            dispatch("within_dir", &json!({"base":"/home/u","path":"/home/u2/x"})).unwrap()["within"],
            json!(false)
        );
    }
    #[test]
    fn t_find_acme_ecc() {
        let r = dispatch(
            "find_acme_cert",
            &json!({"domain":null,"home":"/home/u/.acme.sh",
                    "matches":["/home/u/.acme.sh/b.example.com_ecc/b.example.com.cer",
                               "/home/u/.acme.sh/ca.cer"]}),
        )
        .unwrap();
        assert_eq!(r["domain"], json!("b.example.com"));
    }
    #[test]
    fn t_status_expiring() {
        let r = dispatch(
            "cert_status",
            &json!({"domain":"a.example.com","acme_enabled":true,
                    "found":{"domain":"a.example.com","path":"/x/a.cer","source":"acme.sh"},
                    "parsed":{"issuer":"CA","not_before":"2026-01-01T00:00:00Z",
                              "not_after":"2026-01-03T00:00:00Z"},
                    "now_epoch":1767225600}),
        )
        .unwrap();
        assert_eq!(r["status"], json!("expiring"));
        assert_eq!(r["hours_remaining"], json!(48));
    }
    #[test]
    fn t_constants() {
        let r = dispatch("cert_constants", &json!({})).unwrap();
        assert_eq!(r["routes"].as_array().unwrap().len(), 3);
        assert_eq!(r["renew_timeout"], json!(300));
    }
}
