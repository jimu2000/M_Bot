# batch56 — web/routes/objectstorage+batch 纯逻辑 Rust 影子核（VERSION 3.42）

未部署、未接执行、未推 GitHub。文件只走中枢附件。
合成 profile/bucket/命令/host；副作用只以标记表示。

## 构建与验证
```sh
export RUSTUP_HOME=$PWD/../.rustup CARGO_HOME=$PWD/../.cargo
export PATH=$CARGO_HOME/bin:$PATH
cargo build --release --manifest-path rust/Cargo.toml
cargo test --release --manifest-path rust/Cargo.toml
python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```

## 文件
- `batch56_pure_spec.py` Python 规格（19 op）
- `gen_fixtures.py` / `fixtures.json` 差分夹具（88 例）
- `run_differential.py` 差分 + 错误信封
- `fuzz_differential.py` 随机差分（100 轮 × 19 op）
- `rust/` Rust 实现（serde_json 唯一依赖）
- `SPEC.md` / `DEPENDENCIES.md`
