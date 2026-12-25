# Batch103 SPEC — handlers_client 中段三 (VERSION 3.52, zh)

Source: public handlers_client uploadapi/document/text-dispatch pure logic,
as circled by 老大 2026-12-25 (VERSION 3.52, zh). Python spec
(`batch103_pure_spec.py`) is the sole specification; Rust mirrors it.
Shadow pool only: not deployed, not hooked into execution, not pushed.

## Envelope
`{"schema_version":1,"op":...,"input":{...}}` on stdin (1MiB cap) ->
`{"ok":true,"result":{...}}`; errors `bad_json` / `bad_schema_version` /
`unknown_op` / `bad_input` / `internal`, nonzero exit; Python falls back
to the original implementation on any failure.

## Ops (7)
- `uploadapi_command`: clear pending, awaiting=true, prompt text
  (txt/conf, R-Bot multi-profile five keys, optional [cloudflare],
  writes ~/oci_config, key_file root private key via scp), cancel kb.
- `build_confirm_text(profiles,skipped,cloudflare,cf_exists)`: count,
  per-profile region/renamed/user[-4:]/key_file vs original; empty ->
  no-new line; cloudflare exists-not-overwrite / also-save / save;
  skipped join; scp private-key note. Credentials never echoed.
- `build_result_text(results,added_vars,target,cf_saved)`: written count
  + target + names, key_ready vs scp list, cf saved/exists, added vars
  sorted + restart-to-switch note.
- `handle_uploadapi_text(text,parsed,prepared,cf_exists,now)`:
  len>65536 too long; parsed/prepared error; new empty and not
  (cloudflare and not cf_exists) -> pop awaiting, skipped/rename note;
  else pending {profiles,cloudflare,created_at=now}, confirm text,
  ua:confirm / x keyboard.
- `uploadapi_callback(data,pending,now,commit_results,cf_saved,
  added_vars,error_stage)`: non-ua:confirm -> parameter error;
  pending empty -> expired; created numeric and now-created>600 ->
  pop, 10-minute expiry; commit profiles (value/os error -> write
  failed, pending kept), commit cf (cf error -> CF failed), then
  compartments (error -> result text + vars-failed note, still pops);
  pop pending+awaiting, result text.
- `handle_document(awaiting,document,raw,error_stage,...)`: not awaiting
  or no document -> silent; file_name lower not txt/conf/ini -> reject;
  file_size or raw len >65536 -> too long; decode/download/other ->
  read failed; else download marker + handle_uploadapi_text(raw).
- `handle_text_input_dispatch(state,message_text)`: pending_input or
  bind-domain zone -> silent; dispatch order cmd -> pk -> px -> ua;
  no state -> silent. Time is an input; no system time.

## Reconstruction ambiguities (for 老大 to verify)
- Input field names and return shape (flat dict with ok, keyboard
  [[{text,callback_data}]], calls/pending markers, silent flag).
- error_stage enum value/os/cf/compartments/decode/download/other;
  unknown stages fall through to success path in callback, silent-ish
  in document only for listed stages.
- Prompt/confirm/result wording reconstructed from the circled spec
  keywords; five keys user/fingerprint/tenancy/region/key_file.
- profiles entries accept profile|name and flat or fields{} values;
  renamed_from|original_profile; skipped strings or {profile|name|reason}.
- cf_saved accepts true/"saved"/"exists"/false; added_vars list or dict
  (keys, sorted); commit_results default derived from pending profiles.
- Write/CF failure keeps pending for retry; compartments failure still
  pops and reports partial success.
- Document extension check only when file_name non-empty; raw_len may
  override raw; dispatch state flags cmd/pk/px/ua_awaiting plus
  <name>_awaiting aliases.
- strip/lower/len approximations: length counts Unicode code points.
