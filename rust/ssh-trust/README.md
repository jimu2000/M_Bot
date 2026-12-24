# ssh-trust

Pure Rust SSH trust decision for M_Bot (P0 #11, after
traffic/config/capacity/DD/firewall/backup/notification/auth/
instance/quota). No network/SSH/files/secrets. Host-key fingerprint
pinning per (host, port): first-pin, pinned-match, changed=reject
(possible MITM), expected-fingerprint wins, require-pinned gate,
exact-port pin drop after DD, SSH public-key line validation
(type whitelist + strict base64 + no control chars).

Interface: one schema-v1 JSON object stdin -> one JSON decision
stdout ({schema_version, ok, op, decision, reason_code, ...});
parse/schema error -> ok:false + exit 2, Python caller falls back.
Ops: pin_check / drop_pin / require_pinned_env /
validate_public_key / format_fingerprint. See ../../SPEC.md.

Tests: `cargo test --release && cargo build --release &&
python3 tests/differential.py target/release/ssh-trust`
Suggested landing: M_Bot `rust/ssh-trust/`, Python pre-check before
any SSH connect; not deployed by muse-2. MIT © 2026 jimu2000
