# batch24 SPEC — oci/iam_authz 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联对话规格（动作表、角色矩阵、authorize 判定顺序、文案逐字）。
影子池：未部署、未接执行、未推 GitHub。夹具假 OCID。

## Ops（schema_version=1 信封）
- `action_label {action}` → 中文标签；未知原样返回 action。
- `role_allowed {role, action}` → bool。
- `authorize {role, action, target, protected, group_name, is_admin_group}`
  → `[bool, role 或错误文案]`。
- `billing_allowed {role}` → authorize(read_billing, 无 target) 同形态。

错误码：bad_json / bad_schema_version / unknown_op / bad_input / internal；
失败非零退出，Python 侧回退原实现。

## 规则
- 动作表 23 项（规格称 22 个，清单实列 23，以清单为准）：见
  batch24_pure_spec.py ACTION_LABELS，文案逐字。
- super_admin 已知 23 动作全部允许、未知动作拒绝；iam_admin 15 项；readonly 4 项
  （list_users/view_user/list_api_keys/read_billing）；bot_api 与未知角色全拒。
- authorize 顺序：未知动作拒 → target 受保护（读动作+super_admin 放行，
  其余拒，文案带 …target末4 与动作标签）→ Administrators 组守卫
  （add/remove + is_admin_group 或组名 strip 等于 Administrators，
  非 super_admin 拒）→ role_allowed 判定，拒文案带角色与标签。

目标保护语义（对原文核）：非字符串 target 永不受保护；受保护文案短 OCID 尾巴长度≤4 时为 ????；group_name 非字符串不算 Administrators 组。

## 重建歧义（待老大核原文）
1. 动作数：规格称 22、清单 23 项，按 23 实现。
2. role_allowed super_admin 只允许已知 23 动作，未知动作拒绝（与 authorize 先拦未知动作一致）。
3. authorize 成功返回 `[true, role]`、失败 `[false, 文案]`（二元组约定）。
4. target 非字符串时 str() 后 strip 比对/取末 4；protected 假设字符串列表，
   非 list 按空。
5. group_name 假值按空串；is_admin_group 真值判定。
6. role/action 非字符串时文案 str() 近似（None→None、True→True）。
