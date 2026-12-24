//! Pure quota decision logic mirroring public v3.9 `oci/quota.py`.
//! Inputs are the raw instance / boot-volume dicts the Python module
//! receives from the SDK list calls; no SDK, network or execution here.

use crate::json::{obj, Json};

const A1_MAX_OCPU: i64 = 4;
const A1_MAX_MEMORY_GB: i64 = 24;
const E2_MAX_INSTANCES: i64 = 2;
const BOOT_VOLUME_MAX_GB: i64 = 200;
const BOOT_VOLUME_DEFAULT_GB: i64 = 47;
const SHAPE_A1_FLEX: &str = "VM.Standard.A1.Flex";
const SHAPE_E2_MICRO: &str = "VM.Standard.E2.1.Micro";
const A1_TYPICAL_OCPU: i64 = 2;
const A1_TYPICAL_MEMORY_GB: i64 = 12;

/// Python int/float distinction preserved for sums and `_fmt`.
#[derive(Clone, Copy, Debug)]
enum Num {
    Int(i64),
    Float(f64),
}

impl Num {
    fn as_f64(self) -> f64 {
        match self {
            Num::Int(i) => i as f64,
            Num::Float(f) => f,
        }
    }
    fn add(self, other: Num) -> Num {
        match (self, other) {
            (Num::Int(a), Num::Int(b)) => Num::Int(a.saturating_add(b)),
            _ => Num::Float(self.as_f64() + other.as_f64()),
        }
    }
    fn sub(self, other: Num) -> Num {
        match (self, other) {
            (Num::Int(a), Num::Int(b)) => Num::Int(a.saturating_sub(b)),
            _ => Num::Float(self.as_f64() - other.as_f64()),
        }
    }
    fn mul_int(self, n: i64) -> Num {
        match self {
            Num::Int(a) => Num::Int(a.saturating_mul(n)),
            Num::Float(f) => Num::Float(f * n as f64),
        }
    }
    fn to_json(self) -> Json {
        match self {
            Num::Int(i) => Json::Int(i),
            Num::Float(f) => Json::Float(f),
        }
    }
    /// Python `_fmt`: 4.0 displays as 4.
    fn fmt(self) -> String {
        match self {
            Num::Int(i) => i.to_string(),
            Num::Float(f) if f == f.trunc() && f.abs() < 9.0e15 => {
                (f as i64).to_string()
            }
            Num::Float(f) => Json::Float(f).py_str(),
        }
    }
    /// Python `str(n)` without `_fmt` (batch boot_need interpolation).
    fn py_str(self) -> String {
        match self {
            Num::Int(i) => i.to_string(),
            Num::Float(f) => Json::Float(f).py_str(),
        }
    }
}

/// Python `value or 0` for numeric fields: falsy -> int 0, truthy
/// numbers kept as-is. Truthy non-numbers would crash the Python sum;
/// here they fall back to 0 (schema-tolerant, documented in README).
fn num_or_zero(v: Option<&Json>) -> Num {
    match v {
        Some(Json::Int(i)) if *i != 0 => Num::Int(*i),
        Some(Json::Float(f)) if *f != 0.0 => Num::Float(*f),
        Some(Json::Bool(true)) => Num::Int(1),
        _ => Num::Int(0),
    }
}

fn arr_field<'a>(req: &'a Json, key: &str) -> &'a [Json] {
    match req.get(key) {
        Some(Json::Arr(items)) => items,
        _ => &[],
    }
}

fn str_field<'a>(item: &'a Json, key: &str) -> Option<&'a str> {
    match item.get(key) {
        Some(Json::Str(s)) => Some(s),
        _ => None,
    }
}

fn echo_field(item: &Json, key: &str) -> Json {
    item.get(key).cloned().unwrap_or(Json::Null)
}

struct A1Usage {
    ocpu_used: Num,
    memory_used_gb: Num,
    instances: Vec<Json>,
}

