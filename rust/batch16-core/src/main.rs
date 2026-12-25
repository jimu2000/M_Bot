use serde_json::{json, Map, Value};
use std::io::Read;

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
fn get<'a>(v: &'a Value, k: &str) -> &'a Value {
    v.get(k).unwrap_or(&Value::Null)
}
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True" } else { "False" }.into(),
        Value::String(s) => s.clone(),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() { i.to_string() }
            else if let Some(u) = n.as_u64() { u.to_string() }
            else { let f = n.as_f64().unwrap_or(0.0);
                   if f.fract() == 0.0 { format!("{:.1}", f) } else { format!("{}", f) } }
        }
        other => other.to_string(),
    }
}
fn dict_or_blank<'a>(v: &'a Value, blank: &'a Value) -> &'a Value {
    if v.is_object() { v } else { blank }
}
fn obj<'a>(v: &'a Value, blank: &'a Map<String, Value>) -> &'a Map<String, Value> {
    v.as_object().unwrap_or(blank)
}
fn lookup<'a>(profiles: &'a Value, name: &Value) -> &'a Value {
    match name.as_str() {
        Some(n) => profiles.get(n).unwrap_or(&Value::Null),
        None => &Value::Null,
    }
}
fn region_of(profiles: &Value, name: &Value) -> Value {
    get(lookup(profiles, name), "region").clone()
}
fn region_label(code: &Value) -> Value {
    match code.as_str() {
        Some("ap-singapore-1") => json!("新加坡"),
        Some("ap-seoul-1") => json!("首尔"),
        Some("us-sanjose-1") => json!("圣何塞"),
        Some("us-chicago-1") => json!("芝加哥"),
        _ => code.clone(),
    }
}

fn resolve_compartment(inp: &Value) -> Value {
    let env = get(inp, "env_value");
    if truthy(env) && env.as_str() != Some("ocid1.tenancy.oc1..xxxxxxxx") {
        return env.clone();
    }
    let cfg = lookup(get(inp, "file_profiles"), get(inp, "profile"));
    let tenancy = get(cfg, "tenancy");
    if truthy(tenancy) { tenancy.clone() } else { json!("") }
}

fn parse_env_compartments(inp: &Value) -> Value {
    let mut out = Map::new();
    let prefix = "MBOT_COMPARTMENT_";
    if let Some(lines) = get(inp, "lines").as_array() {
        for raw in lines {
            let line = py_str(raw);
            let line = line.trim();
            if !line.starts_with(prefix) || !line.contains('=') {
                continue;
            }
            let rest = &line[prefix.len()..];
            let (name, value) = rest.split_once('=').unwrap();
            let value = value.trim().trim_matches(|c| c == '"' || c == '\'');
            if !name.is_empty() && !value.is_empty() {
                out.insert(name.to_string(), json!(value));
            }
        }
    }
    Value::Object(out)
}

fn effective_default_profile(inp: &Value) -> Value {
    let blank = Map::new();
    let profiles = obj(get(inp, "profiles"), &blank);
    if profiles.is_empty() {
        return json!("");
    }
    if profiles.contains_key("DEFAULT") {
        return json!("DEFAULT");
    }
    let mut sg: Vec<&String> = profiles.iter()
        .filter(|(_, c)| get(c, "region").as_str() == Some("ap-singapore-1"))
        .map(|(n, _)| n).collect();
    if !sg.is_empty() {
        sg.sort();
        return json!(sg[0]);
    }
    let mut names: Vec<&String> = profiles.keys().collect();
    names.sort();
    json!(names[0])
}

fn quote_env_value(inp: &Value) -> Value {
    let text = py_str(get(inp, "value"));
    if text.is_empty() {
        return json!("''");
    }
    let safe = text.chars().all(|c| c.is_ascii_alphanumeric()
        || "_@%+=:,./-".contains(c));
    if safe {
        return json!(text);
    }
    json!(format!("'{}'", text.replace('\'', "'\"'\"'")))
}

fn profile_needs_suffix(name: &Value, profiles: &Value) -> bool {
    let blank = Map::new();
    let region = region_of(profiles, name);
    for (other, cfg) in obj(profiles, &blank) {
        if *get(cfg, "region") == region {
            return Some(other.as_str()) != name.as_str();
        }
    }
    false
}

fn display_name(inp: &Value, list_style: bool) -> Value {
    let name = get(inp, "name");
    let profiles = get(inp, "profiles");
    let region = region_of(profiles, name);
    let mut text = py_str(&region_label(&region));
    if profile_needs_suffix(name, profiles) {
        text += &format!("·{}", py_str(name));
    }
    let count = get(inp, "region_count");
    if let Some(n) = count.as_f64() {
        if truthy(count) && n > 1.0 {
            if list_style {
                text += &format!("、{} 个区", py_str(count));
            } else {
                text += &format!("（{} 个区）", py_str(count));
            }
        }
    }
    json!(text)
}

fn pick_subnet(inp: &Value) -> Value {
    let avail: Vec<&Value> = match get(inp, "subnets").as_array() {
        Some(list) => list.iter()
            .filter(|s| s.is_object()
                && get(s, "lifecycle-state").as_str() == Some("AVAILABLE"))
            .collect(),
        None => Vec::new(),
    };
    if avail.is_empty() {
        return Value::Null;
    }
    for s in &avail {
        let name = get(s, "display-name");
        let name = if truthy(name) { py_str(name) } else { String::new() };
        if name.to_lowercase().contains("public") {
            return (*s).clone();
        }
    }
    if avail.len() == 1 {
        return avail[0].clone();
    }
    Value::Null
}

