# Batch66 SPEC — web/routes/dns 纯逻辑

- 规格来源：老大 2026-12-25 18:19 CST 互联规格（VERSION 3.42），合成 zone/IP/邮箱，凭据只传有无（token/key presence+space flags），不部署、不接执行、不推 GitHub。
- 协议：stdin 一行 JSON `{"schema_version":1,"op":...,"input":{...}}`，stdout `{"ok":true,"result":...}`；错误码 bad_json / bad_schema_version / unknown_op / bad_input / internal，失败非零退出，Python 侧回退原实现。
- 18 op：dns_import_fallbacks / valid_cf_id / invalid_cf_id / get_cf_client / cf_error_response / bound_by_ip / get_credentials_route / save_credentials_route / delete_credentials_route / extract_credentials_route / list_zones_route / list_records_route / create_record_route / update_record_route / delete_record_route / set_proxied_route / dns_body_defaults / dns_constants。
- 纯逻辑：无网络/文件/环境/系统时间；副作用只以 status/body/call/log/warning 标记表示。

## 语义要点

- valid_cf_id：str 且 `^[0-9a-f]{32}$` fullmatch（大写不认、不 strip）；invalid_cf_id 400「无效的 Zone 或记录 ID」不回显。
- get_cf_client：configured 优先，client 缺 CFError「Cloudflare 客户端未就绪」kind config，否则 client 标记。
- cf_error_response：config/auth 502「Cloudflare 未配置或认证失败」，not_found 404「DNS 记录或 Zone 不存在」，rate_limit 429「Cloudflare 请求过于频繁，请稍后再试」，其他 502「Cloudflare 调用失败」。
- bound_by_ip：缺函数或任一异常 warning 空；ip/name 都真且 ip 未有才入，首胜；ip 取 ip/public_ip/public-ip，name 取 name/display-name。
- get_credentials：resolve 缺 ok/configured 假/source/auth/email None；否则 configured=source 非 None，auth=source 真时 token_present→token 否则 api_key，email 真取 masked 否则 None。凭据值不入。
- save_credentials：validate 缺 502「凭据管理模块未就绪」；token 模式 strip 后空/带空格 400「Token 不能为空也不能带空格」，validate(token 有无,空,空)；key 模式空/空格 400「Key 不能为空也不能带空格」，email strip、valid 缺/假 400「邮箱格式不对」，validate(空,key 有无,email)；ok 假 502「凭据校验没通过（无效或权限不足），没有保存」；成功 ok/zones/source file。顺序如规格。
- delete_credentials：resolve/clear 任一缺 502 同上；source 非 file 400「没有已保存的凭据文件」+ oci_config 后缀「（当前用的是 OCI 配置文件 ~/oci_config 里的凭据）」否则环境变量后缀；clear ok。
- extract_credentials：extract/validate 缺 502 凭据模块，ip/host 函数缺 502「提取功能未就绪」；get client/ip 任一异常 log 502「查不到该实例的公网 IP，请稍后再试」；ip 假 400「该实例没有公网 IP」；host None 502「未配置守护 SSH 密钥，面板连不上该服务器」；extract error warning 502「提取凭据失败，请稍后再试」不回显；validate(空,key 有无,email)，ok 假 502「提取到的凭据校验没通过（可能已失效），没有保存」；成功 ok/zones/source file/email_masked。顺序如规格。
- list_zones：CFError 走 cf_error，成功 ok/zones。
- list_records：zone 非法 invalid；Value invalid，CF cf；records 或 []，dict type upper A 时 bound[content strip] 查否则 None，dict 加 bound_instance，非 dict 原样；ok/zone_id/records。
- create/update_record：ID 非法 invalid；call 标记 zone/type/name/content/proxied/ttl（update 另 record_id）；Value invalid，CF cf；ok/zone_id/record。
- delete_record：ID 非法 invalid；ok/zone_id/record_id/deleted 真。set_proxied：ID 非法 invalid；ok/zone_id/record。
- import_fallbacks：instance/network 缺 None；cloudflare 缺 client None、Error kind 默认 api；cf_config 六项 None；extract 三项 None。标记表示。

## 重建歧义（待老大核）

- 输入字段名与返回形态：路由统一 {status,body} 带 call/log/warning 标记；get_cf_client 返回 {client,error,kind} 无 status；cf_error body 带 kind 原样透传；bound_by_ip 返回 {bound,warning}，ip/name 只认字符串真值。
- body 字段名假设：mode/token_present/key_present/token_has_space/key_has_space/email（space flags body 优先、顶层兜底）；extract body instance_id/profile/region，key_present/email/masked 顶层；mode 非 token 一律走 key 分支。
- import_fallbacks 函数名清单为推导：cf_config 六项 get_configured_client/resolve_credentials/save_credentials/clear_credentials/validate_credentials/mask_email，extract 三项 extract_credentials/get_instance_public_ip/ssh_host_present；import flag 缺省/null 按可用，*_present/available 缺键按可用、显式 null 按缺失。
- error_stage 阶段枚举：records 类 value/cf，extract client/ip/client_error/ip_error，未知 stage 按无 stage；list_zones kind 真值触发 cf_error。
- get_credentials source 空串 configured 真、auth None；email 真但 masked 缺为 null。
- delete_credentials source 非 file/oci_config（含 null）一律环境变量后缀。
- extract host_present_result 假（非 null）继续执行；public_ip 只判真值不验格式。
- list_records records 非 list 真值返回 []；bound 非 dict 按 {}；content 非字符串 bound_instance null；type upper Unicode 近似（Rust to_uppercase）。
- record body proxied bool 化、ttl 缺省 1（null 保留）；body_defaults credentials 以 token_present/key_present 表示有无；constants routes 路径/method 为语义推导（/api/dns/...）。
