# Dependencies

| Name | Version | Source | License |
| --- | --- | --- | --- |
| serde_json | 1.0.157 (preserve_order) | crates.io | MIT OR Apache-2.0 |

Everything else is the Rust standard library. Redact scanners
(OCID/IPv4/IPv6/key-value) and JSON-RPC handling are hand-written on
both the Python spec and Rust sides; no new crate was added.
