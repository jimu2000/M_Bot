# Batch116 — clouds/cloudflare Rust 纯逻辑核（影子池）

VERSION 3.56 zh。合成 zone/记录，凭据只传存在性，时间作输入。未部署、未接执行、未推 GitHub。

## 构建与验证
```sh
export RUSTUP_HOME=<workspace>/.rustup CARGO_HOME=<workspace>/.cargo PATH=<workspace>/.cargo/bin:$PATH
cargo build --release --manifest-path rust/Cargo.toml
cargo test --manifest-path rust/Cargo.toml
python3 gen_fixtures.py        # 重新生成 fixtures.json（972 例）
python3 run_differential.py    # 差分 + 错误信封
python3 fuzz_differential.py   # 100 轮 × 22 op
```

## 文件
SPEC.md / DEPENDENCIES.md / batch116_pure_spec.py（Python 规格）/ gen_fixtures.py / fixtures.json / run_differential.py / fuzz_differential.py / rust/（Cargo.toml、Cargo.lock、src/main.rs）。
