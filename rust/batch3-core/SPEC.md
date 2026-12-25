# SPEC — paid_profiles + boot_form pure logic (VERSION 3.42)

Source:老大 spec text (two parts), reconstructed as batch3_pure_spec.py.
Differential is against the reconstructed spec;老大 to verify vs original.
Shadow pool only: no execution hookup, no deployment, Python fallback.

## Ops (16;老大 said 15 — paid trio counted here as 3, note for老大)
normalize_paid{data}, set_paid{current,profile,paid}, is_paid{current,profile},
parse_int{raw,what}, resolve_shape{form}, resolve_arch{form},
image_region{image_id}, resolve_delay{form},
region_of_availability_domain{ad},
generate_display_name{shape,ocpus,memory_gb,now_date,now_timestamp},
normalize_script{script}, cpu_label{form}, os_label{form},
ssh_key_display{public_key,use_bot_key}, delay_label{form}, pubip_display{form}.
Tuples are JSON arrays. Envelope schema_version=1; errors bad_json /
bad_schema_version / unknown_op / bad_input / internal, nonzero exit.

## Ambiguities (reconstruction assumptions)
- generate_display_name (老大验收 2026-12-25 已按原文修正): other-shape
  format bot-{short}-{ocpus}c{memory_gb}g-{timestamp}; short = shape with
  every occurrence of "VM.Standard." and "BM.Standard." removed via
  str.replace semantics (not prefix-only, not once), lowercased, ./_ -> -,
  20-char truncate. now_timestamp is a caller-formatted string in
  %Y%m%d-%H%M%S format (pure core does not read the clock).
- pubip_display (老大验收 2026-12-25): reserved_existing text is the i18n
  boot.pubip_mode_reserved "保留 IP {ip}". The mode values
  reserved_existing/reserved_new do not exist in current code (only the
  i18n key); at wiring time the Python wrapper must map the real form
  fields to this op's input instead of assuming form.mode exists.
- parse_int: Python int() underscores/unicode digits approximated by Rust i64 parse.
- py_str for bool/number in normalize_paid/set_paid approximated.
- normalize_script returns stripped script; non-string script -> "".
- delays assumed numeric list; sorted numerically.
