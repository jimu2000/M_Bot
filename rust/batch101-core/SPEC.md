# Batch101 SPEC — handlers_client 中段一

- 规格来源：老大 2026-12-25 互联规格，VERSION 3.52，zh。
- 22 op：validate_pubkey / load_ssh_keys / save_ssh_keys / add_ssh_key /
  remove_ssh_key / fmt_key_line / fmt_key_list / pubkey_keyboard /
  pubkey_command / pubkey_callback / handle_pubkey_text / validate_proxy /
  load_proxy / save_proxy / proxy_keyboard / oproxy_command /
  oproxy_callback / handle_proxy_text / extract_oci_block /
  parse_oci_config / read_oci_sections / existing_oci_identities。
- 信封 schema_version=1，错误码 bad_json/bad_schema_version/unknown_op/
  bad_input/internal，失败非零退出，stdin 1MiB 上限，失败回退 Python。
- 纯逻辑：stdin/stdout only，无网络/文件/环境/系统时间/unsafe，时间作
  输入；副作用以 calls/text/keyboard/pending 标记表示。合成公钥/profile，
  凭据只传存在性（pass_phrase/cf_token/cf_key 不回显）。
- INI/configparser 近似手写（Python/Rust 双实现），无新增依赖。
- 文案要点：私钥拒绝、7 种公钥类型、delegate 错误加句号、重复公钥、
  remove 负数不删而 callback 负索引 Python、代理三 scheme、save parent
  makedirs 700、清除代理确认、oci=begin 取最后/end 取首个、cloudflare
  token 或 key+email、azure 拒绝、key_file 须 .pem、未知键拒绝、
  missing required、first profile、extra 其余 profile。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict 带 ok、键盘
  `[[{text,callback_data}]]`、calls/pending 标记）。
- error_stage 枚举 delegate/other；delegate_error 字符串或
  error_stage=delegate+error_text。
- 公钥 7 类型表、proxy schemes http/https/socks5、required
  user/fingerprint/tenancy/region/key_file、allowed 另
  pass_phrase/compartment/compartment_id/security_token_file、
  profile regex `^[A-Za-z0-9][A-Za-z0-9_.-]*$`。
- add_ssh_key added_at 原样回 now/now_iso（不做时区格式化）。
- INI 近似：`=`/`:` 分隔、键小写、;/# 注释、缩进续行拼 \n 后因
  CR/LF 规则拒绝、重复段合并、重复键后写覆盖、无 interpolation、
  default 段按普通 profile 处理（__oci_no_defaults__ 近似）。
- cloudflare 段不计入 profiles；只有 cloudflare 时 valid 且
  profile=None；cf_email 只回存在性。
- existing_oci_identities 三路径假设 ~/.oci/config、
  /root/.oci/config、./oci_config；sections_by_path dict 或
  [{path,sections}] 列表。
- strip/lower/regex/format 近似：Unicode 空白/大小写近似。
