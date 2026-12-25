# Batch105 SPEC — tgbot/handlers 前段 (VERSION 3.55, zh)

Source: public handlers text/menu-state/cache/command pure logic, as
circled by 老大 2026-12-25 (VERSION 3.55, zh). Python spec
(`batch105_pure_spec.py`) is the sole specification; Rust mirrors it.
Shadow pool only: not deployed, not hooked into execution, not pushed.

## Envelope
`{"schema_version":1,"op":...,"input":{...}}` on stdin (1MiB cap) ->
`{"ok":true,"result":{...}}`; errors `bad_json` / `bad_schema_version` /
`unknown_op` / `bad_input` / `internal`, nonzero exit; Python falls back
to the original implementation on any failure. Time is an input;
credentials are presence only and never echoed.

## Ops (25)
- `action_verb(action,lang)`: i18n key `instances.verb_<action>`, zh/en
  verb table, unknown action echoes itself.
- `welcome_text/help_text(lang)`: zh/en constants.
- `oracle_menu_text(lang,count|items)`: `oracle.menu_title` with
  count = len(menu items) by default.
- `handlers_constants`: LIST_TTL 30, DETAIL_TTL 12, page size, menu
  items, zh welcome/help/oracle/not_implemented/instance_gone texts.
- `dispatch_extra(item,import_ok,dispatch_exists,handled)`: import
  missing -> handled=false + warning log; no dispatch -> false; else
  handled is not False (null/0 count as handled).
- `handle_confirm_extra(action,idx,tail,...)`: same guards; handler
  args are 4 with a truthy tail, else 3; handled is not False.
- `menu_states_safe(import_ok,get_exists,states,error)`: import /
  non-callable / error -> states null; dict states pass through.
- `current_account_label(profile,label,region,home_region,
  region_label)`: import/label error -> profile; region differing from
  home appends ` · <region_label|region>`; region error is swallowed.
- `unwrap_data(data)`: dict with `data` key unwraps it, else data or {}.
- `clear_list_cache(state)` / `clear_detail_cache(state,id)`: clear
  cache+inflight, generation+1 (id ignored); TTL 30 / 12.
- `fetch_list(instances,ips,error,lang,generation,
  current_generation,now,label)`: list error -> fmt error + back
  keyboard, instances null; zip public-ip onto instances; text +
  detail/refresh/back keyboard; cache entry (expires now+30) only when
  generation still current.
- `load_list(profile,region,lang,refresh,entry,inflight,now,result)`:
  key triple; fresh entry (now<expires, no refresh) -> cache + store;
  inflight -> shield marker; else create+shield+cleanup markers;
  instances non-null -> store.
- `fetch_detail(detail,ip,error_stage,generation,current,now)`:
  gather-style; detail exception -> detail null (ip kept unless other);
  cache (now+12) only when generation current; returns pair.
- `get_detail(profile,region,id,entry,inflight,now,result)`: fresh
  entry -> cached pair; inflight shield / create+cleanup markers.
- `start_command(lang)`: welcome + main keyboard reply.
- `help_command(lang)`: help reply_text.
- `lang_command(user_id,lang,new_lang)`: toggle/set, switched_en /
  switched_zh text, main keyboard in new lang.
- `oracle_command(lang,states,label)`: oracle text (label prefixed) +
  page-0 keyboard with state markers.
- `instances_command(lang,text,keyboard)`: load_list + reply markers,
  text/keyboard passthrough with defaults.
- `cleanup_switch(import_ok,delete_exists,chat_id,query_message_id,
  current_message_id,message_ids)`: import/non-callable -> nothing;
  delete tracked ids except current, only with a chat id.
- `oracle_menu_callback(data,lang,new_lang,states,label,text,
  keyboard,dispatch_handled)`: answer + clear_cpu_cache; o:lang toggle
  + cleanup + oracle in new lang; o:menu cleanup + oracle; o:page:N
  (int error -> 0); o:instances load+edit; other o:<item> dispatch,
  unhandled -> not_implemented + back.
- `instance_list_callback(lang,text,keyboard)`: answer, clear list
  cache, load refresh, edit.
- `noop_callback`: answer only.

## Reconstruction ambiguities (for 老大 to verify)
- Input field names and return shape (flat dict with ok, keyboard
  [[{text,callback_data}]], calls/store markers).
- error_stage enum import/label/region/list/detail/other; unknown
  stages fall through to the success path.
- Welcome/help/oracle/not_implemented/instance_gone wording and the
  verb table reconstructed; menu items assumed 12 entries
  (instances/boot/changeip/users/monitor/presets/quota/tasks/cost/
  domains/firewall/bark), page size 8, labels with ✅/⬜ state prefix.
- Callback formats assumed o:menu/o:lang/o:page:N/o:instances/o:<item>,
  i:detail:<idx>/i:refresh; confirm handler args assumed
  [query, action, idx] (+tail).
- Cache entry shape {instances|detail, ip, expires_at|expires|expiry,
  generation}; load result may be a list or {instances,text,keyboard};
  generation defaults to entry generation+1; now defaults to 0.
- fetch_list zip stops at the shorter list, remaining instances keep
  any existing public_ip; label suffix uses full-width parentheses.
- cleanup_switch message_ids tracked list plus query id, deduped,
  current excluded, chat_id null suppresses all deletes.
- lang only "en" is English, everything else zh; strip/format
  approximations.
