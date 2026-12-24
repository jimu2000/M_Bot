# Rust 通知决策差分报告（muse-2，2026-12-25）

规格抽取见 SPEC.md（tgbot/notify.py + tgbot/bark.py +
web/auth.py reserve_send + handlers_extra 去重 5s +
monitoring.py 触发冷却 24h）。交付
rust/notification-decision/（进 M_Bot rust/）：Cargo.toml
零依赖、src/lib.rs 纯决策、src/json.rs、src/main.rs
stdin/stdout schema v1、tests/decision.rs、
tests/reference.py、tests/differential.py、README.md。
不发送、不联网、不接调用方、不部署；入参无密钥
（token_present/url_present/key_len）。

- 差分 50/50（42 决策 + 8 错误）≥30 ✔，全 JSON 相等：
  双通道/pin、未触发、TG 未配置/白名单外/空名单/字符串
  chat_id、Bark 未开启/url 缺/Key 31/32/33、无可用通道、
  去重 <5s/恰 5s/异 key/空 key/关闭、冷却 60s 截断边界、
  小时 10/日 30/过窗归零/顺序（触发冷却>去重>冷却>
  小时>日）、24h 触发冷却恰满、标题去重、计数递增、
  时钟回拨；错误：坏 JSON/错 schema/缺 now/负值/类型错。
- cargo test --release 6/6 ✔。
- 与 M_Bot 原版直接 import 交叉核一致 ✔：
  _strip_duplicate_title、bark_configured(31/32/33)、
  _is_not_configured（未开启/未配置=true、白名单拒绝=false）、
  空白名单 is_allowed_chat_id=false。

待老大：统一判定顺序与各事件 policy（现有 notify_dual
本身无去重/限流，限流源自发码 reserve_send）是否接入、
接入点与 release 回滚接线；未推 GitHub，源码走中枢附件。
