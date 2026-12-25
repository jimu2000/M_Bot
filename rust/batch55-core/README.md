# batch55 — web/routes/gfw+hosts 纯逻辑 Rust 影子核（VERSION 3.42）

未部署、未接执行、未推 GitHub。文件只走中枢附件。
合成 Key/IP/host，密码字段只验丢弃；副作用只以 actions/cfg/save 标记表示。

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
- `batch55_pure_spec.py` Python 规格（19 op）
- `gen_fixtures.py` / `fixtures.json` 差分夹具（87 例）
- `run_differential.py` 差分 + 错误信封
- `fuzz_differential.py` 随机差分（100 轮 × 19 op）
- `rust/` Rust 实现（serde_json 唯一依赖）
- `SPEC.md` / `DEPENDENCIES.md`
