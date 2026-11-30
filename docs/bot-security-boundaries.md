# Bot 端安全边界（v2.29.1 修补，2026-11-30 审计跟进）

本文件写明 Telegram 机器人侧与面板侧不对称的安全边界：哪些
保护 Bot 端有、哪些没有、默认行为是什么。改动实现见括号里的模块。

## 1. 账号切换：管理员 profile 默认拒绝（M4）

- `MBOT_IAM_PROFILE_ALLOWLIST` 已设时：只允许切到白名单内的
  profile（`tgbot/services.py:set_current_profile`，与此前行为一致）。
- 未设时：切到管理员 profile（其 API 用户 OCID 在受保护名单里、
  或角色表里为 `super_admin`）一律拒绝，并明说需管理员在
  allowlist 里显式放行；切低权 profile 不变。
- 身份判定只读 OCI 配置文件里的 `user` 字段与名单/角色表，不读
  私钥；查不到 API 用户 OCID 时不定性为管理员（不拦），避免把
  配置不全的低权账号误伤。
- L-1（v2.29.2，fail-closed）：受保护名单或角色表**读失败**
  （文件损坏、权限问题、依赖缺失）时，无法定性——此时拒绝切换
  并明说原因（`tgbot/services.py:_profile_admin_status` 返回
  "unknown"，`set_current_profile` 抛 ValueError，同时记 error
  级日志）。不再把“读失败”当成“不是管理员”放行。选 fail-closed
  不选“保留行为只记日志”的理由：M4 的保护对象正是管理员
  profile，读失败时放行等于在最需要保护的时候拆掉保护；误伤
  面只是一次切换被拒（用户修好名单/角色表文件后即可切换），
  而放行的代价是管理员 profile 可被无声切过去。

## 2. 演示模式隔离范围（L4）

- 开关与面板相同：`MBOT_DEMO_MODE=1`（`tgbot/config.py:DEMO_MODE`）。
- 演示模式下机器人拒绝的危险写操作：实例启停/终止、开机（建实例）、
  建/删用户、建/删 API Key、删组/删 Policy/移出组、删启动盘/备份/
  保留 IP/IPv6/Bucket/对象、批量操作、换 IP/改规格/重装/恢复/换盘、
  删抢机计划、服务重启与升级（`tgbot/config.py:DEMO_BLOCKED_CONFIRM_ACTIONS`、
  `tgbot/handlers_extra.py:boot_go_callback`）。
- 只读查询（实例/配额/账单列表等）不受影响。
- 不在隔离范围内：`/command` 本质上等同目标主机的 root shell，
  演示隔离拦不住它——**演示模式白名单用户仍可经 /command 拿到
  已保存主机的 root shell，演示部署不得把白名单给不可信用户**；
  白名单本身（`MBOT_ALLOWED_USERS`）仍是第一道门。不要给
  /command 加 DEMO_MODE 拒绝（会改变演示可用性，需产品决策，
  用户未定，v2.29.2 明确不改）。

## 3. 删除确认 nonce 与二次认证（M1/M2）

- 已迁移 nonce 的确认：删组、删 Policy、移出组、删用户、删 API Key，
  以及 v2.29.2 按风险排序又迁的终止实例、删启动盘、删保留 IP、
  删 Bucket、批量终止实例、删启动卷备份（单选与多选，含实例详情
  的多选）。确认按钮带目标尾码（`c:<action>:<idx>:<target[-8:]>`），
  执行时校验发起时登记的完整目标与 10 分钟 TTL，单次消费；缺记录、
  尾码不符、超 TTL 一律拒绝（`tgbot/confirm.py`）。
- M-1（v2.29.2）：门 4 消费 nonce 时把完整 target_id 一并取回，
  执行分支把解析出的目标 OCID / 指纹与它按完整值再对一次
  （`tgbot/handlers_extra.py:_confirmed_target_error`、
  `tgbot/handlers.py:confirm_callback` 的 terminate 分支）；
  只验尾码（末 8 位）挡不住确认发出后列表漂移导致的删错目标。
- 未迁移的确认点（仍只带 idx）：实例启停、换 IP、改规格、
  删 IPv6/对象、删抢机计划、删 MFA、建用户/密钥、改用户描述/邮箱、
  重装/恢复/换盘、删最早备份、服务重启与升级。执行分支仍有 idx
  重查与授权检查，但没有 nonce 绑定与 TTL。
- 二次认证：删组/删 Policy/移出组在确认后、执行前要求回复面板
  管理员密码（复用 `web.auth.verify_password`），通过后 10 分钟
  内同类删除不再重复要求；3 次输错或超 10 分钟取消本次删除。
  删用户已有“输入用户名确认”一层，不再叠加密码二次认证；
  面板管理员密码哈希未配置时二次认证直接拒绝（不静默放行）。
