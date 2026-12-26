// Batch118 pure logic core: clouds small modules (VERSION 3.56, zh).
// JSON stdin/stdout, schema_version=1. No network/file/env/system time.
// Credentials are presence flags only; raw secret-looking values never echo.
use serde_json::{json, Map, Value};
use std::io::Read;

const VERSION: &str = "3.56";

// canonical, short alias, return type, return fields
const METHODS: [(&str, &str, &str, &[&str]); 11] = [
    ("list_instances", "list", "list",
     &["id", "name", "status", "region", "shape", "public_ip", "private_ip", "created_at"]),
    ("get_instance", "get", "instance_or_null",
     &["id", "name", "status", "region", "shape", "public_ip", "private_ip", "created_at"]),
    ("create_instance", "create", "instance",
     &["id", "name", "status", "region", "shape", "public_ip", "private_ip", "created_at"]),
    ("start_instance", "start", "bool", &[]),
    ("stop_instance", "stop", "bool", &[]),
    ("restart_instance", "restart", "bool", &[]),
    ("terminate_instance", "terminate", "bool", &[]),
    ("list_ips", "list_ips", "list_of_str", &[]),
    ("change_ip", "change_ip", "bool", &[]),
    ("list_volumes", "list_volumes", "list",
     &["id", "name", "size_gb", "status", "attached_instance_id"]),
    ("get_quota", "quota", "dict",
     &["provider", "region", "instance_limit", "instance_used", "cpu_limit",
       "cpu_used", "memory_limit_gb", "memory_used_gb", "disk_limit_gb", "disk_used_gb"]),
];

struct Field {
    key: &'static str,
    secret: bool,
    env: &'static [&'static str],
    default: Option<&'static str>,
}
struct Provider {
    key: &'static str,
    class_name: &'static str,
    name: &'static str,
    display_name: &'static str,
    module: &'static str,
    fields: &'static [Field],
    required: &'static [&'static str],
}

const PROVIDERS: &[Provider] = &[
    Provider { key: "aws", class_name: "AWSProvider", name: "aws", display_name: "AWS",
        module: "clouds.aws",
        fields: &[
            Field { key: "access_key_id", secret: true, env: &["AWS_ACCESS_KEY_ID"], default: None },
            Field { key: "secret_access_key", secret: true, env: &["AWS_SECRET_ACCESS_KEY"], default: None },
            Field { key: "region", secret: false, env: &["AWS_REGION", "AWS_DEFAULT_REGION"], default: Some("us-east-1") },
        ],
        required: &["access_key_id", "secret_access_key"] },
    Provider { key: "gcp", class_name: "GCPProvider", name: "gcp", display_name: "GCP",
        module: "clouds.gcp",
        fields: &[
            Field { key: "credentials", secret: true, env: &["GOOGLE_APPLICATION_CREDENTIALS"], default: None },
            Field { key: "project", secret: false, env: &[], default: None },
            Field { key: "zone", secret: false, env: &[], default: None },
        ],
        required: &["credentials", "project"] },
    Provider { key: "azure", class_name: "AzureProvider", name: "azure", display_name: "Azure",
        module: "clouds.azure",
        fields: &[
            Field { key: "subscription_id", secret: true, env: &["AZURE_SUBSCRIPTION_ID"], default: None },
            Field { key: "tenant_id", secret: true, env: &["AZURE_TENANT_ID"], default: None },
            Field { key: "client_id", secret: true, env: &["AZURE_CLIENT_ID"], default: None },
            Field { key: "client_secret", secret: true, env: &["AZURE_CLIENT_SECRET"], default: None },
        ],
        required: &["subscription_id", "tenant_id", "client_id", "client_secret"] },
    Provider { key: "do", class_name: "DigitalOceanProvider", name: "do",
        display_name: "DigitalOcean", module: "clouds.do",
        fields: &[
            Field { key: "token", secret: true, env: &["DIGITALOCEAN_TOKEN"], default: None },
        ],
        required: &["token"] },
    Provider { key: "solusvm", class_name: "SolusVMProvider", name: "solusvm",
        display_name: "SolusVM", module: "clouds.solusvm",
        fields: &[
            Field { key: "api_url", secret: true, env: &["SOLUSVM_URL", "SOLUSVM_API_URL"], default: None },
            Field { key: "api_key", secret: true, env: &["SOLUSVM_KEY", "SOLUSVM_API_KEY"], default: None },
            Field { key: "api_hash", secret: true, env: &["SOLUSVM_HASH", "SOLUSVM_API_HASH"], default: None },
        ],
        required: &["api_url", "api_key", "api_hash"] },
    Provider { key: "vf", class_name: "VirtFusionProvider", name: "vf",
        display_name: "VirtFusion", module: "clouds.virtfusion",
        fields: &[
            Field { key: "api_url", secret: true, env: &["VIRTFUSION_API_URL", "VIRTFUSION_URL"], default: None },
            Field { key: "api_token", secret: true, env: &["VIRTFUSION_API_TOKEN", "VIRTFUSION_TOKEN"], default: None },
        ],
        required: &["api_url", "api_token"] },
];

