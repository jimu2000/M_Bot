# Batch93 SPEC — tgbot/handlers_extra middle7 A1 health / delete precheck / confirm entries (VERSION 3.52, zh)

Source: leader-circled scope/spec in interconnect chat 2026-12-25
(A1 体检删除预检确认入口). Public-version behaviour reconstructed
from that spec; ambiguities below marked for leader check against
original. Shadow pool only: not deployed, not hooked into
execution, not pushed to GitHub.

## Envelope
- stdin/stdout JSON, `schema_version=1`, `{op, input}` ->
  `{ok:true, result}`; errors `{ok:false, error:{code,message}}`
  with codes bad_json / bad_schema_version / unknown_op /
  bad_input / internal, nonzero exit, Python fallback on failure.
- Pure logic only: no network/file/env/system time; side effects
  returned as markers (calls/text/keyboard/pending/register).
  Credentials only as presence flags (token_present /
  password_present); synthetic fixtures only, IPs in documentation
  ranges.

## Ops (38)
a1_health_handler, fmt_a1_health, fresh_precheck,
fresh_precheck_async, locked_delete_user, locked_delete_group,
locked_delete_policy, locked_remove, confirmed_target,
confirm_entry, confirm_gates, confirm_resetadminpw,
confirm_changeip, confirm_resize, confirm_delvol, confirm_delbb,
confirm_delbbsel, confirm_delibbsel, confirm_deloldestbb,
confirm_restorebb, confirm_bootswap, confirm_bootshrink,
confirm_delmfa, confirm_rename, confirm_dd, confirm_batch,
confirm_delbucket, confirm_delobj, confirm_createsender,
confirm_firewallallow, confirm_tftpon, confirm_tftpoff,
confirm_a1downscale, confirm_delemaildomain, confirm_delplan,
confirm_restart, confirm_openport, confirm_upgrade.

Key wording verbatim from spec: A1 体检 overall_ok ✅未发现/⚠️发现
与 severity mark 默认•、fresh precheck 无法重新确认/已不存在/
protected text/当前不能删/最后管理员 fail-closed、locked delete
(error,假)/(None,真) 形态、confirmed 失效/不一致、confirm
handled 假返假与 chat delete prompts、gates profile/nonce/
reauth pending/consume、changeip prefix/retries 默认、stop
keyboard、stopped/cancelled、matched hit/miss、DNS sync names、
failed retry keyboard、Bark title/body old或—、resize
ocpus/memoryInGBs、delvol/delbb 不存在、delbbsel/delibbsel
indices split 与逐个失败、deloldestbb 没有可删除、restorebb
Flex 默认/A1 cap/配额 reason/AD subnet keys 占位未配置/
instance tail12、bootswap 选择过期/额度 remaining need/正在换盘、
bootshrink 正在缩容/helper 过期/ssh 未开始、delmfa
denied/没有任何/failed 手动、rename/dd expired/gone/
need_password、batch terminate ids join target、delbucket/
delobj 不存在、createsender 过期/验证、firewallallow
already/describe、tftpon minutes 选项/tftpoff 仍开启、
a1downscale 过期/未开始、delemaildomain 不存在无需、delplan
不存在、restart bot/已重启、openport xxxxxxxx 未配置/暴露、
upgrade 非 repo 手动 pip/git。

## Reconstruction ambiguities (leader to check)
- Input field names and return shapes (helper flat dict with ok,
  keyboard `[[{text,callback_data}]]`, calls/pending markers;
  locked delete tuple rendered as deleted/error fields).
- error_stage enum value/other/capacity; unknown stage treated
  as generic fmt_error; restorebb capacity stage / cap_error.
- fmt_a1 severity mark map critical/high 🔴 warning/medium 🟡
  info/low 🔵 else •; overall_ok default from suggestions empty.
- fresh_precheck fresh_users absent means trust user; display
  fallback name; last_admin flag input (exception fail-closed
  via error_stage).
- confirm_gates nonce/consume only gated when *_ok present;
  reauth pending {kind,action,idx,tail,created,attempts}.
- changeip draft prefix/retries (max_retries alias), result
  dict/str/failed shapes, dns.updated names, record.cancelled,
  progress_msg edit flag, stop keyboard overriding back keyboard,
  Bark marker instead of send.
- restorebb defaults ocpus 1 / memory 6 / boot 47, detected
  shape, can {ok,reason}, ad/subnet/keys placeholder detection
  (占位 substring), public default true.
- bootswap space {ok,remaining,need}; bootshrink plan
  instance_id/helper_id/old_size/new_size, ssh_host/ssh_error.
- batch action batch-prefix strip, verb map 开机/关机/重启/删除,
  terminate confirmed target sorted ids join.
- tftpon minutes options 10/30/60 assumed; restart services
  dict-or-string names, bot when action=bot or no services.
- openport security_id all-x unconfigured, port input;
  upgrade manual wording and tag/commit tail7.
- strip/lower/contains/format approximations.
