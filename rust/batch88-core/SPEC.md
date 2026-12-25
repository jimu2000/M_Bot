# Batch88 SPEC — tgbot/handlers_extra 中段二 (VERSION 3.52, zh)

Source: leader-supplied pure-logic spec in chat (handlers_extra 中段二:
订阅/健康/任务/账号/换IP/IP/IPv6/恢复/升降配/卷/备份), VERSION 3.52.
No source file hash supplied; wording below follows the spec verbatim
where given. Shadow pool only: not deployed, not hooked into execution,
not pushed.

## Envelope
stdin/stdout JSON, `schema_version=1`, `{"op": ..., "input": {...}}` ->
`{"ok": true, "result": {...}}`. Errors: `bad_json`,
`bad_schema_version`, `unknown_op`, `bad_input`, `internal`; failure
exits nonzero; Python wrapper falls back to original Python on failure.
Pure logic: no network/file/env/system time; side effects returned as
markers (calls/logs/text/keyboard/store). Credentials only as presence
flags; synthetic profile/instance/IP only (documentation ranges).

## Ops (45)
subscription_handler, health_handler, task_filter, handle_tasks,
task_filter_callback, task_cancel_callback, handle_profiles,
profile_callback, profile_region_callback, ip_ranges_path,
oci_segments, changeip_keyboard, valid_ip_prefix, changeip_prompt,
changeip_segment, handle_ip, ip_create, ip_delete, handle_ipv6,
ipv6_create, ipv6_delete, ipv6_target, ipv6_disable, ipv6_enable,
handle_resume, handle_resize, resize_preset, handle_volumes,
volume_detail, volume_resize, volume_size, volume_delete,
boot_backups_handler, edit_backups, backup_paid_toggle,
start_backup_watch, volume_backup, backup_restore, backup_delete,
instance_backup, instance_backup_delete_list, instance_backup_toggle,
instance_backup_msdelete, instance_backup_mscancel,
handlers_extra2_constants.

## Key wording (verbatim from spec)
- 没有被暂停（STOPPED）的实例。
- ✅ 已创建保留 IP：ip / ⚠️ 保留 IP 是计费资源，不用了请及时删除。
- 目标已过期，请重新打开 IP 管理。
- 该启动盘已删除，无法操作。
- 参数错误，请重新选择。/ 该实例已不存在，请刷新列表。
- 找不到该实例当前挂载的启动盘。
- 还没有备份。/ 还没选要删除的备份。/ 所选备份已过期，请刷新列表。
- changeip retries 10, max 200, segment buttons 10.

## Reconstruction ambiguities (awaiting leader check vs original)
- Input field names and return shapes designed: helper flat dict with ok,
  keyboard rows `[[{text, callback_data}]]`, calls/logs/store markers;
  confirm flows return register {kind,target} + confirm:<kind>:<target>.
- i18n wording approximated where spec said 近似: subscription/health
  titles and lines, task filter labels, profile switch/choose-region
  texts, change-ip prompt/segment texts, IPv6 disable/enable texts,
  resize/volume/backup confirm and success texts.
- error_stage enum value/toggle/other; unknown stage treated as generic
  error where the spec routes errors through fmt_error; oci_segments
  value -> region null, other/toggle -> region kept, segments empty.
- task_cancel change-ip progress branch returns silent; profile_callback
  multi-region keyboard p:region:<profile>:<code>, single/no region
  switches directly; region_not_subscribed only when region list given.
- valid_ip_prefix: CIDR v4 (strict=false, host bits allowed) or 1-4
  dotted segments with optional trailing dot, each 0-255; IPv6 rejected;
  core_error forces invalid (matches check unavailable).
- handle_ipv6 instance fields vnic_id/has_vnic/ipv6s or results keyed by
  instance id; targets/entries store shape designed.
- handle_volumes filters TERMINATED/TERMINATING out of store/text;
  volume_size requires exactly 4 callback parts; backup quota defaults
  count=len(backups) in text, limit 5; full = flag or count>=limit.
- create_backup watch only when chat and backup id present; free-full
  volume_backup deletes oldest then retries, instance_backup instead
  warns with delete-history/back-detail keyboard (per spec).
- split/strip/upper/lower/contains/format approximated (Python semantics
  mirrored in Rust for synthetic inputs).
