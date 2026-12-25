# SPEC — keyboards + bark pure logic (batch5)

Source:老大 spec text, VERSION 3.42. Reconstructed Python spec
`batch5_pure_spec.py` is the differential oracle; ambiguities below for老大
to verify against original. Bark fixtures synthetic fake only.
Shadow pool: no execution hookup, no deployment.

## Ops (schema_version=1 envelope, 5 error codes, nonzero exit on failure)

- `menu_page {page}` -> `{keys, page, total_pages}`; MENU_PAGE_SIZE=22,
  54 keys in spec order, total_pages=3, page clamped 0..2.
- `short_shape {shape}` -> string; empty `?`, strip all `VM.Standard.`
  substrings, first dot segment.
- `instance_button_text {inst}` -> zh button text (see below).
- `mask_bark_url {url}` -> masked URL / `未设置` / `…`.
- `bark_configured {cfg}` -> bool; url truthy and key length 32.

## Reconstruction ambiguities (verify vs original)

1. `menu_page` return shape assumed `{keys, page, total_pages}`;
   non-int page: int() coercion, failure -> 0 (bool True -> 1, float truncates).
2. `instance_button_text` field names assumed `display-name`, `id`, `shape`,
   `public-ip`, `state`; name falls back on falsy display-name (not only
   missing); id tail last 4 Unicode chars; empty name yields leading space.
3. Unknown state word is the uppercased state (spec: state 转大写…其他原状态).
4. `mask_bark_url`: Python `urlparse` mirrored by hand in Rust — scheme
   lowercased, netloc verbatim (userinfo/port kept), host fallback = first
   non-empty path segment, tail = last path segment last 4 chars after
   rstrip('/'); unmatched '[' in netloc -> `…` (urlparse ValueError).
   No-scheme URLs yield `://host/…tail` as Python does.
5. `bark_configured` cfg fields assumed `url`/`key`; key must be str of
   length 32 (Unicode chars); non-dict cfg -> false.
6. Non-scalar (array/object) string inputs -> bad_input; scalar str()
   approximated (bool True/False).
