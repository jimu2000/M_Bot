//! Pure watchdog decision logic, ported from jimu2000/M_Bot (MIT)
//! tgbot/watchdog.py + tgbot/watchdog_auto.py. No execution, install,
//! notification or SSH behavior lives here.

use crate::json::{obj, Json};
use std::collections::HashMap;

fn s(v: &str) -> Json {
    Json::Str(v.to_string())
}
fn opt_str(v: Option<&Json>) -> Option<String> {
    match v {
        Some(Json::Str(text)) => Some(text.clone()),
        _ => None,
    }
}
fn truthy(v: Option<&Json>) -> bool {
    v.map(|j| j.truthy()).unwrap_or(false)
}

/// parse_bark_url: (server, device_key) or (None, None).
pub fn parse_bark_url(url: Option<&str>) -> (Option<String>, Option<String>) {
    let url = match url {
        Some(u) if !u.is_empty() => u.trim(),
        _ => return (None, None),
    };
    // Mirror urllib.parse.urlparse for the shapes that matter here:
    // scheme "://" netloc [path]. Scheme is case-insensitive.
    let Some(idx) = url.find("://") else {
        return (None, None);
    };
    let scheme = url[..idx].to_ascii_lowercase();
    if scheme != "http" && scheme != "https" {
        return (None, None);
    }
    let rest = &url[idx + 3..];
    let (netloc, path) = match rest.find('/') {
        Some(i) => (&rest[..i], &rest[i..]),
        None => (rest, ""),
    };
    // urlparse strips query/fragment from path; netloc ends at ? or # too.
    let netloc = netloc.split(['?', '#']).next().unwrap_or("");
    if netloc.is_empty() {
        return (None, None);
    }
    let path = path.split(['?', '#']).next().unwrap_or("");
    let trimmed = path.trim_matches('/');
    if trimmed.is_empty() {
        return (None, None);
    }
    let device_key = trimmed.split('/').next().unwrap_or("");
    if device_key.is_empty() {
        return (None, None);
    }
    (
        Some(format!("{scheme}://{netloc}")),
        Some(device_key.to_string()),
    )
}

pub fn bark_settings_for_install(cfg: Option<&Json>) -> Option<(String, String, String)> {
    let url = cfg.and_then(|c| opt_str(c.get("url"))).unwrap_or_default();
    let (server, device_key) = parse_bark_url(Some(&url));
    let enc_key = cfg.and_then(|c| opt_str(c.get("key"))).unwrap_or_default();
    match (server, device_key) {
        (Some(server), Some(device_key)) if enc_key.chars().count() == 32 => {
            Some((server, device_key, enc_key))
        }
        _ => None,
    }
}

/// Defined semantics (SPEC.md): mirror bark_settings_for_install checks.
pub fn validate_watchdog_settings(settings: Option<&Json>) -> Json {
    let url = settings
        .and_then(|c| opt_str(c.get("url")))
        .unwrap_or_default();
    let (server, device_key) = parse_bark_url(Some(&url));
    let enc_key = settings
        .and_then(|c| opt_str(c.get("key")))
        .unwrap_or_default();
    let mut errors: Vec<Json> = Vec::new();
    if server.is_none() {
        errors.push(s("bark_url_invalid"));
    } else if device_key.is_none() {
        errors.push(s("bark_device_key_missing"));
    }
    let enc_len = enc_key.chars().count();
    if enc_len != 32 {
        errors.push(s("bark_enc_key_length"));
    }
    obj(vec![
        ("valid", Json::Bool(errors.is_empty())),
        ("errors", Json::Arr(errors)),
        (
            "server",
            server.map(Json::Str).unwrap_or(Json::Null),
        ),
        (
            "device_key",
            device_key.map(Json::Str).unwrap_or(Json::Null),
        ),
        ("enc_key_length", Json::Int(enc_len as i64)),
    ])
}