fn is_allowed(inp: &Value) -> Value {
    let allowed = get(inp, "allowed");
    let user = get(inp, "user_id");
    if !truthy(allowed) {
        return json!(false);
    }
    let hit = match allowed {
        Value::Array(a) => a.iter().any(|x| x == user),
        Value::Object(o) => user.as_str().map(|u| o.contains_key(u))
            .unwrap_or(false),
        Value::String(s) => user.as_str().map(|u| s.contains(u))
            .unwrap_or(false),
        _ => false,
    };
    json!(hit)
}

fn get_profile_config(inp: &Value) -> Value {
    let blank = Map::new();
    let profiles = get(inp, "profiles");
    let profile = get(inp, "profile");
    let name = if truthy(profile) { profile } else { get(inp, "default_profile") };
    if let Some(n) = name.as_str() {
        if let Some(cfg) = profiles.get(n) {
            return cfg.clone();
        }
    }
    let keys: Vec<&str> = obj(profiles, &blank).keys()
        .map(|k| k.as_str()).collect();
    json!(format!("未知 profile：{}（已配置：{}）",
                  py_str(name), keys.join(", ")))
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    let blank = json!({});
    let inp = dict_or_blank(inp, &blank);
    Some(match op {
        "resolve_compartment" => resolve_compartment(inp),
        "parse_env_compartments" => parse_env_compartments(inp),
        "effective_default_profile" => effective_default_profile(inp),
        "quote_env_value" => quote_env_value(inp),
        "profile_needs_suffix" => json!(profile_needs_suffix(
            get(inp, "name"), get(inp, "profiles"))),
        "profile_display_name" => display_name(inp, false),
        "profile_display_name_list" => display_name(inp, true),
        "pick_subnet" => pick_subnet(inp),
        "is_allowed" => is_allowed(inp),
        "get_profile_config" => get_profile_config(inp),
        _ => return None,
    })
}

fn err(code: &str, msg: &str) -> (i32, String) {
    (1, json!({"schema_version":1,"ok":false,
               "error":{"code":code,"message":msg}}).to_string())
}
fn run(buf: &str) -> (i32, String) {
    let v: Value = match serde_json::from_str(buf) {
        Ok(v) => v,
        Err(_) => return err("bad_json", "invalid json"),
    };
    if v.get("schema_version").and_then(|x| x.as_i64()) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1");
    }
    let op = match v.get("op").and_then(|x| x.as_str()) {
        Some(o) => o.to_string(),
        None => return err("bad_input", "op missing"),
    };
    let inp = v.get("input").cloned().unwrap_or(Value::Null);
    if !inp.is_object() && !inp.is_null() {
        return err("bad_input", "input must be object");
    }
    match dispatch(&op, &inp) {
        Some(result) => (0, json!({"schema_version":1,"ok":true,
                                   "result":result}).to_string()),
        None => err("unknown_op", "unknown op"),
    }
}
fn main() {
    let mut buf = String::new();
    if std::io::stdin().read_to_string(&mut buf).is_err() {
        let (code, out) = err("internal", "read stdin failed");
        println!("{}", out);
        std::process::exit(code);
    }
        if buf.len() > 1_048_576 {
        let (code, out) = err("bad_input", "stdin exceeds 1MiB");
        println!("{}", out);
        std::process::exit(code);
    }
    let (code, out) = run(&buf);
    println!("{}", out);
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn resolve_and_parse() {
        let inp = json!({"profile":"DEFAULT",
            "file_profiles":{"DEFAULT":{"tenancy":"ocid1.tenancy.oc1..fakeaaaa1111"}},
            "env_value":"ocid1.tenancy.oc1..xxxxxxxx"});
        assert_eq!(resolve_compartment(&inp),
                   "ocid1.tenancy.oc1..fakeaaaa1111");
        let inp = json!({"lines":["MBOT_COMPARTMENT_a='x=y'","OTHER=z"]});
        assert_eq!(parse_env_compartments(&inp), json!({"a":"x=y"}));
    }
    #[test]
    fn effective_and_quote() {
        let inp = json!({"profiles":{"zeta":{"region":"ap-singapore-1"},
                                     "alpha":{"region":"ap-singapore-1"}}});
        assert_eq!(effective_default_profile(&inp), "alpha");
        assert_eq!(quote_env_value(&json!({"value":"it's"})), "'it'\"'\"'s'");
        assert_eq!(quote_env_value(&json!({"value":""})), "''");
    }
    #[test]
    fn display_names() {
        let profiles = json!({"甲账号":{"region":"ap-singapore-1"},
                              "乙账号":{"region":"ap-singapore-1"}});
        let inp = json!({"name":"乙账号","profiles":profiles,"region_count":2});
        assert_eq!(display_name(&inp, false), "新加坡·乙账号（2 个区）");
        assert_eq!(display_name(&inp, true), "新加坡·乙账号、2 个区");
    }
    #[test]
    fn subnet_allowed_config() {
        let inp = json!({"subnets":[
            {"id":"a","display-name":"private","lifecycle-state":"AVAILABLE"},
            {"id":"b","display-name":"Public","lifecycle-state":"AVAILABLE"}]});
        assert_eq!(pick_subnet(&inp)["id"], "b");
        assert_eq!(is_allowed(&json!({"user_id":1,"allowed":[]})), false);
        let inp = json!({"profile":"x","profiles":{"a":{}},"default_profile":"a"});
        assert_eq!(get_profile_config(&inp),
                   "未知 profile：x（已配置：a）");
    }
}
