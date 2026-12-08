# 任务管理筛选需求 / Task Management Filter Requirements

> 状态：需求文档（待实现）。实现方按本文档动手；版本号由发版时统一升，不在本需求内；部署与线上验证另行安排，不在本需求内。
>
> 背景：用户 2026-12-09 在面板任务管理页截图反馈——历史开机记录（抢机/创建任务）全量堆在一起，又长又乱，要求整理：默认只显示正在运行的任务，失败、成功、全部任务各做一个按钮切换，双端（网页面板 + Telegram 机器人）同做。
>
> 依据：本文档按 staging 树 `~/workspace/rbot-clone-public/` 现有代码现状编写（v2.43.4），文件/函数/接口名均取自代码原文，不是凭空设计。

## 1. 目标

1. 任务管理页默认只显示正在运行的任务，历史记录不再默认全量出现。
2. 四档筛选可切换：正在运行（默认）、失败、成功、全部任务；当前选中档位清晰可见。
3. 网页面板与 Telegram 机器人行为一致：同一套筛选口径、同一默认视图、同一状态语义。
4. 只改展示层：不改历史数据、不改任务状态机、不改任务生命周期（抢机/取消/删除逻辑不动）。

## 2. 筛选口径（双端共用，以后端状态字段为准）

### 2.1 后端状态值（现状，不可改）

任务记录存在共享文件 `tasks.json`（网页与机器人共用同一份，见 `tgbot/task_store.py` 的 `tasks_path()`），状态字段 `status` 的规范值只有五种（小写）：

| 状态值 | 含义 | 终态 |
|---|---|---|
| `pending` | 已注册、未开始 | 否 |
| `running` | 进行中 | 否 |
| `done` | 已完成（成功） | 是 |
| `failed` | 失败 | 是 |
| `cancelled` | 已取消 | 是 |

补充说明：

- 终态集合代码里已有：`tgbot/task_store.py` 的 `TERMINAL_STATUSES = ("done", "failed", "cancelled")`。
- 缺失 `status` 的旧记录由 `_normalize()` 补为 `cancelled`（见 `tgbot/task_store.py`）。
- 网页前端另有兼容拼写（只做展示容错，不作为筛选依据）：`web/static/js/tasks.js` 的 `isRunning()` 把 `RUNNING / PENDING / IN_PROGRESS` 都算运行中；状态徽章把 `SUCCESS / COMPLETED / DONE` 算成功、`FAILED / ERROR` 算失败。筛选以后端规范值（小写五种）为准，兼容拼写只影响徽章颜色，不改变分桶。

### 2.2 四档分桶规则（双端必须一致）

| 筛选档位 | 键名 | 包含的状态 | 备注 |
|---|---|---|---|
| 正在运行 | `running` | `pending`、`running` | 默认档位 |
| 失败 | `failed` | `failed` | |
| 成功 | `success` | `done` | |
| 全部任务 | `all` | 全部（含 `cancelled`） | |

规则：

- 已取消（`cancelled`）的任务只在「全部任务」里出现，不进其他三档。
- 未知状态值（不在上表五种里的）只在「全部任务」里出现。
- 不新增状态值、不另造状态机、不改 `status` 的写入逻辑。

## 3. 网页面板需求

### 3.1 现状（实现方先读）

- 页面路由：`GET /tasks`（`web/routes/pages.py` 约 184 行，须登录），渲染 `web/templates/tasks.html`。
- 列表接口：`GET /api/tasks`（`web/routes/create.py` 约 596 行）返回 `{"ok": true, "tasks": [...]}`，即 `web/tasks.py` 的 `TaskRegistry.list()`（全部任务，按注册顺序，含机器人建的任务）。
- 单任务接口：`GET /api/tasks/{task_id}`（同文件约 602 行，含日志与结果）；取消 `POST /api/tasks/{task_id}/cancel`；删除 `DELETE /api/tasks/{task_id}`（只删已结束任务，运行中须先取消）。
- 模板：`web/templates/tasks.html`——表格 `#task-table` / `#task-tbody`、空状态 `#task-empty`、刷新按钮 `#btn-refresh-tasks`；下方「抢机计划」区与本次无关，不要动。
- 逻辑：`web/static/js/tasks.js`——拉 `/api/tasks` 渲染行；点行展开调 `/api/tasks/{id}` 看完整日志；运行中行有「取消」按钮、已结束行有「删除」按钮；只要列表里有运行中任务就每 5 秒自动轮询，否则停轮询。
- 文案：`web/static/js/i18n.js` 的 `tasks.*` 键（约 766–810 行）；状态中文映射 `TASK_STATUS_ZH`（约 1528 行）；语言切换事件 `mbot-lang-change` 触发重渲染。

