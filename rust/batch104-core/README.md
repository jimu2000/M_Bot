# Batch104 — handlers_client 后段 (Rust shadow core)

VERSION 3.52, zh. Pure logic, JSON stdin/stdout, schema_version=1.
Not deployed, not hooked into execution, not pushed to GitHub.
handlers_client fully covered after this batch.

## Build / test
```sh
cd rust && cargo build --release && cargo test
cd .. && python3 gen_fixtures.py && python3 run_differential.py
python3 fuzz_differential.py
```
Differential fixtures are synthetic (fake instances/IPs); credentials
are presence-only and never echoed. On any failure the Python side
falls back to the original implementation.
