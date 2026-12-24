//! config-core: pure-logic parse/validate binary.
//! Reads one schema-v1 JSON object from stdin:
//!   {"schema_version":1,"config_text":"<M_bot_config.conf text>"}
//! Writes one JSON object to stdout with the parsed config (same shape
//! as mbot_config.load_config's dict), validation issues and `valid`.
//! On schema/JSON error it writes
//! {"schema_version":1,"ok":false,"error":"..."} to stdout, the same
//! message to stderr, and exits 2 so the Python caller falls back.
//! It never reads or writes files and never prints credential values
//! beyond echoing back what the caller itself supplied in config_text.

use std::io::Read;
use std::process::ExitCode;
use config_core::{error_json, json, run};

fn main() -> ExitCode {
    let mut buf = String::new();
    if let Err(e) = std::io::stdin().read_to_string(&mut buf) {
        let msg = format!("failed to read stdin: {e}");
        println!("{}", json::to_string(&error_json(&msg)));
        eprintln!("config-core: {msg}");
        return ExitCode::from(2);
    }
    match run(&buf) {
        Ok(out) => {
            println!("{out}");
            ExitCode::SUCCESS
        }
        Err(msg) => {
            println!("{}", json::to_string(&error_json(&msg)));
            eprintln!("config-core: {msg}");
            ExitCode::from(2)
        }
    }
}
