# 邮件收件清洗纯逻辑 Rust 模块 — SPEC

规格来源：中枢任务 c6131eb5 附件 mail-src.zip（VERSION 3.38，
sha256 b2e49b52d3f0b8c770000f8f2460bd81907abedd4528451003ae943ab7986acd），
内含 inbox.py（1162 行，sha256 1d365e9560bf90a8527387968f103e47d704076667b81926de2c77c2ad08c067）、
mailbox.py（393 行，sha256 85398ee4fd5218a72d4f62222369fa26f6bf73b07eeee0ddef184c4bdce2f064）
及三份测试。现有 Python 是唯一规格；不一致时改 Rust。

## 进程模型
独立二进制 `mbot-mail-core`，stdin 一个 JSON 请求（上限 1MiB），
stdout 一个 JSON 响应后退出。无网络/文件/环境/系统时间。影子池，
不接执行、不部署；Python 薄封装失败（非零退出/超时/非法输出/
schema 不符）回退现有 Python。

## 信封（统一 schema v1，与 P0-1 一致）
请求 `{"schema_version":1,"op":"<op>","input":{...}}`
成功 `{"schema_version":1,"ok":true,"result":...}`
失败 `{"schema_version":1,"ok":false,"error":{"code":...,"message":...}}`，退出码非零。
错误码：bad_json / bad_schema_version / unknown_op / bad_input / internal。
clean_domain_param / clean_address_param 非法时 bad_input，
message 与 Python ValueError 文案全文一致（「域名格式不正确。」/
「邮箱地址格式不正确。」）。

## op 清单（17 个，与 Python 函数一一对应）
| op | Python | input | result |
|---|---|---|---|
| clean_domains | inbox._clean_domains | {value} | string[] |
| parse_domains | mailbox._parse_domains | {value} | string[] \| null |
| extract_code | inbox.extract_code | {text, metadata?} | string \| null |
| strip_html | inbox._strip_html | {text} | string |
| sanitize_mail_html | inbox.sanitize_mail_html | {html} | string |
| decode_header | inbox._decode_header | {value} | string |
| clamp_limit | inbox._clamp_limit | {limit, default?} | int |
| clamp_offset | inbox._clamp_offset | {offset} | int |
| clean_domain_filter | inbox._clean_domain_filter | {domain} | string |
| matches_domain | inbox._matches_domain | {address, domain} | bool |
| sanitize_address_row | inbox._sanitize_address_row | {row} | object（白名单，剔 password/jwt） |
| page_total | inbox._page_total | {data} | int \| null |
| coerce_id | mailbox._coerce_id | {raw} | int \| string |
| clean_domain_param | mailbox._clean_domain_param | {domain} | string \| null |
| clean_address_param | mailbox._clean_address_param | {address} | string \| null |
| page_payload | mailbox._page_payload | {page, limit, offset} | object |
| normalize_mail | inbox.normalize_mail | {row, full?} | object |

排除（非纯逻辑）：配置读写、_request/create/delete/list 实际请求、
qr、random_name、_scan_page（fetch 回调）、路由层。

## 边界与已知歧义
- normalize_mail 的 raw 解析覆盖单层 multipart/alternative、
  text/plain、text/html、base64/quoted-printable、encoded-word 主题；
  更深 MIME 树、未知 charset（如 GBK 正文）走 utf-8 replace，
  与 Python email 库可能不一致——影子期差分扩例后再定，封装回退兜底。
- html.unescape 命名实体覆盖常用集 + 数字实体；生僻命名实体原样保留。
- extract_code 的 \d/isdigit 按 Unicode numeric 近似；夹具为 ASCII。
- parse_domains 只定义 string/list/null 输入；Python 对 dict 迭代键、
  对标量抛 TypeError，Rust 对非三者返回 bad_input。
- coerce_id 只认 ASCII 数字串转 int（Python isdigit 含 Unicode 数字）。
- Python int() 下划线分隔（"1_0"）已复刻；浮点截断已复刻。
