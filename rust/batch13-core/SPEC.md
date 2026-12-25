# batch13 keyboards group 2 (VERSION 3.42, zh) — shadow pool

规格来源：老大聊天规格（公开版 VERSION 3.42）。
纯逻辑：stdin/stdout JSON，schema_version=1 信封，错误码
bad_json/bad_schema_version/unknown_op/bad_input/internal，失败非零退出，
失败回退 Python。无网络/文件/环境/系统时间。夹具全合成。

## ops
- `get_region_label {code}` → 文案字符串（未知原样）
- `task_list_keyboard {tasks, filter}` → 行列表，按钮 {text, callback_data}
- `profile_keyboard {profiles, current, labels}` → 行列表
- `profile_regions_keyboard {profile, regions, current}` → 行列表
- `quota_accounts_keyboard {labels}` → 行列表
- `quota_regions_keyboard {profile, regions}` → 行列表
- `domain_zones_keyboard {zones}` → 行列表
- `cf_config_keyboard {}` / `cf_add_mode_keyboard {}` /
  `cf_manage_keyboard {}` / `cf_delete_confirm_keyboard {}` /
  `cf_cancel_keyboard {}` / `back_to_oracle_keyboard {}` → 静态行列表
- `cf_extract_hosts_keyboard {hosts}` → 行列表

## 重建歧义（待老大核原文）
1. labels 假设为 dict（profile 名 → 显示名），按插入顺序；profile 文案
   labels 显示名假值时回退 profile 名；quota_accounts 显示名原样
   （假值不回退）。
2. task_list 先按 batch6 过滤再出取消行（running/pending）；label/id
   字段假设，label 假值显 id，id 缺失显 None 近似；filter 非四值归
   running，刷新 callback 用归一化 filter。
3. regions code 取 region-name 或 region-key 或 ?；current 前缀在
   region_label 文案前、（Home）后缀在后；quota_regions 无 current
   前缀但保留（Home）后缀。
4. domain_zones 字段 name/id/status 假设；name 假值取 id、再假值显 ?；
   status 非 active 加后缀，status 假值显「（）」；id 缺失 callback
   显 None 近似。
5. cf_extract_hosts name 取 display-name，假值取 str(id or ?) 末 6 字；
   ip 取 public-ip 假值为空串，文案恒带全角括号。
6. get_region_label 未知 code 原样返回（含空/None）；非 dict/list
   输入按空；非字符串标量 py_str 近似（True/False/None、浮点 .0）。
