# 换 IP 停止更换需求 / Change-IP Stop Requirements

> 状态：需求文档（待实现）。实现方按本文档出补丁；补丁针对 v2.43.7 staging 树（实现方手里已有该版源码），只改代码与文案，不升版本号（VERSION / README / CHANGELOG / `MBOT_PINNED_TAG` 由发版时统一处理），不部署、不推 GitHub（另行安排）。
>
> 背景：用户 2026-12-09 在面板换 IP 弹框截图反馈——点了「确认换 IP」后，换 IP 要撞目标网段、最多可重试 200 次，一轮要调好几次 OCI 接口，整个过程可能跑好几分钟，期间没有任何「正在更换」的提示，也没有任何办法停下来。用户原话：「加个停止更换」「点了更换IP，要显示正在更换」。
>
> 依据：本文档按 staging 树 `~/workspace/rbot-clone-public/` 现有代码现状编写（v2.43.7），文件/函数/接口名均取自代码原文，不是凭空设计。

## 1. 目标

1. 点了「确认换 IP」后，界面立刻明确显示「正在更换」（不是静止弹框、不是无反馈等待），用户一眼知道换 IP 正在进行。
2. 换 IP 进行中随时可以「停止更换」：点一下就停，不用等 200 次重试跑完，也不用关页面、不用重启服务。
3. 停止是安全的：停下时实例一定还绑着一个可用的公网 IP（不断网、不失联），不回滚、不删 IP，只是不再继续换下一轮。
4. 网页面板与 Telegram 机器人行为一致：同一套停止语义、同一套状态（`cancelled`），双端都能停。

## 2. 现状（实现方先读）

### 2.1 换 IP 是同步跑的，循环里没有停止检查

- 入口：`POST /api/instances/{instance_id}/change-ip`（`web/routes/instances.py` 约 901 行）。点确认后，前端 `web/static/js/instances.js` 约 1561 行的确认处理函数用 `await MBot.api(...)` 等整个请求返回；弹框在请求期间一直开着，没有进度提示、没有停止按钮；`取消`按钮只是关弹框，不停操作。
- 后端是同步的：路由里直接调 `oci/network.py` 的 `change_public_ip()`（约 997 行），跑完才返回。路由先建一条任务记录（`TASKS.create("change-ip", detail=f"实例 {instance_id} 换公网 IP", label=f"换 IP · {instance_id}")`，再 `set_status(task_id, "running")`），跑完才 `set_status(task_id, "done"/"failed")` 并写结果。
- 循环没有停止点：`change_public_ip()` 里是 `for _ in range(max_retries)`（`max_retries` 1–200，默认 10），每轮依次是：建新保留 IP → 删旧 IP 前调 `on_old_ip_record` 回调记旧 IP → 解绑/删旧 IP → 绑新 IP → 删已解绑的旧保留 IP 对象 → 检查是否命中 `prefix`。整个循环**不检查任何停止标志**，一旦开始就跑到撞中或次数耗尽。
- 机器人端同样停不下来：`tgbot/handlers_extra.py` 约 8555 行用 `await run_sync(change_public_ip, ...)` 直接跑，不建任务记录、不检查停止标志；跑完才回一条结果消息。

### 2.2 任务取消机制已有，但换 IP 没接上

- 取消是协作式的：`web/tasks.py` 的 `TaskRegistry.cancel(task_id)`（约 393 行）置 `stop_event` 并把任务标为 `cancelled`；循环方须定期检查 `stop_event` 才真停下来（抢机循环就是这么做的，见 `web/tasks.py` 约 1035 行的跨进程取消监听与 `_run_grabber`）。
- 任务页已有取消按钮：`web/static/js/tasks.js` 约 115 行，运行中行挂「取消」按钮，调 `POST /api/tasks/{task_id}/cancel`（`web/routes/create.py` 约 611 行）。但换 IP 循环不查 `stop_event`，所以现在点取消只会把任务记录标成 `cancelled`，换 IP 循环还在后台继续换——**这是假取消，必须修掉**：取消后循环必须真停，不能出现「记录已取消、换 IP 还在换」的不一致。
- 跨进程取消已有现成机制：`tgbot/task_store.py` 的 `request_cancel()`（约 426 行，置 `cancel_requested`）+ `start_cancel_watcher()`（约 695 行，轮询到就置 `stop_event`），抢机跨进程取消就是走这条路；机器人端换 IP 要停下来时复用它，不要另造一套。