pub fn parse_probe_output(text: Option<&str>) -> Json {
    let mut installed = false;
    let mut auto = false;
    let mut cron = false;
    let mut timer = false;
    let mut systemd_available = false;
    let mut disabled = false;
    let mut security_installed = false;
    let mut security_cron = false;
    let mut security_timer = false;
    let mut selfheal_installed = false;
    let mut sha256 = String::new();
    let mut security_sha256 = String::new();
    let mut selfheal_sha256 = String::new();
    let mut integrity_ok = false;
    let mut tampered = false;
    let mut network_conflict = false;
    let mut old_ultimate_cron = false;
    let mut mode: Option<i64> = None;
    let mut tripped = false;
    let mut limited = false;

    if let Some(text) = text.filter(|t| !t.is_empty()) {
        let mut values: HashMap<String, String> = HashMap::new();
        for line in text.lines() {
            let line = line.trim();
            if let Some((key, val)) = line.split_once('=') {
                values.insert(key.trim().to_string(), val.trim().to_string());
            }
        }
        let flag = |key: &str| values.get(key).map(|v| v == "1").unwrap_or(false);
        installed = flag("SCRIPT");
        auto = flag("AUTO");
        cron = flag("CRON");
        timer = flag("TIMER");
        systemd_available = flag("SYSTEMD");
        disabled = flag("DISABLED");
        security_installed = flag("SECURITY");
        security_cron = flag("SECURITY_CRON");
        security_timer = flag("SECURITY_TIMER");
        selfheal_installed = flag("SELFHEAL");
        let pairs = [
            ("SHA", "BASE_SHA"),
            ("SECURITY_SHA", "BASE_SECURITY_SHA"),
            ("SELFHEAL_SHA", "BASE_SELFHEAL_SHA"),
        ];
        let mut integrity = true;
        for (i, (sha_key, base_key)) in pairs.iter().enumerate() {
            let sha = values.get(*sha_key).cloned().unwrap_or_default();
            let base = values.get(*base_key).cloned().unwrap_or_default();
            match i {
                0 => sha256 = sha.clone(),
                1 => security_sha256 = sha.clone(),
                _ => selfheal_sha256 = sha.clone(),
            }
            if base.is_empty() || sha != base {
                integrity = false;
            }
            if !base.is_empty() && sha != base {
                tampered = true;
            }
        }
        integrity_ok = integrity;
        old_ultimate_cron = flag("OLD_ULTIMATE_CRON");
        network_conflict = (flag("NET_DHCP") && flag("NET_INET6_STATIC"))
            || (flag("NET_DHCP") && flag("NET_NETWORKING_FAILED") && !flag("NET_DHCPCD"));
        if let Some(m) = values.get("MODE") {
            if !m.is_empty() && m.chars().all(|c| c.is_ascii_digit()) {
                mode = m.parse::<i64>().ok();
            }
        }
        tripped = flag("TRIPPED");
        limited = flag("LIMITED");
    }

    let enabled = installed && !disabled && (cron || timer);
    let dual_ok = cron
        && security_cron
        && (!systemd_available || (timer && security_timer));
    let degraded = enabled && (!dual_ok || !systemd_available);
    let healthy = installed
        && auto
        && enabled
        && security_installed
        && selfheal_installed
        && dual_ok
        && integrity_ok;

    obj(vec![
        ("installed", Json::Bool(installed)),
        ("auto", Json::Bool(auto)),
        ("enabled", Json::Bool(enabled)),
        (
            "mode",
            mode.map(Json::Int).unwrap_or(Json::Null),
        ),
        ("tripped", Json::Bool(tripped)),
        ("limited", Json::Bool(limited)),
        ("cron", Json::Bool(cron)),
        ("timer", Json::Bool(timer)),
        ("systemd_available", Json::Bool(systemd_available)),
        ("disabled", Json::Bool(disabled)),
        ("security_installed", Json::Bool(security_installed)),
        ("security_cron", Json::Bool(security_cron)),
        ("security_timer", Json::Bool(security_timer)),
        ("selfheal_installed", Json::Bool(selfheal_installed)),
        ("integrity_ok", Json::Bool(integrity_ok)),
        ("tampered", Json::Bool(tampered)),
        ("degraded", Json::Bool(degraded)),
        ("healthy", Json::Bool(healthy)),
        ("sha256", s(&sha256)),
        ("security_sha256", s(&security_sha256)),
        ("selfheal_sha256", s(&selfheal_sha256)),
        ("network_conflict", Json::Bool(network_conflict)),
        ("old_ultimate_cron", Json::Bool(old_ultimate_cron)),
    ])
}

