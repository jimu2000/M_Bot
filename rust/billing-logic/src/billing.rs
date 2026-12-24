//! Pure billing/invoice logic mirroring public v3.9 `tgbot/billing.py`.
//! Only parsing/classification/alert/state/report shapes live here: no
//! OCI CLI calls, no instance stop execution, no file IO. Callers pass
//! the raw API `items`/instance dicts plus an explicit `now` (ISO-8601
//! UTC) so results are deterministic; the Python original defaults
//! `now` to the current time.

use crate::json::{obj, Json};

pub type OpResult = Result<Json, (String, String)>;

const BUDGET_SGD: f64 = 1.00;
const A1_OCPU_LIMIT: f64 = 4.0;
const A1_MEM_LIMIT: f64 = 24.0;
const E2_COUNT_LIMIT: i64 = 2;
const ALERT_HISTORY_LIMIT: usize = 50;
const NEVER_STOP_NAMES: [&str; 6] = [
    "2026-11-12 02:26",
    "2026-11-12 03:48",
    "instance-20261111-1825",
    "instance-20261111-1947",
    "instance-20261119-1109",
    "26-11-14 13:55",
];

fn err(message: impl Into<String>) -> (String, String) {
    ("invalid_input".to_string(), message.into())
}

fn field(v: &Json, key: &str) -> Json {
    v.get(key).cloned().unwrap_or(Json::Null)
}

fn arr(v: &Json) -> Vec<Json> {
    match v {
        Json::Arr(items) => items.clone(),
        _ => Vec::new(),
    }
}

fn set_field(v: &mut Json, key: &str, value: Json) {
    if let Json::Obj(pairs) = v {
        if let Some(slot) = pairs.iter_mut().find(|(k, _)| k == key) {
            slot.1 = value;
        } else {
            pairs.push((key.to_string(), value));
        }
    }
}

fn s(v: impl Into<String>) -> Json {
    Json::Str(v.into())
}

fn round4(x: f64) -> f64 {
    // Python round(x, 4): round-half-even on the binary double.
    (x * 10000.0).round_ties_even() / 10000.0
}

/// Python float(value) for JSON shapes, incl. "inf"/"nan"/underscores.
fn py_float_parse(v: &Json) -> Option<f64> {
    match v {
        Json::Int(i) => Some(*i as f64),
        Json::Float(f) => Some(*f),
        Json::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        Json::Str(text) => {
            let t = text.trim().replace('_', "");
            match t.to_ascii_lowercase().as_str() {
                "inf" | "+inf" | "infinity" | "+infinity" => Some(f64::INFINITY),
                "-inf" | "-infinity" => Some(f64::NEG_INFINITY),
                "nan" | "+nan" | "-nan" => Some(f64::NAN),
                _ => t.parse::<f64>().ok(),
            }
        }
        _ => None,
    }
}

/// `_to_float`: bool/non-numeric/non-finite -> 0.
fn to_float(v: &Json) -> f64 {
    if matches!(v, Json::Bool(_)) {
        return 0.0;
    }
    match py_float_parse(v) {
        Some(n) if n.is_finite() => n,
        _ => 0.0,
    }
}

/// `_billing_number`: int/float (bool is an int subclass) else None.
fn billing_number(v: &Json) -> Option<f64> {
    match v {
        Json::Int(i) => Some(*i as f64),
        Json::Float(f) => Some(*f),
        Json::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        _ => None,
    }
}

fn opt_num(v: Option<f64>) -> Json {
    match v {
        Some(n) => Json::Float(n),
        None => Json::Null,
    }
}

/// Python repr() for error messages.
fn py_repr(v: &Json) -> String {
    match v {
        Json::Str(_) => v.py_repr(),
        Json::Arr(items) => {
            let inner: Vec<String> = items.iter().map(py_repr).collect();
            format!("[{}]", inner.join(", "))
        }
        Json::Obj(pairs) => {
            let inner: Vec<String> = pairs
                .iter()
                .map(|(k, val)| format!("'{}': {}", k, py_repr(val)))
                .collect();
            format!("{{{}}}", inner.join(", "))
        }
        other => other.py_str(),
    }
}

fn clean_region(v: &Json) -> Option<String> {
    match v {
        Json::Str(text) if !text.trim().is_empty() => Some(text.trim().to_string()),
        _ => None,
    }
}

// ---------- dates (UTC, civil calendar) ----------

#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
struct Dt {
    y: i64,
    mo: i64,
    d: i64,
    h: i64,
    mi: i64,
    sec: i64,
}

fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

fn civil_from_days(z: i64) -> (i64, i64, i64) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }, m, d)
}

impl Dt {
    fn to_days(self) -> i64 {
        days_from_civil(self.y, self.mo, self.d)
    }
    fn add_days(self, days: i64) -> Dt {
        let (y, mo, d) = civil_from_days(self.to_days() + days);
        Dt { y, mo, d, ..self }
    }
    fn fmt(self) -> String {
        format!(
            "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
            self.y, self.mo, self.d, self.h, self.mi, self.sec
        )
    }
    fn fmt_date(self) -> String {
        format!("{:04}-{:02}-{:02}", self.y, self.mo, self.d)
    }
}

