# batch24 — oci/iam_authz 纯逻辑 Rust 影子核

VERSION 3.42 规格镜像，未部署、未接执行。

构建与验证（工具链复用 ../os-version-rust/.rustup/.cargo）：

```sh
export RUSTUP_HOME=$PWD/../os-version-rust/.rustup CARGO_HOME=$PWD/../os-version-rust/.cargo
export PATH=$CARGO_HOME/bin:$PATH
python3 gen_fixtures.py
cargo build --release --manifest-path rust/Cargo.toml
cargo test --release --manifest-path rust/Cargo.toml
python3 run_differential.py
python3 fuzz_differential.py
```

协议：stdin 一行 JSON `{"schema_version":1,"op":...,"input":{...}}`，
stdout `{"schema_version":1,"ok":true,"result":...}`；失败 ok=false +
error.code 且非零退出，调用方回退 Python。
