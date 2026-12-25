# Batch2 纯逻辑规格（ipv6 + bind_domain + daily_report）

- 来源：公开版 VERSION 3.42，老大抽取的 111 行规格包精确逻辑摘要；本包
  `batch2_pure_spec.py` 为按摘要重建的 Python 规格，差分以重建规格为准，
  重建歧义已对原文核（v3.43 入仓时老大逐函数核对
  tgbot/ipv6_toggle.py、bind_domain.py、daily_report.py，一致）。
- 排除：ipv6 命令执行、域名绑定实际请求、报表格式化回调（build_daily_report_text
  输入改为预格式化 quota_text/usage_text）、配置读写、网络/文件/环境/时间。

## Ops（schema_version=1 信封）
请求 `{"schema_version":1,"op":...,"input":{...}}`，成功
`{"schema_version":1,"ok":true,"result":...}`，失败 `ok:false` +
error{code,message} 且非零退出；错误码 bad_json / bad_schema_version /
unknown_op / bad_input / internal。失败时 Python 回退原实现。

| op | input | result |
|---|---|---|
| parse_sysctl_disabled | {output} | bool |
| parse_global_ipv6 | {output} | string\|null |
| validate_subdomain | {text} | [bool, string\|null] |
| build_fqdn | {subdomain, zone_name} | string |
| normalize_instance | {inst} | {id,name,public_ip,state} |
| clean_chat_id | {value} | int\|null |
| clean_text | {value} | string\|null |
| default_daily_report | {} | dict |
| normalize_daily_report | {raw} | dict |
| build_daily_report_text | {quota_text, usage_text} | string |

## 重建歧义（已对原文核）
1. normalize_instance 输出键名 id/name/public_ip/state 按摘要字段名假设。
2. validate_subdomain 元组在 JSON 中表示为 [bool, value] 数组。
3. _clean_text 先 strip 再截断 8000 Unicode 字符（返回 strip 后文本）。
4. _clean_chat_id 的 int() 语义：bool→1/0、float 截断、数字字符串解析；
   下划线数字串 Rust 去下划线近似；超出 i64 范围回 null（Python 为任意精度）。
5. validate_subdomain 的 idna 编码：label 正则已限 ASCII，通过后 idna 不会失败，
   Rust 不做 idna 编码。
6. 非字符串 output/text（真值）Python 原文会抛 AttributeError，Rust 回 bad_input；
   build_fqdn/build_daily_report_text 非字符串入参同理。
7. normalize_daily_report 的 profile/时间字段「非空 str 保留」不做 strip，
   空白字符串保留（与 _clean_text 不同）。
8. parse_global_ipv6 正则手写等价实现，\s 按 Unicode 空白。
