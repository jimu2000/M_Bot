# Dependencies

| Name | Version | Source | License |
| --- | --- | --- | --- |
| serde_json | 1.0.157 (preserve_order) | crates.io | MIT OR Apache-2.0 |

Everything else is the Rust standard library. The zh/en label table
(labels.json) is embedded via include_str; shape regex, AD region
parsing, Beijing date conversion and user-data templating are
hand-written on both sides; no new crate was added.