fn status_get<'a>(status: Option<&'a Json>, key: &str) -> Option<&'a Json> {
    status.and_then(|st| st.get(key))
}
fn status_flag(status: Option<&Json>, key: &str) -> bool {
    truthy(status_get(status, key))
}
fn status_empty(status: Option<&Json>) -> bool {
    match status {
        None | Some(Json::Null) => true,
        Some(Json::Obj(pairs)) => pairs.is_empty(),
        Some(other) => !other.truthy(),
    }
}

pub fn guard_status_label(
    status: Option<&Json>,
    lang: &str,
    auto_state: Option<&str>,
    auto_error: Option<&str>,
) -> String {
    let en = lang == "en";
    if auto_state == Some("installing") && !status_flag(status, "enabled") {
        return if en {
            "Watchdog: auto-installing…".into()
        } else {
            "看门狗：自动安装中…".into()
        };
    }
    if auto_state == Some("failed") && !status_flag(status, "enabled") {
        let reason = auto_error.unwrap_or("").trim();
        return if en {
            if reason.is_empty() {
                "Watchdog: auto-install failed".into()
            } else {
                format!("Watchdog: auto-install failed ({reason})")
            }
        } else if reason.is_empty() {
            "看门狗：自动安装失败".into()
        } else {
            format!("看门狗：自动安装失败（{reason}）")
        };
    }
    if status_empty(status) {
        return if en {
            "Watchdog: unknown (SSH unreachable)".into()
        } else {
            "看门狗：未知（SSH 连不上）".into()
        };
    }
    if status_flag(status, "tampered") {
        return if en {
            "Watchdog: script tampered (hash mismatch), reinstall advised".into()
        } else {
            "看门狗：脚本被篡改（哈希不一致），请一键重装".into()
        };
    }
    if !status_flag(status, "installed") {
        return if en {
            "Watchdog: not installed".into()
        } else {
            "看门狗：未安装".into()
        };
    }
    if status_flag(status, "tripped") {
        return if en {
            "Watchdog: circuit breaker tripped!".into()
        } else {
            "看门狗：已熔断断网！".into()
        };
    }
    if status_flag(status, "limited") {
        return if en {
            "Watchdog: rate-limiting".into()
        } else {
            "看门狗：限速中".into()
        };
    }
    if status_flag(status, "disabled") {
        return if en {
            "Watchdog: disabled by user".into()
        } else {
            "看门狗：已关闭（用户主动关闭）".into()
        };
    }
    if !status_flag(status, "enabled") {
        return if en {
            "Watchdog: installed, not enabled".into()
        } else {
            "看门狗：已安装，未开启".into()
        };
    }
    let mode = status_get(status, "mode").and_then(|m| m.py_int());
    if en {
        let mode_text = match mode {
            Some(0) => "block mode",
            Some(1) => "rate-limit mode",
            _ => "enabled",
        };
        let mut label = format!("Watchdog: enabled ({mode_text})");
        if status_flag(status, "degraded") {
            label += ", degraded trigger (cron/timer incomplete)";
        }
        label
    } else {
        let mode_text = match mode {
            Some(0) => "阻断模式",
            Some(1) => "限速模式",
            _ => "已开启",
        };
        let mut label = format!("看门狗：已开启（{mode_text}）");
        if status_flag(status, "degraded") {
            label += "，触发降级（cron/timer 不全）";
        }
        label
    }
}

