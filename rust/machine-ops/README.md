# machine-ops

Rust 第五批「机器操作」纯判定 crate（std-only、零依赖），按 v3.61 公开版
Python 语义重做。只做判定：不 SSH、不 DD、不起 TFTP、不联网、不读文件、
不执行任何命令；调用方传 plain data 进来，自己执行并持久化。

公开版默认 SSH 端口 16789；受保护目标只由调用方配置传入
（`protected_env` / `import_time_ips`），代码里没有写死任何真实 IP、
端口（除公开默认 16789/22）或凭据。

## 信封（schema v1）

```json
stdin : {"schema_version":1,"op":"<op>","input":{...}}
stdout: {"ok":true,"schema_version":1,"op":"<op>","result":{"ok":true,...}}
error : {"ok":false,"schema_version":1,"error":"bad_input: ..."}  (exit 2)
```

- stdin 上限 1MiB；未知顶层/input 字段、类型错误一律 `bad_input` +
  exit 2，Python 调用方回退原逻辑（fail-closed）。
- `result` 只有 plain data（bool/int/string/null/array/object），恒含
  `ok:true`、`decision:string`、`reason_code:string`；没有
  calls/logs/command 等执行字段。
- `dd_password_ok` 只判规则，密码不回显、不进错误信息与日志。
- JSON 解析复用 `rust/instance-state/src/json.rs` 模式（本地副本，
  另保留数字的 float 语法标记，区分 Python 的 `22` 与 `22.0`）。

## Ops（14）与 Python 来源

| op | Python 来源 | 判定 |
|---|---|---|
| `pin_check` | `oci/dd_init.py` `_pin_host_key`/`_normalize_fingerprint`，`web/ssh.py` 预期指纹 | 按 (host,port) 钉指纹：require 优先、空指纹拒、expected 为准、无 store 放行、首次钉住、一致放行、变更拒（疑似中间人） |
| `drop_pin` | `oci/dd_init.py` `_drop_host_key` | 只清精确 (host,port) 一把，同机其他端口（DD 后新系统）保留 |
| `require_pinned_env` | `oci/dd_init.py` `_require_pinned_fingerprint` | env strip+lower ∈ {1,true,yes,on}；require 且无 expected 时 `blocked` |
| `ssh_ports_to_try` | `oci/dd_init.py` `ssh_ports_to_try`/`validate_ssh_port`，`web/ssh.py` 一键直连 | 记录端口 → 16789 → 22，去重保序；记录缺失/损坏跳过走默认 |
| `protected_dd_target` | `oci/dd_init.py` `_parse_protected_dd_env`/`protected_dd_configured`/`is_protected_dd_target`，`web/tasks.py` `start_instance_dd` | 名单未配置 fail-closed 拒；显式 `none` 才算无保护对象；import 时集合与 env 并集只增不减 |
| `dd_password_ok` | `oci/dd_init.py` `validate_dd_password` + `_maybe_disable_password_login`（P0-16），`web/tasks.py` 一键 DD | 密码字符集/控制字符判定（Python 无最小长度/强度门槛，只报告 length/classes/uuid_like）；选密码登录（关选项）不关密码登录，开选项也须用户自有公钥在表才关（guard key 不算） |
| `validate_public_key` | `oci/dd_init.py` `validate_ssh_public_key` | v3.61 真解析：类型白名单 + 规范 base64 + wire format + 内嵌算法一致 + ed25519 32 字节非零 / RSA mpint 规范与指数模数规则 / ECDSA 未压缩点在曲线上（P-256/384/521）/ sk-* application 字段 |
| `sftp_arch` | `oci/sftp_rescue.py` `arch_file`/`BOOT_FILES` | 架构名/实例形状 → amd64/arm64 启动文件（名/大小/SHA256）；A1 优先于 x86 形状正则；识别不出返回 none |
| `sftp_rule_allows_port` | `oci/sftp_rescue.py` `_rule_allows_port`/`_port_range_covers` | OCI 入方向规则是否放行端口：协议 6/all + 来源 0.0.0.0/0 + 端口范围覆盖（无范围=全覆盖；与 `oci/ssh_firewall.py` 不同，`all` 在这里仍查端口范围） |
| `tftp_allowlist` | `oci/tftp_server.py` `_is_in_allowlist` | CIDR allowlist（空=全拒、非法条目跳过、非法 client IP 不匹配、v4/v6 不混、zone id 忽略）；条目先经 `oci/firewall.py` `normalize_source` 校验是调用方职责 |
| `tftp_expired` | `oci/tftp_server.py` `TFTPManager._is_expired`/`_parse_iso`/`start` 时长校验 | 未开启不算到期；开启但 expires_at 缺失/不可解析=已到期；`now >= expires_at` 到期；auto_off_minutes 须 5–480 整数 |
| `console_rsa_key_ok` | `oci/console.py` `validate_rsa_public_key` | 串行控制台只接受 ssh-rsa（OCI 拒 ed25519）；与 Python 一致只看首 token，另给 `strict_valid`（完整公钥真解析）供调用方告警 |
| `cert_domain_ok` | `web/routes/cert.py` `_is_valid_domain` | 非空、≤253、`^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$`（`a..b` 在 Python 里能过，是路径安全门不是 DNS 真值） |
| `cert_status` | `web/routes/cert.py` `get_cert_status` | 面板形状状态：none/valid/expiring（<168h）/expired（remainingHours 向下取整，-1 秒即 -1h=expired）；无证书全 null、解析失败保留 domain/source |

