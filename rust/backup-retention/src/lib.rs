//! Pure-logic backup/snapshot retention & cleanup decisions.
//! Port of M_Bot boot_backup quota/eviction semantics (see SPEC.md).
//! No I/O, no deletion execution: caller acts on the decision.
pub mod json;
use json::Json;
use std::collections::BTreeMap;

pub const FREE_BACKUP_LIMIT: i64 = 5;

#[derive(Debug, Clone)]
pub struct Backup {
    pub id: Option<String>,
    pub name: Option<String>,
    pub state: Option<String>,
    pub time_created: Option<String>,
    pub btype: Option<String>,
    pub created_epoch: Option<f64>,
    pub idx: usize,
}
impl Backup {
    pub fn counted(&self) -> bool {
        !matches!(self.state.as_deref(), Some("TERMINATED") | Some("TERMINATING"))
    }
    fn sort_key(&self) -> &str {
        match self.time_created.as_deref() {
            Some(s) if !s.is_empty() => s,
            _ => "9999",
        }
    }
    fn to_json(&self) -> Json {
        let mut m = BTreeMap::new();
        m.insert("id".into(), opt_str(&self.id));
        m.insert("name".into(), opt_str(&self.name));
        m.insert("time_created".into(), opt_str(&self.time_created));
        Json::Obj(m)
    }
}
fn opt_str(v: &Option<String>) -> Json {
    v.clone().map(Json::Str).unwrap_or(Json::Null)
}
pub fn error_json(msg: &str) -> Json {
    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(1.0));
    m.insert("ok".into(), Json::Bool(false));
    m.insert("error".into(), Json::Str(msg.into()));
    Json::Obj(m)
}
fn get_str(o: &Json, keys: &[&str]) -> Result<Option<String>, String> {
    for k in keys {
        if let Some(v) = o.get(k) {
            return match v {
                Json::Null => Ok(None),
                Json::Str(s) => Ok(Some(s.clone())),
                _ => Err(format!("field {k} must be string or null")),
            };
        }
    }
    Ok(None)
}
fn get_int(o: &Json, key: &str) -> Result<Option<i64>, String> {
    match o.get(key) {
        None | Some(Json::Null) => Ok(None),
        Some(Json::Num(n)) if *n == n.trunc() && n.abs() < 9e15 => Ok(Some(*n as i64)),
        _ => Err(format!("field {key} must be integer")),
    }
}
fn get_num(o: &Json, key: &str) -> Result<Option<f64>, String> {
    match o.get(key) {
        None | Some(Json::Null) => Ok(None),
        Some(Json::Num(n)) => Ok(Some(*n)),
        _ => Err(format!("field {key} must be number")),
    }
}

