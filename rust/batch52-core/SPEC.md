# SPEC — batch52 web/routes/auth 纯逻辑（VERSION 3.42）

规格来源：老大互联规格两条（2026-12-25 17:38 CST），合成密码/code/token/host。
影子池：未部署、未接执行、未推 GitHub；文件只走中枢附件。
信封：`{schema_version:1, op, input}` → `{ok:true,result}` / `{ok:false,error:{code}}`，
错误码 bad_json / bad_schema_version / unknown_op / bad_input / internal，失败非零退出，
失败回退 Python。无网络/文件/环境/系统时间；副作用只以 actions 标记表示。

## 20 op
password_matches, validate_new_password, env_hash_lines, is_https,
cookie_decision, captcha_route, csrf_route, login_decision, panel_base_url,
bark_login_message, telegram_send_decision, telegram_login_text,
telegram_verify_decision, magic_login_decision, logout_decision, me_decision,
reauth_decision, change_password_decision, body_defaults, auth_route_constants
（telegram_login_text 为规格中 Telegram 文案拆出的独立 op。）

## 关键顺序（按规格）
- login：captcha 缺字段 → captcha 错 → locked → 密码判定；成功 record_success，
  needs_rehash 时 rehash，OSError 只 rehash_warning 不失败。
- telegram_send：base 缺 503 且不预留 → 未 reserved 429（cooldown/其他文案）→
  send 异常 revoke code/magic + release 后 raise 500 → sent≤0 revoke/release 503 →
  成功 bark 标记。
- change_password：locked → old 错 record_failure → record_success 后 validate →
  new==old → env OSError 500 不 bump/revoke → 成功 bump+revoke_user+clear_reauth。
- env_hash_lines：重复 MBOT_WEB_PASSWORD_HASH= 行全替换，无则追加；
  parent 空用 `.`，tmp prefix `.mbot-env-`，replace，chmod 600（384）。
- panel_base_url：strip + rstrip `/`，scheme https 且 netloc 真才返回 raw。
- bark/telegram 文案、错误文案、routes 清单按规格原文。

## 重建歧义（待老大核原文）
- 输入字段名与返回形态假设：路由决策统一 `{status, body, actions}`，
  成功另带 cookie/cookie_remember/delete_cookie/raise 标记；
  captchaId/image/codeId/csrfToken 用 `<...>` 标记，cookie 成功用 `cookie:true`。
- login 输入加 password_present（密码只传有无）；password_matches 的 password
  可传合成值或有无标记，假值即不匹配。
- validate_new_password Unicode isalpha/isdigit 近似：Rust is_alphabetic/is_numeric，
  长度按字符数；Python isdigit 含上标数字等差异未完全对齐。
- cookie_decision 默认 cookie_name `mbot_session`；remember_days/session_hours
  缺失或非数字按 0，max_age int 截断。
- csrf_route token 缺失时 csrfToken 为 None（规格只给标记形态）。
- panel_base_url / is_https 的 urlparse 近似：手写 scheme://netloc 切分，
  scheme 小写比较、返回 raw 原样；is_https scheme 不做 lower（按规格 `scheme==https`）。
- telegram_send send_error 的 body error 用异常标记原文，status 500 + raise:true；
  scope 非 cooldown 一律按「今日发送次数已达上限」文案（含 hourly）。
- logout body_present 不影响决策（规格未给分支）；token/username 只用于
  revoke_user/revoke_token 选择。
- body_defaults required 字段清单为假设（login username/password、
  telegram_verify code_id/code、magic_login token、reauth password、
  change_password old/new）；constants 键名假设。
- 数值/真值按 Python 语义近似；remaining/retry 原样透传进文案与字段。
