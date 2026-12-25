# batch86 — handlers_extra 开机段 Rust 核心（影子池）

VERSION 3.52（zh）纯逻辑镜像：开机表单确认/保存、保留 IP 选择、回调、
预设加载/编辑/删除、输入/文档、抢机/DD/通知/恢复、CPU 开关、开机。
不部署、不接执行、不推 GitHub；包走中枢附件交老大独立复核后攒批影子池。

## 文件

- `batch86_pure_spec.py` — Python 规格（差分期望来源）
- `gen_fixtures.py` / `fixtures.json` — 夹具生成与夹具
- `run_differential.py` — Rust vs 夹具差分（含错误信封）
- `fuzz_differential.py` — 随机差分（每 op 100 轮）
- `rust/` — Rust 实现（Cargo.toml/Cargo.lock/src/main.rs）
- `SPEC.md` / `DEPENDENCIES.md`

## 命令

```bash
python3 gen_fixtures.py
cargo build --release --manifest-path rust/Cargo.toml
cargo test --release --manifest-path rust/Cargo.toml
python3 run_differential.py
python3 fuzz_differential.py
```

工具链复用工作区根 `.rustup/.cargo`（RUSTUP_HOME/CARGO_HOME 指向该处）。
