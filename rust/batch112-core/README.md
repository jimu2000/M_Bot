# Batch112 — mbot_config (Rust shadow core)

Pure-logic mirror of `mbot_config` (VERSION 3.56, zh): constants,
paths, block/INI parse, load/save, apply env, write OCI ini, legacy
migrate, bootstrap. Shadow pool only: not deployed, not hooked into
execution. See `SPEC.md` for ops, rules and ambiguities.

## Build

```sh
export RUSTUP_HOME=$PWD/../.rustup CARGO_HOME=$PWD/../.cargo
export PATH=$PWD/../.cargo/bin:$PATH
cargo build --release --manifest-path rust/Cargo.toml
cargo test --manifest-path rust/Cargo.toml
```

## Verify

```sh
python3 gen_fixtures.py        # regenerate fixtures.json (1080 cases)
python3 run_differential.py    # Rust vs Python spec + error envelopes
python3 fuzz_differential.py   # 100 rounds x 27 ops randomized
```

Protocol: one JSON object on stdin
(`{"schema_version":1,"op":...,"input":{...}}`, 1MiB cap), one JSON
object on stdout; failures use the five error codes and nonzero exit,
and the Python wrapper falls back on any failure. Synthetic config
only; credential values are fake/presence only.
