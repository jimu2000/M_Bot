# Batch98 SPEC — handlers_extra 后段五 TFTP/A1/邮箱域名/计划（VERSION 3.52，zh）

规格来源：老大 2026-12-25 互联规格（handlers_extra 后段五，VERSION 3.52，合成 profile/实例，凭据只传存在性）。Python 规格 `batch98_pure_spec.py` 为差分基准，Rust 为镜像；影子池，未部署、未接执行。

## 信封
- 请求 `{"schema_version":1,"op":...,"input":{...}}`，stdin 上限 1MiB。
- 成功 `{"ok":true,"result":{...}}`；失败非零退出，错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，失败回退 Python。
- 纯逻辑：无网络/文件/环境/系统时间/unsafe；副作用只以 calls/logs/text/keyboard/store/pending/register 标记表示；合成 IP 全为 203.0.113.x/198.51.100.x 文档段，token 只传存在性。

## Ops（16）
tftp_operator / tftp_status_lines / tftp_minutes_keyboard / tftp_resolve_source / handle_tftp / tftp_callback / a1_resolver / a1_list_instances_args / fmt_a1_audit / handle_a1_audit / a1_callback / run_a1_downscale / handle_email_domains / email_domains_callback / handle_plans / plan_callback。
返回统一扁平 dict：`{ok, action, text, keyboard:[[{text,callback_data}]], calls:[], logs:[], ...}`。

## 关键文案
operator None→tg:?、username/full_name/id 优先；status enabled✅/⬜、node/expires/source/auto_off、files_ready missing join⚠️/就绪 EFI、panel_security 假⚠️、UDP 69 说明；minutes 15/30/60 prefix:minutes、tf:list；resolve kind 默认 server、instance cli 假错/fw subnet_id/subnet cidr-block|cidr_block 假错 normalize、server egress normalize 加 /32、all 0.0.0.0/0、custom source 假错、其他非法 repr；handle enabled tf:off、假 server/all/custom/instance、o:menu；callback answer/list/off 已关闭/确认 node source 关闭说明 confirm tftpoff、kind3 custom pending tf_cidr prompt/instance list 错 RUNNING 空/存 tf_instances rows tf:inst/其他 pending kind profile region minutes、inst int 错-1 越界过期 pending instance/name/profile/region、on4 minutes options custom source 过期 pending source_kind auto_off resolve node 错 lines firewall UDP all⚠️ confirm tftpon、unknown 参数错误。
A1：resolver cli compartment、list include_shape_config 真；fmt summary total/over 默认 0、accounts label profileLabel/profile/?、ok 假查询失败、used/cap ocpu mem 默认 ?、over⚠️；handle audit sorted profiles resolver label list 错、存 a1_audit、over rows 📉 label 目标 4 核/24GB a1:down、o:menu；callback len3 down、acct over 假过期、resolver list 错、raw display_name、plan 目标常量、feasible 假❌ reason/方案不可行、actions 空无需、pending profile plan chat、lines label 目标 len actions name/id from/to、只降配通知 confirm a1downscale；run resize cli profile、notify dual group a1-downscale 错 log、execute 错 log notify⚠️ profile exc 吞、token 存在性。
邮箱域名：list 错、存 em_domains、em:new、rows name/id em:detail、o:menu、len/暂无；callback list/new pending em_domain prompt、detail/del int 错-1 越界过期、del pending id name ⚠️ confirm delemaildomain、detail dkim 错 active dkims lines selector/state/无未生效、rows del/list、unknown。
计划：handle fmt keyboard（shape 去 VM.Standard.、enabled✅/⏸️、id cron ocpus memory、空面板任务页）；callback split max2 len3 参数、plan None 不存在、toggle set_enabled not enabled ✅ handle_plans、delete ⚠️ cron ocpus memory confirm delplan register、unknown。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict、键盘 `[[{text,callback_data}]]`、calls/logs/store/pending/register 标记、confirm 流程 `confirm:<kind>:<target>`）。
- error_stage 枚举 resolve/list/execute/notify/other；未知 stage 按通用 fmt_error；handle_* 任一 error/error_stage 即失败文案；run_a1_downscale 非 notify stage 均按 execute 失败、notify_error 标志模拟通知失败 log。
- TFTP status 字段 enabled/node|node_ip/expires|expires_at/source/auto_off|stop_after/files_ready/missing/panel_security；pending {kind|source_kind,profile,region,instance_id,name,source,minutes,auto_off}；custom pending kind=tf_cidr；tf:inst 索引基于 RUNNING 过滤列表（无 RUNNING 时回退全列表）；normalized 覆盖 normalize 结果；server source 无 / 时加 /32。
- A1 目标常量假设 4 核/24 GB；accounts 列表或 dict（key 作 profile）；used_ocpu/ocpu/used、cap_ocpu/cap、used_mem/memory/mem、cap_mem 别名；ok 缺省真；plan {feasible,reason,actions[{instance_id|id,name,from|current,to|target}]}；raw_instances display_name 补名；profiles sorted 后逐个 audit calls。
- 邮箱域名 status {active,dkims[{selector|name,state|status}]} 与 domain 内嵌字段互为回退；em:detail/del 索引严格非负。
- 计划 plan 由输入 plan 或 plans 按 id 查；toggle updated 列表覆盖重渲染、缺省仅该计划；memory_gb/memory/memoryInGBs 别名；pl:toggle/delete:<id>，id 可含冒号（split max2）。
- strip/upper/format 近似；数值 s() 浮点整数化；非法 kind repr 用单引号近似。
