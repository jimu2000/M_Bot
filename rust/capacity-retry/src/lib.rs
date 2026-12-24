//! Pure-logic port of the decision parts of M_Bot `oci/grabber.py`
//! (capacity retry / 429 backoff / quota-transient / loop caps) and
//! `oci/quota.py` (free-tier spec selection: `can_launch`,
//! `can_launch_batch`, `check_a1_single_instance_cap`, shape-config
//! inclusion, quota-check list). No I/O, no OCI execution: the caller
//! (Python) gathers inputs (attempt outcome, usage counters, quota
//! verification result, a jitter sample) and acts on the decision.
//! On parse/schema error the binary exits non-zero with an explicit
//! error object so Python falls back to its own logic.
//!
//! Behaviour mirrored from the Python sources:
//! - capacity wait: interval +/- jitter, default 25 +/- 5s; a custom
//!   range applies only when BOTH min_delay and max_delay are truthy
//!   (non-null, non-zero), then interval=(min+max)/2,
//!   jitter=(max-min)/2, and min>max is an error (ValueError).
//!   The random draw is injected as `jitter_fraction` in [-1, 1]
//!   (Python: `interval + random.uniform(-jitter, jitter)`).
//! - 429 rate limit: wait current backoff, next = min(backoff*2, 600),
//!   starting at 60; quota_transient resets to 0. Capacity/launched
//!   outcomes reset backoff to 60 and quota_transient to 0.
//! - quota exceeded: retry (capacity wait, backoff unchanged) only
//!   when verification shows room AND quota_transient < 3, counting
//!   up; otherwise stop.
//! - loop caps checked before an attempt, in Python order: cancelled,
//!   then total-time deadline, then max attempts. Both caps are
//!   unlimited by default (public grabber.py RUN_MAX_* = 0); absent,
//!   `null`, 0 or negative means "no cap" (Python None/0/inf),
//!   a positive value opts into a cap.
//! - spec selection (quota.py): E2.1.Micro limit 2 instances,
//!   A1.Flex 4 OCPU / 24GB, boot volume 200GB total, 47GB default
//!   per instance. Single mode checks boot remaining >= 47; batch
//!   mode count=max(1,int(count or 1)), boot need = (boot or 47)*count.
//!   Shape names accept the `VM.Standard.` prefix or not
//!   (`str.replace`, all occurrences).
//! - shape-config is included iff shape ends with `.Flex` AND both
//!   ocpus and memory_gb are non-null (grabber `_build_launch_args`).
//! - quota-check list (grabber `_quota_checks`): only the two exact
//!   full shape names are verifiable; need falls back to 1 when the
//!   attribute is falsy (`getattr(...) or 1`), storage need is
//!   `boot_volume_size_gbs or 47`. Unknown shape -> empty list.

pub mod json;

use json::Json;
use std::collections::BTreeMap;

pub const SCHEMA_VERSION: f64 = 1.0;
pub const CREATE_INTERVAL: f64 = 25.0;
pub const CREATE_JITTER: f64 = 5.0;
pub const BACKOFF_INITIAL: f64 = 60.0;
pub const BACKOFF_MAX: f64 = 600.0;
pub const QUOTA_TRANSIENT_MAX: u64 = 3;
/// Public grabber.py defaults: 0 = unlimited.
pub const RUN_MAX_TOTAL_SECONDS: f64 = 0.0;
pub const RUN_MAX_ATTEMPTS: f64 = 0.0;
pub const A1_MAX_OCPU: f64 = 4.0;
pub const A1_MAX_MEMORY_GB: f64 = 24.0;
pub const E2_MAX_INSTANCES: f64 = 2.0;
pub const BOOT_VOLUME_MAX_GB: f64 = 200.0;
pub const BOOT_VOLUME_DEFAULT_GB: f64 = 47.0;

#[derive(Debug, Clone, PartialEq)]
pub enum Outcome {
    Precheck,
    Capacity,
    RateLimited,
    QuotaExceeded,
    Launched,
    OtherError,
}

