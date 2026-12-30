# Rust 桥接线清单与纯判定证明

机器可查版在 `rust_bridge.py` 的 `_WIRING` 注册表：`_OPS` 中每个 op
必须有接线条目（测试 `test_wiring_registry_covers_all_ops` 断言集合相等）；
`wired=False` 的 op 在 off/shadow/on 三态一律只走 Python、绝不执行 Rust
二进制（测试 `test_unwired_op_never_runs_rust` + 差分脚本未接线断言）。
只有 wired=True 的 op 允许 shadow/on，且仍须
`MBOT_RUST_EXEC_MODULES` 显式列名放行（未设/空 = 全不放行）。

接线模式（每处一致）：IO/时钟/env/store 读取在 dispatch **之前**由
Python 完成；`python_fn` 是对已读 plain data 的纯闭包；`extract` 只取
调用方真正消费的判定字段；全部副作用（写盘/chmod/unlink/store 变更/
抛错/发消息）在 dispatch **之后**由 Python 恰执行一次（off/shadow/on
同）。Rust 语义与 Python 已知不同的输入形态（Unicode 数字/空白、
冷门 ISO 形态、JSON 形错误文本、尾换行正则等）在调用点守卫、只走
Python，守卫条件写在各调用点注释里。

## 第一/二批已接线（wired=True，5）

| module/op | Python 调用点 | 纯度依据 |
|---|---|---|
| batch112/parse_config_bool | mbot_config._parse_bool | isinstance + strip/lower 集合判断 |
| batch112/parse_chat_value | mbot_config._parse_chat_id | int() 解析，失败回字符串；下划线/Unicode 数字守卫 |
| batch112/clean_config_value | mbot_config._clean_value | strip + 去 \r/\n |
| batch114/normalize_lang | tgbot.i18n.normalize_lang | strip/lower + 表查 |
| batch114/translate_text | tgbot.i18n.t → _t_py | STRINGS 查表 + format，kwargs 须 JSON 可序列化 |

## 三/四/五批已接线（wired=True，25/29，v3.62）

### state-file（10/11）

| op | Python 调用点 | 消费字段 | 副作用归属 / 守卫 |
|---|---|---|---|
| atomic_write_plan | tgbot._secure_io.atomic_write_text | parent/temp_dir/file_mode | mkstemp/replace/chmod Python；尾斜杠、//、mode 含组/其他位只走 Python |
| secure_path_ok | tgbot.task_store._is_trusted_tasks_path | trusted | realpath/expanduser Python 先解析，Rust 只判词法包含；受信目录为 / 只走 Python |
| file_mode_plan | tgbot._secure_io.audit_file_mode / ensure_dir_mode | action | stat/chmod/日志 Python；expected 超 0o777 只走 Python |
| stale_temp_plan | tgbot._secure_io.cleanup_stale_temp_files | remove | listdir/stat 扫描与 unlink Python；mtime 距 cutoff <1ms、空前缀、控制字符文件名、负 max_age 只走 Python |
| credential_record_validate | tgbot.instance_credentials.get_ssh_port | normalized_ssh_port | 只传端口，密码/IP/名称不跨界；bool/float/下划线/Unicode 数字串只走 Python |
| pending_credential_validate | tgbot.instance_credentials.get_pending_credential | expired | now 由 Python 读时钟传入；删除/日志 Python；非 Rust ISO 形态只走 Python |
| task_record_validate | tgbot.task_store.request_cancel | is_running | 只传形状标志/计数，logs/result/grab_spec 内容不跨界；置 cancel_requested/写盘 Python |
| preset_validate | tgbot.boot_form.form_from_preset | normalized_count | startup_script/ssh_public_key 内容换存在标记不跨界；count 非 1–10 整数、未知键只走 Python |
| region_plan_validate | tgbot.config.save_region_plan | added_keys | 合并/写盘 Python；未知键/非字符串值只走 Python |
| config_value_validate | mbot_config._require_single_line | has_newline | 抛错/strip Python；密钥形态值被 Rust 扫描拒绝自动回退 |

### oci-readonly（1/4）

| op | Python 调用点 | 消费字段 | 副作用归属 / 守卫 |
|---|---|---|---|
| parse_response | oci.client.classify_error | category → 异常类 | status=0、headers 空、非 JSON 文本时 Rust 匹配文本与 Python 逐字一致；JSON 形文本只走 Python。私钥/签名/发送不在此路径 |

### machine-ops（14/14）