fn parse_iso(text: &str) -> Option<Dt> {
    let t = text.trim();
    let bytes = t.as_bytes();
    if bytes.len() < 10 {
        return None;
    }
    let num = |a: usize, b: usize| -> Option<i64> { t.get(a..b)?.parse().ok() };
    let mut dt = Dt {
        y: num(0, 4)?,
        mo: num(5, 7)?,
        d: num(8, 10)?,
        h: 0,
        mi: 0,
        sec: 0,
    };
    if !(1..=12).contains(&dt.mo) || !(1..=31).contains(&dt.d) {
        return None;
    }
    if bytes.len() == 10 {
        return Some(dt);
    }
    if bytes[10] != b'T' && bytes[10] != b' ' {
        return None;
    }
    dt.h = num(11, 13)?;
    dt.mi = num(14, 16)?;
    dt.sec = if bytes.len() >= 19 && bytes[16] == b':' {
        num(17, 19)?
    } else {
        0
    };
    // Optional fractional seconds, then Z or ±HH:MM offset.
    let mut idx = 19.min(bytes.len());
    if idx < bytes.len() && bytes[idx] == b'.' {
        while idx < bytes.len() && (bytes[idx] == b'.' || bytes[idx].is_ascii_digit()) {
            idx += 1;
        }
    }
    if idx < bytes.len() && (bytes[idx] == b'+' || bytes[idx] == b'-') {
        let sign: i64 = if bytes[idx] == b'+' { 1 } else { -1 };
        let oh: i64 = t.get(idx + 1..idx + 3)?.parse().ok()?;
        let om: i64 = t
            .get(idx + 4..idx + 6)
            .and_then(|x| x.parse().ok())
            .unwrap_or(0);
        let total_min = dt.h * 60 + dt.mi - sign * (oh * 60 + om);
        let day_shift = total_min.div_euclid(1440);
        let rem = total_min.rem_euclid(1440);
        dt = dt.add_days(day_shift);
        dt.h = rem / 60;
        dt.mi = rem % 60;
    }
    Some(dt)
}

fn require_now(req: &Json) -> Result<Dt, (String, String)> {
    match req.get("now") {
        Some(Json::Str(text)) => parse_iso(text)
            .ok_or_else(|| err(format!("now 不是合法 ISO-8601 时间：{text}"))),
        _ => Err(err("now 必填（ISO-8601 UTC 字符串，纯逻辑不取当前时间）")),
    }
}

fn month_bounds(req: &Json) -> OpResult {
    let (start, end) = month_bounds_dt(req)?;
    Ok(obj(vec![
        ("start", s(start.fmt())),
        ("end", s(end.fmt())),
    ]))
}

fn month_bounds_dt(req: &Json) -> Result<(Dt, Dt), (String, String)> {
    let month = field(req, "month");
    let start = if month.truthy() {
        let text = match &month {
            Json::Str(t) => t.clone(),
            other => {
                return Err(err(format!(
                    "month 格式不对：{}，应为 YYYY-MM",
                    other.py_str()
                )))
            }
        };
        let parsed = (|| -> Option<(i64, i64)> {
            if text.len() != 7 || !text.is_char_boundary(4) || &text[4..5] != "-" {
                return None;
            }
            let year: i64 = text[..4].parse().ok()?;
            let mon: i64 = text[5..7].parse().ok()?;
            if !(1..=12).contains(&mon) {
                return None;
            }
            Some((year, mon))
        })();
        let (year, mon) = parsed.ok_or_else(|| {
            err(format!("month 格式不对：{text}，应为 YYYY-MM"))
        })?;
        Dt { y: year, mo: mon, d: 1, h: 0, mi: 0, sec: 0 }
    } else {
        let now = require_now(req)?;
        Dt { d: 1, h: 0, mi: 0, sec: 0, ..now }
    };
    let end = if start.mo == 12 {
        Dt { y: start.y + 1, mo: 1, ..start }
    } else {
        Dt { mo: start.mo + 1, ..start }
    };
    Ok((start, end))
}

// ---------- small ops ----------

fn cross_region_reason(shape: &str, region: &str, home: &str, over: bool) -> (String, String) {
    if shape == "VM.Standard.E2.1.Micro" {
        (
            format!(
                "{shape} 在非 home 区 {region}（home 区 {home}），跨区计费证据不足，保守按付费处理（至少硬盘收费）"
            ),
            format!(
                "{shape} is in non-home region {region} (home region {home}); cross-region billing evidence is insufficient, so it is conservatively treated as paid (at least the boot volume is billed)"
            ),
        )
    } else if over {
        (
            format!("{shape} 跨区（{region}，home 区 {home}）且超免费总量，计算+硬盘收费"),
            format!(
                "{shape} is cross-region ({region}, home region {home}) and over the tenant free-quota total; compute and boot volume are billed"
            ),
        )
    } else {
        (
            format!("{shape} 跨区（{region}，home 区 {home}）：计算在免费额度内免费，只收硬盘费"),
            format!(
                "{shape} is cross-region ({region}, home region {home}): compute is free within the tenant free quota, the boot volume is billed"
            ),
        )
    }
}

fn unknown_home_reason(shape: &str, region: &str) -> (String, String) {
    (
        format!("拿不到账号 home 区，判定不了 {shape}（{region}）是否免费，只报警不自动停"),
        format!(
            "home region unknown, cannot tell whether {shape} ({region}) is free; alert only, never auto-stop"
        ),
    )
}

fn is_protected(inst: &Json) -> Option<&'static str> {
    if !matches!(inst, Json::Obj(_)) {
        return None;
    }
    // NEVER_STOP_OCIDS is empty in the public spec.
    if let Json::Str(name) = field(inst, "display-name") {
        if NEVER_STOP_NAMES.contains(&name.as_str()) {
            return Some("name");
        }
    }
    None
}

fn invoice_field(item: &Json, names: &[&str]) -> Json {
    for name in names {
        let v = field(item, name);
        if !matches!(v, Json::Null) {
            return v;
        }
    }
    Json::Null
}

fn invoice_currency(v: &Json) -> String {
    let raw = match v {
        Json::Obj(_) => {
            let mut picked = Json::Null;
            for key in ["currency-code", "currencyCode", "code"] {
                let cand = field(v, key);
                if cand.truthy() {
                    picked = cand;
                    break;
                }
            }
            picked
        }
        other => other.clone(),
    };
    let text = if raw.truthy() {
        raw.py_str().trim().to_string()
    } else {
        String::new()
    };
    if text.is_empty() {
        "SGD".to_string()
    } else {
        text
    }
}

