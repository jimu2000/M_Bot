# Batch67 SPEC — web/routes/inspect 纯逻辑

- 规格来源：老大 2026-12-25 18:22 CST 互联规格（VERSION 3.42），合成实例/计划，不部署、不接执行、不推 GitHub。
- 协议：stdin 一行 JSON `{"schema_version":1,"op":...,"input":{...}}`，stdout `{"ok":true,"result":...}`；错误码 bad_json / bad_schema_version / unknown_op / bad_input / internal，失败非零退出，Python 侧回退原实现。
- 25 op：inspect_paths / registry_load / registry_save / registry_list / registry_get / registry_add / registry_delete / registry_set_enabled / registry_reset / run_inspection / notify_text / list_reports / job_id / run_job / sync_jobs / refresh_scheduler / start_scheduler / stop_scheduler / inspect_list_route / inspect_create_route / inspect_delete_route / inspect_run_route / inspect_reports_route / inspect_body_defaults / inspect_constants。
- 纯逻辑：无网络/文件/环境/系统时间；副作用只以 status/body/call/refresh/thread/write/notify 标记表示。

## 语义要点

- paths：data/inspect_schedules.json、data/inspect_reports。
- registry_load：OSError/Value 或非 list 空，list 原样。save atomic_write 标记。list/get 保序、首个 id 相等否则 None。
- registry_add：validate cron 标记（error_text 先行）；targets 空/非 list「targets 不能为空（实例 OCID 列表，或 ["all"]）」；每项 all 跳过，非 str/非 ocid1.instance.oc1. 前缀「targets 里的值必须是实例 OCID 或 "all"，收到 {target!r}」；max id 中全部 isdigit 字符拼接 int 最大，id insp+max+1，cron validated、targets copy、enabled bool、created now，append save。
- registry_delete：kept id 不等，全同假不 save，否则 save 真。set_enabled 首个相等改 bool save 返回，否则 None 不 save。reset save []。
- run_inspection：targets 或 [all]，report scheduleId/cron/startedAt/generated int/targets/instances 空/volumes 0/quota None/errors 空；wanted all 含则 None 否则 set，保序过滤 id/name/state，missing sorted 逐条 errors「实例不存在或无权查看：{missing}」；volumes live 非 TERMINATING/TERMINATED count、total size 或 0；quota a1 usedOcpu/capOcpu/usedMem/capMem、e2 count/limit、boot usedGB/limitGB、overallOk，overall 假 errors「免费额度已超限，请检查配额页」；OCI/Value errors「巡检查询失败：{sanitized}」保留已填部分；finishedAt、ok errors 空；makedirs/write name {id}-{int(started)}.json，OSError 静默；notify 真通知标记。
- notify_text：running/stopped 精确计数，status ok「✅ 正常」否则「⚠️ 有问题」，lines【巡检 id】status / 实例：n 台（RUNNING r，STOPPED s）/ 启动盘：count块，totalGB / errors 前 5 • error；send 异常静默（标记外）。
- list_reports：list OSError 空；names sorted reverse，regex ^[A-Za-z0-9_-]+-\d+\.json$，读/JSON OSError/Value 跳过，dict setdefault reportFile，达到 limit break。
- job_id inspect-{id}。run_job 缺/enabled 假跳过，run 异常 print「巡检计划 {id} 触发失败：{exc}」。
- sync_jobs：scheduler 缺跳过；删 job.id inspect- 前缀含 refresh；enabled 计划 CronTrigger cron，Value/Type/Key print「巡检计划 {id} 的 cron 无效，已跳过：{cron!r}」；add run_job trigger args id replace。
- refresh_scheduler lock sync 标记。start_scheduler 已有返回同；deps 缺 print「警告：APScheduler 未安装，巡检调度器无法启动，请先 pip install apscheduler。」None；新建 sync，add refresh interval 60 id inspect-refresh replace，start。stop_scheduler 有 shutdown wait 假置 None。
- 路由：list ok schedules；create add Value 400、refresh、201 ok schedule；delete 假 404「巡检计划不存在：{id}」、refresh ok id；run 缺 404 同上、thread daemon run_inspection schedule、202 ok id status running；reports ok reports limit 20。
- body_defaults cron 必填、targets []、enabled 真。constants env MBOT_ENABLE_INSPECT_SCHEDULER=1、sync 60、reports 20、prefix ocid1.instance.oc1.、job inspect-、refresh inspect-refresh。

## 重建歧义（待老大核）

- 输入字段名与返回形态：路由统一 {status,body} 带 call/refresh/thread 标记；registry_add 返回 [bool,schedule|msg,...]、delete/set_enabled 返回元组序；run_inspection 返回 {report,write,notify}，report 字段名 scheduleId/startedAt/generatedAt/finishedAt/reportFile、volumes {count,totalGB} 为设计。
- run_inspection error_stage 阶段枚举 resolve/list/attach：resolve/list 不填、attach 填 instances 后报错（保留已填部分为推导）；missing 逐条一条 error；summary quota 原样透传、summary 非 dict quota null；instances 字段别名 name/display-name、state/lifecycle-state，volumes size 别名 size-in-gbs/sizeInGBs/size；started 非数字 generated 0；write_error 真 reportFile null。
- registry_add cron 校验顺序在 targets 之前、validated_cron 空回退 cron、created_at 字段名假设；id 数字拼接只认 ASCII isdigit、超 i64 按 0；repr 单引号近似。
- notify_text 启动盘行空格「count块，totalGBGB」为推导；volumes 缺项按 0。
- list_reports contents 形态 dict name->parsed（error 键真跳过）；limit 非 int 按 20；sorted reverse 字符串序。
- sync_jobs jobs 为 id 字符串列表、trigger_errors dict id->kind；removed 含 refresh；added trigger {cron} 形态假设。
- start/stop/refresh scheduler 标记串 <existing>/<new>；create body enabled 缺省真；reports_route 截断前 20；constants routes 路径/method 为语义推导（/api/inspect/...）。
