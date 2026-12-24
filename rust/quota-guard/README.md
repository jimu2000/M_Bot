# quota-guard (M_Bot rust/)
Pure free-tier quota admission decision. No I/O/execution/deploy; caller enforces.
Input (i64): used/req/limit for OCPU milli, memory MB, volume GB.
Output: allow|warn_allow|deny, reason, max utilization permille after request, headrooms.
Deny: invalid_input, empty_request, quota_exceeded_ocpu|memory|volume. Warn >=750 permille, near >=900.
License MIT. Zero dependencies.

Complements `quota-logic/` (OCI-specific usage/can_launch): this crate is the generic three-resource admission decision. Shadow mode, not wired to execution.

Verify: `cargo test && cargo build --example cli && python3 tests/differential.py` (33/33).
