# capacity-retry (Rust, pure logic)

Port of the decision logic in M_Bot `oci/grabber.py` (capacity
retry / 429 backoff / quota-transient / loop caps / quota-check list /
shape-config rule) and `oci/quota.py` (`can_launch`,
`can_launch_batch`, `check_a1_single_instance_cap`) to a std-only Rust
binary. **No OCI execution, no deployment**: it never calls OCI, never
sleeps, never launches/terminates anything. Python gathers inputs
(attempt outcome, usage counters, quota verification, jitter sample),
this binary decides, Python acts. Intended home in the M_Bot repo:
`rust/capacity-retry/`.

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
  "outcome": "capacity",
  "attempts": 1, "elapsed_seconds": 0, "cancelled": false,
  "max_attempts": null, "max_total_seconds": null,
  "backoff_seconds": 60, "quota_transient": 0, "quota_verify_ok": false,
  "min_delay": null, "max_delay": null, "jitter_fraction": 0.0,
  "shape": "VM.Standard.A1.Flex", "spec_mode": "batch", "count": 1,
  "ocpus": 4, "memory_gb": 24, "boot_volume_size_gbs": null,
  "e2_count": 0, "a1_ocpu_used": 0, "a1_memory_used_gb": 0,
  "boot_used_gb": 0
}
```

Required: `schema_version` (=1), `outcome` ∈ `precheck | capacity |
rate_limited | quota_exceeded | launched | other_error`. Everything
else has the Python default. `max_attempts`/`max_total_seconds`:
unlimited by default (public grabber.py `RUN_MAX_* = 0`); absent,
`null`, 0 or negative = no cap, a positive value opts into a cap. `jitter_fraction` ∈ [-1, 1] injects the
random draw (`interval + fraction*jitter`).

Output:

```json
{
  "schema_version": 1, "ok": true,
  "action": "retry_capacity", "wait_seconds": 25,
  "interval_seconds": 25, "jitter_seconds": 5, "reason": "...",
  "state": {"attempts": 1, "backoff_seconds": 60, "quota_transient": 0},
  "spec": {"can_launch": true, "reason_code": "ok", "reason": "可以创建",
           "normalized_shape": "A1.Flex", "count": 1, "boot_need_gb": 47,
           "include_shape_config": true, "a1_single_cap_exceeded": false,
           "quota_checks": [{"kind": "limits", "service": "compute",
             "limit_name": "standard-a1-core-count", "need": 4,
             "unit": "核"}, "..."]}
}
```

`action` ∈ `attempt | stop_cancelled | stop_timeout |
stop_max_attempts | retry_capacity | retry_rate_limited |
retry_quota_transient | stop_quota | launched | stop_error`.
`spec.reason_code` ∈ `ok | e2_full | e2_insufficient |
a1_ocpu_insufficient | a1_memory_insufficient | boot_insufficient |
unsupported_shape` (reason text mirrors quota.py verbatim).

On parse/schema error (incl. `min_delay > max_delay`, mirroring the
Python ValueError): stdout `{"schema_version":1,"ok":false,
"error":"..."}`, same message on stderr, exit code 2 — Python must
fall back to its own logic.

## Semantics mirrored from Python

- Capacity wait 25±5s default; custom range only when both
  min/max_delay truthy, interval=(min+max)/2, jitter=(max-min)/2.
- 429: wait current backoff (60 start), next=min(×2, 600);
  capacity/launched reset backoff to 60 and quota_transient to 0;
  rate-limit also resets quota_transient.
- Quota exceeded: retry only if verification shows room and
  quota_transient < 3 (counting up, backoff unchanged), else stop.
- Precheck order: cancelled → total-time deadline → max attempts.
- Spec: E2 ≤2, A1 ≤4 OCPU/24GB, boot ≤200GB, 47GB default;
  single mode boot need fixed 47, batch need=(boot or 47)×count,
  count=max(1, int(count or 1)); `VM.Standard.` prefix optional.
- shape-config iff shape ends `.Flex` and ocpus+memory both given.
- Quota-check list only for the two exact full shape names;
  falsy need falls back to 1, storage need = boot size or 47.

## Tests

```sh
cargo test --release                       # 7 tests
python3 tests/differential.py target/release/capacity-retry
# 70/70: 60 decision cases vs tests/reference.py (transcription of
# grabber.py + quota.py logic) + 10 error cases
```

License: MIT (same as M_Bot). No third-party dependencies; JSON
handling is hand-written in `src/json.rs` (reused from the sibling
traffic-guard crate) to stay std-only.
