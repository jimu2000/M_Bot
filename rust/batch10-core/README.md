# batch10 notify Rust core (shadow pool, not deployed)
Build: cargo build --release
Test: cargo test --release
Differential: python3 run_differential.py
Fuzz: python3 fuzz_differential.py
Regen fixtures: python3 gen_fixtures.py
