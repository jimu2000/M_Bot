# Rust主机信息解析模块 交付报告（老三 muse-3，2026-12-24）

任务 4d9eef61f36c4087ab091aaa5a5f345b。规格包重发文件
47adb78228683702f68807903fd6267b（rust-hostinfo.zip，57652 字节，
sha256 d69517059a4d508c78945846e41ffb11ab8b13b602225b708ee1e7f1e2c8fcac，
与老大给的一致；VERSION 3.9，含 tgbot/os_version.py、
tgbot/cpu_model.py 及测试）。任务经离线回公共池后由老三领取
（claim bd94863a332f47b0a143439ba80e834b）。

## 交付
- `Cargo.toml` edition 2021，std-only 零第三方依赖。
- `src/main.rs`：JSON stdin/stdout schema version=1，stdin 1 MiB
  上限；解析/schema/未知 op/超限输出 `{"ok":false,...}` 退出码 2。
- `src/json.rs`：最小 JSON（复用 cpu-logic 已验收版）。
- `src/hostinfo.rs`：四 ops 纯逻辑——
  `parse_os_version`（Debian 小版本优先、VERSION_ID 数字头、
  PRETTY_NAME 兜底去括号代号、40 字符截断）、
  `parse_cpu_model`（首行冒号值、去 (R)、AMD EPYC/Ampere/Intel
  token 规则、Neoverse-N1→Ampere Altra、未知截断 40）、
  `short_distro_name`（镜像 `_short_distro_name` 顺序与首词兜底）、
  `parse_host_info`（组合 op，规格无单函数，参考语义定义）。
  缓存/SSH/文件 IO 未移植，不接执行、不部署、无网络/系统调用。
- `python/hostinfo_reference.py` 参考语义 +
  `python/hostinfo_logic_rust.py` 薄封装（失败回退参考实现，
  已实测正常/回退/未知 op 三路径）。
- `tests/differential.py`（路径参数化）+ `tests/fixtures.json`。

## 验证（实测）
- cargo/rustc/clippy 1.100.1；`cargo build --release` 通过，
  二进制 590536 字节；`cargo clippy --release -- -D warnings` 干净。
- 差分 58 例（验收至少 30；四 ops 正常/边界/异常，含规格测试
  同款 Debian 13.7/Ubuntu 22.04/Oracle 9.4/7J13/Ampere/Neoverse/
  Intel/截断/空垃圾），期望由参考语义生成，Rust 逐字段一致：
  `cases=58 passed=58 failed=0`（默认路径与显式
  --binary/--reference/--fixtures 各跑一遍）。
- 错误路径实测：非法 JSON→parse_error rc2；未知 op→unknown_op
  rc2；version=2→schema_error rc2；1.1MB stdin→input_too_large rc2。

## 规格缺口（需老大确认）
规格只有 parse_os_version/_short_distro_name/parse_cpu_model；
parse_host_info 为组合便利 op，语义在 hostinfo_reference.py
定义（README 写明）。short_distro_name 非字符串 name 按 JSON
schema 返回 null（规格函数会抛错）。两处已知差异（ASCII 数字、
分行边界）README 已注明，真实检测输出不触发。影子实现，
不接执行、不部署，合并等老大定。
