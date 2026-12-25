//! Batch74 pure-logic core: web/routes/create (VERSION 3.42).
//! stdin/stdout JSON only; no network/file/env/time. Synthetic only.
//! Password is presence-only, never a value.
use serde_json::{json, Map, Value};
use std::io::Read;

const KEY_PREFIXES: [&str; 8] = [
    "ssh-rsa", "ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521", "sk-ssh-ed25519@openssh.com",
    "sk-ecdsa-sha2-nistp256@openssh.com", "ssh-dss",
];
const DD_DISABLED: &str = "DD 已暂停维护，请勿使用";
const PASSWORD_NOTICE: &str = "root 密码只显示一次，请立即记下；之后任何接口都不会再返回它，开机成功通知里会带密码和 SSH 端口。";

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
fn arr(v: &Value) -> Vec<Value> { v.as_array().cloned().unwrap_or_default() }
fn obj(v: &Value) -> Map<String, Value> { v.as_object().cloned().unwrap_or_default() }
fn s(v: &Value) -> &str { v.as_str().unwrap_or("") }
fn strip(v: &Value) -> String { s(v).trim().to_string() }
fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::String(t) => t.clone(),
        other => other.to_string(),
    }
}
fn num(v: &Value, d: f64) -> f64 {
    match v {
        Value::Bool(b) => if *b { 1.0 } else { 0.0 },
        Value::Number(n) => n.as_f64().unwrap_or(d),
        _ => d,
    }
}
fn num_val(v: &Value, d: f64) -> Value {
    match v {
        Value::Bool(b) => json!(if *b { 1 } else { 0 }),
        Value::Number(_) => v.clone(),
        _ => json!(d as i64),
    }
}
fn fmt_num(v: f64) -> String {
    if v == v.trunc() && v.abs() < 1e15 { format!("{}", v as i64) }
    else { format!("{}", v) }
}
fn err(status: i64, msg: String) -> Value {
    json!({"status":status,"body":{"ok":false,"error":msg}})
}
fn ok(body: Value) -> Value {
    let mut b = Map::new();
    b.insert("ok".into(), json!(true));
    for (k, v) in obj(&body) { b.insert(k, v); }
    json!({"status":200,"body":Value::Object(b)})
}
fn stage_err(inp: &Value, stages: &[&str]) -> Option<Value> {
    let stage = s(get(inp, "error_stage"));
    if stages.contains(&stage) {
        let text = s(get(inp, "error_text"));
        if stage == "oci" || stage.ends_with("_oci") {
            Some(err(502, format!("<oci_error:{}>", text)))
        } else {
            Some(err(400, text.to_string()))
        }
    } else { None }
}
fn join(base: &Value, name: &str) -> String {
    let b = s(base);
    if b.is_empty() { name.to_string() }
    else if b == "/" { format!("/{}", name) }
    else { format!("{}/{}", b.trim_end_matches('/'), name) }
}
fn basic_key_ok(line: &str) -> bool {
    let parts: Vec<&str> = line.split_whitespace().collect();
    parts.len() >= 2 && KEY_PREFIXES.contains(&parts[0]) && !parts[1].is_empty()
}
fn required_arch(shape: &str) -> Option<&'static str> {
    if shape.contains("A1") { Some("aarch64") }
    else if shape.contains("E2") { Some("x86_64") }
    else { None }
}
fn arch_shape(arch: &str) -> Option<&'static str> {
    match arch {
        "aarch64" => Some("VM.Standard.A1.Flex"),
        "x86_64" => Some("VM.Standard.E2.1.Micro"),
        _ => None,
    }
}
fn ad_region_of(ad: &Value) -> Option<String> {
    let ad = ad.as_str()?;
    if ad.is_empty() { return None; }
    let tail = ad.rsplit(':').next().unwrap_or("");
    let idx = tail.rfind("-AD-")?;
    if idx == 0 { return None; }
    Some(tail[..idx].to_lowercase())
}
fn dedupe(keys: Vec<Value>) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    for k in keys { if !out.contains(&k) { out.push(k); } }
    out
}

fn ssh_keys_target(inp: &Value) -> Value {
    let configured = strip(get(inp, "configured"));
    let target = if !configured.is_empty() && configured != "/path/to/keys.pub"
        && configured.starts_with('/') {
        configured
    } else {
        join(get(inp, "home"), "admin_ssh_keys.pub")
    };
    json!({"target":target,"call":["strip","isabs"]})
}