### 2.3 任务页已有「正在运行」显示，可复用

- 任务筛选（v2.43.7）之后，任务页默认只显示正在运行的任务，换 IP 任务跑起来时会在「正在运行」档里出现，带取消按钮；每轮删旧 IP 前的 `on_old_ip_record` 回调会往任务日志追加一条旧 IP 记录（`web/routes/instances.py` 约 944 行），所以任务日志里已有按轮次的进度痕迹，可供前端读来显示进度。

## 3. 停止语义（核心规则，双端共用）

这几条是底线，实现时一条都不能打折：

1. **只在轮次之间停**：停止检查点放在每轮循环开头（建新保留 IP 之前）。绝不在一轮中间停——不中断正在进行的解绑/绑定/删除序列，绝不让实例出现「旧 IP 已解绑、新 IP 还没绑上」的无公网 IP 窗口。
2. **停下后实例保持当前 IP**：停止不回滚、不恢复旧 IP。停下时实例绑着哪个 IP 就留哪个 IP——没跑完第一轮时是原始 IP，跑完 N 轮后是第 N 轮换上的新 IP。任务日志与返回结果必须写明停止时的当前 IP 与已尝试次数，用户一看就知道现在用的是哪个 IP。
3. **停止不是失败**：任务状态标为 `cancelled`（不是 `failed`，不是 `done`）；接口返回成功（`ok: true`）并带 `cancelled: true`，前端显示中性提示（「已停止更换」），不要按错误处理（不要红字报错、不要当失败记）。
4. **停止要及时**：点「停止更换」后，循环在下一个轮次边界停下（即当前这一轮跑完就停，不再开下一轮）。一轮是几次 OCI 调用，最长不过几十秒；不要等整个 `max_retries` 跑完。
5. **重复停止是安全的**：对已结束（`done` / `failed` / `cancelled`）的任务再点停止，不报错、不改状态，返回「没有正在进行的换 IP」即可；两次停止不重复执行、不重复记日志。
6. **旧 IP 记录不受影响**：每轮删旧 IP 前记旧 IP 的逻辑（`on_old_ip_record`）不动；停止时已绑的当前 IP 与已删的旧 IP 都已在任务日志里有据可查。

## 4. 网页面板需求

### 4.1 现状（实现方先读）

- 换 IP 弹框：`web/templates/instances.html` 的 `change-ip-modal`（字段：目标网段下拉、目标网段输入、最多换几次默认 10、取消 / 确认换 IP 两个按钮）；逻辑在 `web/static/js/instances.js` 约 1427 行（打开弹框）与约 1561 行（点确认：校验 `prefix` 与 `max_retries` 1–200，调接口，成功后关弹框、清缓存、重载实例列表，失败 toast）。
- 实例列表：`web/static/js/instances.js` 渲染实例卡片/行（含公网 IP、换 IP 入口）；目前不感知换 IP 任务是否在跑。
- 任务页：`web/static/js/tasks.js` 拉 `/api/tasks` 渲染；运行中行有取消按钮（调 `POST /api/tasks/{id}/cancel`）；有运行中任务时每 5 秒轮询。
- 文案：`web/static/js/i18n.js` 的 `instances.*` 键（换 IP 相关）与 `tasks.*` 键（取消相关）。

### 4.2 功能需求

