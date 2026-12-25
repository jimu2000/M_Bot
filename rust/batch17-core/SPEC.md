# batch17 gfw 纯逻辑规格（VERSION 3.42）

来源：老大 2026-12-25 聊天规格（gfw 纯逻辑）。Python 规格
`batch17_pure_spec.py` 为重建镜像，Rust `rust/src/main.rs` 逐 op 对齐。
信封 schema_version=1，错误码 bad_json/bad_schema_version/unknown_op/
bad_input/internal，失败非零退出、回退 Python。夹具全假 Key。

## ops
- `normalize_gfw_config {data}` → {api_key, enabled, last_check}
- `is_gfw_configured {cfg}` → bool
- `mask_api_key {key}` → 脱敏字符串
- `set_instance_enabled {cfg, instance_id, enabled, profile, region, name,
  ip, default_profile, default_region}` → cfg 纯变换
- `record_check {cfg, instance_id, record, at}` → cfg 纯变换
- `evaluate_results {results}` → {verdict, reachable, reported, message}
- `verdict_to_blocked {verdict}` → true/false/null

## 重建歧义（待老大核原文）
1. mask 长 Key 省略号取单字符 `…`（首 4 + … + 末 4），长度按字符数。
2. normalize 真值非 dict 的 enabled/last_check 原样保留；set/record
   变换时非 dict 按空 dict 重置，cfg 先 normalize 再变换（多余字段丢弃）。
3. set_enabled 写入字段名 profile/region/name/ip；instance_id 按字符串键。
4. record_check 时间字段名 `at`，覆盖 record 内同名字段。
5. evaluate 返回字段名 verdict/reachable/reported/message；entry 非 dict、
   result 非 list 或空跳过；rtt 为 0 算可达（非 None）。
6. verdict_to_blocked 同时接受字符串与含 verdict 字段的 dict。
7. is_configured/mask 的 api_key/key 非字符串先 str() 近似，假值按空串。
