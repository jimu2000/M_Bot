# Batch87 SPEC — tgbot/handlers_extra 中段一 (VERSION 3.52, zh)

Source: leader-supplied pure-logic spec in chat (handlers_extra 中段一:
配额/流量/看门狗/费用/费用熔断/收信), VERSION 3.52. No source file
hash supplied; wording below follows the spec verbatim where given.
Shadow pool only: not deployed, not hooked into execution, not pushed.

## Envelope
stdin/stdout JSON, `schema_version=1`, `{"op": ..., "input": {...}}` ->
`{"ok": true, "result": {...}}`. Errors: `bad_json`,
`bad_schema_version`, `unknown_op`, `bad_input`, `internal`; failure
exits nonzero; Python wrapper falls back to original Python on failure.
Pure logic: no network/file/env/system time; side effects returned as
markers (calls/logs/text/keyboard). Credentials only as presence flags;
synthetic mail/verification code only.

## Ops (33)
handle_quota, quota_callback, quota_account, quota_region, show_quota,
fmt_traffic, vnstat_missing, fetch_traffic, handle_traffic,
traffic_keyboard, watchdog_callback, handle_cost, handle_monthly,
cost_profiles, fmt_cost_guard, handle_cost_guard, cost_callback,
inbox_keyboard, inbox_back, inbox_domains, inbox_items, inbox_address,
inbox_id, md_code, inbox_qr, inbox_notify_chat, private_chat,
handle_inbox, inbox_create, inbox_mails, inbox_addrs, inbox_callback,
inbox_poll.

## Key wording (verbatim from spec)
- 列表已过期，请重新打开菜单 19（本月流量）。
- 这台没有公网 IP 或未配置 SSH 密钥。
- 未配置 SSH 密钥 / 无公网 IP / SSH 连不上该实例 /
  vnstat 未安装，自动安装失败 / vnstat 查询失败 / vnstat 无本月数据
- 参数错误，请重新打开菜单。
- 收信邮箱只能在私聊里使用。/ 收信邮箱尚未配置，请先在面板里完成配置。
- 参数错误，请重新打开收信邮箱。/ 该地址已不存在，请刷新列表。
- 没有配置任何账号。

## Reconstruction ambiguities (awaiting leader check vs original)
- Input field names and return shapes designed: helper flat dict with ok,
  keyboard rows `[[{text, callback_data}]]`, calls/logs markers.
- i18n wording approximated where spec said 近似: quota choose-account /
  choose-region / no-account / invalid-op texts, traffic title/guard/
  ssh-port-unrecorded/conflict lines, cost-guard labels and confirm
  texts, inbox menu/create/mails/addrs/poll texts.
- error_stage enum value/inbox/watchdog/remote/qr (+oci/other accepted
  in quota/traffic); unknown stage ignored.
- fetch_traffic results keyed by instance id simulating remote vnstat
  (code/stderr/install_ok/retry/rx/tx); cities/ports/autos maps.
- watchdog result {action,test,code,err,out}; fresh entries list;
  refresh_error flag.
- cost_callback cfg field names (interval_hours/stop_mode/scope/
  protected_last/release_reserved/delete_volumes/thresholds),
  interval cycle 1/3/6/12/24, threshold presets 0.5/1/2/5/10,
  confirm callback data cg:yes:*.
- inbox cfg fields (domains/notify_enabled/chat/configured);
  mails/addresses item fields; poll tg_results/bark_results keyed by
  mail id, advance_error flag; code from code/verification_code.
- contains/lower/split/strip/format approximated (Python semantics
  mirrored in Rust for synthetic inputs).
