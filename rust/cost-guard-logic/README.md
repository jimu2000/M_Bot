# mbot-cost-guard-core (P0-1)

Rust mirror of the Python cost-guard pure decision core
(`../cost_guard_pure_spec.py`, sole spec), behind the schema_version=1
JSON envelope in `../SCHEMA.md`. One request on stdin, one response on
stdout, nonzero exit on error envelope. No network/file/env/system-time
access; `now` and injected protection lists come from the input.
Shadow-run only: not wired to execution, not deployed.

## Build

    cargo build --release

## Differential test (32 fixtures + error envelopes)

    python3 run_differential.py

Expected: `32/32 passed` and `error envelopes: 3/3 passed`.

## Randomized differential fuzz vs Python spec

    python3 fuzz_differential.py

300 trials x 10 ops = 3000 comparisons against
`../run_fixtures.py` dispatch (seed fixed).

Dependencies: see DEPENDENCIES.md (serde_json only, direct).
