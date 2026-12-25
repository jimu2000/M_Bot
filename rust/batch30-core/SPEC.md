# batch30 SPEC — oci/email 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联对话规格（公开版 VERSION 3.42），夹具全 example 域名合成。
统一标准：schema_version=1 信封、五错误码（bad_json/bad_schema_version/unknown_op/bad_input/internal）、失败非零退出、失败回退 Python；纯逻辑无网络/文件/环境/时间；依赖仅 serde_json。

## ops
- `extract_list {result}` → list
- `is_valid_email {email}` → bool
- `is_valid_domain {name}` → bool
- `simplify_sender {item}` / `simplify_domain {item}` / `simplify_dkim {item}` → 字段子集 dict（缺失 None）
- `active_dkim {domain, dkims}` → dkim dict 或 None
- `dns_records {domain_name, dkim}` → 记录 dict 列表
- `smtp_host {region}` → [bool, host|错误文案]
- `ensure_dkim_decision {domain_state, dkims}` → [bool, dkim|None|文案, created?]

## 重建歧义（待老大核原文）
1. dns_records 记录字段名假设 {type,name,content,purpose,required}；domain 为空时 DKIM 记录名仍拼 `sub.`（尾点保留），SPF/DMARC 不加。
2. ensure_dkim_decision 返回三元组 [true, dkim|None, created]，新建标记为第三位 true；非 ACTIVE 返回二元组 [false, 文案]。
3. smtp_host 返回 [bool, 值|文案]；region 为纯空白字符串时真值通过、strip 后拼空段（不额外拒绝）。
4. active_dkim：active-dkim-id 命中优先，id 找不到时回落首个 ACTIVE；dkims 非 list/非 dict 条目忽略。
5. simplify 非 dict item 按空 dict（全 None）；extract_list dict 的 data 非 list 返回空。
6. is_valid_domain 标签 ASCII 字母数字/连字符，长度按字符数；is_valid_email 不验域名标签规则。
