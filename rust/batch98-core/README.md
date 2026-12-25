# Batch98 handlers_extra 后段五 TFTP/A1/邮箱域名/计划 Rust 影子池

VERSION 3.52 zh，16 op，schema_version=1 信封。未部署、未接执行。

## 构建与验证
```bash
export RUSTUP_HOME=<workspace>/.rustup CARGO_HOME=<workspace>/.cargo PATH=$CARGO_HOME/bin:$PATH
cd rust && cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py && python3 run_differential.py && python3 fuzz_differential.py
```
- 差分 fixtures 1488 例（≥360），错误信封 3 例，fuzz 100 轮×16 op。
- 合成 profile/实例，凭据只传存在性；脱敏扫描见交付报告。