### 3.2 功能需求

1. **筛选按钮组**：在任务表格上方加一组四个按钮——正在运行 / 失败 / 成功 / 全部任务。默认选中「正在运行」。
2. **默认视图**：页面打开（及每次刷新数据）默认只显示正在运行的任务（`pending` + `running`），失败/成功/已取消的历史任务默认不出现。
3. **切换**：点任一按钮立即切换列表，只显示该档的任务；切换不重新加载页面；切换后仍可点行展开看日志。
4. **选中态清晰可见**：当前选中的按钮有明确视觉区分（如 `btn-primary` 高亮样式，与未选中按钮明显不同）；只靠按钮文字区分不算达标。
5. **空状态分档**：某档没有任务时，空状态区显示该档对应的文案（见 3.3），不要全档共用一句「暂无任务」。
6. **自动刷新不变**：运行中任务仍每 5 秒自动刷新进度。轮询是否继续按「全量列表里是否存在运行中任务」判断（不是按当前可见档位判断），避免用户切到「失败」档时后台轮询停掉、切回「正在运行」看到旧进度。
7. **行操作不变**：取消（仅运行中行）、删除（仅已结束行）、点行展开日志，均不受筛选影响；展开的日志行在切换档位后可关闭/收起，不要求跨档保留展开态。
8. **语言切换**：按钮文案与空状态文案跟随当前语言（中/英），切换语言后筛选档位不变、列表不重置回默认档。

### 3.3 网页文案（需新增 i18n 键，中英双语，写进 `web/static/js/i18n.js` 的 `tasks.*` 区）

| 键（建议） | 中文 | 英文 |
|---|---|---|
| `tasks.filter_running` | 正在运行 | Running |
| `tasks.filter_failed` | 失败 | Failed |
| `tasks.filter_success` | 成功 | Succeeded |
| `tasks.filter_all` | 全部任务 | All Tasks |
| `tasks.empty_running` | 暂无正在运行的任务 | No tasks running right now |
| `tasks.empty_failed` | 暂无失败的任务 | No failed tasks |
| `tasks.empty_success` | 暂无成功的任务 | No successful tasks |
| `tasks.empty_all` | 暂无任务 | No tasks yet |

另：页面顶部说明文案 `tasks.intro` 应补一句筛选说明（中英双语），例如中文「默认只显示正在运行的任务，点上方按钮可切换查看失败、成功或全部任务。」。

### 3.4 实现提示（网页）

- 筛选可在前端对 `/api/tasks` 返回的全量列表做（列表量小，无需改接口）；分桶按 2.2 的规则、用任务的后端 `status` 字段判断。
- 不要为筛选新增后端接口；如确需服务端筛选，另起需求讨论，不在本需求内擅自加。
- 空状态标题不要再用 `data-i18n="tasks.empty_title"` 写死一句：按当前档位动态填 3.3 的文案，并保证语言切换事件（`mbot-lang-change`）后文案仍是当前档位的（不要被通用文案覆盖回去）。
- 「抢机计划」区（`#plan-table`、`#add-plan-form` 及相关逻辑）不在本次范围内，一字不动。

## 4. Telegram 机器人需求

### 4.1 现状（实现方先读）

