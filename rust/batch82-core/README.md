# Batch82 — web/tasks 前半 Rust 影子池
VERSION 3.42 重建，统一标准：schema_version=1 信封、五错误码、失败回退 Python，未部署/未接执行/未推 GitHub。

构建：`cd rust && cargo build --release`
单元测试：`cd rust && cargo test --release`
差分：`python3 gen_fixtures.py && python3 run_differential.py`
Fuzz：`python3 fuzz_differential.py`
