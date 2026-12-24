//! vlog-logic: pure version-check / log-aggregate logic.
//! JSON stdin -> JSON stdout, schema version 1, std-only.
//! Parse/schema failures print {"ok":false,...} and exit 2 so a
//! Python wrapper can fall back to the reference implementation.

mod json;
mod vlog;

use json::{obj, Json};
use std::io::Read;

const SCHEMA_VERSION: i64 = 1;
/// Hard cap on stdin size (1 MiB); larger input is rejected before parsing.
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

fn str_field<'r>(req: &'r Json, key: &str) -> &'r str {
    match req.get(key) {
        Some(Json::Str(s)) => s,
        _ => fail("schema_error", &format!("{key} must be a string")),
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
    let op = str_field(&req, "op").to_string();
    match op.as_str() {
        "version_compare" => {
            let a = str_field(&req, "a").to_string();
            let b = str_field(&req, "b").to_string();
            succeed(vlog::version_compare(&a, &b));
        }
        "version_check" => {
            let current = str_field(&req, "current").to_string();
            let latest = str_field(&req, "latest").to_string();
            succeed(vlog::version_check(&current, &latest));
        }
        "log_aggregate" => {
            let lines = match req.get("lines") {
                Some(Json::Arr(items)) => {
                    let mut out = Vec::with_capacity(items.len());
                    for item in items {
                        match item {
                            Json::Str(s) => out.push(s.clone()),
                            _ => fail("schema_error", "lines must be strings"),
                        }
                    }
                    out
                }
                _ => fail("schema_error", "lines must be an array"),
            };
            succeed(vlog::log_aggregate(&lines));
        }
        other => fail("unknown_op", &format!("unknown op: {other}")),
    }
}