- 入口：`/oracle` 菜单第 21 项（`tgbot/keyboards.py` 约 129 行，`("tasks", "21. 查看运行中的任务")`），主菜单快捷按钮 `menu.main_tasks`（`tgbot/i18n.py` 约 185 行，`📋 运行中的任务`，`tgbot/keyboards.py` 约 236 行），回调均为 `o:tasks`。
- 路由：`o:*` 回调进 `tgbot/handlers.py` 的 `oracle_menu_callback`，按 `:` 切分取 `parts[1]` 为菜单 key，经 `_dispatch_extra` → `tgbot/handlers_extra.py` 的 `dispatch_oracle_action` → `_DISPATCH`（约 11346 行，`"tasks": handle_tasks`）。
- 处理函数：`tgbot/handlers_extra.py` 的 `handle_tasks`（约 3373 行，菜单 21）：现状只取 `TASKS.running()`；`task_cancel_callback`（约 3387 行）处理 `t:cancel:<id>`。
- 注册表：`tgbot/services.py` 的 `TaskRegistry`——`list_all()`（约 738 行，全部任务，内存 + 共享文件合并）、`running()`（约 753 行，**注意：只返回 `status == "running"`，不含 `pending`**）、`get()`、`cancel()`。
- 列表文本：`tgbot/services.py` 的 `fmt_task_list(tasks, lang="zh")`（约 790 行）：一行一个任务、只显示 `label`（无 label 的旧任务退回「任务 <id>」）；空列表返回 `tasks.none`。
- 键盘：`tgbot/keyboards.py` 的 `task_list_keyboard(tasks, lang="zh")`（约 471 行）：每条运行中任务一个取消按钮（`t:cancel:<id>`），末行是刷新（`o:tasks`）+ 回主菜单（`o:menu`）。
- 回调注册：`tgbot/bot.py`——`CallbackQueryHandler(handlers.oracle_menu_callback, pattern=r"^o:")`、`CallbackQueryHandler(handlers_extra.task_cancel_callback, pattern=r"^t:cancel:")`。
- 文案：`tgbot/i18n.py` 的 `tasks.*` 键（约 719–728 行）：`tasks.title`（`📋 运行中的任务`）、`tasks.none`（`当前没有运行中的任务。`）、`tasks.old_label`、`tasks.cancelled`、`tasks.cancel_failed`、`tasks.cancel`；菜单文案 `menu.tasks`（约 210 行）与 `menu.main_tasks`（约 185 行）。
- 回复机制：统一走 `tgbot/handlers_extra.py` 的 `_reply()`（约 607 行，`menu_tracker.reply` 的薄包装）；菜单内切换用 `menu_tracker.safe_edit` 原地编辑消息。

### 4.2 功能需求

1. **四档筛选**：菜单 21 打开任务列表时，默认只显示正在运行的任务；同一消息内给四个筛选按钮——正在运行 / 失败 / 成功 / 全部任务。
2. **内联键盘**：筛选按钮用内联键盘（InlineKeyboard），放在列表顶部（取消按钮上方）；当前选中的档位按钮前缀 `✅`，其余不带标记，一眼能看出当前在看哪一档。
3. **切换**：点筛选按钮后原地编辑同一条消息（不要新发一条消息刷屏），只换列表内容与按钮选中态；切换后取消按钮、刷新、回主菜单均正常。
4. **默认视图**：从菜单进、点刷新，都默认回到「正在运行」档；但点筛选按钮后，刷新按钮应按当前档位重新渲染（不要把用户切好的档位重置回默认）。
5. **取消按钮不变**：只给运行中（`pending`/`running`）的任务挂取消按钮（现有行为）；失败/成功/已取消的任务不挂取消按钮；「全部任务」档里运行中的任务仍可取消。
6. **空状态分档**：某档没有任务时显示该档对应的文案（见 4.3），不要全档共用一句。
7. **标题分档**：消息首行标题按当前档位变化（见 4.3），不要四档共用「📋 运行中的任务」。
8. **取消流程不变**：`t:cancel:<id>` 的取消逻辑、成功/失败提示文案均不动；取消只对 `pending`/`running` 的任务有效（现有 `TASKS.cancel()` 语义）。

### 4.3 机器人文案（需新增 i18n 键，中英双语，写进 `tgbot/i18n.py` 的 `tasks.*` 区）

| 键（建议） | 中文 | 英文 |
|---|---|---|
| `tasks.filter_running` | ▶️ 正在运行 | ▶️ Running |
| `tasks.filter_failed` | ❌ 失败 | ❌ Failed |
| `tasks.filter_success` | ✅ 成功 | ✅ Succeeded |
| `tasks.filter_all` | 📋 全部任务 | 📋 All Tasks |
| `tasks.title_failed` | 📋 失败的任务 | 📋 Failed Tasks |
| `tasks.title_success` | 📋 成功的任务 | 📋 Successful Tasks |
| `tasks.title_all` | 📋 全部任务 | 📋 All Tasks |
| `tasks.none_failed` | 当前没有失败的任务。 | No failed tasks right now. |
| `tasks.none_success` | 当前没有成功的任务。 | No successful tasks right now. |
| `tasks.none_all` | 暂无任务。 | No tasks yet. |

现有键保留复用：`tasks.title`（📋 运行中的任务）与 `tasks.none`（当前没有运行中的任务。）继续作为「正在运行」档的标题与空文案。

### 4.4 实现提示（机器人）

