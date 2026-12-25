# Batch100 SPEC — handlers_client 前段

- 规格来源：老大 2026-12-25 互联规格，VERSION 3.52，zh。
- 29 op：fallback_unknown_text / fallback_changed_text /
  fallback_fingerprint / fallback_record_pending / fallback_match /
  fallback_expected / fallback_write_known / fallback_policy /
  fallback_classify / fallback_confirm_pending / fallback_list_pending /
  handlers_client_constants / client_reply_helpers / load_hosts /
  find_dangerous_command / audit_command / chunk_output /
  hostkey_pending_error / host_key_pending_text /
  host_key_confirm_keyboard / new_ssh_client / connect_host /
  put_remote_file / run_remote_command / host_select_keyboard /
  command_command / command_host_callback / hostkey_callback /
  handle_command_text。
- 信封 schema_version=1，错误码 bad_json/bad_schema_version/unknown_op/
  bad_input/internal，失败非零退出，stdin 1MiB 上限，失败回退 Python。
- 纯逻辑：stdin/stdout only，无网络/文件/环境/系统时间/unsafe，时间作
  输入；副作用以 calls/logs/text/keyboard/store/pending 标记表示。
  合成主机/指纹（文档段 IP），凭据只传存在性，密码合成且脱敏。
- SHA256/MD5/base64 手写（Rust），无新增依赖。
- 文案要点：首次/变更指纹与 classify 三因（reinstall/ip_reused/mitm，
  zh/en）、pending 600 秒 flock/tmp 600、write_known [host]:port、
  auto_trust 写 log/手动 record 后 raise、危险命令 10 patterns 顺序
  ignorecase、audit password/passwd/pwd 脱敏、chunk 4000/20000 截断
  提示、connect recorded 端口优先/BadHostKey pinned match 写后重试/
  auth 不续/timeout 续端口末尾 hint、put mode 0644、run poll 0.05
  超时 CommandTimeout、cmd:host 负索引 Python、hk:confirm。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict 带 ok、键盘
  `[[{text,callback_data}]]`、calls/logs/store/pending 标记）。
- error_stage 枚举 unknown/changed/auth/timeout/ssh/remote/other
  （另 read/write/os/no_valid/bad_host_key 子阶段）；未知 stage 按
  SSH 通用错误。
- 常量假设：dangerous 10 patterns 具体正则、ssh key types 7、
  proxy schemes http/https/socks5、required/allowed OCI keys、
  upload 64K 扩展名集、profile regex、memhog ratio 0.25 /
  sleep 1e9 ns、log_path /var/log/mbot-client.log、key_path
  ~/.ssh/id_ed25519、port env 错回退 22。
- clear_pending 八键假设（cmd_hosts/cmd_host_idx/cmd_awaiting/
  hk_pending/pending_action/pending/draft/selected）。
- fingerprint raw 为字符串或字节数组，md5_bytes 给定则冒号 hex、
  缺省对 raw 算 MD5；SHA256 前缀 + base64 去 =。
- connect attempt_results 列表队列（dict 按端口亦可）、pinned 匹配
  只重试一次、backfill 仅 recorded 与实际端口不同时。
- put mode 644/0o644/"0644" 归一为四位八进制字符串；content 只
  计字节数不回显。
- chunk 截断提示文案与切分边界（先截 20000 再加提示再切 4000）。
- strip/lower/regex/format 近似：dangerous 与 redact 为手写扫描器
  等价实现，Unicode 大小写/空白近似。
