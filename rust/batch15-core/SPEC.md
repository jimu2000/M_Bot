# batch15 keyboards group 4 (VERSION 3.42, zh) — SPEC

Source: 老大 spec text 2026-12-25 (oracle_menu / instance_list / boot /
bark / gfw / cost_guard keyboards), reconstructed in
`batch15_pure_spec.py`; Rust mirrors it. Shadow pool only: not deployed,
not hooked into execution, not pushed to GitHub.

Envelope: stdin/stdout JSON, `schema_version=1`, ops below, error codes
`bad_json` / `bad_schema_version` / `unknown_op` / `bad_input` /
`internal`, failure exits nonzero (Python falls back). Keyboards return
row lists of `{"text", "callback_data"}` buttons. Pure logic: no
network/file/environment/system time. Dependency: serde_json only
(see DEPENDENCIES.md). Fixtures all synthetic (fake OCID tails,
203.0.113.x).

Ops (11): oracle_menu_keyboard, instance_list_keyboard,
boot_preset_keyboard, boot_confirm_keyboard, bark_keyboard,
bark_genkey_confirm_keyboard, bark_input_cancel_keyboard, gfw_keyboard,
gfw_input_cancel_keyboard, cost_guard_keyboard,
cost_guard_confirm_keyboard.

## Reconstruction ambiguities (待老大核原文)

1. Menu button text format assumed `f"{num}. {label}"` (e.g.
   `1. 开机(刷机)`); numbering skips 13 per spec (54 items, last 55).
   State suffix ` (开启)`/` (关闭)` appended after the full text, only
   when `states` is a dict; missing state key counts as 关闭.
2. Menu page: `int(page)` failure → 0, clamped 0..total-1 (3 pages of
   22); nav middle button text `page+1/total`, callback `x`.
3. instance_list: group sort/filter per batch6 (lifecycle-state
   uppercased, TERMINATED filtered, RUNNING<STOPPED<other stable);
   header `组标题（N 台）：` callback `i:noop`; button text per batch5
   (name display-name or id last 4, short shape, public-ip else state
   word from `state` field uppercased, unknown state shows uppercased
   original, missing `?`).
4. boot_confirm: preset assumed dict with `shape`/`target_cpu`;
   allowed_models joined with `/`; empty models → `只抢 ` trailing
   space kept.
5. bark `configured` does not affect structure (per spec).
6. gfw action row: configured → [立即检查, 设置 API Key], otherwise
   [设置 API Key] only (assumption); name missing `?`, ip missing
   `无公网 IP`, mark ✅/☐ by id in enabled_ids.
7. cost_guard cfg field names assumed: enabled, check_interval_hours,
   action, order, scope, protected_last_downscale (missing → true),
   release_reserved_ip, delete_orphan_volumes, thresholds (dict
   name→amount, falsy/unparseable → 0, formatted `:.2f`); profiles
   assumed `[[name, label], ...]` pairs, short pair label shows `None`
   approximation; check_interval_hours missing shows `None`.
8. Non-dict/list inputs treated as empty; scalar str() approximations
   (None → `None`) where spec is silent.
