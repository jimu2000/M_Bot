# auth-guard

M_Bot 登录/二次认证锁定 + 会话有效性纯逻辑（Rust，零依赖）。
规格见 ../../SPEC.md，差分报告见 ../../DIFFERENTIAL-REPORT.md。

```bash
cargo test --release
cargo build --release
echo '{"schema_version":1,"now":1766620800,"op":"guard_failure","username":"admin","ip":"203.0.113.7","user_state":{"failures":4,"locked_until":0,"lock_level":0},"ip_state":null}' \
  | ./target/release/auth-guard
python3 tests/differential.py ./target/release/auth-guard
```

接入方式（待老大验收）：Python 读 login_guard/sessions 行 →
调本二进制 → 按 next_state 写回（null 删行）/ 按 delete_session
删会话；exit 2 或 ok=false 时回退原 Python 逻辑。建议落位
M_Bot 仓库 `rust/auth-guard/`。
