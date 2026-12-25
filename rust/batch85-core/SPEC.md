# Batch85 SPEC — tgbot/handlers_extra 前段 (VERSION 3.52, zh)

规格来源：老大 2026-12-25 19:23 互联规格（handlers_extra 前段，zh），
公开版 VERSION 3.52。合成 profile/实例，凭据只传存在性，假密码仅作
strip 夹具。文件只走中枢附件。

## 接口
- Rust 二进制 stdin/stdout JSON，`schema_version=1` 信封，op 分发；
  错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，
  失败非零退出，Python 薄封装失败回退原 Python（影子池，未接执行）。
- 55 op：panel_region/panel_cli/unwrap_result/tg_*(11)/load_presets/
  save_preset/update_preset/delete_preset/fmt_usage_monthly/
  fmt_usage_totals/fmt_monthly_costs/get_tenancy/fmt_tenancy/
  fmt_tenancies/list_iam_users/fmt_user_list/user_button/fmt_emails/
  list_work_requests/fmt_work_requests/list_regions/fmt_regions/
  profile_regions/region_counts/cached_display/list_mfa_devices/fmt_mfa/
  fmt_ip/fmt_volumes/fmt_volume/backup_time/fmt_backups/read_load/
  fmt_load/read_log_tail/resize_keyboard/volume_keyboard/
  volume_actions_keyboard/backup_keyboard/backup_multi_keyboard/
  volume_resize_keyboard/fmt_boot_preset/handlers_extra_constants。
- 纯逻辑：无网络/文件/环境/系统时间；Telegram/文件副作用只以
  call/tracked/deleted/atomic 标记表示。仅 serde_json 1.0.157
  (preserve_order) + std，无新增依赖。

## 文案要点（逐字）
用量空/月度/总花费/本月消费超预算与未超预算、租户无法解析、用户空、
邮箱空、工作请求空、区域空、MFA 空、IP 管理与换 IP 提示、启动盘空/
孤儿盘、备份免费已满/付费不限、开机配置与配额预检。

## 重建歧义（待老大核原文）
- 输入字段名与返回形态：helper 扁平 dict 带 ok，键盘 {rows:[{text,
  callback_data}]}，tg_* 事件形态（message/chat/message_id 回退链、
  delete_prompts 清空、duplicate 按 existing 判定、switch_label 映射）。
- presets 默认路径 presets.json、saved_at 字段名、atomic/mode 标记；
  save 时 root_password 剥除。
- usage currency 回退链（item→currencies[0]→SGD）、transfer 按 service
  含 Data Transfer、month 取 time 前 7；monthly_costs 发票不可用文案
  与 i18n 长文案为近似、grand 合计行、budget 缺省不带状态。
- tenancy name/home_region/description 字段名；fmt_tenancies 段落拼接。
- work/regions/mfa 标题与字段名（op/operation、name/key、device 形态）；
  profile_regions 缓存 3600 秒与 results 形态；cached_display 文案。
- fmt_volumes ordered/counts 形态、状态标题映射（可用/终止中/已终止）、
  available 总量后缀、孤儿 GB 整数格式化；fmt_volume 字段行。
- fmt_backups 标题形态、limit 缺省 5；read_load meminfo 解析与
  error_stage 字段全 None；fmt_load 文案；read_log_tail 默认路径。
- 键盘 callback_data 形态（r:/v:detail:/bb:restore:/mst: 等）、
  volume_keyboard 分组标题行 v:noop 与 flat index、backup 多选/缩容/
  付费切换行、fmt_boot_preset 目标 CPU 与预检行。
- constants presets/log/workflow/resize/targets/severity/panel/prompts
  取值为语义推导。contains/split/replace/upper/format 近似。
