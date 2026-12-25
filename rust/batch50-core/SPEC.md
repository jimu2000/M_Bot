# batch50 SPEC — web/app + telegram_notify 纯逻辑（VERSION 3.42）

规格来源：老大互联规格一条（2026-12-25 17:30 CST），合成 host，
telegram token 只传有无（token_present），绝不传 token 值。
影子池：未部署、未接执行、未推 GitHub，文件只走中枢附件。

## 信封

stdin 单个 JSON：`{"schema_version":1,"op":...,"input":{...}}`；
stdout `{"ok":true,"result":...}`，失败 `{"ok":false,"error":{"code":...}}`
且非零退出。错误码：bad_json / bad_schema_version / unknown_op /
bad_input / internal（internal 预留，本批不产生）。Python 失败回退原实现。

## op 清单（12）

security_headers、csrf_check、http_error_envelope、validation_envelope、
startup_decision、static_decision、router_order、app_meta、
telegram_request、telegram_send_decision、telegram_broadcast_count、
app_constants。列项全做；telegram_request 为规格里 url 形态/payload/
timeout 的独立 op（规格未单独命名，假设拆分，待老大核）。

## 关键语义

- security_headers：CSP script-src 'self' + iooc + clarity 两域，
  connect-src 'self' + iooc；matomo_url 真时 rstrip('/') 后两处追加。
  其余指令与三头（DENY/nosniff/no-referrer）按规格原文。
- csrf_check：非 /api/ 或非写方法通过；四豁免路径本身或子路径通过；
  origin/referer strip 皆空时 require_origin 真 403 csrf_origin
  「缺少 Origin/Referer，请求已拒绝」，否则 [true,"warn_missing_origin"]；
  逐个非空 netloc 不等 403 csrf_origin「跨站请求已拒绝」；
  session 缺失通过；token 无效 403 csrf_token
  「缺少有效的 CSRF token，请刷新页面重试」。
- http_error_envelope：{status, content:{ok:false,error:detail[,code]}}，
  code 真才加。
- validation_envelope：422，details 为 "loc点连接: msg" 分号空格连接，
  loc/msg 缺为空；failed 或无 details 时 details=「请求参数错误」，
  error 恒为「请求参数错误：{details}」（failed 时出现重复措辞，按规格）。
- startup_decision：hash 缺失 [false, 拒绝启动文案原文]；否则
  {ok,warnings（panel_url 空 missing_panel_url）,start 按开关,
  shutdown 固定 plan/inspect/prewarm 顺序}。
- static_decision：static mount_no_cache/warn_missing 标记；
  robots "User-agent: *\nDisallow: /\n"；favicon file 或 [404,"not found"]。
- router_order：31 路由原序 + 容错 ssh/console_rescue/tftp/sftp。
  app_meta：title M_Bot Web 面板、version 1.2.0、docs/redoc/openapi 均 None。
- telegram_request：token 缺失 None；否则 url 形态
  https://api.telegram.org/bot<token>/sendMessage（占位符，无真 token）、
  timeout 缺省 10、payload {chat_id,text}。
- telegram_send_decision：token 缺/chat_id None/text 空/allowed 假/
  status 非 200 均假；否则 bool(json_is_dict 且 json_ok)。
- telegram_broadcast_count：token 缺或 ids 空为 0；ids sorted 后
  results 按排序后顺序对齐计数（假设，待老大核）。
- app_constants：csrf_exempt 四路径、write_methods 四、
  telegram_base、telegram_timeout 10。

## 重建歧义（待老大核）

- 输入字段名与返回形态（[true]/[false,status,code,msg]/
  warn_missing_origin/missing_panel_url/mount_no_cache 等标记串、
  startup/static/constants 键名）为假设。
- csrf 豁免全路径按 /api/auth/login、/api/auth/telegram/send-code、
  /api/auth/telegram/verify、/api/auth/magic-login 假设；
  method 做 upper 后比较（小写 post 也算写方法）。
- urlparse netloc 手写近似：scheme://authority 或 //authority，
  无 scheme 的 host/path netloc 为空；userinfo/port 原样保留在 netloc。
- validation loc 非 list 时按单元素、假值按空；loc 元素 str() 近似
  （dict 等复合值 Rust 侧为 JSON 串，与 Python repr 不同）。
- telegram_broadcast results 对齐口径、chat_id=0 视为有效、
  timeout=0 回退 10，均为按规格字面假设。
- 数值/真值按 Python 语义近似（bool、空串、空容器为假）。
