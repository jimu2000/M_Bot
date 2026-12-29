# state-file

Rust 第三批状态与文件层纯逻辑 crate（std-only、无依赖）。只做校验与
写盘**计划**：不做文件 IO、不加锁、不执行命令、不读环境/时钟。真正的
落盘（mkstemp + os.replace + chmod、flock、SQLite）仍由 Python 执行，
桥整合时 Python 可先问本 crate 再决定是否写。

## 信封（schema v1）

- stdin 一行 JSON：`{"schema_version":1,"op":"<op>","input":{...}}`，
  上限 1 MiB。
- 成功 stdout：`{"schema_version":1,"op":"<op>","ok":true,"result":{...}}`，
  exit 0。
- 坏输入 stdout：`{"schema_version":1,"ok":false,"error":"bad_input: ..."}`，
  exit 2，Python 应回退自身逻辑。
- `result` 只含 plain data（白名单构建，绝无 `calls`/`logs`/命令类键），
  恒含 `ok:true`、`valid:bool`、`issues:[string]`、`warnings:[string]`；
  `issues` 非空 ⇔ `valid:false`，issue/warning 均为稳定机器码。
- 输入递归扫描：保留键（`calls`/`logs`/`action`/`command`/`cmd`/`shell`/
  `exec`/`url`/`grab_spec`/`signature` 等）与密钥键（`root_password`/
  `token`/`api_key`/`secret`/`private_key` 及 `*_password`/`*_token`/
  `*_secret`/`*_api_key`，`has_*` 存在标志除外）直接拒绝；密钥形态
  字符串（`-----BEGIN … PRIVATE KEY-----`、`private key`、长 `Bearer …`、
  `token=…` 类赋值、`enc:v1:` 密文）同样拒绝。错误信息不回显密钥值。
- 未知顶层/input 字段、主字段类型错误、未知 op、schema_version ≠ 1
  均为错误信封；记录级语义问题（端口越界、状态未知等）走
  `valid:false` + issues，不走错误信封。
- 权限 mode 一律十进制整数（`384` = 0o600，`448` = 0o700），结果另给
  `*_octal` 字符串。

## Ops 与 Python 来源

| op | Python 来源 |
|---|---|
| `atomic_write_plan` | `tgbot/_secure_io.atomic_write_text/atomic_write_json`、`mbot_config.save_config`（父目录 0700、mkstemp 随机临时名、replace 后 chmod，默认 0600） |
| `secure_path_ok` | `tgbot/task_store._is_trusted_tasks_path/tasks_path`（只允许受信目录下） |
| `file_mode_plan` | `tgbot/_secure_io.audit_file_mode`（文件精确 mode）+ `ensure_dir_mode`（目录只收紧 mask 外的位） |
| `stale_temp_plan` | `tgbot/_secure_io.cleanup_stale_temp_files`（顶层、已知前缀或 `.tmp`、mtime 严格早于 cutoff，默认 86400s） |
| `credential_record_validate` | `tgbot/instance_credentials.save_credential/update_credential_ssh_port/new_pending_credential` 记录形态与端口 1–65535 归一 |
| `pending_credential_validate` | `tgbot/instance_credentials.PENDING_REF_RE`、`_pending_entry_is_expired`（7 天 TTL、严格大于、解析不出按未过期、naive 按 UTC） |
| `task_record_validate` | `tgbot/task_store._normalize` 默认值、`_read_records_unlocked`、`TERMINAL_STATUSES`、`create_record` ID 形态、`request_cancel`、`summary_record` 字段白名单 |
| `auth_record_validate` | `web/auth_store.py` `_SCHEMA` 十张表（sessions/login_guard/telegram_codes/telegram_cooldowns/telegram_send_limits/magic_tokens/captchas/captcha_rate/reauth/meta） |
| `preset_validate` | `tgbot/boot_form.build_preset/validate_form/form_from_preset`（A1 免费上限 4 核/24G、盘 50–200、数量 1–10、延迟 1–3600、保留 IP、DD 须 root 登录、AD 租户前缀）、`tgbot/handlers_extra.save_preset` |
| `region_plan_validate` | `tgbot/config.get_region_plan/save_region_plan`（合并只补缺失、手工值不覆盖）、`tgbot/boot_form.region_of_availability_domain` |
| `config_value_validate` | `mbot_config._clean_value`（strip+去换行）/ `_require_single_line`（换行注入拒绝） |

## 每 op 输入与 result 字段（除恒含的 ok/valid/issues/warnings）

### atomic_write_plan
输入 `path:string`（必填）、`mode:int|null`（默认 384）、
`temp_prefix:string|null`（默认 `.mbot-`，须为已知 mkstemp 前缀）。
result：`parent:string`、`temp_dir:string`、`basename:string`、
`temp_prefix:string`、`file_mode:int`、`file_mode_octal:string`、
`dir_mode:int`（448）、`dir_mode_octal:string`（`"0700"`）、
`create_parent:bool`、`replace:bool`、`chmod_after_replace:bool`、
`temp_name_random:bool`。mode 含组/其他位 → `mode_too_wide`。

### secure_path_ok
输入 `path:string`、`allowed_dirs:[string]`、
`require_absolute:bool`（默认 true）。
result：`trusted:bool`、`normalized_path:string|null`、
`parent:string|null`、`matched_dir:string|null`。
纯词法归一（`.`/`..`），不解析符号链接——Python 写盘前仍须 realpath
复核（源码 `_is_trusted_tasks_path` 用 realpath）。前缀陷阱
（`/data/web-evil` 对 `/data/web`）不算可信。

