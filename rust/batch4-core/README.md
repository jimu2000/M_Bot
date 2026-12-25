# batch4 confirm+markup Rust core (shadow pool)

```bash
cargo build --release && cargo test
cd .. && python3 run_differential.py && python3 fuzz_differential.py
python3 gen_fixtures.py   # regenerate fixtures from Python spec
```

Protocol: stdin one `{"schema_version":1,"op":"...","input":{...}}`,
stdout one JSON object; failure exits nonzero (Python falls back).
Not deployed, not hooked into execution.
