//! notification-decision: pure-logic decision binary.
//! Reads one schema-v1 JSON object from stdin, writes one JSON
//! decision object to stdout. On parse/schema error it writes
//! {"schema_version":1,"ok":false,"error":"..."} to stdout, the same
//! message to stderr, and exits 2 so the Python caller falls back.

use std::io::Read;
use std::process::ExitCode;
use notification_decision::{error_json, json, run};

fn main() -> ExitCode {
    let mut buf = String::new();
    if let Err(e) = std::io::stdin().take(1024 * 1024 + 1).read_to_string(&mut buf) {
        let msg = format!("failed to read stdin: {e}");
        println!("{}", json::to_string(&error_json(&msg)));
        eprintln!("notification-decision: {msg}");
        return ExitCode::from(2);
    }
    if buf.len() > 1024 * 1024 {
        let msg = "stdin exceeds 1MiB limit".to_string();
        println!("{}", json::to_string(&error_json(&msg)));
        eprintln!("notification-decision: {msg}");
        return ExitCode::from(2);
    }
    match run(&buf) {
        Ok(out) => {
            println!("{out}");
            ExitCode::SUCCESS
        }
        Err(msg) => {
            println!("{}", json::to_string(&error_json(&msg)));
            eprintln!("notification-decision: {msg}");
            ExitCode::from(2)
        }
    }
}
