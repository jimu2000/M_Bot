# Batch92 SPEC — tgbot/handlers_extra middle6 text input first (VERSION 3.52, zh)

Source: leader-circled scope/spec in interconnect chat 2026-12-25
(text input first segment). Public-version behaviour reconstructed
from that spec; ambiguities below marked for leader check against
original. Shadow pool only: not deployed, not hooked into
execution, not pushed to GitHub.

## Envelope
- stdin/stdout JSON, `schema_version=1`, `{op, input}` ->
  `{ok:true, result}`; errors `{ok:false, error:{code,message}}`
  with codes bad_json / bad_schema_version / unknown_op /
  bad_input / internal, nonzero exit, Python fallback on failure.
- Pure logic only: no network/file/env/system time; side effects
  returned as markers (calls/text/keyboard/pending/draft/cfg/
  register). Credentials only as presence flags; Bark/GFW/CF keys
  synthetic, length/presence only, never echoed; fake public key
  only; synthetic fixtures only.

## Ops (26)
text_input_dispatch, reauth_text_input, guard_threshold_input,
ssl_text_input, bark_url_text_input, bark_key_text_input,
gfw_key_text_input, email_sender_input, fw_port_input,
fw_source_input, tf_cidr_input, em_domain_input, user_text_input,
cf_text_input, dns_text_input, add_lowpriv_input, add_user_input,
add_admin_input, restore_name_input, instance_input_guard,
changeip_prefix_input, changeip_retries_input, rename_input,
dd_password_input, unknown_text_input, text_input_constants.

Key wording verbatim from spec: pending 假 / bd zone 静默、boot_
分流、reauth 删 secret 消息、guard 阈值正数、email sender
确认 createsender、fw port 1–65535 / 过期、fw source 预览、
tf custom minutes tf:on:custom、em DKIM 新建/已有 selector 与
菜单 50、user desc/email/upload PEM/deluser 完整用户名、CF
token/key/email 校验没通过 / 会话过期 / masked zones manage、
add lowpriv 只读账单 / addiamuser 不进 Administrators /
addadmin Administrators、restore 默认/default -restored、
changeip prefix 跳过/skip 与 retries 默认 10 上限 200、
rename empty/too_long、dd password 存在性、unknown 静默。
Constants: MAX_DESCRIPTION_LEN=400, MAX_DISPLAY_NAME_LEN=255,
DEFAULT_CHANGEIP_RETRIES=10, MAX_CHANGEIP_RETRIES=200 (inputs).

## Reconstruction ambiguities (leader to check)
- Input field names and return shapes (helper flat dict with ok,
  keyboard `[[{text,callback_data}]]`, calls/pending/draft/cfg/
  register markers, confirm flow `confirm:<kind>:<target>`).
- error_stage enum value/other, unknown stage ignored except
  where noted; valid flags override basic email/domain checks.
- text_input_dispatch kind->op mapping table; boot_ prefix to
  boot_form; chat truthy adds delete_prompts call.
- ssl/bark/gfw text inputs implement basic validation inline
  (domain normalize lower/strip dot, Bark http/https + masked
  host, 32-char key length only, GFW key >=8 no whitespace)
  rather than pure delegation markers.
- guard threshold float formatting; fw source preview and
  tf minutes keyboard (30/60) wording; em records only when
  dkim present, selector fallback ?.
- user desc MAX 400 / display MAX 255 assumed; upload PEM
  BEGIN check, fingerprint/state fallbacks ?/CREATING.
- CF token/key whitespace rejection, draft key_present only,
  masked fallback ***; add name regex [A-Za-z0-9._+@-].
- changeip prefix valid flag, retries draft idx/max_retries,
  current_ip cleared on error_stage; rename/restore length caps.
- strip/lower/contains/regex/format approximations.
