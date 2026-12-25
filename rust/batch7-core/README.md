# batch7 — cf_config + guard_key label (shadow pool)

Pure-logic Rust mirror of Python spec (VERSION 3.42). Not deployed,
not hooked into execution. Synthetic fake credentials only.

Note: `validate_precheck` is a newly added pure-decision abstraction,
not a production-function mirror (production has no such function;
real `validate_cf_credentials` continue path calls the CF API and
returns `(True, zones_total, None)`). Its `[true,0,"continue"]`
marker is new design in this spec; see SPEC.md ambiguity 1.

```sh
cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py && python3 run_differential.py
python3 fuzz_differential.py
```
