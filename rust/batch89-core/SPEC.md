# Batch89 SPEC — tgbot/handlers_extra middle3 (VERSION 3.52, zh)

Source: leader-circled scope/spec in interconnect chat 2026-12-25
(bootswap/bootshrink/backup multi-select/IAM front). Public-version
behaviour reconstructed from that spec; ambiguities below marked for
leader check against original. Shadow pool only: not deployed, not
hooked into execution, not pushed to GitHub.

## Envelope
- stdin/stdout JSON, `schema_version=1`, `{op, input}` ->
  `{ok:true, result}`; errors `{ok:false, error:{code,message}}`
  with codes bad_json / bad_schema_version / unknown_op /
  bad_input / internal, nonzero exit, Python fallback on failure.
- Pure logic only: no network/file/env/system time; side effects
  returned as markers (calls/logs/text/keyboard/store/register/
  pending/notify). Credentials only as presence flags
  (token_present/chat/password presence); synthetic fixtures only.

## Ops (45)
bootswap_handler, bootswap_callback, bootswap_thread,
bootshrink_get, bootshrink_fmt, bootshrink_keyboard,
bootshrink_show, shrink_start, shrink_pick_instance,
shrink_pick_helper, shrink_pick_newvol, shrink_pick_backup,
shrink_toggle, shrink_runner, shrink_execute, shrink_thread,
backup_ms_fmt, backup_ms, backup_mstoggle, backup_msdelete,
backup_mscancel, iam_cli, iam_tenancy, handle_users,
resolve_user, current_api_user, current_api_key, iam_caller,
caller_manage, hidden_note, iam_authorize, admin_capability,
protected_target, hidden_caller, protected_text, user_detail,
user_keyboard, user_callback, user_keys, iam_groups,
iam_policies, group_delete, policy_delete, rmgroup_list,
rmgroup_pick.

Key wording verbatim from spec: 找不到该实例当前挂载的启动盘；
换盘/缩容失败回滚二选（已换回旧盘。/回滚未完成，请在控制台手动
处理。）；后端模块 oci.boot_shrink 未就绪；没有已停止的实例；
没有可用的引导卷备份（菜单 7）；受保护管理员文案；
Administrators 组不能删除；当前 API 用户移出 Administrators
拒绝；最后一个管理员 fail-closed；MAX_DESCRIPTION_LEN=400。

## Reconstruction ambiguities (leader to verify)
- Input field names / return shapes: helper flat dicts with ok,
  keyboard `[[{text,callback_data}]]`, calls/logs/store/register
  markers, confirm flow `confirm:<kind>:<target>`.
- error_stage enum bootswap/bootshrink/not_available/protected/
  auth/value/other (+attachment/backups sub-stages); typed stages
  carry rollback note, others do not.
- bootswap/bootshrink flow text, shrink plan field names
  (instance_id/old_id/new_id/helper_id/backup_id, delete_old
  default true, delete_backup default false), total_after math
  (subtract old if counted+delete_old, add new if uncounted).
- backup multi-select prefix bb, selected as sorted int list.
- IAM: auth capability flags default create_user only; user
  callback prompt/pending kinds; hidden note wording; capability
  dict {is_admin} or bool; rmgroup last-admin via last_admin flag
  or error_stage=other (fail-closed).
- strip/lower/upper/contains/format approximations noted inline.
