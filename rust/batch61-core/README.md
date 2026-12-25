# Batch61 — web/routes/volumes 纯逻辑 Rust 影子核

VERSION 3.42 规格镜像，14 op，影子池批量交付；未部署、未接执行。

- `batch61_pure_spec.py`：Python 规格（唯一规格来源镜像）
- `rust/src/main.rs`：Rust 实现，stdin/stdout JSON，schema_version=1
- `fixtures.json` / `gen_fixtures.py`：差分夹具（合成 profile/OCID）
- `run_differential.py`：Rust vs fixtures 差分 + 错误信封
- `fuzz_differential.py`：随机差分（seed 61，每 op 100 轮）

构建与验证：

```sh
cd rust && cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```
