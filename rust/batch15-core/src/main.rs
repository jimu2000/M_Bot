use serde_json::{json, Value};
use std::collections::HashMap;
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
fn btn(text: String, cb: String) -> Value {
    json!({"text": text, "callback_data": cb})
}
fn as_list<'a>(v: &'a Value, empty: &'a Vec<Value>) -> &'a Vec<Value> {
    v.as_array().unwrap_or(empty)
}
fn dict_or_blank<'a>(v: &'a Value, blank: &'a Value) -> &'a Value {
    if v.is_object() { v } else { blank }
}
fn last_chars(s: &str, n: usize) -> String {
    let chars: Vec<char> = s.chars().collect();
    let start = chars.len().saturating_sub(n);
    chars[start..].iter().collect()
}
fn or_str(v: &Value, fallback: &str) -> String {
    if truthy(v) { py_str(v) } else { fallback.into() }
}

const MENU: &[(i64, &str, &str)] = &[
    (1,"开机(刷机)","boot"),(2,"ip管理","ip"),(3,"被暂停开机","resume"),
    (4,"ipv6管理","ipv6"),(5,"升/降级实例","resize"),(6,"实例管理","instances"),
    (7,"磁盘管理","volumes"),(8,"云账户管理","users"),
    (9,"实例状态监控通知","monitor"),(10,"实例状态监控自启","autostart"),
    (11,"开放云面板端口","openport"),(12,"工作流错误","workflows"),
    (14,"客户端管理","clients"),(15,"一键测活","health"),
    (16,"GFW自动换IP","autoip"),(17,"快捷开机","presets"),
    (18,"订阅信息","subscription"),(19,"本月流量","traffic"),
    (20,"查询配额","quota"),(21,"任务管理","tasks"),
    (22,"查看客户端负载","load"),(23,"占用25%内存","memballoon"),
    (24,"清除缓存和占用","memclear"),(25,"近3月花费查询","cost"),
    (26,"清除所有2FA设备","mfa"),(27,"一键禁用被封账户","disable"),
    (28,"删除当前API","delapi"),(29,"每日报告","daily"),
    (30,"批量查询邮箱","emails"),(31,"重启","restart"),
    (32,"升级客户端","upgrade"),(33,"自动拓展子区域","regions"),
    (34,"查询最新日志","logs"),(35,"批量操作","batch"),
    (36,"A1 配置体检","a1health"),(37,"流量看门狗","traffic_guard"),
    (38,"停机保活","keepalive"),(39,"SSL 监控","sslwatch"),
    (40,"对象存储","objectstorage"),(41,"Email 发件人","email"),
    (42,"抢机计划","plans"),(43,"Bark 通知设置","bark"),
    (44,"救机","rescue"),(45,"Oracle 全球区域测速","oracleping"),
    (46,"Cloudflare 优选 IP","cfip"),(47,"本月消费","monthly_cost"),
    (48,"防火墙一键放行","firewall"),(49,"A1 跨账号体检","a1audit"),
    (50,"邮件域名","emaildomains"),(51,"TFTP 救砖节点","tftp"),
    (52,"成本熔断","cost_guard"),(53,"收信邮箱","inbox"),
    (54,"安全防护","security_guard"),(55,"域名","domains"),
];
const PAGE_SIZE: usize = 22;

