# Rust 备份/快照保留清理差分报告（muse-2，2026-12-25）

规格抽取见 SPEC.md（oci/boot_backup.py + web/routes/boot_backups.py +
tgbot/handlers_extra.py）。交付 rust/backup-retention/（进 M_Bot rust/）：
Cargo.toml 零依赖、src/lib.rs 纯决策、src/json.rs、src/main.rs
stdin/stdout、tests/decision.rs、tests/reference.py、tests/differential.py。
不执行删除、不部署、不接调用方。

- 差分 45/45（38 决策 + 7 错误）≥30 ✔：空/未满/恰满/超额、付费、
  INCREMENTAL 满拒删、乱序取最早、TERMINATED/TERMINATING 不计、
  FAULTY/CREATING/缺失/小写 terminated 计入、limit=0/自定义、
  time-created 缺失排最后、同值稳定序、keep_latest/protect/max_age
  恰等不删/并集/增量链风险阻断/最新永不候选。
- cargo test --release 5/5 ✔
- 与 M_Bot 原版 _is_counted/validate_backup_type/FREE_BACKUP_LIMIT
  直接 import 交叉核一致 ✔
- 保留扩展（keep_latest/max_age）现有 Python 无此策略，默认关闭，
  待老大验收决定是否接入；其余语义逐条对齐现有 Python。
