# 登录锁定 + 会话有效性规格抽取（auth-guard）

来源（M_Bot 本地仓，2026-12-25 抽取）：`web/auth.py`
（LoginGuard / ScopedLoginGuard / SessionStore）、`web/config.py`
（LOCKOUT_* / SESSION_EXPIRE_HOURS / REMEMBER_ME_DAYS）、
`web/routes/auth.py`（_set_session_cookie TTL）。

自选理由：P0 安全纯逻辑，与已交付的 traffic/config/capacity/DD/
firewall/backup/notification 七类不重复；状态转移可完整差分。

## 锁定（LoginGuard）
- 双维：用户名维 + IP 维同时计；任一维锁定即 locked，
  remaining 取两维较长者。
- 键：login 用用户名本身 / `__ip__:<ip>`；reauth 用
  `__reauth__:<username>` / `__reauth__:ip:<ip>`，两命名空间互不干扰。
  ip 为空/null 只走用户名维；username 为空用空串键（旧兼容）。
- 阈值默认 5：failures 递增，`>= threshold` 锁定时长
  `min(base_minutes * 2^lock_level, max_minutes)` 分钟
  （默认 1,2,4,8,16,30,30…），锁定后 failures=0、lock_level+=1。
- 已锁定的维（locked_until > now）不再计数，不延长锁定；
  恰在到期瞬间（locked_until == now）恢复计数。
- remaining = `max(0, max_dim int(locked_until - now))`，int 截断
  逐字保留：剩 0.5s 时 remaining=0、locked=false。
- record_success：login 只删用户名维（IP 维靠到期解除，防洗计数）；
  reauth 两维都删。

## 会话（SessionStore.get / TTL）
- 无 token / 无记录 → invalid，不删；expires <= now → expired 删；
  password_version 不一致 → mismatch 删（改密全设备失效）；
  过期判定在版本判定之前。有效才回 username。
- TTL：remember-me 默认 30 天，否则 12 小时；
  `int(days*24*3600)` / `int(hours*3600)` 截断。

## 接口（schema v1，JSON stdin/stdout）
op：guard_check / guard_failure / guard_success / session_check /
session_ttl。调用方读 DB 行传入 user_state/ip_state，持久化
next_state（null=删行）；本模块不读 DB、不联网、不接触
密码/token 原文（只传 token_present 布尔）。
解析/schema 错误：stdout 错误对象 + stderr + exit 2，Python 回退。
