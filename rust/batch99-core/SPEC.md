# Batch99 SPEC — handlers_extra 后段六（收尾）

- 规格来源：老大 2026-12-25 互联规格，VERSION 3.52，zh。handlers_extra 至此全覆盖。
- 9 op：handle_openport / handle_clients / client_callback / handle_restart /
  handle_upgrade / handle_oracleping / handle_cfip / oracle_dispatch_table /
  dispatch_oracle_action。
- 信封 schema_version=1，错误码 bad_json/bad_schema_version/unknown_op/
  bad_input/internal，失败非零退出，stdin 1MiB 上限，失败回退 Python。
- 纯逻辑：stdin/stdout only，无网络/文件/环境/系统时间/unsafe；副作用以
  calls/text/keyboard 标记表示。合成 OCID（只显示尾 4 位），凭据只传存在性。
- 文案要点：openport 未配置查法/确认 0.0.0.0/0+UFW+公网强密码；
  clients SERVICES 逐项状态；restartsvc 负索引 Python；restart
  rbot-clone-bot 10 秒 systemd；upgrade 拉代码依赖重启约 1 分钟；
  oracleping 43 区域 HTTPS 预热非 ICMP；cfip Anycast TCP/HTTPS 四步
  不自动改 DNS；dispatch get None→False、命中 await→True。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict 带 ok、键盘
  `[[{text,callback_data}]]`、URL 按钮带 url 字段、calls 标记、
  confirm 流程 `confirm:<kind>:<target>`）。
- **分发表项数**：规格称 57 key，列项实数 **59**，全做 count=59。
- handler 名假设 `handlers_extra.handle_<key>`（-→_），
  memballoon/memclear 为 `handlers_client.handle_*`（规格明示）。
- SERVICES 假设 mbot-web=WEB 面板 / mbot-bot=机器人（同 batch97）；
  statuses dict/列表两种形态，state 缺省 unknown，active✅ 其他❌。
- panel_port 缺省 8080 假设；security_list_id 只回显尾 4 位。
- regionping URL 缺省占位 https://regionping.example.com（可 url 输入覆盖）；
  CF 链接用公开 GitHub XIU2/CloudflareSpeedTest 与 speed.cloudflare.com。
- client_callback 索引归一化后进 confirm target；strip/format 近似。
