# batch12 keyboards + task list (VERSION 3.42, zh) — shadow pool

规格来源：老大聊天规格（公开版 VERSION 3.42）+ 空任务文案无 📋 前缀更正。
纯逻辑：stdin/stdout JSON，schema_version=1 信封，错误码
bad_json/bad_schema_version/unknown_op/bad_input/internal，失败非零退出，
失败回退 Python。无网络/文件/环境/系统时间。夹具全合成。

## ops
- `main_menu_keyboard {}` → 行列表，按钮 {text, callback_data|url}
- `instance_actions_keyboard {idx, state}` → 行列表
- `batch_select_keyboard {instances, selected}` → 行列表
- `batch_action_keyboard {}` → 行列表
- `confirm_keyboard {action, idx, confirm_text, target_id}` → 行列表
- `fmt_task_list {tasks, filter}` → 文案字符串（空文案无 📋，标题有 📋）

## 重建歧义（待老大核原文）
1. instance_actions state 精确比较 RUNNING/STOPPED，不转大写（老大已核
   原文）：小写 running/stopped 不出停止/启动行、也不出备份行，按其他
   状态；假值按其他状态。
2. batch_select selected 假设为下标整数列表；name 取 display-name 假值时
   id 末 4 字（id 缺失为空串）；state 假值显 ?；非 dict 实例按空。
3. confirm 尾码同 batch4：去非 ASCII 字母数字取末 8；confirm_text 假值
   用「✅ 确认执行」。
4. fmt_task_list label/id 字段假设；label 假值显「任务 {id}」，id 缺失显
   None 近似；filter 非四值归 running（同 batch6）；非 dict 任务按空；
   tasks 非 list 按空。
5. 非字符串标量 py_str 近似（True/False/None、浮点 .0）。
