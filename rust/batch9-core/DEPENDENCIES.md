# DEPENDENCIES

直接依赖仅一项，其余全 std：

| 名称 | 版本 | 来源 | License | 用途 |
|---|---|---|---|---|
| serde_json | 1.0.157（preserve_order） | crates.io | MIT OR Apache-2.0 | JSON 信封解析/输出 |

传递依赖（Cargo.lock 锁定）：serde_core、itoa、memchr、zmij、indexmap、
equivalent、hashbrown、foldhash，均为 crates.io 常见 crate，MIT/Apache-2.0 等宽松许可，
与 P0-1 已批清单一致。无新增 crate。
