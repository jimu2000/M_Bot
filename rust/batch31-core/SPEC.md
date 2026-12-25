# batch31 SPEC — oci/iam_profile_binding + objectstorage 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联对话规格（公开版 VERSION 3.42），夹具全合成 profile 名。
统一标准：schema_version=1 信封、五错误码（bad_json/bad_schema_version/unknown_op/bad_input/internal）、失败非零退出、失败回退 Python；纯逻辑无网络/文件/环境/时间；依赖仅 serde_json。

## ops
- `parse_allowlist {value}` → list 或 None（非字符串/空 → None）
- `bound_profile {default, allowlist}` → profile 名（allowlist 非空时 default 在内取 default 否则首个；空取 default 或空串）
- `profile_allowed {profile, configured, allowlist}` → bool（profile 假 → 真；allowlist 非 None 判在内；configured 非 None 判在内；否则真）
- `resolve_profile {requested, default, configured, allowlist}` → [profile|None, 错误文案|None]
- `extract_data {result}` → data 值或原样
- `validate_bucket_name {name}` → [bool, name|错误文案]
- `simplify_bucket {item}` / `simplify_object {item}` → 字段子集 dict（缺失 None）
- `namespace_decision {namespace, fetched}` → [bool, namespace|错误文案]
- `upload_validate {bucket, object_name, file_exists, file_path}` → [bool, "ok"|错误文案]

## 重建歧义（待老大核原文）
1. validate_bucket_name 文案中 repr 近似：字符串按 Python repr（单引号、含单引号无双引号时切双引号、转义 \\ \n \r \t 与控制字符 \xNN），None/数字/布尔按 Python 字面量；list/dict 近似 Python repr。
2. upload_validate 通过标记假设 [true, "ok"]；bucket 校验失败原样返回 validate 的二元组。
3. resolve_profile 返回二元组；requested 全空白 strip 空走 allowed 空真返回 ["", None]（规格明示）；requested 非字符串真值时 Rust 按 str() strip 近似（Python 原文会抛错）。
4. bound/allowed 的 allowlist/configured 假设 list 或 None；非 list 时 Rust 按空/不含处理（Python 字符串会走子串判定，未覆盖）。
5. simplify 非 dict item 按空 dict（全 None）；namespace 真值原样返回（非字符串亦然）。
6. bucket 名长度按字节（正则 ASCII 限定，1-63）；尾点/尾连字符不额外拒绝（规格正则原样）。
