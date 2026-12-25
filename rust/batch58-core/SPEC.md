# batch58 SPEC — web/routes/bind_domain (VERSION 3.42)

规格来源：老大 2026-12-25 17:55 CST 规格（公开版 VERSION 3.42），合成实例/zone/IP/域名。
统一标准：schema_version=1 信封、op 分工、错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal、
失败非零退出、失败回退 Python。纯逻辑：无网络/文件/环境/系统时间，解析结果与错误均为输入。
仅依赖 serde_json 1.0.157 (preserve_order, crates.io, MIT OR Apache-2.0) + std，见 DEPENDENCIES.md。

## Ops（10）
valid_instance_id, get_client_decision, bind_route, conflict_response,
bindings_route, unbind_route, sync_route, bind_import_fallback,
bind_body_defaults, bind_constants

## 关键语义
- valid_instance_id: ^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$，None/空/非 str 假。
- get_client: configured 真用它；fallback 缺 CloudflareError
  「Cloudflare 客户端未就绪」kind=config；否则 fallback。
- bind 顺序：instance invalid 400「instance_id 格式不对」→ zone invalid
  invalid_cf 标记 → resolve ValueError 400 原文 / OCIError 标记 →
  public_ip 假 400「该实例没有公网 IP，无法绑定域名」→ sub 假 400
  「二级域名格式不对：只允许字母、数字、-、_、.，或单独一个 @」→
  client/zone CFError 标记 → zone name 假 404「Zone 不存在」→ fqdn build
  （@ 为 zone 名，否则 sub.zone_name）→ bind CFError 标记 →
  action=exists_conflict 409 冲突响应 → 成功 ok
  instance_id/fqdn/ip/action/record/zone_name。
- conflict: 409「{fqdn} 已有一条 A 记录指向 {content}，确认覆盖后可更新」，
  extra exists 真、fqdn、existing=record、zone_name；record 缺 content 为 None。
- bindings: payload 非 dict 原样透传；base ok/profile/region；
  CFError config→cf_status=not_configured「Cloudflare 凭据未配置，查不到绑定关系
  （不是未绑定），请先在 DNS 管理页配置凭据」；auth→「Cloudflare 认证失败，
  查不到绑定关系（不是未绑定），请在 DNS 管理页检查凭据」；rate_limit→
  「Cloudflare 请求过于频繁，绑定关系暂查不到，请稍后再试」；其他→
  「Cloudflare 查询失败，绑定关系未知（不是未绑定）」。错误 body=base+
  cf_status/warning/warnings[warning]/zones_total=0/zones_scanned=0/
  bindings=[{instance,domains:[]}]，header Cache-Control: no-store；
  成功 warnings 或 []、cf_status partial（有 warnings）/ok、warning 首个/None、
  zones get 缺 0、bindings 或 []、header 同。
- unbind 顺序：confirm 假 400「解绑需要二次确认：确认后带 confirm=true
  再请求」extra needs_confirm 真 → id invalid invalid_cf → expected 任缺 400
  「解绑须带 expected_fqdn 与 expected_content 回查核对」→ resolve
  ValueError 400/OCIError 标记 → safe ValueError 404「要解绑的 A 记录
  不存在或已变化（可能已解绑），未删除」→ CFError 标记 → 成功 ok
  zone_id/record_id/fqdn=target.name/deleted 真。
- sync 顺序：instance invalid 400 → old_ip strip 后严格 IPv4（前导零非法），
  非法 400「old_ip 不是合法 IPv4 地址」→ resolve/ip 错同 bind →
  public 假 400「该实例没有公网 IP，无法同步域名」→ old==public 400
  「old_ip 与当前公网 IP 相同，无需同步」→ sync 后 clear cache 标记；
  failed 非空 502「绑定域名同步仍失败：{name}：{error}；...」extra dns_sync；
  成功 ok instance_id/ip/dns_sync。
- import_fallback: configured 缺 configured_client=None；clouds 缺
  get_client=None、CloudflareError kind 缺省 api。
- body_defaults: Bind zone_id/subdomain 必填、overwrite 假；Sync old_ip
  必填；Unbind confirm 假、expected/profile/region None。
- constants: instance regex；routes POST bind-domain、GET bindings、
  DELETE bindings/{zone_id}/{record_id}、POST sync-domain-dns；
  list state=all、refresh 假。

## 重建歧义（待老大核原文）
- 输入字段名与返回形态为设计假设：路由决策统一 {status,body}，带
  passthrough/headers/clear_cache 标记；error_kind 阶段枚举
  resolve_value/resolve_oci/client_cf/zone_cf/bind_cf（bind）、
  resolve_value/resolve_oci/safe_value/cf（unbind）；invalid_cf/oci/cf
  错误为标记串 <invalid_cf_id>/<oci_error:...>/<cf_error:...>（cf 带 kind）。
- bind 新增 fqdn 输入（真时直接用，假时按 sub/subdomain+zone_name 拼）；
  zone 可为 {name} dict 或字符串；zone_valid/sub_ok 缺省真。
- bindings payload 形态 {profile,region,instances}，instances 独立输入
  优先、缺时取 payload.instances；error 时 bindings 每项
  {instance,domains:[]}；cf_status auth/rate_limit/other 取值
  auth_error/rate_limit/error 为假设；非 dict payload 透传带 passthrough 标记。
- sync dns_sync 可为 {failed:[{name,error}]} dict 或 failed 列表；
  IPv4 按 ipaddress 语义近似（严格四段十进制、无前导零、strip）。
- conflict content 缺失时文案中为 None（Python %s 语义）。
- import_fallback 成功值为标记串；body_defaults required 清单与
  constants 键名/list_state/list_refresh 为假设，sync 路由路径
  /api/instances/{instance_id}/sync-domain-dns 为语义推导。
