# Batch63 SPEC — web/routes/boot_shrink 纯逻辑

规格来源：老大 2026-12-25 互联对话下发的 boot_shrink 路由规格（VERSION 3.42），合成实例/盘/备份，密码只传有无。影子池批量交付，未部署、未接执行、未推 GitHub。

统一信封：`{"schema_version":1,"op":...,"input":{...}}` → `{"ok":true,"result":...}`；错误码 bad_json / bad_schema_version / unknown_op / bad_input / internal，失败非零退出，Python 侧失败回退原实现。纯逻辑：无网络/文件/环境/系统时间，副作用只以标记表示。

## Ops（7）

- `parse_target(value)`：`int(str(value).strip())`，失败或 ≤0 → `[false,"target_size_gb 必须是正整数（GB）"]`。bool 检查在 int 后实际不触发（`True`→`int("True")` 失败）。
- `safe_public_ip(ip,error)`：error 真 → None，否则 ip 原样。
- `resolve_inputs(instance_id,detail,backup,old,new,helper,helper_id,target,require_stopped)`：detail/backup/helper 取 `data` 或自身；name 取 display 或 id 末 4；state upper。require_stopped 且非 STOPPED（RUNNING 专属文案/其他带状态）；backup 非 AVAILABLE（文案带原值）；old/new size 缺失、新盘≠target、新盘≥旧盘、helper 非 RUNNING 依次报错。成功返回 instance_name/state/backup_name/backup_state/backup_size_gb/old_volume/new_volume/old_size_gb/new_size_gb/helper_name/helper_state。
- `plan_route(instance_id,query,total_now,resolved,error_stage,error_text)`：四 ID（new/old/backup/helper 顺序）strip 空 → 400「field 不能为空」；parse target 400；resolve/total ValueError 400、OCI 标记 502；require_stopped 假、ID strip 后 call 标记；total_after = delete_old 时 total−old 否则 total；body ok/instance_id/instance_name/state/old/new/helper/backup_name（display 或 id）/backup_state/backup_size_gb/delete_old/delete_backup/backup_note/singapore_total_after_gb。
- `shrink_route(instance_id,body,profile,default,resolved,helper_ip,target_ip,password_present,guard_key,key_exists,recorded_port,task_id,error_stage,error_text,sanitized)`：confirm 假 400；四 ID 空 400；target bool/非 int/≤0 400 同 parse 文案；resolve require 真；helper_ip 假 502；guard strip，空且 `/root/.ssh/rbot_guard` 存在（key_exists）用它；password/key 都无 400；runner 只带 helper_ip/password 有无/key 有无与来源/helper strip；recorded_port 异常以 None 输入；params 四 ID strip/target/delete_old/delete_backup/expected=target/target_ip/ssh_port；notify 只记 token/chat 有无标记不入值；start ValueError sanitize 后含「正在缩容/正在换盘」409 否则 400，OCI 标记；成功 clear instances/volumes/quota（profile 或 default）+ cloudreport，body ok/instance_id/task_id/message「启动盘缩容已开始，进度请在任务页查看」。
- `shrink_body_defaults`：四 ID 空、target 0、delete_old 真、delete_backup 假、confirm 假。
- `shrink_constants`：backup_note、guard 路径、plan require 假/post require 真、routes plan/post。

## 重建歧义（待老大核）

- 输入字段名与返回形态假设：路由统一 `{status,body}` 带 call/runner/params/notify/clear/log/require_stopped 标记；resolve 返回 `[bool,dict|msg]`；resolved 可传 dict 或 `[bool,dict|msg]`。
- detail/backup/old/new/helper 字段名按 display-name/lifecycle-state/size-in-gbs，兼容 display_name/state/size 别名；upper 按 Unicode 大写近似；name 非字符串真值原样。
- parse_target int 近似：符号/下划线规则按 Python，超 i64 按失败；float 字符串失败。
- error_stage 阶段枚举 resolve/total/start × value/oci，未知 stage 按无 stage；oci 502 标记串 `<oci_error:...>`。
- plan total_now 非数字时 total_after 原样透传；delete_old/delete_backup 缺省真/假。
- shrink notify 有无缺省真；clear 标记形态 `instances:<profile>` 等；routes 路径为语义推导；body_defaults required 清单假设为空。
