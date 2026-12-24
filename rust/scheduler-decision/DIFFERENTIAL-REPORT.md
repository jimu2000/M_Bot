# Differential report

- Reference: tests/reference.py (Python, same decision order/semantics)
- Runner: tests/differential.py (65 cases: enabled/last/interval/grace grid,
  window x timezone grid, min_gap, daily cap, first run, invalid inputs)
- Result: 65/65 passed (independently re-run before landing)
- cargo test: see CHANGELOG entry for the landing version
