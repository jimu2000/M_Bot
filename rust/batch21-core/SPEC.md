# batch21 SPEC — public_ip_ranges + protected_admins（VERSION 3.42）

规格来源：老大 2026-12-25 聊天规格（公开版行为镜像）。纯逻辑：
无网络/文件/环境/系统时间，时间与缓存状态走输入。夹具全假
OCID（`ocid1.user.oc1..fake…`）/文档网段 CIDR。

## 信封
`{schema_version:1, op, input}` → `{ok:true,result}`；
错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，
失败非零退出，Python 回退。依赖仅 serde_json 1.0.157 preserve_order。

## ops（12）
- `parse_public_ip_ranges {text}` JSON 解析失败/顶层非 dict → null，否则 dict
- `extract_segments {data,region}` 首个 region 精确匹配 entry，
  cidrs 中 cidr 字符串无冒号且 tags 含 OCI，去重排序
- `cache_status {has_cache,parse_ok,mtime,now,max_age?}` → [none|cache|stale, ISO|null]
- `load_decision {…,fetch_ok,fetched_parse_ok}` → [cache|fresh|stale|none, ISO|null]
- `is_valid_user_ocid {ocid}` / `short_ocid {ocid}`
- `parse_protected_admin_list {data,file_missing}` → [排序去重列表, missing|corrupt|present]
- `bootstrap_allowed {env_value,ocids,status}`
- `is_protected_admin {ocid,protected}` / `require_not_protected` → [bool, 文案]
- `caller_may_manage {caller,protected,status,bootstrap,allow_empty,ocids}`
- `filter_protected_users {users,caller,protected}` → [可见列表, 隐藏数]

## 重建歧义（待老大核原文）
1. cache/load 的 updated_at ISO 格式假设 `YYYY-MM-DDTHH:MM:SS+00:00`
   （UTC、秒截断）；mtime/now 非数字按 0，max_age 缺失/null 按 604800。
2. require_not_protected 通过时返回 `[true, ""]`；文案中短 OCID
   为 `…末4`（short_ocid）。
3. caller_may_manage 的 protected=None 分支需 ocids 额外输入
   （规格未列参数名）；caller 非字符串/strip 空不命中。
4. extract_segments tags 为字符串时按子串含 OCI（Python `in` 近似）；
   regions/cidrs 非 list 按空。
5. parse_protected_admin_list 集合以排序列表返回；bootstrap 的
   env_value 须严格字符串 "1"（整数 1 不通过）。
6. filter 非 dict 用户保留、users 非 list 按空；protected 空/null
   全部可见。
