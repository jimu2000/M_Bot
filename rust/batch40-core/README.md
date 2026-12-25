# batch40 — oci/tftp_server 纯逻辑 Rust 镜像（影子池）

VERSION 3.42 规格，14 op（规格列项，老大称 13），合成 IP/OCID，
字节用整数数组。未部署、未接执行、未推 GitHub。

## 构建与测试
```bash
cd rust && cargo build --release && cargo test
cd .. && python3 gen_fixtures.py
python3 run_differential.py
python3 fuzz_differential.py
```

## 文件
- `batch40_pure_spec.py` Python 规格（行为基准）
- `SPEC.md` 规格与重建歧义
- `fixtures.json` / `gen_fixtures.py` 差分夹具
- `run_differential.py` 差分 + 错误信封
- `fuzz_differential.py` 随机差分
- `DEPENDENCIES.md` 依赖清单
- `rust/` Rust 实现（schema_version=1 信封，失败回退 Python）
