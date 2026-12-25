# Batch106 — tgbot/handlers 后段 (Rust shadow core)

VERSION 3.55, zh. Pure logic, JSON stdin/stdout, schema_version=1.
Not deployed, not hooked into execution, not pushed to GitHub.
handlers 至此全覆盖。

## Build / test
```sh
cd rust && cargo build --release && cargo test
cd .. && python3 gen_fixtures.py && python3 run_differential.py
python3 fuzz_differential.py
```
Differential fixtures are synthetic (fake instances/IPs); password is
presence-only and never echoed. On any failure the Python side falls
back to the original implementation.