const SECRET_HINTS: [&str; 9] = ["secret", "token", "password", "passwd", "api_key",
    "apikey", "api_hash", "credential", "private_key"];
// access_key handled separately to keep the array literal simple
const SECRET_HINT_EXTRA: &str = "access_key";

type Inp = Map<String, Value>;

fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) | Some(Value::Bool(false)) => false,
        Some(Value::Number(n)) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Some(Value::String(s)) => !s.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
        Some(Value::Bool(true)) => true,
    }
}
fn s(v: Option<&Value>) -> String {
    match v {
        Some(Value::String(x)) => x.clone(),
        _ => String::new(),
    }
}
fn strip(v: Option<&Value>) -> String {
    s(v).trim().to_string()
}
fn d(v: Option<&Value>) -> Map<String, Value> {
    match v {
        Some(Value::Object(o)) => o.clone(),
        _ => Map::new(),
    }
}

fn sanitize(value: &Value) -> Value {
    match value {
        Value::Object(o) => {
            let mut out = Map::new();
            for (k, v) in o {
                let low = k.to_lowercase();
                let secret = SECRET_HINTS.iter().any(|h| low.contains(h))
                    || low.contains(SECRET_HINT_EXTRA);
                if secret && !low.ends_with("_present") {
                    out.insert(format!("{}_present", k), json!(truthy(Some(v))));
                } else {
                    out.insert(k.clone(), sanitize(v));
                }
            }
            Value::Object(out)
        }
        Value::Array(a) => Value::Array(a.iter().map(sanitize).collect()),
        other => other.clone(),
    }
}

fn abstract_methods() -> Vec<Value> {
    METHODS.iter().map(|m| json!(m.0)).collect()
}
fn return_shapes() -> Value {
    let mut out = Map::new();
    for (canon, _short, t, fields) in METHODS.iter() {
        out.insert(canon.to_string(),
                   json!({"type": t, "fields": fields.iter().map(|f| json!(f)).collect::<Vec<_>>()}));
    }
    Value::Object(out)
}
fn not_implemented_message(display: &str, method: &str) -> String {
    format!("{} provider 尚未实现：{}", display, method)
}
fn methods_table(display: &str) -> Value {
    let mut out = Map::new();
    for (canon, ..) in METHODS.iter() {
        out.insert(canon.to_string(), json!({
            "abstract": true, "implemented": false,
            "error_type": "NotImplementedError",
            "message": not_implemented_message(display, canon)}));
    }
    Value::Object(out)
}

fn clouds_init_exports(_inp: &Inp) -> Value {
    let mut exports = vec![json!("CloudProvider")];
    let mut modules = Map::new();
    modules.insert("CloudProvider".into(), json!("clouds.base"));
    let mut providers = Vec::new();
    for p in PROVIDERS {
        exports.push(json!(p.class_name));
        modules.insert(p.class_name.into(), json!(p.module));
        providers.push(json!({"key": p.key, "name": p.name,
            "display_name": p.display_name, "class_name": p.class_name,
            "module": p.module}));
    }
    json!({"ok": true, "version": VERSION, "exports": exports,
           "__all__": exports, "modules": modules, "providers": providers,
           "calls": [], "logs": []})
}