fn parse_ssh_keys(inp: &Value) -> Value {
    if truthy(get(inp, "decode_error")) {
        return json!({"keys":[],"error":"上传的不是文本文件","call":["decode"]});
    }
    let text = s(get(inp, "text"));
    if text.contains("PRIVATE KEY-----") {
        return json!({"keys":[],"error":"上传的是私钥，不是公钥（.pub 文件）","call":["decode"]});
    }
    let candidates: Vec<String> = text.lines().map(|l| l.trim().to_string())
        .filter(|l| !l.is_empty() && !l.starts_with('#')).collect();
    let validated = get(inp, "validated");
    let mut keys: Vec<Value> = Vec::new();
    for (i, line) in candidates.iter().enumerate() {
        let mut okk = basic_key_ok(line);
        if let Some(list) = validated.as_array() {
            if i < list.len() {
                okk = match &list[i] {
                    Value::Object(o) => o.get("ok").map(truthy).unwrap_or(true),
                    v => truthy(v),
                };
            }
        } else if let Some(map) = validated.as_object() {
            if let Some(v) = map.get(line) {
                okk = match v {
                    Value::Object(o) => o.get("ok").map(truthy).unwrap_or(true),
                    v => truthy(v),
                };
            }
        }
        if !okk {
            let head: String = line.chars().take(40).collect();
            return json!({"keys":[],"error":format!("有一行不是合法的 SSH 公钥：{}……", head),
                          "call":["decode","validate"]});
        }
        keys.push(json!(line));
    }
    if keys.is_empty() {
        return json!({"keys":[],"error":"文件里没有合法的 SSH 公钥","call":["decode","validate"]});
    }
    let keys = if get(inp, "deduped").is_array() {
        arr(get(inp, "deduped"))
    } else { dedupe(keys) };
    json!({"keys":keys,"error":null,"call":["decode","validate","dedupe"]})
}

fn check_image_shape(inp: &Value) -> Value {
    let shape = get(inp, "shape");
    let arch = get(inp, "arch");
    let required = required_arch(s(shape));
    if !truthy(arch) || required.is_none() || s(arch) == required.unwrap() {
        return json!({"ok":true,"error":null,"required_arch":required,
                      "suggested_shape":arch_shape(s(arch))});
    }
    let required = required.unwrap();
    let label = if s(arch) == "aarch64" { "ARM" } else { "x86" };
    let suggest = arch_shape(s(arch)).unwrap_or(s(arch));
    json!({"ok":false,
           "error":format!("镜像架构与形状不匹配：镜像是 {}（{}），形状 {} 需要 {} 镜像。请换成 {} 镜像，或把形状改成 {}。",
                           s(arch), label, s(shape), required, required, suggest),
           "required_arch":required,"suggested_shape":suggest})
}

fn resolve_image_id(inp: &Value) -> Value {
    let image = s(get(inp, "image"));
    let arch = if image.ends_with("-aarch64") { Some("aarch64") }
        else if image.ends_with("-x86") { Some("x86_64") } else { None };
    let arch = match arch {
        None => {
            if image.contains("xxxxxxxx") {
                return json!({"ok":false,"image_id":null,"arch":null,
                    "error":"镜像 OCID 是占位符：请在 web/config.py 的 IMAGE_IDS 里填入真实镜像 OCID 后再创建。",
                    "call":["get_source"]});
            }
            return json!({"ok":true,
                "image_id":if image.is_empty() { Value::Null } else { json!(image) },
                "arch":null,"error":null,"call":["get_source"]});
        }
        Some(a) => a,
    };
    let table = get(inp, "table");
    let table_id = if table.is_object() { get(table, arch).clone() } else { table.clone() };
    let region = get(inp, "region");
    let wanted = if truthy(region) && region.is_string() {
        Some(s(region).to_lowercase())
    } else { None };
    let table_region = get(inp, "table_region");
    if let Some(w) = &wanted {
        if table_region.as_str() == Some(w.as_str()) {
            return json!({"ok":true,"image_id":table_id,"arch":arch,"error":null,"call":["get_source"]});
        }
        if !table_region.is_null() {
            let resolved = if truthy(get(inp, "usable_cli")) {
                get(inp, "resolved").clone()
            } else { Value::Null };
            let id = if truthy(&resolved) { resolved } else { table_id };
            return json!({"ok":true,"image_id":id,"arch":arch,"error":null,
                          "call":["get_source","resolve_image"]});
        }
    }
    if !truthy(&table_id) || s(&table_id).contains("xxxxxxxx") {
        if truthy(get(inp, "usable_cli")) {
            if truthy(get(inp, "error_text")) {
                return json!({"ok":false,"image_id":null,"arch":arch,
                    "error":format!("{}请在 web/config.py 的 IMAGE_IDS 里填入真实值后再创建。",
                                    s(get(inp, "error_text"))),
                    "call":["get_source","resolve_image"]});
            }
            return json!({"ok":true,"image_id":get(inp,"resolved"),"arch":arch,
                          "error":null,"call":["get_source","resolve_image"]});
        }
        return json!({"ok":false,"image_id":null,"arch":arch,
            "error":format!("未配置 {} 架构的真实镜像 OCID：请在 web/config.py 的 IMAGE_IDS 里填入真实值后再创建。", arch),
            "call":["get_source"]});
    }
    json!({"ok":true,"image_id":table_id,"arch":arch,"error":null,"call":["get_source"]})
}

