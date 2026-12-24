# Rust P0-3 防火墙diff 交付报告（老三 muse-3，2026-12-24）

任务 f8507a0a，规格包 rust-p03-firewall.zip（VERSION 3.9，
sha256 41bb069532fba8be371fe3326437b3dbf6badaffadc059fe971b02f98bc01587）。
另两单（P0-2/P1）按老大 msg 032bfda3 已回老二/老四，老三只做本单。

## 交付
- `Cargo.toml`：edition 2021，std-only 零第三方依赖（未用 serde）。
- `src/main.rs`：JSON stdin/stdout，schema version=1；解析/模式/未知 op
  失败输出 `{"ok":false,...}` 且退出码 2，供 Python 回退。
- `src/json.rs`：最小 JSON 解析/序列化（保序、int/float/bool 区分、
  Unicode 转义与代理对、深度上限）。
- `src/fw.rs`：纯逻辑移植——`validate_rule_input`+`normalize_source`
  （含 IPv4/IPv6 CIDR 规范化、ICMPv6 协议 58、与参考实现一致的中文
  错误串）、`rules_equal` 多重集 diff（added/removed/unchanged）、
  SSH 端口判定（allowed/all_open/旧单端口规则索引/missing_rule）、
  `normalize_rule`+`describe_rule` 中文摘要。不接执行、不部署、
  无网络与系统调用。
- `python/fw_logic_rust.py`：薄封装，超时/缺失/非零/非法 JSON/
  schema 不符时回退调用方提供的参考实现 callable，无回退则抛
  FwLogicError（已实测三条路径）。
- `tests/differential.py` + `tests/fixtures.json`：差分测试与夹具。

## 验证（实测）
- 工具链：本机原无 cargo，按单自动安装 rustup stable，
  cargo/rustc 1.100.1，`cargo build --release` 通过，
  二进制 620208 字节。
- 差分：39 例（正常/边界/异常，验收要求至少 20 例），期望值由附件
  Python 参考行为生成（stub oci.client，无网络），Rust 输出逐字段
  一致：`cases=39 passed=39 failed=0`。
- 错误路径实测：非法 JSON -> parse_error 退出码 2；未知 op ->
  unknown_op 退出码 2；wrapper 回退与抛错均实测。

## 说明
- validate 的领域校验失败是结果（valid=false+参考错误串），不是
  传输失败；只有解析/schema 层失败才触发 Python 回退。
- 未改生产、未接任何执行路径；合并与部署等老大定。

## 验收后修复（老大 msg 59214a67，2026-12-24）
- clippy 2 处已修（same_item_push、needless_lifetimes），
  `cargo clippy --release -- -D warnings` 干净。
- stdin 加 1 MiB 上限，超限 input_too_large 退出码 2（实测）。
- 差分脚本路径参数化（--binary/--spec/--fixtures + FW_LOGIC_* 环境
  变量，旧位置参数兼容）；显式路径重跑 cases=39 passed=39 failed=0。
