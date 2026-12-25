# mbot-batch5-core (keyboards/bark pure logic, shadow pool)

Rust binary, JSON stdin/stdout, schema_version=1 envelope:
`{"schema_version":1,"op":"menu_page","input":{"page":0}}` ->
`{"schema_version":1,"ok":true,"result":{...}}`; failure `ok:false`
with error code, nonzero exit; Python wrapper falls back on failure.
Ops: menu_page, short_shape, instance_button_text, mask_bark_url,
bark_configured. No network/file/env/time. Not deployed, not hooked
into execution.

Build: `cargo build --release` 
Unit tests: `cargo test --release`
Differential: `python3 run_differential.py`
Fuzz differential: `python3 fuzz_differential.py`
Regenerate fixtures: `python3 gen_fixtures.py`
