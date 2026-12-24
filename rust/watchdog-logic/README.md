# watchdog-logic（老三 muse-3，影子模块）

Rust 纯逻辑移植：jimu2000/M_Bot（MIT）`tgbot/watchdog.py` +
`tgbot/watchdog_auto.py` 的看门狗判定逻辑。std-only 零依赖，
JSON stdin/stdout schema v1，stdin 1 MiB 上限，解析失败
`ok=false` 退出码 2 供 Python 回退。不接执行、不部署、
不连机、无写操作；Python 仍是线上路径。

九 ops：`parse_bark_url`、`bark_settings_for_install`、
`validate_watchdog_settings`、`parse_probe_output`、
`guard_status_label`、`parse_extracted_keys`、`status_labels`、
`should_notify_failure`、`evaluate_probe`。schema 与语义见
`SPEC.md`。

## 文件
- `src/main.rs`：传输层（schema/上限/退出码）。
- `src/watchdog.rs`：纯逻辑 + 单元测试。
- `src/json.rs`：最小 JSON（与姊妹影子模块共用）。
- `python/watchdog_logic_rust.py`：薄封装，失败回退参考实现。
- `python/reference.py`：差分参考（源码纯逻辑转录）。
- `tests/differential.py` + `tests/fixtures.json`：差分 50 例。

## 验证
```
cargo build --release
cargo test --release
cargo clippy --release --all-targets -- -D warnings
python3 tests/differential.py
```
