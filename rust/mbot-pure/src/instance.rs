//! Instance naming / shape-spec pure logic.
//! Mirrors public Python (VERSION 3.8): tgbot/boot_form.py
//! (resolve_shape/resolve_arch/resolve_spec/generate_display_name/
//! set_custom ranges), tgbot/handlers_extra.py uniquify_display_name,
//! oci/instance.py rename validation + image_arch_from_name,
//! oci/quota.py _normalize_shape/check_a1_single_instance_cap,
//! oci/grabber.py shape-config rule. No execution layer: dates/stamps
//! are caller-supplied strings (Python reads the clock itself).

use std::collections::HashSet;

pub const SHAPE_A1_FLEX: &str = "VM.Standard.A1.Flex";
pub const SHAPE_E2_MICRO: &str = "VM.Standard.E2.1.Micro";
pub const MAX_DISPLAY_NAME_LEN: usize = 255;
pub const A1_MAX_OCPU: f64 = 4.0;
pub const A1_MAX_MEMORY_GB: f64 = 24.0;
pub const OCPU_OPTIONS: [i64; 3] = [1, 2, 4];
pub const MEMORY_OPTIONS: [i64; 4] = [1, 6, 12, 24];
pub const DISK_OPTIONS: [i64; 3] = [100, 150, 200];
pub const COUNT_OPTIONS: [i64; 4] = [1, 2, 3, 4];

/// boot_form.resolve_shape: cpu -> (shape, note).
pub fn resolve_shape(cpu: Option<&str>) -> (Option<String>, Option<&'static str>) {
    match cpu {
        None => (None, None),
        Some("arm") => (Some(SHAPE_A1_FLEX.into()), None),
        Some("amd") => (Some(SHAPE_E2_MICRO.into()), None),
        Some("intel") => (
            Some(SHAPE_E2_MICRO.into()),
            Some("免费层无 Intel 机型，已按 E2.1.Micro（AMD）创建"),
        ),
        Some(other) => (Some(other.to_string()), None),
    }
}

/// boot_form.resolve_arch.
pub fn resolve_arch(cpu: Option<&str>) -> &'static str {
    if cpu == Some("arm") { "aarch64" } else { "x86_64" }
}

/// boot_form.resolve_spec: E2 fixed 1/1, else form values as-is.
pub fn resolve_spec(
    shape: Option<&str>,
    ocpus: Option<i64>,
    memory_gb: Option<i64>,
) -> (Option<i64>, Option<i64>) {
    if shape == Some(SHAPE_E2_MICRO) {
        (Some(1), Some(1))
    } else {
        (ocpus, memory_gb)
    }
}

/// boot_form._SHAPE_RE ^(VM|BM)\.[A-Za-z0-9]+(\.[A-Za-z0-9_-]+)+$
pub fn validate_shape_name(text: &str) -> bool {
    let mut parts = text.split('.');
    match parts.next() {
        Some("VM") | Some("BM") => {}
        _ => return false,
    }
    let second = match parts.next() {
        Some(s) if !s.is_empty() && s.bytes().all(|b| b.is_ascii_alphanumeric()) => s,
        _ => return false,
    };
    let _ = second;
    let rest: Vec<&str> = parts.collect();
    !rest.is_empty()
        && rest.iter().all(|s| {
            !s.is_empty()
                && s.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
        })
}

/// boot_form.set_custom numeric/shape rows -> Ok(value-as-string).
/// Ranges: ocpus 1-80, mem 1-1024, disk 50-200, count 1-10.
pub fn parse_custom(row: &str, text: &str) -> Result<String, String> {
    let text = text.trim();
    if row == "cpu" {
        if !validate_shape_name(text) {
            return Err("形状名格式不对（例如 VM.Standard.A1.Flex）".into());
        }
        return Ok(text.to_string());
    }
    let (low, high, what) = match row {
        "ocpus" => (1, 80, "核心数"),
        "mem" => (1, 1024, "内存（GB）"),
        "disk" => (50, 200, "硬盘（GB）"),
        "count" => (1, 10, "数量"),
        _ => return Err("未知的表单行".into()),
    };
    // Python int(): optional sign, digits (underscores allowed there;
    // rejected here, same known gap as dd::validate_ssh_port).
    let value: i64 = text
        .parse()
        .map_err(|_| format!("{what}应为 {low}–{high} 的整数"))?;
    if !(low..=high).contains(&value) {
        return Err(format!("{what}应为 {low}–{high} 的整数"));
    }
    Ok(value.to_string())
}

