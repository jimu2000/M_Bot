# Batch69 SPEC — web/routes/rescue (VERSION 3.42)

Source: leader spec in interconnect chat 2026-12-25 (public VERSION 3.42),
synthetic instance/volume only. Shadow pool only: not deployed, not hooked
into execution, not pushed to GitHub.

Envelope: schema_version=1, op dispatch, error codes bad_json /
bad_schema_version / unknown_op / bad_input / internal, failure nonzero
exit, Python fallback on failure. Only dependency serde_json 1.0.157
(preserve_order). stdin/stdout only; no network/file/env/time/unsafe.
Side effects are markers only (clear/call).

Ops (17): format_orphan, preflight_route, safe_restore_route,
diskless_plan_route, diskless_rebuild_route, orphans_route,
delete_orphan_route, delete_volume_route, delete_check_route,
netboot_route, sftp_body_parse, sftp_start_route, list_consoles_route,
create_console_route, delete_console_route, rescue_body_defaults,
rescue_constants.

## Reconstruction ambiguities (for leader check)
- Input field names and return shape: routes unified {status,body} with
  clear/call markers; error_stage enum value/oci/other, unknown stage
  treated as value 400, oci 502 marker string.
- diskless_rebuild defaults {ad,subnet,keys,shape,ocpus,memory},
  shape_tuple [shape,ocpus,memory]; ad/subnet placeholder checks before
  error_stage; keys placeholder cleared to "".
- delete_orphan allow bool-coerced (guarded), delete_volume allow passed
  through raw.
- sftp_body_parse: parsed/second inputs simulate double JSON decoding;
  validation_error takes precedence.
- body_defaults required lists and constants routes paths/methods are
  semantic derivations (/api/rescue/...).
- format_orphan sourceBackupId falls back to camelCase input key.
