# dd-decision-core (Rust, pure logic, no execution)

DD reinstall decision only: image/partition/timeout + protection.
Never executes DD/delete/SSH/network/filesystem actions; caller decides.

Spec extracted from M_Bot `oci/dd_init.py`: Debian 13 (trixie),
swap default 1024MiB, SSH port default 16789, arch aarch64/arm64→arm64,
x86_64/amd64→amd64, fast mirror only us-sanjose-1 (Berkeley, sums https),
installer kernel/initrd min 10MiB each, timeouts trigger 600s/15s,
dd_wait 1800s/10s, init 3600s/10s, ipv6 300s/15s, IPv6 disabled or
delayed_auto. Partition decision layer: boot 512MiB + swap + root remainder;
disk ≥8GiB, swap 0–4096MiB and < disk/2.

Hard protection (cannot be overridden by input): target ending `.160`
or `.121` refuses DD; `.121` never delete (delete also refused for `.160`);
plus caller-supplied `protected_ips` exact match.

Interface: one JSON object stdin → one JSON stdout, `schema_version:1`,
std-only, no dependencies. Parse/schema error → `ok:false` + exit 2,
Python caller falls back. Input fields/defaults and output shape:
see `spec/dd_reference.py` (Python reference) — Rust matches it exactly.

Tests: `cargo build --release && python3 tests/differential.py`
48 differential cases (normal/boundary/protection/timeout), all pass;
report in `differential-report.json`.

Integration suggestion: place under M_Bot `rust/dd-decision-core/`,
Python pre-check before any DD/delete path, refuse on `decision:"refuse"`,
fall back to Python logic on exit 2. Not deployed by muse-2.
License: MIT.
