# Batch115 — tgbot/boot_form (Rust shadow core)

Pure-logic mirror of `tgbot/boot_form` (VERSION 3.56): constants,
deploy config, form constructors, toggle/custom rows, script/key
intake, shape/arch/image resolution, validation, display name,
preset build/inverse, user-data building, labels/form/keyboard/
summary. Shadow pool only: not deployed, not hooked into execution.
See `SPEC.md` for ops, rules and ambiguities.

## Build

```sh
export RUSTUP_HOME=$PWD/../.rustup CARGO_HOME=$PWD/../.cargo
export PATH=$PWD/../.cargo/bin:$PATH
cargo build --release --manifest-path rust/Cargo.toml
cargo test --manifest-path rust/Cargo.toml
```

## Verify

```sh
python3 gen_fixtures.py        # regenerate fixtures.json (3424 cases)
python3 run_differential.py    # Rust vs Python spec + error envelopes
python3 fuzz_differential.py   # 100 rounds x 32 ops randomized
```

Protocol: one JSON object on stdin
(`{"schema_version":1,"op":...,"input":{...}}`, 1MiB cap), one JSON
object on stdout; failures use the five error codes and nonzero exit,
and the Python wrapper falls back on any failure. Synthetic
forms/images/presets only; fake public keys, password presence only.
