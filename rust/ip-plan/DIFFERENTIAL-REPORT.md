# Differential report

- Reference: tests/reference.py (Python, same semantics)
- Runner: tests/differential.py (306 cases: 6 fixed + 300 seeded random)
- Result: 306/306 passed (independently re-run before landing)
- cargo test: 12/12, clippy -D warnings clean
