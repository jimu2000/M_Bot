# batch42 SPEC — web/security 纯逻辑（VERSION 3.42）

规格来源：老大互联规格两条（2026-12-25），合成 IP/example 邮箱/假 secret。
影子池：未部署、未接执行、未推 GitHub。文件只走中枢附件。

## 信封
stdin JSON `{schema_version:1, op, input}` → stdout `{ok:true,result}`；
错误 `{ok:false,error:{code}}`，code ∈ bad_json/bad_schema_version/
unknown_op/bad_input/internal，失败非零退出，Python 侧失败回退原实现。

## op（10）
- ip_blocked(ip, allow_loopback)：解析失败假；IPv6 mapped 先解 IPv4；
  allow_loopback 且 127/8 假（不放 ::1，mapped ::ffff:127.0.0.1 放）；
  禁段 10/8、172.16/12、192.168/16、169.254/16、127/8、0/8、100.64/10、
  ::1/128、fe80::/10、fc00::/7。
- blocked_url(url, allow_loopback, fail_closed, resolved)：[bool,msg]；
  空/非字符串「地址为空」；hostname 解析失败「地址无法解析」；
  缺主机名「地址缺少主机名」；内网段/DNS 失败（fail_closed）/解析到内网
  文案照规格；不查 scheme，host lower。
- blocked_host(host, ...)：同上，空「主机为空」，DNS 失败文案以「主机」起。
- resolve_validated(host, allow_loopback, resolved)：[bool, list|error]；
  去重保序，空「未解析到任何地址」。
- sanitize_error_text(text)：顺序 OCID→[OCID]、绝对路径→[路径]、
  邮箱→[邮箱]，正则照规格（OCID 小写敏感）。
- client_ip(direct, forwarded, trusted)：trusted None 用
  [127.0.0.1, ::1]；direct 在 trusted 时取 forwarded 末条；否则 direct 或空。
- csrf_token(session, secret)：session 假空；HMAC-SHA256
  key=str(secret)、msg=csrf:+session，hex 小写。手写 SHA256/HMAC。
- verify_csrf(session, token, secret)：任假为假；恒定时间比较。
- content_disposition(filename)：ascii 回退 + filename*=UTF-8'' 百分号
  编码（safe 空，单引号编码）。
- audit_line(action, username, detail)：AUDIT user=… action=… detail，
  detail 空保留尾空格。

## 重建歧义（待老大核原文）
- 输入字段名假设：ip/url/host/allow_loopback/fail_closed/resolved/text/
  direct/forwarded/trusted/session/secret/token/filename/action/username/detail。
- IP 解析近似：IPv4 拒前导零；IPv6 zone id 接受（% 后非空，解析时剥离）；
  mapped 含 ::ffff:7f00:1 形式一并解包。
- hostname 近似：须有 // authority 否则按缺主机名；userinfo 取末个 @ 后；
  方括号 IPv6 非法或端口非数字/超 65535 按「地址无法解析」；
  host strip 后 lower，尾点保留。
- blocked_host 的 host 不剥方括号（[::1] 按域名走 resolved 判定）。
- resolved 非 list 按空列表（resolve_validated 则报未解析到任何地址）；
  resolved 元素文案 str() 近似。
- sanitize Unicode \w 按 alphanumeric+_ 近似（组合标记等未镜像）；
  路径/邮箱/OCID 手写扫描按正则贪婪语义。
- client_ip：forwarded 空/全空段时回退 direct；forwarded 非字符串 str() 近似；
  trusted 非 list 按空集。
- csrf：secret/session/token str() 近似（None→"None"）。
- content_disposition：filename 非字符串 str() 近似；ascii 空回退 download
  （name 已回退时不可达，照抄防御）。
- audit_line：action/detail str() 近似，username 假用 -。
