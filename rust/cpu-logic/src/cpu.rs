//! Pure CPU-policy logic mirrored from the public v3.9 spec package
//! (tgbot/cpu_policy.py + tgbot/cpu_model.py). No execution, no
//! deployment, no network/system calls: JSON in, JSON out.
//!
//! Ops: validate_cpu_config / cpu_strategy_decide / rank_candidates /
//! quota_check. The first two map directly onto load/save policy,
//! cpu_filter_applies, cpu_matches and parse_cpu_model semantics;
//! rank_candidates/quota_check semantics are defined in
//! python/cpu_reference.py (the differential oracle) and README.md.

use crate::json::{obj, Json};

const DEFAULT_ALLOWED: [&str; 1] = ["7J13"];
const UNKNOWN_MODEL_MAX_LEN: usize = 40;

fn default_models() -> Vec<String> {
    DEFAULT_ALLOWED.iter().map(|s| s.to_string()).collect()
}

fn str_arr(items: &[String]) -> Json {
    Json::Arr(items.iter().map(|s| Json::Str(s.clone())).collect())
}

fn normalize_models(raw: Option<&Json>) -> Vec<String> {
    match raw {
        Some(Json::Arr(items)) => items
            .iter()
            .map(|m| m.py_str().trim().to_string())
            .filter(|s| !s.is_empty())
            .collect(),
        _ => Vec::new(),
    }
}

fn effective_allowed(raw: Option<&Json>) -> (Vec<String>, bool) {
    let normalized = normalize_models(raw);
    if normalized.is_empty() {
        (default_models(), true)
    } else {
        (normalized, false)
    }
}

/// Mirror of parse_cpu_model: first "key: value" line with a value,
/// strip (R), collapse whitespace, short forms, 40-char truncation.
pub fn parse_cpu_model(text: &str) -> Option<String> {
    if text.is_empty() {
        return None;
    }
    let mut value: Option<String> = None;
    for line in text.lines() {
        if let Some((_, rest)) = line.split_once(':') {
            let rest = rest.trim();
            if !rest.is_empty() {
                value = Some(rest.to_string());
                break;
            }
        }
    }
    let value = value?;
    let collapsed = value
        .replace("(R)", "")
        .replace("(r)", "")
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");
    if collapsed.is_empty() {
        return None;
    }
    let tokens: Vec<&str> = collapsed.split(' ').collect();
    if tokens.len() >= 3 && tokens[0] == "AMD" && tokens[1] == "EPYC" {
        return Some(tokens[..3].join(" "));
    }
    if tokens.len() >= 2 && tokens[0] == "Ampere" {
        return Some(tokens[..2].join(" "));
    }
    if tokens.len() >= 4 && tokens[0] == "Intel" {
        return Some(tokens[..4].join(" "));
    }
    if collapsed == "Neoverse-N1" {
        return Some("Ampere Altra".to_string());
    }
    Some(collapsed.chars().take(UNKNOWN_MODEL_MAX_LEN).collect())
}

fn cpu_filter_applies(shape: Option<&Json>) -> bool {
    match shape {
        Some(Json::Str(s)) => s.starts_with("VM.Standard.E2."),
        _ => false,
    }
}

fn error_obj(path: &str, code: &str) -> Json {
    obj(vec![
        ("path", Json::Str(path.to_string())),
        ("code", Json::Str(code.to_string())),
    ])
}

pub fn validate_cpu_config(req: &Json) -> Json {
    let config = req.get("config");
    let mut errors: Vec<Json> = Vec::new();
    let mut normalized: Vec<String> = Vec::new();
    match config {
        Some(Json::Obj(_)) => {
            let raw = config.and_then(|c| c.get("allowed_cpu_models"));
            match raw {
                Some(Json::Arr(_)) => {
                    normalized = normalize_models(raw);
                    if normalized.is_empty() {
                        errors.push(error_obj(
                            "config.allowed_cpu_models",
                            "allowed_cpu_models_empty",
                        ));
                    }
                }
                _ => errors.push(error_obj(
                    "config.allowed_cpu_models",
                    "allowed_cpu_models_not_list",
                )),
            }
        }
        _ => errors.push(error_obj("config", "config_not_object")),
    }
    let valid = errors.is_empty();
    let effective = if valid {
        normalized.clone()
    } else {
        default_models()
    };
    obj(vec![
        ("valid", Json::Bool(valid)),
        ("errors", Json::Arr(errors)),
        ("normalized_models", str_arr(&normalized)),
        ("effective_models", str_arr(&effective)),
        ("used_default", Json::Bool(!valid)),
        ("default_models", str_arr(&default_models())),
    ])
}

