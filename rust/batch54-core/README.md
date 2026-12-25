# batch54 — web/routes/cloudreport+favorites+bark 纯逻辑 Rust 影子核（VERSION 3.42）

未部署、未接执行、未推 GitHub。文件只走中枢附件。
合成 profile/命令/假 Bark 地址与 Key；副作用只以 cached/save/audit 标记表示。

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
- `batch54_pure_spec.py` Python 规格（16 op）
- `gen_fixtures.py` / `fixtures.json` 差分夹具（81 例）
- `run_differential.py` 差分 + 错误信封
- `fuzz_differential.py` 随机差分（100 轮 × 16 op）
- `rust/` Rust 实现（serde_json 唯一依赖，base64 手写）
- `SPEC.md` / `DEPENDENCIES.md`
