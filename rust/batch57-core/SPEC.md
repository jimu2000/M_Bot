# batch57 SPEC — web/routes/system+monthly_cost (VERSION 3.42)

规格来源：老大 2026-12-25 17:52 CST 两条规格（公开版 VERSION 3.42），合成采样/profile/费用。
统一标准：schema_version=1 信封、op 分工、错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal、
失败非零退出、失败回退 Python。纯逻辑：无网络/文件/环境/系统时间，采样与时间均为输入。
仅依赖 serde_json 1.0.157 (preserve_order, crates.io, MIT OR Apache-2.0) + std，见 DEPENDENCIES.md。

## Ops（22）
cpu_times, net_bytes, meminfo, cpu_model, process_rss, uptime_seconds,
health_status, system_status, detect_services, restart_decision,
monthly_route, account_labels, billing_report_route, billing_check_route,
daily_status_route, daily_update_route, daily_preview_route,
cost_guard_status_route, cost_guard_update_route, cost_guard_check_route,
system_monthly_body_defaults, system_monthly_constants

## 关键语义
- cpu_times: split 后 values=int(parts[1:])，total=sum，idle=values[3]+values[4]（缺第5列按0）。
- net_bytes: 无冒号跳过、name strip 为 lo 跳过，rx+=fields[0]、tx+=fields[8]。
- meminfo: key strip、int(rest 首字段)、重复覆盖。
- cpu_model: 首个 startswith "model name"，冒号后 strip，空/无/OSError → unknown。
- process_rss: 首个 VmRSS: round(kb/1024,1)，无/错 0.0。uptime: int(float(首字段))，错 0。
- health/system: cpu delta≤0 percent 0，否则 round(100*(1-idle_delta/total_delta),1)；
  memory used=total-avail、percent 仅 total 真时算，health GB=kb/1048576、system MB=kb/1024；
  disk GB=bytes/1073741824；network int(delta/interval)（截断），interval 缺 0.1。
- detect_services: unit 缺省 /etc/systemd/system；web 顺序 mbot-web→rbot-clone-web 首个
  .service 存在；无 → web/bot 皆 None；bot 只同前缀（rsplit- 首段 + -bot）。
- restart: web 缺 500「找不到面板服务（非 systemd 安装），请手动重启」；services=web+[bot]，
  delay 1、daemon、systemctl restart、check 假、stdout/stderr DEVNULL，message 按 with_bot。
- monthly: month 缺用 now_month，^\d{4}-(0[1-9]|1[0-2])$ 不符 400；key=month:{month}，
  refresh 假且 entry 未过期（monotonic<expires）返回缓存；totals 跳 error 账户、
  currency 缺 SGD、float(mtd_cost 或 0) 累加保序、round4；缓存 expires=monotonic+30。
- account_labels: name→label 保序；billing 无 counts，monthly 带 counts。
- billing_check: manual 真、stop_paid 假、alerts 合并 report（report 同键覆盖）。
- daily_update: fields.on；on 真且 current chat 缺时 bark 或 allowed 首个，真才写 chat_id。
- daily_preview: profile=default（在 profiles 内）否则首个否则 default；OCIError 记 error+oci 标记，
  其他异常 502「每日报告预览生成失败：exc」；成功记 preview，summary/items/text 标记。
- cost_guard_update: fields 只留 value 非 None（acknowledged 假保留）；ValueError 400。
- cost_guard_check: force 真，checked/skipped/triggered/errors 合并 report（report 覆盖）。

## 重建歧义（待老大核原文）
- 输入字段名与返回形态为设计假设：路由决策统一 {status,body}，带 cached/cache_key/
  cache_expires/fields/record/force/manual/stop_paid 等标记；cpu_times/net_bytes 返回
  [total,idle]/[rx,tx] 数组；detect_services 返回 {unit_dir,web,bot} 且 existing_files
  按文件名（非全路径）判定。
- health/system 字段名按规格设计（health camelCase、system snake_case），memory/disk
  percent 在 total=0 时按 0.0，interval=0 回退 0.1（防除零），network 负 delta int 截断。
- Python round banker 近似：Rust 用定点格式化（half-to-even、精确二进制值）实现 round1/round4；
  int()/float() 近似：非数字按 0、字符串数字可解析、bool 按 1/0。
- monthly budget 为调用方标记透传；mtd_cost 字符串数字 float 解析、非法按 0；
  error_kind 非 ValueError 一律 502 oci_error 标记（daily_preview 除外，见上）。
- account_labels profiles 按名字字符串列表、label 缺失回退 name、counts 透传缺失 None。
- daily_preview 成功 body 中 state_report 先合并、显式 profile/text/summary/items 覆盖；
  错误时不合并 state。billing_check/daily/cost_guard 的 report 合并顺序如上。
- body_defaults: DailyReport on 必填（None 占位+required 清单）；CostGuard 前九字段名与
  acknowledged 六项键名为假设（enabled/threshold/check_interval_minutes/include_free/mode/
  protect_last_downscale/release_unbound_ips/delete_orphan_volumes/notify；
  acknowledged: delete_instances/delete_volumes/release_ips/downscale_protected/
  cross_region_delete/stop_paid）。
- constants routes method/path 配对为语义推导（/api/system、health、restart、
  /api/monthly-cost、billing-report[/check]、daily-report[/preview]、cost-guard[/check]）；
  budget 为标记串。
