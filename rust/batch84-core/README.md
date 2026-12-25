# Batch84 — web/tasks last Rust core (shadow pool)

VERSION 3.42 pure-logic reconstruction: boot-swap/boot-shrink runners,
cron validation, grab-plan registry and scheduler. Not deployed, not
hooked into execution.

## Build & test
```bash
cd rust && cargo build --release && cargo test
cd .. && python3 gen_fixtures.py && python3 run_differential.py
python3 fuzz_differential.py
```

- `batch84_pure_spec.py` — Python specification (source of expected values)
- `fixtures.json` — differential fixtures (319 cases)
- `run_differential.py` — Rust binary vs fixtures + error envelopes
- `fuzz_differential.py` — randomized differential, 100 rounds × 27 ops
- `SPEC.md` — semantics and reconstruction ambiguities
- `DEPENDENCIES.md` — dependency list
