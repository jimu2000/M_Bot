//! NDJSON line loop: one request line on stdin -> one response line on
//! stdout, flushed per request. EOF exits 0. A bad or oversize line
//! gets an error envelope and serving continues (the bridge decides
//! whether to keep using this process or fall back to exec).

use std::io::{self, BufRead, BufReader, Read, Write};

/// Request line cap. The bridge already caps the exec envelope at
/// 1 MiB; the daemon envelope adds module/id, so allow headroom.
const LINE_CAP: usize = 2 * 1024 * 1024;
/// Drain cap for an oversize line: beyond this the stream is treated
/// as unrecoverable and the daemon exits (bridge respawns/falls back).
const DRAIN_CAP: usize = 64 * 1024 * 1024;

fn main() {
    let stdin = io::stdin();
    let mut reader = BufReader::new(stdin.lock());
    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    loop {
        let mut buf: Vec<u8> = Vec::new();
        let n = match reader
            .by_ref()
            .take((LINE_CAP + 2) as u64)
            .read_until(b'\n', &mut buf)
        {
            Ok(n) => n,
            Err(_) => std::process::exit(1),
        };
        if n == 0 {
            break; // EOF: parent closed stdin
        }
        let complete = buf.ends_with(b"\n");
        let (resp, shutdown) = if buf.len() > LINE_CAP {
            if !complete && !drain_line(&mut reader) {
                std::process::exit(1);
            }
            (mbot_daemon::line_too_large(), false)
        } else {
            match std::str::from_utf8(&buf) {
                Ok(line) => mbot_daemon::handle_line(line.trim_end_matches(['\n', '\r'])),
                // invalid UTF-8: same bad_json envelope as empty input
                Err(_) => (mbot_daemon::handle_line("").0, false),
            }
        };
        if out.write_all(resp.as_bytes()).is_err()
            || out.write_all(b"\n").is_err()
            || out.flush().is_err()
        {
            std::process::exit(1); // parent gone / broken pipe
        }
        if shutdown {
            break;
        }
    }
}

/// Discard bytes up to and including the next newline. False when the
/// drain cap is exceeded or on I/O error (stream unrecoverable).
fn drain_line(reader: &mut BufReader<io::StdinLock<'_>>) -> bool {
    let mut drained = 0usize;
    loop {
        let mut chunk: Vec<u8> = Vec::new();
        match reader.by_ref().take(65536).read_until(b'\n', &mut chunk) {
            Ok(0) => return true, // EOF mid-line; next read exits cleanly
            Ok(n) => {
                drained += n;
                if chunk.ends_with(b"\n") {
                    return true;
                }
                if drained > DRAIN_CAP {
                    return false;
                }
            }
            Err(_) => return false,
        }
    }
}
