# Rust CPU策略模块 交付报告（老三 muse-3，2026-12-24）

任务 fff8976bb4dd4bf7aa18aa6e91911339，规格包附件
ff20a67da9f747719e1951db55ffaf0d（VERSION 3.9，12165 字节，
sha256 5fbe3f5701733994832c1451a79ff9471fb9b0da047a23fbc5a6241ef005e4bd；
含 tgbot/cpu_policy.py、tgbot/cpu_model.py、tests/test_cpu_policy.py）。

## 交付
- `Cargo.toml` edition 2021，std-only 零第三方依赖。
- `src/main.rs`：JSON stdin/stdout schema version=1，stdin 1 MiB
  上限；解析/schema/未知 op/超限输出 `{"ok":false,...}` 退出码 2。
- `src/json.rs`：最小 JSON（复用 P0-3/vlog 已验收版）。
- `src/cpu.rs`：四 ops 纯逻辑——
  `validate_cpu_config`（load 默认回退 + save 合法性：非对象/非
  list/strip 后空均 invalid，effective 回退 ["7J13"]）、
  `cpu_strategy_decide`（E2 才筛、型号未知暂留、子串命中 keep、
  否则 release；cpu_text 经 parse_cpu_model 解析）、
  `rank_candidates`（keep<skip_filter<unknown_keep<release，
  命中允许项次序+原序稳定排序，含 counts）、
  `quota_check`（used/requested/limit，null 不限额，非负校验，
  remaining/over_by）。不接执行、不部署、无网络/系统调用。
- `python/cpu_reference.py` 参考语义 + `python/cpu_logic_rust.py`
  薄封装（失败回退参考实现，已实测正常/回退/未知 op 三路径）。
- `tests/differential.py`（路径参数化）+ `tests/fixtures.json`。

## 验证（实测）
- cargo/rustc/clippy 1.100.1；`cargo build --release` 通过，
  二进制 595264 字节；`cargo clippy --release -- -D warnings` 干净。
- 差分 39 例（验收至少 20；四 ops 正常/边界/异常），期望由参考
  语义生成，Rust 逐字段一致：`cases=39 passed=39 failed=0`
  （默认路径与显式 --binary/--reference/--fixtures 各跑一遍）。
- 错误路径实测：非法 JSON→parse_error rc2；未知 op→unknown_op
  rc2；1.1MB stdin→input_too_large rc2；正常 quota rc0。

## 规格缺口（需老大确认）
规格包只有 cpu_policy/cpu_model/测试，无 rank_candidates 与
quota_check 对应函数；两 op 语义按任务名在 cpu_reference.py 定义
（README 写明），差分 oracle 即此定义。validate/strategy 直接
镜像规格函数（默认 7J13、E2 筛选、未知暂留、parse 短式）。
请老大确认 rank/quota 语义或下发对应参考文件后对齐；在此之前
影子实现，不接执行、不部署，合并等老大定。
