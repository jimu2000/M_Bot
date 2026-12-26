# Batch114 SPEC — tgbot/i18n (VERSION 3.56)

Source: circled spec from leader (chat), VERSION 3.56. Pure logic only:
no network/file/environment/system time; text/language state are inputs;
side effects are calls/logs markers. Synthetic text/language state only.
Shadow pool only: not deployed, not hooked into execution, not pushed
to GitHub.

Envelope: `schema_version=1`, ops below, error codes
bad_json/bad_schema_version/unknown_op/bad_input/internal, failure
nonzero exit, stdin 1MiB cap, Python fallback on failure.

## Ops (14)

i18n_constants, i18n_strings_table, normalize_lang, lang_file_path,
load_lang_map, save_lang_map, get_user_lang, set_user_lang,
toggle_user_lang, lang_of, set_context_lang, translate_text,
translate_update, menu_label.

## Rules

- Constants: languages zh/en, default zh, file user_lang.json.
- STRINGS: 534 keys zh/en in order (strings_table.json, raw 535
  entries, duplicate changeip.confirm later value wins, welcome/help,
  menu.1-55 missing 13, placeholders preserved). The same table file
  is loaded by the Python spec and embedded into Rust via include_str.
- normalize: non-str None; strip/lower; zh/zh-cn/zh-tw/zh-hans/
  chinese/中文 -> zh; en/en-us/en-gb/english -> en; else None.
- lang_file: data_dir + user_lang.json (empty dir -> bare file name).
- load_map: OSError/Value -> {} + warning; non-dict -> {}; values
  normalize or zh, keys stringified.
- save_map: parent makedirs 700, mkstemp .user-lang-, JSON
  ensure_ascii=false indent2, replace, chmod 600; OSError -> unlink
  tmp, ok=false.
- get/set/toggle: user None -> zh; str(user) lookup default zh; set
  normalize or zh + save; toggle zh<->en.
- lang_of: context user_data cached lang normalize wins;
  AttributeError falls through; effective user id mapping lookup;
  missing -> zh.
- set_context: user_data.lang = normalize or zh; AttributeError pass.
- t: normalize or zh; missing key -> key; lang text missing -> zh;
  zh missing -> key; kwargs format ({name}/{0}/{}/{{}}/!r/!s/!a and
  format-spec subset), Key/Index/Value error -> original text.
  Format-spec width is capped at 1000 and precision at 100; over the
  cap (including huge digit strings) is an invalid spec, so the
  original text returns with formatted=false, same as any bad spec
  (no truncation, no huge allocation, no panic).
- tr: lang_of then t. menu_label: t(lang, "menu." + key).

## Ambiguities (reconstructed, leader to verify)

- Input field names and return shapes (flat dict with ok, calls/logs
  markers, lang/source/formatted fields).
- error_stage enum os/value/attribute/other; unknown stage falls to
  the success path (explicitly matched stages excepted).
- The 534-key table itself: key set, order and zh/en wording are
  reconstructed (menu labels, group keys); only the circled facts are
  fixed: 534 keys, duplicate changeip.confirm later wins,
  welcome/help present, menu.1-55 missing 13, placeholders kept.
- lang_file ~ expansion needs a home input; empty data_dir returns
  the bare file name.
- set/toggle with user None: no-op, mapping unchanged, warning log.
- lang_of: invalid cached lang falls through to mapping (not zh);
  effective id from update.effective_user.id / user_id /
  effective_user_id / context.user_id.
- Format subset: positional args via kwargs._args; spec subset
  fill/align/sign/#/0/width/precision/type d/b/o/x/X/f/F/e/E/g/G/%/s,
  width<=1000 and precision<=100 enforced identically both sides
  (leading zeros allowed, digit-string length itself is not the cap);
  !a via unicode_escape approximation; length counted in Unicode
  code points; numeric strings not accepted in numeric positions.
- save_map non-dict mapping -> {}; mapping saved as-is (no
  normalization on save).
