# batch25 SPEC — oci/iam_auth 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联对话规格（capability 快照、detect 判定顺序、
require 文案、authz failure 标记、config user 解析）。
影子池：未部署、未接执行、未推 GitHub。夹具假 OCID。

## Ops（schema_version=1 信封）
- `capability_dict {caller, role, is_admin, can_manage, can_list,
  can_billing, known, source, groups}` → capability 对象，字段：
  caller_ocid_suffix / role / is_admin_profile / can_manage_users /
  can_manage_admins / can_list_users / can_read_billing /
  capability_known / source / groups。
- `detect_capability {actor, role, protected, list_corrupt, bootstrap,
  has_cli, tenancy, can_list, groups}` → capability 对象。
- `require_admin {cap}` / `require_manage_users {cap}` → `[bool, 文案]`。
- `is_authz_failure {text}` → bool。
- `config_user {profile, text}` → user 值或 null。

错误码：bad_json / bad_schema_version / unknown_op / bad_input / internal；
失败非零退出，Python 侧回退原实现。

## 规则
- suffix：caller 真时 str 后长度 >4 取末 4、否则 `????`；假值空串。
  can_manage_admins = is_admin 布尔；groups 去重排序。
- detect 顺序：actor 非字符串/strip 空 → 低权 unknown；list_corrupt →
  低权 protected_list_unavailable；protected 空 → bootstrap 真全能力
  bootstrap、假低权 protected_list_unavailable；actor 在 protected →
  全能力 protected_list；has_cli/tenancy 假 → 低权 unknown；否则按组
  探针：Administrators 定 is_admin，MBOT_User_Managers 定 can_manage，
  MBOT_Billing_Readers 定 can_billing，can_list 走输入，known 真，
  source admin_group / probes。低权 = 四能力全假、known 假、groups 空。
- require 文案逐字（见 batch25_pure_spec.py）；通过 `[true, ""]`。
- authz failure：小写含 notauthorizedornotfound / not authorized /
  authorization failed / not authorised 任一。
- config_user：INI 段名精确匹配 profile，DEFAULT 按普通段不回落，
  键 user 大小写不敏感，值 strip 空为 null，解析失败/缺失 null。

## 重建歧义（待老大核原文）
1. bootstrap / protected_list 全能力时 groups 假设空列表。
2. detect 的 caller suffix 按 strip 后 actor 计算；protected 假设字符串
   列表，非 list 按空。
3. groups 非 list 按空、非字符串条目忽略（假设字符串列表）。
4. require 通过返回 `[true, ""]`（二元组约定）；cap 非 dict 拒绝。
5. config_user 手写 INI 近似 configparser：注释行 `;`/`#`，`=`/`:` 分隔，
   重复段/重复键/段外键值/畸形行判解析失败，行内注释不剥离，
   不支持续行与插值；profile 非字符串 str() 近似。
6. caller/role/source 非字符串时 str() 近似或原样透传（role/source 原样）。
