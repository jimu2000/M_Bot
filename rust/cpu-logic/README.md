# cpu-logic（老三 muse-3）

Rust CPU 策略纯逻辑模块，规格公开版 v3.9（`tgbot/cpu_policy.py`、
`tgbot/cpu_model.py`、`tests/test_cpu_policy.py`）。std-only 零第三方
依赖，JSON stdin/stdout schema version=1，stdin 上限 1 MiB，
不接执行、不部署、无网络与系统调用。

## Ops

请求：`{"op": "...", "version": 1, ...}`；成功输出
`{"ok": true, "version": 1, "result": {...}}`；解析/schema/未知 op/
超限输出 `{"ok": false, "version": 1, "error": {"code", "message"}}`
且退出码 2，供 Python 薄封装回退参考实现。

- `validate_cpu_config` `{config}`：镜像 load/save 规则——config 非
  对象、`allowed_cpu_models` 非 list、strip 后为空均 invalid 并回退
  默认 `["7J13"]`（`used_default=true`，`effective_models` 为默认）；
  合法时 `normalized_models` 为 str 转换+strip+去空后的列表。
- `cpu_strategy_decide` `{shape, model?, cpu_text?, allowed_cpu_models?}`：
  `cpu_text` 先经 `parse_cpu_model` 解析（AMD EPYC/Ampere/Intel 短式、
  Neoverse-N1→Ampere Altra、未知截断 40 字符），否则用 `model`。
  决策：非 `VM.Standard.E2.*` 形状 `skip_filter`（keep）；E2 且型号
  未知 `unknown_keep`（暂留，不释放未验明机器）；子串命中允许列表
  `keep`；否则 `release`。允许列表缺失/为空时用默认 `["7J13"]`。
- `rank_candidates` `{candidates: [{id, shape, model?, cpu_text?}],
  allowed_cpu_models?}`：按类别排序 keep(0) < skip_filter(1) <
  unknown_keep(2) < release(3)，同类按命中允许项次序、再按原序稳定
  排序；输出 `ranked`（含 rank/id/index/decision 等）与 `counts`。
  规格包无此函数，语义由 `python/cpu_reference.py` 定义。
- `quota_check` `{used=0, requested=1, limit=null}`：limit 为 null
  表示不限额；校验非负数值（bool 不算数值）；输出 allowed、
  remaining_before/after、over_by。规格包无此函数，语义同上。

## 文件

- `src/main.rs`：stdin/stdout、op 分发、错误码、1 MiB 上限。
- `src/json.rs`：最小 JSON 解析/序列化（复用 P0-3/vlog 版）。
- `src/cpu.rs`：四 ops 纯逻辑。
- `python/cpu_reference.py`：参考语义（差分 oracle）。
- `python/cpu_logic_rust.py`：薄封装，Rust 失败回退参考实现。
- `tests/differential.py` + `tests/fixtures.json`：差分测试，路径
  参数化（`--binary/--reference/--fixtures` + `CPU_LOGIC_*` 环境变量）。

## 验证

```sh
cargo build --release
cargo clippy --release -- -D warnings
python3 tests/differential.py   # cases=39 passed=39 failed=0
```
