//! batch26 pure logic: oci/a1_audit (VERSION 3.42).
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
fn num(v: &Value) -> f64 { v.as_f64().unwrap_or(0.0) }
fn num_or0(v: Option<&Value>) -> Value {
    match v { Some(x) if truthy(x) => x.clone(), _ => json!(0) }
}
fn obj<'a>(v: &'a Value) -> Option<&'a Map<String, Value>> { v.as_object() }
fn get<'a>(v: &'a Value, k: &str) -> Option<&'a Value> {
    obj(v).and_then(|m| m.get(k))
}

fn fmt_num(n: &Value) -> String {
    if let Some(f) = n.as_f64() {
        if n.is_f64() && f == f.trunc() && f.abs() < 9e15 {
            return (f as i64).to_string();
        }
    }
    py_str(n)
}

fn audit_account(usage: &Value) -> Value {
    let cap_o = num_or0(get(usage, "ocpu_limit"));
    let cap_m = num_or0(get(usage, "memory_limit_gb"));
    let used_o = num_or0(get(usage, "ocpu_used"));
    let used_m = num_or0(get(usage, "memory_used_gb"));
    let over_o = (num(&used_o) - num(&cap_o)).max(0.0);
    let over_m = (num(&used_m) - num(&cap_m)).max(0.0);
    let mut insts = Vec::new();
    if let Some(arr) = get(usage, "instances").and_then(|v| v.as_array()) {
        for it in arr {
            insts.push(json!({
                "id": get(it, "id").cloned().unwrap_or(Value::Null),
                "name": get(it, "display_name").cloned().unwrap_or(Value::Null),
                "ocpus": get(it, "ocpus").cloned().unwrap_or(Value::Null),
                "memoryInGBs": get(it, "memory_gb").cloned().unwrap_or(Value::Null),
                "state": "RUNNING"
            }));
        }
    }
    let ov = |x: f64| if x == x.trunc() { json!(x as i64) } else { json!(x) };
    json!({"ok": true, "capOcpu": cap_o, "capMem": cap_m,
           "usedOcpu": used_o, "usedMem": used_m,
           "overOcpu": ov(over_o), "overMem": ov(over_m),
           "over": over_o > 0.0 || over_m > 0.0, "instances": insts})
}

fn audit_summary(accounts: &Value) -> Value {
    let accts: Vec<&Value> = accounts.as_array()
        .map(|a| a.iter().filter(|x| x.is_object()).collect())
        .unwrap_or_default();
    let ok: Vec<&&Value> = accts.iter()
        .filter(|a| get(a, "ok").map_or(false, truthy)).collect();
    let over: Vec<&&Value> = accts.iter()
        .filter(|a| get(a, "over").map_or(false, truthy)).collect();
    let sum = |list: &[&&Value], k: &str| -> Value {
        let s: f64 = list.iter()
            .map(|a| get(a, k).filter(|v| truthy(v)).map_or(0.0, num)).sum();
        if s == s.trunc() { json!(s as i64) } else { json!(s) }
    };
    let total_inst: usize = ok.iter().map(|a| {
        get(a, "instances").and_then(|v| v.as_array()).map_or(0, |x| x.len())
    }).sum();
    json!({"total": accts.len(), "audited": ok.len(),
           "failed": accts.len() - ok.len(), "over": over.len(),
           "total_over_ocpu": sum(&over, "overOcpu"),
           "total_over_mem": sum(&over, "overMem"),
           "total_used_ocpu": sum(&ok, "usedOcpu"),
           "total_used_mem": sum(&ok, "usedMem"),
           "total_instances": total_inst})
}

fn normalize_instances(instances: &Value) -> Vec<Value> {
    let mut out = Vec::new();
    if let Some(arr) = instances.as_array() {
        for it in arr {
            let Some(m) = obj(it) else { continue };
            let mut d = m.clone();
            if d.get("ocpus").map_or(true, |v| v.is_null()) {
                if let Some(sc) = d.get("shape-config").and_then(|v| v.as_object()).cloned() {
                    d.insert("ocpus".into(),
                             sc.get("ocpus").cloned().unwrap_or(Value::Null));
                    d.insert("memory_gb".into(),
                             sc.get("memory-in-gbs").cloned().unwrap_or(Value::Null));
                }
            }
            let name = ["display_name", "name"].iter()
                .filter_map(|k| d.get(*k)).find(|v| truthy(v))
                .cloned().unwrap_or_else(|| json!("?"));
            d.insert("name".into(), name);
            for k in ["ocpus", "memory_gb"] {
                let v = d.get(k).filter(|v| truthy(v)).cloned().unwrap_or(json!(0));
                d.insert(k.into(), v);
            }
            out.push(Value::Object(d));
        }
    }
    out
}

