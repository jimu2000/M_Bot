//! fw-logic: pure firewall/SSH-port/config-validation logic.
//! JSON stdin -> JSON stdout, schema version 1, std-only.
//! Parse/schema failures print {"ok":false,...} and exit 2 so the
//! Python wrapper can fall back to the reference implementation.

mod fw;
mod json;

use json::{obj, Json};
use std::io::Read;

const SCHEMA_VERSION: i64 = 1;
/// Hard cap on stdin size (1 MiB); larger input is rejected before parsing
/// so a hostile/buggy caller cannot exhaust memory via unbounded read.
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

fn main() {
    let mut input = String::new();
    // Read at most MAX_STDIN_BYTES + 1 so oversize is detectable without
    // buffering unbounded input.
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
        Some(Json::Str(s)) => s.clone(),
        _ => fail("schema_error", "op must be a string"),
    };
    match op.as_str() {
        "validate_config" => match fw::validate_rule_input(&req) {
            Ok(rule) => succeed(obj(vec![
                ("valid", Json::Bool(true)),
                ("rule", rule),
            ])),
            Err(message) => succeed(obj(vec![
                ("valid", Json::Bool(false)),
                ("error", Json::Str(message)),
            ])),
        },
        "fw_diff" => {
            let current = match req.get("current") {
                Some(Json::Arr(items)) => items.clone(),
                _ => fail("schema_error", "current must be an array"),
            };
            let desired = match req.get("desired") {
                Some(Json::Arr(items)) => items.clone(),
                _ => fail("schema_error", "desired must be an array"),
            };
            succeed(fw::fw_diff(&current, &desired));
        }
        "ssh_port_candidates" => match fw::ssh_port_decision(&req) {
            Ok(result) => succeed(result),
            Err(message) => fail("invalid_input", &message),
        },
        "normalize_rule" => match req.get("rule") {
            Some(rule @ Json::Obj(_)) => succeed(fw::normalize_rule(rule)),
            _ => fail("schema_error", "rule must be an object"),
        },
        other => fail("unknown_op", &format!("unknown op: {other}")),
    }
}
