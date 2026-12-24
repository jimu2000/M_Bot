# auth-guard 差分报告

- Rust 单测：8 passed（cargo test --release）
- 差分：46 案例 + 7 错误案例 = 53 passed, 0 failed
  （Rust 二进制 vs tests/reference.py，全 JSON 相等）
- 覆盖：双维锁定/取长、remaining int 截断、5 次锁 1 分钟、
  翻倍封顶 30 分钟、锁定中不计数、到期瞬间恢复、login 成功
  保留 IP 维 / reauth 清双维、键命名空间、会话过期/版本
  mismatch 删除顺序、TTL 12h/30d 与截断、schema 错误 exit 2。
- 零依赖（std only），未部署、未接执行；建议落位 M_Bot `rust/auth-guard/`。
