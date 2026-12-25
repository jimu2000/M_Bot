# Batch74 SPEC — web/routes/create (VERSION 3.42)

Pure-logic mirror of the create route group. 18 ops: ssh_keys_target,
parse_ssh_keys, check_image_shape, resolve_image_id, notify_chat_id,
ad_region, normalize_ad, create_defaults_route, reserved_ips_route,
create_instance_route, list_create_tasks_route, get_create_task_route,
cancel_create_task_route, delete_create_task_route, generate_keypair_route,
upload_keys_route, create_body_defaults, create_constants.

Envelope: schema_version=1, {schema_version, ok, result|error{code,message}};
error codes bad_json/bad_schema_version/unknown_op/bad_input/internal;
failure exits nonzero; Python wrapper falls back on any failure.
No network/file/env/time/unsafe in Rust; side effects are inputs/call markers.
Synthetic profile/instance/fake public keys only; password presence-only.

Wording verbatim: DD disabled, delay/mode/reserved-IP validation, AD region
mismatch, quota precheck, SSH key invalid, password one-time notice, image
placeholder/arch mismatch, AD missing tenant prefix, private-key upload,
task not found/cancel/delete, keypair generate, key upload 16KB.
Create check order: dd/delay/mode/cap/priv/resolve/ad/can/image/password/
key/params/start.

## Reconstruction ambiguities (for leader check vs original)
- Input field names and return shapes are designed: routes {status,body}
  with call markers; pure ops flat dicts; create params/notify field names
  (availability_domain/memory_gb/image_id/ssh_public_key/boot_volume_size_gb/
  assign_public_ip/reserved_ip_id/create_reserved_ip/enable_ipv6/dd/
  install_guard/disable_password_login/ssh_port/init_script) assumed.
- body_defaults required/range representation and constants routes
  path/method (/api/create/...) are semantic derivations.
- check_image_shape: required arch by shape containing A1/E2; suggested
  shape VM.Standard.A1.Flex / VM.Standard.E2.1.Micro assumed.
- parse_ssh_keys: validated list/dict per candidate line; absent validated
  falls back to 8-prefix + token basic check; deduped list overrides.
- resolve_image_id: table dict arch->id (or bare string); table_region
  equal returns table even if placeholder; region mismatch usable CLI
  resolved-or-table; error_text only on usable-CLI placeholder branch.
- normalize_ad: planned suffix match is planned.upper().endswith(ad.upper());
  deploy {ad,subnet}; error flag empties deploy.
- create_defaults_route: error_text without stage/eff_region treated as
  effective ValueError 400; ssh_keys empty + exists false fixed.
- create_instance_route: cap_error only for A1 shapes; priv_error dict
  {detail,status} or string 403; error_stage prefixes resolve_/effective_/
  normalize_ checked before AD-region, start_/value/oci after params;
  image_error input; placeholder suffix arch overrides image_arch;
  password_present=root_login and (body present or generated), one_time and
  notice only when present; built_user_data value passed through when
  password/dd else stripped script or null; validated_key false/string is
  the validation error; notify chat via notify_chat_id, token presence only.
- generate_keypair_route: validated false or basic-check failure both
  "生成的公钥校验失败"; private_present stands in for prefix check.
- upload_keys_route: existing text lines basic-validated, list as-is;
  added = len(merged)-len(deduped existing); error non-string stringified.
- strip/splitlines/lower/upper/isabs approximated (ASCII/Unicode trim,
  lines() vs splitlines edge cases may differ).
