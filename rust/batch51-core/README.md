# batch51 — web/auth + auth_store 纯逻辑 Rust 影子核（VERSION 3.42）

未部署、未接执行、未推 GitHub。文件只走中枢附件。
合成密码/code/token；PBKDF2 夹具用小 iterations。

## 构建与验证
```sh
export RUSTUP_HOME=../.rustup CARGO_HOME=../.cargo
export PATH=$CARGO_HOME/bin:$PATH
cargo build --release --manifest-path rust/Cargo.toml
cargo test --release --manifest-path rust/Cargo.toml
python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```

## 文件
- `batch51_pure_spec.py` Python 规格（23 op）
- `gen_fixtures.py` / `fixtures.json` 差分夹具（115 例）
- `run_differential.py` 差分 + 错误信封
- `fuzz_differential.py` 随机差分（100 轮 × 23 op）
- `rust/` Rust 实现（serde_json 唯一依赖）
- `SPEC.md` / `DEPENDENCIES.md`
