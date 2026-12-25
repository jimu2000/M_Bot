# Batch89 — handlers_extra middle3 Rust core (shadow pool)

VERSION 3.52 (zh). Pure-logic mirror of `batch89_pure_spec.py`;
45 ops, schema_version=1 JSON stdin/stdout. Not deployed.

## Build / test
```sh
export RUSTUP_HOME=<workspace>/.rustup CARGO_HOME=<workspace>/.cargo
export PATH=$CARGO_HOME/bin:$PATH
cd rust && cargo build --release && cargo test
cd .. && python3 gen_fixtures.py && python3 run_differential.py
python3 fuzz_differential.py
```
Measured: cargo test 4/4, differential 3285/3285, error
envelopes 3/3, fuzz 4500/4500 (100 rounds x 45 ops).