fn notify_chat_id(inp: &Value) -> Value {
    let bark = get(inp, "bark_chat");
    let chat = if truthy(bark) { bark.clone() } else {
        let allowed = arr(get(inp, "allowed"));
        if allowed.is_empty() { bark.clone() } else { allowed[0].clone() }
    };
    json!({"chat_id":chat})
}

fn normalize_ad(inp: &Value) -> Value {
    let ad = strip(get(inp, "ad"));
    if ad.is_empty() || ad.contains(':') {
        return json!({"ad":ad,"error":null,"call":["strip"]});
    }
    if ad_region_of(&json!(ad)).is_none() {
        return json!({"ad":ad,"error":null,"call":["strip"]});
    }
    let deploy = if truthy(get(inp, "error")) { json!({}) } else { get(inp, "deploy").clone() };
    let planned = if deploy.is_object() { strip(get(&deploy, "ad")) } else { String::new() };
    if !planned.is_empty()
        && planned.to_uppercase().ends_with(&ad.to_uppercase()) {
        return json!({"ad":planned,"error":null,"call":["strip","deploy_defaults"]});
    }
    let example = if planned.is_empty() { "amiO:US-SANJOSE-1-AD-1".to_string() } else { planned };
    json!({"ad":ad,
           "error":format!("可用域 {} 缺少租户前缀，OCI 不接受：请填完整可用域（如 {}），面板创建页的默认值里有；或先在 region_plans.json 里配好该区域。", ad, example),
           "call":["strip","deploy_defaults"]})
}

fn create_defaults_route(inp: &Value) -> Value {
    let profile = if truthy(get(inp, "profile")) { get(inp, "profile").clone() }
        else { get(inp, "default").clone() };
    if let Some(e) = stage_err(inp, &["effective_value", "value"]) { return e; }
    if truthy(get(inp, "error_text")) && get(inp, "error_stage").is_null()
        && get(inp, "eff_region").is_null() {
        return err(400, s(get(inp, "error_text")).to_string());
    }
    let deploy = get(inp, "deploy");
    let mut ad = if deploy.is_object() { s(get(deploy, "ad")).to_string() } else { String::new() };
    let mut subnet = if deploy.is_object() { s(get(deploy, "subnet")).to_string() } else { String::new() };
    if ad == "xxxx:AP-SINGAPORE-1-AD-1" { ad = String::new(); }
    if subnet == "ocid1.subnet.oc1..xxxxxxxx" { subnet = String::new(); }
    let eff = if truthy(get(inp, "eff_region")) { get(inp, "eff_region").clone() }
        else { get(inp, "region").clone() };
    if let Some(adr) = ad_region_of(&json!(ad)) {
        if truthy(&eff) && adr != s(&eff) { ad = String::new(); subnet = String::new(); }
    }
    ok(json!({"profile":profile,"region":eff,"availability_domain":ad,
              "subnet_id":subnet,"ssh_keys":"","ssh_keys_exists":false,
              "call":["effective_region","deploy_defaults","ssh_keys_target"]}))
}

