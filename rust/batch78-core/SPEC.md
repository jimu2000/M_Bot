# Batch78 SPEC — web/routes/instances first half (VERSION 3.42)

Source: leader-supplied pure-logic spec for public VERSION 3.42
web/routes/instances (first half), synthetic profile/instance/IP only,
password presence-only. Shadow pool; not deployed, not hooked into
execution, not pushed to GitHub.

## Ops (26)
refresh_cpu_models, refresh_instance_detail, clear_instance_cache,
instance_notify_chat, notify_prefix_change, unwrap_data, safe_public_ip,
instance_detail_extras, format_instance, recorded_ssh_port,
list_instances_route, batch_instances_route, cpu_models_route,
instance_detail_route, get_root_password_route, save_root_password_route,
delete_root_password_route, instance_action_route,
instance_console_route, rename_instance_route, dd_instance_route,
terminate_instance_route, running_change_ip_task, sync_bound_dns,
instances_body_defaults, instances_constants.

Envelope schema_version=1; error codes bad_json / bad_schema_version /
unknown_op / bad_input / internal; failure exits nonzero so the Python
wrapper falls back. No network/file/env/system time; side effects are
input/call/clear/delete markers. start/stop/restart fold into
instance_action_route (kind/action/action_name).

## Verbatim wording
Batch unknown action / empty ids / terminate confirm / confirm-name
mismatch; DD confirm / name mismatch; terminate confirm; rename empty;
password empty / save / delete failures and success messages.

## Reconstruction ambiguities (verify against original)
- Input field names and return shapes are designed: helpers return flat
  dicts, routes {status, body} plus cached/cache_key/cache_put/expires/
  cache/call/clear/delete markers.
- error_stage enum value/oci/other/protected/conflict/os/detail/lang/
  resolve_value; resolve_value checked before list cache, other stages
  after cache miss; oci/other render "OCI 错误：<error_text>" 502;
  protected 403 / conflict 409 default texts designed.
- refresh selection: state must equal RUNNING (missing state skipped),
  cpu/os entry dict-or-string, cooldown now-last<60, in_flight ids.
- notify title/body templates designed from name/old/new/attempts/prefix
  (— for missing); chat falls back bark_chat then allowed[0] only when
  chat is null; token presence only.
- extras field names (privateIp/ipv6Addresses/ipv6Disabled/bootVolume*)
  designed; primary VNIC else first; ipv6Disabled = empty list on
  success, null on error/absent; boot fields from first matching
  attachment only when ad present.
- format_instance camelCase plus legacy display-name/lifecycle-state/
  time-created/public-ip keys; watchdog/ssh_port maps replace only when
  id present, otherwise pass through as-is.
- list cache entries {key:[profile,region,all|running],expires,payload};
  cached payload instances get watchdog/sshPort overrides; ip_error uses
  fallback_ips; zip truncation for instances/ips; TTL 30.
- batch result succeeded/failed pass through; terminate clears volumes
  and deletes cpu/credential per succeeded id.
- detail instance is format_instance output; extras input dict overrides
  computed extras and merges over body keys; cpuError suppressed when a
  cpu model exists; refresh marker when RUNNING+ip and cpu/os missing.
- DD start marker fields and task/task_id both returned; terminate
  preserve_boot_volume falls back to preserve.
- sync_bound_dns log line formats designed; any error_stage/error_text
  yields failed result with name "*".
- body_defaults required/range representation and constants routes
  paths/methods (/api/instances/...) are semantic derivations;
  reauth batch/terminate.
- strip/lower/zip/contains approximations: Rust trim/to_lowercase,
  Python strip/lower; ASCII fixtures.
