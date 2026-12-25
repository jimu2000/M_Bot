# batch15 keyboards group 4 Rust core (shadow pool, not deployed)
Build: cargo build --release --manifest-path rust/Cargo.toml
Test: cargo test --release --manifest-path rust/Cargo.toml
Fixtures: python3 gen_fixtures.py
Differential: python3 run_differential.py
Fuzz: python3 fuzz_differential.py