fn reserved_ips_route(inp: &Value) -> Value {
    if let Some(e) = stage_err(inp, &["resolve_value", "resolve_oci", "value", "oci"]) {
        return e;
    }
    let ips = if get(inp, "ips").is_array() { get(inp, "ips").clone() } else { json!([]) };
    ok(json!({"profile":get(inp,"profile"),"region":get(inp,"region"),"ips":ips,
              "call":["resolve_profile","list_reserved_ips"]}))
}

fn create_instance_route(inp: &Value) -> Value {
    let body = if get(inp, "body").is_object() { get(inp, "body").clone() } else { json!({}) };
    let mut call: Vec<Value> = Vec::new();
    let dd = truthy(get(&body, "dd"));
    if dd && get(inp, "dd_enabled") == &json!(false) {
        return err(400, DD_DISABLED.to_string());
    }
    let min_delay = num(get(&body, "min_delay_seconds"), 0.0);
    let max_delay = num(get(&body, "max_delay_seconds"), 0.0);
    if max_delay < min_delay {
        return err(400, format!("最大延迟（{} 秒）不能小于最小延迟（{} 秒）",
                                fmt_num(max_delay), fmt_num(min_delay)));
    }
    let mode = if truthy(get(&body, "public_ip_mode")) {
        s(get(&body, "public_ip_mode")).to_string()
    } else { "ephemeral".to_string() };
    if !["ephemeral", "reserved_existing", "reserved_new"].contains(&mode.as_str()) {
        return err(400, format!("公网 IP 选项无效：{}（应为 ephemeral / reserved_existing / reserved_new）", mode));
    }
    let reserved = strip(get(&body, "reserved_ip_id"));
    if mode == "reserved_existing" && reserved.is_empty() {
        return err(400, "已选“使用已有保留 IP”，但没有指定保留 IP".to_string());
    }
    let shape = get(&body, "shape").clone();
    if truthy(get(inp, "cap_error")) && required_arch(s(&shape)) == Some("aarch64") {
        return err(400, s(get(inp, "cap_error")).to_string());
    }
    let priv_e = get(inp, "priv_error");
    if truthy(priv_e) {
        if priv_e.is_object() {
            return err(num(get(priv_e, "status"), 403.0) as i64,
                       s(get(priv_e, "detail")).to_string());
        }
        return err(403, s(priv_e).to_string());
    }
    if let Some(e) = stage_err(inp, &["resolve_value", "resolve_oci",
                                      "effective_value", "normalize_value"]) {
        return e;
    }
    call.extend([json!("resolve_profile"), json!("effective_region"),
                 json!("normalize_ad")]);
    let region = if truthy(get(inp, "region")) { get(inp, "region").clone() }
        else { get(&body, "region").clone() };
    let ad = if !get(inp, "normalized_ad").is_null() {
        get(inp, "normalized_ad").clone()
    } else { get(&body, "availability_domain").clone() };
    if let Some(adr) = ad_region_of(&ad) {
        if truthy(&region) && adr != s(&region) {
            let profile = if truthy(get(&body, "profile")) {
                get(&body, "profile").clone()
            } else { get(inp, "default").clone() };
            return err(400, format!(
                "可用域是 {} 区的，与所选区域 {} 不一致：{}/{} 还没有配置开机网络，请先在 region_plans.json 里配好，或切到已配置的账号/区域再创建。",
                adr, s(&region), s(&profile), s(&region)));
        }
    }
    if get(inp, "can_ok") == &json!(false) {
        return err(400, format!("配额预检不通过：{}", s(get(inp, "can_reason"))));
    }
    call.extend([json!("can_launch"), json!("resolve_image"),
                 json!("validate_image"), json!("check_shape")]);
    if truthy(get(inp, "image_error")) {
        return err(400, s(get(inp, "image_error")).to_string());
    }
    let image_id = if truthy(get(inp, "image_id")) { get(inp, "image_id").clone() }
        else if truthy(get(&body, "image_id")) { get(&body, "image_id").clone() }
        else { get(&body, "image").clone() };
    let mut arch = get(inp, "image_arch").clone();
    if s(&image_id).contains("xxxxxxxx") {
        if s(&image_id).ends_with("-aarch64") { arch = json!("aarch64"); }
        else if s(&image_id).ends_with("-x86") { arch = json!("x86_64"); }
    }
    let chk = check_image_shape(&json!({"shape":shape,"arch":arch}));
    if chk["ok"] != json!(true) {
        return err(400, s(&chk["error"]).to_string());
    }
    let root_login = if body.get("root_login").is_some() {
        truthy(get(&body, "root_login"))
    } else { true };
    let password_present = root_login
        && (truthy(get(&body, "password_present"))
            || truthy(get(inp, "generated_password_present")));
    let script = strip(get(&body, "user_data"));
    let user_data = if password_present || dd {
        call.push(json!("build_user_data"));
        get(inp, "built_user_data").clone()
    } else if script.is_empty() { Value::Null } else { json!(script) };
    let key = {
        let k = strip(get(&body, "ssh_public_key"));
        if k.is_empty() { strip(get(&body, "key")) } else { k }
    };
    if !key.is_empty() {
        call.push(json!("validate_key"));
        let v = get(inp, "validated_key");
        if v == &json!(false) || v.is_string() {
            return err(400, format!("SSH 公钥内容无效：{}", s(v)));
        }
    }
    let memory = if body.get("memory_gb").is_some() {
        num_val(get(&body, "memory_gb"), 0.0)
    } else { num_val(get(&body, "memory"), 0.0) };
    let boot = if body.get("boot_volume_size_gb").is_some() {
        get(&body, "boot_volume_size_gb").clone()
    } else { get(&body, "boot").clone() };
    let assign = if mode == "ephemeral" {
        if body.get("assign_public_ip").is_some() {
            truthy(get(&body, "assign_public_ip"))
        } else { true }
    } else { false };
    let params = json!({
        "availability_domain":ad,"shape":shape,
        "ocpus":num_val(get(&body,"ocpus"),0.0),"memory_gb":memory,
        "image_id":image_id,"subnet_id":get(&body,"subnet_id"),
        "display_name":get(&body,"display_name"),
        "ssh_keys_file":get(&body,"ssh_keys_file"),
        "ssh_public_key":if key.is_empty() { Value::Null } else { json!(key) },
        "ssh_keys_target":get(inp,"target"),"boot_volume_size_gb":boot,
        "assign_public_ip":assign,
        "reserved_ip_id":if mode == "reserved_existing" && !reserved.is_empty() {
            json!(reserved) } else { Value::Null },
        "create_reserved_ip":mode == "reserved_new",
        "enable_ipv6":truthy(get(&body,"enable_ipv6")),
        "min_delay_seconds":num_val(get(&body,"min_delay_seconds"),0.0),
        "max_delay_seconds":num_val(get(&body,"max_delay_seconds"),0.0),
        "user_data":user_data,"dd":dd,
        "install_guard":if body.get("install_guard").is_some() {
            truthy(get(&body,"install_guard")) } else { true },
        "disable_password_login":if body.get("disable_password_login").is_some() {
            truthy(get(&body,"disable_password_login")) } else { true },
        "ssh_port":get(&body,"ssh_port"),"init_script":get(&body,"init_script")});
    let notify_in = if get(inp, "notify").is_object() {
        get(inp, "notify").clone()
    } else { json!({}) };
    let profile = if truthy(get(&body, "profile")) {
        get(&body, "profile").clone()
    } else { get(inp, "default").clone() };
    let notify = json!({
        "token_present":truthy(get(&notify_in,"token_present")),
        "chat_id":notify_chat_id(&notify_in)["chat_id"],
        "profile":profile,"profile_label":get(&notify_in,"profile_label"),
        "region":region,"region_label":get(&notify_in,"region_label"),
        "code":get(&notify_in,"code"),"home":get(&notify_in,"home"),
        "password_present":password_present,"lang":get(&notify_in,"lang")});
    if let Some(e) = stage_err(inp, &["start_value", "start_oci", "value", "oci"]) {
        return e;
    }
    call.push(json!("start_create_task"));
    ok(json!({"task_id":if truthy(get(inp,"task_id")) {
                  get(inp,"task_id").clone() } else { json!("<task_id>") },
              "password_present":password_present,
              "one_time":password_present,
              "notice":if password_present { json!(PASSWORD_NOTICE) } else { Value::Null },
              "params":params,"notify":notify,"call":call}))
}

