# Batch79 — instances middle Rust core (shadow pool)

VERSION 3.42 reconstruction. Build/test:

    cargo build --release --manifest-path rust/Cargo.toml
    cargo test --manifest-path rust/Cargo.toml
    python3 gen_fixtures.py
    python3 run_differential.py
    python3 fuzz_differential.py

Differential fixtures >=150 (178), fuzz 100 rounds x 12 ops.
Not deployed, not hooked into execution.