pub fn run(input: &str) -> Result<String, String> {
    let root = json::parse(input).map_err(|e| e.to_string())?;
    if !matches!(root, Json::Obj(_)) {
        return Err("root must be object".into());
    }
    match root.get("schema_version") {
        Some(Json::Num(n)) if *n == 1.0 => {}
        _ => return Err("schema_version must be 1".into()),
    }
    let paid = match root.get("paid") {
        None | Some(Json::Null) => false,
        Some(Json::Bool(b)) => *b,
        _ => return Err("field paid must be bool".into()),
    };
    // validate_backup_type: (t or "").upper() in (FULL, INCREMENTAL)
    let raw_type = get_str(&root, &["backup_type"])?.unwrap_or_default();
    let backup_type = raw_type.to_uppercase();
    if backup_type != "FULL" && backup_type != "INCREMENTAL" {
        return Err(format!("备份类型只能是 FULL 或 INCREMENTAL，收到：{raw_type}"));
    }
    let limit = get_int(&root, "limit")?.unwrap_or(FREE_BACKUP_LIMIT);
    if limit < 0 {
        return Err("field limit must be >= 0".into());
    }
    let arr = match root.get("backups") {
        Some(Json::Arr(a)) => a.clone(),
        _ => return Err("field backups must be array".into()),
    };
    let mut backups = Vec::new();
    for (idx, item) in arr.iter().enumerate() {
        if !matches!(item, Json::Obj(_)) {
            return Err(format!("backups[{idx}] must be object"));
        }
        backups.push(Backup {
            id: get_str(item, &["id"])?,
            name: get_str(item, &["display-name", "name"])?,
            state: get_str(item, &["lifecycle-state", "state"])?,
            time_created: get_str(item, &["time-created", "time_created"])?,
            btype: get_str(item, &["type"])?,
            created_epoch: get_num(item, "created_epoch")?,
            idx,
        });
    }
    // retention (optional, default off)
    let (mut keep_latest, mut max_age, mut protect) = (None, None, Vec::<String>::new());
    if let Some(r) = root.get("retention") {
        if !matches!(r, Json::Obj(_) | Json::Null) {
            return Err("field retention must be object".into());
        }
        if matches!(r, Json::Obj(_)) {
            keep_latest = get_int(r, "keep_latest")?;
            if keep_latest.is_some_and(|k| k < 0) {
                return Err("field keep_latest must be >= 0".into());
            }
            max_age = get_num(r, "max_age_seconds")?;
            if max_age.is_some_and(|k| k < 0.0) {
                return Err("field max_age_seconds must be >= 0".into());
            }
            if let Some(p) = r.get("protect_ids") {
                match p {
                    Json::Arr(a) => {
                        for v in a {
                            match v {
                                Json::Str(s) => protect.push(s.clone()),
                                _ => return Err("protect_ids must be strings".into()),
                            }
                        }
                    }
                    Json::Null => {}
                    _ => return Err("protect_ids must be array".into()),
                }
            }
        }
    }
    let now_epoch = get_num(&root, "now_epoch")?;
    if max_age.is_some() && now_epoch.is_none() {
        return Err("now_epoch required with max_age_seconds".into());
    }

    let mut counted: Vec<&Backup> = backups.iter().filter(|b| b.counted()).collect();
    counted.sort_by(|a, b| a.sort_key().cmp(b.sort_key()).then(a.idx.cmp(&b.idx)));
    let count = counted.len() as i64;
    let full = !paid && count >= limit;
    let oldest = counted.first().copied();

    let (action, candidate, reason): (&str, Option<&Backup>, String) = if paid {
        ("create", None, "paid account: no free limit".into())
    } else if !full {
        ("create", None, format!("free quota {count}/{limit} not full"))
    } else if backup_type != "FULL" {
        ("refuse_incremental_full", None,
         format!("免费备份已满 {count}/{limit} 个，增量备份不能自动删最早备份（会断链），请先手动删除不用的备份再创建。"))
    } else if oldest.is_none() {
        ("refuse_no_oldest", None, "免费备份已满，但未找到可删除的最早备份，请手动清理。".into())
    } else {
        ("delete_oldest_then_create_with_retry", oldest,
         format!("free quota full {count}/{limit}: delete oldest, then create with retry"))
    };

    // retention cleanup candidates
    let mut cleanup = Vec::new();
    let mut blocked = Vec::new();
    if keep_latest.is_some() || max_age.is_some() {
        let n = counted.len();
        for (pos, b) in counted.iter().enumerate() {
            if pos + 1 == n {
                continue; // newest never candidate
            }
            let mut reasons = Vec::new();
            if let Some(k) = keep_latest {
                let keep = (k.max(1)) as usize;
                if pos < n.saturating_sub(keep) {
                    reasons.push("beyond_keep_latest");
                }
            }
            if let (Some(ma), Some(now), Some(created)) = (max_age, now_epoch, b.created_epoch) {
                if now - created > ma {
                    reasons.push("older_than_max_age");
                }
            }
            if reasons.is_empty() {
                continue;
            }
            if b.id.as_ref().is_some_and(|id| protect.contains(id)) {
                continue;
            }
            let chain_risk = counted[pos + 1..]
                .iter()
                .any(|x| x.btype.as_deref().is_some_and(|t| t.eq_ignore_ascii_case("INCREMENTAL")));
            let mut m = BTreeMap::new();
            m.insert("id".into(), opt_str(&b.id));
            m.insert("name".into(), opt_str(&b.name));
            m.insert("time_created".into(), opt_str(&b.time_created));
            m.insert("reasons".into(),
                     Json::Arr(reasons.iter().map(|r| Json::Str(r.to_string())).collect()));
            m.insert("chain_risk".into(), Json::Bool(chain_risk));
            if chain_risk { blocked.push(Json::Obj(m)); } else { cleanup.push(Json::Obj(m)); }
        }
    }

    let mut m = BTreeMap::new();
    m.insert("schema_version".into(), Json::Num(1.0));
    m.insert("ok".into(), Json::Bool(true));
    m.insert("count".into(), Json::Num(count as f64));
    m.insert("limit".into(), if paid { Json::Null } else { Json::Num(limit as f64) });
    m.insert("full".into(), Json::Bool(full));
    m.insert("oldest".into(), oldest.map(|b| b.to_json()).unwrap_or(Json::Null));
    m.insert("action".into(), Json::Str(action.into()));
    m.insert("delete_candidate".into(), candidate.map(|b| b.to_json()).unwrap_or(Json::Null));
    m.insert("cleanup_candidates".into(), Json::Arr(cleanup));
    m.insert("blocked_candidates".into(), Json::Arr(blocked));
    m.insert("reason".into(), Json::Str(reason));
    Ok(json::to_string(&Json::Obj(m)))
}
