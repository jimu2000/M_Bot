# Batch93 — handlers_extra middle7 A1 health/delete precheck/confirm Rust core (shadow pool)

Pure-logic mirror of the Python spec in `batch93_pure_spec.py`
(VERSION 3.52, zh). Not deployed, not hooked into execution.

## Build / test

```bash
export PATH="$HOME/workspace/side-chats/335e4c17-e71c-45f8-921a-b1996fe5d070/.home/workspace/.cargo/bin:$PATH"
cd rust && cargo build --release && cargo test
cd .. && python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```

Envelope: stdin/stdout JSON, `schema_version=1`, `{op, input}` ->
`{ok:true, result}`; error codes bad_json / bad_schema_version /
unknown_op / bad_input / internal, nonzero exit, Python fallback.
