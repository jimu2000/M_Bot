# backup-retention（Rust 纯逻辑）

备份/快照保留与清理决策：免费额度（5）计数、满时 FULL 删最早候选、
INCREMENTAL 满时拒绝防断链、付费不限；可选 keep_latest/max_age
清理候选（默认关，护栏见 ../../SPEC.md）。**不执行删除、不部署。**

零依赖 std-only。stdin 读 schema-v1 JSON，stdout 输出决策 JSON；
解析/校验失败输出 `{ok:false,error}` 并 exit 2，Python 调用方回退。

```bash
cargo test --release
cargo build --release
python3 tests/differential.py   # 差分 vs tests/reference.py
echo '{"schema_version":1,"backup_type":"FULL","backups":[]}' | ./target/release/backup-retention
```
进 M_Bot 仓库路径：`rust/backup-retention/`。
