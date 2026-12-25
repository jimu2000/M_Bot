# SPEC — services 纯逻辑（batch6）

来源：老大规格文本（公开版 VERSION 3.42，zh 文案），重建 Python 规格
`batch6_pure_spec.py` 为差分基准，歧义待老大对原文核。

## 接口
stdin `{"schema_version":1,"op":"...","input":{...}}` →
stdout `{"schema_version":1,"ok":true,"result":...}`；
失败 `{"schema_version":1,"ok":false,"error":{"code":...,"message":...}}`
非零退出。错误码：bad_json / bad_schema_version / unknown_op /
bad_input / internal。失败回退 Python。无网络/文件/环境/系统时间。

## op 与输入
- `fmt_shape_spec {shape, ocpus, memory}` → 文案字符串
- `instance_group_title {state}` → 组标题
- `sort_instances_by_group {instances}` → `[[原下标, 实例], ...]`
- `volume_group_title {state}` → 组标题
- `sort_volumes_by_group {volumes}` → `[[原下标, 卷], ...]`
- `fmt_duration {seconds}` → 时长文案
- `normalize_task_filter {value}` → running/failed/success/all
- `filter_tasks {tasks, filter}` → 过滤后任务列表

## 重建歧义（待老大核）
1. fmt_shape_spec E2.1.Micro 末尾「永久免费」无分隔直接拼接
   （`E2.1.Micro（1 核 / 1GB）永久免费`），空格与否待核。
2. shape 假值按 `?`，真值非字符串走 str() 近似；ocpus/memory
   按 Python f-string 近似（None→`None`、布尔→True/False）。
3. group_title state 假值按空串走「其他」，真值 str() 后大写；
   未知状态一律「❓ 其他」（不回原状态）。
4. sort 状态字段假设 `lifecycle-state`（实例与卷同），缺失/假值
   按空串归「其他」组；非 dict 元素同理；instances/volumes
   非 list 按空列表；返回下标对为 JSON 数组。
5. fmt_duration 条件假设 hours/minutes 真值判断；负数 Python
   divmod 语义（-61 → `-1 小时 58 分钟`）；seconds 字符串走
   int() 解析、浮点向零截断、布尔 True→1，非法回 bad_input。
6. filter_tasks 非 dict 任务不保留（all 时全保留）；status 精确匹配。
