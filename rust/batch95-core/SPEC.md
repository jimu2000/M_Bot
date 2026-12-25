# Batch95 SPEC — handlers_extra 后段二 域名/DNS 前段（VERSION 3.52, zh）

规格来源：老大 2026-12-25 20:16 CST 互联规格（handlers_extra 后段二），公开版 VERSION 3.52。
纯逻辑影子池：不部署、不接执行、不推 GitHub；文件只走中枢附件。

## 信封
- stdin/stdout JSON，`schema_version=1`，op 分发，input 为对象。
- 错误码：bad_json / bad_schema_version / unknown_op / bad_input / internal；失败非零退出，Python 侧回退原实现。
- stdin 上限 1MiB。无网络/文件/环境/系统时间/unsafe；副作用只以 calls/logs/text/keyboard/store/pending/bound 标记表示。
- 合成域名/记录/实例，IP 全为文档段（203.0.113.x、2001:db8::）；凭据只传存在性（token_present/email_present/guard_host），邮箱只传脱敏 masked，key/token 不回显。

## Ops（28）
cf_client_state, fmt_cf_status, fmt_cf_error, fmt_domain_zones,
fmt_domain_record_line, bound_map_from_instances, bound_map_cached,
ensure_bound_cached, fmt_domain_records, resolve_zone_name, handle_domain,
dns_hint, validate_dns_name, validate_dns_content, dns_add_summary,
show_domain_records, stored_domain_records, dns_add_do, dns_delete_pick,
dns_delete_confirm, dns_delete_do, dns_add_name_input,
dns_add_content_input, domain_callback, delete_secret_message,
cf_extract_pick, cf_extract_run, cf_callback。

## 要点
- cf_client_state：configured→configured；否则 fallback→fallback；否则 config 未就绪。
- fmt_cf_status：resolve 缺失未就绪；token/email 皆无未配置手动提取；mode token/key；source file/oci_config/env/其他；masked 邮箱；file 回落说明。
- fmt_cf_error：config/auth/not_found/rate_limit/其他五档。
- zones：空文案、计数、status 非 active 括号、name 缺省 ?、按钮提示。
- record_line：type/name/content 缺省 ?，proxied 🟠，bound 🔗。
- bound_map：跳过 TERMINATED/TERMINATING（upper），public-ip/public_ip 真值，name 或 id 或 ?。
- ensure_cached：cached 真直接 True；list/attach 错 log 后 False；否则 store。
- fmt_records：空、计数、limit 截断、A bound 计数与汇总、超 limit 未显示。
- resolve_zone_name：zone id 命中 name，否则 record zone_name，否则 zone_id。
- handle_domain：config/auth 错误带添加凭据键盘；其他 CF 错误 fmt；普通错误 ❌；成功存 domain_zones。
- validate_name：@ 合法；空/>253、-/ . 开头、. 结尾、字符集、label 规则。
- validate_content：空拒绝；A IPv4、AAAA IPv6（手写校验，含 :: 与内嵌 IPv4）；CNAME/MX 去尾点域名；其他放行。
- add_summary：@ 根域名、type/content、TTL 自动代理关闭面板说明。
- show/stored/add_do/delete_pick/delete_confirm/delete_do：CF/普通错误分流、store、ensure bound、bound/非 A/AAAA warning、负索引按 Python。
- add_name/content_input：draft 过期、校验失败 pending 重提示、成功 pending/summary confirm。
- domain_callback：back/zone3/add3/add confirm4/addtype4（DNS_ADD_TYPES 校验）/delpick3/del4/del yes5/其他参数错误。
- delete_secret：无消息 None；删除标记；错误吞并 log。
- cf_extract_pick/run：list/attach 错、RUNNING+public-ip、空换菜单、存 hosts、1.sh 提取、guard 密钥、validate 失败、masked ✅ zones。
- cf_callback：cancel/manage/add token|key pending/delete yes（file 来源不清）/delete 确认/extract 未就绪·pick·run/其他参数。

## 重建歧义（待老大核）
- 输入字段名与返回形态：helper 扁平 dict 带 ok、键盘 `[[{text,callback_data}]]`、calls/logs/store/pending/bound 标记、value op 返回 {value,...}。
- error_kind 枚举 config/auth/not_found/rate_limit/other；未知 kind 按 CF 通用错误；普通 error 走 ❌ 文案。
- RECORD_LIMIT 缺省 30（limit 输入覆盖）；DNS_ADD_TYPES = A/AAAA/CNAME/TXT/MX。
- 回调数据形态假设：dom:back/zone/add/add:confirm/addtype/delpick/del/del:yes；cf:cancel/manage/add/delete/extract:pick/extract:run。
- stored 形态：{zone_id,records} 或 zone_id→records 映射；bound 形态 dict ip→name（bool/list 亦接受）。
- draft 字段 zone_id/type/name/content；hosts {id,name,ip}；extract {error}；validate/extract_ready 缺省真。
- cf status 文案、source 标签、file 回落说明、masked 展示为重建近似。
- validate_name 字符集含 _ *，label 不以 - 开头/结尾；MX 不含优先级；IPv4 前导零拒绝；strip/upper/contains/format 近似。