fn is_invoice_unpaid(inv: &Json) -> bool {
    if matches!(field(inv, "is_paid"), Json::Bool(true)) {
        return false;
    }
    let status_raw = field(inv, "status");
    let status = if status_raw.truthy() {
        status_raw.py_str().to_uppercase()
    } else {
        String::new()
    };
    let balance = to_float(&field(inv, "balance"));
    if status == "OPEN" || status == "PAST_DUE" {
        return true;
    }
    status != "CLOSED" && status != "PAID" && balance > 0.0
}

fn normalize_invoices(items: &[Json]) -> Vec<Json> {
    let mut invoices: Vec<Json> = Vec::new();
    for item in items {
        if !matches!(item, Json::Obj(_)) {
            continue;
        }
        let date_raw = invoice_field(item, &["time-invoice", "timeInvoice"]);
        let date_full = if date_raw.truthy() {
            date_raw.py_str()
        } else {
            String::new()
        };
        let date: String = date_full.chars().take(10).collect();
        let is_paid_raw = invoice_field(item, &["is-paid", "isPaid"]);
        let number = invoice_field(item, &["invoice-number", "invoiceNumber"]);
        let status = invoice_field(item, &["invoice-status", "invoiceStatus", "status"]);
        let mut inv = obj(vec![
            (
                "invoice_number",
                if number.truthy() { number } else { s("") },
            ),
            ("date", s(date)),
            (
                "total_amount",
                Json::Float(round4(to_float(&invoice_field(
                    item,
                    &["invoice-amount", "invoiceAmount", "total-amount", "totalAmount"],
                )))),
            ),
            (
                "currency",
                s(invoice_currency(&invoice_field(item, &["currency"]))),
            ),
            (
                "status",
                if status.truthy() { status } else { s("") },
            ),
            (
                "balance",
                Json::Float(round4(to_float(&invoice_field(
                    item,
                    &[
                        "invoice-amount-due",
                        "invoiceAmountDue",
                        "balance",
                        "outstanding-balance",
                        "balance-amount",
                        "balanceAmount",
                    ],
                )))),
            ),
            (
                "is_paid",
                match is_paid_raw {
                    Json::Bool(b) => Json::Bool(b),
                    _ => Json::Null,
                },
            ),
        ]);
        let unpaid = is_invoice_unpaid(&inv);
        set_field(&mut inv, "unpaid", Json::Bool(unpaid));
        invoices.push(inv);
    }
    // Python sort(key=date, reverse=True): stable for equal dates.
    invoices.sort_by(|a, b| {
        let da = field(a, "date").py_str();
        let db = field(b, "date").py_str();
        db.cmp(&da)
    });
    invoices
}

fn usage_currency(items: &[Json], fallback: &str) -> String {
    for item in items {
        let cur = field(item, "currency");
        let text = if cur.truthy() {
            cur.py_str().trim().to_string()
        } else {
            String::new()
        };
        if !text.is_empty() {
            return text;
        }
    }
    fallback.to_string()
}

// ---------- classify (check_account_billing core, no stop execution) ----------

