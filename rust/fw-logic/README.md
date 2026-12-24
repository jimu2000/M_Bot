# fw-logic (Rust P0-3 防火墙diff)

Pure-logic Rust port of the public v3.9 reference
(`oci/firewall.py`, `oci/ssh_firewall.py`, `web/routes/firewall.py`
shapes). No execution, no deployment, no network, no system calls.

- std-only, zero third-party crates (no serde; supply-chain rule).
- stdin capped at 1 MiB (`input_too_large`, exit 2 beyond that).
- JSON stdin -> JSON stdout, schema `version: 1`.
- Parse/schema/unknown-op failures: `{"ok":false,"version":1,
  "error":{"code":...,"message":...}}` on stdout, exit code 2, so the
  Python wrapper (`python/fw_logic_rust.py`) falls back to the
  reference implementation. Domain validation errors are results,
  not transport failures: `{"valid":false,"error":"<reference text>"}`.

## Ops

- `validate_config` — fields `protocol, port_min, port_max, source,
  description, icmp_type, icmp_code, stateless, require_ports`;
  mirrors `validate_rule_input` + `normalize_source` (bare IP gets
  /32 or /128, host bits masked, ICMPv6 source -> protocol "58",
  error strings identical to the reference).
- `fw_diff` — `current[]`, `desired[]` -> `added/removed/unchanged`,
  multiset matching on `rules_equal` (ignores id/direction, numeric
  string ports equal ints), input order preserved.
- `ssh_port_candidates` — `rules[]`, `port`, optional `old_port`,
  optional `source` -> `allowed`, `all_open`,
  `old_single_port_rule_indexes`, `missing_rule` (the
  `_ssh_ingress_rule` shape when not allowed and not all-open, else
  null), plus `allowed_for_source` when `source` is given
  (firewall.py `_rule_allows_port` semantics).
- `normalize_rule` — `rule` -> reference `normalize_rule` dict
  including the Chinese `summary` from `describe_rule`.

## Build & test

```sh
cargo build --release
python3 tests/differential.py   # paths parameterized: --binary/--spec/--fixtures (see --help)
```

Differential fixtures (`tests/fixtures.json`, 39 cases: normal /
boundary / abnormal) are generated from the Python reference
behaviour; all 39 match the Rust output exactly.