1. **弹框显示「正在更换」**：点「确认换 IP」后，弹框立即切换到进行中状态——显示「正在更换…」（带转圈/加载样式，不能是静止文字），「确认换 IP」按钮变灰禁用（防重复点），并出现「停止更换」按钮。弹框在换 IP 结束（成功/撞段耗尽/停止/失败）前保持打开，结束后按现有逻辑关弹框、toast 结果、重载实例列表。
2. **弹框里点「停止更换」就停**：点「停止更换」后调停止接口（见 4.4），循环在轮次边界停下；接口返回后弹框显示「已停止更换，当前 IP 是 X（已尝试 N 次）」，关弹框、重载实例列表。不要等 200 次跑完。
3. **关弹框不停操作**：弹框右上角 `×` 与「取消」按钮只关弹框，不停止换 IP（换 IP 继续在后台跑）。关弹框后用户仍能从实例卡片（需求 4）或任务页（需求 5）看到并停止它。这一点要在弹框进行中状态下用一句小字写明（见 4.3），避免用户以为关了就是停了。
4. **实例卡片显示「正在更换」与「停止更换」**：某实例有换 IP 任务在跑时，该实例卡片/行上显示「正在更换」状态（徽章或状态行，一眼可见），并出现「停止更换」按钮；点它与弹框里的「停止更换」同效。换 IP 结束后（成功/停止/失败）徽章与按钮消失，恢复正常显示。实现时以前端轮询任务列表判断（见 4.4），不要改实例列表接口的返回结构。
5. **任务页取消按钮必须真停**：任务页「正在运行」档里换 IP 任务的取消按钮，点后循环必须真停下来（不再是假取消）。取消后任务状态为 `cancelled`，日志里有「已停止更换，当前 IP 是 X（已尝试 N 次）」；取消成功 toast 沿用现有 `tasks.cancelled` 文案。不要为换 IP 另做一套取消按钮，复用现有取消按钮与 `POST /api/tasks/{id}/cancel` 接口。
6. **停止后前端刷新**：无论从哪个入口停止，停止完成后实例列表刷新（公网 IP 显示为停止时的当前 IP），任务页刷新（该任务变为 `cancelled`）。不要出现「已停止但列表还显示旧 IP」的滞后。
7. **语言切换**：新增文案跟随当前语言（中/英），切换语言后进行中状态与按钮文案同步变，不重置换 IP 操作本身。

### 4.3 网页文案（需新增 i18n 键，中英双语，写进 `web/static/js/i18n.js` 的 `instances.*` 区）

| 键（建议） | 中文 | 英文 |
|---|---|---|
| `instances.change_ip_in_progress` | 正在更换… | Changing IP… |
| `instances.change_ip_stop` | 停止更换 | Stop Changing IP |
| `instances.change_ip_stopped` | 已停止更换，当前 IP 是 {ip}（已尝试 {count} 次） | IP change stopped. Current IP is {ip} (tried {count} times). |
| `instances.change_ip_close_note` | 关掉弹框不会停止换 IP，可在实例卡片或任务页停止。 | Closing this dialog won't stop the change. You can stop it from the instance card or the Tasks page. |
| `instances.change_ip_not_running` | 没有正在进行的换 IP，无需停止。 | No IP change in progress. |
| `instances.change_ip_stop_failed` | 停止失败：{error} | Failed to stop: {error} |

复用现有键：停止成功 toast 用 `instances.change_ip_stopped`；任务页取消成功 toast 沿用 `tasks.cancelled`；弹框原有确认/取消文案不动。

### 4.4 实现提示（网页）