fn even_split(values: &[i64], target: i64, floors: &[i64], ceilings: &[i64]) -> Vec<i64> {
    let fl = |i: usize| floors.get(i).copied().unwrap_or(0);
    let mut result: Vec<i64> = values.iter().enumerate().map(|(i, v)| {
        let hi = ceilings.get(i).copied().unwrap_or(*v);
        fl(i).max(hi.min(*v))
    }).collect();
    let mut remaining = target;
    let mut active: Vec<usize> = (0..values.len()).collect();
    while !active.is_empty() {
        if remaining < active.iter().map(|&i| fl(i)).sum::<i64>() {
            for &i in &active { result[i] = fl(i); }
            break;
        }
        let share = remaining.div_euclid(active.len() as i64);
        let fixed: Vec<usize> = active.iter().copied()
            .filter(|&i| result[i] <= share || fl(i) > share).collect();
        if fixed.is_empty() {
            let rem = remaining - share * active.len() as i64;
            let mut sorted = active.clone();
            sorted.sort_unstable();
            for (j, i) in sorted.iter().enumerate() {
                result[*i] = share + if (j as i64) < rem { 1 } else { 0 };
            }
            break;
        }
        for i in fixed {
            if result[i] > share { result[i] = fl(i); }
            remaining -= result[i];
            active.retain(|&x| x != i);
        }
    }
    result
}

#[allow(clippy::too_many_arguments)]
fn plan_base(feasible: bool, reason: String, t_o: &Value, t_m: &Value,
             count: i64, used_o: i64, used_m: i64,
             after_o: Option<i64>, after_m: Option<i64>, actions: Value) -> Value {
    json!({"feasible": feasible, "reason": reason,
           "target_ocpu": t_o, "target_memory_gb": t_m,
           "instances": count, "used_ocpu": used_o, "used_memory_gb": used_m,
           "after_ocpu": after_o.unwrap_or(used_o),
           "after_memory_gb": after_m.unwrap_or(used_m),
           "actions": actions})
}

fn downscale_plan(instances: &Value, t_o_v: &Value, t_m_v: &Value) -> Value {
    let is_int = |v: &Value| v.is_i64() || v.is_u64();
    if !is_int(t_o_v) || !is_int(t_m_v) {
        return plan_base(false, "目标 OCPU 与目标内存必须是整数".into(),
                         t_o_v, t_m_v, 0, 0, 0, None, None, json!([]));
    }
    let t_o = t_o_v.as_i64().unwrap_or(0);
    let t_m = t_m_v.as_i64().unwrap_or(0);
    if t_o < 1 || t_m < 1 {
        return plan_base(false, "目标 OCPU 与目标内存都必须大于 0".into(),
                         t_o_v, t_m_v, 0, 0, 0, None, None, json!([]));
    }
    let usable: Vec<Value> = normalize_instances(instances).into_iter()
        .filter(|d| get(d, "id").map_or(false, truthy)
            && num(get(d, "ocpus").unwrap()) >= 1.0
            && num(get(d, "memory_gb").unwrap()) >= 1.0)
        .collect();
    let count = usable.len() as i64;
    let ocpus: Vec<i64> = usable.iter()
        .map(|d| num(get(d, "ocpus").unwrap()) as i64).collect();
    let mems: Vec<i64> = usable.iter()
        .map(|d| num(get(d, "memory_gb").unwrap()) as i64).collect();
    let used_o: i64 = ocpus.iter().sum();
    let used_m: i64 = mems.iter().sum();
    let base = |f: bool, r: String| plan_base(f, r, t_o_v, t_m_v, count,
                                               used_o, used_m, None, None, json!([]));
    if count == 0 {
        return plan_base(true, "该账号没有运行中的 A1 实例，无需降配。".into(),
                         t_o_v, t_m_v, 0, 0, 0, None, None, json!([]));
    }
    if used_o <= t_o && used_m <= t_m {
        return base(true, "已在目标配额内，无需降配。".into());
    }
    if t_o < count {
        return base(false, format!("目标 OCPU 总量（{} 核）小于实例数（{} 台）：每台至少保留 1 核，无法降到该目标。", t_o, count));
    }
    if t_m < count {
        return base(false, format!("目标内存总量（{}GB）小于实例数（{} 台）：每台至少保留 1GB，无法降到该目标。", t_m, count));
    }
    if t_o > 4 * count {
        return base(false, format!("目标 OCPU 总量（{} 核）超过单台免费上限（4 核）× {} 台：单台降配后仍不能超过免费上限。", t_o, count));
    }
    if t_m > 24 * count {
        return base(false, format!("目标内存总量（{}GB）超过单台免费上限（24GB）× {} 台：单台降配后仍不能超过免费上限。", t_m, count));
    }
    let n = count as usize;
    let new_o = if used_o > t_o {
        even_split(&ocpus, t_o, &vec![1; n], &vec![4; n])
    } else { ocpus.clone() };
    let mem_floors: Vec<i64> = new_o.iter().map(|x| (*x).max(1)).collect();
    let floor_sum: i64 = mem_floors.iter().sum();
    if t_m < floor_sum {
        return base(false, format!("目标内存总量（{}GB）不足：降配后 {} 台实例至少需要 {}GB 内存（每台内存 GB 数不能小于其 OCPU 数）。", t_m, count, floor_sum));
    }
    let new_m = if used_m > t_m {
        even_split(&mems, t_m, &mem_floors, &vec![24; n])
    } else {
        mems.iter().zip(&mem_floors).map(|(m, f)| (*m).max(*f)).collect()
    };
    let mut actions = Vec::new();
    for (i, d) in usable.iter().enumerate() {
        let to_o = new_o[i].min(ocpus[i]);
        let to_m = new_m[i].min(mems[i]);
        if to_o == ocpus[i] && to_m == mems[i] { continue; }
        actions.push(json!({
            "instance_id": get(d, "id").cloned().unwrap_or(Value::Null),
            "name": get(d, "name").cloned().unwrap_or(Value::Null),
            "from_ocpu": get(d, "ocpus").cloned().unwrap_or(Value::Null),
            "from_memory_gb": get(d, "memory_gb").cloned().unwrap_or(Value::Null),
            "to_ocpu": to_o, "to_memory_gb": to_m
        }));
    }
    plan_base(true,
              "方案已算出：只降配、不删除任何实例；运行中实例降配时会重启。".into(),
              t_o_v, t_m_v, count, used_o, used_m,
              Some(new_o.iter().sum()), Some(new_m.iter().sum()),
              Value::Array(actions))
}