/// Regex ^BARK_(?:ENC_)?KEY\s*=\s*["']([^"']+)["'] without a regex crate.
fn match_key_line(line: &str) -> Option<String> {
    let rest = line.strip_prefix("BARK_")?;
    let rest = rest.strip_prefix("ENC_").unwrap_or(rest);
    let rest = rest.strip_prefix("KEY")?;
    let rest = rest.trim_start_matches(|c: char| c.is_whitespace());
    let rest = rest.strip_prefix('=')?;
    let rest = rest.trim_start_matches(|c: char| c.is_whitespace());
    let mut chars = rest.chars();
    let quote = chars.next()?;
    if quote != '"' && quote != '\'' {
        return None;
    }
    let inner = chars.as_str();
    let end = inner.find(['"', '\''])?;
    if end == 0 {
        return None;
    }
    Some(inner[..end].to_string())
}

pub fn parse_extracted_keys(text: Option<&str>) -> (String, String) {
    let mut device_key = String::new();
    let mut enc_key = String::new();
    for line in text.unwrap_or("").lines() {
        let line = line.trim();
        if line.starts_with("BARK_ENC_KEY") {
            if let Some(m) = match_key_line(line) {
                enc_key = m;
            }
        } else if line.starts_with("BARK_KEY") {
            if let Some(m) = match_key_line(line) {
                device_key = m;
            }
        }
    }
    if device_key == "xxxxxxxxx" || device_key == "xxxxxxxx" {
        device_key.clear();
    }
    if enc_key == "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" {
        enc_key.clear();
    }
    (device_key, enc_key)
}

pub fn status_labels(record: Option<&Json>, probe: Option<&Json>) -> Json {
    let state = opt_str(record.and_then(|r| r.get("state")));
    let error = record.and_then(|r| r.get("error")).cloned().unwrap_or(Json::Null);
    let error_str = opt_str(Some(&error));
    if let Some(probe) = probe.filter(|p| !matches!(p, Json::Null)) {
        let out_state = if status_flag(Some(probe), "enabled") {
            s("enabled")
        } else {
            state.clone().map(Json::Str).unwrap_or(Json::Null)
        };
        return obj(vec![
            ("state", out_state),
            (
                "label_zh",
                s(&guard_status_label(
                    Some(probe),
                    "zh",
                    state.as_deref(),
                    error_str.as_deref(),
                )),
            ),
            (
                "label_en",
                s(&guard_status_label(
                    Some(probe),
                    "en",
                    state.as_deref(),
                    error_str.as_deref(),
                )),
            ),
            ("error", error),
        ]);
    }
    match state.as_deref() {
        Some("enabled") => obj(vec![
            ("state", s("enabled")),
            ("error", Json::Null),
            ("label_zh", s("看门狗：已开启")),
            ("label_en", s("Watchdog: enabled")),
        ]),
        Some("disabled") => obj(vec![
            ("state", s("disabled")),
            ("error", Json::Null),
            ("label_zh", s("看门狗：已关闭（用户主动关闭）")),
            ("label_en", s("Watchdog: disabled by user")),
        ]),
        Some(st @ ("installing" | "failed")) => obj(vec![
            ("state", s(st)),
            ("error", error),
            (
                "label_zh",
                s(&guard_status_label(None, "zh", Some(st), error_str.as_deref())),
            ),
            (
                "label_en",
                s(&guard_status_label(None, "en", Some(st), error_str.as_deref())),
            ),
        ]),
        _ => obj(vec![
            ("state", Json::Null),
            ("error", Json::Null),
            ("label_zh", s("看门狗：未检测")),
            ("label_en", s("Watchdog: not checked")),
        ]),
    }
}

/// Days since civil epoch (Howard Hinnant's algorithm).
fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

