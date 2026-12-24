# 规格抽取（M_Bot 现有 Python，2026-12-25 核）

来源：`oci/boot_backup.py`、`web/routes/boot_backups.py`、`tgbot/handlers_extra.py`。
本模块只做决策，不执行删除/创建、不部署。

## 已有语义（逐条对齐）
- 免费额度 `FREE_BACKUP_LIMIT=5`（启动卷+块卷共用，本模块只数传入列表）。
- 计入额度：`lifecycle-state` 不是 `TERMINATED`/`TERMINATING`（精确大写比较，
  同 Python `_is_counted`）；其余状态（含缺失/FAULTY/CREATING）都计入。
- 排序：按 `time-created` 字符串升序，缺失/空排最后（`"9999"` 兜底），
  同值保持输入顺序（Python sort 稳定）。`oldest`=计入列表首个，无则 null。
- `full = count >= limit`；付费账号 `limit=null, full=false`，直接创建。
- 备份类型只允许 `FULL`/`INCREMENTAL`（大小写不敏感，`validate_backup_type`）；
  其他/空/缺失报错，调用方回退 Python。
- 免费未满：直接创建（`create`），不删任何备份。
- 免费已满 + FULL：删最早一个再带重试创建
  （`delete_oldest_then_create_with_retry`，候选=oldest）。
- 免费已满 + INCREMENTAL：拒绝（`refuse_incremental_full`），不给删除候选，
  防删最早断增量链，请手动清理。
- 免费已满但无 oldest（如 limit=0 且空列表）：拒绝
  （`refuse_no_oldest`），请手动清理。

## 保留/清理扩展（新增纯决策，默认关闭）
现有 Python 无按龄/按个数保留策略；以下为可选输入，缺省不产生候选，
供老大验收后决定是否接入：
- `retention.keep_latest`：计入列表只保留最新 N 个，更旧者为清理候选。
- `retention.max_age_seconds` + `now_epoch` + 每项 `created_epoch`：
  年龄严格大于上限者为候选（恰等于不删）。
- 两条件取并集；候选按时间升序输出，附 `reasons`。
- 安全护栏：`protect_ids` 永不候选；最新一个永不候选（keep_latest=0 也保 1）；
  候选之后存在 INCREMENTAL 备份时标记 `chain_risk=true` 并移入
  `blocked_candidates`（不进可删清单），防断链。
- 已 TERMINATED/TERMINATING 不进候选。

## 接口（schema v1，stdin/stdout JSON）
输入：`{schema_version:1, paid, backup_type, limit?, backups:[{id,
display-name|name, lifecycle-state, time-created, type, created_epoch?}],
retention?:{keep_latest?, max_age_seconds?, protect_ids?}, now_epoch?}`
输出：`{schema_version:1, ok:true, count, limit, full, oldest, action,
delete_candidate, cleanup_candidates[], blocked_candidates[], reason}`
解析/校验失败：`{schema_version:1, ok:false, error}` + stderr + exit 2。
