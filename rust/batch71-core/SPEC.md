# Batch71 SPEC — web/routes/profiles (VERSION 3.42)

Source: leader spec in interconnect chat 2026-12-25 (public VERSION 3.42),
synthetic profile / fake PEM shape only, credentials presence only.
Shadow pool only: not deployed, not hooked into execution, not pushed
to GitHub.

Envelope: schema_version=1, op dispatch, error codes bad_json /
bad_schema_version / unknown_op / bad_input / internal, failure nonzero
exit, Python fallback on failure. Only dependency serde_json 1.0.157
(preserve_order). stdin/stdout only; no network/file/env/time/unsafe.
Side effects are markers only (call/clear/write).

Ops (15): pending_create, pending_consume, pending_reset,
is_private_key, key_under_home, configured_key_files, ordered_regions,
list_profiles_route, profile_role_route, refresh_profiles_route,
upload_key_route, delete_profile_route, parse_profiles_route,
commit_profiles_route, profiles_constants.

## Reconstruction ambiguities (for leader check)
- Input field names and return shape: routes unified {status,body} with
  call markers; pending store is a list of {id,expires,profiles,cf}
  entries (dict in original), token input is a marker ("<token>" when
  absent), pending_create replaces same-id entry; consume pops first
  match, expiry check after pop.
- is_private_key: parse_results values ok/ssh/os/value/import_error;
  import_error anywhere fails before trying; os/value abort remaining
  kinds, ssh/missing/other continue RSA -> Ed25519 -> ECDSA.
- key_under_home: posix normpath approximation (collapse ./../, no
  symlink/expanduser resolution), home="/" prefix is "/".
- ordered_regions: home first even if absent from codes, rest sorted
  unique by string form; label fallback is the code itself.
- list_profiles: profiles entries {name,region,label}; counts/regions/
  key_files/labels/display keyed by profile name; exists may be dict
  by name or key path, list of existing paths, or bool; count default
  0, display fallback label, label fallback name.
- refresh: bot_restart = added or removed non-empty; profiles sorted
  by string form; duplicate names collapse in added/removed only.
- upload/delete: profiles may be names or dicts; delete doomed is the
  key path (bool true also accepted as presence), remaining entries
  dicts with key_file or plain paths; chmod marker 384 (=0o600).
- parse: parsed.error / prep_error passthrough 400; new entries
  {profile|name,region,label,key_file,renamed_from}; cf from input cf
  else parsed.cf; cloudflare token/email presence only, masked value
  supplied by caller; pending_id marker "<pending>" when absent.
- commit: pending {profiles:[{profile,key_file,under_home}],cf};
  uploads keyed by profile {len,is_key} validated for all entries
  before commit error stage; results {added,committed,pem_candidates}
  with fallbacks added<-committed<-pending names, candidates<-pending
  entries, under_home default true when absent; cloudflare
  {status: cf_status or ok} / skipped when no cf; compartments dict
  keys or list sorted, other values (error marker) -> []; restart =
  results truthy.
- constants routes paths/methods are semantic derivations
  (/api/profiles/...).
