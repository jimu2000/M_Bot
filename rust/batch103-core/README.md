# Batch103 — handlers_client 中段三 (Rust shadow core)

VERSION 3.52, zh. Pure logic, JSON stdin/stdout, schema_version=1.
Not deployed, not hooked into execution, not pushed to GitHub.

## Build / test
```sh
cd rust && cargo build --release && cargo test
cd .. && python3 gen_fixtures.py && python3 run_differential.py
python3 fuzz_differential.py
```
Differential fixtures are synthetic (fake profiles/files); credentials
are presence-only and never echoed. On any failure the Python side
falls back to the original implementation.
