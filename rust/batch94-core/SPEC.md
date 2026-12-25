# Batch94 SPEC — tgbot/handlers_extra last1 confirm second half (VERSION 3.52, zh)

Source: leader-circled scope/spec in interconnect chat 2026-12-25
(handlers_extra 后段一：确认后段). Public-version behaviour
reconstructed from that spec; ambiguities below marked for leader
check against original. Shadow pool only: not deployed, not hooked
into execution, not pushed to GitHub.

## Envelope
- stdin/stdout JSON, `schema_version=1`, `{op, input}` ->
  `{ok:true, result}`; errors `{ok:false, error:{code,message}}`
  with codes bad_json / bad_schema_version / unknown_op /
  bad_input / internal, nonzero exit, Python fallback on failure.
- Pure logic only: no network/file/env/system time; side effects
  returned as markers (calls/text/keyboard/logs).
  Credentials only as presence flags (password_present /
  pem_present), never echoed; synthetic fixtures only, IPs in
  documentation ranges.

## Ops (17)
confirm_upgrade_run, confirm_delipv6, confirm_delpubip,
confirm_userdesc, confirm_useremail, confirm_delapikey,
confirm_deluser, confirm_rmgroup, confirm_delgroup,
confirm_delpolicy, confirm_addiamuser, confirm_addlowpriv,
confirm_resetpwd, confirm_createapikey, confirm_createbotuser,
confirm_addadmin, unknown_confirm.

Key wording verbatim from spec: upgrade 开始/完成重启、delipv6
过期与 name ip、delpubip target id、userdesc/useremail 过期/
protected/denied/pop、delapikey owner 异其他已取消/不存在/
target fingerprint/current 不能删、deluser 不存在/target/
precheck reply/locked error、rmgroup target 异其他已取消/
Administrators current 不能移、delgroup/delpolicy stored 异
已取消/不存在/target/Administrators 不能删/cap、addiamuser
target pop 账号切换/draft 过期/未加入邮箱文案、addlowpriv
billing 真 manage 假/只读邮箱/groups join/role_warning、
resetpwd 列表过期/password 🔐 一次性敏感/邮件链接、
createapikey pem doc oci_api_key.pem caption/rollback delete
异常 log/交付 fmt/fingerprint state 默认 CREATING/config
Markdown、createbotuser target 异账号切换/group api_user
email policy/create key/部分资源/doc 异常 rollback/profile
组策略 fingerprint state 权限五条 config role_warning、
addadmin name/email 过期/create 错/group 查询异常已创建查组
失败/找不到组/add 异常加组失败/Administrators 密码未设、
unknown_confirm 假。

## Reconstruction ambiguities (leader to check)
- Input field names and return shapes (helper flat dict with ok,
  keyboard `[[{text,callback_data}]]`, calls/logs markers,
  parse_mode Markdown, user_id field on addadmin).
- error_stage enum create/deliver/group/add_group/other; unknown
  stage treated as generic fmt_error; addadmin group/add_group
  stages only after create succeeds.
- owner/target/stored profile+region mismatch判定 (only when
  both sides present); confirmed target compared against id
  (delpubip id-or-ip, delapikey fingerprint, rmgroup target id).
- denied/cap_denied may be bool or verbatim string; protected
  text shared wording; back keyboard callback o:users/o:ipv6/
  o:pubip/o:menu assumed.
- deluser precheck string-or-{text}, locked {error} reply vs
  generic error fmt; addiamuser 未加入/邮箱 wording and
  addlowpriv 只读账单/groups/role_warning wording.
- resetpwd password_present only (one-time password via secure
  channel marker, never echoed); createapikey/createbotuser
  pem_present only, config ini block user/fingerprint/key_file/
  tenancy/region, bot permission five lines assumed.
- createbotuser rollback on deliver deletes key+user, create
  failure keeps partial resources; addadmin group_id input for
  Administrators lookup result.
- strip/format approximations.
