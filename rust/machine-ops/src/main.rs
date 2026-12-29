//! machine-ops: pure-logic decision binary (schema v1 stdin/stdout envelope).
//! Reads one JSON object from stdin (1MiB cap), writes one JSON object to
//! stdout. Errors write the error envelope and exit 2 so Python falls back.
//! The error message never echoes input values (a DD password may be in it).
use std::io::Read;
use std::process::ExitCode;

use machine_ops::{error_json, json, run};

fn main() -> ExitCode {
    let mut buf = String::new();
    if std::io::stdin()
        .take(1024 * 1024 + 1)
        .read_to_string(&mut buf)
        .is_err()
    {
        let msg = "bad_input: failed to read stdin";
        println!("{}", json::to_string(&error_json(msg)));
        eprintln!("machine-ops: {msg}");
        return ExitCode::from(2);
    }
    if buf.len() > 1024 * 1024 {
        let msg = "bad_input: input exceeds 1MiB";
        println!("{}", json::to_string(&error_json(msg)));
        eprintln!("machine-ops: {msg}");
        return ExitCode::from(2);
    }
    match run(&buf) {
        Ok(out) => {
            println!("{out}");
            ExitCode::SUCCESS
        }
        Err(msg) => {
            println!("{}", json::to_string(&error_json(&msg)));
            eprintln!("machine-ops: {msg}");
            ExitCode::from(2)
        }
    }
}
