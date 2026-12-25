# Batch91 SPEC — tgbot/handlers_extra middle5 (VERSION 3.52, zh)

Source: leader-circled scope/spec in interconnect chat 2026-12-25
(Bark / GFW / MFA / batch / rename / DD / console / reauth).
Public-version behaviour reconstructed from that spec; ambiguities
below marked for leader check against original. Shadow pool only:
not deployed, not hooked into execution, not pushed to GitHub.

## Envelope
- stdin/stdout JSON, `schema_version=1`, `{op, input}` ->
  `{ok:true, result}`; errors `{ok:false, error:{code,message}}`
  with codes bad_json / bad_schema_version / unknown_op /
  bad_input / internal, nonzero exit, Python fallback on failure.
- Pure logic only: no network/file/env/system time; side effects
  returned as markers (calls/logs/text/keyboard/store/register/
  pending/notify/cfg). Credentials only as presence flags;
  Bark/GFW keys synthetic, length/presence only, never echoed;
  synthetic fixtures only.

## Ops (25)
bark_command, bark_callback, bark_url_input, bark_key_input,
gfw_line, fmt_gfw, autoip_handler, gfw_notify_chat, gfw_thread,
gfw_callback, gfw_key_input, gfw_job, mfa_handler, batch_text,
batch_handler, batch_toggle, batch_next, batch_action,
batch_result, rename_handler, dd_start_handler, dd_prompt,
console_handler, fmt_console, reauth_input.

Key wording verbatim from spec: Bark 新 key 合成只显示一次旧失效；
还没配齐；地址 http/https 格式；加密钥 32 位不回显；GFW
healthy/recovered/exhausted/unknown/error/skipped 标记与上次检查
UTC；未配置说明；没有可检查；没 Key / 没开启；Key 至少 8 位无
空白、30 分钟自动检查；MFA 没有任何设备、删除警告；批量已选
count、请先选、过期、未知动作、terminate HTML 确认；改名
pick_first；DD 受保护 / 正在跑任务 / 已开始；控制台
no_command / state / fingerprint / hint；reauth 过期 / 超时 /
未配置哈希 / 输错 3 次 / 剩余重试。GFW_INTERVAL_MIN=30,
REAUTH_TTL=300, REAUTH_MAX=3 (constants as inputs ttl/max_attempts).

## Reconstruction ambiguities (leader to check)
- Input field names and return shapes (helper flat dict with ok,
  keyboard `[[{text,callback_data}]]`, calls/logs/store/register/
  pending/notify/cfg markers, confirm flow `confirm:<kind>:<target>`).
- error_stage enum value/protected/conflict/other; unknown stage
  treated as generic fmt_error where a stage check exists;
  bark save failure via error_stage=value or save_error flag.
- Bark cfg fields (enabled/configured/url/key_len/key_present/chat),
  configured derived from url + 32-char key, mask_url keeps
  scheme+host, bark keyboard bark:* callbacks, genkey audit user /
  qr photo markers, test_result {ok,error} shape.
- GFW cfg enabled as id->bool map, instance gfw_status/gfw_detail/
  gfw_at fields, autoip store {instances,cfg}, toggle writes
  profile/region/name/ip into cfg, thread results
  {name/id,status,detail,changes,ip}, notify group gfw.
- MFA devices {id,user_name/name,state,created}, confirm target is
  comma-joined device ids.
- Batch selected as sorted int list (dict form accepted), toggle
  edit vs reply by query.message/edit_error, action verbs
  开机/关机/重启/删除, terminate register target sorted ids,
  result succeeded/failed item shapes.
- DD/console instance fields (shape/state), console
  command/connection/state/fingerprint, lang zh/en hint wording.
- Reauth pending {action,idx,created,attempts}, idx falls back to
  action tail, ttl/max_attempts input constants, confirm marker
  {action,idx} with mark/log/confirm calls.
- strip/lower/upper/contains/format approximations.