struct Decision {
    decision: &'static str,
    keep: bool,
    reason: &'static str,
    shape: Option<String>,
    model: Option<String>,
    filter_applies: bool,
    matched: bool,
    matched_allowed: Option<String>,
    allowed: Vec<String>,
    used_default: bool,
}

fn decide(
    shape: Option<&Json>,
    model: Option<&Json>,
    cpu_text: Option<&Json>,
    allowed_raw: Option<&Json>,
) -> Decision {
    let (allowed, used_default) = effective_allowed(allowed_raw);
    let mut parsed: Option<String> = match cpu_text {
        Some(Json::Str(s)) if !s.is_empty() => parse_cpu_model(s),
        _ => None,
    };
    if parsed.is_none() {
        if let Some(Json::Str(s)) = model {
            if !s.is_empty() {
                parsed = Some(s.clone());
            }
        }
    }
    let applies = cpu_filter_applies(shape);
    let matched_allowed = parsed.as_ref().and_then(|m| {
        allowed
            .iter()
            .find(|a| m.contains(a.as_str()))
            .cloned()
    });
    let matched = matched_allowed.is_some();
    let (decision, keep, reason) = if !applies {
        ("skip_filter", true, "shape_not_e2")
    } else if parsed.is_none() {
        ("unknown_keep", true, "model_unknown")
    } else if matched {
        ("keep", true, "model_allowed")
    } else {
        ("release", false, "model_not_allowed")
    };
    Decision {
        decision,
        keep,
        reason,
        shape: match shape {
            Some(Json::Str(s)) => Some(s.clone()),
            _ => None,
        },
        model: parsed,
        filter_applies: applies,
        matched,
        matched_allowed,
        allowed,
        used_default,
    }
}

fn opt_str(v: &Option<String>) -> Json {
    match v {
        Some(s) => Json::Str(s.clone()),
        None => Json::Null,
    }
}

pub fn cpu_strategy_decide(req: &Json) -> Json {
    let d = decide(
        req.get("shape"),
        req.get("model"),
        req.get("cpu_text"),
        req.get("allowed_cpu_models"),
    );
    obj(vec![
        ("decision", Json::Str(d.decision.to_string())),
        ("keep", Json::Bool(d.keep)),
        ("reason", Json::Str(d.reason.to_string())),
        ("shape", opt_str(&d.shape)),
        ("model", opt_str(&d.model)),
        ("filter_applies", Json::Bool(d.filter_applies)),
        ("matched", Json::Bool(d.matched)),
        ("matched_allowed", opt_str(&d.matched_allowed)),
        ("allowed_cpu_models", str_arr(&d.allowed)),
        ("used_default", Json::Bool(d.used_default)),
    ])
}

fn category(decision: &str) -> i64 {
    match decision {
        "keep" => 0,
        "skip_filter" => 1,
        "unknown_keep" => 2,
        _ => 3,
    }
}

pub fn rank_candidates(req: &Json) -> Json {
    let (allowed, used_default) = effective_allowed(req.get("allowed_cpu_models"));
    let candidates: Vec<Json> = match req.get("candidates") {
        Some(Json::Arr(items)) => items.clone(),
        _ => Vec::new(),
    };
    let total = candidates.len() as i64;
    let (mut n_keep, mut n_skip, mut n_unknown, mut n_release) = (0i64, 0i64, 0i64, 0i64);
    // (category, matched_index, original_index, row-without-rank)
    type RankRow = (i64, i64, i64, Vec<(String, Json)>);
    let mut rows: Vec<RankRow> = Vec::new();
    for (index, cand) in candidates.iter().enumerate() {
        let empty = Json::Obj(Vec::new());
        let cand = if matches!(cand, Json::Obj(_)) {
            cand
        } else {
            &empty
        };
        let d = decide(
            cand.get("shape"),
            cand.get("model"),
            cand.get("cpu_text"),
            req.get("allowed_cpu_models"),
        );
        match d.decision {
            "keep" => n_keep += 1,
            "skip_filter" => n_skip += 1,
            "unknown_keep" => n_unknown += 1,
            _ => n_release += 1,
        }
        let cat = category(d.decision);
        let matched_index = d
            .matched_allowed
            .as_ref()
            .and_then(|m| allowed.iter().position(|a| a == m))
            .map(|i| i as i64)
            .unwrap_or(999);
        let row = vec![
            (
                "id".to_string(),
                cand.get("id").cloned().unwrap_or(Json::Null),
            ),
            ("index".to_string(), Json::Int(index as i64)),
            ("shape".to_string(), opt_str(&d.shape)),
            ("model".to_string(), opt_str(&d.model)),
            (
                "decision".to_string(),
                Json::Str(d.decision.to_string()),
            ),
            ("keep".to_string(), Json::Bool(d.keep)),
            ("matched".to_string(), Json::Bool(d.matched)),
            ("matched_allowed".to_string(), opt_str(&d.matched_allowed)),
            (
                "filter_applies".to_string(),
                Json::Bool(d.filter_applies),
            ),
            ("category".to_string(), Json::Int(cat)),
        ];
        rows.push((cat, matched_index, index as i64, row));
    }
    rows.sort_by_key(|r| (r.0, r.1, r.2));
    let ranked: Vec<Json> = rows
        .into_iter()
        .enumerate()
        .map(|(i, (_, _, _, row))| {
            let mut pairs = vec![("rank".to_string(), Json::Int(i as i64 + 1))];
            pairs.extend(row);
            Json::Obj(pairs)
        })
        .collect();
    obj(vec![
        ("allowed_cpu_models", str_arr(&allowed)),
        ("used_default", Json::Bool(used_default)),
        ("ranked", Json::Arr(ranked)),
        (
            "counts",
            obj(vec![
                ("keep", Json::Int(n_keep)),
                ("skip_filter", Json::Int(n_skip)),
                ("unknown_keep", Json::Int(n_unknown)),
                ("release", Json::Int(n_release)),
                ("total", Json::Int(total)),
            ]),
        ),
    ])
}