/// Parse ISO-8601 like Python datetime.fromisoformat for the shapes
/// record_status writes (offset-aware). Naive values are treated as
/// UTC here; Python would use local time (documented in SPEC.md).
pub fn parse_iso8601_ts(text: &str) -> Option<f64> {
    let text = text.trim();
    let (date, rest) = text.split_once(['T', ' '])?;
    let mut dp = date.split('-');
    let year: i64 = dp.next()?.parse().ok()?;
    let month: i64 = dp.next()?.parse().ok()?;
    let day: i64 = dp.next()?.parse().ok()?;
    if dp.next().is_some() || !(1..=12).contains(&month) || !(1..=31).contains(&day) {
        return None;
    }
    let (time_part, offset_secs) = if let Some(t) = rest.strip_suffix('Z') {
        (t, 0i64)
    } else if let Some(idx) = rest.rfind(['+', '-']) {
        if idx == 0 {
            (rest, 0)
        } else {
            let (t, off) = rest.split_at(idx);
            let sign = if off.starts_with('-') { -1 } else { 1 };
            let off = &off[1..];
            let (oh, om) = match off.split_once(':') {
                Some((h, m)) => (h.parse::<i64>().ok()?, m.parse::<i64>().ok()?),
                None => (off.parse::<i64>().ok()?, 0),
            };
            (t, sign * (oh * 3600 + om * 60))
        }
    } else {
        (rest, 0)
    };
    let mut tp = time_part.split(':');
    let hour: i64 = tp.next()?.parse().ok()?;
    let minute: i64 = tp.next().unwrap_or("0").parse().ok()?;
    let sec_str = tp.next().unwrap_or("0");
    let second: f64 = sec_str.parse().ok()?;
    if tp.next().is_some() || hour > 23 || minute > 59 || second >= 60.0 {
        return None;
    }
    let days = days_from_civil(year, month, day);
    Some(
        (days * 86400 + hour * 3600 + minute * 60 - offset_secs) as f64 + second,
    )
}

pub const NOTIFY_COOLDOWN_SECONDS: f64 = 3600.0;

pub fn should_notify_failure(
    record: Option<&Json>,
    error: Option<&str>,
    now_ts: Option<f64>,
) -> bool {
    let record = match record {
        Some(r) if r.truthy() => r,
        _ => return true,
    };
    let signature = opt_str(record.get("notify_signature"));
    if signature.as_deref() != Some(error.unwrap_or("")) {
        // Python compares record.get(...) != (error or ""); a missing
        // signature (None) never equals a string.
        return true;
    }
    let last = match opt_str(record.get("last_notified_at")) {
        Some(l) if !l.is_empty() => l,
        _ => return true,
    };
    let last_ts = match parse_iso8601_ts(&last) {
        Some(ts) => ts,
        None => return true,
    };
    let now = now_ts.unwrap_or_else(|| {
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_secs_f64())
            .unwrap_or(0.0)
    });
    now - last_ts >= NOTIFY_COOLDOWN_SECONDS
}

