# batch23 SPEC — oci/iam_roles 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联规格（公开版 VERSION 3.42 语义），
夹具全假 OCID。统一信封 schema_version=1，五错误码
bad_json/bad_schema_version/unknown_op/bad_input/internal，失败非零退出，
失败回退 Python。依赖仅 serde_json 1.0.157 preserve_order + std。
纯逻辑：无网络/文件/环境/系统时间，状态与名单均走输入。

## Ops
- `role_label {role}` → 中文标签，未知原值（含假值原样返回）
- `parse_roles {data, file_missing}` → `[roles, missing|corrupt|present]`
- `clean_roles {roles}` → `[bool, cleaned|错误文案]`
- `roles_payload {roles}` → `[bool, {version:1, roles:按key排序}|错误文案]`
- `set_role {roles, status, ocid, role}` → `[bool, cleaned|错误文案]`
- `remove_role {roles, status, ocid}` → `[bool, cleaned|错误文案]`
- `resolve_actor_role {actor, protected, status, bootstrap, allow_empty, roles}`
  → 角色字符串

角色四种：super_admin / iam_admin / readonly / bot_api。

## 重建歧义（待老大核原文）
1. **resolve_actor_role 已对原文修正**：protected=None（名单缺失/为空）且 status 非 corrupt 时由 bootstrap 立即定角色（开 super_admin、关 readonly fail-closed），不查角色表；protected 非空时先查名单（命中 super_admin）再查角色表。
2. clean/set/remove/payload 返回 `[bool, 值|错误文案]` 二元组为本批约定；
   payload clean 失败传播错误文案。
3. parse_roles 键判定不 strip（前导空格键被忽略）、存时 strip、
   后写覆盖；非法条目忽略不判 corrupt。
4. clean_roles 键同样不 strip 判定（前导空格键报错）、存时 strip；
   roles 非 dict 按空（Python 真值非 dict 会抛错，边界近似）。
5. remove_role ocid 非字符串按空键删除（无操作后 clean）；
   set/remove 不校验 status 除 corrupt 外的值。
6. role_label 未知真值原样返回（含非字符串）；未知角色文案中
   role 用 Python str() 近似插值。
