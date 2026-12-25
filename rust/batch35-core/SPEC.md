# SPEC — batch35 oci/rescue 决策纯逻辑

规格来源：老大 2026-12-25 互联对话规格（两条），VERSION 3.42，合成 IP
（203.0.113.x / 2001:db8::）。
统一标准：schema_version=1 信封，op 分工，错误码
bad_json / bad_schema_version / unknown_op / bad_input / internal，
失败非零退出、回退 Python。纯逻辑：无网络/文件/环境/系统时间。

## op 清单（10）

| op | 输入 | 输出 |
|---|---|---|
| parse_tftp_node | raw | 合法 IPv4/IPv6 字面量 strip 值或 null |
| volume_quota | used, needed | {ok, used_gb, remaining_gb, needed_gb} |
| backups_by_source | backups, volume_id | boot-volume-id 精确相等原样列表 |
| delete_safety | backups, volume_id | {is_backup_source, backups, warning} |
| delete_guard | confirm, allow_source, is_source, warning | [true, {deleted, was_backup_source}] / [false, 文案] |
| is_orphan_volume | detail, attached_ids | bool |
| orphan_total_gb | orphans | size-in-gbs 求和 |
| infer_arch | arch, shape | "amd" / "arm" / null |
| efi_commands | arch, shape, tftp_server | EFI Shell 命令列表 |
| diskless_plan | detail, instance_id, has_boot, backups | 无盘救机计划 dict |

## 规则要点

- parse_tftp_node：(raw or "") strip，空 null；IPv4/IPv6 字面量合法
  返回 strip 值，否则 null。IPv6 手写校验不加依赖：`::` 至多一次、
  每组 1-4 位十六进制、无压缩恰 8 组、有压缩总组数 <8、尾部可嵌
  IPv4（计 2 组）；IPv4 四段 0-255 且拒绝前导零。
- volume_quota：remaining = 200 - used，ok 为 remaining >= needed。
- delete_safety：先筛源备份；warning 空或「该启动盘是 N 个备份的
  源盘（names 顿号连 display-name 或 id）。删除后源盘数据永久丢失，
  这些备份本身仍可用于安全恢复或从备份新建实例，但无法再从源盘
  增量备份。」
- delete_guard：confirm 假 →「删除启动盘需要确认：请传
  confirm=true」；is_source 真且 allow 假 →「已拦截：{warning}
  确认要删请显式传 allow_backup_source=true。」；否则 deleted 真、
  was_backup_source 为 is_source。
- is_orphan_volume：id 假或在 attached_ids 中为假；
  source-details.type 精确 "bootVolumeBackup" 才真。
- orphan_total_gb：size-in-gbs 或 0 求和，orphans 假为 0。
- infer_arch：arch strip lower 在 amd/x86_64/x86-64/amd64 → amd；
  arm/arm64/aarch64 → arm；shape strip 含 "A1" → arm；
  以 "VM.Standard.E" 开头 → amd；否则 null。arch 优先于 shape。
- efi_commands：前四 FS0:、ls、ifconfig -s eth0 dhcp、ping 8.8.8.8；
  amd 用 netboot.xyz.efi，arm 用 netboot.xyz-arm64.efi，未知两条
  （amd 后 arm）；每文件 `tftp {server 或 <TFTP节点IP>} {文件名}`，
  再文件名一行。占位符无空格。
- diskless_plan：name 为 display-name 或 instance_id；available 筛
  lifecycle-state 精确 AVAILABLE；has_boot 真 / 无 available /
  可重建三条 message 原文（见 Python 规格），can_rebuild 对应
  假/假/真；返回 instance_id、instance_name、instance_state、
  has_boot_volume、backups（available）、can_rebuild、message、
  cost_note「代价：新实例有新的 OCID 与新的公网 IP（旧 IP 不继承），
  旧实例无法复活，终止旧实例前请确认数据已迁移。」

## 重建歧义（待老大核原文）

- parse_tftp_node IPv6 近似记 SPEC：zone id（%eth0）按 Python
  ipaddress scope_id 接受（% 后非空即可，含 %25 形式原样保留）；
  IPv4 带 zone 拒绝；raw 非字符串按 str(raw or "") 近似
  （123→"123" 判非法、0/false/null→空）。
- volume_quota / orphan_total_gb 数值边界：非数字按 0、bool 按 1/0
  近似（原文算术遇非数字会抛错）；整数保持整数、含浮点返回浮点。
- delete_safety names：display-name 与 id 均假时按空串拼接近似
  （原文 join None 会抛错）；非字符串按 str() 近似。
- delete_guard warning 非字符串按 str() 近似（null→"None"）；
  返回二元组形态假设；was_backup_source 真值归一为 bool。
- backups/orphans/attached_ids 非 list 按空；非 dict 项字段按缺失；
  boot-volume-id / id 精确相等按 JSON 值相等（1 与 true 不等，
  Python 1 == True 差异未覆盖）。
- infer_arch arch/shape 非字符串按 str(v or "") 近似；shape 含 A1
  与 VM.Standard.E 前缀大小写精确。
- efi_commands tftp_server 非字符串真值按 str() 近似。
- diskless_plan detail 非 dict 按空；instance_name 原样回显
  （display-name 或 instance_id 值本身），message 中按 str() 拼；
  instance_state 取 detail lifecycle-state 缺失 null；
  has_boot_volume 真值归一 bool。
