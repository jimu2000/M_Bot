# Batch62 SPEC — web/routes/console_rescue 纯逻辑

规格来源：老大 2026-12-25 18:08 CST 互联规格（VERSION 3.42），合成实例/会话。
统一标准：schema_version=1 信封、op 分工、错误码
bad_json/bad_schema_version/unknown_op/bad_input/internal、失败非零退出、
失败回退 Python；纯逻辑不碰网络/文件/环境/系统时间，副作用只以标记表示。
未部署、未接执行、未推 GitHub；包走中枢附件。

## op（17）

terminal_url / driver_send / driver_read / console_factory /
register_run / get_run / run_summary / cleanup_connection /
console_open_route / auto_start_route / auto_list_route /
auto_status_route / auto_confirm_route / auto_manual_route /
auto_stop_route / console_body_defaults / console_constants

## 关键语义

- terminal_url：session 原样拼入，instance 与 label「串行控制台」按
  quote(safe="/") 百分号编码（UTF-8，未保留字符 A-Za-z0-9_.-~ 与 /）。
- driver_send：entry 缺失 RuntimeError「控制台会话已关闭」；driver_read
  snapshot 假值回空串。
- console_factory：conn_str 缺失 ValueError「控制台连接未返回连接串」；
  成功给 parse(host/port/conn_str/instance_id)、create(key_path 标记/
  creator)、driver(session_id/connection_id) 三段标记。
- register_run：len>=50 时 finished(done/failed/stopped) 按 updated_at
  升序删前 len-50+1 个（不足全删），再入表覆盖同 run_id（原位替换）。
- get_run：缺 404「救砖轮次不存在：run_id」，creator 不等 403
  「该救砖轮次属于其他用户」。
- run_summary：run_id/instance_id/status/current_step/terminal_url/
  created_at/updated_at 七字段。
- cleanup_connection：cli 缺或 connection.id 缺跳过；delete 异常只
  warning 标记不抛。
- console_open_route：confirm 假 400；resolve/create/parse ValueError
  cleanup+400，OCIError 不 cleanup+502 oci 标记；conn_str 缺 cleanup+
  502「控制台连接未返回连接串」；session hostkey cleanup+409 标记，
  auth cleanup+401 RSA 私钥文案，ssh/os cleanup+502
  「串行控制台连接失败：exc」，其他 cleanup 后 raise 标记；成功 log
  标记 + ok/session_id/instance_id/connection_id/terminal_url，
  绝不 cleanup。顺序如规格。
- auto_start_route：resolve/run ValueError 400、OCI 标记；register +
  thread daemon 名 console-rescue-{run_id 前 8} + background 异常 log
  标记；body ok/run_id 合并 status。
- auto_list_route：creator 相等过滤，updated_at 降序稳定，summary 列表。
- auto_status/stop：get_run 错误原样；stop 带 stop 标记。
- auto_confirm/manual：confirm_result 假 409「轮次当前不在步骤 step 的
  确认门/手动等待上（状态 status，当前步 current）」；成功 ok/run_id/
  step（confirm 另 confirmed bool）合并 status。
- body_defaults：Open instance 必填 confirm 假；Start instance 必填
  arch/tftp None；Confirm step 必填 confirm 假；Manual step 必填。
- constants：max_runs 50、finished 三态、routes 七条。

## 重建歧义（待老大核）

- 输入字段名与返回形态：路由统一 {status,body} 带 cleanup/log/thread/
  stop/register 标记；get_run 成功 {status:200,run}；factory 三段标记
  键名、key_path `<key_path>` 标记串假设。
- error_stage 阶段枚举 resolve/create/parse/session × value/oci/auth/
  ssh/hostkey/other 与 run_value/run_oci；未知 stage 按无 stage 处理
  （仍查 conn_str）；hostkey 状态取 409、code host_key_error、oci 502
  `<oci_error:...>` 标记串假设。
- terminal_url session/instance 非字符串按 Python str() 近似（None→
  "None"）；quote safe="/" 近似。
- register_run runs 列表表示、覆盖原位替换；updated_at 数字/ISO 字符串
  混合排序近似（数字在前）。
- status 合并顺序 {ok:true, **status, 显式字段}，显式字段覆盖；
  auto_start background_error_log 标记假设。
- constants routes 路径 /api/console-rescue/... 与 method 为语义推导；
  body_defaults required 清单与键名假设。
