# Batch96 SPEC — handlers_extra 后段三 定时任务前段（VERSION 3.52，zh）

规格来源：老大 2026-12-25 互联规格（handlers_extra 后段三，VERSION 3.52，合成 profile/实例，凭据只传存在性，时间作输入）。Python 规格 `batch96_pure_spec.py` 为差分基准，Rust 为镜像；影子池，未部署、未接执行。

## 信封
- 请求 `{"schema_version":1,"op":...,"input":{...}}`，stdin 上限 1MiB。
- 成功 `{"ok":true,"result":{...}}`；失败非零退出，错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，失败回退 Python。
- 纯逻辑：无网络/文件/环境/系统时间/unsafe；副作用只以 notify/logs/calls/state/last/reminded 等标记表示；凭据只传存在性（guard_present），合成 IP 全为 203.0.113.x 文档段。

## Ops（9）
check_instances_job / watchdog_patrol / monitor_rules_step / traffic_guard_step / traffic_guard_profile / keepalive_step / daily_report_job / ssl_check_job / billing_check_job。
返回统一扁平 dict：`{ok, action:"job", notify:[{chat,text,group?,dual?,pin?}], logs:[], calls:[], ...}`。

## 关键文案
监控检查失败、🔔 状态变化、▶️ 自动启动/保活启动、自动启动失败、看门狗阻断（主机密钥变更，group=watchdog-patrol dual）、看门狗异常自动重装/网络修复、监控规则检查失败、🛑 自动停止（used 两位小数）、流量提醒/🛡️ 已执行未执行无运行（菜单 37）、保活检查失败/连续失败已放弃/第 N 次、每日报告未记录菜单 29/生成失败/发送失败 raised、SSL 检查失败/已过期/今天到期/还有 N 天（30 天 due）、⚠️ 账单告警（group=oracle-billing dual pin）、已停止/停止失败/仍在运行付费实例。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict、notify/logs/calls 标记、state/last/reminded 回写形态）。
- error_stage 枚举 list/attach/start/probe/summary/send/other；未知 stage 忽略按无错处理；step_errors 逐步骤 dict、probe_results 逐实例 dict、start_results/run_result/prune_result 形态。
- check_instances：monitor {on,chat,autostart}，interval 600，traffic/keepalive 带 skip_ids=started，其余步骤错误只 log。
- watchdog：间隔 3600、failed 重装冷却 21600（updated_at 解析失败 age=21600）、installing 跳过、signature 为排序 issue id 逗号拼接、should_notify 缺省按 signature 变化、network_only 全 network 或 records 标记、schedule force=非 network_only、guard_host/guard_host_present 显式假跳过、protected 跳过、instances_by_region 逐 region 错误 dict。
- monitor_rules：rules 列表 {enabled,stop_notify,auto_stop,threshold_gb,used_gb,instance_ids}，needs_auto_stop 恒假（profile 未定义分支），changes 缺省由 prev_states 推导，used 为 None 跳过阈值判定。
- traffic_guard：step 逐 profile 仅 DEFAULT 带 instances；profile cfg {enabled,chat,notify 缺省真,action notify/block/limit,threshold_gb,instance_ids}，非 DEFAULT instances 为 None 时以 fetched_instances 模拟拉取、list/attach 错通知查实例失败，used 缺省键 used_gb 优先于 used。
- keepalive：cfg targets/instance_ids、max_failures 缺省 3，state {chat,failures,gave_up}，targets 排序处理，name 缺省 …id 后 4 位，非 STOPPED 清 failures。
- daily：daily {on,chat}，chat 迁移 update_bot_data，summary {profile,monthly,text} + items 行，send 错 raised=true。
- ssl：cfg {domains,chat,reminded}，due=days<=30，未 due 移出 reminded，results dict 或列表。
- billing：outcome.results 逐 profile {error,alerts,has_paid,stopped,stop_errors,paid_running,live_ids}，任一 error 跳过 prune，alert dict {profile,amount,currency,text}。
- 数值/字符串近似：s() 浮点整数化、fmt2 两位小数、upper 状态比较、阈值原文回显。
