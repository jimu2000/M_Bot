# batch16 config 纯逻辑规格（VERSION 3.42）
来源：老大 2026-12-25 规格文案（公开版行为），region_label 同 batch13。
信封 schema_version=1，错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，失败非零退出回退 Python。夹具全假 OCID。

## ops
- resolve_compartment {profile,file_profiles,env_value} → env 真且非占位 ocid1.tenancy.oc1..xxxxxxxx 用 env，否则 file tenancy 或空串
- parse_env_compartments {lines} → dict，MBOT_COMPARTMENT_ 前缀、首个等号分 name/value，value strip 后 strip 双/单引号字符，后者覆盖
- effective_default_profile {profiles} → 空空串 / DEFAULT / ap-singapore-1 名字排序第一 / 全部排序第一
- quote_env_value {value} → shlex 式单引号引用，安全字符集 [A-Za-z0-9_@%+=:,./-]
- profile_needs_suffix {name,profiles} → 同 region 第一个不是自己为真
- profile_display_name / _list {name,profiles,region_count} → region_label + 可选 ·name + 区数后缀（N 个区）/ 、N 个区
- pick_subnet {subnets} → AVAILABLE 中 public 优先，单可用返回，多可用 None
- is_allowed {user_id,allowed} → allowed 空假否则成员判断
- get_profile_config {profile,profiles,default_profile} → 配置 dict 或错误文案字符串

## 重建歧义（待老大核）
1. get_profile_config 返回形态：本批直接返回配置 dict，失败返回错误文案字符串（原文可能抛错/返回元组）。
2. parse name 不 strip（等号前空格保留在 name 里）；value strip 引号为字符集 strip；非字符串行 str() 近似；lines 非 list 按空。
3. profiles/file_profiles 非 dict 按空；cfg 非 dict region/tenancy 按缺失；profile/name 非字符串查不到。
4. needs_suffix：name 缺失时 region 按 None，与 region 缺失的 profile 互相匹配；display region 缺失 label 显示 None 近似。
5. region_count 非数字不加后缀；浮点按 Python str() 近似（2.0 显示 2.0）。
6. quote value 先 str()：None→None、True→True、数字原样；list/dict str() 为 JSON 近似。
7. is_allowed：allowed 假设 list；dict 按键、str 按子串成员判断近似；user_id 类型严格相等（"111"≠111）。
8. pick_subnet display-name 非字符串 str() 后小写含 public 判断；返回整个 subnet dict。