fn compute_a1(instances: &[Json]) -> A1Usage {
    let mut ocpu_used = Num::Int(0);
    let mut memory_used_gb = Num::Int(0);
    let mut list = Vec::new();
    for inst in instances {
        if str_field(inst, "lifecycle-state") != Some("RUNNING") {
            continue;
        }
        if str_field(inst, "shape") != Some(SHAPE_A1_FLEX) {
            continue;
        }
        let cfg = inst.get("shape-config");
        let ocpus = num_or_zero(cfg.and_then(|c| c.get("ocpus")));
        let memory_gb = num_or_zero(cfg.and_then(|c| c.get("memory-in-gbs")));
        ocpu_used = ocpu_used.add(ocpus);
        memory_used_gb = memory_used_gb.add(memory_gb);
        list.push(obj(vec![
            ("id", echo_field(inst, "id")),
            ("display_name", echo_field(inst, "display-name")),
            ("ocpus", ocpus.to_json()),
            ("memory_gb", memory_gb.to_json()),
        ]));
    }
    A1Usage {
        ocpu_used,
        memory_used_gb,
        instances: list,
    }
}

struct E2Usage {
    count: i64,
    instances: Vec<Json>,
}

fn compute_e2(instances: &[Json]) -> E2Usage {
    let mut list = Vec::new();
    for inst in instances {
        if str_field(inst, "lifecycle-state") != Some("RUNNING") {
            continue;
        }
        if str_field(inst, "shape") != Some(SHAPE_E2_MICRO) {
            continue;
        }
        list.push(obj(vec![
            ("id", echo_field(inst, "id")),
            ("display_name", echo_field(inst, "display-name")),
        ]));
    }
    E2Usage {
        count: list.len() as i64,
        instances: list,
    }
}

struct BootUsage {
    used_gb: Num,
    volumes: Vec<Json>,
}

fn compute_boot(volumes: &[Json]) -> BootUsage {
    let mut used_gb = Num::Int(0);
    let mut list = Vec::new();
    for vol in volumes {
        if matches!(
            str_field(vol, "lifecycle-state"),
            Some("TERMINATING") | Some("TERMINATED")
        ) {
            continue;
        }
        let size_gb = num_or_zero(vol.get("size-in-gbs"));
        used_gb = used_gb.add(size_gb);
        list.push(obj(vec![
            ("id", echo_field(vol, "id")),
            ("display_name", echo_field(vol, "display-name")),
            ("size_gb", size_gb.to_json()),
        ]));
    }
    BootUsage {
        used_gb,
        volumes: list,
    }
}

pub fn a1_usage(req: &Json) -> Json {
    let a1 = compute_a1(arr_field(req, "instances"));
    obj(vec![
        ("ocpu_used", a1.ocpu_used.to_json()),
        ("ocpu_limit", Json::Int(A1_MAX_OCPU)),
        ("memory_used_gb", a1.memory_used_gb.to_json()),
        ("memory_limit_gb", Json::Int(A1_MAX_MEMORY_GB)),
        ("instances", Json::Arr(a1.instances)),
    ])
}

pub fn e2_usage(req: &Json) -> Json {
    let e2 = compute_e2(arr_field(req, "instances"));
    obj(vec![
        ("count", Json::Int(e2.count)),
        ("limit", Json::Int(E2_MAX_INSTANCES)),
        ("instances", Json::Arr(e2.instances)),
    ])
}

pub fn boot_volume_usage(req: &Json) -> Json {
    let boot = compute_boot(arr_field(req, "volumes"));
    obj(vec![
        ("used_gb", boot.used_gb.to_json()),
        ("limit_gb", Json::Int(BOOT_VOLUME_MAX_GB)),
        ("volumes", Json::Arr(boot.volumes)),
    ])
}

struct Summary {
    a1: A1Usage,
    e2: E2Usage,
    boot: BootUsage,
}

fn compute_summary(req: &Json) -> Summary {
    let instances = arr_field(req, "instances");
    Summary {
        a1: compute_a1(instances),
        e2: compute_e2(instances),
        boot: compute_boot(arr_field(req, "volumes")),
    }
}

impl Summary {
    fn ocpu_remaining(&self) -> Num {
        Num::Int(A1_MAX_OCPU).sub(self.a1.ocpu_used)
    }
    fn memory_remaining(&self) -> Num {
        Num::Int(A1_MAX_MEMORY_GB).sub(self.a1.memory_used_gb)
    }
    fn boot_remaining(&self) -> Num {
        Num::Int(BOOT_VOLUME_MAX_GB).sub(self.boot.used_gb)
    }
}

