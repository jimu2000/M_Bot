# Batch82 SPEC — web/tasks 前半（VERSION 3.42 重建）

规格来源：老大 2026-12-25 19:12 发的 tasks 前半规格（计划签名校验/任务注册表/DD 载荷/镜像端口防火墙/DD 启动），合成 profile/实例，凭据只传存在性，签名只用假 key。

## 接口
- Rust 二进制 stdin/stdout JSON，`schema_version=1` 信封，op 分发，错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，失败非零退出，失败回退 Python。
- 30 op：plans_signature/sign_plans_envelope/verify_plans_envelope/validate_keys_file/task_registry_init/tasks_file_path/recover_tasks/create_task/get_task/list_tasks/attach_stop_event/get_stop_event/update_task/append_task_log/set_task_status/set_task_result/cancel_task/delete_task/reset_tasks/guard_keys/guard_from_payload/dd_payload/image_region/validate_image_region/resolve_grab_image/effective_dd_port/sync_ssh_firewall/running_blocking_task/start_dd/tasks_constants。
- 纯逻辑：无网络/文件/环境/时间/unsafe；副作用只以 call 标记表示。SHA256/HMAC 手写，canonical JSON sort_keys 紧凑分隔、ensure_ascii=False。

## 文案逐字
ssh_keys_file 空/非 .pub/.oci/受限前缀/不存在/超 64KB/无法读取/空文件/逐行无效；镜像区域不一致；防火墙同步行；DD 未配置受保护名单/受保护拒绝/无公网 IP/未运行/正在跑任务/无密码/密码不符合要求/开始日志/取消/初始化完成与失败。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict、错误 {ok:false,error[,status]}、task public 剥 stop_event 与 _ 前缀键）。
- plans_signature key 输入为假签名 key（key_present=false 时 signature 为 null），缺省 fake-signing-key；verify expected 缺省按 plans 现算，reason 枚举设计。
- validate_keys_file 校验顺序：空→非 .pub→.oci→受限前缀→非 require 返回→存在→大小→读取→逐行；valid_map 覆盖、基本公钥前缀校验、repr 单引号近似。
- registry record 形态与 create 缺省 id task-1/status pending；cancel has_stop 分支与 request 分支；delete_result 缺省真。
- dd_payload support 五文件名/remote/mode 沿 batch81 设计；bark 二文件 600；guard identity 为 type+base64 两段，user 去重按 identity，guard 优先；combined_script security+user 双换行拼接；warnings 文案设计。
- resolve_grab_image table 字典形态、区域相等直返 table、否则 resolved-or-table；effective port dd 假 22/归一化错 16789。
- sync_firewall result 形态与 log 标记；running_blocking kinds 缺省 dd/change-ip、detail+label 含 id。
- start_dd events outcome 模拟（done/cancelled/timeout/init_failed/trigger/host）、actual_port/save_error、payload 只回 keys 列表、notify 形态；trigger recorded-or-22、new recorded-or-16789。
- constants plan_defaults/shapes/max 4/24/sync 60/cutoff 1795968000/prefixes 为语义推导。
- strip/split/lower/contains/repr 近似；canonical 数字格式近似（整数/简单小数一致）。
