# Batch113 — mcp_server (Rust shadow core)

Pure-logic mirror of `mcp_server` (VERSION 3.56, zh): constants,
imports, profile/actor, allowlists, authorize, client args, redact,
tools (instances/detail/quota/CF zones/DNS), tool defs, JSON-RPC
call/handle/serve. Shadow pool only: not deployed, not hooked into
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
python3 gen_fixtures.py        # regenerate fixtures.json (1485 cases)
python3 run_differential.py    # Rust vs Python spec + error envelopes
python3 fuzz_differential.py   # 100 rounds x 27 ops randomized
```

Protocol: one JSON object on stdin
(`{"schema_version":1,"op":...,"input":{...}}`, 1MiB cap), one JSON
object on stdout; failures use the five error codes and nonzero exit,
and the Python wrapper falls back on any failure. Synthetic
requests/instances/regions only; credentials are fake/presence only.
