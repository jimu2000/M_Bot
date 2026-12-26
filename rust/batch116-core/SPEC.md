# Batch116 SPEC — clouds/cloudflare 纯逻辑（VERSION 3.56, zh）

规格来源：老大 2026-12-25 圈定规格（clouds/cloudflare，合成 zone/记录，凭据只传存在性，时间作输入）。Python 规格 `batch116_pure_spec.py` 为差分基准，Rust 镜像同构。影子池，未部署、未接执行、未推 GitHub。

## 接口
- stdin/stdout JSON，`schema_version=1` 信封，op 分发，错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，失败非零退出，stdin 1MiB 上限，失败回退 Python。
- 22 op：cloudflare_constants/validate_cf_id/safe_cf_path/cf_api_path/cloudflare_error/cloudflare_client_init/cf_http_client/cf_request/parse_cf_response/list_cf_paged/list_cf_zones/get_cf_zone/list_cf_records/create_cf_record/update_cf_record/delete_cf_record/set_cf_proxied/validate_cf_fields/close_cf_client/get_cf_client/public_addresses/ssl_expiry
- 纯逻辑：无网络/文件/环境/系统时间/unsafe；副作用只以 calls 标记表示；凭据/token 只传存在性，header 只回名称不回值。

## 规则要点
- 常量：api v4、timeout 30、per_page 50、ssl timeout 10、env 名、ID 32 位小写 hex、path 白名单（zones / zones/{zone_id} / zones/{zone_id}/dns_records / zones/{zone_id}/dns_records/{record_id}）、types A/AAAA/CNAME/TXT/MX/NS/SRV/CAA、not-found codes 7000/7003/7007/7008。
- validate_id/safe_path/api_path：非 str/格式错 ValueError 且不回显原值；模板 ids 全验。
- error 默认 kind=api、retry_after=None；client_init env fallback、token 优先 Bearer、key+email X-Auth、缺失 config 错、timeout 缺省 30、lazy http_client=None。
- request：path 先验、拼 full URL、HTTPError→network、结果走 parse。
- parse_response：429→rate_limit 带 Retry-After；JSON 错 payload={}；success 取 result/result_info；错误文案取 errors 首条否则 text[:500]；401/403→auth；404 或 code 命中→not_found；其余 api。
- list_paged：page/per_page=50 逐页 GET、result extend、total_pages/空页停。
- zones 字段 id/name/status/paused/name_servers（缺省 []）；records 字段 8 个；create/update POST/PUT json 含 proxied/ttl；delete 回 True；set_proxied 先 GET existing 再 PUT，ttl 缺省 1。
- validate_fields：type 白名单（错误文案 sorted 列全）、name/content strip 非空。
- public_addresses：空/斜杠/@/前导 - → api 错；gaierror/空 → network；任一 loopback/private/link-local/multicast/reserved/unspecified → network。
- ssl_expiry：port 须 int 1-65535 否则 api 错；先 public 校验；connect timeout 10、wrap SNI；OSError/SSL → network；notAfter 缺/格式错 → api；UTC 到期与 days_left（now 作输入）。

## 重建歧义（待老大核原文）
- 输入字段名与返回形态（helper 扁平 dict 带 ok、calls 标记、error 对象 message/kind/retry_after、ValueError 以 error_type+message 表示）。
- error_stage 枚举 http/json/network/ssl/other（另 gaierror/os 子阶段），未知 stage 落成功路径（显式匹配的阶段除外）；error 字符串模拟已抛错。
- env 名假设 CF_API_TOKEN/CF_API_KEY/CF_EMAIL；429 kind 假设 rate_limit、缺凭据 kind 假设 config、httpx 缺失文案假设；header 只回名称。
- path 白名单四形假设、可选前导 / 归一化、query/空格/大写 ID 拒绝；api_path 模板须在白名单内、extra ids 一并校验。
- records 8 字段假设 id/type/name/content/proxied/ttl/zone_id/created_on；ttl 只验正整数；proxied 恒写入 body。
- IP 非公网判定按 ipaddress 语义近似（文档段/CGNAT 例外/::ffff 映射 reserved 等细节见规格）；域名标签校验近似。
- notAfter 接受 cert 格式与 ISO8601、now 接受 epoch/ISO、days_left 向下取整（负数远离零）；strip/lower 近似，长度按 Unicode 码点计（text 截 500），数值位接受数字字符串（port 除外，须真 int）。
