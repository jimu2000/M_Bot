# scheduler-decision SPEC

Pure scheduled-task decision logic (shadow mode, not wired to execution).

## Inputs (all i64)
enabled (0/1), now_epoch, last_run_epoch (0 = never), interval_sec,
tz_offset_min (-720..=840), window_start_min, window_end_min (local [start,end), no wrap),
catchup_grace_sec (0 = unlimited), min_gap_sec, runs_today, max_runs_per_day (0 = unlimited).

## Output
Decision { action: run|wait|skip, reason, next_due, overdue } (epoch seconds).

## Decision order
invalid_input -> disabled -> daily_cap (next local midnight) -> outside_window
(next window start) -> first_run -> not_due -> min_gap -> missed_beyond_grace
(skip to next interval boundary) -> due / catch_up.

## Notes
- last_run more than 300s in the future is invalid_input (clock-skew guard).
- Arithmetic is saturating at i64 extremes; normal epoch ranges match the
  Python reference in tests/reference.py exactly.
- Zero dependencies, std-only, no I/O, no system time; caller supplies now.
