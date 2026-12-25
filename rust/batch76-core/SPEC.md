# Batch76 SPEC — web/routes/iam first half (VERSION 3.42)

Source:老大 chat spec 2026-12-25 (public VERSION 3.42), reconstructed pure
logic; synthetic profile/user only, credentials presence-only. Shadow pool:
not deployed, not hooked into execution, not pushed.

## Envelope
Request `{schema_version:1, op, input}` on stdin; response
`{schema_version:1, ok, result}` on stdout. Error codes `bad_json` /
`bad_schema_version` / `unknown_op` / `bad_input` / `internal`, failure
exits nonzero, Python wrapper falls back. Only dependency serde_json
1.0.157 preserve_order (crates.io, MIT OR Apache-2.0) + std.

## Ops (27)
translate_iam_message, short_iam_message, bound_profile, data_profile,
iam_cli, is_current_user, is_current_key, caller_user, is_super_admin,
protected_error, is_hidden_user, authorize_iam, detect_capability,
admin_capability_error, manage_capability_error, require_manage,
list_iam_users_route, create_iam_user_route, create_admin_route,
create_low_route, list_protected_route, add_protected_route,
remove_protected_route, create_bot_route, delete_iam_user_route,
iam_body_defaults, iam_constants.

Side effects (OCI IAM calls) are `call` markers; authorize/capability/
protected/last-admin outcomes are inputs (`denied`, `data_denied`,
`capability{is_admin,can_manage}`, `capability_denied`, `protected`,
`protected_checks`, `last_admin`, `error_stage` value/other/oci/runtime/
authorize, `error_text`, `short`, `status`). Bot private key is
`private_present` bool only, never a value. Wording verbatim per spec:
admin/manage capability, protected, description-size translation,
create-admin confirm, bot one-time notice, current-user and last-admin
delete refusals, protected-list last-one refusal. Delete order:
protected → authorize → current → lock verify → protected recheck →
last-admin check/error → protected atomic recheck → delete.

## Ambiguities (reconstruction, for老大核对原版)
- Input field names and return shapes designed: helpers return flat dicts
  ({message}/{profile}/{current}/{hidden}/{error}/{authorized,call});
  routes return {status, body:{ok,...}} with call markers.
- short_iam_message: `parsed` input simulates raw_decode result (absent =
  actually parse leading-{ JSON); `sanitized` input overrides sanitize();
  sanitize approximated as strip, else-branch truncated to 200 chars
  after sanitize; json/strip approximations.
- bound_profile returns {profile: bound or default, server_bound};
  data_profile profile = resolved or requested(stripped) or bound,
  error → 403 (dict passthrough); iam_cli tenancy falls back compartment.
- is_current_key normalizes both fingerprints strip+lower and requires
  current user match.
- authorize_iam: data_denied → 403 passthrough, authorize exception
  (error_stage=authorize or error_text) → 400 original text.
- capability gates: capability_denied flag or capability dict;
  is_admin/can_manage truthy passes, otherwise 400 capability text
  (admin_text override supported).
- require_manage denied → 403; list_protected denied → 403 fixed text;
  add/remove protected denied → 403 passthrough.
- list users: visible overrides users, hidden int/list length and zeroed
  unless super (super flag or role=super_admin), caller suffix last 4,
  value error default 未知账号, other error status input default 502.
- create user/admin/low: name/email empty check before authorize;
  admin confirm after authorize, before capability; result dict fields
  passthrough with defaults (admin True, billing body default True,
  manage False); group_error only when truthy; other-error short text.
- add_protected: seed_current uses caller OCID; valid input overrides
  ocid1.user. shape check; count from updated list else null.
  remove_protected count from updated else current arithmetic.
  list_protected sorted OCIDs, suffix-only entries.
- create_bot: email default api@example.com; config passthrough or built
  {profile:api_user,user,fingerprint,tenancy,region}; result name/group/
  policy defaults api_user/Group_for_Api_used/Api_User_Policy; other
  error uses error_text verbatim (not short).
- delete: protected_denied string overrides protected text;
  protected_checks[0] = recheck after lock verify, [1] = atomic recheck
  after last-admin; verify_error/last_error non-string truthy → empty.
- body_defaults/constants: field defaults per spec; routes/methods
  semantic derivation under /api/iam/...; reauth_write flag for write
  entries.
