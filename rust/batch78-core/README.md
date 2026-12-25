# Batch78 — web/routes/instances first half Rust core (shadow pool)

VERSION 3.42 pure-logic mirror; not deployed, not hooked into execution.

Build:  cd rust && cargo build --release
Test:   cd rust && cargo test
Fixtures: python3 gen_fixtures.py
Differential: python3 run_differential.py
Fuzz: python3 fuzz_differential.py

Binary reads one JSON request {schema_version:1, op, input} on stdin and
writes {schema_version:1, ok, result} on stdout; failures exit nonzero with
an error envelope so the Python wrapper can fall back.
