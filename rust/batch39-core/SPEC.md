# SPEC — batch39 oci/iam 纯逻辑（VERSION 3.42）

影子池批次：未部署、未接执行、未推 GitHub。合成 OCID/邮箱
（ocid1.*.fake / example.com）。Python 规格 `batch39_pure_spec.py`
为行为基准，Rust 为镜像。

## 信封

stdin 单个 JSON：`{"schema_version":1,"op":<op>,"input":{...}}`。
成功 stdout `{"ok":true,"result":...}` 退出码 0；失败
`{"ok":false,"error":{"code":...}}` 非零退出，错误码
`bad_json` / `bad_schema_version` / `unknown_op` / `bad_input` /
`internal`（本批不产生 internal）。失败由 Python 薄封装回退原实现。
纯逻辑：无网络/文件/环境/系统时间。

## op（12）

- `extract_data(result)`：dict 且含 `data` 返回 data 值，否则原样。
- `extract_list(result)`：dict 时 data 为 list 返回否则空；list 原样；
  其余空。
- `create_user_args(compartment, name, email, description)` →
  `[bool, args|文案]`。`iam user create --compartment-id 值 --name 值`；
  email 真加 `--email 值`；safe = description 非 None 时 str 后 strip
  否则空，空用 `Managed by M_Bot: name` 截 400 字符；safe 长度
  >400 →「用户描述不能超过 400 个字符」（非空 safe 不截断先判长）；
  尾 `--description safe --wait-for-state ACTIVE
  --wait-interval-seconds 2 --max-wait-seconds 60`。
- `group_id(groups, name)`：首个 name 精确相等的 id，无 None。
- `build_config(profile, user, fingerprint, tenancy, region)` →
  `[bool, 文本|文案]`。前四任假 →「生成 OCI 配置缺少必要字段」；
  文本 `[profile]\nuser=\nfingerprint=\nkey_file=/root/oci_api_key.pem\ntenancy=\nregion=`
  （region 假用 ap-singapore-1），末尾换行。
- `normalize_statement(text)`：lower 后连续空白压一格，不 strip。
- `billing_statements(group)` → `[bool, 语句|文案]`。非字符串或
  strip 空 →「group_name 不能为空」；strip lower 为 administrators →
  「账单只读组不能是 Administrators 组」；两条
  `Allow group 组 to read usage-report in tenancy`、
  `Allow group 组 to inspect invoices in tenancy`。
- `user_manager_statements(group)`：同空错；administrators →
  「用户管理组不能是 Administrators 组」；一条
  `Allow group 组 to manage users in tenancy`。
- `check_forbidden(statements, context, extra)` → `[true, "ok"]` 或
  `[false, 文案]`。禁片段序：manage all-resources、manage policies、
  manage groups、manage dynamic-groups、manage compartments、
  manage identity-providers、manage identity providers、
  manage api-keys、manage api keys、manage auth-tokens、
  manage auth tokens、manage customer-secret-keys、
  manage customer secret keys、Administrators，后接 extra。逐
  statement 非字符串跳过，normalize 后逐 fragment lower 子串命中 →
  「context 不允许包含提权语句：fragment 原文」，首个命中即停。
- `filter_old_statements(old, expected)`：逐项非字符串丢；
  normalize strip 后在 expected 精确集合内，或匹配
  `^allow\s+group\s+\S+\s+to\s+(read|inspect)\b`，或
  `^allow\s+group\s+\S+\s+to\s+manage\s+usage-budgets\b`，保留原样。
- `iam_constants()`：max_description 255、admin_group Administrators、
  billing_group MBOT_Billing_Readers、
  user_manager_group MBOT_User_Managers、
  billing_policy MBOT_Billing_Read_Policy、
  user_manager_policy MBOT_User_Manager_Policy。
- `last_admin_decision(groups, members, user)` → `[bool, 文案|null]`
  （fail-closed）。user 非字符串或空 →「user_id 不能为空」；
  Administrators 组找不到或 id 假 →「无法确认目标用户是否为最后一名
  管理员：租户下找不到 Administrators 组，已拒绝删除；请在 OCI
  控制台核查组是否存在后再操作。」；members 非 list →「…Administrators
  组成员返回格式异常，已拒绝删除。」；成员非 dict 或 user-id 假 →
  「…Administrators 组成员信息不全（有成员缺 user-id），已拒绝删除。」；
  真仅 member_ids 长度 1 且含 user（重复同一 user 两条为假），
  其余 `[false, null]`。

## 重建歧义（待老大核）

- 输入字段名假设：compartment/name/email/description、groups/name、
  profile/user/fingerprint/tenancy/region、text、group、
  statements/context/extra、old/expected、members/user。
- 值原样 str 化近似（None→"None"、True→"True"、数字/容器按
  Python str/repr 近似）；create 默认描述截断按 Unicode 字符数。
- normalize 非字符串按 str() 近似；lower/空白语义按 Unicode 近似
  （Python `\s` 与 Rust is_whitespace 差异记此）。
- check_forbidden extra 非 list 按空、extra 非字符串项跳过；
  成功标记 `[true, "ok"]` 假设。
- filter expected 非 list 按空集、expected 非字符串项忽略；
  正则按 normalize 后单空格 token 近似，词边界按 Unicode
  alphanumeric+`_` 近似。
- last_admin user 全空白按真值（不 strip）处理；groups 非 list
  按找不到组；member user-id 非字符串真值仍入列比对。
- constants max_description=255 与 create_user_args 400 上限并存，
  按规格原文两处照抄。