fn instantiate_error() -> String {
    let names: Vec<&str> = METHODS.iter().map(|m| m.0).collect();
    format!("Can't instantiate abstract class CloudProvider with abstract methods {}",
            names.join(", "))
}

fn cloud_base_provider(inp: &Inp) -> Value {
    let config = sanitize(&Value::Object(d(inp.get("config"))));
    json!({"ok": true, "class_name": "CloudProvider", "name": null,
           "display_name": null, "abstract": true, "instantiable": false,
           "instantiate_error_type": "TypeError",
           "instantiate_error": instantiate_error(),
           "config": config, "config_copied": true,
           "abstract_methods": abstract_methods(),
           "return_shapes": return_shapes(), "calls": [], "logs": []})
}

fn args_present(inp: &Inp) -> Map<String, Value> {
    match inp.get("args_present") {
        Some(Value::Array(a)) => {
            let mut out = Map::new();
            for x in a {
                let k = strip(Some(x));
                if !k.is_empty() {
                    out.insert(k, json!(true));
                }
            }
            out
        }
        other => d(other),
    }
}

fn build_provider(p: &Provider, inp: &Inp) -> Value {
    let kwargs = d(inp.get("kwargs"));
    let env = d(inp.get("env"));
    let args = args_present(inp);
    let vf = p.key == "vf";
    let mut top_present: Map<String, Value> = Map::new();
    if p.key == "do" {
        if let Some(v) = inp.get("token_present") {
            top_present.insert("token".into(), v.clone());
        }
    }
    if vf {
        if let Some(v) = inp.get("api_url_present") {
            top_present.insert("api_url".into(), v.clone());
        }
    }

    let field_keys: Vec<&str> = p.fields.iter().map(|f| f.key).collect();
    let mut config = Map::new();
    for (k, v) in &kwargs {
        if field_keys.contains(&k.as_str()) {
            continue;
        }
        if let Some(base) = k.strip_suffix("_present") {
            if field_keys.contains(&base) {
                continue;
            }
        }
        let mut one = Map::new();
        one.insert(k.clone(), v.clone());
        if let Value::Object(sanitized) = sanitize(&Value::Object(one)) {
            for (sk, sv) in sanitized {
                config.insert(sk, sv);
            }
        }
    }

    let mut fields = Map::new();
    let mut missing: Vec<Value> = Vec::new();
    for f in p.fields {
        if f.secret {
            // checks in priority order: (source, key-exists, value)
            let kw_key = kwargs.contains_key(f.key)
                || kwargs.contains_key(&format!("{}_present", f.key));
            let kw_val = kwargs.get(&format!("{}_present", f.key))
                .or_else(|| kwargs.get(f.key)).cloned();
            let arg_key = args.contains_key(f.key)
                || args.contains_key(&format!("{}_present", f.key))
                || top_present.contains_key(f.key);
            let arg_val = args.get(&format!("{}_present", f.key))
                .or_else(|| args.get(f.key))
                .or_else(|| top_present.get(f.key)).cloned();
            let checks: Vec<(&str, bool, Option<Value>)> = if vf {
                vec![("kwargs", kw_key, kw_val), ("arg", arg_key, arg_val)]
            } else {
                vec![("arg", arg_key, arg_val), ("kwargs", kw_key, kw_val)]
            };
            let mut present: Option<bool> = None;
            let mut source = String::new();
            for (src, exists, val) in checks {
                if exists && truthy(val.as_ref()) {
                    present = Some(true);
                    source = src.to_string();
                    break;
                }
                if exists && vf && src == "kwargs" {
                    // setdefault: existing key blocks arg/env fallback
                    present = Some(false);
                    source = "kwargs".to_string();
                    break;
                }
            }
            if present.is_none() {
                for env_name in f.env {
                    if truthy(env.get(*env_name)) {
                        present = Some(true);
                        source = format!("env:{}", env_name);
                        break;
                    }
                }
            }
            let present = present.unwrap_or(false);
            if source.is_empty() {
                source = "missing".to_string();
            }
            fields.insert(f.key.into(), json!({"present": present, "source": source,
                "env": f.env.iter().map(|e| json!(e)).collect::<Vec<_>>()}));
            config.insert(format!("{}_present", f.key), json!(present));
            if p.required.contains(&f.key) && !present {
                missing.push(json!(f.key));
            }
        } else {
            let mut value: Option<String> = None;
            let mut source = "missing".to_string();
            let arg_cand = inp.get(f.key).or_else(|| args.get(f.key));
            for (src, cand) in [("arg", arg_cand), ("kwargs", kwargs.get(f.key))] {
                let v = strip(cand);
                if !v.is_empty() {
                    value = Some(v);
                    source = src.to_string();
                    break;
                }
            }
            if value.is_none() {
                for env_name in f.env {
                    let v = strip(env.get(*env_name));
                    if !v.is_empty() {
                        value = Some(v);
                        source = format!("env:{}", env_name);
                        break;
                    }
                }
            }
            if value.is_none() {
                if let Some(def) = f.default {
                    value = Some(def.to_string());
                    source = "default".to_string();
                }
            }
            fields.insert(f.key.into(), json!({"value": value, "source": source,
                "env": f.env.iter().map(|e| json!(e)).collect::<Vec<_>>()}));
            config.insert(f.key.into(), match &value {
                Some(v) => json!(v),
                None => Value::Null,
            });
            if p.required.contains(&f.key) && value.is_none() {
                missing.push(json!(f.key));
            }
        }
    }

    json!({"ok": true, "provider": p.key, "class_name": p.class_name,
           "name": p.name, "display_name": p.display_name, "module": p.module,
           "config": config, "fields": fields,
           "required": p.required.iter().map(|r| json!(r)).collect::<Vec<_>>(),
           "missing": missing, "configured": missing.is_empty(),
           "abstract_methods": abstract_methods(),
           "methods": methods_table(p.display_name),
           "calls": [], "logs": []})
}

