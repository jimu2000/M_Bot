# config-core — M_bot_config.conf parse/validate (Rust, std-only)

Pure-logic port of `mbot_config.load_config` semantics from the public
M_Bot staging tree, plus a structured `validate` layer. No file IO,
no network, no credentials: the caller supplies the config text.

## Wire format (schema v1)

stdin:  `{"schema_version":1,"config_text":"<M_bot_config.conf text>"}`
stdout: `{"schema_version":1,"ok":true,"valid":bool,"config":{...},"issues":[...]}`
`config` has exactly the `load_config` dict shape
(oci.profiles / cloudflare / bark / azure / ssh / solusvm).
`issues` entries: `{severity, code, path, message}` — messages never
echo credential values. `valid` = no error-severity issue.
Bad JSON / wrong schema: `{"schema_version":1,"ok":false,"error":...}`
on stdout + stderr, exit code 2, so the Python caller falls back.

## Parse parity notes

Blocks oci/bark/azure/ssh/solusvm via `=begin`/`=end`
(case-insensitive); oci is INI (configparser semantics: keys
lower-cased, `=`/`:` delimiter, `[DEFAULT]` a normal profile,
duplicate section/key or other configparser errors fall back to the
generic block parser); top level only cf_email/cf_account_key;
bark enabled/chat_id typed like Python (`int()` incl. underscores,
inline comment makes chat_id stay a string — flagged by validate).

## Validate codes

oci.no_profiles, oci.missing_required, oci.unknown_key,
oci.newline_injection, oci.placeholder_value, oci.fingerprint_format,
oci.region_format, oci.ocid_format, oci.key_file_format,
cloudflare.half_filled/email_format/placeholder_value,
bark.missing_required/url_format/placeholder_value/chat_id_format,
solusvm.missing_required, ssh.value_format.

## Tests

`cargo test --release` (7 tests) and
`python3 tests/differential.py target/release/config-core`
(42 parse cases vs tests/reference.py + 4 error cases, all passing
2026-12-25). Zero dependencies; JSON in src/json.rs (shared with
traffic-guard). Intended home: M_Bot repo `rust/config-core/`.
Not wired into Python, not deployed — acceptance first.
