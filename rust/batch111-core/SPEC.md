# Batch111 SPEC — tgbot/watchdog_auto (VERSION 3.56, zh)

Source: leader-circled pure-logic scope for `tgbot/watchdog_auto`
(status file path/load, record merge, probe state/labels, notify cooldown,
evaluate, install retry/schedule), VERSION 3.56. Python behaviour is the
specification; ambiguities below are recorded for leader verification
against the original. Shadow pool only: not deployed, not hooked into
execution, not pushed to GitHub. Delivery via hub attachment only.

## Protocol

One JSON object on stdin: `{"schema_version":1,"op":"<op>","input":{...}}`
(stdin capped at 1MiB). One JSON object on stdout:
`{"ok":true,"result":{...}}`, or an error envelope
`{"ok":false,"error":{"code":...,"message":...}}` with nonzero exit.
Error codes: `bad_json` / `bad_schema_version` / `unknown_op` /
`bad_input` / `internal`. Failure falls back to Python in the wrapper.
Pure logic only: no network/file/env/system-time access; time and
install/probe results are inputs; side effects are `calls`/`logs` markers;
synthetic instances/state only; credentials/tokens are presence only.

## Ops (21)

`watchdog_status_path`, `load_all_status`, `status_file_error`,
`load_status_for_write`, `watchdog_key`, `record_watchdog_status`,
`record_matches`, `find_watchdog_record`, `get_watchdog_status`,
`probe_output_valid`, `probe_state`, `probe_state_error`,
`record_probe_failure`, `watchdog_labels`, `should_notify_watchdog`,
`mark_watchdog_notified`, `evaluate_watchdog_status`,
`default_watchdog_install`, `default_watchdog_notify`,
`run_watchdog_install`, `schedule_watchdog_install`.

## Rules (as circled)

- Status path: override (expanded) → `MBOT_WEB_DATA_DIR` → web DATA_DIR →
  fallback `~/workspace/rbot-clone/web/data`, file
  `watchdog_auto_status.json`.
- Load: FileNotFound → `{}`; OSError/ValueError/non-dict → warning + `{}`.
  File error: FileNotFound → None, other → str, non-dict → 格式异常.
  Load-for-write backs a corrupt file up to `.corrupt-%Y%m%d%H%M%S`
  (replace, warning; backup failure also warning) and returns `{}`.
- Key: instance id, else `ip:<ip>`, else None.
- Record: makedirs 0700 + flock; probe while installing → None;
  expected `updated_at` mismatch (unless UNSET) → None; probe with same
  state/error and no last probe error returns current unwritten; otherwise
  merge fields (old values kept), clear last probe error, atomic write.
- Matches/find: owner missing-or-equal; direct id/`ip:` keys first, then
  scan by public_ip.
- Probe valid: exit 0 and a line starting `SCRIPT=`. Probe state priority:
  tampered > not installed > tripped > limited > disabled > enabled >
  failed. Probe errors only for tampered/tripped/limited/failed.
- Probe failure record: updates last error/at only, state untouched;
  missing record → None.
- Labels: bilingual guard labels, error in parentheses, last date `[:10]`
  suffix; enabled/disabled/probe/installing-failed/unknown/no-state/
  no-record wordings.
- Notify cooldown: missing record, changed signature, missing/unparseable
  last time → notify; otherwise `now-last >= 3600`. Marking merges
  signature + time atomically.
- Evaluate: empty/disabled → no issues; then not-installed, integrity
  baseline, cron, security/cron, systemd timers, selfheal, network
  conflict, in that order.
- Default install: bark config, put files, run install, vnstat.
  Default notify: token+chat telegram and/or bark, group
  `watchdog-auto`, dual.
- Run install: record installing; host None → error after 1 attempt;
  attempts at least 1; HostKey and watchdog/bark errors break without
  retry, others retry with sleep; success records enabled/install;
  failure records failed, cooldown-gated ⚠️ notify (name/ip/region/error,
  重装失败), notify failure only warning.
- Schedule: not forced + enabled same IP → skip; missing key/IP records
  failed 无公网 IP; in-flight → skip; otherwise mark in-flight, record
  installing, daemon thread `watchdog-auto-<key[:24]>`, finally discard.

## Reconstruction ambiguities (verify against original)

- Input field names and return shapes: flat helper dicts with `ok`,
  `calls`/`logs`/`records` markers, `value`/`key` fields.
- `error_stage` enum: file_not_found/os/value/hostkey/watchdog/notify/
  other (plus backup/bark sub-stages); unknown stages fall through to the
  success path except where explicitly matched.
- Override env names assumed `MBOT_WATCHDOG_AUTO_STATUS[_PATH]`; override
  without `.json` treated as a directory; `~` expansion needs `home` input.
- Record field names assumed id/public_ip/name/region/state/error/action/
  updated_at/last_probe_error/last_probe_at/notify_signature/notify_at;
  probe same-state shortcut and expected-updated guard as modelled.
- Probe status field names assumed tampered/integrity_ok/installed/
  tripped/limited/disabled/enabled/failed; evaluate check fields assumed
  cron_ok/security_ok/systemd_timers_ok/selfheal_ok/network_conflict.
- Label/error/evaluate/notify wordings reconstructed from circled
  keywords; guard_labels may override per state.
- Install defaults assumed attempts=3, interval=10; results queue consumed
  per attempt, missing result counts as success; host `type_error` flag
  models the one-argument host call.
- Timestamps parsed as UTC-naive ISO or epoch; notify signature is the
  error string; strip/lower/format approximations, lengths in Unicode
  code points, numeric strings accepted in numeric positions.
