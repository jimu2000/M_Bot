# batch22 — oci/images Rust 纯逻辑核（影子池）

VERSION 3.42 规格镜像：镜像 OCID 区域解析、字段取用、架构推断、
按区域选镜像、fallback 回落判定。未部署、未接执行、未推 GitHub。
夹具全假镜像 OCID。

## 构建与验证
```sh
cd rust && cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py        # 重新生成 fixtures.json
python3 run_differential.py            # 差分 + 错误信封
python3 fuzz_differential.py           # 随机差分 fuzz
```

## 文件
- `batch22_pure_spec.py` Python 规格（差分基准）
- `rust/src/main.rs` Rust 实现（serde_json + std）
- `fixtures.json` / `gen_fixtures.py` 差分夹具
- `run_differential.py` / `fuzz_differential.py`
- `SPEC.md` / `DEPENDENCIES.md`
