# SPEC — confirm + markup 纯逻辑 (batch4)

来源：老大规格文本，VERSION 3.42。重建规格 `batch4_pure_spec.py`，
差分以重建规格为准，歧义待老大对原文核。

常量：CONFIRM_TTL_SECONDS=600，REAUTH_TTL_SECONDS=600，
REAUTH_PENDING_TTL_SECONDS=600，REAUTH_MAX_ATTEMPTS=3（后两者仅常量，
本批 op 未直接使用）。

## Ops（schema_version=1 信封）
- `action_classify {action}` → `{nonce_required, reauth_required, unmigrated}`
  三集合见规格文件。
- `confirm_target_tail {target_id}` → 去非 ASCII 字母数字取末 8 位，空→`""`。
- `build_confirm_callback {action, idx, target_id}` → `c:action:idx[:tail]`。
- `register_pending {pending, action, idx, target_id, target_name, now}`
  → `{pending, record}`，键 `action:idx` 覆盖。
- `validate_pending {pending, action, idx, tail, consume, now}`
  → `{ok, error, target_id, pending}`；错误文案逐字（见规格 ERR_*）；
  TTL `now-created_at>600` 超时删记录；缺目标/尾码不符保留记录；
  通过且 consume 删记录（单次消费）。
- `is_reauth_valid {until, now}` → `now < (until or 0)`。
- `mark_reauth {now}` → `now+600`。
- `markup_equal {old, new}` → None/空 inline_keyboard 归一化为 None 后相等。

错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，
失败非零退出，stdout 单 JSON。stdin/stdout only，无网络/文件/环境/时间。

## 重建歧义（待老大核）
1. validate 超时/缺目标/尾码不符时 target_id 假设为 None。
2. 记录非 dict 视为不存在（ERR_MISSING）。
3. created_at 缺失/假值按 0；now/created_at 按数值比较。
4. confirm_target_tail 非字符串走 str() 近似（bool→True/False）；
   尾码正则只保留 ASCII 字母数字（[^A-Za-z0-9] 去除，Unicode 字母被去掉，老大已核原文）。
5. register_pending pending 非 dict 按空 dict；返回新 dict 不改入参。
6. markup dict 其他键原样参与相等比较；inline_keyboard 假值即空。
7. idx/action 拼键走 str() 近似。
