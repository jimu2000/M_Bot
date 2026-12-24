# firewall-rules (Rust pure logic)
Port of M_Bot `oci/firewall.py` validate_rule_input/normalize_source/describe_rule
+ UFW command text (`ufw allow <port>/tcp`, client_ops/sftp_rescue).
Generates OCI security-list rule JSON text + UFW text only.
No execution: never runs ufw/OCI, no network/file/process side effects.
Zero dependencies (std-only, json.rs shared with traffic-guard).
stdin/stdout JSON schema v1; error -> ok:false + exit 2 for Python fallback.
