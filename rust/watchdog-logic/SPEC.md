# watchdog-logic SPEC (schema v1)

Shadow pure-logic module ported from jimu2000/M_Bot (MIT)
`tgbot/watchdog.py` + `tgbot/watchdog_auto.py`, main commit
`11b5a861b9165f690aa55c86f5af807f139da002`. No execution, install,
notification, SSH or write behavior. Python remains the live path.

## Transport

- JSON stdin -> JSON stdout, one request per process.
- Request: `{"version": 1, "op": "<op>", ...params}`.
- Success: `{"ok": true, "version": 1, "result": {...}}`, exit 0.
- Parse/schema/unknown-op/oversize failure:
  `{"ok": false, "version": 1, "error": {"code", "message"}}`, exit 2
  (Python wrapper falls back to the reference implementation).
- stdin hard cap 1 MiB (`input_too_large`).
- std-only, zero third-party dependencies.

## Ops

| op | params | result | source |
|---|---|---|---|
| `parse_bark_url` | `url` | `{server, device_key}` (nulls when unparseable) | watchdog.py `parse_bark_url` |
| `bark_settings_for_install` | `bark_cfg` `{url, key}` | `{settings: {server, device_key, enc_key} \| null}` | watchdog.py `bark_settings_for_install` |
| `validate_watchdog_settings` | `settings` `{url, key}` | `{valid, errors[], server, device_key, enc_key_length}` | defined below |
| `parse_probe_output` | `text` | full status dict (installed/auto/enabled/mode/tripped/limited/cron/timer/systemd_available/disabled/security_*/selfheal_installed/integrity_ok/tampered/degraded/healthy/sha256/security_sha256/selfheal_sha256/network_conflict/old_ultimate_cron) | watchdog.py `parse_probe_output` |
| `guard_status_label` | `status`, `lang` (zh/en), `auto_state`, `auto_error` | `{label}` | watchdog.py `guard_status_label` |
| `parse_extracted_keys` | `text` | `{device_key, enc_key}` (placeholders cleared) | watchdog.py `parse_extracted_keys` |
| `status_labels` | `record`, `probe` | `{state, label_zh, label_en, error}` | watchdog_auto.py `status_labels` |
| `should_notify_failure` | `record`, `error`, `now_ts` | `{should_notify}` (1h same-signature cooldown) | watchdog_auto.py `should_notify_failure` |
| `evaluate_probe` | `status` | `{issues[]}` (Chinese issue strings) | watchdog_auto.py `evaluate_probe` |

## Defined semantics / ambiguities

- `validate_watchdog_settings` has no verbatim source function. It
  mirrors `bark_settings_for_install`'s checks and reports them:
  `bark_url_invalid` when the URL does not parse to a server,
  `bark_device_key_missing` when it parses without a device key
  (unreachable through `parse_bark_url`, kept for completeness),
  `bark_enc_key_length` when the encryption key is not 32 chars.
  `valid` is true iff `errors` is empty, matching
  `bark_settings_for_install(...) is not None`.
- `should_notify_failure`: `last_notified_at` is parsed as ISO-8601.
  Offset-aware values (what `record_status` writes) match Python
  exactly. Naive values are treated as UTC in Rust; Python's
  `datetime.fromisoformat(...).timestamp()` would use local time.
  Callers should pass offset-aware timestamps (fixtures do).
- `parse_bark_url` mirrors `urllib.parse.urlparse` for http/https
  URLs: scheme case-insensitive, server is `scheme://netloc`
  (port/userinfo preserved), device key is the first path segment,
  query/fragment ignored.
- `guard_status_label`: a missing/null/empty-object `status` is
  "unknown", mirroring Python's `if not status`.
- `status_labels`: a present-but-empty `probe` object still takes
  the probe branch, mirroring Python's `if probe is not None`.

## Tests

- Differential: `tests/differential.py`, 50 cases vs
  `python/reference.py` (transcribed pure logic), all passing.
- Unit: `cargo test --release`, 5 tests in `src/watchdog.rs`.
- `cargo clippy --release --all-targets -- -D warnings` clean.