#[derive(Debug, Clone)]
pub struct Input {
    pub outcome: Outcome,
    pub cancelled: bool,
    pub attempts: f64,
    /// None = no cap; absent/null/0/negative all map to None.
    pub max_attempts: Option<f64>,
    pub elapsed_seconds: f64,
    pub max_total_seconds: Option<f64>,
    pub backoff_seconds: f64,
    pub quota_transient: u64,
    pub quota_verify_ok: bool,
    pub min_delay: Option<f64>,
    pub max_delay: Option<f64>,
    pub jitter_fraction: f64,
    // spec selection
    pub shape: String,
    pub spec_mode_batch: bool,
    pub count: Option<f64>,
    pub ocpus: Option<f64>,
    pub memory_gb: Option<f64>,
    pub boot_volume_size_gbs: Option<f64>,
    pub e2_count: f64,
    pub a1_ocpu_used: f64,
    pub a1_memory_used_gb: f64,
    pub boot_used_gb: f64,
}

#[derive(Debug, Clone)]
pub struct QuotaCheck {
    pub kind: &'static str,
    pub service: &'static str,
    pub limit_name: &'static str,
    pub need: f64,
    pub unit: &'static str,
}

#[derive(Debug, Clone)]
pub struct SpecDecision {
    pub can_launch: bool,
    pub reason_code: &'static str,
    pub reason: String,
    pub normalized_shape: String,
    pub count: f64,
    pub boot_need_gb: f64,
    pub include_shape_config: bool,
    pub a1_single_cap_exceeded: bool,
    pub quota_checks: Vec<QuotaCheck>,
}

#[derive(Debug, Clone)]
pub struct Decision {
    pub action: &'static str,
    pub wait_seconds: f64,
    pub interval_seconds: f64,
    pub jitter_seconds: f64,
    pub next_attempts: f64,
    pub next_backoff_seconds: f64,
    pub next_quota_transient: u64,
    pub reason: String,
    pub spec: SpecDecision,
}

/// Python `_fmt`: integral floats print without ".0".
fn fmt(n: f64) -> String {
    if n.is_finite() && n.fract() == 0.0 {
        format!("{}", n as i64)
    } else {
        format!("{n}")
    }
}

/// Grabber interval/jitter derivation. Err mirrors the ValueError.
pub fn interval_jitter(
    min_delay: Option<f64>,
    max_delay: Option<f64>,
) -> Result<(f64, f64), String> {
    // Python: `if min_delay and max_delay:` (truthy = non-None, non-zero)
    let truthy = |v: Option<f64>| v.map(|x| x != 0.0).unwrap_or(false);
    if truthy(min_delay) && truthy(max_delay) {
        let (lo, hi) = (min_delay.unwrap(), max_delay.unwrap());
        if lo > hi {
            return Err(format!(
                "min_delay（{}）不能大于 max_delay（{}）",
                fmt(lo),
                fmt(hi)
            ));
        }
        Ok(((lo + hi) / 2.0, (hi - lo) / 2.0))
    } else {
        Ok((CREATE_INTERVAL, CREATE_JITTER))
    }
}

fn normalize_shape(shape: &str) -> String {
    // Python str.replace replaces all occurrences.
    shape.replace("VM.Standard.", "")
}

