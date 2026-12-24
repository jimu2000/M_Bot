# plan

区域开机计划/预设校验纯逻辑（影子运行，未接执行）。std-only，唯一依赖同仓
`../mbot-pure`（instance 架构/规格解析）。

- 计划：get_region_plan 双键查、missing_plan_keys、merge_region_plan 手工优先、
  apply_deploy_defaults 合并、pick_subnet、discovered_plan 选择核心、
  discovery TTL 3600/300。
- 校验：validate_form 字段全集、resolve_image_id 无 cli 分支、resolve_delay、
  AD/镜像区域解析与冲突文案。
- 预设：presets_from_parsed、sanitize_preset_entry（删 root_password）、
  append/update/delete、form_from_preset 默认值补齐。
- 源 tgbot/config.py + tgbot/boot_form.py + tgbot/handlers_extra.py；
  不碰 OCI/文件/时钟，解析后值与时间戳调用方传入，夹具只用合成数据。

差分：`cargo test`（fixture 100 例）。已知差异见 SPEC.md。
