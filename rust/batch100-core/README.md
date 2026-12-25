# Batch100 handlers_client 前段 Rust 影子池

VERSION 3.52 zh，29 op，schema_version=1 信封。未部署、未接执行。

## 构建与验证
```bash
export RUSTUP_HOME=<workspace>/.rustup CARGO_HOME=<workspace>/.cargo PATH=$CARGO_HOME/bin:$PATH
cd rust && cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py && python3 run_differential.py && python3 fuzz_differential.py
```
- 差分 fixtures ≥360 例，错误信封 3 例，fuzz 100 轮×29 op。
- 合成主机/指纹，凭据只传存在性；脱敏扫描见交付报告。