pub fn decide_spec(input: &Input) -> SpecDecision {
    let short = normalize_shape(&input.shape);
    let boot_remaining = BOOT_VOLUME_MAX_GB - input.boot_used_gb;
    let ocpus = input.ocpus.unwrap_or(0.0);
    let memory_gb = input.memory_gb.unwrap_or(0.0);
    // Batch: count = max(1, int(count or 1)); single: count is 1.
    let count = if input.spec_mode_batch {
        let c = match input.count {
            Some(v) if v != 0.0 => v.trunc(),
            _ => 1.0,
        };
        if c < 1.0 { 1.0 } else { c }
    } else {
        1.0
    };
    let boot_each = match input.boot_volume_size_gbs {
        Some(v) if v != 0.0 => v,
        _ => BOOT_VOLUME_DEFAULT_GB,
    };
    let boot_need = if input.spec_mode_batch {
        boot_each * count
    } else {
        BOOT_VOLUME_DEFAULT_GB
    };

    let (can_launch, reason_code, reason): (bool, &'static str, String) =
        if short == "E2.1.Micro" {
            let remaining = E2_MAX_INSTANCES - input.e2_count;
            if remaining < count {
                if input.spec_mode_batch {
                    (
                        false,
                        "e2_insufficient",
                        format!(
                            "E2 余量不足（剩 {} 台，需要 {} 台）",
                            fmt(remaining),
                            fmt(count)
                        ),
                    )
                } else {
                    (
                        false,
                        "e2_full",
                        format!(
                            "E2 已满（{}/{}）",
                            fmt(input.e2_count),
                            fmt(E2_MAX_INSTANCES)
                        ),
                    )
                }
            } else if boot_remaining < boot_need {
                if input.spec_mode_batch {
                    (
                        false,
                        "boot_insufficient",
                        format!(
                            "启动盘余量不足（剩 {}GB，{} 台需要 {}GB）",
                            fmt(boot_remaining),
                            fmt(count),
                            fmt(boot_need)
                        ),
                    )
                } else {
                    (
                        false,
                        "boot_insufficient",
                        format!(
                            "启动盘余量不足（剩 {}GB，需要 {}GB）",
                            fmt(boot_remaining),
                            fmt(BOOT_VOLUME_DEFAULT_GB)
                        ),
                    )
                }
            } else {
                (true, "ok", "可以创建".to_string())
            }
        } else if short == "A1.Flex" {
            let ocpu_remaining = A1_MAX_OCPU - input.a1_ocpu_used;
            let memory_remaining = A1_MAX_MEMORY_GB - input.a1_memory_used_gb;
            if ocpu_remaining < ocpus * count {
                if input.spec_mode_batch {
                    (
                        false,
                        "a1_ocpu_insufficient",
                        format!(
                            "A1 OCPU 不足（已用 {}/{} 核，{} 台需要 {} 核）",
                            fmt(input.a1_ocpu_used),
                            fmt(A1_MAX_OCPU),
                            fmt(count),
                            fmt(ocpus * count)
                        ),
                    )
                } else {
                    (
                        false,
                        "a1_ocpu_insufficient",
                        format!(
                            "A1 OCPU 不足（已用 {}/{} 核，需要 {} 核）",
                            fmt(input.a1_ocpu_used),
                            fmt(A1_MAX_OCPU),
                            fmt(ocpus)
                        ),
                    )
                }
            } else if memory_remaining < memory_gb * count {
                if input.spec_mode_batch {
                    (
                        false,
                        "a1_memory_insufficient",
                        format!(
                            "A1 内存不足（已用 {}/{}GB，{} 台需要 {}GB）",
                            fmt(input.a1_memory_used_gb),
                            fmt(A1_MAX_MEMORY_GB),
                            fmt(count),
                            fmt(memory_gb * count)
                        ),
                    )
                } else {
                    (
                        false,
                        "a1_memory_insufficient",
                        format!(
                            "A1 内存不足（已用 {}/{}GB，需要 {}GB）",
                            fmt(input.a1_memory_used_gb),
                            fmt(A1_MAX_MEMORY_GB),
                            fmt(memory_gb)
                        ),
                    )
                }
            } else if boot_remaining < boot_need {
                if input.spec_mode_batch {
                    (
                        false,
                        "boot_insufficient",
                        format!(
                            "启动盘余量不足（剩 {}GB，{} 台需要 {}GB）",
                            fmt(boot_remaining),
                            fmt(count),
                            fmt(boot_need)
                        ),
                    )
                } else {
                    (
                        false,
                        "boot_insufficient",
                        format!(
                            "启动盘余量不足（剩 {}GB，需要 {}GB）",
                            fmt(boot_remaining),
                            fmt(BOOT_VOLUME_DEFAULT_GB)
                        ),
                    )
                }
            } else {
                (true, "ok", "可以创建".to_string())
            }
        } else {
            (
                false,
                "unsupported_shape",
                format!(
                    "不支持的规格：{}（仅支持 E2.1.Micro 与 A1.Flex）",
                    input.shape
                ),
            )
        };

    let include_shape_config = input.shape.ends_with(".Flex")
        && input.ocpus.is_some()
        && input.memory_gb.is_some();
    let a1_single_cap_exceeded = input.ocpus.map(|v| v > A1_MAX_OCPU).unwrap_or(false)
        || input
            .memory_gb
            .map(|v| v > A1_MAX_MEMORY_GB)
            .unwrap_or(false);

    // Grabber._quota_checks: exact full shape names only.
    let falsy_or_1 = |v: Option<f64>| match v {
        Some(x) if x != 0.0 => x,
        _ => 1.0,
    };
    let mut quota_checks = Vec::new();
    match input.shape.as_str() {
        "VM.Standard.E2.1.Micro" => quota_checks.push(QuotaCheck {
            kind: "limits",
            service: "compute",
            limit_name: "standard-e2-micro-core-count",
            need: 1.0,
            unit: "核",
        }),
        "VM.Standard.A1.Flex" => {
            quota_checks.push(QuotaCheck {
                kind: "limits",
                service: "compute",
                limit_name: "standard-a1-core-count",
                need: falsy_or_1(input.ocpus),
                unit: "核",
            });
            quota_checks.push(QuotaCheck {
                kind: "limits",
                service: "compute",
                limit_name: "standard-a1-memory-count",
                need: falsy_or_1(input.memory_gb),
                unit: "GB",
            });
        }
        _ => {}
    }
    if !quota_checks.is_empty() {
        quota_checks.push(QuotaCheck {
            kind: "storage",
            service: "block-storage",
            limit_name: "boot-volume-gb",
            need: boot_each,
            unit: "GB",
        });
    }

    SpecDecision {
        can_launch,
        reason_code,
        reason,
        normalized_shape: short,
        count,
        boot_need_gb: boot_need,
        include_shape_config,
        a1_single_cap_exceeded,
        quota_checks,
    }
}

pub fn decide(input: &Input) -> Result<Decision, String> {
    let (interval, jitter) = interval_jitter(input.min_delay, input.max_delay)?;
    let capacity_wait = interval + input.jitter_fraction * jitter;
    let spec = decide_spec(input);
    let base = |action, wait, next_attempts, next_backoff, next_transient, reason: String| {
        Decision {
            action,
            wait_seconds: wait,
            interval_seconds: interval,
            jitter_seconds: jitter,
            next_attempts,
            next_backoff_seconds: next_backoff,
            next_quota_transient: next_transient,
            reason,
            spec: spec.clone(),
        }
    };
    Ok(match input.outcome {
        Outcome::Precheck => {
            // Python loop head order: cancelled, deadline, max attempts.
            if input.cancelled {
                base(
                    "stop_cancelled",
                    0.0,
                    input.attempts,
                    input.backoff_seconds,
                    input.quota_transient,
                    "抢机已被用户取消".into(),
                )
            } else if input
                .max_total_seconds
                .map(|cap| input.elapsed_seconds >= cap)
                .unwrap_or(false)
            {
                let cap = input.max_total_seconds.unwrap();
                base(
                    "stop_timeout",
                    0.0,
                    input.attempts,
                    input.backoff_seconds,
                    input.quota_transient,
                    format!(
                        "抢机总时长已达上限 {:.1} 小时（共尝试 {} 次），停止抢机",
                        cap / 3600.0,
                        fmt(input.attempts)
                    ),
                )
            } else if input
                .max_attempts
                .map(|cap| input.attempts >= cap)
                .unwrap_or(false)
            {
                base(
                    "stop_max_attempts",
                    0.0,
                    input.attempts,
                    input.backoff_seconds,
                    input.quota_transient,
                    format!(
                        "达到最大尝试次数 {}，仍未抢到 {} 实例",
                        fmt(input.max_attempts.unwrap()),
                        input.shape
                    ),
                )
            } else {
                base(
                    "attempt",
                    0.0,
                    input.attempts + 1.0,
                    input.backoff_seconds,
                    input.quota_transient,
                    format!(
                        "第 {} 次尝试创建 {}",
                        fmt(input.attempts + 1.0),
                        input.shape
                    ),
                )
            }
        }
        Outcome::Capacity => base(
            "retry_capacity",
            capacity_wait,
            input.attempts,
            BACKOFF_INITIAL,
            0,
            format!(
                "第 {} 次失败（无容量），{:.0} 秒后重试。",
                fmt(input.attempts),
                capacity_wait
            ),
        ),
        Outcome::RateLimited => base(
            "retry_rate_limited",
            input.backoff_seconds,
            input.attempts,
            (input.backoff_seconds * 2.0).min(BACKOFF_MAX),
            0,
            format!("遇到 429 限流，退避 {} 秒后再试。", fmt(input.backoff_seconds)),
        ),
        Outcome::QuotaExceeded => {
            if input.quota_verify_ok && input.quota_transient < QUOTA_TRANSIENT_MAX {
                base(
                    "retry_quota_transient",
                    capacity_wait,
                    input.attempts,
                    input.backoff_seconds,
                    input.quota_transient + 1,
                    "报配额不足，但核实仍有余量，疑似 OCI 侧同步延迟，继续抢机。".into(),
                )
            } else {
                base(
                    "stop_quota",
                    0.0,
                    input.attempts,
                    input.backoff_seconds,
                    input.quota_transient,
                    "配额不足，停止抢机".into(),
                )
            }
        }
        Outcome::Launched => base(
            "launched",
            0.0,
            input.attempts,
            BACKOFF_INITIAL,
            0,
            "抢到了".into(),
        ),
        Outcome::OtherError => base(
            "stop_error",
            0.0,
            input.attempts,
            input.backoff_seconds,
            input.quota_transient,
            "其他错误，停止抢机（异常上抛）".into(),
        ),
    })
}

// ---------- schema v1 wire format ----------

fn opt_num(obj: &Json, key: &str, default: f64) -> Result<f64, String> {
    match obj.get(key) {
        None | Some(Json::Null) => Ok(default),
        Some(v) => v
            .as_f64()
            .filter(|x| x.is_finite())
            .ok_or_else(|| format!("field '{key}' must be a finite number")),
    }
}
/// Absent -> Some(default); explicit null -> None (no cap / not given).
fn cap_num(obj: &Json, key: &str) -> Result<Option<f64>, String> {
    // Public grabber.py: None/0/inf/negative = unlimited, positive = cap.
    match obj.get(key) {
        None | Some(Json::Null) => Ok(None),
        Some(v) => v
            .as_f64()
            .filter(|x| x.is_finite())
            .map(|x| if x > 0.0 { Some(x) } else { None })
            .ok_or_else(|| format!("field '{key}' must be a finite number or null")),
    }
}
fn nullable_num(obj: &Json, key: &str) -> Result<Option<f64>, String> {
    match obj.get(key) {
        None | Some(Json::Null) => Ok(None),
        Some(v) => v
            .as_f64()
            .filter(|x| x.is_finite())
            .map(Some)
            .ok_or_else(|| format!("field '{key}' must be a finite number or null")),
    }
}
fn opt_bool(obj: &Json, key: &str, default: bool) -> Result<bool, String> {
    match obj.get(key) {
        None | Some(Json::Null) => Ok(default),
        Some(v) => v
            .as_bool()
            .ok_or_else(|| format!("field '{key}' must be a boolean")),
    }
}

pub fn input_from_json(obj: &Json) -> Result<Input, String> {
    if !matches!(obj, Json::Obj(_)) {
        return Err("top-level input must be a JSON object".to_string());
    }
    let version = obj
        .get("schema_version")
        .and_then(Json::as_f64)
        .ok_or_else(|| "missing or non-numeric field 'schema_version'".to_string())?;
    if version != SCHEMA_VERSION {
        return Err(format!(
            "unsupported schema_version {version}, expected {SCHEMA_VERSION}"
        ));
    }
    let outcome = match obj.get("outcome").and_then(Json::as_str) {
        Some("precheck") => Outcome::Precheck,
        Some("capacity") => Outcome::Capacity,
        Some("rate_limited") => Outcome::RateLimited,
        Some("quota_exceeded") => Outcome::QuotaExceeded,
        Some("launched") => Outcome::Launched,
        Some("other_error") => Outcome::OtherError,
        _ => {
            return Err(
                "field 'outcome' must be one of precheck|capacity|rate_limited|quota_exceeded|launched|other_error"
                    .to_string(),
            )
        }
    };
    let shape = match obj.get("shape") {
        None | Some(Json::Null) => "VM.Standard.E2.1.Micro".to_string(),
        Some(v) => v
            .as_str()
            .map(str::to_string)
            .ok_or_else(|| "field 'shape' must be a string".to_string())?,
    };
    let spec_mode_batch = match obj.get("spec_mode").and_then(Json::as_str) {
        None | Some("batch") => true,
        Some("single") => false,
        _ => return Err("field 'spec_mode' must be 'single' or 'batch'".to_string()),
    };
    let jitter_fraction = opt_num(obj, "jitter_fraction", 0.0)?;
    if !(-1.0..=1.0).contains(&jitter_fraction) {
        return Err("jitter_fraction must be in [-1, 1]".to_string());
    }
    let attempts = opt_num(obj, "attempts", 0.0)?;
    let elapsed = opt_num(obj, "elapsed_seconds", 0.0)?;
    let backoff = opt_num(obj, "backoff_seconds", BACKOFF_INITIAL)?;
    let transient = opt_num(obj, "quota_transient", 0.0)?;
    if attempts < 0.0 || elapsed < 0.0 || backoff < 0.0 || transient < 0.0 {
        return Err("attempts/elapsed_seconds/backoff_seconds/quota_transient must be >= 0".into());
    }
    Ok(Input {
        outcome,
        cancelled: opt_bool(obj, "cancelled", false)?,
        attempts,
        max_attempts: cap_num(obj, "max_attempts")?,
        elapsed_seconds: elapsed,
        max_total_seconds: cap_num(obj, "max_total_seconds")?,
        backoff_seconds: backoff,
        quota_transient: transient as u64,
        quota_verify_ok: opt_bool(obj, "quota_verify_ok", false)?,
        min_delay: nullable_num(obj, "min_delay")?,
        max_delay: nullable_num(obj, "max_delay")?,
        jitter_fraction,
        shape,
        spec_mode_batch,
        count: nullable_num(obj, "count")?,
        ocpus: nullable_num(obj, "ocpus")?,
        memory_gb: nullable_num(obj, "memory_gb")?,
        boot_volume_size_gbs: nullable_num(obj, "boot_volume_size_gbs")?,
        e2_count: opt_num(obj, "e2_count", 0.0)?,
        a1_ocpu_used: opt_num(obj, "a1_ocpu_used", 0.0)?,
        a1_memory_used_gb: opt_num(obj, "a1_memory_used_gb", 0.0)?,
        boot_used_gb: opt_num(obj, "boot_used_gb", 0.0)?,
    })
}

pub fn decision_to_json(d: &Decision) -> Json {
    let mut root = BTreeMap::new();
    root.insert("schema_version".into(), Json::Num(SCHEMA_VERSION));
    root.insert("ok".into(), Json::Bool(true));
    root.insert("action".into(), Json::Str(d.action.into()));
    root.insert("wait_seconds".into(), Json::Num(d.wait_seconds));
    root.insert("interval_seconds".into(), Json::Num(d.interval_seconds));
    root.insert("jitter_seconds".into(), Json::Num(d.jitter_seconds));
    root.insert("reason".into(), Json::Str(d.reason.clone()));
    let mut state = BTreeMap::new();
    state.insert("attempts".into(), Json::Num(d.next_attempts));
    state.insert("backoff_seconds".into(), Json::Num(d.next_backoff_seconds));
    state.insert(
        "quota_transient".into(),
        Json::Num(d.next_quota_transient as f64),
    );
    root.insert("state".into(), Json::Obj(state));

    let s = &d.spec;
    let mut spec = BTreeMap::new();
    spec.insert("can_launch".into(), Json::Bool(s.can_launch));
    spec.insert("reason_code".into(), Json::Str(s.reason_code.into()));
    spec.insert("reason".into(), Json::Str(s.reason.clone()));
    spec.insert(
        "normalized_shape".into(),
        Json::Str(s.normalized_shape.clone()),
    );
    spec.insert("count".into(), Json::Num(s.count));
    spec.insert("boot_need_gb".into(), Json::Num(s.boot_need_gb));
    spec.insert(
        "include_shape_config".into(),
        Json::Bool(s.include_shape_config),
    );
    spec.insert(
        "a1_single_cap_exceeded".into(),
        Json::Bool(s.a1_single_cap_exceeded),
    );
    spec.insert(
        "quota_checks".into(),
        Json::Arr(
            s.quota_checks
                .iter()
                .map(|c| {
                    let mut m = BTreeMap::new();
                    m.insert("kind".into(), Json::Str(c.kind.into()));
                    m.insert("service".into(), Json::Str(c.service.into()));
                    m.insert("limit_name".into(), Json::Str(c.limit_name.into()));
                    m.insert("need".into(), Json::Num(c.need));
                    m.insert("unit".into(), Json::Str(c.unit.into()));
                    Json::Obj(m)
                })
                .collect(),
        ),
    );
    root.insert("spec".into(), Json::Obj(spec));
    Json::Obj(root)
}

pub fn error_json(message: &str) -> Json {
    let mut root = BTreeMap::new();
    root.insert("schema_version".into(), Json::Num(SCHEMA_VERSION));
    root.insert("ok".into(), Json::Bool(false));
    root.insert("error".into(), Json::Str(message.to_string()));
    Json::Obj(root)
}

/// Full stdin->stdout transform. Err carries the error message.
pub fn run(input_text: &str) -> Result<String, String> {
    let parsed = json::parse(input_text).map_err(|e| e.to_string())?;
    let input = input_from_json(&parsed)?;
    let decision = decide(&input)?;
    Ok(json::to_string(&decision_to_json(&decision)))
}
