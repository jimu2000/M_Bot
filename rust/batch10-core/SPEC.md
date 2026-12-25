# SPEC batch10 notify (VERSION 3.42 zh)
Source: 老大 spec text; reconstructed Python batch10_pure_spec.py is differential baseline.
Ops: cpu_type_label, is_not_configured, fmt_notify_outcome, fmt_paid_instance_alert,
fmt_boot_success, fmt_dd_done. Envelope schema_version=1, errors bad_json/
bad_schema_version/unknown_op/bad_input/internal, nonzero exit, fallback Python.
Ambiguities for老大核原文:
1. disk_gb None -> 「硬盘选择：默认」(no GB suffix assumed).
2. fmt_boot_success input field names assumed (profile_label/home_region_code/shape/
   cpu_model/ocpus/memory_gb/disk_gb/root_password/ssh_port/ssh_key_set/region_code/
   region_label/instances[{name,public_ip,elapsed_seconds,attempts}]/dd/cpu_unverified).
3. paid instances fields name/public_ip assumed.
4. elapsed round Python banker's; elapsed missing/None treated 0.
5. region_text both missing -> 'None' via py_str approximation.
6. Non-string scalars py_str approximated; outcome/instances non-dict/list treated empty.
Fixtures synthetic fake password/IP only.
