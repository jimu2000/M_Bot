# ssh-trust 差分报告

- Rust 单测：7 passed（cargo test --release）
- 差分：50 案例 + 8 错误案例 = 58 passed, 0 failed
  （Rust 二进制 vs tests/reference.py，全 JSON 相等）
- 差分中抓到并修复 1 处：base64 体 ≥16 字符不含 padding
  （14 字符 + "==" 旧实现误放行，现与 Python 正则一致拒绝）。
- 覆盖：首次钉住/钉住一致/指纹变化拒绝、expected 优先与
  空串 expected、require_pinned 阻断顺序、missing 指纹、
  no_store 旧兼容、(host,port) 分开钉与精确端口清除、
  env 开关四值、公钥白名单/严格 base64/注释/换行注入、
  schema 错误 exit 2。
- 零依赖（std only），未部署、未接执行；建议落位 M_Bot
  `rust/ssh-trust/`，SSH 连接前 Python 预检。
