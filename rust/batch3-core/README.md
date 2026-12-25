# mbot-batch3-core (shadow pool)
Build: cargo build --release
Unit tests: cargo test
Differential: python3 run_differential.py
Fuzz: python3 fuzz_differential.py
Protocol: one JSON envelope on stdin {"schema_version":1,"op":...,"input":{...}},
one JSON object on stdout; failure ok=false + error code, nonzero exit.
stdin capped at 1MiB (bad_input above that).
