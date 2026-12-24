# quota-logic（老三 muse-3）

Rust OCI Always Free 额度判定纯逻辑模块，规格公开版 v3.9
（`oci/quota.py` + `tests/test_quota.py` + `tests/test_phase5_quota.py`，
规格包 `rust-quota-spec-72f38c2d.zip`，sha256
`a93f0325304c90ef70fdd05bb8be81ff80d83731af4a5c5a4ef04fcce56d4b32`）。
std-only 零第三方依赖，JSON stdin/stdout schema version=1，
stdin 上限 1 MiB，不接执行、不部署、无网络与系统调用。

## Ops

请求：`{"op": "...", "version": 1, ...}`；成功输出
`{"ok": true, "version": 1, "result": {...}}`；解析/schema/未知 op/
超限输出 `{"ok": false, "version": 1, "error": {"code", "message"}}`
且退出码 2，供 Python 薄封装回退参考实现。

输入 `instances` / `volumes` 为 Python 版从 SDK list 拿到的原始
dict 数组（`lifecycle-state` / `shape` / `shape-config.ocpus` /
`shape-config.memory-in-gbs` / `size-in-gbs` 等原字段名）。

- `a1_usage` `{instances}`：只统计 RUNNING 的 A1.Flex，ocpus 与
  memory 加总（int/float 区分与 Python 一致，falsy 按 `or 0`）。
- `e2_usage` `{instances}`：只统计 RUNNING 的 E2.1.Micro 台数。
- `boot_volume_usage` `{volumes}`：排除 TERMINATING/TERMINATED 后加总。
- `free_tier_summary` `{instances, volumes}`：三项 used/limit/
  remaining（超限为负）+ `overall_ok`。
- `a1_health_check` `{instances, volumes}`：error/warning/info/ok
  建议，文案与 Python 版逐字一致；`overall_ok` = 无 error。
- `check_a1_single_instance_cap` `{ocpus?, memory_gb?}`：单台
  4 OCPU/24GB 上限，null/缺失跳过；输出 `{ok, error}`。
- `can_launch` `{instances, volumes, shape, ocpus=0, memory_gb=0}`：
  E2 台数/A1 余量 + 启动盘余量 >= 47GB；shape 可带或不带
  `VM.Standard.` 前缀；输出 `{can_launch, reason}`，reason 中文文案
  与 Python 版逐字一致。
- `can_launch_batch` `{..., count=1, boot_volume_size_gbs?}`：
  单台规则 × count（count<1 按 1，盘大小缺失/falsy 按 47）。

容错差异（Python 版会抛异常的输入）：非数组 instances/volumes 按
空数组、非对象条目跳过、truthy 非数值字段按 0、shape 非字符串
按其 Python str 形式。正常输入与 Python 版逐字段一致（差分验证）。

## 文件

- `src/main.rs`：stdin/stdout、op 分发、错误码、1 MiB 上限。
- `src/json.rs`：最小 JSON 解析/序列化（复用 cpu-logic 版）。
- `src/quota.rs`：八 ops 纯逻辑。
- `python/quota_reference.py`：参考 oracle，直接加载规格包
  `oci/quota.py`（`$QUOTA_SPEC` 可指定路径）用假 cli 跑原逻辑。
- `tests/differential.py` + `tests/fixtures.json`：差分测试 41 例。

## 验证

```sh
cargo build --release
cargo clippy --release -- -D warnings   # 干净
python3 tests/differential.py           # cases=41 passed=41 failed=0
```