fn format_report(result: &Value) -> String {
    let status = get(result, "status").and_then(|v| v.as_str()).unwrap_or("");
    let title = match status {
        "done" => "📉 A1 批量降配完成",
        "cancelled" => "⏹️ A1 批量降配已取消",
        _ => "⚠️ A1 批量降配未完成",
    };
    let list = |k: &str| -> Vec<Value> {
        get(result, k).and_then(|v| v.as_array()).cloned().unwrap_or_default()
    };
    let (done, failed, skipped) = (list("done"), list("failed"), list("skipped"));
    let total = get(result, "total").filter(|v| !v.is_null()).cloned()
        .unwrap_or_else(|| json!(done.len() + failed.len() + skipped.len()));
    let ok = get(result, "ok").filter(|v| !v.is_null()).cloned()
        .unwrap_or_else(|| json!(done.len()));
    let mut lines = vec![
        title.to_string(),
        format!("共 {} 台，成功 {} 台，失败 {} 台，跳过 {} 台。",
                py_str(&total), py_str(&ok), failed.len(), skipped.len()),
        "只降配，未删除任何实例；降配的运行中实例已重启。".into(),
    ];
    let name_of = |it: &Value| -> String {
        if it.is_object() {
            get(it, "name").map_or("None".into(), py_str)
        } else { py_str(it) }
    };
    for it in &done { lines.push(format!("✅ {}", name_of(it))); }
    for it in &failed {
        let err = get(it, "error").map_or("None".into(), py_str);
        lines.push(format!("❌ {}：{}", name_of(it), err));
    }
    for it in &skipped { lines.push(format!("⏭️ {}：已跳过", name_of(it))); }
    lines.join("\n")
}

fn dispatch(op: &str, input: &Value) -> Option<Value> {
    let g = |k: &str| get(input, k).cloned().unwrap_or(Value::Null);
    let ints = |v: &Value| -> Vec<i64> {
        v.as_array().map(|a| a.iter().map(|x| num(x) as i64).collect())
            .unwrap_or_default()
    };
    Some(match op {
        "fmt_num" => json!(fmt_num(&g("n"))),
        "audit_account" => audit_account(&g("usage")),
        "audit_summary" => audit_summary(&g("accounts")),
        "normalize_instances" => Value::Array(normalize_instances(&g("instances"))),
        "even_split" => json!(even_split(&ints(&g("values")),
                                         num(&g("target")) as i64,
                                         &ints(&g("floors")), &ints(&g("ceilings")))),
        "downscale_plan" => downscale_plan(&g("instances"), &g("target_ocpu"),
                                           &g("target_mem")),
        "format_downscale_report" => json!(format_report(&g("result"))),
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
    fn split_basic() {
        assert_eq!(even_split(&[4, 4], 4, &[1, 1], &[4, 4]), vec![2, 2]);
        assert_eq!(even_split(&[4, 1], 4, &[1, 1], &[4, 4]), vec![3, 1]);
    }
    #[test]
    fn plan_basic() {
        let inst = json!([{"id": "a", "display_name": "A", "ocpus": 4, "memory_gb": 24},
                          {"id": "b", "display_name": "B", "ocpus": 4, "memory_gb": 24}]);
        let p = downscale_plan(&inst, &json!(4), &json!(24));
        assert_eq!(p["feasible"], json!(true));
        assert_eq!(p["actions"].as_array().unwrap().len(), 2);
    }
    #[test]
    fn fmt_and_audit() {
        assert_eq!(fmt_num(&json!(4.0)), "4");
        assert_eq!(fmt_num(&json!(4.5)), "4.5");
        let a = audit_account(&json!({"ocpu_limit": 4, "ocpu_used": 6}));
        assert_eq!(a["over"], json!(true));
    }
    #[test]
    fn report_title() {
        assert!(format_report(&json!({"status": "done"})).starts_with("📉"));
        assert!(format_report(&json!({})).starts_with("⚠️"));
    }
}
