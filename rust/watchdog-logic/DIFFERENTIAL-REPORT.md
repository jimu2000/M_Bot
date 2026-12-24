# Rust watchdog 看门狗判定交付报告（老三 muse-3，2026-12-25）

规格来源：公开仓 jimu2000/M_Bot main
`11b5a861b9165f690aa55c86f5af807f139da002`，抽
`tgbot/watchdog.py`、`tgbot/watchdog_auto.py` 纯判定逻辑，
测试对照 `tests/test_tgbot_watchdog.py`。本地 git clone/curl
到 GitHub 证书/空回复失败，改 raw 原文阅读抽取，未关 TLS 校验。

## 交付
- `Cargo.toml`：edition 2021，std-only 零第三方依赖。
- `SPEC.md`：schema、九 ops、来源映射与定义语义。
- `src/main.rs`：JSON stdin/stdout schema v1，stdin 1 MiB 上限，
  解析/schema/未知 op 失败 `ok=false` 退出码 2。
- `src/watchdog.rs`：九 ops 纯逻辑 + 5 个单元测试。
  八个 op 与源码函数同名；`validate_watchdog_settings` 源码无
  同名函数，按 `bark_settings_for_install` 检查定义语义
  （SPEC.md 明示）。
- `python/watchdog_logic_rust.py`：薄封装，失败回退参考 callable，
  无回退抛 WatchdogLogicError（已实测三条路径）。
- `python/reference.py`：差分参考，纯逻辑转录，执行/安装/通知/
  SSH 函数已剔除。
- `tests/differential.py` + `tests/fixtures.json`：差分夹具。

## 验证（实测）
- 工具链：本机无 cargo，rustup minimal stable 1.101.0 装到
  workspace 内 CARGO_HOME/RUSTUP_HOME。
- `cargo build --release` 通过；`cargo test --release` 5/5；
  `cargo clippy --release --all-targets -- -D warnings` 干净。
- 差分：50 例（要求至少 30），`cases=50 passed=50 failed=0`，
  期望值由 Python 参考生成，Rust 输出逐字段一致。
- 错误路径实测：非法 JSON -> parse_error 退出码 2；未知 op ->
  unknown_op 退出码 2；超 1 MiB -> input_too_large 退出码 2；
  wrapper 回退与抛错均实测。

## 说明
- `should_notify_failure` 的 naive 时间戳 Rust 按 UTC 解析，
  Python 按本地时区；生产记录带时区偏移，两边一致（SPEC.md）。
- 未接任何执行路径、未部署；合并进 rust/ 与部署等老大定。
