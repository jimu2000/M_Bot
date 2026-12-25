# Batch77 SPEC — web/routes/iam second half (VERSION 3.42)

Source: public-version route specification relayed by 老大 2026-12-25
(18:54 CST), VERSION 3.42. Synthetic profile/users only; credentials
presence-only (private/password never values). Shadow pool only: not
deployed, not hooked into execution, not pushed to GitHub.

## Envelope
Request `{schema_version:1, op, input}` on stdin; response
`{schema_version:1, ok, result}` on stdout. Error codes: bad_json /
bad_schema_version / unknown_op / bad_input / internal; failures exit
nonzero so the Python wrapper falls back. Pure logic: no network, file,
environment, system time, or unsafe. Side effects are input/call markers.

## Ops (20)
list_api_keys_route, upload_api_key_route, create_api_key_route,
delete_api_key_route, reset_password_route, update_iam_user_route,
add_to_group_route, list_groups_route, list_policies_route,
list_user_groups_route, remove_from_group_route, delete_policy_route,
delete_group_route, delete_mfa_route, update_policy_route,
iam_capability_route, list_roles_route, set_role_route,
iam2_body_defaults, iam2_constants.

Routes return `{status, body}` with `body.ok` plus `call` markers.
Order preserved per spec: hidden→authorize (keys list);
empty-public→protected→authorize (upload); protected→authorize→current
(delete key); group_id→protected→data→list/match→authorize→capability
(add); protected→data→list/match→authorize→capability→lock recheck→
Administrators-current (remove); statements validation after authorize,
before capability (update policy).

## Ambiguities (reconstruction, pending 老大核对原文)
- Input field names and return shapes are designed: route
  `{status,body}` with call markers; denied/protected_denied/data_denied/
  capability_denied inputs (dict passthrough, string message, truthy
  generic); capability dict {is_admin,can_manage} gates, add/remove
  "admin/manage" interpreted as either passes, denial text = manage text.
- error_stage enum value/other/oci/runtime plus list_value/list_other
  (group list stage), corrupt/os (roles); unknown stage ignored; other
  status defaults 502 (roles 500), explicit status passthrough.
- create_api_key key_data tuple [key, pem_present] or dict (password-ish
  keys stripped), users list replaces profile_name on id+name match,
  config passthrough or constructed {profile,user,fingerprint,tenancy,
  region}; private_present overrides.
- reset_password password_present defaults true; long Identity Domains
  text only when current and error contains NotAuthorizedOrNotFound or
  PATCH request failed.
- add/remove group match by id in groups list, resolved name strip,
  request/query group_name ignored; add returns group_name resolved-or-null,
  remove returns resolved verbatim (may be empty string).
- list routes profile = data_profile or profile; list_user_groups also
  returns user when id present; value-error defaults: unknown account
  (groups/policies/capability/keys), own label otherwise.
- update_policy statements from body else input; result.policy passthrough
  else id. delete policy/group return id under policy/group.
- capability data dict merged into body, non-super groups cleared,
  super from input else data.role.
- roles: list sorted by OCID key, suffix last 4, label map fallback role
  itself; set_role valid override else ocid1.user. prefix + length,
  old from input else old_roles map; corrupt old-table text short form.
- strip approximations: Python str.strip vs Rust trim (unicode whitespace
  sets differ slightly); sorted = codepoint order.
- body_defaults/constants route paths and methods are semantic derivations
  under /api/iam/...; reauth_write marker true.
