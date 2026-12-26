# Dependencies

| Name | Version | Source | License |
| --- | --- | --- | --- |
| serde_json | 1.0.157 (preserve_order) | crates.io | MIT OR Apache-2.0 |

Everything else is the Rust standard library. The 534-key strings
table (strings_table.json) is embedded via include_str; the format
engine and JSON indent writer are hand-written on both sides; no new
crate was added.
