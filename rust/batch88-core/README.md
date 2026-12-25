# Batch88 — handlers_extra 中段二 Rust core (shadow pool)

VERSION 3.52 (zh). Pure-logic mirror of the Python spec in
`batch88_pure_spec.py`; not deployed, not hooked into execution.

## Build
```sh
cargo build --release --manifest-path rust/Cargo.toml
cargo test --release --manifest-path rust/Cargo.toml
```

## Differential / fuzz
```sh
python3 gen_fixtures.py        # regenerate fixtures.json
python3 run_differential.py    # Rust vs fixtures + error envelopes
python3 fuzz_differential.py   # randomized Rust vs Python spec
```

## Files
- `batch88_pure_spec.py` — Python specification (45 ops)
- `rust/src/main.rs` — Rust implementation, schema_version=1 envelope
- `fixtures.json`, `gen_fixtures.py`, `run_differential.py`,
  `fuzz_differential.py`
- `SPEC.md`, `DEPENDENCIES.md`, `README.md`