fn generate_keypair_route(inp: &Value) -> Value {
    if !truthy(get(inp, "which")) {
        return err(500, "服务器上没有 ssh-keygen，无法生成密钥对".to_string());
    }
    if s(get(inp, "error_stage")) == "timeout" {
        return err(500, "生成密钥对超时".to_string());
    }
    if num(get(inp, "returncode"), 0.0) != 0.0 {
        return err(500, "生成密钥对失败：ssh-keygen 未成功".to_string());
    }
    let public = strip(get(inp, "public"));
    if get(inp, "validated") == &json!(false) || !basic_key_ok(&public) {
        return err(500, "生成的公钥校验失败".to_string());
    }
    if !truthy(get(inp, "private_present")) {
        return err(500, "生成的私钥格式异常".to_string());
    }
    ok(json!({"public_key":public,"private_key_present":true,
              "call":["mkdtemp","ssh-keygen -t ed25519","validate_key","rmtree"]}))
}

fn upload_keys_route(inp: &Value) -> Value {
    if num(get(inp, "raw_len"), 0.0) > 16384.0 {
        return err(400, "公钥文件超过 16KB".to_string());
    }
    if truthy(get(inp, "error")) {
        return err(400, py_str(get(inp, "error")));
    }
    let keys = arr(get(inp, "keys"));
    let existing_in = get(inp, "existing");
    let existing: Vec<Value> = if let Some(text) = existing_in.as_str() {
        text.lines().map(|l| l.trim().to_string())
            .filter(|l| !l.is_empty() && !l.starts_with('#') && basic_key_ok(l))
            .map(|l| json!(l)).collect()
    } else { arr(existing_in) };
    let ex_dedup = dedupe(existing);
    let merged = if get(inp, "merged").is_array() {
        arr(get(inp, "merged"))
    } else {
        let mut m = ex_dedup.clone();
        for k in keys { if !m.contains(&k) { m.push(k); } }
        m
    };
    if truthy(get(inp, "error_text")) || s(get(inp, "error_stage")) == "os" {
        return err(500, format!("写入公钥文件失败：{}", s(get(inp, "error_text"))));
    }
    ok(json!({"target":get(inp,"target"),
              "added":merged.len() as i64 - ex_dedup.len() as i64,
              "total":merged.len(),"keys":merged,
              "call":["read:16385","parse_ssh_keys","makedirs","write","chmod:600"]}))
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    Some(match op {
        "ssh_keys_target" => ssh_keys_target(inp),
        "parse_ssh_keys" => parse_ssh_keys(inp),
        "check_image_shape" => check_image_shape(inp),
        "resolve_image_id" => resolve_image_id(inp),
        "notify_chat_id" => notify_chat_id(inp),
        "ad_region" => json!({"region":ad_region_of(get(inp, "ad"))}),
        "normalize_ad" => normalize_ad(inp),
        "create_defaults_route" => create_defaults_route(inp),
        "reserved_ips_route" => reserved_ips_route(inp),
        "create_instance_route" => create_instance_route(inp),
        "list_create_tasks_route" => ok(json!({"tasks":
            if get(inp,"tasks").is_array() { get(inp,"tasks").clone() } else { json!([]) }})),
        "get_create_task_route" => {
            if get(inp, "task").is_null() {
                err(404, format!("任务不存在：{}", py_str(get(inp, "id"))))
            } else { ok(json!({"task":get(inp,"task")})) }
        }
        "cancel_create_task_route" => {
            if get(inp, "task").is_null() {
                err(404, format!("任务不存在：{}", py_str(get(inp, "id"))))
            } else if !truthy(get(inp, "cancelled")) {
                err(400, "任务已结束，无法取消".to_string())
            } else { ok(json!({"id":get(inp,"id"),"call":["cancel_task"]})) }
        }
        "delete_create_task_route" => {
            if get(inp, "task").is_null() {
                err(404, format!("任务不存在：{}", py_str(get(inp, "id"))))
            } else if !truthy(get(inp, "deleted")) {
                err(400, "任务还在运行中，请先取消".to_string())
            } else { ok(json!({"id":get(inp,"id"),"call":["delete_task"]})) }
        }
        "generate_keypair_route" => generate_keypair_route(inp),
        "upload_keys_route" => upload_keys_route(inp),
        "create_body_defaults" => json!({"body":{
            "profile":null,"region":null,"target":null,
            "shape":{"required":true},"image_id":{"required":true},
            "subnet_id":{"required":true},
            "availability_domain":{"required":true},
            "display_name":{"required":true},
            "ocpus":0,"memory_gb":0,"ssh_keys_file":"","ssh_public_key":"",
            "boot_volume_size_gb":{"default":null,"min":50,"max":200},
            "assign_public_ip":true,"enable_ipv6":false,
            "public_ip_mode":"ephemeral","reserved_ip_id":null,
            "min_delay_seconds":{"default":0,"min":0},
            "max_delay_seconds":{"default":0,"min":0},
            "user_data":"","root_login":true,"password_present":false,
            "dd":false,"install_guard":true,"disable_password_login":true,
            "ssh_port":{"default":null,"min":1,"max":65535}}}),
        "create_constants" => json!({
            "version":"3.42","key_limit":16384,"key_prefixes":KEY_PREFIXES,
            "image_suffixes":[["-aarch64","aarch64"],["-x86","x86_64"]],
            "shape_arch":{"A1":"aarch64","E2":"x86_64"},
            "arch_shape":{"aarch64":"VM.Standard.A1.Flex",
                          "x86_64":"VM.Standard.E2.1.Micro"},
            "ip_modes":["ephemeral","reserved_existing","reserved_new"],
            "dd_disabled":DD_DISABLED,"password_notice":PASSWORD_NOTICE,
            "ad_placeholder":"xxxx:AP-SINGAPORE-1-AD-1",
            "subnet_placeholder":"ocid1.subnet.oc1..xxxxxxxx",
            "keys_placeholder":"/path/to/keys.pub",
            "routes":[
                {"method":"GET","path":"/api/create/defaults"},
                {"method":"GET","path":"/api/create/reserved-ips"},
                {"method":"POST","path":"/api/create/instance"},
                {"method":"GET","path":"/api/create/tasks"},
                {"method":"GET","path":"/api/create/tasks/{id}"},
                {"method":"POST","path":"/api/create/tasks/{id}/cancel"},
                {"method":"DELETE","path":"/api/create/tasks/{id}"},
                {"method":"POST","path":"/api/create/generate-keypair"},
                {"method":"POST","path":"/api/create/upload-keys"}]}),
        _ => return None,
    })
}

