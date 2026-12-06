# M_Bot v2.0+ 救机功能规划（草案）

来源：2026-11-25 .101 第 3 轮恢复受阻 + netboot 救机思路（用户给的 wkweb.cn 文章）。
状态：**已定进 v2.0**——用户 2026-11-25 15:15 批准开始 2.0，救机功能进 2.0；“如”后面的清单即下面六项（用户同日把六条教训与六项草案又发了一遍确认）。当前版本：v1.45.0 已推 GitHub（.160 面板仍 v1.42.3，只同步了云报告表格的 JS/CSS）。

## 一、经验总结（.101 事故教训）

1. **恢复必须先建后删。** 删源盘会让从该备份恢复的盘变孤儿。
   OCI 的 attach 规则：从备份恢复的启动盘只能挂给它的“父实例”。
   .101 第 2 轮删了干净备份的源盘 …55q，第 3 轮从该备份恢复的新盘 …2sq
   因父实例无法解析成 .101，attach 被拒（Conflict），盘变孤儿、只能删。
2. **无启动盘的实例无法开机。** OCI 拒绝启动无启动盘的实例
   （409 Conflict，"Boot volume is not currently attached to the instance"）。
   所以 netboot 救机（进 BIOS/EFI Shell）的前提是实例能跑起来，
   而跑起来又需要启动盘——netboot 只适用于“盘在、系统砖了”，
   不适用于“盘没了”。
3. **原生换盘接口要求实例当前已有盘挂载。**
   update-instance-source-via-boot-volume-details 要求用新盘替换已挂载的旧盘；
   先删后建（先删旧盘）破坏了这个前提，接口直接报 InvalidParameter。
4. **恢复/新建需要 47GB 空闲额度。** 免费启动盘额度 200GB 是硬约束。
   恢复前必须先算额度：当前用量 + 新盘 47GB 是否超 200GB；
   不够要先腾额度，绝不能靠“先删源盘”腾（见第 1 条）。
5. **删盘/终止实例前必须检查备份源盘关系。**
   删一个启动盘之前，要查它是不是任意现有备份的源盘；
   是则警告/拦截，否则该备份之后恢复的盘全变孤儿。
6. **串行控制台是救砖入口，但交互是手动的。**
   进 BIOS 要抢 ESC 时机（窗口很短），菜单导航靠方向键，
   全自动难度大；产品化时能自动化的尽量自动化，不能的给清晰步骤。
7. **孤儿盘要能识别并清理。** …2sq 就是例子：AVAILABLE、47GB、
   但挂不到任何实例上，只能删掉腾额度。

## 二、救机功能草案（v2.0+，待用户补齐）

用户原话：“在以后的 2.0 版本后，要添加救机功能，如”——清单未说完，
以下是我方根据事故拟的草案，请用户增删。

### 1. 安全恢复（先建后删强制流程）
- 从备份恢复时强制顺序：先建新盘 → 原生换盘替换旧盘 → 再删旧盘。
- 全程校验额度（当前用量 + 47GB ≤ 200GB），不够先提示腾额度。
- 禁止“先删源盘”的操作顺序；删盘前检查该盘是否为任意备份的源盘，
  是则弹窗警告/拦截并说明后果（备份变孤儿）。

### 2. 无盘救机（新镜像盘挂载）
- **⚠️ 2026-11-25 ARM 实测已证伪此方案（见第三章）**：从镜像建盘无此 API；从备份恢复的盘 attach 一律 409（源盘删没删都一样）；克隆盘 attach 同样 409；原生换盘在无盘时 400。**改为“从备份新建实例”向导**：备份 → 恢复盘 → launch 新实例（sourceType=bootVolume），并明示新 OCID、新公网 IP、旧实例无法复活。以下原草案保留作废弃记录：
- 实例无启动盘时，一键从镜像新建启动盘并挂载（本次选项 A 的流程产品化）：
  删孤儿盘腾额度 → 选镜像建新盘（不显式指定大小，默认 47GB）
  → attach 挂给原实例 → 补 SSH 密钥（metadata）→ 启动。
- 全程不新建实例、不换 IP。

### 3. 孤儿盘检测与清理
- 列出无法挂载的孤儿启动盘（父实例已删、attach 会被拒的），
  标明占用额度，一键删除腾空间。

### 4. Netboot 救机向导（针对“盘在、系统砖了”）
- 面板内向导：创建串行控制台连接（给 SSH 命令）、
  EFI Shell 命令（FS0: / ifconfig -s eth0 dhcp / ping / tftp）、
  TFTP 节点就近选择（新加坡 203.0.113.36 等）、
  netboot.xyz 菜单导航指引、Alpine 临时系统 → DD 脚本。
- 能自动化的部分（如建控制台连接、下发命令）尽量自动化；
  抢 ESC、菜单方向键这类手动步骤给清晰的分步指引。

### 5. 救机前置检查
- 开机/恢复/删盘/终止前自动检查并给出结论：
  实例状态、启动盘挂载状态、额度余量、备份源盘关系，
  告诉用户“能不能做、缺什么、风险是什么”。

