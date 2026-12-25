# batch20 — dd_init 二组 Rust 纯逻辑核（影子池）

VERSION 3.42 规格镜像：SSH 公钥校验/身份/去重、DD codename/mirror/
sums base、require_pinned、preseed IPv6 static→auto 改写。
未部署、未接执行、未推 GitHub。夹具全合成（构造 wire blob、
NIST 生成元点、文档网段 IP）。

## 构建与验证
```sh
cd rust && cargo build --release && cargo test --release
cd .. && python3 gen_fixtures.py        # 重新生成 fixtures.json
python3 run_differential.py            # 差分 + 错误信封
python3 fuzz_differential.py           # 随机差分 fuzz
```

## 文件
- `batch20_pure_spec.py` Python 规格（差分基准）
- `rust/src/main.rs` Rust 实现（serde_json + std，手写大整数）
- `fixtures.json` / `gen_fixtures.py` 差分夹具
- `run_differential.py` / `fuzz_differential.py`
- `SPEC.md` / `DEPENDENCIES.md`
