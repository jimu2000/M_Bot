# batch51 SPEC — web/auth + auth_store 未覆盖纯逻辑（VERSION 3.42）

来源：老大互联规格两条（2026-12-25 17:33 CST）。合成密码/code/token。
影子池：未部署、未接执行、未推 GitHub。文件只走中枢附件。

## 信封（统一标准）
- 输入 `{"schema_version":1,"op":...,"input":{...}}`，输出
  `{"ok":true,"result":...}`；失败 `{"ok":false,"error":{"code":...}}`
  且非零退出，调用方回退 Python。
- 错误码：`bad_json` / `bad_schema_version` / `unknown_op` /
  `bad_input` / `internal`。
- 纯逻辑：无网络/文件/环境/系统时间；时间、随机值、路径存在性与
  mode 均由调用方传入。SHA256/HMAC/PBKDF2 手写，不加依赖。

## op（23）
hash_format, hash_iterations, needs_rehash, verify_password,
password_version, purge_cap, can_send, code_create, code_verify,
send_limit, record_send, reserve_send, release_send, magic_consume,
reauth_hash, reauth_fresh, main_validate, db_path_decision,
is_memory_path, schema_decision, connect_decision,
transaction_decision, auth_constants。

## 规格要点
- hash：`pbkdf2_sha256$iterations$salt_hex$digest_hex`，
  PBKDF2-HMAC-SHA256、dklen 32，iterations 缺省 600000；
  needs_rehash 仅在可解析且 <600000 时真（不可解析假）；
  verify 解析失败/hex 非法一律假，hex 恒定比较、大小写敏感。
- purge_cap（telegram/magic 共用）：先删 expires≤now；剩余
  count≥max 时按 expires 升序（稳定）再删 count-max+1 条。
- can_send：remaining=int(cooldown-(now-last)) 向零截断，≤0 放行
  （含不足 1 秒截断为 0 的情形）；cooldown 缺省 60。
- code：缺省随机值 0..899999+100000 六位补零，expire 缺省 300；
  verify 成功/过期/第 5 次失败删记录，其余失败更新 failures。
- send_limit：hour 窗口 ≥10 拒（hourly），day 窗口 ≥30 拒（daily），
  retry=max(int(窗口结束-now)+1,1)；窗口为 floor(now/3600)、
  floor(now/86400)。reserve 先冷却后限流，成功才计数；
  release 删冷却并同窗计数减一（下限 0）。
- magic_consume：token 假不删；否则删，expires>now 才真。
- reauth：hash=sha256(str(token 或空)) hex；fresh 要求 token 与
  记录都在且 now-reauth_at<limit（缺省 600，等于 limit 不新鲜）。
- main_validate：空密码/两次不一致 exit 1 文案按规格；成功输出
  哈希标记与 export 提示四行。
- db_path：None/memory → `file:mbot-auth-<uuid>?mode=memory&cache=shared`
  + anchor + busy 5000；callable 现算值/str 原样；缺省
  data_dir/mbot_sessions.db。
- is_memory：`:memory:` 或 `file:` 开头且含 `mode=memory`
  （and/or 优先级按此式）。
- schema：十表 sessions/login_guard/telegram_codes/
  telegram_cooldowns/telegram_send_limits/magic_tokens/captchas/
  captcha_rate/reauth/meta；session 列缺 password_version、
  telegram 列缺 failures 时 alter；非 memory 时文件/-wal/-shm
  存在且 mode&0o777≠0o600 需 chmod 600。
- connect：uri=is_memory，timeout 5，busy 5000，非 memory
  WAL+synchronous NORMAL，未建表则建表。
- transaction：BEGIN [IMMEDIATE]，失败 rollback 否则 commit，
  close，suppress 假。

## 重建歧义（待老大核原文）
- 输入字段名与返回形态为假设：code_verify 返回
  [bool, "none"/"delete"/"update", record|null]；reserve_send
  [bool, retry, reason, last_sent, row]；release_send
  [null, row|null]；magic_consume [bool, delete]；purge_cap
  [keep_ids, delete_ids]（keep 原序，delete 先过期原序后超限
  升序）；send_limit row 字段 hour_window/hour_count/day_window/
  day_count；db_path/schema/connect/transaction/constants 键名；
  main_validate 成功行中哈希以 `<hash>` 标记、export 行两空格缩进。
- 数值近似：int() 按 bool 1/0、浮点向零截断、字符串 strip 后
  [+-]数字（下划线全删，Python 仅允许数字间下划线）；float()
  字符串解析不含下划线/inf 词形差异；真值按 Python 语义。
- hash_format：password/salt_hex 非字符串按空串；salt hex 非法
  按空盐；iterations 非法回退 600000、<1 钳到 1（原版可能抛错）；
  salt_hex 输出原样不小写化。hex 解析容忍空格（bytes.fromhex 语义）。
- code_create：random_value 超出 0..899999 时取模 900000；
  code 给定时 str() 化；expires 整数值输出整数。
- code_verify：record 缺失/空返回原样不改；stored code 与
  str(code).strip() 精确比较（stored 非字符串必不相等）。
- purge_cap：records 非 dict 项跳过，expires 缺失按 0，max 缺省
  1000；schema cols 非 list 时按字符串包含/真值近似；
  db_path kind 未知按 default、data_dir 空时只给文件名。
