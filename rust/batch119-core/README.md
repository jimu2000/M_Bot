# Batch119 — scripts/auto_release Rust 纯逻辑核

VERSION 3.56（zh），影子池：不接执行、不部署、不推 GitHub。
JSON stdin/stdout，`schema_version=1`，stdin 1MiB 上限；无网络/文件/
环境/系统时间，subprocess 结果与 HEAD/日期作输入。

## 构建与验证
```bash
cargo build --release --manifest-path rust/Cargo.toml
cargo test --manifest-path rust/Cargo.toml
python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```
差分 656/656、错误信封 3/3、cargo test 6/6、fuzz 800/800（100 轮 × 8 op）。
审计修复 2026-12-26：repo/path/ref 校验，非法拒绝（见 SPEC.md）。
