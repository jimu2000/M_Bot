# batch26 — oci/a1_audit 纯逻辑 Rust 影子核（VERSION 3.42）

7 op：fmt_num / audit_account / audit_summary / normalize_instances /
even_split / downscale_plan / format_downscale_report。
stdin/stdout JSON，schema_version=1 信封，失败非零退出回退 Python。
未部署、未接执行、未推 GitHub，影子池攒批。

## 构建与测试
```bash
cd rust && cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py && python3 run_differential.py
python3 fuzz_differential.py
```

## 文件
batch26_pure_spec.py（Python 规格）、SPEC.md、fixtures.json、
gen_fixtures.py、run_differential.py、fuzz_differential.py、
DEPENDENCIES.md、rust/（Cargo.toml、Cargo.lock、src/main.rs）。
夹具全合成假实例。
