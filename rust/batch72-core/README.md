# Batch72 — web/routes/boot_backups pure logic (shadow pool)
Build: `cd rust && cargo build --release`
Test: `cd rust && cargo test --release`
Differential: `python3 run_differential.py` (fixtures.json vs Rust binary)
Fuzz: `python3 fuzz_differential.py` (100 rounds x 13 ops vs Python spec)
Regen fixtures: `python3 gen_fixtures.py`
