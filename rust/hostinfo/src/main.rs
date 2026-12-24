//! hostinfo-logic: pure os_version + cpu_model parsing logic.
//! JSON stdin -> JSON stdout, schema version 1, std-only.
//! Parse/schema failures print {"ok":false,...} and exit 2 so a
//! Python wrapper can fall back to the reference implementation.

mod hostinfo;
mod json;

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
        Some(Json::Str(s)) => s.clone(),
        _ => fail("schema_error", "op must be a string"),
    };
    match op.as_str() {
        "parse_os_version" => succeed(hostinfo::op_parse_os_version(&req)),
        "parse_cpu_model" => succeed(hostinfo::op_parse_cpu_model(&req)),
        "short_distro_name" => succeed(hostinfo::op_short_distro_name(&req)),
        "parse_host_info" => succeed(hostinfo::op_parse_host_info(&req)),
        "cpu_error_labels" => succeed(hostinfo::op_cpu_error_labels(&req)),
        other => fail("unknown_op", &format!("unknown op: {other}")),
    }
}