fn fail(code: &str, msg: &str) -> ! {
    println!("{}", json!({"schema_version":1,"ok":false,
                          "error":{"code":code,"message":msg}}));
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
            "{}", json!({"schema_version":1,"ok":true,"result":result})),
        None => fail("unknown_op", "unknown op"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn t_keys() {
        let r = dispatch("parse_ssh_keys",
            &json!({"text":"ssh-ed25519 AAAA fake\nssh-ed25519 AAAA fake\n"})).unwrap();
        assert_eq!(r["keys"].as_array().unwrap().len(), 1);
        let r = dispatch("parse_ssh_keys",
            &json!({"text":"-----BEGIN OPENSSH PRIVATE KEY-----"})).unwrap();
        assert!(r["error"].as_str().unwrap().contains("私钥"));
    }
    #[test]
    fn t_image_shape() {
        let r = dispatch("check_image_shape",
            &json!({"shape":"VM.Standard.A1.Flex","arch":"x86_64"})).unwrap();
        assert_eq!(r["ok"], json!(false));
        let r = dispatch("resolve_image_id",
            &json!({"image":"ocid1.image.oc1..aaaaaaaa"})).unwrap();
        assert_eq!(r["ok"], json!(true));
    }
    #[test]
    fn t_ad() {
        assert_eq!(dispatch("ad_region",
            &json!({"ad":"amiO:US-SANJOSE-1-AD-1"})).unwrap()["region"],
            json!("us-sanjose-1"));
        let r = dispatch("normalize_ad",
            &json!({"ad":"US-SANJOSE-1-AD-1",
                    "deploy":{"ad":"amiO:US-SANJOSE-1-AD-1"}})).unwrap();
        assert_eq!(r["ad"], json!("amiO:US-SANJOSE-1-AD-1"));
    }
    #[test]
    fn t_constants() {
        let r = dispatch("create_constants", &json!({})).unwrap();
        assert_eq!(r["routes"].as_array().unwrap().len(), 9);
        assert_eq!(r["key_limit"], json!(16384));
    }
}