## Input / Result 字段（类型）

未知字段拒绝；标注 `?` 的字段可缺省（缺省值见括号），`null` 与缺省同义
（pin 的 expected/pinned 除外：`null`=无，`""`=有但为空，语义不同）。

- `pin_check` in: `host?:string("")`、`port?:int(22,1..65535)`、
  `presented_fingerprint?:string("")`、
  `expected_fingerprint?:string|null`、`pinned_fingerprint?:string|null`、
  `store_present?:bool(true)`、`require_pinned?:bool(false)`。
  out: `accepted:bool`、`label:string`、`fingerprint:string`（归一化）、
  `fingerprint_display:string`、`pin_action:"pin"|"keep"|"none"`、
  `next_pinned:string|null`；decision `accept|reject`，reason
  `require_pinned_missing|missing_fingerprint|expected_match|
  expected_mismatch|no_store|first_pin|pinned_match|pinned_changed`。
- `drop_pin` in: `host?:string`、`port?:int(22)`、
  `entries?:[{host?:string,port?:int,fingerprint?:string|null}]`。
  out: `label:string`、`dropped:bool`、`remaining_entries:array`（原样
  透传保留项）、`remaining_count:int`；decision `drop|noop`。
- `require_pinned_env` in: `env_value?:string|null`、
  `has_expected?:bool(true)`。out: `require_pinned:bool`、`blocked:bool`；
  decision `require|allow_tofu`。
- `ssh_ports_to_try` in: `recorded_port?:int|string|bool|float|null`
  （按 Python `validate_ssh_port` 判：`"16_789"` 合法、`22.0`/`true`
  非法跳过）、`default_port?:int(16789)`。out: `ports:int[]`、
  `recorded_port:int|null`、`default_port:int`；decision `order`，reason
  `recorded_first|default_order|invalid_recorded_skipped`。
- `protected_dd_target` in: `public_ip?:string|null`、
  `protected_env?:string|null`（`MBOT_PROTECTED_DD_IPS` 原始值）、
  `import_time_ips?:string[]`。out: `protected:bool`、
  `configured:bool`、`allowed:bool`、`protected_count:int`（名单本身
  不回显）；decision `allow|deny`，reason
  `not_configured_fail_closed|protected|explicit_none|not_protected`。
- `dd_password_ok` in: `password?:string|null`、
  `disable_password_login?:bool(true)`、`user_keys_present?:int(0)`。
  out: `valid:bool`、`length:int`、`classes:int(0..4)`、
  `uuid_like:bool`、`has_forbidden:bool`、`has_control:bool`、
  `disable_password_login_effective:bool`、`keep_password_login:bool`、
  `password_login_reason:"disabled_by_option"|"no_user_key_keep"|
  "user_key_present_disable"`；decision `accept|reject`，reason
  `ok|empty|forbidden_char|control_char`（判定顺序同 Python）。
- `validate_public_key` in: `public_key?:string|null`。out:
  `valid:bool`、`key_type:string|null`、`normalized_key:string|null`
  （strip 后整行）、`comment_present:bool`、`decoded_len:int|null`；
  decision `accept|reject`，reason `ok|empty|bad_format|bad_base64|
  non_canonical_base64|blob_too_long|wire_format|type_mismatch|
  ed25519_invalid|rsa_invalid|ecdsa_invalid|sk_ed25519_invalid|
  sk_ecdsa_invalid`。
