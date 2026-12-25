# Batch75 SPEC — web/routes/email (VERSION 3.42)

Pure-logic mirror of the email route group. 21 ops: list_senders_route,
create_sender_route, list_email_users_route, create_smtp_route,
list_email_domains_route, create_email_domain_route, get_email_domain_route,
delete_email_domain_route, get_dkim_route, repair_dkim_route,
email_dns_records_route, email_test_send_route, cf_configured,
find_cf_zone, apply_cf_dns, public_setup_task, setup_start_route,
setup_get_route, setup_continue_route, email_body_defaults, email_constants.

Envelope: schema_version=1, {schema_version, ok, result|error{code,message}};
error codes bad_json/bad_schema_version/unknown_op/bad_input/internal;
failure exits nonzero; Python wrapper falls back on any failure.
No network/file/env/time/unsafe in Rust; side effects are inputs/call markers.
Synthetic profile/domain/address only; password presence-only, never a value;
public task strips smtp_password.

Wording verbatim: protected super-admin SMTP credential refusal, test-send
SMTP/OS 502, CF zone missing, CF record create failure, setup task 404,
domain format invalid, CF not configured / manual DNS guidance, wizard done,
unknown wizard step. Create-SMTP order: protected/authorize/create.
Setup steps: dkim_records/dns/verify/test_send/done; DKIM still-creating
Value error returns ok with message and does not advance; dns auto without
CF does not advance; verify requires domain and DKIM both ACTIVE (upper).

## Reconstruction ambiguities (for leader check vs original)
- Input field names and return shapes are designed: routes {status,body}
  with call markers; pure ops flat dicts; merge routes spread status/result
  dicts into body (non-dict under "result").
- error_stage enum value/oci/smtp/os/authorize plus resolve_/list_/create_/
  get_/delete_/repair_/ensure_/records_/apply_/status_/effective_/host_/
  send_ prefixes; oci is a 502 marker string, smtp/os the fixed 502 wording,
  authorize a 400 with error_text/authorize_error; unknown stage ignored.
- list_email_users: visible list overrides users; hidden int or list length,
  zeroed unless role super_admin; caller defaults to profile/default.
- create_smtp: credential passthrough minus smtp_password/password keys,
  credential_present flag; description defaults "mbot".
- create_email_domain: domain input passthrough, else constructed
  {name stripped, description or None}.
- email_dns_records: domain passthrough (dict or name), created bool.
- find_cf_zone: strip/lower approximation, longest suffix match, first wins
  ties; returns zone_id/matched_name.
- apply_cf_dns: results keyed by record index string or name, dict
  {ok,created} or bool, absent means success; only required records create,
  proxied false ttl 1; missing zone returns {ok:false,error,...} flat shape.
- setup_start: valid input overrides basic domain check (labels/dot/length
  approximation); repr approximated with single quotes; task_id default
  "setup-task", detail default "", test field name assumed; created dict id
  or bare value becomes domain_id.
- setup_continue: status accepts domain_state/domain/state and
  dkim_state/dkim/dkim_status, strip/upper approximation; task status dict
  {domain,dkim,verified} and dkim_created field assumed; dns records from
  task first; mode strip/lower, non-auto treated as manual; cf_configured
  input overrides task; test_send stores result under task.test.
- body_defaults required representation and constants routes path/method
  (/api/email/...) are semantic derivations.
