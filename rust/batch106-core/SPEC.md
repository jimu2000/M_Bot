# Batch106 SPEC — tgbot/handlers 后段 (VERSION 3.55, zh)

Source: public handlers CPU/detail/action/confirm/cancel/error pure
logic, as circled by 老大 2026-12-25 (VERSION 3.55, zh). Python spec
(`batch106_pure_spec.py`) is the sole specification; Rust mirrors it.
Shadow pool only: not deployed, not hooked into execution, not pushed.
handlers 至此全覆盖。

## Envelope
`{"schema_version":1,"op":...,"input":{...}}` on stdin (1MiB cap) ->
`{"ok":true,"result":{...}}`; errors `bad_json` / `bad_schema_version` /
`unknown_op` / `bad_input` / `internal`, nonzero exit; Python falls back
to the original implementation on any failure. Time is an input;
password is presence only and never echoed.

## Ops (9)
- `cpu_deduped(id,host,tasks,cooldown,now,model,error_stage)`: falsy
  id -> model null; existing task -> deduped await + cleanup shield;
  now < cooldown until -> cached model; else semaphore(2) detect,
  detect error / falsy model -> cooldown now+60, truthy model pops
  cooldown; cleanup shield marker.
- `clear_cpu_pending(state)`: pop `_cpu_pending_msg`, other keys kept.
- `refresh_cpu_later(pending,message_id,model,os_version,detail,ip,
  state,idx,lang,domains,password_present,error_stage)`: model error
  -> model null; os error -> cached os; pending message mismatch ->
  stale, no edit/pop; else pop pending and edit detail (cpu_error /
  cached when model falsy, password presence, os, domains, actions
  keyboard by int idx, HTML); BadRequest not modified / not found is
  swallowed, other BadRequest raises (marker).
- `detail_callback(data,inst,lang,pair,domain,cpu_cached,host,
  os_cached,password_present,message_id)`: answer; unresolved inst ->
  instance_gone + back; list ip from public-ip/public_ip; gather
  pair/domain (domain error -> unknown [], detail error -> fmt error
  + back, ip error -> ip empty); state unwrap lifecycle; RUNNING + ip
  + cpu not cached + host -> pending detection display, else cached
  model display; edit detail (cpu_error, password presence, os,
  domains, actions keyboard int idx + state, HTML); pending message
  present -> create refresh task marker.
- `action_callback(data,inst,lang,dispatch_handled)`: answer + clear
  cpu pending; unresolved -> gone; name or id[-4:]; dispatch actions
  ip/resize/rename/dd/console/bootswap/bootbackup/bootbackup-del set
  pending_idx, item ip->changeip, unhandled -> not_implemented;
  non-core actions -> not_implemented; terminate HTML-escapes name
  (quote=False), registers confirm target id; other core actions ->
  confirm text + keyboard.
- `confirm_callback(data,inst,lang,extra_handled,profile_error,
  validate,error_stage)`: answer; action/idx/tail parsed; non-core
  extra unhandled -> not_implemented, handled -> extra marker;
  unresolved -> gone; name + verb; profile error -> ❌; terminate
  validate falsy -> ❌ error, confirmed id mismatch -> ❌ target
  mismatch; dispatch error -> fmt error; success clears list/detail
  caches, terminate also deletes cpu/credential, done text + back.
- `cancel_callback(lang)`: answer, edit common.cancel, forget_live.
- `unknown_command(lang)`: reply common.unknown_command.
- `error_handler(error,chat,message,lang,notify_error)`: not
  modified / query too old -> debug return; edit message not found ->
  warning + chat send error.message_gone (notify error swallowed);
  else exception log + fmt_error reply (reply error swallowed);
  missing lang/update -> zh.

## Reconstruction ambiguities (for 老大 to verify)
- Input field names and return shape (flat dict with ok, keyboard
  [[{text,callback_data}]], calls/state/pending markers).
- error_stage enum detect/model/os/bad_request/profile/validate/
  dispatch/not_modified/message_gone/other (plus detail/domain/ip
  sub-stages in detail_callback); unknown stages fall through to the
  success path except cpu_deduped detect/other and confirm dispatch/
  other.
- Callback formats assumed i:detail:<idx>, i:action:<action>:<idx>,
  confirm:<action>:<idx>[:<tail>], x:cancel, i:refresh, o:menu;
  detail/actions/confirm/cancel/unknown/message_gone wording and the
  verb table reconstructed.
- cpu_deduped: tasks dict keyed by id (truthy = in-flight, model read
  from task dict), cooldown dict {id:{until,model}} or a bare until
  number, cached model from cooldown entry / cached_model; semaphore
  fixed at 2, cooldown 60s.
- refresh_cpu_later: stale check after model/os resolution; cpu_error
  and cached both = model falsy; status input not modelled beyond
  markers; BadRequest matched on error text substrings.
- detail_callback: pair as {detail,ip} or [detail,ip]; cpu_cached as
  bool / model string / {model}; domains as strings or {name|domain};
  detail text lines (name/state/shape sans VM.Standard./ip/cpu/os/
  domains/password presence) reconstructed; actions keyboard by
  RUNNING/STOPPED/other state.
- action/confirm: name fallback id[-4:] only in action_callback
  (confirm uses display_name/name/?); terminate confirmed id from
  confirmed_id/confirmed/validate dict/tail; validate as bool or
  {ok,error,confirmed_id|target}; extra handling only for non-core
  actions.
- error_handler: chat/message presence as truthiness; notify_error
  marks the send/reply raising and being swallowed.
- strip/lower/upper/html-escape/format approximations; lang only
  "en" is English, everything else zh.