fn oracle_menu_keyboard(inp: &Value) -> Value {
    let mut page: i64 = match get(inp, "page") {
        Value::Number(n) => n.as_i64().unwrap_or_else(|| n.as_f64().map(|f| f as i64).unwrap_or(0)),
        Value::String(s) => s.trim().parse::<i64>().unwrap_or(0),
        Value::Bool(b) => if *b { 1 } else { 0 },
        _ => 0,
    };
    let total = (MENU.len() + PAGE_SIZE - 1) / PAGE_SIZE;
    page = page.max(0).min(total as i64 - 1);
    let mut rows: Vec<Value> = Vec::new();
    let account = get(inp, "current_account");
    if truthy(account) {
        rows.push(json!([btn(format!("🔄 切换账号：{}", py_str(account)),
                             "o:profiles".into())]));
    }
    let states = get(inp, "states");
    let start = page as usize * PAGE_SIZE;
    let items = &MENU[start..(start + PAGE_SIZE).min(MENU.len())];
    let buttons: Vec<Value> = items.iter().map(|(num, label, key)| {
        let mut text = format!("{}. {}", num, label);
        if states.is_object() && ["monitor","autostart","traffic_guard",
            "keepalive","bark","tftp","cost_guard"].contains(key) {
            text += if truthy(get(states, key)) { " (开启)" } else { " (关闭)" };
        }
        btn(text, format!("o:{}", key))
    }).collect();
    for chunk in buttons.chunks(2) {
        rows.push(Value::Array(chunk.to_vec()));
    }
    let mut nav: Vec<Value> = Vec::new();
    if page > 0 {
        nav.push(btn("◀ 上一页".into(), format!("o:page:{}", page - 1)));
    }
    nav.push(btn(format!("{}/{}", page + 1, total), "x".into()));
    if (page as usize) < total - 1 {
        nav.push(btn("下一页 ▶".into(), format!("o:page:{}", page + 1)));
    }
    rows.push(Value::Array(nav));
    rows.push(json!([btn("🌐 Language: English".into(), "o:lang".into())]));
    Value::Array(rows)
}

fn lc_state(inst: &Value) -> String {
    let blank = json!({});
    let inst = dict_or_blank(inst, &blank);
    let v = get(inst, "lifecycle-state");
    if truthy(v) { py_str(v).to_uppercase() } else { String::new() }
}
fn group_title(state: &str) -> &'static str {
    match state {
        "RUNNING" => "🟢 运行中",
        "STOPPED" => "🟡 已停止",
        _ => "❓ 其他",
    }
}
fn short_shape(v: &Value) -> String {
    if !truthy(v) { return "?".into(); }
    let text = py_str(v).replace("VM.Standard.", "");
    if text.is_empty() { return "?".into(); }
    let first = text.split('.').next().unwrap_or("");
    if first.is_empty() { "?".into() } else { first.into() }
}
fn button_text(inst: &Value) -> String {
    let blank = json!({});
    let inst = dict_or_blank(inst, &blank);
    let name_v = get(inst, "display-name");
    let name = if truthy(name_v) { py_str(name_v) }
        else { last_chars(&or_str(get(inst, "id"), ""), 4) };
    let shape = short_shape(get(inst, "shape"));
    let ip = get(inst, "public-ip");
    if truthy(ip) {
        return format!("{} · {} · {}", name, shape, py_str(ip));
    }
    let state_v = get(inst, "state");
    let state = if truthy(state_v) { py_str(state_v).to_uppercase() }
        else { String::new() };
    let word = match state.as_str() {
        "RUNNING" => "运行中".to_string(),
        "STOPPED" => "已停止".to_string(),
        "TERMINATED" => "已终止".to_string(),
        "" => "?".to_string(),
        other => other.to_string(),
    };
    format!("{} · {} · {}", name, shape, word)
}
fn instance_list_keyboard(inp: &Value) -> Value {
    let empty: Vec<Value> = Vec::new();
    let instances = as_list(get(inp, "instances"), &empty);
    let mut pairs: Vec<(usize, &Value)> = instances.iter().enumerate()
        .filter(|(_, inst)| lc_state(inst) != "TERMINATED").collect();
    pairs.sort_by_key(|(_, inst)| match lc_state(inst).as_str() {
        "RUNNING" => 0, "STOPPED" => 1, _ => 2,
    });
    let mut counts: HashMap<&str, usize> = HashMap::new();
    for (_, inst) in &pairs {
        *counts.entry(group_title(&lc_state(inst))).or_insert(0) += 1;
    }
    let mut rows: Vec<Value> = Vec::new();
    let mut last_title: Option<&str> = None;
    for (i, inst) in &pairs {
        let title = group_title(&lc_state(inst));
        if last_title != Some(title) {
            rows.push(json!([btn(format!("{}（{} 台）：", title, counts[title]),
                                 "i:noop".into())]));
            last_title = Some(title);
        }
        rows.push(json!([btn(button_text(inst), format!("i:detail:{}", i))]));
    }
    rows.push(json!([btn("🔄 刷新".into(), "i:list".into()),
                     btn("◀ Oracle 菜单".into(), "o:menu".into())]));
    Value::Array(rows)
}

