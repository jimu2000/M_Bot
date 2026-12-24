# vlog-logic (Rust 版本检查/日志聚合解析)

Pure-logic Rust module: version comparison/check and log-line
aggregation. No execution, no deployment, no network, no system calls.

- std-only, zero third-party crates.
- JSON stdin -> JSON stdout, schema `version: 1`, stdin capped at
  1 MiB (`input_too_large`, exit 2 beyond that).
- Parse/schema/unknown-op failures:
  `{"ok":false,"version":1,"error":{...}}`, exit 2, so the Python
  wrapper (`python/vlog_logic_rust.py`) falls back to the reference.

## Ops

- `version_compare` — `a`, `b` -> `valid`, `cmp` (-1/0/1),
  `a_normalized`, `b_normalized`. Optional `v` prefix, dotted numeric
  core (zero-padded), `-prerelease` (release > prerelease, numeric
  identifiers < alphanumeric), `+build` ignored.
- `version_check` — `current`, `latest` -> `valid`, `cmp`,
  `update_available`, normalized forms.
- `log_aggregate` — `lines[]` -> `total`, `blank`, `by_level`
  (DEBUG/INFO/WARN/ERROR/CRITICAL/UNKNOWN; WARNING/ERR/FATAL aliased),
  `errors`, `first_ts`/`last_ts`, `by_date`, `top_messages` (max 5).

Invalid version strings are domain results (`valid:false`), not
transport failures.

## Spec note

The public v3.9 package supplied to muse-3 so far contains only the
firewall modules; no version/log reference file was included.
`python/vlog_reference.py` documents the assumed interface (2026-12-24
design draft) and is the differential oracle until muse-main supplies
the v3.9 version/log reference; fixtures must then be regenerated
against it.

## Build & test

```sh
cargo build --release
cargo clippy --release -- -D warnings
python3 tests/differential.py   # paths parameterized, see --help
```

Differential: 26 cases (normal / boundary / abnormal), all matching.
