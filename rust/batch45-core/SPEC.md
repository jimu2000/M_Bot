# batch45 SPEC — web/deps 纯逻辑（VERSION 3.42）

规格来源：老大互联规格两条（2026-12-25），合成 profile，时间作输入。
影子池：未部署、未接执行、未推 GitHub。文件只走中枢附件。

## 信封
stdin JSON `{schema_version:1, op, input}` → stdout `{ok:true,result}`；
错误 `{ok:false,error:{code}}`，code ∈ bad_json/bad_schema_version/
unknown_op/bad_input/internal，失败非零退出，Python 侧失败回退原实现。

## op（16）
- current_user_decision(username)：假 [false,401,未登录，请先登录]；
  真 [true,username]。
- recent_auth_decision(username,fresh)：username 假同 401；fresh 假
  [false,403,{code:reauth_required,detail:敏感操作需要重新认证…}]；
  真 [true,username]。
- actor_role_info(role,actor,failed)：failed 真 readonly/只读用户/
  low 真/known 假（fail-closed）；否则 label super_admin 超级管理员、
  iam_admin IAM 低权限管理员、readonly 只读用户、bot_api Bot API 用户，
  未知 label=role，low=role 非 super_admin，known=bool(actor)。
  返回 {role,label,low_privilege,known}。
- require_privileged(info)：role readonly/bot_api
  [false,403,当前 Oracle 账号权限不足（角色：label）：该操作需要管理员
  权限的 Oracle 账号…]；否则 [true,info]。
- require_admin(info)：role 非 super_admin [false,403,…该敏感操作只有
  超级管理员账号可以执行…]；否则 [true,info]。
- regions_cache_hit(regions,at,now)：regions 真且 now-at<3600 真。
- region_codes(data)：data list 时 dict 且 region-name 真的原序，
  否则空。
- region_counts(regions)：每 profile codes 长度。
- effective_region(region,home)：region 真 region 否则 home。
- validate_region(name,region,subs)：region 真且 subs 真且 region
  不在 subs [false,账号 name 未订阅该区域：region]；否则 [true,"ok"]。
- client_key(name,region,home)：[name, region 或 home]。
- client_cache_clear(cache,profile)：条目 {key:[name,region],…}；
  profile None 全清，否则删 key[0] 相等，返回剩余。
- oci_status(kind,chain)：chain 类名按序 NotFoundError404
  AuthError502 RateLimitError429 QuotaExceededError409
  OutOfCapacityError503 OCIError502 首个命中，未知 502。
- error_response(message,status,extra,sanitized)：
  {status: status 或 400, content:{ok:false,error:sanitized,
  **extra}}，extra update 覆盖。
- sanitized_error_response(status,fallback)：fallback None 操作失败，
  error_response(fallback,status,{code:operation_failed},fallback)。
- oci_error_response(kind,chain)：先 type 精确表，再 chain 顺序表：
  NotFound 404 not_found 请求的资源不存在；Auth 502 oci_auth_error
  OCI 认证失败（面板配置问题）；Rate 429 oci_rate_limited OCI 请求
  限流，请稍后重试；Quota 409 quota_exceeded 配额不足；Capacity 503
  out_of_capacity 该区域暂无容量，请稍后重试；OCI 502 oci_error
  OCI 调用失败。返回 {status,content:{ok:false,error,code}}。
- deps_constants()：region_ttl3600、reauth_max_age600。

## 重建歧义（待老大核原文）
- 输入字段名假设：username/fresh/role/actor/failed/info/regions/at/
  now/data/region/home/name/subs/cache/profile/kind/chain/message/
  status/extra/sanitized/fallback；actor_role_info 返回键名
  role/label/low_privilege/known、constants 键名
  region_ttl/reauth_max_age 假设。
- oci_status 的 kind/chain 分工假设：chain 非空只按 chain 顺序
  （isinstance 链，含 kind 本身由调用方放入），chain 空才用 kind；
  kind 不做精确优先（与 oci_error_response 的精确+链不同）。
- error_response 的 message 入参不进 content（error 取 sanitized，
  脱敏由调用方给）；status 假值（0/空）按 400；extra 非 dict 忽略，
  extra 可覆盖 ok/error。
- require_* 的 label 取 info.label，缺失/假时按 role 查表、未知用
  role 原样；info 非 dict 时 role 按 None（privileged 放行、admin
  拒绝，label 文案写 None）。
- actor_role_info 未知/非字符串 role 的 label 原样回显；
  regions_cache_hit at/now 非数字按未命中（bool 按 1/0）；
  region_counts codes 非 list 按 0、regions 非 dict 按空；
  validate_region subs 非容器（字符串等）不拒绝，dict 按键判成员；
  client_cache_clear 条目非 dict/无 key 保留，key[0] 相等按
  Python == 近似（1==True==1.0）。
- sanitized_error_response fallback 空串原样（仅 None 用操作失败）。
