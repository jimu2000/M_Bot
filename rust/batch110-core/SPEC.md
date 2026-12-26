# Batch110 SPEC — tgbot small modules (VERSION 3.56, zh)

Source: leader-circled pure-logic spec for tgbot small modules
(cpu_model/guard_key/ipv6_toggle/menu_tracker/ssh_keygen/backup_watch),
VERSION 3.56. Python is the specification; `batch110_pure_spec.py` is
the executable mirror, Rust must match it item-by-item on
`fixtures.json`. Shadow pool only: not deployed, not hooked into
execution, not pushed to GitHub. Delivery via hub attachment only; no
interconnect file sharing.

## Protocol
- One JSON object on stdin: `{"schema_version":1,"op":"<op>","input":{...}}`
  (stdin capped at 1MiB), one JSON object on stdout:
  `{"ok":true,"result":{...}}`.
- Error envelopes with nonzero exit: `bad_json`, `bad_schema_version`,
  `unknown_op`, `bad_input`, `internal`. Failure falls back to Python.
- Pure logic: no network/file/env/system-time access. Time (`now`),
  subprocess and SSH results are inputs; side effects are
  `calls`/`store`/`pending` markers. Synthetic instances/paths/IPs
  (documentation ranges); credentials are presence only.

## Ops (37)
parse_cpu_model, cpu_cache_invalidate, cpu_cache_load,
cpu_cached_entry, cpu_save_model, cpu_delete_entry, cpu_prune_stale,
host_for_ip, cpu_labels, fetch_cpu_model, cpu_cached_error,
cpu_save_error, get_cpu_model, guard_default_path, guard_configured,
guard_label, guard_tighten, guard_ensure, ipv6_constants,
detect_sysctl, ipv6_set_command, ipv6_read_command,
parse_ipv6_disabled, parse_global_ipv6, probe_ipv6_disabled,
disable_ipv6, enable_ipv6, markup_equal, safe_edit_message,
delete_message_safe, delete_live_message, forget_live_message,
menu_reply, ssh_keygen, validate_pasted_key, backup_watch_thread,
start_backup_watch.

## Rules (verbatim where circled)
- cpu parse: empty → None; first-colon value; `(R)`/`(r)` removed,
  whitespace collapsed; AMD EPYC three words, Ampere two, Intel four,
  Neoverse-N1 → Ampere Altra, else first 40 chars. Command
  grep/lscpu, timeout 20.
- cpu cache: invalidate at=0/data={}/path=None; load memory hit when
  path equal and now-at<5, read error/non-dict → {}, update memory;
  cached/save/delete/prune: id/model falsy no-op, entry model,
  save atomic+invalidate, delete error/non-dict/missing returns,
  prune stale empty → 0 else delete+atomic+count.
- host_for_ip: ip/key falsy → None; recorded port wins over port;
  host/port/id/recorded/username/key/auto_trust true.
- cpu labels/fetch: bilingual labels; host falsy → not configured;
  run error detail `[:300]` or class/stage name; nonzero code detail
  first line `[:120]`; unparsable → no output; else model.
- cpu error cache: entry error; save error never overwrites a model,
  error `[:300]`, checked stamp; get non-force returns cached
  model/error, fetch saves model or error, force failure falls back
  to cached model else None.
- guard: default `.ssh/mbot_guard` under data dir; configured =
  path is file; label zh/en configured/not; tighten parent 0700,
  private 0600, public 0644; ensure expands target, existing →
  tighten (error warning) + set config env setdefault → (True,False);
  keygen missing → False; parent 0700, mkstemp/close/unlink,
  keygen ed25519 `-N '' -C mbot-guard`, timeout 30, env passed;
  nonzero code stderr `[-200:]` → False; link FileExists → tighten
  (True,False); public link; finally unlink tmp pair; tighten;
  OSError/subprocess → False; set env + info → (True,True).
- ipv6 constants: sysctl/ip absolute candidates, detect, proc
  disable/enable/ifaces/read templates, wait 10, poll 1, forbidden
  fragments.
- detect_sysctl: error/nonzero → None; stripped output only
  `/sbin/sysctl` or `sysctl` accepted.
- set/read command: sysctl template plus proc disable/enable/read.
- parse disabled: stripped `1` true, `0` false, else None; parse
  global: first `inet6 <addr> scope global`.
- probe: error/nonzero → None else parse. disable: set-1 command,
  code/error fails, probe not True → verification failure, else
  True. enable: set-0 command, per-iface sysctl fill, deadline
  max(0,wait), poll for global address, timeout → address not
  recovered, sleep between polls.
- menu markup_equal: None/to_dict/inline empty → None, normalized
  compare. safe_edit: same text+markup → no edit; not-modified →
  None; not-found → chat send or None; else raise marker.
  delete_safe: missing chat/id returns, delete error debug log.
  delete_live/forget: pop live, delete old unless excepted; forget
  pops only. reply: query answer swallowed, tapped cleaned, message
  not gone → reply, else chat send, else None; chat deletes tapped
  once except sent; markup → live=sent else pop live.
- ssh_keygen: missing binary → unavailable; mkdtemp, `id_ed25519`,
  check, timeout 30, devnull stdin, pipes; timeout/called →
  unavailable; read public stripped, private presence only; finally
  rmtree ignore-errors. validate_pasted: ValueError → (False, str),
  private key / malformed rejected, else (True, None).
- backup_watch: timeout → 💾 timeout minutes, other error → 💾
  unknown, AVAILABLE → complete, else failed + state; group
  bootbackup dual notify. start_watch: missing token/chat/id → None,
  else daemon thread marker returned.

## Reconstruction ambiguities (to verify against original)
- Input field names and return shapes: flat helper dicts with `ok`,
  keyboards `[[{text,callback_data}]]`, `calls`/`logs`/`state`
  markers; callback dispatch is not modelled here.
- error_stage enum run/read/write/keygen/timeout/called/
  not_modified/not_found/other (plus exists/os/value sub-stages);
  unknown stages fall through to the success path except where a
  stage is explicitly matched.
- CPU command string, label wording, cache file name
  `cpu_models.json`, entry stamp field `checked_at`, cache memory
  hit requires nonzero `at`; string cache entries read as model.
- Guard env key name `MBOT_GUARD_KEY`, tmp name `.mbot_guard.tmp`,
  default data dir unset → bare `.ssh/mbot_guard`; `~` expansion
  only with a `home`/`data_dir` input.
- IPv6 templates (all+default sysctl/proc, ifaces `ls`, read `-n`),
  forbidden fragment list, detect accepts only the two circled
  paths; enable poll results consumed as a queue, attempts capped
  at floor(wait/poll)+1, sleep markers between attempts.
- Menu parse mode default HTML; live state accepted as
  `{live:{chat:id}}` or flat `live_message_id`+`chat_id`; markup
  normalization keeps text/callback_data/url only.
- ssh_keygen public key is a synthetic placeholder unless supplied;
  private key is presence only. backup max_seconds default 1800,
  minutes floor-divided; start_watch thread is a marker dict.
- strip/lower/upper/format approximations; lengths count Unicode
  code points; numeric strings accepted in numeric positions.
