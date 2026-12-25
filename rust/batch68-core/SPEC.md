# Batch68 SPEC — web/routes/quota 纯逻辑

- 规格来源：老大 2026-12-25 18:25 CST 互联规格（VERSION 3.42），合成 profile/实例、token 只传有无，不部署、不接执行、不推 GitHub。
- 协议：stdin 一行 JSON `{"schema_version":1,"op":...,"input":{...}}`，stdout `{"ok":true,"result":...}`；错误码 bad_json / bad_schema_version / unknown_op / bad_input / internal，失败非零退出，Python 侧回退原实现。
- 15 op：clear_quota_cache / quota_cache_get / quota_cache_put / quota_summary_route / format_a1 / a1_route / a1_health_route / audit_helpers / notify_downscale / run_downscale / a1_audit_route / batch_downscale_route / can_launch_route / quota_body_defaults / quota_constants。
- 纯逻辑：无网络/文件/环境/系统时间；副作用只以 cached/cache_key/call/audit/thread/clear 标记表示；token 只传 token_present 有无，不入值。

## 语义要点

- clear_cache：先 clear_oci_cache(profile) 标记，profile None 全清，否则删 key[0]==profile 保其余顺序。cache 条目 {key 数组, expires, payload}。
- cache_get：refresh 真 None，entry 真且 now<expires 返回 payload 否则 None。cache_put：expires now+30 覆盖同 key。
- summary_route：resolve/summary Value 400、OCI 标记 502，profile_name profile 或 default，key [profile, region, summary]，cached 非 None 直接返回，summary instances/volumes refresh 标记，payload ok/profile/profileLabel/summary 写缓存，错误不缓存。
- format_a1：cap/used 或 0，over max(0, used-cap)，over 任一 >0，instances id/name（display_name 回退）/ocpus/memoryInGBs（memory_gb 回退）/state（缺 RUNNING）。
- a1_route 同 summary，key a1，usage instances refresh，payload ok/profile/a1 format。health_route key a1-health，result health，payload ok/profile/health。
- audit_helpers：resolver resolve_profile(profile)，instances cached refresh 标记。
- notify_downscale：chat bark 或 allowed 首个，token/chat 缺跳过，notify_dual group a1-downscale 标记，异常 warning type 名。
- run_downscale：resolve Value/OCI append_log「批量降配启动失败：{exc}」、status failed、result status failed total0 success0 fail0 skipped0 done 空 failed [{name label, error exc}] skipped 空、notify「⚠️ A1 批量降配未开始」「账号 {label}：连接失败（{exc}），未降配任何实例。」；成功 resize 标记后 clear profile，execute progress/notify/stop_event 标记，set_result/status result.status。
- audit_route：key [a1-audit]，cached 直接，audit sorted profiles、resolver/label/instances refresh 标记，payload ok summary accounts 写缓存。
- batch_downscale：confirm 假 400「批量降配需要确认：请求体须含 confirm=true（降配会重启运行中的实例）」；profile body 或 default，不在 profiles 400「未知账号：{profile}」；target 任一 <1 400「目标 OCPU 与目标内存都必须大于 0」；memory<ocpu 400「目标内存（GB）不能小于目标 OCPU 数（A1.Flex 要求每台内存 GB 数不小于其 OCPU 数）」；resolve/usage refresh 真 Value 400 OCI 标记，plan usage instances 或 [] Value 400，feasible 假 400 reason，actions 空 ok task None profile plan message reason；audit a1_batch_downscale username「{profile}（{label}）{n} 台 A1 降配到 {ocpu} 核/{mem}GB（只降配、不删除）」；create type detail「A1 批量降配（{label}）：{n} 台 → {ocpu} 核/{mem}GB」label「A1 批量降配（{label}）」thread daemon；ok task profile plan message「批量降配已开始：运行中实例降配时会重启；只降配、不删除任何实例；容量不足时后台自动重试，完成后通过 Telegram 与 Bark 通知。进度见任务页。」顺序如上。
- can_launch_route：key [profile, region, can-launch, shape, ocpus, memory]，cached 直接，can_launch 标记，payload ok/can_launch/reason 写缓存。
- body_defaults：CanLaunch shape 必填 ocpus0 memory0；Batch profile 空 target_ocpu4 target_memory24 confirm 假。constants ttl30 routes summary/a1/health/audit/downscale/can-launch。

## 重建歧义（待老大核）

- 输入字段名与返回形态：路由统一 {status,body} 带 cached/cache_key/cache_put/call/audit/create/thread 标记；clear 返回 {clear_oci_cache,cache}、cache_put 返回 {cache,expires,ttl}、cache_get 直接 payload/None；format_a1 字段名 capOcpu/usedOcpu/overOcpu/capMem/usedMem/overMem/over 为设计。
- error_stage 阶段枚举 resolve/summary/usage/plan/can_launch × value/oci：resolve 阶段在 cached 检查前、其余在 cached 后（错误不缓存、cached 直接为推导）；未知 stage 按 summary 类处理（cached 后 400）；oci 502 标记串 `<oci_error:...>`。
- region 取 cli_region 或 region；profile_name profile 或 default（空串回退）；summary label 字段名 profileLabel。
- format_a1 usage 字段 cap_ocpu 等并兼容 capOcpu 别名；instances 非 dict 跳过；name/memory/state 回退链与 state 缺省 RUNNING 为推导；over 整数化。
- notify_downscale allowed 顺序原样首个、error 字符串作 warning type 名、真值非字符串按 Exception；run_downscale 成功 status 缺省 done、plan 透传。
- audit_route profiles sorted 按 str() 后排序；result summary/accounts 透传。
- batch_downscale target 缺省 4/24（None 时）、数字文案 str() 近似、label 缺省 profile、plan feasible/reason/actions 形态假设。
- can_launch 输入 can_launch 优先、缺时 ok 回退；body memory_gb 优先 memory 别名。
- constants routes 路径/method 为语义推导（/api/quota/...）。
