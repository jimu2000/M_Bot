# Batch81 — web/security_install Rust core (shadow pool)

VERSION 3.42 规格重建，18 op，合成夹具，凭据只传存在性。

## Build / test
```bash
export RUSTUP_HOME=$PWD/../.rustup CARGO_HOME=$PWD/../.cargo PATH=$PWD/../.cargo/bin:$PATH
cargo build --release --manifest-path rust/Cargo.toml
cargo test --manifest-path rust/Cargo.toml
python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```

差分 267/267、错误信封 3/3、cargo test 4/4、fuzz 1800/1800（100 轮 × 18 op）。
未部署、未接执行、未推 GitHub；包走中枢附件。
