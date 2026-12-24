//! watchdog-logic: pure watchdog decision logic (shadow module).
//! JSON stdin -> JSON stdout, schema version 1, std-only.
//! Parse/schema failures print {"ok":false,...} and exit 2 so the
//! Python wrapper can fall back to the reference implementation.

mod json;
mod watchdog;

use json::{obj, Json};
use std::io::Read;

const SCHEMA_VERSION: i64 = 1;
const MAX_STDIN_BYTES: u64 = 1024 * 1024;

fn fail(code: &str, message: &str) -> ! {
    let out = obj(vec![
        ("ok", Json::Bool(false)),
        ("version", Json::Int(SCHEMA_VERSION)),
        (
            "error",
            obj(vec![
                ("code", Json::Str(code.to_string())),
                ("message", Json::Str(message.to_string())),
            ]),
        ),
    ]);
    println!("{}", out.to_string_compact());
    std::process::exit(2);
}

fn succeed(result: Json) {
    let out = obj(vec![
        ("ok", Json::Bool(true)),
        ("version", Json::Int(SCHEMA_VERSION)),
        ("result", result),
    ]);
    println!("{}", out.to_string_compact());
}

fn opt_string(req: &Json, key: &str) -> Option<String> {
    match req.get(key) {
        Some(Json::Str(text)) => Some(text.clone()),
        _ => None,
    }
}

fn main() {
    let mut input = String::new();
    if std::io::stdin()
        .take(MAX_STDIN_BYTES + 1)
        .read_to_string(&mut input)
        .is_err()
    {
        fail("read_error", "failed to read stdin");
    }
    if input.len() as u64 > MAX_STDIN_BYTES {
        fail(
            "input_too_large",
            &format!("stdin exceeds {MAX_STDIN_BYTES} bytes"),
        );
    }
    let req = match json::parse(input.trim()) {
        Ok(v) => v,
        Err(e) => fail("parse_error", &e),
    };
    if !matches!(req, Json::Obj(_)) {
        fail("schema_error", "request must be a JSON object");
    }
    match req.get("version") {
        Some(Json::Int(v)) if *v == SCHEMA_VERSION => {}
        _ => fail(
            "schema_error",
            &format!("version must be {SCHEMA_VERSION}"),
        ),
    }
    let op = match req.get("op") {
        Some(Json::Str(text)) => text.clone(),
        _ => fail("schema_error", "op must be a string"),
    };
    match op.as_str() {
        "parse_bark_url" => {
            let url = opt_string(&req, "url");
            let (server, device_key) = watchdog::parse_bark_url(url.as_deref());
            succeed(obj(vec![
                ("server", server.map(Json::Str).unwrap_or(Json::Null)),
                (
                    "device_key",
                    device_key.map(Json::Str).unwrap_or(Json::Null),
                ),
            ]));
        }
        "bark_settings_for_install" => {
            let settings = watchdog::bark_settings_for_install(req.get("bark_cfg"));
            let value = match settings {
                Some((server, device_key, enc_key)) => obj(vec![
                    ("server", Json::Str(server)),
                    ("device_key", Json::Str(device_key)),
                    ("enc_key", Json::Str(enc_key)),
                ]),
                None => Json::Null,
            };
            succeed(obj(vec![("settings", value)]));
        }
        "validate_watchdog_settings" => {
            succeed(watchdog::validate_watchdog_settings(req.get("settings")));
        }
        "parse_probe_output" => {
            let text = opt_string(&req, "text");
            succeed(watchdog::parse_probe_output(text.as_deref()));
        }
        "guard_status_label" => {
            let lang = opt_string(&req, "lang").unwrap_or_else(|| "zh".into());
            let auto_state = opt_string(&req, "auto_state");
            let auto_error = opt_string(&req, "auto_error");
            let label = watchdog::guard_status_label(
                req.get("status"),
                &lang,
                auto_state.as_deref(),
                auto_error.as_deref(),
            );
            succeed(obj(vec![("label", Json::Str(label))]));
        }
        "parse_extracted_keys" => {
            let text = opt_string(&req, "text");
            let (device_key, enc_key) = watchdog::parse_extracted_keys(text.as_deref());
            succeed(obj(vec![
                ("device_key", Json::Str(device_key)),
                ("enc_key", Json::Str(enc_key)),
            ]));
        }
        "status_labels" => {
            succeed(watchdog::status_labels(req.get("record"), req.get("probe")));
        }
        "should_notify_failure" => {
            let error = opt_string(&req, "error");
            let now_ts = match req.get("now_ts") {
                Some(Json::Int(v)) => Some(*v as f64),
                Some(Json::Float(v)) => Some(*v),
                _ => None,
            };
            let should = watchdog::should_notify_failure(
                req.get("record"),
                error.as_deref(),
                now_ts,
            );
            succeed(obj(vec![("should_notify", Json::Bool(should))]));
        }
        "evaluate_probe" => {
            let issues = watchdog::evaluate_probe(req.get("status"));
            succeed(obj(vec![(
                "issues",
                Json::Arr(issues.into_iter().map(Json::Str).collect()),
            )]));
        }
        _ => fail("unknown_op", &format!("unknown op {op}")),
    }
}
