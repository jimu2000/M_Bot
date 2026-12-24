# Rust 迁移源码（安装默认）/ Rust migration sources (install default)

本目录保留 M_Bot 纯逻辑模块的 Rust 迁移源码，与 Python 源代码并存于同一仓库。

**状态：安装默认构建，执行层未全迁。** 一键安装默认构建本目录模块二进制到 `rust-bin/`，失败回退 Python； 这些模块只做纯逻辑判定/生成/解析，不 SSH、不联网、
不写生产文件、不部署；Python 仍是线上执行路径。Rust 侧以独立二进制 + JSON
stdin/stdout（schema_version=1）或零依赖 crate 形式存在，接入时 Python 薄封装调用、
失败回退 Python。除 cost-guard-logic 外全部模块 std-only、零第三方依赖；cost-guard-logic 直接依赖仅 serde_json 1.0.157（MIT OR Apache-2.0，见模块 DEPENDENCIES.md）。

The installer builds these modules by default into `rust-bin/`, falling back to Python on failure. These modules are pure logic only: no SSH, no network, no production
writes, not deployed. Python remains the live execution path; Rust is invoked via
JSON stdin/stdout (schema_version=1) or as a zero-dependency crate, with Python
fallback on failure. All modules are std-only with zero third-party dependencies, except cost-guard-logic whose sole direct dependency is serde_json 1.0.157 (MIT OR Apache-2.0, see its DEPENDENCIES.md).

## 模块清单 / Modules

| 目录 | 内容 | 差分结果 |
|---|---|---|
| `fw-logic/` | 防火墙 diff / SSH 端口候选 / 配置校验 / 规则归一化（4 ops：validate_config、fw_diff、ssh_port_candidates、normalize_rule） | 39/39 |
| `hostinfo/` | 主机信息解析（4 ops：parse_os_version、parse_cpu_model、short_distro_name、parse_host_info） | 58/58 |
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
