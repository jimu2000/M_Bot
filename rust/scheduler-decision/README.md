# scheduler-decision (M_Bot rust/)
Pure scheduled-task decision: run|wait|skip. No I/O/execution/deploy; caller enforces.
Inputs (i64): enabled, now_epoch, last_run_epoch(0=never), interval_sec, tz_offset_min, window_start_min, window_end_min, catchup_grace_sec(0=unlimited), min_gap_sec, runs_today, max_runs_per_day(0=unlimited).
Output: action, reason, next_due_epoch, overdue_sec.
Reasons: invalid_input, disabled, daily_cap, outside_window, first_run, not_due, min_gap, missed_beyond_grace, due, catch_up.
Window is local [start,end), no wrap. Daily cap resets next local midnight.
License MIT. Zero dependencies.

## Build & test

```bash
cargo test
cargo build --example cli
python3 tests/differential.py
```

See SPEC.md and DIFFERENTIAL-REPORT.md.
