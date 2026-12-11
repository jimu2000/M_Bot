# 低权 OCI 用户最小权限 Policy 模板（M_Bot v2.27.0）

> 本文件是模板，不是可直接粘贴的现成策略：所有组名、策略名、
> 用户名、OCID、邮箱、租户名都用占位符，部署时按实际情况替换。
> 模板里绝不含真实 OCID / IP / 邮箱。
>
> 配套实现：`oci/iam.py` 的 `create_low_privilege_user()`、
> `billing_read_policy_statements()`、`user_manager_policy_statements()`，
> 以及 `oci/iam_auth.detect_profile_capability()`（profile 能力识别）。

## 0. 先说结论：OCI Policy 能做到哪几层、哪几层只能靠 M_Bot 后端

| 保护目标 | OCI Policy 能不能做到 | 靠什么 |
|---|---|---|
| 低权用户能管实例 / 卷 / 网络，不能碰 IAM | 能。只给 `manage instance-family / volume-family / virtual-network-family`，不给 `manage users` | Policy（Bot API 用户组，见 §1） |
| 低权用户能读账单，不能管用户 | 能。只给 `read usage-report` + `inspect invoices`，不给 `manage users` | Policy（账单只读组，见 §2） |
| 低权用户能管普通用户，不能管组 / 策略 | 能一半。只给 `manage users`，不给 `manage groups / manage policies / manage all-resources`，低权用户就改不了组和策略 | Policy（用户管理组，见 §3）+ M_Bot 后端（加组入口只认管理员 profile） |
| 低权用户不能碰高级管理员账号（删 / 改 / 重置密码 / 增删 Key / 删 MFA） | **不能。OCI Policy 语言没有“按目标 OCID 排除”的写法**：`manage users in tenancy` 一给就是整个租户，写不出“除了 `ocid1.user.oc1..xxxx` 之外都能管” | **只能靠 M_Bot 后端**：`oci/protected_admins.py` 的受保护 OCID 名单（只按 OCID 判断，不看用户名）+ `oci/iam_authz.py` 的 `authorize_iam_action()` + `oci/iam.py` 各写入口的第二道校验。Web / Bot / MCP 三端都走同一检查。不要以为只配 Policy 就够了 |
| 低权用户不能把自己加进 Administrators 组自我提权 | 不能只靠 Policy。`manage users` 不含加组权限，但如果同时给了 `manage groups` 就能加组；所以用户管理组绝不能给 `manage groups`。加组操作本身只走 M_Bot 管理员入口 | Policy（不给 `manage groups`）+ M_Bot 后端（`add_to_group` 目标组是 Administrators 时只有超级管理员） |
| 低权用户不能建高级管理员 / 不能建低权用户 / 不能改 Policy | 不能只靠 Policy（建用户、建组、建策略的动作本身没有“目标分级”）。建高级管理员、建低权用户、改 Policy 三个入口只认超级管理员角色 + 管理员 profile | M_Bot 后端（角色 + profile 能力识别 `detect_profile_capability()`） |

一句话：**Policy 管“粗粒度能做什么”，M_Bot 后端管“对谁做、谁来做”**。
两层缺一不可；只配 Policy 不配后端，低权用户在 OCI 控制台里
就能直接改高级管理员（因为 `manage users` 是租户全量权限）。

## 1. Bot API 用户组：只做实例 / 卷 / 网络（已有实现，见 §0 表格）

组名占位符：`Group_for_Api_used`（M_Bot 默认值，可改）
策略名占位符：`Api_User_Policy`（M_Bot 默认值，可改）

```text
Allow group Group_for_Api_used to manage instance-family in tenancy
Allow group Group_for_Api_used to manage volume-family in tenancy
Allow group Group_for_Api_used to manage virtual-network-family in tenancy
```

注意：这里**故意不加** `Allow group Group_for_Api_used to manage users in tenancy`。
`manage users` 会让 Bot 用户能改别人密码、删用户、管 API Key，
属于租户级高权限；Bot 用户只做实例 / 卷 / 网络管理，
IAM 用户管理只走管理员 profile。

## 2. 账单只读组：只读用量 / 费用报告，不管用户

组名占位符：`MBOT_Billing_Readers`（M_Bot 默认值，可改）
策略名占位符：`MBOT_Billing_Read_Policy`（M_Bot 默认值，可改）

```text
Allow group MBOT_Billing_Readers to read usage-report in tenancy
Allow group MBOT_Billing_Readers to inspect invoices in tenancy
```

