# batch26 SPEC — oci/a1_audit 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联对话两条规格（汇总/平分 + 降配方案/汇报），
Python 规格 `batch26_pure_spec.py` 为重建镜像，Rust 与之差分一致。
统一标准：schema_version=1 信封、五错误码（bad_json / bad_schema_version /
unknown_op / bad_input / internal）、失败非零退出、失败回退 Python；
纯逻辑无网络/文件/环境/系统时间。影子池攒批，未部署、未接执行。

## ops（7）
- `fmt_num {n}` → 字符串
- `audit_account {usage}` → 账号审计 dict
- `audit_summary {accounts}` → 汇总 dict
- `normalize_instances {instances}` → 归一化列表
- `even_split {values, target, floors, ceilings}` → 整数列表
- `downscale_plan {instances, target_ocpu, target_mem}` → 方案 dict
- `format_downscale_report {result}` → 文案字符串

## 重建歧义（待老大核原文）
1. audit_account 含 `ok: true`（汇总需 ok 字段假设）；instances 项字段
   id/name(display_name)/ocpus/memoryInGBs(memory_gb)/state=RUNNING。
2. audit_summary 字段名假设：total/audited/failed/over/total_over_ocpu/
   total_over_mem/total_used_ocpu/total_used_mem/total_instances；
   total_over 只汇总超配账号，total_used/total_instances 只汇总成功账号；
   非 dict 账号条目忽略（不计 total）。
3. normalize 保留原字段并覆盖 name/ocpus/memory_gb，非 dict 条目丢弃；
   ocpus 缺失/None 时才从 shape-config 取并覆盖 memory_gb。
4. even_split 按规格水位循环：ceilings 只用于初值 clamp，share 分配
   不再受 ceiling 约束；remaining 小于 floors 和时 active 全设 floor。
5. downscale_plan 返回字段名假设：feasible/reason/target_ocpu/
   target_memory_gb/instances/used_ocpu/used_memory_gb/after_ocpu/
   after_memory_gb/actions；目标类型非法/小于 1 时计数与用量为 0。
6. 目标内存小于台数、超过 24×台数两条文案按 OCPU 对应文案类推
   （1GB / 24GB 措辞假设）。
7. after 为 new_ocpu/new_mem 之和（actions 的 to 已 min 到 from，
   after 不做 min）；mem 未超目标时 new_mem=max(原值,floor)，
   after 可能大于 used（floor 抬升时），actions 中 to 再 min 回 from。
8. report 首行文案假设「共 N 台，成功 X 台，失败 Y 台，跳过 Z 台。」；
   total/ok 缺失时按三列表长度推导；done/failed/skipped 项取 name/error。
9. 数值近似：ocpus/memory_gb 浮点在 plan 中截断为整数；
   fmt_num 布尔走 str()（True/False）。