fn as_number(v: Option<&Json>) -> Option<Json> {
    match v {
        Some(Json::Int(i)) => Some(Json::Int(*i)),
        Some(Json::Float(f)) => Some(Json::Float(*f)),
        _ => None,
    }
}

fn num_f64(v: &Json) -> f64 {
    match v {
        Json::Int(i) => *i as f64,
        Json::Float(f) => *f,
        _ => 0.0,
    }
}

/// Python arithmetic: int op int stays int, any float makes float.
fn num_sub(a: &Json, b: &Json) -> Json {
    match (a, b) {
        (Json::Int(x), Json::Int(y)) => Json::Int(x - y),
        _ => Json::Float(num_f64(a) - num_f64(b)),
    }
}

fn num_add(a: &Json, b: &Json) -> Json {
    match (a, b) {
        (Json::Int(x), Json::Int(y)) => Json::Int(x + y),
        _ => Json::Float(num_f64(a) + num_f64(b)),
    }
}

pub fn quota_check(req: &Json) -> Json {
    let used_raw = req.get("used").cloned().unwrap_or(Json::Int(0));
    let requested_raw = req.get("requested").cloned().unwrap_or(Json::Int(1));
    let limit_raw = req.get("limit").cloned().unwrap_or(Json::Null);
    let mut errors: Vec<Json> = Vec::new();
    for (name, value) in [("used", &used_raw), ("requested", &requested_raw)] {
        match as_number(Some(value)) {
            None => errors.push(error_obj(name, "not_a_number")),
            Some(n) if num_f64(&n) < 0.0 => errors.push(error_obj(name, "negative")),
            _ => {}
        }
    }
    let unlimited = matches!(limit_raw, Json::Null);
    if !unlimited {
        match as_number(Some(&limit_raw)) {
            None => errors.push(error_obj("limit", "not_a_number")),
            Some(n) if num_f64(&n) < 0.0 => {
                errors.push(error_obj("limit", "negative"));
            }
            _ => {}
        }
    }
    let valid = errors.is_empty();
    let used = as_number(Some(&used_raw));
    let requested = as_number(Some(&requested_raw));
    let limit = as_number(Some(&limit_raw));
    let (allowed, remaining_before, remaining_after, over_by) =
        if valid && !unlimited {
            let (u, r, l) = (
                used.clone().unwrap(),
                requested.clone().unwrap(),
                limit.clone().unwrap(),
            );
            let total = num_add(&u, &r);
            let over = num_sub(&total, &l);
            // Python max(0, over): int 0 when over <= 0.
            let over_by = if num_f64(&over) <= 0.0 {
                Json::Int(0)
            } else {
                over
            };
            (
                num_f64(&total) <= num_f64(&l),
                num_sub(&l, &u),
                num_sub(&num_sub(&l, &u), &r),
                over_by,
            )
        } else if valid {
            (true, Json::Null, Json::Null, Json::Int(0))
        } else {
            (false, Json::Null, Json::Null, Json::Null)
        };
    obj(vec![
        ("valid", Json::Bool(valid)),
        ("errors", Json::Arr(errors)),
        ("allowed", Json::Bool(allowed)),
        ("unlimited", Json::Bool(unlimited)),
        ("used", used.unwrap_or(Json::Null)),
        ("limit", limit.unwrap_or(Json::Null)),
        ("requested", requested.unwrap_or(Json::Null)),
        ("remaining_before", remaining_before),
        ("remaining_after", remaining_after),
        ("over_by", over_by),
    ])
}
