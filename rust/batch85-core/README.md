# Batch85 — handlers_extra 前段 Rust 影子核 (VERSION 3.52)

构建：`cd rust && cargo build --release`
单元测试：`cd rust && cargo test`
差分：`python3 gen_fixtures.py && python3 run_differential.py`
Fuzz：`python3 fuzz_differential.py`（100 轮 × 55 op）
规格与歧义见 SPEC.md；依赖见 DEPENDENCIES.md。未部署、未接执行。