- **后端接停止信号**：给 `oci/network.py` 的 `change_public_ip()` 加一个可选参数（如 `should_stop=None`，可调用对象，返回真即停；或直接传 `threading.Event`），在 `for _ in range(max_retries)` 每轮开头检查一次；停下时返回现有结果字典再加 `cancelled: True`（`new_ip` 为停止时的当前 IP、`attempts` 为已尝试次数、`matched: False`），不要抛异常。不要改现有返回字段的含义。
- **路由接线**：`web/routes/instances.py` 的 `change_ip` 在建任务后，把 `TASKS.stop_event(task_id)` 传给 `change_public_ip()`（如传 `lambda: TASKS.stop_event(task_id).is_set()`，注意 `stop_event()` 可能返回 `None` 时的容错）；收到 `cancelled: True` 的结果时，任务标 `cancelled`、日志追加停止行、返回 `{ok: true, cancelled: true, new_ip, attempts, ...}`（不是 4xx/5xx）；其余成功/失败路径一字不动。
- **停止入口（建议新增一个实例级接口）**：新增 `POST /api/instances/{instance_id}/change-ip/stop`，作用是找到该实例正在跑的换 IP 任务并取消它——按 `kind == "change-ip"` + `label == f"换 IP · {instance_id}"` + `status` 在 `pending`/`running` 里找（`label` 格式由 `change_ip` 路由设定，稳定可用；如实现方想更稳，可给任务记录加 `instance_id` 字段，但那要动 `tgbot/task_store.py`，须补测试）；找到就调 `TASKS.cancel(task_id)`，返回 `{ok: true, cancelled: true, task_id}`；找不到在跑的任务返回 `{ok: true, cancelled: false, reason: "not_running"}`（不是报错）。弹框与实例卡片的「停止更换」都调这个接口；任务页取消按钮继续走现有 `POST /api/tasks/{id}/cancel`（两者最终都置同一个 `stop_event`）。
- **弹框进行中状态**：确认处理函数里，发起请求前先把弹框切到进行中状态（显示 `instances.change_ip_in_progress` + 转圈，禁用确认按钮，显示「停止更换」按钮与 `instances.change_ip_close_note` 小字）；请求返回（成功/停止/失败）后再按现有逻辑处理。停止按钮的回调调停止接口，不要直接 `abort()` 请求——请求本身由后端循环停下后正常返回，前端等它返回再 toast 与关弹框。
- **实例卡片感知**：实例列表页轮询 `GET /api/tasks`（与任务页同节奏、有换 IP 在跑时每 5 秒一次即可；无在跑任务时不轮询），按 `kind == "change-ip"` + `label` 匹配实例，找到 `running` 的就给该卡片加「正在更换」徽章与「停止更换」按钮。不要改 `/api/instances` 的返回结构。
- **不要动**：换 IP 的 OCI 步骤顺序（先建后删、绑失败回滚、临时 IP 先删再绑）、`max_retries` 1–200 校验、目标网段校验、旧 IP 记录回调、任务筛选四档逻辑、重新认证弹框（换 IP 仍免重新认证，见 v2.43.7）。

## 5. Telegram 机器人需求

### 5.1 现状（实现方先读）

- 换 IP 入口：实例详情里的「🔁 换 IP」按钮（`tgbot/keyboards.py` 约 324 行，`instances.action_change_ip`），后续流程在 `tgbot/handlers_extra.py` 约 8555 行：读 `pending_changeip` 草稿（`prefix` / `max_retries`，上限 200，已与网页对齐），调 `await run_sync(change_public_ip, ...)`，跑完按 `matched` 回不同结果文案（`changeip.done` / `changeip.done_prefix_hit` / `changeip.done_prefix_miss`）。
- 机器人任务注册表：`tgbot/services.py` 的 `TaskRegistry`（`list_all()` / `running()` / `get()` / `cancel()`），与网页共用同一份 `tasks.json`；跨进程取消走 `task_store.request_cancel` + `start_cancel_watcher`（见 2.2）。
- 文案：`tgbot/i18n.py` 的 `changeip.*` 键；回复统一走 `tgbot/handlers_extra.py` 的 `_reply()`。

### 5.2 功能需求

1. **机器人换 IP 也要能停**：机器人发起的换 IP，同样在轮次边界可停，停止语义与第 3 节完全一致（保持当前 IP、任务 `cancelled`、日志记当前 IP 与次数、不是失败）。
2. **机器人换 IP 建任务记录**：机器人发起换 IP 时，先建一条与网页同格式的任务记录（`kind "change-ip"`、`label "换 IP · {实例名或 ID}"`），这样它会出现在任务页「正在运行」档里，网页端点取消也能停掉机器人发起的换 IP（跨进程取消，见 5.4）。以前机器人换 IP 不建任务记录，这次补上。
3. **机器人进行中显示与停止按钮**：换 IP 开始后，机器人发一条「正在更换…」消息（带当前实例名与目标网段/次数），并挂一个「⛔ 停止更换」内联按钮；点按钮即停，停下后原地编辑该消息为「已停止更换，当前 IP 是 X（已尝试 N 次）」。不要新发一条消息刷屏。
4. **双端互通**：网页任务页取消能停掉机器人发起的换 IP；机器人「停止更换」按钮能停掉网页发起的换 IP（两者最终都走同一份 `tasks.json` 的取消机制）。

