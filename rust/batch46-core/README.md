# batch46 — web/config 纯逻辑 Rust 镜像（影子池）

VERSION 3.42 规格，13 op，合成 profile/OCID/假 secret，env 与文件行作输入。
未部署、未接执行、未推 GitHub。文件只走中枢附件。

## 构建与测试
```bash
cd rust && cargo build --release && cargo test
cd .. && python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```

## 文件
- `batch46_pure_spec.py` Python 规格（行为基准）
- `SPEC.md` 规格与重建歧义
- `fixtures.json` / `gen_fixtures.py` 差分夹具
- `run_differential.py` 差分 + 错误信封
- `fuzz_differential.py` 随机差分
- `DEPENDENCIES.md` 依赖清单
- `rust/` Rust 实现（schema_version=1 信封，失败回退 Python）
