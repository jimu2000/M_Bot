# Batch65 SPEC — web/routes/mailbox 纯逻辑

- 规格来源：老大 2026-12-25 18:15 CST 互联规格（VERSION 3.42），合成域名/地址，密码只传有无（`password_present`），不部署、不接执行、不推 GitHub。
- 协议：stdin 一行 JSON `{"schema_version":1,"op":...,"input":{...}}`，stdout `{"ok":true,"result":...}`；错误码 bad_json / bad_schema_version / unknown_op / bad_input / internal，失败非零退出，Python 侧回退原实现。
- 20 op：mailbox_import_fallback / public_payload / parse_domains / coerce_id / clean_domain / clean_address / page_payload / get_config_route / set_config_route / test_route / create_address_route / list_addresses_route / delete_address_route / list_mails_route / get_mail_route / delete_mail_route / list_domains_route / qr_route / mailbox_body_defaults / mailbox_constants。
- 纯逻辑：无网络/文件/环境/系统时间；副作用只以 status/body/call/headers 标记表示。

## 语义要点

- public_payload：config 或 {}，删 admin_password/password，ok 强制真（ok 原位或追加）。
- parse_domains：None→None；str 按 `[\s,;，；]+` 切，list 每项 `str(item or "")` 同切；part strip、strip `.`、lower，非空去重保序；其他类型返回 []（重建假设）。
- coerce_id：str strip，isdigit→int 否则原文；None→空串，非字符串 str() 近似。
- clean_domain：strip/lower/strip `.`，空→[true,null]，正则 `^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$` 手写等价校验，不符 [false,「域名格式不正确。」]。
- clean_address：strip，空→[true,null]，`^[^@\s]{1,64}@[^@\s]{1,253}$` 手写等价，不符 [false,「邮箱地址格式不正确。」]。
- page_payload：page 非 dict 按 {}；ok/configured 真，results 或 []，total 原样（缺为 null），has_more bool，limit/offset 取 page 非 null 值否则入参。
- set_config：worker_url 非 null strip rstrip `/`，真时 scheme 须 http/https、blocked 检查 fail_closed 标记；password_present 真记 kwargs 有无；domains 非 null parse；notify 非 null bool；kwargs 空 400「没有要保存的修改。」；update/public Inbox/Value 400。顺序如规格。
- test：Inbox 400；result dict 且 ok 假 400（error 或默认文案）；成功 ok 合并 result 后 ok 真，非 dict 只 ok。
- create_address：name/domain strip 或 null，Inbox 400，201 ok 合并 result。
- list_addresses/list_mails：先 clean（domain / address 后 domain）非法 400；未配置降级 ok/configured 假/results 空/total 0；page Inbox 400；page_payload。
- get_mail：clean address，未配置 400「收信邮箱还没配置。」，coerce id，Value 400 / MailNotFound 404 / Inbox 400，成功 ok/configured/mail。
- delete_address/delete_mail：coerce id，Inbox 400，ok。
- list_domains：外层 Inbox 400（public_config 异常在 try 外）；未配置 results=public domains；worker Inbox 降级空；合并去重保序不 lower。
- qr：Inbox 400；否则 image/png + Cache-Control private, no-store，png 标记。
- import_fallback：InboxError/MailNotFound 子类标记，not_ready 文案，public 空配置，13 函数 not_ready，load/public/configured 除外。

## 重建歧义（待老大核）

- 输入字段名与返回形态：路由统一 {status,body} 带 call/headers 标记；clean 返回 [bool,值]；error_stage 阶段枚举（inbox/update_*/public_*/page_inbox/get_*/worker_inbox/outer_inbox），未知 stage 按无 stage；404 只 get_notfound。
- body 字段名假设：worker_url/password_present/domains/notify、name/domain；body_defaults 保留原模型字段 password:null，输入侧只传有无。
- import_fallback 13 个 not_ready 函数名清单为推导；无 error 时 public/inbox_configured 为 null 标记。
- parse_domains 非 str/list/None 返回 []；list 项 str() 近似（bool→True/False，数字原样）；split/lower Unicode 近似（Rust is_whitespace/to_lowercase）。
- coerce_id：None→空串、bool→True/False、浮点 str 近似；isdigit 只认 ASCII（Python Unicode 数字如 ² 的 int 失败回退原文，Rust 按非数字原文）；超 i64 数字回退原文。
- clean 正则手写等价：domain 标签 1–63、TLD 2–63 字母、总长 ≤253（字符数）；address 恰一 @、本地 1–64、域 1–253、无空白（Unicode 近似）。
- page_payload total 缺失为 null、limit/offset page 为 null 时回退入参（page 0 保留）；results 假值→[]。
- set_config worker 清空（空串）仍记 kwargs worker_url=""；scheme 大小写敏感；blocked reason 非字符串 str 近似（None→"None"）。
- test/create result 合并后 ok 强制真；list_domains results 元素原样（字符串假设）、去重按 JSON 相等；qr png 为 `<png_bytes>` 标记。
- constants routes 路径/method 为语义推导（/api/mailbox/...），query/qr 界限按规格。
