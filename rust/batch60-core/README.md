# Batch60 — web/routes/tftp Rust 纯逻辑（影子池）

VERSION 3.42 规格镜像，未部署、未接执行。合成 profile/IP/CIDR 夹具。

## 构建与验证
```sh
cd rust && cargo build --release && cargo test
cd .. && python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```
工具链复用工作区根 .rustup/.cargo（rustc/cargo 1.101.0）。
