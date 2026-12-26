# Batch109 SPEC — tgbot/bind_domain (VERSION 3.56, zh)

Source: leader-circled pure-logic spec for `tgbot/bind_domain`
(校验/绑定/同步/回调), VERSION 3.56. Python is the specification;
`batch109_pure_spec.py` is the executable mirror, Rust must match it
item-by-item on `fixtures.json`. Shadow pool only: not deployed, not
hooked into execution, not pushed to GitHub. Delivery via hub
attachment only; no interconnect file sharing.

## Protocol
- One JSON object on stdin: `{"schema_version":1,"op":"<op>","input":{...}}`
  (stdin capped at 1MiB), one JSON object on stdout:
  `{"ok":true,"result":{...}}`.
- Error envelopes with nonzero exit: `bad_json`, `bad_schema_version`,
  `unknown_op`, `bad_input`, `internal`. Failure falls back to Python.
- Pure logic: no network/file/env/system-time access. Time (`now`) and
  Cloudflare results are inputs; side effects are `calls`/`store`/
  `pending` markers. Synthetic domains/IPs (documentation ranges);
  credentials are presence only.

## Ops (27)
validate_subdomain, build_fqdn, find_existing_record, bind_record,
safe_unbind, sync_records, normalize_bind_instance, collect_bindings,
domains_for_ip, clear_bind_cache, get_cf_client, cf_error_text,
bind_reply_helpers, bind_start, bind_pick_zone, bind_overwrite,
bind_retry_keyboard, bind_resync, bind_callback, bind_text_input,
fetch_bind_instances, bind_overview, handle_domains, bind_detail,
bind_unbind_confirm, bind_unbind_yes, domains_callback.

## Rules (verbatim where circled)
- validate_subdomain: strip/lower/rstrip `.`; `@` valid; empty or
  >253 invalid; labels `^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$`, idna.
- build_fqdn: `@` → zone, else `sub.zone`.
- find_existing: A records, name lower-equal, first or None.
- bind_record: same content → exists_same; conflict without
  overwrite; update keeps proxied bool and ttl-or-1 and clears cache;
  create clears cache.
- safe_unbind: zone id mismatch → zone_not_found; missing/non-A →
  record_not_found; name lower/rstrip mismatch; content strip
  mismatch; else delete + clear cache.
- sync_records: old/new empty or equal → unchanged; client config →
  not_configured, other client error → failed `*`; zones error →
  failed; zone without id skipped; records error → failed with zone
  name/id; type-or-A with content == old; attempts max(1, n) update
  with proxied/ttl-or-1; status partial/failed/no_records/ok.
- normalize_instance: id, name/display/id, ip from three keys,
  state/lifecycle or empty.
- collect_bindings: by_ip strip; zones total >50 warning + truncate;
  empty by_ip → scanned 0; fetch zone missing-id/error → warning;
  workers min; scanned count; type/content strip match; domains
  sorted by fqdn.
- domains_for_ip: empty ip → no_ip; cache key profile/ip, hit when
  now < expires (copy); collect error → unknown; warnings → partial
  else ok; generation equal → cache now+60.
- clear_cache: generation+1, clear.
- get_client: configured first; fallback missing → config error;
  else fallback.
- cf_error: config/auth → cf_auth, not_found, rate_limit, else
  cf_failed (zh/en).
- Keyboards: zones name/id with non-active status suffix,
  `bd:zone:{idx}:{zidx}`, cancel; overwrite/cancel; clear
  pending/zones markers.
- start: pop pending_input; instance None → gone; name or id[-4:];
  no ip → no_ip; CF config → no_credentials + cf keyboard, other CF
  error → cf_error; empty zones; store zones + pending
  idx(str)/ip/name, pick_zone keyboard.
- pick_zone: idx string mismatch / zidx out of range → expired;
  zone id/name into pending, awaiting input, cancel keyboard.
