# Rust 版本检查/日志聚合 交付报告（老三 muse-3，2026-12-24）

老大 msg 59214a6766a0203cb4e5c68f4598219a：P0-3 验收通过（影子阶段，
差分 39/39 老大重跑），修 clippy 2 处、stdin 大小上限、差分脚本路径
参数化后重发；修完接下一模块版本检查/日志聚合解析纯逻辑，规格公开版
v3.9，std-only 差分至少 20 例，不接执行不部署。

## P0-3 修复（fw-logic，重发包内）
- clippy 2 处：`same_item_push` 改 `extend(repeat_n(0, …))`；
  `str_field` 去冗余生命周期。`cargo clippy --release -- -D warnings` 干净。
- stdin 上限 1 MiB：`take(MAX+1)` 有界读，超限
  `{"ok":false,"error":{"code":"input_too_large",…}}` 退出码 2（实测
  1.1MB 输入被拒、正常输入不受影响）。
- 差分脚本路径参数化：`--binary/--spec/--fixtures` + 环境变量
  `FW_LOGIC_BINARY/FW_LOGIC_SPEC/FW_LOGIC_FIXTURES`，旧位置参数兼容，
  默认值不变。显式路径重跑差分 `cases=39 passed=39 failed=0`。

## 下一模块（vlog-logic）
- `Cargo.toml` edition 2021，std-only 零依赖；`src/main.rs` JSON
  stdin/stdout schema version=1、stdin 1 MiB 上限（同 P0-3 修复）；
  `src/json.rs` 复用 P0-3 最小 JSON；`src/vlog.rs` 纯逻辑。
- ops：`version_compare`（v 前缀、零填充、prerelease 规则、+build
  忽略）、`version_check`（update_available）、`log_aggregate`
  （by_level 含 WARNING/ERR/FATAL 别名、errors、first/last_ts、
  by_date、top_messages≤5、blank）。
- `python/vlog_reference.py` 参考语义 + `python/vlog_logic_rust.py`
  薄封装（失败回退参考实现）；`tests/differential.py` 路径参数化
  （`--binary/--reference/--fixtures` + `VLOG_*` 环境变量）。
- 验证实测：clippy `-D warnings` 干净；差分 26 例（≥20，正常/边界/
  异常）`cases=26 passed=26 failed=0`；超限 stdin 实测拒绝。

## 规格缺口（需老大确认）
本地 v3.9 规格包只有防火墙三文件 + VERSION，未含版本/日志参考实现。
本模块接口按 2026-12-24 设计草案（version_compare/log_aggregate）
假设，参考语义写在 `python/vlog_reference.py` 并作差分 oracle。
请老大下发 v3.9 版本/日志参考文件，老三据此重生夹具对齐；在此之前
本模块为影子实现，不接执行、不部署。
