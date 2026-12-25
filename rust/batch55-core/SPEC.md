# SPEC — batch55 web/routes/gfw+hosts 纯逻辑（VERSION 3.42）

规格来源：老大互联规格（2026-12-25 17:46 CST），合成 Key/IP/host，
密码字段只验丢弃。影子池：未部署、未接执行、未推 GitHub；文件只走中枢附件。
信封：`{schema_version:1, op, input}` → `{ok:true,result}` / `{ok:false,error:{code}}`，
错误码 bad_json / bad_schema_version / unknown_op / bad_input / internal，
失败非零退出，失败回退 Python。无网络/文件/环境/系统时间；
副作用只以 actions/cfg/call/save 标记表示。

## 19 op
notify_chat_id, check_summary, gfw_status, gfw_key_route, gfw_instances,
gfw_toggle, gfw_check_now, hosts_file, load_hosts, clean_host, validate_host,
get_host_record, create_host, update_host, delete_host, mark_used,
hosts_routes, gfw_hosts_body_defaults, gfw_hosts_constants

## 关键顺序（按规格）
- notify_chat_id：bark_chat_id 真用它，否则 allowed_ids 首个，空 None。
- check_summary：token/chat 缺不通知不跑；results 空标题「🛡️ GFW 检查」+
  没有可检查的实例文案；否则「🛡️ GFW 检查完成」逐行
  healthy ✅/recovered 🔁/exhausted ⚠️/unknown ❓/error ❌/其他 ⏭️，
  name=name 或 instance_id 或 ?，group=gfw-check。
- gfw_status：ok/configured/key_masked/enabled(cfg.enabled 或 {})/
  last_check(或 {})/interval_minutes。
- gfw_key_route：strip 后 len<8 或任一空白 400「API Key 格式不正确
  （太短或含有空白字符）。」；成功 set 标记 + ok/key_masked。
- gfw_instances：ValueError 400 原文、其他异常 oci_error 标记；
  只留 lifecycle-state=RUNNING 且 public-ip 真，字段
  id/display-name/shape/public-ip；profile 默认 DEFAULT、region 原样。
- gfw_toggle：instance_id 假 400「缺少 instance_id。」不 strip；
  profile/region/name/ip 或 None；返回 ok/enabled bool。
- gfw_check_now：未 configured 400「还没设置 RIPE Atlas API Key。」；
  无开启实例 400「还没开启任何实例的监控。」；成功 thread daemon 标记
  ok/started 真。
- load_hosts：OSError/ValueError 或非 list 空，否则原样。
- clean_host：只 name/host/port/username/auth_type/key_path/tags/notes，
  password 丢弃，字段表序。
- validate_host 顺序：name strip 空 → host 空 → port（缺 22，非 int 或
  不在 1..65535，bool 是 int 子类 True=1 合法）→ auth_type（缺 password，
  只能 password/key）→ key 时 key_path strip 空报错；password 时
  pop key_path。文案原文，repr 近似。
- create_host：clean + setdefault port22/username root/auth_type password/
  tags[]/notes 空，validate 后 id=uuid 前 12、last_used None 再 update
  cleaned，append+save。
- update_host：clean，首个 id 匹配 merged validate；validate 只改 merged，
  host update cleaned——auth_type 改 password 且未传 key_path 时旧
  key_path 保留；无匹配 None。
- delete_host：kept id!=，重复全删，长度不变不 save。
- mark_used：首个匹配 last_used=now_iso（UTC isoformat seconds 输入）+save。
- hosts_routes：GET ok hosts；POST ValueError 400、成功 201 ok host；
  PUT ValueError 400、host None 404「主机不存在：id」、成功 ok host；
  DELETE 假 404 同上、真 ok host_id。

## 重建歧义（待老大核原文）
- 输入字段名与返回形态假设：路由决策统一 `{status, body}`（gfw_key/
  check_now 带 actions、toggle 带更新后 cfg 与 call 标记）；
  check_summary 返回 `{run, notify}`；create/update 返回
  `[ok, host或msg或None, hosts, save]`，delete `[deleted, kept, save]`，
  mark_used `[ok, hosts, save]`，validate `[true, cleaned]`/`[false, msg]`。
- gfw_toggle：cfg.enabled[instance_id]=bool(enabled) 后返回该值假设；
  instance_id 非字符串时 enabled 键按 str() 近似。
- gfw_instances：lifecycle 字段名按 `lifecycle-state` 假设；非
  ValueError 异常按 502 + `<oci_error:...>` 标记；profile 空串也回
  DEFAULT。
- gfw_check_now：enabled 输入可为 dict（任一值真）/list/bool 假设。
- check_summary：detail/ip 缺省空串、changes 缺省 0（显式 None 显示
  None）；results 非 list 按空。
- hosts：name/host/key_path 非字符串按空串校验；clean_host 只保留
  出现的字段、按字段表序；validate 保留输入其余字段与顺序；
  repr 字符串单引号近似（不处理全部转义）；hosts_routes DELETE 成功
  键名 host_id、未知 kind 按 404「未知主机操作」假设。
- constants 的 method/path 配对为语义推导（gfw status/instances GET、
  key/toggle/check-now POST、hosts GET+POST、{host_id} PUT+DELETE）；
  constants/defaults 键名假设。
- 数值/真值按 Python 语义近似；key 长度按字符数、Unicode isspace
  近似（Rust is_whitespace）。
