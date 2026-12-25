# mbot-batch2-core
M.Bot batch2 pure logic (ipv6/bind_domain/daily_report) Rust mirror, shadow pool.
Not wired to execution; Python fallback on any failure.

Build: `cargo build --release` (in this directory)
Unit tests: `cargo test` (in this directory)
Differential: `python3 run_differential.py` (70 fixtures + 3 error envelopes)
