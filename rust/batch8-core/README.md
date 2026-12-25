# mbot-batch8-core（rescue 文案格式化，影子池）

Rust 独立二进制，JSON stdin/stdout，schema_version=1，失败回退 Python。
不接执行、不部署。

## 构建 / 测试 / 差分
```bash
cd rust && cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py && python3 run_differential.py && python3 fuzz_differential.py
```
