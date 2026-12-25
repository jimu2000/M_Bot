# SPEC — rescue 文案格式化（batch8）

来源：公开版 VERSION 3.42 规格（老大转述精确逻辑），重建 Python 规格
`batch8_pure_spec.py`，差分以重建规格为准，歧义待老大对原文核。
夹具全合成假数据，控制台连接串假值。

## Ops（6）
`format_preflight_text`、`format_orphan_list_text`、`format_diskless_plan_text`、
`format_netboot_text`、`format_console_text`、`format_sftp_rescue_text`。
信封 `{schema_version:1, op, input}` → `{schema_version:1, ok:true, result}`；
失败 `ok:false` + error.code（bad_json/bad_schema_version/unknown_op/
bad_input/internal），非零退出，Python 回退。stdin/stdout only，
无网络/文件/环境/系统时间。

## 重建歧义（待核）
1. 字段位置假设：preflight 的 can_do/blockers/warnings 在 result、其余在
   result.facts；diskless 备份列表字段 `plan.backups`；netboot 字段
   prerequisites/console_steps/efi_commands/menu_steps/dd_steps；
   sftp 文件列表 `result.files`、跳过 `result.transfer.skipped`、
   警告 `result.firewall.warnings`。
2. 行拼接：lines 以 `\n` 连接，空串为空行；blockers/warnings 均空时
   首行后连两个空行（照规格逐段拼）。
3. sftp skipped 行前不加空行；firewall warnings 前加空行与「防火墙提醒：」标题行（老大核原文补）。
4. 数字 str() 近似：整数原样、47.0 显示 `47.0`、布尔 True/False；
   None 在拼接位显示空串（size-in-gbs 缺失等）。
5. 非 dict 入参按空 dict、非 list 按空 list。
