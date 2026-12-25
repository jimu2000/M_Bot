# batch31 — oci/iam_profile_binding + objectstorage 纯逻辑 Rust 影子核

VERSION 3.42 规格镜像，未部署、未接执行、未推 GitHub，影子池攒批。

## 构建与验证
```bash
export RUSTUP_HOME=../os-version-rust/.rustup CARGO_HOME=../os-version-rust/.cargo
export PATH=$CARGO_HOME/bin:$PATH
cd rust && cargo build --release && cargo test --release && cd ..
python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```

## 文件
- `batch31_pure_spec.py` Python 规格（差分期望来源）
- `SPEC.md` 规格与重建歧义
- `fixtures.json` / `gen_fixtures.py` 差分夹具（合成 profile 名）
- `run_differential.py` / `fuzz_differential.py` 差分与随机差分
- `rust/` Rust 实现（serde_json 唯一依赖，见 DEPENDENCIES.md）
