# Batch61 SPEC — web/routes/volumes 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 18:05 CST 互联规格（合成 profile/OCID）。
统一标准：schema_version=1 信封、五错误码
（bad_json/bad_schema_version/unknown_op/bad_input/internal）、失败非零退出、
失败回退 Python；stdin/stdout only，无网络/文件/环境/时间/unsafe。
副作用（缓存清理）只以 clear 标记表示，不接执行、不部署。

## 14 op

- `clear_volumes_cache(cache,profile)`：profile None 全清，否则删
  key[0]==profile 保其余顺序。cache 条目 {key:[profile,region,kind],
  expires,payload}。
- `attachment_map(volumes,results)`：ads 为真 availability-domain 集合
  （保序去重）；每 AD error 真跳过，附件 boot-volume-id->att 后写覆盖，
  None 键保留（JSON 键 "null"）。返回 {ads,attachments}。
- `instance_name_map(instances,error)`：error 真空 dict；id->display-name
  后写覆盖，None 键保留为 "null"。
- `format_volume(volume,attachment,instance_name)`：camelCase 字段
  volumeId/attachmentId/displayName/sizeInGBs/vpusPerGB/lifecycleState/
  instanceId/instanceName/attached/attachmentState/availabilityDomain/
  timeCreated + 旧 kebab 字段 id/display-name/size-in-gbs/vpus-per-gb/
  lifecycle-state/availability-domain/time-created；instanceId =
  att.instance-id 或 volume.instance-id；attached = state 在
  ATTACHED/ATTACHING。
- `format_volumes(volumes,attachments,names)`：保序
  att=attachments[id]，instance att 或 volume，name=names[instance]；
  返回 {workers:2,volumes}（并行标记）。
- `volumes_payload(cache,profile,region,refresh,now,volumes)`：key
  [profile,region,"list"]；refresh 假且 entry 真且 now<expires 返回缓存
  payload；否则 payload {ok,profile,region,volumes}，cache 写
  expires=now+30（同 key 替换、否则追加）。返回 {cached,payload,cache}。
- `orphans_route(...)` / `volumes_list_route(...)`：resolve/payload
  ValueError 400 原文、OCI 502 标记；profile_name=profile 或 default；
  orphans 过滤 lifecycleState AVAILABLE 且 attached 假，list 不滤；
  body {ok,profile,region,volumes}，带 cache_key/refresh 标记。
- `volume_detail_route(...)`：key [profile_name,region,"detail:{id}"]；
  refresh 假 entry 真 now<expires 返回缓存（先于错误）；resolve/get
  ValueError 400、OCI 标记；payload {ok,volume} 写 cache now+30。
- `volume_resize_route(...)`：resolve/current 错误先行；current_gb 非
  None 且 size<=current 400「新容量 {size}GB 必须大于当前容量
  {current}GB」；resize 异常在比较之后；成功 clear volumes
  (profile 或 default)+cloudreport+quota(profile 或 default)，body
  {ok,volume}。
- `volume_vpus_route(...)`：异常同上；成功只 clear volumes，body
  {ok,volume}，VPU 校验在底层（underlying_validation 标记）。
- `volume_delete_route(...)`：异常同上；成功 clear
  volumes/cloudreport/quota，body {ok,volume_id}。
- `volumes_body_required`：Resize size_in_gbs int、Vpus vpus_per_gb int
  必填清单。
- `volumes_constants`：ttl30、attached ATTACHED/ATTACHING、workers2、
  routes orphans/list/detail/resize/vpus/delete，orphans 在 detail 前。

## 重建歧义（待老大核）

- 输入字段名与返回形态：路由统一 {status,body} 带
  cached/cache/clear/cache_key/refresh 标记；attachment_map 返回
  {ads,attachments}、format_volumes 返回 {workers,volumes}。
- error_stage 阶段枚举 resolve/payload/get/current/resize/action ×
  value/oci；非 ValueError 一律 502 `<oci_error:...>` 标记，error_text
  缺失按空串。
- None 键 JSON 化为 "null"；非字符串 id 键按 Python str 近似。
- region 有效值取 cli_region 或 region；payload 形态 {volumes:[...]}。
- current 可为数字或 {size-in-gbs}/{sizeInGBs} dict；size/current
  非数字不比较。
- cache 条目形态 {key,expires,payload}、同 key 替换首个、now 非数字
  按 0、expires 比较数值化。
- constants routes 路径 /api/volumes/... 与 method 为语义推导；
  body_required/constants 键名假设。
- ads 顺序按 volumes 出现序（规格注顺序近似）。
