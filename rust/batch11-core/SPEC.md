# SPEC batch11 services2 (VERSION 3.42 zh)
Source: 老大 spec text; reconstructed Python batch11_pure_spec.py is differential baseline.
Ops: tail, fmt_instance_list, fmt_quota_summary, fmt_error, fmt_instance_detail.
Envelope schema_version=1, errors bad_json/bad_schema_version/unknown_op/bad_input/
internal, nonzero exit, fallback Python. Pure logic: stdin/stdout only, no network/
file/environment/system time. Password presence only, never in wording.
Ambiguities for老大核原文:
1. quota summary flat field names assumed: overall_ok/ocpu_used/ocpu_limit/
   memory_used_gb/memory_limit_gb/count/limit/used_gb/limit_gb; missing -> None text.
2. detail id field assumed data.id; name/state/ad/ocpus/memory missing-or-None -> '?'
   (empty string kept as-is); shape missing/empty -> '?' via fmt_shape_spec.
3. domain_status partial with empty domains falls to unbound wording branch.
4. inst.data non-dict treated as empty dict; instances/domains non-list treated empty;
   non-dict instance state '' counts as other group.
5. Non-string scalars py_str approximated (None/True/False, float .0 kept).
Fixtures synthetic only (fake OCID tail, 203.0.113.x, example.com).
