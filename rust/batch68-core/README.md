# Batch68 — web/routes/quota Rust 纯逻辑（影子池）

VERSION 3.42 规格重建，合成 profile/实例、token 只传有无。不部署、不接执行、不推 GitHub。

## 构建与测试

```bash
export RUSTUP_HOME=<workspace>/.rustup CARGO_HOME=<workspace>/.cargo
export PATH=$CARGO_HOME/bin:$PATH
cd rust && cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py && python3 run_differential.py \
  && python3 fuzz_differential.py
```

- 差分：fixtures.json 逐项对 Python 规格期望值（105 例）+ 错误信封 3 例。
- fuzz：100 轮 × 15 op 随机差分。
- 协议与歧义见 SPEC.md，依赖见 DEPENDENCIES.md。
