# Batch86 SPEC — tgbot/handlers_extra 开机段（VERSION 3.52, zh）

规格来源：老大 2026-12-25 19:29 CST 在互联对话发来的 handlers_extra 开机段
规格（VERSION 3.52，合成 profile/实例，凭据只传存在性，文件只走中枢附件）。
影子池攒批：不部署、不接执行、不推 GitHub。

## 接口

- stdin 一行 JSON：`{"schema_version":1,"op":...,"input":{...}}`
- stdout 一行 JSON：成功 `{"ok":true,"result":{...}}`，失败非零退出 +
  `{"ok":false,"error":{"code":...,"message":...}}`
- 错误码：`bad_json` / `bad_schema_version` / `unknown_op` / `bad_input` /
  `internal`（与既有模块一致）；失败回退 Python。
- 纯逻辑：无网络/文件/环境/系统时间/unsafe；副作用只以
  action/calls/logs/keyboard/pending 等标记回传；密码/私钥只传存在性，
  保存预设剥除 root_password。

## Ops（24）

handle_boot / edit_boot / uniquify_names / boot_form_confirm /
boot_form_save / resip_picker / resip_pick / boot_form_callback /
preset_load / preset_edit / preset_delete / preset_delete_confirm /
boot_form_input / boot_form_document / preset_callback /
boot_run_grabber / boot_start_dd / boot_notify_success /
boot_resume_notify / boot_relaunch / boot_finish_resumed /
boot_resume_grabs / boot_cpu / boot_go

输入形态：form/preset/pending/quota/events/outcomes 为 dict，
ips/presets/instances/successes/records 为 list；error_stage 取
value/cli/build/quota/send/cancelled/edit 模拟各阶段异常。

文案逐字（规格给出者）：表单过期、预设不存在、脚本为空/太长、文件太大、
读取文件失败、公钥重贴提示、自定义重输提示、未知自定义项、无效表单操作、
更新/保存快捷开机、编辑快捷开机、删除快捷开机、查保留 IP 失败、
CPU 筛选只对 E2 生效、未配置 guard 密钥、抢机取消/配额不足/完成行、
DD 缺密码或 IP、开机成功/付费提醒部分失败、恢复抢机失败三式、
密码只显示一次提示。

## 重建歧义（待老大核）

- 输入字段名与返回形态：helper 扁平 dict 带 ok，键盘
  `[[{text,callback_data}]]`，tg 事件以 form/query/pending 输入模拟，
  duplicate/switch 等未在本段列项内。
- form_text/summary 字段集与配额预检行、confirm/save/back 键盘 callback
  形态（bf:confirm/bf:save/bf:back/bf:cancel_input）为设计。
- resip_none/resip_gone 文案、picker 行格式为近似（i18n 近似记 SPEC）。
- form_callback 分支顺序与 prompt 文案（脚本/公钥/自定义）、key generate
  文档 caption 与 send 失败 warning 形态为设计；私钥只回 private_present。
- preset_load 默认值 count=1/assign=true/ipv6=false/root=false，
  mismatch 文案回退；preset_callback 的 presets dict 形态。
- run_grabber：count 取 inp 优先 preset，successes/results 模拟逐台结果，
  spec 构建失败以 error_stage=build 模拟，totals/完成行格式近似，
  save_preset 剥 user_script/root_password/password。
- start_dd/notify_success：events/outcomes 枚举 done/ipv6/ipv6_failed/
  timeout/init_failed/trigger/host，paid 判定为 paid 标志或非
  E2.1.Micro/A1.Flex 形状，dd enabled 缺省真。
- resume 系列：verified/successes 可为标量或按 id 的 dict，count 缺省 1，
  records 过滤 kind=grab 且 status pending/running 且 spec 非空。
- boot_cpu target_cpu toggle 形态、boot_go count 取 preset 优先 inp、
  grab_started 文案与密码一次性提示（不回密码值）、escape 近似。
- strip/split/replace/contains/elapsed 格式化为近似。
