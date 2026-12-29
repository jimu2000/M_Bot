//! oci-readonly: OCI read-only external-call pure logic (batch 4).
//! Bridge envelope on stdin: {"schema_version":1,"op":...,"input":{...}}
//! Stdout: {"schema_version":1,"op":...,"ok":true,"result":{...}} or
//! {"schema_version":1,"ok":false,"error":{...}} (op echoed when known),
//! with exit 2 on envelope/parse failure so Python falls back.
//! Envelope shape matches rust_bridge.py P2-2 (schema_version + op echo,
//! keys subset of {ok,result,schema_version,op} on success).
//! std-only, no network, no key material, no signing, no sending.

mod json;
mod oci;

use json::{obj, Json};
use std::io::Read;

const SCHEMA_VERSION: i64 = 1;
const MAX_STDIN_BYTES: u64 = 1024 * 1024;

fn fail(code: &str, message: &str) -> ! {
    fail_op(code, message, None)
}

fn fail_op(code: &str, message: &str, op: Option<&str>) -> ! {
    let mut fields = vec![
        ("schema_version", Json::Int(SCHEMA_VERSION)),
        ("ok", Json::Bool(false)),
    ];
    if let Some(op) = op {
        fields.push(("op", Json::Str(op.to_string())));
    }
    fields.push((
        "error",
        obj(vec![
            ("code", Json::Str(code.to_string())),
            ("message", Json::Str(message.to_string())),
        ]),
    ));
    println!("{}", obj(fields).to_string_compact());
    std::process::exit(2);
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
        fail("input_too_large", "stdin exceeds 1048576 bytes");
    }
    let req = match json::parse(input.trim()) {
        Ok(v) => v,
        Err(e) => fail("parse_error", &e),
    };
    if !matches!(req, Json::Obj(_)) {
        fail("schema_error", "request must be a JSON object");
    }
    match req.get("schema_version") {
        Some(Json::Int(v)) if *v == SCHEMA_VERSION => {}
        _ => fail("schema_error", "schema_version must be 1"),
    }
    let op = match req.get("op") {
        Some(Json::Str(s)) => s.clone(),
        _ => fail("schema_error", "op must be a string"),
    };
    let inp = match req.get("input") {
        Some(v @ Json::Obj(_)) => v.clone(),
        _ => fail_op("schema_error", "input must be an object", Some(&op)),
    };
    let result = match op.as_str() {
        "build_request" => oci::build_request(&inp),
        "signing_material" => oci::signing_material(&inp),
        "parse_response" => oci::parse_response(&inp),
        "pagination_decision" => oci::pagination_decision(&inp),
        other => fail_op(
            "unknown_op",
            &format!("unknown op: {other}"),
            Some(other),
        ),
    };
    let out = obj(vec![
        ("schema_version", Json::Int(SCHEMA_VERSION)),
        ("op", Json::Str(op)),
        ("ok", Json::Bool(true)),
        ("result", result),
    ]);
    println!("{}", out.to_string_compact());
}