fn classify_instances(req: &Json) -> OpResult {
    let home_region = clean_region(&field(req, "home_region"));
    let stop_paid = match req.get("stop_paid") {
        Some(v) => v.truthy(),
        None => true,
    };
    let region_entries = arr(&field(req, "regions"));
    let mut region_names: Vec<Json> = Vec::new();
    let mut instances: Vec<Json> = Vec::new();
    // (original instance dict, index into instances, region)
    let mut pending: Vec<(Json, usize, String)> = Vec::new();
    for entry in &region_entries {
        let region = field(entry, "region").py_str();
        region_names.push(s(region.clone()));
        let error = field(entry, "error");
        if error.truthy() {
            instances.push(obj(vec![
                ("region", s(region)),
                ("error", error),
            ]));
            continue;
        }
        for inst in arr(&field(entry, "instances")) {
            let shape_config = field(&inst, "shape-config");
            let rec = obj(vec![
                ("name", field(&inst, "display-name")),
                ("id", field(&inst, "id")),
                ("shape", field(&inst, "shape")),
                ("state", field(&inst, "lifecycle-state")),
                ("region", s(region.clone())),
                (
                    "home_region",
                    match &home_region {
                        Some(h) => s(h.clone()),
                        None => Json::Null,
                    },
                ),
                ("ocpus", field(&shape_config, "ocpus")),
                ("memory", field(&shape_config, "memory-in-gbs")),
                ("time_created", field(&inst, "time-created")),
            ]);
            pending.push((inst, instances.len(), region.clone()));
            instances.push(rec);
        }
    }
    // A1 tenant-total allocation in creation order.
    let mut a1_over_ids: Vec<Json> = Vec::new();
    let (mut used_ocpu, mut used_mem) = (0.0f64, 0.0f64);
    let (mut a1_ocpus, mut a1_mem) = (0.0f64, 0.0f64);
    let mut a1_running: Vec<usize> = pending
        .iter()
        .map(|(_, idx, _)| *idx)
        .filter(|idx| {
            field(&instances[*idx], "state").py_str() == "RUNNING"
                && field(&instances[*idx], "shape").py_str() == "VM.Standard.A1.Flex"
        })
        .collect();
    a1_running.sort_by(|a, b| {
        let ka = field(&instances[*a], "time_created");
        let kb = field(&instances[*b], "time_created");
        let ka = if ka.truthy() { ka.py_str() } else { "9999".into() };
        let kb = if kb.truthy() { kb.py_str() } else { "9999".into() };
        ka.cmp(&kb)
    });
    for idx in a1_running {
        let oc_raw = field(&instances[idx], "ocpus");
        let mem_raw = field(&instances[idx], "memory");
        let ocpus = if oc_raw.truthy() {
            py_float_parse(&oc_raw).unwrap_or(0.0)
        } else {
            0.0
        };
        let mem = if mem_raw.truthy() {
            py_float_parse(&mem_raw).unwrap_or(0.0)
        } else {
            0.0
        };
        a1_ocpus += ocpus;
        a1_mem += mem;
        let free = used_ocpu + ocpus <= A1_OCPU_LIMIT && used_mem + mem <= A1_MEM_LIMIT;
        if !free {
            a1_over_ids.push(field(&instances[idx], "id"));
        }
        set_field(&mut instances[idx], "compute_free", Json::Bool(free));
        used_ocpu += ocpus;
        used_mem += mem;
    }
    let mut paid_running: Vec<Json> = Vec::new();
    let mut uncertain: Vec<Json> = Vec::new();
    let mut would_stop: Vec<Json> = Vec::new();
    let mut e2_count: i64 = 0;
    for (inst, idx, region) in &pending {
        let idx = *idx;
        if field(&instances[idx], "state").py_str() != "RUNNING" {
            set_field(&mut instances[idx], "classification", s("not_running"));
            continue;
        }
        let shape = field(&instances[idx], "shape").py_str();
        let is_free_shape =
            shape == "VM.Standard.A1.Flex" || shape == "VM.Standard.E2.1.Micro";
        if is_free_shape && home_region.is_none() {
            let (reason, reason_en) = unknown_home_reason(&shape, region);
            set_field(&mut instances[idx], "classification", s("uncertain"));
            set_field(&mut instances[idx], "reason", s(reason));
            set_field(&mut instances[idx], "reason_en", s(reason_en));
            uncertain.push(instances[idx].clone());
            continue;
        }
        let home = home_region.clone().unwrap_or_default();
        if is_free_shape && *region != home {
            let over = a1_over_ids.contains(&field(&instances[idx], "id"));
            let kind = if shape == "VM.Standard.E2.1.Micro" {
                "cross_e2_uncertain"
            } else if over {
                "compute_and_disk"
            } else {
                "disk_only"
            };
            let (reason, reason_en) = cross_region_reason(&shape, region, &home, over);
            set_field(&mut instances[idx], "classification", s("paid"));
            set_field(&mut instances[idx], "cross_region", Json::Bool(true));
            set_field(&mut instances[idx], "billing_kind", s(kind));
            set_field(&mut instances[idx], "reason", s(reason));
            set_field(&mut instances[idx], "reason_en", s(reason_en));
        } else if shape == "VM.Standard.A1.Flex" {
            set_field(&mut instances[idx], "classification", s("free"));
            set_field(
                &mut instances[idx],
                "reason",
                s("A1 在 home 区，按租户免费额度总量判定"),
            );
            set_field(
                &mut instances[idx],
                "reason_en",
                s("A1 in the home region; counted against the tenant free-quota total"),
            );
            continue;
        } else if shape == "VM.Standard.E2.1.Micro" {
            set_field(&mut instances[idx], "classification", s("free"));
            set_field(
                &mut instances[idx],
                "reason",
                s("E2.1.Micro 在 home 区，按免费 2 台合计判定"),
            );
            set_field(
                &mut instances[idx],
                "reason_en",
                s("E2.1.Micro in the home region; counted against the free 2-instance quota in aggregate"),
            );
            e2_count += 1;
            continue;
        } else {
            set_field(&mut instances[idx], "classification", s("paid"));
            set_field(&mut instances[idx], "reason", s(format!("非免费规格 {shape}")));
            set_field(
                &mut instances[idx],
                "reason_en",
                s(format!("non-free shape {shape}")),
            );
        }
        paid_running.push(instances[idx].clone());
        if stop_paid && is_protected(inst).is_none() {
            would_stop.push(field(&instances[idx], "id"));
        }
    }
    let mut free_over: Vec<Json> = Vec::new();
    if a1_ocpus > A1_OCPU_LIMIT || a1_mem > A1_MEM_LIMIT {
        free_over.push(s(format!(
            "A1 超免费额度: {} OCPU / {} GB (上限 4 OCPU / 24 GB，租户总量含跨区统计)",
            Json::Float(a1_ocpus).py_str(),
            Json::Float(a1_mem).py_str()
        )));
    }
    if e2_count > E2_COUNT_LIMIT {
        free_over.push(s(format!(
            "E2.1.Micro {e2_count} 台 (免费上限 2 台，仅 home 区 {} 统计)",
            home_region.clone().unwrap_or_else(|| "None".into())
        )));
    }
    Ok(obj(vec![
        (
            "home_region",
            match home_region {
                Some(h) => s(h),
                None => Json::Null,
            },
        ),
        ("regions", Json::Arr(region_names)),
        ("instances", Json::Arr(instances)),
        ("paid_running", Json::Arr(paid_running)),
        ("uncertain", Json::Arr(uncertain)),
        ("would_stop", Json::Arr(would_stop)),
        ("a1_ocpus", Json::Float(a1_ocpus)),
        ("a1_mem", Json::Float(a1_mem)),
        ("e2_count", Json::Int(e2_count)),
        ("free_over", Json::Arr(free_over)),
        ("stop_paid", Json::Bool(stop_paid)),
    ]))
}

// ---------- alerts ----------

fn label_for(labels: &Json, profile: &Json) -> Json {
    if let Json::Str(key) = profile {
        let cand = field(labels, key);
        if cand.truthy() {
            return cand;
        }
    }
    profile.clone()
}

