//! ssh-trust: pure-logic decision binary. One schema-v1 JSON object
//! on stdin -> one JSON decision on stdout. Parse/schema error ->
//! {"schema_version":1,"ok":false,"error":"..."} + stderr + exit 2,
//! so the Python caller falls back to its own logic.

use ssh_trust::{error_json, json, run};
use std::io::Read;
use std::process::ExitCode;

fn main() -> ExitCode {
    let mut buf = String::new();
    // 1 MiB stdin cap (入仓标准): oversized input -> error + exit 2.
    if let Err(e) = std::io::stdin()
        .take(1024 * 1024 + 1)
        .read_to_string(&mut buf)
    {
        let msg = format!("failed to read stdin: {e}");
        println!("{}", json::to_string(&error_json(&msg)));
        eprintln!("ssh-trust: {msg}");
        return ExitCode::from(2);
    }
    if buf.len() > 1024 * 1024 {
        let msg = "stdin exceeds 1 MiB limit".to_string();
        println!("{}", json::to_string(&error_json(&msg)));
        eprintln!("ssh-trust: {msg}");
        return ExitCode::from(2);
    }
    match run(&buf) {
        Ok(out) => {
            println!("{out}");
            ExitCode::SUCCESS
        }
        Err(msg) => {
            println!("{}", json::to_string(&error_json(&msg)));
            eprintln!("ssh-trust: {msg}");
            ExitCode::from(2)
        }
    }
}
