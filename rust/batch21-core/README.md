# batch21 — public_ip_ranges + protected_admins Rust 纯逻辑核（影子池）

VERSION 3.42 规格镜像：IP 段清单解析/提取、缓存状态判定、
受保护管理员名单解析与权限判定。未部署、未接执行、未推 GitHub。
夹具全假 OCID/文档网段 CIDR。

## 构建与验证
```sh
cd rust && cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py        # 重新生成 fixtures.json
python3 run_differential.py            # 差分 + 错误信封
python3 fuzz_differential.py           # 随机差分 fuzz
```

## 文件
- `batch21_pure_spec.py` Python 规格（差分基准）
- `rust/src/main.rs` Rust 实现（serde_json + std）
- `fixtures.json` / `gen_fixtures.py` 差分夹具
- `run_differential.py` / `fuzz_differential.py`
- `SPEC.md` / `DEPENDENCIES.md`