fn collect_alert_records(req: &Json) -> OpResult {
    let checked_at = match req.get("checked_at") {
        Some(Json::Str(t)) => t.clone(),
        _ => return Err(err("checked_at 必填（ISO-8601 字符串）")),
    };
    let labels = field(req, "labels");
    let prev_state = field(req, "prev_state");
    let manual = field(req, "manual").truthy();
    let mut records: Vec<Json> = Vec::new();
    for res in arr(&field(req, "results")) {
        let profile = match res.get("profile") {
            Some(v) => v.clone(),
            None => s("?"),
        };
        let label = label_for(&labels, &profile);
        let label_text = label.py_str();
        let add = |records: &mut Vec<Json>, kind: &str, message: String| {
            records.push(obj(vec![
                ("at", s(checked_at.clone())),
                ("profile", profile.clone()),
                ("label", label.clone()),
                ("kind", s(kind)),
                ("message", s(message)),
            ]));
        };
        let error = field(&res, "error");
        if error.truthy() {
            add(
                &mut records,
                "check_failed",
                format!("[{label_text}] 账单检查失败：{}", error.py_str()),
            );
            continue;
        }
        let prev = match &profile {
            Json::Str(key) => field(&prev_state, key),
            _ => Json::Null,
        };
        let prev = if matches!(prev, Json::Obj(_)) {
            prev
        } else {
            Json::Obj(Vec::new())
        };
        let prev_cost = billing_number(&field(&prev, "mtd_cost"));
        let cost = to_float(&field(&res, "mtd_cost"));
        let currency = match res.get("currency") {
            Some(v) => v.clone(),
            None => s("SGD"),
        };
        let stopped = arr(&field(&res, "stopped"));
        let stopped_ids: Vec<Json> = stopped.iter().map(|x| field(x, "id")).collect();
        let stopped_names: Vec<Json> = stopped.iter().map(|x| field(x, "name")).collect();
        let reason_suffix = |rec: &Json| -> String {
            let reason = field(rec, "reason");
            if reason.truthy() {
                format!("；{}", reason.py_str())
            } else {
                String::new()
            }
        };
        for rec in &stopped {
            add(
                &mut records,
                "paid_stopped",
                format!(
                    "[{label_text}] 已自动停掉付费实例 {} ({}, {}){}",
                    field(rec, "name").py_str(),
                    field(rec, "shape").py_str(),
                    field(rec, "region").py_str(),
                    reason_suffix(rec)
                ),
            );
        }
        for rec in arr(&field(&res, "stop_errors")) {
            add(
                &mut records,
                "paid_stop_failed",
                format!(
                    "[{label_text}] 停付费实例 {} 失败：{}",
                    field(&rec, "instance").py_str(),
                    field(&rec, "error").py_str()
                ),
            );
        }
        for rec in arr(&field(&res, "paid_running")) {
            let id = field(&rec, "id");
            if stopped_ids.contains(&id)
                || (!id.truthy() && stopped_names.contains(&field(&rec, "name")))
            {
                continue;
            }
            if manual || matches!(field(&res, "stop_paid"), Json::Bool(false)) {
                add(
                    &mut records,
                    "paid_running_manual",
                    format!(
                        "[{label_text}] 发现付费实例在跑（手动检查只查不动作，未停机）：{} ({}, {}){}",
                        field(&rec, "name").py_str(),
                        field(&rec, "shape").py_str(),
                        field(&rec, "region").py_str(),
                        reason_suffix(&rec)
                    ),
                );
            } else {
                add(
                    &mut records,
                    "paid_running_protected",
                    format!(
                        "[{label_text}] 发现付费实例在跑但未停（在保护名单）：{} ({}, {}){}",
                        field(&rec, "name").py_str(),
                        field(&rec, "shape").py_str(),
                        field(&rec, "region").py_str(),
                        reason_suffix(&rec)
                    ),
                );
            }
        }
        for rec in arr(&field(&res, "uncertain")) {
            add(
                &mut records,
                "uncertain_running",
                format!(
                    "[{label_text}] 实例是否付费判定不明，只报警未停机：{} ({}, {}){}",
                    field(&rec, "name").py_str(),
                    field(&rec, "shape").py_str(),
                    field(&rec, "region").py_str(),
                    reason_suffix(&rec)
                ),
            );
        }
        if let Some(prev_cost) = prev_cost {
            if cost - prev_cost > 0.01 {
                let delta = round4(cost - prev_cost);
                let budget = match res.get("budget") {
                    Some(v) => to_float(v),
                    None => BUDGET_SGD,
                };
                add(
                    &mut records,
                    "cost_increase",
                    format!(
                        "[{label_text}] 本月费用新增 {} {}，当前 {:.2} {}（预算 {:.2} {}）",
                        Json::Float(delta).py_str(),
                        currency.py_str(),
                        cost,
                        currency.py_str(),
                        budget,
                        currency.py_str()
                    ),
                );
            }
        }
        for over in arr(&field(&res, "free_over")) {
            add(
                &mut records,
                "free_over",
                format!("[{label_text}] {}，超出部分会收费", over.py_str()),
            );
        }
    }
    let alerts: Vec<Json> = records.iter().map(|r| field(r, "message")).collect();
    Ok(obj(vec![
        ("records", Json::Arr(records)),
        ("alerts", Json::Arr(alerts)),
    ]))
}

// ---------- public report / state ----------

fn alert_history(state: &Json) -> Vec<Json> {
    let meta = field(state, "_meta");
    if !matches!(meta, Json::Obj(_)) {
        return Vec::new();
    }
    arr(&field(&meta, "alerts"))
        .into_iter()
        .filter(|x| matches!(x, Json::Obj(_)))
        .collect()
}

