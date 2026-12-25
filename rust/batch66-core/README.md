# Batch66 — web/routes/dns 纯逻辑（影子池）

VERSION 3.42 规格镜像，未部署、未接执行。合成 zone/IP/邮箱，凭据只传有无。

## 构建与验证

```bash
export RUSTUP_HOME=$PWD/../.rustup CARGO_HOME=$PWD/../.cargo
export PATH=$CARGO_HOME/bin:$PATH
cargo build --release --manifest-path rust/Cargo.toml
cargo test --manifest-path rust/Cargo.toml
python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```

协议：stdin 一行 JSON `{"schema_version":1,"op":...,"input":{...}}`，stdout `{"ok":true,"result":...}`；失败非零退出并带错误码，Python 侧回退原实现。
