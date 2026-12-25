# Batch107 SPEC — tgbot/handlers_menu (VERSION 3.55, zh)

Source: handlers_menu pure logic as circled by 老大 (oci/raninfo/admin/me).
Python spec `batch107_pure_spec.py` is the sole specification for this
shadow-pool mirror; Rust binary is JSON stdin/stdout, `schema_version=1`,
error codes bad_json/bad_schema_version/unknown_op/bad_input/internal,
nonzero exit on failure, stdin capped at 1MiB. Pure logic only: no
network/file/environment/system time; time is an input; side effects are
calls/state/keyboard/pending markers. Synthetic profile/file only;
password appears only as presence/length/character classes, never
plaintext in fixtures or outputs.

## Ops (27)
handlers_menu_constants, menu_reply, clear_oci_pending, oci_command,
handle_oci_text, oci_callback, handle_oci_document,
handle_oci_text_input, clear_lockout, clearlock_command,
generate_password_shape, reset_admin_password, password_expired,
prune_password_file, discard_password_file, read_password_once,
expire_password_job, raninfo_command, execute_reset_admin,
raninfo_callback, read_version, count_running, me_command,
admin_keyboard, menu_confirm_keyboard, admin_command, admin_callback.

## Key rules
- BOT_COMMANDS 17 (start/help/oracle/instances/lang/bark/rescue/domain/
  oci/command/pubkey/uploadapi/oproxy/clearlock/raninfo/me/admin),
  SKIPPED 8, password length 20, TTL 86400, action resetadminpw,
  upload cap 65536, pending TTL 600 (now-created>600 expires).
- oci flow: command pops ua/pending_input and sets oci_awaiting; text
  over cap / parsed error / prepared error rejected; empty new profiles
  with no fresh cloudflare clears pending with skipped warning; confirm
  oci:confirm commits profiles, then cloudflare, then compartments;
  compartments failure still clears and reports partial success.
- Document: silent unless oci_awaiting and not ua_awaiting; extension
  txt/conf/ini, size/raw over 65536 rejected, decode/download error
  reported. Text input silent on pending_input/ua/bind-domain zone or
  when not oci_awaiting.
- Password: generated shape is ascii letters+digits, length 20 default,
  retry until both classes present; reset writes env hash, parent
  makedirs 700, mkstemp .mbot-pw-, newline, replace, chmod 600, tmp
  unlink on error, returns file/admin only. Expired when mtime unreadable
  or age>TTL; prune/discard/read-once/expire-job marker semantics as in
  spec (expire job returns when |now-created|>5).
- raninfo: prune + register resetadminpw target 0, confirm text warns
  session invalidation, SSH cat, 24h; execute schedules expire job
  86400, notify Markdown with 0600/cat/retrieved, restart; notify and
  restart failures reported separately; callback discards (阅后即焚).
- me/admin: version 未知/v-prefixed, labels, ID, @username/未设置,
  account count, per-profile RUNNING or query-failure line; admin
  keyboard status/restart-web/restart-bot/version, confirm flows with
  progress text, runtime failure ❌.

## Reconstruction ambiguities (待老大核)
- Input field names and return shapes (flat helper dict with ok,
  keyboard [[{text,callback_data}]], calls/state/pending markers).
- error_stage enum value/os/cf/compartments/runtime/notify/restart/
  decode/other (plus file_not_found/job/unlink_os/download
  sub-stages); unknown stages fall through to the success path except
  where a stage is explicitly matched.
- BOT_COMMANDS Chinese descriptions and the SKIPPED 8 list are
  reconstructed; oci/confirm/result/raninfo/admin wording rebuilt from
  the circled keywords; five keys user/fingerprint/tenancy/region/
  key_file.
- profiles entries accept profile|name and flat or fields{} values;
  skipped entries string or {profile|name|reason}; cf_saved accepts
  true/"saved"/"exists"/false; added_vars list or dict (keys sorted);
  commit results default derived from pending profiles; write/CF
  failure keeps pending for retry, compartments failure still clears.
- Default password file ~/.mbot-admin-password and config path
  ~/oci_config assumed; generate_password_shape takes candidate shapes
  {length,has_letter,has_digit} instead of plaintext choices.
- expire_password_job: mtime error returns silently; created check
  |now-created|>5 returns; unlink_os stage models the OSError warning.
- strip/lower/len approximations; length counted in Unicode code
  points; numeric strings accepted where numbers are expected.