| op | Python 调用点 | 消费字段 | 副作用归属 / 守卫 |
|---|---|---|---|
| pin_check | oci.dd_init._pin_host_key | accepted/reason/pin_action/fingerprint | store 写入/日志/抛错 Python；require_pinned 强制门在调用方，本处不消费 blocked；非 ASCII 指纹只走 Python |
| drop_pin | oci.dd_init._drop_host_key | dropped | 删除/日志 Python；store 键非 (str,int) 元组只走 Python |
| require_pinned_env | oci.dd_init._require_pinned_fingerprint | require_pinned | env 读取 Python；非 ASCII 只走 Python |
| ssh_ports_to_try | oci.dd_init.ssh_ports_to_try | ports | Unicode 数字串、非有限 float 只走 Python |
| protected_dd_target | oci.dd_init.is_protected_dd_target | protected | 名单未配置 fail-closed 门（protected_dd_configured+调用方）仍 Python；env/导入集合 Python 读入、结果不回显名单；非 ASCII 只走 Python |
| dd_password_ok | oci.dd_init.validate_dd_password | valid/reason_code | 密码只经桥 stdin 管道给本机 Rust 进程，不进 argv/日志/result；抛错文案 Python。关密码登录判定在 _maybe_disable_password_login，不在此消费 |
| validate_public_key | oci.dd_init.validate_ssh_public_key | normalized_key | 非法时 Python 复核出具体文案；私钥形态、首尾 Unicode 空白只走 Python |
| sftp_arch | oci.sftp_rescue.arch_file | arch | BOOT_FILES spec 查表 Python（大小/哈希单一事实来源）；非 ASCII 只走 Python |
| sftp_rule_allows_port | oci.sftp_rescue._rule_allows_port | allows | 只传 protocol/source/tcp-options 子集；min/max 特殊形态只走 Python |
| tftp_allowlist | oci.tftp_server._is_in_allowlist | allowed | 非字符串条目只走 Python |
| tftp_expired | oci.tftp_server.TFTPManager._is_expired | expired | now Python 读时钟传入；非生产 ISO 形态只走 Python |
| console_rsa_key_ok | oci.console.validate_rsa_public_key | valid/key_type/normalized_key | 抛错文案 Python；私钥形态、首尾 Unicode 空白只走 Python |
| cert_domain_ok | web.routes.cert._is_valid_domain | valid | 含换行只走 Python（Python 正则 $ 认尾换行、Rust 不认） |
| cert_status | web.routes.cert.get_cert_status | 面板形状 dict 全字段 | 找文件/解析证书/读时钟 Python；剩余秒距整小时边界 <2s、naive 时间只走 Python |

## 未接线（wired=False）：找不到纯调用点，fail-closed

- state-file/auth_record_validate：web/auth_store.py 没有记录形状
  校验函数，约束由 SQLite schema 执行；没有可消费判定的纯调用点，
  硬接只能新造校验路径改变行为。
- oci-readonly/build_request：Python 从不自己拼 OCI HTTP 请求
  （SDK/CLI 做），无调用点。
- oci-readonly/signing_material：Python 从不自己签名（SDK/CLI 持
  私钥），接线等于新造签名路径，明确不做。
- oci-readonly/pagination_decision：分页在
  oci.pagination.list_call_get_all_results 内部，Python 看不到
  next-page token，无可判定输入；改写分页循环是新行为，不做。
- batch112/unquote_env_value、instance-state/quota-guard/
  scheduler-decision/tgroute（第二批）：同前，无调用点接线前
  不得 shadow/on。

## result 校验（桥强制）

payload 纯 JSON dict、拒保留键与 calls/logs 标记；信封
schema_version 严格 int 1 且 op 回显必带一致；extract 输出纯数据。
三/四/五批 result 按 `_BATCH345_SPEC` **精确键集 + 字段类型**
（bool 不冒充 int）校验，另加语义校验：state-file
valid⇔issues 空、issues/warnings 机器码、mode/端口/计数界、
枚举字段；oci-readonly valid⇔error 空、category/action 枚举、
error_code 字符集；machine-ops decision/reason_code 逐 op 枚举、
accepted/valid/allowed 与 decision 一致、ports 去重与范围、
sha256 形态等。任一违反：on 回退 Python、shadow 计数丢弃。

## 差分证据

- crate 差分（参考实现）：state-file 464/464、oci-readonly
  62/62 + fuzz 500/500、machine-ops 810/810 + 错误信封 8/8。
- shadow 双跑差分 `rust/bridge_shadow_differential.py`：25 op
  真实调用点 99 例 off/shadow/on 三态返回值/异常/副作用快照
  全一致，shadow compared 93、mismatch 0、invalid_result 0、
  run_failed 0，on served 100、fallback 0；守卫例断言不触发
  Rust；未接线 4 op 断言 on 态不执行 Rust。
- 桥测试 `tests/test_rust_bridge.py`：接线注册表集合相等、
  wired 集合精确断言、batch345 result 校验正/负例。

## 三态副作用计数

