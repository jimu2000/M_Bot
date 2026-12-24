# plan SPEC

  极大/极小指数形可能与 Python 不同。

### plan（区域开机计划/预设校验，`tgbot/config.py`+`tgbot/boot_form.py`+`tgbot/handlers_extra.py`）
常量 PLAN_KEYS（6 键）、IMAGE/SUBNET/AD/SSH_KEYS 占位符、
DISCOVERY_CACHE_TTL_OK=3600、DISCOVERY_CACHE_TTL_EMPTY=300。
真实 region_plans/presets 数据不进补丁/夹具，只用合成数据；
不碰 OCI 执行、文件读写与时钟（解析后值/环境默认值/时间戳
一律调用方传入）。
- `get_region_plan(&RegionPlans, profile, region) -> PlanMap`：
  (profile, region) 双键查，缺失/形状不对→空表（调用方回退）。
- `missing_plan_keys(&PlanMap) -> Vec<&str>`：PLAN_KEYS 缺失/空值键。
- `merge_region_plan(current, discovered) -> PlanMap`：冲突判定
  手工值优先，只补缺失键、只收非空发现值（save_region_plan 核心）。
- `apply_deploy_defaults(defaults, plan, discovered) -> PlanMap`：
  默认值←静态 plan 非空键←发现值只补 plan 缺失键
  （get_deploy_defaults 合并核心）。
- `pick_subnet(&[Subnet]) -> Option<usize>`：AVAILABLE only，
  名字含 public 首个优先，单个可用才兜底，多非公有→None 不猜。
- `discovered_plan(subnet, ad_names, ubuntu_images, ol_images)
  -> PlanMap`：子网 AD/id 优先，无子网取首个 AD；Ubuntu/OL
  每架构首图（列表新→旧）。OCI 调用归调用方。
- `discovery_ttl(bool) -> u64` / `discovery_cache_fresh(age, bool)
  -> bool`：成功 3600s、空/失败 300s，age<ttl 为新鲜。
- `region_of_availability_domain` / `deploy_region_mismatch` /
  `image_region`：AD/镜像 OCID 区域解析与部署值区域冲突文案。
- `resolve_image_id(os, cpu, deploy) -> (Option, Option)`：无 cli
  分支，ubuntu/centos 按架构取 deploy、占位符报错点名环境变量、
  自定义 OCID 直通、未选系统报错。
- `resolve_delay(&[i64]) -> (Option, Option)`：空→(None,None)，
  一个→固定，多个→(min,max)。
- `validate_form(&FormInput, deploy, region, profile) -> Vec<String>`：
  字段校验全集（CPU/OS/核内存/A1 上限 4/24/硬盘 50–200/数量
  1–10/保留 IP/延迟 1–3600/公钥与 root 冲突/cloud-config 冲突/
  DD 须 root/SSH 端口/部署值未配置/AD 租户前缀/区域不一致），
  文案同 Python、顺序同 Python。
- 预设：`PresetValue`（Null/Bool/Int/Str）、`presets_from_parsed`
  （非 list→[]）、`sanitize_preset_entry`（删 root_password、
  写 saved_at）、`append_preset`/`update_preset`/`delete_preset`
  （越界返回原列表+changed=false）。
- `form_from_preset(&Preset, deploy) -> FormFromPreset`：默认值
  补齐（count 缺/0→1、install_security/disable_password_login
  缺→True、public_ip 恒 True、E2 核内存留空、cpu/os 反推、
  延迟 min/max 还原、公钥 paste/use/none、非法 public_ip_mode
  →ephemeral）。
- 差分：plan_differential.rs（2，fixture 100 例）；已知差异：
  validate_form 的 SSH 公钥内容校验归调用方（有值即接受，
  Python 调 dd_init 校验）；Python 空 deploy dict 会回退环境
  默认值，Rust deploy 由调用方传全；ssh_port 拒绝 Python
  int() 下划线写法；PresetValue 只覆盖标量（嵌套 script dict
  以 script_content 标量进出）。
