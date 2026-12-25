//! Batch3 pure logic core (paid_profiles + boot_form), VERSION 3.42.
//! Mirrors batch3_pure_spec.py. stdin/stdout JSON envelope only; no network,
//! file, environment or system-time access (time arrives as input).
//! Shadow pool: not wired to execution, Python remains the fallback.
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::io::Read;

const SHAPE_A1_FLEX: &str = "VM.Standard.A1.Flex";
const SHAPE_E2_MICRO: &str = "VM.Standard.E2.1.Micro";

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

/// Python str() approximation for scalars.
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True" } else { "False" }.into(),
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                i.to_string()
            } else if let Some(u) = n.as_u64() {
                u.to_string()
            } else {
                let f = n.as_f64().unwrap_or(0.0);
                if f == f.trunc() && f.abs() < 1e16 {
                    format!("{f:.1}")
                } else {
                    format!("{f}")
                }
            }
        }
        other => other.to_string(),
    }
}

fn form_get<'a>(inp: &'a Map<String, Value>, key: &str) -> Option<&'a Value> {
    inp.get("form").and_then(Value::as_object).and_then(|o| o.get(key))
}

fn normalize_paid(data: Option<&Value>) -> Value {
    let mut set = BTreeSet::new();
    if let Some(Value::Object(o)) = data {
        if let Some(Value::Array(paid)) = o.get("paid") {
            for p in paid {
                if truthy(p) {
                    set.insert(py_str(p));
                }
            }
        }
    }
    json!(set.into_iter().collect::<Vec<_>>())
}

fn current_set(v: Option<&Value>) -> BTreeSet<String> {
    match v {
        Some(Value::Array(a)) => a.iter().map(py_str).collect(),
        _ => BTreeSet::new(),
    }
}

fn set_paid(inp: &Map<String, Value>) -> Value {
    let mut set = current_set(inp.get("current"));
    let profile = inp.get("profile").map(py_str).unwrap_or_default();
    let paid = inp.get("paid").cloned().unwrap_or(Value::Null);
    if truthy(&paid) {
        set.insert(profile);
    } else {
        set.remove(&profile);
    }
    json!([set.into_iter().collect::<Vec<_>>(), paid])
}

fn is_paid(inp: &Map<String, Value>) -> Value {
    let set = current_set(inp.get("current"));
    let profile = inp.get("profile").map(py_str).unwrap_or_default();
    json!(set.contains(&profile))
}

fn parse_int(inp: &Map<String, Value>) -> Value {
    let raw = inp.get("raw").cloned().unwrap_or(Value::Null);
    let what = inp.get("what").map(py_str).unwrap_or_default();
    let text = py_str(&raw);
    match text.trim().parse::<i64>() {
        Ok(v) => json!([v, null]),
        Err(_) => json!([null, format!("{what}应为整数")]),
    }
}

fn resolve_shape(inp: &Map<String, Value>) -> Value {
    match form_get(inp, "cpu") {
        None | Some(Value::Null) => json!([null, null]),
        Some(Value::String(cpu)) => match cpu.as_str() {
            "arm" => json!([SHAPE_A1_FLEX, null]),
            "amd" => json!([SHAPE_E2_MICRO, null]),
            "intel" => json!([SHAPE_E2_MICRO,
                "免费层无 Intel 机型，已按 E2.1.Micro（AMD）创建"]),
            other => json!([other, null]),
        },
        Some(other) => json!([other, null]),
    }
}

fn resolve_arch(inp: &Map<String, Value>) -> Value {
    let arm = matches!(form_get(inp, "cpu"), Some(Value::String(s)) if s == "arm");
    json!(if arm { "aarch64" } else { "x86_64" })
}

fn image_region(v: Option<&Value>) -> Value {
    let s = match v {
        Some(Value::String(s)) => s,
        _ => return Value::Null,
    };
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() >= 4 && parts[..3] == ["ocid1", "image", "oc1"] {
        let region = parts[3].to_lowercase();
        if !region.is_empty() {
            return json!(region);
        }
    }
    Value::Null
}