fn boot_preset_keyboard() -> Value {
    json!([
        [btn("AMD 微型 1C/1G（E2.1.Micro）".into(), "b:boot:e2".into())],
        [btn("ARM A1 1C/6G（小）".into(), "b:boot:a1small".into())],
        [btn("ARM A1 4C/24G（满配）".into(), "b:boot:a1full".into())],
        [btn("◀ Oracle 菜单".into(), "o:menu".into())]
    ])
}
fn boot_confirm_keyboard(inp: &Value) -> Value {
    let mut rows: Vec<Value> = Vec::new();
    let preset = get(inp, "preset");
    if preset.is_object() && !preset.as_object().map(|o| o.is_empty()).unwrap_or(true)
        && get(preset, "shape").as_str() == Some("VM.Standard.E2.1.Micro") {
        let empty: Vec<Value> = Vec::new();
        let models: Vec<String> = as_list(get(inp, "allowed_models"), &empty)
            .iter().map(py_str).collect();
        let mut first = format!("只抢 {}", models.join("/"));
        let mut second = "什么 CPU 都可以".to_string();
        if truthy(get(preset, "target_cpu")) {
            first = format!("✅ {}", first);
        } else {
            second = format!("✅ {}", second);
        }
        rows.push(json!([btn(first, "b:cpu:7j13".into()),
                         btn(second, "b:cpu:any".into())]));
    }
    rows.push(json!([btn("🚀 开始抢机".into(), "b:go".into())]));
    rows.push(json!([btn("❌ 取消".into(), "x".into())]));
    Value::Array(rows)
}
fn bark_keyboard(inp: &Value) -> Value {
    let toggle = if truthy(get(inp, "enabled")) {
        "✅ 关闭 Bark 推送"
    } else { "🚀 开启 Bark 推送" };
    json!([
        [btn("🔗 设置 Bark 地址".into(), "bark:url".into()),
         btn("🔑 设置加密 Key".into(), "bark:key".into())],
        [btn("🎲 自动生成 Key".into(), "bark:genkey".into()),
         btn("📲 测试推送".into(), "bark:test".into())],
        [btn(toggle.into(), "bark:toggle".into())],
        [btn("◀ Oracle 菜单".into(), "o:menu".into())]
    ])
}
fn gfw_keyboard(inp: &Value) -> Value {
    let empty: Vec<Value> = Vec::new();
    let instances = as_list(get(inp, "instances"), &empty);
    let enabled: Vec<Value> = as_list(get(inp, "enabled_ids"), &empty).clone();
    let blank = json!({});
    let mut rows: Vec<Value> = Vec::new();
    for (i, inst) in instances.iter().enumerate() {
        let inst = dict_or_blank(inst, &blank);
        let name = or_str(get(inst, "display-name"), "?");
        let ip = or_str(get(inst, "public-ip"), "无公网 IP");
        let mark = if enabled.iter().any(|e| e == get(inst, "id")) {
            "✅"
        } else { "☐" };
        rows.push(json!([btn(format!("{} {} · {}", mark, name, ip),
                             format!("gfw:toggle:{}", i))]));
    }
    let mut action: Vec<Value> = Vec::new();
    if truthy(get(inp, "configured")) {
        action.push(btn("🔍 立即检查".into(), "gfw:check".into()));
    }
    action.push(btn("🔑 设置 API Key".into(), "gfw:key".into()));
    rows.push(Value::Array(action));
    rows.push(json!([btn("◀ Oracle 菜单".into(), "o:menu".into())]));
    Value::Array(rows)
}
fn mark(v: &Value) -> &'static str {
    if truthy(v) { "✅" } else { "⬜" }
}
fn cost_guard_keyboard(inp: &Value) -> Value {
    let blank = json!({});
    let cfg = dict_or_blank(get(inp, "cfg"), &blank);
    let order_name = match get(cfg, "order").as_str() {
        Some("downscale_stop") => "先降配→停机",
        Some("stop_direct") => "直接停机",
        Some("downscale_only") => "只降配",
        _ => "先降配→删最新",
    };
    let protected = cfg.get("protected_last_downscale")
        .map(|v| mark(v)).unwrap_or("✅");
    let mut rows: Vec<Value> = vec![
        json!([btn(if truthy(get(cfg, "enabled")) {
            "✅ 关闭成本熔断".into()
        } else { "🚀 开启成本熔断".into() }, "cg:toggle".into())]),
        json!([btn(format!("检查频率：每 {} 小时（点切换）",
                           py_str(get(cfg, "check_interval_hours"))),
                   "cg:interval".into()),
               btn(format!("动作：{}（点切换）",
                   if get(cfg, "action").as_str() == Some("alert_only") {
                       "只报警"
                   } else { "报警+自动止损" }), "cg:action".into())]),
        json!([btn(format!("止损顺序：{}（点切换）", order_name),
                   "cg:order".into())]),
        json!([btn(format!("处理范围：{}（点切换）",
                   if get(cfg, "scope").as_str() == Some("include_free") {
                       "含免费实例"
                   } else { "只处理付费/超额" }), "cg:scope".into())]),
        json!([btn(format!("保护机最后降配：{}", protected),
                   "cg:protectedlast".into())]),
        json!([btn(format!("释放未绑保留 IP：{}",
                           mark(get(cfg, "release_reserved_ip"))),
                   "cg:release".into()),
               btn(format!("删多余孤儿启动盘：{}",
                           mark(get(cfg, "delete_orphan_volumes"))),
                   "cg:delvol".into())]),
    ];
    let thresholds = dict_or_blank(get(cfg, "thresholds"), &blank);
    let empty: Vec<Value> = Vec::new();
    let profiles = as_list(get(inp, "profiles"), &empty);
    for (i, pair) in profiles.iter().enumerate() {
        let pair_list = as_list(pair, &empty);
        let name = pair_list.get(0).cloned().unwrap_or(Value::Null);
        let label = pair_list.get(1).cloned().unwrap_or(Value::Null);
        let raw = name.as_str().and_then(|n| thresholds.get(n))
            .cloned().unwrap_or(Value::Null);
        let amount = if truthy(&raw) {
            match &raw {
                Value::Number(n) => n.as_f64().unwrap_or(0.0),
                Value::String(s) => s.trim().parse::<f64>().unwrap_or(0.0),
                Value::Bool(b) => if *b { 1.0 } else { 0.0 },
                _ => 0.0,
            }
        } else { 0.0 };
        rows.push(json!([btn(format!("{} 阈值 {:.2} SGD（点切换）",
                                     py_str(&label), amount),
                             format!("cg:threshold:{}", i))]));
    }
    rows.push(json!([btn("🔍 立即检查一次".into(), "cg:check".into())]));
    rows.push(json!([btn("◀ Oracle 菜单".into(), "o:menu".into())]));
    Value::Array(rows)
}

