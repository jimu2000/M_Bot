# Spec extraction (local, no OCI execution)

Source (local M_Bot checkout, copied under spec/oci/ for reference):
- oci/grabber.py — CREATE_INTERVAL=25, CREATE_JITTER=5,
  BACKOFF_INITIAL=60, BACKOFF_MAX=600, QUOTA_TRANSIENT_MAX=3,
  RUN_MAX_TOTAL_SECONDS/RUN_MAX_ATTEMPTS (spec package: 12h/1440;
  public staging: 0 = unlimited, aligned on merge),
  SHAPE_COMPUTE_QUOTA_LIMITS (E2/A1 exact names), _next_interval,
  _quota_checks, _build_launch_args shape-config rule, _run_loop
  outcome handling (capacity/429/quota/launched, cap order).
- oci/quota.py — A1 4 OCPU/24GB, E2 2, boot 200GB/47GB default,
  can_launch, can_launch_batch, check_a1_single_instance_cap,
  _normalize_shape.

Extracted decision surface only; all OCI calls, sleeping, launching
and terminating stay in Python. Random jitter is injected as a
fraction in [-1,1] so the Rust side is deterministic and testable.
Desensitized: sources contain placeholder OCIDs only; no credentials,
no real IPs/OCIDs in this package (checked by grep before packaging).
Dependencies: none (std-only; json.rs reused from traffic-guard,
same repo MIT). License MIT (c) 2026 jimu2000.
