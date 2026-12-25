# batch29 SPEC — oci/console + console_rescue 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 聊天规格（公开版 VERSION 3.42），文案逐字。
统一标准：schema_version=1 信封、五错误码
（bad_json/bad_schema_version/unknown_op/bad_input/internal）、失败非零退出、
失败回退 Python；纯逻辑无网络/文件/环境/系统时间（exists/home 走输入）。

## Ops（8）
- `validate_rsa_key {text}` → `[bool, strip 文本|文案]`
- `resolve_key_path {explicit, env_value, home, exists}` → `[bool, path|文案]`
- `simplify_console_create {created, detail}` → 五字段 dict，缺失 None；
  detail 非 None 值覆盖 created
- `simplify_console_list {items}` → 五字段 dict 列表
- `rescue_step_defs {}` → 八步 `[{id, requires_confirm, manual}]`
- `rescue_step_title {step, lang}` → zh/en 标题，未知 step 原样，未知 lang 按 zh
- `marker_match {kind, text}` → bool，子串精确大小写
- `rescue_timeouts {}` → 六项超时 dict

## 重建歧义（待老大核原文）
1. validate_rsa_key 非字符串先 str() 近似（None 按空串报「SSH 公钥为空」）；
   只判首 token 类型，不验 base64 体。
2. resolve_key_path 返回 `[bool, path|文案]` 二元组；explicit/env/home
   非字符串 str() 近似；exists 真值判定。
3. simplify created/detail 非 dict 按空；detail 值为空串/0/False 仍覆盖
   （只跳过 None）；list 非 list 按空、非 dict 项全 None。
4. rescue_timeouts 键名假设 intercept/efi_shell/network/netboot/manual/
   reboot_wait。
5. marker_match 未知 kind 返回假；text 非字符串 str() 近似、None 按空串。
6. step_title step 非字符串原样返回。
