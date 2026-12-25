# SPEC — batch53 web/routes/security_guard+plans+settings 纯逻辑（VERSION 3.42）

规格来源：老大互联规格（2026-12-25 17:41 CST），合成实例/profile/代理。
影子池：未部署、未接执行、未推 GitHub；文件只走中枢附件。
信封：`{schema_version:1, op, input}` → `{ok:true,result}` / `{ok:false,error:{code}}`，
错误码 bad_json / bad_schema_version / unknown_op / bad_input / internal，失败非零退出，
失败回退 Python。无网络/文件/环境/系统时间；副作用只以 call/refresh/check 标记表示。

## 14 op
install_error, guard_status, guard_install, plans_list, plan_create,
plan_delete, plan_toggle, proxy_file, proxy_status, proxy_set,
proxy_get_route, proxy_set_route, route_body_defaults, route_constants

## 关键顺序（按规格）
- guard_status/install：instance_id strip 空先 400（文案各异）；下游 error 走
  install_error 502；status 成功 ok 合并 result，profile 或 None、region 原样，
  instance_id 传原值不 strip；install 未 confirmed 只 preview
  （ok + needs_confirm + preview），confirmed 才 install 合并 result。
- install_error：502，extra 只含真值 log_tail/checks。
- plan_create：12 字段原样传（enabled 缺省真）；ValueError 400 原文不刷新；
  成功 refresh + 201。plan_delete/toggle：不存在 404「抢机计划不存在：id」
  不刷新；成功 refresh。
- proxy_status：env strip 后 scheme 合法优先 env；否则 file；否则 none。
- proxy_set：strip；scheme 不符 ValueError 文案；真值才 blocked 检查
  （allow_loopback 真、fail_closed 真），blocked 拒绝文案；写 {proxy}
  原子 600（384），空清除不删文件。
- proxy_set_route：ValueError 400 原文；成功 message，source=env 追加
  MBOT_OCI_PROXY 优先级提示；body ok/proxy 或 None/source/effectiveProxy/message。

## 重建歧义（待老大核原文）
- 输入字段名与返回形态假设：路由决策统一 `{status, body}`，guard/plan 另带
  `call`（下游调用参数标记，缺 id 时 None）、plan 带 `refresh`；
  proxy_set 失败返回 `[false, msg]`、成功返回决策 dict（含 file/content/
  atomic/chmod/clear/check）。
- guard preview 形态假设 body `{ok, needs_confirm, preview}`（未与 preview
  dict 合并）；result 合并时 ok 强制真（result 自带 ok:false 被覆盖）。
- error 输入形态假设：字符串或 `{message, log_tail, checks}` dict。
- plan_create body 缺字段按 None、enabled 缺省真（body_defaults 推导）；
  plan_toggle 的 enabled 只进 call 标记。
- proxy_status file_proxy 原样返回不 strip、不验 scheme；env scheme 大小写
  敏感（大写 HTTP:// 不合法）；proxy_set_route 的 proxy 先 strip 再或 None。
- proxy_file data_dir 空/None 时只返回文件名（Path 语义近似）。
- route_constants 的 method/path 配对为推导（规格 methods 序列
  GET POST DELETE POST GET POST 与 8 个端点无法一一对应，按语义配对：
  status GET、install POST、plans GET+POST、{plan_id} DELETE、toggle POST、
  oci-proxy GET+POST）；constants/defaults 键名假设。
- 数值/真值按 Python 语义近似；非字符串 instance_id/proxy 按 str() 近似。
