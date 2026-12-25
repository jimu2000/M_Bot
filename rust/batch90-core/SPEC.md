# Batch90 SPEC — tgbot/handlers_extra middle4 (VERSION 3.52, zh)

Source: leader-circled scope/spec in interconnect chat 2026-12-25
(IAM tail / emails / workflows / regions / load / logs / presets /
monitor / traffic guard / keepalive / SSL / Bark). Public-version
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
  pending/state/cfg). Credentials only as presence flags; Bark key
  as length only; synthetic fixtures only.

## Ops (32)
key_delete, user_delete, emails_handler, workflows_handler,
regions_handler, load_handler, logs_handler, presets_handler,
monitor_state, daily_state, monitor_toggle, autostart_toggle,
daily_toggle, menu_states, fmt_guard, guard_host, guard_run,
guard_fetch, handle_guard, guard_callback, guard_apply,
guard_unblock, fmt_keepalive, keepalive_menu, handle_keepalive,
keepalive_callback, fmt_ssl, handle_ssl, ssl_callback, ssl_input,
fmt_bark, handle_bark.

Key wording verbatim from spec: 当前签名密钥不能删；当前 API 用户
不能删；最后一个管理员 fail-closed；没有查到任何用户邮箱；
最近没有工作请求记录；没有查到已订阅区域；还没有快捷开机配置；
监控每 10 分钟；每日报告 08:00；流量看门狗预设
200GB/1TB/5TB/9TB 与 10TB 说明；未配置 SSH 密钥 / 无公网 IP；
全部实例连不上；列表已过期；参数错误请重新打开菜单；
停机保活已放弃/连续失败；SSL 已过期/今天到期/还有 N 天
（30/14/7/1 分档）；Bark 地址 + 32 位加密钥三态文案；
LOG_TAIL_LINES=30, LOG_MAX_CHARS=3500。

## Reconstruction ambiguities (leader to check)
- Input field names and return shapes (helper flat dict with ok,
  keyboard `[[{text,callback_data}]]`, calls/state/cfg markers,
  confirm flow `confirm:<kind>:<target>`).
- error_stage enum value/other/remote; unknown stage treated as
  generic fmt_error where a stage check exists; user_delete
  error_stage=other triggers last-admin fail-closed.
- key_delete owner profile/region vs current_* mismatch check;
  user_delete display fallback; emails visible overrides users,
  hidden note may/count wording.
- logs tail input is pre-read text; backtick replaced with `'`,
  Markdown code block, tail 30 lines / 3500 chars.
- presets line format and b:load/edit/del callbacks; notice prefix.
- monitor/daily state field names (on/autostart/chat), legacy
  daily {on,chat}; menu_states keepalive instances list vs
  enabled flag, bark enabled+configured, tftp non-null.
- fmt_guard cfg fields (profile/enabled/threshold_gb/action/
  notify/instance_ids/last_applied), action labels
  仅通知/限速/阻断出站, scope count vs 全部, used note wording,
  preset rows; guard keyboard g:* callbacks, scope store ids,
  threshold int when integral, action cycle notify->block->limit.
- guard_run results keyed by instance id {code,out,err,error,host},
  GUARD- marker success, last-line detail; guard_fetch
  parsed_gb per instance, scope filter by cfg instance_ids,
  reachable/failed note, used_gb rounded 2dp.
- guard_apply profiles list + results by profile name
  {instances,run_results,error}; guard_unblock ok/failed name
  join from guard_run lines.
- keepalive cfg instances/instance_ids, state gave_up/failures,
  toggle resets failures and gave_up for that instance.
- SSL results list {domain,days} or dict domain->days; checker
  absent or error_stage -> all days null; ssl cfg
  domains/reminded/chat; domain normalize strip/lower/rstrip dot,
  valid flag override else label check.
- Bark cfg enabled/configured/url/key_len (key_present -> 32),
  configured derived from url+key_len when flag absent.
- strip/lower/upper/contains/format approximations.