- 这是 OCI 侧实测可用的最小账单读语句：费用走 usage-report，OSP Gateway 发票列表另需 inspect invoices。
- 如需 Budgets（预算告警），再另加
  `Allow group MBOT_Billing_Readers to manage usage-budgets in tenancy`
  （须在控制台核实后加，模板不默认给）。
- 这个组**不要**加 `manage users`：读账单与管用户分开授权，
  一个组只干一件事。

## 3. 普通用户管理组：管普通用户，不管组 / 策略

组名占位符：`MBOT_User_Managers`（M_Bot 默认值，可改）
策略名占位符：`MBOT_User_Manager_Policy`（M_Bot 默认值，可改）

```text
Allow group MBOT_User_Managers to manage users in tenancy
```

- `manage users in tenancy` 是 OCI 能给的最小用户管理权限，
  无法在 Policy 里排除高级管理员 OCID；排除靠 M_Bot 后端（见 §0）。
- 这个组**绝不能**再加以下任何一条（加了就是提权口子，
  `oci/iam.py` 的 `FORBIDDEN_LOW_PRIV_STATEMENT_FRAGMENTS`
  会在建策略时直接拒绝）：
  - `manage all-resources`
  - `manage policies`
  - `manage groups`
  - `manage dynamic-groups`
  - `manage compartments`
  - 任何提到 `Administrators` 的语句

## 4. 一个低权 web 账号的完整最小配置（示例）

场景：以后 web 里用的 Oracle 账号换成低权限账号（不是管理员
API 用户），它只需要“读账单 + 按授权管普通用户”，不要管理员权限。

```text
# 组（两个，分开授权，绝不合在一个“万能组”里）
MBOT_Billing_Readers        <- 账单只读用户进这个组
MBOT_User_Managers          <- 管普通用户的用户进这个组

# 策略（两个，一一对应）
MBOT_Billing_Read_Policy    <- Allow group MBOT_Billing_Readers to read usage-report in tenancy
                               Allow group MBOT_Billing_Readers to inspect invoices in tenancy
MBOT_User_Manager_Policy    <- Allow group MBOT_User_Managers to manage users in tenancy

# 用户（示例名均为占位符）
alice@example.com           <- 只读账单：进 MBOT_Billing_Readers
bob@example.com             <- 管普通用户：进 MBOT_User_Managers
```

- 只读账单的用户（`alice@example.com`）在 M_Bot 里登记为
  `readonly` 角色：能看账单 / 用户列表，不能做任何 IAM 写操作。
- 管普通用户的用户（`bob@example.com`）在 M_Bot 里登记为
  `iam_admin` 角色：能建 / 改 / 删普通用户、重置普通用户密码、
  增删普通用户的 API Key；不能建管理员、不能管组 / 策略 /
  受保护名单 / 角色，不能碰受保护账号。
- 两个组都**不进** `Administrators` 组；`Administrators` 组里
  只有受保护的高级管理员（OCID 写进 M_Bot 受保护名单，
  文件 `web/data/protected_admins.json`，0600，原子写）。

## 5. 部署检查清单

1. 受保护名单先登记：把高级管理员的 OCID（`ocid1.user.oc1..xxxx`
   形态）写进 M_Bot 受保护名单，再换低权 web 账号；名单为空时
   M_Bot 处在引导期，会把调用方当成管理员（见
   `oci/iam_auth.detect_profile_capability()` 的 bootstrap 规则）。
2. 用 `create_low_privilege_user()` 建低权用户（面板低权入口或
   Bot“增加低权用户”），不要在控制台手工拼组 / 策略——手工拼
   容易顺手多给一条 `manage groups`。
3. 在 OCI 控制台核对两个策略的语句：只能有 §2 / §3 的两条，
   多一条就按 §3 的禁令清单删掉。
4. 用低权账号登录 M_Bot 面板验证：
   - 能打开账单页，数字正常；
   - 新建普通用户成功（无组用户），新建高级管理员被拒绝
     （明确中文提示“需要管理员 profile”）；
   - 用户列表里看不到受保护的高级管理员账号；
   - 删除 / 重置密码 / 增删 Key 时，目标是受保护账号一律被拒绝。
5. 低权账号不要给 `manage groups / manage policies /
   manage all-resources`，也不要把低权用户加进 `Administrators` 组。
   任何一次“图方便多给一条”都是提权口子。