pub fn free_tier_summary(req: &Json) -> Json {
    let s = compute_summary(req);
    let a1_ok = s.a1.ocpu_used.as_f64() <= A1_MAX_OCPU as f64
        && s.a1.memory_used_gb.as_f64() <= A1_MAX_MEMORY_GB as f64;
    let e2_ok = s.e2.count <= E2_MAX_INSTANCES;
    let boot_ok = s.boot.used_gb.as_f64() <= BOOT_VOLUME_MAX_GB as f64;
    let ocpu_remaining = s.ocpu_remaining();
    let memory_remaining = s.memory_remaining();
    let boot_remaining = s.boot_remaining();
    obj(vec![
        (
            "a1",
            obj(vec![
                ("ocpu_used", s.a1.ocpu_used.to_json()),
                ("ocpu_limit", Json::Int(A1_MAX_OCPU)),
                ("ocpu_remaining", ocpu_remaining.to_json()),
                ("memory_used_gb", s.a1.memory_used_gb.to_json()),
                ("memory_limit_gb", Json::Int(A1_MAX_MEMORY_GB)),
                ("memory_remaining_gb", memory_remaining.to_json()),
                ("instances", Json::Arr(s.a1.instances)),
            ]),
        ),
        (
            "e2",
            obj(vec![
                ("count", Json::Int(s.e2.count)),
                ("limit", Json::Int(E2_MAX_INSTANCES)),
                ("remaining", Json::Int(E2_MAX_INSTANCES - s.e2.count)),
                ("instances", Json::Arr(s.e2.instances)),
            ]),
        ),
        (
            "boot_volume",
            obj(vec![
                ("used_gb", s.boot.used_gb.to_json()),
                ("limit_gb", Json::Int(BOOT_VOLUME_MAX_GB)),
                ("remaining_gb", boot_remaining.to_json()),
                ("volumes", Json::Arr(s.boot.volumes)),
            ]),
        ),
        ("overall_ok", Json::Bool(a1_ok && e2_ok && boot_ok)),
    ])
}

fn suggestion(severity: &str, message: String) -> Json {
    obj(vec![
        ("severity", Json::Str(severity.to_string())),
        ("message", Json::Str(message)),
    ])
}

