# Differential report

- Reference: tests/reference.py (Python, same semantics)
- Runner: tests/differential.py (403 cases: 3 fixed + 400 seeded random)
- Result: 403/403 passed (independently re-run before landing)
- cargo test: 15/15, clippy -D warnings clean
