# Batch79 SPEC — web/routes/instances middle (VERSION 3.42)

Source: leader spec in interconnect chat 2026-12-25 (public VERSION 3.42);
Python reconstruction `batch79_pure_spec.py` is the differential oracle.
Synthetic profile/instance/IP only (203.0.113.x / 198.51.100.x documentation
ranges); passwords/keys presence only. Shadow pool only: not deployed,
not hooked into execution, not pushed to GitHub.

## Ops (12)
change_ip_route, ip_ranges_route, root_password_value, ssh_exec, ssh_runner,
add_ipv6_route, delete_ipv6_route, disable_ipv6_route, enable_ipv6_route,
resize_instance_route, repair_instance_route, instances2_constants.

Envelope: schema_version=1, {ok,result} / {ok:false,error:{code,message}},
codes bad_json/bad_schema_version/unknown_op/bad_input/internal,
failure nonzero exit; Python fallback on any failure. Side effects only as
call/clear markers; stdin/stdout only, no network/file/env/system time.

## Reconstruction ambiguities (for leader check vs original)
- Input field names / return shapes designed: routes {status,body} with
  call/clear markers; change-ip task/task_id dual, logs list, result dict.
- error_stage enum value/oci/runtime/toggle; value 400, oci 502
  「OCI 错误：…」 marker string, runtime 502 (change-ip), toggle 502.
- change result dict/string forms, new/new_ip/ip aliases, attempts/matched
  defaults 1/True, stopped/cancelled branch, dns_sync passthrough,
  prefix validation via prefix_error input, max_attempts marker only !=10,
  old lifetime default EPHEMERAL, notify only matched+prefix.
- ip_ranges region fallback region/cli/config, cache marker
  cache:oci_ip_ranges.json, result segments/source/updated/status.
- root_password stored/fixed presence + source tag; stored_error -> none.
- ssh_exec attempt_results consumed per (port,auth); kinds
  ok/unknown/changed/auth/badhost/ssh/os; key auth before password,
  look_for_keys/allow_agent false, user root; pinned from recorded unless
  recorded_error; bytes as int arrays decoded utf-8 replace; auth failure
  continues, ssh/os breaks port, command_sent toggles immediately;
  unknown/changed/badhost toggle messages verbatim.
- ssh_runner kwargs key/id only when present.
- ipv6 created/ipv6s ip-address aliases; disable/enable gate order
  value/oci -> public_ip 502 -> password 400 -> toggle 502;
  enable report ok/address/created.
- resize detail unwrap, shape checks E2/A1.Flex verbatim, cap_error
  string passthrough, memory_gb/memory aliases, bool ocpus rejected.
- constants routes paths/methods semantic derivation (/api/instances/...),
  reauth empty, change max 10, ssh timeout 30.
- strip approximation (unicode trim).
