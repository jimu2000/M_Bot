# batch22 SPEC — oci/images 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联规格（公开版 VERSION 3.42）。
统一信封 schema_version=1，错误码 bad_json / bad_schema_version /
unknown_op / bad_input / internal，失败非零退出、回退 Python。
依赖仅 serde_json 1.0.157 preserve_order + std。夹具全假镜像 OCID。

## op
- `ocid_region {image_id}` → 区域小写或 null
- `image_field {item, names}` → 首个非 null 值或 null
- `arch_from_name {name}` → aarch64 / x86_64 / null（aarch64 优先）
- `select_region_image {images, region, arch, os_name, os_version}`
  → [bool, id 或错误文案]
- `resolve_fallback {lookup_ok, lookup_value, lookup_error, region,
  fallback_id}` → [bool, id 或错误文案]

## 重建歧义（待老大核原文）
1. select/resolve 返回 `[bool, value]` 二元组（本批约定）。
2. ocid_region 不 strip：带首尾空格的 OCID 首段不符返回 null；
   第四段原样小写，含空格也照收。
3. image_field item 非 dict（含真值字符串）按空 dict 返回 null；
   names 非 list 按空。假值但非 null（0、空串）算命中返回。
4. select 候选 id 字段假设 `id`；created 取 time-created 后
   time_created，假值按空串、非字符串 str() 近似；created 字典序
   稳定排序取最后（同值取后出现者）。
5. select region 非字符串真值 str() 后 strip 小写；错误文案里
   region 用 strip 小写后文本，arch 错误 repr 近似（字符串单引号）。
6. resolve region 比较用 str(region).lower() 不 strip，错误文案
   region 原样；fallback 非字符串按空、strip 后判定，
   xxxxxxxx 子串判定在 strip 后文本上。
7. arch 推断 None 且目标 x86_64 按 x86_64，目标 aarch64 不默认。
