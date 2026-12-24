# Rust firewall-rules differential report (muse-2)
36/36 passed vs original oci/firewall.py (16 valid + 18 error + 2 extra valid):
rule dict, describe, shared_warning, rule_text JSON, UFW text all equal;
errors ok:false exit2 with matching category. cargo test --release 4/4.
Zero deps. No execution/deployment. For M_Bot rust/firewall-rules/.
