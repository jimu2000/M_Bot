# batch27 SPEC — oci/boot_backup 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联规格文本（公开版 VERSION 3.42），夹具全合成假备份。
信封：`schema_version=1`，op 分发，错误码 bad_json / bad_schema_version /
unknown_op / bad_input / internal，失败非零退出，Python 侧失败回退原实现。

## op
- `extract_data {result}` → dict 含 data 键取 data 值，否则原样
- `simplify_backup {item}` → 只留 id/display-name/boot-volume-id/size-in-gbs/
  lifecycle-state/source-type/type/time-created/image-id，缺失 None
- `is_counted_backup {backup}` → lifecycle-state 不在 TERMINATED/TERMINATING
  （精确大小写）
- `default_backup_name {base, stamp}` → `{base 或 boot-volume}-backup-{stamp}`
- `list_backups {items, include_terminated}` → simplify 后按需过滤 counted，
  按 time-created 稳定升序
- `backup_quota {items}` → {count, limit:5, full, oldest}
- `validate_backup_type {type}` → [true, FULL|INCREMENTAL] 或 [false, 文案]
- `wait_decision {state, backup_id, timeout, deadline_reached}` →
  [true, state] / [false, 超时文案] / ["continue", state]
- `retry_decision {error_text, attempt, max_attempts}` →
  "retry" / "raise_last" / "raise"

## 重建歧义（待老大核原文）
1. simplify 非 dict 按空 dict（九字段全 None）；list 非 list items 按空。
2. list 排序键为 time-created 字符串，假值按 "9999"（排最后），稳定排序。
3. backup_quota 字段名 count/limit/full/oldest 为假设；oldest 为排序后
   第一项（simplify 后形态），无则 None。
4. validate_type 非字符串先 str() 再 upper，错误文案带原样值；
   假值（0/空）upper 按空串。
5. wait_decision 继续标记 "continue"、终态返回 [true, 大写 state] 为假设；
   state 非字符串 str() 近似，backup_id 末 4 按字符取。
6. retry_decision 标记 retry/raise_last/raise 为假设；max_attempts 缺失
   (None) 按 5，attempt 数值比较。
7. default_backup_name base 非字符串按空（回退 boot-volume），stamp str() 拼接。