fn provider_by_key(key: &str) -> &'static Provider {
    PROVIDERS.iter().find(|p| p.key == key).unwrap()
}

fn resolve_provider(raw: Option<&Value>) -> Option<&'static str> {
    let key = strip(raw).to_lowercase();
    if ["base", "cloudprovider", "cloud_provider"].contains(&key.as_str()) {
        return Some("base");
    }
    for p in PROVIDERS {
        let extra: &[&str] = match p.key {
            "do" => &["digitalocean", "digital_ocean"],
            "vf" => &["virtfusion", "virt_fusion"],
            _ => &[],
        };
        if key == p.key || key == p.name
            || key == p.display_name.to_lowercase()
            || key == p.class_name.to_lowercase()
            || extra.contains(&key.as_str()) {
            return Some(p.key);
        }
    }
    None
}

fn cloud_provider_method(inp: &Inp) -> Value {
    let provider_key = resolve_provider(inp.get("provider"));
    let method_raw = strip(inp.get("method")).to_lowercase();
    let method = METHODS.iter()
        .find(|m| m.0 == method_raw || m.1 == method_raw)
        .map(|m| m.0);
    if provider_key.is_none() {
        return json!({"ok": false, "error_type": "ValueError",
            "error": format!("未知云服务商：{}", strip(inp.get("provider"))),
            "provider": null, "method": method, "calls": [], "logs": []});
    }
    let provider_key = provider_key.unwrap();
    if method.is_none() {
        return json!({"ok": false, "error_type": "ValueError",
            "error": format!("未知方法：{}", strip(inp.get("method"))),
            "provider": provider_key, "method": null, "calls": [], "logs": []});
    }
    let method = method.unwrap();
    let shape = return_shapes()[method].clone();
    if provider_key == "base" {
        return json!({"ok": true, "provider": "base",
            "class_name": "CloudProvider", "name": null, "display_name": null,
            "method": method, "implemented": false, "raises": "TypeError",
            "message": instantiate_error(), "return_shape": shape,
            "configured": false, "missing": [], "calls": [], "logs": []});
    }
    let built = build_provider(provider_by_key(provider_key), inp);
    json!({"ok": true, "provider": provider_key,
           "class_name": built["class_name"], "name": built["name"],
           "display_name": built["display_name"], "method": method,
           "implemented": false, "raises": "NotImplementedError",
           "message": not_implemented_message(
               built["display_name"].as_str().unwrap_or(""), method),
           "return_shape": shape, "configured": built["configured"],
           "missing": built["missing"], "calls": [], "logs": []})
}