### 5.3 机器人文案（需新增 i18n 键，中英双语，写进 `tgbot/i18n.py` 的 `changeip.*` 区）

| 键（建议） | 中文 | 英文 |
|---|---|---|
| `changeip.in_progress` | 🔁 正在更换 {name} 的公网 IP…（目标 {prefix}，最多 {retries} 次） | 🔁 Changing public IP for {name}… (target {prefix}, up to {retries} tries) |
| `changeip.stop` | ⛔ 停止更换 | ⛔ Stop Changing IP |
| `changeip.stopped` | 已停止更换，当前 IP 是 {ip}（已尝试 {count} 次）。 | IP change stopped. Current IP is {ip} (tried {count} times). |
| `changeip.not_running` | 没有正在进行的换 IP，无需停止。 | No IP change in progress. |

复用现有键：换 IP 完成/撞中/未撞中文案（`changeip.done` / `changeip.done_prefix_hit` / `changeip.done_prefix_miss`）不动；停止成功后如需另发结果消息，复用 `changeip.stopped`。

### 5.4 实现提示（机器人）

- **接停止信号**：机器人跑 `change_public_ip` 的线程里，用一个本进程的 `threading.Event` 做停止标志，传 `should_stop=event.is_set`；同时用 `start_cancel_watcher(tasks_path, task_id, event)` 监听共享文件的 `cancel_requested`，这样网页端取消也能置起这个 `event`。`run_sync` 跑的线程与监听线程在同一进程，`event` 共享即可。
- **停止按钮回调**：建议复用现有任务取消回调的命名空间（如 `t:cancel:<task_id>`，`tgbot/handlers_extra.py` 的 `task_cancel_callback` 已处理它），「⛔ 停止更换」按钮直接挂 `t:cancel:<task_id>`；点后按现有取消流程走（`TASKS.cancel()`），成功后把进行中消息原地编辑为 `changeip.stopped`。不要为换 IP 另起一套回调命名空间。
- **任务记录**：机器人建任务记录时 `label` 用网页同格式（`换 IP · {instance_id}`，实例名与 ID 取哪个以网页为准，两边 `label` 格式必须一致，否则 4.4 的停止接口按 `label` 找不到机器人建的任务）。

## 6. 双端一致性要求

| 检查项 | 网页 | 机器人 | 一致点 |
|---|---|---|---|
| 停止语义 | 轮次边界停、保持当前 IP、任务 `cancelled` | 同左 | 相同，见第 3 节 |
| 进行中显示 | 弹框「正在更换…」+ 实例卡片徽章 | 「正在更换…」消息 | 均明确可见 |
| 停止入口 | 弹框按钮 / 实例卡片按钮 / 任务页取消按钮 | 内联「⛔ 停止更换」按钮 / 任务页取消按钮 | 均调同一取消机制 |
| 停止后状态 | 任务 `cancelled`，日志记当前 IP 与次数 | 同左 | 相同 |
| 停止后提示 | 「已停止更换，当前 IP 是 X（已尝试 N 次）」 | 同左 | 相同（中英双语） |
| 互通 | 网页能停机器人发起的换 IP | 机器人能停网页发起的换 IP | 双向互通 |

## 7. 不做（非目标）