pub fn a1_health_check(req: &Json) -> Json {
    let s = compute_summary(req);
    let mut suggestions: Vec<Json> = Vec::new();
    let ocpu = s.a1.ocpu_used;
    let memory = s.a1.memory_used_gb;
    if ocpu.as_f64() > A1_MAX_OCPU as f64 {
        suggestions.push(suggestion(
            "error",
            format!(
                "A1 OCPU 超免费额度：已用 {} 核，上限 {} 核，超出的部分会按量计费，请降配或释放实例。",
                ocpu.fmt(),
                Num::Int(A1_MAX_OCPU).fmt()
            ),
        ));
    } else if ocpu.as_f64() == A1_MAX_OCPU as f64 {
        suggestions.push(suggestion(
            "warning",
            format!(
                "A1 OCPU 已用满（{}/{} 核），无法再开 A1 实例。",
                ocpu.fmt(),
                Num::Int(A1_MAX_OCPU).fmt()
            ),
        ));
    }
    if memory.as_f64() > A1_MAX_MEMORY_GB as f64 {
        suggestions.push(suggestion(
            "error",
            format!(
                "A1 内存超免费额度：已用 {}GB，上限 {}GB，超出的部分会按量计费，请降配或释放实例。",
                memory.fmt(),
                Num::Int(A1_MAX_MEMORY_GB).fmt()
            ),
        ));
    } else if memory.as_f64() == A1_MAX_MEMORY_GB as f64 {
        suggestions.push(suggestion(
            "warning",
            format!(
                "A1 内存已用满（{}/{}GB），无法再开 A1 实例。",
                memory.fmt(),
                Num::Int(A1_MAX_MEMORY_GB).fmt()
            ),
        ));
    }
    if s.boot.used_gb.as_f64() > BOOT_VOLUME_MAX_GB as f64 {
        suggestions.push(suggestion(
            "error",
            format!(
                "启动盘超免费额度：已用 {}GB，上限 {}GB，超出的部分会按量计费，请清理孤儿盘或释放实例。",
                s.boot.used_gb.fmt(),
                Num::Int(BOOT_VOLUME_MAX_GB).fmt()
            ),
        ));
    }
    for inst in &s.a1.instances {
        let ocpus = num_or_zero(inst.get("ocpus"));
        let memory_gb = num_or_zero(inst.get("memory_gb"));
        if ocpus.as_f64() > A1_TYPICAL_OCPU as f64
            || memory_gb.as_f64() > A1_TYPICAL_MEMORY_GB as f64
        {
            let name = match inst.get("display_name") {
                Some(Json::Str(n)) if !n.is_empty() => n.clone(),
                Some(v) if v.truthy() => v.py_str(),
                _ => "?".to_string(),
            };
            suggestions.push(suggestion(
                "info",
                format!(
                    "实例「{name}」当前 {} 核/{}GB，高于常用需求（{A1_TYPICAL_OCPU} 核/{A1_TYPICAL_MEMORY_GB}GB），如负载不高可考虑降配释放额度。",
                    ocpus.fmt(),
                    memory_gb.fmt()
                ),
            ));
        }
    }
    if suggestions.is_empty() {
        suggestions.push(suggestion(
            "ok",
            "A1 配置健康：未超免费额度，暂无降配建议。".to_string(),
        ));
    }
    let overall_ok = suggestions
        .iter()
        .all(|s| str_field(s, "severity") != Some("error"));
    obj(vec![
        ("overall_ok", Json::Bool(overall_ok)),
        ("suggestions", Json::Arr(suggestions)),
    ])
}

pub fn check_a1_single_instance_cap(req: &Json) -> Json {
    let over = |key: &str, limit: i64| -> bool {
        match req.get(key) {
            None | Some(Json::Null) => false,
            Some(v) => num_or_zero(Some(v)).as_f64() > limit as f64,
        }
    };
    let error = if over("ocpus", A1_MAX_OCPU) || over("memory_gb", A1_MAX_MEMORY_GB) {
        Some(format!(
            "A1 免费额度内单台上限为 {} OCPU / {}GB，超过会产生费用",
            Num::Int(A1_MAX_OCPU).fmt(),
            Num::Int(A1_MAX_MEMORY_GB).fmt()
        ))
    } else {
        None
    };
    obj(vec![
        ("ok", Json::Bool(error.is_none())),
        (
            "error",
            error.map(Json::Str).unwrap_or(Json::Null),
        ),
    ])
}

fn normalize_shape(shape: &str) -> String {
    shape.replace("VM.Standard.", "")
}

fn shape_of(req: &Json) -> String {
    match req.get("shape") {
        Some(Json::Str(s)) => s.clone(),
        Some(v) if v.truthy() => v.py_str(),
        _ => String::new(),
    }
}

fn verdict(can: bool, reason: String) -> Json {
    obj(vec![
        ("can_launch", Json::Bool(can)),
        ("reason", Json::Str(reason)),
    ])
}

