# Batch111 — tgbot/watchdog_auto Rust shadow core (VERSION 3.56)

Pure-logic mirror of `tgbot/watchdog_auto` (status records, probe state,
notify cooldown, install retry/schedule).
Not deployed, not hooked into execution, not pushed to GitHub.
Delivery package goes via hub attachment only.

## Build
    cargo build --release --offline   # in rust/

## Differential (Python spec fixtures vs Rust binary)
    python3 gen_fixtures.py
    python3 run_differential.py
    python3 fuzz_differential.py
    cargo test --release --offline    # in rust/

Protocol: one JSON object on stdin
`{"schema_version":1,"op":"<op>","input":{...}}`, one JSON object on
stdout `{"ok":true,"result":{...}}` or an error envelope with nonzero
exit. See SPEC.md for ops, rules and ambiguities, DEPENDENCIES.md for
the single approved dependency.
