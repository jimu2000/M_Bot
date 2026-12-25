# batch12 keyboards + task list Rust core (shadow pool, not deployed)
Build: cd rust && cargo build --release
Test: cd rust && cargo test --release
Differential: python3 run_differential.py
Fuzz: python3 fuzz_differential.py
Regen fixtures: python3 gen_fixtures.py