fn public_report(req: &Json) -> OpResult {
    let state_raw = field(req, "state");
    let state = if matches!(state_raw, Json::Obj(_)) {
        state_raw
    } else {
        Json::Obj(Vec::new())
    };
    let labels = field(req, "labels");
    let profiles = arr(&field(req, "profiles"));
    let mut accounts: Vec<Json> = Vec::new();
    let mut checked_times: Vec<String> = Vec::new();
    for profile in &profiles {
        let raw = match profile {
            Json::Str(key) => field(&state, key),
            _ => Json::Null,
        };
        let raw = if matches!(raw, Json::Obj(_)) {
            raw
        } else {
            Json::Obj(Vec::new())
        };
        let label = label_for(&labels, profile);
        let cost = billing_number(&field(&raw, "mtd_cost"));
        let previous = billing_number(&field(&raw, "previous_cost"));
        let mut delta = billing_number(&field(&raw, "delta"));
        if delta.is_none() {
            if let (Some(c), Some(p)) = (cost, previous) {
                delta = Some(round4(c - p));
            }
        }
        let budget = billing_number(&field(&raw, "budget")).unwrap_or(BUDGET_SGD);
        let over_budget = if raw.get("over_budget").is_some() {
            field(&raw, "over_budget").truthy()
        } else {
            cost.map(|c| c > budget).unwrap_or(false)
        };
        let alerts: Vec<Json> = arr(&field(&raw, "alerts"))
            .into_iter()
            .filter(|x| x.truthy())
            .map(|x| s(x.py_str()))
            .collect();
        let free_over: Vec<Json> = arr(&field(&raw, "free_over"))
            .into_iter()
            .filter(|x| x.truthy())
            .map(|x| s(x.py_str()))
            .collect();
        let error = match field(&raw, "error") {
            Json::Str(t) if !t.is_empty() => Some(t),
            _ => None,
        };
        let checked_at = match field(&raw, "checked_at") {
            Json::Str(t) => Some(t),
            _ => None,
        };
        if let Some(t) = &checked_at {
            checked_times.push(t.clone());
        }
        let status = if error.is_some() {
            "error"
        } else if !alerts.is_empty() || !free_over.is_empty() || over_budget {
            "alert"
        } else if checked_at.is_some() {
            "ok"
        } else {
            "unknown"
        };
        let currency = field(&raw, "currency");
        accounts.push(obj(vec![
            ("profile", profile.clone()),
            ("label", label),
            ("mtd_cost", opt_num(cost.map(round4))),
            ("previous_cost", opt_num(previous.map(round4))),
            ("delta", opt_num(delta.map(round4))),
            (
                "currency",
                if currency.truthy() { currency } else { s("SGD") },
            ),
            ("budget", Json::Float(budget)),
            ("over_budget", Json::Bool(over_budget)),
            ("status", s(status)),
            (
                "checked_at",
                match checked_at {
                    Some(t) => s(t),
                    None => Json::Null,
                },
            ),
            (
                "error",
                match error {
                    Some(t) => s(t),
                    None => Json::Null,
                },
            ),
            ("alerts", Json::Arr(alerts)),
            ("free_over", Json::Arr(free_over)),
            ("paid_running_count", field(&raw, "paid_running_count")),
            ("uncertain_count", field(&raw, "uncertain_count")),
            ("home_region", field(&raw, "home_region")),
            ("stopped_count", field(&raw, "stopped_count")),
            ("stop_error_count", field(&raw, "stop_error_count")),
            ("source", field(&raw, "source")),
        ]));
    }
    let meta = field(&state, "_meta");
    let meta = if matches!(meta, Json::Obj(_)) {
        meta
    } else {
        Json::Obj(Vec::new())
    };
    let last_checked_at = match field(&meta, "last_checked_at") {
        Json::Str(t) => Some(t),
        _ => checked_times.into_iter().max(),
    };
    let history: Vec<Json> = alert_history(&state)
        .into_iter()
        .rev()
        .map(|item| {
            obj(vec![
                ("at", field(&item, "at")),
                ("profile", field(&item, "profile")),
                ("label", field(&item, "label")),
                ("kind", field(&item, "kind")),
                ("message", field(&item, "message")),
            ])
        })
        .collect();
    Ok(obj(vec![
        ("schedule_time", s("08:00")),
        ("timezone", s("Asia/Shanghai")),
        ("budget", Json::Float(BUDGET_SGD)),
        (
            "last_checked_at",
            match last_checked_at {
                Some(t) => s(t),
                None => Json::Null,
            },
        ),
        ("last_source", field(&meta, "last_source")),
        ("accounts", Json::Arr(accounts)),
        ("alerts", Json::Arr(history)),
    ]))
}

