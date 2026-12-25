# SPEC — batch33 oci/boot_swap 纯逻辑

规格来源：老大 2026-12-25 互联对话两条规格，VERSION 3.42，合成盘。
统一标准：schema_version=1 信封，op 分工，错误码
bad_json / bad_schema_version / unknown_op / bad_input / internal，
失败非零退出、回退 Python。纯逻辑：无网络/文件/环境/系统时间，
时间与状态均为输入。

## op 清单（8）

| op | 输入 | 输出 |
|---|---|---|
| pick_attachment | instance_id, attachments | attachment 原样或 null |
| check_space | used, needed | [remaining>=needed, remaining]，remaining=200-used |
| wait_state_decision | state, targets, elapsed, timeout | ["done",state] / ["wait",state] / [false, 超时文案] |
| wait_attachment_decision | attachment, boot_id, elapsed, timeout | ["done",attachment] / ["wait",attachment] / [false, 超时文案] |
| replace_failed_message | exc, attached_id, old_id, new_id, state, was_running, cleanup_ok | [false, 文案, rolled] |
| precheck_restore | backup, backup_id, detail, instance_id, attachment, used_gb | [false, 文案] / [true, {was_running,ad,name,old_volume_id,size_gb,volume_name}] |
| state_timeout_message | was_running | [false, 文案] |
| swap_constants | {} | {detach:300,attach:300,replace:900,state:600,poll:10,suffix:"-restored-boot-volume"} |

## 规则要点

- pick_attachment：instance-id 相等中先 ATTACHED 后 ATTACHING 首个，无 null。
- wait_state：targets 字符串按单元素、列表原样；state 在内 done（先于超时）；
  elapsed>=timeout 假「等待实例进入 排序targets 超时（timeout 秒），当前状态：state」；
  否则 wait。
- wait_attachment：attachment 非空且 boot-volume-id 相等且 ATTACHED done；
  elapsed>=timeout 假「等待实例挂上启动盘 …boot_id末4 超时（timeout 秒）」
  （末4与超时之间有空格，与原文一致）；否则 wait。
- replace_failed：attached==new 新盘已挂上文案 rolled 假；否则 cleanup 假
  附删除失败 note；prior=was_running?RUNNING:STOPPED；attached==old 且
  state==prior 自动回滚文案 rolled 真；否则回滚不明文案（state 或未知）rolled 假。
- precheck 顺序：backup 非 AVAILABLE → detail 非 RUNNING/STOPPED →
  attachment null → remaining<size 额度不足；通过返回 was_running/ad/name/
  old_volume_id/size_gb/volume_name（name 为 detail display-name 或
  instance_id 末4，volume_name=name+-restored-boot-volume）。
- state_timeout：target=was_running?RUNNING:STOPPED，
  「新启动盘已挂上，但实例 600 秒未回到target 状态，请在控制台检查。」

## 重建歧义（待老大核原文）

- wait/replace/precheck/state_timeout 返回形态为假设：done/wait 标记二元组、
  失败 [false,文案]、replace 三元组 [false,文案,rolled]、
  precheck 通过 [true,dict] 且字段名 was_running/ad/name/old_volume_id/
  size_gb/volume_name 假设。
- swap_constants 键名 detach/attach/replace/state/poll/suffix 假设。
- precheck ad 取 detail.availability-domain、假值回落 backup 的同名字段假设。
- replace attached==new 分支不附 cleanup note 假设。
- wait_state 排序 targets 按字符串排序、Python list repr 近似；
  state 为 null 时文案写 None（无「未知」回落）。
- 数值边界：used/needed/elapsed/timeout/size 非数字按 0、bool 按 1/0；
  整数输入保持整数输出与文案，浮点保持浮点（如 49.5）。
- attachments 非 list 按空；backup/detail 非 dict 按空 dict；
  name/display-name 假设字符串（非字符串按 str() 近似）。
