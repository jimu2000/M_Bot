//! state-file: pure-logic state/file-layer binary (schema v1 envelope).
//! Reads one JSON object from stdin (1MiB cap), writes one JSON object to
//! stdout. Errors write the error envelope and exit 2 so Python falls back.
//! This binary performs no file I/O, locking, or execution of its own.
use state_file::{error_json, json, run};
use std::io::Read;
use std::process::ExitCode;

fn main() -> ExitCode {
    let mut buf = String::new();
    if std::io::stdin()
        .take(1024 * 1024 + 1)
        .read_to_string(&mut buf)
        .is_err()
    {
        let msg = "bad_input: failed to read stdin";
        println!("{}", json::to_string(&error_json(msg)));
        eprintln!("state-file: {msg}");
        return ExitCode::from(2);
    }
    if buf.len() > 1024 * 1024 {
        let msg = "bad_input: input exceeds 1MiB";
        println!("{}", json::to_string(&error_json(msg)));
        eprintln!("state-file: {msg}");
        return ExitCode::from(2);
    }
    match run(&buf) {
        Ok(out) => {
            println!("{out}");
            ExitCode::SUCCESS
        }
        Err(msg) => {
            println!("{}", json::to_string(&error_json(&msg)));
            eprintln!("state-file: {msg}");
            ExitCode::from(2)
        }
    }
}
