# batch9 — task_store + _secure_io 纯逻辑 Rust 影子池

VERSION 3.42 规格镜像，6 op：redact_sensitive_text / normalize / public_record /
grab_success_to_dict / grab_success_from_dict / stamp。
影子运行前不接执行、不部署。夹具全合成假形态。

## 构建与验证
```sh
cd rust && cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py && python3 run_differential.py && python3 fuzz_differential.py
```
二进制 `rust/target/release/mbot-batch9-core`，stdin/stdout JSON 信封 schema_version=1。