fn build_state(req: &Json) -> OpResult {
    let checked_at = match req.get("checked_at") {
        Some(Json::Str(t)) => t.clone(),
        _ => return Err(err("checked_at 必填（ISO-8601 字符串）")),
    };
    let prev_state_raw = field(req, "prev_state");
    let prev_state = if matches!(prev_state_raw, Json::Obj(_)) {
        prev_state_raw
    } else {
        Json::Obj(Vec::new())
    };
    let results = arr(&field(req, "results"));
    let alert_records = arr(&field(req, "alert_records"));
    let manual = field(req, "manual").truthy();
    let profile_names: Vec<Json> = if req.get("profiles").is_some()
        && !matches!(field(req, "profiles"), Json::Null)
    {
        arr(&field(req, "profiles"))
    } else {
        results.iter().map(|r| field(r, "profile")).collect()
    };
    let mut alerts_by_profile: Vec<(String, Vec<Json>)> = Vec::new();
    for record in &alert_records {
        if let Json::Str(key) = field(record, "profile") {
            let message = field(record, "message");
            if let Some(slot) = alerts_by_profile.iter_mut().find(|(k, _)| *k == key) {
                slot.1.push(message);
            } else {
                alerts_by_profile.push((key, vec![message]));
            }
        }
    }
    let alerts_for = |profile: &Json| -> Vec<Json> {
        if let Json::Str(key) = profile {
            for (k, v) in &alerts_by_profile {
                if k == key {
                    return v.clone();
                }
            }
        }
        Vec::new()
    };
    let mut new_state = Json::Obj(Vec::new());
    for profile in &profile_names {
        if let Json::Str(key) = profile {
            let old = field(&prev_state, key);
            if matches!(old, Json::Obj(_)) {
                set_field(&mut new_state, key, old);
            }
        }
    }
    for res in &results {
        let profile = field(res, "profile");
        let key = match &profile {
            Json::Str(k) if !k.is_empty() => k.clone(),
            _ => continue,
        };
        let old_raw = field(&prev_state, &key);
        let old = if matches!(old_raw, Json::Obj(_)) {
            old_raw
        } else {
            Json::Obj(Vec::new())
        };
        let error = field(res, "error");
        if error.truthy() {
            let mut snapshot = old.clone();
            set_field(&mut snapshot, "checked_at", s(checked_at.clone()));
            set_field(&mut snapshot, "error", s(error.py_str()));
            set_field(&mut snapshot, "status", s("error"));
            set_field(
                &mut snapshot,
                "alerts",
                Json::Arr(alerts_for(&profile)),
            );
            set_field(
                &mut snapshot,
                "source",
                s(if manual { "manual" } else { "scheduled" }),
            );
            set_field(&mut new_state, &key, snapshot);
            continue;
        }
        let previous = billing_number(&field(&old, "mtd_cost"));
        let cost = round4(to_float(&field(res, "mtd_cost")));
        let budget = billing_number(&field(res, "budget")).unwrap_or(BUDGET_SGD);
        let account_alerts = alerts_for(&profile);
        let free_over: Vec<Json> = arr(&field(res, "free_over"))
            .into_iter()
            .map(|x| s(x.py_str()))
            .collect();
        let over_budget = match res.get("over_budget") {
            Some(v) => v.truthy(),
            None => cost > budget,
        };
        let status = if !account_alerts.is_empty() || !free_over.is_empty() || over_budget {
            "alert"
        } else {
            "ok"
        };
        let currency = field(res, "currency");
        let snapshot = obj(vec![
            ("mtd_cost", Json::Float(cost)),
            ("previous_cost", opt_num(previous)),
            (
                "delta",
                opt_num(previous.map(|p| round4(cost - p))),
            ),
            (
                "currency",
                if currency.truthy() { currency } else { s("SGD") },
            ),
            ("budget", Json::Float(budget)),
            ("over_budget", Json::Bool(over_budget)),
            ("checked_at", s(checked_at.clone())),
            ("error", Json::Null),
            ("status", s(status)),
            ("alerts", Json::Arr(account_alerts)),
            ("free_over", Json::Arr(free_over)),
            (
                "paid_running_count",
                Json::Int(arr(&field(res, "paid_running")).len() as i64),
            ),
            (
                "uncertain_count",
                Json::Int(arr(&field(res, "uncertain")).len() as i64),
            ),
            ("home_region", field(res, "home_region")),
            (
                "stopped_count",
                Json::Int(arr(&field(res, "stopped")).len() as i64),
            ),
            (
                "stop_error_count",
                Json::Int(arr(&field(res, "stop_errors")).len() as i64),
            ),
            ("a1_ocpus", field(res, "a1_ocpus")),
            ("a1_mem", field(res, "a1_mem")),
            ("e2_count", field(res, "e2_count")),
            (
                "source",
                s(if manual { "manual" } else { "scheduled" }),
            ),
        ]);
        set_field(&mut new_state, &key, snapshot);
    }
    let mut history = alert_history(&prev_state);
    history.extend(alert_records.iter().cloned());
    let kept: Vec<Json> = history
        .into_iter()
        .rev()
        .take(ALERT_HISTORY_LIMIT)
        .collect::<Vec<_>>()
        .into_iter()
        .rev()
        .collect();
    set_field(
        &mut new_state,
        "_meta",
        obj(vec![
            ("last_checked_at", s(checked_at)),
            (
                "last_source",
                s(if manual { "manual" } else { "scheduled" }),
            ),
            (
                "last_alert_count",
                Json::Int(alert_records.len() as i64),
            ),
            ("alerts", Json::Arr(kept)),
        ]),
    );
    Ok(obj(vec![("state", new_state)]))
}

// ---------- dispatch ----------

