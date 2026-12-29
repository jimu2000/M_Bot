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