- overwrite: existing/fqdn missing → expired; update A proxied
  ttl-or-1, clear; CF error → cf_error; clear pending,
  done_updated with old or `?`.
- resync: retry keyboard `bd:resync`; old/new missing → expired;
  failed names joined + first error + retry; success pops pending,
  updated names joined or `-`, done + back.
- callback: answer; action start idx / zone idx+zidx (int error -1)
  / resync / overwrite / cancel clears pending + cancelled / else
  param error.
- text_input: pending/zone missing → handled False; strip, invalid
  subdomain → invalid + cancel, handled True; fqdn bind, CF error →
  cf_error / other → cf_failed, handled True; same/created clears
  pending; conflict stores existing fields + overwrite keyboard.
- fetch_instances: attach IPs, lifecycle upper not
  TERMINATED/TERMINATING.
- overview: title; not_configured/error; warnings ⚠️; empty
  bindings; per-instance head name/ip/state; domains joined /
  no_ip / unknown / unbound; hint; text capped at 4000 chars.
- handle_domains: fetch error → load_failed; store normalized;
  collect warnings → partial; CF config → not_configured, other CF
  error → error with empty bindings; store result/status; rows
  `dom:inst:{idx}`, back `o:menu`, overview text.
- detail: out of range → expired; title name, ip or `-`; domains /
  unknown when status not ok (partial noted) / unbound; hint;
  `bd:start` bind, `dom:unbind` rows, back list; capped 4000.
- unbind_confirm: domain/zone/record missing → expired; pending
  zone/record/fqdn/content; unbind_yes / cancel to `dom:inst`.
- unbind_yes: pop pending; zone/record missing → expired;
  safe_unbind; CF error → cf_error / other → cf_failed; done +
  back list/`o:menu`.
- domains_callback: answer; list / inst int / unbind ints /
  unbind_yes / else param; int error -1.

## Reconstruction ambiguities (for leader check against original)
- Input field names and return shapes: helper flat dict with `ok`,
  keyboard `[[{text,callback_data}]]`, `calls`/`store`/`pending`
  markers, `dispatch` markers on callbacks.
- error_kind enum config/auth/not_found/rate_limit/other;
  error_stage fetch/collect/other (plus client/zones sub-stages in
  sync_records). Unknown stage falls through to the success path
  except where a stage is explicitly matched.
- Wording reconstructed from circled keywords (pick-zone prompt,
  subdomain prompt, done/conflict/expired, overview/detail lines,
  hint lines); cf_error zh/en wording likewise.
- validate_subdomain returns normalized value only when valid
  (`value: null` otherwise, `normalized` always); idna approximated
  by the ASCII label regex (non-ASCII labels invalid).
- bind_record create defaults proxied=false, ttl input-or-1;
  updated/created result dicts override the merged record.
- sync_records update_results is a consumed queue across records and
  attempts; missing results count as success; records error entries
  count as matched for status; `matched` field added.
- collect_bindings max_zones default 50, max_workers default 4,
  workers = clamp(min(max_workers, zones)); bindings keyed by IP
  with per-instance domains attached; zone records looked up by id
  then name; dict records value with error = fetch failure.
- domains_for_ip cache entry {domains,warnings,status,
  expires_at|expires}; store only when generation matches (missing
  generation counts as match); result list/dict forms accepted.
- Callback formats assumed `bd:start:{idx}`, `bd:zone:{idx}:{zidx}`,
  `bd:resync`, `bd:overwrite`, `bd:cancel`, `dom:list`,
  `dom:inst:{idx}`, `dom:unbind:{idx}:{didx}`, `dom:unbind_yes`;
  negative indices are expired (callback int error -1).
- bind_start name falls back to id[-4:] only when normalized name is
  empty; cf keyboard assumed `cf:add`.
- overview/detail instance source: result.instances first, else
  result.bindings by IP; domain label fqdn-or-name.
- strip/lower/rstrip/upper/format approximations; lengths counted
  in Unicode code points; numeric strings accepted in numeric slots.