/// boot_form.generate_display_name. `beijing_date` = YYYY-MM-DD in
/// Asia/Shanghai, `utc_stamp` = YYYYMMDD-HHMMSS UTC (caller clock).
pub fn generate_display_name(
    shape: Option<&str>,
    ocpus: Option<i64>,
    memory_gb: Option<i64>,
    beijing_date: &str,
    utc_stamp: &str,
) -> String {
    match shape {
        Some(SHAPE_A1_FLEX) => format!("ARM_{beijing_date}"),
        Some(SHAPE_E2_MICRO) => format!("AMD_{beijing_date}"),
        _ => {
            let raw = shape.unwrap_or("vm");
            let short_full = raw
                .replace("VM.Standard.", "")
                .replace("BM.Standard.", "")
                .to_lowercase()
                .replace(['.', '_'], "-");
            let short: String = short_full.chars().take(20).collect();
            let oc = ocpus.map(|v| v.to_string()).unwrap_or_else(|| "None".into());
            let mem = memory_gb
                .map(|v| v.to_string())
                .unwrap_or_else(|| "None".into());
            format!("bot-{short}-{oc}c{mem}g-{utc_stamp}")
        }
    }
}

/// handlers_extra.uniquify_display_name.
pub fn uniquify_display_name(base: &str, count: i64, existing: &HashSet<String>) -> String {
    let mut candidate = base.to_string();
    let mut suffix = 1i64;
    loop {
        let names: Vec<String> = if count <= 1 {
            vec![candidate.clone()]
        } else {
            (0..count).map(|i| format!("{}-{}", candidate, i + 1)).collect()
        };
        if !names.iter().any(|n| existing.contains(n)) {
            return candidate;
        }
        suffix += 1;
        candidate = format!("{base}-{suffix}");
    }
}

/// oci/instance.rename_instance name check: trimmed, non-empty, <=255 chars.
pub fn validate_display_name(name: &str) -> Result<String, String> {
    let name = name.trim();
    if name.is_empty() {
        return Err("新实例名不能为空".into());
    }
    if name.chars().count() > MAX_DISPLAY_NAME_LEN {
        return Err(format!("新实例名不能超过 {MAX_DISPLAY_NAME_LEN} 字符"));
    }
    Ok(name.to_string())
}

/// oci/instance.image_arch_from_name.
pub fn image_arch_from_name(display_name: Option<&str>) -> Option<&'static str> {
    let name = display_name?.to_lowercase();
    if name.contains("aarch64") || name.contains("arm64") {
        Some("aarch64")
    } else if name.contains("x86_64") || name.contains("amd64") {
        Some("x86_64")
    } else {
        None
    }
}

/// oci/quota._normalize_shape.
pub fn normalize_shape(shape: Option<&str>) -> String {
    match shape {
        None | Some("") => String::new(),
        Some(s) => s.replace("VM.Standard.", ""),
    }
}

fn fmt_num(n: f64) -> String {
    if n.fract() == 0.0 {
        format!("{}", n as i64)
    } else {
        // Python str(float): shortest repr; Rust {} matches for these.
        format!("{n}")
    }
}

/// oci/quota.check_a1_single_instance_cap: None = pass.
pub fn check_a1_single_instance_cap(ocpus: Option<f64>, memory_gb: Option<f64>) -> Option<String> {
    let over = ocpus.map(|v| v > A1_MAX_OCPU).unwrap_or(false)
        || memory_gb.map(|v| v > A1_MAX_MEMORY_GB).unwrap_or(false);
    if over {
        Some(format!(
            "A1 免费额度内单台上限为 {} OCPU / {}GB，超过会产生费用",
            fmt_num(A1_MAX_OCPU),
            fmt_num(A1_MAX_MEMORY_GB)
        ))
    } else {
        None
    }
}

/// oci/grabber launch rule: shape-config only for *.Flex with both set.
pub fn shape_config_needed(shape: &str, ocpus: Option<i64>, memory_gb: Option<i64>) -> bool {
    shape.ends_with(".Flex") && ocpus.is_some() && memory_gb.is_some()
}

/// oci/instance.resize_instance numeric check (positive ints).
pub fn validate_resize(ocpus: i64, memory_gb: i64) -> Result<(), String> {
    if ocpus < 1 {
        return Err("OCPU 必须是大于 0 的整数".into());
    }
    if memory_gb < 1 {
        return Err("内存必须是大于 0 的整数（GB）".into());
    }
    Ok(())
}
