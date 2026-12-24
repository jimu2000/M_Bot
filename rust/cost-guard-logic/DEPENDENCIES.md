# Dependencies

Direct dependency (only one): JSON parsing/serialization is not in Rust
std, everything else is std-only logic.

| crate | version (Cargo.lock) | source | license | why |
|---|---|---|---|---|
| serde_json (features: preserve_order) | 1.0.157 | https://crates.io/crates/serde_json | MIT OR Apache-2.0 | JSON parse/serialize, key-order preservation |

Transitive (resolved in Cargo.lock, compiled):

| crate | version | source | license |
|---|---|---|---|
| serde_core | 1.0.230 | https://crates.io/crates/serde_core | MIT OR Apache-2.0 |
| itoa | 1.0.19 | https://crates.io/crates/itoa | MIT OR Apache-2.0 |
| memchr | 2.8.4 | https://crates.io/crates/memchr | Unlicense OR MIT |
| zmij | 1.0.23 | https://crates.io/crates/zmij | MIT |
| indexmap | 2.15.0 | https://crates.io/crates/indexmap | Apache-2.0 OR MIT |
| equivalent | 1.0.3 | https://crates.io/crates/equivalent | Apache-2.0 OR MIT |
| hashbrown | 0.17.2 | https://crates.io/crates/hashbrown | MIT OR Apache-2.0 |
| foldhash | 0.2.0 | https://crates.io/crates/foldhash | Zlib |

Cargo.lock also lists serde/serde_derive/proc-macro2/quote/syn/
unicode-ident as optional-feature resolution entries; they are not
compiled (no derive feature enabled).
