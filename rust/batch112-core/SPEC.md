# Batch112 SPEC — mbot_config (VERSION 3.56, zh)

Source: leader-circled pure-logic scope for `mbot_config` (constants,
legacy/home/resolve paths, block/INI parse, load, clean/require,
profile/flat/bark/reserved lines, save, apply env, write OCI ini,
unquote, default bark path, legacy migrate, OCI paths, install migrate,
bootstrap), VERSION 3.56. Python behaviour is the specification;
ambiguities below are recorded for leader verification against the
original. Shadow pool only: not deployed, not hooked into execution,
not pushed to GitHub. Delivery via hub attachment only.
`mbot_config` is fully covered by this batch.

## Protocol

One JSON object on stdin: `{"schema_version":1,"op":"<op>","input":{...}}`
(stdin capped at 1MiB). One JSON object on stdout:
`{"ok":true,"result":{...}}`, or an error envelope
`{"ok":false,"error":{"code":...,"message":...}}` with nonzero exit.
Error codes: `bad_json` / `bad_schema_version` / `unknown_op` /
`bad_input` / `internal`. Failure falls back to Python in the wrapper.
Pure logic only: no network/file/env/system-time access; file contents,
existence and errors are inputs; side effects are `calls`/`logs` markers;
synthetic config only; credential values are fake/presence only.

## Ops (27)

`mbot_config_constants`, `legacy_env_paths`, `legacy_txt_paths`,
`home_config_path`, `resolve_config_path`, `empty_config`,
`parse_config_bool`, `parse_chat_value`, `parse_config_block`,
`parse_ini_profiles`, `load_mbot_config`, `clean_config_value`,
`require_config_value`, `profile_lines`, `flat_block_lines`,
`bark_block_lines`, `reserved_block`, `save_mbot_config`,
`apply_config_env`, `write_oci_ini`, `unquote_env_value`,
`default_bark_path`, `migrate_legacy_config`, `oci_write_path`,
`resolve_oci_path`, `migrate_install_config`, `bootstrap_mbot_config`.

## Rules (as circled)

- Constants: env var/alias/name, blocks oci/bark/azure/ssh/solusvm,
  reserved blocks, txt/ini/allowed keys plus pass_phrase and
  security_token_file, CF map without token, 44-char separator, fixed
  comment blocks verbatim.
- Legacy paths under install root and home (`.rbot`/`.mbot` env files,
  txt config). Resolve: explicit env (expanded) → alias → existing
  home → existing install → home.
- Empty config: oci profiles, cloudflare, bark, azure profiles, ssh
  values, solusvm profiles+values.
- Bool: bool passthrough, true/1/yes/on lower-cased. Chat: int or
  digit string → int, else string.
- Block parse: strip, skip blanks/comments, `[name]` profiles,
  key=value into current profile or values, empty keys skipped.
  INI parse: configparser approximation, DEFAULT renamed, no
  interpolation, values stripped, Error falls back to block parse.
- Load: FileNotFound → empty; OSError → warning + empty; block
  begin/end markers (lower-cased), OCI ini sections, top-level
  cf_email/cf_key non-empty, bark enabled/chat/others non-empty,
  reserved blocks.
- Clean strips and removes CR/LF; require rejects CR/LF with wording,
  else strips.
- Profile lines: sorted names, unknown non-underscore non-empty keys
  rejected, `[name]`, ordered keys non-empty via require, sorted rest
  non-underscore, blank line. Flat: sorted non-underscore cleaned.
  Bark: begin, blank, url/key/enabled/chat (missing empty, enabled
  true/false), extra sorted, blank, end. Reserved: dict validated,
  missing profiles/values filled empty.
- Save order: header, oci, cloudflare, bark, 44 separator, userinfo,
  local model, azure, ssh, solusvm (only with content), examples;
  blank lines; joined + trailing newline; parent 0700, mkstemp,
  replace, on error unlink tmp, chmod 0600, return path.
- Apply env: cf email/key and bark url/key set only when value truthy
  and env missing, in that order; enabled/chat never enter env.
- Write OCI ini: unknown non-underscore non-empty keys rejected, all
  values via require, bilingual header, sorted profiles, ini order
  `key = value`, rest sorted, blank lines, joined without trailing
  newline; parent 0700, mkstemp, replace, chmod 0600, True.
- Unquote: matching quotes stripped, escaped inner quote restored.
  Default bark path from data env or default, expanded, `bark.json`.
- Legacy migrate: env export CF key/email first values taken and lines
  removed (changed → atomic 0600), MBOT/token lines kept; OCI
  cloudflare section fills missing CF, profiles kept; bark dict four
  keys.
- OCI write path: MBOT/OCI env expanded else install root. Resolve:
  env, then root, legacy, SDK, else root.
- Install migrate: explicit/alias, home==install, home exists,
  install missing, not a file, or symlink → return; else replace +
  info; OSError → warning.
- Bootstrap: install migrate, resolve, load; target missing → first
  txt loaded and saved (OSError warning, break), else first env
  migrated and saved; apply env; profiles written as ini (OSError
  warning); return config.

## Reconstruction ambiguities (verify against original)

- Input field names and return shapes: flat helper dicts with `ok`,
  `calls`/`logs` markers, `path`/`source`/`lines`/`text` fields.
- `error_stage` enum: file_not_found/os/value/ini/other; unknown
  stages fall through to the success path except where matched.
- Constant values assumed: env `MBOT_CONFIG`, alias `RBOT_CONFIG`,
  name `M_bot_config.conf`, reserved azure/ssh/solusvm, allowed keys
  user/fingerprint/tenancy/region/key_file/pass_phrase/
  security_token_file, CF map cf_email→email/cf_key→key (no token),
  separator 44 `=`, comment blocks as in `mbot_config_constants`.
- Block markers accepted as `# BEGIN <block>` / `<block>=begin` (and
  end forms), lower-cased; top-level bark keys are `bark_*`.
- Empty shape: ssh carries `values`, azure `profiles`, solusvm both;
  extra sub-keys (azure values, ssh profiles) preserved when present.
- INI approximation hand-written both sides: `=`/`:` separators,
  keys lower-cased, `;`/`#` comments, duplicate sections merged and
  duplicate keys overwritten, no interpolation, DEFAULT section
  renamed to `DEFAULT`, missing header/parse errors fall back to
  block parsing.
- Save/write validation errors return `ok:false` with wording and no
  calls; simulated OSError returns the unlink-tmp call sequence.
- Legacy env filenames assumed `.rbot-clone.env`/`.mbot.env`, txt
  `M_bot_config.txt`; OCI env vars `MBOT_OCI_CONFIG`/`OCI_CONFIG`,
  legacy `~/oci_config`, SDK `~/.oci/config`.
- Bootstrap state shape: `target_exists`, `txt_lines` (list of line
  lists), `env_lines`, `oci_lines`, `bark_data`, `config`; errors via
  `errors.save`/`errors.oci_write`.
- strip/lower/format approximations; lengths by Unicode code points;
  numeric strings accepted in numeric positions.

## Verification

- Differential fixtures: 1080 cases (≥560 required), item-by-item
  against the Python spec, full-text comparison.
- `cargo test`: 4/4. Error envelopes: 3/3.
- Fuzz: 100 rounds × 27 ops = 2700/2700.
- Desensitization scan clean: synthetic profiles/domains only, fake
  credential values, no real OCID/IP/private key material.