执行器副作用（调用方应用判定结果）：off 1 / shadow 1 / on 1，
只由 Python 产生。python_fn 纯计算：off 1 / shadow 1 /
on 校验通过 0、on 回退 1。若某 op 的 python_fn 将来引入副作用，
必须先改 wired=False。

## Batch D（web）已接线（wired=True，30，staging 未部署）

盘点范围：`rust/` 中 web 相关判定核 = batch42–batch84 共 43 个
crate（web/security、captcha、oci_cache、deps、config、sftp、
ssh、app、auth、routes/*、security_install、tasks）+ auth-guard，
fixtures 口径共 747 op（batch42–84）+ auth-guard 5 op
（guard_check/guard_failure/guard_success/session_check/
session_ttl，信封为扁平字段、与桥 input 信封不同，未接）。
747 op 按名分类：route 决策抽象 207、constants/body_defaults
64、密钥相邻名 29、其他纯候选 447。此前全部未接线的根因：
batch crate 是裸信封 `{ok,result:<裸值>}`（无 schema/op 回显、
result 非 dict），桥严格信封一律拒绝。本批桥新增
`_LEGACY_BATCH_MODULES` 裸信封归一（仅 batch42/46/47，精确键集
`{ok,result}`、ok 严格 True，归一为 `{ok,value}` 后仍过逐 op
精确类型 + 语义校验；二进制仍先过 SHA256SUMS 验签）。

本批接线 30 op（基础层三 crate，其余 40 crate + auth-guard
保持未注册 = fail-closed，只走 Python）：

### batch42 web/security（8/10）

| op | Python 调用点 | 消费字段 | 副作用归属 / 守卫 |
|---|---|---|---|
| ip_blocked | web.security._ip_is_blocked | bool | zone-id/非字符串只走 Python |
| blocked_url | web.security.is_blocked_private_url | (blocked,reason) | host 提取/DNS/日志 Python；非 ASCII/空白/反斜杠/端口非法只走 Python |
| blocked_host | web.security.is_blocked_private_host | (blocked,reason) | DNS/日志 Python；大写/非 ASCII 只走 Python |
| resolve_validated | web.security.resolve_validated_ips | 去重 IP 列表/错误文案 | DNS Python、抛错 Python；大写/非 ASCII 只走 Python |
| sanitize_error_text | web.security.sanitize_error_text | 脱敏文本 | 非字符串、\\w 定义不同字符只走 Python |
| client_ip | web.security.get_client_ip | client IP | trusted 名单 Python 读配置显式传入；非 ASCII 只走 Python |
| content_disposition | web.security.content_disposition | header 值 | 非字符串非 None 只走 Python |
| audit_line | web.security.audit_log | AUDIT 行文本 | logger 调用 Python 恰一次；非字符串只走 Python |

未接：csrf_token/verify_csrf——须把 SESSION_SECRET + 会话 token
送进 Rust 子进程，主密钥不跨界，fail-closed。

### batch46 web/config（4/13）

| op | Python 调用点 | 消费字段 | 副作用归属 / 守卫 |
|---|---|---|---|
| effective_default_profile | web.config.effective_default_profile | 默认 profile 名 | 只传脱敏 {name:{region}}，compartment_id 不跨界 |
| region_label | web.config.get_region_label | 区域显示名 | 非字符串只走 Python |
| profile_needs_suffix | web.config._needs_profile_suffix | bool | 脱敏 profiles；未知 name 只走 Python（抛错） |
| profile_display_name | web.config.profile_display_name | 显示名 | 脱敏 profiles；未知 name/非 int count 只走 Python |

未接 9：env_defaults/read_secret/persist_secret（会话密钥）、
resolve_compartment/env_compartments/env_compartments_fallback/
build_profiles/profile_config（compartment OCID 跨界）、
web_config_constants（无调用点）。

### batch47 web/sftp（18/20）

| op | Python 调用点 | 消费字段 | 副作用归属 / 守卫 |
|---|---|---|---|
| is_within | web.sftp._is_within | bool | home='/'、'//'、非字符串只走 Python |
| safe_path | web.sftp.resolve_safe_path | [ok,path\|error] | 抛错 Python；守卫同上 |
| validate_real_path | web.sftp._resolve_real_path | 决策 | normalize IO Python、抛错 Python |
| parent_join_path | web.sftp._resolve_parent | 拼接路径决策 | normalize IO Python、抛错 Python |
| reject_symlink | web.sftp._reject_target_symlink | allow/symlink/reraise | lstat IO Python、抛错 Python；成功传 errno=0 区分 |
| is_text_file | web.sftp._is_text_file | bool | 扩展名非 ASCII 只走 Python |
| entry_decision | web.sftp._get_entry | 决策 | 只传布尔标志，会话记录不跨界；抛错 Python |
| sftp_error_response | web.sftp._sftp_error | [status,detail] | 日志 Python；未知类型子串/SSH errno 冲突只走 Python |
| entry_info | web.sftp._entry_info | 条目 dict | stat/normalize IO Python；outside 改名 outside_home |
| sort_entries | web.sftp.api_sftp_list | 名字顺序 | 只传 {name,is_dir}；重名/非 ASCII 名只走 Python |
| upload_id_valid | web.sftp._upload_dir | bool | 抛错 Python；非字符串只走 Python |
| total_chunks | web.sftp._total_chunks | int | 非 int 只走 Python |
| received_bytes | web.sftp._received_bytes | [bytes,indexes] | 磁盘扫描 Python |
| upload_progress | web.sftp._upload_progress | 进度 dict | 磁盘扫描 Python；percent 取整边界只走 Python |
| stale_decision | web.sftp._cleanup_stale_uploads | skip/keep/delete | 扫描/meta/mtime Python、rmtree Python |
| upload_owner_decision | web.sftp._get_upload_or_404 | 决策 | session 相等性脱敏 match/other，session id 不跨界 |
| init_upload_validate | web.sftp.api_sftp_upload_init | basename/chunks 或错误 | 建目录/meta 写 Python |
| chunk_validate | web.sftp.api_sftp_upload_chunk | 决策 | 读数据/写盘 Python |

未接 2：request_validate（校验散在各路由、无单一纯调用点）、
sftp_constants（无调用点）。

### Batch D 差分证据

- crate 差分（fixtures 对 Rust 二进制）：batch42 119/119、
  batch46 73/73、batch47 108/108；现行 Python 对 fixtures：
  batch42 全一致，batch46 仅 profile_needs_suffix 未知 name
  一例不同（已守卫），batch47 仅 is_within home='/' 一例不同
  （已守卫）。
- shadow 双跑差分 `rust/web_batchd_shadow_differential.py`：
  30 op 真实调用点 136 例 off/shadow/on 三态返回值/异常/副作用
  快照全一致，shadow compared 130、mismatch 0、
  invalid_result 0、run_failed 0，on served 173、fallback 0；
  守卫例断言不触发 Rust；未接线 13 op 断言 on 态不执行 Rust。

### Batch D 可 on 清单

`MBOT_RUST_EXEC=on` + `MBOT_RUST_EXEC_MODULES` 显式列名
`batch42,batch46,batch47`（可与既有模块并列）即 on 上述 30 op；
任一失败自动回退 Python。shadow 先行同理
`MBOT_RUST_EXEC=shadow`。其余 web crate（batch43–45、48–84、
auth-guard）未注册、不可 on，须逐 crate 按本批模式（裸信封
归一加模块名、逐 op result 规格、纯调用点、守卫、差分）推进；
route 决策抽象（207 op）多数无单一纯调用点，预期大半保持
fail-closed，constants/body_defaults（64 op）无判定消费点、
不接。

## Batch D2（web/deps）已接线（wired=True，15/17，staging 未部署）

batch45 web/deps 17 op 中 15 接线；裸信封归一同 Batch D
（`_LEGACY_BATCH_MODULES` 加 batch45）。IO/时钟/env/store 读取
（session/reauth store、IAM actor 解析、config 读、时钟、OCI
调用）在 dispatch 前由 Python 完成；副作用（抛错/日志/
JSONResponse/客户端缓存变更）在 dispatch 后由 Python 恰执行
一次。密钥不跨桥：session token、actor OCID（只传 known
布尔）、compartment OCID、异常原文均不进 payload。

| op | Python 调用点 | 消费字段 | 守卫 |
|---|---|---|---|
| current_user_decision | web.deps.get_current_user | [allow,username]/[False,401,文案] | username 非 str/None 只走 Python；抛错 Python |
| recent_auth_decision | web.deps.require_recent_auth | allow/401/403 决策 | 同上；fresh 由 Python 读 store |
| actor_role_info | web.deps.get_profile_actor_role | role/label/low/known（extract 映射实际键名） | role 非 str 只走 Python；actor OCID 不跨界、日志 Python |
| require_privileged | web.deps.require_privileged_profile | allow/403 决策 | 只传 {role,label}；抛错 Python |
| require_admin | web.deps.require_admin_profile | allow/403 决策 | 同上 |
| regions_cache_hit | web.deps.get_profile_regions | hit bool | 时钟 Python 读入；OCI 拉取/缓存写 Python |
| region_codes | web.deps.get_profile_regions | 区域代码列表 | 只传 {region-name} 子集；非 str 代码只走 Python |
| region_counts | web.deps.get_region_counts | {profile:count} | — |
| effective_region | web.deps.effective_region | 生效区域 | config 读 Python；非 str 只走 Python |
| validate_region | web.deps.get_oci_client | ok/未订阅错误 | 抛错 Python |
| client_key | web.deps.get_oci_client | [name,region] | 缓存变更 Python |
| oci_status | web.deps.oci_status | HTTP 状态枚举 | 只传类名+MRO 名，异常原文不跨界 |
| error_response | web.deps.error_response | {status,content} | 只传脱敏文本（原文不跨界）；status 非 100–599、extra 非纯 JSON 只走 Python |
| sanitized_error_response | web.deps.sanitized_error_response | {status,content} | fallback 先脱敏；日志 Python |
| oci_error_response | web.deps.oci_error_response | {status,content} | 只传类名+MRO 名；日志 Python |

未接 2：client_cache_clear（快照 kept 列表无法无竞态地应用到
活 OCIClient 缓存）、deps_constants（无消费调用点），保持
wired=False fail-closed。

result 校验：逐 op 精确类型 + 语义校验（oci_status 状态枚举、
error content 键集/code 枚举等）。auth/role 五 op
（current_user_decision、recent_auth_decision、actor_role_info、
require_privileged、require_admin）另加 P1-1 输入绑定：
`_validate→_semantic_ok→_web_semantic_ok` 全链传入实际 payload，
`_batch45_auth_bound` 按 payload 的 username/fresh/role/label/
actor/failed 逐项硬核对，放行与拒绝两方向都须与真实输入一致，
payload 缺失/形状不对一律不通过回退 Python；web/deps.py 的
extract 再与闭包真实输入算出的期望决策比对（第二道）。
伪造 [True, super_admin]、未登录、reauth 未过、readonly 四类
负例均不得放行（桥测试负例 + 伪造结果探针覆盖）。

### Batch D2 差分证据

- crate 差分：batch45 fixtures 68/68、错误信封 3/3、
  `cargo test` 4/4。
- shadow 双跑差分 `rust/web_batch45_shadow_differential.py`：
  15 wired op 真实调用点 53 例 off/shadow/on 三态返回值/异常
  全一致，shadow compared 52、mismatch 0、invalid_result 0、
  run_failed 0，on served 58、fallback 0；守卫例断言不触发
  Rust；未接线 2 op 断言 on 态不执行 Rust。fastapi/oci/
  web.config/auth/security 为合成 stub，deps/桥本体为生产代码。
- 桥测试 `tests/test_rust_bridge.py` 60 tests OK（wired 精确
  集合含本批 15，batch45 语义负例）。

### Batch D2 可 on 清单

`MBOT_RUST_EXEC=on` + `MBOT_RUST_EXEC_MODULES` 显式加
`batch45`（可与既有模块并列）即 on 上述 15 op；任一失败自动
回退 Python。shadow 先行同理 `MBOT_RUST_EXEC=shadow`。二进制
由 install 构建入 rust-bin/batch45-core 并写 SHA256SUMS 验签
后才执行。本批未部署、未推送、未动 .160。

## Batch C 已接线（oci，42/95，v3.63 staging）

十一 crate（batch21/22/24/27/30/31/32/34/35/37/38）共注册
95 op，42 wired、53 unwired（fail-closed，理由逐 op 在
`rust_bridge._WIRING`）。信封：成功响应补 `schema_version:1` +
`op` 回显，裸 result 由桥包装 `{"ok":True,"value":...}` 后仍走
`_RESULT_SPEC` 精确类型 + `_batchc_semantic_ok` 语义校验。
共享守卫助手 `oci/_rust.py`（dispatch/ascii/plain/字段子集）。

| module | wired op（调用点） | 性质 |
|---|---|---|
| batch21 (5/12) | extract_segments（public_ip_ranges._extract_segments）、is_valid_user_ocid / short_ocid / is_protected_admin / require_not_protected（protected_admins） | 只读判定；名单读盘 Python、抛错 Python |
| batch22 (4/5) | ocid_region / select_region_image / resolve_fallback（images）、arch_from_name（instance.image_arch_from_name） | 只读；SDK 列镜像 Python 先行，只传字段子集 |
| batch24 (1/4) | authorize（iam_authz.authorize_iam_action） | IAM 写护栏扳机；名单/actor/角色解析 Python，异常类型与日志 Python |
| batch27 (2/9) | list_backups（boot_backup.list_boot_volume_backups）、validate_backup_type | 只读精简/排序 + 创建护栏；SDK 列表 Python |
| batch30 (3/10) | is_valid_email / is_valid_domain / smtp_host（email） | 只读判定 |
| batch31 (5/10) | parse_allowlist / bound_profile / profile_allowed / resolve_profile（iam_profile_binding）、validate_bucket_name（objectstorage） | 只读 + 写护栏；env 读取 Python |
| batch32 (6/7) | simplify_volumes / simplify_attachments / orphan_volumes / total_gb（volume 列表后）、validate_resize / validate_vpus | 只读 + 写护栏；OCI 写 Python 恰一次 |
| batch34 (3/8) | slim_instances、validate_rename / validate_resize（instance） | 只读 + 写护栏；update Python |
| batch35 (5/10) | parse_tftp_node / volume_quota / delete_safety / delete_guard / infer_arch（rescue） | 只读 + 删除护栏；未确认不做 IO，删除 Python 恰一次 |
| batch37 (5/13) | simplify_vnics / pick_free_64 / has_default_ipv6_route / has_ipv6_egress / ip_matches_prefix（network） | 只读判定；SDK 列表 Python |
| batch38 (3/7) | sanitize_error / classified_message / validate_proxy（client） | 只读/脱敏；原文只经 stdin，result 已脱敏 |

守卫（只走 Python）：Unicode strip/lower/isspace/isdigit 语义
不同输入、非 plain/超大整数/NaN、名单容器形态异常、复杂
repr、ip_matches_prefix 双尾点、sanitize 中文与字母数字相邻、
proxy 非 ASCII/反斜杠/控制字符等，逐调用点注释。

未接 53 理由类别：无隔离纯调用点（IO/时钟/env/轮询交织）、
已被 wired op 覆盖、CLI argv 构建属 Python 写所有权、热路径
identity-sharing（snake_to_kebab）、安全边界表格重建漂移风险
（validate_cli_args）、与已接线重复（classify_error）、规格
形状未证明（backup_quota/dns_records/diskless_plan 等）。

### Batch C 差分证据

- crate 差分（fixtures 对 Rust 二进制，信封补 op 回显后重跑）：
  batch21 68/68、22 50/50、24 94/94、27 62/62、30 65/65、
  31 78/78、32 58/58、34 57/57、35 93/93、37 82/82、
  38 96/96，error envelopes 各 3/3；`cargo test` 十一 crate
  各 4 passed。
- shadow 双跑差分 `rust/oci_shadow_differential.py`：42 op
  真实调用点 101 例 off/shadow/on 三态返回值/异常类型+文案/
  写删副作用次数全一致，shadow compared 96、mismatch 0、
  invalid_result 0、run_failed 0，on served 109、fallback 0；
  5 例守卫输入断言不触发 Rust；11 个未接线 op 抽样断言 on
  态不执行 Rust。
- `tests/test_rust_bridge.py` 59 tests OK（wired 精确集合含
  本批 42）；oci 相关现有测试（boot_backup/client/email/
  iam_protected_admins/instance/network/network_ipv6/rescue/
  volume/phase5e_proxy/v237_image_region/grab_image_region）
  + 桥测试共 466 tests OK（隔离 venv 补齐 oci SDK 等依赖
  后全绿）。

### Batch C 可 on 清单

`MBOT_RUST_EXEC=on` + `MBOT_RUST_EXEC_MODULES` 显式列名
`batch21,batch22,batch24,batch27,batch30,batch31,batch32,batch34,batch35,batch37,batch38`
（可与既有模块并列）即 on 上述 42 op；shadow 先行同理
`MBOT_RUST_EXEC=shadow`。默认仍 off、allowlist fail-closed；
二进制须经 install 构建落 `rust-bin/batchXX-core` 并写
`SHA256SUMS` 验签后才执行。本批未部署、未推送。

## Batch B 已接线（tgbot，22/325 batch100-114，staging 未部署）

batch100-114 共 325 op；此前已接线 5（batch112 三 + batch114 二）。
本批新增 22 wired，逐 op 纯度/守卫依据在 `rust_bridge._WIRING`
batch B 段（machine-checkable），调用点：

| 模块 | wired op | 调用点 |
|---|---|---|
| batch101 | validate_proxy, fmt_key_line | handlers_client.validate_proxy_url / fmt_ssh_key_line |
| batch102 | free_profile_name, has_section_ci, valid_pem, is_default_target | handlers_client 同名函数 |
| batch104 | parse_hog_pid, parse_kill_output, build_kill_command, build_drop_caches | handlers_client 同名函数 |
| batch107 | count_running, password_expired, read_version | handlers_menu._count_running_instances / admin_password_file_expired / read_panel_version |
| batch108 | service_status, is_git_repo | client_ops 同名函数 |
| batch109 | validate_subdomain, build_fqdn | bind_domain 同名函数 |
| batch110 | parse_cpu_model, parse_ipv6_disabled, parse_global_ipv6, markup_equal | cpu_model / ipv6_toggle / menu_tracker |
| batch114 | menu_label | i18n.menu_item_label |

原则：IO/clock/env/store 读取在 Python dispatch 前完成，payload
只含已读纯数据；密钥不跨桥（带 @ 凭据的代理 URL、私钥文本、OCI
config 文本、密码文件路径、实例 id/名均不传）；错误文案由 Python
重导，只传判定字段；副作用在 Python dispatch 后恰一次。语义差异
形态在调用点守卫、只走 Python（逐 op 守卫见 _WIRING）。

未接线（未注册，fail-closed）：batch100/106/111 全部 op 结果带
calls/logs 副作用标记（桥拒绝）；文案镜像已漂移（welcome/help/
oracle_menu_text/action_verb/guard_label/cf_error_text/
build_result_text 与 v3.63 现行文案不一致）；validate_pasted_key
spec 有误（垃圾/空输入判 valid=true，已由 machine-ops
validate_public_key 覆盖）；parse_oci_config/extract_oci_block
payload 含 OCID/指纹；其余为无纯消费调用点或低价值高风险
（unwrap_data/normalize_bind_instance 等）。batch112 余 op 与
batch113（mcp_server）非 tgbot，不在本批范围。

注：batch108 输入键 `result` 是桥保留字，crate 新增 `outcome`
别名（fixture/spec 旧键仍兼容，差分 2850/2850 不变）；接线
payload 用 `outcome`。另发现存量问题：`_free_profile_name` 对
含空格等非法 base 无限循环（候选名永不匹配 PROFILE_NAME_RE），
本批守卫使该形态不进 Rust、行为保持原样，未顺手改语义。

### Batch B 差分证据

- 真实函数差分（fixture 输入去重 + 边界例，只比消费字段）：
  277/277 零不一致（22 op）。
- 三态 shadow/on：`python3 rust/batchb_shadow_differential.py`
  56 例（47 进 Rust + 9 守卫），shadow compared=47、mismatch=0、
  invalid_result=0，on served=47，三态返回值全等。
- 单元测试：`tests/test_rust_batchb_wiring.py`（注册表/校验/
  fail-closed/裸信封 dispatch），与 test_rust_bridge 合跑 65 过。
- 脱敏：改动文件真实端口零命中（哈希例外不涉及）。

### Batch B 可 on 清单

部署后先 shadow 观察零 mismatch，再 on 并显式列名：

`MBOT_RUST_EXEC=on` +
`MBOT_RUST_EXEC_MODULES=batch101,batch102,batch104,batch107,batch108,batch109,batch110,batch114`
（与既有模块合并列名；未列名模块 fail-closed 不放行）。

## batchA 已接线（115–119，26/103）

五核为影子池重建规格，与生产 Python 多处不一致（115 表单
形状 mem/disk/key_mode/root_mode/pubip vs 生产
memory_gb/disk_gb/ssh_key/root_login/public_ip_mode、intel
规格 E4 vs 生产 E2、标签文案；116 type 大小写、success
判定；117 路径/链名/候选网卡、burst；118 env 名/方法名/
NotImplemented 文案/region 默认；119 notes 模板）。只接
标量判定字段且守卫域内规格==生产者；守卫域外只走 Python，
校验层（`_validate_batcha` 精确键集+类型+语义界）亦拒绝
域外形态（如 shape_note 的 intel/custom）。calls/logs
标记只接受顶层空列表，非空一律拒绝回退。信封：五核
schema_version/op 回显不一致（116 全、117/118/119 无 op、
115 皆无），桥对 batchA 模块接受 {ok,result} 且回显存在
时必须一致，二进制仍走 SHA256SUMS 验签。payload 顶层
`version` 是桥保留键，changelog_section 用规格别名 `tag`。

| module/op | Python 调用点 | 消费字段 / 守卫 |
|---|---|---|
| batch115/parse_boot_int | tgbot.boot_form._parse_int | [ok,value]；ASCII 整数/空/纯字母，Unicode 数字/下划线/浮点串只走 Python |
| batch115/shape_note | tgbot.boot_form.resolve_shape | shape；cpu arm/amd/None，intel/自定义只走 Python，note 文案 Python |
| batch115/arch_for_shape | tgbot.boot_form.resolve_arch | arch；cpu arm/amd/intel/None |
| batch115/image_region | tgbot.boot_form._image_region | region；完整 OCID/占位符/None |
| batch115/delay_summary | tgbot.boot_form.resolve_delay | 排序首尾 [min,max]；int 延迟 |
| batch115/spec_for_form | tgbot.boot_form.resolve_spec | [ocpus,mem]；amd 或 arm+int 规格 |
| batch115/ad_region | tgbot.boot_form.region_of_availability_domain | region；-AD-<n> 标准形态/空 |
| batch115/region_mismatch | tgbot.boot_form.deploy_region_mismatch | mismatch 布尔；region 小写、AD 标准形态，文案 Python |
| batch115/display_name_for_shape | tgbot.boot_form.generate_display_name | ARM_/AMD_ 日期名；时钟 Python 读入作 epoch |
| batch115/normalize_boot_script | tgbot.boot_form._normalize_script | text（去规格尾换行）；首尾仅换行 |
| batch116/validate_cf_id | clouds.cloudflare._validate_cf_id | ok 布尔；抛错文案 Python |
| batch116/safe_cf_path | clouds.cloudflare._validate_api_path | ok 布尔；带前导斜杠无空白 |
| batch116/cf_api_path | clouds.cloudflare._safe_path | path；白名单模板，非法/缺失 Python 复核抛原错 |
| batch116/cloudflare_client_init | CloudflareClient.__init__ | auth_mode；只传凭据存在性，env/header 留 Python |
| batch116/parse_cf_response | CloudflareClient._parse_response | kind 分类；success 须 True+2xx，文案/retry/抛错 Python |
| batch116/validate_cf_fields | CloudflareClient._validate_record_fields | ok 布尔；type 大写 ASCII |
| batch116/public_addresses | clouds.cloudflare._public_endpoint_addresses | 全公网布尔；DNS Python 解析，IPv6 特殊段守卫 |
| batch117/load_bark_settings | oracle_traffic_guard.load_bark_settings | server；只传存在性，密钥不跨界，无尾斜杠/空白 |
| batch117/safe_iface | oracle_traffic_guard._safe_iface | iface 或 eth0；超长/./- 开头只走 Python |
| batch117/sshd_config_files | oracle_traffic_guard._read_sshd_port_files | 首个 Port；内容 Python 读入，port=/Tab/0 只走 Python |
| batch117/rx_tx_gib | oracle_traffic_guard.get_monthly_rx_tx_gb | [rx,tx] GiB；恰 3 位小数才双跑 |
| batch117/circuit_chain_last | oracle_traffic_guard._chain_last_rule | 链尾行；命令 Python 执行 |
| batch117/safe_rate_value | oracle_traffic_guard._safe_rate_limit | rate；大写/空白/0 速率只走 Python |
| batch119/version_key | auto_release.ver_key | [x,y,z] 或 None；ASCII 无空白 |
| batch119/changelog_section | auto_release.changelog_section | [date,body]；标准标题、目标段非空首段带日期 |
| batch119/tidy_changelog | auto_release._tidy | text；无连续空行折叠形态 |

117/119 为独立脚本：未设 MBOT_RUST_EXEC=shadow/on +
MBOT_RUST_EXEC_MODULES 含本模块时零导入走 Python
（traffic_guard 单文件部署 /usr/local/bin、auto_release
在 GitHub Actions 的现状不变）；启用还须同布局存在
rust_bridge.py 与验签 rust-bin。

### batchA 未接线（77，wired=False）

逐 op 理由在 `rust_bridge._BATCHA_UNWIRED`。归类：表单/
配置/preset 形状与文案重建不一致（115 多数、118 全部：
config 存凭据不跨界且 env/方法名/文案/默认不一致、无纯
判定消费点）；HTTP/subprocess/文件/网络副作用 calls
标记（116 请求类、117 命令类、119 gh 类）；密钥/密码/
Bark 配置不跨界（password_cloud_config、build_boot_
user_data、read_bark_config、bark_notify）；随机/时钟/
构造器无判定消费（root_password_shape、cloudflare_error、
*_constants）；logs 标记路径（monthly_tx_gib 不健康、
iptables_backend 缺失、circuit_chain_broken 不一致）。

### batchA 差分证据

- crate 差分：115 3424/3424、116 972/972、117 1631/1631、
  118 1141/1141、119 656/656，错误信封各 3/3；fuzz
  3200/2200/3200/900/800 全过。
- shadow 双跑 `rust/bridge_batchA_differential.py`：26 op
  真实调用点 103 例 off/shadow/on 三态返回值/异常全一致，
  shadow compared 74、mismatch 0、invalid_result 0、
  run_failed 0，on served 75；守卫例断言不触发 Rust；
  未接线 77 op 断言 on 态不执行 Rust。
- 单元测试 `tests/test_rust_batcha_wiring.py` +
  test_rust_bridge 合跑 63 过；test_boot_form/
  test_cloudflare/test_clouds_stubs 160 过。
- 脱敏：改动文件真实 SSH 端口零命中（requirements.lock
  哈希例外不涉及）。

### batchA 可 on 清单

可 on（部署后先 shadow 零 mismatch 再 on 显式列名）：
batch115、batch116（生产进程内调用点）。
batch117、batch119 代码已接但默认关：traffic_guard
单文件部署与 auto_release Actions 环境无 rust_bridge/
rust-bin，须先改部署打包（同布局带桥+验签二进制并设
env）才可 shadow/on，在此之前列名亦 fail-closed 走
Python。batch118 无 wired op，列名不放行任何判定。
`MBOT_RUST_EXEC_MODULES=batch115,batch116`（与既有模块
合并列名；未列名模块 fail-closed）。
