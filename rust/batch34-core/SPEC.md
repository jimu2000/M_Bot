# SPEC — batch34 oci/instance 纯逻辑

规格来源：老大 2026-12-25 互联对话规格，VERSION 3.42，合成实例。
统一标准：schema_version=1 信封，op 分工，错误码
bad_json / bad_schema_version / unknown_op / bad_input / internal，
失败非零退出、回退 Python。纯逻辑：无网络/文件/环境/系统时间。

## op 清单（8）

| op | 输入 | 输出 |
|---|---|---|
| slim_instances | items, include_shape | 逐项 id/display-name/shape/lifecycle-state/time-created，include 真加 shape-config |
| state_of | result | unwrap data 后取 lifecycle-state，无则 null |
| validate_rename | name | [true, strip 值] / [false, 文案] |
| validate_resize | ocpus, memory | [true, shape_config JSON 字符串] / [false, 文案] |
| batch_summary | results | {succeeded:[id], failed:[{id,error}]} |
| find_by_name | items, name | display-name 精确相等首个原样或 null |
| launch_args | ad, compartment, shape, image, subnet, name, keys_file, assign_public, no_retry | compute instance launch 参数列表 |
| action_args | instance_id, action, preserve | action/terminate 参数列表，未知 null |

## 规则要点

- slim：缺失字段 null，多余字段丢弃；include_shape 真值判定。
- state_of：dict 含 data 键先 unwrap 一层，再取 lifecycle-state。
- validate_rename：(name or "") strip；空假「新实例名不能为空」；
  长度>255 假「新实例名不能超过 255 字符」；否则 strip 值。
- validate_resize：ocpus 非整数/bool/<1 假「OCPU 必须是大于 0 的整数」；
  memory 同假「内存必须是大于 0 的整数（GB）」；否则
  `{"ocpus": X, "memoryInGBs": Y}`（json.dumps 默认分隔符）。
- batch_summary：error 假入 succeeded id 列表，真入 failed id/error，原序。
- launch_args：compute instance launch --availability-domain ad
  --compartment-id compartment --shape shape --image-id image
  --subnet-id subnet --display-name name
  --ssh-authorized-keys-file keys_file --assign-public-ip true/false；
  no_retry 真尾加 --no-retry。
- action_args：start→START、stop→STOP、restart→RESET 拼
  compute instance action --instance-id id --action 值；
  terminate 拼 compute instance terminate --instance-id id
  --preserve-boot-volume true/false --force。

## 重建歧义（待老大核原文）

- validate_resize 浮点整数值（如 JSON 2.0）按非整数拒绝假设；
  字符串数字拒绝；shape_config JSON 空格按 json.dumps 默认分隔符假设。
- action_args 未知 action 返回 null 假设；preserve 入参名假设
  （规格只说 terminate preserve）；action 大小写精确匹配。
- launch/action 参数值假设字符串，非字符串按 str() 近似
  （null→"None"、true→"True"）；assign_public/no_retry/preserve
  真值判定。
- validate_rename 非字符串按 str(name or "") 近似（123→"123"、
  0/false/null→空）；长度按 Unicode 字符数。
- slim/find/batch 边界：items/results 非 list 按空；非 dict 项
  字段全 null；find name 为 null 时匹配缺 display-name 的首项；
  batch_summary 字段名 succeeded/failed 假设。
- state_of 只 unwrap 一层 data；data 非 dict 时状态 null。
