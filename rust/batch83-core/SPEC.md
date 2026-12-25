# Batch83 SPEC — web/tasks 中段（VERSION 3.42 重建）

规格来源：老大 2026-12-25 19:16 发的 tasks 中段规格（抢机通知失败/密钥文件/抢机运行启动恢复），合成 profile/实例，凭据只传存在性。

## 接口
- Rust 二进制 stdin/stdout JSON，`schema_version=1` 信封，op 分发，错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，失败非零退出，失败回退 Python。
- 11 op：notify_grab_success/notify_grab_failure/oci_error_code/pasted_keys_file/run_grabber/start_grab/resume_notify/relaunch_grab/finish_resumed_grab/acquire_resume_lock/resume_grabs。
- 纯逻辑：无网络/文件/环境/时间/unsafe；副作用只以 call 标记表示，日志以 logs 数组回。

## 文案逐字
开机成功通知部分失败/付费实例提醒部分失败/DD 未起初始化两式/已起 DD 初始化任务/VNIC IPv6 未读到；抢机失败正文与部分失败；配额不足停止抢机/抢机失败带 OCI 错误码/抢机已取消/抢机完成行；CPU 筛选只对 E2 生效/未配置 guard 密钥；重启后恢复抢机失败三式/🔄 重启后恢复抢机/恢复完成后缀。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict、logs/calls 标记、错误 {ok:false,error,logs,calls}）。
- notify_success：ip 回退 result.ip/public_ip、无 IP followup 形态、previous id 形态、password_present 来源、effective port recorded-or-16789/22、free 形状判定 A1.Flex/E2.1.Micro 精确匹配、boot notify 字段名、outcome/paid_outcome errors 形态、events outcome 枚举 done/ipv6/ipv6_failed/timeout/init_failed/trigger/host、payload keys/files 透传、enabled 缺省真。
- notify_failure：notify 空且无 notify_present 才跳过、label/region/profile 回退链。
- oci_error_code 手写扫描等价正则 `"code"\s*:\s*"([^"]+)"`（\\s 近似 ASCII 空白）。
- pasted_keys_file：validated 列表/False、temp 路径缺省、mode 384、content 拼接。
- run_grabber：target/allowed 形态与 E2 allowed_cpu 拷贝、spec/resume_spec/spec_error 分支、events.cpu 枚举与 cpu_unverified 日志文案、filtering/applies 缺省（E2 才 applies）、boot_guard 缺失时 target/hook 清空、grabber_run 参数字段名与缺省、successes dict 才签规格、error_stage 枚举 cancelled/quota/other/spec、progress_error 位置。
- start_grab：resolved 覆盖 image、detail/label 拼接、region_label 输入、task_id 缺省 task-1。
- resume_notify/relaunch/finish：profile/region 缺省 DEFAULT/ap-singapore-1、verified 缺省真、successes 首项、count 缺省 1。
- acquire_resume_lock：lock 路径 dirname/.grab_resume.lock、fd 缺省 3、mode 384。
- resume_grabs：records 过滤 origin web/kind grab/status pending-running/spec.params dict、verified_map/successes_map 按 id、actions finish/relaunch/failed、recover keep relaunch ids、lock 缺省真、registry 缺省 TASKS。
- strip/replace/contains/round-format 近似；elapsed 格式化 .0f。
