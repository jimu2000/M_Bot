# traffic-guard (Rust, pure logic)

Port of the decision logic in M_Bot `scripts/oracle_traffic_guard.py`
v3.9 (`check_traffic` + `_safe_rate_limit`) to a std-only Rust binary.
**No execution, no deployment**: it never touches iptables/tc/vnstat/
Bark/files. Python gathers inputs, this binary decides, Python acts.
Intended home in the M_Bot repo: `rust/traffic-guard/`.

## Build

```sh
cargo build --release   # no dependencies, no crates.io access needed
```

## Wire format (schema v1)

One JSON object on stdin, one JSON object on stdout.

Input (defaults mirror the Python constants):

```json
{
  "schema_version": 1,
  "monthly_tx_bytes": 268435456000,
  "monthly_limit_gb": 200.0,
  "over_limit_mode": 0,
  "rate_limit": "1600kbit",
  "vnstat_ok": true,
  "vnstat_no_data_streak": 0,
  "vnstat_no_data_escalate_after": 6,
  "chain_ok": true,
  "circuit_broken": false,
  "circuit_broken_v6": false,
  "rate_limited": false,
  "current_month": "2026-12",
  "last_month": "2026-12",
  "notified_stages": [100.0],
  "stages": [{"limit_gb": 100.0, "title": "...", "sound": "minuet"}]
}
```

Required: `schema_version` (=1), `monthly_tx_bytes` (>=0),
`current_month` (`YYYY-MM`). Everything else has the Python default.

Output:

```json
{
  "schema_version": 1, "ok": true,
  "monthly_tx_gb": 250, "over_limit": true,
  "action": "trip_circuit_breaker",
  "safe_rate_limit": "1600kbit", "reason": "...",
  "vnstat": {"ok": true, "no_data_streak": 0, "alert": "none",
             "skip_over_limit": false},
  "stage_alert": {"limit_gb": 50, "title": "...", "sound": "..."},
  "state": {"last_month": "2026-12", "notified_stages": [100, 50],
            "vnstat_no_data_streak": 0, "monthly_tx_gb": 250,
            "vnstat_ok": true}
}
```

`action` ∈ `none | trip_circuit_breaker | apply_rate_limit |
notify_only | log_chain_unavailable`.
`vnstat.alert` ∈ `none | first | escalate`.

On parse/schema error: stdout
`{"schema_version":1,"ok":false,"error":"..."}`, same message on
stderr, exit code 2 — Python must fall back to its own logic.

## Semantics mirrored from Python v3.9

- GiB = 1024^3; over limit iff `vnstat_ok && tx_gb >= limit_gb`.
- vnstat unhealthy (P0-13): streak+1, alert at streak 1 and every
  `escalate_after` (6) checks, over-limit decision skipped entirely.
- Mode 0: chain unavailable → log only; already broken (v4 or v6) →
  no-op; else trip. Mode 1: already limited → no-op; else apply at
  `safe_rate_limit`. Any other mode → notify only.
- Stages: first in list order reached and not yet notified fires,
  one per check; evaluated even when vnstat is unhealthy.
- Month rollover (`last_month != current_month`, incl. null) resets
  notified stages and streak before deciding.
- `safe_rate_limit`: only `<digits>(kbit|mbit|gbit)` passes, else
  `1600kbit` (same regex as `_safe_rate_limit`).

## Tests

```sh
cargo test --release                       # 6 unit/integration tests
python3 tests/differential.py target/release/traffic-guard
# 45/45: 37 decision cases vs tests/reference.py (transcription of
# the Python logic) + 8 error cases (bad JSON/schema must exit 2
# with ok:false so Python falls back)
```

License: MIT (same as M_Bot). No third-party code; JSON handling is
hand-written in `src/json.rs` to stay std-only (no serde needed).