- 不改换 IP 的 OCI 步骤顺序与回滚逻辑（先建后删、绑失败回滚、临时 IP 先删再绑、旧 IP 记录回调均不动）。
- 不改 `max_retries` 1–200 的校验与默认值 10，不改目标网段校验与下拉框，不改换 IP 免重新认证（v2.43.7 已定）。
- 不改任务状态机、不新增状态值（停止用已有的 `cancelled`，不另造 `stopped` 之类的新状态）。
- 不改任务筛选四档逻辑、不改抢机/创建/删除的业务逻辑。
- 不升版本号（VERSION / README / CHANGELOG / `MBOT_PINNED_TAG` 由发版时统一处理）。
- 不推 GitHub、不部署（实现完成后走正常测试与部署流程，另行安排）。
- 不做「停止后自动换回原始 IP」——停止就是停在当前 IP，不回滚（见第 3 节第 2 条）；如用户想换回原始 IP，重新点一次换 IP 即可。

## 8. 验收标准

实现方自测通过以下全部项，方可交测试/部署：

1. **进行中显示**：网页点「确认换 IP」后弹框立即显示「正在更换…」与转圈，确认按钮禁用；实例卡片上出现「正在更换」徽章；任务页「正在运行」档里出现该换 IP 任务。
2. **弹框停止**：进行中点弹框里的「停止更换」，循环在轮次边界停下；弹框显示「已停止更换，当前 IP 是 X（已尝试 N 次）」；实例公网 IP 变为停止时的当前 IP；任务状态为 `cancelled`（不是 `failed`）。
3. **卡片停止**：关掉弹框（操作继续跑），在实例卡片上点「停止更换」，同样停下，效果与弹框停止一致。
4. **任务页取消真停**：任务页点换 IP 任务的取消按钮，循环真停下来；取消后任务为 `cancelled`，且实例不再继续换 IP（查任务日志与实例当前 IP，确认次数不再增长）。
5. **停止不丢 IP**：停止后实例始终绑着一个公网 IP（查实例当前 IP 可达，SSH/面板均能看到它）；停止前后不出现无 IP 的中间态；停止时的当前 IP 与任务日志一致。
6. **停止不是失败**：停止后前端显示中性提示（不是红字报错）；任务状态是 `cancelled` 不是 `failed`；接口返回 `ok: true` + `cancelled: true`（不是 4xx/5xx）。
7. **重复停止安全**：对已结束的换 IP 任务再点停止，返回「没有正在进行的换 IP」，不报错、不改状态、不重复记日志。
8. **撞段中途停止**：设目标网段 + 较大重试次数（如 50 次），跑几轮后点停止，停下时当前 IP 为已换上的某轮新 IP（不是原始 IP），日志写明已尝试次数；再点一次换 IP 能正常继续换。
9. **机器人停止**：机器人发起换 IP，点「⛔ 停止更换」能停下，消息原地变为停止文案；网页任务页取消能停掉机器人发起的换 IP；机器人按钮能停掉网页发起的换 IP。
10. **语言**：网页与机器人各切一次英文，「正在更换」「停止更换」「已停止更换」等均为英文；切回中文后操作本身不受影响。
11. **回归**：既有相关测试全过（见 9.3），无新增失败；换 IP 正常流程（一次换成、撞段撞中、撞段耗尽）行为与改动前一致。

## 9. 实现方参考：关键文件与测试

### 9.1 要改的文件清单（建议范围，实现方可按需微调，但不要扩大到无关文件）