fn dispatch(op: &str, inp: &Inp) -> Option<Value> {
    Some(match op {
        "clouds_init_exports" => clouds_init_exports(inp),
        "cloud_base_provider" => cloud_base_provider(inp),
        "aws_provider" => build_provider(provider_by_key("aws"), inp),
        "azure_provider" => build_provider(provider_by_key("azure"), inp),
        "do_provider" => build_provider(provider_by_key("do"), inp),
        "gcp_provider" => build_provider(provider_by_key("gcp"), inp),
        "solusvm_provider" => build_provider(provider_by_key("solusvm"), inp),
        "virtfusion_provider" => build_provider(provider_by_key("vf"), inp),
        "cloud_provider_method" => cloud_provider_method(inp),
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

    fn inp(v: Value) -> Inp {
        v.as_object().cloned().unwrap_or_default()
    }

    #[test]
    fn exports_order() {
        let r = dispatch("clouds_init_exports", &inp(json!({}))).unwrap();
        assert_eq!(r["exports"], json!(["CloudProvider", "AWSProvider", "GCPProvider",
            "AzureProvider", "DigitalOceanProvider", "SolusVMProvider",
            "VirtFusionProvider"]));
        assert_eq!(r["__all__"], r["exports"]);
    }

    #[test]
    fn base_abstract() {
        let r = dispatch("cloud_base_provider", &inp(json!({
            "config": {"region": "x", "api_token": "fake"}}))).unwrap();
        assert_eq!(r["name"], Value::Null);
        assert_eq!(r["instantiable"], json!(false));
        assert_eq!(r["config"]["api_token_present"], json!(true));
        assert_eq!(r["abstract_methods"].as_array().unwrap().len(), 11);
    }

    #[test]
    fn aws_env_fallback_and_region_default() {
        let r = dispatch("aws_provider", &inp(json!({
            "env": {"AWS_ACCESS_KEY_ID": true, "AWS_SECRET_ACCESS_KEY": true}}))).unwrap();
        assert_eq!(r["configured"], json!(true));
        assert_eq!(r["config"]["region"], json!("us-east-1"));
        assert_eq!(r["fields"]["region"]["source"], json!("default"));
        let r = dispatch("aws_provider", &inp(json!({
            "args_present": ["access_key_id"],
            "env": {"AWS_REGION": "ap-southeast-1"}}))).unwrap();
        assert_eq!(r["missing"], json!(["secret_access_key"]));
        assert_eq!(r["fields"]["region"]["source"], json!("env:AWS_REGION"));
    }

    #[test]
    fn virtfusion_kwargs_setdefault_and_method_stub() {
        // existing empty kwargs api_url blocks arg/env (setdefault semantics)
        let r = dispatch("virtfusion_provider", &inp(json!({
            "api_url_present": true, "kwargs": {"api_url": ""},
            "env": {"VIRTFUSION_API_URL": true, "VIRTFUSION_API_TOKEN": true}}))).unwrap();
        assert_eq!(r["fields"]["api_url"]["present"], json!(false));
        assert_eq!(r["fields"]["api_url"]["source"], json!("kwargs"));
        assert_eq!(r["fields"]["api_token"]["present"], json!(true));
        let r = dispatch("cloud_provider_method", &inp(json!({
            "provider": "DigitalOcean", "method": "quota",
            "token_present": true}))).unwrap();
        assert_eq!(r["method"], json!("get_quota"));
        assert_eq!(r["raises"], json!("NotImplementedError"));
        assert_eq!(r["configured"], json!(true));
    }
}