- **不要直接用 `TASKS.running()` 取「正在运行」档**：它只返回 `status == "running"`，不含 `pending`，与网页的运行中口径不一致。实现时从 `TASKS.list_all()` 取全量，再按 2.2 的分桶规则过滤；或在 `tgbot/services.py` 另加一个纯函数做分桶（如 `filter_tasks(tasks, task_filter)`），供 `handle_tasks` 与新回调共用。
- **新回调命名空间**：筛选按钮建议用 `t:filter:<running|failed|success|all>`，在 `tgbot/bot.py` 另注册一个 `CallbackQueryHandler`（pattern `^t:filter:`），处理函数放在 `tgbot/handlers_extra.py`（如 `task_filter_callback`），解析档位后复用 `handle_tasks` 的渲染逻辑（给 `handle_tasks` 加一个可选的档位参数，默认 `running`）。注意不要与已有的 `^t:cancel:` 处理器冲突（两者前缀不同，无重叠）。
- **原地编辑**：筛选切换用 `menu_tracker.safe_edit`（或现有 `_reply` 的编辑路径）改同一条消息，不要新发消息；切换后 `query.answer()` 不可少（现有 `oracle_menu_callback` 的做法）。
- **菜单入口文案**：入口仍是菜单 21 与主菜单快捷按钮；建议把两处文案由「查看运行中的任务」/「📋 运行中的任务」改为「任务管理」/「📋 任务管理」（与网页标题「任务管理」一致），因为入口打开的不再只是运行中列表。改文案时同步改 `tgbot/i18n.py` 的 `menu.tasks` 与 `menu.main_tasks`（中英双语）。
- **取消按钮的 label**：沿用现有逻辑（`task.get("label")`，无 label 退回短 ID），不动。

## 5. 双端一致性要求

| 检查项 | 网页 | 机器人 | 一致点 |
|---|---|---|---|
| 默认档位 | 正在运行 | 正在运行 | 相同 |
| 四档划分 | 正在运行 / 失败 / 成功 / 全部任务 | 正在运行 / 失败 / 成功 / 全部任务 | 相同，分桶规则见 2.2 |
| 运行中口径 | `pending` + `running` | `pending` + `running` | 相同（注意机器人 `TASKS.running()` 现状不含 `pending`，实现时按 4.4 纠正） |
| 选中态 | 按钮高亮 | 按钮前缀 `✅` | 均清晰可见 |
| 已取消任务 | 只在「全部任务」出现 | 只在「全部任务」出现 | 相同 |
| 刷新行为 | 刷新按钮重拉数据，保持当前档位 | 刷新按钮按当前档位重渲染 | 相同 |
| 日志/详情 | 点行展开完整日志，不受筛选影响 | ——（机器人无日志展开，取消流程不受筛选影响） | 各端既有行为不变 |

## 6. 不做（非目标）

- 不改 `tasks.json` 的数据、不删历史、不做历史清理/归档、不改保留策略。
- 不改任务状态机、不改 `status` 写入点、不改 `pending / running / done / failed / cancelled` 五种状态值。
- 不改抢机/创建/取消/删除的业务逻辑；不改「抢机计划」区。
- 不改实例创建逻辑（新建 ARM 默认 1c6g 的规则与本次无关）。
- 不改 `/api/tasks` 的返回结构；如实现方案确需服务端筛选参数，须另行评审，不擅自加。
- 不升版本号（VERSION / README / CHANGELOG / `MBOT_PINNED_TAG` 由发版时统一处理）。
- 不推 GitHub、不部署（实现完成后走正常测试与部署流程，另行安排）。

## 7. 验收标准

实现方自测通过以下全部项，方可交测试/部署：

1. **默认视图**：网页打开任务管理页只显示正在运行的任务（`pending` + `running`），历史失败/成功/已取消不出现；机器人菜单 21 同样默认只显示正在运行的任务。
2. **四档切换**：网页四个按钮逐个点，列表内容与各档定义一致（失败档只有 `failed`、成功档只有 `done`、全部档含 `cancelled` 与全部记录）；机器人四个内联按钮逐个点，同一条消息内切换、内容与网页一致。
3. **选中态可见**：网页当前按钮高亮、机器人当前按钮带 `✅`；切到任一档后一眼能看出当前档位。
4. **空状态分档**：每档造空（或用无对应任务的账号）时显示该档专属空文案，不串档。
5. **自动刷新**：网页有运行中任务时每 5 秒自动刷新进度；切到「失败」档期间轮询不停（后台有运行中任务时），切回「正在运行」能看到最新进度；无运行中任务时轮询停止（既有行为）。
6. **日志展开**：网页在任一档位点任务行都能展开完整日志，筛选不影响展开与日志内容；取消/删除按钮行为与改动前一致。
7. **机器人取消**：「全部任务」档里运行中的任务点取消能正常取消；已结束任务无取消按钮；取消后列表刷新、提示文案不变。
8. **语言**：网页与机器人各切一次英文，按钮、标题、空文案均为英文；切回中文后档位不变。
9. **回归**：既有相关测试全过（见 8.3），无新增失败。