- `sftp_arch` in: `arch_or_shape?:string|null`。out:
  `arch:"amd64"|"arm64"|null`、`file_name:string|null`、
  `size:int|null`、`sha256:string|null`；decision `select|none`，reason
  `exact_arch|shape_a1|shape_x86|unknown|empty`。
- `sftp_rule_allows_port` in: `port:int`（必填）、
  `rule:{protocol?:string|int|float|bool|null,source?:string|null,
  "tcp-options"?:{"destination-port-range"?:{min?:int|string|float|bool|null,
  max?:同}|null}|null,...}`（OCI 规则形状的已知键）。
  out: `allows:bool`、`port:int`、`protocol:string`（Python `str()`
  形式）、`port_range_covers:bool`；decision `allow|deny`，reason
  `ok|protocol|source|port_range`。
- `tftp_allowlist` in: `client_ip?:string`、`allowlist?:string[]`。
  out: `allowed:bool`、`matched_index:int|null`、`valid_entries:int`、
  `invalid_entries:int`；decision `allow|deny`，reason
  `matched|empty_allowlist|no_match|invalid_client_ip`。
- `tftp_expired` in: `enabled?:bool(false)`、
  `expires_at?:string|null`、`now_iso?:string|null`（开启且到期时间
  可解析时必填，纯判定不读系统时钟）、
  `auto_off_minutes?:int|null`。out: `expired:bool`、`enabled:bool`、
  `remaining_seconds:int|null`（向下取整）、
  `auto_off_valid:bool|null`；decision `disabled|active|expired`。
- `console_rsa_key_ok` in: `key_text?:string|null`。out: `valid:bool`、
  `key_type:string|null`、`blob_present:bool`、`strict_valid:bool`、
  `normalized_key:string|null`；decision `accept|reject`，reason
  `ok|empty|not_rsa`。
- `cert_domain_ok` in: `domain?:string|null`。out: `valid:bool`、
  `domain:string|null`、`length:int`；decision `accept|reject`，reason
  `ok|empty|too_long|bad_format`。
- `cert_status` in: `cert_present?:bool`、`parse_ok?:bool`、
  `acme_enabled?:bool`、`domain?:string|null`、
  `source?:"acme.sh"|"certbot"|"lego"|"nginx"|null`、
  `issuer?:string|null`、`not_before_iso/not_after_iso/now_iso?:string`
  （证书存在且解析成功时必填）。out（面板形状）:
  `acmeEnabled:bool`、`domain:string|null`、`issuer:string|null`、
  `notBefore:string|null`、`notAfter:string|null`（UTC `...Z`）、
  `remainingHours:int|null`、`status:"none"|"valid"|"expiring"|
  "expired"`、`source:string|null`；decision=status，reason
  `no_cert|parse_failed|valid|expiring|expired`。

## 已知偏差（相对 Python 生产代码）

- ISO 时间只解析生产实际写出的形式
  （`YYYY-MM-DD[T| ]HH:MM[:SS[.fraction]][Z|±HH:MM[:SS]]`，naive=UTC）；
  `datetime.fromisoformat` 的紧凑/周日期等冷门形式不认（按不可解析
  处理：TFTP 判到期 fail-closed，cert_status 判 bad_input 回退）。
- `ssh_ports_to_try` 的记录端口只认 ASCII 数字（Python `int()` 还认
  Unicode 十进制数字）；凭据库实际存的是 int/ASCII 字符串。
- 输入 schema 比 Python 函数签名严格：类型不对的字段（如 rule 的
  `tcp-options` 不是 object）直接 bad_input 回退，而不是照 Python
  抛 AttributeError；判定结果本身与 Python 一致。
- `drop_pin` 的 entries 是列表，重复的 (host,port) 会一并清掉
  （Python store 是 dict，本无重复）。

## 构建与测试

```bash
cd rust/machine-ops
cargo test
cargo build --release
python3 tests/differential.py   # Python 参考实现差分（含错误信封）
echo '{"schema_version":1,"op":"ssh_ports_to_try","input":{"recorded_port":2222}}' \
  | ./target/release/machine-ops
```

差分口径：`tests/differential.py` 内含独立 Python 参考实现（逐 op 镜像
上表来源，IP/时间直接用 `ipaddress`/`datetime`），确定性用例逐例比对
完整 `result` dict，并覆盖错误信封、1MiB 上限与密码不回显。

桥接线（v3.62）：14/14 op 已在 Python 调用点经
`rust_bridge.dispatch` 双跑，清单与守卫见仓根
`RUST-BRIDGE-WIRING.md`；shadow 差分
`rust/bridge_shadow_differential.py`。