fn delays(inp: &Map<String, Value>) -> Vec<Value> {
    let mut d: Vec<Value> = match form_get(inp, "delays") {
        Some(Value::Array(a)) => a.clone(),
        _ => Vec::new(),
    };
    d.sort_by(|a, b| {
        a.as_f64()
            .unwrap_or(0.0)
            .partial_cmp(&b.as_f64().unwrap_or(0.0))
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    d
}

fn resolve_delay(inp: &Map<String, Value>) -> Value {
    let d = delays(inp);
    if d.is_empty() {
        json!([null, null])
    } else {
        json!([d[0], d[d.len() - 1]])
    }
}

fn region_of_availability_domain(v: Option<&Value>) -> Value {
    let ad = match v {
        Some(Value::String(s)) if !s.is_empty() => s,
        Some(other) if truthy(other) => return region_of_str(&py_str(other)),
        _ => return Value::Null,
    };
    region_of_str(ad)
}

fn region_of_str(ad: &str) -> Value {
    let seg = ad.rsplit(':').next().unwrap_or(ad);
    match seg.rfind("-AD-") {
        Some(pos) if pos > 0 => json!(seg[..pos].to_lowercase()),
        _ => Value::Null,
    }
}

fn generate_display_name(inp: &Map<String, Value>) -> Value {
    let shape = inp.get("shape").and_then(Value::as_str).unwrap_or("");
    let date = inp.get("now_date").map(py_str).unwrap_or_default();
    if shape == SHAPE_A1_FLEX {
        return json!(format!("ARM_{date}"));
    }
    if shape == SHAPE_E2_MICRO {
        return json!(format!("AMD_{date}"));
    }
    // Original: str.replace removes every occurrence of both
    // "VM.Standard." and "BM.Standard." (not prefix-only, not once).
    let short = if shape.is_empty() { "vm" } else { shape };
    let short = short.replace("VM.Standard.", "").replace("BM.Standard.", "");
    let short: String = short
        .to_lowercase()
        .replace('.', "-")
        .replace('_', "-")
        .chars()
        .take(20)
        .collect();
    let ocpus = inp.get("ocpus").map(py_str).unwrap_or_default();
    let mem = inp.get("memory_gb").map(py_str).unwrap_or_default();
    let ts = inp.get("now_timestamp").map(py_str).unwrap_or_default();
    json!(format!("bot-{short}-{ocpus}c{mem}g-{ts}"))
}

fn normalize_script(v: Option<&Value>) -> Value {
    let s = match v {
        Some(Value::String(s)) => s.trim(),
        _ => "",
    };
    if s.is_empty() {
        return json!("");
    }
    if s.starts_with("#!") || s.starts_with("#cloud-config") {
        return json!(s);
    }
    json!(format!("#!/bin/bash\n{s}"))
}

fn cpu_label(inp: &Map<String, Value>) -> Value {
    match form_get(inp, "cpu") {
        None | Some(Value::Null) => Value::Null,
        Some(Value::String(cpu)) => json!(match cpu.as_str() {
            "arm" => "ARM（A1.Flex）",
            "amd" => "AMD（E2.1.Micro）",
            "intel" => "INTEL（→E2.1.Micro）",
            other => other,
        }),
        Some(other) => other.clone(),
    }
}

fn os_label(inp: &Map<String, Value>) -> Value {
    match form_get(inp, "os") {
        None | Some(Value::Null) => Value::Null,
        Some(Value::String(os)) => match os.as_str() {
            "ubuntu" => json!("Ubuntu 24.04"),
            "centos" => json!("CentOS（→Oracle Linux）"),
            other => {
                let tail: String = other.chars().rev().take(4).collect::<Vec<_>>()
                    .into_iter().rev().collect();
                json!(format!("自定义镜像 …{tail}"))
            }
        },
        Some(other) => {
            let s = py_str(other);
            let tail: String = s.chars().rev().take(4).collect::<Vec<_>>()
                .into_iter().rev().collect();
            json!(format!("自定义镜像 …{tail}"))
        }
    }
}

fn ssh_key_display(inp: &Map<String, Value>) -> Value {
    let key = inp.get("public_key");
    if let Some(k) = key {
        if truthy(k) {
            let text = py_str(k);
            let parts: Vec<&str> = text.split_whitespace().collect();
            let ktype = parts.first().copied().unwrap_or("?");
            let tail: String = parts
                .get(1)
                .map(|p| p.chars().rev().take(4).collect::<Vec<_>>()
                    .into_iter().rev().collect())
                .unwrap_or_default();
            return json!(format!("已设置（{ktype}，…{tail}）"));
        }
    }
    if inp.get("use_bot_key").map(truthy).unwrap_or(false) {
        json!("使用机器人公钥")
    } else {
        json!("不用公钥")
    }
}

fn delay_label(inp: &Map<String, Value>) -> Value {
    let d = delays(inp);
    if d.is_empty() {
        json!("未选（默认 25±5 秒）")
    } else if d.len() == 1 {
        json!(format!("固定 {} 秒", py_str(&d[0])))
    } else {
        json!(format!("区间 {}–{} 秒随机", py_str(&d[0]), py_str(&d[d.len() - 1])))
    }
}

fn pubip_display(inp: &Map<String, Value>) -> Value {
    // Wiring note (老大验收 2026-12-25): mode values
    // reserved_existing/reserved_new do not exist in current code
    // (only the i18n key boot.pubip_mode_reserved "保留 IP {ip}").
    // The Python wrapper must map the real form fields to this
    // op's input at wiring time; do not assume form.mode exists.
    let mode = form_get(inp, "mode").and_then(Value::as_str);
    match mode {
        Some("reserved_existing") => {
            let addr = ["reserved_ip_address", "reserved_ip_id"]
                .iter()
                .find_map(|k| form_get(inp, k).filter(|v| truthy(v)))
                .map(py_str)
                .unwrap_or_else(|| "?".into());
            json!(format!("保留 IP {addr}"))
        }
        Some("reserved_new") => json!("新建保留 IP"),
        None => {
            let public_ip = form_get(inp, "public_ip")
                .or_else(|| form_get(inp, "assign_public_ip"))
                .map(truthy)
                .unwrap_or(true);
            if public_ip {
                json!("临时 IP（自动分配）")
            } else {
                json!("无")
            }
        }
        _ => json!("临时 IP（自动分配）"),
    }
}

fn dispatch(op: &str, inp: &Map<String, Value>) -> Result<Value, (String, String)> {
    Ok(match op {
        "normalize_paid" => normalize_paid(inp.get("data")),
        "set_paid" => set_paid(inp),
        "is_paid" => is_paid(inp),
        "parse_int" => parse_int(inp),
        "resolve_shape" => resolve_shape(inp),
        "resolve_arch" => resolve_arch(inp),
        "image_region" => image_region(inp.get("image_id")),
        "resolve_delay" => resolve_delay(inp),
        "region_of_availability_domain" => {
            region_of_availability_domain(inp.get("ad"))
        }
        "generate_display_name" => generate_display_name(inp),
        "normalize_script" => normalize_script(inp.get("script")),
        "cpu_label" => cpu_label(inp),
        "os_label" => os_label(inp),
        "ssh_key_display" => ssh_key_display(inp),
        "delay_label" => delay_label(inp),
        "pubip_display" => pubip_display(inp),
        _ => return Err(("unknown_op".into(), format!("unknown op: {op}"))),
    })
}

fn run(input: &str) -> (Value, i32) {
    let err = |code: &str, msg: String| {
        (
            json!({"schema_version": 1, "ok": false,
                   "error": {"code": code, "message": msg}}),
            1,
        )
    };
    let req: Value = match serde_json::from_str(input) {
        Ok(v) => v,
        Err(e) => return err("bad_json", e.to_string()),
    };
    if req.get("schema_version").and_then(Value::as_i64) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1".into());
    }
    let op = match req.get("op").and_then(Value::as_str) {
        Some(o) => o.to_string(),
        None => return err("bad_input", "op must be a string".into()),
    };
    let empty = Map::new();
    let inp = match req.get("input") {
        None | Some(Value::Null) => &empty,
        Some(Value::Object(o)) => o,
        Some(_) => return err("bad_input", "input must be an object".into()),
    };
    match dispatch(&op, inp) {
        Ok(result) => (json!({"schema_version": 1, "ok": true, "result": result}), 0),
        Err((code, msg)) => err(&code, msg),
    }
}

fn main() {
    let mut input = String::new();
    let (out, code) = match std::io::Read::take(std::io::stdin(), 1_048_577)
        .read_to_string(&mut input)
    {
        Ok(_) if input.len() > 1_048_576 => (
            json!({"schema_version": 1, "ok": false,
                   "error": {"code": "bad_input",
                             "message": "stdin exceeds 1MiB"}}),
            1,
        ),
        Ok(_) => run(&input),
        Err(e) => (
            json!({"schema_version": 1, "ok": false,
                   "error": {"code": "internal", "message": e.to_string()}}),
            1,
        ),
    };
    println!("{out}");
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;

    fn inp(v: Value) -> Map<String, Value> {
        v.as_object().unwrap().clone()
    }

    #[test]
    fn paid() {
        assert_eq!(
            normalize_paid(Some(&json!({"paid": ["b", "a", ""]}))),
            json!(["a", "b"])
        );
        assert_eq!(
            set_paid(&inp(json!({"current": ["a"], "profile": "b", "paid": true}))),
            json!([["a", "b"], true])
        );
        assert_eq!(is_paid(&inp(json!({"current": ["a"], "profile": "b"}))), json!(false));
    }

    #[test]
    fn boot_decisions() {
        assert_eq!(parse_int(&inp(json!({"raw": "x", "what": "核数"}))),
                   json!([null, "核数应为整数"]));
        assert_eq!(resolve_shape(&inp(json!({"form": {"cpu": "intel"}}))),
                   json!([SHAPE_E2_MICRO, "免费层无 Intel 机型，已按 E2.1.Micro（AMD）创建"]));
        assert_eq!(resolve_arch(&inp(json!({"form": {"cpu": "arm"}}))), json!("aarch64"));
        assert_eq!(image_region(Some(&json!("ocid1.image.oc1.AP-X-1.aaaa"))), json!("ap-x-1"));
        assert_eq!(resolve_delay(&inp(json!({"form": {"delays": [60, 10]}}))), json!([10, 60]));
        assert_eq!(region_of_availability_domain(Some(&json!("x:AP-SINGAPORE-1-AD-1"))),
                   json!("ap-singapore-1"));
    }

    #[test]
    fn naming_and_script() {
        let name = generate_display_name(&inp(json!({
            "shape": SHAPE_A1_FLEX, "ocpus": 4, "memory_gb": 24,
            "now_date": "2026-12-25", "now_timestamp": "1"})));
        assert_eq!(name, json!("ARM_2026-12-25"));
        // Edge shape: both substrings removed everywhere, not strip-once;
        // now_timestamp is caller-formatted %Y%m%d-%H%M%S.
        let edge = generate_display_name(&inp(json!({
            "shape": "XVM.Standard.YBM.Standard.ZVM.Standard.W", "ocpus": 2,
            "memory_gb": 16, "now_date": "2026-12-25",
            "now_timestamp": "20261225-150347"})));
        assert_eq!(edge, json!("bot-xyzw-2c16g-20261225-150347"));
        assert_eq!(normalize_script(Some(&json!("echo hi"))), json!("#!/bin/bash\necho hi"));
        assert_eq!(normalize_script(Some(&json!("#cloud-config\nx"))), json!("#cloud-config\nx"));
    }

    #[test]
    fn labels() {
        assert_eq!(cpu_label(&inp(json!({"form": {"cpu": "arm"}}))), json!("ARM（A1.Flex）"));
        assert_eq!(os_label(&inp(json!({"form": {"os": "centos"}}))),
                   json!("CentOS（→Oracle Linux）"));
        assert_eq!(ssh_key_display(&inp(json!({"public_key": "", "use_bot_key": true}))),
                   json!("使用机器人公钥"));
        assert_eq!(delay_label(&inp(json!({"form": {"delays": [60, 10]}}))),
                   json!("区间 10–60 秒随机"));
        assert_eq!(pubip_display(&inp(json!({"form": {"public_ip": false}}))), json!("无"));
        assert_eq!(pubip_display(&inp(json!({"form": {"mode": "reserved_existing",
            "reserved_ip_address": "203.0.113.10"}}))), json!("保留 IP 203.0.113.10"));
    }
}