- L-2（v2.29.2，接受现状，不改代码）：一次密码通过后，
  delgroup/delpolicy/rmgroup 在 10 分钟内全部免密，三类删除共用
  一个标志，范围略宽于“本次删除”。接受的理由：这是文档所述的
  “同类删除”设计而非实现错误；收紧到 (action, target) 绑定会
  让连续删多个组/策略时反复输密码，可用性代价大于收益；窗口
  只有 10 分钟且须先过一次密码，残余风险有限。

## 4. 账号表以 env 文件为准（H2/H-1）

- Bot 与面板一样以 env 文件（`web.config.ENV_FILE`）里的
  `MBOT_COMPARTMENT_*` 为准读账号表，进程环境变量只在 env 文件
  不存在时回退；删账号后调 `tgbot/config.py:reload_profiles()`
  刷新，不用重启机器人。切换账号时按磁盘最新状态重算一次再校验，
  已删账号与无真实凭据的占位符 DEFAULT 都拒绝切换。
- H-1（v2.29.2）：只靠切换时重算不够——已选中的账号无需重切
  即可继续用，内存里的 PROFILES 与 `_OCI_CLIENTS` 缓存（私钥已
  在内存 signer 里）不会自动失效。所以每次取客户端前
  （`tgbot/services.py:get_cli` / `get_compartment`、
  `tgbot/handlers_extra.py:_get_iam_cli`、确认执行入口）都按磁盘
  重算校验当前 profile，已删即拒绝并清缓存、清已选账号；账号
  切换菜单打开前先 `reload_profiles()`，已删账号不再列出。
  Web 删账号只清 Web 侧缓存并返回 `bot_restart_needed: True`，
  没有通知通道强制 Bot 重载——Bot 侧用“每次取客户端时校验”
  兜底，不依赖 Web 通知（方案 (a)；方案 (b) 的信号/控制文件/
  重启服务未做：多一个跨进程通知通道就多一个失效模式与误触
  面，而 (a) 已在所有写入口前拦截，残余风险只剩“校验本身读
  盘失败时放行”——读盘失败记 warning 不拦，避免一次读盘抖动
  把正常账号挡掉）。

## 5. 待确认主机密钥跨进程共享（M3）

- 待确认记录落盘到 `DATA_DIR/pending_host_keys.json`（0600，带
  10 分钟 TTL），bot 与面板共用读写、互相可见；确认入库仍走共享
  的 `known_hosts` 文件。
- L-4（v2.29.2）：`web.ssh` 导不进来时机器人端的兜底写盘也走
  同一把文件锁（`pending_host_keys.json.lock`）与读时过期过滤，
  与 `web/ssh.py` 的加锁实现一致，不再有读-改-写竞态丢记录。

## 6. IAM 删除跨进程锁与 Bot 启动代理校验（H1 / L4 遗留，v2.29.2）

- IAM 删除（删用户 / 移出组 / 删组 / 删 Policy）Bot 与 Web 共用
  一把删锁（`oci/delete_lock.py` 的 `iam_delete_lock()`，锁文件
  `<DATA_DIR>/iam_delete.lock`，0600、永久保留，拿不到锁
  fail-closed）。锁不可重入，核心层 `oci/iam.py` 不持锁。
- Bot 侧接线方式：**整个“持锁 + 重查 + 删除”放进 run_sync 的
  线程池任务里持锁**（`tgbot/handlers_extra.py:_locked_delete_user` /
  `_locked_delete_group` / `_locked_delete_policy` /
  `_locked_remove_user_from_group`），绝不在事件循环线程里拿锁
  再 await——否则另一回调等锁会阻塞整个事件循环，持有者等不到
  run_sync 回来即死锁。删用户时锁内最后一次重查才作数，锁外
  的预查只是提前拦错。
- Bot 启动时同样校验一次生效的 OCI 代理
  （`tgbot/bot.py:check_startup_oci_proxy`，与 Web 的 `_lifespan`
  启动校验同款）：非法代理记 error 并拒绝使用，不阻塞启动。
- L-5（v2.29.2）：`web/ssh.py` 的兜底 DATA_DIR 改成与
  `web/config.py` 一致的默认路径（`~/workspace/rbot-clone/web/data`，
  `MBOT_WEB_DATA_DIR` 优先），不再是仓库根 `data/`；仅
  web.config 导入失败时生效，生产两进程都走
  `MBOT_WEB_DATA_DIR`。
