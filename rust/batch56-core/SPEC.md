# SPEC — batch56 web/routes/objectstorage+batch 纯逻辑（VERSION 3.42）

规格来源：老大互联规格（2026-12-25 17:49 CST），合成 profile/bucket/
命令/host。影子池：未部署、未接执行、未推 GitHub；文件只走中枢附件。
信封：`{schema_version:1, op, input}` → `{ok:true,result}` /
`{ok:false,error:{code}}`，错误码 bad_json / bad_schema_version /
unknown_op / bad_input / internal，失败非零退出，失败回退 Python。
无网络/文件/环境/系统时间；副作用只以 clear_cache/delete_tmp/thread/
audit/stop_event 标记表示。

## 19 op
clear_bucket_cache, stream_upload, buckets_route, bucket_create_route,
bucket_delete_route, objects_route, upload_route, object_delete_route,
truncate_output, batch_create, batch_get_cancel, batch_public_view,
run_batch, batch_exec_route, batch_get_route, batch_cancel_route,
batch_import_fallback, object_batch_body_defaults, object_batch_constants

## 关键顺序（按规格）
- clear_bucket_cache：profile None 全清，否则删 key[0]==profile
  （cache 键 [profile, region] 列表表示）。
- stream_upload：逐 chunk total+=len，total>limit 抛
  「上传文件超过 {limit//1048576}MB 上限」删 tmp；空 chunk 停；
  异常（error_at）删 tmp raise；成功 tmp/total。
  limit 缺 104857600、chunk_size 缺 1048576。
- buckets_route：profile_name=profile 或 default，key=[profile_name,
  cli_region]；refresh 假且 entry 真且 monotonic<expires 返回缓存；
  ValueError 400 原文、OCIError oci 标记；成功 ok/profile/buckets，
  缓存 expires=monotonic+30。
- bucket_create_route：错不 clear；成功 clear profile 或 default，
  201 ok/bucket。bucket_delete_route：成功 clear、ok/bucket_name，
  empty 原样。
- objects_route：ok/bucket_name/objects。
- upload_route：object_name=name 或 filename，空 400「对象名不能为空
  （请上传带文件名的文件，或显式传 name 参数）」；ValueError 文案含
  「超过」且「MB 上限」413 否则 400；OCIError 标记；finally tmp
  存在删；成功 201 ok/bucket_name/object_name/object，
  content_type 或 None。
- object_delete_route：ok/bucket_name/object_name，path 含斜杠原样。
- truncate_output：None 空，len≤limit 原样，否则前 limit+
  「\n…（输出过长，已截断）」，limit 缺 20000。
- batch_create：id=uuid 前 12、command、host_ids 副本、status running、
  cancel 假、results {}、created_at、stop_event 标记。
- batch_get_cancel：get 无 None；cancel 无 None，status running 才
  cancel 真+stop set，其他幂等不改。
- batch_public_view：id/command/host_ids/status/cancel_requested/
  results/created_at，去 stop_event。
- run_batch：逐 host，开始前 stop 真时所有无 result 的 pending 标
  cancelled（hostName None、exit None、stdout/stderr 空、
  error「批量任务已取消」）break；host 缺 failed
  「主机不存在（可能已被删除）」；先 running（trace 标记）再执行，
  done exit/stdout/stderr truncate error None；RemoteCommandError
  failed sanitize error。重复 host_id results 覆盖，cancel 扫描全
  host_ids。结束 status stop 真 cancelled 否则 done。
- batch_exec_route 顺序：不可用 503「批量命令不可用：tgbot 模块未
  就绪」→ confirm 假 400「批量命令需要确认：请求体须含
  confirm=true」→ host 空 400「请至少选一台主机」→ >20 400
  「一次最多选 20 台主机，收到 N 台」→ command strip 空 400
  「命令不能为空」→ blocked 400「危险命令，已拒绝执行：blocked」
  → missing 404「主机不存在：a, b」保序含重复 → 成功 create、
  audit batch_exec detail hosts=N command=前 200 repr、thread
  daemon、202 ok/batchId/status running/hosts。
- batch_get_route：None 404「批量任务不存在：id」；ok/batch
  public_view。batch_cancel_route：None 404 同上不 audit；成功
  audit batch_cancel detail batch_id=id、ok/batch。
- batch_import_fallback：成功 timeout/pattern/run 标记；ImportError
  timeout 30、RemoteCommandError=Exception、pattern/run None。
- body_defaults：CreateBucket name 必填；BatchExec host_ids[]、
  command 空、confirm 假。
- constants：cache 30、upload 100MB、chunk 1MB、batch max_hosts 20、
  output 20000、routes 如 constants op。

## 重建歧义（待老大核）
- 输入字段名与返回形态：路由决策统一 {status, body}，另带
  cached/cache_key/cache_expires、clear_cache、delete_tmp、call、
  audit、thread 标记；stream_upload 成功 {tmp,total,chunk_size}、
  失败 {error,delete_tmp,raise,total}；run_batch 返回 {batch,trace}，
  results 键名 hostName/status/exit_code/stdout/stderr/error。
- error_kind 非 ValueError 一律按 OCIError 502 `<oci_error:...>`
  标记；error_text 缺省空串。
- buckets_route entry 形态 {expires,buckets}，region 入参未用
  （key 用 cli_region 原样）；缓存命中不看 error。
- stream_upload chunk 字符串按 utf8 字节数、list 按长度、数字按
  整数长度；error_at 在处理该 chunk 前触发；limit/chunk_size
  非数字回退默认。
- batch 注册表用 list 表示，get/cancel 返回副本；cancel 后
  stop_event 标记 `<stop_event:set>`。
- run_batch hosts 为 id→name 或 id→{name}，outcomes 为
  id→{kind,exit,stdout,stderr,error}；stop_at 为开始前检查的
  下标，batch.cancel_requested 真等同 stop；failed 时
  stdout/stderr 空、exit_code None；sanitize 标记
  `<sanitized:...>`；trace 为已开始执行的 host_id 序。
- batch_exec audit repr 近似（单引号、只转义反斜杠与单引号，
  换行不转义）；command 审计用原文前 200 字符。
- batch_import_fallback 成功 timeout/pattern/run 为标记串，
  真值待核。
- constants routes method 配对为语义推导（GET/POST buckets、
  DELETE bucket、GET/POST objects、DELETE object、POST exec、
  GET batch、POST cancel），路径补全 /api/objectstorage 前缀；
  constants/defaults 键名假设。
- truncate 非字符串按 str() 近似，负 limit 按 Python 切片语义。
