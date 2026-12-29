//! Pure quota admission: no I/O, no execution. Caller enforces decision.
#[derive(Debug,PartialEq,Eq)]
pub struct Decision{pub action:&'static str,pub reason:String,pub max_permille:i64,pub headroom:(i64,i64,i64)}
#[allow(clippy::too_many_arguments)]
pub fn decide(uo:i64,ro:i64,lo:i64,um:i64,rm:i64,lm:i64,uv:i64,rv:i64,lv:i64)->Decision{
 let heads=(lo.saturating_sub(uo).saturating_sub(ro),lm.saturating_sub(um).saturating_sub(rm),lv.saturating_sub(uv).saturating_sub(rv));
 if [uo,ro,lo,um,rm,lm,uv,rv,lv].iter().any(|v|*v<0)||lo<=0||lm<=0||lv<=0{
   return Decision{action:"deny",reason:"invalid_input".into(),max_permille:0,headroom:heads};}
 if ro==0&&rm==0&&rv==0{
   return Decision{action:"deny",reason:"empty_request".into(),max_permille:0,headroom:(lo.saturating_sub(uo),lm.saturating_sub(um),lv.saturating_sub(uv))};}
 let after=[(uo as i128+ro as i128,lo as i128,"ocpu"),(um as i128+rm as i128,lm as i128,"memory"),(uv as i128+rv as i128,lv as i128,"volume")];
 let permille=after.iter().map(|(a,l,_)|a*1000/l).max().unwrap_or(0).min(i64::MAX as i128) as i64;
 for (a,l,name) in after{ if a>l{return Decision{action:"deny",reason:format!("quota_exceeded_{name}"),max_permille:permille,headroom:heads};}}
 if permille>=900{return Decision{action:"warn_allow",reason:"near_limit".into(),max_permille:permille,headroom:heads};}
 if permille>=750{return Decision{action:"warn_allow",reason:"approaching_limit".into(),max_permille:permille,headroom:heads};}
 Decision{action:"allow",reason:"within_quota".into(),max_permille:permille,headroom:heads}
}
#[cfg(test)]mod tests{use super::*;
 #[test]fn allow(){assert_eq!(decide(0,1000,4000,0,6144,24576,0,50,200).action,"allow");}
 #[test]fn deny_ocpu(){assert_eq!(decide(3000,2000,4000,0,1,24576,0,1,200).reason,"quota_exceeded_ocpu");}
 #[test]fn warn(){assert_eq!(decide(3000,700,4000,0,1,24576,0,1,200).reason,"near_limit");}
 #[test]fn invalid(){assert_eq!(decide(-1,1,4,0,1,10,0,1,10).reason,"invalid_input");}
}

// ---------- schema v1 wire format (stdin JSON envelope) ----------
// Request:  {"schema_version":1,"op":"<op>","input":{...}}
// Success:  {"schema_version":1,"op":"<op>","ok":true,"result":{...}}
// Error:    {"schema_version":1,"ok":false,"error":"bad_input: ..."}
// Unknown top-level/input keys and wrong types are rejected (fail-closed);
// decision variants (action/command/url/calls/logs/...) never pass through
// because result keys are built here from an allowlist only.
pub mod json;
use json::Json;
use std::collections::BTreeMap;

pub fn error_json(message: &str) -> Json {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(1.0));
    m.insert("ok".into(), Json::Bool(false));
    m.insert("error".into(), Json::Str(message.to_string()));
    Json::Obj(m)
}
fn ok_json(op: &str, result: Json) -> String {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(1.0));
    m.insert("op".into(), Json::Str(op.to_string()));
    m.insert("ok".into(), Json::Bool(true));
    m.insert("result".into(), result);
    json::to_string(&Json::Obj(m))
}
fn obj(pairs: Vec<(&str, Json)>) -> Json {
    Json::Obj(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect())
}
fn envelope<'a>(root: &'a Json, ops: &[&str]) -> Result<(&'a str, &'a Json), String> {
    let Json::Obj(map) = root else { return Err("bad_input: root must be object".into()) };
    for k in map.keys() {
        if !matches!(k.as_str(), "schema_version" | "op" | "input") {
            return Err(format!("bad_input: unknown field '{k}'"));
        }
    }
    match root.get("schema_version") {
        Some(Json::Num(n)) if *n == 1.0 => {}
        _ => return Err("bad_input: schema_version must be 1".into()),
    }
    let op = root.get("op").and_then(Json::as_str)
        .ok_or("bad_input: op must be a string")?;
    if !ops.contains(&op) {
        return Err(format!("bad_input: unknown op '{op}'"));
    }
    let input = root.get("input").ok_or("bad_input: missing input")?;
    if !matches!(input, Json::Obj(_)) {
        return Err("bad_input: input must be object".into());
    }
    Ok((op, input))
}
fn check_keys(input: &Json, allowed: &[&str]) -> Result<(), String> {
    if let Json::Obj(map) = input {
        for k in map.keys() {
            if !allowed.contains(&k.as_str()) {
                return Err(format!("bad_input: unknown input field '{k}'"));
            }
        }
    }
    Ok(())
}
#[allow(dead_code)]
fn req_str<'a>(o: &'a Json, k: &str) -> Result<&'a str, String> {
    o.get(k).and_then(Json::as_str)
        .ok_or_else(|| format!("bad_input: field '{k}' must be a string"))
}
#[allow(dead_code)]
fn req_bool(o: &Json, k: &str) -> Result<bool, String> {
    o.get(k).and_then(Json::as_bool)
        .ok_or_else(|| format!("bad_input: field '{k}' must be a boolean"))
}
#[allow(dead_code)]
fn req_int(o: &Json, k: &str) -> Result<i64, String> {
    match o.get(k) {
        Some(Json::Num(n)) if n.is_finite() && n.fract() == 0.0
            && *n >= i64::MIN as f64 && *n <= i64::MAX as f64 => Ok(*n as i64),
        _ => Err(format!("bad_input: field '{k}' must be an integer")),
    }
}

pub fn run(input_text: &str) -> Result<String, String> {
    let root = json::parse(input_text).map_err(|e| format!("bad_input: {e}"))?;
    let (op, input) = envelope(&root, &["decide"])?;
    let keys = ["used_ocpu","req_ocpu","limit_ocpu","used_memory","req_memory",
                "limit_memory","used_volume","req_volume","limit_volume"];
    check_keys(input, &keys)?;
    let mut v = [0i64; 9];
    for (i, k) in keys.iter().enumerate() { v[i] = req_int(input, k)?; }
    let d = decide(v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8]);
    Ok(ok_json(op, obj(vec![
        ("ok", Json::Bool(true)),
        ("action", Json::Str(d.action.into())),
        ("reason", Json::Str(d.reason)),
        ("max_permille", Json::Num(d.max_permille as f64)),
        ("headroom", Json::Arr(vec![
            Json::Num(d.headroom.0 as f64),
            Json::Num(d.headroom.1 as f64),
            Json::Num(d.headroom.2 as f64)])),
    ])))
}