fn dispatch(op: &str, inp: &Value) -> Option<Value> {
    let blank = json!({});
    let inp = dict_or_blank(inp, &blank);
    Some(match op {
        "oracle_menu_keyboard" => oracle_menu_keyboard(inp),
        "instance_list_keyboard" => instance_list_keyboard(inp),
        "boot_preset_keyboard" => boot_preset_keyboard(),
        "boot_confirm_keyboard" => boot_confirm_keyboard(inp),
        "bark_keyboard" => bark_keyboard(inp),
        "bark_genkey_confirm_keyboard" => json!([
            [btn("✅ 确定生成".into(), "bark:genkey:go".into())],
            [btn("❌ 取消".into(), "bark:genkey:cancel".into())]]),
        "bark_input_cancel_keyboard" => json!([
            [btn("❌ 取消".into(), "bark:cancel_input".into())]]),
        "gfw_keyboard" => gfw_keyboard(inp),
        "gfw_input_cancel_keyboard" => json!([
            [btn("❌ 取消".into(), "gfw:cancel_input".into())]]),
        "cost_guard_keyboard" => cost_guard_keyboard(inp),
        "cost_guard_confirm_keyboard" => json!([
            [btn("✅ 确认".into(),
                 format!("cg:yes:{}", py_str(get(inp, "what"))))],
            [btn("❌ 取消".into(), "cg:menu".into())]]),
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
    if v.get("schema_version").and_then(|s| s.as_i64()) != Some(1) {
        return err("bad_schema_version", "schema_version must be 1");
    }
    let op = match v.get("op").and_then(|o| o.as_str()) {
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
    fn menu_pages() {
        let kb = oracle_menu_keyboard(&json!({"page":0}));
        assert_eq!(kb[0][0]["text"], "1. 开机(刷机)");
        assert_eq!(kb[11][0]["text"], "1/3");
        let kb = oracle_menu_keyboard(&json!({"page":2,
            "states":{"tftp":true,"cost_guard":false}}));
        assert_eq!(kb[0][0]["text"], "46. Cloudflare 优选 IP");
        let flat = kb.to_string();
        assert!(flat.contains("51. TFTP 救砖节点 (开启)"));
        assert!(flat.contains("52. 成本熔断 (关闭)"));
        assert_eq!(kb[5][0]["callback_data"], "o:page:1");
    }
    #[test]
    fn instance_list_groups() {
        let kb = instance_list_keyboard(&json!({"instances":[
            {"id":"ocid1.instance.oc1..bbbb2222","lifecycle-state":"STOPPED",
             "state":"STOPPED","shape":"VM.Standard.E2.1.Micro"},
            {"id":"ocid1.instance.oc1..aaaa1111","display-name":"甲机",
             "lifecycle-state":"RUNNING","public-ip":"203.0.113.9",
             "shape":"VM.Standard.A1.Flex"},
            {"id":"x","lifecycle-state":"TERMINATED"}]}));
        assert_eq!(kb[0][0]["text"], "🟢 运行中（1 台）：");
        assert_eq!(kb[1][0]["text"], "甲机 · A1 · 203.0.113.9");
        assert_eq!(kb[1][0]["callback_data"], "i:detail:1");
        assert_eq!(kb[3][0]["text"], "2222 · E2 · 已停止");
    }
    #[test]
    fn boot_and_bark() {
        let kb = boot_confirm_keyboard(&json!({
            "preset":{"shape":"VM.Standard.E2.1.Micro"},
            "allowed_models":["7j13","7j14"]}));
        assert_eq!(kb[0][0]["text"], "只抢 7j13/7j14");
        assert_eq!(kb[0][1]["text"], "✅ 什么 CPU 都可以");
        let kb = bark_keyboard(&json!({"enabled":true}));
        assert_eq!(kb[2][0]["text"], "✅ 关闭 Bark 推送");
    }
    #[test]
    fn gfw_and_cost_guard() {
        let kb = gfw_keyboard(&json!({"instances":[
            {"id":"i1","display-name":"甲机","public-ip":"203.0.113.9"}],
            "enabled_ids":["i1"],"configured":false}));
        assert_eq!(kb[0][0]["text"], "✅ 甲机 · 203.0.113.9");
        assert_eq!(kb[1].as_array().unwrap().len(), 1);
        let kb = cost_guard_keyboard(&json!({"cfg":{
            "check_interval_hours":1,"thresholds":{"a":1}},
            "profiles":[["a","甲账号"],["b","乙账号"]]}));
        assert_eq!(kb[4][0]["text"], "保护机最后降配：✅");
        assert_eq!(kb[6][0]["text"], "甲账号 阈值 1.00 SGD（点切换）");
        assert_eq!(kb[7][0]["text"], "乙账号 阈值 0.00 SGD（点切换）");
    }
}