### file_mode_plan
输入 `kind:"file"|"dir"`、`exists:bool`、`current_mode:int|null`、
`expected_mode:int|null`（默认文件 384/目录 448）。
result：`kind:string`、`exists:bool`、`current_mode:int|null`、
`expected_mode:int`、`expected_mode_octal:string`、
`target_mode:int|null`、`action:"none"|"chmod"|"create"`、
`too_wide:bool`。目录 0500 对期望 0700 按源码语义不 chmod
（无 mask 外的位），只给 warning。

### stale_temp_plan
输入 `entries:[{name:string,mtime:number,is_file:bool}]`、
`now:number`、`max_age_seconds:number|null`（默认 86400）、
`prefixes:[string]|null`（默认源码六前缀）。
result：`cutoff:number`、`remove:[string]`、`removed_count:int`、
`keep_count:int`、`total_count:int`。注：`.mbot-config-*` 虽不在
源码前缀表里，但命中 `.mbot-` 前缀，照源码会被清。

### credential_record_validate
密码本身不跨界：输入 `has_password:bool`、`password_encrypted:bool`、
`ip:string|null`、`instance_name:string|null`、
`ssh_port:int|string|null`、`updated_at:string|null`、
`pending_grab:bool`、`task_id:string|null`（均可选）。
result：`normalized_ssh_port:int|null`、
`password_state:"absent"|"encrypted"|"plaintext"`、`is_pending:bool`、
`has_ip:bool`、`has_instance_name:bool`。IP/名称不回显；
明文密码给 `password_plaintext` warning（读盘迁移会加密）。

### pending_credential_validate
输入 `ref:string`、`updated_at:string|null`、`now_epoch:number`、
`max_age_seconds:number|null`（默认 604800）。
result：`ref_valid:bool`、`expired:bool`、`age_seconds:number|null`、
`expires_at_epoch:number|null`、`ttl_seconds:number`。

### task_record_validate
日志/详情内容不跨界，只传计数：输入 `id/kind/status/origin/label`
（`string|null`，可选）、`log_count/detail_length:int|null`、
`has_result/has_grab_spec/cancel_requested:bool`、
`created_at:number|null`。缺字段按 `_normalize` 默认
（kind `"?"`、status `"cancelled"`、origin `"web"`）。
result：`normalized_id/kind/status/origin:string|null`、
`is_terminal:bool`、`is_running:bool`、`cancel_requested:bool`、
`log_count:int`、`has_result:bool`、`has_grab_spec:bool`、
`created_at:number|null`、`summary_fields:[string]`。

### auth_record_validate
密钥列只传存在标志：输入 `table:string`、可选 `now_epoch:number`，
及并集字段 `has_token/has_code_id/has_code/has_captcha_id/has_answer/
has_token_hash/has_key/has_value:bool`、`username/client_key:string|null`、
`expires/locked_until/last_sent/window_start/reauth_at:number|null`、
`failures/lock_level/password_version/hour_window/hour_count/
day_window/day_count/count:int|null`。其他表的列混入报
`unexpected_field:<field>`。
result：`table:string`、`required_fields:[string]`、
`missing_fields:[string]`、`is_expired:bool|null`。

### preset_validate
输入 `preset:object`（`build_preset` 键集 + `saved_at`；未知键报
`unknown_field:<key>`，`root_password` 被密钥扫描拒绝）。
result：`field_count:int`、`known_shape:bool`、
`normalized_count:int|null`、`normalized_public_ip_mode:string|null`、
`normalized_ssh_port:int|null`、`has_image_id/has_subnet_id/
has_availability_domain/has_ssh_public_key/has_startup_script:bool`。
镜像/子网/公钥/脚本值不回显；占位符（`xxxxxxxx`、`/path/to/keys.pub`）
报 `placeholder_field:<key>`。

### region_plan_validate
输入 `profile:string`、`region:string`、`plan:object`、
`existing:object|null`（plan/existing 键限
`availability_domain/subnet_id/image_aarch64/image_x86_64/
ol_aarch64/ol_x86_64`）。
result：`profile:string`、`region:string`、`present_keys:[string]`、
`merged_keys:[string]`、`added_keys:[string]`、
`kept_existing_keys:[string]`、`missing_keys:[string]`、
`complete:bool`（AD+子网+任一镜像齐）。合并预览照源码：existing
手工值优先，plan 只补缺失。值不回显。

### config_value_validate
输入 `value:string`、`mode:"clean"|"single_line"`。
result：`mode:string`、`original_length:int`、`cleaned_length:int`、
`would_change:bool`、`has_newline:bool`、`has_surrounding_space:bool`、
`is_empty_after_clean:bool`。值本身不回显。

## 说明与边界

- ISO 时间只认源码实际写出的形态（`YYYY-MM-DD[THH:MM[:SS[.frac]]]
  [Z|±HH:MM|±HHMM|±HH]`，naive 按 UTC）；`fromisoformat` 的更宽形态
  在此按不可解析处理（pending 过期判定与源码一致地按未过期）。
- 本 crate 不校验真实凭据、不接收密码/token 值；桥整合时 Python
  负责把记录映射为存在标志/计数后再调用。
- 桥接线（v3.62）：除 `auth_record_validate`（无纯调用点）外
  10/11 op 已在 Python 调用点经 `rust_bridge.dispatch` 双跑，
  清单与守卫见仓根 `RUST-BRIDGE-WIRING.md`；shadow 差分
  `rust/bridge_shadow_differential.py`。

## 构建与验证

```bash
cargo build --release --manifest-path rust/state-file/Cargo.toml
cargo test --manifest-path rust/state-file/Cargo.toml
python3 rust/state-file/tests/differential.py
```

差分（Python 参考实现在 `tests/differential.py` 内，与源码语义一致）
464/464 通过（459 信封用例 + 5 raw 坏输入，含边界与错误信封）；
cargo test 13/13 通过。

MIT © 2026 jimu2000