## 8. 实现方参考：关键文件与测试

### 8.1 要改的文件清单（建议范围，实现方可按需微调，但不要扩大到无关文件）

| 文件 | 改动内容 |
|---|---|
| `web/templates/tasks.html` | 任务表格上方加筛选按钮组（四个按钮，默认「正在运行」选中态）；空状态标题改为按档位动态填 |
| `web/static/js/tasks.js` | 加当前档位变量与分桶过滤；渲染只显示当前档；按钮点击切换；空文案按档位取；轮询继续按全量列表判运行中 |
| `web/static/js/i18n.js` | `tasks.*` 区新增 3.3 的键（中英双语）；`tasks.intro` 补筛选说明 |
| `tgbot/services.py` | 加分桶函数（如 `filter_tasks(tasks, task_filter)`）；`fmt_task_list` 加档位参数（标题/空文案按档位取，默认 `running` 保持旧行为） |
| `tgbot/keyboards.py` | `task_list_keyboard` 加档位参数：顶部加四个筛选按钮（当前档 `✅`）；刷新按钮回调改为按当前档位重渲染；入口文案建议改「任务管理」（见 4.4） |
| `tgbot/handlers_extra.py` | `handle_tasks` 加可选档位参数（默认 `running`），取 `list_all()` 后分桶；新增筛选回调（如 `task_filter_callback`，解析 `t:filter:<档位>`） |
| `tgbot/bot.py` | 注册筛选回调处理器（pattern `^t:filter:`） |
| `tgbot/i18n.py` | `tasks.*` 区新增 4.3 的键（中英双语）；`menu.tasks` / `menu.main_tasks` 文案改为「任务管理」（中英双语） |

### 8.2 不改的文件（实现方不要碰）

- `tgbot/task_store.py`（状态值、共享文件、终态集合均不动）
- `web/tasks.py`（`TaskRegistry.list/get/cancel/delete` 不动）
- `web/routes/create.py`（`/api/tasks` 四个接口不动）
- `web/routes/pages.py`（`/tasks` 路由不动）
- `web/templates/tasks.html` 的「抢机计划」区、`web/static/js/tasks.js` 的计划相关逻辑
- 实例创建逻辑、版本文件（VERSION / README / CHANGELOG / `MBOT_PINNED_TAG`）

### 8.3 相关测试（实现后须跑，全部通过、0 新增失败）

| 测试 | 覆盖点 |
|---|---|
| `tests/test_task_store.py` | 共享任务存储（bot 与网页共用 `tasks.json`） |
| `tests/test_tgbot_handlers_extra.py`（`test_tasks_list_and_cancel`、`test_tasks_empty`、`test_tasks_only_running_shown`） | 机器人任务列表与取消；**注意**：`test_tasks_only_running_shown` 断言菜单 21 默认只列运行中——新实现默认档仍是 `running`，该用例必须继续通过 |
| `tests/test_v1220_cpu_tasks.py:275` | `fmt_task_list([])` 默认返回「当前没有运行中的任务。」——`fmt_task_list` 加档位参数时默认值须保持该行为 |
| `tests/test_web_api.py`（任务取消/删除用例） | `/api/tasks` 取消与删除接口行为不变 |
| 新增测试（实现方补） | 分桶规则四档（`pending`+`running`→运行中、`failed`→失败、`done`→成功、`cancelled` 只进全部、未知状态只进全部、非法档位回落默认运行中）；机器人键盘四个筛选按钮与 `✅` 选中态、刷新回调带当前档位；`handle_tasks` 带档位参数时标题/空文案分档；网页模板含筛选按钮组且默认选中「正在运行」（静态检查）、`i18n.js` 与 `tgbot/i18n.py` 新键中英齐全 |

### 8.4 脱敏与部署（实现方注意，不在本需求内执行）

- 本需求不新增任何真实凭据、OCID、IP、租户信息；文案示例里出现的实例名/IP 一律用占位符（如 `203.0.113.x`、`DEMO-*`）。
- 实现完成后跑全量测试与脱敏扫描（`bash scripts/check_desensitize.sh .`，基线 1222 处、0 新增），再走正常部署流程（rsync 排除清单与部署前检查按既定流程），均另行安排。

---

*文档位置：`docs/task-filter-requirements.md`（staging 树）。用户原话：「这么历史开机记录，你做个要求，整理一下，默认只显示正在运行的，失败的做一个按钮，成功的做一个按钮，再做一个全部任务。双端同做」。*
