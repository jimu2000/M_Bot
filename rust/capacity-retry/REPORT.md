# Differential report — capacity-retry

- cargo test --release: 7/7 passed
- python3 tests/differential.py target/release/capacity-retry:
  70/70 passed (60 decision + 10 error cases; requirement >=30).
  Note: spec package grabber.py defaulted caps to 1440/12h; on merge
  defaults were aligned to the public staging grabber.py (unlimited,
  RUN_MAX_* = 0; positive value opts into a cap) and the differential
  re-run. quota.py spec matched public staging byte-for-byte.
- Reference: tests/reference.py transcribed from oci/grabber.py +
  oci/quota.py decision logic; compared fields: action, wait,
  interval, jitter, next state (attempts/backoff/transient), spec
  can_launch/reason_code/reason/normalized/count/boot_need/
  shape_config/single_cap/quota_checks.
- No OCI execution, no deployment. Intended home: M_Bot rust/capacity-retry/.