pub fn evaluate_probe(status: Option<&Json>) -> Vec<String> {
    if status_empty(status) || status_flag(status, "disabled") {
        return Vec::new();
    }
    let mut issues: Vec<String> = Vec::new();
    if !status_flag(status, "installed") {
        issues.push("流量看门狗未安装".into());
    }
    if status_flag(status, "tampered") {
        issues.push("守卫脚本哈希与基线不一致（疑似被篡改）".into());
    } else if status_flag(status, "installed") && !status_flag(status, "integrity_ok") {
        issues.push("守卫脚本完整性基线缺失".into());
    }
    if status_flag(status, "installed") && !status_flag(status, "cron") {
        issues.push("流量看门狗 cron 条目缺失".into());
    }
    if !status_flag(status, "security_installed") {
        issues.push("安全守护未安装".into());
    } else if !status_flag(status, "security_cron") {
        issues.push("安全守护 cron 条目缺失".into());
    }
    if status_flag(status, "systemd_available") {
        if status_flag(status, "installed") && !status_flag(status, "timer") {
            issues.push("流量看门狗 systemd timer 未启用".into());
        }
        if status_flag(status, "security_installed") && !status_flag(status, "security_timer") {
            issues.push("安全守护 systemd timer 未启用".into());
        }
    }
    if !status_flag(status, "selfheal_installed") {
        issues.push("防篡改自愈脚本未安装".into());
    }
    if status_flag(status, "network_conflict") {
        issues.push(
            "网络配置冲突（inet dhcp + inet6 static，DHCP 租约到期会失联）：可在实例详情一键改 inet6 auto"
                .into(),
        );
    }
    issues
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bark_url_official_and_bad() {
        assert_eq!(
            parse_bark_url(Some("https://api.day.app/abc123/")),
            (Some("https://api.day.app".into()), Some("abc123".into()))
        );
        assert_eq!(parse_bark_url(Some("")), (None, None));
        assert_eq!(parse_bark_url(Some("https://api.day.app/")), (None, None));
        assert_eq!(parse_bark_url(Some("not-a-url")), (None, None));
    }

    #[test]
    fn probe_healthy_and_tampered() {
        let healthy = parse_probe_output(Some(
            "SCRIPT=1\nAUTO=1\nCRON=1\nSYSTEMD=1\nTIMER=1\nSECURITY=1\n\
             SECURITY_CRON=1\nSECURITY_TIMER=1\nSELFHEAL=1\nSHA=a\nBASE_SHA=a\n\
             SECURITY_SHA=b\nBASE_SECURITY_SHA=b\nSELFHEAL_SHA=c\n\
             BASE_SELFHEAL_SHA=c\nMODE=0\n",
        ));
        assert_eq!(healthy.get("healthy"), Some(&Json::Bool(true)));
        let tampered = parse_probe_output(Some("SCRIPT=1\nSHA=x\nBASE_SHA=y\n"));
        assert_eq!(tampered.get("tampered"), Some(&Json::Bool(true)));
        assert_eq!(tampered.get("integrity_ok"), Some(&Json::Bool(false)));
    }

    #[test]
    fn labels_and_keys() {
        assert_eq!(guard_status_label(None, "zh", None, None), "看门狗：未知（SSH 连不上）");
        assert_eq!(
            parse_extracted_keys(Some("BARK_KEY = \"devkey123\"\nBARK_ENC_KEY = 'enc456'\n")),
            ("devkey123".into(), "enc456".into())
        );
        assert_eq!(
            parse_extracted_keys(Some("BARK_KEY = \"xxxxxxxxx\"\n")),
            (String::new(), String::new())
        );
    }

    #[test]
    fn iso8601_and_cooldown() {
        assert_eq!(parse_iso8601_ts("1970-01-01T00:00:00+00:00"), Some(0.0));
        assert_eq!(parse_iso8601_ts("1970-01-01T08:00:00+08:00"), Some(0.0));
        assert_eq!(parse_iso8601_ts("garbage"), None);
        let record = obj(vec![
            ("notify_signature", s("boom")),
            ("last_notified_at", s("2026-12-24T00:00:00+00:00")),
        ]);
        let base = parse_iso8601_ts("2026-12-24T00:00:00+00:00").unwrap();
        assert!(!should_notify_failure(Some(&record), Some("boom"), Some(base + 60.0)));
        assert!(should_notify_failure(Some(&record), Some("boom"), Some(base + 3600.0)));
        assert!(should_notify_failure(Some(&record), Some("other"), Some(base + 60.0)));
    }

    #[test]
    fn evaluate_and_validate() {
        assert!(evaluate_probe(None).is_empty());
        let issues = evaluate_probe(Some(&obj(vec![("installed", Json::Bool(false))])));
        assert!(issues.iter().any(|i| i == "流量看门狗未安装"));
        let ok = validate_watchdog_settings(Some(&obj(vec![
            ("url", s("https://api.day.app/devkey/")),
            ("key", s(&"a".repeat(32))),
        ])));
        assert_eq!(ok.get("valid"), Some(&Json::Bool(true)));
    }
}
