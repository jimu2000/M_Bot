# Rust 迁移源码（安装默认）/ Rust migration sources (install default)

本目录保留 M_Bot 纯逻辑模块的 Rust 迁移源码，与 Python 源代码并存于同一仓库。

**状态：安装默认构建，执行层未全迁。** 一键安装默认构建本目录模块二进制到 `rust-bin/`，失败回退 Python； 这些模块只做纯逻辑判定/生成/解析，不 SSH、不联网、
不写生产文件、不部署；Python 仍是线上执行路径。Rust 侧以独立二进制 + JSON
stdin/stdout（schema_version=1）或零依赖 crate 形式存在，接入时 Python 薄封装调用、
失败回退 Python。除 cost-guard-logic、mail-core、batch2-core 至 batch119-core 外全部模块 std-only、零第三方依赖；这些模块直接依赖仅 serde_json 1.0.157（MIT OR Apache-2.0，见各模块 DEPENDENCIES.md）。

The installer builds these modules by default into `rust-bin/`, falling back to Python on failure. These modules are pure logic only: no SSH, no network, no production
writes, not deployed. Python remains the live execution path; Rust is invoked via
JSON stdin/stdout (schema_version=1) or as a zero-dependency crate, with Python
fallback on failure. All modules are std-only with zero third-party dependencies, except cost-guard-logic, mail-core and batch2-core through batch119-core, whose sole direct dependency is serde_json 1.0.157 (MIT OR Apache-2.0, see each module's DEPENDENCIES.md).

## 模块清单 / Modules

| 目录 | 内容 | 差分结果 |
|---|---|---|
| `fw-logic/` | 防火墙 diff / SSH 端口候选 / 配置校验 / 规则归一化（4 ops：validate_config、fw_diff、ssh_port_candidates、normalize_rule） | 39/39 |
| `hostinfo/` | 主机信息解析（4 ops：parse_os_version、parse_cpu_model、short_distro_name、parse_host_info；含 os_version 增量 40 例） | 102/102 |
| `mbot-pure/` | DD 脚本生成（4 组合逐字节对 Python）、版本比较、日志解析、实例命名/规格解析（instance：shape/arch/spec/custom/命名/去重/A1 上限，零依赖 crate） | cargo test 8/8，instance 差分 64/64 |
| `vlog-logic/` | 版本/日志逻辑 | 26/26 |
| `cpu-logic/` | CPU 策略逻辑（rank_candidates/quota_check 语义见模块 REPORT.md，规格包无对应 Python 函数、按任务名在参考实现定义，待对齐确认） | 39/39 |
| `quota-logic/` | 额度判定逻辑（8 ops，对 oci/quota.py 差分） | 41/41 |
| `billing-logic/` | 账单解析逻辑（20 ops，对 tgbot/billing.py 差分） | 56/56 |
| `monitoring-logic/` | 监控判定逻辑（37 ops，对 tgbot/monitoring.py 差分） | 76/76 |
| `cost-guard-logic/` | 额度/成本熔断决策核 P0-1（10 ops，schema_version=1，reason 逐字；直接依赖仅 serde_json） | 32/32，错误信封 3/3，fuzz 3000/3000 |
| `traffic-guard/` | 流量熔断判定（check_traffic + _safe_rate_limit，对 scripts/oracle_traffic_guard.py 差分） | 45/45，cargo test 6/6 |
| `capacity-retry/` | 抢机容量重试/429 退避/额度瞬态/循环上限/规格选择判定（对 oci/grabber.py + oci/quota.py 差分；默认上限无限与公开版对齐，正数才设上限） | 70/70，cargo test 7/7 |
| `config-core/` | M_bot_config.conf 解析/校验纯逻辑（parse+validate，对 mbot_config.py load_config 差分；已知偏差：chat_id 超 i64 留字符串、行分割只认 \\n/\\r\\n） | 46/46（42 解析+4 错误），cargo test 7/7 |
| `dd-decision-core/` | DD 重装决策纯逻辑（保护目标/镜像/架构/分区/超时阶段判定，stdin 1MiB 上限） | 48/48 |
| `firewall-rules/` | 防火墙规则文本生成纯逻辑（UFW/安全列表规则 dict/describe/警告，对 oci/firewall.py 差分，stdin 1MiB 上限） | 36/36，cargo test 4/4 |
| `backup-retention/` | 备份/快照保留清理判定纯逻辑（免费限5/满FULL删最早/满INCREMENTAL拒删/keep_latest/max_age默认关扩展，stdin 1MiB 上限） | 45/45，cargo test 5/5 |
| `notification-decision/` | 通知决策纯逻辑（Bark/TG 通道资格/触发/去重 5s/冷却 60s/小时 10 日 30 限流/触发冷却可选，入参只传存在性标志无密钥，stdin 1MiB 上限） | 50/50，cargo test 6/6 |
| `instance-state/` | 实例生命周期状态机守卫纯逻辑（protected terminate 恒拒/stop/restart 需确认、terminate 需确认、failed 先 reset、busy/terminal/unknown 拒、幂等 noop，零依赖 crate） | 43/43，cargo test 5/5 |
| `quota-guard/` | 免费额度配额准入纯逻辑（allow/warn_allow>=750‰/near>=900‰/deny，三路 headroom；与 quota-logic OCI 专用判定互补，零依赖 crate） | 33/33，cargo test 4/4 |
| `auth-guard/` | 登录/reauth 双维锁定与会话有效性纯逻辑（5 次锁 1 分钟翻倍封顶 30、锁定中不计数、login 成功保留 IP 维/reauth 清双维、会话过期/改密版本失效删除、TTL 12h/30d，入参只传 token_present 无密钥，stdin 1MiB 上限） | 53/53，cargo test 8/8 |
| `ssh-trust/` | SSH host key 钉住/比对+公钥校验纯逻辑（pin_check/drop_pin/require_pinned_env/validate_public_key/format_fingerprint，源 oci/dd_init.py，零依赖 crate，stdin 1MiB 上限） | 58/58，cargo test 7/7 |
| `tgroute/` | TG 菜单路由/回调解析纯逻辑（87 条路由首匹配只返回 handler 名、parse/tail_index/64 字节校验、菜单 54 项 13 缺席、分页 22，零依赖 crate） | 145/145，cargo test 2/2 |
| `i18n/` | 文案查找/回退/占位符格式化纯逻辑（normalize_lang/lookup/format_text/t/menu_item_label，STRINGS 533 键生成表，零依赖 crate） | 52/52，cargo test 2/2 |
| `scheduler-decision/` | 定时任务 run/wait/skip 纯逻辑（本地窗口/时区/每日上限/补跑宽限/最小间隔，零依赖 crate） | 65/65，cargo test 2/2 |
| `ip-plan/` | CIDR 子网规划纯逻辑（RFC1918 VCN 校验/已有子网重叠与越界拒绝/最低对齐空闲子网分配，零依赖 crate） | 306/306，cargo test 12/12 |

| `dns-plan/` | DNS 记录变更决策纯逻辑（create/update/noop/deny，A/AAAA/CNAME/TXT/MX、TTL 1或60-86400、apex CNAME拒、protected拒改，零依赖 crate） | 403/403，cargo test 15/15 |
| `plan/` | 区域开机计划/预设校验纯逻辑（get_region_plan/merge/apply_deploy_defaults/pick_subnet/discovered/TTL、validate_form、resolve_image_id/delay、预设增删改与 form_from_preset，源 tgbot/config.py+boot_form.py+handlers_extra.py，依赖同仓 mbot-pure） | 100/100，cargo test 2/2 |
| `watchdog-logic/` | 看门狗判定纯逻辑（9 ops：Bark URL/设置校验、probe 解析、状态标签、失败通知冷却、probe 评估，源 tgbot/watchdog.py+watchdog_auto.py，stdin 1MiB 上限） | 50/50，cargo test 5/5 |

差分口径：Rust 输出与公开版 Python 参考实现逐例比对（fixtures 在各模块
`tests/` 下，可重生成）。已知差异见各模块 REPORT.md（如 Python int() 接受
`1_000` 下划线写法、Rust 拒绝）。

## 待补 / Pending

- 执行层（OCI/SSH/DD/Web/TG）尚未迁移，仍为 Python

## 构建与差分 / Build & differential tests

```bash
export PATH=$HOME/.cargo/bin:$PATH   # 缺 cargo 先装 rustup
cd rust/fw-logic && cargo build --release && python3 tests/differential.py --spec ../..
cd rust/hostinfo && cargo build --release && python3 tests/differential.py
cd rust/mbot-pure && cargo test
cd rust/vlog-logic && cargo build --release && python3 tests/differential.py
cd rust/cpu-logic && cargo build --release && python3 tests/differential.py
cd rust/quota-logic && cargo build --release && python3 tests/differential.py --spec ../../oci/quota.py
cd rust/billing-logic && cargo build --release && python3 tests/differential.py --spec ../../tgbot/billing.py
cd rust/monitoring-logic && cargo build --release && python3 tests/differential.py --spec ../../tgbot/monitoring.py
```

`target/` 为构建产物，不进仓库（见根目录 .gitignore）。

| `mail-core/` | 邮件清洗纯逻辑（验证码提取/清洗/域名归一） | 59/59，cargo test 4/4 |
| `batch2-core/` | ipv6 解析/域名绑定校验/每日报告归一纯逻辑（10 ops，源 tgbot/ipv6_toggle.py+bind_domain.py+daily_report.py，stdin 1MiB 上限，直接依赖仅 serde_json） | 70/70，错误信封 3/3，cargo test 4/4 |
| `batch3-core/` | 付费标记+开机表单纯逻辑（16 ops，源 tgbot/paid_profiles.py+boot_form.py；pubip_display 文案对齐 i18n「保留 IP {ip}」、mode 取值接线时由 Python 封装映射，generate_display_name 按原文 str.replace 全替换，stdin 1MiB 上限，直接依赖仅 serde_json） | 69/69，错误信封 3/3，fuzz 1600/1600，cargo test 4/4 |
| `batch4-core/` | confirm+markup 纯逻辑（8 ops：action 分类/尾码/pending 校验/reauth/markup 相等，尾码 ASCII only，stdin 1MiB 上限，直接依赖仅 serde_json） | 60/60，错误信封 3/3，fuzz 800/800，cargo test 4/4 |
| `batch5-core/` | keyboards/bark 纯逻辑（5 ops：menu_page/short_shape/instance_button_text/mask_bark_url/bark_configured，stdin 1MiB 上限，直接依赖仅 serde_json） | 50/50，错误信封 3/3，fuzz 500/500，cargo test 4/4 |
| `batch6-core/` | services 纯逻辑（8 ops：规格文案/实例与卷分组排序/时长/任务过滤，stdin 1MiB 上限，直接依赖仅 serde_json） | 67/67，错误信封 3/3，fuzz 800/800，cargo test 4/4 |
| `batch7-core/` | cf_config+guard_key 标签纯逻辑（7 ops；validate_precheck 为新增纯决策抽象、非生产函数镜像，stdin 1MiB 上限，直接依赖仅 serde_json） | 60/60，错误信封 3/3，fuzz 700/700，cargo test 4/4 |
| `batch8-core/` | rescue 文案格式化纯逻辑（6 ops：preflight/orphan/diskless/netboot/console/sftp，stdin 1MiB 上限，直接依赖仅 serde_json） | 32/32，错误信封 3/3，fuzz 600/600，cargo test 4/4 |
| `batch9-core/` | task_store+_secure_io 纯逻辑（6 ops：redact/normalize/public_record/grab 转换/stamp，stdin 1MiB 上限，直接依赖仅 serde_json） | 48/48，错误信封 3/3，fuzz 600/600，cargo test 4/4 |
| `batch10-core/` | notify 文案纯逻辑（6 ops：cpu 标签/通知结果/付费告警/开机与 DD 完成文案，stdin 1MiB 上限，直接依赖仅 serde_json） | 36/36，错误信封 3/3，fuzz 600/600，cargo test 4/4 |
| `batch11-core/` | services2 文案纯逻辑（5 ops：tail/实例列表/额度摘要/错误/实例详情，stdin 1MiB 上限，直接依赖仅 serde_json） | 36/36，错误信封 3/3，fuzz 500/500，cargo test 4/4 |
| `batch12-core/` | keyboards+任务列表纯逻辑（6 ops：主菜单/实例操作/确认/批量选择与操作键盘/任务列表文案，stdin 1MiB 上限，直接依赖仅 serde_json） | 36/36，错误信封 3/3，fuzz 600/600，cargo test 4/4 |
| `batch13-core/` | keyboards 二组纯逻辑（14 ops：CF 配置/域名区域/Profile/额度键盘+区域标签，stdin 1MiB 上限，直接依赖仅 serde_json） | 38/38，错误信封 3/3，fuzz 1400/1400，cargo test 4/4 |
| `batch14-core/` | keyboards 三组纯逻辑（13 ops：域名记录/流量熔断/保活/SSL 键盘+阈值文案，stdin 1MiB 上限，直接依赖仅 serde_json） | 47/47，错误信封 3/3，fuzz 1300/1300，cargo test 4/4 |
| `batch15-core/` | keyboards 四组纯逻辑（11 ops：oracle 菜单/实例列表/开机/Bark/GFW/成本守护键盘，stdin 1MiB 上限，直接依赖仅 serde_json） | 35/35，错误信封 3/3，fuzz 1100/1100，cargo test 4/4 |
| `batch16-core/` | config 纯逻辑（10 ops：compartment 解析/Profile 显示/子网选择/env 引号，stdin 1MiB 上限，直接依赖仅 serde_json） | 54/54，错误信封 3/3，fuzz 1000/1000，cargo test 4/4 |
| `batch17-core/` | gfw 纯逻辑（7 ops：配置归一/判定/记录/启停/密钥脱敏，stdin 1MiB 上限，直接依赖仅 serde_json） | 38/38，错误信封 3/3，fuzz 700/700，cargo test 4/4 |
| `batch18-core/` | instance_credentials 纯逻辑（15 ops：凭据增删改查/SSH 端口/pending 过期/密码强度，stdin 1MiB 上限，直接依赖仅 serde_json） | 83/83，错误信封 3/3，fuzz 1500/1500，cargo test 4/4 |
| `batch19-core/` | dd_init 纯逻辑（10 ops：受保护 IP/SSH 端口候选/DD 密码校验/host key 指纹，stdin 1MiB 上限，直接依赖仅 serde_json） | 112/112，错误信封 3/3，fuzz 1000/1000，cargo test 4/4 |
| `batch20-core/` | dd_init 二组纯逻辑（8 ops：公钥校验去重/镜像与 preseed 改写，stdin 1MiB 上限，直接依赖仅 serde_json） | 82/82，错误信封 3/3，fuzz 800/800，cargo test 4/4 |
| `batch21-core/` | public_ip_ranges+protected_admins 纯逻辑（12 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 68/68，错误信封 3/3，fuzz 1200/1200，cargo test 4/4 |
| `batch22-core/` | oci/images 纯逻辑（5 ops：区域镜像选择/架构判定/回退，stdin 1MiB 上限，直接依赖仅 serde_json） | 50/50，错误信封 3/3，fuzz 500/500，cargo test 4/4 |
| `batch23-core/` | oci/iam_roles 纯逻辑（7 ops：角色解析/增删/标签/载荷，stdin 1MiB 上限，直接依赖仅 serde_json） | 66/66，错误信封 3/3，fuzz 700/700，cargo test 5/5 |
| `batch24-core/` | oci/iam_authz 纯逻辑（4 ops：authorize/role_allowed/billing_allowed/action_label，stdin 1MiB 上限，直接依赖仅 serde_json） | 94/94，错误信封 3/3，fuzz 400/400，cargo test 4/4 |
| `batch25-core/` | oci/iam_auth 纯逻辑（6 ops：capability 探测/管理员校验/授权失败判定，stdin 1MiB 上限，直接依赖仅 serde_json） | 59/59，错误信封 3/3，fuzz 600/600，cargo test 4/4 |
| `batch26-core/` | oci/a1_audit 纯逻辑（7 ops：A1 审计/降配计划/报告文案，stdin 1MiB 上限，直接依赖仅 serde_json） | 49/49，错误信封 3/3，fuzz 700/700，cargo test 4/4 |
| `batch27-core/` | oci/boot_backup 纯逻辑（9 ops：备份配额/命名/重试与等待判定，stdin 1MiB 上限，直接依赖仅 serde_json） | 62/62，错误信封 3/3，fuzz 900/900，cargo test 4/4 |
| `batch28-core/` | oci/boot_shrink 纯逻辑（8 ops：分区解析/根分区选择/DD 命令生成，stdin 1MiB 上限，直接依赖仅 serde_json） | 61/61，错误信封 3/3，fuzz 800/800，cargo test 4/4 |
| `batch29-core/` | oci/console+console_rescue 纯逻辑（8 ops：串行控制台/救援步骤/密钥校验，stdin 1MiB 上限，直接依赖仅 serde_json） | 76/76，错误信封 3/3，fuzz 800/800，cargo test 4/4 |
| `batch30-core/` | oci/email 纯逻辑（10 ops：域名/发件人/DKIM 简化与 DNS 记录，stdin 1MiB 上限，直接依赖仅 serde_json） | 65/65，错误信封 3/3，fuzz 1000/1000，cargo test 4/4 |
| `batch31-core/` | oci/iam_profile_binding+objectstorage 纯逻辑（10 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 78/78，错误信封 3/3，fuzz 1000/1000，cargo test 4/4 |
| `batch32-core/` | oci/volume 纯逻辑（7 ops：卷简化/孤儿卷/扩容校验，stdin 1MiB 上限，直接依赖仅 serde_json） | 58/58，错误信封 3/3，fuzz 700/700，cargo test 4/4 |
| `batch33-core/` | oci/boot_swap 纯逻辑（8 ops：换盘预检/等待判定/失败文案，stdin 1MiB 上限，直接依赖仅 serde_json） | 51/51，错误信封 3/3，fuzz 800/800，cargo test 4/4 |
| `batch34-core/` | oci/instance 纯逻辑（8 ops：实例简化/查找/重命名与扩容校验，stdin 1MiB 上限，直接依赖仅 serde_json） | 57/57，错误信封 3/3，fuzz 800/800，cargo test 4/4 |
| `batch35-core/` | oci/rescue 决策 纯逻辑（10 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 93/93，错误信封 3/3，cargo test 4/4 |
| `batch36-core/` | oci/grabber 纯逻辑（9 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 74/74，错误信封 3/3，cargo test 4/4 |
| `batch37-core/` | oci/network 纯逻辑（13 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 82/82，错误信封 3/3，cargo test 4/4 |
| `batch38-core/` | oci/client 纯逻辑（7 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 96/96，错误信封 3/3，cargo test 4/4 |
| `batch39-core/` | oci/iam 纯逻辑（12 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 81/81，错误信封 3/3，cargo test 4/4 |
| `batch40-core/` | oci/tftp_server 纯逻辑（14 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 80/80，错误信封 3/3，cargo test 4/4 |
| `batch41-core/` | oci/sftp_rescue 纯逻辑（14 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 87/87，错误信封 3/3，cargo test 4/4 |
| `batch42-core/` | web/security 纯逻辑（10 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 119/119，错误信封 3/3，cargo test 4/4 |
| `batch43-core/` | web/captcha 纯逻辑（8 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 50/50，错误信封 3/3，cargo test 4/4 |
| `batch44-core/` | web/oci_cache 纯逻辑（11 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 62/62，错误信封 3/3，cargo test 4/4 |
| `batch45-core/` | web/deps 纯逻辑（17 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 68/68，错误信封 3/3，cargo test 4/4 |
| `batch46-core/` | web/config 纯逻辑（13 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 73/73，错误信封 3/3，cargo test 4/4 |
| `batch47-core/` | web/sftp 纯逻辑（20 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 108/108，错误信封 3/3，cargo test 4/4 |
| `batch48-core/` | web/ssh 组1 纯逻辑（26 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 96/96，错误信封 3/3，cargo test 4/4 |
| `batch49-core/` | web/ssh 组2 纯逻辑（32 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 115/115，错误信封 3/3，cargo test 4/4 |
| `batch50-core/` | web/app + telegram_notify 纯逻辑（12 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 72/72，错误信封 3/3，cargo test 4/4 |
| `batch51-core/` | web/auth + auth_store 未覆盖 纯逻辑（23 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 115/115，错误信封 3/3，cargo test 4/4 |
| `batch52-core/` | web/routes/auth 纯逻辑（20 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 86/86，错误信封 3/3，cargo test 4/4 |
| `batch53-core/` | web/routes/security_guard+plans+settings 纯逻辑（14 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 66/66，错误信封 3/3，fuzz 1400/1400，cargo test 4/4 |
| `batch54-core/` | web/routes/cloudreport+favorites+bark 纯逻辑（16 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 81/81，错误信封 3/3，fuzz 1600/1600，cargo test 4/4 |
| `batch55-core/` | web/routes/gfw+hosts 纯逻辑（19 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 87/87，错误信封 3/3，fuzz 1900/1900，cargo test 4/4 |
| `batch56-core/` | web/routes/objectstorage+batch 纯逻辑（19 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 88/88，错误信封 3/3，fuzz 1900/1900，cargo test 4/4 |
| `batch57-core/` | web/routes/system+monthly_cost 纯逻辑（22 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 100/100，错误信封 3/3，fuzz 2200/2200，cargo test 4/4 |
| `batch58-core/` | web/routes/bind_domain 纯逻辑（10 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 90/90，错误信封 3/3，fuzz 1000/1000，cargo test 4/4 |
| `batch59-core/` | web/routes/pages 纯逻辑（12 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 103/103，错误信封 3/3，fuzz 1200/1200，cargo test 4/4 |
| `batch60-core/` | web/routes/tftp 纯逻辑（9 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 87/87，错误信封 3/3，fuzz 900/900，cargo test 4/4 |
| `batch61-core/` | web/routes/volumes 纯逻辑（14 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 90/90，错误信封 3/3，fuzz 1400/1400，cargo test 4/4 |
| `batch62-core/` | web/routes/console_rescue 纯逻辑（17 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 89/89，错误信封 3/3，fuzz 1700/1700，cargo test 4/4 |
| `batch63-core/` | web/routes/boot_shrink 纯逻辑（7 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 90/90，错误信封 3/3，fuzz 700/700，cargo test 4/4 |
| `batch64-core/` | web/routes/firewall 纯逻辑（10 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 102/102，错误信封 3/3，fuzz 1000/1000，cargo test 4/4 |
| `batch65-core/` | web/routes/mailbox 纯逻辑（20 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 155/155，错误信封 3/3，fuzz 2000/2000，cargo test 4/4 |
| `batch66-core/` | web/routes/dns 纯逻辑（18 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 134/134，错误信封 3/3，fuzz 1800/1800，cargo test 4/4 |
| `batch67-core/` | web/routes/inspect 纯逻辑（25 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 92/92，错误信封 3/3，fuzz 2500/2500，cargo test 4/4 |
| `batch68-core/` | web/routes/quota 纯逻辑（15 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 105/105，错误信封 3/3，fuzz 1500/1500，cargo test 4/4 |
| `batch69-core/` | web/routes/rescue 纯逻辑（17 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 107/107，错误信封 3/3，fuzz 1700/1700，cargo test 4/4 |
| `batch70-core/` | web/routes/monitor 纯逻辑（16 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 124/124，错误信封 3/3，fuzz 1600/1600，cargo test 4/4 |
| `batch71-core/` | web/routes/profiles 纯逻辑（15 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 140/140，错误信封 3/3，fuzz 1500/1500，cargo test 4/4 |
| `batch72-core/` | web/routes/boot_backups 纯逻辑（13 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 131/131，错误信封 3/3，fuzz 1300/1300，cargo test 4/4 |
| `batch73-core/` | web/routes/cert 纯逻辑（25 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 159/159，错误信封 3/3，fuzz 全过，cargo test 4/4 |
| `batch74-core/` | web/routes/create 纯逻辑（18 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 183/183，错误信封 3/3，fuzz 全过，cargo test 4/4 |
| `batch75-core/` | web/routes/email 纯逻辑（21 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 131/131，错误信封 3/3，fuzz 全过，cargo test 4/4 |
| `batch76-core/` | web/routes/iam 前半纯逻辑（27 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 154/154，错误信封 3/3，fuzz 全过，cargo test 4/4 |
| `batch77-core/` | web/routes/iam 后半纯逻辑（20 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 197/197，错误信封 3/3，fuzz 2000/2000，cargo test 4/4 |
| `batch78-core/` | web/routes/instances 前半纯逻辑（26 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 223/223，错误信封 3/3，fuzz 2600/2600，cargo test 4/4 |
| `batch79-core/` | web/routes/instances 中段纯逻辑（12 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 178/178，错误信封 3/3，fuzz 1200/1200，cargo test 4/4 |
| `batch80-core/` | web/routes/instances 后段纯逻辑（12 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 174/174，错误信封 3/3，fuzz 1200/1200，cargo test 4/4 |
| `batch81-core/` | web/security_install 纯逻辑（18 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 267/267，错误信封 3/3，fuzz 1800/1800，cargo test 4/4 |
| `batch82-core/` | web/tasks 前半纯逻辑（30 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 278/278，错误信封 3/3，fuzz 全过，cargo test 4/4 |
| `batch83-core/` | web/tasks 中段纯逻辑（11 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 305/305，错误信封 3/3，fuzz 1100/1100，cargo test 4/4 |
| `batch84-core/` | web/tasks 后段纯逻辑（27 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 319/319，错误信封 3/3，fuzz 2700/2700，cargo test 4/4 |
| `batch85-core/` | tgbot/handlers_extra 前段纯逻辑（55 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 331/331，错误信封 3/3，fuzz 5300/5300，cargo test 4/4 |
| `batch86-core/` | tgbot/handlers_extra 开机段纯逻辑（24 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 1128/1128，错误信封 3/3，fuzz 2400/2400，cargo test 4/4 |
| `batch87-core/` | tgbot/handlers_extra 中段一纯逻辑（33 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 2244/2244，错误信封 3/3，fuzz 3300/3300，cargo test 4/4 |
| `batch88-core/` | tgbot/handlers_extra 中段二纯逻辑（45 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 3375/3375，错误信封 3/3，fuzz 4500/4500，cargo test 4/4 |
| `batch89-core/` | tgbot/handlers_extra 中段三纯逻辑（45 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 3285/3285，错误信封 3/3，fuzz 4500/4500，cargo test 4/4 |
| `batch90-core/` | tgbot/handlers_extra 中段四纯逻辑（32 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 2464/2464，错误信封 3/3，fuzz 3200/3200，cargo test 4/4 |
| `batch91-core/` | tgbot/handlers_extra 中段五纯逻辑（25 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 1975/1975，错误信封 3/3，fuzz 2500/2500，cargo test 4/4 |
| `batch92-core/` | tgbot/handlers_extra 中段六文本输入前段纯逻辑（26 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 1716/1716，错误信封 3/3，fuzz 2600/2600，cargo test 4/4 |
| `batch93-core/` | tgbot/handlers_extra 中段七 A1 体检/删除预检/confirm 纯逻辑（38 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 3306/3306，错误信封 3/3，fuzz 3800/3800，cargo test 4/4 |
| `batch94-core/` | tgbot/handlers_extra 后段一 confirm 后半纯逻辑（17 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 986/986，错误信封 3/3，fuzz 1700/1700，cargo test 4/4 |
| `batch95-core/` | tgbot/handlers_extra 后段二域名/DNS 前段纯逻辑（28 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 2324/2324，错误信封 3/3，fuzz 2800/2800，cargo test 4/4 |
| `batch96-core/` | tgbot/handlers_extra 后段三定时任务前段纯逻辑（9 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 630/630，错误信封 3/3，fuzz 900/900，cargo test 4/4 |
| `batch97-core/` | tgbot/handlers_extra 后段四对象存储/防火墙/安全守护纯逻辑（20 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 1520/1520，错误信封 3/3，fuzz 2000/2000，cargo test 4/4 |
| `batch98-core/` | tgbot/handlers_extra 后段五 TFTP/A1/邮箱域名/计划纯逻辑（16 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 1488/1488，错误信封 3/3，fuzz 1600/1600，cargo test 4/4 |
| `batch99-core/` | tgbot/handlers_extra 后段六收尾纯逻辑（9 ops，handlers_extra 全覆盖，stdin 1MiB 上限，直接依赖仅 serde_json） | 936/936，错误信封 3/3，fuzz 900/900，cargo test 4/4 |
| `batch100-core/` | tgbot/handlers_client 前段 SSH host-key/命令执行纯逻辑（29 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 3654/3654，错误信封 3/3，fuzz 2900/2900，cargo test 4/4 |
| `batch101-core/` | tgbot/handlers_client 中段一纯逻辑（22 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 2200/2200，错误信封 3/3，fuzz 2200/2200，cargo test 4/4 |
| `batch102-core/` | tgbot/handlers_client 中段二纯逻辑（15 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 1260/1260，错误信封 3/3，fuzz 1500/1500，cargo test 4/4 |
| `batch103-core/` | tgbot/handlers_client 中段三 uploadapi/文档/文本分发纯逻辑（7 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 364/364，错误信封 3/3，fuzz 700/700，cargo test 4/4 |
| `batch104-core/` | tgbot/handlers_client 后段内存/清理纯逻辑（21 ops，handlers_client 全覆盖，stdin 1MiB 上限，直接依赖仅 serde_json） | 1659/1659，错误信封 3/3，fuzz 2100/2100，cargo test 4/4 |
| `batch105-core/` | tgbot/handlers 前段文本/菜单状态/缓存/命令纯逻辑（25 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 1825/1825，错误信封 3/3，fuzz 2500/2500，cargo test 4/4 |
| `batch106-core/` | tgbot/handlers 后段 CPU/详情/动作/confirm/取消/错误纯逻辑（9 ops，handlers 全覆盖，stdin 1MiB 上限，直接依赖仅 serde_json） | 693/693，错误信封 3/3，fuzz 900/900，cargo test 4/4 |
| `batch107-core/` | tgbot/handlers_menu 纯逻辑（27 ops，handlers_menu 全覆盖，stdin 1MiB 上限，直接依赖仅 serde_json） | 4248/4248，错误信封 3/3，fuzz 2700/2700，cargo test 4/4 |
| `batch108-core/` | tgbot/bot+client_ops 纯逻辑（17 ops，bot+client_ops 全覆盖，stdin 1MiB 上限，直接依赖仅 serde_json） | 2850/2850，错误信封 3/3，fuzz 1700/1700，cargo test 4/4 |
| `batch109-core/` | tgbot/bind_domain 纯逻辑（27 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 6153/6153 |
| `batch110-core/` | tgbot 小模块纯逻辑（37 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 9460/9460 |
| `batch111-core/` | tgbot/watchdog_auto 纯逻辑（21 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 4194/4194，错误信封 3/3，fuzz 2100/2100，cargo test 4/4 |
| `batch112-core/` | mbot_config 纯逻辑（27 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 1080/1080，错误信封 3/3，fuzz 2700/2700，cargo test 4/4 |
| `batch113-core/` | mcp_server 纯逻辑（27 ops，stdin 1MiB 上限，直接依赖仅 serde_json；审计修复 redact 引号值/Unicode 漏脱敏） | 1674/1674，错误信封 3/3，fuzz 2700/2700，cargo test 5/5 |
| `batch114-core/` | tgbot/i18n 纯逻辑（14 ops，stdin 1MiB 上限，直接依赖仅 serde_json；审计修复 format width/precision 上限） | 2113/2113，错误信封 3/3，fuzz 1400/1400，cargo test 5/5 |
| `batch115-core/` | tgbot/boot_form 纯逻辑（32 ops，stdin 1MiB 上限，直接依赖仅 serde_json；审计修复重复 write_files、ssh_port 校验） | 3424/3424，错误信封 3/3，fuzz 3200/3200，cargo test 6/6 |
| `batch116-core/` | clouds/cloudflare 纯逻辑（22 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 972/972，错误信封 3/3，fuzz 2200/2200，cargo test 4/4 |
| `batch117-core/` | scripts/oracle_traffic_guard 纯逻辑（32 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 1631/1631，错误信封 3/3，fuzz 3200/3200，cargo test 4/4 |
| `batch118-core/` | clouds 小模块纯逻辑（9 ops，stdin 1MiB 上限，直接依赖仅 serde_json） | 1141/1141，错误信封 3/3，fuzz 900/900，cargo test 4/4 |
| `batch119-core/` | scripts/auto_release 纯逻辑（8 ops，stdin 1MiB 上限，直接依赖仅 serde_json；审计修复 repo/path/ref 校验） | 656/656，错误信封 3/3，fuzz 800/800，cargo test 6/6 |
| `daemon/` | 长驻判定服务（第六批，std-only 零依赖，stdin/stdout NDJSON 行协议，内嵌已接线 5 op，MBOT_RUST_DAEMON=on 才启用、失败回退 exec/Python） | 差分 2269/2270 + 1 已知浮点渲染分歧（daemon==Python），cargo test 5/5，桥测试 9/9 |