pub fn dispatch(op: &str, req: &Json) -> OpResult {
    match op {
        "clean_region" => Ok(obj(vec![(
            "region",
            match clean_region(&field(req, "value")) {
                Some(r) => s(r),
                None => Json::Null,
            },
        )])),
        "cross_region_reason" => {
            let (reason, reason_en) = cross_region_reason(
                &field(req, "shape").py_str(),
                &field(req, "region").py_str(),
                &field(req, "home_region").py_str(),
                field(req, "over_quota").truthy(),
            );
            Ok(obj(vec![
                ("reason", s(reason)),
                ("reason_en", s(reason_en)),
            ]))
        }
        "unknown_home_reason" => {
            let (reason, reason_en) = unknown_home_reason(
                &field(req, "shape").py_str(),
                &field(req, "region").py_str(),
            );
            Ok(obj(vec![
                ("reason", s(reason)),
                ("reason_en", s(reason_en)),
            ]))
        }
        "is_protected_instance" => {
            let by = is_protected(&field(req, "instance"));
            Ok(obj(vec![
                ("protected", Json::Bool(by.is_some())),
                (
                    "by",
                    match by {
                        Some(b) => s(b),
                        None => Json::Null,
                    },
                ),
            ]))
        }
        "month_bounds" => month_bounds(req),
        "parse_mtd_cost" => {
            let mut total = 0.0f64;
            let mut currency = "SGD".to_string();
            for item in arr(&field(req, "items")) {
                if !matches!(item, Json::Obj(_)) {
                    return Err(err("items 条目必须是对象"));
                }
                let raw = field(&item, "computed-amount");
                let amount = if matches!(raw, Json::Null)
                    || matches!(&raw, Json::Str(t) if t.is_empty())
                {
                    0.0
                } else if matches!(raw, Json::Bool(_)) {
                    return Err(err(format!(
                        "computed-amount 异常：{}",
                        py_repr(&raw)
                    )));
                } else {
                    match py_float_parse(&raw) {
                        Some(n) if n.is_finite() => n,
                        _ => {
                            return Err(err(format!(
                                "computed-amount 异常：{}",
                                py_repr(&raw)
                            )))
                        }
                    }
                };
                total += amount;
                let cur = field(&item, "currency");
                if cur.truthy() {
                    match &cur {
                        Json::Str(t) => {
                            let trimmed = t.trim();
                            if !trimmed.is_empty() {
                                currency = trimmed.to_string();
                            }
                        }
                        _ => return Err(err("currency 必须是字符串")),
                    }
                }
            }
            Ok(obj(vec![
                ("total", Json::Float(total)),
                ("currency", s(currency)),
            ]))
        }
        "parse_daily_costs" => {
            let now = require_now(req)?;
            let (start, end) = month_bounds_dt(req)?;
            let mut by_day: Vec<(String, f64)> = Vec::new();
            for item in arr(&field(req, "items")) {
                let started = field(&item, "time-usage-started");
                let started = if started.truthy() {
                    match &started {
                        Json::Str(t) => t.clone(),
                        _ => return Err(err("time-usage-started 必须是字符串")),
                    }
                } else {
                    String::new()
                };
                let day: String = started.chars().take(10).collect();
                if day.chars().count() != 10 {
                    continue;
                }
                let amount = to_float(&field(&item, "computed-amount"));
                if let Some(slot) = by_day.iter_mut().find(|(k, _)| *k == day) {
                    slot.1 += amount;
                } else {
                    by_day.push((day, amount));
                }
            }
            let current_start = Dt { d: 1, h: 0, mi: 0, sec: 0, ..now };
            let last = if start == current_start {
                Dt { h: 0, mi: 0, sec: 0, ..now }
            } else {
                end.add_days(-1)
            };
            let mut daily: Vec<Json> = Vec::new();
            let mut day = start;
            while day <= last {
                let key = day.fmt_date();
                let amount = by_day
                    .iter()
                    .find(|(k, _)| *k == key)
                    .map(|(_, v)| *v)
                    .unwrap_or(0.0);
                daily.push(obj(vec![
                    ("date", s(key)),
                    ("amount", Json::Float(round4(amount))),
                ]));
                day = day.add_days(1);
            }
            Ok(obj(vec![("daily", Json::Arr(daily))]))
        }
        "usage_time_window" => {
            let now = require_now(req)?;
            let months = match req.get("months") {
                Some(v) => v.py_int().unwrap_or(3),
                None => 3,
            };
            let end = Dt { h: 0, mi: 0, sec: 0, ..now };
            let start = end.add_days(-30 * months);
            Ok(obj(vec![
                ("start", s(start.fmt())),
                ("end", s(end.fmt())),
            ]))
        }
        "usage_currency" => {
            let fallback = field(req, "fallback");
            let fallback = if matches!(fallback, Json::Str(_)) {
                fallback.py_str()
            } else {
                String::new()
            };
            Ok(obj(vec![(
                "currency",
                s(usage_currency(&arr(&field(req, "items")), &fallback)),
            )]))
        }
        "usage_total" => {
            let items = arr(&field(req, "items"));
            let total: f64 = items
                .iter()
                .map(|i| to_float(&field(i, "computed-amount")))
                .sum();
            Ok(obj(vec![
                ("empty", Json::Bool(items.is_empty())),
                ("total", Json::Float(total)),
                ("currency", s(usage_currency(&items, ""))),
            ]))
        }
        "six_months_start" => {
            let now = require_now(req)?;
            let (mut year, mut mon) = (now.y, now.mo - 5);
            while mon <= 0 {
                mon += 12;
                year -= 1;
            }
            let start = Dt { y: year, mo: mon, d: 1, h: 0, mi: 0, sec: 0 };
            Ok(obj(vec![("start", s(start.fmt()))]))
        }
        "to_float" => Ok(obj(vec![(
            "value",
            Json::Float(to_float(&field(req, "value"))),
        )])),
        "normalize_invoices" => {
            let invoices = normalize_invoices(&arr(&field(req, "items")));
            let has_unpaid = invoices
                .iter()
                .any(|i| matches!(field(i, "unpaid"), Json::Bool(true)));
            Ok(obj(vec![
                ("invoices", Json::Arr(invoices)),
                ("has_unpaid", Json::Bool(has_unpaid)),
            ]))
        }
        "is_invoice_unpaid" => Ok(obj(vec![(
            "unpaid",
            Json::Bool(is_invoice_unpaid(&field(req, "invoice"))),
        )])),
        "list_subscribed_regions" => {
            let regions: Vec<Json> = arr(&field(req, "data"))
                .into_iter()
                .filter(|r| {
                    field(r, "status").py_str() == "READY"
                        && field(r, "region-name").truthy()
                })
                .map(|r| field(&r, "region-name"))
                .collect();
            Ok(obj(vec![("regions", Json::Arr(regions))]))
        }
        "classify_instances" => classify_instances(req),
        "collect_billing_alert_records" => collect_alert_records(req),
        "fmt_billing_alerts" => {
            let mut lines = vec!["⚠️ Oracle 账单预警：".to_string(), String::new()];
            for alert in arr(&field(req, "alerts")) {
                lines.push(format!("• {}", alert.py_str()));
            }
            Ok(obj(vec![("text", s(lines.join("\n")))]))
        }
        "public_billing_report" => public_report(req),
        "build_billing_state" => build_state(req),
        other => Err((
            "unknown_op".to_string(),
            format!("unknown op: {other}"),
        )),
    }
}
