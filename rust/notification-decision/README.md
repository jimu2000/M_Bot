# notification-decision

Pure-logic Bark/Telegram notification decision for M_Bot
(trigger / dedup / cooldown / hourly+daily rate-limit /
channel eligibility). No sending, no I/O, no secrets
(presence/length flags only), zero dependencies (std-only JSON).

Reads one schema-v1 JSON object from stdin, writes one JSON
decision to stdout. On parse/schema error: error object on
stdout, message on stderr, exit 2 (Python falls back).

Key input fields: `now`, `triggered`, `event_key`, `title`,
`body`, `group`, `pin`, `telegram_token_present`,
`telegram_chat_id`, `allowed_chat_ids`, `bark_enabled`,
`bark_url_present`, `bark_key_len`, dedup/last-sent/window
state, policy (`dedup_window_seconds`=5, `cooldown_seconds`=60,
`hourly_limit`=10, `daily_limit`=30,
`trigger_cooldown_seconds`=0).

Output: `decision` send/suppress, `reason_code`,
`retry_after_seconds`, per-channel action/reason/error_class,
`payload` (telegram_text, bark title/body/group/level, pin),
`reservation` (consumed; caller must release if all sends fail),
`next_state` to persist.

Spec extraction: `../../SPEC.md`. Tests:
`cargo test --release` and
`python3 tests/differential.py target/release/notification-decision`.