### 6. 控制台连接管理
- 面板里一键创建/删除实例的串行控制台连接，显示连接信息，
  方便用户手动进 BIOS/EFI Shell 救机。

## 三、验证（用户 2026-11-25 15:15 要求）
- 用新加坡空余的 ARM 新机 **ARM_2026-11-25（203.0.113.3）**按 .101 案例的不同方案分别测试救机，记录经验（哪些路通、哪些被 OCI 规则堵死）。
- 注意：.101 选项 A 已证伪（新加坡无 Debian 镜像、`bv boot-volume create` 无 --image-id、克隆盘绑定父实例），“无盘救机”做成按钮前须先在 ARM 机上实测哪条路真能走通，不能只按设想写。

### 实测结论（2026-11-25，测试机 ARM_2026-11-25，详见 ~/workspace/rbot-clone-deploy/install-test-20261125/arm-rescue-test-20261125.md）

**1. 安全恢复（先建后删）—— ✅ 通，全程约 3 分钟**：备份（约 45 秒）→ 从备份恢复新盘（约 28 秒）→ 原生换盘（`update-instance-update-instance-source-via-boot-volume-details`，RUNNING 时直接调也成功，OCI 自己停机约 30 秒）→ 启动验证（SSH、面板均正常）→ 再删旧盘。额度 141+47=188GB 未超 200GB。

**2. 无盘救机 —— ❌ 原地救回没有路，五条全灭，只能从备份新建实例**
- a. 直接启动无盘实例：409 Conflict，`Boot volume is not currently attached to the instance.`
- b. 从镜像建盘：`bv boot-volume create` 无 `--image-id`（传了报 `No such option`）；无源建盘报 `An empty boot volume cannot be created. Please specify either --boot-volume-backup-id, --source-boot-volume-id or --source-volume-replica-id`。只能从备份恢复或克隆已有盘。
- c. 从备份恢复新盘再 attach：409 Conflict，`... cannot be attached to instance ... It can only be attached to its parent instance.`——源盘删没删都一样（源盘保留仅 detach 的变体同样被拒）。对照：原盘重新 attach 回同一实例**成功**。
- d. 克隆另一块盘再 attach：同款 409（父实例是源盘的实例）。
- e. 原生换盘接口在无盘时：400 InvalidParameter，`Instance ... does not have a boot volume attachment.`
- f. **唯一出路 ✅：备份 → 恢复盘 → launch 新实例**（`--source-details '{"sourceType": "bootVolume", "bootVolumeId": "<恢复盘>"}'`；launch 不接受 sourceType=bootVolumeBackup，必须先恢复成盘；恢复盘里已有 SSH 密钥，不传 metadata 也能登录）。新实例约 38 秒 RUNNING，约 2 分钟可 SSH、面板 200。代价：新 OCID、新公网 IP（旧 IP 不继承）、旧实例无法复活。
- **产品结论：第 ② 项“无盘救机”应改为“从备份新建实例”向导**，不要做“挂盘救回原实例”的按钮——OCI 没有这条路。

**3. 孤儿盘识别 —— ✅ 判定规则已验证**：孤儿盘 = 无任何 attachment 记录指向（须跨实例交叉核对，**不能只看 AVAILABLE**——在用盘在列表里也显示 AVAILABLE）+ `source-details.type == bootVolumeBackup`（恢复盘的机器可读标记）。从备份恢复的盘在成为某实例启动盘之前没有归属实例，attach 永远 409；一旦经 launch/换盘成为某实例的启动盘，就获得该实例为归属，可 detach 后再 attach 回去。

**4. 控制台连接 —— ✅ 通**：`oci compute instance-console-connection create --ssh-public-key-file <RSA公钥>`，约 11 秒 ACTIVE；**ed25519 密钥被拒**（400 `Invalid ssh public key type "ssh-ed25519"`），须用 RSA。连接串形如 `ssh -o ProxyCommand='ssh -W %h:%p -p 443 <connection-ocid>@instance-console.ap-singapore-1.oci.oraclecloud.com' <instance-ocid>`。

**5. 最终状态**：原实例 ARM_2026-11-25（203.0.113.3）STOPPED、无盘，无法原地恢复，停着待用户定夺；新实例 ARM_2026-11-25-restored（新 IP 203.0.113.226）RUNNING 可用（SSH 通、面板 200）；域名 arm-test-dox4o1.136137.xyz 仍指旧 IP，沿用须改 A 记录。额度回落 141/200GB，测试盘全清，保留备份 3 作恢复源。

**附：.101 教训第 1 条的精确化**：删源盘不是孤儿化的唯一原因——实测源盘保留时恢复盘 attach 同样被拒。真正规则是“恢复盘无归属实例”，与源盘存亡无关；但“先建后删”仍是铁律，因为换盘（swap）要求当前有盘挂载。

## 四、待定
- v2.0 的发布时间待定；2.0 另含：云报告 RUNNING/TERMINATED 中文显示、Web 中英文切换（右上角按钮）、GitHub 链接补齐（登录页加“GitHub开源主页”一行）。