pub fn can_launch(req: &Json) -> Json {
    let s = compute_summary(req);
    let boot_remaining = s.boot_remaining();
    let shape = shape_of(req);
    let short = normalize_shape(&shape);
    let ocpus = num_or_zero(req.get("ocpus"));
    let memory_gb = num_or_zero(req.get("memory_gb"));

    if short == "E2.1.Micro" {
        if s.e2.count >= E2_MAX_INSTANCES {
            return verdict(
                false,
                format!("E2 已满（{}/{E2_MAX_INSTANCES}）", s.e2.count),
            );
        }
        if boot_remaining.as_f64() < BOOT_VOLUME_DEFAULT_GB as f64 {
            return verdict(
                false,
                format!(
                    "启动盘余量不足（剩 {}GB，需要 {BOOT_VOLUME_DEFAULT_GB}GB）",
                    boot_remaining.fmt()
                ),
            );
        }
        return verdict(true, "可以创建".to_string());
    }
    if short == "A1.Flex" {
        if s.ocpu_remaining().as_f64() < ocpus.as_f64() {
            return verdict(
                false,
                format!(
                    "A1 OCPU 不足（已用 {}/{A1_MAX_OCPU} 核，需要 {} 核）",
                    s.a1.ocpu_used.fmt(),
                    ocpus.fmt()
                ),
            );
        }
        if s.memory_remaining().as_f64() < memory_gb.as_f64() {
            return verdict(
                false,
                format!(
                    "A1 内存不足（已用 {}/{A1_MAX_MEMORY_GB}GB，需要 {}GB）",
                    s.a1.memory_used_gb.fmt(),
                    memory_gb.fmt()
                ),
            );
        }
        if boot_remaining.as_f64() < BOOT_VOLUME_DEFAULT_GB as f64 {
            return verdict(
                false,
                format!(
                    "启动盘余量不足（剩 {}GB，需要 {BOOT_VOLUME_DEFAULT_GB}GB）",
                    boot_remaining.fmt()
                ),
            );
        }
        return verdict(true, "可以创建".to_string());
    }
    verdict(
        false,
        format!("不支持的规格：{shape}（仅支持 E2.1.Micro 与 A1.Flex）"),
    )
}

pub fn can_launch_batch(req: &Json) -> Json {
    // Python: count = max(1, int(count or 1))
    let count_raw = match req.get("count") {
        Some(v) if v.truthy() => v.py_int().unwrap_or(1),
        _ => 1,
    };
    let count = count_raw.max(1);
    // Python: boot_each = boot_volume_size_gbs or 47
    let boot_each = match req.get("boot_volume_size_gbs") {
        Some(v) if v.truthy() => num_or_zero(Some(v)),
        _ => Num::Int(BOOT_VOLUME_DEFAULT_GB),
    };
    let boot_need = boot_each.mul_int(count);
    let s = compute_summary(req);
    let boot_remaining = s.boot_remaining();
    let shape = shape_of(req);
    let short = normalize_shape(&shape);
    let ocpus = num_or_zero(req.get("ocpus"));
    let memory_gb = num_or_zero(req.get("memory_gb"));

    if short == "E2.1.Micro" {
        let remaining = E2_MAX_INSTANCES - s.e2.count;
        if remaining < count {
            return verdict(
                false,
                format!("E2 余量不足（剩 {remaining} 台，需要 {count} 台）"),
            );
        }
        if boot_remaining.as_f64() < boot_need.as_f64() {
            return verdict(
                false,
                format!(
                    "启动盘余量不足（剩 {}GB，{count} 台需要 {}GB）",
                    boot_remaining.fmt(),
                    boot_need.py_str()
                ),
            );
        }
        return verdict(true, "可以创建".to_string());
    }
    if short == "A1.Flex" {
        let ocpu_need = ocpus.mul_int(count);
        if s.ocpu_remaining().as_f64() < ocpu_need.as_f64() {
            return verdict(
                false,
                format!(
                    "A1 OCPU 不足（已用 {}/{A1_MAX_OCPU} 核，{count} 台需要 {} 核）",
                    s.a1.ocpu_used.fmt(),
                    ocpu_need.fmt()
                ),
            );
        }
        let memory_need = memory_gb.mul_int(count);
        if s.memory_remaining().as_f64() < memory_need.as_f64() {
            return verdict(
                false,
                format!(
                    "A1 内存不足（已用 {}/{A1_MAX_MEMORY_GB}GB，{count} 台需要 {}GB）",
                    s.a1.memory_used_gb.fmt(),
                    memory_need.fmt()
                ),
            );
        }
        if boot_remaining.as_f64() < boot_need.as_f64() {
            return verdict(
                false,
                format!(
                    "启动盘余量不足（剩 {}GB，{count} 台需要 {}GB）",
                    boot_remaining.fmt(),
                    boot_need.py_str()
                ),
            );
        }
        return verdict(true, "可以创建".to_string());
    }
    verdict(
        false,
        format!("不支持的规格：{shape}（仅支持 E2.1.Micro 与 A1.Flex）"),
    )
}
