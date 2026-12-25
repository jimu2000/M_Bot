# 差分报告 — mail-rust

- 夹具：fixtures.json 56 例（合成数据，example.com 占位）+ 信封错误 3 例。
- 期望：run_differential.py 现场从 mail-src v3.38 Python 纯函数计算
  （inbox.py 以 stub 注入 tgbot 依赖导入；mailbox.py 纯函数 AST 抽取，
  避开 FastAPI 导入），逐条与 Rust 二进制输出全文比对，
  含 bad_input 文案比对与退出码检查。
- 结果：59 passed, 0 failed（2026-12-25 实跑）。
- cargo test：4 passed, 0 failed，零 warning。
- clippy：本机工具链未装 clippy 组件（cargo clippy: no such command），
  未跑；老大验收/CI 时补跑 `cargo clippy -- -D warnings`。
- 脱敏扫描：源码/夹具无真实 IP、域名、邮箱、凭据
  （仅 example.com 与合成 password:"x" 白名单剔除用例）。
- 复跑：`cargo build --offline && python3 run_differential.py`
  （第二参数可传 mail-src 目录，默认 ../mail-src）。