| 文件 | 改动内容 |
|---|---|
| `oci/network.py` | `change_public_ip()` 加可选停止参数（如 `should_stop`），每轮开头检查，停下时返回带 `cancelled: True` 的结果字典；其余步骤与返回字段不动 |
| `web/routes/instances.py` | `change_ip` 把 `TASKS.stop_event(task_id)` 接进 `change_public_ip()`；收到 `cancelled` 结果时任务标 `cancelled`、记停止日志、返回 `{ok: true, cancelled: true, ...}`；新增 `POST /api/instances/{id}/change-ip/stop`（按 `kind` + `label` 找在跑任务并取消） |
| `web/templates/instances.html` | 换 IP 弹框加进行中状态区（「正在更换…」+ 转圈）与「停止更换」按钮、关弹框不停止的小字说明 |
| `web/static/js/instances.js` | 确认处理函数：发起前切进行中状态、禁用确认按钮；「停止更换」调停止接口；实例卡片轮询任务列表显示「正在更换」徽章与停止按钮；停止后刷新实例列表 |
| `web/static/js/i18n.js` | `instances.*` 区新增 4.3 的键（中英双语） |
| `web/static/js/tasks.js` | 无需大改（取消按钮已存在）；确认取消换 IP 任务后循环真停（后端接线生效后自然满足），必要时补停止后的提示文案复用 |
| `tgbot/handlers_extra.py` | 机器人换 IP 建任务记录、发进行中消息挂停止按钮、跑 `change_public_ip` 时传停止标志；停止回调复用 `t:cancel:<task_id>`，停后原地编辑消息 |
| `tgbot/services.py` | 如需，机器人换 IP 建任务记录与取消接线复用现有 `TaskRegistry`；跨进程取消监听复用 `start_cancel_watcher` |
| `tgbot/keyboards.py` | 进行中消息的停止按钮（复用 `t:cancel:<task_id>`） |
| `tgbot/i18n.py` | `changeip.*` 区新增 5.3 的键（中英双语） |

### 9.2 不改的文件（实现方不要碰）

- `oci/network.py` 的换 IP 步骤顺序、回滚逻辑、旧 IP 记录回调、`_call_with_retries`（只加停止检查点，不动步骤本身）
- `tgbot/task_store.py`（任务存储、状态值、跨进程取消机制均不动；如确需给任务记录加 `instance_id` 字段，须补测试并说明理由，优先用 `label` 匹配）
- `web/tasks.py`（`TaskRegistry.cancel` / `stop_event` 语义不动）
- `web/routes/create.py`（`POST /api/tasks/{id}/cancel` 不动）
- 任务筛选四档逻辑、版本文件（VERSION / README / CHANGELOG / `MBOT_PINNED_TAG`）

### 9.3 相关测试（实现后须跑，全部通过、0 新增失败）

| 测试 | 覆盖点 |
|---|---|
| `tests/test_network_ipv6.py` / 换 IP 相关测试 | `change_public_ip` 既有行为（一次换成、撞段撞中/耗尽、回滚）不受影响 |
| `tests/test_web_instance_ops.py` | 换 IP 接口既有行为；新增：停止后返回 `cancelled: true` 且任务为 `cancelled`、实例保持当前 IP |
| `tests/test_web_api.py`（任务取消用例） | `POST /api/tasks/{id}/cancel` 行为不变；新增：取消换 IP 任务后循环真停（mock 循环多轮，置停止标志后不再开新一轮） |
| `tests/test_tgbot_handlers_extra.py`（换 IP 用例） | 机器人换 IP 既有行为；新增：机器人换 IP 建任务记录、停止按钮回调、跨进程取消停下循环 |
| 新增测试（实现方补） | `should_stop` 在轮次边界生效（第一轮内不中断、轮间停下）、停止后 `new_ip` 为当前 IP 且 `cancelled: True`、停止接口找不到在跑任务时返回 `not_running` 不报错、重复停止安全、实例卡片与弹框含「停止更换」按钮（静态检查）、`i18n.js` 与 `tgbot/i18n.py` 新键中英齐全 |

### 9.4 交付形式（回答用户问题：可以只写补丁）

- 可以只写补丁。实现方手里已有 v2.43.7 源码（staging 树），按本文档改完后出一个 `diff -ruN` 补丁（或 `git diff`）即可，不用打完整包。
- 补丁须干净应用在 v2.43.7 staging 上（0 reject、0 `.rej`/`.orig`）；补丁内不要含真实凭据、OCID、IP、租户信息；文案示例里的实例名/IP 一律用占位符（如 `203.0.113.x`、`DEMO-*`）。
- 实现完成后跑全量测试与脱敏扫描（`bash scripts/check_desensitize.sh .`，基线 1222 处、0 新增），再走正常评审、部署流程，均另行安排。

---

*文档位置：`docs/changeip-stop-requirements.md`（staging 树）。用户原话：「加个停止更换」「点了更换IP，要显示正在更换」「你只写需求就可以了」「可以只写补丁吗？他有刚才的源码」。*
